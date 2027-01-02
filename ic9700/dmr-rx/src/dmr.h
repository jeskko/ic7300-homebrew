/* DMR receiver for the 12 kHz IF of an IC-9700: from IF samples to "who talks to which group" and voice frames (voice.h).
 * Plain C, single-precision floating point, no allocation, no library but sinf/cosf/sqrtf. MIT. */
#ifndef DMR_H
#define DMR_H
#include <stdint.h>

#define DMR_RING 4096                    /* demodulated samples, 24 kHz: 170 ms */
#define DMR_CHAN_TAPS 64
#define DMR_RRC_TAPS 51

enum { DMR_NONE = 0, DMR_IDLE, DMR_CSBK, DMR_DATA, DMR_VOICE_HEADER, DMR_VOICE, DMR_END };

struct dmr_slot {
    uint8_t  state;                      /* DMR_*: the last burst */
    uint8_t  lc_ok;                      /* group, target, source are valid for the present call */
    uint8_t  group, encrypted;           /* 1 = group call; 1 = the privacy bit */
    uint32_t target, source;
    uint32_t bursts, headers, voice, terminators, idle, csbk, data, bad;     /* counters */
    uint32_t emb_ok, emb_bad;            /* embedded LC: complete and right, or not */
    uint32_t last;                       /* dmr.time of the last burst, 24 kHz samples */
    uint8_t  clear;                      /* voice of the present call is known to be unencrypted */
    uint8_t  sound[216];                 /* the last voice burst: 3 frames of 72 bits, one per byte; new when .voice has changed */
    /* working state */
    uint8_t  emb[4][4], emb_have;
};

struct dmr {
    /* results */
    struct dmr_slot slot[2];
    uint32_t time;                       /* 24 kHz samples since the start */
    uint32_t syncs, slot_type_bad;
    int16_t  colour;                     /* -1 = not known */
    int8_t   source_type;                /* 0 = repeater, 1 = handheld, 2 / 3 = direct mode slot 1 / 2; -1 = none yet */
    float    offset_hz, deviation_hz;    /* of the last sync; the outer deviation should be 1944 */
    uint32_t sync_at;                    /* where the last sync lies: its first symbol at sync_at + sync_frac, in samples as .time */
    float    sync_frac;
    float    symbol_error;               /* rms at the syncs, smoothed, in units where 1 = a wrong decision */
    /* working state */
    float    zi[DMR_CHAN_TAPS], zq[DMR_CHAN_TAPS];               /* half as many samples of each, twice in a row */
    float    chan_i[DMR_CHAN_TAPS / 2], chan_q[DMR_CHAN_TAPS / 2], rrc[DMR_RRC_TAPS + 1];
    float    raw[2 * (DMR_RRC_TAPS + 1)];                        /* discriminator, for the matched filter; twice in a row */
    float    f[DMR_RING];
    float    pi, pq;                     /* the sample before, for the discriminator */
    uint32_t zp, rp, phase;
    struct { uint32_t at; float frac, mid, step; uint8_t kind, type, used; } pend[4];
    float    c0, c1, c2;                 /* correlation: now, one and two samples ago */
    uint32_t signs[5];                   /* of the last 24 symbols, for each of the 5 sampling moments */
    uint32_t hold;                       /* no new sync before this time */
    struct { uint32_t at; float frac, mid, step; uint8_t left, slot; } vf[2];      /* voice bursts B-F to come */
};

void dmr_init(struct dmr *d);
/* n samples of 48 kHz IF, taken from x[0], x[stride], ...; n even */
void dmr_feed(struct dmr *d, const int16_t *x, unsigned stride, unsigned n);
#endif
