/* See tx.h. The codes are written from their definitions in ETSI TS 102 361-1. MIT. */
#include "tx.h"
#include <math.h>
#include <string.h>

#define PI 3.14159265358979f

/* ---- codes ---------------------------------------------------------------------------------------------------- */

static uint8_t *put(uint8_t *b, uint32_t v, int n)
{
    while (n--)
        *b++ = v >> n & 1;
    return b;
}

/* n data bits and the remainder of a cyclic code of `parity` bits */
static uint32_t cyclic(uint32_t data, int n, int parity, uint32_t g)
{
    uint32_t r = data << parity;
    for (int i = n + parity - 1; i >= parity; i--)
        if (r >> i & 1)
            r ^= g << (i - parity);
    return data << parity | r;
}

static uint32_t even(uint32_t w) { return w << 1 | (uint32_t)__builtin_parity(w); }

/* Hamming code with distance 3: n bits, `step` apart, of them 4 parity bits at the end */
static void hamming(uint8_t *b, int step, int n)
{
    static const uint8_t col[11] = { 9, 13, 15, 14, 7, 10, 5, 11, 12, 6, 3 };
    unsigned s = 0;
    int k = n - 4;
    for (int i = 0; i < k; i++)
        if (b[i * step])
            s ^= col[i + 11 - k];
    for (int i = 0; i < 4; i++)
        b[(k + i) * step] = s >> (3 - i) & 1;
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

/* 12 bytes -> 196 bits: product code, 13 rows of 15, and interleaving */
static void product(const uint8_t *bytes, uint8_t *out)
{
    uint8_t m[196], data[99] = { 0 };
    for (int i = 0; i < 12; i++)
        put(data + 3 + 8 * i, bytes[i], 8);
    m[0] = 0;
    uint8_t *w = m + 1;
    for (int r = 0; r < 9; r++) {
        memcpy(w + 15 * r, data + 11 * r, 11);
        hamming(w + 15 * r, 1, 15);
    }
    for (int c = 0; c < 15; c++)
        hamming(w + c, 15, 13);
    for (int i = 0; i < 196; i++)
        out[i * 181 % 196] = m[i];
}

/* link control and its 3 Reed-Solomon bytes */
static void full(const uint8_t *lc, uint8_t mask, uint8_t *out)
{
    uint8_t p[3] = { 0, 0, 0 }, w[12];
    for (int i = 0; i < 9; i++) {
        uint8_t k = lc[i] ^ p[2];
        p[2] = p[1] ^ gmul(k, 0x0e);
        p[1] = p[0] ^ gmul(k, 0x38);
        p[0] = gmul(k, 0x40);
    }
    memcpy(w, lc, 9);
    for (int i = 0; i < 3; i++)
        w[9 + i] = p[2 - i] ^ mask;
    product(w, out);
}

static void pieces(const uint8_t *lc, uint8_t out[4][32])
{
    uint8_t data[72], m[8][16];
    unsigned sum = 0, n = 0;
    for (int i = 0; i < 9; i++) {
        put(data + 8 * i, lc[i], 8);
        sum += lc[i];
    }
    sum %= 31;
    for (int r = 0; r < 7; r++) {
        int k = r < 2 ? 11 : 10;
        memcpy(m[r], data + n, (unsigned)k);
        n += (unsigned)k;
        if (r >= 2)
            m[r][10] = sum >> (6 - r) & 1;
        hamming(m[r], 1, 15);
        m[r][15] = 0;
        for (int c = 0; c < 15; c++)
            m[r][15] ^= m[r][c];
    }
    for (int c = 0; c < 16; c++) {
        m[7][c] = 0;
        for (int r = 0; r < 7; r++)
            m[7][c] ^= m[r][c];
    }
    for (int i = 0; i < 128; i++)
        out[i / 32][i % 32] = m[i % 8][i / 8];
}

/* ---- bursts --------------------------------------------------------------------------------------------------- */

static void sync(const struct tx *t, int data, uint8_t *b)
{
    static const uint32_t word[4][2] = { { 0x755FD7, 0xDF75F7 }, { 0x7F7D5D, 0xD57DFD }, { 0x5D577F, 0x7757FF }, { 0x7DFFD5, 0xF55D5F } };
    for (int i = 0; i < 2; i++)                                 /* data syncs are the voice ones with every symbol's sign changed */
        put(b + 24 * i, word[t->call.from & 3][i] ^ (data ? 0xAAAAAA : 0), 24);
}

static void data_burst(const struct tx *t, unsigned kind, const uint8_t *info, uint8_t *b)
{
    uint8_t type[20];
    put(type, even(cyclic(t->call.colour << 4 | kind, 8, 11, 0xC75)), 20);
    memcpy(b, info, 98);
    memcpy(b + 98, type, 10);
    sync(t, 1, b + 108);
    memcpy(b + 156, type + 10, 10);
    memcpy(b + 166, info + 98, 98);
}

void tx_start(struct tx *t, const struct tx_call *c)
{
    uint8_t lc[9] = { c->group ? 0 : 3, 0, 0, (uint8_t)(c->target >> 16), (uint8_t)(c->target >> 8), (uint8_t)c->target,
                      (uint8_t)(c->source >> 16), (uint8_t)(c->source >> 8), (uint8_t)c->source };
    t->call = *c;
    t->at = 0;
    full(lc, 0x96, t->head);
    full(lc, 0x99, t->end);
    pieces(lc, t->piece);
}

void tx_header(struct tx *t, uint8_t *b) { t->at = 0; data_burst(t, 1, t->head, b); }
void tx_end(struct tx *t, uint8_t *b) { data_burst(t, 2, t->end, b); }

void tx_idle(struct tx *t, uint8_t *b)
{
    static const uint8_t fill[12] = { 0xFF, 0x83, 0xDF, 0x17, 0x32, 0x09, 0x4E, 0xD1, 0xE7, 0xCD, 0x8A, 0x91 };
    uint8_t info[196];
    product(fill, info);
    data_burst(t, 9, info, b);
}

void tx_voice(struct tx *t, const uint8_t *sound, uint8_t *b)
{
    static const uint8_t place[6] = { 0, 1, 3, 3, 2, 0 };       /* first, middle, middle, last piece; F carries nothing */
    memcpy(b, sound, 108);
    memcpy(b + 156, sound + 108, 108);
    if (t->at == 0) {
        sync(t, 0, b + 108);
    } else {
        uint8_t e[16];
        put(e, even(cyclic(t->call.colour << 3 | place[t->at], 7, 8, 0x139)), 16);
        memcpy(b + 108, e, 8);
        if (t->at < 5)
            memcpy(b + 116, t->piece[t->at - 1], 32);
        else
            memset(b + 116, 0, 32);
        memcpy(b + 148, e + 8, 8);
    }
    t->at = (uint8_t)((t->at + 1) % 6);
}

void tx_speech(const uint8_t *d, uint8_t *out)
{
    uint8_t c[72];
    uint32_t a = 0, b = 0, mask = 0;
    for (int i = 0; i < 12; i++) {
        a = a << 1 | d[i];
        b = b << 1 | d[12 + i];
    }
    uint32_t p = a << 4;                                        /* the second word is scrambled with a sequence made from the first */
    for (int i = 0; i < 23; i++) {
        p = (173 * p + 13849) & 0xffff;
        mask = mask << 1 | p >> 15;
    }
    put(c, even(cyclic(a, 12, 11, 0xC75)), 24);
    put(c + 24, cyclic(b, 12, 11, 0xC75) ^ mask, 23);
    memcpy(c + 47, d + 24, 25);
    for (int i = 0; i < 72; i++)                                /* in four interleaved rows of 18 */
        out[i] = c[i / 4 + 18 * (i % 4)];
}

int tx_balance(const struct tx *t, uint8_t speech[3][49], const uint8_t *quiet, int centre, int width)
{
    static const uint8_t fine[7] = { 36, 40, 43, 44, 45, 46, 48 };      /* last bits of the loudness and of the five for the spectrum */
    struct tx next = *t;
    uint8_t sound[216], b[TX_BITS], may[3][49] = { { 0 } };
    int8_t s[TX_SYMBOLS];
    int off = -centre, changed = 0;
    for (int k = 0; k < 3; k++) {
        tx_speech(speech[k], sound + 72 * k);
        if (quiet[k] == 2)
            continue;                                                   /* a tone: every bit counts */
        if (quiet[k])
            memset(may[k] + 24, 1, 11), memset(may[k] + 40, 1, 9);      /* the spectrum, as far as it isn't protected: one bit, one symbol */
        else
            for (int i = 0; i < 7; i++)
                may[k][fine[i]] = 1;
    }
    tx_voice(&next, sound, b);
    tx_symbols(b, TX_BITS, s);
    for (int i = 0; i < TX_SYMBOLS; i++)
        off += s[i];
    while (off > width || off < -width) {
        int best = 0, frame = 0, bit = 0, was = off < 0 ? -off : off, at = 0, to = 0;
        for (int k = 0; k < 3; k++)
            for (int i = 24; i < 49; i++) {
                if (!may[k][i])
                    continue;
                int c = i + 23, p = 72 * k + c / 18 + 4 * (c % 18);     /* as tx_speech puts it */
                p += p < 108 ? 0 : 48;                                  /* the sync is in the middle */
                int v = s[p / 2], w = p & 1 ? (v > 0 ? 4 - v : -4 - v) : -v, n = off + w - v;
                int gain = (was - (n < 0 ? -n : n)) * (quiet[k] ? 4 : 1);
                if (gain > best)
                    best = gain, frame = k, bit = i, at = p / 2, to = w;
            }
        if (!best)
            break;
        speech[frame][bit] ^= 1;
        may[frame][bit] = 0;
        off += to - s[at];
        s[at] = (int8_t)to;
        changed++;
    }
    return changed;
}

/* ---- waveform ------------------------------------------------------------------------------------------------- */

void tx_symbols(const uint8_t *b, int n, int8_t *s)
{
    for (; n > 1; n -= 2, b += 2)
        *s++ = (int8_t)((b[0] ? -1 : 1) * (b[1] ? 3 : 1));
}

void tx_shape_init(struct tx_shape *s)                          /* root raised cosine, roll-off 0.2 */
{
    memset(s, 0, sizeof *s);
    float sum = 0, a = 0.2f;
    for (int i = 0; i < TX_SPAN * TX_SPS; i++) {
        float u = ((float)i - TX_SPAN * TX_SPS / 2 + 0.01f) / TX_SPS, q = 4 * a * u;      /* beside the filter's two 0/0 places */
        s->tap[i] = (sinf(PI * u * (1 - a)) + q * cosf(PI * u * (1 + a))) / (PI * u * (1 - q * q));
        sum += s->tap[i];
    }
    for (int i = 0; i < TX_SPAN * TX_SPS; i++)                  /* a long run of +3 gives 1944 Hz */
        s->tap[i] *= 648 * TX_SPS / sum;
}

void tx_shape_symbol(struct tx_shape *s, float symbol, float *hz)
{
    s->past[s->at] = symbol;
    for (int n = 0; n < TX_SPS; n++) {
        float y = 0;
        for (int k = 0; k < TX_SPAN; k++)
            y += s->past[(s->at + TX_SPAN - (uint32_t)k) % TX_SPAN] * s->tap[k * TX_SPS + n];
        hz[n] = y;
    }
    s->at = (s->at + 1) % TX_SPAN;
}

float tx_gate(int n)
{
    const int edge = 45, first = 6 * TX_SPS - TX_SPS / 2, last = first + TX_SYMBOLS * TX_SPS;      /* 0.9 ms up before the burst and down after it */
    int x = n < 720 ? n - first + edge : last + edge - n;
    return x <= 0 ? 0 : x >= edge ? 1 : 0.5f - 0.5f * cosf(PI * (float)x / (float)edge);
}
