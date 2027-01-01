"""The scenarios of run.sh: what TX TEST writes to the FPGA and the D-STAR DSP, and when."""
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import unicorn as U
from PIL import Image

from emu_unicorn import radio
from emu_unicorn.gui import frame
from tools.rza1h import display
from tools.rza1h.fat32 import Fat32
from tools.rza1h.sdhi import open_image

WORK, WHAT = Path(sys.argv[1]), sys.argv[2]
T, HERE, OUT = WORK / "test", WORK / "test-tx", WORK / "ic_cfw_apps/work/out"
SNAP, CARD, FLASH = HERE / "main.snap", HERE / "card.img", OUT / "dmr/flash_a.bin"     # DMR RX's program
TX_BANDS = 0x2047156C                                    # from the sub CPU; the emulator's names none
STATES = ("off", "armed", "running", "done", "refused")
SENDING, GATE, MARK, RISE = 0x800000, 0x10, 0x10000, 0x3000000
STOCK = (0x6000, 11000)
PLAN, ARM = (418, 210), (418, 246)


def symbols(elf):
    lines = subprocess.run(["arm-none-eabi-nm", str(elf)], capture_output=True, text=True, check=True).stdout.splitlines()
    return {f[-1]: int(f[0], 16) for f in map(str.split, lines) if len(f) == 3}


APP = symbols(OUT / "txtest/obj/module.elf")
wrong = False


def check(what, ok):
    global wrong
    print("ok   " if ok else "WRONG", what, flush=True)
    wrong |= not ok


class Radio:
    def __init__(self, sd=None, **kw):
        self.r = radio.open(str(FLASH), "ic9700", sd=sd and str(sd), **kw)
        self.b, self.uc, self.log = self.r.m.bus, self.r.m.uc, []

    def now(self):
        return self.b.ticks / 32e6

    def run(self, s):
        self.r.run_for(s)

    def read(self, at, n=4):
        return int.from_bytes(self.uc.mem_read(at, n), "little")

    def app(self, name):
        return self.read(APP[name])

    def state(self):
        return STATES[self.app("state")]

    def dsp_values(self):
        first, _, third = struct.unpack(">3H", bytes(self.uc.mem_read(0x20664036, 6)))
        return first, third

    def watch(self):
        self.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: self.log.append((self.now(), a & 0xFFF, v & 0xFFFFFFFF)),
                         None, 0x04000000, 0x04000FFF)

    def civ(self, *command, wait=.06):
        n = len(self.b.civ[0].frames)
        self.b.civ[0].send(bytes([0xFE, 0xFE, 0xA2, 0xE0, *command, 0xFD]))
        self.run(wait)
        return any(len(f) == 6 and f[4] == 0xFB for f in self.b.civ[0].frames[n:])

    def ptt(self, on, wait=.06):
        if not self.civ(0x1C, 0, int(on), wait=wait):
            check(f"PTT {'on' if on else 'off'} accepted", False)

    def tap(self, at):
        self.r.touch(*at, True)
        self.run(.12)
        self.r.touch(*at, False)
        self.run(.2)

    def launch(self):                                    # QUICK held, then the second row
        self.r.key("QUICK", True)
        self.run(1.2)
        self.r.key("QUICK", False)
        self.run(.3)
        self.shot("launcher")
        self.tap((100, 91))

    def shot(self, name):
        img = display.overlay(frame(self.r.m), self.b._get, lambda a, n: bytes(self.uc.mem_read(a, n)))
        Image.fromarray(np.array(img)).save(HERE / f"{WHAT}_{name}.png")

    def words(self, reg, t0=0.):
        return [(t - t0, v) for t, a, v in self.log if a == reg]


def start(plan=0, power=0, arm=True):
    """434.400 MHz, DV, the app on the screen with this plan, armed"""
    sd = HERE / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    r = Radio(sd, snapshot=str(SNAP))
    r.uc.mem_write(0x2047F032, bytes([r.read(0x2047F032, 1) & ~6]))                   # one band on the screen
    r.uc.mem_write(TX_BANDS, struct.pack("<7I", 144000000, 146000000, 430000000, 440000000, 1260000000, 1300000000, 0xFFFFFFFF))
    r.launch()
    check("the radio takes band, frequency, mode and power", all([
        r.civ(0x07, 0xB0), r.civ(0x05, 0, 0, 0x40, 0x34, 0x04), r.civ(0x26, 0, 0x17, 0, 1), r.civ(0x14, 0x0A, 0, power)]))
    r.shot("start")
    check("the app runs", r.app("on") == 1)
    for _ in range(plan):
        r.tap(PLAN)
    check(f"plan {plan}", r.app("plan") == plan)
    r.armed = r.now()
    if arm:
        r.tap(ARM)
        check("armed", r.state() == "armed")
    r.watch()
    return r


