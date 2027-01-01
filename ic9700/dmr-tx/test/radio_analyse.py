#!/usr/bin/env python3
"""What the recordings of radio_capture.py say, for notes/ic9700-dmr-tx.md.

    test/radio_analyse.py dstar scratch/dmr-tx/radio/dstar.cs8      response of the modulator's D-STAR input, level within runs of equal bits
    test/radio_analyse.py cw    scratch/dmr-tx/radio/cw.cs8         edges of the dots, level during a dot, carrier left in the gaps

Only bits as they are on the air are looked at; no header, data or speech is decoded."""
import sys

import numpy as np
import scipy.signal as sg

RATE, UP = 2880000, 500000
dB = lambda v: 20 * np.log10(v)


def load(path, down):
    x = np.fromfile(path, np.int8).astype(np.float32).reshape(-1, 2)
    turn = np.exp(-2j * np.pi * np.arange(144) * UP / RATE).astype(np.complex64)        # 144 samples are 25 turns
    z = (x[:, 0] + 1j * x[:, 1])[:len(x) // 144 * 144].reshape(-1, 144) * turn
    return sg.resample_poly(z.ravel(), 1, down)


def dstar(path):
    fs, sp = 48000, 40
    y = np.convolve(load(path, 60), sg.firwin(97, 7000, fs=fs), "same")
    a = np.abs(y)
    on = np.flatnonzero(a > .5 * np.percentile(a, 70))
    wide = np.abs(np.convolve(load(path, 30), sg.firwin(97, 12000, fs=96000), "same"))    # the edges, 96 points a ms
    full = np.median(wide[4 * 96000:8 * 96000])
    edge = np.flatnonzero(wide > .5 * full)
    for name, c, ms in (("on, level", edge[0], (-7, -6, -5, -4, -3, -2, 0, 2, 5, 10, 20)), ("off, level", edge[-1], (-2, -1.5, -1, -.5, 0, .5, 1, 1.5, 2))):
        print(f"carrier {name} by ms from half: " + " ".join(f"{m:g}:{np.sqrt(np.mean(wide[c + int(m * 96) - 8:c + int(m * 96) + 9] ** 2)) / full:.2f}" for m in ms))
    f = np.angle(y[1:] * np.conj(y[:-1])) * fs / 2 / np.pi
    f = f[on[0] + 2400:on[-1] - 4800]
    up = sg.resample_poly(f - np.percentile(f, [1, 99]).mean(), 4, 1)                    # 40 points a bit
    blk, n = 480, len(up) // sp
    at = np.arange(0, n - blk, blk)
    clock = np.exp(-2j * np.pi * np.arange(sp) / sp)
    ph = np.unwrap([np.angle(np.sum(np.mean(up[b * sp:(b + blk) * sp].reshape(-1, sp) ** 2, 0) * clock)) for b in at])
    k = np.arange(50, n - 50)
    t = (k + np.polyval(np.polyfit(at + blk / 2, ph, 1), k) / -2 / np.pi) * sp
    if np.abs(np.interp(t, np.arange(len(up)), up)).mean() < np.abs(np.interp(t + sp / 2, np.arange(len(up)), up)).mean():
        t += sp / 2
    v = np.interp(t, np.arange(len(up)), up)
    b = np.sign(v)
    print(f"{len(b)} bits; deviation at the decision: mean {np.abs(v).mean():.0f} Hz, lowest 1 % {np.percentile(np.abs(v), 1):.0f} Hz")
    print("runs of equal bits, Hz at each bit:")
    runs = np.split(np.arange(len(b)), np.flatnonzero(np.diff(b)) + 1)
    for length in range(1, max(map(len, runs)) + 1):
        q = [r for r in runs if len(r) == length]
        if len(q) >= 3:
            print(f"  {length:2d} ({len(q):5d} times) " + " ".join(f"{np.median([abs(v[r[i]]) for r in q]):5.0f}" for i in range(length)))
    for before, after, freqs in ((60, 10, (100, 200, 400, 800, 1200, 1600, 2000, 2400, 2800, 3200)), (600, 10, (8, 15, 30, 60, 100))):
        idx = np.arange(before, len(b) - after)
        A = np.stack([b[idx - j] for j in range(-after, before)] + [np.ones(len(idx))], 1).astype(np.float64)
        inv = np.linalg.solve(A.T @ A, A.T)
        h = np.zeros((before + after) * 10)
        for o in range(10):                                                              # 10 places within a bit
            h[np.arange(before + after) * 10 + o] = (inv @ np.interp(t[idx] + (o - 4) * 4, np.arange(len(up)), up))[:-1]
        fr = np.array(freqs)
        got = np.abs(np.exp(-2j * np.pi * np.outer(fr, np.arange(len(h)) / fs)) @ h) / 10
        ideal = 1200 * np.sinc(fr / 4800) * np.exp(-np.log(2) / 2 * (fr / 2400) ** 2)
        print(f"response over {before + after} bits, dB against GMSK BT 0.5 with 1200 Hz: " + ", ".join(f"{q} Hz {g:+.1f}" for q, g in zip(fr, dB(got / ideal))))


def cw(path):
    fs = 96000
    raw = load(path, 30)
    w = np.convolve(raw, sg.firwin(193, 6000, fs=fs), "same")
    a = np.abs(w)
    top = np.median(a[a > .5 * np.percentile(a, 90)])
    on = a > .5 * top
    up, dn = np.flatnonzero(~on[:-1] & on[1:]) + 1, np.flatnonzero(on[:-1] & ~on[1:]) + 1
    wd, gap = (dn - up) / fs * 1e3, (up[1:] - dn[:-1]) / fs * 1e3
    print(f"{len(up)} dots; on {np.median(wd):.2f} ms ({wd.min():.2f} to {wd.max():.2f}), off {np.median(gap):.2f} ms ({gap.min():.2f} to {gap.max():.2f})")
    print("level at 3 ms and 20 ms, dB, dots 1 to 6 and last: " + "  ".join(f"{dB(a[up[i] + 288] / top):+.1f} {dB(a[up[i] + 1920] / top):+.1f}" for i in (0, 1, 2, 3, 4, 5, -1)))
    good = np.arange(2, len(up) - 1)
    rise, fall = [], []
    for i in good:
        r = a[up[i] - 192:up[i] + 480] / np.median(a[up[i] + 240:up[i] + 336])           # against the level 2.5 to 3.5 ms after the edge
        q = a[dn[i] - 480:dn[i] + 192][::-1] / np.median(a[dn[i] - 336:dn[i] - 240])
        rise.append([np.argmax(r > lv) for lv in (.01, .1, .9)]), fall.append([np.argmax(q > lv) for lv in (.01, .1, .9)])
    for name, e in (("rise", np.array(rise) / fs * 1e3), ("fall", np.array(fall) / fs * 1e3)):
        print(f"{name}: 10 to 90 % {np.median(e[:, 2] - e[:, 1]):.2f} ms, -40 dB to 90 % {np.median(e[:, 2] - e[:, 0]):.2f} ms")
    shape = np.median([a[up[i] - 96:up[i] + 2500] for i in good], 0) / top
    print("level during a dot, every 2 ms from the edge: " + " ".join(f"{dB(shape[96 + 192 * i]):+.1f}" for i in range(13)))
    off = np.angle(sum(np.vdot(raw[up[i] + 400:dn[i] - 401], raw[up[i] + 401:dn[i] - 400]) for i in good)) * fs / 2 / np.pi
    q = raw * np.exp(-2j * np.pi * off * np.arange(len(raw)) / fs)
    ph = np.array([np.angle(q[up[i] + 400:dn[i] - 400].mean()) for i in good])
    d = np.diff(np.unwrap(ph))
    print(f"phase from dot to dot: changes by {np.std(d):.3f} rad, so the oscillator runs on")
    left = np.array([(q[dn[i] + 480:dn[i] + 1920] * np.exp(-1j * p)).mean() for i, p in zip(good, ph)])
    quiet = np.array([q[9600 + 1440 * i:9600 + 1440 * (i + 1)].mean() for i in range(70)])
    print(f"gaps, 5 to 20 ms after the edge: each {dB(np.sqrt(np.mean(np.abs(left) ** 2)) / top):.1f} dB (receiver's noise alone {dB(np.sqrt(np.mean(np.abs(quiet) ** 2)) / top):.1f} dB), "
          f"all added in phase {dB(abs(left.mean()) / top):.1f} dB")


if __name__ == "__main__":
    {"dstar": dstar, "cw": cw}[sys.argv[1]](sys.argv[2])
