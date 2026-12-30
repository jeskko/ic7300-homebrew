#!/usr/bin/env python3
"""TMS320C674x simulator for the IC-7300 DSP image: listing -> op table -> core.c.

  s = Sim()                 # loads scratch/dsp/dspprog.dis + the AIS sections
  s.call(0x118104c0, a4=..) # run one function to its return
Needs dspprog.dis (dis6x output of ais2elf.py's ELF) and the DSP Program image.
"""
import ctypes as C, os, re, struct, subprocess, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '../../..'))
sys.path.insert(0, os.path.join(HERE, '..'))
from ais2elf import parse as ais_parse

LINE = re.compile(r'^([0-9a-f]{8})\s+([0-9a-f]{4,8})\s+(\|\|)?(\^)?\s*(\[\s*!?[AB]\d+\]\s+)?(\S+)\s*(.*)$')
TEXT_END = 0x11817b20
OPS = '''NOP ADD SUB ADDK ADDSC SUBSC AND ANDN OR XOR NOT NEG ABS MV MVK MVKH MVD ZERO ZEROP SHL SHR SHRU SHRUP
ADDURR ADDURP CMPLTUP ROTL EXT EXTU SET CLR LMBD NORM PACK2 PACKHL2 PACKL4 SUBC CMPEQ CMPGT CMPLT CMPGTU CMPLTU MPY MPYSU
MPYUS MPY32 MPYLI ABSSP ADDSP SUBSP MPYSP CMPEQSP CMPGTSP CMPLTSP RCPSP RSQRSP INTSP INTSPU SPTRUNC SPINT INTDP SPDP DPSP
DPTRUNC ABSDP RCPDP ADDDP SUBDP CMPGTDP CMPLTDP MPYDP MPYSPDP LD ST B BR BIRP BDEC CALLP ADDKPC MVCW DINT RINT SPLOOP
SPKERNEL SPMASK SPMASKR'''.split()
CODE = {n: i for i, n in enumerate(OPS)}
UNIT = {u: i for i, u in enumerate('L1 L2 S1 S2 D1 D2 M1 M2'.split())}
CTRL = {n: 64 + i for i, n in enumerate('ILC RILC CSR ISTP IRP IER IFR FADCR FMCR ICR TSCL'.split())}
MEM = {'LDW': 4, 'LDH': 2 | 16, 'LDHU': 2, 'LDB': 1 | 16, 'LDBU': 1, 'LDDW': 8, 'LDNDW': 8 | 32, 'LDNW': 4 | 32,
       'STW': 4, 'STH': 2, 'STB': 1, 'STDW': 8, 'STNDW': 8 | 32, 'STNW': 4 | 32}

class Op(C.Structure):
    _fields_ = [('addr', C.c_uint32), ('code', C.c_uint8), ('unit', C.c_uint8), ('masked', C.c_uint8), ('delay', C.c_uint8),
                ('pred', C.c_int8), ('predz', C.c_uint8), ('a', C.c_int16), ('b', C.c_int16), ('c', C.c_int16),
                ('mode', C.c_uint8), ('sh', C.c_uint8), ('imm', C.c_int32), ('imm2', C.c_int32)]
class Pkt(C.Structure):
    _fields_ = [('addr', C.c_uint32), ('next', C.c_uint32), ('first', C.c_uint32), ('n', C.c_uint16), ('unitmask', C.c_uint16)]
class WLog(C.Structure):
    _fields_ = [('cyc', C.c_uint64), ('pc', C.c_uint32), ('addr', C.c_uint32), ('val', C.c_uint32), ('kind', C.c_uint32)]

def reg(s):
    """register name -> index; for a pair 'B5:B4' the even (low) one"""
    s = s.strip()
    if s in CTRL: return CTRL[s]
    m = re.fullmatch(r'(?:[AB]\d+:)?([AB])(\d+)', s)
    return (0 if m[1] == 'A' else 32) + int(m[2]) if m else None
def s32(v): v &= 0xffffffff; return v - (1 << 32) if v >> 31 else v
def split(ops):
    out, depth, cur = [], 0, ''
    for ch in ops:
        if ch in '[(': depth += 1
        if ch in '])': depth -= 1
        if ch == ',' and not depth: out.append(cur.strip()); cur = ''
        else: cur += ch
    if cur.strip(): out.append(cur.strip())
    return out

