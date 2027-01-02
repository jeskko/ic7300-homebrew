/* DMR receiver, see dmr.h. The air interface is ETSI TS 102 361-1; the codes are written from their definitions. MIT. */
#include "dmr.h"
#include <math.h>
#include <string.h>

#pragma GCC optimize("O2")                          /* the radio's apps are built for size, with every library call a real one */
#define fabsf __builtin_fabsf

#define PI 3.14159265358979f
#define SPS 5                                       /* samples per symbol at 24 kHz */
#define RATE 24000.0f
#define HALF (DMR_CHAN_TAPS / 2)
#define RRC_LEN (DMR_RRC_TAPS + 1)                  /* a multiple of 4; the first weight is 0 */
#define F(d, t) ((d)->f[(t) & (DMR_RING - 1)])

/* sync patterns as symbols: 1 = +3, 0 = -3, first symbol in bit 23. Voice and data patterns are each other's opposite. */
static uint32_t pattern[4];

static uint32_t to_symbols(uint32_t hi, uint32_t lo)            /* 48 bits -> 24 signs */
{
    uint32_t r = 0;
    for (int i = 0; i < 24; i++) {
        uint32_t w = i < 12 ? hi : lo;
        r = r << 1 | !(w >> (23 - 2 * (i % 12)) & 1);           /* the first bit of 01 / 11 is the sign */
    }
    return r;
}

void dmr_init(struct dmr *d)
{
    memset(d, 0, sizeof *d);
    d->colour = -1;
    d->source_type = -1;
    pattern[0] = to_symbols(0x755FD7, 0xDF75F7);                /* repeater, voice */
    pattern[1] = to_symbols(0x7F7D5D, 0xD57DFD);                /* handheld, voice */
    pattern[2] = to_symbols(0x5D577F, 0x7757FF);                /* direct mode, slot 1, voice */
    pattern[3] = to_symbols(0x7DFFD5, 0xF55D5F);                /* direct mode, slot 2, voice */
    float s = 0, h;
    for (int i = 0; i < DMR_CHAN_TAPS; i++) {                   /* channel filter: +-7 kHz at 48 kHz, Hamming */
        float t = i - (DMR_CHAN_TAPS - 1) / 2.0f, w = 2 * PI * 7000 / 48000;
        h = sinf(w * t) / t * (0.54f - 0.46f * cosf(2 * PI * i / (DMR_CHAN_TAPS - 1)));
        (i & 1 ? d->chan_q : d->chan_i)[i / 2] = h;
        s += h;
    }
    for (int i = 0; i < HALF; i++) {
        d->chan_i[i] /= s;
        d->chan_q[i] /= s;
    }
    s = 0;
    for (int i = 0; i < DMR_RRC_TAPS; i++) {                    /* root raised cosine, roll-off 0.2 */
        float u = (i - DMR_RRC_TAPS / 2) / (float)SPS, a = 0.2f, q = 4 * a * u;
        if (i == DMR_RRC_TAPS / 2)
            h = 1 - a + 4 * a / PI;
        else if (fabsf(fabsf(q) - 1) < 1e-4f)
            h = a / sqrtf(2) * ((1 + 2 / PI) * sinf(PI / 4 / a) + (1 - 2 / PI) * cosf(PI / 4 / a));
        else
            h = (sinf(PI * u * (1 - a)) + q * cosf(PI * u * (1 + a))) / (PI * u * (1 - q * q));
        d->rrc[i + 1] = h;
        s += h;
    }
    for (int i = 0; i < RRC_LEN; i++)
        d->rrc[i] /= s;
}

/* ---- codes ---------------------------------------------------------------------------------------------------- */

static unsigned ones(uint32_t v)
{
    v -= v >> 1 & 0x55555555;
    v = (v & 0x33333333) + (v >> 2 & 0x33333333);
    return ((v + (v >> 4)) & 0x0f0f0f0f) * 0x01010101u >> 24;
}

static uint32_t get(const uint8_t *b, unsigned at, unsigned n)  /* n bits, one per byte, first = highest */
{
    uint32_t v = 0;
    while (n--)
        v = v << 1 | b[at++];
    return v;
}

static uint32_t cyclic(uint32_t data, int bits, int parity, uint32_t g)     /* code word, then an even parity bit */
{
    uint32_t r = data << parity;
    for (int i = bits + parity - 1; i >= parity; i--)
        if (r >> i & 1)
            r ^= g << (i - parity);
    uint32_t w = data << parity | r;
    return w << 1 | (ones(w) & 1);
}

