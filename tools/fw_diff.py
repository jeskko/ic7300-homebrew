#!/usr/bin/env python3
"""What really changed between two releases' main CPU program, with moved code factored out.

  fw_diff.py OLD/body.bin NEW/body.bin            changed places, then every word the moves don't explain
  fw_diff.py OLD/body.bin NEW/body.bin ADDR ...   where old addresses went

The programs are aligned word by word with branch targets, literal offsets and pointers masked (needs `diff`); then each
masked value is checked: does it point where the alignment says its old target went?  body.bin comes from
`python3 -m icom_fw.cli unpack` (run in tools/)."""
import os
import re
import subprocess
import sys
import tempfile
import numpy as np
B = 0x20005000
RAM = 0x20360000                                    # pointers from here up may move with the RAM layout: reported apart


def norm(w):
    n = w.copy()
    for m, keep in ((((w >> 25) & 7) == 5, 0xff000000), ((w & 0x0f7f0000) == 0x051f0000, 0xff7ff000),
                    (((w & 0x0fff0000) == 0x028f0000) | ((w & 0x0fff0000) == 0x024f0000), 0xff00f000)):
        n[m] = w[m] & keep                          # ARM branches; ldr/str rX,[pc,#]; add/sub rX,pc,#
    n[(w >= 0x20000000) & (w < 0x20c00000)] = 0x20000000
    return n


def align(a, b):
    """-> (changes [(old address, words, new address, words)], old word index -> new word index or -1)"""
    with tempfile.TemporaryDirectory() as t:
        f = [os.path.join(t, x) for x in 'ab']
        for x, p in zip((a, b), f):
            open(p, 'w').write('\n'.join(f'{v:08x}' for v in norm(x)) + '\n')
        o = subprocess.run(['diff', *f], capture_output=True, text=True).stdout
    mp, ch, ia, ib = np.full(len(a), -1, np.int64), [], 0, 0
    for g in re.findall(r'^(\d+)(?:,(\d+))?([acd])(\d+)(?:,(\d+))?$', o, re.M) + [(len(a) + 1, '', 'c', len(b) + 1, '')]:
        p, q, r, s = int(g[0]), int(g[1] or g[0]), int(g[3]), int(g[4] or g[3])
        if g[2] == 'a': p, q = p + 1, p
        if g[2] == 'd': r, s = r + 1, r
        n = p - 1 - ia; assert n == r - 1 - ib
        mp[ia:ia + n] = np.arange(ib, ib + n)
        if p <= len(a) or r <= len(b):
            ch.append((B + 4 * (p - 1), q - p + 1, B + 4 * (r - 1), s - r + 1))
            if q - p == s - r: mp[p - 1:q] = np.arange(r - 1, s)
        ia, ib = q, s
    return ch, mp


def thumb_branch(h, i, ad):
    """BL/BLX/B.W at halfword i -> (target, kind) or None"""
    x, y = int(h[i]), int(h[i + 1])
    if x >> 11 != 0x1e or y >> 14 < 2 or not y & 0x5000: return None
    s = x >> 10 & 1; i1, i2 = 1 - ((y >> 13 & 1) ^ s), 1 - ((y >> 11 & 1) ^ s)
    o = (i1 << 23 | i2 << 22 | (x & 0x3ff) << 12 | (y & 0x7ff) << 1) - (s << 24)
    return ((ad + 4 + o) if y & 0x1000 else ((ad + 4 & ~3) + o & ~3)), y & 0xd000


def moved(mp, ad):
    o = ad - B
    if not 0 <= o < 4 * len(mp): return ad
    return B + 4 * int(mp[o >> 2]) + (o & 3) if mp[o >> 2] >= 0 else None


def check(a, b, mp):
    """-> ([(old addr, new addr, old word, new word)] not explained by moves, {RAM shift: count})"""
    ha, hb, bad, ram = a.view('<u2'), b.view('<u2'), [], {}
    sg = lambda v: ((v & 0xffffff) ^ 0x800000) - 0x800000
    so = lambda v: (v & 0xfff) * (1 if v >> 23 & 1 else -1)
    for i in np.flatnonzero(mp >= 0):
        i = int(i); j = int(mp[i]); x, y = int(a[i]), int(b[j]); p, q = B + 4 * i, B + 4 * j
        if x == y and i == j: continue
        if x >> 25 & 7 == 5 and x >> 24 == y >> 24:
            hw = (x >> 24 & 1) * 2 if x >> 28 == 15 else 0
            if moved(mp, p + 8 + 4 * sg(x) + hw) == q + 8 + 4 * sg(y) + hw: continue
        lit = (x & 0x0f7f0000) == 0x051f0000
        if lit and moved(mp, p + 8 + so(x)) == q + 8 + so(y) or x == y and not lit: continue
        if 0x20000000 <= x < 0x20c00000:
            if moved(mp, x) == y: continue
            if x >= RAM and y >= RAM: ram[y - x] = ram.get(y - x, 0) + 1; continue
        for k in (-1, 0, 1):
            t, u = (thumb_branch(h, 2 * n + k, B + 4 * n + 2 * k) for h, n in ((ha, i), (hb, j)))
            if t and u and t[1] == u[1] and moved(mp, t[0]) == u[0]: break
        else: bad.append((p, q, x, y))
    return bad, ram


if __name__ == '__main__':
    a, b = (np.fromfile(f, '<u4') for f in sys.argv[1:3])
    ch, mp = align(a, b)
    if sys.argv[3:]:
        for s in sys.argv[3:]:
            n = moved(mp, int(s, 0)); print(s, '->', hex(n) if n else 'changed code')
        sys.exit()
    bad, ram = check(a, b, mp)
    real = {p for p, *_ in bad}
    print('changed places (old address, words -> new address, words):')
    for p, n, q, m in ch:
        if n != m or real & set(range(p, p + 4 * n, 4)): print(f'  {p:#x} {n} -> {q:#x} {m}')
    print(f'{len(bad)} words not explained by moved code:')
    for r in bad: print('  %08x -> %08x: %08x -> %08x' % r)
    print('RAM pointers that moved:', {hex(k): v for k, v in ram.items()} or 'none')
