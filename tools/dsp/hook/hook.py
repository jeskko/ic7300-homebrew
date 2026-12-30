#!/usr/bin/env python3
"""Custom code for the IC-7300 DSP, tried in the simulator.  Needs TI's C6000 compiler (C6X_CGT, default ~/.local/ti-cgt-c6000/ti-cgt-c6000_8.3.1).

  hook.py build     scratch/dsp/hook/front_cpu_hb.bin = stock DSP Program + safe startup (safestart.c) + RAM loader (loader.c); demo -> demo.bin
  hook.py safe      safe startup: FPGA faults, stock and patched image side by side, then a whole update with a dead FPGA
  hook.py replay F  the same with the words the radio's own updater sent in the emulator (recorded with RZA1H_DSP_REC=F)
  hook.py test      boot the patched image in the simulator, load the demo over the command link, measure what it does

The patched image is NOT tested on a radio and nothing here packs it into a firmware file.  Read notes/dsp-firmware.md, "Recovery", first."""
import math
import os
import re
import struct
import subprocess
import sys
HERE = os.path.dirname(os.path.abspath(__file__)); DSP = os.path.dirname(HERE); ROOT = os.path.abspath(os.path.join(DSP, '../..'))
sys.path[:0] = [DSP, os.path.join(DSP, 'c6xsim')]
from ais2elf import parse as ais_parse, write_elf  # noqa: E402
from cinit import records  # noqa: E402
CGT = os.environ.get('C6X_CGT', os.path.expanduser('~/.local/ti-cgt-c6000/ti-cgt-c6000_8.3.1'))
STOCK = os.environ.get('DSP_AIS', os.path.join(ROOT, 'scratch/unpacked/142/front_cpu.bin'))
OUT = os.path.join(ROOT, 'scratch/dsp/hook'); IMG, LST = os.path.join(OUT, 'front_cpu_hb.bin'), os.path.join(OUT, 'all.dis')
CMD_TABLE, IGNORE, CINIT = 0x11818100, 0x1180a008, 0x1182f2f8
PILOT = 2000                                                     # Hz: a steady tone that holds the AGC; the probe is 40 dB below it
CALLS = {0x118135e0: (0x11815df4, 'hb_fpga_entry'), 0x1181360c: (0x11813d24, 'hb_mcasp_entry')}   # in init_all: fpga_configure, init_mcasp
STATUS = 0x11832600                                              # hb_boot in safestart.c
OPS = {0xd0: 'hb_cmd_addr', 0xd1: 'hb_cmd_data', 0xd2: 'hb_cmd_sum', 0xd3: 'hb_cmd_call', 0xd4: 'hb_cmd_peek'}


def tool(name, *a): return subprocess.run([os.path.join(CGT, 'bin', name), *a], check=True, cwd=OUT, capture_output=True, text=True).stdout
def peak(f0=700, q=5, db=12, fs=12000):
    a = 10 ** (db / 40); w = 2 * math.pi * f0 / fs; al = math.sin(w) / 2 / q; c = -2 * math.cos(w); n = 1 + al / a
    return dict(B0_=(1 + al * a) / n, B1_=c / n, B2_=(1 - al * a) / n, A1_=c / n, A2_=(1 - al / a) / n)
def elf(path):
    """loadable segments and global symbols of a TI ELF executable"""
    d = open(path, 'rb').read(); phoff, shoff = struct.unpack_from('<II', d, 28); phn = struct.unpack_from('<H', d, 44)[0]; shn = struct.unpack_from('<H', d, 48)[0]
    seg = []
    for i in range(phn):
        t, off, va, _, fsz, msz = struct.unpack_from('<6I', d, phoff + 32 * i)
        if t == 1 and msz: seg.append((va, d[off:off + fsz] + bytes(msz - fsz)))
    sh = [struct.unpack_from('<10I', d, shoff + 40 * i) for i in range(shn)]; sym = {}
    for s in sh:
        if s[1] == 2:
            st = sh[s[6]][4]
            for o in range(s[4], s[4] + s[5], 16):
                n, v = struct.unpack_from('<II', d, o); e = d.index(b'\0', st + n); sym[d[st + n:e].decode()] = v
    return seg, sym