/* the nearest code word of a short code: -> data, or -1 when more than max bits are wrong */
static int nearest(uint32_t got, int bits, int parity, uint32_t g, unsigned max)
{
    int best = -1;
    unsigned least = max + 1;
    for (uint32_t v = 0; v < 1u << bits; v++) {
        unsigned e = ones(got ^ cyclic(v, bits, parity, g));
        if (e < least) {
            least = e;
            best = (int)v;
        }
    }
    return best;
}

/* Hamming codes over single bits with a step: (15,11) and (13,9) of the block code, (16,11) of the embedded LC */
static int hamming(uint8_t *b, int step, int n)
{
    static const uint8_t col15[15] = { 9, 13, 15, 14, 7, 10, 5, 11, 12, 6, 3, 8, 4, 2, 1 };
    static const uint8_t col13[13] = { 15, 14, 7, 10, 5, 11, 12, 6, 3, 8, 4, 2, 1 };
    const uint8_t *col = n == 13 ? col13 : col15;
    unsigned s = 0;
    int m = n == 13 ? 13 : 15;
    for (int i = 0; i < m; i++)
        if (b[i * step])
            s ^= col[i];
    if (!s)
        return 0;
    for (int i = 0; i < m; i++)
        if (col[i] == s) {
            b[i * step] ^= 1;
            return 1;
        }
    return -1;
}

/* block product turbo code (196,96): 98 + 98 bits of a data burst -> 96 bits */
static int bptc(const uint8_t *u, uint8_t *out)
{
    uint8_t m[196];
    for (int a = 0; a < 196; a++) {
        int k = a * 181 % 196;
        m[a] = u[k < 98 ? k : k + 68];
    }
    uint8_t *t = m + 1;                                         /* 13 rows of 15 */
    int bad = 1;
    for (int pass = 0; pass < 5 && bad; pass++) {
        bad = 0;
        for (int c = 0; c < 15; c++)
            bad |= hamming(t + c, 15, 13);
        for (int r = 0; r < 9; r++)
            bad |= hamming(t + 15 * r, 1, 15);
    }
    int n = 0;
    for (int r = 0; r < 9; r++)
        for (int c = r ? 0 : 3; c < 11; c++)
            out[n++] = t[15 * r + c];
    return bad ? -1 : 0;
}

static uint8_t gmul(uint8_t a, uint8_t b)
{
    uint8_t r = 0;
    for (; b; b >>= 1) {
        if (b & 1)
            r ^= a;
        a = (uint8_t)(a << 1 ^ (a & 0x80 ? 0x1d : 0));
    }
    return r;
}

static int rs129(const uint8_t *w)                              /* 12 bytes, mask taken off: 1 = right */
{
    uint8_t p[3] = { 0, 0, 0 };
    for (int i = 0; i < 9; i++) {
        uint8_t k = w[i] ^ p[2];
        p[2] = p[1] ^ gmul(k, 0x0e);
        p[1] = p[0] ^ gmul(k, 0x38);
        p[0] = gmul(k, 0x40);
    }
    return p[2] == w[9] && p[1] == w[10] && p[0] == w[11];
}

/* ---- bursts --------------------------------------------------------------------------------------------------- */

static void link_control(struct dmr_slot *s, const uint8_t *w)
{
    unsigned op = w[0] & 0x3f;
    if (w[0] & 0x80 || (op != 0 && op != 3))                    /* protected, or not a voice call (talker alias, GPS) */
        return;
    s->group = op == 0;
    s->encrypted = w[2] >> 6 & 1;
    s->target = (uint32_t)w[3] << 16 | w[4] << 8 | w[5];
    s->source = (uint32_t)w[6] << 16 | w[7] << 8 | w[8];
    s->lc_ok = 1;
    s->clear = !s->encrypted;
}

/* the demodulated signal at t + frac, -1 < frac < 1: a cubic through four samples */
static float at_time(struct dmr *d, uint32_t t, float x)
{
    if (x < 0) {
        t--;
        x += 1;
    }
    float a = F(d, t - 1), b = F(d, t), c = F(d, t + 1), e = F(d, t + 2);
    return b + 0.5f * x * (c - a + x * (2 * a - 5 * b + 4 * c - e + x * (3 * (b - c) + e - a)));
}

