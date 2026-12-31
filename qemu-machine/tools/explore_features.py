#!/usr/bin/env python3
"""Directed runs of radio features that explore_ui.py can't reach by keys alone: CI-V, service modes, power-on key combinations, faults.

Built 2026-12-31. Every scenario starts its own emulator, prints what it saw, and logs which firmware functions each step reaches for
the first time (same files as explore_ui.py: executed.txt, first.tsv). Addresses are for firmware 1.42.

Usage: explore_features.py SCENARIO --out DIR [--known FILE] [--entries FILE] [--sd CARD.img] [--shots DIR]
"""
from __future__ import annotations

import argparse
import socket
import re
import struct
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adjust_mode import Firmware  # noqa: E402
from explore_ui import Emulator, FLASH, HERE, RADIO  # noqa: E402
from fp import resolve_key  # noqa: E402

RUN_MODE, CAL, CAL_SIZE, PWRK_WAIT_PC = 0x203902DE, 0x203DEE04, 0xB4, 0x20029B18
SETTINGS, SETTINGS_EEPROM = 0x203DE4CC, 0x1A20
MY_CALL, MY_CALL_EEPROM = SETTINGS + 0x70, SETTINGS_EEPROM + 0x70
CIV_COMMANDS, CIV_HANDLERS = 0x2018AA2C, 0x2018AB84
SCENARIOS = {}


def scenario(f):
    SCENARIOS[f.__name__] = f
    return f


class Run:
    def __init__(self, a, name: str):
        self.a, self.name, self.out = a, name, Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.known = {int(x, 16) for x in open(a.known)} if a.known else set()
        self.entries = {int(x, 16) for x in open(a.entries)} if a.entries else set()
        self.found: set[int] = set()
        self.first = open(self.out / "first.tsv", "w")
        self.n, self.e = 0, None

    def start(self, **kw) -> Emulator:
        if self.e:
            self.log("end")
            self.e.close()
        self.e = Emulator(self.a, **kw)
        self.log("power on")
        return self.e

    def log(self, what: str) -> int:
        new = self.e.new_code() - self.known
        self.known |= new
        self.found |= new
        f = sorted(new & self.entries)
        self.n += 1
        if f:
            self.first.write(f"{self.n}\t{self.name}\t{what}\t{' '.join('%x' % x for x in f)}\n")
            self.first.flush()
        return len(f)

    def civ(self, *b: int, wait: int = 0, timeout: float = 0.8) -> bytes | None:
        """One command; returns the reply after the two addresses, or None. fb = accepted, fa = refused."""
        c, r, end = self.e.civ, None, time.time() + timeout
        c.buf = b""
        c.send(*b)
        while r is None and time.time() < end:
            try:
                c.buf += c.s.recv(4096)
            except TimeoutError:
                continue
            for f in c.buf.split(b"\xfd")[:-1]:
                x = f[f.rfind(b"\xfe\xfe") + 2:]
                if x[:1] == b"\xe0" and x[2:3] in (b"\xfb", b"\xfa", bytes(b[:1])):
                    r = x[2:]
        if wait:
            self.e.wait(wait)
        self.log("CI-V " + bytes(b).hex(" "))
        return r

    def key(self, *names: str, ms: int = 80, settle: int = 250) -> None:
        for down in (1, 0):
            for n in names:
                self.e.fp._bit(*resolve_key(n), down)
            self.e.wait(ms if down else settle)
        self.log("key " + "+".join(names) + (" long" if ms > 900 else ""))

    def touch(self, x: int, y: int, ms: int = 80, settle: int = 300) -> None:
        self.e.fp.raw(f"touch {x} {y}")
        self.e.wait(ms)
        self.e.fp.raw("release")
        self.e.wait(settle)
        self.log(f"touch {x} {y}" + (" long" if ms > 900 else ""))

    def adc(self, **kw) -> None:
        for k, v in kw.items():
            self.e.qmp("qom-set", path="/machine/adc", property=k.replace("_", "-"), value=v)

    def shot(self, name: str) -> None:
        if self.a.shots:
            Path(self.a.shots).mkdir(parents=True, exist_ok=True)
            self.e.shot(Path(self.a.shots) / f"{name}.png")

    def finish(self) -> None:
        if self.e:
            self.log("end")
            self.e.close()
        (self.out / "executed.txt").write_text("".join("%x\n" % x for x in sorted(self.found)))
        print(f"{self.name}: {len(self.found)} new addresses, {len(self.found & self.entries)} new functions", flush=True)


