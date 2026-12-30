#!/usr/bin/env python3
"""Play through Icom's factory adjustment mode in the emulator and keep the calibrated EEPROM.

Built 2026-12-31. The firmware's own routine does the work: the script powers the machine on with
MENU + FUNCTION held and the [REMOTE] jack shorted, walks the menus by touch, turns the dial where
the service manual says to, and presses SET. What it measures comes from the PA board stand-in in
src/adc.c. The numbers there are guesses, so the result is a plausible calibration for the emulator
and says nothing about a real radio. Registers: notes/calibration.md.

The item names, the default calibration and the dial targets are read from your own firmware image.

Usage: adjust_mode.py [--menus ID,Power,...] [--out EEPROM.img] [--shots DIR]
       --menus: any of ID Power ALC DRIVE SWR IdAPC TUNER REF Gain SMeter (default: all, in order)
A power-on takes about 20 s, all menus about 5 minutes.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fp import FrontPanel  # noqa: E402
from qemu_launch import FLASH, HERE, QEMU  # noqa: E402

BODY = HERE.parent / "scratch/unpacked/142/body.bin"        # firmware 1.42, base 0x20005000
BASE = 0x20005000
ROM_CAL, ITEMS, STEPS = 0x20189740, 0x20188EC8, 0x201892F6
CAL, CAL_SIZE, CAL_EEPROM = 0x203DEE04, 0xB4, 0x3EC0
STATE = 0x20390B18                   # menu, index, item, running step type, step, .., .., .., base step (16 bit), result
MODE, TONE, ANALOG = 0x203902DE, 0x203900FF, 0x203DF194
PWRK_WAIT_PC = 0x20029B18
MENUS = {"ID": (2, 0), "Power": (2, 1), "ALC": (2, 2), "DRIVE": (2, 3), "SWR": (2, 4), "IdAPC": (2, None),
         "TUNER": (3, 0), "REF": (3, 1), "Gain": (4, 0), "SMeter": (4, 1)}
FIRST_ITEM = {"ID": 0x15, "Power": 0x1B, "ALC": 0x36, "DRIVE": 0x39, "SWR": 0x3C, "IdAPC": 0x3F,
              "TUNER": 0x40, "REF": 0x42, "Gain": 0x44, "SMeter": 0x48}
# Drive in percent for the DSP's test tone levels in SSB; a full carrier (CW, RTTY) counts as 188.
SSB_DRIVE = {0x00: 40, 0x0D: 71, 0x4D: 188, 0x80: 210}


def button(i: int | None) -> tuple[int, int]:
    return (430, 188) if i is None else (48 + 96 * i, 254)


def until(cond, timeout: float, step: float = 0.03) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return False


class Radio:
    def __init__(self, eeprom: Path):
        self.dir = Path(tempfile.mkdtemp(prefix="adj"))
        self.eeprom = self.dir / "eeprom.img"
        data = bytearray(eeprom.read_bytes())
        data[0x3FC0:0x3FD0] = bytes(16)      # no signature: the firmware writes its default calibration
        self.eeprom.write_bytes(data)
        d = self.dir
        self.proc = subprocess.Popen(
            [str(QEMU), "-M", "rz-a1h", "-nographic", "-kernel", str(FLASH), "-serial", "none", "-monitor", "none",
             "-drive", f"if=none,id=ee,format=raw,file={self.eeprom}", "-global", "rza1h-riic.eeprom-drive=ee",
             "-icount", "shift=1,sleep=off", "-S", "-qmp", f"unix:{d}/qmp,server=on,wait=off",
             "-chardev", f"socket,id=fpctl,path={d}/fp,server=on,wait=off"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(d / "log", "w"),
            env=dict(os.environ, RZA1H_DEBUG="sr595"))
        if not until(lambda: (d / "qmp").exists() and (d / "fp").exists(), 10):
            raise RuntimeError("QEMU did not start: " + (d / "log").read_text()[-500:])
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(str(d / "qmp"))
        self.io = self.sock.makefile("rw")
        self.io.readline()
        self.qmp("qmp_capabilities")
        self.fp = FrontPanel(str(d / "fp"))
        self.props: dict[str, int] = {}

    def qmp(self, cmd: str, **args):
        self.io.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.io.flush()
        while True:
            r = json.loads(self.io.readline())
            if "error" in r:
                raise RuntimeError(r["error"])
            if "return" in r:
                return r["return"]

    def set(self, dev: str, prop: str, value) -> None:
        if self.props.get(prop) != value:
            self.qmp("qom-set", path=f"/machine/{dev}", property=prop, value=value)
            self.props[prop] = value

    def mem(self, addr: int, size: int) -> bytes:
        self.qmp("pmemsave", val=addr, size=size, filename=str(self.dir / "mem"))
        return (self.dir / "mem").read_bytes()

    def pc(self) -> int:
        return int(self.qmp("human-monitor-command", **{"command-line": "info registers"}).split("R15=")[1][:8], 16)

    def shot(self, path: Path) -> None:
        from PIL import Image
        self.qmp("screendump", filename=str(self.dir / "s.ppm"))
        Image.open(self.dir / "s.ppm").save(path)

    def state(self) -> bytes:
        return self.mem(STATE, 12)

    def forward(self) -> int:
        return struct.unpack("<H", self.mem(ANALOG, 2))[0]

    def enter(self) -> None:
        self.set("gpio", "remote-shorted", True)
        self.fp.raw("bit 0d 3 1")
        self.fp.raw("bit 0d 4 1")
        self.qmp("cont")
        until(lambda: self.pc() == PWRK_WAIT_PC, 15)
        self.set("gpio", "pwrk-pressed", True)
        if not until(lambda: self.mem(MODE, 1)[0] == 1, 60, 0.3):
            raise RuntimeError("the adjustment mode did not open")
        time.sleep(2)
        self.fp.raw("bit 0d 3 0")
        self.fp.raw("bit 0d 4 0")

    def goto(self, name: str) -> bool:
        main, sub = MENUS[name]
        for _ in range(12):
            s = self.state()
            if s[0] == 0 and s[2] == 0:
                break
            self.fp.press("EXIT")
            time.sleep(0.5)
        for _ in range(12):                 # the first touches fall on the splash screen
            self.fp.touch(*button(main))
            if until(lambda: self.state()[2] == main + 1, 1.5):
                break
        for _ in range(5):
            self.fp.touch(*button(sub))
            if until(lambda: self.state()[2] == FIRST_ITEM[name], 1.5):
                return True
        return False

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait(10)


class Firmware:
    def __init__(self):
        self.d = BODY.read_bytes()
        self.cal = self.at(ROM_CAL, CAL_SIZE)

    def at(self, addr: int, size: int) -> bytes:
        return self.d[addr - BASE:addr - BASE + size]

    def item(self, i: int) -> tuple[str, int]:
        _, _, knob, ptr = struct.unpack("<HBBI", self.at(ITEMS + 8 * i, 8))
        s = self.d[ptr - BASE:ptr - BASE + 40]
        return s[:s.index(0)].decode("latin1").strip(), knob

    def power_target(self, name: str) -> int | None:
        """Forward power to dial in: what the default calibration has for that number of watts."""
        for r, band in enumerate(("HF", "50M", "70M")):
            forl = struct.unpack("<5H", self.cal[6 + 10 * r:16 + 10 * r])
            for text, value in ((f"POWER {band} 1%", forl[1]), (f"POWER {band} 10%", forl[2]),
                                (f"POWER {band} TUNE", forl[2]), (f"POWER {band} 50%", forl[3]),
                                (f"POWER {band} 100%", forl[4]), (f"TX Total {band} Gain", forl[3]),
                                (f"POWER AM Ratio {band}", forl[3] // 2)):
                if name == text:
                    return value
        return None


def feed(radio: Radio, fw: Firmware, item: int) -> None:
    """Set the parts of the analog model that the emulator can't work out itself."""
    s = radio.state()
    step = struct.unpack("<H", s[8:10])[0] + s[4]
    ssb = fw.at(STEPS + 6 * step, 2)[1] & 0xF == 1
    radio.set("adc", "audio-pct", SSB_DRIVE.get(radio.mem(TONE, 1)[0], 100) if ssb else 188)
    radio.set("adc", "refl-pct", 125 if 0x3C <= item <= 0x3E else 1)      # SWR items: mismatch switched in
    s9, s960 = struct.unpack("<2H", fw.cal[2:6])
    radio.set("adc", "s-meter", {0x44: 800, 0x46: 800, 0x48: s9, 0x49: s960}.get(item, 60))