/* 132 symbols of a burst and 12 before it as bits; at = the first symbol of the sync, 24 kHz */
static void slice(struct dmr *d, uint32_t at, float frac, float mid, float step, uint8_t *b)
{
    for (int i = 0; i < 144; i++) {
        float v = at_time(d, at + (uint32_t)((i - 66) * SPS), frac) - mid;
        *b++ = v < 0;
        *b++ = v > 2 * step || v < -2 * step;
    }
}

static void embedded(struct dmr *d, struct dmr_slot *s, const uint8_t *u)
{
    int e = nearest(get(u, 108, 8) << 8 | get(u, 148, 8), 7, 8, 0x139, 2);  /* colour code 4, privacy 1, position 2 */
    if (e < 0) {
        s->emb_have = 0;
        s->bad++;
        return;
    }
    d->colour = (int16_t)(e >> 3);
    if (e >> 2 & 1)
        s->encrypted = 1;
    else if (!s->lc_ok)
        s->encrypted = 0;                                       /* joined in the middle of a call */
    s->clear = !s->encrypted;
    int lcss = e & 3;                                           /* 1 first, 3 middle, 2 last, 0 single */
    if (lcss == 1)
        s->emb_have = 0;
    if (lcss == 0 || s->emb_have > 3)
        return;
    for (int i = 0; i < 4; i++)
        s->emb[s->emb_have][i] = (uint8_t)get(u, 116 + 8 * i, 8);
    s->emb_have++;
    if (lcss != 2 || s->emb_have != 4)
        return;
    uint8_t m[128], w[9];                                       /* 8 rows of 16, sent column by column */
    for (int i = 0; i < 128; i++)
        m[i / 8 + i % 8 * 16] = s->emb[i / 32][i % 32 / 8] >> (7 - i % 8) & 1;
    int bad = 0;
    for (int r = 0; r < 7; r++) {
        /* (16,11,4) = the (15,11) code and a parity bit; the column check below catches what it gets wrong */
        if (hamming(m + 16 * r, 1, 15) < 0)
            bad = 1;
    }
    for (int c = 0; c < 16; c++) {
        unsigned p = 0;
        for (int r = 0; r < 8; r++)
            p ^= m[16 * r + c];
        if (p && c < 11)
            bad = 1;
    }
    uint8_t v[77];
    int n = 0;
    for (int r = 0; r < 7; r++)
        for (int c = 0; c < (r < 2 ? 11 : 10); c++)
            v[n++] = m[16 * r + c];
    unsigned cs = 0, sum = 0;
    for (int r = 2; r < 7; r++)
        cs = cs << 1 | m[16 * r + 10];
    for (int i = 0; i < 9; i++) {
        w[i] = (uint8_t)get(v, 8 * i, 8);
        sum += w[i];
    }
    if (bad || sum % 31 != cs) {
        s->emb_bad++;
        return;
    }
    s->emb_ok++;
    link_control(s, w);
}

static void burst(struct dmr *d, uint32_t at, float frac, float mid, float step, int voice, int kind, int follow)
{
    uint8_t b[288];
    slice(d, at, frac, mid, step, b);
    const uint8_t *u = b + 24;                                  /* the burst's 264 bits; before it the CACH */
    int n = kind >= 2 ? kind - 2 : kind == 1 ? 0 : b[4];        /* slot: from the CACH, as bit 1 of its TACT */
    struct dmr_slot *s = &d->slot[n];
    s->bursts++;
    s->last = d->time;
#ifdef DMR_SEEN                                             /* a test program wants every burst: ../../dmr-tx/test/bursts.c */
    DMR_SEEN(s, n, u, voice, follow);
#endif
    if (voice) {
        s->state = DMR_VOICE;
        memcpy(s->sound, u, 108);
        memcpy(s->sound + 108, u + 156, 108);
        s->voice++;
        if (follow) {
            embedded(d, s, u);
        } else {                                                /* burst A: B-F follow every 60 ms without a sync */
            d->vf[n].at = at + 1440;
            d->vf[n].frac = frac;
            d->vf[n].mid = mid;
            d->vf[n].step = step;
            d->vf[n].left = 5;
            s->emb_have = 0;
        }
        return;
    }
    d->vf[n].left = 0;
    int t = nearest(get(u, 98, 10) << 10 | get(u, 156, 10), 8, 11, 0xC75, 3);
    if (t < 0) {
        d->slot_type_bad++;
        s->bad++;
        return;
    }
    d->colour = (int16_t)(t >> 4);
    t &= 15;
    if (t == 1 || t == 2) {
        uint8_t v[96], w[12];
        int bad = bptc(u, v);
        for (int i = 0; i < 12; i++)
            w[i] = (uint8_t)get(v, 8 * i, 8);
        for (int i = 9; i < 12; i++)
            w[i] ^= t == 1 ? 0x96 : 0x99;
        if (t == 1)
            s->headers++;
        else
            s->terminators++;
        s->state = t == 1 ? DMR_VOICE_HEADER : DMR_END;
        s->clear = 0;
        if (bad || !rs129(w))
            s->bad++;
        else
            link_control(s, w);
    } else if (t == 3) {
        s->csbk++;
        s->state = DMR_CSBK;
    } else if (t == 9) {
        s->idle++;
        s->state = DMR_IDLE;
        s->lc_ok = s->clear = 0;
    } else {
        s->data++;
        s->state = DMR_DATA;
    }
}