def held_at_power_on(*keys: str, shorted: bool = False):
    """Power on with the power key while other keys are down. Needs EEPROM byte 0x3e00 bit 7 clear."""
    def go(e: Emulator) -> None:
        if shorted:
            e.qmp("qom-set", path="/machine/gpio", property="remote-shorted", value=True)
        for k in keys:
            e.fp._bit(*resolve_key(k), 1)
        e.qmp("cont")
        end = time.time() + 20
        while e.pc() != PWRK_WAIT_PC and time.time() < end:
            time.sleep(0.02)
        e.qmp("qom-set", path="/machine/gpio", property="pwrk-pressed", value=True)
    return go


def by_power_key(a) -> dict:
    return {0x3E00: bytes([Path(a.eeprom).read_bytes()[0x3E00] & 0x7F])}


def stuffed(data: bytes) -> bytes:
    """Bytes from fa up are sent as ff 0x."""
    return b"".join(bytes([0xFF, x & 0xF]) if x >= 0xFA else bytes([x]) for x in data)


def unstuffed(data: bytes) -> bytes:
    out, it = bytearray(), iter(data)
    for x in it:
        out.append(0xF0 | next(it) if x == 0xFF else x)
    return bytes(out)


@scenario
def adjust_civ(r: Run) -> None:
    """The factory adjustment mode over CI-V: enter with 1A E0, read the calibration with 1A E6, leave with 1A E1."""
    e = r.start()
    eeprom = lambda: (e.dir / "ee.img").read_bytes()
    before, cal = eeprom(), e.mem(CAL, CAL_SIZE)
    print("1A E6 in normal mode:", (r.civ(0x1A, 0xE6, 0, 0, 16) or b"-").hex(" "))
    print("1A E0 with a wrong text:", (r.civ(0x1A, 0xE0, *b"SX-3765 adjust") or b"-").hex(" "))
    print("1A E0:", (r.civ(0x1A, 0xE0, *b"SX-3765 Adjust", wait=3000) or b"-").hex(" "), "run mode", e.mem(RUN_MODE, 1)[0])
    r.shot("adjust")
    for _ in range(10):                 # the OK for 1A E0 comes late, after the mode change
        if (r.civ(0x1A, 0xE4) or b"").startswith(b"\x1a\xe4"):
            break
    got = b""
    while len(got) < CAL_SIZE:
        n = min(16, CAL_SIZE - len(got))
        x = r.civ(0x1A, 0xE6, 0, *stuffed(bytes([len(got)])), n)
        if not x or x[0] != 0x1A:
            print("1A E6 at", len(got), "->", x)
            break
        head = 5 + (len(got) >= 0xFA)
        got += unstuffed(x[head:].rstrip(b"\xfd"))
    print("calibration read over CI-V equals the RAM copy:", got == cal, f"({len(got)} bytes)")
    print("EEPROM bytes changed in adjustment mode:", [hex(i) for i, (a, b) in enumerate(zip(before, eeprom())) if a != b][:40])
    print("1A E4 (result):", (r.civ(0x1A, 0xE4) or b"-").hex(" "))
    fw, item = Firmware(), lambda: e.mem(0x20390B18, 12)
    print("1A D5 (diode matrix):", (r.civ(0x1A, 0xD5) or b"-").hex(" "), "| 1A D6 (PA temperature input):", (r.civ(0x1A, 0xD6) or b"-").hex(" "))
    for n in (0, 1, 2, 5, 15, 21, 27, 66, 72):          # item number in BCD
        y = r.civ(0x1A, 0xE2, 0, *bcd(n, 1), wait=500)
        print(f"1A E2 item {n}:", (y or b"-").hex(" "), item().hex(), fw.item(item()[2]))
    print("1A E2 item 21 again:", (r.civ(0x1A, 0xE2, 0, *bcd(21, 1), wait=700) or b"-").hex(" "), item().hex())
    print("1A E3 (start):", (r.civ(0x1A, 0xE3, wait=300) or b"-").hex(" "), item().hex())
    e.wait(4000)
    print("1A E4 (result):", (r.civ(0x1A, 0xE4) or b"-").hex(" "), item().hex(), "| calibration changed at", [hex(i) for i, (a, b) in enumerate(zip(cal, e.mem(CAL, CAL_SIZE))) if a != b])
    y = r.civ(0x1A, 0xE6, 0, 0xB0, 1, 0x5A, wait=300)      # 0xb0 is not used by the firmware
    print("1A E6 write of 5a to unused byte b0:", (y or b"-").hex(" "), "RAM", e.mem(CAL + 0xB0, 1).hex(), "EEPROM", eeprom()[0x3EC0 + 0xB0 : 0x3EC0 + 0xB1].hex())
    r.civ(0x1A, 0xE6, 0, 0xB0, 1, cal[0xB0], wait=300)
    for _ in range(8):
        if r.civ(0x1A, 0xE1, wait=1000) == b"\xfb":
            break
    e.wait(4000)
    print("after 1A E1: run mode", e.mem(RUN_MODE, 1)[0], "frequency", (r.civ(3) or b"-").hex(" "))
    r.shot("adjust_left")
    print("EEPROM bytes changed after leaving:", [hex(i) for i, (a, b) in enumerate(zip(before, eeprom())) if a != b][:40])


