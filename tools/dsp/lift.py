#!/usr/bin/env python3
"""Lift the C674x DSP Program to C-like text: delay slots, predication and SPLOOP software pipelines resolved.

  lift.py funcs                 function table (addr, size, callers, callees)
  lift.py f ADDR|NAME [...]     lifted text of the given functions
  lift.py all [DIR]             every function, one file per function in DIR (default scratch/dsp/lift)
  lift.py check                 consistency report (unresolved branches, pipeline hazards)

Reading the output
  *w(a) *f(a) *h *uh *b *ub *d   memory access (word, float, half, unsigned half, byte, ...)
  x ? y : z                      a predicated instruction; `if (c) *w(a) = v` is a predicated store
  loop N {...}                   SPLOOP; the body is ONE iteration in program order, registers carry values between iterations
  A4.. B14                       registers at the start of the block; vN are temporaries; s_NN = stack slot SP0-NN
Names come from tools/dsp/symbols.tsv (addr <tab> name <tab> comment).
"""
import os
import re
import struct
import sys
from collections import defaultdict
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '../..'))
sys.path[:0] = [HERE, os.path.join(HERE, 'c6xsim')]
from ais2elf import parse as ais_parse  # noqa: E402
import sim as S  # noqa: E402
from cinit import records  # noqa: E402

AIS = os.environ.get('DSP_AIS', os.path.join(ROOT, 'scratch/unpacked/142/front_cpu.bin'))
DIS = os.environ.get('DSP_DIS', os.path.join(ROOT, 'scratch/dsp/dspprog.dis'))
OPN = S.OPS
DP = 0x11831b18
ENTRY = 0x118177a0
RN = ['A%d' % i for i in range(32)] + ['B%d' % i for i in range(32)] + ['ILC', 'RILC', 'CSR', 'ISTP', 'IRP', 'IER', 'IFR', 'FADCR', 'FMCR', 'ICR'] + ['x%d' % i for i in range(6)]
A, B = (lambda n: n), (lambda n: 32 + n)
B3, A3, SP, B14 = B(3), A(3), B(15), B(14)
SAVED = {A(i) for i in range(10, 16)} | {B(i) for i in range(10, 16)}
ARGR = [A(4), A(5), B(4), B(5), A(6), A(7), B(6), B(7), A(8), A(9), B(8), B(9), A(10), B(10), A(12), B(12)]

ops, pkts = S.decode(DIS)
IDX = {p.addr: i for i, p in enumerate(pkts)}
MEMIMG = {a: d for a, d, _ in ais_parse(open(AIS, 'rb').read())[0]}


def image(a, n):
    for b, d in MEMIMG.items():
        if b <= a and a + n <= b + len(d): return d[a - b:a - b + n]
    return None
INIT = {}                                                      # word-wise view of .cinit-initialised RAM
for dest, data, _ in records(AIS, 0x1182f2f8):
    for i in range(0, len(data) - 3, 4): INIT[dest + i] = struct.unpack_from('<I', data, i)[0]
def word(a):
    d = image(a, 4)
    return struct.unpack('<I', d)[0] if d else INIT.get(a)
def is_code(v): return v is not None and v in IDX and v < 0x11817b20

SYM, CMT = {}, {}
_sf = os.path.join(HERE, 'symbols.tsv')
if os.path.exists(_sf):
    for ln in open(_sf):
        if ln.strip() and ln[0] != '#':
            p = ln.rstrip('\n').split('\t'); SYM[int(p[0], 16)] = p[1]; CMT[int(p[0], 16)] = p[2] if len(p) > 2 else ''
NAME2 = {v: k for k, v in SYM.items()}
SYMK = sorted(a for a in SYM if a >= 0x11817b20)


# ---- expressions: nodes with identity, so shared values become temporaries ------------------------------------
class E:
    __slots__ = ('op', 'a', 'seq', 'uses', 'name', 'src')
    n = 0
    def __init__(s, op, *a): s.op = op; s.a = a; E.n += 1; s.seq = E.n; s.uses = 0; s.name = None; s.src = 0
def C(v): return E('c', v & 0xffffffff)
def L(n): return E('r', n)
def cv(e): return e.a[0] if e.op == 'c' else None
def same(x, y): return x is y or (x.op == y.op and x.op in 'cr' and x.a == y.a)
def s32(v): return v - (1 << 32) if v >> 31 else v

FOLD = {'+': lambda x, y: x + y, '-': lambda x, y: x - y, '&': lambda x, y: x & y, '|': lambda x, y: x | y, '^': lambda x, y: x ^ y,
        '<<': lambda x, y: x << (y & 63), '>>u': lambda x, y: x >> (y & 63)}
def bop(op, x, y):
    a, b = cv(x), cv(y)
    if a is not None and b is not None and op in FOLD: return C(FOLD[op](a, b))
    if op == '+':
        if a is not None: x, y, a, b = y, x, b, a
        if b == 0: return x
        if b is not None and x.op == '+' and cv(x.a[1]) is not None: return bop('+', x.a[0], C(cv(x.a[1]) + b))
    if op == '-' and b is not None: return bop('+', x, C(-b))
    if op in ('<<', '>>', '>>u', '|', '^') and b == 0: return x
    if op in ('+f', '-f') and b == 0: return x
    return E(op, x, y)
NEGC = {'==': '!=', '!=': '==', '<': '>=', '>': '<=', '<u': '>=u', '>u': '<=u', '>=': '<', '<=': '>', '>=u': '<u', '<=u': '>u', '==f': '!=f', '!=f': '==f'}
BOOL = set(NEGC) | {'<f', '>f', '<d', '>d', '!'}
def lnot(e):
    if e.op in NEGC: return E(NEGC[e.op], *e.a)
    if e.op == '!': return e.a[0]
    v = cv(e)
    if v is not None: return C(v == 0)
    return E('!', e)
def truth(e, neg):
    if e.op == '^' and cv(e.a[1]) == 1 and e.a[0].op in BOOL: return truth(e.a[0], not neg)
    if e.op == '==' and cv(e.a[1]) == 0 and e.a[0].op in BOOL: return truth(e.a[0], not neg)
    return lnot(e) if neg else e
def eqx(x, y, d=0):
    if same(x, y): return True
    return d < 6 and x.op == y.op and x.op != 'ld' and len(x.a) == len(y.a) and all(eqx(p, q, d + 1) if isinstance(p, E) and isinstance(q, E) else p == q for p, q in zip(x.a, y.a))
def isneg(c, d):
    if c.op == '!' and eqx(c.a[0], d) or d.op == '!' and eqx(d.a[0], c): return True
    return NEGC.get(c.op) == d.op and all(eqx(p, q) for p, q in zip(c.a, d.a))
def sel(c, x, y):
    if c is None: return x
    v = cv(c)
    if v is not None: return x if v else y
    if same(x, y): return x
    if y.op == '?':
        if isneg(y.a[0], c): return E('?', c, x, y.a[1])
        if eqx(y.a[0], c): return E('?', c, x, y.a[2])
    return E('?', c, x, y)

