"""The scenarios of run.sh: SUB READ on the emulated main CPU, with the user's real E sub CPU program in a chip model on its link."""
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import numpy as np
from PIL import Image

from emu_unicorn import radio
from emu_unicorn.gui import frame
from tools.rza1h import display
from tools.rza1h.fat32 import Fat32
from tools.rza1h.sdhi import open_image

WORK, WHAT, SUB, LIB = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
T, HERE, OUT = WORK / "test", WORK / "test-sub", WORK / "ic_cfw_apps/work/out"
sys.path.insert(0, str(HERE))
import sub9700

SNAP, CARD, FLASH = HERE / "main.snap", HERE / "card.img", OUT / "dmr/flash_a.bin"     # DMR RX's program
CHECK, READ = (418, 210), (418, 246)
BUSY, STATUS, WANTED, LAST = 0x204B806E, 0x204B8082, 0x204B806F, 0x204B80B6
STATES = ("idle", "checking", "reading", "saving", "done")
RESULTS = ("fine", "checked", "stopped", "no memory", "no card", "transmits", "link busy", "no loader", "other answer", "not sent", "no stub", "lost", "differs", "not saved")


def symbols(elf):
    lines = subprocess.run(["arm-none-eabi-nm", str(elf)], capture_output=True, text=True, check=True).stdout.splitlines()
    return {f[-1]: int(f[0], 16) for f in map(str.split, lines) if len(f) == 3}


APP = symbols(OUT / "subread/obj/module.elf")
wrong = False


def check(what, ok, must=False):
    global wrong
    print("ok   " if ok else "WRONG", what, flush=True)
    wrong |= not ok
    if must and not ok:
        sys.exit(1)


class Radio:
    def __init__(self, sd=None, **kw):
        self.r = radio.open(str(FLASH), "ic9700", sd=sd and str(sd), **kw)
        self.b, self.uc = self.r.m.bus, self.r.m.uc

    def now(self):
        return self.b.ticks / 32e6

    def run(self, s):
        self.r.run_for(s)

    def mem(self, at, n):
        return bytes(self.uc.mem_read(at, n))

    def app(self, name):
        return int.from_bytes(self.mem(APP[name], 4), "little")

    def state(self):
        return STATES[self.app("state")]

    def result(self):
        return RESULTS[self.app("result")]

    def lines(self):
        return [self.mem(APP["lines"] + 36 * i, 29).decode(errors="replace").rstrip() for i in range(5)]

    def tap(self, at):
        self.r.touch(*at, True)
        self.run(.12)
        self.r.touch(*at, False)
        self.run(.2)

    def launch(self):
        self.r.key("QUICK", True)
        self.run(1.2)
        self.r.key("QUICK", False)
        self.run(.3)
        self.shot("launcher")
        self.tap((100, 180))

    def shot(self, name):
        img = display.overlay(frame(self.r.m), self.b._get, lambda a, n: self.mem(a, n))
        Image.fromarray(np.array(img)).save(HERE / f"{WHAT}_{name}.png")

    def until(self, seconds, what, step=.05):
        end = self.now() + seconds
        while self.now() < end:
            if what():
                return True
            self.run(step)
        return what()

    def done(self, seconds=8):
        ok = self.until(seconds, lambda: self.state() == "done" and not self.app("order"))
        self.run(.15)                                    # the screen too
        return ok


def wake(chip):
    """what the main CPU did at switch-on, before the snapshot: FB 01 FE, and the answer fetched"""
    chip.pin(1, 2, 0)
    t = 48000 * 200
    chip.run(t)
    chip.pin(1, 6, 0)
    while chip.out(1, 7):
        t += 48
        chip.run(t)
    for b in b"\xfb\x01\xfe":
        t += 192
        chip.run(t)
        chip.byte(b)
    chip.run(t := t + 192)
    chip.pin(1, 6, 1)
    while chip.out(1, 4):
        t += 480
        chip.run(t)
    chip.pin(1, 5, 0)
    chip.run(t := t + 2400)
    b = 0
    while b != 0xFE:
        t += 192
        chip.run(t)
        b = chip.byte(255)
    chip.run(t := t + 192)
    chip.pin(1, 5, 1)


def start(rom=None, launch=True, files=(), full=None, **link):
    sd = HERE / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    if files:
        img = open_image(str(sd))
        fs = Fat32.open(img)
        for name in files:
            fs.write_file(name, b"already here")
        img.flush()
    r = Radio(sd, snapshot=str(SNAP))
    r.sd = sd
    r.uc.mem_write(0x2047F032, bytes([r.mem(0x2047F032, 1)[0] & ~6]))                 # one band on the screen
    r.rom = rom or Path(SUB).read_bytes()
    r.chip = sub9700.Chip(LIB, r.rom)
    wake(r.chip)
    r.link = sub9700.Link(r.r.m, r.chip, **link)
    r.run(.3)
    check(f"stock's own polls reach the real program, and are answered: {len(r.link.frames_in)} / {len(r.link.frames_out)}", len(r.link.frames_out) > 0)
    if launch:
        r.launch()
        r.shot("start")
        check("the app runs", r.app("on") == 1 and r.app("shown") == 1, True)
    return r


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


def exists(fs, path):
    try:
        fs.read_file(path)
        return True
    except (OSError, KeyError, ValueError):
        return False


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


def prepare():
    CARD.unlink(missing_ok=True)
    img = open_image(str(CARD), 4 << 30)
    fs = Fat32.format(img)
    mods = {f.name: f.read_bytes() for f in (WORK / "card-subread/IC-9700/MODS").iterdir()}
    for n in ("DMRRX", "TXTEST"):
        mods[n + ".ICM"] = (OUT / {"DMRRX": "dmr", "TXTEST": "txtest"}[n] / "MODS" / (n + ".ICM")).read_bytes()
    for n, b in mods.items():
        fs.write_file("IC-9700/MODS/" + n, b)
    img.flush()
    r = Radio(CARD, eeprom=str(T / "eeprom.bin"))
    r.r.power_on()
    r.r.run(3_000_000_000)
    r.run(4)
    n = int.from_bytes(r.mem(symbols(OUT / "dmr/obj/resident.elf")["ic__sd_count"], 4), "little")
    check(f"DMR RX's program loads all three apps: {n}", n == 3)
    r.r.m.save_snapshot(SNAP)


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
    r = start(bytes(rom), files=("IC-9700/SUBCPU1.BIN",))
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
    r = start(files=[f"IC-9700/SUBCPU{i}.BIN" for i in range(1, 10)])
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


def other():
    """a loader that isn't the known one: it greets otherwise, or not at all. And the sub CPU's answer to the length is wrong"""
    r = start()
    c, real = r.chip, r.chip.L.sub_byte
    for name, change, why in (("another greeting", lambda n, b: b ^ 0x11 if b == 0x55 else b, "no loader"), ("another length", lambda n, b: b ^ 1 if b == 0xFF else b, "other answer")):
        r.link.reply = change
        r.tap(CHECK)
        r.done()
        r.link.reply = None
        check(f"{name}: {r.result()}, {r.lines()}", r.result() == why and r.app("checked") == 0)
        r.tap(READ)
        check("READ isn't offered", r.app("sure") == 0 and r.app("order") == 0)
    checked(r)
    intact(r, 3)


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


globals()[WHAT]()
sys.exit(wrong)
