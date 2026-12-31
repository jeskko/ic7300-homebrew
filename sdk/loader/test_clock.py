#!/usr/bin/env python3
"""Emulator test for hb_clock32() (sdk/runtime/clock.c), after the one in the OpenHamShack fork.

The test app (test_apps/clock) reads the clock back to back from its main loop and, at the same time, from the
audio hook in the 250 us interrupt, where the timer can have started over before the RTOS has counted the tick.
Checks: the clock never runs backwards, each reading lies within its tick, it keeps the rate of QEMU's own clock,
and the corrections it needs did happen. About a minute.

    python3 sdk/loader/test_clock.py FLASH.bin SCRATCHDIR

FLASH.bin has the loader (qemu-machine/tools/build_flash.py).
"""
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import test_emu as lt  # noqa: E402

HZ = 32_000_000
READER = struct.Struct("<5I?")                  # main.c's struct reader: n, back, off, max_step, last, have


def main() -> None:
    flash, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    app_bin, card = out / "CLOCK.BIN", out / "sdcard.img"
    src = HERE / "test_apps" / "clock"
    run = lambda *c: subprocess.run([str(x) for x in c], check=True, stdout=subprocess.DEVNULL)
    run(sys.executable, REPO / "sdk/tools/build_app.py", "--keep", src / "build", "-o", app_bin, src / "main.c")
    run(sys.executable, REPO / "qemu-machine/tools/build_sdcard.py", "-o", card, "--size-mb", "128")
    run("mmd", "-i", f"{card}@@1M", "::homebrew")
    run("mcopy", "-i", f"{card}@@1M", app_bin, "::homebrew/")
    api = lt.nm(HERE / "build/142/loader.elf")["g_api"]
    app = lt.nm(src / "build/app.elf")
    for p in (lt.QMP, lt.FPS):
        Path(p).unlink(missing_ok=True)
    proc = subprocess.Popen([str(lt.QEMU), "-M", "rz-a1h", "-display", "none", "-monitor", "none", "-serial", "none",
                             "-kernel", str(flash), "-global", f"rza1h-riic.image={REPO}/qemu-machine/riic2_eeprom.img",
                             "-qmp", f"unix:{lt.QMP},server,nowait", "-chardev",
                             f"socket,id=fpctl,path={lt.FPS},server=on,wait=off", "-icount", "shift=1,sleep=off",
                             "-drive", f"if=sd,format=raw,file={card}"], stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    check = lt.check
    try:
        time.sleep(3)
        emu = lt.Emu(out)
        emu.settle(9)
        emu.press("MENU")
        for x, y in ((430, 180), (448, 170), (150, 117), (448, 170), (448, 170)):    # SET, 2/2, SD Card, 2/3, 3/3
            emu.touch(x, y)
        emu.touch(150, 55, 3.0)                                                     # Homebrew Apps
        check(lt.picker_labels(emu) == [b"CLOCK"], "picker lists CLOCK")
        emu.touch(150, lt.ROW_Y[0], 1.0)
        for _ in range(60):
            if emu.word(api + 8):
                break
            time.sleep(0.5)
        check(emu.word(api + 16) == app["isr"], "app resident, its reader is on the audio hook")
        emu.settle(1)

        def snap():
            """Both readers, the two correction counters and QEMU's clock, with the guest stopped."""
            q = lt.qmp_open(lt.QMP)
            hmp = lambda c: lt.qmp_cmd(q, "human-monitor-command", **{"command-line": c})["return"]
            lt.qmp_cmd(q, "stop")
            mem = lambda s, n: bytes(int(b, 16) for b in re.findall(r"0x([0-9a-f]{2})\b", hmp(f"xp /{n}xb {app[s]:#x}")))
            v = (READER.unpack(mem("g_isr", READER.size)), READER.unpack(mem("g_ui", READER.size)),
                 struct.unpack("<I", mem("hb__clock_owed_gic", 4))[0], struct.unpack("<I", mem("hb__clock_owed_seen", 4))[0],
                 lt.qmp_cmd(q, "qom-get", path="/machine", property="vclock-ms")["return"])
            lt.qmp_cmd(q, "cont")
            q.close()
            return v

        a = snap()
        # The tick (32001 counts) drifts by 1 count per ms against the reader's 8000-count interrupt, so they
        # only meet once in 8 s: a shorter wait finds corrections by luck.
        emu.settle(9)
        b = snap()
        for name, x, y in (("interrupt", a[0], b[0]), ("main loop", a[1], b[1])):
            print(f"     {name}: {y[0] - x[0]} readings, largest step {y[3] / HZ * 1e3:.2f} ms")
            check(y[0] > x[0] and y[1] == 0, "  ...never backwards")
            check(y[2] == 0, "  ...each within its tick")
        print(f"     corrections: {b[2] - a[2]} from the interrupt controller, {b[3] - a[3]} from an earlier reading")
        check(b[2] > a[2], "corrections happened")
        clock, vm = ((b[0][4] - a[0][4]) & 0xffffffff) / HZ * 1e3, b[4] - a[4]
        check(abs(clock - vm) < 3, f"clock advanced {clock:.2f} ms, QEMU's clock {vm:.2f} ms")
        emu.press("EXIT")
        check(emu.word(api + 8) == 0 and emu.word(api + 16) == 0, "EXIT: app and hook gone")
        print("all checks passed")
    finally:
        proc.terminate()
        proc.wait()


if __name__ == "__main__":
    main()
