"""Shared QEMU launch helper for qemu-machine/'s tools.

Built 2026-09-09 alongside the job-ring-overflow fix (README-history.md's newest sections):
a real emulation-timing-realism fix paired with `ostm.c`'s real, schematic-confirmed
OSTM_FREQ_HZ. Before this, every tool script had its own copy-pasted `subprocess.Popen([...])`
launch line -- one shared place means a future machine-wide default only needs updating once.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
QEMU = HERE / "qemu-src" / "build" / "qemu-system-arm"
FLASH = HERE / "flash.bin"

# shift=1 = 2 ns per instruction, about the real 400 MHz Cortex-A9. sleep=off: an idle guest's clock goes
# exactly to its next timer, so a busy computer costs no ticks or audio. align=on: held to real time (needs
# icom-emu's patches: "incompatible" means setup.sh has to be run again). Scripts that should run as fast as
# they can leave align=on out. Never shift=auto: the screen stops after the splash (README-history.md).
DEFAULT_ICOUNT = "shift=1,sleep=off,align=on"


def launch_qemu(
    extra_args: list[str] | None = None,
    *,
    icount: str | None = DEFAULT_ICOUNT,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
) -> subprocess.Popen:
    """Launch a fresh `rz-a1h` QEMU instance stopped at reset (`-S -gdb tcp::1234`), with this
    machine's own recommended defaults plus whatever `extra_args` the caller needs (e.g.
    `-global rza1h-riic.image=...`).

    Pass `icount=None` to opt out (e.g. for an A/B comparison against the old, unthrottled
    timing model, or for a quick trial that never runs long enough to need it and would
    otherwise just run slower for no benefit).
    """
    args = [
        str(QEMU), "-M", "rz-a1h", "-nographic", "-kernel", str(FLASH),
        "-serial", "none", "-monitor", "none", "-S", "-gdb", "tcp::1234",
    ]
    if icount:
        args += ["-icount", icount]
    args += extra_args or []
    return subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
    )