/* The sums of a[i] * b[i]; n a multiple of 4. The histories are kept twice in a row, so that b never wraps. */
#ifdef __arm__
#include <arm_neon.h>
__attribute__((target("fpu=neon"), optimize("O2")))
static float dot(const float *a, const float *b, unsigned n)
{
    float32x4_t s = vdupq_n_f32(0), t = s;                      /* two sums: each step needs the one before it finished */
    for (; n >= 8; n -= 8, a += 8, b += 8) {
        s = vmlaq_f32(s, vld1q_f32(a), vld1q_f32(b));
        t = vmlaq_f32(t, vld1q_f32(a + 4), vld1q_f32(b + 4));
    }
    if (n)
        s = vmlaq_f32(s, vld1q_f32(a), vld1q_f32(b));
    s = vaddq_f32(s, t);
    float32x2_t h = vadd_f32(vget_low_f32(s), vget_high_f32(s));
    return vget_lane_f32(vpadd_f32(h, h), 0);
}
#else
static float dot(const float *a, const float *b, unsigned n)
{
    float s = 0;
    for (unsigned i = 0; i < n; i++)
        s += a[i] * b[i];
    return s;
}
#endif

/* ---- samples --------------------------------------------------------------------------------------------------- */

/* the sync that ends at sample t: normalized correlation -1..1 with the best pattern */
static float correlate(struct dmr *d, uint32_t t, int *kind, float *mean, float *gain)
{
    float v[24], s = 0, q = 0;
    for (int i = 0; i < 24; i++) {
        v[i] = F(d, t - (uint32_t)((23 - i) * SPS));
        s += v[i];
        q += v[i] * v[i];
    }
    float var = q - s * s / 24, best = 0;
    if (var < 1.0f)
        return 0;
    for (int k = 0; k < 4; k++) {
        float c = 0;
        int plus = (int)ones(pattern[k]), sum = 2 * plus - 24;
        for (int i = 0; i < 24; i++)
            c += pattern[k] >> (23 - i) & 1 ? v[i] : -v[i];
        c -= s * sum / 24;
        float norm = 24 - sum * sum / 24.0f, r = c / sqrtf(var * norm);
        if (fabsf(r) > fabsf(best)) {
            best = r;
            *kind = k;
            *gain = fabsf(c) / norm;                            /* Hz per "3" */
            *mean = (s - (r < 0 ? -1 : 1) * *gain * sum) / 24;
        }
    }
    return best;
}

static float angle(float y, float x)                            /* atan2f to 0.0003 rad = 1 Hz */
{
    float ax = fabsf(x), ay = fabsf(y), most = ax > ay ? ax : ay;
    if (most <= 0)
        return 0;
    float a = (ax > ay ? ay : ax) / most, s = a * a;
    float r = ((-0.0464964749f * s + 0.15931422f) * s - 0.327622764f) * s * a + a;
    if (ay > ax)
        r = PI / 2 - r;
    if (x < 0)
        r = PI - r;
    return y < 0 ? -r : r;
}