@scenario
def hidden_screen(r: Run) -> None:
    """The copyright screen behind MY CALL = @@//@@//@@ and VOX/BK-IN, P.AMP/ATT, A/B and delta TX held at power-on."""
    keys = ("VOX/BK-IN", "P.AMP/ATT", "A/B", "ΔTX")
    for name, call in (("plain", b"OH0AAA    "), ("magic", b"@@//@@//@@")):
        e = r.start(eeprom_bytes={**by_power_key(r.a), MY_CALL_EEPROM: call}, power_on=held_at_power_on(*keys))
        for i in range(10):
            time.sleep(1)
            r.log(f"power on with four keys, {name}")
            r.shot(f"hidden_{name}_{i}")
        print(name, "MY CALL", e.mem(MY_CALL, 10), "flag 0x203902d8 =", e.mem(0x203902D8, 1).hex(), "run mode", e.mem(RUN_MODE, 1)[0],
              "screen", e.mem(RADIO + 0xB, 1)[0], "keys", e.mem(0x20390B00, 1).hex())
        for k in keys:
            e.fp._bit(*resolve_key(k), 0)
        e.wait(1500)
        r.shot(f"hidden_{name}_released")
        r.log("keys released")


@scenario
def mode5(r: Run) -> None:
    """Run mode 5: MENU and EXIT held at power-on."""
    e = r.start(eeprom_bytes=by_power_key(r.a), power_on=held_at_power_on("MENU", "EXIT"))
    for i in range(10):
        time.sleep(1)
        r.log("power on with MENU + EXIT")
        r.shot(f"mode5_{i}")
        print(i, "run mode", e.mem(RUN_MODE, 1)[0], "request", e.mem(0x20390310, 1)[0], "pc %x" % e.pc())
    for k in ("MENU", "EXIT"):
        e.fp._bit(*resolve_key(k), 0)
    e.wait(1500)
    r.log("keys released")
    r.shot("mode5_released")
    for x, y in ((240, 136), (40, 40), (440, 40), (40, 230), (440, 230)):
        r.touch(x, y)
    r.shot("mode5_touched")
    for k in ("QUICK", "MENU", "EXIT"):
        r.key(k)
    print("run mode", e.mem(RUN_MODE, 1)[0])
    r.shot("mode5_end")


