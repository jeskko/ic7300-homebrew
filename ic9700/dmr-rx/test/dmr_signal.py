#!/usr/bin/env python3
"""Make the IF of a DMR repeater with any calls on it, as the radio gives it (48 kHz, two channels, the signal in the first):

    test/dmr_signal.py OUT.wav SECONDS "SLOT FROM TO GROUP SOURCE PITCH" ...        GROUP -N = a private call to N; PITCH 0 (high) to 119 (low)

Every number is made up by the caller, and the speech is one steady vowel-like tone per call, so that a test can hear who is playing."""
import sys
import wave

import numpy as np

VOICE, DATA = 0x755FD7DF75F7, 0xDFF57D75DF5D
HANDHELD = 0x7F7D5DD57DFD                               # voice sync of a handheld
COL15 = (9, 13, 15, 14, 7, 10, 5, 11, 12, 6, 3, 8, 4, 2, 1)
COL13 = COL15[2:]
rng = np.random.default_rng(1)


def bits(v, n):
    return [v >> (n - 1 - i) & 1 for i in range(n)]


def value(b):
    return int("".join(map(str, b)), 2)


def cyclic(data, n, parity, g, even=True):
    r = data << parity
    for i in range(n + parity - 1, parity - 1, -1):
        if r >> i & 1:
            r ^= g << (i - parity)
    w = data << parity | r
    return w << 1 | (w.bit_count() & 1) if even else w


def hamming(b, col):
    """data bits -> data and 4 parity bits"""
    s = 0
    for x, c in zip(b, col):
        s ^= c * x
    return list(b) + bits(s, 4)


def gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = a << 1 ^ (0x11D if a & 0x80 else 0)
        b >>= 1
    return r


def full_lc(lc, mask):
    p = [0, 0, 0]
    for x in lc:
        k = x ^ p[2]
        p = [gmul(k, 0x40), p[0] ^ gmul(k, 0x38), p[1] ^ gmul(k, 0x0E)]
    data = [b for x in list(lc) + [p[2] ^ mask, p[1] ^ mask, p[0] ^ mask] for b in bits(x, 8)]
    rows = [hamming(([0, 0, 0] + data)[11 * r:11 * r + 11], COL15) for r in range(9)]
    cols = [hamming([row[c] for row in rows], COL13) for c in range(15)]
    m = [0] + [cols[c][r] for r in range(13) for c in range(15)]
    u = [0] * 196
    for a in range(196):
        u[a * 181 % 196] = m[a]
    return u


