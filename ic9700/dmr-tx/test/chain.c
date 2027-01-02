/* The whole sending side on a PC: speech (8 kHz, mono WAV) -> encoder -> DMR call -> signal.
 *   chain SPEECH.wav OUT MODE COLOUR TARGET SOURCE [CENTRE WIDTH]      TARGET -N = a private call to N; CENTRE, WIDTH: see tx_balance
 * MODE: handheld (bursts, the other slot silent), direct (the same with the syncs of direct mode slot 1),
 *       repeater (continuous, the call in slot 2, idle bursts in slot 1)
 * Writes OUT.wav (12 kHz IF as the radio gives it, for dmr-rx), OUT.f32 (frequency in Hz, 48 kHz, for other decoders; noise in the
 * gaps) and OUT.iq (float I and Q, 48 kHz, no noise, for a transmitter). Numbers and speech are the caller's.
 * Needs mbelib-neo's encoder (GPL-2.0-or-later): a binary of this is GPL. This file: MIT. */
#include "../src/tx.h"
#include <math.h>
#include <mbelib-neo/mbelib.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

static struct tx t;
static struct tx_shape shape;
static FILE *wav, *f32, *iq;
static double phase, carrier;
static int bursts_only;
static uint32_t samples;

static double noise(void)
{
    double g = -6;
    for (int k = 0; k < 12; k++)
        g += rand() / (double)RAND_MAX;
    return g;
}

/* one slot of 144 symbols; the gate belongs to what comes out, half a filter later than what goes in */
static void slot(const int8_t *sym, int on)
{
    static float amp[60];                                       /* still to come */
    static double li = 1, lq;
    float a[1440], hz[TX_SPS];
    for (int n = 0; n < 1440; n++)
        a[n] = !bursts_only ? 1 : on ? tx_gate(n) : 0;
    for (int i = 0; i < TX_SLOT; i++) {
        tx_shape_symbol(&shape, sym[i], hz);
        for (int k = 0; k < TX_SPS; k++) {
            int n = TX_SPS * i + k;
            float g = n < 60 ? amp[n] : a[n - 60];
            phase = fmod(phase + 2 * M_PI * hz[k] / 48000, 2 * M_PI);
            carrier = fmod(carrier + 2 * M_PI * 12000 / 48000, 2 * M_PI);
            double ni = 0.006 * noise(), nq = 0.006 * noise(), i0 = g * cos(phase), q0 = g * sin(phase);
            int16_t o[2] = { (int16_t)lrint(8000 * (g * cos(phase + carrier) + 1.4 * ni)), 0 };
            fwrite(o, 2, 2, wav);
            float z[2] = { (float)i0, (float)q0 };
            fwrite(z, 4, 2, iq);
            i0 += ni, q0 += nq;
            float f = (float)(atan2(q0 * li - i0 * lq, i0 * li + q0 * lq) * 48000 / (2 * M_PI));
            fwrite(&f, 4, 1, f32);
            li = i0, lq = q0;
            samples++;
        }
    }
    memcpy(amp, a + 1380, sizeof amp);
}

static void send(const uint8_t *burst)                          /* 60 ms: our burst, then the other slot; 0 = nothing of ours */
{
    int8_t s[TX_SLOT];
    uint8_t cach[24], other[264];
    for (int pass = 0; pass < 2; pass++) {
        const uint8_t *b = pass == 0 ? burst : 0;
        memset(s, 0, sizeof s);
        if (bursts_only) {
            if (b)
                tx_symbols(b, TX_BITS, s + 6);
        } else {                                                /* a repeater: CACH, then the burst; idle where there is none */
            for (int i = 0; i < 24; i++)
                cach[i] = rand() >> 8 & 1;
            cach[4] = pass == 0;
            tx_symbols(cach, 24, s);
            if (!b)
                tx_idle(&t, other), b = other;
            tx_symbols(b, TX_BITS, s + 12);
        }
        slot(s, b != 0);
    }
}

