#!/usr/bin/env python3
"""What an IC-7300 does with a given set of region diodes (notes/diode-matrix.md).

    python3 tools/diodes.py eur                       a factory version: jap usa eur itr esp tpe kor exp
    python3 tools/diodes.py 0x13fe9                   the firmware's own number
    python3 tools/diodes.py civ:09070F0C0800          a radio's answer to CI-V 1A D5 (the 12 digits after 1A D5)
    python3 tools/diodes.py 401,402,403               the diodes that are fitted
    python3 tools/diodes.py eur -422 +405             a change: take D422 out, put D405 in

tools/diodes_check.py compares every table here with the firmware's own code. It only describes what the firmware
does. Where you may transmit is decided by your licence.
"""

from __future__ import annotations

import re
import sys

BIT = {401 + 3 * col + row: 8 * row + col for col in range(8) for row in range(3)}      # D401 = bit 0, D402 = bit 8...
FIXED = (401, 402, 403, 405, 408, 411, 414, 416, 419, 422)                              # in every version
VERSIONS = {                    # service manual, parts list. usa: see the note in VERSION_NOTE
    "jap": (420, 423), "usa": (413,), "eur": (410, 417), "itr": (407, 417), "esp": (407, 413, 417),
    "tpe": (407, 410), "kor": (407, 410, 413), "exp": (404, 413),
}
VERSION_NOTE = {"usa": "The parts list doesn't give D413 to #02 (USA). It is here because code 1 is the one with the US "
                       "60 m channels, and code 0 has Japanese defaults. Not confirmed on a radio.",
                "jap": "50 W and 10 W models probably have D406 or D409 as well."}

CODE = (0, 1, 2, 0, 3, 4, 5, 6, 0, 7, 0, 0, 0, 0, 0, 0)     # 0x20198a40, index 8*D404 + 4*D407 + 2*D410 + D413
CODE_NAME = ("Japan", "USA", "Europe", "Italy", "Spain", "Taiwan", "Korea", "export")
K, M = 1000, 1000000
HF_HIGH = ((14000 * K, 14350 * K), (18068 * K, 18168 * K), (21000 * K, 21450 * K), (24890 * K, 24990 * K), (28000 * K, 29700 * K))
B60, B30 = (5255 * K, 5405 * K), (10100 * K, 10150 * K)
GENERAL = ((30 * K, 30 * M - 1), (30 * M, 74800 * K))       # 0x2019892c


def _bands(low, forty=7300 * K, thirty=B30, high=((50 * M, 54 * M),)):
    return (*low, B60, (7 * M, forty), thirty, *HF_HIGH, *high)


_US = ((1800 * K, 2 * M - 1), (3500 * K, 4 * M - 1))
TX_BY_CODE = (                                              # 0x20198a20
    _bands(_US), _bands(_US),
    _bands(((1810 * K, 2 * M - 1), (3500 * K, 3800 * K)), 7200 * K, high=((50 * M, 52 * M), (70 * M, 70500 * K))),
    _bands(((1830 * K, 2 * M - 1), (3500 * K, 3800 * K)), 7200 * K, high=((50 * M, 52 * M), (70 * M, 70500 * K))),
    _bands(((1810 * K, 1850 * K), (3500 * K, 3800 * K)), 7200 * K, high=((50 * M, 52 * M), (70150 * K, 70250 * K))),
    _bands(((1800 * K, 1900 * K), (3500 * K, 3512500), (3550 * K, 3562500)), 7100 * K, (10130 * K, 10150 * K),
           ((50 * M, 50012500), (50110 * K, 50122500))),
    _bands(((1800 * K, 1825 * K), (3500 * K, 3550 * K), (3790 * K, 3800 * K)), 7200 * K),
    _bands(((1810 * K, 2 * M - 1), (3500 * K, 4 * M - 1))),
)
TX_OPEN = {                                                 # (D419, D422) -> 0x201989c4, 0x201989d8, 0x201989ec
    (0, 0): ((1600 * K, 30 * M - 1), (50 * M, 54 * M)),
    (0, 1): ((1600 * K, 30 * M - 1), (30 * M, 54 * M)),
    (1, 0): ((100 * K, 30 * M - 1), (30 * M, 74800 * K)),
}


def fitted(word: int, d: int) -> bool:
    return bool(word >> BIT[d] & 1)


def region_code(word: int) -> int:
    return CODE[8 * fitted(word, 404) + 4 * fitted(word, 407) + 2 * fitted(word, 410) + fitted(word, 413)]


def _build(segments, word: int):
    """rx_band_table_build 0x2003bd80 / tx_band_table_build 0x2003be94: drop, widen and join segments."""
    code, out = region_code(word), []
    for lo, hi in segments:
        if not fitted(word, 401) and 30 * M <= lo <= 74800 * K:
            continue
        if fitted(word, 405) and code != 1 and lo == B60[0]:
            continue
        if not fitted(word, 402):
            lo = 7 * M if 7 * M < lo < 7300 * K else lo
            hi = 7300 * K if 7 * M < hi < 7300 * K else hi
        if out and lo <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return [tuple(s) for s in out]


def rx_ranges(word: int):
    code = region_code(word)
    return _build(TX_BY_CODE[code] if fitted(word, 416) and code in (5, 6) else GENERAL, word)


