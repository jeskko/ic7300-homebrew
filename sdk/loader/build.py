#!/usr/bin/env python3
"""Build the homebrew loader firmware: a stock 1.42 or 1.43 container with sdk/loader/loader.c appended
and wired in. Flash the result once (SET > SD Card > Firmware Update); after that, apps are just
.BIN files in \\homebrew\\ on the SD card (sdk/tools/build_app.py), picked from SD Card > Homebrew Apps.

Usage:
    python3 sdk/loader/build.py [--wide-ssb] [--diodes WHICH] [container.dat] [output.dat]

Defaults to $ICOM_FW_DIR/7300_142.dat (default firmware/7300_142.dat) -> scratch/hb_loader_142.dat (repo-relative);
for 1.43 give its container, e.g. firmware/7300_143.dat -> scratch/hb_loader_143.dat. The version is read from the program.

Patches, all checked against the expected stock bytes first (addresses are 1.42's; sdk/tools/fwaddr.py has where they are in 1.43):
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

With --diodes (off by default), three:
  - the region diode scan (0x2003bb88) -> code that stores the given value, as if those diodes were fitted
  - both port setups (0x200b43cc, 0x200b4728): the matrix columns P5_0-P5_7 become inputs, so all 11 pins are free
WHICH is a list (401,403,405), the firmware's own number (0x40e5), or a radio's answer to CI-V 1A D5
(civ:0A0B0C0D0E0F, the 12 digits after 1A D5). See README.md: it decides where the radio may transmit.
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
sys.path.insert(0, str(SDK / "tools"))
import fwaddr  # noqa: E402
from icom_fw.container import pack, parse  # noqa: E402

BODY_BASE = 0x20005000
LOADER_ADDR = 0x20600000

IDLE_CALL_SITE = 0x20052f64
IDLE_CALL_ORIG = 0x20011384                        # bl civ_tx_pump
INPUT_CALL_SITE = 0x20052f24
INPUT_CALL_ORIG = 0x2002fca8                       # bl ui_input_poll_tick
AUDIO_CALL_SITE = 0x200606d8
AUDIO_CALL_ORIG = 0x2005fb28                       # bl ssif_rx0L_ring_push36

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
SHAPE_ORIG = 0x20027dec                            # bl

# --diodes. D401 + 3 * column + row is bit 8 * row + column (notes/diode-matrix.md).
DIODE_BITS = {401 + 3 * col + row: 8 * row + col for col in range(8) for row in range(3)}
DIODE_NUMBERS = {bit: d for d, bit in DIODE_BITS.items() if d <= 423}
SCAN_SITE = 0x2003bb88
SCAN_ORIG = bytes.fromhex("f84f2de90000a0e300008de50140a0e3")      # push; mov r0, #0; str r0, [sp]; mov r4, #1
SCAN_END = 0x2003bc44
SCAN_END_ORIG = bytes.fromhex("b4a1c7e1a81b9fe500009de5000081e5f88fbde8")  # ...; str r0, [r1]; pop
SCAN_RESULT_PTR = 0x2003c7f8                       # literal
SCAN_RESULT = 0x20390214
PORT_SETUPS = ((0x200b43cc, "07cca0e3", "ffc700e3"),   # mov ip, #0x700 -> movw ip, #0x7ff (PM5)
               (0x200b4728, "071ca0e3", "ff1700e3"))   # mov r1, #0x700 -> movw r1, #0x7ff (PM5 and PIBC5)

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


def parse_diodes(text: str) -> int:
    """The word that the firmware's diode scan would give, from any of the three ways to write it."""
    if text.lower().startswith("civ:"):
        d = re.sub(r"[\s:]", "", text[4:])
        if not re.fullmatch(r"(0[0-9a-fA-F]){6}", d):
            raise argparse.ArgumentTypeError("civ: needs the 12 digits after 1A D5, like 0A0B0C0D0E0F")
        rows = bytes.fromhex(d[1::2])              # each half byte comes as 0x; bits of a row in reverse order
        value = sum(int(f"{b:08b}"[::-1], 2) << (8 * i) for i, b in enumerate(rows))
    elif text.lower().startswith("0x"):
        try:
            value = int(text, 16)
        except ValueError:
            raise argparse.ArgumentTypeError(f"not a number: {text}") from None
    else:
        value = 0
        for t in text.upper().split(","):
            n = t.strip().removeprefix("D")
            if not n.isdigit() or int(n) not in DIODE_NUMBERS.values():
                raise argparse.ArgumentTypeError(f"no such diode: {t.strip() or text!r} (D401 to D423)")
            value |= 1 << DIODE_BITS[int(n)]
    if value & ~sum(1 << b for b in DIODE_NUMBERS):
        raise argparse.ArgumentTypeError(f"{value:#x} has bits that are no diode")
    return value


