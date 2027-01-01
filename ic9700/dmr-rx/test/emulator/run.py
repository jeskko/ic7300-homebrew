"""The scenarios of run.sh. Radio numbers are never printed; the screenshots in WORK/test do show them."""
import mmap
import re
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


RULES = "mute = 0".ljust(60)                            # a place on the card for the rules of a scenario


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
    v = dict(zip("hz sync0 sync1 peak0 peak1 word load lost speech gaps colour type offset deviation error".split(), struct.unpack_from("<10I5i", d)))
    for i in (0, 1):
        state, ok, group, _, target = struct.unpack_from("<4BI", d, 60 + 16 * i)
        v[f"slot{i + 1}"] = STATES[state]
        v[f"group{i + 1}"] = target if ok and group else None
    return v


def shot(r, name):
    img = display.overlay(frame(r.m), r.m.bus._get, lambda a, n: bytes(r.m.uc.mem_read(a, n)))
    Image.fromarray(np.array(img)).save(T / f"{name}.png")


def steady(r, name):
    """The two slot lines just after each of 8 updates: the fewest lit points, and the most."""
    lit = []
    for _ in range(8):
        g = app(r, "gen")
        while app(r, "gen") == g:
            r.run_for(0.001)
        for _ in range(12):
            r.run_for(0.001)
            shot(r, name)
            lit.append(int((np.array(Image.open(T / f"{name}.png").convert("L"))[174:208, :390] > 90).sum()))
    return min(lit), max(lit)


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


def running(x, dual=False, rules=None):
    sd = T / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    if rules:
        with open(sd, "r+b") as f, mmap.mmap(f.fileno(), 64 << 20) as m:
            at = m.find(RULES.encode())
            m[at:at + 60] = rules.ljust(60).encode()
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
    import dmr_lists
    said = subprocess.run([T / "dmr", T / "if.wav"], env={"SHOW_ID": "1"}, capture_output=True, text=True, check=True).stdout
    group, source = map(int, re.search(r"group (\d+) from (\d+)", said).groups())
    users = [(n, f"X{n}", "Other", "Town") for n in range(1000001, 7000001, 997)] + [(source, "OH0TEST", "Testi", "Kylä")]
    fs.write_file("IC-9700/DMR/USERS.BIN", dmr_lists.users_bin(users))
    fs.write_file("IC-9700/DMR/GROUPS.CSV", f"9,Local\n{group},General\n".encode())
    fs.write_file("IC-9700/DMR/REPEATER.TXT", f"[OH0FAR Too far]\nrx = 145.0125\n[OH0CCX Other code]\nrx = 145.0\ncc = 9\n[OH0RPT Mäki]\nrx = 145.0000\ngroup = {group} Own name\n{RULES}\n".encode())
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


def spoken(path):
    return np.frombuffer(Path(path).read_bytes()[44:], "<i2").astype(float)