@scenario
def adjust_settings(r: Run) -> None:
    """Do settings changed since power-on survive a visit to the adjustment mode over CI-V? And does it transmit?"""
    e = r.start()
    for c in ((0x14, 0x0C, 0x02, 0x00), (0x14, 0x09, 0x00, 0x50), (0x06, 3, 2), (0x05, 0, 0x30, 0x02, 0x07, 0), (0x16, 0x02, 2), (0x14, 0x0A, 0x00, 0x77)):
        r.civ(*c, wait=100)
    names = {"frequency": (3,), "mode": (4,), "key speed": (0x14, 0x0C), "CW pitch": (0x14, 9), "preamp": (0x16, 2), "RF power": (0x14, 0x0A)}
    look = lambda: {n: (r.civ(*c) or b"-").hex(" ") for n, c in names.items()}
    before, tx = look(), set()
    settings = e.mem(0x203DE4CC, 0x200)
    r.civ(0x1A, 0xE0, *b"SX-3765 Adjust")
    for _ in range(40):
        tx.add(e.mem(0x2039077E, 1)[0])
        e.wait(100)
    print("in adjustment mode:", e.mem(RUN_MODE, 1)[0] == 1, look())
    r.civ(0x1A, 0xE6, 0, 0, 16)
    r.civ(0x1A, 0xE1)
    e.wait(5000)
    r.civ(4)                            # the OK for 1A E1 can come this late
    after = look()
    for n in names:
        print(f"  {n}: {before[n]} -> {after[n]}", "" if before[n] == after[n] else "  CHANGED")
    now = e.mem(0x203DE4CC, 0x200)
    print("settings bytes that differ:", [(hex(i), a, b) for i, (a, b) in enumerate(zip(settings, now)) if a != b][:20])
    print("transmit states seen (bit 6 = receive):", [hex(x) for x in tx])


NOT_SWEPT = {(0x18, 0), (0x18, 1), (0x1A, 0xD0), (0x1A, 0xD1), (0x1A, 0xE0), (0x1C, 0)}      # power, resets, adjustment mode, transmit


def bcd(n: int, size: int) -> tuple[int, ...]:
    return tuple(bytes.fromhex(f"{n:0{2 * size}d}"))


def civ_table(e: Emulator) -> list[tuple]:
    """(command, subcommand or None, read length, shortest and longest set, can set, can read) from the firmware's table."""
    out = []
    for c in range(0x2B):
        h, q = struct.unpack("<B3xI", e.mem(CIV_COMMANDS + 8 * c, 8))
        if not h:
            continue
        subs = e.mem(q, 64).split(b"\xfd")[0] if q else [None]
        for k, s in enumerate(subs):
            f, setter, reader, _ = struct.unpack("<4I", e.mem(CIV_HANDLERS + 16 * (h + k), 16))
            out.append((c, None if s == 0xFE else s, f >> 7 & 3, f >> 9 & 0x1F, f >> 14 & 0x7F, setter != 0, reader != 0))
    return out


def read_and_write(r: Run, head: tuple, arg: tuple, size: int) -> str:
    """Read a value, write it back, write neighbours, restore it."""
    x = r.civ(*head, *arg)
    if x is None or x[:1] == b"\xfa":
        return "silent" if x is None else "refused"
    data = x[len(head) + len(arg):]
    if not data or not size:
        return "read"
    tries = [data] + [data[:-1] + bytes([v]) for v in (0, 1, 2, 3, 0x10, 0x50) if v != data[-1]][: 6 if len(data) == 1 else 2]
    done = [r.civ(*head, *arg, *v) for v in tries + [data]]
    return "silent" if None in done else f"{len(data)} bytes, {sum(d[:1] == b'\xfb' for d in done)} of {len(done)} writes accepted"