def embedded_lc(lc):
    """-> 4 pieces of 32 bits"""
    data, cs = [b for x in lc for b in bits(x, 8)], bits(sum(lc) % 31, 5)
    rows, at = [], 0
    for r in range(7):
        n = 11 if r < 2 else 10
        h = hamming(data[at:at + n] + ([] if r < 2 else [cs[r - 2]]), COL15)
        rows.append(h + [sum(h) & 1])
        at += n
    rows.append([sum(c) & 1 for c in zip(*rows)])
    s = [rows[i % 8][i // 8] for i in range(128)]
    return [s[32 * i:32 * i + 32] for i in range(4)]


def data_burst(cc, kind, info):
    t = bits(cyclic(cc << 4 | kind, 8, 11, 0xC75), 20)
    return info[:98] + t[:10] + bits(DATA, 48) + t[10:] + info[98:]


def voice_burst(cc, n, pieces, sound, sync=VOICE):
    """n: 0 = A to 5 = F"""
    if n == 0:
        middle = bits(sync, 48)
    else:
        e = bits(cyclic(cc << 3 | (0, 1, 3, 3, 2, 0)[n], 7, 8, 0x139), 16)
        middle = e[:8] + (pieces[n - 1] if n < 5 else [0] * 32) + e[8:]
    return sound[:108] + middle + sound[108:]


def frame(pitch, gain=20):
    """one voice frame, 72 bits: everything voiced, flat"""
    d = [0] * 49
    for at, n, at2, n2, v in ((0, 4, 37, 3, pitch), (8, 4, 36, 1, gain)):
        b = bits(v, n + n2)
        d[at:at + n], d[at2:at2 + n2] = b[:n], b[n:]
    a, b = value(d[:12]), value(d[12:24])
    p, mask = a << 4, 0
    for _ in range(23):
        p = (173 * p + 13849) & 0xFFFF
        mask = mask << 1 | p >> 15
    c = bits(cyclic(a, 12, 11, 0xC75), 24) + bits(cyclic(b, 12, 11, 0xC75, False) ^ mask, 23) + d[24:]
    return [c[i // 4 + 18 * (i % 4)] for i in range(72)]


def call(cc, group, source, pitch, bursts):
    """the bursts of one call in its slot"""
    lc = [0 if group > 0 else 3, 0, 0, *abs(group).to_bytes(3), *source.to_bytes(3)]
    pieces, sound = embedded_lc(lc), 3 * frame(pitch)
    n = (bursts - 2) // 6 * 6
    return [data_burst(cc, 1, full_lc(lc, 0x96))] + [voice_burst(cc, i % 6, pieces, sound) for i in range(n)] + [data_burst(cc, 2, full_lc(lc, 0x99))]


def repeater(seconds, calls, cc=1):
    """calls: (slot 1 or 2, from, to, group, source, pitch) -> samples, 48 kHz, 12 kHz IF"""
    n = int(seconds / 0.06)
    slots = [[data_burst(cc, 9, list(rng.integers(0, 2, 196))) for _ in range(n)] for _ in range(2)]
    for slot, start, end, group, source, pitch in calls:
        at = int(start / 0.06)
        b = call(cc, group, source, pitch, int((end - start) / 0.06))
        slots[slot - 1][at:at + len(b)] = b
    out = []
    for i in range(n):
        for s in (0, 1):
            cach = list(rng.integers(0, 2, 24))
            cach[4] = s
            out += cach + [int(x) for x in slots[s][i]]
    b = np.array(out).reshape(-1, 2)
    return modulated((1 - 2 * b[:, 0]) * (1 + 2 * b[:, 1]))


def modulated(symbols, on=1.):
    """symbol i has its middle at sample 10 i; 0 = none"""
    up = np.zeros(10 * len(symbols))
    up[::10] = symbols
    t = (np.arange(-60, 61) + 1e-7) / 10
    a = .2
    h = (np.sin(np.pi * t * (1 - a)) + 4 * a * t * np.cos(np.pi * t * (1 + a))) / (np.pi * t * (1 - (4 * a * t) ** 2))
    f = 648 * np.convolve(up, h, "same")
    return 8000 * on * np.cos(2 * np.pi * (12000 * np.arange(len(f)) + np.cumsum(f)) / 48000) + rng.normal(0, 150, len(f))


def handheld(superframes, at, group=99, source=1234567, pitch=50, cc=1):
    """Direct mode, in the middle of a call: a burst of 27.5 ms every 60 ms, a sync in each sixth. The middle of burst i is at sample
    2880 i + `at` (48 kHz; 700 to 2100). Can be played over and over"""
    lc = [0, 0, 0, *group.to_bytes(3), *source.to_bytes(3)]
    pieces, sound, s = embedded_lc(lc), 3 * frame(pitch), np.zeros(288 * 6 * superframes)
    for i in range(6 * superframes):
        b = np.array(voice_burst(cc, i % 6, pieces, sound, HANDHELD)).reshape(-1, 2)
        s[288 * i + 66:288 * i + 198] = (1 - 2 * b[:, 0]) * (1 + 2 * b[:, 1])            # symbols 65 and 66 of the burst: samples 1310 and 1320
    lit = np.repeat(s != 0, 10).astype(float)
    return np.roll(modulated(s, np.convolve(np.roll(lit, -5), np.ones(49) / 49, "same")), at - 1315)


def main():
    calls = [tuple(map(float, c.split())) for c in sys.argv[3:]]
    x = repeater(float(sys.argv[2]), [(int(s), a, b, int(g), int(q), int(p)) for s, a, b, g, q, p in calls])
    with wave.open(sys.argv[1], "wb") as w:
        w.setparams((2, 2, 48000, 0, "NONE", ""))
        w.writeframes(np.column_stack((x, 0 * x)).round().astype("<i2").tobytes())


if __name__ == "__main__":
    main()
