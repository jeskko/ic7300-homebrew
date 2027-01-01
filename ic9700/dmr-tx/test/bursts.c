/* Are our bursts the real ones? Takes a recording of the IF (48 kHz stereo WAV, as for dmr-rx), reads what each burst says, builds
 * the same burst with ../src/tx.c and counts the bits that differ:   bursts RECORDING.wav
 * Speech bits are copied, not compared. Prints no radio IDs. MIT. */
#include "../src/tx.h"
#include <stdio.h>
#include <string.h>

struct dmr_slot;
static void seen(const struct dmr_slot *s, int slot, const uint8_t *u, int voice, int follow);
#define DMR_SEEN seen
#include "../../dmr-rx/src/dmr.c"

static const char *const name[9] = { "header", "terminator", "idle", "voice A", "voice B", "voice C", "voice D", "voice E", "voice F" };
static unsigned count[9], same[9], wrong[9];
static struct dmr d;

static void seen(const struct dmr_slot *s, int slot, const uint8_t *u, int voice, int follow)
{
    static int at[2];                                           /* position in the superframe */
    struct dmr_slot now = *s;
    struct tx x;
    uint8_t b[264], sound[216], v[96], w[9];
    int k, t = -1;
    if (voice) {
        at[slot] = follow ? at[slot] + 1 : 0;
        if (at[slot] > 5)
            return;
        k = 3 + at[slot];
    } else {
        t = nearest(get(u, 98, 10) << 10 | get(u, 156, 10), 8, 11, 0xC75, 3);
        if (t < 0)
            return;
        t &= 15;
        k = t == 1 ? 0 : t == 2 ? 1 : 2;
        if (t == 1 || t == 2) {                                 /* its own link control, not the one before */
            now.lc_ok = 0;
            if (bptc(u, v))
                return;
            for (int i = 0; i < 9; i++)
                w[i] = (uint8_t)get(v, 8 * i, 8);
            link_control(&now, w);
        } else if (t != 9)
            return;
    }
    if (d.colour < 0 || (t != 9 && !now.lc_ok))
        return;
    struct tx_call c = { (uint8_t)d.colour, (uint8_t)d.source_type, now.group, now.target, now.source };
    tx_start(&x, &c);
    if (voice) {
        x.at = (uint8_t)at[slot];
        memcpy(sound, u, 108), memcpy(sound + 108, u + 156, 108);
        tx_voice(&x, sound, b);
    } else
        (t == 1 ? tx_header : t == 2 ? tx_end : tx_idle)(&x, b);
    unsigned e = 0;
    for (int i = 0; i < 264; i++)
        e += b[i] != u[i];
    count[k]++, same[k] += !e, wrong[k] += e;
}

int main(int c, char **v)
{
    FILE *f = c > 1 ? fopen(v[1], "rb") : 0;
    int16_t x[72];
    unsigned all = 0, good = 0;
    if (!f || fseek(f, 44, SEEK_SET))
        return fprintf(stderr, "bursts RECORDING.wav\n"), 2;
    dmr_init(&d);
    while (fread(x, 4, 36, f) == 36)
        dmr_feed(&d, x, 2, 36);
    for (int k = 0; k < 9; k++) {
        printf("%-10s %4u bursts, %4u the same, %u bits differ\n", name[k], count[k], same[k], wrong[k]);
        all += count[k], good += same[k];
    }
    printf("all: %u of %u the same\n", good, all);
    return !all;
}
