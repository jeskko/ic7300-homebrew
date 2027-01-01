#!/usr/bin/env python3
"""Send the bursts of test/chain.c through the model of the IC-9700's normal FM transmit path (tools/dmr/tx_path_sim.py):

    test/fm_path.py CALL.iq OUT.wav [--weight 1e-5] [--off 0.03] [--plain]

Each burst gets the input that comes out right after the path's filters; the time between bursts, when the carrier is off, is free.
--off: the real filter's corner is that much higher than the model's. --plain: no correction. OUT.wav is for dmr-rx's test/host.c."""
import argparse
import pathlib
import sys
import wave

import numpy as np
from scipy.linalg import toeplitz
from scipy.optimize import least_squares

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "tools/dmr"))
import tx_path_sim as sim  # noqa: E402

PERIOD, T = 2880, 720                                   # 60 ms at 48 and at 12 kHz


def main():
    a = argparse.ArgumentParser()
    a.add_argument("call"), a.add_argument("out")
    a.add_argument("--weight", type=float, default=1e-5), a.add_argument("--off", type=float, default=0), a.add_argument("--plain", action="store_true")
    a = a.parse_args()
    z = np.fromfile(a.call, "<c8")
    amp = abs(z)
    hz = np.angle(z * np.conj(np.roll(z, 1))) * 48000 / 2 / np.pi
    hz[amp < .02] = 0
    fit = least_squares(sim.misfit, [190, .5, 3200, .6]).x
    model, real = sim.path(fit), sim.path(fit, a.off)
    gain = abs(sim.response(model, np.array([1000.])))[0]
    step = np.zeros(2 * PERIOD)
    step[:4] = 1
    h = sim.through(model, step).reshape(-1, 4).mean(1) * 1944 / gain
    here, before = toeplitz(h[:T], np.zeros(T)), toeplitz(h[T:], h[T:0:-1])      # this period's input, and what is left of the last one
    n = len(z) // PERIOD
    w = slice(348, 702)                                 # the burst, 27.5 ms, and its edges; the free time comes first
    shift = PERIOD // 2 - 120
    hz, amp = np.roll(hz, shift), np.roll(amp, shift)
    # No constant offset allowed: receivers take the centre from burst A and keep it until F
    b = here[w]
    k = np.linalg.solve(b.T @ b + np.eye(T) * a.weight * 1944 ** 2 / 10, b.T)
    u, last, peaks = [], np.zeros(T), []
    for i in range(n):
        want = hz[i * PERIOD:(i + 1) * PERIOD].reshape(-1, 4).mean(1)
        if a.plain:
            x = want / 1944
        elif amp[i * PERIOD:(i + 1) * PERIOD].max() < .5:
            x = np.zeros(T)
        else:
            x = k @ (want - before @ last)[w]
            peaks.append(abs(x).max())
        u.append(x)
        last = x
    y = np.clip(sim.through(real, np.repeat(np.concatenate(u), 4) * 1944 / gain), -4400, 4400)
    amp = amp[:len(y)]
    rng = np.random.default_rng(1)
    out = 8000 * amp * np.cos(2 * np.pi * (12000 * np.arange(len(y)) + np.cumsum(y)) / 48000) + rng.normal(0, 60, len(y))
    with wave.open(a.out, "wb") as f:
        f.setparams((2, 2, 48000, 0, "NONE", ""))
        f.writeframes(np.column_stack((out, 0 * out)).round().astype("<i2").tobytes())
    if peaks:
        print(f"largest input: usually {np.median(peaks):.0f}, at most {max(peaks):.0f} times a 1 kHz tone of 1944 Hz")


if __name__ == "__main__":
    main()
