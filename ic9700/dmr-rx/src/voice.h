/* DMR voice frames to sound: 72 received bits -> 20 ms at 8 kHz. Plain C, single precision, no allocation. MIT.
 * The quantizer tables are not in this repository: build.sh takes ambe3600x2450_const.h from mbelib (ISC licence).
 * Without that file everything here compiles, and voice_available() is 0. */
#ifndef VOICE_H
#define VOICE_H
#include <stdint.h>

#define VOICE_HARM 56
#define VOICE_FRAME 160

struct voice {
    uint32_t frames, corrected, repeated, muted;                /* counters */
    /* working state */
    float    w0, gamma;                                         /* the frame before: pitch in radians per sample, gain */
    float    lg[VOICE_HARM + 2], amp[VOICE_HARM + 2];           /* log2 of the amplitudes as sent, and enhanced ones */
    float    psi[VOICE_HARM + 2], phi[VOICE_HARM + 2];
    uint8_t  voiced[VOICE_HARM + 2], count, bad;
    float    noise[128];                                        /* the second part of the last noise frame */
    float    level, step[2][VOICE_FRAME];                       /* level control; fade-out and fade-in */
    float    rise[96], tw[128][2];
    uint32_t rng;
    uint16_t fix[2048];                                         /* Golay code: syndrome -> wrong data bits | number of errors << 12 */
};

int  voice_available(void);
void voice_init(struct voice *v);
void voice_restart(struct voice *v);                            /* between calls */
/* bits: one per byte, as received. -> corrected bits, or -1 = frame not usable (the last one again, or silence) */
int  voice_frame(struct voice *v, const uint8_t *bits, int16_t *out);
#endif
