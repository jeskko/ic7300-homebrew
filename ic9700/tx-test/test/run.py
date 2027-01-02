"""The scenarios of run.sh: what TX TEST writes to the FPGA and the D-STAR DSP, and when."""
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
import unicorn as U
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC
from PIL import Image

import grid_usb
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
STOCK = (0x6000, 0)
PLAN, ARM = (418, 210), (418, 246)
STOCK_FILLS = 0x200E6F20                                 # the function that fills DR_MOD
EARLY = 1.548                                            # DELAY of ../src/main.c, in ms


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

    def signed(self, name):
        return struct.unpack("<i", bytes(self.uc.mem_read(APP[name], 4)))[0]

    def arm(self):
        self.tap(ARM)
        self.fpga.tell()

    def state(self):
        return STATES[self.app("state")]

    def dsp_values(self):
        return struct.unpack(">2H", bytes(self.uc.mem_read(0x20664036, 4)))

    def watch(self):
        self.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: self.log.append((self.now(), a & 0xFFF, v & 0xFFFFFFFF)),
                         None, 0x04000000, 0x04000FFF)

    def civ(self, *command, wait=.06):
        n = len(self.b.civ[0].frames)
        self.b.civ[0].send(bytes([0xFE, 0xFE, 0xA2, 0xE0, *command, 0xFD]))
        self.run(wait)
        return any(len(f) == 6 and f[4] == 0xFB for f in self.b.civ[0].frames[n:])

    def says(self):
        """the whole answer to CI-V 1A D6, without frame and command"""
        n = len(self.b.civ[0].frames)
        self.civ(0x1A, 0xD6)
        got = [bytes(f) for f in self.b.civ[0].frames[n:] if bytes(f[4:6]) == b"\x1a\xd6" and f[2] == 0xE0]
        return got[-1][6:-1] if got else None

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


class Fpga:
    """Takes over what was sent at its steps of 0.5 ms, as the radio's does: a commit counts from the first step that comes 0.197 ms or
    more after it. The steps move against the processor's clock by `drift` us a second"""
    LATE = .000197

    def __init__(self, r, place=.000123, drift=-13.3):
        self.r, self.place, self.period, self.drift, self.sent, self.k, self.ticked = r, place, .0005 * (1 + drift * 1e-6), drift, [], 0, 0.
        r.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: self.sent.append((self.step(r.now()), v & 15)), None, 0x0400073C, 0x0400073C)
        r.uc.hook_add(U.UC_HOOK_MEM_READ, self.taken, None, 0x040007E8, 0x040007E8)
        r.uc.hook_add(U.UC_HOOK_MEM_WRITE, self.tick, None, APP["clock"], APP["clock"])

    def step(self, t):                                   # number of the step at which a commit sent at t counts
        return int(np.ceil((t + self.LATE - self.place) / self.period))

    def time(self, k):
        return self.place + k * self.period

    def taken(self, uc, acc, a, n, v, _):
        now = (self.r.now() - self.place) / self.period
        while self.k < len(self.sent) and self.sent[self.k][0] <= now:
            self.k += 1
        if self.k:
            uc.mem_write(0x040007E8, struct.pack("<I", self.sent[self.k - 1][1]))

    def tick(self, *_):
        self.ticked = self.r.now()

    def next(self):                                      # us from the app's last tick to the next step
        return (self.place - self.ticked) % self.period * 1e6

    def error(self):                                     # the app's forecast, us
        return (self.r.signed("step_in") / 2 ** 20 - self.next() + 250) % 500 - 250

    def tell(self):
        """the app knows the steps from now on: saves the seconds of looking for them"""
        w = lambda name, v: self.r.uc.mem_write(APP[name], struct.pack("<i", v))
        w("step_in", int(self.next() * 2 ** 20)), w("step_pace", int(self.drift / 4000 * 2 ** 20)), w("step_miss", 0), w("step_since", 1000)


CALL = 30                                                # bursts


def call_file(bursts=CALL):
    """samples without any meaning, so that each one shows whether it is at its place"""
    x = np.random.default_rng(5).integers(-30000, 30001, 720 * bursts + 276).astype("<i2")
    return b"DMRCALL1" + struct.pack("<2I", bursts, len(x)) + x.tobytes()


def start(plan=0, power=0, arm=True, mode=0x17, card=None, **steps):
    """434.400 MHz, DV or FM, the app on the screen with this plan, armed"""
    sd = HERE / f"card_{WHAT}.img"
    subprocess.run(["cp", "--sparse=always", str(CARD), str(sd)], check=True)
    if card:
        card(sd)
    r = Radio(sd, snapshot=str(SNAP))
    r.uc.mem_write(0x2047F032, bytes([r.read(0x2047F032, 1) & ~6]))                   # one band on the screen
    r.uc.mem_write(TX_BANDS, struct.pack("<7I", 144000000, 146000000, 430000000, 440000000, 1260000000, 1300000000, 0xFFFFFFFF))
    r.launch()
    check("the radio takes band, frequency, mode and power", all([
        r.civ(0x07, 0xB0), r.civ(0x05, 0, 0, 0x40, 0x34, 0x04), r.civ(0x26, 0, mode, 0, 1), r.civ(0x14, 0x0A, 0, power)]))
    r.shot("start")
    check("the app runs", r.app("on") == 1)
    for _ in range(plan):
        r.tap(PLAN)
    check(f"plan {plan}", r.app("plan") == plan)
    r.armed = r.now()
    r.fpga = Fpga(r, **steps)
    if arm:
        r.arm()
        check("armed", r.state() == "armed")
    r.watch()
    return r


