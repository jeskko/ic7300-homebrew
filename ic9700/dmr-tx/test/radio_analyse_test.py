#!/usr/bin/env python3
"""radio_analyse.py's "gate" and "level" on made signals: what was put in must come out. About 20 s, no radio."""
import contextlib
import io
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import scipy.signal as sg

import radio_analyse as ra

FS, WHOLE = 96000, ra.RATE // 96000                      # made at 96 kHz, then brought to the recording's rate


def carrier(ramp_on, ramp_off, late, jitter, follows, rng):
    """10 s on the air; straight ramps of these lengths in ms, switched at the plan's times"""
    n = 10 * FS
    a = np.ones(n)
    for start, which in ((1, 0), (3.5, 1), (6, 2)):
        if not follows[which]:
            continue
        on, off = ramp_on[which], ramp_off[which]
        for i in range(34):
            s = start + .06 * i + (late + rng.uniform(-jitter, jitter)) / 1e3
            e = (min(start + .06 * i + .03, start + 2) * 1e3 + late + rng.uniform(-jitter, jitter)) / 1e3
            k = np.arange(int((s - .01) * FS), int((e + .02) * FS))
            t = k / FS * 1e3
            a[k] *= np.clip(np.maximum(1 - (t - s * 1e3 + off / 2) / off, (t - e * 1e3 + on / 2) / on), 0, 1)
    return a


def signal(path, a, deviation, offset=300):
    """random bits with a Gaussian filter, recorded as by a HackRF"""
    rng = np.random.default_rng(1)
    n = len(a)
    bits = np.repeat(rng.choice([-1., 1.], n // 20 + 1), 20)[:n]
    t = np.arange(-40, 41) / 20
    g = np.exp(-2 * (np.pi * .5 * t) ** 2 / np.log(2))
    f = np.convolve(bits, g / g.sum(), "same") * deviation + offset
    z = np.r_[np.zeros(FS // 2), a * np.exp(2j * np.pi * np.cumsum(f) / FS), np.zeros(FS // 2)].astype(np.complex64)
    x = sg.resample_poly(z, WHOLE, 1).astype(np.complex64)
    x *= np.tile(np.exp(2j * np.pi * np.arange(144) * ra.UP / ra.RATE).astype(np.complex64), len(x) // 144 + 1)[:len(x)]
    r = np.random.default_rng(2)
    noise = r.standard_normal((2, 1 << 20), dtype=np.float32) * 1.5
    k = len(x)
    out = np.empty((k, 2), np.int8)
    for c, part in enumerate((x.real, x.imag)):
        out[:, c] = np.clip(np.rint(part * 40 + np.resize(noise[c], k)), -127, 127)
    out.tofile(path)


def gate_case(name, follows, ramp_on, ramp_off, late, jitter):
    with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(t, "x.cs8")
        signal(p, carrier(ramp_on, ramp_off, late, jitter, follows, np.random.default_rng(3)), 1090)
        got = list(ra.gate(p).values())
    good = True
    for g, f, on, off in zip(got, follows, ramp_on, ramp_off):
        good &= bool(g) == f
        if g and f:
            good &= abs(g["rise"] - .8 * on) < .15 + .05 * on and abs(g["fall"] - .8 * off) < .15 + .05 * off and g["left"] < -30
            good &= all(abs(g[k][0] - late) < .1 + jitter / 2 and max(-g[k][1], g[k][2]) < jitter * 2 + .1 for k in ("on", "off"))
            good &= jitter < .3 or max(-g["on"][1], g["on"][2]) > jitter * .6
    return good, name, said.getvalue()


def level_case(name):
    steps = ((0, 1090, 300), (2, 2180, 300), (4, 3250, 300), (6, 1090, 300), (7, 545, 900), (9, 1090, 300))
    dev, off = np.zeros(10 * FS), np.zeros(10 * FS)
    for s, d, o in steps:
        dev[int(s * FS):], off[int(s * FS):] = d, o
    with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(t, "x.cs8")
        signal(p, np.ones(10 * FS), dev, off)
        got = ra.level(p)
    good = len(got) >= 17
    for at, d, c in got:
        want = [x for x in steps if x[0] <= at + .01][-1]
        good &= abs(d / want[1] - 1) < .1 and abs(c - want[2]) < 60
    return good, name, said.getvalue()


def main():
    cases = [(gate_case, "all three follow, the third with 8 ms", (True,) * 3, (3.6, 1.6, 8), (3.6, 1.6, 8), .4, .05),
             (gate_case, "bit 16 does nothing, switching uneven by 0.5 ms", (True, False, True), (1.6, 1, 3.6), (3.6, 1, 3.6), 1.2, .5),
             (gate_case, "nothing follows", (False,) * 3, (1, 1, 1), (1, 1, 1), 0, 0),
             (level_case, "deviation and centre in steps")]
    with ProcessPoolExecutor(4) as pool:
        done = [f.result() for f in [pool.submit(*c) for c in cases]]
    for good, name, said in done:
        print("ok   " if good else "FAIL ", name)
        if not good or "-v" in sys.argv:
            print(said)
    sys.exit(sum(not g for g, _, _ in done))


if __name__ == "__main__":
    main()
