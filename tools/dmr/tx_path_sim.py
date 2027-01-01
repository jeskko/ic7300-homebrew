#!/usr/bin/env python3
"""Can DMR's 4-level FSK go through the IC-9700's normal FM transmit audio path? A calculation, no radio needed.

The path is modelled from the response OpenHamShack measured on a real IC-9700 (icom-docs, 17 Dec 2026): high-pass,
pre-emphasis, low-pass, limiter at 4.4 kHz. Errors are in % of what a wrong decision takes, after the receiver's
filter. "Input" is the largest sample sent, 1 = a 1 kHz tone with DMR's outer deviation (1944 Hz).
Takes about 10 seconds. Results: notes/ic9700-dmr-tx.md
"""
import numpy as np
from scipy import signal
from scipy.linalg import toeplitz
from scipy.optimize import least_squares

FS, SPS = 48000, 10
RNG = np.random.default_rng(1)
FREQ = np.array([100, 150, 200, 300, 500, 700, 1000, 1500, 2000, 2500, 3000])
# against an ideal 6 dB per octave slope; 500 Hz to 2 kHz within 0.4 dB
MEASURED = 20 * np.log10(FREQ / 1000) + [-14.8, -6.2, -2.8, -.4, .2, .1, 0, -.1, -.4, -1.6, -3.8]


def rrc(a=.2, span=12):
    t = np.arange(-span * SPS, span * SPS + 1) / SPS + 1e-7
    return (np.sin(np.pi * t * (1 - a)) + 4 * a * t * np.cos(np.pi * t * (1 + a))) / (np.pi * t * (1 - (4 * a * t) ** 2))


H = rrc()
H /= H.sum()                                            # passes slow changes unchanged, as DMR's filters do


def path(p, off=0.0):
    w, wl = 2 * np.pi * p[0] * (1 + off), 2 * np.pi * p[2]
    return [signal.bilinear([1, 0, 0], [1, 2 * p[1] * w, w * w], FS),
            signal.bilinear([wl * wl], [1, 2 * p[3] * wl, wl * wl], FS), ([1, -1], [1, 0])]


def response(secs, f):
    return np.prod([signal.freqz(b, a, worN=f, fs=FS)[1] for b, a in secs], axis=0)


def misfit(p):
    h = 20 * np.log10(abs(response(path(p), np.append(FREQ, 1000.))))
    return h[:-1] - h[-1] - MEASURED


def through(secs, x):
    for b, a in secs:
        x = signal.lfilter(b, a, x)
    return x


def shaped(sym):                                        # deviation in Hz: outer symbols +-1944
    x = np.zeros(len(sym) * SPS)
    x[::SPS] = sym
    return signal.fftconvolve(x, H, "same") * 648 * SPS


def continuous(name, lowest=None, off=0.0, flat=False, n=24000):
    sym = RNG.choice([-3, -1, 1, 3], n)
    tx, peak = shaped(sym), 0
    y = tx
    if not flat:
        x = tx / GAIN
        if lowest:
            f = np.fft.rfftfreq(len(tx), 1 / FS)
            w = np.where((f >= lowest) & (f < 3000), 1 / response(path(FIT), np.maximum(f, .001)), 0)
            x = np.fft.irfft(np.fft.rfft(tx) * w, len(tx))
        peak = abs(x).max() * GAIN / 1944
        y = np.clip(through(path(FIT, off), x), -4400, 4400)
    r, s = signal.fftconvolve(y, H, "same"), sym[200:-200]
    best = (9, 1)
    for d in range(-SPS, SPS + 1):
        v = r[np.arange(200, n - 200) * SPS + d]
        g, c = np.polyfit(s, v, 1)
        v = (v - c) / g
        best = min(best, (np.std(v - s), np.mean(np.clip(2 * np.round((v + 3) / 2) - 3, -3, 3) != s)))
    print(f"  {name:44s} error {100 * best[0]:5.1f} %, wrong symbols {100 * best[1]:5.2f} %, input {peak:8.1f}")


def bursts(weight, n=40):
    """27.5 ms of every 60 ms are on the air; the rest of the input is free. At 12 kHz."""
    t, on = 720, slice(360, 690)
    step = np.zeros(t * 4)
    step[:4] = 1
    m = {off: toeplitz(through(path(FIT, off), step)[3::4], np.zeros(t)) * 1944 / GAIN for off in (0, .03, .1)}
    b = np.hstack([m[0][on], np.full((330, 1), 50.)])   # the last one: a constant offset, which a receiver removes
    reg = np.eye(t + 1) * weight * 1944 ** 2 / 10
    reg[-1, -1] = 1e-3
    k = np.linalg.solve(b.T @ b + reg, b.T)
    err, peak, offset = {o: [] for o in m}, [], []
    for _ in range(n):
        sym = RNG.choice([-3, -1, 1, 3], 156)
        want = shaped(sym)[120:1440:4]
        u = k @ want
        peak.append(abs(u[:t]).max())
        offset.append(50 * u[-1])
        for o, a in m.items():
            d = np.clip(a @ u[:t], -4400, 4400)[on] - want
            e = signal.fftconvolve(np.repeat(d - d.mean(), 4), H, "same")[np.arange(5, 127) * SPS]
            err[o].append(np.std(e) / 648)
    print(f"  input {np.median(peak):5.1f} (most {max(peak):5.1f}), offset {np.std(offset):3.0f} Hz, error "
          + ", ".join(f"{100 * np.median(v):.1f} % (filter {100 * o:.0f} % off)" for o, v in err.items()))


if __name__ == "__main__":
    FIT = least_squares(misfit, [190, .5, 3200, .6]).x
    GAIN = abs(response(path(FIT), np.array([1000.])))[0]
    print("model: high-pass %.0f Hz (damping %.2f), low-pass %.0f Hz (%.2f)," % tuple(FIT), "largest misfit %.1f dB" % abs(misfit(FIT)).max())
    both = signal.fftconvolve(shaped(np.array([-3, 3] * 40 + [3] * 60)), H, "same")
    print(f"check: {both[:800:10][20:60].min():.0f} to {both[:800:10][20:60].max():.0f} Hz for alternating outer symbols, {both[1100]:.0f} Hz for equal ones")
    print("continuous:")
    continuous("flat path", flat=True)
    continuous("normal path, nothing corrected")
    for low in (100, 50, 20, 10):
        continuous(f"corrected down to {low} Hz", low)
    continuous("corrected down to 20 Hz, filter 10 % off", 20, .1)
    print("bursts, more correction line by line:")
    for weight in (1e-2, 1e-3, 1e-4, 1e-5, 1e-6):
        bursts(weight)
