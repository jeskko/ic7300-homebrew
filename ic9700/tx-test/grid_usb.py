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


def expected(i, step, pause):
    """After how many ticks of 250 us probe i is seen, if a step lies `step` us after our even ticks and two words are `pause` us apart"""
    at = (i & 1) * 250. + (i >> 1 & 15) * pause + 3.
    return np.minimum(np.ceil((at + (step - at) % STEP - (i & 1) * 250.) / 250. - 1e-9), 6).astype(int)


def line(i, seen):
    """The windows of 4 s first, each by itself; then one line through the places that don't jump, then all probes around it"""
    middle, place, share = [], [], []
    pauses = {}
    for pause in np.arange(36., 50., 2.):                        # one pause for all: the one that lets the windows agree best
        rows = []
        for a in range(0, len(i) - WINDOW // 2, WINDOW):
            j, s = i[a:a + WINDOW], seen[a:a + WINDOW]
            j, s = j[s > 0], s[s > 0]
            if len(j) < 32:
                continue
            p = np.arange(0., STEP, 5.)
            n = np.array([np.mean(expected(j, v, pause) == s) for v in p])
            top = n >= n.max() - 1e-9                            # several places may do equally well: the middle, round the circle
            z = np.sum(np.exp(2j * np.pi * p[top] / STEP))
            rows.append((j.mean() * PROBE, np.angle(z) / 2 / np.pi * STEP % STEP, n.max()))
        pauses[pause] = np.array(rows)
    pause = max(pauses, key=lambda v: pauses[v][:, 2].mean())
    middle, place, share = pauses[pause].T
    return middle, place, share, pause


def report(i, seen):
    middle, place, share, pause = line(i, seen)
    print(f"{len(i)} probes in {(i[-1] - i[0]) * PROBE:.0f} s, {np.sum(seen == 0)} spoilt by stock's own words, pause {pause:.0f} us")
    for a in range(0, len(middle), 1 + len(middle) // 30):
        print(f"  {middle[a]:6.1f} s: step at {place[a]:5.1f} us, {share[a]:.0%} agree")
    if len(middle) < 3:
        return None
    t0 = middle.mean()                                           # drift: the one that turns all windows the same way
    drifts = np.arange(-60., 60.01, .05)
    z = np.array([np.sum(share ** 4 * np.exp(2j * np.pi * (place - d * (middle - t0)) / STEP)) for d in drifts])
    k = np.argmax(abs(z))
    drift, at = drifts[k], np.angle(z[k]) / 2 / np.pi * STEP % STEP
    left = (place - at - drift * (middle - t0) + STEP / 2) % STEP - STEP / 2
    print(f"one line: {drift:+.2f} us a second, {at:.0f} us at {t0:.0f} s; the windows lie {np.sqrt(np.mean(left ** 2)):.0f} us around it, the farthest {np.abs(left).max():.0f} us")
    print(f"  at that pace a step is {'never' if abs(drift) < .05 else f'every {STEP / abs(drift):.0f} s'} at the same place again")
    return drift, at, left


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