def memop(o, s, size):
    m = re.fullmatch(r'\*(\+\+|--|\+|-)?([AB]\d+)(\+\+|--)?(?:([\[(])(\w+)[\])])?', s)
    if not m: raise ValueError(s)
    pre, base, post, br, off = m.groups()
    o.b = reg(base); o.mode = {None: 0, '+': 0, '-': 1, '++': 2, '--': 3}[pre]
    if post: o.mode = 4 if post == '++' else 5
    sh = size.bit_length() - 1 if br == '[' or br is None else 0
    o.c = -1
    if off is None: o.imm = size if (post or pre in ('++', '--')) else 0
    elif off[0] in 'AB': o.c = reg(off); o.sh = sh
    else: o.imm = int(off, 0) << sh

def decode(path, hooks=False):
    """hooks: also take code above the stock image (tools/dsp/hook)"""
    recs, prot = [], set()                                  # prot: fetch packets with protected loads (header 'p')
    for ln in open(path):
        if '.fphead' in ln and ln.split('.fphead')[1].split(',')[0].strip() == 'p': prot.add(int(ln[:8], 16) >> 5)
        m = LINE.match(ln.rstrip())
        if not m or m[6].startswith('.'): continue
        a = int(m[1], 16)
        if not (0x11800000 <= a < TEXT_END or 0x11832400 <= a < 0x118325a0 or a >= 0x118325a0 and hooks): continue   # .text and the vectors
        recs.append((a, bool(m[3]), bool(m[4]), (m[5] or '').strip('[] \t'), m[6], split(m[7])))
    ops, pkts = [], []
    for i, (a, par, masked, pred, mnu, args) in enumerate(recs):
        if not par: pkts.append([a, len(ops), 0, 0])
        mn, _, unit = mnu.partition('.')
        o = Op(addr=a, a=-1, b=-1, c=-1, pred=-1, masked=masked, unit=UNIT.get(unit[:2], 15))
        if pred: o.predz = pred[0] == '!'; o.pred = reg(pred.lstrip('!'))
        n = len(args); R = [reg(x) for x in args]; pair = [':' in x for x in args]
        I = [None if R[k] is not None or not re.fullmatch(r'-?(0x[0-9a-f]+|[0-9]+)', args[k]) else s32(int(args[k], 0)) for k in range(n)]
        code = mn
        if mn in MEM:
            ld = mn[0] == 'L'; o.imm2 = MEM[mn]; o.a = R[1] if ld else R[0]
            memop(o, args[0] if ld else args[1], MEM[mn] & 15); code = 'LD' if ld else 'ST'
        elif mn in ('NOP',): o.imm = I[0] if n else 1
        elif mn in ('MVK', 'MVKH', 'ADDK'): o.imm, o.c = I[0], R[1]
        elif mn == 'ZERO': o.c = R[0]; code = 'ZEROP' if pair[0] else 'ZERO'
        elif mn in ('EXT', 'EXTU', 'SET', 'CLR') and n == 4: o.a, o.imm, o.imm2, o.c = R[0], I[1], I[2], R[3]
        elif mn in ('ADDAW', 'ADDAH', 'ADDAD', 'SUBAW'):
            o.a, o.c, o.sh = R[0], R[2], {'W': 2, 'H': 1, 'D': 3}[mn[-1]]
            if R[1] is not None: o.b = R[1]
            else: o.imm = I[1]
            code = 'SUBSC' if mn[0] == 'S' else 'ADDSC'
        elif mn == 'MVC': o.a, o.c = R[0], R[1]; code = 'MVCW' if R[1] >= 64 else 'MV'
        elif mn == 'B': 
            if args[0] == 'IRP': code = 'BIRP'
            elif R[0] is not None: o.a = R[0]; code = 'BR'
            else: o.imm = I[0]
        elif mn == 'BNOP':
            o.sh = I[1]
            if R[0] is not None: o.a = R[0]; code = 'BR'
            else: o.imm = I[0]; code = 'B'
        elif mn == 'BDEC': o.imm, o.c = I[0], R[1]
        elif mn == 'CALLP': o.imm, o.c, o.sh = I[0], R[1], 5
        elif mn == 'ADDKPC': o.imm, o.c, o.sh = I[0], R[1], I[2]
        elif mn in ('SPLOOP', 'SPLOOPD', 'SPLOOPW'): o.mode = 'DW'.find(mn[6:]) + 1 if mn[6:] else 0; o.imm = I[0]; code = 'SPLOOP'
        elif mn == 'SPKERNEL': o.imm, o.imm2 = (I if n else (0, 0))
        elif mn == 'SPMASK': o.imm = sum(1 << UNIT[x] for x in args); pkts[-1][3] |= o.imm
        elif mn in ('DINT', 'RINT', 'SPMASKR'): pass
        elif n == 2: o.a, o.c = R
        elif n == 3:
            o.a = -1 if R[0] is None else R[0]; o.b = -1 if R[1] is None else R[1]; o.c = R[2]
            if I[0] is not None: o.imm = I[0]
            if I[1] is not None: o.imm = I[1]
            if mn == 'SHRU' and pair[0]: code = 'SHRUP'
            elif mn == 'ADDU': code = 'ADDURP' if pair[1] else 'ADDURR'
            elif mn == 'CMPLTU' and pair[1]: code = 'CMPLTUP'
            elif pair[0] or pair[1] or pair[2]: assert mn[-2:] in ('DP', 'LI'), (hex(a), mn, args)
        else: raise ValueError((hex(a), mn, args))
        if code not in CODE: raise ValueError((hex(a), mn, args))
        o.code = CODE[code]
        if o.code not in (CODE['NOP'],) and any(x is None and R[k] is None and mn not in MEM and args[k] not in UNIT and args[k] != 'IRP' for k, x in enumerate(I)):
            raise ValueError((hex(a), mn, args))
        if code == 'LD' and a >> 5 in prot: o.delay = 4     # 4 NOP cycles follow this execute packet
        ops.append(o); pkts[-1][2] += 1
    P = (Pkt * len(pkts))()
    for i, (a, first, cnt, um) in enumerate(pkts):
        P[i] = Pkt(a, pkts[i + 1][0] if i + 1 < len(pkts) else 0, first, cnt, um)
    for i, (a, first, cnt, um) in enumerate(pkts):          # CALLP return address = next packet
        for o in ops[first:first + cnt]:
            if o.code == CODE['CALLP']: o.imm2 = P[i].next
    return (Op * len(ops))(*ops), P

