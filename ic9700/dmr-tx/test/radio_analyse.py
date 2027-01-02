#!/usr/bin/env python3
"""What the recordings of radio_capture.py say, for notes/ic9700-dmr-tx.md.

    test/radio_analyse.py dstar scratch/dmr-tx/radio/dstar.cs8      response of the modulator's D-STAR input, level within runs of equal bits
    test/radio_analyse.py cw    scratch/dmr-tx/radio/cw.cs8         edges of the dots, level during a dot, carrier left in the gaps
    test/radio_analyse.py gate  scratch/dmr-tx/radio/dstar-gate.cs8     does the carrier follow ../../tx-test's plan GATE: edges, timing, gaps
    test/radio_analyse.py level scratch/dmr-tx/radio/dstar-level.cs8    deviation and centre over time, for its plan LEVEL
    test/radio_analyse.py key   scratch/dmr-tx/radio/fm-key.cs8     the same as gate for its plan KEY (0.2.1), and the jump where FM comes back
    test/radio_analyse.py sound scratch/dmr-tx/radio/fm-sound.cs8   its plan SOUND: response of the FM path from DR_MOD, what is left of 30 Hz,
                                                                    the largest sample it takes; a third argument writes the response to that file
    test/radio_analyse.py bursts scratch/dmr-tx/radio/fm-bursts.cs8 scratch/dmr-tx/bursts.npz    its plan BURSTS (0.3.0): the path at each
                                                                    moment of a burst, into that file; how well it predicts other bursts
    test/radio_analyse.py slots scratch/dmr-tx/radio/fm-slots.cs8 scratch/dmr-tx/bursts.npz    its plan SLOTS (0.4.0): is there a carrier
                                                                    before and after, the shape of its edges, and whether what BURSTS said of
                                                                    the path still holds

Only bits as they are on the air are looked at; no header, data or speech is decoded."""
import sys
from pathlib import Path

import numpy as np
import scipy.signal as sg

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tx-test"))
import tones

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


