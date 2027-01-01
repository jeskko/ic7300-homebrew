"""The scenarios of run.sh: SUB READ on the emulated main CPU, with the user's real E sub CPU program in a chip model on its link."""
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import rig
from rig import BUSY, CHECK, LAST, STATUS, SUB, WANTED, WHAT, Fat32, check, exists, open_image, start
from rig import SECOND as READ

rig.RESULTS[:] = ("fine", "checked", "stopped", "no memory", "no card", "transmits", "link busy", "no loader", "other answer", "not sent", "no stub", "lost", "differs", "not saved", "link taken")


def intact(r, resets=1):
    """the chip and the link afterwards"""
    c, l = r.chip, r.link
    check(f"flash unchanged, {c.info(3)} pages erased, {c.info(4)} halfwords programmed", c.flash() == r.rom and not c.info(3) and not c.info(4))
    check(f"{len(l.resets) // 2} resets, each {', '.join(f'{(b[0] - a[0]) * 1e3:.1f} ms' for a, b in zip(l.resets[::2], l.resets[1::2]))}", len(l.resets) == 2 * resets and l.rst == 1)
    check(f"chip model: no fault, no unknown address ({c.info(1)}, {c.info(2):#x})", not c.info(1) and not c.info(2))
    check(f"TX pins of the sub CPU never asked for: {c.info(7):#06x}", not c.info(7) & 1)
    n, m = len(l.frames_in), len(l.frames_out)
    r.uc.mem_write(STATUS, bytes(52))
    r.run(1)
    print("     stock sends", [f.hex() for f in l.frames_in[n:]][:4], "and gets", [f.hex() for f in l.frames_out[m:]][:3])
    check(f"stock has its link back: {len(l.frames_in) - n} frames out, {len(l.frames_out) - m} in, link state {r.mem(BUSY, 1)[0]}", len(l.frames_in) > n and len(l.frames_out) > m and r.mem(BUSY, 1)[0] in (0, 1, 2))
    check("the sub CPU has stock's settings again", r.mem(WANTED, 19) == r.mem(LAST, 19))


def checked(r):
    r.tap(CHECK)
    check(f"CHECK: {r.done() and r.result()}, {r.lines()}", r.state() == "done" and r.result() == "checked", True)


def read(r, tight=False):
    """press READ twice, and let the loader's time-out pass: in its own time, or (the sub CPU alone) at once"""
    r.tap(READ)
    check("asks first", r.app("sure") == 1 and r.app("order") == 0, True)
    r.tap(READ)
    check("our program is sent", r.until(8, lambda: r.app("pass") == 1, .05), True)
    r.link.update()
    if tight:
        t = r.now()
        r.until(30, lambda: r.chip.info(0) >> 28 == 2, .25)
        print(f"     our program runs {r.now() - t:.1f} s after the last byte")
    else:
        c = r.chip
        n = 0
        while c.info(0) >> 28 != 2 and n < 400 and not c.info(1):
            r.link.skip(.1)
            n += 1
        print(f"     our program runs {n / 10:.1f} s after the last byte (only the sub CPU's time)")


def files(r):
    img = open_image(str(r.sd))
    fs = Fat32.open(img)
    return {n: fs.read_file("IC-9700/" + n) for n in (f"SUBCPU{i}.{k}" for i in range(1, 10) for k in ("BIN", "TXT")) if exists(fs, "IC-9700/" + n)}


def image(r, n=1):
    check(f"READ: {r.done(20) and r.result()}, {r.lines()}", r.state() == "done" and r.result() == "fine")
    r.shot("done")
    r.run(.3)
    f = files(r)
    got = f.get(f"SUBCPU{n}.BIN", b"")
    check(f"the file is the chip's flash, byte for byte: {len(got)} bytes, {sorted(f)}", got == r.rom)
    said = f.get(f"SUBCPU{n}.TXT", b"").decode()
    print("     " + said.replace("\r\n", "\n     "))
    check("its check in the text file", f"FILE {zlib.crc32(r.rom):08X}" in said)


def whole():
    """everything in its own time"""
    r = start()
    r.tap(READ)
    check("READ does nothing before CHECK", r.app("order") == 0 and r.app("sure") == 0)
    checked(r)
    intact(r)
    read(r, tight=True)
    image(r)
    intact(r, 2)


