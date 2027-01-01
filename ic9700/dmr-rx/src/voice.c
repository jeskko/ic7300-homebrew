/* See voice.h. The frame format and the meaning of the parameters follow mbelib (Copyright (C) 2010 mbelib Author, ISC licence), whose
 * tables this needs. The synthesis is a separate one, made for a small CPU: one rotating phasor per voiced harmonic, and all unvoiced
 * bands together as one 256-point inverse FFT of noise. MIT. */
#include "voice.h"
#include <math.h>
#include <string.h>

#pragma GCC optimize("O2")                          /* as in dmr.c */
#define fabsf __builtin_fabsf

#define PI 3.14159265358979f
#define N VOICE_FRAME

#if defined __has_include && __has_include("ambe3600x2450_const.h")
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wpragmas"
#pragma GCC diagnostic ignored "-Wunused-const-variable"
#include "ambe3600x2450_const.h"
#pragma GCC diagnostic pop
#define TABLES 1
#else
#define TABLES 0
#endif

int voice_available(void) { return TABLES; }

/* ---- the code: two Golay words of 23 bits, 12 of them data -------------------------------------------------- */

static uint32_t remainder11(uint32_t w)                         /* of 23 bits, divided by the generator */
{
    for (int i = 22; i >= 11; i--)
        if (w >> i & 1)
            w ^= 0xC75u << (i - 11);
    return w;
}

static void golay_table(struct voice *v)
{
    for (int a = -1; a < 23; a++)                               /* every pattern of 0 to 3 wrong bits has its own remainder */
        for (int b = a < 0 ? -1 : 0; b <= (a < 0 ? -1 : a); b++)
            for (int c = b < 0 ? -1 : 0; c <= (b < 0 ? -1 : b); c++) {
                uint32_t e = 0, n = 0;
                if (a >= 0) e |= 1u << a;
                if (b >= 0) e |= 1u << b;
                if (c >= 0) e |= 1u << c;
                for (uint32_t x = e; x; x &= x - 1)
                    n++;
                v->fix[remainder11(e)] = (uint16_t)(e >> 11 | n << 12);
            }
}

#if TABLES
static uint32_t golay(const struct voice *v, uint32_t w, int *errors)
{
    uint32_t f = v->fix[remainder11(w)];
    *errors += (int)(f >> 12);
    return w >> 11 ^ (f & 0xfff);
}
#endif

/* ---- setting up ---------------------------------------------------------------------------------------------- */

void voice_restart(struct voice *v)
{
    memset(v->lg, 0, sizeof v->lg);
    memset(v->amp, 0, sizeof v->amp);
    memset(v->phi, 0, sizeof v->phi);
    memset(v->psi, 0, sizeof v->psi);
    memset(v->voiced, 1, sizeof v->voiced);
    memset(v->noise, 0, sizeof v->noise);
    v->w0 = 0.09378f;
    v->count = 30;
    v->gamma = 0;
    v->bad = 0;
}

void voice_init(struct voice *v)
{
    memset(v, 0, sizeof *v);
    v->rng = 1;
    v->level = 3000;
    golay_table(v);
    for (int n = 0; n < N; n++) {                               /* harmonics: from the old to the new frame in samples 55 to 105 */
        float x = n <= 55 ? 0 : n >= 105 ? 1 : (n - 55) / 50.0f;
        v->step[1][n] = x;
        v->step[0][n] = 1 - x;
    }
    for (int n = 0; n < 96; n++)                                /* noise: the squares add up to 1 */
        v->rise[n] = sinf(PI / 2 * (n + 0.5f) / 96);
    for (int k = 0; k < 128; k++) {
        v->tw[k][0] = cosf(2 * PI * k / 256);
        v->tw[k][1] = sinf(2 * PI * k / 256);
    }
    voice_restart(v);
}

#if TABLES
static float noise1(struct voice *v)                            /* -1 .. 1 */
{
    v->rng = v->rng * 1664525u + 1013904223u;
    return (float)(int32_t)v->rng * (1 / 2147483648.0f);
}
#endif

