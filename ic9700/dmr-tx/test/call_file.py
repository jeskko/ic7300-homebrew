#!/usr/bin/env python3
"""A DMR call as sound for the IC-9700's FM path, for ../../tx-test's plan CALL. Sends nothing.

    test/call_file.py learn PATH.npz fm-slots-A.cs8 [fm-slots-B.cs8 ...]   the path at each moment of a burst, from recordings of its plan
                                    SLOTS (0.8.0 or later, same power); how well it predicts bursts that weren't used
    test/call_file.py try PATH.npz fm-slots-C.cs8                          the same path against another recording
    test/call_file.py make PATH.npz CALL.iq CALL.SND [--centre 180] [--check OUT.wav] [--seed 1]
                                    CALL.iq from test/chain (mode handheld or direct, balanced: 37 12). OUT.wav: what would be on the air by
                                    the path found, with errors as they were in the recordings, for dmr-rx's test/host.c
    test/call_file.py check PATH.npz CALL.SND OUT.wav [--seed 1]           OUT.wav as above, from a finished file
    test/call_file.py air RECORDING.cs8 OUT.wav                            a recording of the radio sending it, for the same receiver

Times T: ms after a gap begins (half level), on a clock that lets the sound come out 22.5 ms after it went in. Everything at 12 kHz.
CALL.SND: "DMRCALL1", number of bursts, number of samples (32 bits, little-endian), samples of 16 bits at 12 kHz, 32767 = 1/6 of DR_MOD's
full scale. The first sample leaves 0.96 s after the plan began, the bursts' gaps begin at 1.02 s and every 60 ms from there."""
import argparse
import os
import sys
import wave
from pathlib import Path

os.environ.setdefault("OMP_NUM_THREADS", "1")            # small matrices: more threads only get in each other's way

import numpy as np
import scipy.signal as sg

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "tx-test")]
import radio_analyse as ra
import tones

FS, PERIOD, DELAY = 48000, 2880, 1080                   # samples of 48 kHz: 60 ms, and the sound's 22.5 ms
LIMIT, LIMITER = 1 / 6, 4390
SYMBOL = 32.2                                           # T of the first symbol's start: 1.4 ms after FM came back
T = np.arange(31 * 12, 61 * 12)                         # moments in the burst
COL = np.arange(-50 * 12, 66 * 12)                      # inputs, by the moment at which they come out
END = 59.1 * 12                                         # SLOTS: the sound stops with the command to end the carrier, at 59.25. CALL holds it 0.5 ms longer
CW, FM = (36.5 * 12, 51.8 * 12), 58.6 * 12              # where CW's filter alone, and FM's alone, was at work
LAG, LAG_CW = np.arange(-48, 144), np.arange(-60, 420)
BURSTS = np.arange(1, 259)
QUIET = 3000                                            # Hz: what the path may make of our sound at any time, heard or not
# What the radio's limiter does, from recorded calls (10 W): it looks AHEAD ms, holds HOLD and comes back with BACK. It always works on what
# the filter at that time gives (FM's or CW's), but for some ms after the change to CW (RAW) on the sound with some of its low notes still in it
AHEAD, HOLD, BACK, RAW = 14, 5, 8, (20, 35)
RAW_SAFE = 16, 42                                       # when make() stays clear of it
KNOTS = 30, 50, 65, 80, 100, 125, 160, 200, 260, 340, 450, 700      # Hz: how it hears the low notes then, size and degrees. Four ways that fit two
HEARS = (                                               # recordings about equally well: one plain high-pass, three found by trying. The second fits best
    ((0.03, 0.10, 0.42, 0.88, 1.00, 0.96, 0.94, 0.95, 0.96, 0.98, 0.99, 0.99), (63, 219, 188, 141, 95, 71, 54, 44, 34, 26, 20, 13)),
    ((0.00, 0.18, 0.57, 1.05, 1.87, 0.69, 0.88, 0.49, 0.70, 0.82, 1.41, 0.72), (31, 195, 212, 133, 70, 54, 83, 22, 137, 26, 1, -4)),
    ((0.20, 0.26, 0.20, 1.13, 1.66, 0.95, 0.50, 1.02, 1.83, 0.08, 1.01, 0.86), (49, 254, 226, 102, 71, 80, 103, 120, 38, -28, -56, 25)),
    ((0.38, 0.05, 0.39, 1.12, 1.45, 1.15, 0.87, 1.06, 0.95, 0.34, 0.97, 1.02), (11, 178, 211, 141, 65, 64, 114, 55, 69, 43, -11, 38)),
)
rms = lambda v, axis=None: np.sqrt(np.mean(np.square(v), axis))


