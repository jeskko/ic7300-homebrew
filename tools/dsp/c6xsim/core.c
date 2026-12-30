/* Cycle-accurate-enough TMS320C674x interpreter for the IC-7300 DSP image.
 *
 * Runs a predecoded op table (decode.py builds it from TI's dis6x listing), so there is no
 * opcode decoder here.  Modelled: execute packets, delay slots, late reads / early writes of
 * double-precision halves, predication, multi-cycle NOPs, branches in flight, and the
 * SPLOOP/SPLOOPD/SPLOOPW software-pipeline buffer including SPMASK and SPMASKR reload.
 * Rules are from TI SPRUFE8B.  NOT modelled: stalls, circular addressing (AMR is never written
 * by this image), interrupts inside SPLOOP (taken when the loop goes idle instead).
 */
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <xmmintrin.h>
#include <pmmintrin.h>

#include "ops.h"

typedef uint32_t u32; typedef int32_t s32; typedef uint64_t u64; typedef int64_t s64;
typedef uint8_t u8; typedef int8_t s8; typedef uint16_t u16; typedef int16_t s16;

typedef struct { u32 addr; u8 code, unit, masked, delay; s8 pred; u8 predz; s16 a, b, c; u8 mode, sh; s32 imm, imm2; } op_t;
typedef struct { u32 addr, next; u32 first; u16 n; u16 unitmask; } pkt_t;

enum { R_ILC = 64, R_RILC, R_CSR, R_ISTP, R_IRP, R_IER, R_IFR, R_FADCR, R_FMCR, R_ICR, R_TSCL, NREG = 80 };
enum { STOP_LIMIT = 0, STOP_BP = 1, STOP_RET = 2, STOP_BADPC = -1, STOP_BADMEM = -2, STOP_LOOP = -3, STOP_NOOP = -4 };

#define L2B 0x11800000u
#define L2S 0x40000u
#define L1B 0x11f00000u
#define L1S 0x8000u
#define IOB 0x01800000u
#define IOS 0x00800000u
#define MAGIC_RET 0x1183fffeu

u32 R[NREG];
u8 L2[L2S], L1D[L1S], IO[IOS];
static const op_t *ops; static const pkt_t *pkts; static s32 *pcidx;      /* (pc-L2B)/2 -> packet */
u32 *cover;                                                             /* per-packet execution count */
u64 cyc, icount;
u32 pc, badaddr, err_pc;
u64 n_conflict, n_nan; u32 conflict_pc, conflict_reg, nan_pc;
u8 *bpmap;                                                              /* per half-word of L2 */
u32 (*io_read)(u32 a, u32 sz); void (*io_write)(u32 a, u32 v, u32 sz);

/* write-watch / read-watch log */
#define NW 16
u32 w_lo[NW], w_hi[NW], w_kind[NW]; u32 n_watch;
typedef struct { u64 cyc; u32 pc, addr, val, kind; } wlog_t;
wlog_t wlog[1 << 20]; u32 n_wlog;

/* pending register writes */
#define QN 16
static struct { u8 r; u32 v; } q[QN][64]; static u32 qn[QN]; static u64 lastw[NREG];
/* deferred reads for DP ops */
typedef struct { const op_t *o; u32 l1, l2, h2; u8 stage; } def_t;
static def_t dq[QN][16]; static u32 dn[QN];
static struct { u32 a, v0, v1; u8 sz; } stq[8]; static u32 nst;
/* branches in flight */
static struct { u64 at; u32 tgt; } br[8]; static u32 nbr;
static u32 nopcnt; static u32 curpc;

/* loop buffer */
#define MAXD 512
static struct {
    u8 active, kind, loading, draining, reloading, enabled, w_ok;      /* kind 0 SPLOOP 1 D 2 W */
    s8 pred; u8 predz; u8 reload_ok;
    u32 ii, dynlen, delay; u64 base, drain0, lastb; u64 start0;
    u64 it[64]; u32 nit;                                               /* start cycles of live iterations */
    u16 n[MAXD]; const op_t *b[MAXD][8];
} lp;
static u8 fetch_on = 1;
static u8 phist[8];

u32 irq_pending;            /* bit per CPU interrupt */
u64 n_irq;