/* ---- parameters ----------------------------------------------------------------------------------------------- */

#if TABLES
static unsigned pick(const uint8_t *d, unsigned at, unsigned n, unsigned at2, unsigned n2)
{
    unsigned r = 0;
    while (n--)
        r = r << 1 | d[at++];
    while (n2--)
        r = r << 1 | d[at2++];
    return r;
}

struct frame { float w0, gamma; int count; uint8_t voiced[VOICE_HARM + 2]; float lg[VOICE_HARM + 2]; };

static int parameters(const struct voice *v, const uint8_t *d, struct frame *f)        /* -1 = no voice in it */
{
    unsigned b0 = pick(d, 0, 4, 37, 3), b1 = pick(d, 4, 4, 35, 1), b2 = pick(d, 8, 4, 36, 1);
    unsigned b3 = pick(d, 12, 8, 40, 1), b4 = pick(d, 20, 4, 41, 3);
    const float *hoc[4] = { AmbeHOCb5[pick(d, 24, 4, 44, 1)], AmbeHOCb6[pick(d, 28, 3, 45, 1)],
                            AmbeHOCb7[pick(d, 31, 3, 46, 1)], AmbeHOCb8[pick(d, 34, 1, 47, 2)] };
    float f0;
    int silence = b0 == 124 || b0 == 125;
    if (b0 >= 120 && !silence)                                  /* erased, or a tone */
        return -1;
    f0 = silence ? 1 / 32.0f : AmbeW0table[b0];
    int count = silence ? 14 : (int)AmbeLtable[b0];
    f->w0 = 2 * PI * f0;
    f->count = count;
    for (int l = 1; l <= count; l++) {
        int band = (int)((float)l * 16.0f * f0);
        f->voiced[l] = !silence && AmbeVuv[b1][band > 7 ? 7 : band];
    }
    f->gamma = (float)AmbeDg[b2] + 0.5f * v->gamma;

    /* 8 values by a cosine transform; each pair gives the first two of one of 4 blocks, tables give up to 4 more; transform again */
    float g[8], r[8], t[VOICE_HARM + 2];
    g[0] = 0;
    for (int i = 0; i < 3; i++)
        g[1 + i] = AmbePRBA24[b3][i];
    for (int i = 0; i < 4; i++)
        g[4 + i] = AmbePRBA58[b4][i];
    for (int i = 0; i < 8; i++) {
        r[i] = g[0];
        for (int m = 1; m < 8; m++)
            r[i] += 2 * g[m] * cosf(PI * (float)m * ((float)i + 0.5f) / 8);
    }
    int l = 1;
    float sum = 0;
    for (int b = 0; b < 4; b++) {
        int size = AmbeLmprbl[count][b];
        float c[6] = { 0.5f * (r[2 * b] + r[2 * b + 1]), 0.35355339f * (r[2 * b] - r[2 * b + 1]), hoc[b][0], hoc[b][1], hoc[b][2], hoc[b][3] };
        for (int j = 0; j < size && l <= VOICE_HARM; j++, l++) {
            t[l] = c[0];
            for (int k = 1; k < size && k < 6; k++)
                t[l] += 2 * c[k] * cosf(PI * (float)k * ((float)j + 0.5f) / (float)size);
            sum += t[l];
        }
    }

    /* 0.65 of the frame before, stretched to the new number of harmonics, without its mean */
    float old[VOICE_HARM + 2], mean = 0;
    for (l = 1; l <= count; l++) {
        float x = (float)v->count / (float)count * (float)l;
        int i = (int)x, j = i + 1;
        x -= (float)i;
        if (i < 1)
            i = 1;
        if (i > v->count)
            i = v->count;
        if (j > v->count)
            j = v->count;
        old[l] = 0.65f * ((1 - x) * v->lg[i] + x * v->lg[j]);
        mean += old[l];
    }
    float add = f->gamma - 0.5f * log2f((float)count) - (sum + mean) / (float)count;
    for (l = 1; l <= count; l++)
        f->lg[l] = t[l] + old[l] + add;
    return 0;
}

