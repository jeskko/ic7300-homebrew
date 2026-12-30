#!/usr/bin/env python3
"""Differential test of lift.py: run the stock firmware in the simulator, evaluate the lifted blocks on the same machine state, compare.

  lift_test.py MODE [BLOCKS]    MODE = usb am fm cw rtty tx txam txfm; BLOCKS = audio blocks to sample (default 24)
Blocks that contain a call, or start with pipeline state in flight, are not compared directly (the latter are covered when a clean
predecessor flows into them only if short); the report says how many blocks were checked.
"""
import math
import os
import struct
import sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, 'c6xsim')]
import numpy as np  # noqa: E402
import lift as T  # noqa: E402
import measure as Q  # noqa: E402
from sim import SimError  # noqa: E402
sys.setrecursionlimit(100000)
M32 = 0xffffffff
MODES = {'usb': ([0x00407306, 0x2002986c, 0x25020096, 0x4c000008], 'rx'), 'am': ([0x220a0a00, 0x20027804], 'rx'), 'fm': ([0x220c0c00, 0x21000027, 0x00400506], 'rx'),
         'cw': ([0x22020200, 0x21096001], 'rx'), 'rtty': ([0x22040400, 0x21088201, 0x00400d06], 'rx'),
         'tx': ([0x270000ff, 0x4a646464, 0x22000000, 0x40855555, 0x00800110], 'tx'), 'txam': ([0x270000ff, 0x4a646464, 0x220a0a00, 0x00800110], 'tx'),
         'txfm': ([0x270000ff, 0x4a646464, 0x220c0c00, 0x61080000, 0x00800110], 'tx')}
def f2u(x):
    try: return struct.unpack('<I', struct.pack('<f', x))[0]
    except OverflowError: return 0x7f800000 if x > 0 else 0xff800000
def u2f(v): return struct.unpack('<f', struct.pack('<I', v & M32))[0]
def d2(x): return struct.unpack('<II', struct.pack('<d', x))
def ftz(x): return math.copysign(0., x) if x == x and abs(x) < 1.17549435e-38 else x
def seed(x):
    if x == 0: return math.copysign(math.inf, x)
    m, e = math.frexp(1.0 / x); return math.ldexp(round(m * 512) / 512, e)
def sat(x): return max(-2**31, min(2**31 - 1, int(x))) & M32
s32 = T.s32
class Unk(Exception): pass