@scenario
def civ_all(r: Run) -> None:
    """Every command in the CI-V table except the menu settings (1A 05): read, write back, write neighbours."""
    e = r.start()
    for c, s, rl, lo, hi, setter, reader in civ_table(e):
        if (c, s) in NOT_SWEPT or (c, s) == (0x1A, 5):
            continue
        head = (c,) if s is None else (c, s)
        args = {0: [()], 1: [(0,), (1,), (2,)], 2: [bcd(n, 2) for n in (1, 2, 100, 101)] + [(b, k) for b in (3, 5, 11) for k in (1, 2, 3)],
                3: [bcd(n, 3) for n in (0, 1)]}[rl]
        got = []
        if reader:
            got = [read_and_write(r, head, a, hi if setter else 0) for a in args]
        elif setter:
            for v in ([()] if lo == 0 else []) + ([(x,) * max(lo, 1) for x in (0, 1, 2)] if hi else []):
                y = r.civ(*head, *v)
                got.append(y.hex() if y else "silent")
        print(bytes(head).hex(" "), "|", "; ".join(got), flush=True)
        if got and all(g == "silent" for g in got) and not r.civ(3, timeout=3):
            print("   no answer any more: restart")
            e = r.start()


def civ_menu(r: Run, first: int, last: int) -> None:
    e, known = r.start(), 0
    for n in range(first, last):
        got = read_and_write(r, (0x1A, 5), bcd(n, 2), 1)
        known += got not in ("refused", "silent")
        if got == "silent":
            print(f"1A 05 {n:04d}: no answer, restart", flush=True)
            e = r.start()
    print("menu settings that answered:", known, "of", last - first)
    e.wait(500)


@scenario
def civ_menu_1(r: Run) -> None:
    """Menu settings 1A 05 0000-0099."""
    civ_menu(r, 0, 100)


@scenario
def civ_menu_2(r: Run) -> None:
    """Menu settings 1A 05 0100-0239."""
    civ_menu(r, 100, 240)


@scenario
def transmit(r: Run) -> None:
    """Transmit and tune in every mode, CW text, voice memory, high SWR, no drive, hot PA."""
    e = r.start()
    for mode, name in ((3, "CW"), (7, "CW-R"), (4, "RTTY"), (8, "RTTY-R"), (1, "USB"), (0, "LSB"), (2, "AM"), (5, "FM")):
        r.civ(6, mode, 1, wait=200)
        for tail in ((0x16, 0x44, 1), (0x16, 0x45, 1), (0x16, 0x47, 1)):
            r.civ(*tail)
        r.civ(0x1C, 0, 1, wait=900)
        power, states = r.civ(0x15, 0x11), e.mem(0x2039077E, 1).hex()
        for m in (0x11, 0x12, 0x13, 0x14, 0x15, 0x16):
            r.civ(0x15, m)
        r.key("MULTI")
        r.key("EXIT")
        r.civ(0x1C, 0, 0, wait=300)
        print(name, "power reading", (power or b"-").hex(" "), "state", states)
    r.civ(6, 3, 1, wait=200)
    r.civ(0x16, 0x47, 2)
    r.civ(0x17, *b"CQ TEST DE OH0AAA", wait=4000)
    r.civ(0x17, 0xFF, wait=300)
    r.civ(6, 1, 1, wait=200)
    for what, kw in (("high SWR", dict(refl_pct=600)), ("SWR fold-back", dict(refl_pct=300)), ("cold PA", dict(an2=60)), ("warm PA", dict(an2=600)),
                     ("hot PA", dict(an2=900)), ("low supply", dict(an0=560)), ("over-current", dict(an1=900))):
        r.adc(refl_pct=1, an0=0xFFFF, an1=0xFFFF, an2=0xFFFF)
        r.civ(0x1C, 0, 1, wait=400)
        r.adc(**kw)
        e.wait(2500)
        print(what, "power", (r.civ(0x15, 0x11) or b"-").hex(" "), "SWR", (r.civ(0x15, 0x12) or b"-").hex(" "), "state", e.mem(0x2039077E, 1).hex())
        r.shot("tx_" + what.replace(" ", "_"))
        r.civ(0x1C, 0, 0, wait=500)
    r.adc(refl_pct=1, an0=0xFFFF, an1=0xFFFF, an2=0xFFFF)
    for c in ((0x1C, 1, 1), (0x1C, 1, 2), (0x28, 0, 1), (0x28, 0, 0), (0x2A, 1, 1), (0x2A, 1, 2), (0x2A, 1, 3), (0x2A, 1, 0)):
        print("CI-V", bytes(c).hex(" "), "->", (r.civ(*c, wait=2500) or b"-").hex(" "))