static void sample(struct dmr *d, float hz)
{
    uint32_t t = d->time;
    d->raw[d->rp] = d->raw[d->rp + RRC_LEN] = hz;
    d->rp = d->rp + 1 == RRC_LEN ? 0 : d->rp + 1;
    float y = dot(d->rrc, d->raw + d->rp, RRC_LEN);
    F(d, t) = y;
    d->time = t + 1;
    if (t < 1000)
        return;

    /* first a cheap look at the signs of the last 24 symbols: at most 4 wrong, of a pattern or of its opposite */
    uint32_t *g = &d->signs[t % SPS];
    *g = (*g << 1 | (y > 0)) & 0xffffff;
    int kind = 0, close = 0;
    for (int k = 0; k < 4; k++) {
        unsigned n = ones(*g ^ pattern[k]);
        close |= n <= 4 || n >= 20;
    }
    float mean = 0, gain = 0, c = close ? correlate(d, t, &kind, &mean, &gain) : 0;
    d->c2 = d->c1;
    d->c1 = d->c0;
    d->c0 = c;
    float a1 = fabsf(d->c1), a0 = fabsf(c), a2 = fabsf(d->c2);
    if (a1 > 0.9f && a1 >= a0 && a1 > a2 && (int32_t)(t - d->hold) > 0) {       /* a peak one sample ago */
        a0 = fabsf(correlate(d, t, &kind, &mean, &gain));
        a2 = fabsf(correlate(d, t - 2, &kind, &mean, &gain));
        c = correlate(d, t - 1, &kind, &mean, &gain);
        float den = a0 - 2 * a1 + a2, frac = den < 0 ? 0.5f * (a2 - a0) / den : 0;
        int voice = c > 0;
        float step = gain / 3;                                  /* Hz per unit, symbols are +-1, +-3 */
        d->hold = t + 300;
        for (unsigned i = 0; i < 4; i++)
            if (!d->pend[i].used) {
                d->pend[i].at = t - 1 - 23 * SPS;
                d->pend[i].frac = frac;
                d->pend[i].mid = mean;
                d->pend[i].step = step;
                d->pend[i].kind = (uint8_t)kind;
                d->pend[i].type = (uint8_t)voice;
                d->pend[i].used = 1;
                break;
            }
        d->syncs++;
        d->sync_at = t - 1 - 23 * SPS;
        d->sync_frac = frac;
        d->source_type = (int8_t)kind;
        d->offset_hz = mean;
        d->deviation_hz = gain;
    }
    /* a burst ends 78 symbols after the start of its sync; two more samples for the interpolation */
    for (unsigned i = 0; i < 4; i++)
        if (d->pend[i].used && (int32_t)(t - d->pend[i].at) >= 78 * SPS + 3) {
            d->pend[i].used = 0;
            float e = 0, m = d->pend[i].mid, step = d->pend[i].step;
            for (int k = 0; k < 24; k++) {
                float v = at_time(d, d->pend[i].at + (uint32_t)(k * SPS), d->pend[i].frac) - m;
                v = fabsf(v) - 3 * step;
                e += v * v;
            }
            e = sqrtf(e / 24) / step;
            d->symbol_error = d->symbol_error == 0 ? e : d->symbol_error + (e - d->symbol_error) / 16;
            burst(d, d->pend[i].at, d->pend[i].frac, d->pend[i].mid, d->pend[i].step, d->pend[i].type, d->pend[i].kind, 0);
        }
    for (unsigned i = 0; i < 2; i++)
        if (d->vf[i].left && (int32_t)(t - d->vf[i].at) >= 78 * SPS + 3) {
            uint32_t at = d->vf[i].at;
            d->vf[i].left--;
            d->vf[i].at = at + 1440;
            burst(d, at, d->vf[i].frac, d->vf[i].mid, d->vf[i].step, 1, d->source_type, 1);
        }
}

void dmr_feed(struct dmr *d, const int16_t *x, unsigned stride, unsigned n)
{
    for (; n >= 2; n -= 2, x += 2 * stride) {
        /* times exp(-j pi/2 k): 12 kHz -> 0; two samples in, one out */
        float s0 = x[0], s1 = x[stride];
        if (d->phase)
            s0 = -s0, s1 = -s1;
        d->phase ^= 1;
        unsigned p = d->zp;
        d->zi[p] = d->zi[p + HALF] = s0;                        /* 1, -j, -1, j: the even taps see only I, the odd ones only Q */
        d->zq[p] = d->zq[p + HALF] = -s1;
        d->zp = p = (p + 1) % HALF;
        float i = dot(d->chan_i, d->zi + p, HALF), q = dot(d->chan_q, d->zq + p, HALF);
        float re = i * d->pi + q * d->pq, im = q * d->pi - i * d->pq;
        d->pi = i;
        d->pq = q;
        sample(d, angle(im, re) * (RATE / 2 / PI));
    }
}