class Ev:
    def __init__(v, regs, mem): v.r = regs; v.m = mem; v.memo = {}; v.w = {}
    def ld(v, a, n):
        o = a - 0x11800000
        if not 0 <= o < 0x40000: raise Unk
        return int.from_bytes(v.m[o:o + n].tobytes(), 'little')
    def st(v, a, x, n):
        o = a - 0x11800000
        if not 0 <= o < 0x40000: raise Unk
        v.m[o:o + n] = np.frombuffer((x & ((1 << 8 * n) - 1)).to_bytes(n, 'little'), np.uint8)
    def __call__(v, e):
        k = id(e)
        if k not in v.memo: v.memo[k] = v.ev(e)
        return v.memo[k]
    def f(v, e): return ftz(u2f(v(e)))
    def d(v, e):
        x = v(e)
        return x if isinstance(x, float) else struct.unpack('<d', struct.pack('<Q', x))[0]
    def ev(v, e):
        o, a = e.op, e.a
        if o == 'c': return a[0]
        if o == 'cd': return float(a[0])
        if o == 'r':
            if a[0] not in v.r: raise Unk
            return v.r[a[0]]
        if o == '?': return v(a[1]) if v(a[0]) else v(a[2])
        if o == 'ld':
            n = {'w': 4, 'd': 8, 'uh': 2, 'h': 2, 'ub': 1, 'b': 1}[a[0]]; x = v.ld(v(a[1]), n)
            if a[0] in 'hb' and x >> (8 * n - 1): x = (x - (1 << 8 * n)) & M32
            return x
        if o in ('lo', 'hi'):
            x = v(a[0]); lo, hi = d2(x) if isinstance(x, float) else (x & M32, x >> 32); return lo if o == 'lo' else hi
        if o == 'pair': return v(a[0]) << 32 | v(a[1])
        if o == '!': return int(not v(a[0]))
        if o in ('bits', 'sbits'):
            x = v(a[0]) >> a[2] & ((1 << a[1] - a[2] + 1) - 1)
            return (x - (1 << a[1] - a[2] + 1)) & M32 if o == 'sbits' and x >> (a[1] - a[2]) else x
        if o in ('+f', '-f', '*f'):
            x, y = v.f(a[0]), v.f(a[1]); r = x + y if o[0] == '+' else x - y if o[0] == '-' else x * y; return f2u(ftz(r))
        if o in ('>f', '<f', '==f', '!=f'): x, y = v.f(a[0]), v.f(a[1]); return int({'>f': x > y, '<f': x < y, '==f': x == y, '!=f': x != y}[o])
        if o in ('+d', '-d', '*d'): x, y = v.d(a[0]), v.d(a[1]); return x + y if o[0] == '+' else x - y if o[0] == '-' else x * y
        if o in ('>d', '<d'): x, y = v.d(a[0]), v.d(a[1]); return int(x > y if o[0] == '>' else x < y)
        if o == '(double)f': return float(v.f(a[0]))
        if o == '(double)': return float(s32(v(a[0])))
        if o == '(float)d': return f2u(ftz(v.d(a[0])))
        if o == '(int)d': return sat(v.d(a[0]))
        if o == 'fabsd': return abs(v.d(a[0]))
        if o == 'rcpd~': return seed(v.d(a[0]))
        if o == '(float)': return f2u(float(np.float32(s32(v(a[0])))))
        if o == '(float)u': return f2u(float(np.float32(v(a[0]))))
        if o == '(int)': return sat(v.f(a[0]))
        if o == 'rint': return sat(round(v.f(a[0])))
        if o == 'fabs': return v(a[0]) & 0x7fffffff
        if o == 'rcp~': return f2u(seed(v.f(a[0])))
        if o == 'rsqrt~': return f2u(seed(math.sqrt(v.f(a[0]))))
        x = v(a[0]); y = v(a[1]) if len(a) > 1 and isinstance(a[1], T.E) else None; sx = s32(x) if isinstance(x, int) and x <= M32 else 0; sy = s32(y) if isinstance(y, int) and y <= M32 else 0
        h = lambda z: (z & 0xffff) - (0x10000 if z & 0x8000 else 0)
        n = y & 63 if isinstance(y, int) else 0
        R = {'+': lambda: x + y, '-': lambda: x - y, '&': lambda: x & y, '|': lambda: x | y, '^': lambda: x ^ y, '&~': lambda: x & ~y, '~': lambda: ~x, 'neg': lambda: -x,
             '<<': lambda: x << n if n < 32 else 0, '>>': lambda: sx >> min(n, 31), '>>u': lambda: x >> n, 'rotl': lambda: x << (y & 31) | x >> (32 - (y & 31)),
             '==': lambda: x == y, '!=': lambda: x != y, '<': lambda: sx < sy, '>': lambda: sx > sy, '<=': lambda: sx <= sy, '>=': lambda: sx >= sy,
             '<u': lambda: x < y, '>u': lambda: x > y, '<=u': lambda: x <= y, '>=u': lambda: x >= y, 'mvkh': lambda: x | y & 0xffff,
             '*h': lambda: h(x) * h(y), '*hsu': lambda: h(x) * (y & 0xffff), '*hus': lambda: (x & 0xffff) * h(y), '*': lambda: x * y, '*li': lambda: h(x) * sy & (1 << 64) - 1,
             'pack2': lambda: x << 16 | y & 0xffff, 'packhl2': lambda: x & 0xffff0000 | y & 0xffff, 'abs': lambda: min(abs(sx), 0x7fffffff), 'subc': lambda: ((x - y) << 1) + 1 if x >= y else x << 1,
             'packl4': lambda: (x >> 16 & 255) << 24 | (x & 255) << 16 | (y >> 16 & 255) << 8 | y & 255, '+40': lambda: x + (y & (1 << 40) - 1), '>>40': lambda: (x & (1 << 40) - 1) >> n,
             'lmbd': lambda: next((i for i in range(32) if (y >> 31 - i & 1) == (x & 1)), 32), 'norm': lambda: 31 - max(1, (x if sx >= 0 else ~x & M32).bit_length()) if (x if sx >= 0 else ~x & M32) else 31}
        if o not in R: raise Unk
        r = int(R[o]()); return r if o in ('*li', '+40', '>>40') else r & M32