TY = {4: 'w', 8: 'd', 2: 'uh', 1: 'ub', 2 | 16: 'h', 1 | 16: 'b', 8 | 32: 'd', 4 | 32: 'w'}
SPF = {'ADDSP': '+f', 'SUBSP': '-f', 'MPYSP': '*f'}
DPF = {'ADDDP': '+d', 'SUBDP': '-d', 'MPYDP': '*d'}
CMP = {'CMPEQ': '==', 'CMPGT': '>', 'CMPLT': '<', 'CMPGTU': '>u', 'CMPLTU': '<u', 'CMPEQSP': '==f', 'CMPGTSP': '>f', 'CMPLTSP': '<f'}
INT2 = {'ADD': '+', 'SUB': '-', 'AND': '&', 'OR': '|', 'XOR': '^', 'SHL': '<<', 'SHR': '>>', 'SHRU': '>>u', 'ROTL': 'rotl', 'PACK2': 'pack2',
        'PACKHL2': 'packhl2', 'PACKL4': 'packl4', 'SUBC': 'subc', 'LMBD': 'lmbd', 'MPY': '*h', 'MPYSU': '*hsu', 'MPYUS': '*hus', 'MPY32': '*'}
UN = {'NOT': '~', 'NEG': 'neg', 'ABS': 'abs', 'ABSSP': 'fabs', 'RCPSP': 'rcp~', 'RSQRSP': 'rsqrt~', 'INTSP': '(float)', 'INTSPU': '(float)u', 'SPTRUNC': '(int)', 'SPINT': 'rint', 'NORM': 'norm'}
LAT = {'ADDSP': 3, 'SUBSP': 3, 'MPYSP': 3, 'INTSP': 3, 'INTSPU': 3, 'SPTRUNC': 3, 'SPINT': 3, 'MPY32': 3, 'MPY': 1, 'MPYSU': 1, 'MPYUS': 1, 'ROTL': 1, 'MVD': 3}


class M:
    """symbolic pipeline: env maps register -> expression visible now"""
    def __init__(m, consts, pend=(), nop=0):
        m.env = {}; m.t = 0; m.w = defaultdict(list); m.dr = defaultdict(list); m.st = []; m.nop = nop
        m.entry = dict(consts); m.reads = []; m.lands = defaultdict(list)
        for rel, r, v, c in pend: m.w[rel].append((r, C(v) if isinstance(v, int) else L(v), None if c is None else L(c), 0))
    def get(m, r):
        m.reads.append((m.t, r))
        if r not in m.env:
            k = m.entry.get(r)
            m.env[r] = C(k) if isinstance(k, int) else L('TBL_%x_%s' % (k[1], RN[r])) if isinstance(k, tuple) and k[0] == 'tbl' else bop('+', L('SP'), C(k[1])) if isinstance(k, tuple) else L(RN[r])
        return m.env[r]
    def put(m, r, v, d, c, src=0): m.w[m.t + d + 1].append((r, v, c, src))
    def pair(m, r, hi_now=True):
        lo, hi = m.get(r), m.get(r + 1)
        return m.mk(lo, hi)
    @staticmethod
    def mk(lo, hi):
        if lo.op == 'lo' and hi.op == 'hi' and lo.a[0] is hi.a[0]: return lo.a[0]
        if cv(lo) is not None and cv(hi) is not None: return E('cd', struct.unpack('<d', struct.pack('<II', cv(lo), cv(hi)))[0])
        if lo.op == '?' and hi.op == '?' and eqx(lo.a[0], hi.a[0]): return E('?', lo.a[0], M.mk(lo.a[1], hi.a[1]), M.mk(lo.a[2], hi.a[2]))
        return E('pair', hi, lo)
    def putd(m, r, v, dl, dh, c, src=0): m.put(r, E('lo', v), dl, c, src); m.put(r + 1, E('hi', v), dh, c, src)
    def tick(m):
        """advance one cycle: everything visible from the next cycle lands"""
        m.t += 1
        for r, v, c, src in m.w.pop(m.t, ()):
            m.env[r] = sel(c, v, m.get(r)) if c is not None else v
            m.lands[r].append(m.t)
        for f in m.dr.pop(m.t, ()): f()
    def emit(m, *s): m.st.append((E('mark'), s))
    def ex(m, o):
        """one instruction except control flow"""
        n = OPN[o.code]; c = None
        if o.pred >= 0:
            c = truth(m.get(o.pred), bool(o.predz))
            if cv(c) == 0: return
            if cv(c) is not None: c = None
        ad = o.addr; put = lambda r, v, d=0: m.put(r, v, d, c, ad)
        s1 = lambda: m.get(o.a) if o.a >= 0 else C(o.imm)
        s2 = lambda: m.get(o.b) if o.b >= 0 else C(o.imm)
        k = o.c
        if n in ('NOP', 'SPMASK', 'SPMASKR', 'SPKERNEL', 'SPLOOP'): return
        if n in INT2: put(k, bop(INT2[n], s1(), s2()), LAT.get(n, 0))
        elif n in SPF: put(k, bop(SPF[n], s1(), s2()), 3)
        elif n in CMP:
            x, y, op = s1(), s2(), CMP[n]
            if cv(x) is not None and cv(y) is None: x, y = y, x; op = {'>': '<', '<': '>', '>u': '<u', '<u': '>u', '>f': '<f', '<f': '>f'}.get(op, op)
            put(k, E(op, x, y))
        elif n in UN: put(k, C(-cv(s1())) if n == 'NEG' and cv(s1()) is not None else E(UN[n], s1()), LAT.get(n, 0))
        elif n == 'ADDK': put(k, bop('+', m.get(k), C(o.imm)))
        elif n in ('ADDSC', 'SUBSC'): put(k, bop('+' if n[0] == 'A' else '-', s1(), bop('<<', s2(), C(o.sh))))
        elif n == 'ANDN': put(k, E('&~', s1(), s2()))
        elif n in ('MV', 'MVD'): put(k, s1(), LAT.get(n, 0))
        elif n == 'MVK': put(k, C(o.imm))
        elif n == 'MVKH':
            x = m.get(k); v = cv(x)
            # a predicated MVKL/MVKH pair folds to one predicated constant
            if v is None and x.op == '?' and c is not None and cv(x.a[1]) is not None and eqx(x.a[0], c): m.put(k, C((o.imm & 0xffff0000) | (cv(x.a[1]) & 0xffff)), 0, c, ad)
            else:
                h = o.imm & 0xffff0000
                f = lambda x: C(h | (cv(x) & 0xffff)) if cv(x) is not None else E('?', x.a[0], f(x.a[1]), f(x.a[2])) if x.op == '?' else E('mvkh', C(h), x)
                put(k, f(x))
        elif n == 'ZERO': put(k, C(0))
        elif n == 'ZEROP': put(k, C(0)); put(k + 1, C(0))
        elif n in ('EXT', 'EXTU'):
            x = m.get(o.a); sh, sr = o.imm, o.imm2
            if sr >= sh: put(k, E('bits' if n == 'EXTU' else 'sbits', x, 31 - sh, sr - sh))
            else: put(k, bop('>>u' if n == 'EXTU' else '>>', bop('<<', x, C(sh)), C(sr)))
        elif n in ('SET', 'CLR'):
            mask = 0 if o.imm2 < o.imm else (0xffffffff << o.imm) & (0xffffffff >> (31 - o.imm2)); x = m.get(o.a)
            put(k, bop('|', x, C(mask)) if n == 'SET' else bop('&', x, C(~mask)))
        elif n == 'MPYLI': m.putd(k, E('*li', s1(), s2()), 3, 3, c, ad)
        elif n in ('SHRUP', 'ADDURR', 'ADDURP'):
            x = m.pair(o.a) if n == 'SHRUP' else s1(); y = m.pair(o.b) if n == 'ADDURP' else s2(); m.putd(k, E('>>40' if n == 'SHRUP' else '+40', x, y), 0, 0, c, ad)
        elif n == 'CMPLTUP': put(k, E('<u', s1(), m.pair(o.b)))
        elif n == 'INTDP': m.putd(k, E('(double)', s1()), 3, 4, c, ad)
        elif n == 'SPDP': m.putd(k, E('(double)f', s1()), 0, 1, c, ad)
        elif n == 'DPSP': put(k, E('(float)d', m.pair(o.a)), 3)
        elif n == 'DPTRUNC': put(k, E('(int)d', m.pair(o.a)), 3)
        elif n == 'ABSDP': m.putd(k, E('fabsd', m.pair(o.a)), 0, 1, c, ad)
        elif n == 'RCPDP': m.putd(k, E('rcpd~', m.pair(o.a)), 0, 1, c, ad)
        elif n in ('ADDDP', 'SUBDP', 'MPYDP', 'MPYSPDP', 'CMPGTDP', 'CMPLTDP'):
            l1, l2 = s1(), m.get(o.b); t0 = m.t
            res = E('late')
            def fin(l1=l1, l2=l2):
                y = m.mk(l2, m.get(o.b + 1)); x = E('(double)f', l1) if n == 'MPYSPDP' else m.mk(l1, m.get(o.a + 1))
                res.op = {'CMPGTDP': '>d', 'CMPLTDP': '<d', 'MPYSPDP': '*d'}.get(n) or DPF[n]; res.a = (x, y)
            m.dr[m.t + 1].append(fin)
            if n[0] == 'C': m.w[m.t + 2].append((k, res, c, ad))
            else: dl, dh = (8, 9) if n == 'MPYDP' else (5, 6); m.putd(k, res, dl, dh, c, ad)
        elif n in ('LD', 'ST'):
            sz = o.imm2 & 15; b = m.get(o.b)
            off = bop('<<', m.get(o.c), C(o.sh)) if o.c >= 0 else C(o.imm)
            a = {0: lambda: bop('+', b, off), 1: lambda: bop('-', b, off), 2: lambda: bop('+', b, off), 3: lambda: bop('-', b, off)}.get(o.mode, lambda: b)()
            if o.mode in (2, 3): put(o.b, a)
            elif o.mode == 4: put(o.b, bop('+', b, off))
            elif o.mode == 5: put(o.b, bop('-', b, off))
            if n == 'ST':
                v = m.get(o.a) if sz != 8 else m.pair(o.a); m.latest.append(('st', TY[sz], a, v, c, ad))
            else:
                e = E('ld', TY[o.imm2], a); e.src = ad
                if sz == 8: m.putd(o.a, e, 4, 4, c, ad)
                else: put(o.a, e, 4)
        elif n == 'ADDKPC': put(k, C(o.imm))
        elif n == 'MVCW': put(k, s1(), 3 if k in (64, 65) else 0); (k > 65) and m.emit('ctl', RN[k], s1(), c, ad)
        elif n in ('DINT', 'RINT'): m.emit('txt', n.lower() + '()', c, ad)
        else: raise ValueError((hex(ad), n))
    latest = None
    def packet(m, plist, skip=()):
        m.latest = []
        for o in plist:
            if OPN[o.code] not in skip: m.ex(o)
        for s in m.latest: m.st.append((E('mark'), s))


