#!/usr/bin/env python3
"""Send the bursts of test/chain.c through the IC-9700's normal FM transmit path as measured on a radio (tools/dmr/ic9700_fm_path.txt):

    test/fm_path.py CALL.iq OUT.wav [--centre 180] [--off 3] [--corner 3] [--limit .1667] [--plain]

Each burst gets the input that comes out right after the path's filters; the time between bursts, when the carrier is off, is free.
One multiplication by a fixed matrix per burst, so that the radio's CPU could do it. --centre: this many Hz of the call is the carrier
itself. --off: the real filter differs from the measured one by that many %, smoothly; --corner: all its frequencies are that many %
higher. --limit: larger inputs wrap around, as in the radio; ours are cut before. --plain: no correction.
OUT.wav is for dmr-rx's test/host.c."""
import argparse
import pathlib
import wave

import numpy as np
import scipy.signal as sg

PERIOD, T, N = 2880, 720, 4800                          # 60 ms at 48 and at 12 kHz; the filter's 100 ms
LIMITER = 4390


def smooth(rng, n):
    e = np.fft.irfft(np.fft.rfft(rng.normal(size=2 * n)) * np.exp(-(np.arange(n + 1) / 80) ** 2))[:n]
    return e / e.std()


def main():
    a = argparse.ArgumentParser()
    a.add_argument("call"), a.add_argument("out"), a.add_argument("--centre", type=float, default=0)
    a.add_argument("--off", type=float, default=0), a.add_argument("--corner", type=float, default=0)
    a.add_argument("--weight", type=float, default=1e-5), a.add_argument("--limit", type=float, default=1 / 6), a.add_argument("--plain", action="store_true")
    a = a.parse_args()
    rng = np.random.default_rng(1)
    z = np.fromfile(a.call, "<c8")
    n, shift = len(z) // PERIOD, PERIOD // 2 - 120
    amp = abs(z)
    hz = np.where(amp < .02, 0, np.angle(z * np.conj(np.roll(z, 1))) * 48000 / 2 / np.pi - a.centre)
    hz, amp = np.roll(hz, shift)[:n * PERIOD], np.roll(amp, shift)[:n * PERIOD]
    f, re, im = np.loadtxt(pathlib.Path(__file__).resolve().parents[3] / "tools/dmr/ic9700_fm_path.txt").T
    response = np.zeros(N // 2 + 1, complex)
    response[(f / 10).astype(int)] = re + 1j * im
    grid = np.arange(len(response)) * 10.
    there = np.interp(grid / (1 + a.corner / 100), grid, response.real) + 1j * np.interp(grid / (1 + a.corner / 100), grid, response.imag)
    there *= 1 + a.off / 100 * (smooth(rng, len(grid)) + 1j * smooth(rng, len(grid))) / 2 ** .5
    kernel = lambda h: np.roll(np.fft.irfft(h, N), N // 2)
    g = np.convolve(kernel(response), np.ones(4))[:N].reshape(-1, 4).mean(1)             # at 12 kHz, each input held for 4 samples
    w = slice(348, 702)                                 # the burst, 27.5 ms, and its edges; the free time comes first
    lag = np.arange(T)[w, None] - np.arange(T)
    part = lambda s: np.where(abs(lag + s) < N // 8 - 2, g[np.clip(lag + s + N // 8, 0, N // 4 - 1)], 0)
    here, before = part(0), part(T)                     # this period's input, and what is left of the last one
    t = np.arange(-30, 31) / 2.5 + 1e-7                 # errors count as the receiver's filter lets them through
    rrc = (np.sin(np.pi * t * .8) + .8 * t * np.cos(np.pi * t * 1.2)) / (np.pi * t * (1 - (.8 * t) ** 2))
    see = np.array([np.convolve(row, rrc / rrc.sum(), "same") for row in np.eye(len(lag))]).T + .1 * np.eye(len(lag))
    q = see @ here
    k = np.linalg.solve(q.T @ q + np.linalg.norm(q, 2) ** 2 * a.weight * np.eye(T), q.T) @ see
    gain = abs(response[100])
    u, last, peaks = [], np.zeros(T), []
    for i in range(n):
        want = hz[i * PERIOD:(i + 1) * PERIOD].reshape(-1, 4).mean(1)
        x = np.zeros(T)
        if a.plain:
            x = want / gain
        elif amp[i * PERIOD:(i + 1) * PERIOD].max() > .5:
            x = k @ (want[w] - before @ last)
            peaks.append(abs(x).max())
            x = np.clip(x, -.95 * a.limit, .95 * a.limit)
        u.append(x)
        last = x
    x = (np.repeat(np.concatenate(u), 4) + a.limit) % (2 * a.limit) - a.limit
    y = np.clip(sg.oaconvolve(x, kernel(there))[N // 2:][:len(x)], -LIMITER, LIMITER)
    out = 8000 * amp * np.cos(2 * np.pi * (12000 * np.arange(len(y)) + np.cumsum(y)) / 48000) + rng.normal(0, 60, len(y))
    with wave.open(a.out, "wb") as o:
        o.setparams((2, 2, 48000, 0, "NONE", ""))
        o.writeframes(np.column_stack((out, 0 * out)).round().astype("<i2").tobytes())
    if peaks:
        print(f"largest input: usually {np.median(peaks) * gain / 1944:.0f}, at most {max(peaks) * gain / 1944:.0f} times a 1 kHz tone of 1944 Hz; "
              f"{100 * max(peaks) / a.limit:.0f} % of what the radio takes")


if __name__ == "__main__":
    main()