def fixed_diodes(value: int, site: int, pointer: int) -> bytes:
    """Replaces the scan: *pointer = value, and only the rows' input buffers on (PIBC5 = 0x700)."""
    movw = lambda rd, v: 0xe3000000 | (v >> 12) << 16 | rd << 12 | v & 0xfff  # noqa: E731
    movt = lambda rd, v: movw(rd, v) | 0x400000                               # noqa: E731
    return struct.pack("<9I", movw(0, value & 0xffff), movt(0, value >> 16),
                       0xe59f1000 | (pointer - (site + 16)),   # ldr r1, [pc, #...]
                       0xe5810000,                             # str r0, [r1]
                       movw(1, 0x7000), movt(1, 0xfcfe),
                       0xe3a00c07,                             # mov r0, #0x700
                       0xe1c101b4,                             # strh r0, [r1, #0x14]
                       0xe12fff1e)                             # bx lr


def build(container_in: Path, container_out: Path, wide_ssb: bool = False, diodes: int | None = None) -> None:
    body = bytearray(parse(container_in.read_bytes()).body.decompressed)
    version = fwaddr.detect(bytes(body))
    work = HERE / "build" / f"{version:x}{'_wide' if wide_ssb else ''}"
    work.mkdir(parents=True, exist_ok=True)
    loader, syms = compile_loader(work, [f"-DHB_FW_BUILD={version:#x}u"] + (["-DHB_WIDE_SSB"] if wide_ssb else []))
    action, idle, inp = syms["hb_menu_action"], syms["hb_idle_hook"], syms["hb_input_hook"]
    audio = syms["hb_audio_hook"]
    print(f"loader.c -> {len(loader)} bytes at {LOADER_ADDR:#x} "
          f"(hb_menu_action {action:#x}, hb_idle_hook {idle:#x}), for {version >> 8:x}.{version & 0xff:02x}")

    # From here on, addresses are this version's.
    here = lambda addr: fwaddr.at(addr, version)  # noqa: E731
    idle_site, input_site, audio_site = here(IDLE_CALL_SITE), here(INPUT_CALL_SITE), here(AUDIO_CALL_SITE)
    flags_site, registry = here(CATALOG_FLAGS_SITE), here(REGISTRY_SD_CARD)
    new_record, new_list_addr, new_label = here(NEW_CATALOG_RECORD), here(NEW_LIST_ADDR), here(NEW_LABEL_ADDR)
    gap_end = here(GAP_END)

    def at(addr: int, n: int) -> bytes:
        return bytes(body[addr - BODY_BASE:addr - BODY_BASE + n])

    def put(addr: int, data: bytes) -> None:
        body[addr - BODY_BASE:addr - BODY_BASE + len(data)] = data

    def word(addr: int) -> int:
        return struct.unpack("<I", at(addr, 4))[0]

    # Check everything we're about to overwrite is what we expect.
    for site, target, what in ((idle_site, IDLE_CALL_ORIG, "idle"), (input_site, INPUT_CALL_ORIG, "input"),
                               (audio_site, AUDIO_CALL_ORIG, "audio")):
        assert at(site, 4) == arm_bl(site, here(target)), f"{what} call site mismatch"
    assert at(flags_site, 4) == CATALOG_FLAGS_ORIG, "catalog flags consumer mismatch"
    assert word(registry) == REGISTRY_ORIG_COUNT, "SD CARD registry count mismatch"
    assert word(registry + 4) == here(REGISTRY_ORIG_LIST), "SD CARD registry list mismatch"
    assert new_label + len(LABEL) <= gap_end
    assert at(new_record, gap_end - new_record).count(0) == gap_end - new_record, "padding gap not empty"

    put(idle_site, arm_bl(idle_site, idle))
    put(input_site, arm_bl(input_site, inp))
    put(audio_site, arm_bl(audio_site, audio))
    put(flags_site, arm_bl(flags_site, syms["hb_catalog_flags_index"]))

    if wide_ssb:
        width_max, centre, shape = here(WIDTH_MAX_SITE), here(CENTRE_SITE), here(SHAPE_SITE)
        assert at(width_max, 6) == WIDTH_MAX_ORIG, "filter width table mismatch"
        assert at(centre, 8) == CENTRE_ORIG, "filter centre mismatch"
        assert at(shape, 4) == arm_bl(shape, here(SHAPE_ORIG)), "filter shape call site mismatch"
        put(width_max, WIDTH_MAX_WIDE)
        put(centre, arm_b(centre, syms["hb_filter_centre"]))
        put(shape, arm_bl(shape, syms["hb_filter_params"]))
        print("SSB filter widths up to 4.5 kHz")

    if diodes is not None:
        scan, end, pointer = here(SCAN_SITE), here(SCAN_END), here(SCAN_RESULT_PTR)
        assert at(scan, 16) == SCAN_ORIG and at(end, 20) == SCAN_END_ORIG, "diode scan mismatch"
        assert word(pointer) == SCAN_RESULT, "diode scan result pointer mismatch"
        put(scan, fixed_diodes(diodes, scan, pointer))
        for site, old, new in PORT_SETUPS:
            assert at(here(site), 4) == bytes.fromhex(old), "port 5 setup mismatch"
            put(here(site), bytes.fromhex(new))
        names = " ".join(f"D{DIODE_NUMBERS[b]}" for b in sorted(DIODE_NUMBERS, key=DIODE_NUMBERS.get) if diodes >> b & 1)
        print(f"region diodes fixed to {diodes:#x}: {names or 'none'}; P5_0-P5_10 are free")
        if not diodes >> DIODE_BITS[401] & 1:
            print("WARNING: without D401 the radio neither receives nor transmits above 30 MHz; every version has it")
        if not diodes >> DIODE_BITS[402] & 1:
            print("WARNING: without D402 transmit on 40 m goes up to 7.3 MHz in every region; every version has it")
        if not (diodes >> DIODE_BITS[419] & 1 and diodes >> DIODE_BITS[422] & 1):
            print("WARNING: without D419 and D422 transmit is not limited to your region's bands; every version has both")

    new_list = at(here(REGISTRY_ORIG_LIST), 4 * REGISTRY_ORIG_COUNT) + struct.pack("<I", 3 | (NEW_CATALOG_INDEX << 16))
    put(new_list_addr, new_list)
    put(new_label, LABEL)
    put(new_record, struct.pack("<5I", action, 0, FORMAT_FLAGS, new_label, new_label))
    put(registry, struct.pack("<2I", REGISTRY_ORIG_COUNT + 1, new_list_addr))

    pad = LOADER_ADDR - BODY_BASE - len(body)
    assert pad > 0
    new_body = bytes(body) + bytes(pad) + loader
    out = pack(container_in.read_bytes(), new_body)
    container_out.write_bytes(out)
    print(f"wrote {container_out} ({len(out)} bytes)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Build the homebrew loader firmware.")
    ap.add_argument("--wide-ssb", action="store_true", help="allow SSB filter widths up to 4.5 kHz")
    ap.add_argument("--diodes", type=parse_diodes, metavar="WHICH", help="don't read the region diodes, use these: a list "
                    "like 401,402,403, a number like 0x13fe9, or civ: and a radio's answer to CI-V 1A D5")
    ap.add_argument("container", nargs="?", type=Path, default=FW_DIR / "7300_142.dat")
    ap.add_argument("output", nargs="?", type=Path)
    args = ap.parse_args()
    ver = re.sub(r".*?(\d+)$", r"\1", args.container.stem)             # 7300_143.dat -> 143
    dst = args.output or REPO / "scratch" / f"hb_loader_{ver}{'_wide' if args.wide_ssb else ''}{'_diodes' if args.diodes is not None else ''}.dat"
    dst.parent.mkdir(parents=True, exist_ok=True)
    build(args.container, dst, args.wide_ssb, args.diodes)
