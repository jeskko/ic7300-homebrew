#!/usr/bin/env python3
"""TX TEST's plan GRID read over USB (0.7.0 and later): where the FPGA's steps of 0.5 ms lie against the radio's timer, and how
fast they move. Only reads: nothing is set, started or transmitted. Start GRID on the radio's screen (GRID, ARM), then
  grid_usb.py [--seconds 120] [--out FILE]      reads and keeps the probes
  grid_usb.py --file FILE                       the calculation again, without a radio"""
import argparse
import glob
import sys
import time
from pathlib import Path

import numpy as np

PROBE, WINDOW, STEP = .016, 256, 500.                            # s from one probe to the next; probes in 4 s; us


def expected(i, step, first, pause):
    """After how many ticks of 250 us probe i is seen. `step`: where a step lies then, us after our even ticks; a commit counts from the
    first step that comes `first` us after its tick, and `pause` us more for each word before it"""
    odd = (i & 1) * 250.
    there = odd + first + (i >> 1 & 15) * pause
    return np.clip(np.ceil((there + (step - there) % STEP - odd) / 250. - 1e-9), 1, 6).astype(int)


def report(i, seen):
    """One straight line through all probes: every place and pace is tried roughly, then the best one is made better"""
    print(f"{len(i)} probes in {(i[-1] - i[0]) * PROBE:.0f} s, {np.sum(seen == 0)} spoilt by stock's own words")
    i, seen = i[seen > 0], seen[seen > 0]
    t0 = i.mean() * PROBE
    t = i * PROBE - t0
    share = lambda x, k=slice(None): np.mean(expected(i[k], x[0] + x[1] * t[k], x[2], x[3]) == seen[k])
    near = abs(t) < 10.                                          # roughly, in 20 s
    x = np.array(max(((share((p, d, 199., 39.), near), p, d) for d in np.arange(-45., 45.1, 1.5) for p in np.arange(0., STEP, 20.)))[1:] + (199., 39.))
    rng, best = np.random.default_rng(1), share(x)
    for n in range(5000):
        y = x + rng.normal(size=4) * (15., 1., 10., 1.) * rng.choice((1., .3, .1))
        if (v := share(y)) >= best:
            x, best = y, v
    place, drift, first, pause = x
    print(f"the steps move by {drift:+.2f} us a second; at {t0:.0f} s one lies {place % STEP:.0f} us after an even tick. {best:.1%} of the probes agree")
    print(f"a commit counts from the first step that comes {first:.0f} us after its tick, {pause:.1f} us more for each word before it")
    for a in range(0, len(i) - 200, max(250, len(i) // 15)):     # pieces of 4 s or more by themselves: does the line bend?
        k = slice(a, a + max(250, len(i) // 15))
        by = np.arange(-100., 101., 5.)
        n = np.array([share((place + e, drift, first, pause), k) for e in by])
        print(f"  {t[k].mean() + t0:5.0f} s: {np.mean(by[n >= n.max() - 1e-9]):+4.0f} us off the line, {n.max():.0%} agree")
    return drift, place % STEP, best


def read(r, app, seconds):
    got, end, told = {}, time.monotonic() + seconds, 0.
    first = run = None
    while time.monotonic() < end:
        says = app(r)
        if says is None:
            sys.exit("no answer from TX TEST: 0.7.0 or later must be open on the radio")
        if says["plan"] != 6 or says["state"] not in (1, 2):
            if got:
                print("GRID has ended on the radio")
                break
            sys.exit("GRID isn't running: choose GRID on the radio's screen and press ARM")
        run = says["runs"] if run is None else run
        if says["runs"] != run:
            print("GRID was started again on the radio: only the first run is used")
            break
        last, seen = says["probes"], says["seen"]
        for k, c in enumerate(seen):
            got[last - len(seen) + k] = int(c)
        if time.monotonic() - told > 10:
            told = time.monotonic()
            print(f"  {len(got)} probes, {last * PROBE:.0f} s after ARM", flush=True)
        time.sleep(.25)
    i = np.array(sorted(got))
    return i, np.array([got[k] for k in i])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--seconds", type=float, default=120), p.add_argument("--out", type=Path), p.add_argument("--file", type=Path)
    p.add_argument("--port"), p.add_argument("--baud", type=int, default=115200), p.add_argument("--address", type=lambda v: int(v, 16))
    a = p.parse_args()
    if a.file:
        i, seen = np.loadtxt(a.file, dtype=int).T
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dmr-tx" / "test"))
        import radio_capture
        ports = [a.port] if a.port else sorted(glob.glob("/dev/serial/by-id/*IC-9700*A-if00*"))
        if len(ports) != 1:
            p.error(f"which port? {ports}")
        i, seen = read(radio_capture.Radio(ports[0], a.baud, a.address), radio_capture.app, a.seconds)
        if a.out:
            np.savetxt(a.out, np.c_[i, seen], fmt="%d")
    if len(i) < WINDOW:
        sys.exit("too few probes")
    missing = i[-1] - i[0] + 1 - len(i)
    if missing:
        print(f"{missing} probes were missed")
    report(i, seen)


if __name__ == "__main__":
    main()