def onair(r):
    """when stock opened the gate"""
    return next(t for t, v in r.words(0x600) if v & GATE)


def committed(r, at):
    """a commit with a new number within 0.3 ms after each of these words"""
    c = r.words(0x73C)
    return all(a[1] != b[1] for a, b in zip(c, c[1:])) and all(any(0 < t - w < .0003 for t, _ in c) for w in at)


def let_go(r):
    """after the transmission: the gate is closed for good, and nothing of ours is left"""
    last6, last2 = r.words(0x600)[-1][1], r.words(0x620)
    check("afterwards: no carrier, no mark, stock's rise time and DSP values",
          not last6 & (GATE | MARK | SENDING) and (not last2 or last2[-1][1] == r.read(0x204B70BC)) and r.dsp_values() == STOCK)


def prepare():
    CARD.unlink(missing_ok=True)
    img = open_image(str(CARD), 4 << 30)
    fs = Fat32.format(img)
    for f in (OUT / "dmr/MODS/DMRRX.ICM", *sorted((WORK / "card-txtest/IC-9700/MODS").iterdir())):
        fs.write_file("IC-9700/MODS/" + f.name, f.read_bytes())
    img.flush()
    r = Radio(CARD, eeprom=str(T / "eeprom.bin"))
    r.r.power_on()
    r.r.run(3_000_000_000)
    r.run(4)
    check("DMR RX's program loads both apps", r.read(symbols(OUT / "dmr/obj/resident.elf")["ic__sd_count"]) == 2)
    r.r.m.save_snapshot(SNAP)


def gate():
    r = start()
    r.ptt(1)
    r.run(2)
    r.shot("running")
    t = r.now() - onair(r)
    said = bytes(r.uc.mem_read(APP["lines"] + 2 * 36, 29)).decode().rstrip()
    check(f"the screen after {t:.2f} s: {said}", abs(float(said.split()[1]) - t) < .2)
    r.run(6.7)
    r.ptt(0)
    r.run(.8)
    t0 = onair(r)
    w = r.words(0x600, t0)
    base = [v for t, v in w if t < .95][-1]
    for name, a, b, bit in (("gate", 1., 3., GATE), ("CW mark", 3.5, 5.5, MARK), ("gate, slow", 6., 8., GATE)):
        part = [(t, v) for t, v in w if a - .01 < t < b + .01]
        gaps = np.diff([t for t, _ in part]) * 1e3
        want = [base ^ bit if i % 2 == 0 else base for i in range(len(part))]
        check(f"{name}: {len(part)} switches, {gaps.min():.2f} to {gaps.max():.2f} ms apart, first at {part[0][0]:.4f} s, only this bit",
              66 <= len(part) <= 68 and len(part) % 2 == 0 and sorted(gaps)[1] > 29.7 and gaps.max() < 30.3 and abs(part[0][0] - a) < .002
              and [v for _, v in part] == want)
    rise = [(t, v & RISE) for t, v in r.words(0x620, t0) if 1 < t < 9]
    check(f"rise time changed for the third part only: {[(round(t, 3), hex(v)) for t, v in rise]}",
          len(rise) == 2 and abs(rise[0][0] - 5.9) < .002 and rise[0][1] == RISE and abs(rise[1][0] - 8.1) < .002)
    check("each followed by its commit", committed(r, [t for t, a, _ in r.log if a in (0x600, 0x620)]))
    check("DSP values never touched", r.app("tx_dsp") == 0)
    check(f"state {r.state()}", r.state() == "done")
    let_go(r)


def values(plan, seconds):
    """one transmission; the DSP values over time, from just before it to just before its end"""
    r = start(plan)
    r.run(.1)
    seen = [(-1., r.dsp_values())]
    r.ptt(1)
    r.run(.1)
    t0 = onair(r)
    while r.now() < t0 + seconds:
        if seen[-1][1] != r.dsp_values():
            seen.append((round(r.now() - t0, 2), r.dsp_values()))
        r.run(.02)
    r.ptt(0)
    r.run(.8)
    check("the carrier is left alone", r.app("tx_switches") == 0)
    print("     over time:", seen)
    told = [struct.unpack_from(">3H", f, 1)[::2] for t, who, f in r.b.dvdsp.log if who == "host" and f[0] == 0x30 and t / 32e6 > r.armed]
    want = [v for _, v in seen[1:]] if plan == 1 else [seen[0][1], STOCK]
    check(f"the DSP is sent command 12 30 with each of these, and no other: {told}", told == want)
    return r, seen