def pops(i): p = pkts[i]; return [ops[j] for j in range(p.first, p.first + p.n)]
CALLEE_USES = {}                                               # function -> tuple of argument registers it reads
NORET = set()


JT_FIX = {0x11805138: 0x11832170, 0x11805278: 0x11832198, 0x11805520: 0x118321c0, 0x11807cc8: 0x118322b4}   # merges the analysis can't see through
TBASES = set()                                                 # jump tables live in .switch (0x11832158, 0x1a0 bytes)
def tblbase(e, d=0):
    if e.op == 'r': return int(e.a[0].split('_')[1], 16) if e.a[0].startswith('TBL_') else None
    if e.op == 'c': return e.a[0] if d and e.a[0] in TBASES else None
    if e.op == 'ld' and d and tblbase(e.a[1], 1) is None: return None
    if e.op not in ('ld', '?', '+', '-', '<<') or d > 12: return None
    if e.op != 'ld' and d == 0 and e.op != '?': return None
    for x in e.a:
        if isinstance(x, E):
            b = tblbase(x, d + 1)
            if b: return b
    return None


class Node:
    __slots__ = ('key', 'st', 'env', 'succ', 'cond', 'term', 'loop', 'pre', 'consts', 'livein', 'liveout', 'label', 'end', 'notes', 'pendx', 'lastpc')