def quick():
    """the E program with a J version text, as the user's chip might hold; the card already has a first file; from our program on, a clock that runs on"""
    rom = bytearray(Path(SUB).read_bytes())
    at = struct.unpack_from("<I", rom, 0x7FF8)[0] & 0x7FFF
    check(f"version text at {at:#x}: {bytes(rom[at:at + 8])}", rom[at:at + 8] == b"2.10-E00")
    rom[at + 5] = ord("J")
    r = start(bytes(rom), files={"IC-9700/SUBCPU1.BIN": b"already here"})
    checked(r)
    read(r)
    r.link.greedy = 3
    image(r, 2)
    intact(r, 2)


def refused(r, why, resets, seconds=8):
    """READ ends with this reason, and the sub CPU is as before"""
    check(f"READ: {r.done(seconds) and r.result()}, {r.lines()}", r.state() == "done" and r.result() == why)
    r.shot("refused")
    intact(r, resets)


def order(r):
    r.tap(READ)
    r.tap(READ)


def card():
    """no room for a file: the sub CPU isn't touched at all"""
    r = start(files={f"IC-9700/SUBCPU{i}.BIN": b"already here" for i in range(1, 10)})
    checked(r)
    n = r.link.bytes_in
    order(r)
    refused(r, "no card", 1)
    check(f"no byte to the loader ({r.link.bytes_in - n} bytes, stock's)", r.link.bytes_in - n < 60)


def onair():
    """the radio transmits: refused before, stopped within"""
    r = start()
    word = r.mem(0x204B709C, 4)
    r.uc.mem_write(0x204B709C, struct.pack("<I", struct.unpack("<I", word)[0] | 0x800010))
    r.tap(CHECK)
    check(f"CHECK on the air: {r.done() and r.result()}", r.result() == "transmits" and not r.link.resets)
    r.uc.mem_write(0x204B709C, word)
    checked(r)
    order(r)
    r.until(3, lambda: r.app("at") > 500, .01)
    at = r.app("at")
    r.uc.mem_write(0x204B709C, struct.pack("<I", struct.unpack("<I", word)[0] | 0x800010))
    t = r.now()
    r.done()
    t = r.link.resets[-1][0] - t
    check(f"transmission after {at} bytes of ours: {r.result()}, the chip reset {t:.2f} s later, long before the loader's time-out", r.result() == "transmits" and at < 4088 and t < .5)
    r.uc.mem_write(0x204B709C, word)
    intact(r, 2)


def stop():
    """STOP while the program is sent, while waiting, while reading (here from the menu: the app is closed)"""
    r = start()
    checked(r)
    n = 1
    for name, ready in (("sending", lambda: r.app("at") > 1000), ("waiting", lambda: r.app("pass") == 1), ("reading", lambda: r.app("pass") == 1 and 3000 < r.app("at"))):
        order(r)
        if name == "reading":
            r.until(3, lambda: r.app("pass") == 1, .01)
            while r.chip.info(0) >> 28 != 2:
                r.link.skip(.1)
        check(f"{name}", r.until(5, ready, .01))
        if name == "reading":
            r.launch()
        else:
            r.tap(CHECK)
        n += 1
        check(f"    {r.done(3) and r.result()}, {r.lines()[:3]}", r.result() == "stopped")
        check("    files closed, the chip reset", len(r.link.resets) == 2 * n)
    check("the app is closed", r.app("on") == 0)
    intact(r, n)


def log(r):
    """the record CHECK wrote last"""
    img = open_image(str(r.sd))
    fs = Fat32.open(img)
    n = r.app("log_no")
    d = fs.read_file(f"IC-9700/SUBLOG{n}.TXT").decode("latin1") if n else ""
    print("     " + d.replace("\r\n", "\n     "))
    check(f"SUBLOG{n}.TXT written, {len(d)} characters", d.startswith("SUB READ") and "RESULT" in d)
    return d


