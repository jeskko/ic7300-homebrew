/* DMR voice call, sending side: speech bits -> bursts -> 4-level FSK. Plain C, no allocation, no library but sinf/cosf. MIT.
 * Nothing in here knows about a radio. Air interface: ETSI TS 102 361-1. */
#ifndef TX_H
#define TX_H
#include <stdint.h>

#define TX_BITS 264                     /* a burst: 27.5 ms */
#define TX_SYMBOLS 132
#define TX_SLOT 144                     /* symbols in 30 ms: the burst and a gap of 12 (a repeater has its CACH there) */
#define TX_SPS 10                       /* samples per symbol: 48 kHz */
#define TX_SPAN 12                      /* the filter's length in symbols; the output is half of it late */

enum { TX_REPEATER = 0, TX_HANDHELD, TX_DIRECT1, TX_DIRECT2 };    /* whose frame syncs, as source_type in dmr-rx */

struct tx_call {
    uint8_t  colour, from, group;       /* 0-15; TX_*; 1 = to a group, 0 = to one radio */
    uint32_t target, source;
};

struct tx {
    struct tx_call call;
    uint8_t  head[196], end[196];       /* link control, coded and interleaved, for the header and the terminator */
    uint8_t  piece[4][32];              /* the same in four pieces, inside the voice */
    uint8_t  at;                        /* the next voice burst: 0 = A (with the sync) to 5 = F */
};

void tx_start(struct tx *t, const struct tx_call *c);
void tx_header(struct tx *t, uint8_t *burst);
/* sound: 3 frames of 72 bits, one bit per byte. A call may end only when t->at is 0 again: fill up with silence */
void tx_voice(struct tx *t, const uint8_t *sound, uint8_t *burst);
void tx_end(struct tx *t, uint8_t *burst);
void tx_idle(struct tx *t, uint8_t *burst);                       /* what a repeater sends in a slot nobody uses */

/* The IC-9700's FM path takes away a burst's mean frequency. This changes the least important bits of the next voice burst's three
 * frames of 49 bits until the sum of its 132 symbols is within centre +- width, or no change helps. In quiet frames (1 = a pause)
 * it may change more, in tones (2) nothing. Each frame is predicted from the one before, so afterwards the encoder must be given the
 * state a decoder gets from the changed bits (test/chain.c). Returns the number of bits changed */
int tx_balance(const struct tx *t, uint8_t speech[3][49], const uint8_t *quiet, int centre, int width);

/* one 20 ms speech frame: 49 bits from the speech encoder -> 72 bits as sent */
void tx_speech(const uint8_t *d, uint8_t *out);

void tx_symbols(const uint8_t *bits, int n, int8_t *symbols);     /* n bits -> n / 2 times -3, -1, 1, 3 */

struct tx_shape { float tap[TX_SPAN * TX_SPS], past[TX_SPAN]; uint32_t at; };
void tx_shape_init(struct tx_shape *s);
/* one symbol (0 = the carrier's centre, for gaps) -> 10 samples of frequency offset in Hz */
void tx_shape_symbol(struct tx_shape *s, float symbol, float *hz);

/* carrier amplitude 0..1 at sample n (0 to 1439) of a slot with 6 symbols of gap, the burst, and 6 of gap. n counts after the
 * filter's delay of TX_SPAN / 2 symbols */
float tx_gate(int n);
#endif
