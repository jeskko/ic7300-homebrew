"""The scenarios of run.sh. Radio numbers are never printed; the screenshots in WORK/test do show them."""
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from emu_unicorn import radio
from emu_unicorn.gui import frame
from tools.rza1h import display
from tools.rza1h.fat32 import Fat32
from tools.rza1h.sdhi import open_image

WORK, WHAT = Path(sys.argv[1]), sys.argv[2]
T, OUT = WORK / "test", WORK / "ic_cfw_apps/work/out/dmr"
STOCK, EEPROM, SNAP, CARD = T / "9700J150.flash.bin", T / "eeprom.bin", T / "main.snap", T / "card.img"
RATE, TWO_BANDS = 48000, 0x2047F032
HOOK_CALL, STOCK_CALL = 0x20005CF0, 0xEB03854D         # bl 0x200e722c
STATES = ("none", "idle", "csbk", "data", "header", "voice", "end")


def symbols(elf):
    lines = subprocess.run(["arm-none-eabi-nm", "-S", str(OUT / "obj" / elf)], capture_output=True, text=True, check=True).stdout.splitlines()
    return {f[-1]: (int(f[0], 16), int(f[1], 16) if len(f) == 4 else 0) for f in map(str.split, lines) if len(f) >= 3}


SDK, APP = (symbols("resident.elf"), symbols("module.elf")) if WHAT != "prepare" or OUT.exists() else ({}, {})


def u32(r, at):
    return struct.unpack("<I", bytes(r.m.uc.mem_read(at, 4)))[0]


def app(r, name):
    return u32(r, APP[name][0])


def log(r):
    at = SDK["ic__log"][0]
    return bytes(r.m.uc.mem_read(at + 8, min(u32(r, at + 4), 2048))).decode("latin1")