def build():
    h = os.path.join(HERE, 'ops.h'); so = os.path.join(ROOT, 'scratch/dsp/c6xsim.so'); src = os.path.join(HERE, 'core.c'); brd = os.path.join(HERE, 'board.c')
    txt = '/* generated by sim.py */\nenum { ' + ', '.join('OP_' + n for n in OPS) + ' };\n'
    if not os.path.exists(h) or open(h).read() != txt: open(h, 'w').write(txt)
    if not os.path.exists(so) or os.path.getmtime(so) < max(map(os.path.getmtime, (src, h, brd))):
        subprocess.check_call(['gcc', '-O3', '-march=native', '-fno-strict-aliasing', '-ffp-contract=off', '-shared', '-fPIC', '-o', so, src, '-lm'])
    return so

RD, WR = C.CFUNCTYPE(C.c_uint32, C.c_uint32, C.c_uint32), C.CFUNCTYPE(None, C.c_uint32, C.c_uint32, C.c_uint32)
STOPS = {-20: 'no audio clock', 10: 'not idle within the cycle limit', 0: 'limit', 1: 'breakpoint', 2: 'return', -1: 'bad pc', -2: 'bad memory access', -3: 'loop buffer error', -4: 'unknown op'}
MAGIC = 0x1183fffe
SP0 = 0x1181f2f0

class SimError(Exception): pass

