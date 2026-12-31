#!/usr/bin/env python3
"""Compares tools/diodes.py with the firmware's own code: runs the 1.42 functions in the unicorn CPU emulator for every
combination of the diodes they read. Needs `pip install unicorn` and body.bin of 1.42 (tools/icom_fw, `unpack`).

    python3 tools/diodes_check.py [scratch/unpacked/142/body.bin]
"""

from __future__ import annotations

import itertools
import struct
import sys
from pathlib import Path

import unicorn as uc
from unicorn import arm_const as reg

import diodes

BASE, WORD, RX, TX, CODE = 0x20005000, 0x20390214, 0x203d9f88, 0x203d9ff4, 0x20390212
STOP, STACK = 0x60000000, 0x20900000


class Firmware:
    def __init__(self, body: bytes):
        self.mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
        self.mu.mem_map(0x20000000, 0xA00000)
        self.mu.mem_map(STOP, 0x1000)
        self.mu.mem_write(BASE, body)
        self.mu.mem_write(0x20390000, bytes(0x8000))
        self.mu.mem_write(0x203d9000, bytes(0x6000))

    def call(self, address: int, *args: int) -> int:
        self.mu.reg_write(reg.UC_ARM_REG_SP, STACK)
        for r, a in zip((reg.UC_ARM_REG_R0, reg.UC_ARM_REG_R1), args):
            self.mu.reg_write(r, a)
        self.mu.reg_write(reg.UC_ARM_REG_LR, STOP)
        self.mu.emu_start(address, STOP, count=1_000_000)
        assert self.mu.reg_read(reg.UC_ARM_REG_PC) == STOP, f"{address:#x} didn't return"
        return self.mu.reg_read(reg.UC_ARM_REG_R0)

    def ranges(self, address: int) -> list[tuple[int, int]]:
        out = []
        while (r := struct.unpack("<2I", self.mu.mem_read(address, 8)))[0] != 0xffffffff:
            out.append(r)
            address += 8
        return out

    def set(self, word: int) -> None:
        self.mu.mem_write(WORD, struct.pack("<I", word))
        self.call(0x2003c0ec)                               # region_band_tables_build


def main() -> None:
    default = Path(__file__).resolve().parent.parent / "scratch/unpacked/142/body.bin"
    fw = Firmware(Path(sys.argv[1] if len(sys.argv) > 1 else default).read_bytes())
    count = 0
    for bits in itertools.product((0, 1), repeat=10):       # D401 D404 D407 D410 D413 D416 D419 D422, D402 D405
        word = sum(b << i for i, b in enumerate(bits))
        fw.set(word)
        got = {
            "region code": (fw.mu.mem_read(CODE, 1)[0], diodes.region_code(word)),
            "receive": (fw.ranges(RX), diodes.rx_ranges(word)),
            "transmit": (fw.ranges(TX), diodes.tx_ranges(word)),
            "70 MHz": (bool(fw.call(0x2003c634)), diodes.has_70mhz(word)),
            "hidden items": ({i for i in range(0x146) if fw.call(0x2003df34, i)}, diodes.hidden_items(word)),
        }
        for what, (firmware, tool) in got.items():
            if firmware != tool:
                sys.exit(f"{word:#x}: {what}: firmware {firmware}, diodes.py {tool}")
        count += 1
    for word in range(0, 1 << 24, 1 << 16):                 # the top row: D403
        fw.mu.mem_write(WORD, struct.pack("<I", word))
        assert (fw.call(0x200134b4) == ord("1")) == diodes.fitted(word, 403)
        count += 1
    print(f"{count} combinations: diodes.py and the firmware agree")


if __name__ == "__main__":
    main()
