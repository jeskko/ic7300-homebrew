#!/usr/bin/env python3
"""OUT.iq of chain.c (48 kHz) -> a file for hackrf_transfer -t (signed 8 bit I and Q, 2.88 million samples a second). Sends nothing.

    test/to_hackrf.py OUT.iq FILE.cs8 [--up 200000] [--check BACK.wav]

The signal lies --up Hz above the HackRF's own frequency: what it leaks there, also between our bursts, is then outside the channel.
--check takes the finished file back down to a 12 kHz IF for dmr-rx's test/host.c."""
import argparse
import wave

import numpy as np
from scipy.signal import firwin, resample_poly

TIMES, RATE = 60, 2880000                              # not 2.4 million: its 181st multiple is 434.400 MHz, where the HackRF then hears itself


def main():
    p = argparse.ArgumentParser()
    p.add_argument("call"), p.add_argument("out"), p.add_argument("--up", type=float, default=200000), p.add_argument("--check")
    a = p.parse_args()
    z = np.fromfile(a.call, "<c8")
    n = len(z) // 4800 * 4800                           # whole turns of any shift that is a multiple of 10 Hz
    turn = np.exp(2j * np.pi * a.up * np.arange(4800 * TIMES) / RATE).astype("c8")
    low = firwin(TIMES * 24 + 1, 15000, fs=RATE)
    big = resample_poly(z[:n], TIMES, 1, window=low).astype("c8").reshape(-1, len(turn)) * turn
    raw = np.empty((big.size, 2), "i1")
    big = big.reshape(-1)
    raw[:, 0], raw[:, 1] = np.rint(100 * big.real), np.rint(100 * big.imag)
    raw.tofile(a.out)
    print(f"{a.out}: {len(raw) / RATE:.1f} s, largest value {abs(raw.astype('i2')).max()} of 127, signal {a.up / 1000:+.0f} kHz from the HackRF's frequency")
    if a.check:
        big = (raw[:, 0] + 1j * raw[:, 1]).astype("c8").reshape(-1, len(turn)) * turn.conj()
        y = resample_poly(big.reshape(-1), 1, TIMES, window=low)
        y = 80 * (y * 1j ** (np.arange(len(y)) % 4)).real
        with wave.open(a.check, "wb") as f:
            f.setparams((2, 2, 48000, 0, "NONE", ""))
            f.writeframes(np.column_stack((y, 0 * y)).round().astype("<i2").tobytes())


if __name__ == "__main__":
    main()
