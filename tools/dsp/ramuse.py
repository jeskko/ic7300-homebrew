#!/usr/bin/env python3
"""Which L2 RAM the stock DSP Program really uses: fill the RAM outside the image with a pattern before boot, run a mode, look at what changed.
  ramuse.py MODE [MODE...]     modes as in profile.py, plus 'speech' and 'all'  (about 10 s each)
Prints the changed ranges outside the loaded sections, the deepest stack address, and any access above the image (watchpoint, reads included)."""
import sys, os
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, 'c6xsim')]
import numpy as np  # noqa: E402
import measure as Q  # noqa: E402
import sim as S  # noqa: E402
import profile as P  # noqa: E402
L2, PAT, TOP, STK = 0x11800000, 0xA5, 0x118325a0, 0x1182f2f0
loaded = np.zeros(0x40000, bool)
_init = S.Sim.__init__
def init(self, *a, **k):
    _init(self, *a, **k); w = np.zeros(0x40000, bool)
    for a_, d, _n in S.ais_parse(open(os.path.join(S.ROOT, 'scratch/unpacked/142/front_cpu.bin'), 'rb').read())[0]: w[a_ - L2:a_ - L2 + len(d)] = True
    self.L2[~w] = PAT; loaded[:] = w; self.watch((TOP, L2 + 0x40000, 3))
S.Sim.__init__ = init
P.MODES['speech'] = ([0x48000d7f | 0x100], 'rx')
def ranges(m, gap=64):
    i = np.nonzero(m)[0]; cut = np.nonzero(np.diff(i) > gap)[0]
    return [(int(a), int(b) + 1) for a, b in zip(i[np.r_[0, cut + 1]], i[np.r_[cut, len(i) - 1]])] if len(i) else []
def run(mode):
    w, kind = P.MODES[mode]; d = Q.boot(w, rx=kind == 'rx'); n = 9600
    x = Q.tone(34500 if mode not in ('am', 'fm', 'fmtsql') else 36000, n, .1) + Q.rng.normal(0, .01, n)
    for _ in range(2): d.audio(if_l=x, if_r=x * .3, af_l=x * .1, af_r=x * .1)
    ch = (d.L2 != PAT) & ~loaded; hits = [(hex(p), hex(a), k) for _, p, a, _, k in d.log()]
    s = np.nonzero(ch[0x118252f8 - L2:STK - L2])[0] + 0x118252f8
    big = [(a, b) for a, b in ranges(ch) if b + L2 > 0x118252f8]
    print(mode, 'accesses above the image:', hits[:5] or 'none', '| changed from 0x118252f8 up:', ' '.join(f'{a + L2:#x}-{b + L2:#x}' for a, b in big), flush=True)
    return ch
if __name__ == '__main__':
    ms = list(P.MODES) if sys.argv[1:] == ['all'] else sys.argv[1:]
    for m in ms: run(m)
