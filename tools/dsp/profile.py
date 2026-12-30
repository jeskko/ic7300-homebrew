#!/usr/bin/env python3
"""Which functions run in which mode, and what a 12 kHz block costs.
  profile.py run MODE     one mode -> scratch/dsp/prof_MODE.json (about 15 s)
  profile.py report       table of all the modes measured
Cycles are the simulator's: no cache or bus stalls, so real costs are higher."""
import json
import os
import sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, 'c6xsim')]
OUT = os.path.join(HERE, '../../scratch/dsp')
MODES = {  # words after the boot list, receive or transmit
    'usb': ([0x00400306], 'rx'), 'usball': ([0x00407346, 0x25020096, 0x4c000008, 0x40229955], 'rx'), 'lsb': ([0x22010100, 0x2042986c], 'rx'), 'am': ([0x220a0a00, 0x20027804], 'rx'),
    'fm': ([0x220c0c00, 0x21000027, 0x00400506], 'rx'), 'fmtsql': ([0x220c0c00, 0x21000027, 0x61000800, 0x00440106], 'rx'), 'cw': ([0x22020200, 0x21096001, 0x00600406], 'rx'),
    'rtty': ([0x22040400, 0x21088201, 0x00400d06], 'rx'), 'txusb': ([0x270000ff, 0x4a646464, 0x00800110], 'tx'), 'txcomp': ([0x270000ff, 0x4a646464, 0x40855555, 0x00800110], 'tx'),
    'txam': ([0x270000ff, 0x4a646464, 0x220a0a00, 0x00800110], 'tx'), 'txfm': ([0x270000ff, 0x4a646464, 0x220c0c00, 0x61080000, 0x00800110], 'tx'),
    'txcw': ([0x270000ff, 0x4a646464, 0x22020200, 0x00a00110], 'tx'), 'txrtty': ([0x270000ff, 0x4a646464, 0x22040400, 0x00800910], 'tx')}
def run(mode):
    import measure as Q
    np = Q.np; w, kind = MODES[mode]; d = Q.boot(w, rx=kind == 'rx'); n = 9600
    x = Q.tone(34500 if mode not in ('am', 'fm', 'fmtsql') else 36000, n, .1) + Q.rng.normal(0, .01, n); ch = {'if_l': x, 'if_r': x * .3, 'af_l': x * .1, 'af_r': x * .1}
    d.audio(**ch); d.cover[:] = 0; d.g('tot_block_cyc', Q.sys.modules['sim'].C.c_uint64).value = 0; d.g('max_block_cyc', Q.sys.modules['sim'].C.c_uint64).value = 0
    d.audio(**ch); C = Q.sys.modules['sim'].C
    cov = {int(d.pkts[i].addr): int(d.cover[i]) for i in np.nonzero(d.cover)[0]}
    r = dict(mode=mode, blocks=n // 8, avg=d.g('tot_block_cyc', C.c_uint64).value / (n // 8), max=d.g('max_block_cyc', C.c_uint64).value, cover=cov)
    json.dump(r, open(f'{OUT}/prof_{mode}.json', 'w')); print(mode, 'cycles per block: average', round(r['avg']), 'max', r['max'])
def report():
    import lift as T
    F, seeds = T.discover(); own = {}
    P = {m: json.load(open(f'{OUT}/prof_{m}.json')) for m in MODES if os.path.exists(f'{OUT}/prof_{m}.json')}
    for a in F:
        for i in T.covered(F[a]): own.setdefault(T.pkts[i].addr, a)
    # an address reached by several functions belongs to the nearest start below it
    st = sorted(F); import bisect
    for x in own: own[x] = st[bisect.bisect_right(st, x) - 1]
    print('per-block cycles: ' + ' '.join(f'{m} {p["avg"]:.0f}/{p["max"]}' for m, p in P.items()))
    print(f'{"function":38s}' + ' '.join(f'{m:>6.6s}' for m in P) + '   (execute packets per block)')
    tot = {m: {} for m in P}
    for m, p in P.items():
        for x, c in p['cover'].items():
            o = own.get(int(x)); tot[m][o] = tot[m].get(o, 0) + c / p['blocks']
    for a in st:
        row = [tot[m].get(a, 0) for m in P]
        if any(row): print(f'{a:08x} {T.fname(a):29.29s}' + ' '.join(f'{v:6.0f}' if v >= 1 else f'{v:6.2f}' if v else '     .' for v in row))
    print('never run here: ' + ' '.join(T.fname(a) for a in st if not any(tot[m].get(a) for m in P)))
if __name__ == '__main__': run(sys.argv[2]) if sys.argv[1] == 'run' else report()