def callp(at, to): assert not to & 3; return 0x10000012 | ((to - (at & ~31)) >> 2 & 0x1fffff) << 7      # CALLP .S2 to,B3
def compile_(name, srcs):
    f = ['-mv6740', '--abi=eabi', '-O2', '--mem_model:data=far', '--mem_model:const=far', '--interrupt_threshold=1000', '-I' + os.path.join(CGT, 'include'), '-I' + OUT]
    tool('cl6x', *f, *[os.path.join(HERE, s) for s in srcs], '-z', '--ram_model', '--warn_sections', '-o', name + '.out', '-m', name + '.map', os.path.join(HERE, 'stock.cmd'), os.path.join(HERE, name + '.cmd'))
    seg, sym = elf(os.path.join(OUT, name + '.out')); lo = min(a for a, _ in seg); b = bytearray(max(a + len(s) for a, s in seg) - lo)
    for a, s in seg: b[a - lo:a - lo + len(s)] = s
    b += bytes(-len(b) % 4); open(os.path.join(OUT, name + '.bin'), 'wb').write(b)
    return lo, bytes(b), sym
def build():
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, 'peak_coef.h'), 'w').write(''.join(f'#define {k} ({v:.9g}f)\n' for k, v in peak().items()))
    lo, code, sym = compile_('loader', ['loader.c', 'safestart.c', 'safetramp.asm']); dlo, demo, dsym = compile_('demo', ['demo_peak.c', 'tramp.asm'])
    d = bytearray(open(STOCK, 'rb').read()); size, tag = len(d), bytes(d[-8:]); secs, _, _, end = ais_parse(bytes(d))
    foff = {a: o for a, _, o in secs}; base = max(a for a in foff if a <= CINIT)
    for op, fn in OPS.items():                                   # the command table is a .cinit record: change the initial values
        a = CMD_TABLE + 4 * op; r = [(dst, src, len(x)) for dst, x, src in records(STOCK, CINIT) if dst <= a < dst + len(x)]; assert len(r) == 1
        o = foff[base] + (r[0][1] + a - r[0][0]) - base; assert struct.unpack_from('<I', d, o)[0] == IGNORE, hex(op)
        struct.pack_into('<I', d, o, sym[fn])
    for a, (old, fn) in CALLS.items():
        b, x, o = next(s for s in secs if s[0] <= a < s[0] + len(s[1])); o += a - b
        assert struct.unpack_from('<I', d, o)[0] == callp(a, old), hex(a); struct.pack_into('<I', d, o, callp(a, sym[fn]))
    jump = bytes(d[end - 8:end]); assert set(d[end:-8]) == {0xff}
    new = bytes(d[:end - 8]) + struct.pack('<III', 0x58535901, lo, len(code)) + code + jump
    img = new + b'\xff' * (size - 8 - len(new)) + tag; assert len(img) == size; open(IMG, 'wb').write(img)
    # listing for the simulator: TI's disassembler on the patched stock sections (so the patched calls are checked too) + both modules
    p, entry, _, _ = ais_parse(img); write_elf(os.path.join(OUT, 'stock.elf'), [s for s in p if s[0] != lo], entry); t = tool('dis6x', 'stock.elf')
    for a, (_, fn) in CALLS.items(): assert re.search(rf'^{a:08x} .*CALLP\.S2 +{sym[fn]:#x},B3', t, re.M), hex(a)
    for n in ('loader', 'demo'): t += '\n' + re.sub(r'\S+ \(PC[+-]\d+ = (0x[0-9a-f]+)\)', r'\1', tool('dis6x', n + '.out'))
    open(LST, 'w').write(t)
    print(f'loader {len(code)} bytes at {lo:#x}, demo {len(demo)} bytes at {dlo:#x}, image {len(img)} bytes ({sum(x != y for x, y in zip(img, open(STOCK, "rb").read()))} differ from stock)')
    return lo, code, sym, dlo, demo, dsym


class Link:
    """the loader's protocol over the simulated command link"""
    def __init__(s, d): s.d = d
    def ask(s, w):
        n = s.d.r32(0x11817bdc); s.d.cmd(w)
        for _ in range(20):
            s.d.audio(n=8); v = s.d.poll()
            if s.d.r32(0x11817bdc) != n and v >> 28 == 0xf: return v & 0x0fffffff
        raise SystemExit('no reply')
    def load(s, addr, b):
        s.d.cmd(0xd0000000 | addr - 0x11800000); b = b + bytes(-len(b) % 3)
        for i in range(0, len(b), 3):
            s.d.cmd(0xd1000000 | int.from_bytes(b[i:i + 3], 'little'))
            if i % 48 == 0: s.d.audio(n=8)
        r = s.ask(0xd2000000); assert r == (len(b) & 0xfff) << 16 | sum(b) & 0xffff, hex(r)