def view(r):
    """struct view of main.c, without the numbers of radios"""
    at, size = APP["views"]
    d = bytes(r.m.uc.mem_read(at + (app(r, "gen") & 1) * (size // 2), size // 2))
    v = dict(zip("hz sync0 sync1 peak0 peak1 word load lost colour type offset deviation error".split(), struct.unpack_from("<8I5i", d)))
    for i in (0, 1):
        state, ok, group, _, target = struct.unpack_from("<4BI", d, 52 + 16 * i)
        v[f"slot{i + 1}"] = STATES[state]
        v[f"group{i + 1}"] = target if ok and group else None
    return v


def shot(r, name):
    img = display.overlay(frame(r.m), r.m.bus._get, lambda a, n: bytes(r.m.uc.mem_read(a, n)))
    Image.fromarray(np.array(img)).save(T / f"{name}.png")


def key(r, name, hold, after=0.3):
    r.key(name, True)
    r.run_for(hold)
    r.key(name, False)
    r.run_for(after)


def tap(r, x, y):
    r.touch(x, y, True)
    r.run_for(0.12)
    r.touch(x, y, False)
    r.run_for(0.3)


def choose(r):
    """QUICK held, then the first row"""
    key(r, "QUICK", 1.2)
    tap(r, 100, 55)


def recording():
    w = wave.open(str(T / "if.wav"))
    assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (RATE, 2, 2), "48 kHz, 2 channels, 16 bit"
    return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2)


def feed(r, x):
    """columns 0 and 1 into words 0 and 1 of DX_IF (SSIF3), over and over"""
    raw, at = (x.astype("<i4") << 16).astype("<i4").tobytes(), [0]

    def source(frames):
        raise NotImplementedError

    def words(frames):
        n, o = 8 * frames, at[0] % len(raw)
        at[0] += n
        d = raw[o:o + n]
        return d + raw[:n - len(d)]
    source.raw = words
    r.m.bus.ssif.sources[3] = source


def dualwatch(r, on):
    b = r.m.uc.mem_read(TWO_BANDS, 1)[0]
    r.m.uc.mem_write(TWO_BANDS, bytes([b | 4 if on else b & ~6]))


def running(x, dual=False):
    sd = T / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    r = radio.open(str(OUT / "flash_a.bin"), "ic9700", sd=str(sd), snapshot=str(SNAP))
    if not dual:
        dualwatch(r, False)
    feed(r, x)
    choose(r)
    return r, sd


def check(what, ok):
    print("ok   " if ok else "WRONG", what)
    global wrong
    wrong |= not ok


def received(v, word):
    print("    ", v)
    check(f"the signal is found in word {word}", v["word"] == word and v[f"sync{word}"] > 50 and v[f"sync{1 - word}"] == 0)
    check("colour code, repeater, deviation, error", v["colour"] >= 0 and v["type"] == 0 and 1800 < v["deviation"] < 2100 and v["error"] < 25)
    check("nothing lost, load under 25 %", v["lost"] == 0 and 0 < v["load"] < 25)


def prepare():
    sys.path.insert(0, str(WORK / "ic_cfw_apps"))
    stock = (WORK / "ic_cfw_apps/work/firmware/9700J150.plain.dat").read_bytes()
    n = struct.unpack_from("<I", stock, 0x1C)[0]
    STOCK.write_bytes(stock[0x38:0x38 + n].ljust(1 << 24, b"\xff"))
    if not EEPROM.exists():
        r = radio.open(str(STOCK), "ic9700")
        r.power_on()
        r.run(5_000_000_000)
        EEPROM.write_bytes(r.eeprom_image())
    CARD.unlink(missing_ok=True)
    img = open_image(str(CARD), 4 << 30)             # smaller ones are not FAT32 for the radio
    fs = Fat32.format(img)
    for f in sorted((OUT / "MODS").iterdir()):
        fs.write_file("IC-9700/MODS/" + f.name, f.read_bytes())
    img.flush()
    r = radio.open(str(OUT / "flash_a.bin"), "ic9700", eeprom=str(EEPROM), sd=str(CARD))
    r.power_on()
    r.run(3_000_000_000)
    r.run_for(4)
    check("the modified firmware starts and lists the app", u32(r, SDK["ic__sd_count"][0]) == 1)
    r.m.save_snapshot(SNAP)


def receive():
    r, _ = running(recording())
    r.run_for(6)
    shot(r, "receive")
    r.run_for(12)
    received(view(r), 0)


def swapped():
    r, _ = running(recording()[:, ::-1])
    r.run_for(6)
    received(view(r), 1)


def record():
    x = recording()
    r, sd = running(x)
    r.run_for(2)
    tap(r, 430, 258)
    for _ in range(20):
        r.run_for(1)
        if app(r, "dump_state") > 2:
            break
    r.run_for(2)
    check("written, and reception goes on", app(r, "dump_state") == 3 and view(r)["lost"] == 0 and view(r)["sync0"] > 50)
    fs = Fat32(open_image(str(sd)), 8192)
    name = [e[0] for e in fs.listdir("IC-9700") if e[0].startswith("IF")][0]
    d = np.frombuffer(fs.read_file("IC-9700/" + name), "<i2").reshape(-1, 2)
    near = np.flatnonzero((x[:-len(d), 0] == d[0, 0]) & (x[:-len(d), 1] == d[0, 1]))
    check("4 s on the card, the same as what went in", len(d) == 4 * RATE and any((x[i:i + len(d)] == d).all() for i in near))


def screen():
    r, _ = running(recording(), dual=True)
    r.run_for(5)
    check("hidden while two bands are shown, and says why", "launcher.band_hidden" in log(r) and not app(r, "shown"))
    dualwatch(r, False)
    r.run_for(1)
    n = view(r)["sync0"]
    check("shown with dualwatch off", app(r, "shown") == 1 and n > 50)
    hz = view(r)["hz"]
    r.turn("MAIN", 20)
    r.run_for(1.5)
    check("tuning works and starts the counters again", view(r)["hz"] != hz and 0 < view(r)["sync0"] < n)
    choose(r)
    r.run_for(0.5)
    w = app(r, "wr")
    r.run_for(0.5)
    check("chosen again: off, nothing is copied any more", not app(r, "on") and not app(r, "shown") and app(r, "wr") == w)
    choose(r)
    r.run_for(2)
    check("and on again", app(r, "on") == 1 and view(r)["sync0"] > 0)


def ours_on_side_b(card):
    """Stock on side A, ours on side B, as an update from stock leaves them; then switched off, and POWER held at switch-on."""
    flash, mod = bytearray(STOCK.read_bytes()), (OUT / "flash_a.bin").read_bytes()
    flash[0x800000:0xFF0000] = mod[0x10000:0x800000]
    flash[0xFF0000:0xFF0010] = flash[0x4F00:0x4F10]
    r = radio.open(bytes(flash), "ic9700", eeprom=str(EEPROM), sd=card)
    r.power_on()
    r.run(3_000_000_000)
    r.run_for(2)
    check("side B starts: ours", runs(r) == "ours, side B")
    r.power(True)
    r.run_for(2.5)
    r.power(False)
    r.run_for(4)
    check("switched off", r.is_off() is True)
    r.m.after_reset.append(lambda m: setattr(m, "standby_press", (None,)))
    r.power(True)
    r.run_for(8)
    r.power(False)
    r.run_for(3)
    return r, flash


def runs(r):
    stock = struct.unpack_from("<I", bytes(r.m.uc.mem_read(HOOK_CALL, 4)))[0] == STOCK_CALL
    return ("stock" if stock else "ours") + ", side " + "BA"[r.m.uc.mem_read(0x204107F1, 1)[0]]


def untouched(r, flash):
    return bytes(r.m.uc.mem_read(0x18010000, 0x7F0000)) == bytes(flash[0x10000:0x800000])


def sides():
    sd = T / "card_sides.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    r, flash = ours_on_side_b(str(sd))
    r.run(3_000_000_000)
    check("POWER held at switch-on: restarted by itself, stock from side A", runs(r) == "stock, side A" and not r.is_off())
    check("side A was not touched", untouched(r, flash))


def sides_nocard():
    """Without a card the restart waits up to a minute for a place to write its log; the switch itself is made at once."""
    r, flash = ours_on_side_b(None)
    check("no card: switched, not restarted yet", bytes(r.m.uc.mem_read(0x18FF0000, 16)) == b"\xff" * 16 and runs(r) == "ours, side B")
    check("side A was not touched", untouched(r, flash))
    r = radio.open(r.flash_image(), "ic9700", eeprom=str(EEPROM))
    r.power_on()
    r.run(3_000_000_000)
    check("power cut and back: stock from side A", runs(r) == "stock, side A" and not r.is_off())


def nocard():
    r = radio.open(str(OUT / "flash_a.bin"), "ic9700", eeprom=str(EEPROM))
    r.power_on()
    r.run(3_000_000_000)
    r.run_for(2)
    shot(r, "nocard")
    a = np.array(Image.open(T / "nocard.png").convert("L"))
    check("without a card: the normal main screen, no app", not r.is_off() and (a > 60).mean() > 0.05 and u32(r, SDK["ic__sd_count"][0]) == 0)


wrong = False
globals()[WHAT]()
sys.exit(1 if wrong else 0)