def onair(r):
    """when stock opened the gate"""
    return next(t for t, v in r.words(0x600) if v & GATE)


def committed(r, at, within=.0003):
    """a commit with a new number soon after each of these words"""
    c = r.words(0x73C)
    return all(a[1] != b[1] for a, b in zip(c, c[1:])) and all(any(0 < t - w < within for t, _ in c) for w in at)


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
    fs.write_file("IC-9700/DMR/CALL.SND", call_file())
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


def level():
    r = start(1)
    seen = [(-1., r.dsp_values())]
    r.ptt(1)
    r.run(.1)
    t0 = onair(r)
    while r.now() < t0 + 8.5:
        if seen[-1][1] != r.dsp_values():
            seen.append((round(r.now() - t0, 2), r.dsp_values()))
        r.run(.02)
    r.ptt(0)
    r.run(.8)
    check("the carrier is left alone", r.app("tx_switches") == 0)
    print("     over time:", seen)
    told = [struct.unpack_from(">2H", f, 1) for t, who, f in r.b.dvdsp.log if who == "host" and f[0] == 0x30 and t / 32e6 > r.armed]
    check(f"the DSP is sent command 12 30 with each of these, and no other: {told}", told == [v for _, v in seen[1:]])
    check("the steps, in time", [v for _, v in seen] == [STOCK, (0x7FFF, 0), (0x6000, 0x1000), (0x3000, 0x4000), STOCK]
          and all(abs(t - w) < .06 for (t, _), w in zip(seen[1:], (2, 4, 6, 8))))
    let_go(r)


def key():
    """the words of each part of KEY, one period against what the FPGA should have at each moment"""
    r = start(2, mode=5)
    r.ptt(1)
    r.run(9.2)
    r.ptt(0)
    r.run(.8)
    t0 = onair(r)
    fm = 0x01800016
    want = {at: [(0, 0x600, fm | MARK), (0, 0x620, "cw"), (2, 0x600, fm), (32, 0x600, fm | MARK), (32 + lead, 0x600, fm | MARK), (32 + lead, 0x620, "fm")]
            for at, lead in ((1., .5), (2.6, 1), (4.2, 1.5), (5.8, 2), (7.4, 1.5))}
    mode = lambda a, v: v if a != 0x620 else {0x02: "cw", 0x0C: "fm"}.get(v >> 16 & 0xFF) if not (v & RISE and v >> 16 & 0xFF == 2) else "slow"
    for start_, w in want.items():
        good = []
        for i in range(20):
            p = start_ + .06 * i
            got = [((t - t0 - p) * 1e3, a, mode(a, v)) for t, a, v in r.log if a in (0x404, 0x600, 0x620) and p - .0005 < t - t0 < p + .059]
            good.append(len(got) == len(w) and all(g[1:] == x[1:] and abs(g[0] - x[0]) < .5 and abs(g[0] - got[0][0] - x[0]) < .1 for g, x in zip(got, w)))
        check(f"part at {start_} s: {sum(good)} of 20 periods as planned", all(good))
        if not all(good):
            print("     the last one:", [(round(g[0], 2), hex(g[1]), g[2]) for g in got], "expected", w)
    check("each followed by its commit", committed(r, [t for t, a, _ in r.log if a in (0x404, 0x600, 0x620, 0x704)]))
    gains = [(round(t - t0, 2), hex(v)) for t, v in r.words(0x704) if t > t0 - .001]
    check(f"gains: {gains}", [v for _, v in gains][:3] == ["0x0", "0x80ff", "0x0"] and abs(gains[1][0] - 7.2) < .01 and abs(gains[2][0] - 8.8) < .01)
    check(f"{r.app('tx_halves')} halves of sound, {r.app('tx_lost')} lost", r.app("tx_halves") > 11000 and r.app("tx_lost") == 0)
    let_go(r)


def squeeze(r):
    """From now on DR_MOD's half changes right after stock has looked, before the app does: stock misses each change once and fills
    the half 0.25 ms later. By itself the emulator moves its DMA on only between pieces of code, a radio doesn't wait."""
    missed = [0, False]

    def look(uc, at, size, _):
        if r.read(0xE8200124) & 0x40 and not missed[1]:  # "a half is done", and stock hasn't seen it yet
            missed[:] = missed[0] + 1, True
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        else:
            missed[1] = False
    r.uc.hook_add(U.UC_HOOK_CODE, look, None, STOCK_FILLS, STOCK_FILLS)
    return missed


def late():
    sound(True)


