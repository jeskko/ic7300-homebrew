/* Runs the receiver on a 48 kHz stereo WAV of the IF (or on noise) and prints what it found. */
#include "../src/dmr.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
static struct dmr d;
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
    uint32_t seen = 0;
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
    }
}