def test():
    lo, code, sym, dlo, demo, dsym = build()
    import measure as Q
    import sim as S
    np = Q.np; i0 = S.Sim.__init__
    S.Sim.__init__ = lambda s: i0(s, IMG, LST, hooks=True)
    d = Q.boot([0x20000000 | 0x00298600 | 0x6c, 0x00400106], rx=True); L = Link(d); fs = (400, 600, 700, 800, 1000, 1500)
    def resp():
        o = []
        for f in fs:
            x = Q.tone(36000 - PILOT, 9600, 1e-3) + Q.tone(36000 - f, 9600, 1e-5); d.audio(if_l=x); y = d.audio(if_l=x)[:, 0]
            o.append(20 * math.log10(Q.amp(y, f) / Q.amp(y, PILOT)))
        return np.array(o)
    def cost():
        C = S.C; d.g('tot_block_cyc', C.c_uint64).value = 0; d.audio(if_l=Q.tone(35300, 4800, 1e-3)); return d.g('tot_block_cyc', C.c_uint64).value / 600
    print('identity still answered:', hex(L.ask(0xe0000000))); a, c0 = resp(), cost()
    L.load(dlo, demo); print(f'loaded {len(demo)} bytes, checksum confirmed; peek {L.ask(0xd4000000 | dlo - 0x11800000):#x} = {int.from_bytes(demo[:3], "little"):#x}')
    print('call returned', hex(L.ask(0xd3000000 | dsym['hb_start'] - 0x11800000))); b, c1 = resp(), cost()
    w = peak()
    def h(f):
        z = np.exp(-2j * np.pi * f / 12000); return 20 * math.log10(abs((w['B0_'] + w['B1_'] * z + w['B2_'] * z * z) / (1 + w['A1_'] * z + w['A2_'] * z * z)))
    for f, g in zip(fs, b - a): print(f'{f:5d} Hz: change {g:+6.2f} dB   design {h(f) - h(PILOT):+6.2f} dB (relative to {PILOT} Hz)')
    print(f'cycles per block {c0:.0f} -> {c1:.0f}; simulator health {d.health()}')
FULL = 0x1d1d13 - 0x100008                                       # bytes of the real FPGA configuration
BLANK = 'blank tag'
CASES = (('all fine, short FPGA load', {}), ('all fine, whole FPGA image', dict(need=FULL)), ('no valid FPGA tag', dict(flash=BLANK)),
         ('CONF_DONE never comes', dict(fpga=3)), ('nSTATUS stuck high', dict(fpga=1)), ('nSTATUS stuck low', dict(fpga=2)),
         ('FPGA loads, no clock', dict(bclk=0)), ('FPGA loads, BCLK but no FRM', dict(frm=0)))
DIS = os.environ.get('DSP_DIS', os.path.join(ROOT, 'scratch/dsp/dspprog.dis'))
def start(img, kw, hb=True):
    """one boot; -> (Dsp or None, text)"""
    import sim as S
    fl = S.stock_flash(); d0 = S.np.fromfile(img, S.np.uint8); fl[:0x28000] = 0xff; fl[:len(d0)] = d0
    if kw.get('flash') is BLANK: fl[0x100000:0x100008] = 0xff; fl[0x100008:0x100008 + FULL] ^= 0xff      # wrong image too, so an update must write all of it
    elif kw.get('flash') is not None: fl = kw['flash']
    try: d = S.Dsp(**{**kw, 'flash': fl}, maxboot=450_000_000, ais=img, dis=LST if hb else DIS, hooks=hb)
    except S.SimError as e: return None, 'HANGS in startup at ' + str(e).split('pc=')[1]
    ms = d.cyc / 368640; src = d.lib.audio_src(); hsk = lambda: d.r32(0x01e2608c) >> 22 & 1
    try: d.audio(n=80); a = 'audio blocks from ' + {1: 'the FPGA clock', 2: 'the crystal'}[src]
    except S.SimError: a = 'NO AUDIO BLOCKS'
    d.cmd(0xe0000000); d.poll(); v = d.r32(0x11817bd8)
    return d, f'main loop after {ms:6.1f} ms, {a}, HSK1 {hsk()}, identity {v:#x}' + (f', status {d.r32(STATUS):#x}' if hb else '')