static inline u8 *mp(u32 a, u32 n) {
    if (a - L2B < L2S) return L2 + (a - L2B);
    if (a - L1B < L1S) return L1D + (a - L1B);
    if (a - IOB < IOS) return IO + (a - IOB);
    return 0;
}
static int stop; 
static void watch(u32 a, u32 v, u32 kind) {
    for (u32 i = 0; i < n_watch; i++)
        if (a >= w_lo[i] && a < w_hi[i] && (w_kind[i] & kind) && n_wlog < (1u << 20)) {
            wlog[n_wlog++] = (wlog_t){cyc, curpc, a, v, kind}; return;
        }
}
static u32 board_read(u32 a, u32 v); static void board_write(u32 a, u32 v);
static u32 rd(u32 a, u32 n) {
    u8 *p = mp(a, n); u32 v = 0;
    if (!p) { badaddr = a; err_pc = curpc; stop = STOP_BADMEM; return 0; }
    memcpy(&v, p, n);
    if (a - IOB < IOS) v = io_read ? io_read(a, n) : board_read(a, v);
    if (n_watch) watch(a, v, 1);
    return v;
}
static void wr(u32 a, u32 v, u32 n) {
    u8 *p = mp(a, n);
    if (!p) { badaddr = a; err_pc = curpc; stop = STOP_BADMEM; return; }
    memcpy(p, &v, n);
    if (n_watch) watch(a, v, 2);
    if (a - IOB < IOS) { if (io_write) io_write(a, v, n); board_write(a, v); }
}
static inline void W(int r, u32 v, int d) {
    u32 s = (cyc + d) % QN; q[s][qn[s]].r = r; q[s][qn[s]++].v = v;
}
static inline float F(u32 v) { float f; memcpy(&f, &v, 4); return f; }
static inline u32 U(float f) { u32 v; memcpy(&v, &f, 4); return v; }
static inline double D(u32 l, u32 h) { u64 x = ((u64)h << 32) | l; double d; memcpy(&d, &x, 8); return d; }
static inline void WD(int r, double d, int dl) {               /* low half one cycle before the high half */
    u64 x; memcpy(&x, &d, 8); W(r, (u32)x, dl - 1); W(r + 1, x >> 32, dl);
    if (d != d) { n_nan++; nan_pc = curpc; }
}
u32 nan1_pc, nan1_a, nan1_b;                                   /* first instruction that made a NaN, and its inputs */
#define WF(r, f, d) do { float f_ = (f); if (f_ != f_) { if (!n_nan) { nan1_pc = o->addr; nan1_a = S1; nan1_b = S2; } n_nan++; nan_pc = o->addr; } W(r, U(f_), d); } while (0)
static s32 sat(double x) { return x >= 2147483647.0 ? 0x7fffffff : x <= -2147483648.0 ? (s32)0x80000000 : (s32)x; }

static float rcp8(float x) {                                   /* 8-bit mantissa seed */
    if (x == 0) return copysignf(INFINITY, x);
    int e; double m = frexp(1.0 / (double)x, &e); return (float)ldexp(nearbyint(m * 512) / 512, e);
}
static double rcp8d(double x) {
    if (x == 0) return copysign(INFINITY, x);
    int e; double m = frexp(1.0 / x, &e); return ldexp(nearbyint(m * 512) / 512, e);
}
static void branch(u32 t) { br[nbr].at = cyc + 6; br[nbr++].tgt = t; }

