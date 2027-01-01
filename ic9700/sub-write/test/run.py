"""The scenarios of run.sh: SUB WRITE on the emulated main CPU, with the real E loader in a chip model whose program was wiped."""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import rig
import sub9700
from rig import BUSY, CARD, CHECK, HERE, LIB, STATUS, SUB, WHAT, Radio, check, start
from rig import SECOND as WRITE

rig.RESULTS[:] = ("fine", "checked", "stopped", "no memory", "no file", "bad file", "transmits", "link busy", "it runs", "no loader", "other answer", "not sent", "not erased",
                  "other loader", "page wrong", "sum wrong", "end wrong", "no start", "link taken")
rig.ROW[0] = 56 + 62 * 3
NAME = "IC-9700/SUBWRITE.BIN"
E = Path(SUB).read_bytes()
FILE = (HERE / "SUBWRITE.BIN").read_bytes()
WANT = FILE[32 + 1288:-4]
WIPED = E[:0x2000] + b"\xff" * 0x6000


def prepare():
    rig.prepare(4, {NAME: FILE})


def wiped(rom=WIPED, **kw):
    return start(rom, wake_it=False, **kw)


def checked(r):
    r.tap(CHECK)
    check(f"CHECK: {r.done() and r.result()}, {r.lines()}", r.state() == "done" and r.result() == "checked" and r.app("checked") == 1, True)
    check("nothing erased or written by it", r.chip.flash() == r.rom)


def order(r):
    r.tap(WRITE)
    check("asks first", r.app("sure") == 1 and r.app("order") == 0, True)
    r.tap(WRITE)


def loader_same(r):
    check("the loader is untouched", r.chip.flash()[:0x2000] == r.rom[:0x2000])


def ends(r, why, seconds=8):
    """it ends with this reason, nothing valid in the chip, which waits again: WRITE is offered once more"""
    check(f"    {r.done(seconds) and r.result()}, {r.lines()}", r.state() == "done" and r.result() in (why if isinstance(why, tuple) else (why,)))
    loader_same(r)
    check("    last word blank, WRITE offered again", r.chip.flash()[0x7FFC:] == b"\xff" * 4 and r.app("checked") == 1)


def written(r):
    t = r.now()
    order(r)
    check(f"WRITE: {r.done(90) and r.result()}, {r.lines()}", r.state() == "done" and r.result() == "fine")
    r.shot("done")
    c = r.chip
    check(f"flash as in the file, {r.now() - t:.1f} s", c.flash() == WANT)
    loader_same(r)
    check(f"chip model: no fault, no unknown address ({c.info(1)}, {c.info(2):#x}); TX pins never asked for: {c.info(7):#06x}", not c.info(1) and not c.info(2) and not c.info(7) & 1)
    l = r.link
    n, m = len(l.frames_in), len(l.frames_out)
    r.uc.mem_write(STATUS, bytes(52))
    r.run(1.5)
    check(f"stock talks with the new program: {len(l.frames_in) - n} frames out, {len(l.frames_out) - m} in, link state {r.mem(BUSY, 1)[0]}", len(l.frames_out) > m and r.mem(BUSY, 1)[0] in (0, 1, 2))
    got = b"".join(l.frames_out)
    check("which reports 210J00", b"210J00" in got)
    check("WRITE isn't offered any more", r.app("checked") == 0)


def whole():
    """wiped while the radio was on"""
    r = wiped()
    r.tap(WRITE)
    check("WRITE does nothing before CHECK", r.app("order") == 0 and r.app("sure") == 0)
    checked(r)
    r.shot("checked")
    written(r)
    r.tap(CHECK)
    check(f"CHECK now: {r.done() and r.result()}, {r.lines()}", r.result() == "it runs")


def boot(rom, name):
    """the radio switched on with this in the sub CPU"""
    sd = HERE / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    r = Radio(sd, eeprom=str(rig.T / "eeprom.bin"))
    r.rom, r.chip = rom, sub9700.Chip(LIB, rom)
    r.link = sub9700.Link(r.r.m, r.chip)
    r.r.power_on()
    r.r.run(3_000_000_000)
    r.run(4)
    print(f"     {name}: version read at switch-on {r.mem(0x204799DC, 8)}, {r.mem(0x204799E4, 8)}")
    r.shot(name)
    r.uc.mem_write(0x2047F032, bytes([r.mem(0x2047F032, 1)[0] & ~6]))
    r.run(.3)
    return r


def cold():
    """the radio switched on with a wiped sub CPU"""
    r = boot(WIPED, "wiped")
    check("stock has no version from it", b"2.10-J00" not in r.mem(0x204799DC, 8))
    r.launch()
    check("the app runs", r.app("on") == 1 and r.app("shown") == 1, True)
    checked(r)
    written(r)


def after():
    """the radio switched on with the file's contents in the sub CPU"""
    r = boot(WANT, "after")
    check("stock reads the version it asks for", r.mem(0x204799DC, 8) == b"2.10-J00")
    r.launch()
    r.tap(CHECK)
    check(f"CHECK: {r.done() and r.result()}, {r.lines()}", r.result() == "it runs")