def envelope(path, fs=96000):
    """level (1 = full carrier), and where the carrier comes on and ends"""
    a = np.abs(np.convolve(load(path, RATE // fs), sg.firwin(97, 12000, fs=fs), "same"))
    a /= np.median(a[a > .5 * np.percentile(a, 60)])
    on = np.flatnonzero(a > .5)
    return a, on[0], on[-1]


def edges(a, first, name, start, count, expect=(0, 30), fs=96000):
    """one part of a plan: `count` gaps, every 60 ms from `start` s; expect = ms in the period at which off and on are sent.
    -> ({what: value}, where it goes off, where on); ({}, [], []) = the carrier doesn't follow"""
    begin, least = first + int((start - .02) * fs), count - 2
    p = a[begin:begin + int((count * .06 + .03) * fs)]
    clear = np.flatnonzero((p > .7) | (p < .3))                                          # noise on a slow edge crosses .5 more than once
    turn = np.flatnonzero(np.diff((p[clear] > .5).astype(int)))
    mid = np.array([(clear[i] + clear[i + 1]) // 2 if clear[i + 1] - clear[i] < 2 else clear[i] + int(np.median(np.flatnonzero(np.diff(np.sign(p[clear[i]:clear[i + 1] + 1] - .5))))) for i in turn], int)
    falls = p[clear[turn]] > .5
    short = np.flatnonzero(falls[:-1] & (np.diff(mid) < 5 * fs // 1000)) if len(mid) > 1 else []
    keep = np.setdiff1d(np.arange(len(mid)), [k for i in short for k in (i, i + 1)])     # dropouts within the carrier aren't gaps
    mid, falls = mid[keep], falls[keep]
    up, dn = mid[~falls], mid[falls]
    if len(up) < least or len(dn) < least:
        print(f"{name}: the carrier doesn't follow ({len(dn)} gaps; level {np.percentile(p, 1):.2f} to {np.percentile(p, 99):.2f})")
        return {}, [], []
    n = min(len(up), len(dn), count)
    dn, up = dn[:n], up[:n]
    late = {}
    for which, e, off in (("off", dn, expect[0]), ("on", up, expect[1])):
        d = e / fs * 1e3 - 20 - off - 60 * np.arange(n)
        late[which] = (np.median(d), d.min() - np.median(d), d.max() - np.median(d))
    fall, rise, left = [], [], []
    for d, u in zip(dn, up):
        f, g = p[d - 960:d + 960], p[u - 960:u + 960]                                    # 10 ms on both sides
        full_f, full_g = np.median(f[:192]), np.median(g[-192:])
        fall.append(np.flatnonzero(f > .9 * full_f)[-1] - np.flatnonzero(f > .1 * full_f)[-1])
        rise.append(np.argmax(g > .9 * full_g) - np.argmax(g > .1 * full_g))
        left.append(np.mean(p[d + 1150:u - 770] ** 2))                                   # 12 ms after the one edge to 8 ms before the other
    noise = np.mean(a[4800:first - 4800] ** 2)
    o = dict(fall=np.median(np.abs(fall)) / fs * 1e3, rise=np.median(rise) / fs * 1e3, left=10 * np.log10(np.mean(left)), **late)
    print(f"{name}: follows. 90 to 10 % {o['fall']:.2f} ms, 10 to 90 % {o['rise']:.2f} ms; in the gaps {o['left']:.1f} dB (noise alone {10 * np.log10(noise):.1f} dB)")
    shape = np.median([p[u:u + 2400] for u in up], 0)
    print("    level by ms after going on: " + " ".join(f"{m}:{shape[m * 96]:.2f}" for m in (1, 2, 3, 5, 8, 12, 16, 20, 24)))
    for k, v in late.items():
        print(f"    half level going {k}: {v[0]:+.2f} ms from the plan counted from the carrier's start, each within {v[1]:+.2f} to {v[2]:+.2f} ms")
    return o, dn + begin, up + begin


def gate(path):
    """the three parts of the plan; per part {what: value}, {} = the carrier doesn't follow"""
    a, first, last = envelope(path)
    print(f"carrier for {(last - first) / 96000:.2f} s")
    return {name: edges(a, first, name, start, 33)[0] for name, start in (("bit 4", 1.), ("bit 16", 3.5), ("bit 4, rise time 8 ms", 6.))}


def key(path):
    """as gate, for gaps in the FPGA's CW mode; where FM comes back: how far and how long the level jumps, and the tone of the last part"""
    fs, out = 96000, {}
    a, first, last = envelope(path, fs)
    print(f"carrier for {(last - first) / fs:.2f} s")
    after = first + int(.8 * fs)                                                         # the app's clock starts before the carrier, in FM by about 20 ms
    first = after + np.argmax(a[after:] < .5) - int(1.002 * fs)
    raw = load(path, RATE // fs)
    z = np.convolve(raw, sg.firwin(97, 12000, fs=fs), "same")
    wide = np.abs(np.convolve(load(path, 6), sg.firwin(21, 60000, fs=480000), "same"))  # 48 points per 0.1 ms
    wide /= np.median(wide[(first + int(.3 * fs)) * 5:(first + int(.9 * fs)) * 5])
    turn = z[1:] * np.conj(z[:-1])
    hz = lambda at, lo, hi: np.angle(sum(turn[i + int(lo * 96):i + int(hi * 96)].sum() for i in at)) * fs / 2 / np.pi
    whole = hz([first + int(.3 * fs)], 0, 600)
    f = np.convolve(np.angle(turn * np.exp(-2j * np.pi * whole / fs)) * fs / 2 / np.pi, sg.firwin(193, [700, 1300], fs=fs, pass_zero=False), "same")
    for name, start, lead in (("FM 0.5 ms after the mark", 1., .5), ("1 ms", 2.6, 1.), ("1.5 ms", 4.2, 1.5), ("2 ms", 5.8, 2.), ("1.5 ms, with a tone", 7.4, 1.5)):
        o, dn, up = edges(a, first, name, start, 20, (2, 32))
        out[name] = o
        if not o:
            continue
        low, high, short = [], [], []
        for u in up:
            w = wide[(u - 96) * 5:(u + 480) * 5]                                         # 1 ms before half level to 5 ms after
            w = w[np.argmax(w > .4):]
            low.append(w[:1440].min()), high.append(w[:1440].max()), short.append((w[:1440] < .4).sum() / 480)
        o["low"], o["high"], o["short"] = np.median(low), np.median(high), np.median(short)
        print(f"    in the 3 ms after 0.4 of the level: lowest {o['low']:.2f}, highest {o['high']:.2f}, below 0.4 for {o['short']:.2f} ms")
        if start < 7:
            o["later"] = hz(up, 8, 24) - whole
            print(f"    frequency 8 to 24 ms after going on, against the steady carrier: {o['later']:+.0f} Hz")
        else:
            t = np.arange(960)                                                           # 10 ms, ten periods
            size = lambda at: 2 * abs(np.mean(f[at:at + 960] * np.exp(-2j * np.pi * 1000 * t / fs)))
            o["tone"], o["steady"] = np.median([size(u + 960) for u in up]), np.median([size(first + int((7.22 + .01 * i) * fs)) for i in range(15)])
            print(f"    1 kHz tone: {o['tone']:.0f} Hz deviation 10 to 20 ms after going on, {o['steady']:.0f} Hz before the gaps began")
            e = np.exp(-2j * np.pi * np.arange(96) / 96)                                 # a period of 60 ms holds 60 of the tone: all gaps alike
            wide_f = np.convolve(np.angle(turn * np.exp(-2j * np.pi * whole / fs)) * fs / 2 / np.pi, sg.firwin(65, 9000, fs=fs), "same")
            at = lambda s: np.mean(wide_f[s:s + 96] * e) * 2
            base = first + int(start * fs)
            before = np.mean([at(base - 9600 + 96 * i) for i in range(90)])
            o["by_ms"] = [np.median([at(base + 5760 * g + 96 * m) for g in range(1, 19)]) / before if m > 35 else 0 for m in range(60)]
            print("    tone by ms of the period, level and degrees against before the gaps: " + " ".join(f"{m}:{abs(c):.2f}/{np.degrees(np.angle(c)):+.0f}" for m, c in enumerate(o["by_ms"]) if m > 35))
    return out


def between(h, delay):
    """the response at the tones -> on a grid of 10 Hz from 0 to 24 kHz, with the delay; nothing outside 70 Hz to 3.5 kHz"""
    k, q = tones.TONES // 10, np.arange(tones.N // 2 + 1)
    ok = (k >= 7) & (k <= 350)
    g = np.exp(np.interp(q, k[ok], np.log(np.abs(h[ok]))) + 1j * np.interp(q, k[ok], np.unwrap(np.angle(h[ok]))))
    return np.where((q >= 7) & (q <= 350), g, 0) * np.exp(-2j * np.pi * q * delay / tones.N)


def largest(f, on, h):
    """the largest input before the numbers wrap around, as a part of full scale: the one whose bursts of overload fall where the recording has them"""
    N, n = tones.N, np.arange(tones.N)
    many, sine = tones.many() / 2. ** 31, tones.sine() / 2. ** 31
    box = np.fft.rfft(np.r_[np.ones(48) / 48, np.zeros(N - 48)])
    smooth = lambda v: np.fft.irfft(np.fft.rfft(np.abs(v)) * box, N)                     # over 1 ms
    low = lambda g: sine[n * 100 % N] * 2731 + sine[n * 3 % N] * g
    at, total = np.arange(.05, .5, .0005), 0
    for start, count, x in ((4.2, 12, many * 43690), (7.2, 7, low(16384)), (8.2, 7, low(60000))):
        y = f[on + int(round(start * 48000)):][:count * N].reshape(count, N).mean(0)
        e = np.log(smooth(y) + 50)
        m = np.array([np.log(np.minimum(smooth(np.fft.irfft(np.fft.rfft((x + T) % (2 * T) - T) * h, N)), 12000) + 50) for T in at])
        total = total + np.corrcoef(np.vstack([e, m]))[0, 1:]
    i = np.argmax(total)
    return at[i], total[i] / 3


def sound(path, table=None):
    """-> (Hz per tone and full scale of DR_MOD as complex numbers, without the delay; the part with 30 Hz; the largest input or None)"""
    fs, N = 48000, tones.N
    z = np.convolve(load(path, RATE // fs), sg.firwin(193, 9000, fs=fs), "same")
    a = np.abs(z)
    on = np.flatnonzero(a > .5 * np.percentile(a, 70))[0]
    f = np.angle(z[1:] * np.conj(z[:-1])) * fs / 2 / np.pi
    X = lambda start, n: np.fft.rfft(f[on + int(start * fs):on + int(start * fs) + n * N].reshape(n, N).mean(0)) * 2 / N        # bin = 10 Hz
    sent, at = np.fft.rfft(tones.many()) * 2 / N, tones.TONES // 10
    other = np.setdiff1d(np.arange(1, 451), at)
    f -= np.median(f[on + int(.4 * fs):on + int(.9 * fs)])
    spectra, heard, peaks = [], [], []
    for start, gain in ((1.2, 2731), (2.7, 10922), (4.2, 43690)):
        x = X(start, 12)
        spectra.append((x, x[at] / sent[at] / gain * 2. ** 31))
        wave = f[on + int(start * fs):on + int(start * fs) + 12 * N]
        rest = np.sqrt((np.abs(x[other]) ** 2).sum() / (np.abs(x[at]) ** 2).sum())
        heard.append(rest)
        peaks.append(np.abs(wave).max())
        print(f"x {gain}: peaks {peaks[-1]:.0f} Hz; what is not in the tones {dB(rest):.1f} dB")
    if min(heard) > .7:
        print("nothing but noise: our sound didn't reach the modulator")
        return None, None, None
    # the loudest one that isn't limited yet stands for the response: least noise
    bend = np.median(np.abs(dB(np.abs(spectra[2][1] / spectra[1][1]))))
    use = max([i for i in range(3) if peaks[i] < 4000], default=0)
    x, h = spectra[use]
    d = np.arange(N)                                                                     # the delay that lines up neighbouring tones best
    delay = d[np.argmax(np.abs(np.exp(2j * np.pi * np.outer(d, tones.TONES) / fs) @ (h / np.abs(h))))]
    got = [s[1] * np.exp(2j * np.pi * tones.TONES * delay / fs) for s in spectra]
    unsure = np.array([dB(1 + np.sqrt(np.mean(np.abs(x[other[np.argsort(np.abs(other - k))[:6]]]) ** 2)) / abs(x[k])) for k in at])     # from the empty places nearby
    print(f"response from x {(2731, 10922, 43690)[use]} (x 43690 against x 10922: {bend:.2f} dB, the middle one of the changes)")
    print("   Hz   kHz deviation at full scale  +- dB | x 2731, x 10922, x 43690 against it, dB | phase, degrees")
    for i, t in enumerate(tones.TONES):
        print(f"{t:5d} {abs(got[use][i]) / 1e3:14.2f} {unsure[i]:12.2f}    " + " ".join(f"{dB(abs(g[i] / got[use][i])):+8.2f}" for g in got) + f" {np.degrees(np.angle(got[use][i])):8.0f}")
    low = []
    print("1 kHz with 30 Hz below it:")
    for start, gain in ((6.2, 4096), (7.2, 16384), (8.2, 60000)):
        x = np.abs(X(start, 7))
        low.append((x[3], x[100], np.hypot(x[97], x[103])))
        print(f"  30 Hz x {gain}: {x[3]:.1f} Hz left of it, harmonics at 60 to 300 Hz {np.sqrt((x[6:31:3] ** 2).sum()):.1f} Hz; 1 kHz {x[100]:.0f} Hz, its sidebands at 30 Hz {np.hypot(x[97], x[103]):.1f} Hz")
    grid, limit = between(got[use], delay), None
    if bend > .3:
        limit, match = largest(f, on, grid)
        print(f"overload: fits numbers that wrap around at {limit:.4f} of full scale (match {match:.3f}); a 1 kHz tone of 1944 Hz needs {1944 / abs(grid[100]):.5f}, {limit * abs(grid[100]) / 1944:.0f} times less")
    if table:
        flat = grid * np.exp(2j * np.pi * np.arange(len(grid)) * delay / N)
        Path(table).write_text("# IC-9700, FM: Hz of deviation per full scale of DR_MOD (32 bits) against Hz; real and imaginary part, constant delay taken out. radio_analyse.py sound\n"
                               + "".join(f"{10 * q} {flat[q].real:.0f} {flat[q].imag:.0f}\n" for q in range(7, 351)))
    return got[use], low, limit


def bursts(path, save=None):
    """The path from DR_MOD to the carrier's frequency, apart for each moment of a burst: 336 filters of 192 points at 12 kHz.
    -> {what: value}; `save` gets kernels[moment, point], first (ms in the period), lead (samples before the sound's own time), delay (ms)"""
    fs, step, L, out = 48000, 2880, tones.LONG, {}
    x = tones.noise() / 2. ** 31
    a = envelope(path)[0]
    begin = np.flatnonzero(a > .5)[0] + int(1.2 * 96000)
    fall = begin + np.argmax(a[begin:] < .5)                                             # the first gap's start, sent at 2 s
    z = np.convolve(load(path, RATE // fs), sg.firwin(129, 9000, fs=fs), "same")
    f = np.r_[0, np.angle(z[1:] * np.conj(z[:-1]))] * fs / 2 / np.pi
    zero = fall // 2 - fs                                                                # where the noise's first sample leaves, if nothing took time
    f -= np.median(f[zero - fs // 2:zero - fs // 10])
    f = np.where(a[::2][:len(f)] > .3, np.clip(f, -5000, 5000), 0)
    at = zero + int(.15 * fs)
    y = np.fft.rfft(f[at:at + 8 * L].reshape(8, L).mean(0))
    hz = np.arange(L // 2 + 1) * fs / L
    sent = np.fft.rfft(np.roll(x, -(at - zero))) * 600
    k = np.flatnonzero((hz > 65) & (hz < 3290))
    h = y[k] / sent[k]
    d = np.arange(L)
    delay = d[np.argmax(np.abs(np.exp(2j * np.pi * np.outer(d, k) / L) @ (h / np.abs(h))))]
    H = np.zeros(len(hz), complex)
    H[k] = h
    steady = np.fft.irfft(H, L)
    spent = np.sqrt(np.mean((np.fft.irfft(H * sent, L) - f[at:at + 8 * L].reshape(8, L)) ** 2))
    table = np.loadtxt(Path(__file__).resolve().parents[3] / "tools/dmr/ic9700_fm_path.txt").T
    there = (hz[k] > 150) & (hz[k] < 3000)
    out["delay"], out["like table"] = delay / 48, np.abs(dB(np.abs(h[there]) / np.interp(hz[k][there], table[0], np.hypot(table[1], table[2])))).max()
    print(f"steady carrier: delay {delay / 48:.2f} ms; level against tools/dmr/ic9700_fm_path.txt within {out['like table']:.2f} dB; noise {spent:.0f} Hz")
    lead, points = 48, 192                                                               # 4 ms before the delay to 12 ms after
    lag = (np.arange(points) - lead) * 4 + delay
    first, moments = 32., 336                                                            # 32 to 60 ms after the gap began, which is when the level was at half
    f4 = np.convolve(f, sg.firwin(33, 5000, fs=fs), "same")
    where = np.arange(moments) * 4 + int(first * 48) + fs
    g = np.array([steady[lag % L]] * moments) * 4                                        # at 12 kHz a sample counts for four
    X = lambda i: x[(where[:, None] - lag + i * step) % L]                                # moments x points; 1 s of steady noise comes before
    Y = lambda i: f4[zero + where + i * step]
    many, few = list(range(1, 219)), list(range(222, 279))
    test = many[::6]
    learn = [i for i in many if i not in test]
    A, B = {i: X(i) * 600 for i in many}, {i: Y(i) for i in many}
    A |= {i: X(i) * 300 for i in few}
    B |= {i: Y(i) for i in few}
    flat = lambda g, which: np.array([B[i] - (A[i] * g).sum(1) for i in which])
    size = np.sqrt(np.mean([B[i] ** 2 for i in test], 0))
    size4 = np.sqrt(np.mean([B[i] ** 2 for i in few], 0))
    r, As = flat(g, learn), np.array([A[i] for i in learn])
    best = None
    for weight in (1e-1, 1e-2, 1e-3, 1e-4):                                              # as near to the steady filter as the bursts allow
        new = g.copy()
        for m in range(moments):
            q = As[:, m]
            c = q @ q.T
            new[m] += q.T @ np.linalg.solve(c + np.eye(len(c)) * weight * np.trace(c) / len(c), r[:, m])
        e = np.sqrt(np.mean(flat(new, test) ** 2))
        if best is None or e < best[0]:
            best = e, weight, new
    _, weight, new = best
    rms = lambda v: np.sqrt(np.mean(v ** 2, 0))
    old, now, half = rms(flat(g, test)), rms(flat(new, test)), rms(flat(new, few))
    print(f"in bursts (weight {weight:g}), error in % of the noise's own size, {len(test)} bursts that weren't used to find the filters:")
    print("    ms  steady filter  own filters  the same at half the level | own filter at 300, 1000, 2500 Hz against the steady one, dB / degrees")
    wave = np.exp(-2j * np.pi * np.outer(lag / 48000, (300, 1000, 2500)))
    for m in range(0, moments, 12):
        s = slice(m, m + 12)
        ratio = (new[s].mean(0) @ wave) / (g[0] @ wave)
        print(f"{first + m / 12:6.0f} {100 * rms(old[s] / size[s]):10.1f} {100 * rms(now[s] / size[s]):13.1f} {100 * rms(half[s] / size4[s]):15.1f}            | "
              + "  ".join(f"{dB(abs(v)):+6.1f}/{np.degrees(np.angle(v)):+4.0f}" for v in ratio))
    out["steady"], out["own"], out["half"] = old / size, now / size, half / size4
    if save:
        np.savez(save, kernels=new, steady=g[0], first=first, lead=lead, delay=delay / 48)
    return out


LEADS = (2., 1., 1.5, 2.)                                                                # SLOTS since 0.8.0 (0.6.0: .5, 1, 1.5, 2; before: .5, .75, 1, 1.5): ms from the mark to FM, 65 bursts each


def slot_steps(path, level, fall, fs):
    """Did each edge come at its step of 0.5 ms? -> (falls, marks) late by so many steps, 260 of each. In the first 65 bursts the app sends
    0 to 12 words more before the mark, so some marks must be late. What the app saw itself (the .txt beside the recording) is compared"""
    down, up = [], []
    for i in range(260):
        a = fall + int(.06 * i * fs)
        w = level[a - int(.003 * fs):a + int(.045 * fs)]
        d = np.argmax(w < .3)
        down.append(d / fs * 1e3 - 3)
        up.append((d + np.argmax(w[d + int(.02 * fs):] > .2)) / fs * 1e3 + 17)
    down, up = np.array(down), np.array(up) + np.repeat(LEADS, 65)
    late = [np.round((v - np.median(v[-65:])) / .5).astype(int) for v in (down, up)]
    rest = [np.abs(v - np.median(v[-65:]) - .5 * n).max() for v, n in zip((down, up), late)]
    print(f"steps of 0.5 ms: {np.sum(late[0] != 0)} of 260 falls and {np.sum(late[1][65:] != 0)} of the last 195 marks at another step than most; off their step by at most {rest[0]:.2f} and {rest[1]:.2f} ms")
    for name, v in (("falls", late[0]), ("marks", late[1][65:])):
        if v.any():
            print(f"    {name}, bursts at another step: " + " ".join(f"{i + (65 if name == 'marks' else 0)}:{v[i]:+d}" for i in np.flatnonzero(v)[:40]))
    log, seen = Path(path).with_suffix(".txt"), {}
    if log.exists():
        seen = dict(map(int, l.split()) for l in log.read_text().split("\n") if l)
    print("    the first 65 marks, by words sent before them: late in the recording" + (" / as the app saw it" if seen else ""))
    agree = []
    for w in range(13):
        mine = range(w, 65, 13)                                                          # the app's list: mark and FM at 1 s, then fall, probe, mark, FM of each burst
        its = [(seen[4 * i + 4] >= 4) + (seen[4 * i + 4] >= 6) if seen.get(4 * i + 4) else None for i in mine]
        agree += [a == b for a, b in zip(late[1][list(mine)], its) if b is not None]
        print(f"    {w:2d}: " + " ".join(f"{late[1][i]}" for i in mine) + (" / " + " ".join("-" if v is None else str(int(v)) for v in its) if seen else ""))
    if seen:
        print(f"    {sum(agree)} of {len(agree)} the same")
    return late


def slots(path, known=None):
    """-> {what: value}; `known` = the file bursts() saved: its filters, tried on these bursts. Times are ms from 31.5 ms
    after the gap's start at half level, the recording's clock. The level takes 0.7 ms to fall to half, so FM itself comes at -0.7"""
    fs, step, L, out = 48000, 2880, tones.LONG, {}
    a, first, last = envelope(path)
    begin = first + int(.5 * 96000)
    fall = begin + np.argmax(a[begin:] < .5)                                             # the first gap, 2 s after the app began
    print(f"carrier from {(first - fall) / 96000 + 2:.3f} s (planned 1) to {(last - fall) / 96000 + 2:.3f} s (planned 17.6) after the app began")
    out["from"], out["to"] = (first - fall) / 96000 + 2, (last - fall) / 96000 + 2
    power = lambda lo, hi: np.convolve(a[max(lo, 0):max(hi, 1)] ** 2, np.ones(48) / 48, "valid")     # over 0.5 ms
    db = lambda v: 10 * np.log10(v)
    nothing = power(4800, 4800 + 24000)                                                  # before anybody keyed the radio
    for name, lo, hi in (("before", fall - int(2.3 * 96000), first - 960), ("after", last + 960, min(last + 4 * 96000, len(a) - 4800))):
        q = power(lo, hi)
        out[name] = db(q.max())
        print(f"{name} it: highest level over 0.5 ms {db(q.max()):.1f} dB, mean {db(q.mean()):.1f} dB (receiver's noise alone {db(nothing.max()):.1f} and {db(nothing.mean()):.1f} dB)")
    wf = 480000
    wide = np.convolve(load(path, 6), sg.firwin(41, 45000, fs=wf), "same")
    wide /= np.median(np.abs(wide[(first + 9600) * 5:(fall - 9600) * 5]))
    turn = wide[1:] * np.conj(wide[:-1])
    for part, lead in enumerate(LEADS):
        rows = []
        for i in range(65 * part, 65 * part + 64):
            fm = fall * 5 + int((.06 * i + .0315) * wf)
            w = np.convolve(np.abs(wide[fm - 4 * 480:fm + 29 * 480]), np.ones(10) / 10, "same")     # 0.02 ms; 4 ms before FM to the next gap
            low, half, high = (np.argmax(w > v) / 480 - 4 for v in (.03, .5, .9))
            p = w ** 2 / np.mean(w[int(4.7 * 480):int(32.2 * 480)] ** 2)                 # against the mean over 27.5 ms from 0.7 ms after FM
            end = len(w) - np.argmax(w[::-1] > .5)
            rows.append((low, half, high, db(p[:int(4.7 * 480)].max()), (p[:int(4.7 * 480)] > 10 ** .1).sum() / 480, (p[:int(4.7 * 480)] > 10 ** .4).sum() / 480,
                         db(p[int(4.7 * 480):int(5.7 * 480)].mean()), db(p[int(4.7 * 480):int(32 * 480)].max()), end / 480 - 4))
        m = np.median(rows, 0)
        out[part] = m
        print(f"FM {lead:g} ms after the mark: over -30 dB at {m[0]:+.2f} ms, half {m[1]:+.2f}, 0.9 {m[2]:+.2f} (each within {np.ptp([q[1] for q in rows]):.2f} ms); "
              f"before the first symbol (+0.7 ms) at most {m[3]:+.1f} dB against the burst's mean, over +1 dB for {m[4]:.2f} ms, over +4 dB for {m[5]:.2f} ms; "
              f"in its first ms {m[6]:+.1f} dB, highest {m[7]:+.1f} dB; down to half at {m[8]:+.2f}")
    z = np.convolve(load(path, RATE // fs), sg.firwin(129, 9000, fs=fs), "same")
    f = np.r_[0, np.angle(z[1:] * np.conj(z[:-1]))] * fs / 2 / np.pi
    out["steps"] = slot_steps(path, np.convolve(np.abs(wide), np.ones(10) / 10, "same"), fall * 5, wf)
    zero = fall // 2 - fs                                                                # where the noise's first sample leaves, if nothing took time
    x = tones.noise() / 2. ** 31
    at = zero + int(.15 * fs)
    f -= f[at:at + 8 * L].mean()
    f = np.where(a[::2][:len(f)] > .3, np.clip(f, -5000, 5000), 0)
    hz = np.arange(L // 2 + 1) * fs / L
    k = np.flatnonzero((hz > 65) & (hz < 3290))
    h = (np.fft.rfft(f[at:at + 8 * L].reshape(8, L).mean(0)) / np.fft.rfft(np.roll(x, -(at - zero))))[k] / 600
    d = np.arange(L)
    delay = d[np.argmax(np.abs(np.exp(2j * np.pi * np.outer(d, k) / L) @ (h / np.abs(h))))]
    H = np.zeros(len(hz), complex)
    H[k] = h
    steady = np.fft.irfft(H, L)
    out["delay"] = delay / 48
    print(f"steady carrier: delay of the sound {delay / 48:.2f} ms")
    lag, first_ms, moments = (np.arange(192) - 48) * 4 + delay, 31., 348                  # 31 to 60 ms after the gap began, 12 a ms
    where = np.arange(moments) * 4 + int(first_ms * 48) + fs
    f4 = np.convolve(f, sg.firwin(33, 5000, fs=fs), "same")
    g = np.array([steady[lag % L]] * moments) * 4
    if known:
        old = np.load(known)
        if abs(float(old["delay"]) * 48 - delay) > 2:
            print(f"    the delay was {float(old['delay']):.2f} ms in {known}")
        g[int((float(old["first"]) - first_ms) * 12):] = old["kernels"]
    X = {i: x[(where[:, None] - lag + i * step) % L] * 600 for i in range(1, 259)}
    Y = {i: f4[zero + where + i * step] for i in X}
    rms = lambda v: np.sqrt(np.mean(np.square(v), 0))
    size = rms(list(Y.values()))[12:].mean()
    out["known"] = np.array([rms([Y[i] - (X[i] * g).sum(1) for i in X if i // 65 == part]) for part in range(4)]) / size
    every = np.zeros((4, moments))                                                       # filters found anew, each burst judged by those found without it
    for part in range(4):
        mine = [i for i in X if i // 65 == part]
        r, A = np.array([Y[i] - (X[i] * g).sum(1) for i in mine]), np.array([X[i] for i in mine])
        for m in range(moments):
            q = np.c_[A[:, m], np.full(len(mine), A[:, m].std() * 5)]                    # and a constant: what the change itself does to the frequency
            c = q @ q.T
            best = []
            for weight in (1e-1, 1e-2, 1e-3):
                T = c @ np.linalg.inv(c + np.eye(len(c)) * weight * np.trace(c) / len(c))
                best.append(rms((r[:, m] - T @ r[:, m]) / (1 - np.diag(T))))
            every[part, m] = min(best)
    out["own"] = every / size
    print("error of the prediction, % of the noise's size, by ms on the same clock: with the filters of BURSTS / found anew with a constant, " + ", ".join(f"{v:g}" for v in LEADS) + " ms")
    for m in [*range(0, 42, 3), *range(42, moments - 12, 48)]:
        n = slice(m, m + 3)
        print(f"{first_ms + m / 12 - 31.5:6.2f}  " + "  ".join(f"{100 * rms(out['known'][q, n]):5.0f} /{100 * rms(out['own'][q, n]):4.0f}" for q in range(4)))
    return out


HANDHELD = 0x7F7D5DD57DFD                                                                # voice sync of a handheld, as in ../dmr-rx


def syncs(f, fs=48000):
    """middles of a handheld's voice syncs in this frequency, in samples with fractions"""
    sp = fs // 4800
    u = (np.arange(-6 * sp, 6 * sp + 1) + 1e-7) / sp
    rrc = (np.sin(np.pi * u * .8) + .8 * u * np.cos(np.pi * u * 1.2)) / (np.pi * u * (1 - (.8 * u) ** 2))
    y = np.convolve(f, rrc / rrc.sum(), "same")
    s = np.array([3 - 6 * (HANDHELD >> 47 - 2 * i & 1) for i in range(24)], float)       # only +-3 in a sync
    at = sp * np.arange(24)
    n = len(y) - at[-1]
    sums = [sum(y[k:k + n] * w for k, w in zip(at, v)) for v in (s - s.mean(), np.ones(24))]
    power = sum(y[k:k + n] ** 2 for k in at) - sums[1] ** 2 / 24
    r = sums[0] / np.sqrt(np.maximum(power, 1e3) * ((s - s.mean()) ** 2).sum())
    out = []
    for k in np.flatnonzero(r > .9):
        if r[k] == r[max(k - 200, 0):k + 200].max() and 0 < k < n - 1:
            out.append(k + .5 * (r[k + 1] - r[k - 1]) / (2 * r[k] - r[k - 1] - r[k + 1]) + at[-1] / 2)
    return np.array(out)


def timing(path, delay=22.5, table=Path(__file__).resolve().parents[3] / "tools/dmr/ic9700_fm_path.txt"):
    """TIMING: our bursts against a handheld's. delay: of the sound against half level of the falls, as slots() finds it, ms. The middle of a
    burst is meant to be 14.05 ms before its fall goes through half level, and 65.95 ms after the noise's first sample. -> {what: value}"""
    fs, L, out = 48000, tones.LONG, {}
    z = load(path, RATE // fs)
    f = np.convolve(np.r_[0, np.angle(z[1:] * np.conj(z[:-1]))] * fs / 2 / np.pi, sg.firwin(33, 5000, fs=fs), "same")
    wide = np.abs(np.convolve(z, sg.firwin(33, 15000, fs=fs), "same"))
    found = syncs(f)
    if len(found) < 5:
        raise SystemExit(f"only {len(found)} syncs of a handheld")
    n, good = np.round((found - found[0]) / 2880), np.ones(len(found), bool)
    for _ in range(3):
        line = np.polyfit(n[good], found[good], 1)
        good = np.abs(np.polyval(line, n) - found) < 5
    out["syncs"], out["ppm"] = good.sum(), (line[0] / 2880 - 1) * 1e6
    print(f"the handheld: {len(found)} syncs, {good.sum()} on one line within {np.abs(found - np.polyval(line, n))[good].max() / 48 * 1e3:.0f} us; 60 ms of its clock are {out['ppm']:+.2f} ppm off the HackRF's")
    middle = lambda i: line[1] + line[0] * i                                             # of its burst i
    i0 = int(-line[1] // line[0]) + 2
    its, gap = np.array([[np.median(wide[int(m) + d - 240:int(m) + d + 240]) for d in (0, 1440)] for m in map(middle, range(i0, int((len(z) - 4000 - line[1]) // line[0])))]).T
    ours = np.flatnonzero(gap > 6 * np.percentile(gap, 5))                               # a second and more without ours at the start
    if len(ours) < 50:
        raise SystemExit(f"only {len(ours)} bursts of ours between the handheld's")
    begin, end = i0 + ours[0], i0 + ours[-1]
    print(f"ours: in {len(ours)} of {end - begin + 1} places between its own; level {dB(np.median(gap[ours]) / np.median(its)):+.1f} dB against it")
    hz, re, im = np.loadtxt(table).T
    q = np.arange(L // 2 + 1) * fs / L
    meant = np.fft.rfft(tones.noise() / 2. ** 31) * 600 * (np.interp(q, hz, re) + 1j * np.interp(q, hz, im)) * ((q > 70) & (q < 3290))
    by = np.zeros((3, L))                                                                # [third of the run, time of the noise's first sample modulo its length]
    for i in range(begin + 1, end):
        a = int(middle(i)) + 1440 - 360                                                  # 7.5 ms before to 7.5 ms after
        w = np.zeros(L)
        w[:720] = np.clip(f[a:a + 720] - np.median(f[a:a + 720]), -4000, 4000)
        by[(i - begin) * 3 // (end - begin)] += np.fft.irfft(np.conj(np.fft.rfft(w)) * meant, L)[(a - np.arange(L)) % L]

    def peak(c):
        k = int(c.argmax())
        l, m, h = c[k - 1], c[k], c[(k + 1) % L]
        return k + .5 * (h - l) / (2 * m - l - h), m / np.sqrt(np.mean(c ** 2))
    at, sure = peak(by.sum(0))
    lies = []
    for i in (begin - 1, begin, begin + 1):                                              # which of its bursts came before our first? The one that leaves the least
        want = middle(i) + 1440 - (65.95 - delay) * 48                                   # the noise's first sample, if all is as meant
        lies.append((at - want + L / 2) % L - L / 2)
    k = int(np.argmin(np.abs(lies)))
    out["sound"], out["match"] = lies[k] / 48, sure
    out["thirds"] = [((peak(c)[0] - at + L / 2) % L - L / 2) / 48 for c in by]
    print(f"our sound (match {sure:.0f}): the middle of our bursts is {out['sound']:+.3f} ms from the middle between two of its; thirds of the run against the whole {' '.join(f'{d:+.3f}' for d in out['thirds'])}")
    level, rise = np.median(gap[ours]), []
    for i in range(begin + 1, end):                                                      # our carrier's start, in the 15 ms before our middle
        a = int(middle(i)) + 1440 + int((out["sound"] - 19) * 48)
        w = wide[a:a + 9 * 48] / level
        if (w[:48] < .3).all():
            rise.append((a + np.argmax(w > .5) - middle(i) - 1440) / 48)
    if rise:
        out["rise"] = np.median(rise)
        print(f"our carrier at half level {out['rise']:+.2f} ms from the middle between two of its (in {len(rise)} bursts clear of it, within {np.ptp(rise):.2f} ms): {out['rise'] - out['sound']:+.2f} from the middle of ours, -15.7 at 10 W, -15.9 at 50 W")
    else:
        print("our carrier's start is hidden by the handheld")
    return out


def level(path):
    """every half second: the deviation exceeded 10 % of the time, and the centre. Bits, not speech: both are steady in stock"""
    fs = 48000
    z = np.convolve(load(path, 60), sg.firwin(97, 9000, fs=fs), "same")
    on = np.flatnonzero(np.abs(z) > .5 * np.percentile(np.abs(z), 70))
    f = np.angle(z[1:] * np.conj(z[:-1])) * fs / 2 / np.pi
    out = []
    for at in np.arange(.5, (on[-1] - on[0]) / fs - .5, .5):
        q = f[on[0] + int((at + .06) * fs):on[0] + int((at + .44) * fs)]                 # clear of the changes at whole seconds
        low, high = np.percentile(q, [10, 90])
        out.append((at, (high - low) / 2, (high + low) / 2))
    print("from s  deviation  centre, Hz")
    for t, d, c in out:
        print(f"{t:5.1f} {d:9.0f} {c:9.0f}")
    return out


if __name__ == "__main__":
    {"dstar": dstar, "cw": cw, "gate": gate, "level": level, "key": key, "sound": sound, "bursts": bursts, "slots": slots, "timing": timing}[sys.argv[1]](*sys.argv[2:])