def recorded(path):
    """frequency at BURSTS x T, Hz, and the steady filter at LAG"""
    a, first, _ = ra.envelope(path)
    begin = first + 48000
    fall = begin + np.argmax(a[begin:] < .5)
    z = np.convolve(ra.load(path, ra.RATE // FS), sg.firwin(129, 9000, fs=FS), "same")
    f = np.r_[0, np.angle(z[1:] * np.conj(z[:-1]))] * FS / 2 / np.pi
    zero, L = fall // 2 - FS, tones.LONG
    at = zero + int(.15 * FS)
    f = np.where(a[::2][:len(f)] > .3, np.clip(f - f[at:at + 8 * L].mean(), -5000, 5000), 0)
    hz, x = np.arange(L // 2 + 1) * FS / L, tones.noise() / 2. ** 31 * 600
    k = np.flatnonzero((hz > 65) & (hz < 3290))
    H = np.zeros(len(hz), complex)
    H[k] = (np.fft.rfft(f[at:at + 8 * L].reshape(8, L).mean(0)) / np.fft.rfft(np.roll(x, zero - at)))[k]
    delay = int(np.argmax(np.abs(np.exp(2j * np.pi * np.outer(np.arange(L), k) / L) @ (H[k] / np.abs(H[k])))))
    steady = np.fft.irfft(H, L)[(LAG * 4 + delay) % L] * 4                               # at 12 kHz a sample counts for four
    f4 = np.convolve(f, sg.firwin(33, 5000, fs=FS), "same")
    level = np.mean([a[::2][zero + FS + i * PERIOD + delay - DELAY:][:PERIOD + 480] for i in range(131, 195)], 0)    # FM 1.5 ms after the mark
    return f4[zero + FS + delay - DELAY + BURSTS[:, None] * PERIOD + T * 4], steady, level, delay


def noise_in():
    """what went in: BURSTS x COL"""
    x = tones.noise() / 2. ** 31 * 600
    return x[(FS - DELAY + BURSTS[:, None] * PERIOD + COL * 4) % len(x)]


def ridge(A, Y, weights):
    """-> coefficients, and the error for each row by what the other rows say"""
    c, best = A @ A.T, None
    for w in weights:
        inv = np.linalg.inv(c + np.eye(len(c)) * w * np.trace(c) / len(c))
        e = (inv @ Y) / np.diag(inv)
        if best is None or rms(e) < best[0]:
            best = rms(e), A.T @ (inv @ Y), e
    return best[1], best[2]


def learn(save, paths):
    both = [recorded(p) for p in paths]
    Y, steady, level = (np.mean([b[i] for b in both], 0) for i in range(3))
    print("delay of the sound: " + ", ".join(f"{b[3] / 48:.2f} ms" for b in both))
    X, B, E = noise_in(), np.zeros((len(T), len(COL))), np.zeros((len(BURSTS), len(T)))
    at = lambda m: m - COL[0]
    mid = np.flatnonzero((T >= CW[0]) & (T < CW[1]))
    rows = np.array([X[:, at(t) - LAG_CW] for t in T[mid]])                              # one filter for all these moments: moments x bursts x taps
    held = np.arange(len(BURSTS)) % 6
    solve = lambda who: np.linalg.solve((q := sum(r[who].T @ r[who] for r in rows)) + np.eye(len(LAG_CW)) * 1e-4 * np.trace(q) / len(q),
                                        sum(r[who].T @ Y[who, m] for r, m in zip(rows, mid)))
    for h in range(6):
        E[np.ix_(held == h, mid)] = Y[np.ix_(held == h, mid)] - np.array([r[held == h] @ g for g in [solve(held != h)] for r in rows]).T
    g = solve(held >= 0)
    for t, m in zip(T[mid], mid):
        B[m, at(t) - LAG_CW] = g
    for m, t in enumerate(T):
        if CW[0] <= t < CW[1]:
            continue
        if t >= FM:
            B[m, at(t) - LAG] = steady
            E[:, m] = Y[:, m] - X @ B[m]
            continue
        change = int((30.8 if t < CW[0] else 53) * 12)                                   # what was heard before the filter changed counts as means of 1.5 ms
        means = at(change) - 18 * np.arange(40)
        means = means[means >= 18]
        A = np.hstack([X[:, at(t) - LAG], np.array([X[:, e - 18:e].mean(1) for e in means]).T])
        c, E[:, m] = ridge(A, Y[:, m], (1e-2, 1e-3, 1e-4))
        B[m, at(t) - LAG] += c[:len(LAG)]
        for e, v in zip(means, c[len(LAG):]):
            B[m, e - 18:e] += v / 18
    each = np.concatenate([E + (b[0] - Y) for b in both])                                # with each recording's own noise
    each[:, T >= END] = each[:, np.flatnonzero(T >= END) - 24]
    stop = int(END * 4)
    np.savez(save, B=B, E=each, level=np.r_[level[:stop], np.full(24, level[stop - 48:stop].mean()), level[stop:-24]])
    told("error for bursts that weren't used, Hz", E, Y)


def told(what, E, Y):
    print(f"{what} (the noise itself: {rms(Y[:, 24:]):.0f} Hz), by T in ms:")
    edge = np.r_[np.arange(31, 34, .25), np.arange(34, 61, 1)]
    for lo, hi in zip(edge, np.r_[edge[1:], 61]):
        print(f"  {lo:5.2f} {rms(E[:, (T >= lo * 12) & (T < hi * 12)]):5.0f}", end="\n" if hi in (34, 42, 50, 58, 61) else "")


def compare(path, other):
    Y, _, _, delay = recorded(other)
    print(f"delay of the sound: {delay / 48:.2f} ms")
    told("error", Y - noise_in() @ np.load(path)["B"].T, Y)


def filters(B):
    """FM's filter at LAG and CW's at LAG_CW"""
    row = lambda t: int(np.flatnonzero(T == t)[0])
    return B[row(60 * 12), 60 * 12 - COL[0] - LAG], B[row(45 * 12), 45 * 12 - COL[0] - LAG_CW]


def hears(cw):
    """what the limiter may hear just after the change to CW, filters at LAG_CW: CW's as it is above 500 Hz, and below as in HEARS"""
    n = 12000
    x = np.zeros(n)
    x[LAG_CW % n] = cw
    h, f = np.fft.rfft(x), np.arange(n // 2 + 1)
    slope = np.polyfit(f[600:1500], np.unwrap(np.angle(h))[600:1500], 1)[0]
    w, at, knots = np.interp(f, [300, 500], [0, 1]), np.log(np.maximum(f, 1)), np.log(KNOTS)
    h = np.where((f > 3600) | (f < 15), 0, h * w + np.abs(h[600:1500]).mean() * np.exp(1j * slope * f) * (1 - w))
    return [np.fft.irfft(h * np.interp(at, knots, size, right=1) * np.exp(1j * np.radians(np.interp(at, knots, turn, right=0))), n)[LAG_CW % n] for size, turn in HEARS]


def inside(B):
    """what the limiter may look at, by this period's input and by the last one's: FM's filter for what went in during FM, CW's from 22 to
    53 ms, and the sound with low notes for a while after the change to CW. Around the changes any of them may be at work. From before
    3 ms, where this period's input begins, to beyond 63: what it leaves behind for the next"""
    fm, cw = filters(B)
    rows = []
    for g, lag, parts in ((fm, LAG, ((-2, 24), (52, 76))), (cw, LAG_CW, ((21, 54),)), *((h, LAG_CW, (RAW_SAFE,)) for h in hears(cw))):
        for t in (t for a, b in parts for t in range(a * 12, b * 12)):
            r, c = np.zeros(1440), t - lag - 36 + 720
            r[c[(c >= 0) & (c < 1440)]] = g[(c >= 0) & (c < 1440)]
            rows.append(r)
    rows = np.array(rows)
    return rows[:, 720:], rows[:, :720]


def lowest():
    """what an input of one period has below 90 Hz, where the path was not learned and lets nothing through, in Hz as CW's filter would"""
    h = sg.firwin(481, 90, fs=12000) * 3e5
    return np.array([np.convolve(v, h)[::20] for v in np.eye(720)]).T


def smooth():
    """inputs of one period with nothing above 3.1 kHz, of which the recordings say nothing, as columns. They fade out at both ends of the
    period, where the carrier is off"""
    h = sg.firwin(91, 3100, fs=12000, pass_zero=False)
    D = np.array([np.convolve(v, h) for v in np.eye(720)])
    size, V = np.linalg.eigh(D @ D.T)
    return V[:, size < 1e-4]


def make(a):
    k = np.load(a.path)
    B = k["B"]
    z = np.fromfile(a.call, "<c8")
    amp = abs(z)
    hz = np.where(amp < .02, 0, np.angle(z * np.conj(np.roll(z, 1))) * FS / 2 / np.pi - a.centre)
    on = np.flatnonzero(amp > .5)[0] + 22                                                # half level is 0.46 ms before the first symbol begins (tx_gate)
    n = int(np.ceil((np.flatnonzero(amp > .5)[-1] - on) / PERIOD))
    want = lambda i: np.interp(on + i * PERIOD + T * 4 - SYMBOL * 48, np.arange(len(hz)), hz)
    use = (T >= int((SYMBOL - .3) * 12)) & (T < int((SYMBOL + 27.8) * 12))
    t = np.arange(-30, 31) / 2.5 + 1e-7                                                  # errors count as the receiver's filter lets them through
    rrc = (np.sin(np.pi * t * .8) + .8 * t * np.cos(np.pi * t * 1.2)) / (np.pi * t * (1 - (.8 * t) ** 2))
    see = np.array([np.convolve(v, rrc / rrc.sum(), "same") for v in np.eye(use.sum())]).T + .1 * np.eye(use.sum())
    here = (COL >= 36) & (COL < 36 + 720)                                                # the input that is this burst's own: T from 3 to 63 ms
    before = np.flatnonzero(COL < 36)
    A, A0, last = B[:, here], B[:, before], np.zeros(720)
    see *= 1 / np.sqrt(1 + (rms(k["E"][:, use], 0) / a.trust) ** 2)                         # no force where the path hardly follows
    q = see @ A[use]
    (G, G0), V, little = inside(B), smooth(), 1e-4
    G, Qv, low = G @ V, q @ V, lowest() @ V
    Q = Qv.T @ Qv + np.linalg.norm(q, 2) ** 2 * a.weight * np.eye(V.shape[1]) + little * G.T @ G + a.low * low.T @ low
    plain, K = np.linalg.inv(Q), Qv.T @ see
    u, peaks, gaps, worst = [], [], [], []
    for i in range(n):
        old = G0 @ last
        y, w = K @ (want(i) - A0 @ last[COL[before] + 720 - 36])[use] - little * G.T @ old, np.zeros(len(G))
        v = plain @ y
        for _ in range(a.rounds):                                                        # more weight where it is still too much
            out = abs(G @ v + old)
            if out.max() < QUIET * 1.05:
                break
            w = np.minimum(np.clip(w, little, None) * np.clip(out / QUIET, 1, 3) ** 3, 1)
            over = w > little
            v = np.linalg.solve(Q + (G[over].T * w[over]) @ G[over], y - G[over].T @ (w[over] * old[over]))
        out, x = abs(G @ v + old), V @ v
        worst.append(out.argmax())
        gaps.append(out.max())
        peaks.append(abs(x).max())
        last = np.clip(x, -.95 * LIMIT, .95 * LIMIT)
        u.append(last)
    u = np.concatenate(u)
    f, power = sg.welch(u, 12000, nperseg=720)
    print(f"{n} bursts, {1.02 + .06 * n:.1f} s from the plan's start; largest input usually {np.median(peaks) / LIMIT:.2f}, at most {max(peaks) / LIMIT:.2f} of what the path takes, "
          f"{100 * np.mean(np.array(peaks) > .95 * LIMIT):.0f} % of the bursts cut; before the limiter at most {max(gaps):.0f} Hz; "
          f"above 3.3 kHz {10 * np.log10(power[f > 3300].sum() / power.sum()):.0f} dB")
    first = (PERIOD + 4 * 36 - DELAY) // 4                                               # in the file: the gap of burst 0 begins 60 ms after its first sample
    out = np.rint(np.r_[np.zeros(first), u] / LIMIT * 32767).astype("<i2")
    Path(a.out).write_bytes(b"DMRCALL1" + np.array([n, len(out)], "<u4").tobytes() + out.tobytes())
    if a.verbose:
        print('most before the limiter, by burst: ' + ' '.join(f'{r}:{g:.0f}' for r, g in zip(worst, gaps)))
    if a.check:
        onair(a.check, k, a.out, np.random.default_rng(a.seed))


def onair(path, k, file, rng):
    """What the finished file would put on the air, with errors and level as in the recordings; 12 kHz IF, as the radio's USB sound has it"""
    raw = Path(file).read_bytes()
    n, m = np.frombuffer(raw[8:16], "<u4").astype(int)
    u = np.r_[np.frombuffer(raw[16:], "<i2") / 32767 * LIMIT, np.zeros(1000)]
    if raw[:8] != b"DMRCALL1" or len(raw) != 16 + 2 * m:
        raise SystemExit("not a good call file")
    size, E, air, level = rms(tones.noise() / 2. ** 31 * 600), k["E"], [], k["level"]
    change = (T > 52 * 12) & (T < 56 * 12)
    fm, cw = (np.convolve(u, g)[-lag[0]:][:len(u)] for g, lag in zip(filters(k["B"]), (LAG, LAG_CW)))
    t = (np.arange(len(u)) - 450) % 720 / 12
    heard = np.where((t >= 22.3) & (t < 53), cw, fm)                                     # the limiter's input
    heard = np.where((t >= RAW[0]) & (t < RAW[1]), np.convolve(u, hears(filters(k["B"])[1])[1])[-LAG_CW[0]:][:len(u)], heard)
    held = np.r_[abs(heard), np.zeros(12 * AHEAD)]
    gain, top = np.ones(len(u)), LIMITER
    for j in range(len(u)):
        top = max(held[max(0, j - 12 * HOLD):j + 12 * AHEAD + 1].max(), LIMITER + (top - LIMITER) * np.exp(-1 / (12 * BACK)))
        gain[j] = LIMITER / top
    print(f"the limiter would be at work in {100 * np.mean([gain[450 + 720 * i + 34 * 12:450 + 720 * i + 59 * 12].min() < .97 for i in range(n)]):.0f} % of the bursts")
    for i in range(n):
        leaves = 1.02 + .06 * i + (COL * 4 - DELAY) / FS                                 # s from the plan's start; in SLOTS the gap after 2 s heard the noise's sample 48000 - DELAY + 4 COL
        at = np.rint((leaves - .96) * 12000).astype(int)
        x = np.where(at < 0, 0, u[np.maximum(at, 0)])
        own = x[(COL >= 36) & (COL < 756)]
        louder = np.where(T < CW[0], rms(own), np.where(change, rms(x[(COL >= 52.3 * 12) & (COL < 53.7 * 12)]), size)) / size      # the path's own errors grow with the input
        air.append((k["B"] @ x) * gain[450 + 720 * i + T] + E[rng.integers(len(E))] * louder)
    y, amp = np.zeros((n + 12) * PERIOD), np.zeros((n + 12) * PERIOD)
    burst = np.arange(31 * 48 - 72, PERIOD + 48)                                         # from before the mark to after the fall
    for i, f in enumerate(air):
        s = (i + 5) * PERIOD
        y[s + burst] = np.interp(burst, T * 4, np.clip(f, -LIMITER, LIMITER))
        amp[s + burst] = level[burst]
    out = 8000 * amp * np.cos(2 * np.pi * (12000 * np.arange(len(y)) + np.cumsum(y)) / FS) + rng.normal(0, 60, len(y))
    with wave.open(str(path), "wb") as o:
        o.setparams((2, 2, FS, 0, "NONE", ""))
        o.writeframes(np.column_stack((out, 0 * out)).round().astype("<i2").tobytes())


def air(recording, out):
    """a recording of radio_capture.py -> 12 kHz IF for dmr-rx's test/host.c; level as the strongest 10 % of it"""
    z = np.convolve(ra.load(recording, 60), sg.firwin(129, 9000, fs=FS), "same")
    z *= 8000 / np.percentile(abs(z), 90)
    x = np.clip((z * np.exp(2j * np.pi * .25 * np.arange(len(z)))).real, -32000, 32000)
    with wave.open(str(out), "wb") as o:
        o.setparams((2, 2, FS, 0, "NONE", ""))
        o.writeframes(np.column_stack((x, 0 * x)).round().astype("<i2").tobytes())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = p.add_subparsers(dest="what", required=True)
    q = s.add_parser("learn"); q.add_argument("path"); q.add_argument("recordings", nargs="+")
    q = s.add_parser("try"); q.add_argument("path"); q.add_argument("recording")
    q = s.add_parser("make"); q.add_argument("path"), q.add_argument("call"), q.add_argument("out"), q.add_argument("--centre", type=float, default=180)
    q.add_argument("--weight", type=float, default=3e-4), q.add_argument("--low", type=float, default=3e-2), q.add_argument("--rounds", type=int, default=20), q.add_argument("--trust", type=float, default=150), q.add_argument("--check"), q.add_argument("--verbose", action="store_true"), q.add_argument("--seed", type=int, default=1)
    q = s.add_parser("check"); q.add_argument("path"), q.add_argument("out"), q.add_argument("wav"), q.add_argument("--seed", type=int, default=1)
    q = s.add_parser("air"); q.add_argument("recording"); q.add_argument("out")
    a = p.parse_args()
    air(a.recording, a.out) if a.what == "air" else onair(a.wav, np.load(a.path), a.out, np.random.default_rng(a.seed)) if a.what == "check" else learn(a.path, a.recordings) if a.what == "learn" else compare(a.path, a.recording) if a.what == "try" else make(a)