class Func:
    def __init__(f, start, known=()):
        f.start = start; f.known = known; f.nodes = {}; f.calls = set(); f.notes = []; f.warn = []; f.icalls = []; f.jt = []
        ent = {B14: DP, SP: ('sp', 0)}
        work = [((start, (), (), 0), ent)]; seen = {}
        f.entry = work[0][0]; guard = 0
        while work:
            key, cs = work.pop(); guard += 1
            if guard > 20000: f.warn.append('explosion'); break
            if key in seen:
                old = seen[key]; new = {r: v for r, v in old.items() if cs.get(r) == v}
                for d in (old, cs):                             # a jump-table target survives a merge
                    for r, v in d.items():
                        if isinstance(v, tuple) and v[0] == 'tbl': new[r] = v
                if new == old: continue
                seen[key] = new
            else: seen[key] = dict(cs)
            nd = f.sim(key, seen[key]); f.nodes[key] = nd
            for k2, c2 in nd.succ: work.append((k2, c2))
        reach, st = {f.entry}, [f.entry]
        while st:
            for k2, _ in f.nodes[st.pop()].succ:
                if k2 not in reach: reach.add(k2); st.append(k2)
        f.nodes = {k: v for k, v in f.nodes.items() if k in reach}
        f.order = f.layout()
        f.warn += sorted({t for n in f.nodes.values() for t in n.notes if t.startswith('UNRES')})

    def layout(f):
        out, seen, st = [], set(), [f.entry]
        while st:
            k = st.pop()
            if k in seen: continue
            seen.add(k); out.append(k)
            for k2, _ in f.nodes[k].succ:                       # last pushed (fall-through) is laid out next
                if k2 not in seen: st.append(k2)
        return out

    def exitconsts(f, m):
        o = dict(m.entry)
        for r, e in m.env.items():
            v = cv(e); o.pop(r, None)
            if v is not None: o[r] = v
            elif tblbase(e): o[r] = ('tbl', tblbase(e))
            elif e.op == '?' and any(cv(x) in TBASES for x in e.a[1:]): o[r] = next(cv(x) for x in e.a[1:] if cv(x) in TBASES)
            elif e.op == 'r' and e.a[0] == 'SP': o[r] = ('sp', 0)
            elif e.op == '+' and e.a[0].op == 'r' and e.a[0].a[0] == 'SP' and cv(e.a[1]) is not None: o[r] = ('sp', cv(e.a[1]))
        return o

    def leave(f, m, nd, pc, br, nop=0):
        """describe the pipeline state carried into the next node; crossing values get names"""
        pend = []
        for t in sorted(m.w):
            for r, v, c, src in m.w[t]:
                if cv(v) is not None: vv = cv(v)
                else:
                    vv = 'x_%x' % (src & 0xfffff) + ('h' if v.op == 'hi' else '')
                    tb = tblbase(v)
                    if tb: vv = 'TBL_%x_%x' % (tb, src & 0xfffff)
                    if r == B3 and f.isretaddr(v): vv = 'RETADDR'
                    if not (v.op == 'r' and v.a[0] == vv): nd.pendx[vv] = v
                cc = None
                if c is not None:
                    cc = 'c_%x' % (src & 0xfffff)
                    if not (c.op == 'r' and c.a[0] == cc): nd.pendx[cc] = c
                pend.append((t - m.t, r, vv, cc))
        for t in list(m.dr):
            nd.notes.append('DP operand read crosses a block boundary')
            for g in m.dr[t]: g()
        b2 = []
        for at, tgt, c, src in br:
            cc = None
            if c is not None:
                cc = 'c_%x' % (src & 0xfffff)
                if not (c.op == 'r' and c.a[0] == cc): nd.pendx[cc] = c
            if not isinstance(tgt, int):
                if cv(tgt) is not None: tgt = cv(tgt)
                elif f.isretaddr(tgt): tgt = 'RETADDR'
                elif tblbase(tgt): tgt = 'TBL_%x_%x' % (tblbase(tgt), src & 0xfffff)
                else:
                    nm = 'b_%x' % (src & 0xfffff)
                    if not (tgt.op == 'r' and tgt.a[0] == nm): nd.pendx[nm] = tgt
                    tgt = nm
            b2.append((at - m.t, tgt, cc, src))
        return (pc, tuple(b2), tuple(sorted(pend, key=str)), nop)

    def sim(f, key, consts):
        pc, br0, pend, nop = key
        nd = Node(); nd.key = key; nd.consts = consts; nd.succ = []; nd.cond = None; nd.term = None; nd.loop = None; nd.pre = []; nd.notes = []; nd.pendx = {}
        if isinstance(pc, tuple): return f.simloop(nd, pc[1], consts, pend)
        m = M(consts, pend, nop); br = [(rel, t if isinstance(t, int) else L(t), L(c) if c else None, s) for rel, t, c, s in br0]
        nd.st = m.st; nd.env = m.env; first = True
        while True:
            # a branch lands
            if br and br[0][0] == m.t:
                _, tgt, c, src = br.pop(0)
                v = cv(tgt) if isinstance(tgt, E) else tgt
                b3, a3 = m.get(B3), m.get(A3)
                def isret(e): return cv(e) == pc or (e.op == '?' and cv(e.a[1]) == pc)
                nxt = lambda p, k: (f.leave(m, nd, p, br, k), f.exitconsts(m))
                if v is not None and v < 0x1000: nd.term = ('unreachable', C(v)); break
                if isret(b3) or (isret(a3) and v is not None and v != pc and not (v in IDX and f.start <= v and v < f.start + 64)):
                    if v is not None:                          # direct call
                        f.calls.add(v); f.docall(m, v, c, src)
                    else: f.icalls.append((src, tgt)); f.docall(m, tgt, c, src)
                    if m.w: nd.notes.append('register writes in flight across a call')
                    if isinstance(v, int) and v in NORET: nd.term = ('noret',); break
                    if pc in f.leaders(): nd.succ.append(nxt(pc, 0)); nd.term = ('goto',); break
                    continue
                if v is not None and v in f.known and v != f.start:
                    f.calls.add(v); f.docall(m, v, c, src, tail=True)
                    if c is None: nd.term = ('ret',); break
                    nd.term = ('iftail', c); nd.succ.append(nxt(pc, m.nop)); break
                if v is not None and v not in IDX and v < 0x1000: nd.term = ('unreachable', tgt); break
                if v is not None:
                    a = nxt(v, 0)
                    if c is None: nd.succ = [a]; nd.term = ('goto',)
                    else: nd.succ = [a, nxt(pc, m.nop)]; nd.term = ('if', c)
                    break
                tb = f.table(tgt)
                if f.isretaddr(tgt) and not tb:
                    if c is None: nd.term = ('ret',); break
                    nd.term = ('ifret', c); nd.succ.append(nxt(pc, m.nop)); break
                if not tb and src in JT_FIX: a = JT_FIX[src]; tb = f.table(E('+', C(a), L('x')))
                if tb: nd.term = ('switch', tgt, tb); nd.succ = [nxt(x, 0) for x in dict.fromkeys(tb)]; f.jt.append((src, len(tb)))
                else: nd.term = ('ret?', tgt); nd.notes.append(f'UNRESOLVED branch at {src:x}')
                break
            if m.nop: m.nop -= 1; m.tick(); first = False; continue
            if not first and pc in f.leaders() or not first and m.t > 400:
                nd.succ = [(f.leave(m, nd, pc, br, 0), f.exitconsts(m))]; nd.term = ('goto',); break
            first = False
            i = IDX.get(pc)
            if i is None: nd.term = ('bad', pc); f.warn.append(f'runs off code at {pc:x}'); break
            pl = pops(i); nx = pkts[i].next; spl = None
            m.latest = []
            for o in pl:
                n = OPN[o.code]
                if n in ('B', 'BR', 'CALLP', 'BDEC', 'BIRP'):
                    c = truth(m.get(o.pred), bool(o.predz)) if o.pred >= 0 else None
                    if c is not None and cv(c) is not None:
                        if not cv(c): continue
                        c = None
                    if n == 'BDEC': r = m.get(o.c); c = E('>=', r, C(0)) if c is None else E('>', r, C(0)) if o.pred == o.c and not o.predz else E('&', c, E('>=', r, C(0))); m.put(o.c, sel(c, bop('-', r, C(1)), r), 0, None, o.addr)
                    if n == 'CALLP': m.put(o.c, C(o.imm2), 0, c, o.addr)
                    br.append((m.t + 6, (L('RETADDR') if o.a == B3 and cv(m.get(B3)) is None else m.get(o.a)) if n == 'BR' else L('IRP') if n == 'BIRP' else o.imm & 0xffffffff, c, o.addr))
                    m.nop = max(m.nop, o.sh)
                elif n == 'SPLOOP': spl = o
                elif n == 'NOP': m.nop = max(m.nop, o.imm - 1)
                else:
                    if n == 'ADDKPC': m.nop = max(m.nop, o.sh)
                    m.ex(o)
                m.nop = max(m.nop, o.delay)
            for s in m.latest: m.st.append((E('mark'), s))
            m.tick(); pc = nx
            if spl is not None:
                nd.succ = [(f.leave(m, nd, ('loop', i), br, 0), f.exitconsts(m))]; nd.term = ('goto',); break
        nd.lastpc = pc
        return nd

    def leaders(f):
        """packets that must start a node: every branch target inside this function seen so far"""
        return LEAD

    def simloop(f, nd, i, consts, pend):
        spl = next(o for o in pops(i) if OPN[o.code] == 'SPLOOP'); ii = spl.imm; j = i + 1
        body, once, t, spk = [], [], 0, None
        while spk is None:
            pl = pops(j); reg, ms, nop = [], [], 0
            for o in pl:
                n = OPN[o.code]
                if n == 'SPKERNEL': spk = o
                elif n == 'NOP': nop = max(nop, o.imm - 1)
                elif n == 'B' or o.masked: ms.append(o)
                elif n == 'SPMASKR': nd.notes.append('SPMASKR: outer loop reload')
                elif n != 'SPMASK': reg.append(o)
                nop = max(nop, o.delay)
            body.append((t, reg)); once.append((t, ms)); t += 1 + nop; j += 1
        # masked instructions run once, while the first iteration loads: shown before the loop
        pm = M(consts, pend)
        for (tt, ms) in once:
            while pm.t < tt: pm.tick()
            pm.packet([o for o in ms if OPN[o.code] not in ('B', 'BR')])
            for o in ms:
                if OPN[o.code] in ('B', 'BR'): nd.notes.append(f'branch {o.imm & 0xffffffff:x} issued while the loop loads')
        for _ in range(12): pm.tick()
        nd.pre = pm.st; preenv = pm.env
        c2 = f.exitconsts(pm)
        # the loop's own writes make registers non-constant: iterate to a fixed point
        while True:
            m = M(c2); m.env = {}
            for (tt, reg) in body:
                while m.t < tt: m.tick()
                m.packet(reg)
            T = t
            while m.w or m.dr: m.tick()
            ex = f.exitconsts(m); new = {r: v for r, v in c2.items() if ex.get(r) == v}
            if new == c2: break
            c2 = new
        bad = set()                                            # does overlapping the iterations change what any read sees?
        for tr, r in m.reads:
            ws = m.lands.get(r)
            if not ws or tr >= T + 4: continue
            pend_ = [w for w in ws if w <= tr]; want = max(pend_) if pend_ else max(ws) - ii * -(-(max(ws) - tr) // ii)
            k0 = 0 if pend_ else -1
            got = max((w + k * ii, -k, w) for w in ws for k in range(-40, 41) if w + k * ii <= tr)
            exp = (max(pend_), 0) if pend_ else (max(ws), 1)
            if (got[2], got[1]) != exp: bad.add(f'{RN[r]} read at cycle {tr} sees the write landing at {got[2]} of iteration {-got[1]:+d} (shown: {exp[0]}, {-exp[1]:+d})')
        nd.notes += sorted(bad)
        nd.st = m.st; nd.env = m.env; nd.loop = (spl, ii, T, preenv); cnt = E('r', 'ILC')
        ilc = preenv.get(64)
        nd.cond = ilc if ilc is not None else (C(consts[64]) if isinstance(consts.get(64), int) else cnt)
        nd.term = ('goto',); ex.pop(64, None)
        nd.succ = [((pkts[j - 1].next, (), (), 0), ex)]; nd.lastpc = pkts[j - 1].next
        return nd

    @staticmethod
    def isretaddr(e):
        if e.op == 'r': return e.a[0] in ('B3', 'RETADDR', 'IRP')
        if e.op == 'ld': return spslot(e.a[1]) is not None
        return False

    @staticmethod
    def table(e):
        b = tblbase(e)
        if not b: return None
        out = []; a = b
        while is_code(word(a)) and (a == b or a not in TBASES): out.append(word(a)); a += 4
        return out

    def docall(f, m, v, c, src, tail=False):
        if isinstance(v, int) and v in (PUSH, POP): return
        uses = CALLEE_USES.get(v, (A(4), B(4), A(6)) if not isinstance(v, int) else ())
        m.emit('call', v, [(r, m.get(r)) for r in uses], c, src, tail)
        call = m.st[-1][0]
        for r in range(64):
            if r in SAVED: continue
            if v in SMALLCLOB and r not in SMALLCLOB[v]: continue
            new = E('ret', call, r) if r in (A(4), A(5)) else E('clob', call, r)
            m.env[r] = sel(c, new, m.get(r)) if c is not None else new
        cl = SMALLCLOB.get(v)
        if cl is None or 64 in cl: m.env[64] = E('clob', call, 64)
        for r in list(m.entry):
            if r not in SAVED and (cl is None or r in cl): m.entry.pop(r)
PUSH = POP = -1; SMALLCLOB = {}
LEAD = set(); SKIPPED = set()


def find_leaders():
    lo = {}
    for o in ops:                                               # constants pointing into .switch
        n = OPN[o.code]
        if n == 'MVK': lo[o.c] = o.imm & 0xffff
        elif n == 'MVKH' and (o.imm & 0xffff0000) == 0x11830000 and 0x2158 <= lo.get(o.c, 0) < 0x22f8: TBASES.add(0x11830000 | lo[o.c])
    for o in ops:
        if OPN[o.code] in ('B', 'BDEC'): LEAD.add(o.imm & 0xffffffff)
    for p in pkts:                                              # code after a loop
        for j in range(p.first, p.first + p.n):
            if OPN[ops[j].code] == 'SPKERNEL': LEAD.add(p.next)


# ---- liveness and printing ---------------------------------------------------------------------------------------
def leaves(e, acc, seen):
    if id(e) in seen: return
    seen.add(id(e))
    if e.op == 'r': acc.add(e.a[0].split('_')[2] if e.a[0].startswith('TBL_') and e.a[0].split('_')[2] in RN else e.a[0])
    for x in e.a:
        if isinstance(x, E): leaves(x, acc, seen)
def stmt_exprs(s):
    k = s[0]
    if k == 'st': return [x for x in (s[2], s[3], s[4]) if x is not None]
    if k == 'call': return ([s[1]] if isinstance(s[1], E) else []) + [e for _, e in s[2]] + ([s[3]] if s[3] is not None else [])
    if k == 'ctl': return [x for x in (s[2], s[3]) if x is not None]
    if k == 'txt': return [s[2]] if s[2] is not None else []
    return []
def spslot(e):
    if e.op == 'r' and e.a[0] == 'SP': return 0
    if e.op == '+' and e.a[0].op == 'r' and e.a[0].a[0] == 'SP' and cv(e.a[1]) is not None: return cv(e.a[1])
    return None
def is_save(s):
    if s[0] != 'st' or spslot(s[2]) is None: return False
    names = {RN[r] for r in SAVED} | {'B3'}
    v = s[3]; vs = v.a if v.op == 'pair' else (v,)
    return all(x.op == 'r' and x.a[0] in names for x in vs) or (v.op == 'c' and False)

def liveness(f, retlive=('A4',)):
    N = f.nodes; f.saves = set()
    for k in N: N[k].livein = set(); N[k].liveout = set()
    ch = True
    while ch:
        ch = False
        for k in reversed(f.order):
            n = N[k]; lo = set()
            for k2, _ in n.succ: lo |= N[k2].livein
            if n.term[0] in ('ret', 'ifret', 'ret?', 'iftail'): lo |= set(retlive)
            acc, seen = set(), set()
            for mk, s in n.st:
                if not is_save(s):
                    for e in stmt_exprs(s): leaves(e, acc, seen)
            for x in n.term[1:]:
                if isinstance(x, E): leaves(x, acc, seen)
            for nm, e in n.pendx.items(): leaves(e, acc, seen)
            body_out = set(lo)
            if n.loop: body_out |= n.livein                     # carried registers
            for r in body_out:
                e = n.env.get(RN.index(r)) if r in RN else None
                if e is None: acc.add(r)
                else: leaves(e, acc, seen)
            if n.loop:
                if n.loop[0].pred >= 0: acc.add(RN[n.loop[0].pred])
                pre, a2, s2 = n.loop[3], set(), set()
                for r in acc:
                    e = pre.get(RN.index(r)) if r in RN else None
                    if e is None: a2.add(r)
                    else: leaves(e, a2, s2)
                for mk, s in n.pre:
                    for e in stmt_exprs(s): leaves(e, a2, s2)
                if n.cond is not None: leaves(n.cond, a2, s2)
                acc = a2
            acc.discard('SP')
            if not acc <= n.livein: ch = True
            n.livein |= acc; n.liveout = lo
    return f

def data_name(v):
    if v in SYM: return SYM[v]
    import bisect
    i = bisect.bisect_right(SYMK, v) - 1
    if i >= 0 and v - SYMK[i] < 0x400 and SYM[SYMK[i]].endswith('[]'): return f'{SYM[SYMK[i]][:-2]}+{v - SYMK[i]:#x}'
    return None
def flt(v):
    x = struct.unpack('<f', struct.pack('<I', v))[0]
    r = f'{x:.7g}'
    return r + ('' if '.' in r or 'e' in r or 'n' in r else '.0') + 'f'
def looks_float(v):
    ex = (v >> 23) & 255
    return 80 <= ex <= 165 and v & 0x7fffff == v & 0x7fffff and not (0x11800000 <= v < 0x11840000) and (v & 0xffff == 0 and v >> 28 in (3, 4, 0xb, 0xc) or v >> 24 in range(0x34, 0x4c) or v >> 24 in range(0xb4, 0xcc)) and v < 0xff000000
def cst(v, want=None):
    if want == 'f': return flt(v)
    if 0x11800000 <= v < 0x11840000:
        n = data_name(v)
        return '&' + n if n else ('&f_' if is_code(v) else '&g_') + '%x' % v
    if looks_float(v): return flt(v)
    s = s32(v)
    return str(s) if -1000 < s < 1000 else hex(v)

OPS_F = {'+f': '+', '-f': '-', '*f': '*', '>f': '>', '<f': '<', '==f': '==', '!=f': '!='}
OPS_D = {'+d': '+', '-d': '-', '*d': '*', '>d': '>', '<d': '<'}
class P:
    def __init__(p, f): p.f = f; p.tn = 0
    def x(p, e, want=None, top=False):
        if e.name and not (e.op in 'cr'): return e.name
        o, a = e.op, e.a
        if o == 'c': return cst(a[0], want)
        if o == 'cd': return f'{a[0]:.12g}'
        if o == 'r': return a[0].split('_')[2] if a[0].startswith('TBL_') and a[0].split('_')[2] in RN else a[0]
        q = lambda s: s if top else '(' + s + ')'
        if o in OPS_F: return q(f'{p.x(a[0], "f")} {OPS_F[o]} {p.x(a[1], "f")}')
        if o in OPS_D: return q(f'{p.x(a[0], "d")} {OPS_D[o]} {p.x(a[1], "d")}')
        if o == '?': return q(f'{p.x(a[0])} ? {p.x(a[1], want)} : {p.x(a[2], want)}')
        if o == 'ld': return p.mem(a[0], a[1], want)
        if o in ('lo', 'hi'): return f'{o}({p.x(a[0], "d", True)})'
        if o == 'pair': return f'({p.x(a[0])}:{p.x(a[1])})'
        if o in ('bits', 'sbits'): return f'{p.x(a[0])}{"." if o == "bits" else ".s"}[{a[1]}:{a[2]}]' if a[1] != a[2] else f'{p.x(a[0])}.[{a[1]}]'
        if o == 'ret': return 'ret_%s' % (RN[a[1]] if a[1] != A(4) else '') if False else (f'r{a[0].seq_id}' + ('' if a[1] == A(4) else 'h'))
        if o == 'clob': return f'{RN[a[1]]}?clobbered'
        if o == '!': return '!' + p.x(a[0])
        if len(a) == 1: return f'{o}({p.x(a[0], "f" if o in ("fabs", "rcp~", "rsqrt~", "(int)", "rint", "(double)f") else None, True)})'
        if o == '+' and cv(a[1]) is not None and s32(cv(a[1])) < 0 and not 0x80000000 <= cv(a[1]) < 0xffff0000: return q(f'{p.x(a[0])} - {-s32(cv(a[1])):#x}' if s32(cv(a[1])) < -9 else f'{p.x(a[0])} - {-s32(cv(a[1]))}')
        if o in ('&', '|', '^') and cv(a[1]) is not None: return q(f'{p.x(a[0])} {o} {cv(a[1]):#x}')
        if o == 'late': return 'late?'
        return q(f'{p.x(a[0])} {o} {p.x(a[1])}') if not o[0].isalpha() else f'{o}({", ".join(p.x(z) for z in a if isinstance(z, E))})'
    def mem(p, ty, a, want=None):
        if ty == 'w' and want == 'f': ty = 'f'
        v = cv(a); s = spslot(a)
        if v is not None:
            n = data_name(v)
            n = n or 'g_%x' % v
            return n + ('' if ty == 'w' else '.' + ty)
        if s is not None: return f's_{-s32(s) & 0xffff:x}' + ('' if ty == 'w' else '.' + ty)
        return f'*{ty}({p.x(a, None, True)})'

def isf(e):
    return e.op in ('+f', '-f', '*f', 'fabs', 'rcp~', 'rsqrt~', '(float)', '(float)u', '(float)d') or (e.op == '?' and (isf(e.a[1]) or isf(e.a[2])))

def render(f, out, callnames):
    N = f.nodes; order = f.order; lab = {}
    for i, k in enumerate(order):
        a = k[0] if isinstance(k[0], int) else pkts[k[0][1]].addr
        b = f'L_{a & 0xfffff:x}' + ('_loop' if not isinstance(k[0], int) else ''); n = b; j = 1
        while n in lab.values(): j += 1; n = f'{b}.{j}'
        lab[k] = n
    preds = defaultdict(int)
    for i, k in enumerate(order):
        for j, (k2, _) in enumerate(N[k].succ):
            if not (i + 1 < len(order) and order[i + 1] == k2): preds[k2] += 1
    p = P(f); cid = [0]
    def number(sts):
        for mk, s in sts:
            if s[0] == 'call' and not hasattr(mk, 'seq_id'): cid[0] += 1; IDS[mk] = cid[0]
    def emit_block(sts, exports, tail, ind):
        """sts: [(marker, stmt)]; exports: [(name, expr)]; tail: exprs evaluated at the end"""
        lines = []; roots = []
        items = [(mk.seq, 's', s) for mk, s in sts if not is_save(s)]
        endseq = E.n + 1
        # count uses
        uses = defaultdict(int); lastuse = {}; nodes = {}
        def cnt(e, at):
            uses[id(e)] += 1; lastuse[id(e)] = max(lastuse.get(id(e), 0), at); nodes[id(e)] = e
            if uses[id(e)] == 1:
                for x in e.a:
                    if isinstance(x, E): cnt(x, at)
        for q, _, s in items:
            for e in stmt_exprs(s): cnt(e, q)
        for _, e in exports: cnt(e, endseq)
        for e in tail: cnt(e, endseq + 1)
        barrier = [q for q, _, s in items if s[0] in ('st', 'call')]
        regs_out = {n for n, _ in exports}
        # pass the latest use down: an inlined load is evaluated where its consumer is printed
        for e in sorted(nodes.values(), key=lambda e: -e.seq):
            if uses[id(e)] > 1: continue
            for x in e.a:
                if isinstance(x, E): lastuse[id(x)] = max(lastuse[id(x)], lastuse[id(e)])
        defs = []
        for e in nodes.values():
            e.name = None
            if e.op in ('c', 'r', 'cd', 'mark', 'ret', 'clob', 'lo', 'hi', 'late'): continue
            simple = e.op in ('bits',) and e.a[0].op == 'r'
            need = uses[id(e)] > 1 and not simple
            if e.op == 'ld' and any(e.seq < b < lastuse[id(e)] or (b == lastuse[id(e)] and False) for b in barrier): need = True
            if not need and lastuse[id(e)] > endseq and regs_out:     # tail condition computed before exports overwrite registers
                acc = set(); leaves(e, acc, set()); need = bool(acc & regs_out)
            if need: defs.append(e)
        for e in defs: items.append((e.seq, 'd', e))
        # exports that would clobber a register another export still needs
        ex = [(n, e) for n, e in exports if not (e.op == 'r' and e.a[0] == n)]
        done = []
        while ex:
            for i, (n, e) in enumerate(ex):
                need = set()
                for n2, e2 in ex[:i] + ex[i + 1:]:
                    acc = set(); lv(e2, acc); need |= acc
                if n not in need: break
            else:
                n, e = ex[0]; i = 0; t = E('r', n + "'"); done.append((n + "'", E('r', n)))
                for n2, e2 in ex: subst(e2, n, t)
            done.append(ex.pop(i))
        items.sort(key=lambda z: z[0])
        for q, k, s in items:
            if k == 'd':
                p.tn += 1; nm = f'v{p.tn}'; txt = p.x(s, 'f' if False else None, True); s.name = nm; lines.append(f'{nm} = {txt};')
            elif s[0] == 'st':
                c = f'if ({p.x(s[4], None, True)}) ' if s[4] is not None else ''
                lines.append(f'{c}{p.mem(s[1], s[2], "f" if isf(s[3]) else None)} = {p.x(s[3], None, True)};')
            elif s[0] == 'call':
                c = f'if ({p.x(s[3], None, True)}) ' if s[3] is not None else ''
                tg = callnames(s[1]) if isinstance(s[1], int) else f'(*{p.x(s[1])})'
                lines.append(f'{c}{"return " if s[5] else ""}r{IDS[MK[id(s)]]} = {tg}({", ".join(RN[r] + "=" + p.x(e, None, True) for r, e in s[2] if not (e.op == "clob" or e.op == "r" and e.a[0] == RN[r]))});')
            elif s[0] == 'ctl':
                lines.append((f'if ({p.x(s[3], None, True)}) ' if s[3] is not None else '') + f'{s[1]} = {p.x(s[2], None, True)};')
            elif s[0] == 'txt': lines.append((f'if ({p.x(s[2], None, True)}) ' if s[2] is not None else '') + s[1] + ';')
        for n, e in done: lines.append(f'{n} = {p.x(e, None, True)};')
        for ln in lines: out.append(ind + ln)
    IDS, MK = {}, {}
    class _E: pass
    def lv(e, acc):
        if e.name: return
        if e.op == 'r': acc.add(e.a[0])
        for x in e.a:
            if isinstance(x, E): lv(x, acc)
    def subst(e, n, t):
        if e.name: return
        e.a = tuple(t if isinstance(x, E) and x.op == 'r' and x.a[0] == n and not x.name else x for x in e.a)
        for x in e.a:
            if isinstance(x, E) and x is not t: subst(x, n, t)
    for k in order:
        for mk, s in N[k].st + N[k].pre:
            MK[id(s)] = mk
            if s[0] == 'call': cid[0] += 1; IDS[mk] = cid[0]
    # give ret nodes their call number
    def fixret(e, seen):
        if id(e) in seen: return
        seen.add(id(e))
        if e.op == 'ret': e.a[0].src = IDS.get(e.a[0], 0)
        for x in e.a:
            if isinstance(x, E): fixret(x, seen)
    for i, k in enumerate(order):
        n = N[k]; seen = set()
        for mk, s in n.st + n.pre:
            for e in stmt_exprs(s): fixret(e, seen)
        for e in list(n.env.values()) + list(n.pendx.values()) + [x for x in n.term[1:] if isinstance(x, E)]: fixret(e, seen)
        if preds[k] or i == 0: out.append(f'{lab[k]}:' if i else '')
        for t in n.notes: out.append(f'    // NOTE {t}')
        if n.loop:
            spl, ii, T, pre = n.loop
            need = set(n.livein) | set()
            body_need = set()
            for mk, s in n.st:
                for e in stmt_exprs(s): leaves(e, body_need, set())
            for r in n.liveout | n.livein:
                e = n.env.get(RN.index(r)) if r in RN else None
                if e is not None: leaves(e, body_need, set())
            if spl.pred >= 0: body_need.add(RN[spl.pred])
            exports = [(RN[r], e) for r, e in pre.items() if r != 64 and r != SP and r < 64 and (RN[r] in body_need or RN[r] in n.liveout)]
            cnte = n.cond if n.cond is not None else L('ILC')
            emit_block(n.pre, exports, [cnte], '    ')
            k_ = -(-4 // ii)
            tot = {0: p.x(cnte, None, True), 1: p.x(bop('+', cnte, C(k_)), None, True), 2: f'while {"!" if spl.predz else ""}{RN[spl.pred] if spl.pred >= 0 else ""} (tested per iteration)'}[spl.mode]
            out.append(f'    loop {tot} {{        // ii={ii} len={T}')
            live = n.liveout | n.livein | body_need
            exports = [(RN[r], e) for r, e in n.env.items() if r < 64 and r != SP and RN[r] in live]
            emit_block(n.st, exports, [], '        ')
            out.append('    }')
        else:
            exports = list(n.pendx.items()) + [(RN[r], e) for r, e in n.env.items() if r != SP and RN[r] in n.liveout and not (n.term[0] == 'ret' and RN[r] == 'A4')]
            tail = [x for x in n.term[1:] if isinstance(x, E)]
            rv = n.env.get(A(4)) if n.term[0] == 'ret' else None
            if rv is not None and (rv.op in ('clob',) or rv.op == 'r' and rv.a[0] == 'A4'): rv = None
            if rv is not None: tail.append(rv)
            emit_block(n.st, exports, tail, '    ')
        nxt = order[i + 1] if i + 1 < len(order) else None
        t = n.term[0]; go = lambda j: lab[n.succ[j][0]]
        if t == 'goto':
            if n.succ[0][0] != nxt: out.append(f'    goto {go(0)};')
        elif t == 'if':
            c = p.x(n.term[1], None, True)
            if n.succ[0][0] == nxt: out.append(f'    if (!({c})) goto {go(1)};')
            else:
                out.append(f'    if ({c}) goto {go(0)};')
                if n.succ[1][0] != nxt: out.append(f'    goto {go(1)};')
        elif t == 'ret':
            tail_call = n.st and n.st[-1][1][0] == 'call' and n.st[-1][1][5]
            if not tail_call: out.append('    return' + (f' {p.x(rv, None, True)}' if rv is not None else '') + ';')
        elif t == 'ifret':
            out.append(f'    if ({p.x(n.term[1], None, True)}) return;')
            if n.succ[0][0] != nxt: out.append(f'    goto {go(0)};')
        elif t == 'iftail':
            if n.succ[0][0] != nxt: out.append(f'    goto {go(0)};')
        elif t == 'switch':
            by = defaultdict(list)
            for j, a in enumerate(n.term[2]): by[a].append(j)
            keys = list(dict.fromkeys(n.term[2]))
            out.append(f'    switch ({p.x(n.term[1], None, True)}) {{ ' + ' '.join(f'case {",".join(map(str, by[a]))}: goto {lab[n.succ[j][0]]};' for j, a in enumerate(keys)) + ' }')
        elif t == 'noret': out.append('    // does not return')
        else: out.append(f'    // {t} {p.x(n.term[1]) if isinstance(n.term[1], E) else n.term[1]}')
    return out
E.seq_id = property(lambda s: s.src)


def fname(a): return SYM.get(a) or 'f_%x' % a

def written(o):
    """registers an instruction writes"""
    n = OPN[o.code]; out = set()
    if n in ('LD', 'ST') and o.mode >= 2: out.add(o.b)
    if n == 'LD': out |= {o.a, o.a + 1} if o.imm2 & 15 == 8 else {o.a}
    elif n not in ('ST', 'B', 'BR', 'BIRP', 'NOP', 'SPLOOP', 'SPKERNEL', 'SPMASK', 'SPMASKR', 'DINT', 'RINT') and o.c >= 0:
        out.add(o.c)
        if n in ('ZEROP', 'MPYLI', 'SHRUP', 'ADDURR', 'ADDURP', 'INTDP', 'SPDP', 'ABSDP', 'RCPDP', 'ADDDP', 'SUBDP', 'MPYDP', 'MPYSPDP'): out.add(o.c + 1)
    return out

def clobbers(F):
    """what each function really changes, callees included (the image was built with whole-program register allocation)"""
    W = {a: set().union(*(written(o) for i in covered(f) for o in pops(i))) for a, f in F.items()}
    everything = set(range(65)) - SAVED
    for a, f in F.items():
        if f.icalls: W[a] |= everything
    ch = True
    while ch:
        ch = False
        for a, f in F.items():
            for c in f.calls:
                add = W.get(c, everything) - W[a]
                if add: W[a] |= add; ch = True
    return {a: w - {SP} for a, w in W.items()}

def discover():
    """all functions: from the entry, vectors, .cinit pointers and constants that point at code reached no other way"""
    find_leaders()
    global PUSH, POP
    PUSH, POP = NAME2.get('__push_rts', -1), NAME2.get('__pop_rts', -1)
    seeds = {ENTRY: 'entry', 0x11811e78: 'isr'}
    for a, v in INIT.items():
        if is_code(v): seeds.setdefault(v, f'cinit pointer at {a:x}')
    F = {}; work = list(seeds)
    known = set(seeds)
    def go():
        while work:
            a = work.pop()
            if a in F: continue
            if a not in IDX: continue
            F[a] = Func(a, known)
            for c in F[a].calls:
                if c not in known: known.add(c); work.append(c)
            for n in F[a].nodes.values():                       # code addresses used as data (callbacks)
                acc, seen = set(), set()
                for mk, s in n.st + n.pre:
                    for e in ([s[3]] if s[0] == 'st' else [x for _, x in s[2]] if s[0] == 'call' else []): consts(e, acc, seen)
                for e in n.env.values(): consts(e, acc, seen)
                for v in acc:
                    if is_code(v) and v not in known and not any(v in (o.imm2, o.imm & 0xffffffff) for i in covered(F[a]) for o in pops(i) if OPN[o.code] in ('CALLP', 'ADDKPC')):
                        seeds[v] = f'pointer in {a:x}'; known.add(v); work.append(v)
    def consts(e, acc, seen):
        if id(e) in seen: return
        seen.add(id(e))
        if e.op == 'c': acc.add(e.a[0])
        for x in e.a:
            if isinstance(x, E): consts(x, acc, seen)
    go()
    # what is left has no reference at all: sweep it, one function per gap
    while True:
        cov = set().union(*(covered(f) for f in F.values()))
        gap = next((i for i, p in enumerate(pkts) if p.addr < 0x11817b20 and i not in cov and pkts[i].addr not in SKIPPED and not all(OPN[o.code] == 'NOP' for o in pops(i))), None)
        if gap is None: break
        a = pkts[gap].addr
        if a in F: SKIPPED.add(a); continue
        seeds[a] = 'NO REFERENCE'; known.add(a); work.append(a); go()
    # second pass: jumps to known functions are tail calls; argument registers from liveness
    for _ in range(4):
        SMALLCLOB.clear(); SMALLCLOB.update(clobbers(F))
        F2 = {a: Func(a, known) for a in F}
        new = set().union(*(f.calls for f in F2.values())) - set(F2)
        for f in F2.values(): liveness(f)
        F = F2
        for a in new:
            if a in IDX: known.add(a); F[a] = Func(a, known); liveness(F[a])
        upd = {a: tuple(r for r in ARGR if RN[r] in f.nodes[f.entry].livein) for a, f in F.items()}
        stable = all(CALLEE_USES.get(a) == u for a, u in upd.items()); CALLEE_USES.update(upd)
        if stable: break
    return F, seeds

def text(f, callers, seeds):
    a = f.start; args = ', '.join(RN[r] for r in CALLEE_USES.get(a, ()))
    out = [f'// {fname(a)} @ {a:#x}  callers: ' + (' '.join(sorted(fname(c) for c in callers.get(a, ()))) or seeds.get(a, '-'))]
    if CMT.get(a): out.append('// ' + CMT[a])
    w = SMALLCLOB.get(a)
    if w is not None: out.append('// changes: ' + ' '.join(RN[r] for r in sorted(w) if r not in SAVED))
    for w in f.warn: out.append('// WARN ' + w)
    out.append(f'{fname(a)}({args}) {{')
    render(f, out, fname); out.append('}')
    return '\n'.join(x for x in out if x != '')

def covered(f):
    s = set()
    for k, n in f.nodes.items():
        a = k[0] if isinstance(k[0], int) else pkts[k[0][1]].addr
        i = IDX.get(a)
        while i is not None and pkts[i].addr != n.lastpc and i - IDX[a] < 2000:
            s.add(i); i += 1
            if i >= len(pkts): break
    return s

if __name__ == '__main__':
    sys.setrecursionlimit(100000)
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'funcs'
    F, seeds = discover(); callers = defaultdict(set)
    for f in F.values():
        for c in f.calls: callers[c].add(f.start)
    if cmd == 'funcs':
        for a in sorted(F):
            f = F[a]; print(f'{a:08x} {fname(a):32s} nodes={len(f.nodes):3d} pkts={len(covered(f)):4d} callers={len(callers[a]):2d} callees={len(f.calls):2d} {seeds.get(a, "")} {" ".join(f.warn)}')
    elif cmd == 'f':
        for x in sys.argv[2:]:
            a = NAME2.get(x) or int(x, 16); print(text(F[a], callers, seeds)); print()
    elif cmd == 'all':
        d = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'scratch/dsp/lift'); os.makedirs(d, exist_ok=True)
        for x in os.listdir(d): x.endswith('.c') and os.unlink(os.path.join(d, x))
        for a in sorted(F): open(f'{d}/{a:08x}.c', 'w').write(text(F[a], callers, seeds) + '\n')
        print(len(F), 'functions ->', d)
    elif cmd == 'check':
        cov = set()
        for f in F.values(): cov |= covered(f)
        tot = [i for i, p in enumerate(pkts) if p.addr < 0x11817b20]; miss = [i for i in tot if i not in cov]
        print(f'{len(F)} functions, {len(cov)}/{len(tot)} execute packets reached')
        run = []
        for i in miss:
            if run and i == run[-1] + 1: run.append(i); continue
            if len(run) > 3: print(f'  unreached {pkts[run[0]].addr:x}..{pkts[run[-1]].addr:x} ({len(run)} packets)')
            run = [i]
        if len(run) > 3: print(f'  unreached {pkts[run[0]].addr:x}..{pkts[run[-1]].addr:x} ({len(run)} packets)')
        for a in sorted(F):
            for w in F[a].warn: print(f'  {a:x}: {w}')
            for n in F[a].nodes.values():
                for t in n.notes: print(f'  {a:x} {n.key[0] if isinstance(n.key[0], int) else pkts[n.key[0][1]].addr:x}: {t}')