def sound(late=False):
    """DR_MOD, sample by sample, against the same sounds made here"""
    sys.path.insert(0, str(WORK / "ic_cfw_apps/mods/tx-test"))
    import tones
    many, sine = tones.many(), tones.sine()
    r = start(3, mode=5)
    r.ptt(1)
    r.b.ssif.sink_limit = 96000 * 12
    r.b.ssif.sinks[0].clear()
    squeezed = squeeze(r) if late else None
    r.run(9.6)
    x = np.array(r.b.ssif.sinks[0])[:, 0]                # 4 words per sample: w, 0, w, 0
    r.ptt(0)
    r.run(.8)
    if late:
        check(f"the half changed between stock and us {squeezed[0]} times", squeezed[0] > 9000)
    check(f"{len(x)} samples, {x.min() / 2 ** 23:+.2f} to {x.max() / 2 ** 23:+.2f} of full scale", len(x) > 440000)
    on = np.flatnonzero(x)[0]
    n = np.arange(0, len(x) - on)
    best = None
    for name, a, b, make in (("many, 1/4", 1.1, 2.4, lambda n: many[n % 4800] * 2731), ("many, full", 2.6, 3.9, lambda n: many[n % 4800] * 10922), ("many, x 4", 4.1, 5.4, lambda n: many[n % 4800] * 43690),
                             ("30 Hz 1/16", 6.1, 6.9, lambda n: sine[n * 100 % 4800] * 2731 + sine[n * 3 % 4800] * 4096), ("30 Hz 1/4", 7.1, 7.9, lambda n: sine[n * 100 % 4800] * 2731 + sine[n * 3 % 4800] * 16384),
                             ("30 Hz full", 8.1, 8.9, lambda n: sine[n * 100 % 4800] * 2731 + sine[n * 3 % 4800] * 60000)):
        k = np.arange(int(a * 48000), int(b * 48000))    # samples after the sound's start at 1 s
        got = x[on + k - 48000]
        if best is None:                                 # where in the endless sound it began
            best = next((s for s in range(4800) if (make(k[:200] + s) >> 8 == got[:200]).all()), None)
        check(f"{name}: every sample right", best is not None and (make(k + best) >> 8 == got).all())
    check("silent before, between and after", not x[:on].any() and not x[on + int(4.55 * 48000):on + int(4.95 * 48000)].any() and not x[on + int(8.05 * 48000):].any())
    check("the carrier is left alone", r.app("tx_switches") == 0)
    check(f"the app's own count: {r.app('tx_halves')} halves, {r.app('tx_lost')} lost", r.app("tx_halves") > 12000 and r.app("tx_lost") == 0)
    t0 = onair(r)
    for reg, want in ((0x600, 0x01800016), (0x704, 0x80FF)):     # what stock has for sound from the LAN, seen in this emulator
        held = [v for t, v in r.words(reg) if t < t0 + 9.4]
        check(f"+{reg:#x} on the air: {[hex(v) for v in held]}", held[-1] == want)
    let_go(r)