def run_menu(radio: Radio, fw: Firmware, name: str, shots: Path | None) -> int:
    failed = 0
    if not radio.goto(name):
        print(f"{name}: could not open the menu")
        return 1
    while True:
        item = radio.state()[2]
        text, knob = fw.item(item)
        time.sleep(0.5)
        feed(radio, fw, item)
        time.sleep(0.3)
        target = fw.power_target(text)
        if knob and target:
            for _ in range(60):
                diff = target - radio.forward()
                if abs(diff) <= 5:
                    break
                radio.fp.dial((1 if diff > 0 else -1) * max(1, min(20, abs(diff) // 6)))
                time.sleep(0.4)
        before = radio.mem(CAL, CAL_SIZE)
        ran = False
        for _ in range(4):
            old = radio.state()[10]
            radio.fp.touch(*button(4), hold_s=0.12)
            # pressed: the result byte is cleared, a step runs, or the next item is up already
            ran = until(lambda: (lambda q: q[3] or q[2] != item or (old and not q[10]))(radio.state()), 1.5, 0.01)
            if ran:
                break
        end = time.time() + (240 if 0x39 <= item <= 0x3B else 60)        # DRIVE steps through every band
        while ran and time.time() < end:
            feed(radio, fw, item)
            q = radio.state()
            if q[2] != item or (not q[3] and q[10]):
                break
        q = radio.state()
        after = radio.mem(CAL, CAL_SIZE)
        ok = ran and (q[2] != item or q[10] == 1)
        failed += not ok
        changed = " ".join(f"{i:02x}:{before[i]}->{after[i]}" for i in range(CAL_SIZE) if before[i] != after[i])
        print(f"{name:7} {item:02x} {text:24} {'ok' if ok else 'FAILED' if ran else 'SET not taken'}  {changed}", flush=True)
        if shots:
            radio.shot(shots / f"{item:02x}.png")
        if q[2] == item:                    # last item, or a failure: go on by hand
            radio.fp.touch(*button(1), hold_s=0.12)
            if not until(lambda: radio.state()[2] != item, 1.5):
                return failed
        if radio.state()[0] == 0 or not in_menu(name, radio.state()[2]):
            return failed


def in_menu(name: str, item: int) -> bool:
    first = FIRST_ITEM[name]
    later = [v for v in FIRST_ITEM.values() if v > first]
    return first <= item < min(later, default=0x4A)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--menus", default=",".join(MENUS))
    ap.add_argument("--eeprom", type=Path, default=HERE / "riic2_eeprom.img", help="image to start from")
    ap.add_argument("--out", type=Path, help="save the EEPROM here afterwards")
    ap.add_argument("--shots", type=Path, help="save a screenshot after each item here")
    args = ap.parse_args()
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    fw, failed = Firmware(), 0
    radio = Radio(args.eeprom)
    try:
        radio.enter()
        print("default calibration loaded:", radio.mem(CAL, CAL_SIZE) == fw.cal)
        for name in args.menus.split(","):
            failed += run_menu(radio, fw, name, args.shots)
        time.sleep(1)
        cal = radio.mem(CAL, CAL_SIZE)
        saved = radio.eeprom.read_bytes()[CAL_EEPROM:CAL_EEPROM + CAL_SIZE]
        print("EEPROM matches RAM:", saved == cal, " failed items:", failed)
        if args.out:
            shutil.copy(radio.eeprom, args.out)
    finally:
        radio.close()
        shutil.rmtree(radio.dir, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
