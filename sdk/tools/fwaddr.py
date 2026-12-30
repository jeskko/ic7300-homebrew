"""Where a 1.42 address is in the other supported firmware versions (the same table as fw_at() in include/hb/firmware.h).

RAM is the same in all of them.  1.43's code moved by fixed amounts; tools/fw_diff.py has the full comparison."""
BODY_BASE = 0x20005000
SHIFTS = {                                         # version: [(first 1.42 address, bytes added), ...]
    0x142: [(0, 0)],
    0x143: [(0, 0), (0x2002a914, 0x24), (0x20051944, 0x1c), (0x20184f38, 0x20), (0x20361664, 0)],
}
CHANGED = {0x142: [], 0x143: [(0x2002a4c8, 0x2002a914), (0x20051938, 0x20051944)]}   # rewritten code: no counterpart
VERSION_TEXT = (0x200377f4, b"1.42M\0")            # in 1.42; used to tell the versions apart


def at(addr: int, version: int) -> int:
    assert not any(a <= addr < b for a, b in CHANGED[version]), f"{addr:#x} was rewritten in {version:#x}"
    return addr + [s for a, s in SHIFTS[version] if addr >= a][-1]


def detect(body: bytes) -> int:
    """version of a decompressed main program (body.bin)"""
    for v in SHIFTS:
        o = at(VERSION_TEXT[0], v) - BODY_BASE
        if body[o:o + 6] == b"%x.%02xM\0" % (v >> 8, v & 0xff):
            return v
    raise SystemExit("unsupported firmware version (supported: " + ", ".join(f"{v >> 8:x}.{v & 0xff:02x}" for v in SHIFTS) + ")")
