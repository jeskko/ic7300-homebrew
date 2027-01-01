#!/usr/bin/env python3
"""The sounds of TX TEST's plan SOUND, for the app (tones.py > tones.h) and for ../dmr-tx/test/radio_analyse.py. 48 kHz, 0.1 s, endless."""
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


if __name__ == "__main__":
    print("/* made by tones.py */")
    for name, x in (("many", many()), ("sine", sine())):
        print(f"static const int16_t {name}[{N}] = {{" + ",".join(map(str, x)) + "};")