int main(int c, char **v)
{
    if (c != 7 && c != 9)
        return fprintf(stderr, "chain SPEECH.wav OUT handheld|direct|repeater COLOUR TARGET SOURCE [CENTRE WIDTH]\n"), 2;
    FILE *in = fopen(v[1], "rb");
    uint8_t h[44];
    char name[400];
    if (!in || fread(h, 1, 44, in) != 44 || memcmp(h, "RIFF", 4) || *(uint16_t *)(h + 22) != 1 || *(uint32_t *)(h + 24) != 8000 || *(uint16_t *)(h + 34) != 16)
        return fprintf(stderr, "%s: 8 kHz, mono, 16 bit WAV needed\n", v[1]), 2;
    snprintf(name, sizeof name, "%s.wav", v[2]), wav = fopen(name, "wb");
    snprintf(name, sizeof name, "%s.f32", v[2]), f32 = fopen(name, "wb");
    snprintf(name, sizeof name, "%s.iq", v[2]), iq = fopen(name, "wb");
    if (!wav || !f32 || !iq)
        return perror(v[2]), 2;
    uint32_t hw[11] = { 0x46464952, 0, 0x45564157, 0x20746d66, 16, 1 | 2 << 16, 48000, 192000, 4 | 16 << 16, 0x61746164, 0 };
    fwrite(hw, 4, 11, wav);

    long target = atol(v[5]);
    struct tx_call call = { (uint8_t)atoi(v[4]), v[3][0] == 'h' ? TX_HANDHELD : v[3][0] == 'd' ? TX_DIRECT1 : TX_REPEATER, target > 0,
                            (uint32_t)labs(target), (uint32_t)atol(v[6]) };
    bursts_only = call.from != TX_REPEATER;
    tx_shape_init(&shape);
    tx_start(&t, &call);

    mbe_ambe2450_encoder *enc = mbe_ambe2450EncoderAlloc();
    mbe_parms cur, prev, more;
    mbe_initMbeParms(&cur, &prev, &more);
    uint8_t burst[264], sound[216];
    unsigned frames = 0, tones = 0, differ = 0, changed = 0;
    clock_t spent = 0;
    for (int i = 0; i < 5; i++)
        send(0);
    for (int i = 0; i < 3; i++)                                 /* three, as a real handheld does */
        tx_header(&t, burst), send(burst);
    for (int more_in = 1; more_in || t.at; ) {
        uint8_t u[3][49], quiet[3], tone[3];
        const mbe_parms before = prev;
        for (int k = 0; k < 3; k++) {
            int16_t pcm[160] = { 0 };
            char d[49], fr[4][24];
            double power = 0;
            if (fread(pcm, 2, 160, in) < 160)
                more_in = 0;
            clock_t t0 = clock();
            int kind = mbe_encodeAmbe2450ParmsShort(enc, pcm, d, &cur, &prev);
            spent += clock() - t0;
            if (kind < 0)
                return fprintf(stderr, "encoder: error %d in frame %u\n", kind, frames), 1;
            prev = cur;
            tones += kind == MBE_AMBE2450_FRAME_TONE;
            for (int i = 0; i < 160; i++)
                power += pcm[i] * (double)pcm[i] / 160;
            tone[k] = kind == MBE_AMBE2450_FRAME_TONE;
            quiet[k] = tone[k] ? 2 : power < 40 * 40;
            for (int i = 0; i < 49; i++)
                u[k][i] = (uint8_t)d[i];
            tx_speech(u[k], sound + 72 * k);
            mbe_encodeAmbe3600x2450Frame(d, fr);                /* theirs against ours */
            for (int i = 0; i < 72; i++) {
                int at = i / 4 + 18 * (i % 4);
                differ += sound[72 * k + i] != (at < 24 ? fr[0][23 - at] : at < 47 ? fr[1][46 - at] : at < 58 ? fr[2][57 - at] : fr[3][71 - at]);
            }
            frames++;
        }
        if (c == 9) {
            changed += (unsigned)tx_balance(&t, u, quiet, atoi(v[7]), atoi(v[8]));
            prev = before;                                      /* each frame builds on the one before: show the encoder what really goes out */
            for (int k = 0; k < 3; k++) {                       /* (Arancormonk's advice, mbelib-neo discussion 284) */
                char d[49];
                for (int i = 0; i < 49; i++)
                    d[i] = (char)u[k][i];
                if (!tone[k] && mbe_decodeAmbe2450Parms(d, &cur, &prev) == MBE_AMBE2450_FRAME_VOICE)
                    prev = cur;
            }
        }
        for (int k = 0; k < 3; k++)
            tx_speech(u[k], sound + 72 * k);
        tx_voice(&t, sound, burst), send(burst);
    }
    tx_end(&t, burst), send(burst);
    for (int i = 0; i < 5; i++)
        send(0);
    hw[10] = 4 * samples, hw[1] = hw[10] + 36;
    fseek(wav, 0, SEEK_SET), fwrite(hw, 4, 11, wav);
    printf("%u speech frames, %u of them tones, %u bits coded otherwise than by mbelib-neo; encoder %.0f x real time; %.1f s\n", frames, tones, differ,
           frames * 0.02 / ((double)(spent ? spent : 1) / CLOCKS_PER_SEC), samples / 48000.0);
    if (c == 9)
        printf("%u speech bits changed to balance the bursts\n", changed);
    return fclose(wav) || fclose(f32) || fclose(iq) || differ;
}