def ways():
    """a program that doesn't take FB 02 FE while it runs: the loader is reached after a reset, and READ goes that way at once"""
    r = start()

    def deaf(i, b):                                      # the chip gets FB 03 FE until its first reset
        return 3 if b == 2 and bytes(r.link.part[-1:]) == b"\xfb" and not r.link.resets else b
    r.link.garble = deaf
    r.tap(CHECK)
    check(f"CHECK: {r.done(20) and r.result()}, {r.lines()}", r.result() == "checked" and r.app("way") == 1, True)
    d = log(r)
    check("the program's report is in it, and that it still runs", "REPORT FC" in d and "STILL RUNS" in d)
    read(r)
    image(r)
    intact(r, len(r.link.resets) // 2)


def asleep():
    """a program that starts again at FB 02 FE, with no loader to be reached: what the real J radio's record looked like"""
    r = start()
    c, l = r.chip, r.link

    class Frames(list):
        def append(self, f):
            super().append(f)
            if f == b"\xfb\2\xfe":
                c.reset(c.ticks())
                c.pin(1, 2, 0)
    l.frames_in = Frames(l.frames_in)
    r.tap(CHECK)
    check(f"CHECK: {r.done(30) and r.result()}, {r.lines()}", r.result() == "no loader" and r.lines()[3].strip() == "A:SL B:SL C:SL D:SL")
    d = log(r)
    check("all nine letters taken every time, no answer, and it slept each time", d.count("RO NAME 09 -> -") == 12 and d.count("IT SLEPT") == 4)
    r.tap(READ)
    check("READ isn't offered", r.app("sure") == 0 and r.app("order") == 0)
    r.shot("no_loader")
    intact(r, len(l.resets) // 2)


def shared():
    """stock firmware gets onto the link although we hold it: first just as we take it, then in the middle of the greeting"""
    r = start()
    checked(r)
    r.run(.5)
    r.r.touch(*CHECK, True)
    check("the link is taken", r.until(2, lambda: r.mem(BUSY, 1)[0] == 3, .002))
    r.uc.mem_write(BUSY, b"\0")                           # as stock does after a transfer it had begun in between
    r.run(.1)
    r.r.touch(*CHECK, False)
    check(f"taken again after stock was done: {r.done(25) and r.result()}", r.result() == "checked" and r.app("taken") == 0)
    log(r)
    r.run(.5)
    r.link.reply = lambda n, b: b ^ 0x11 if b == 0x55 else b           # a long CHECK
    k = len(r.link.resets)
    r.tap(CHECK)
    r.until(5, lambda: len(r.link.resets) > k, .01)
    r.uc.mem_write(BUSY, b"\0")
    check(f"in the middle: {r.done(25) and r.result()}, {r.lines()}", r.result() == "link taken")
    r.link.reply = None
    check("and the record says so", "LINK TAKEN" in log(r))
    intact(r, len(r.link.resets) // 2)


def other():
    """a loader that isn't the known one: it greets otherwise, or not at all. And the sub CPU's answer to the length is wrong"""
    r = start()
    c, real = r.chip, r.chip.L.sub_byte
    for name, change, why in (("another greeting", lambda n, b: b ^ 0x11 if b == 0x55 else b, "no loader"), ("another length", lambda n, b: b ^ 1 if b == 0xFF else b, "other answer")):
        r.link.reply = change
        r.tap(CHECK)
        r.done(25)
        r.link.reply = None
        check(f"{name}: {r.result()}, {r.lines()}", r.result() == why and r.app("checked") == 0)
        r.shot(name.replace(" ", "_"))
        log(r)
        r.tap(READ)
        check("READ isn't offered", r.app("sure") == 0 and r.app("order") == 0)
    checked(r)
    intact(r, len(r.link.resets) // 2)


def broken():
    """bytes lost or changed on the way to the loader, in the middle of our program; then once more without"""
    r = start()
    checked(r)
    for name, f in (("a byte lost", lambda i, b: None if i == at else b), ("a bit wrong", lambda i, b: b ^ 4 if i == at else b)):
        at = r.link.bytes_in + 1500
        r.link.garble = f
        order(r)
        r.until(8, lambda: r.app("pass") == 1 or r.state() == "done", .02)
        r.link.garble = None
        for _ in range(60):
            r.link.skip(.1)
        check(f"{name}: after the loader's time-out PC {r.chip.info(0):#x}, {r.chip.info(3)} pages erased", r.chip.info(3) == 0)
        r.tap(CHECK)
        check(f"    STOP: {r.done(3) and r.result()}", r.result() in ("stopped", "not sent"))
        if r.chip.info(1):
            print("     the chip ran into a fault, as a real one would, until the reset")
    intact(r, 3)


def away():
    """bytes of the reading lost or changed: the pass doesn't count, the next ones do"""
    r = start()
    checked(r)
    bad = [0]

    def f(n, b):
        bad[0] += 1
        return b ^ 1 if bad[0] == 5000 else b
    r.link.reply = None
    order(r)
    r.until(8, lambda: r.app("pass") == 1, .05)
    while r.chip.info(0) >> 28 != 2:
        r.link.skip(.1)
    r.link.reply = f
    image(r)
    check(f"three passes: {r.app('pass')}", r.app("pass") == 3)
    intact(r, 2)


prepare = lambda: rig.prepare(3)
globals()[WHAT]()
sys.exit(bool(rig.failed))