#define S1 (o->a >= 0 ? R[o->a] : (u32)o->imm)
#define S2 (o->b >= 0 ? R[o->b] : (u32)o->imm)
static void dp_final(const op_t *o, double x, double y) {
    switch (o->code) {
    case OP_ADDDP: WD(o->c, x + y, 6); break;
    case OP_SUBDP: WD(o->c, x - y, 6); break;
    case OP_MPYDP: WD(o->c, x * y, 7); break;                  /* finishes from E3: 9-2 */
    case OP_CMPGTDP: W(o->c, x > y, 0); break;
    case OP_CMPLTDP: W(o->c, x < y, 0); break;
    }
}
static void deferred(const def_t *d) {
    const op_t *o = d->o;
    switch (o->code) {
    case OP_ADDDP: case OP_SUBDP: {                            /* highs read in E2 */
        double x = D(d->l1, R[o->a + 1]), y = D(d->l2, R[o->b + 1]);
        WD(o->c, o->code == OP_ADDDP ? x + y : x - y, 5); break; }
    case OP_CMPGTDP: case OP_CMPLTDP: dp_final(o, D(d->l1, R[o->a + 1]), D(d->l2, R[o->b + 1])); break;
    case OP_MPYSPDP: WD(o->c, (double)F(d->l1) * D(d->l2, R[o->b + 1]), 5); break;
    case OP_MPYDP:
        if (d->stage == 2) { u32 s = (cyc + 1) % QN; def_t *n = &dq[s][dn[s]++]; *n = *d; n->stage = 3; n->h2 = R[o->b + 1]; }
        else dp_final(o, D(d->l1, R[o->a + 1]), D(d->l2, d->h2));
        break;
    }
}
static inline int ptrue(s8 p, u8 z) { return p < 0 ? 1 : z ? R[p] == 0 : R[p] != 0; }

