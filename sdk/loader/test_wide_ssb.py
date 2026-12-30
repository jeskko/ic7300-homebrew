#!/usr/bin/env python3
"""Emulator test for the loader's --wide-ssb build: opens the FILTER screen on the front panel, turns the
MAIN DIAL to widen SSB to 4.5 kHz, and checks the width, the DSP's 0x20 word and the reset to the default.

    python3 sdk/loader/build.py --wide-ssb
    emu/.venv/bin/python3 qemu-machine/tools/build_flash.py scratch/hb_loader_142_wide.dat flash_wide.bin
    python3 sdk/loader/test_wide_ssb.py flash_wide.bin [--shots DIR]

Runs in about a minute. Exits non-zero on the first failed check. The CI-V side (all widths, modes, PBT) is
covered by qemu-machine/tools/civ_dsp_sweep.py --flash FILE --steps FILE.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QM = HERE.parent.parent / "qemu-machine"
sys.path.insert(0, str(QM / "tools"))
from civ import Civ  # noqa: E402
from fp import FrontPanel  # noqa: E402
from qemu_launch import QEMU  # noqa: E402
from screenshot import qmp_cmd  # noqa: E402
from vdc5_framebuffer_peek import qmp_open  # noqa: E402

FILTER = 0x203deec8         # the active filter: +2 width, +0x12/+0x14 lower/upper edge (Hz)
FIL_ICON = (237, 16)        # main screen; a long touch opens the FILTER screen
BW, DEF = (288, 192), (288, 241)
LONG = 8                    # seconds; "1 second" for the radio, but a busy host runs the emulator slower than that


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("flash")
    ap.add_argument("--shots", type=Path, help="keep screenshots here")
    args = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="wide"))
    shots = args.shots or tmp
    shots.mkdir(parents=True, exist_ok=True)
    shutil.copy(QM / "riic2_eeprom.img", tmp / "e.img")
    log = open(tmp / "log", "w")
    proc = subprocess.Popen(
        [str(QEMU), "-M", "rz-a1h", "-nographic", "-kernel", args.flash, "-monitor", "none", "-icount", "shift=1",
         "-global", f"rza1h-riic.image={tmp}/e.img", "-qmp", f"unix:{tmp}/q.sock,server,nowait",
         "-chardev", f"socket,id=civ,path={tmp}/c.sock,server=on,wait=off", "-serial", "chardev:civ",
         "-chardev", f"socket,id=fpctl,path={tmp}/f.sock,server=on,wait=off"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log, env=dict(os.environ, RZA1H_DEBUG="dsp"))

    def filt() -> tuple[int, int, int]:
        s = qmp_open(str(tmp / "q.sock"))
        r = qmp_cmd(s, "human-monitor-command", **{"command-line": f"xp /24xb {FILTER:#x}"})
        s.close()
        b = bytes(int(x, 16) for x in re.findall(r"0x([0-9a-f]{2})\b", r["return"]))
        return struct.unpack_from("<H", b, 2)[0], *struct.unpack_from("<2h", b, 0x12)

    def shot(name: str) -> None:
        s = qmp_open(str(tmp / "q.sock"))
        qmp_cmd(s, "screendump", filename=str(tmp / "s.ppm"))
        s.close()
        subprocess.run(["magick", str(tmp / "s.ppm"), str(shots / f"{name}.png")], check=True)

    def word() -> int:
        return int(re.findall(r"cmd (20[0-9a-f]{6})", (tmp / "log").read_text(errors="replace"))[-1], 16)

    def check(cond: bool, what: str) -> None:
        print(("PASS " if cond else "FAIL ") + what, flush=True)
        if not cond:
            sys.exit(1)

    try:
        while not (tmp / "c.sock").exists():
            time.sleep(0.1)
        time.sleep(0.3)
        civ, fp = Civ(str(tmp / "c.sock")), FrontPanel(str(tmp / "f.sock"))
        t0 = time.time()
        while time.time() - t0 < 60 and not civ.cmd(0x03, timeout=2.0):
            time.sleep(0.5)
        time.sleep(4)
        civ.cmd(0x06, 0x01, 0x02)
        time.sleep(1)
        fp.touch(*FIL_ICON, LONG)
        time.sleep(1.5)
        shot("1-filter-screen")
        check(filt() == (2400, 300, 2700), f"USB FIL2 starts at 2.4 kHz: {filt()}")
        fp.touch(*BW, 0.8)
        time.sleep(1.5)

        def expect(want: tuple[int, int, int], w: int, what: str) -> None:
            t0 = time.time()
            while time.time() - t0 < 6 and (filt() != want or word() != w):
                time.sleep(0.3)
            check(filt() == want and word() == w, f"{what}: {filt()}, DSP {word():#x}")

        def dial_to(width: int) -> None:
            """A width step takes about ten dial counts."""
            for _ in range(80):
                if filt()[0] >= width:
                    return
                fp.dial(6)
                time.sleep(0.25)

        dial_to(3600)
        expect((3600, -300, 3300), 0x20826884, "MAIN DIAL to 3.6 kHz, as stock")
        shot("2-3k6")
        dial_to(3700)
        expect((3700, 0, 3700), 0x20028094, "one step more: 3.7 kHz, sharp")
        dial_to(4500)
        for _ in range(8):
            fp.dial(8)
            time.sleep(0.2)
        expect((4500, 0, 4500), 0x200280b4, "stops at 4.5 kHz")
        shot("3-4k5")
        fp.touch(*BW, 0.8)
        time.sleep(1)
        civ.cmd(0x06, 0x00, 0x02)
        expect((4500, 0, 4500), 0x20411800, "LSB: mirrored edges")
        civ.cmd(0x14, 0x07, 0x01, 0x92)
        expect((4500, 1150, 4500), 0x2042dcb4, "LSB with PBT1 up")
        shot("4-lsb-pbt")
        fp.touch(*DEF, LONG)
        expect((2400, 300, 2700), 0x20c2986c, "[DEF] goes back to 2.4 kHz")
        shot("5-def")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        shutil.rmtree(tmp)



if __name__ == "__main__":
    main()
