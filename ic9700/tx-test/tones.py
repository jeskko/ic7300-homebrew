#!/usr/bin/env python3
"""The sounds of TX TEST's plans SOUND and BURSTS, for the app (tones.py > tones.h) and for ../dmr-tx/test/radio_analyse.py. 48 kHz, 0.1 s, endless."""
import numpy as np

N, RATE = 4800, 48000
TONES = np.array([*range(20, 120, 10), *range(120, 300, 20), *range(300, 1000, 50), *range(1000, 4501, 100)])     # Hz, whole periods in 0.1 s


def many():
    """all tones at once, more of the low ones, which the radio's voice path holds back; 16 bits"""
    size = np.clip((300 / TONES) ** 2, 1, 30) * np.clip(1000 / TONES, .4, 1)
    phase = -np.pi * np.arange(len(TONES)) ** 2 / len(TONES)                        # Schroeder's, against high peaks
    x = (size * np.cos(2 * np.pi * np.outer(np.arange(N), TONES) / RATE + phase)).sum(1)
    return np.rint(x / np.abs(x).max() * 32767).astype(int)


def sine():
    return np.rint(32767 * np.sin(2 * np.pi * np.arange(N) / N)).astype(int)


LONG = 4769                                             # so that the bursts, 60 ms apart, get pieces spread evenly over all of it


def noise():
    """for BURSTS: a tone every 10 Hz up to 3.3 kHz, random phases. As the FM path makes it: about even from 300 Hz on, less below"""
    f = np.arange(1, LONG // 2 + 1) * RATE / LONG
    size = np.where(f < 3300, 1 / np.maximum(f, 250), 0)
    best = None
    for seed in range(200):                                                         # the one with the lowest peak
        phase = np.random.default_rng(seed).uniform(0, 2 * np.pi, len(f))
        x = np.fft.irfft(np.r_[0, size * np.exp(1j * phase)], LONG)
        peak = np.abs(x).max() / x.std()
        if best is None or peak < best[0]:
            best = peak, x
    return np.rint(best[1] / np.abs(best[1]).max() * 32767).astype(int)


def between():
    """CALL: 12 kHz -> 48 kHz. [quarter of the way to the next sample][samples -3 to 4]; 16384 = 1"""
    t = np.arange(4)[:, None] / 4 - np.arange(-3, 5)
    h = np.sinc(t) * np.i0(6 * np.sqrt(np.clip(1 - (t / 4) ** 2, 0, 1))) / np.i0(6)
    return np.rint(h / h.sum(1)[:, None] * 16384).astype(int)


if __name__ == "__main__":
    print("/* made by tones.py */")
    for name, x in (("many", many()), ("sine", sine()), ("noise", noise())):
        print(f"static const int16_t {name}[{len(x)}] = {{" + ",".join(map(str, x)) + "};")
    print("static const int16_t between[4][8] = {" + ",".join("{" + ",".join(map(str, r)) + "}" for r in between()) + "};")