static void exec(const op_t *o) {
    if (!ptrue(o->pred, o->predz)) {
        return;
    }
    icount++;
    #define DEFER() do { u32 s_ = (cyc + 1) % QN; dq[s_][dn[s_]++] = (def_t){o, S1, R[o->b], 0, 2}; } while (0)
    const int c = o->c;
    switch (o->code) {
    case OP_NOP: break;
    case OP_ADD: W(c, S1 + S2, 0); break;
    case OP_SUB: W(c, S1 - S2, 0); break;
    case OP_ADDK: W(c, R[c] + o->imm, 0); break;
    case OP_ADDSC: W(c, S1 + (S2 << o->sh), 0); break;
    case OP_SUBSC: W(c, S1 - (S2 << o->sh), 0); break;
    case OP_AND: W(c, S1 & S2, 0); break;
    case OP_ANDN: W(c, S1 & ~S2, 0); break;
    case OP_OR: W(c, S1 | S2, 0); break;
    case OP_XOR: W(c, S1 ^ S2, 0); break;
    case OP_NOT: W(c, ~S1, 0); break;
    case OP_NEG: W(c, -S1, 0); break;
    case OP_ABS: { s32 v = S1; W(c, v == (s32)0x80000000 ? 0x7fffffff : v < 0 ? -v : v, 0); break; }
    case OP_MV: W(c, S1, 0); break;
    case OP_MVK: W(c, o->imm, 0); break;
    case OP_MVKH: W(c, (o->imm & 0xffff0000) | (R[c] & 0xffff), 0); break;
    case OP_MVD: W(c, S1, 3); break;
    case OP_ZERO: W(c, 0, 0); break;
    case OP_ZEROP: W(c, 0, 0); W(c + 1, 0, 0); break;
    case OP_SHL: { u32 n = S2 & 63; W(c, n > 31 ? 0 : S1 << n, 0); break; }
    case OP_SHR: { u32 n = S2 & 63; W(c, (s32)S1 >> (n > 31 ? 31 : n), 0); break; }
    case OP_SHRU: { u32 n = S2 & 63; W(c, n > 31 ? 0 : S1 >> n, 0); break; }
    case OP_SHRUP: { u64 v = (((u64)R[o->a + 1] & 0xff) << 32) | R[o->a]; v >>= S2 & 63; W(c, v, 0); W(c + 1, (v >> 32) & 0xff, 0); break; }
    case OP_ADDURR: { u64 v = (u64)S1 + S2; W(c, v, 0); W(c + 1, (v >> 32) & 0xff, 0); break; }
    case OP_ADDURP: { u64 v = (u64)S1 + ((((u64)R[o->b + 1] & 0xff) << 32) | R[o->b]); W(c, v, 0); W(c + 1, (v >> 32) & 0xff, 0); break; }
    case OP_CMPLTUP: { u64 v = (((u64)R[o->b + 1] & 0xff) << 32) | R[o->b]; W(c, (u64)S1 < v, 0); break; }
    case OP_ROTL: { u32 n = S2 & 31, v = S1; W(c, n ? (v << n) | (v >> (32 - n)) : v, 1); break; }
    case OP_EXT: W(c, (s32)(R[o->a] << o->imm) >> o->imm2, 0); break;
    case OP_EXTU: W(c, (R[o->a] << o->imm) >> o->imm2, 0); break;
    case OP_SET: { u32 m = o->imm2 < o->imm ? 0 : (0xffffffffu << o->imm) & (0xffffffffu >> (31 - o->imm2)); W(c, R[o->a] | m, 0); break; }
    case OP_CLR: { u32 m = o->imm2 < o->imm ? 0 : (0xffffffffu << o->imm) & (0xffffffffu >> (31 - o->imm2)); W(c, R[o->a] & ~m, 0); break; }
    case OP_LMBD: { u32 v = S2; if (!(S1 & 1)) v = ~v; W(c, v ? __builtin_clz(v) : 32, 0); break; }
    case OP_NORM: { s32 v = S1; u32 x = v < 0 ? ~v : v; W(c, x ? __builtin_clz(x) - 1 : 31, 0); break; }
    case OP_PACK2: W(c, (S1 << 16) | (S2 & 0xffff), 0); break;
    case OP_PACKHL2: W(c, (S1 & 0xffff0000) | (S2 & 0xffff), 0); break;
    case OP_PACKL4: { u32 x = S1, y = S2; W(c, ((x >> 16 & 255) << 24) | ((x & 255) << 16) | ((y >> 16 & 255) << 8) | (y & 255), 0); break; }
    case OP_SUBC: { u32 x = S1, y = S2; W(c, x >= y ? ((x - y) << 1) + 1 : x << 1, 0); break; }
    case OP_CMPEQ: W(c, S1 == S2, 0); break;
    case OP_CMPGT: W(c, (s32)S1 > (s32)S2, 0); break;
    case OP_CMPLT: W(c, (s32)S1 < (s32)S2, 0); break;
    case OP_CMPGTU: W(c, S1 > S2, 0); break;
    case OP_CMPLTU: W(c, S1 < S2, 0); break;
    case OP_MPY: W(c, (s32)(s16)S1 * (s32)(s16)S2, 1); break;
    case OP_MPYSU: W(c, (s32)(s16)S1 * (s32)(u16)S2, 1); break;
    case OP_MPYUS: W(c, (s32)(u16)S1 * (s32)(s16)S2, 1); break;
    case OP_MPY32: W(c, S1 * S2, 3); break;
    case OP_MPYLI: { s64 v = (s64)(s16)S1 * (s64)(s32)S2; W(c, v, 3); W(c + 1, v >> 32, 3); break; }
    case OP_ABSSP: W(c, S1 & 0x7fffffff, 0); break;
    case OP_ADDSP: WF(c, F(S1) + F(S2), 3); break;
    case OP_SUBSP: WF(c, F(S1) - F(S2), 3); break;
    case OP_MPYSP: WF(c, F(S1) * F(S2), 3); break;
    case OP_CMPEQSP: W(c, F(S1) == F(S2), 0); break;
    case OP_CMPGTSP: W(c, F(S1) > F(S2), 0); break;
    case OP_CMPLTSP: W(c, F(S1) < F(S2), 0); break;
    case OP_RCPSP: WF(c, rcp8(F(S1)), 0); break;
    case OP_RSQRSP: { float x = F(S1); int e; double m = frexp(1.0 / sqrt((double)x), &e); WF(c, x == 0 ? INFINITY : (float)ldexp(nearbyint(m * 512) / 512, e), 0); break; }
    case OP_INTSP: WF(c, (float)(s32)S1, 3); break;
    case OP_INTSPU: WF(c, (float)(u32)S1, 3); break;
    case OP_SPTRUNC: W(c, sat(trunc((double)F(S1))), 3); break;
    case OP_SPINT: W(c, sat(nearbyint((double)F(S1))), 3); break;
    case OP_INTDP: WD(c, (double)(s32)S1, 4); break;
    case OP_SPDP: WD(c, (double)F(S1), 1); break;
    case OP_DPSP: WF(c, (float)D(R[o->a], R[o->a + 1]), 3); break;
    case OP_DPTRUNC: W(c, sat(trunc(D(R[o->a], R[o->a + 1]))), 3); break;
    case OP_ABSDP: W(c, R[o->a], 0); W(c + 1, R[o->a + 1] & 0x7fffffff, 1); break;
    case OP_RCPDP: WD(c, rcp8d(D(R[o->a], R[o->a + 1])), 1); break;
    case OP_ADDDP: case OP_SUBDP: case OP_CMPGTDP: case OP_CMPLTDP: case OP_MPYDP: case OP_MPYSPDP: DEFER(); break;
    case OP_LD: case OP_ST: {
        u32 off = o->c >= 0 ? R[o->c] << o->sh : (u32)o->imm, b = R[o->b], a = b;
        switch (o->mode) {
        case 0: a = b + off; break;
        case 1: a = b - off; break;
        case 2: a = b + off; W(o->b, a, 0); break;
        case 3: a = b - off; W(o->b, a, 0); break;
        case 4: W(o->b, b + off, 0); break;
        case 5: W(o->b, b - off, 0); break;
        }
        int sz = o->imm2 & 15; const int r = o->a;
        if (!(o->imm2 & 32) && (a & (sz - 1))) { badaddr = a; err_pc = o->addr; stop = STOP_BADMEM; break; }
        curpc = o->addr;
        if (o->code == OP_ST) {
            stq[nst].a = a; stq[nst].v0 = R[r]; stq[nst].v1 = sz == 8 ? R[r + 1] : 0; stq[nst++].sz = sz;
        } else if (sz == 8) { W(r, rd(a, 4), 4); W(r + 1, rd(a + 4, 4), 4); }
        else { u32 v = rd(a, sz); if (o->imm2 & 16) v = sz == 1 ? (u32)(s32)(s8)v : (u32)(s32)(s16)v; W(r, v, 4); }
        break; }
    case OP_B: branch(o->imm); break;
    case OP_BR: branch(R[o->a]); break;
    case OP_BIRP: branch(R[R_IRP]); R[R_CSR] = (R[R_CSR] & ~1u) | ((R[R_CSR] >> 1) & 1); break;
    case OP_BDEC: if ((s32)R[c] >= 0) { W(c, R[c] - 1, 0); branch(o->imm); } break;
    case OP_CALLP: W(c, o->imm2, 0); branch(o->imm); break;
    case OP_ADDKPC: W(c, o->imm, 0); break;
    case OP_MVCW:                                              /* to control register */
        if (c == R_ILC || c == R_RILC) W(c, S1, 3);
        else if (c == R_ICR) R[R_IFR] &= ~S1;
        else W(c, S1, 0);
        break;
    case OP_DINT: R[79] = R[R_CSR] & 1; R[R_CSR] &= ~1u; break;                  /* SGIE kept in R[79] */
    case OP_RINT: R[R_CSR] = (R[R_CSR] & ~1u) | (R[79] & 1); break;
    default: err_pc = o->addr; stop = STOP_NOOP;
    }
}