class Sim:
    def __init__(self, ais=None, dis=None, hooks=False):
        ais = ais or os.path.join(ROOT, 'scratch/unpacked/142/front_cpu.bin')
        dis = dis or os.path.join(ROOT, 'scratch/dsp/dspprog.dis')
        # one private copy of the library per instance (its state is global)
        import shutil, tempfile
        t = tempfile.NamedTemporaryFile(suffix='.so', delete=False); t.close(); shutil.copy(build(), t.name)
        self.lib = L = C.CDLL(t.name); os.unlink(t.name)
        self.ops, self.pkts = decode(dis, hooks)
        self.idx = np.full(0x20000, -1, np.int32); self.cover = np.zeros(len(self.pkts), np.uint32); self.bp = np.zeros(0x20000, np.uint8)
        for i, p in enumerate(self.pkts): self.idx[(p.addr - 0x11800000) >> 1] = i
        ptr = lambda a: a.ctypes.data_as(C.c_void_p)
        L.init(self.ops, self.pkts, ptr(self.idx), ptr(self.cover), ptr(self.bp))
        L.run.argtypes = [C.c_uint64]
        self.R = np.ctypeslib.as_array((C.c_uint32 * 80).in_dll(L, 'R'))
        self.L2 = np.ctypeslib.as_array((C.c_uint8 * 0x40000).in_dll(L, 'L2'))
        self.L1 = np.ctypeslib.as_array((C.c_uint8 * 0x8000).in_dll(L, 'L1D'))
        self.IO = np.ctypeslib.as_array((C.c_uint8 * 0x800000).in_dll(L, 'IO'))
        self._wlog = (WLog * (1 << 20)).in_dll(L, 'wlog')
        secs, self.entry, *_ = ais_parse(open(ais, 'rb').read())
        for a, d, _ in secs: self.write(a, d)
        bad = [m[1] for m in map(LINE.match, open(dis)) if m and len(m[2]) == 8 and int(m[1], 16) < TEXT_END and self.r32(int(m[1], 16)) != int(m[2], 16)]
        if bad: raise SimError(f'listing and image differ at {bad[:3]} ({len(bad)} words)')      # the simulator runs the listing
    def g(self, n, t=C.c_uint32): return t.in_dll(self.lib, n)
    def _m(self, a):
        for b, m in ((0x11800000, self.L2), (0x11f00000, self.L1), (0x01800000, self.IO)):
            if b <= a < b + len(m): return m, a - b
        raise KeyError(hex(a))
    def write(self, a, d): m, o = self._m(a); m[o:o + len(d)] = np.frombuffer(bytes(d), np.uint8)
    def read(self, a, n): m, o = self._m(a); return m[o:o + n].tobytes()
    def w32(self, a, v): self.write(a, struct.pack('<I', v & 0xffffffff))
    def r32(self, a): return struct.unpack('<I', self.read(a, 4))[0]
    def rf(self, a): return struct.unpack('<f', self.read(a, 4))[0]
    def wf(self, a, v): self.write(a, struct.pack('<f', v))
    def r8(self, a): return self.read(a, 1)[0]
    def farr(self, a, n): return np.frombuffer(self.read(a, 4 * n), '<f4').copy()
    def reg(self, n, v=None):
        i = reg(n)
        if v is None: return int(self.R[i])
        self.R[i] = v & 0xffffffff
    @property
    def pc(self): return self.g('pc').value
    @pc.setter
    def pc(self, v): self.g('pc').value = v
    @property
    def cyc(self): return self.g('cyc', C.c_uint64).value
    def on_io(self, rd=None, wr=None):
        self._cb = (RD(rd) if rd else None, WR(wr) if wr else None)
        for n, cb in zip(('io_read', 'io_write'), self._cb): C.c_void_p.in_dll(self.lib, n).value = C.cast(cb, C.c_void_p).value if cb else None
    def watch(self, *ranges):
        """ranges: (lo, hi, kind) kind 1=read 2=write 3=both"""
        self.g('n_watch').value = len(ranges); self.g('n_wlog').value = 0
        for i, (lo, hi, k) in enumerate(ranges):
            for n, v in (('w_lo', lo), ('w_hi', hi), ('w_kind', k)): (C.c_uint32 * 16).in_dll(self.lib, n)[i] = v
    def log(self, clear=True):
        n = self.g('n_wlog').value; out = [(e.cyc, e.pc, e.addr, e.val, e.kind) for e in self._wlog[:n]]
        if clear: self.g('n_wlog').value = 0
        return out
    def brk(self, *addrs, on=1):
        for a in addrs: self.bp[(a - 0x11800000) >> 1] = on
    def run(self, maxcyc=10_000_000):
        r = self.lib.run(maxcyc)
        if r < 0: raise SimError(f'{STOPS[r]} pc={self.pc:#x} err_pc={self.g("err_pc").value:#x} addr={self.g("badaddr").value:#x} cyc={self.cyc}')
        return r
    def call(self, fn, *args, maxcyc=10_000_000, **regs):
        """C ABI call: args go to A4,B4,A6,B6,A8,B8...; returns A4"""
        for r, v in zip(('A4', 'B4', 'A6', 'B6', 'A8', 'B8', 'A10', 'B10'), args): self.reg(r, v)
        for r, v in regs.items(): self.reg(r.upper(), v)
        self.reg('B3', MAGIC); self.lib.reset_pipe(); self.pc = fn
        r = self.run(maxcyc)
        if r == 2: self.lib.drain()
        else: raise SimError(f'call {fn:#x}: {STOPS[r]} at {self.pc:#x}')
        return self.reg('A4')
    def health(self):
        return dict(conflicts=self.g('n_conflict', C.c_uint64).value, conflict_pc=hex(self.g('conflict_pc').value), conflict_reg=self.g('conflict_reg').value,
                    nans=self.g('n_nan', C.c_uint64).value, nan_pc=hex(self.g('nan_pc').value), icount=self.g('icount', C.c_uint64).value, irqs=self.g('n_irq', C.c_uint64).value)
    def covered(self):
        return {self.pkts[i].addr: int(self.cover[i]) for i in np.nonzero(self.cover)[0]}