static void enhance(const struct frame *f, float *a)            /* stronger formants, same power */
{
    float r0 = 1e-9f, r1 = 0, sum = 1e-9f, c[VOICE_HARM + 2];
    for (int l = 1; l <= f->count; l++) {
        c[l] = cosf(f->w0 * (float)l);
        r0 += a[l] * a[l];
        r1 += a[l] * a[l] * c[l];
    }
    float den = f->w0 * r0 * (r0 * r0 - r1 * r1);
    for (int l = 1; l <= f->count; l++) {
        if (8 * l > f->count && den > 0) {
            float w = sqrtf(a[l] * sqrtf(0.96f * PI * (r0 * r0 + r1 * r1 - 2 * r0 * r1 * c[l]) / den));
            a[l] *= w > 1.2f ? 1.2f : w < 0.5f ? 0.5f : w;
        }
        sum += a[l] * a[l];
    }
    sum = sqrtf(r0 / sum);
    for (int l = 1; l <= f->count; l++)
        a[l] *= sum;
}

/* ---- sound ---------------------------------------------------------------------------------------------------- */

static void harmonic(float *out, const float *fade, int from, int to, float amp, float w, float phase)
{
    float c = amp * cosf(phase + w * (float)from), s = amp * sinf(phase + w * (float)from), cw = cosf(w), sw = sinf(w);
    for (int n = from; n < to; n++) {
        out[n] += fade[n] * c;
        float x = c * cw - s * sw;
        s = s * cw + c * sw;
        c = x;
    }
}

static void unvoiced(struct voice *v, const struct frame *f, const float *a, float *out)
{
    float z[256][2];
    int any = 0;
    memset(z, 0, sizeof z);
    /* a harmonic's band is w0 wide; the noise in it gets the power of a sine with the same amplitude */
    float width = 256 * f->w0 / (2 * PI), k0 = sqrtf(0.375f / width);
    for (int l = 1; l <= f->count; l++) {
        if (f->voiced[l] || a[l] <= 0)
            continue;
        int lo = (int)ceilf(((float)l - 0.5f) * width), hi = (int)ceilf(((float)l + 0.5f) * width);
        for (int k = lo; k < hi && k < 126; k++) {
            unsigned r = (unsigned)k, b = 0;                    /* in bit-reversed order, for the transform below */
            for (int i = 0; i < 8; i++, r >>= 1)
                b = b << 1 | (r & 1);
            z[b][0] = a[l] * k0 * noise1(v);
            z[b][1] = a[l] * k0 * noise1(v);
            any = 1;
        }
    }
    if (any)
        for (int half = 1, step = 128; half < 256; half *= 2, step /= 2)
            for (int s = 0; s < 256; s += 2 * half)
                for (int k = 0; k < half; k++) {
                    float *p = z[s + k], *q = z[s + k + half], c = v->tw[k * step][0], d = v->tw[k * step][1];
                    float x = q[0] * c - q[1] * d, y = q[0] * d + q[1] * c;
                    q[0] = p[0] - x;
                    q[1] = p[1] - y;
                    p[0] += x;
                    p[1] += y;
                }
    for (int n = 0; n < 128; n++)
        out[n] += v->noise[n];
    for (int n = 0; n < 128; n++)                               /* fades in over samples 32 to 128 of this frame, out over the next one's */
        out[32 + n] += 2 * z[n][0] * (n < 96 ? v->rise[n] : 1);
    for (int n = 0; n < 128; n++)
        v->noise[n] = 2 * z[128 + n][0] * (n < 32 ? 1 : v->rise[127 - n]);
}