static void loop_idle(void) { lp.active = 0; lp.nit = 0; fetch_on = 1; }

/* Start (or restart) iterations: base is the first cycle of the new invocation. */
static void loop_begin(int reload) {
    lp.base = cyc + 1; lp.draining = 0; lp.reloading = reload; 
    u32 n = reload ? R[R_RILC] : R[R_ILC];
    if (lp.kind == 0) {
        if (n == 0) { lp.draining = 1; lp.drain0 = cyc + 1; if (reload) R[R_ILC] = 0; return; }
        R[R_ILC] = n - 1;
    } else if (reload) R[R_ILC] = n;
    lp.it[lp.nit++] = cyc + 1;
}

static void commit(void) {
    u32 s = cyc % QN;
    for (u32 i = 0; i < qn[s]; i++) {
        u32 r = q[s][i].r;
        if (lastw[r] == cyc + 1) { n_conflict++; conflict_pc = curpc; conflict_reg = r; }
        lastw[r] = cyc + 1; R[r] = q[s][i].v;
    }
    qn[s] = 0;
}

static void step(void) {
    R[R_TSCL] = (u32)cyc;                                              /* time stamp counter: writes don't matter */
    const u32 sl = cyc % QN;
    if (nopcnt && !lp.active && !dn[sl]) {                     /* plain NOP cycle */
        nopcnt--; if (qn[sl]) commit();
        cyc++;
        if (nbr && br[0].at == cyc) { pc = br[0].tgt; nopcnt = 0; nbr--; memmove(br, br + 1, nbr * sizeof br[0]); }
        return;
    }
    for (u32 i = 0; i < dn[sl]; i++) deferred(&dq[sl][i]);
    dn[sl] = 0;
    phist[cyc & 7] = lp.active ? ptrue(lp.pred, lp.predz) : 1;

    const pkt_t *p = 0; const op_t *po = 0; u32 umask = 0; int spl = 0, spk = 0, spr = 0; u32 lc = cyc - lp.start0;
    if (fetch_on) {
        if (nopcnt) nopcnt--;
        else {
            if (pc == MAGIC_RET) { stop = STOP_RET; return; }
            s32 k = (pc - L2B < L2S) ? pcidx[(pc - L2B) >> 1] : -1;
            if (k < 0) { err_pc = pc; stop = STOP_BADPC; return; }
            p = &pkts[k]; po = ops + p->first; cover[k]++; curpc = pc; pc = p->next; umask = p->unitmask;
        }
        if (lp.active && lp.loading) { if (lc >= MAXD) { stop = STOP_LOOP; return; } lp.n[lc] = 0; }
    }
    if (p) for (u32 i = 0; i < p->n; i++) {
        const op_t *o = po + i;
        switch (o->code) {
        case OP_NOP: if (o->imm - 1 > (s32)nopcnt) nopcnt = o->imm - 1; break;
        case OP_SPLOOP: spl = i + 1; break;
        case OP_SPKERNEL: spk = i + 1; break;
        case OP_SPMASK: break;
        case OP_SPMASKR: spr = 1; break;
        default:
            if (lp.active && lp.loading && !o->masked && o->code != OP_B) lp.b[lc][lp.n[lc]++] = o;
            else exec(o);
            if ((o->code == OP_B || o->code == OP_BR || o->code == OP_CALLP || o->code == OP_ADDKPC) && o->sh > nopcnt) nopcnt = o->sh;
        }
        if (o->delay > nopcnt) nopcnt = o->delay;             /* protected load */
    }
    if (lp.active)
        for (u32 i = 0; i < lp.nit; i++) {
            u64 x = cyc - lp.it[i];
            if (x < MAXD && (lp.loading ? x <= lc : x < lp.dynlen))
                for (u32 j = 0; j < lp.n[x]; j++) if (!(umask >> lp.b[x][j]->unit & 1)) exec(lp.b[x][j]);
        }

    /* loop control, evaluated with register values visible during this cycle */
    if (lp.active) {
        if (spk) {
            lp.loading = 0; lp.dynlen = lc + 1; lp.delay = po[spk - 1].imm * lp.ii + po[spk - 1].imm2;
            lp.lastb = lp.base + ((lp.dynlen + lp.ii - 1) / lp.ii) * lp.ii - 1; fetch_on = 0;
        }
        u32 rel = cyc - lp.base;                                /* cycle within this invocation */
        if (cyc >= lp.base && rel % lp.ii == lp.ii - 1 && !lp.draining) {
            int term;
            if (lp.kind == 2) term = rel >= 3 && !phist[(cyc - 3) & 7];
            else if (lp.kind == 1 && rel < 3) term = 0;
            else term = R[R_ILC] == 0;
            if (term && lp.kind == 2) { if (lp.loading) { err_pc = curpc; stop = STOP_LOOP; } loop_idle(); }
            else if (term) { lp.draining = 1; lp.drain0 = cyc + 1; lp.reload_ok = lp.pred >= 0 && phist[(cyc - 4) & 7]; }
            else {
                if (lp.kind == 0 || (lp.kind == 1 && rel >= 3)) R[R_ILC]--;
                if (lp.nit >= 64) { stop = STOP_LOOP; return; }
                lp.it[lp.nit++] = cyc + 1;
            }
        }
        if (lp.active) {                                        /* retire finished iterations */
            if (!lp.loading) {
                u32 w = 0;
                for (u32 i = 0; i < lp.nit; i++) if (cyc + 1 - lp.it[i] < lp.dynlen) lp.it[w++] = lp.it[i];
                lp.nit = w;
                if (lp.reloading && fetch_on && cyc + 1 - lp.base >= lp.dynlen) fetch_on = 0;
            }
            if (spr && lp.reload_ok) { loop_begin(1); lp.lastb = lp.base + ((lp.dynlen + lp.ii - 1) / lp.ii) * lp.ii - 1; lp.reload_ok = 0; }
            else if (lp.draining && !lp.loading && cyc >= lp.lastb) {
                if (cyc + 1 >= lp.drain0 + lp.delay) { fetch_on = 1; if (lp.reloading) lp.reloading = 0; }
                if (!lp.nit && !lp.reload_ok) loop_idle();
                else if (!lp.nit) fetch_on = 1;
            }
        }
    }
    if (spl) {
        const op_t *o = po + spl - 1;
        lp.active = lp.loading = 1; lp.kind = o->mode; lp.ii = o->imm; lp.pred = o->pred; lp.predz = o->predz;
        lp.nit = 0; lp.reload_ok = 0; lp.start0 = cyc + 1; lp.dynlen = 0;
        phist[0] = phist[1] = phist[2] = phist[3] = phist[4] = phist[5] = phist[6] = phist[7] = 1;
        loop_begin(0);
    }
    for (u32 i = 0; i < nst; i++) { wr(stq[i].a, stq[i].v0, stq[i].sz == 8 ? 4 : stq[i].sz); if (stq[i].sz == 8) wr(stq[i].a + 4, stq[i].v1, 4); }
    nst = 0;
    commit();
    cyc++;
    if (nbr && br[0].at == cyc) {
        pc = br[0].tgt; nopcnt = 0; nbr--; memmove(br, br + 1, nbr * sizeof br[0]);
        if (lp.active) { if (lp.reloading) fetch_on = 0; else loop_idle(); }
    }
}

