"""What the tests of SUB READ and SUB WRITE share: the emulated main CPU with the app, a real sub CPU program in a chip model on its link.
run.py WORK SCENARIO SUBCPU.BIN LIB, with the app's short name in $APP"""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from emu_unicorn import radio
from emu_unicorn.gui import frame
from tools.rza1h import display
from tools.rza1h.fat32 import Fat32
from tools.rza1h.sdhi import open_image

WORK, WHAT, SUB, LIB = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
NAME = os.environ["APP"]                                 # subread, subwrite
T, HERE, OUT = WORK / "test", WORK / {"subread": "test-sub"}.get(NAME, "test-" + NAME), WORK / "ic_cfw_apps/work/out"
sys.path.insert(0, str(HERE))
import sub9700

SNAP, CARD, FLASH = HERE / "main.snap", HERE / "card.img", OUT / "dmr/flash_a.bin"     # DMR RX's program
CHECK, SECOND = (418, 210), (418, 246)                   # READ or WRITE
BUSY, STATUS, WANTED, LAST = 0x204B806E, 0x204B8082, 0x204B806F, 0x204B80B6
STATES = ("idle", "checking", "working", "saving", "done")
RESULTS, ROW = [], [180]                                 # the app's own, and where the launcher has it


def symbols(elf):
    lines = subprocess.run(["arm-none-eabi-nm", str(elf)], capture_output=True, text=True, check=True).stdout.splitlines()
    return {f[-1]: int(f[0], 16) for f in map(str.split, lines) if len(f) == 3}


APP = symbols(OUT / NAME / "obj/module.elf")
failed = []


def check(what, ok, must=False):
    print("ok   " if ok else "WRONG", what, flush=True)
    if not ok:
        failed.append(what)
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
        self.tap((100, ROW[0]))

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


def prepare(apps, files=()):
    """start the radio once with all the apps on the card, and keep that state"""
    CARD.unlink(missing_ok=True)
    img = open_image(str(CARD), 4 << 30)
    fs = Fat32.format(img)
    mods = {f.name: f.read_bytes() for f in (WORK / f"card-{NAME}/IC-9700/MODS").iterdir()}
    for n in ("DMRRX", "TXTEST"):
        mods[n + ".ICM"] = (OUT / {"DMRRX": "dmr", "TXTEST": "txtest"}[n] / "MODS" / (n + ".ICM")).read_bytes()
    for n, b in mods.items():
        fs.write_file("IC-9700/MODS/" + n, b)
    for n, b in dict(files).items():
        fs.write_file(n, b)
    img.flush()
    r = Radio(CARD, eeprom=str(T / "eeprom.bin"))
    r.r.power_on()
    r.r.run(3_000_000_000)
    r.run(4)
    n = int.from_bytes(r.mem(symbols(OUT / "dmr/obj/resident.elf")["ic__sd_count"], 4), "little")
    check(f"DMR RX's program loads all {apps} apps: {n}", n == apps)
    r.r.m.save_snapshot(SNAP)


def exists(fs, path):
    try:
        fs.read_file(path)
        return True
    except (OSError, KeyError, ValueError):
        return False


def start(rom=None, launch=True, wake_it=True, files=(), **link):
    sd = HERE / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    if files:
        img = open_image(str(sd))
        fs = Fat32.open(img)
        for name, data in dict(files).items():
            if exists(fs, name):
                fs.remove(name)
            if data is not None:
                fs.write_file(name, data)
        img.flush()
    r = Radio(sd, snapshot=str(SNAP))
    r.sd = sd
    r.uc.mem_write(0x2047F032, bytes([r.mem(0x2047F032, 1)[0] & ~6]))                 # one band on the screen
    r.rom = rom or Path(SUB).read_bytes()
    r.chip = sub9700.Chip(LIB, r.rom)
    if wake_it:
        wake(r.chip)
    r.link = sub9700.Link(r.r.m, r.chip, **link)
    r.run(.3)
    check(f"stock's own polls reach the real program, and are answered: {len(r.link.frames_in)} / {len(r.link.frames_out)}", len(r.link.frames_out) > 0 or not wake_it)
    if launch:
        r.launch()
        r.shot("start")
        check("the app runs", r.app("on") == 1 and r.app("shown") == 1, True)
    return r