def tx_ranges(word: int):
    table = TX_OPEN.get((int(fitted(word, 419)), int(fitted(word, 422))), TX_BY_CODE[region_code(word)])
    both, rx = [], rx_ranges(word)                          # tx_band_table_clip_to_rx 0x2003bfc8
    for lo, hi in _build(table, word):
        both += [(max(lo, a), min(hi, b)) for a, b in rx if max(lo, a) <= min(hi, b)]
    return both


def has_70mhz(word: int) -> bool:                           # 0x2003c634
    code = region_code(word)
    if code in (5, 6) and fitted(word, 416) or not fitted(word, 401):
        return False
    return code in (2, 3, 4) or (fitted(word, 419), fitted(word, 422)) == (True, False)


def power_class(word: int) -> int:                          # 0x2003c55c
    return 1 if fitted(word, 406) else 2 if fitted(word, 409) else 0


def hidden_items(word: int) -> set[int]:
    """Settings items that the menus and CI-V 1A 05 / 27 1E don't offer (0x2003df34)."""
    ham_only_rx, hidden = fitted(word, 416) and region_code(word) in (5, 6), set()
    if ham_only_rx:
        hidden |= {0x24, *range(0x8f, 0x97)}                # MF Band ATT; Fixed Edges below 2 MHz
    if not fitted(word, 401):
        hidden |= {0x26, 0x2b, *range(0xe7, 0xef)}          # TX Delay (50M), ...; Fixed Edges 45-60 MHz
    if not fitted(word, 401) or ham_only_rx:
        hidden |= {*range(0xdf, 0xe7), *range(0xef, 0xf7)}  # Fixed Edges 30-45 and 60-74.8 MHz
    if not has_70mhz(word):
        hidden.add(0x27)                                    # TX Delay (70M)
    return hidden


def parse(text: str) -> int:
    t = text.lower()
    if t in VERSIONS:
        return sum(1 << BIT[d] for d in FIXED + VERSIONS[t])
    if t.startswith("civ:"):
        d = re.sub(r"[\s:]", "", t[4:])
        if not re.fullmatch(r"(0[0-9a-f]){6}", d):
            raise ValueError("civ: needs the 12 digits after 1A D5, like 09070F0C0800")
        return sum(int(f"{b:08b}"[::-1], 2) << 8 * i for i, b in enumerate(bytes.fromhex(d[1::2])))
    if t.startswith("0x"):
        return int(t, 16)
    word = 0
    for part in t.split(","):
        d = part.strip().removeprefix("d")
        if not d.isdigit() or int(d) not in BIT:
            raise ValueError(f"no such diode or version: {part.strip()!r}")
        word |= 1 << BIT[int(d)]
    return word


def civ(word: int) -> str:
    rows = bytes(int(f"{word >> 8 * i & 0xff:08b}"[::-1], 2) for i in range(3)).hex().upper()
    return " ".join("0" + c for c in rows)


def _ranges(r) -> str:
    return ", ".join(f"{lo / 1e6:.6f}".rstrip("0").rstrip(".") + "-" + f"{hi / 1e6:.6f}".rstrip("0").rstrip(".") for lo, hi in r) or "none"


def describe(word: int) -> str:
    code = region_code(word)
    yes = lambda d, a, b: a if fitted(word, d) else b       # noqa: E731
    same = [v for v in VERSIONS if parse(v) == word]
    lines = [
        ("Number / 1A D5", f"{word:#x} / {civ(word)}" + (f"  (version {same[0]})" if same else "")),
        ("Fitted", " ".join(f"D{d}" for d in sorted(BIT) if fitted(word, d)) or "none"),
        ("Region code", f"{code} ({CODE_NAME[code]})"),
        ("Receive, MHz", _ranges(rx_ranges(word))),
        ("Transmit, MHz", _ranges(tx_ranges(word))),
    ]
    if code == 1:
        lines.append(("60 m channels", "in USB also 5.3305, 5.3465, 5.3665, 5.3715, 5.4035"))
    lines += [
        ("RIT/dTX", yes(417, "with dTX, the shifted transmit frequency must be in the band too", "with dTX, only the dial frequency is checked")),
        ("Power class", ("0: 100 W", "1: lower-power model (D406)", "2: lower-power model (D409)")[power_class(word)]),
        ("CTCSS tones", yes(403, "50", "51 (150.0 Hz too)")),
        ("4630 kHz", yes(420, "emergency setting offered", "no emergency setting")),
        ("After All Reset", yes(423, "display language Japanese", "display language English")
         + ("; Japanese speech, UTC +9:00, Band Edge Beep on the Japanese band plan and limiting transmit" if code == 0 else "")),
        ("Clock chip", yes(424, "the other type (not RX-8803)", "RX-8803")),
    ]
    return "\n".join(f"{k:16}{v}" for k, v in lines)


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        sys.exit(__doc__)
    try:
        word = parse(sys.argv[1])
        for change in sys.argv[2:]:
            if change[0] not in "+-":
                raise ValueError(f"changes look like -422 or +405, not {change!r}")
            bits = parse(change[1:])
            word = word | bits if change[0] == "+" else word & ~bits
    except ValueError as e:
        sys.exit(str(e))
    print(describe(word))
    for v, note in VERSION_NOTE.items():
        if sys.argv[1].lower() == v:
            print(f"\n{note}")


if __name__ == "__main__":
    main()