def levels(x, n):
    return np.log10(x[:len(x) // n * n].reshape(-1, n).std(1) + 30)


def alike(x, ref):
    """best correlation of the 20 ms levels of x (8 kHz) with a stretch of ref, and the gain there in dB"""
    a = levels(x, 160)
    best = (-1, 0)
    for shift in range(0, 160, 40):
        b = levels(ref[shift:], 160)
        for i in range(len(b) - len(a) + 1):
            best = max(best, (np.corrcoef(a, b[i:i + len(a)])[0, 1], 20 * (a - b[i:i + len(a)]).mean()))
    return best


def speaker(r):
    """what the radio tells the FPGA: the player's sound to the speaker, MAIN and SUB"""
    return [u32(r, 0x04000000 + a) >> 27 & 1 for a in (0x684, 0x6C4)]


def voice():
    x = recording() * [1, 0]                             # the second word is silent on a radio with one band on the screen
    r, _ = running(x[:int(14.3 * RATE)])
    r.run_for(2)
    check("speech: switched to the player's sound", app(r, "talking") == 1 and speaker(r) == [1, 1])
    gaps, blocks, missed = (app(r, n) for n in ("dmr_gaps", "dmr_played", "missed"))
    r.run_for(6)
    s = np.array(r.m.bus.ssif.sinks[3][-int(5.5 * RATE):]) >> 8
    n = app(r, "dmr_played") - blocks
    check(f"played without gaps ({n} blocks of 0.75 ms in 6 s)", app(r, "dmr_gaps") == gaps and 7950 <= n <= 8050)
    v = view(r)
    check(f"nothing lost, load {v['load']} + {v['speech']} %", app(r, "missed") == missed and v["load"] + v["speech"] < 8)
    phase = int(np.argmax([np.abs(s[k::3, 0]).sum() for k in range(3)]))
    y = s[phase::3]
    check("both channels the same", (y[:, 0] == y[:, 1]).all())
    c, g = max(alike(y[k::2, 0].astype(float)[:40000], spoken(T / "voice_2.wav")) for k in (0, 1))
    check(f"the same speech as on the PC (levels: correlation {c:.3f}, {g:+.1f} dB)", c > 0.95 and abs(g) < 1.5)
    low, high = steady(r, "voice")
    check(f"the screen doesn't flicker ({low} to {high} points lit)", low > 0.8 * high > 400)
    tap(r, 437, 230)                                     # AUTO -> S1: nobody talks there
    r.run_for(1)
    quiet = not np.array(r.m.bus.ssif.sinks[3][-RATE // 2:]).any()
    check("button to slot 1: silence instead of the buzz", app(r, "choice") == 1 and app(r, "talking") == 0 and speaker(r) == [1, 1] and quiet)
    tap(r, 437, 230)
    r.run_for(1)
    check("slot 2: speaks again", app(r, "choice") == 2 and app(r, "talking") == 1 and speaker(r) == [1, 1])
    tap(r, 437, 230)
    r.run_for(1)
    check("OFF: the radio's own sound", app(r, "choice") == 3 and app(r, "talking") == 0 and speaker(r) == [0, 0])
    tap(r, 437, 230)
    r.run_for(1)
    check("AUTO: speaks again", app(r, "choice") == 0 and app(r, "talking") == 1 and speaker(r) == [1, 1])
    feed(r, x * 0)
    r.run_for(1.5)
    check("end of the signal: speaker given back", app(r, "talking") == 0 and speaker(r) == [0, 0])
    feed(r, x[:int(14.3 * RATE)])
    r.run_for(3)
    talked = app(r, "talking")
    choose(r)
    r.run_for(0.5)
    check("app stopped while speaking: speaker given back", talked == 1 and speaker(r) == [0, 0])


def text(r, n):
    at, size = APP["lines"]
    return bytes(r.m.uc.mem_read(at + n * (size // 7), 65)).decode().rstrip()


def names():
    r, sd = running(recording() * [1, 0])
    r.run_for(7)
    shot(r, "names")
    check("repeater: " + text(r, 0), text(r, 0) == "CC 1  OH0RPT Maki")
    check("slot 2: " + text(r, 2), text(r, 2) == "S2 OH0TEST Testi > Own name")
    heard = text(r, 3)
    check("heard: who, where, group", re.fullmatch(r"\d\d:\d\d S2 \d+S \d+ OH0TEST Testi, Kyla > TG \d+ Own name", heard) is not None)
    check("speech goes on without gaps", app(r, "talking") == 1 and app(r, "dmr_gaps") == 0 and view(r)["lost"] == 0)
    r.turn("MAIN", 20)
    r.run_for(2)
    check("another frequency: no repeater, the general name", text(r, 0).startswith("DMR 145.") and text(r, 2) == "S2 OH0TEST Testi > General")


LOW, HIGH = 101, 296                                     # Hz, the two talkers of two_calls()


def two_calls():
    """slot 2: group 9 from 0.5 to 7.5 s, a low tone; slot 1: group 244 from 2.5 to 5.5 s, a high one"""
    import dmr_signal
    x = dmr_signal.repeater(9, [(2, .5, 7.5, 9, 1111111, 90), (1, 2.5, 5.5, 244, 2222222, 20)])
    return np.column_stack((x, 0 * x)).round().astype("<i2")


def heard(r):
    """the tone on the speaker in the last 0.3 s, Hz; 0 = silence"""
    s = (np.array(r.m.bus.ssif.sinks[3][-int(.3 * RATE):]) >> 8)[:, 0].astype(float)
    y = max((s[k::3] for k in range(3)), key=lambda y: np.abs(y).sum())
    if y.std() < 50:
        return 0
    c = np.correlate(y, y, "full")[len(y) - 1:]
    return round(16000 / (40 + np.argmax(c[40:400])))


def near(a, b):
    return abs(a - b) < 8


def colour(r, n):
    at, size = APP["lines"]
    return u32(r, at + n * (size // 7) + 68) & 0xFFFFFF


def priority():
    x = two_calls()
    r, _ = running(x, rules="play = 244 Finland, ts2:9")
    r.run_for(2)
    feed(r, x)                                           # from its start
    r.run_for(2)
    check("the less important call alone: heard", near(heard(r), LOW))
    r.run_for(1.5)
    a = heard(r)
    r.run_for(1)
    check("the more important one cuts in, and stays", near(a, HIGH) and near(heard(r), HIGH))
    shot(r, "priority")
    check("both in orange", colour(r, 1) == colour(r, 2) == 0xEE6508)
    r.run_for(2.2)
    check("after it: back to the other", near(heard(r), LOW) and app(r, "dmr_gaps") == 0)
    tap(r, 437, 202)
    check("HOLD takes the group that is heard", app(r, "held") == 1 and u32(r, APP["held"][0] + 12) == 9)
    feed(r, x)
    r.run_for(4)
    check("held: the more important one doesn't cut in", near(heard(r), LOW) and colour(r, 1) == 0xFFFFFF)
    shot(r, "hold")
    tap(r, 437, 202)
    r.run_for(.7)
    check("HOLD again: let go, the more important one cuts in", app(r, "held") == 0 and near(heard(r), HIGH))
    tap(r, 437, 202)
    r.turn("MAIN", 20)
    r.run_for(1)
    check("another frequency lets go", app(r, "held") == 0)


def filtered():
    x = two_calls()
    r, _ = running(x, rules="mute = ts2:9")
    r.run_for(2)
    feed(r, x)
    r.run_for(2)
    check("a muted group: silence, its line in white", heard(r) == 0 and speaker(r) == [1, 1] and colour(r, 2) == 0xFFFFFF and text(r, 2) == "S2 1111111 > Local")
    shot(r, "filtered")
    r.run_for(2)
    check("another group: heard", near(heard(r), HIGH))
    r.run_for(2.5)
    check("after it: silence again", heard(r) == 0)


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


def touch():
    """The full spectrum scope lies under the app: a tap on it tunes, and its buttons are under ours."""
    r, _ = running(recording())
    hz = lambda: u32(r, 0x2041063C)                     # the radio's own, also while the app is off
    places = {"HOLD": (437, 202), "VOICE": (437, 230), "RECORD": (437, 258), "text": (100, 200), "scope button": (150, 258)}

    def moved(x, y):
        """two taps (the first may only enlarge the scope): did the frequency change?"""
        was = hz()
        tap(r, x, y)
        tap(r, x, y)
        r.run_for(0.3)
        return hz() != was
    key(r, "M.SCOPE", 1.3, 2)
    shot(r, "touch")
    start = hz()
    title_and_keys = lambda: np.concatenate([(a := np.array(frame(r.m)))[154:164], a[244:270]])      # the radio's own layer
    for name, at in places.items():
        was = title_and_keys()
        check(f"{name}: the radio does not tune", not moved(*at))
        check(f"{name}: nothing else changes under the app", (title_and_keys() == was).all())
    check("the app's buttons work", app(r, "choice") == 2 and app(r, "dump_state") != 0 and hz() == start)
    r.touch(100, 200, True)
    r.run_for(0.1)
    r.touch(100, 120, True)
    r.run_for(0.5)
    r.turn("MAIN", 20)
    r.run_for(0.5)
    check("a dial works, also while a finger is on the app", hz() != start)
    r.touch(100, 120, False)
    r.run_for(0.3)
    choose(r)
    r.run_for(0.5)
    shot(r, "touch_below")
    below = [name for name in ("HOLD", "text") if moved(*places[name])]
    check("with the app off the same taps do tune", not app(r, "on") and below == ["HOLD", "text"])
    choose(r)
    key(r, "M.SCOPE", 0.1, 1)                           # the small scope, above the app
    shot(r, "touch_small")
    check("a key works; a tap above the app is the radio's", app(r, "shown") == 1 and moved(100, 120))
    was, n = hz(), app(r, "choice")
    r.touch(100, 200, True)
    r.run_for(0.1)
    r.touch(100, 120, True)
    r.run_for(0.3)
    r.touch(100, 120, False)
    r.run_for(0.5)
    check("a finger that slides up from the app stays hidden", hz() == was)
    r.touch(100, 120, True)
    r.run_for(0.1)
    r.touch(437, 230, True)
    r.run_for(0.3)
    r.touch(437, 230, False)
    r.run_for(0.3)
    check("a finger that slides down onto a button does not press it", app(r, "choice") == n)


SIDE = {"A": (0x10000, 0x800000), "B": (0x800000, 0xFF0000)}
MARK = 0xFF0000                                         # the firmware's version text here: B starts; erased: A


def ours_on(side, card):
    """Ours on one side and stock on the other, as an update from stock leaves them; then switched off, and POWER held at switch-on."""
    flash, mod = bytearray(STOCK.read_bytes()), (OUT / "flash_a.bin").read_bytes()
    stock = bytes(flash[slice(*SIDE["A"])])
    flash[slice(*SIDE["A"])], flash[slice(*SIDE["B"])] = (mod[slice(*SIDE["A"])], stock) if side == "A" else (stock, mod[slice(*SIDE["A"])])
    flash[MARK:MARK + 16] = flash[0x4F00:0x4F10] if side == "B" else b"\xff" * 16
    r = radio.open(bytes(flash), "ic9700", eeprom=str(EEPROM), sd=card)
    r.power_on()
    r.run(3_000_000_000)
    r.run_for(2)
    check(f"side {side} starts: ours", runs(r) == f"ours, side {side}")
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
    """The boot loader and both sides"""
    return bytes(r.m.uc.mem_read(0x18000000, MARK)) == bytes(flash[:MARK])


def back(ours, stock):
    sd = T / f"card_sides_{ours}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    r, flash = ours_on(ours, str(sd))
    r.run(3_000_000_000)
    check(f"POWER held at switch-on: restarted by itself, stock from side {stock}", runs(r) == f"stock, side {stock}" and not r.is_off())
    check("boot loader and both sides not touched", untouched(r, flash))
    r = radio.open(r.flash_image(), "ic9700", eeprom=str(EEPROM))
    r.power_on()
    r.run(3_000_000_000)
    check("power cut and back: still stock", runs(r) == f"stock, side {stock}" and not r.is_off())


def back_nocard(ours, stock):
    """Without a card the restart waits up to a minute for a place to write its log; the switch itself is made at once."""
    r, flash = ours_on(ours, None)
    mark = flash[0x4F00:0x4F10] if stock == "B" else b"\xff" * 16
    check("no card: switched, not restarted yet", bytes(r.m.uc.mem_read(0x18000000 + MARK, 16)) == bytes(mark) and runs(r) == f"ours, side {ours}")
    check("boot loader and both sides not touched", untouched(r, flash))
    r = radio.open(r.flash_image(), "ic9700", eeprom=str(EEPROM))
    r.power_on()
    r.run(3_000_000_000)
    check(f"power cut and back: stock from side {stock}", runs(r) == f"stock, side {stock}" and not r.is_off())


def sides():
    back("B", "A")


def sides_nocard():
    back_nocard("B", "A")


def sides_reversed():
    back("A", "B")


def sides_reversed_nocard():
    back_nocard("A", "B")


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
