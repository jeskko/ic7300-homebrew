#!/usr/bin/env python3
"""Measurements on the stock DSP firmware running in the simulator.  Each run is one case (3-10 s); start several in parallel.

  measure.py rx   WORDS usb|lsb|am|fm [STEP]   pass-band of the speaker / fixed-level / DX_REC / DX_FMT outputs (comb input)
  measure.py img  WORDS IFHZ[,IFHZ...]         single IF tones: level field and what comes out
  measure.py lvl  WORDS DBFS[,DBFS...]         C1/C4 level field, AGC word and speaker level against input level (34.5 kHz IF)
  measure.py agc  WORDS                        speaker level every 10 ms after a -40 dB step
  measure.py notch|nr|an|nb WORDS              manual notch, noise reduction, auto notch, noise blanker
  measure.py tx   WORDS AFHZ AMPL              mic tone in, all outputs

WORDS = comma-separated hex command words sent after the boot list (USB, 14.1 MHz), or - for none.
Receive cases also open the gate (01000088) and set the calibration gain (2700ff00); the radio's own value is per unit.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sim import Dsp, np  # noqa: E402

# what body.bin v1.42 sends at boot, from the emulator's log
BOOT = [int(w, 16) for w in """100000d7 1080b2c0 00000106 01000000 2002986c 22000003 2300ff08 24000000 25000000 27008080 40005555 41000000
42000000 43000000 44000000 49ff0600 4a000000 4b000000 4c000000 4d000000 4e000000 4f000000 61000000 62000000 e0000000 e0000001 e0000004
e0000005 e0000002 e0000003 01000001 01000081 00400306 2082986c 22000013 2300ef07 24078080 27000000 41083c08 42656580 43640000 44808000
492b2b00 4a006400 01000089 43000000 00400506""".split()]
FS, M = 96000, 9600
COL = ['DET', 'AGC', 'TXIF', 'SPK', 'REC', 'MIC', 'FMT', 'FMTR']    # AXR0 L,R  AXR2 L,R  AXR4 L,R  AXR6 L,R
rng = np.random.default_rng(1)


def boot(words, rx=True):
    d = Dsp()
    for w in BOOT + ([0x01000088, 0x2700ff00] if rx else []) + words: d.cmd(w); d.audio(n=80)
    return d
def tone(f, n, a, ph=0., t0=0): return a * np.cos(2 * np.pi * f * (np.arange(n) + t0) / FS + ph)
def amp(x, f): return 2 * abs(np.dot(x, np.exp(-2j * np.pi * abs(f) * np.arange(len(x)) / FS))) / len(x)
def comb(fs, n, a, sense): return sum(tone(36000 + sense * f, n, a, rng.uniform(0, 6.28)) for f in fs)
def peaks(x, k=3):
    w = np.hanning(len(x)); X = np.abs(np.fft.rfft(x * w)) * 2 / w.sum(); out = []
    for _ in range(k):
        i = int(X.argmax()); out.append(f'{i * FS / len(x):.0f}Hz:{X[i]:.3g}'); X[max(0, i - 8):i + 9] = 0
    return ' '.join(out)
def field(d, k): return (d.r32(0x11817ba8 + 8 * k) >> 16) & 0x3ff


def rx(d, kind, step=100):
    # the unwanted side sits at 100k+30 Hz, so folded tones can't land on the wanted ones (needs a step of 20, 50 or 100)
    n = 3 * M; t = np.arange(n) / FS; pos = list(range(step, 7001, step)); neg = []
    if kind in ('usb', 'lsb'): neg = [-(100 * k + 30) for k in range(20)] if step in (50, 100) else []; x = comb(pos + neg, n, 5e-4, -1 if kind == 'usb' else 1)
    elif kind == 'am': x = .01 * (1 + sum(.01 * np.cos(2 * np.pi * f * t + rng.uniform(0, 6.28)) for f in pos)) * np.cos(2 * np.pi * 36000 * t)
    else: x = .01 * np.cos(2 * np.pi * 36000 * t + sum(60 / f * np.cos(2 * np.pi * f * t + rng.uniform(0, 6.28)) for f in pos))
    y = d.audio(if_l=x)[-M:]
    for c in (3, 0, 4, 6):
        P = {f: amp(y[:, c], f) for f in neg[::-1] + pos}; m = max(P.values())
        if m < 1e-6: print(f'  {COL[c]}: silent'); continue
        g = lambda lim: [f for f in P if P[f] > m * 10 ** (lim / 20)]
        print(f'  {COL[c]}: peak {m:.2g} ' + ' '.join(f'{lim}dB {min(g(lim))}..{max(g(lim))}' for lim in (-3, -6, -60)))
def img(d, fs):
    t = 0
    for f in map(float, fs.split(',')):
        y = d.audio(if_l=tone(f, M, .003, t0=t))[-M // 2:]; t += M
        print(f'  IF {f:.0f}: level {field(d, 1)} REC rms {y[:, 4].std():.3g} {peaks(y[:, 4], 2)}')
def lvl(d, dbs):
    t = 0
    for db in map(int, dbs.split(',')):
        y = d.audio(if_l=tone(34500, 14400, 10 ** (db / 20), t0=t)); t += 14400
        print(f'  {db} dBFS: C1 {field(d, 1)} C4 {field(d, 4)} AGC {y[-1, 1]:.3f} SPK rms {y[-4800:, 3].std():.3g}')
def agc(d):
    y = d.audio(if_l=np.concatenate([tone(34500, M, .1), tone(34500, 28800, .001, t0=M)]))[M - 960:, 3]
    print('  SPK rms per 10 ms:', ' '.join(f'{y[i:i + 960].std():.3g}' for i in range(0, len(y), 960)))
def notch(d):
    fs = list(range(310, 2901, 10)); y = d.audio(if_l=comb(fs, 3 * M, 3e-4, -1))[-M:]
    for c in (3, 4):
        L = np.array([20 * np.log10(amp(y[:, c], f) + 1e-12) for f in fs]); L -= np.median(L); q = [f for f, v in zip(fs, L) if v < -6]
        print(f'  {COL[c]}: deepest {fs[L.argmin()]} Hz {L.min():.0f} dB, below -6 dB {min(q, default=None)}..{max(q, default=None)}')
def snr(d, kind):
    n = M * (5 if kind == 'nb' else 10)
    if kind == 'nb': x = tone(34500, n, .002); x[::1920] += .5; x[1::1920] -= .5
    else: x = rng.normal(0, .003, n) + tone(34500, n, .0015 if kind == 'nr' else .01)
    y = d.audio(if_l=x)[-2 * M:]
    for c in (3, 4):
        X = np.abs(np.fft.rfft(y[:, c])) ** 2 / M ** 2; f = np.arange(len(X)) * 5; s = abs(f - 1500) <= 10
        print(f'  {COL[c]}: tone {10 * np.log10(X[s].sum() + 1e-15):.1f} dB, rest {10 * np.log10(X[~s].sum() + 1e-15):.1f} dB')
def tx(d, f, a):
    y = d.audio(if_r=tone(float(f), 38400, float(a)))[28800:]
    for c in (2, 3, 4, 5): print(f'  {COL[c]}: ' + (f'rms {y[:, c].std():.3g} {peaks(y[:, c])}' if y[:, c].std() > 1e-6 else 'silent'))
    print('  C0..C4', [hex(d.r32(0x11817ba8 + 8 * k)) for k in range(5)])


if __name__ == '__main__':
    if len(sys.argv) < 3: sys.exit(__doc__)
    what, ws, *a = sys.argv[1:]
    d = boot([] if ws == '-' else [int(w, 16) for w in ws.split(',')], rx=what != 'tx'); print(what, ws, *a, flush=True)
    if what == 'rx': rx(d, a[0], *map(int, a[1:]))
    elif what in ('nr', 'an', 'nb'): snr(d, what)
    else: dict(img=img, lvl=lvl, agc=agc, notch=notch, tx=tx)[what](d, *a)
