/* Runs the receiver on a 48 kHz stereo WAV of the IF and prints what it found.
 *   dmr RECORDING.wav [CHANNEL [NOISE]]      with VOICE=NAME the speech of slots 1 and 2 goes to NAME1.wav and NAME2.wav (8 kHz) */
#include "../src/dmr.h"
#include "../src/voice.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static struct dmr d;
static struct voice voice[2];
static FILE *open_wav(const char *name, int slot)
{
    char n[300];
    uint32_t h[11] = { 0x46464952, 0x7fffffff, 0x45564157, 0x20746d66, 16, 1 | 1 << 16, 8000, 16000, 2 | 16 << 16, 0x61746164, 0x7fffffff - 36 };
    snprintf(n, sizeof n, "%s%d.wav", name, slot + 1);
    FILE *f = fopen(n, "wb");
    fwrite(h, 4, 11, f);
    return f;
}
static void close_wav(FILE *f)
{
    uint32_t n = (uint32_t)ftell(f), a = n - 8, b = n - 44;
    fseek(f, 4, SEEK_SET), fwrite(&a, 4, 1, f), fseek(f, 40, SEEK_SET), fwrite(&b, 4, 1, f), fclose(f);
}
int main(int c, char **v)
{
    FILE *f = fopen(v[1], "rb");
    int ch = c > 2 ? atoi(v[2]) : 0;
    double noise = c > 3 ? atof(v[3]) : 0;                      /* added Gaussian noise, rms */
    static char h[44];
    static int16_t x[72];
    if (!f || fread(h, 1, 44, f) != 44)
        return 1;
    dmr_init(&d);
    clock_t t0 = clock();
    uint32_t seen = 0, played[2] = { 0, 0 };
    FILE *wav[2] = { 0, 0 };
    clock_t tv = 0;
    if (getenv("VOICE"))
        for (int s = 0; s < 2; s++) {
            voice_init(&voice[s]);
            wav[s] = open_wav(getenv("VOICE"), s);
        }
    while (fread(x, 4, 36, f) == 36) {                          /* blocks as in the radio */
        if (noise > 0)
            for (int i = 0; i < 72; i++) {
                double g = -6;
                for (int k = 0; k < 12; k++)
                    g += rand() / (double)RAND_MAX;
                g = x[i] + g * noise;
                x[i] = g > 32767 ? 32767 : g < -32768 ? -32768 : (int16_t)g;
            }
        dmr_feed(&d, x + ch, 2, 36);
        for (int s = 0; s < 2 && wav[0]; s++)
            if (d.slot[s].voice != played[s]) {
                int16_t y[VOICE_FRAME];
                played[s] = d.slot[s].voice;
                clock_t a = clock();
                for (int k = 0; k < 3 && d.slot[s].clear; k++) {
                    voice_frame(&voice[s], d.slot[s].sound + 72 * k, y);
                    fwrite(y, 2, VOICE_FRAME, wav[s]);
                }
                tv += clock() - a;
            }
        for (int s = 0; s < 2; s++)
            if (d.slot[s].lc_ok && !(seen & 1u << s)) {
                seen |= 1u << s;
                printf("%.2f s: slot %d %s %u from %s%s\n", d.time / 24000.0, s + 1, d.slot[s].group ? "group" : "private",
                       d.slot[s].target, getenv("SHOW_ID") ? (sprintf(h, "%u", d.slot[s].source), h) : "(hidden)",
                       d.slot[s].encrypted ? ", encrypted" : "");
            }
    }
    double cpu = (clock() - t0) / (double)CLOCKS_PER_SEC;
    printf("syncs %u colour %d type %d offset %.0f Hz deviation %.0f Hz error %.3f slot type bad %u, %.0f x real time\n", d.syncs, d.colour,
           d.source_type, d.offset_hz, d.deviation_hz, d.symbol_error, d.slot_type_bad, d.time / 24000.0 / cpu);
    for (int s = 0; s < 2; s++) {
        struct dmr_slot *q = &d.slot[s];
        printf("slot %d: bursts %u headers %u voice %u end %u idle %u csbk %u data %u bad %u embedded %u/%u\n", s + 1, q->bursts, q->headers,
               q->voice, q->terminators, q->idle, q->csbk, q->data, q->bad, q->emb_ok, q->emb_bad);
        if (wav[s]) {
            struct voice *w = &voice[s];
            printf("        voice: %u frames, %u bits corrected, %u frames repeated, %u muted%s\n", w->frames, w->corrected, w->repeated, w->muted,
                   voice_available() ? "" : " (built without mbelib's tables)");
            close_wav(wav[s]);
        }
    }
    if (voice[0].frames + voice[1].frames)
        printf("voice decoding: %.0f x real time\n", (voice[0].frames + voice[1].frames) * 0.02 / (tv / (double)CLOCKS_PER_SEC));
}