static void speak(struct voice *v, const struct frame *f, const float *a, float *out)
{
    int most = f->count > v->count ? f->count : v->count, hiss = 0;
    for (int l = 1; l <= f->count; l++)
        hiss += !f->voiced[l];
    for (int l = 1; l <= VOICE_HARM; l++) {
        float psi = v->psi[l] + (v->w0 + f->w0) * (float)(l * N) / 2;
        psi -= 2 * PI * floorf(psi / (2 * PI));
        float phi = l <= f->count / 4 ? psi : psi + PI * noise1(v) * (float)hiss / (float)f->count;
        if (l <= most) {
            if (l <= v->count && v->voiced[l] && v->amp[l] > 0)
                harmonic(out, v->step[0], 0, 105, v->amp[l], v->w0 * (float)l, v->phi[l]);
            if (l <= f->count && f->voiced[l] && a[l] > 0)
                harmonic(out, v->step[1], 55, N, a[l], f->w0 * (float)l, phi - f->w0 * (float)(l * N));
        }
        v->psi[l] = psi;
        v->phi[l] = phi;
    }
    unvoiced(v, f, a, out);
    memcpy(v->amp, a, sizeof v->amp);
    memcpy(v->voiced, f->voiced, sizeof v->voiced);
    memcpy(v->lg, f->lg, sizeof v->lg);
    v->w0 = f->w0;
    v->count = (uint8_t)f->count;
    v->gamma = f->gamma;
}
#endif

int voice_frame(struct voice *v, const uint8_t *bits, int16_t *out)
{
    float x[N];
    int errors = 0, use = -1;
    memset(x, 0, sizeof x);
    v->frames++;
#if TABLES
    uint8_t c[72], d[49];
    for (int i = 0; i < 72; i++)                                /* sent in four interleaved rows of 18 */
        c[i / 4 + 18 * (i % 4)] = bits[i];
    uint32_t a = 0, b = 0;                                      /* 23 + a parity bit, 23, 11 and 14 bits */
    for (int i = 0; i < 23; i++) {
        a = a << 1 | c[i];
        b = b << 1 | c[24 + i];
    }
    a = golay(v, a, &errors);
    uint32_t p = a << 4, mask = 0;                              /* the second word is scrambled with a sequence made from the first */
    for (int i = 0; i < 23; i++) {
        p = (173 * p + 13849) & 0xffff;
        mask = mask << 1 | p >> 15;
    }
    b = golay(v, b ^ mask, &errors);
    for (int i = 0; i < 12; i++) {
        d[i] = a >> (11 - i) & 1;
        d[12 + i] = b >> (11 - i) & 1;
    }
    memcpy(d + 24, c + 47, 25);

    struct frame f;
    float amp[VOICE_HARM + 2];
    memset(&f, 0, sizeof f);
    memset(amp, 0, sizeof amp);
    if (errors <= 4)
        use = parameters(v, d, &f);
    if (use == 0) {
        for (int l = 1; l <= f.count; l++)
            amp[l] = exp2f(f.lg[l] > 14 ? 14 : f.lg[l]);
        enhance(&f, amp);
        v->bad = 0;
        v->corrected += (uint32_t)errors;
        speak(v, &f, amp, x);
    } else if (++v->bad <= 3 && v->count) {                     /* the last frame again */
        f.w0 = v->w0;
        f.count = v->count;
        f.gamma = v->gamma;
        memcpy(f.lg, v->lg, sizeof f.lg);
        memcpy(f.voiced, v->voiced, sizeof f.voiced);
        memcpy(amp, v->amp, sizeof amp);
        v->repeated++;
        speak(v, &f, amp, x);
    } else {
        v->muted++;
        voice_restart(v);
    }
#else
    (void)bits;
#endif
    /* level: peaks go to about half of full scale; down at once, up slowly */
    float peak = 0;
    for (int n = 0; n < N; n++)
        peak = fabsf(x[n]) > peak ? fabsf(x[n]) : peak;
    float before = v->level;
    v->level = peak > before ? peak : before * 0.995f;
    if (v->level < 600)
        v->level = 600;
    float g = 16000 / (peak > before ? v->level : before), to = 16000 / v->level;
    for (int n = 0; n < N; n++) {
        float y = x[n] * (g + (to - g) * (float)n / N);
        out[n] = (int16_t)(y > 32000 ? 32000 : y < -32000 ? -32000 : y);
    }
    return use == 0 ? errors : -1;
}