def case(i):
    n, kw = CASES[i]; return n, start(STOCK, kw, False)[1], start(IMG, kw)[1]
def send(d, addr, data):
    """what the radio sends: E2 per 32 KB, B0 words (3 bytes, the 256th byte alone), C5 checked per page, E3"""
    d.g('frwt').value = 1
    for o in range(0, len(data), 256):
        pg = data[o:o + 256].ljust(256, b'\xff')
        if not o & 0x7fff: d.cmd(0xe2000000 | addr + o)
        for i in range(0, 256, 3): d.cmd(0xb0000000 | int.from_bytes(pg[i:i + 3], 'little'))
        assert d.r32(0x11817bd0) & 0xff == -sum(pg) & 0xff, hex(addr + o)
        assert d.r32(0x01e2608c) >> 22 & 1
    import sim as S
    d.g('link_limit', S.C.c_uint64).value = 1_000_000_000; d.cmd(0xe3000000); d.g('frwt').value = 0; assert d.r32(0x01e2608c) >> 22 & 1
def update(which):
    """dead FPGA (blank tag), patched image running: restore one part over the command link, then boot from the flash it left"""
    import sim as S
    d, _ = start(IMG, dict(flash=BLANK)); ref = S.stock_flash()
    if which == 'fpga':
        n = os.path.getsize(os.path.join(ROOT, 'scratch/unpacked/142/dsp_data.bin')); send(d, 0x100000, ref[0x100000:0x100000 + n].tobytes())
        ok = bytes(d._flash[0x100000:]) == bytes(ref[0x100000:]); own = bytes(d._flash[:0x28000]) == open(IMG, 'rb').read().ljust(0x28000, b'\xff')
        return f'FPGA image rewritten: flash {"identical to stock" if ok else "WRONG"}, DSP Program area {"untouched" if own else "CHANGED"}; next boot: ' + start(IMG, dict(flash=d._flash, need=FULL))[1]
    send(d, 0, open(STOCK, 'rb').read()); ok = bytes(d._flash[:0x28000]) == open(STOCK, 'rb').read().ljust(0x28000, b'\xff')
    return f'stock DSP Program written back: flash {"identical to stock" if ok else "WRONG"}'
def replay(rec):
    """command words the radio's own updater sent (emulator, RZA1H_DSP_REC): play them from the first E2 on to the patched image with a dead FPGA"""
    import sim as S
    w = S.np.fromfile(rec, '<u4'); i = int(S.np.flatnonzero(w >> 24 == 0xe2)[0]); w = w[i:]
    d, t = start(IMG, dict(flash=BLANK)); print('before:', t, flush=True); d.g('frwt').value = 1
    for x in w:
        if x >> 24 == 0xe3: d.g('link_limit', S.C.c_uint64).value = 1_000_000_000
        d.cmd(int(x))
    end = bool((w >> 24 == 0xe3).any()); ref = S.stock_flash(); n = d._flash != ref; n[:0x28000] = d._flash[:0x28000] != S.np.frombuffer(open(IMG, 'rb').read().ljust(0x28000, b'\xff'), S.np.uint8)
    bad = S.np.flatnonzero(n); print(f'{len(w)} words, {(w >> 24 == 0xe2).sum()} blocks, end command {"seen" if end else "NOT seen"}; {len(bad)} flash bytes differ from stock' + (f', {bad[0]:#x}..{bad[-1]:#x}' if len(bad) else ''))
    if end: print('next boot:', start(IMG, dict(flash=d._flash, need=FULL))[1])
def safe():
    from concurrent.futures import ProcessPoolExecutor
    build()
    import sim as S
    S.build()
    with ProcessPoolExecutor(6) as ex:
        u = [ex.submit(update, w) for w in ('fpga', 'dsp')]
        for n, a, b in ex.map(case, range(len(CASES))): print(f'{n}\n    stock:   {a}\n    patched: {b}', flush=True)
        for r in u: print('update with a dead FPGA -', r.result())
if __name__ == '__main__': {'build': build, 'safe': safe, 'test': test, 'replay': replay}[sys.argv[1]](*sys.argv[2:])