def level():
    r, seen = values(1, 9.4)
    check("the five steps, in time", [v for _, v in seen] == [STOCK, (0x6000, 22000), (0x6000, 32767), STOCK, (0x3000, 11000), STOCK]
          and all(abs(t - w) < .06 for (t, _), w in zip(seen[1:], (2, 4, 6, 7, 9))))
    let_go(r)


def third():
    r, seen = values(2, 1.5)
    check("changed before the transmission and all through it", [v for _, v in seen] == [(0x6000, 22000)])
    let_go(r)


def first():
    r, seen = values(3, 1.5)
    check("changed before the transmission and all through it", [v for _, v in seen] == [(0x3000, 11000)])
    let_go(r)


def refuse():
    """transmissions it must not touch"""
    r = start(power=1)
    r.ptt(1, wait=1.5)
    check(f"power above 0: {r.state()}, nothing switched", r.state() == "refused" and r.app("tx_switches") == 0)
    r.ptt(0, wait=.5)
    r.civ(0x14, 0x0A, 0, 0)
    r.civ(0x26, 0, 0x05, 0, 1)
    r.tap(ARM)
    r.log.clear()
    r.ptt(1, wait=1.5)
    check(f"FM: {r.state()}, nothing switched", r.state() == "armed" and r.app("tx_switches") == 0 and any(v & GATE for _, v in r.words(0x600)))
    r.ptt(0, wait=.5)
    r.civ(0x26, 0, 0x17, 0, 1)
    r.tap(ARM)
    check(f"stopped: {r.state()}", r.state() == "off")
    r.ptt(1, wait=1.5)
    check(f"not armed: {r.state()}, nothing switched", r.state() == "off" and r.app("tx_switches") == 0)
    r.ptt(0, wait=.5)
    let_go(r)


def idle():
    """armed, and nobody transmits"""
    r = start()
    r.run(3)
    check("the app never starts a transmission", not any(v & (GATE | SENDING) for _, v in r.words(0x600)) and r.read(0x20479A3D, 1) == 0
          and r.state() == "armed")
    r.uc.mem_write(APP["waited"], struct.pack("<I", 180000 * 4 - 400))
    r.run(.3)
    check(f"after three minutes: {r.state()}", r.state() == "off" and r.app("tx_runs") == 0)
    r.launch()
    check("closed from the menu", r.app("on") == 0)


def stop():
    """STOP, and the app closed from the menu, in the middle of the switching"""
    for how in ("button", "menu"):
        r = start()
        r.ptt(1)
        r.run(1.2)
        r.tap(ARM) if how == "button" else r.launch()
        t = r.now()
        r.run(.3)
        w = r.words(0x600)
        check(f"{how}: {r.state()}, stock's carrier is back, and stays",
              r.state() == "off" and r.app("tx_switches") > 3 and w[-1][1] & GATE and w[-1][0] < t and w[-1][1] == r.read(0x204B709C))
        check("with its commit", committed(r, [w[-1][0]]))
        r.ptt(0, wait=.5)
        let_go(r)


def early():
    """the transmission ends at 8 points of the switching: the carrier never comes back after stock has closed it"""
    r = start(arm=False)
    sent = []                                            # when stock itself stores a word with the gate closed
    r.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: sent.append((r.now(), v & 0xFFFFFFFF)), None, 0x204B709C, 0x204B709F)
    for i in range(8):
        r.tap(ARM)
        r.log.clear()
        sent.clear()
        r.ptt(1)
        r.run(1.1 + .0075 * i)
        r.ptt(0, wait=.5)
        closed = next((t for k, (t, v) in enumerate(sent) if not v & GATE and any(x & GATE for _, x in sent[:k])), 0)
        on = [t for t, v in r.words(0x600) if v & GATE and t > closed]
        after = [v for t, v in r.words(0x600) if t >= closed]
        ours = r.app("tx_switches")
        check(f"end {i}: {ours} switches so far, no carrier after stock's end, state {r.state()}",
              closed and not on and after and not any(v & GATE for v in after) and not after[-1] & SENDING and r.state() == "done")
    let_go(r)


globals()[WHAT]()
sys.exit(wrong)
