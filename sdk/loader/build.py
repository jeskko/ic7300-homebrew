#!/usr/bin/env python3
"""Build the homebrew loader firmware: a stock 1.42 container with sdk/loader/loader.c appended
and wired in. Flash the result once (SET > SD Card > Firmware Update); after that, apps are just
.BIN files in \\homebrew\\ on the SD card (sdk/tools/build_app.py), picked from SD Card > Homebrew Apps.

Usage:
    python3 sdk/loader/build.py [--wide-ssb] [container.dat] [output.dat]

Defaults to $ICOM_FW_DIR/7300_142.dat (default firmware/7300_142.dat) -> scratch/hb_loader_142.dat (repo-relative).

Patches, all checked against the expected stock bytes first:
  - main_idle_loop's `bl civ_tx_pump` (0x20052f64) -> `bl hb_idle_hook` (per-pass app tick)
  - main_idle_loop's `bl ui_input_poll_tick` (0x20052f24) -> `bl hb_input_hook` (input grab)
  - ssif0_rx_pump_dx_rec's `bl ssif_rx0L_ring_push36` (0x200606d8) -> `bl hb_audio_hook`
    (RX audio for the app, ABI v4; runs in the tick ISR)
  - the settings-row flags lookup's index multiply (0x20041430) -> `bl hb_catalog_flags_index`
    (stock code reads the catalog index as a u8; our rows are 0x881..0x88f)
  - SD CARD menu (g_settings_category_registry[0x18]): 8 -> 9 items, list pointer -> a copy
    with a "Homebrew Apps" row appended, whose catalog record's action is hb_menu_action.
    The list, label and record live in a confirmed-unused padding gap inside the image, so
    only the action pointer reaches into appended RAM. The 14 catalog slots after that record
    are left zero for the app picker's rows, which loader.c fills in at runtime (see
    sdk/examples/homebrew-apps-menu/README.md for why, and notes/ui-menu.md).

With --wide-ssb (off by default; without it the output is unchanged), three more:
  - the maximum filter width index for SSB and SSB data (0x2018d250): 40 (3.6 kHz) -> 49 (4.5 kHz)
  - the filter centre's SSB case (0x2002796c) -> `b hb_filter_centre`
  - the filter shape lookup in the DSP parameters (0x20052a34) -> `bl hb_filter_params`
"""

from __future__ import annotations

import argparse
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SDK = HERE.parent
REPO = SDK.parent
FW_DIR = Path(os.environ.get("ICOM_FW_DIR", REPO / "firmware"))
sys.path.insert(0, str(REPO / "tools"))
from icom_fw.container import pack, parse  # noqa: E402

BODY_BASE = 0x20005000
LOADER_ADDR = 0x20600000

IDLE_CALL_SITE = 0x20052f64
IDLE_CALL_ORIG = bytes.fromhex("06f9feeb")          # bl civ_tx_pump (0x20011384)
INPUT_CALL_SITE = 0x20052f24
INPUT_CALL_ORIG = bytes.fromhex("5f73ffeb")         # bl ui_input_poll_tick (0x2002fca8)
AUDIO_CALL_SITE = 0x200606d8
AUDIO_CALL_ORIG = bytes.fromhex("12fdffeb")         # bl ssif_rx0L_ring_push36 (0x2005fb28)

# retain the consumer's sentinel guard and replace only its
# catalog-index multiply with a thunk reading u16 val from the original row.
CATALOG_FLAGS_SITE = 0x20041430
CATALOG_FLAGS_ORIG = bytes.fromhex("000180e0")     # add r0, r0, r0, lsl #2

# --wide-ssb
WIDTH_MAX_SITE = 0x2018d250
WIDTH_MAX_ORIG = bytes([40, 40, 40, 31, 49, 0])    # by class: SSB, SSB data, CW, RTTY, AM, FM
WIDTH_MAX_WIDE = bytes([49, 49, 40, 31, 49, 0])    # index 49 = (49 - 4) * 100 Hz
CENTRE_SITE = 0x2002796c
CENTRE_ORIG = bytes.fromhex("dc0500e31080bde8")    # movw r0, #1500; pop {r4, pc}
SHAPE_SITE = 0x20052a34
SHAPE_ORIG = bytes.fromhex("ec54ffeb")             # bl 0x20027dec

REGISTRY_SD_CARD = 0x20199500
REGISTRY_ORIG_COUNT = 8
REGISTRY_ORIG_LIST = 0x201990bc

CATALOG_BASE = 0x2018ed48
NEW_CATALOG_INDEX = 0x881                          # the Homebrew Apps row
APP_ROW_SLOTS = 14                                 # 0x882.., filled at runtime (loader.c MAX_APPS)
NEW_CATALOG_RECORD = CATALOG_BASE + NEW_CATALOG_INDEX * 20
NEW_LIST_ADDR = NEW_CATALOG_RECORD + 20 * (1 + APP_ROW_SLOTS)
NEW_LABEL_ADDR = NEW_LIST_ADDR + 36
GAP_END = 0x201998cc
FORMAT_FLAGS = 0x00010700
LABEL = b"Homebrew Apps\0"

CFLAGS = [
    "-mcpu=cortex-a9", "-marm", "-mfloat-abi=soft", "-Os", "-std=c11", "-Wall", "-Wextra",
    "-ffreestanding", "-fno-builtin", "-nostdlib", "-fno-pic", f"-I{SDK / 'include'}",
]