static int take_irq(void) {
    u32 en = irq_pending & R[R_IER] & 0xfff0;
    if (!en || !(R[R_CSR] & 1) || lp.active || nbr || nopcnt) return 0;
    for (int i = 0; i < QN; i++) { u32 s = cyc % QN; for (u32 k = 0; k < dn[s]; k++) deferred(&dq[s][k]); dn[s] = 0; commit(); cyc++; }
    int n = __builtin_ctz(en); irq_pending &= ~(1u << n); n_irq++;
    R[R_IRP] = pc; R[R_CSR] = (R[R_CSR] & ~3u) | 2;
    pc = (R[R_ISTP] & 0xfffffc00) + 32 * n;
    return 1;
}

int run(u64 maxcyc) {
    _MM_SET_FLUSH_ZERO_MODE(_MM_FLUSH_ZERO_ON); _MM_SET_DENORMALS_ZERO_MODE(_MM_DENORMALS_ZERO_ON);
    u64 end = cyc + maxcyc; stop = 99; int first = 1;
    while (stop == 99 && cyc < end) {
        if (irq_pending) take_irq();
        if (!first && !nopcnt && fetch_on && pc - L2B < L2S && bpmap[(pc - L2B) >> 1]) { stop = STOP_BP; break; }
        first = 0; step();
    }
    _MM_SET_FLUSH_ZERO_MODE(_MM_FLUSH_ZERO_OFF); _MM_SET_DENORMALS_ZERO_MODE(_MM_DENORMALS_ZERO_OFF);
    return stop == 99 ? STOP_LIMIT : stop;
}
void init(const op_t *o, const pkt_t *p, s32 *idx, u32 *cov, u8 *bp) { ops = o; pkts = p; pcidx = idx; cover = cov; bpmap = bp; }
void reset_pipe(void) { memset(qn, 0, sizeof qn); memset(dn, 0, sizeof dn); nst = nbr = nopcnt = 0; lp.active = 0; lp.nit = 0; fetch_on = 1; memset(lastw, 0, sizeof lastw); }
/* anything still in the pipeline?  (writes, deferred reads, branches, NOP cycles, a loop) */
int inflight(void) { u32 n = nbr + nopcnt + lp.active; for (int i = 0; i < QN; i++) n += qn[i] + dn[i]; return n; }
/* complete every pending register write (used after a call returns) */
void drain(void) { for (int i = 0; i < QN; i++) { u32 s = cyc % QN; for (u32 k = 0; k < dn[s]; k++) deferred(&dq[s][k]); dn[s] = 0; commit(); cyc++; } }

#include "board.c"
