#!/usr/bin/env python3
"""Every biquad filter descriptor {coef*, gain, i16 stages} in the image's constants and initialised data, with its response.
  filters.py [FS]     FS = sample rate used for the Hz columns (default: print fractions of the sample rate)
Section form (biquad_run): w = x + c0*s0 + c1*s1; y = w + c2*s0 + c3*s1, so H = (1 + c3 z^-1 + c2 z^-2) / (1 - c1 z^-1 - c0 z^-2)."""
import os
import re
import struct
import sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lift as T  # noqa: E402
f32 = lambda v: struct.unpack('<f', struct.pack('<I', v))[0]
def coefs(p, n):
    v = [T.word(p + 4 * i) for i in range(4 * n)]
    return None if any(x is None for x in v) else np.array([f32(x) for x in v]).reshape(n, 4)
def response(c, g, f):
    z = np.exp(-2j * np.pi * f); h = g * np.ones_like(z)
    for c0, c1, c2, c3 in c: h = h * (1 + c3 * z + c2 * z * z) / (1 - c1 * z - c0 * z * z)
    return h
def find():
    """descriptor RAM address -> (coef pointer, gain, stages, coefficients); descriptors are .cinit data, their stage count can be the record's last 2 bytes"""
    seen = {}
    for dest, data, _ in T.records(T.AIS, 0x1182f2f8):
        for i in range(0, len(data) - 9, 4):
            p, g, n = struct.unpack_from('<IfH', data, i)
            if not 0x11817b20 <= p < 0x11832400 or p & 3 or not 1 <= n <= 24 or not 1e-12 < abs(g) < 1e6: continue
            c = coefs(p, n)
            if c is None or not np.all(np.isfinite(c)) or np.abs(c).max() > 4.001 or not np.any(c): continue
            if any(np.abs(np.roots([1, -x[1], -x[0]])).max() > 1.00001 for x in c): continue      # unstable: not a filter
            seen[dest + i] = (p, g, n, c)
    return seen
def users():
    """descriptor -> functions that mention it (from the lifted text, run lift.py all first)"""
    d, u = os.path.join(T.ROOT, 'scratch/dsp/lift'), {}
    for fn in sorted(os.listdir(d)):
        for x in set(re.findall(r'&g_(118[0-9a-f]{5})\b', open(os.path.join(d, fn)).read())): u.setdefault(int(x, 16), []).append(T.fname(int(fn[:8], 16)))
    return u
def describe(c, g, fs):
    f = np.linspace(0, .5, 20001); h = 20 * np.log10(np.abs(response(c, g, f)) + 1e-12); k = h.argmax(); pk = h[k]
    on = h > pk - 6; e = np.nonzero(np.diff(on.astype(int)))[0]; ed = [f[i] * fs for i in e[:4]]
    kind = 'flat' if not len(e) else 'low-pass' if on[0] and not on[-1] else 'high-pass' if on[-1] and not on[0] else 'band-pass' if not on[0] else 'notch'
    return kind, pk, f[k] * fs, ed
if __name__ == '__main__':
    fs = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0; F = find(); U = users(); np.seterr(all='ignore'); fmt = (lambda x: f'{x:.0f}') if fs > 1 else (lambda x: f'{x:.5f}')
    print(f'{len(F)} descriptors; -6 dB edges relative to the peak')
    for a, (p, g, n, c) in F.items():
        k, pk, fp, ed = describe(c, g, fs); print(f'{a:08x} coef {p:08x} {n:2d} stages {k:9s} peak {pk:+6.1f} dB at {fmt(fp)}  edges {" ".join(map(fmt, ed)):16s} {" ".join(U.get(a, ["(by table or pointer)"]))}')