def compile_loader(work: Path, defines: list[str]) -> tuple[bytes, dict[str, int]]:
    elf = work / "loader.elf"
    subprocess.run(["arm-none-eabi-gcc", *CFLAGS, *defines, "-T", str(HERE / "loader.ld"),
                    str(HERE / "loader.c"), "-lgcc", "-o", str(elf)], check=True)
    blob = work / "loader.bin"
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", str(elf), str(blob)], check=True)
    nm = subprocess.run(["arm-none-eabi-nm", str(elf)], check=True, capture_output=True,
                        text=True).stdout
    syms = {m.group(2): int(m.group(1), 16)
            for m in (re.match(r"^([0-9a-fA-F]+)\s+\S+\s+(\S+)$", l) for l in nm.splitlines()) if m}
    return blob.read_bytes(), syms


def arm_bl(site: int, target: int, opcode: int = 0xeb000000) -> bytes:
    off = (target - (site + 8)) >> 2
    assert -(1 << 23) <= off < (1 << 23)
    return struct.pack("<I", opcode | (off & 0xffffff))


def arm_b(site: int, target: int) -> bytes:
    return arm_bl(site, target, 0xea000000)


def build(container_in: Path, container_out: Path, wide_ssb: bool = False) -> None:
    work = HERE / "build"
    work.mkdir(exist_ok=True)
    loader, syms = compile_loader(work, ["-DHB_WIDE_SSB"] if wide_ssb else [])
    action, idle, inp = syms["hb_menu_action"], syms["hb_idle_hook"], syms["hb_input_hook"]
    audio = syms["hb_audio_hook"]
    print(f"loader.c -> {len(loader)} bytes at {LOADER_ADDR:#x} "
          f"(hb_menu_action {action:#x}, hb_idle_hook {idle:#x})")

    body = bytearray(parse(container_in.read_bytes()).body.decompressed)

    def at(addr: int, n: int) -> bytes:
        return bytes(body[addr - BODY_BASE:addr - BODY_BASE + n])

    def put(addr: int, data: bytes) -> None:
        body[addr - BODY_BASE:addr - BODY_BASE + len(data)] = data

    def word(addr: int) -> int:
        return struct.unpack("<I", at(addr, 4))[0]

    # Check everything we're about to overwrite is what we expect (i.e. this is 1.42).
    assert at(IDLE_CALL_SITE, 4) == IDLE_CALL_ORIG, "idle call site mismatch -- wrong version?"
    assert at(INPUT_CALL_SITE, 4) == INPUT_CALL_ORIG, "input call site mismatch -- wrong version?"
    assert at(AUDIO_CALL_SITE, 4) == AUDIO_CALL_ORIG, "audio call site mismatch -- wrong version?"
    assert at(CATALOG_FLAGS_SITE, 4) == CATALOG_FLAGS_ORIG, "catalog flags consumer mismatch"
    assert word(REGISTRY_SD_CARD) == REGISTRY_ORIG_COUNT, "SD CARD registry count mismatch"
    assert word(REGISTRY_SD_CARD + 4) == REGISTRY_ORIG_LIST, "SD CARD registry list mismatch"
    assert NEW_LABEL_ADDR + len(LABEL) <= GAP_END
    assert at(NEW_CATALOG_RECORD, GAP_END - NEW_CATALOG_RECORD).count(0) == GAP_END - NEW_CATALOG_RECORD, \
        "padding gap not empty"

    put(IDLE_CALL_SITE, arm_bl(IDLE_CALL_SITE, idle))
    put(INPUT_CALL_SITE, arm_bl(INPUT_CALL_SITE, inp))
    put(AUDIO_CALL_SITE, arm_bl(AUDIO_CALL_SITE, audio))
    put(CATALOG_FLAGS_SITE, arm_bl(CATALOG_FLAGS_SITE, syms["hb_catalog_flags_index"]))

    if wide_ssb:
        assert at(WIDTH_MAX_SITE, 6) == WIDTH_MAX_ORIG, "filter width table mismatch"
        assert at(CENTRE_SITE, 8) == CENTRE_ORIG, "filter centre mismatch"
        assert at(SHAPE_SITE, 4) == SHAPE_ORIG, "filter shape call site mismatch"
        put(WIDTH_MAX_SITE, WIDTH_MAX_WIDE)
        put(CENTRE_SITE, arm_b(CENTRE_SITE, syms["hb_filter_centre"]))
        put(SHAPE_SITE, arm_bl(SHAPE_SITE, syms["hb_filter_params"]))
        print("SSB filter widths up to 4.5 kHz")

    new_list = at(REGISTRY_ORIG_LIST, 4 * REGISTRY_ORIG_COUNT) + struct.pack("<I", 3 | (NEW_CATALOG_INDEX << 16))
    put(NEW_LIST_ADDR, new_list)
    put(NEW_LABEL_ADDR, LABEL)
    put(NEW_CATALOG_RECORD, struct.pack("<5I", action, 0, FORMAT_FLAGS, NEW_LABEL_ADDR, NEW_LABEL_ADDR))
    put(REGISTRY_SD_CARD, struct.pack("<2I", REGISTRY_ORIG_COUNT + 1, NEW_LIST_ADDR))

    pad = LOADER_ADDR - BODY_BASE - len(body)
    assert pad > 0
    new_body = bytes(body) + bytes(pad) + loader
    out = pack(container_in.read_bytes(), new_body)
    container_out.write_bytes(out)
    print(f"wrote {container_out} ({len(out)} bytes)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build the homebrew loader firmware.")
    ap.add_argument("--wide-ssb", action="store_true", help="allow SSB filter widths up to 4.5 kHz")
    ap.add_argument("container", nargs="?", type=Path, default=FW_DIR / "7300_142.dat")
    ap.add_argument("output", nargs="?", type=Path)
    args = ap.parse_args()
    dst = args.output or REPO / "scratch" / ("hb_loader_142_wide.dat" if args.wide_ssb else "hb_loader_142.dat")
    dst.parent.mkdir(parents=True, exist_ok=True)
    build(args.container, dst, args.wide_ssb)