def stock_flash():
    u = os.path.join(ROOT, 'scratch/unpacked/142/'); fl = np.full(0x200000, 0xff, np.uint8)
    for off, f in ((0, 'front_cpu.bin'), (0x50000, 'dsp_program.bin'), (0x100000, 'dsp_data.bin')):   # historical file names
        d = np.fromfile(u + f, np.uint8); fl[off:off + len(d)] = d
    return fl

class Dsp(Sim):
    """The DSP on its board, booted to the main loop.  Audio blocks are 8 frames at 96 kHz (12 kHz block rate)."""
    def __init__(self, flash=None, fpga=0, need=256, bclk=1, frm=1, maxboot=5_000_000, **kw):
        """flash: contents of IC902 (default: stock); fpga, need, bclk, frm: board.c's FPGA model"""
        super().__init__(**kw)
        fl = stock_flash() if flash is None else flash.copy()
        if kw.get('ais') and flash is None: d = np.fromfile(kw['ais'], np.uint8); fl[:len(d)] = d
        for k, v in (('fpga_mode', fpga), ('fpga_need', need), ('ext_bclk', bclk), ('ext_frm', frm)): self.g(k).value = v
        self._flash = fl; C.c_void_p.in_dll(self.lib, 'flash').value = fl.ctypes.data; self.g('flash_len').value = len(fl)
        self.reg('B15', SP0); self.pc = self.entry
        self.brk(0x11812680); r = self.run(maxboot); self.brk(0x11812680, on=0); self.g('booting').value = 0
        if r != 1: raise SimError(f'boot did not reach the main loop: {STOPS[r]} pc={self.pc:#x}')
    def _chk(self, r):
        if r: raise SimError(f'{STOPS.get(r, r)} pc={self.pc:#x} err_pc={self.g("err_pc").value:#x} addr={self.g("badaddr").value:#x}')
    def cmd(self, *words):
        for w in words: self._chk(self.lib.link_frame(C.c_uint32(w), 1))
    def poll(self):
        """one link frame without a command -> the word the DSP sends"""
        self._chk(self.lib.link_frame(0, 0)); return self.r32(0x1183213c)
    def audio(self, if_l=None, n=None, **ch):
        """run n 96 kHz frames.  Inputs are float arrays (+-1): if_l/if_r = AXR3 (FPGA IF), af_l/af_r = AXR5 (CPU), rsv_l/rsv_r = AXR7.
        Returns (frames, 8) float: columns AXR0 L,R, AXR2 L,R, AXR4 L,R, AXR6 L,R"""
        if if_l is not None: ch['if_l'] = if_l
        n = n or max(len(v) for v in ch.values()); nb = n // 8
        rx = np.zeros((nb, 2, 8, 3), np.int32)
        for k, v in ch.items():
            a, slot = k.rsplit('_', 1)
            q = np.clip(np.rint(np.asarray(v[:nb * 8], float) * 8388607), -8388608, 8388607).astype(np.int64) << 8
            rx[:, 'lr'.index(slot), :, ('if', 'af', 'rsv').index(a)] = q.astype(np.int32).reshape(nb, 8)
        tx = np.zeros((nb, 2, 8, 4), np.int32)
        self._chk(self.lib.blocks(nb, rx.ctypes.data_as(C.c_void_p), tx.ctypes.data_as(C.c_void_p)))
        return tx.transpose(0, 2, 3, 1).reshape(nb * 8, 8) / 2147483648.0