def bursts():
    """gate and noise of BURSTS, and that both keep step to the sample. The emulator's DMA doesn't count down within a half: done here"""
    sys.path.insert(0, str(WORK / "ic_cfw_apps/mods/tx-test"))
    import tones
    noise = tones.noise()
    r = start(4, mode=5)
    ssif = r.b.ssif
    half = ssif.frame_ticks(36)

    def left():
        r.b.dmac.compare_state()                         # fetches the times from the C part
        return 16 * min(36, max(1, int(np.ceil(36 * (r.b.dmac.streams[4]["due"] - r.b.ticks) / half))))
    r.b.on_read(0xE8200120, 4, left)
    r.ptt(1)
    ssif.sink_limit = 96000 * 21
    ssif.sinks[0].clear()
    place = []                                           # at each mode word: time, and the sample leaving then
    r.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: place.append((r.now(), len(ssif.sinks[0]) + 36 - left() // 16, v >> 16 & 0xFF)), None, 0x04000620, 0x04000620)
    r.run(19.3)
    x = np.array(ssif.sinks[0])[:, 0]
    r.ptt(0)
    r.run(.8)
    t0 = onair(r)
    lit, modes = light(r)
    base = lit[0][1] - 4000                              # the plan's steps: the first gap begins at 2 s
    want = [(4000 + 120 * i + 59, 4000 + 120 * i + 120) for i in range(280)]
    got = [(a - base, b and b - base) for a, b in lit[1:281]]
    check(f"{sum(a == b for a, b in zip(got[:-1], want))} of 279 bursts at their steps", got[:-1] == want[:-1])
    check("FM at its step", [k - base for k, m in modes if m == 0xC and k - base > 4000][:280] == [4000 + 120 * i + 63 for i in range(280)])
    check("each followed by its commit", committed(r, [t for t, a, _ in r.log if a in (0x600, 0x620, 0x704)], .0008))
    on = np.flatnonzero(x)[0]
    n = np.arange(48 * 17800)
    meant = noise[n % tones.LONG] * np.where(n < 48 * 14200, 600, 300)
    on -= next(k for k in range(100) if noise[k] * 600 >> 8)
    check(f"noise: every one of {len(n)} samples right, silence before and after", (x[on:on + len(n)] == meant >> 8).all() and not x[:on].any() and not x[on + len(n):].any())
    gaps = [k + (r.fpga.time(r.fpga.step(t)) - t) * 48000 for t, k, m in place if r.fpga.step(t) - base > 3990 and (r.fpga.step(t) - base - 4000) % 120 == 0][:280]
    off = np.array(gaps) - on - 48000 - 2880 * np.arange(280) * (1 + r.fpga.drift * 1e-6)    # the emulator's sound has the processor's clock, a radio's the FPGA's
    check(f"at each gap's start the sample meant for it leaves, within {off.min():.1f} to {off.max():.1f} samples", len(gaps) == 280 and -6 <= off.min() and off.max() <= 6 and np.ptp(off) <= 3)      # a constant is part of the path
    check(f"{r.app('tx_halves')} halves of sound, {r.app('tx_lost')} lost", r.app("tx_halves") > 25000 and r.app("tx_lost") == 0)
    held = [v for t, v in r.words(0x704) if t < t0 + 19]
    check(f"gain word on the air {held[-1]:#x}", held[-1] == 0x80FF)
    after(r)
    let_go(r)


def after(r):
    """how well the app knew the steps to the end"""
    check(f"the steps: forecast {r.fpga.error():+.0f} us off, {r.app('tx_late')} edges at another step, {r.app('probe_bad')} observations spoilt, of {r.app('probe_last')}; found {r.says().split(b' ')[13].decode()}",
          abs(r.fpga.error()) < 50 and r.app("tx_late") == 0)


def light(r):
    """[(from, to)]: the steps between which there is a carrier, and [(step, mode)], from the words as the FPGA takes them over"""
    want, out, modes, since = {0x600: 0, 0x620: 0x0C0000}, [], [], None
    for t, a, v in r.log:
        if a in want:
            want[a] = v
        elif a == 0x73C:
            k, mode = r.fpga.step(t), want[0x620] >> 16 & 0xFF
            lit = bool(want[0x600] & GATE and (mode != 2 or want[0x600] & MARK))
            if not modes or modes[-1][1] != mode:
                modes.append((k, mode))
            if lit and since is None:
                since = k
            elif not lit and since is not None:
                out.append((since, k))
                since = None
    return out + ([(since, None)] if since is not None else []), modes


def slots(place=0, drift=-13.3):
    """SLOTS: no carrier from the very start and at the end; each burst's mark and FM at their time; the noise all through"""
    sys.path.insert(0, str(WORK / "ic_cfw_apps/mods/tx-test"))
    import tones
    noise = tones.noise()
    r = start(5, mode=5, place=.000123 + int(place) * 1e-6, drift=float(drift))
    r.b.ssif.sink_limit = 96000 * 21
    r.ptt(1)
    r.run(.01)
    r.b.ssif.sinks[0].clear()
    r.run(19.3)
    x = np.array(r.b.ssif.sinks[0])[:, 0]
    r.ptt(0)
    r.run(.8)
    t0 = next(t for t, v in r.words(0x620) if v >> 16 & 0xFF == 2)                    # our first word
    print(f"     stock: SENDING {(next(t for t, v in r.words(0x600) if v & SENDING) - t0) * 1e3:+.2f} ms, gate {(onair(r) - t0) * 1e3:+.2f} ms from our first word")
    check("CW mode before stock opens the gate", t0 < onair(r))
    lit, modes = light(r)
    base = lit[0][1] - 4000                                                           # the plan's steps
    got = [(a - base, b and b - base) for a, b in lit]
    want = [(1996, 4000)] + [(4000 + 120 * i + 63 - lead, 4120 + 120 * i) for i in range(260) for lead in [(4, 2, 3, 4)[i // 65]]]
    late = [a[0] - b[0] for a, b in zip(got[1:66], want[1:])]
    check(f"carrier {len(got)} times, {len(want)} expected; apart from the first 65 marks every edge at its step", len(got) == len(want) and [b for _, b in got] == [b for _, b in want] and got[66:] == want[66:] and got[0] == want[0])
    check(f"marks after 0 to 12 more words: late by {[sorted({late[k] for k in range(w, 65, 13)}) for w in range(13)]} steps", all(0 <= v <= 2 for v in late) and not any(late[::13]) and min(late[12::13]) >= 1)
    fm = [k - base for k, m in modes if m == 0xC and k - base > 4000][:260]
    check("FM at its step", fm == [4000 + 120 * i + 63 for i in range(260)])
    after(r)
    check("each followed by its commit", committed(r, [t for t, a, _ in r.log if a in (0x600, 0x620, 0x704)], .0008))
    on = np.flatnonzero(x)[0] - next(k for k in range(100) if noise[k] * 600 >> 8)
    n = np.arange(48 * 16600)
    check(f"noise: every one of {len(n)} samples right, silence before and after", (x[on:on + len(n)] == noise[n % tones.LONG] * 600 >> 8).all() and not x[:on].any() and not x[on + len(n):].any())
    check(f"{r.app('tx_halves')} halves of sound, {r.app('tx_lost')} lost", r.app("tx_halves") > 25000 and r.app("tx_lost") == 0)
    closed = [t for t, v in r.words(0x600) if not v & GATE and t > t0 + 1][-1]
    back = [t for t, v in r.words(0x620) if v >> 16 & 0xFF == 0xC][-1]
    first_closed = next(t for t, v in r.words(0x600) if not v & GATE and t > t0 + 18)
    check(f"FM again {(back - first_closed) * 1e3:.1f} ms after the gate closed; state {r.state()}", 15 < (back - first_closed) * 1e3 < 60 and closed and r.state() == "done")
    let_go(r)


def cut():
    """SLOTS: the transmission ends while there is no carrier yet, in the steady part, and at six points of a burst's period: no carrier after
    stock has closed the gate"""
    r = start(5, arm=False, mode=5)
    for i, after in enumerate((.3, 1.3, 2.1, 2.11, 2.12, 2.13, 2.14, 2.15)):
        r.arm()
        r.log.clear()
        r.ptt(1)
        r.run(after)
        t1 = r.log[-1][0]                                                            # words come all the time
        r.ptt(0, wait=.5)
        t0 = next(t for t, v in r.words(0x620) if v >> 16 & 0xFF == 2)
        end = next(t for t, v in r.words(0x600) if t > t1 and not v & GATE)          # stock closes the gate 5 ms before it ends the rest
        lit = [(r.fpga.time(a), b and r.fpga.time(b)) for a, b in light(r)[0]]
        want = sum(f < end - t0 for f in [.998] + [2.0295 + .06 * k for k in range(8)])
        over = all(b is not None and b <= end + .0012 for _, b in lit)
        check(f"end {i}: {(end - t0) * 1e3:.1f} ms after our first word; {len(lit)} times a carrier, {want} expected, the last until {(lit[-1][1] - t0) * 1e3 if lit and over else 0:.1f} ms; state {r.state()}",
              len(lit) == want and over and r.state() == "done")
    let_go(r)


def grid(place, drift, seconds=12):
    """The emulator's pause between two words is 35 us, the radio's and so the app's 39: its pace is less exact here than on a radio.
    GRID: the steps are found wherever they are (`place`, us) and however they move, on the screen and over CI-V, and no word is changed"""
    r = start(6, arm=False, mode=5, place=int(place) * 1e-6, drift=float(drift.replace("m", "-")))
    before = {reg: r.read(0x204B6A9C + reg) for reg in (0x600, 0x610, 0x620, 0x704)}
    r.log.clear()
    r.tap(ARM)
    begun, got, since, worst = r.now(), {}, None, 0.
    while r.now() < begun + float(seconds):
        r.run(.25)
        f = r.says().split(b" ")
        last = int(f[11])
        got.update({last - len(f[16]) + k: c - 48 for k, c in enumerate(f[16])})
        if f[13] == b"1":
            since = since or r.now() - begun
            worst = max(worst, abs(r.fpga.error()))
    if not r.fpga.drift:                                  # far from the pace the app begins with: it may not find them, but must not say so wrongly
        check(f"steps that stand still: {'found' if since else 'not found, so nothing would be sent'}; while it says found at most {worst:.0f} us off", worst < 60)
    else:
        check(f"found after {since or -1:.1f} s; from then on at most {worst:.0f} us off; moves by {r.signed('step_pace') / 2 ** 20 * 4000:.1f} us a second, really {r.fpga.drift}; state {r.state()}",
              since and since < float(seconds) - 2 and worst < 60 and abs(r.signed("step_pace") / 2 ** 20 * 4000 - r.fpga.drift) < 20 and r.state() == "running")
    i = np.array(sorted(got))
    check(f"{len(i)} probes read over CI-V, numbers {i[0]} to {i[-1]}", len(i) > 700 and i[0] < 8 and i[-1] - i[0] + 1 == len(i))
    found = grid_usb.report(i, np.array([got[k] for k in i]))
    check(f"the same from the probes alone: {found[0]:.2f} us a second", abs(found[0] - r.fpga.drift) < 1.5)
    r.shot("running")
    words = [(a, v) for _, a, v in r.log if a != 0x73C]
    check(f"{len(words)} words sent besides the commits, none of them a change", all(a in before and v == before[a] for a, v in words))
    r.ptt(1)
    r.run(.1)
    check(f"a transmission stops it: {r.state()}", r.state() == "refused")
    r.ptt(0, wait=.5)
    let_go(r)


def usb():
    """CI-V 1A D6 while the app is open and after it"""
    ENTRY = 0x202E974C
    r = start(5, arm=False, mode=5)
    ours = r.read(ENTRY)
    f = r.says().split(b" ")
    check(f"open: {b' '.join(f).decode()}", f[:2] == [b"TXTEST", b"3"] and len(f) == 17 and f[2:6] == [b"5", b"0", b"0", b"0"] and ours != 0x2001B874)
    r.civ(0x14, 0x0A, 0, 0x51)
    r.tap((60, 250))
    r.tap(ARM)
    r.log.clear()
    r.ptt(1)
    r.run(.3)
    check(f"on the air before the steps are found: {r.state()}, nothing switched", r.state() == "refused" and r.app("unfound") == 1 and not r.words(0x600)[0][1] & MARK and not any(v >> 16 & 0xFF == 2 for _, v in r.words(0x620)))
    r.ptt(0, wait=.5)
    r.tap((60, 250))
    r.arm()
    f = r.says().split(b" ")
    check(f"armed with a limit: {b' '.join(f).decode()}", f[2:6] == [b"5", b"1", b"51", b"51"])
    r.ptt(1)
    r.run(1.5)
    f = r.says().split(b" ")
    check(f"on the air: {b' '.join(f).decode()}", f[3] == b"2" and int(f[8]) == r.app("tx_switches"))
    r.ptt(0, wait=.5)
    r.civ(0x14, 0x0A, 0, 0)
    n = len(r.b.civ[0].frames)
    r.civ(0x1A, 0xD5)
    check("the command beside it answers as ever", any(len(f) == 13 for f in r.b.civ[0].frames[n:]))
    check("it can't be set", not r.civ(0x1A, 0xD6, 1))
    r.launch()
    f = r.says()
    check(f"closed: stock's answer, {f.hex()}", r.read(ENTRY) == 0x2001B874 and len(f) == 2)
    r.launch()
    check("opened again: ours", r.says()[:8] == b"TXTEST 3" and r.read(ENTRY) == ours)
    let_go(r)


def counting(r, channel):
    """the emulator's DMA doesn't count down within a half: done here. -> bytes left"""
    half = r.b.ssif.frame_ticks(36)

    def left():
        r.b.dmac.compare_state()
        return 16 * min(36, max(1, int(np.ceil(36 * (r.b.dmac.streams[channel]["due"] - r.b.ticks) / half))))
    r.b.on_read(0xE8200020 + 0x40 * channel if channel < 8 else 0xE8200420 + 0x40 * (channel - 8), 4, left)
    return left


def hear(r, x):
    """x into word 0 of DX_IF, over and over. -> a list that gets (time, number of the sample arriving then) for each half"""
    raw, at, told = np.column_stack((x, 0 * x)).round().astype("<i4") << 16, [0], []

    def source(frames):
        raise NotImplementedError

    def words(frames):
        told.append((r.now(), at[0] + frames))                                       # the half is full now
        k = np.arange(at[0], at[0] + frames) % len(raw)
        at[0] += frames
        return raw[k].tobytes()
    source.raw = words
    r.b.ssif.sources[3] = source
    return told


def behind(r, share=.6):
    """From now on many halves of DX_IF end after the app has looked and before stock does, which clears "a half is done": the app never
    sees that. Seen on the radio, where the two looks are some microseconds apart. -> [how many]"""
    import random
    dice, count, real = random.Random(1), [0], [None]
    STATUS, LEFT, STOCK_TAKES = 0xE8200424, 0xE8200420, 0x200E722C
    HOOK = next(a for name, a in APP.items() if name.endswith("__on_time")) & ~1
    left = r.b.read_hooks[LEFT][1]

    def app_looks(uc, at, size, _):
        s = r.read(STATUS)
        if s & 0x40 and real[0] is None and dice.random() < share:
            real[0] = s
            count[0] += 1
            uc.mem_write(STATUS, ((s ^ 0x80) & ~0x40).to_bytes(4, "little"))

    def stock_looks(uc, at, size, _):
        if real[0] is not None:
            uc.mem_write(STATUS, real[0].to_bytes(4, "little"))
            real[0] = None
    r.uc.hook_add(U.UC_HOOK_CODE, app_looks, None, HOOK, HOOK)
    r.uc.hook_add(U.UC_HOOK_CODE, stock_looks, None, STOCK_TAKES, STOCK_TAKES)
    r.b.on_read(LEFT, 4, lambda: 16 if real[0] is not None else left())
    return count


def missed():
    """TIMING although stock takes many of the halves before the app has seen them"""
    timing(stolen=True)


def timing(place=123, drift=-13.3, at=1000, stolen=False):
    """TIMING: nothing is sent before a handheld is heard; then our bursts are in the middle between its own"""
    sys.path[:0] = [str(WORK / "ic_cfw_apps/mods/tx-test")]
    import dmr_signal
    import tones
    noise, at = tones.noise(), int(at)
    r = start(7, mode=5, place=int(place) * 1e-6, drift=float(str(drift).replace("m", "-")))
    left = counting(r, 4)
    counting(r, 8)
    told = hear(r, dmr_signal.handheld(10, at))
    gone = behind(r) if stolen else None
    r.run(2.5)
    if stolen:
        check(f"{gone[0]} halves were taken before the app saw them", gone[0] > 1000)
    f = r.says().split(b" ")
    check(f"heard: {b' '.join(f).decode()}", f[1] == b"3" and len(f) == 17 and int(f[16].split(b",")[1]) >= 5 and r.app("if_missed") == 0)
    r.shot("heard")
    ssif, leaves = r.b.ssif, []
    ssif.sink_limit = 96000 * 21
    ssif.sinks[0].clear()
    r.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: leaves.append((r.now(), len(ssif.sinks[0]) + 36 - left() // 16)), None, 0x04000620, 0x04000620)
    r.ptt(1)
    r.run(12.6)
    x = np.array(ssif.sinks[0])[:, 0]
    r.ptt(0)
    r.run(.8)
    lit, modes = light(r)
    fm = np.array([k for k, m in modes if m == 0xC and lit[0][0] < k < lit[-1][1]])
    check(f"{len(lit)} bursts, each from 1.5 ms before FM to 28.5 ms after it", len(lit) == 183 and len(fm) == 183 and all(a == k - 3 and b == k + 57 for (a, b), k in zip(lit, fm)) and (np.diff(fm) == 120).all())
    after(r)
    fine, tick = r.signed("slot_fine") / 256, 48000
    t, n = told[next(i for i, (t, _) in enumerate(told) if t > r.fpga.time(lit[0][0]) - 1)]
    theirs = (t + ((at - n) % 2880) / tick - r.fpga.place) / r.fpga.period      # the middle of one of its bursts, in steps, when we began
    ours = fm[0] + 1.4 + 27.5                                                        # of ours: first symbol 0.7 ms after FM
    off = (ours - theirs - 60 + 60) % 120 - 60 + 2 * EARLY                           # the radio's own delays, which the emulator doesn't have
    check(f"our bursts lie {off * .5:+.3f} ms from the middle between two of the handheld's, {EARLY} ms of a radio's delay counted; the sound makes up for {fine / 48:+.3f}",
          abs(off * 24 + fine) < 3 and abs(fine) <= 12.1)
    on = np.flatnonzero(x)[0] - next(k for k in range(100) if noise[k] * 600 >> 8)
    k = np.arange(48 * 11000)
    check("noise: every sample right, silence before and after", (x[on:on + len(k)] == noise[k % tones.LONG] * 600 >> 8).all() and not x[:on].any() and not x[on + len(k):].any())
    edge = [n + (r.fpga.time(r.fpga.step(t)) - t) * tick - 24 * (r.fpga.step(t) - fm[0]) for t, n in leaves if r.fpga.step(t) in set(fm[:20].tolist())]
    shift = np.median(edge) - on - 48 * 51.5                                         # the noise begins at 1 s of the plan, the first FM is at 1.0515
    check(f"the sound against the steps: {shift:+.1f} samples, {-fine:+.1f} meant", abs(shift + fine) < 3)
    check(f"{r.app('tx_halves')} halves of sound, {r.app('tx_lost')} lost", r.app("tx_halves") > 15000 and r.app("tx_lost") == 0)
    let_go(r)


def call(place=123, drift=-13.3, broken=""):
    """CALL: the file's bursts and samples, all at their place; without a good file nothing"""
    def spoil(sd):
        with open(sd, "r+b") as f:
            start = f.read(64 << 20)
            at = start.find(call_file()[:64])
            assert at > 0 and start.find(call_file()[:64], at + 1) < 0
            f.seek(at + (0 if broken == "name" else 8))
            f.write(b"X" if broken == "name" else struct.pack("<I", 100000))

    sys.path[:0] = [str(WORK / "ic_cfw_apps/mods/tx-test")]
    import tones
    r = start(8, mode=5, arm=False, card=spoil if broken else None, place=int(place) * 1e-6, drift=float(str(drift).replace("m", "-")))
    left = counting(r, 4)
    r.run(1.5)
    r.shot(f"call{broken}")
    r.arm()
    r.run(.1)
    if broken:
        check(f"a file with a wrong {broken}: {r.state()}, {r.app('call_bursts')} bursts", r.state() == "refused" and r.app("call_bursts") == 0)
        r.log.clear()
        r.ptt(1)
        r.run(1.5)
        r.ptt(0)
        r.run(.5)
        check("nothing switched", not any(v >> 16 & 0xFF == 2 for _, v in r.words(0x620)) and r.app("tx_switches") == 0)
        return
    check(f"armed, {r.app('call_bursts')} bursts, {r.app('call_samples')} samples", r.state() == "armed" and r.app("call_bursts") == CALL and r.app("call_samples") == 720 * CALL + 276)
    ssif, leaves = r.b.ssif, []
    ssif.sink_limit = 96000 * 6
    ssif.sinks[0].clear()
    r.uc.hook_add(U.UC_HOOK_MEM_WRITE, lambda uc, acc, a, n, v, _: leaves.append((r.now(), len(ssif.sinks[0]) + 36 - left() // 16)), None, 0x04000620, 0x04000620)
    r.ptt(1)
    r.run(1.02 + .06 * CALL + .7)
    x = np.array(ssif.sinks[0])[:, 0]
    r.ptt(0)
    r.run(.8)
    lit, modes = light(r)
    fm = np.array([k for k, m in modes if m == 0xC and lit[0][0] < k < lit[-1][1]])
    check(f"{len(lit)} bursts, each from 1.5 ms before FM to 29 ms after it", len(lit) == len(fm) == CALL and all(a == k - 3 and b == k + 58 for (a, b), k in zip(lit, fm)) and (np.diff(fm) == 120).all())
    after(r)
    y = np.r_[np.zeros(8), np.frombuffer(call_file()[16:], "<i2"), np.zeros(8)].astype(int)
    m = np.arange(720 * CALL + 276)
    want = np.column_stack([sum(y[m + 8 + j - 3] * int(h[j]) for j in range(8)) for h in tones.between()]).ravel()
    want = np.trunc(want / 3).astype(int) * 2
    on = np.flatnonzero(x)[0]                                                        # the first sample isn't 0. SSIF takes the upper 24 bits
    check(f"{len(want)} samples, every one right, the original ones unchanged, silence before and after",
          (x[on:on + len(want)] == want >> 8).all() and abs(want[::4] - y[8:-8] * 10922.67).max() < 3 * 30000 and not x[on + len(want):].any())
    edge = [n + (r.fpga.time(r.fpga.step(t)) - t) * 48000 - 24 * (r.fpga.step(t) - fm[0]) for t, n in leaves if r.fpga.step(t) in set(fm[:20].tolist())]
    shift = np.median(edge) - on - 48 * 91.5                                         # the first sample leaves at 0.96 s of the plan, the first FM is at 1.0515
    check(f"the sound against the steps: {shift:+.1f} samples", abs(shift) < 3)
    check(f"{r.app('tx_halves')} halves of sound, {r.app('tx_lost')} lost", r.app("tx_halves") > 3000 and r.app("tx_lost") == 0)
    let_go(r)


def deaf():
    """TIMING without a handheld, with a repeater, and too long after a handheld: nothing is sent"""
    import dmr_signal
    r = start(7, mode=5)
    counting(r, 8)
    quiet = dmr_signal.rng.normal(0, 150, 48000)
    for name, signals in (("nobody", ((quiet, 1.5),)), ("a repeater", ((dmr_signal.repeater(3, []), 2.5),)), ("2.5 s after a handheld", ((dmr_signal.handheld(10, 800), 2.5), (quiet, 2.7)))):
        if r.state() != "armed":
            r.arm()
        for x, seconds in signals:
            hear(r, x)
            r.run(seconds)
        syncs = r.app("slot_syncs")
        r.log.clear()
        r.ptt(1)
        r.run(.5)
        check(f"{name}: {syncs} syncs; {r.state()}, nothing switched", r.state() == "refused" and r.app("unfound") == 2 and (syncs > 3) == (name != "nobody") and not any(v >> 16 & 0xFF == 2 for _, v in r.words(0x620)))
        r.ptt(0, wait=.5)
    r.shot("deaf")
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
    check(f"GATE in FM: {r.state()}, nothing switched", r.state() == "armed" and r.app("tx_switches") == 0 and any(v & GATE for _, v in r.words(0x600)))
    r.ptt(0, wait=.5)
    r.civ(0x26, 0, 0x17, 0, 1)
    r.tap(ARM)
    check(f"stopped: {r.state()}", r.state() == "off")
    r.ptt(1, wait=1.5)
    check(f"not armed: {r.state()}, nothing switched", r.state() == "off" and r.app("tx_switches") == 0)
    r.ptt(0, wait=.5)
    let_go(r)


def power():
    """SLOTS above the lowest power: only up to the limit touched on the screen, for one run"""
    r = start(5, arm=False, mode=5)
    LIMIT = (60, 250)
    r.civ(0x14, 0x0A, 0, 0x51)
    for touches, percent, runs in ((0, 0, False), (1, 20, True), (0, 0, False), (2, 50, True)):
        for _ in range(touches):
            r.tap(LIMIT)
        r.shot(f"limit{percent}_{runs}")
        r.arm()
        r.log.clear()
        r.ptt(1)
        r.run(.3)
        seen, was = r.state(), r.app("limit")
        if runs:
            r.tap(LIMIT)                                                             # does nothing while it runs
            check("    a touch while it runs changes nothing", r.app("limit") == was == (0, 51, 128)[touches] and r.state() == "running")
        r.ptt(0, wait=.5)
        check(f"power 20 %, limit {percent} %: {seen}, then {r.state()}; limit now {r.app('limit')}; setting {r.read(0x20410624, 1)}, sent {r.read(0x204B70AC) & 0xFF}", seen == ("running" if runs else "refused") and r.app("limit") == 0)
    r.civ(0x14, 0x0A, 1, 0x28)                                                       # 128
    r.tap(LIMIT)
    r.arm()
    r.ptt(1, wait=.5)
    check(f"power 50 %, limit 20 %: {r.state()}", r.state() == "refused")
    r.ptt(0, wait=.5)
    r.civ(0x14, 0x0A, 0, 0x51)
    r.tap(LIMIT)
    r.arm()
    r.ptt(1)
    r.run(2.5)
    seen = r.state()
    r.civ(0x14, 0x0A, 1, 0x28)
    r.run(.1)
    check(f"raised from 20 to 50 % in the middle, limit 20 %: {seen}, then {r.state()}", seen == "running" and r.state() == "refused")
    r.ptt(0, wait=.5)
    r.civ(0x14, 0x0A, 0, 0)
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


globals()[WHAT.partition("-")[0]](*WHAT.split("-")[1:])
sys.exit(wrong)
