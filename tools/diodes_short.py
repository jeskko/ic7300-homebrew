#!/usr/bin/env python3
"""Which single short in the IC-7300's diode matrix explains a value that fits no radio (notes/diode-matrix.md)?

    python3 tools/diodes_short.py 0x8040 eur -422        the value read, and the diodes that should be there (as for diodes.py)

Works out what the scan reads with each pair of lines shorted: the 8 columns, the 3 rows, ground and 3.3 V. The scan drives one
column high and the other seven LOW, so a column that touches a row pulls that row down for all other columns. A model with
ordinary values for the CPU's outputs, not a measurement."""
import sys
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations

import diodes

NAMES = [*(f"P5_{i}" for i in range(11)), "GND", "3V3"]                  # 0-7 columns, 8-10 bottom, middle, top row
MODELS = ((20, 2.2), (40, 2.2), (40, 1.7), (100, 2.2))                   # ohms of an output; input threshold (data sheet: 2.2 V or more)


def scan(word, short, ohms, threshold):
    node = list(range(13))
    if short:
        node[short[0]] = short[1]
    parts = [(node[c], node[8 + r]) for c in range(8) for r in range(3) if word >> 8 * r + c & 1]
    got = 0
    for active in range(8):
        volts = [3.3 if n in (active, 12) else 0. for n in range(13)]
        free = sorted({node[n] for n in range(11)} - {11, 12})

        def into(n, x):                                                  # current into node n at x volts
            i = sum(((3.3 if m == active else 0.) - x) / (ohms if m < 8 else 47000) for m in range(11) if node[m] == n)
            for a, k in parts:                                           # a diode: 0.55 V and 10 ohms
                if a != k and n in (a, k):
                    u = x - volts[k] if n == a else volts[a] - x
                    i += (max(0., u - .55) / 10 + u * 1e-8) * (-1 if n == a else 1)
            return i

        for _ in range(300):
            change = 0.
            for n in free:
                low, high = -.5, 4.
                for _ in range(22):
                    middle = (low + high) / 2
                    low, high = (middle, high) if into(n, middle) > 0 else (low, middle)
                change, volts[n] = max(change, abs(volts[n] - low)), low
            if change < 2e-3:
                break
        for r in range(3):
            got |= (volts[node[8 + r]] > threshold) << 8 * r + active
    return got


def model(job):
    read, word, ohms, threshold = job
    assert scan(word, None, ohms, threshold) == word
    return [p for p in combinations(range(13), 2) if p != (11, 12) and scan(word, p, ohms, threshold) == read]


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    read, word = diodes.parse(sys.argv[1]), diodes.parse(sys.argv[2])
    for change in sys.argv[3:]:
        bits = diodes.parse(change[1:])
        word = word | bits if change[0] == "+" else word & ~bits
    print(f"expected {word:#x}, read {read:#x}")
    with ProcessPoolExecutor(len(MODELS)) as pool:
        for (ohms, threshold), hits in zip(MODELS, pool.map(model, [(read, word, *m) for m in MODELS])):
            print(f"outputs {ohms} ohms, threshold {threshold} V: {', '.join('-'.join(NAMES[n] for n in p) for p in hits) or 'no single short does it'}")


if __name__ == "__main__":
    main()