def healthy():
    """a sub CPU whose program runs, E's and J's: never written to, not even past the buttons"""
    for rom in (E, WANT):
        r = start(rom)
        r.tap(CHECK)
        check(f"CHECK: {r.done() and r.result()}, {r.lines()}", r.result() == "it runs" and r.app("checked") == 0)
        r.shot("healthy")
        r.tap(WRITE)
        check("WRITE isn't offered", r.app("sure") == 0 and r.app("order") == 0)
        r.uc.mem_write(rig.APP["order"], struct.pack("<I", 2))
        r.run(.1)
        check(f"ordered all the same: {r.done() and r.result()}", r.result() == "it runs")
        check("flash unchanged", r.chip.flash() == rom)
        n = len(r.link.frames_out)
        r.run(1)
        check("stock has its link back", len(r.link.frames_out) > n)


def stop():
    """STOP while Icom's program is sent and while pages are written, the app closed (the launcher is opened at once, it takes 1.7 s); what is half written is taken again"""
    r = wiped()
    checked(r)
    for name, ready in (("sending the RAM program", lambda: r.link.bytes_in > n + 600), ("writing", lambda: r.app("at") > 3000), ("closed", lambda: r.app("order") == 2)):
        n = r.link.bytes_in
        order(r)
        check(name, r.until(30, ready, .005))
        if name == "closed":
            r.launch()
            check(f"    {r.done() and r.result()} at byte {r.app('at')}", r.result() == "stopped" and r.app("on") == 0)
            r.launch()
        else:
            r.tap(CHECK)
            check(f"    {r.done() and r.result()}, {r.lines()}", r.result() == "stopped")
        loader_same(r)
        check("    last word blank", r.chip.flash()[0x7FFC:] == b"\xff" * 4)
        if not r.app("checked"):
            r.tap(CHECK)
            check(f"    CHECK again: {r.done() and r.result()}", r.result() == "checked")
    written(r)


def bent():
    """a wrong bit or a lost byte on the way: in the RAM program, in a page, in an answer; then all once more without"""
    r = wiped()
    checked(r)
    hit = [0]
    for name, skip, f in (("a bit wrong in the RAM program", 700, lambda b: b ^ 4), ("a bit wrong in a page", 4000, lambda b: b ^ 0x20), ("a byte lost in a page", 4100, lambda b: None)):
        def garble(i, b):
            hit[0] += 1
            return f(b) if hit[0] == skip else b
        hit[0] = 0
        r.link.garble = garble
        order(r)
        print(name)
        ends(r, ("other loader", "page wrong", "not sent", "not erased"), 30)
        r.link.garble = None
    print("an answer wrong")
    order(r)
    r.until(30, lambda: r.app("at") > 2000, .005)
    r.link.reply = lambda n, b: b ^ 1
    ends(r, "page wrong")
    r.link.reply = None
    written(r)


def other():
    """a wiped sub CPU with a loader that differs in one byte: nothing is written. And one without a loader"""
    rom = bytearray(WIPED)
    rom[0x1700] = 0x55
    r = wiped(bytes(rom))
    checked(r)
    order(r)
    ends(r, "other loader", 30)
    check("no page written", r.chip.flash() == r.rom)
    r = wiped(b"\xff" * 32768)
    r.tap(CHECK)
    check(f"no loader: {r.done(20) and r.result()}, {r.lines()}", r.result() in ("no loader", "link busy") and r.app("checked") == 0)


def card():
    """files that aren't right: the sub CPU isn't touched"""
    def crc(d):
        return d[:-4] + struct.pack("<I", zlib.crc32(d[:-4]))
    bad = bytearray(FILE)
    bad[20000] ^= 1
    ram = bytearray(FILE)
    ram[500] ^= 1
    for name, data, why in (("none", None, "no file"), ("one bit wrong", bytes(bad), "bad file"), ("too short", FILE[:-1], "bad file"), ("too long", FILE + b"\0", "bad file"),
                            ("empty", b"", "bad file"), ("another RAM program", crc(bytes(ram)), "bad file"), ("version E", crc(FILE.replace(b"2.10-J00", b"2.10-E00")), "bad file"),
                            ("last word blank", crc(FILE[:-8] + b"\xff" * 8), "bad file")):
        r = wiped(files={NAME: data})
        r.tap(CHECK)
        check(f"{name}: {r.done() and r.result()}, {r.lines()[1:4]}", r.result() == why and r.app("checked") == 0 and not r.link.resets)


def onair():
    """the radio transmits: refused before, stopped within"""
    r = wiped()
    word = r.mem(0x204B709C, 4)
    on = struct.pack("<I", struct.unpack("<I", word)[0] | 0x800010)
    r.uc.mem_write(0x204B709C, on)
    r.tap(CHECK)
    check(f"CHECK on the air: {r.done() and r.result()}", r.result() == "transmits" and not r.link.resets)
    r.uc.mem_write(0x204B709C, word)
    checked(r)
    order(r)
    r.until(30, lambda: r.app("at") > 3000, .005)
    r.uc.mem_write(0x204B709C, on)
    t = r.now()
    ends(r, "transmits")
    print(f"     the chip is reset {r.link.resets[-1][0] - t:.2f} s later")
    r.uc.mem_write(0x204B709C, word)
    written(r)


globals()[WHAT]()
sys.exit(bool(rig.failed))
