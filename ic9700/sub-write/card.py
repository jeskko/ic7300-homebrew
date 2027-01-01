#!/usr/bin/env python3
"""Makes SUBWRITE.BIN, the file SUB WRITE fills a wiped sub CPU from, out of your own files.

  card.py 9700E150.dat OUT.BIN                      E's sub CPU program with the version text 2.10-J00
  card.py 9700E150.dat OUT.BIN --from SUBCPU1.BIN   what SUB READ read out of the radio: always the better one

An E update file is needed both times: only it has Icom's small program that does the writing. Any E file will do, they all have the same.
The result contains Icom's programs: for your own radio, not for others."""
import argparse
import hashlib
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools/icom_fw"))
import ic9700

RAM_CRC, LOADER_CRC, E, J = 0xD50DD3A4, 0x31D67D6C, b"2.10-E00", b"2.10-J00"


def unpack(raw):
    """-> the sub CPU's flash and the program for its RAM"""
    front = [p for p in ic9700.parts(raw) if p[0] == "front"]
    if not front:
        sys.exit("no sub CPU part in this file (J files have none): give an E file")
    _, o, n, _ = front[0]
    if hashlib.md5(raw[o:o + n]).digest() != raw[o + n:o + n + 16]:
        sys.exit("the sub CPU part's MD5 is wrong: damaged file")
    packed, size, packed2, size2 = struct.unpack_from("<4I", raw, 0x20)
    part = ic9700.plain(raw[o:o + n], front[0][3])
    for data in (raw[o:o + n], part):                    # as it lies in the file, or scrambled like the main program
        try:
            flash, ram = ic9700.lzss(data[:packed], size), ic9700.lzss(data[packed:packed + packed2], size2)
        except IndexError:
            continue
        if zlib.crc32(ram) == RAM_CRC:
            return flash, ram
    sys.exit("another RAM program than the known one: not used")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dat", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--from", dest="dump", type=Path)
    ap.add_argument("--flash", type=Path, help="write E's own flash here too (for the test)")
    a = ap.parse_args()
    flash, ram = unpack(a.dat.read_bytes())
    if a.flash:
        a.flash.write_bytes(flash)
    if a.dump:
        flash = a.dump.read_bytes()
        print("loader in it:", "the same as E's" if zlib.crc32(flash[:0x2000]) == LOADER_CRC else "another one than E's")
    else:
        flash = flash[:0x2000] + flash[0x2000:].replace(E, J)
    last = struct.unpack_from("<I", flash, 0x7FFC)[0] if len(flash) == 32768 else 0
    if len(flash) != 32768 or flash[:4] != bytes.fromhex("00100020") or not 0x08000000 <= last < 0x08008000 or J not in flash[0x2000:]:
        sys.exit("this is not the sub CPU's flash with version 2.10-J00")
    data = b"SUBWRIT1" + struct.pack("<II8sII", len(ram), len(flash), J, bool(a.dump), 0) + ram + flash
    a.out.write_bytes(data + struct.pack("<I", zlib.crc32(data)))
    print(f"{a.out}: {len(data) + 4} bytes, flash {zlib.crc32(flash):08X}. On the card: IC-9700/SUBWRITE.BIN")


if __name__ == "__main__":
    main()