@scenario
def scans(r: Run) -> None:
    """All scan types with open and closed squelch, memories written first."""
    e = r.start()
    for ch, (mhz, mode) in enumerate(((3, 0), (7, 0), (14, 1), (21, 1), (28, 5), (50, 5)), 1):
        r.civ(5, 0, 0, ch << 4, mhz % 10 << 4 >> 4 | mhz // 10 << 4, 0)
        r.civ(6, mode, 1)
        r.civ(8, *bcd(ch, 2))
        r.civ(9)
        r.civ(0x0E, 0xB1, ch % 4)
    for memory in (False, True):
        for mode in (1, 5):
            r.civ(*((8,) if memory else (7,)))
            r.civ(6, mode, 1, wait=150)
            for kind in (1, 2, 3, 0x12, 0x13, 0x22, 0x23):
                y = r.civ(0x0E, kind)
                for squelch, level in ((255, 60), (0, 60), (128, 500), (255, 60)):
                    e.fp.rfsql(squelch)
                    r.adc(s_meter=level)
                    e.wait(350)
                    r.log(f"scan {kind:02x} knob {squelch}")
                e.fp.dial(20)
                e.wait(200)
                r.civ(0x0E, 0)
                print("memory" if memory else "VFO", "mode", mode, f"scan {kind:02x}:", (y or b"-").hex(" "))
    for c in ((0x0E, 0xD0), (0x0E, 0xD3), (0x0E, 0xB2, 1), (0x0E, 0xB2, 0), (0x0E, 0xA1), (0x0E, 0xA7)):
        r.civ(*c)


@scenario
def usb(r: Run) -> None:
    """The USB CI-V port: commands, scope data output, transceive."""
    # Menu settings in the EEPROM: "CI-V USB Port" = unlinked from REMOTE, "CI-V USB Baud Rate" = 115200, which scope data needs
    e = r.start(extra=("-chardev", "socket,id=usb,path=DIR/usb,server=on,wait=off", "-serial", "chardev:usb"),
                eeprom_bytes={SETTINGS_EEPROM + 0x5D: b"\x01\x05"})
    s = socket.socket(socket.AF_UNIX)
    s.connect(str(e.dir / "usb"))
    got = bytearray()

    def reader() -> None:               # QEMU stops the machine when nobody takes the bytes
        while data := s.recv(65536):
            got.extend(data)
    threading.Thread(target=reader, daemon=True).start()

    def usb_civ(*b: int) -> str:
        at = len(got)
        s.sendall(bytes([0xFE, 0xFE, 0x94, 0xE0, *b, 0xFD]))
        end = time.time() + 1.5
        while time.time() < end:
            for f in bytes(got[at:]).split(b"\xfd")[:-1]:
                if f[-1:] in (b"\xfb", b"\xfa") or f[f.rfind(b"\xfe") + 1:].startswith(bytes([0xE0, 0x94, *b[:1]])) and b"\x27\x00" not in f:
                    return f[f.rfind(b"\xfe") + 3:].hex(" ")
            time.sleep(0.02)
        return "-"

    for c in ((3,), (4,), (0x19, 0), (0x14, 0x0A), (0x27, 0x10), (0x27, 0x10, 1), (0x27, 0x14, 0, 1), (0x27, 0x14, 0, 0), (0x27, 0x11, 1)):
        print("USB", bytes(c).hex(" "), "->", usb_civ(*c))
        r.log("USB CI-V " + bytes(c).hex(" "))
    at = len(got)
    e.wait(4000)
    waves = [f[f.rfind(b"\xfe") + 1:] for f in bytes(got[at:]).split(b"\xfd") if b"\xe0\x94\x27\x00" in f]
    print("scope frames in 4 s:", len(waves), "longest", max(map(len, waves), default=0), "| first:", waves[0].hex(" ")[:90] if waves else "")
    r.log("scope data over USB")
    e.fp.dial(50)
    e.wait(500)
    r.log("dial with transceive")


@scenario
def power(r: Run) -> None:
    """Off and on again: by CI-V, by the power key, and while transmitting."""
    e = r.start()
    state = lambda: (e.mem(0x2039030F, 1)[0], "%x" % e.pc())
    print("running", state(), "18 00 ->", (r.civ(0x18, 0) or b"-").hex(" "))
    for i in range(6):
        time.sleep(1)
        r.log("switching off")
    print("off", state())
    r.shot("off")
    e.civ.s.sendall(b"\xfe" * 40)
    r.civ(0x18, 1)
    for i in range(12):
        time.sleep(1)
        r.log("switching on by CI-V")
    print("on by CI-V", state(), "frequency", (r.civ(3) or b"-").hex(" "))
    r.shot("on_again")
    for hold in (0.3, 2.5):
        e.qmp("qom-set", path="/machine/gpio", property="pwrk-pressed", value=True)
        time.sleep(hold)
        e.qmp("qom-set", path="/machine/gpio", property="pwrk-pressed", value=False)
        for i in range(6):
            time.sleep(1)
            r.log(f"power key {hold} s")
        print(f"power key {hold} s", state(), "frequency", (r.civ(3) or b"-").hex(" "))
        r.shot(f"power_key_{hold}")


def booted(r: Run, what: str, shot: str, seconds: int = 14, **kw) -> None:
    e = r.start(power_on=lambda e: e.qmp("cont"), **kw)
    for _ in range(seconds):
        time.sleep(1)
        r.log(what)
    print(what, "| run mode", e.mem(RUN_MODE, 1)[0], "screen", e.mem(RADIO + 0xB, 1)[0], "| CI-V", (r.civ(3) or b"-").hex(" "), flush=True)
    r.shot(shot)


@scenario
def faults(r: Run) -> None:
    """Starts with something broken: FPGA, DSP, clock, empty EEPROM."""
    booted(r, "FPGA dead", "fault_fpga", env={"RZA1H_FPGA_DEAD": "1"})
    booted(r, "DSP hung", "fault_dsp", env={"RZA1H_DSP_HUNG": "1"})
    booted(r, "clock lost its supply", "fault_rtc", env={"RZA1H_RTC_FLAGS": "0x3"})
    booted(r, "EEPROM erased", "fault_eeprom", seconds=20, eeprom_bytes={0: b"\xff" * 16384})


@scenario
def touch_calibration(r: Run) -> None:
    """Touch screen calibration, entered with MENU and EXIT at power-on: touch the shown squares one after another."""
    from PIL import Image
    e = r.start(eeprom_bytes=by_power_key(r.a), power_on=held_at_power_on("MENU", "EXIT"))
    time.sleep(6)
    for k in ("MENU", "EXIT"):
        e.fp._bit(*resolve_key(k), 0)
    e.wait(1000)
    for i in range(8):
        e.shot(e.dir / "t.png")
        im = Image.open(e.dir / "t.png").convert("L")
        box = [(x, y) for y in range(272) for x in range(480) if im.getpixel((x, y)) > 128 and not (100 < x < 380 and 110 < y < 160)]
        if not box or len(box) > 200:
            print("no square any more, bright pixels:", len(box))
            break
        x, y = (sum(q[k] for q in box) // len(box) for k in (0, 1))
        print("square", i, "at", x, y)
        r.touch(x, y, ms=600, settle=600)
    e.wait(3000)
    r.shot("touch_calibrated")
    print("run mode", e.mem(RUN_MODE, 1)[0], "CI-V", (r.civ(3) or b"-").hex(" "))


YES = (232, 192)


def open_sd_menu(r: Run, page: int = 1) -> Emulator:
    if not r.a.sd:
        sys.exit("this scenario needs --sd")
    e = r.e or r.start()
    e.wait(3000)
    r.key("MENU", settle=900)
    for x, y in ((180, 244), (430, 180), (448, 55), (448, 55), (448, 170), (150, 117), (448, 170 if page == 2 else 55)):
        r.touch(x, y, settle=900)
    return e


@scenario
def sd_card(r: Run) -> None:
    """SD card menu: save and load settings, card info, screen capture and its viewer, format, unmount."""
    e = open_sd_menu(r)
    dialog = lambda: e.mem(0x2039C584, 1)[0]
    for name, steps in (("save", ((150, 117), (150, 55), (440, 193), YES)), ("load", ((150, 55), (150, 55), (150, 55), YES)), ("info", ((150, 236),))):
        for x, y in steps:
            r.touch(x, y, settle=2500)
            print(name, (x, y), "screen", e.mem(RADIO + 0xB, 1)[0], "dialog", dialog())
        e.wait(5000)
        r.log(name)
        r.shot("sd_" + name)
        while e.mem(RADIO + 0xB, 1)[0] >= 0x13:
            r.key("EXIT", settle=700)
        r.key("MENU", settle=900)
        for x, y in ((430, 180), (448, 55), (448, 55), (448, 170), (150, 117), (448, 55)):
            r.touch(x, y, settle=900)
    r.touch(448, 170, settle=900)
    for name, steps in (("format", ((150, 180), YES)), ("unmount", ((150, 242), YES))):
        for x, y in steps:
            r.touch(x, y, settle=2500)
            print(name, (x, y), "dialog", dialog())
        e.wait(3000)
        r.log(name)
        r.shot("sd_" + name)


@scenario
def firmware_update(r: Run) -> None:
    """The radio's own update from the card (needs an image with IC-7300/*.dat, build_sdcard.py), with the backup it offers, until the restart."""
    e = open_sd_menu(r, 2)
    for x, y, ms, settle in ((150, 117, 80, 1200), (448, 170, 80, 1200), (219, 243, 80, 1500), (*YES, 80, 9000), (150, 55, 80, 4000), (219, 243, 1800, 1500)):
        r.touch(x, y, ms=ms, settle=settle)
        print((x, y), "screen", e.mem(RADIO + 0xB, 1)[0], "dialog", e.mem(0x2039C584, 1)[0], flush=True)
    r.shot("update_started")
    for i in range(36):
        time.sleep(5)
        r.log("updating")
        r.shot(f"update_{i:02d}")
        screen, answer = e.mem(RADIO + 0xB, 1)[0], r.civ(3)
        print(5 * (i + 1), "s: pc %x" % e.pc(), "screen", screen, "dialog", e.mem(0x2039C584, 1)[0], "CI-V", (answer or b"-").hex(" "), flush=True)
        if screen < 3 and answer:
            print("version in RAM:", re.findall(rb"1\.\d\d(?=M)", e.mem(0x20030000, 0x10000)), flush=True)
            break


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("scenario", choices=sorted(SCENARIOS))
    p.add_argument("--out", required=True)
    p.add_argument("--known")
    p.add_argument("--entries")
    p.add_argument("--sd")
    p.add_argument("--shots")
    p.add_argument("--eeprom", default=str(HERE / "riic2_eeprom_cal.img"))
    p.add_argument("--flash", default=str(FLASH))
    p.add_argument("--work", default=None, help="folder for temporary files")
    a = p.parse_args()
    r = Run(a, a.scenario)
    try:
        SCENARIOS[a.scenario](r)
    finally:
        r.finish()


if __name__ == "__main__":
    main()