def order(sts, roots):
    seen, out = set(), []
    def go(e):
        if id(e) in seen: return
        seen.add(id(e)); [go(x) for x in e.a if isinstance(x, T.E)]; out.append(e)
    for mk, s in sts: [go(e) for e in T.stmt_exprs(s)]
    for e in roots: go(e)
    return sorted([(e.seq, 0, e) for e in out if e.op == 'ld'] + [(mk.seq, 1, s) for mk, s in sts], key=lambda z: z[:2])

def play(sts, env, regs, mem, extra=()):
    """execute one lifted block in place; returns (new register file, extra values)"""
    v = Ev(regs, mem)
    for _, k, x in order(sts, list(env.values()) + list(extra)):
        if k == 0:
            try: v(x)
            except Unk: pass                                    # a speculative load from outside RAM
        elif x[0] == 'st':
            if x[4] is None or v(x[4]): v.st(v(x[2]), (struct.unpack('<Q', struct.pack('<d', v.d(x[3])))[0] if x[1] == 'd' else v(x[3])), {'w': 4, 'd': 8, 'uh': 2, 'ub': 1}[x[1]])
        elif x[0] in ('call', 'ctl'): raise Unk
    out = dict(regs)
    for r, e in env.items():
        try: out[T.RN[r]] = v(e)
        except Unk: out.pop(T.RN[r], None)
    ex = []
    for e in extra: ex.append(v(e))
    return out, ex

def runnode(F, f, n, regs, mem):
    """run node n (and a loop or in-flight node right behind it) on the state; returns (pc, regs, pending regs)"""
    regs = dict(regs); hops = 0
    while True:
        hops += 1
        if n.loop:
            spl, ii, TT, pre = n.loop
            regs, _ = play(n.pre, pre, regs, mem)
            cnt = regs.get('ILC')
            if spl.mode == 2:
                hist = []
                raise Unk
            if cnt is None: raise Unk
            N = cnt + (-(-4 // ii) if spl.mode == 1 else 0)
            if N > 600: raise Unk
            for _ in range(N): regs, _ = play(n.st, n.env, regs, mem)
            regs.pop('ILC', None); k2 = n.succ[0][0]
        else:
            cond = n.term[1:] if n.term[0] == 'if' else ()
            px = list(n.pendx.items()); sp = regs['B15']; regs['SP'] = sp - (n.consts.get(T.SP, ('sp', 0))[1] if isinstance(n.consts.get(T.SP), tuple) else 0)
            regs2, ex = play(n.st, n.env, regs, mem, list(cond) + [e for _, e in px])
            for (nm, _), val in zip(px, ex[len(cond):]): regs2[nm] = val
            regs = regs2
            if n.term[0] == 'goto': k2 = n.succ[0][0]
            elif n.term[0] == 'if': k2 = n.succ[0 if ex[0] else 1][0]
            else: raise Unk
        if isinstance(k2[0], int) and not k2[1] and not k2[2] and not k2[3] and not n.loop: return k2[0], regs, hops
        if hops > 12: raise Unk
        n = f.nodes[k2]

def main(mode, nb=24):
    F, _ = T.discover(); clean = {}
    for a, f in F.items():
        for k, n in f.nodes.items():
            if isinstance(k[0], int) and k[1:] == ((), (), 0) and not any(s[0] in ('call', 'ctl') for _, s in n.st): clean.setdefault(k[0], (f, n))
    words, kind = MODES[mode]; d = Q.boot(words, rx=kind == 'rx'); n = 8 * nb
    x = Q.rng.normal(0, .02, 9600 + n) + Q.tone(34500 if mode not in ('am', 'fm') else 36000, 9600 + n, .1)
    ch = lambda p: {'if_l': x[p], 'if_r': x[p] * .3, 'af_r': x[p] * .1}
    d.audio(**ch(slice(0, 9600)))
    left = {a: 4 for a in clean}                                # samples per block
    d.brk(*clean); ok, bad, skip, seen = 0, {}, {}, set()
    rx = np.zeros((nb, 2, 8, 3), np.int32)
    for i, s in enumerate((('if_l', 0, 0), ('if_r', 1, 0), ('af_r', 1, 1))):
        rx[:, s[1], :, s[2]] = (np.clip(np.rint(ch(slice(9600, 9600 + n))[s[0]] * 8388607), -8388608, 8388607).astype(np.int64) << 8).astype(np.int32).reshape(nb, 8)
    pp = d.g('pp').value if hasattr(d.lib, 'pp') else (9600 // 8 + 80 // 8 * (len(Q.BOOT) + len(words) + (2 if kind == 'rx' else 0))) & 1
    names = T.RN[:65]; idx = {a: i for i, a in enumerate(names)}
    for b in range(nb):
        d.write(0x1181e550 + pp * 0xc0, rx[b].transpose(0, 1, 2).tobytes()); d.g('ext_ipr').value = 2 << pp; pp ^= 1
        idle = 0; steps = 0
        while idle < 4 and steps < 200000:
            steps += 1
            r = d.run(400000)
            if r != 1: raise SimError(f'stopped {r}')
            pc = d.pc
            if pc == 0x11812680: idle += 1
            else: idle = 0 if pc in range(0x118104c0, 0x11811a00) else idle
            if pc not in clean or d.lib.inflight(): continue
            f, nd = clean[pc]
            if left[pc] <= 0: d.brk(pc, on=0) if pc != 0x11812680 else None; continue
            left[pc] -= 1
            regs = {nm: int(d.R[i]) for i, nm in enumerate(names)}; mem = d.L2.copy(); saved = mem.copy()
            try: to, out, hops = runnode(F, f, nd, regs, mem)
            except Unk: skip[pc] = skip.get(pc, 0) + 1; continue
            # let the simulator reach the same place
            off = [a for a in clean if d.bp[(a - 0x11800000) >> 1]]; d.brk(*off, on=0); d.brk(to); r = d.run(400000); d.brk(to, on=0); d.brk(*off)
            if r == 1 and d.pc == to and d.lib.inflight(): skip[pc] = skip.get(pc, 0) + 1; continue
            if r != 1 or d.pc != to: bad.setdefault(pc, []).append(f'did not reach {to:x}'); continue
            live = nd.liveout if hops == 1 else next((m.livein for k, m in f.nodes.items() if k == (to, (), (), 0)), set())
            diffs = [f'{r_}: lift {out[r_]:x} sim {int(d.R[idx[r_]]):x}' for r_ in sorted(live) if r_ in out and r_ in idx and isinstance(out[r_], int) and out[r_] != int(d.R[idx[r_]])]
            md = np.nonzero(mem != d.L2)[0]
            sp = int(d.R[47]) - 0x11800000
            md = [m for m in md if not sp - 0x40 <= m <= sp]
            if len(md): w0 = int(md[0]) & ~3; diffs.append(f'mem {0x11800000 + w0:x} ({len(md)} bytes) lift {mem[w0:w0 + 4].tobytes().hex()} sim {d.L2[w0:w0 + 4].tobytes().hex()} before {saved[w0:w0 + 4].tobytes().hex()}')
            if diffs: bad.setdefault(pc, []).append('; '.join(diffs[:4]))
            else: ok += 1; seen.add(pc)
            if d.pc == 0x11812680: idle += 1
    hit = {a for a in clean if left[a] < 4}
    print(f'{mode}: {ok} runs of {len(seen)} blocks agree, {len(bad)} blocks differ, {len(set(skip) - seen)} not evaluated, {len(clean)} clean blocks in total')
    for a, w in sorted(bad.items()): print(f'  {a:x} ({len(w)}x): {w[0]}')
if __name__ == '__main__': main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 24)
