/* DMR RX: the radio side of the DMR receiver. An app for JJ1BBY's ic_cfw_apps on an IC-9700 with Japanese firmware 1.50. MIT.
 *
 * if.rx (timer interrupt)  copies the receiver's IF from the DMA buffer into a ring, both words of each sample,
 *                          and hands decoded speech to the queue the radio's own voice player uses
 * play.route (main loop)   answers "yes, a recording is being played" while there is a DMR signal: the radio then plays our
 *                          queue instead of its own sound, which would be the buzz of the undecoded signal
 * the worker (own thread)  runs one receiver per word that isn't silent, decodes the speech of one call, and writes a short
 *                          recording to the SD card when asked
 * a second thread          reads the lists of names from the SD card, and looks users up: the card may take its time
 * ui.tick                  draws the lower 120 lines of the screen; integers only
 *
 * Receive only: no permission to transmit, tune or change a setting. */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"
#include "dmr.h"
#include "names.h"
#include "voice.h"

#define NOFPU __attribute__((target("general-regs-only")))       /* interrupts and ui.tick must leave the FPU alone */

/* DMA channel 8 = DX_IF (notes/ic9700-hardware.md); the same addresses in E and J 1.50 */
#define DMA8_STATUS   (*(const volatile uint32_t *)0xE8200424u)  /* bit 0 running, 6 a half is ready, 7 which one */
#define IF_BUFFER     0x204AC640u
#define IF_HALF       0x240u
#define IF_FRAMES     36u                                        /* 4 words each, sound in the top 16 bits of words 0 and 1 */
/* DMA channel 9 = DR_PLY, the player's way to the FPGA: 16 kHz, two channels, 12 samples every 0.75 ms. Before it the stock
 * queue of 13 such blocks; the player (0x200F5604) keeps at least 6 in it, so an empty queue is free for us. */
#define DMA9_STATUS   (*(const volatile uint32_t *)0xE8200464u)
#define PLY_QUEUE     0x204AD840u
#define PLY_BLOCKS    13u
#define PLY_BYTES     48u
#define PLY_WR        (*(volatile uint8_t *)0x204ADAB0u)
#define PLY_RD        (*(const volatile uint8_t *)0x204ADAB1u)
#define TIMER_TICKS   (*(const volatile uint32_t *)0x20410008u)  /* the stock timer interrupt's counter, 250 us */

#define RING          32768u                                     /* 0.68 s */
#define BLOCK         960u                                       /* 20 ms */
#define DUMP_FRAMES   (48000u * 4u)                              /* 4 s, 768 KB */

#define PLAY          8192u                                      /* speech to play, 16 kHz: 0.5 s */
#define LEAD          1600u                                      /* silence before it, against gaps: 100 ms */
#define STILL         50u                                        /* a word is left alone after 50 blocks = 1 s of nothing but zeros */
#define HANG          24u                                        /* the speaker stays ours 24 blocks = 0.48 s after the last speech */

#define TOP           152u
#define ROW(n)        (TOP + 5u + 19u * (n))
#define BUTTON_X      396u
#define BUTTON_Y      246u
#define VOICE_Y       218u
#define HOLD_Y        190u
#define GREY          IC_COL_TEXT_SUB
#define HEARD         2u
#define SHORT         32u                                        /* letters in the lines beside the HOLD button */

static int16_t (*ring)[2], (*dump)[2];
static struct dmr *rx;                                           /* one receiver for each word */
static volatile uint32_t wr, on, missed, last_half = 2;
static volatile uint32_t dump_state;                             /* 0 idle, 1 filling, 2 writing, 3 written, 4 failed */
static int16_t *play;
static struct voice *voice;
static volatile uint32_t play_wr, play_rd, talking, signal;      /* talking: speech is being decoded or played; signal: DMR is received */
static volatile uint32_t choice;                                 /* 0 whoever speaks first, 1 / 2 that slot, 3 silent */
/* A call as the HOLD button knows it. valid is written last, and cleared first. last: what was heard last; held: the only one to be heard */
struct one { volatile uint32_t valid; uint32_t slot, group, target, source; };
static struct one last, held;
static uint32_t dump_n, started, epoch, shown, drawn_gen, touching;

/* For tests and a debugger. status: 0 not started, 1 ready, 2 no memory */
volatile uint32_t dmr_status, dmr_blocks, dmr_played, dmr_gaps;

struct call { uint32_t target, source, secs; uint8_t slot, group, hh, mm; };
struct view {
    uint32_t hz, syncs[2], level[2], word, load, missed, speech, gaps;
    int32_t  colour, type, offset, deviation, error;
    struct { uint8_t state, lc_ok, group, encrypted; uint32_t target, source, secs; } slot[2];
    uint32_t emb_ok, emb_bad, bad;
    struct call heard[HEARD];
};
static struct names *volatile names;                             /* 0 until the lists are read */
static volatile uint32_t ask[4], names_gen;                      /* users to look up */
static struct view views[2];
static volatile uint32_t gen;                                    /* views[gen & 1] is the finished one */

NOFPU static void feed_player(void)
{
    if ((DMA9_STATUS & 0x41u) != 0x41u || !play || PLY_WR != PLY_RD)
        return;
    uint32_t rd = play_rd;
    if (play_wr - rd < PLY_BYTES / 4u)
        return;
    const uint32_t w = PLY_WR;
    if (w >= PLY_BLOCKS)
        return;
    volatile int16_t *q = (volatile int16_t *)(PLY_QUEUE + PLY_BYTES * w);
    for (uint32_t i = 0; i < PLY_BYTES / 4u; i++, rd++)
        q[2u * i] = q[2u * i + 1u] = play[rd % PLAY];
    play_rd = rd;
    PLY_WR = (uint8_t)(w + 1u == PLY_BLOCKS ? 0u : w + 1u);      /* the stock handler takes it right after this hook */
    dmr_played++;
}

/* The radio asks here whether its voice player is on the screen, and sends the player's sound to the speaker if so, in place
 * of the received one. An empty queue is silence. VOICE OFF = the radio's own sound. */
NOFPU uint32_t on_route(void) { return on && play && choice != 3u && (talking || signal); }

NOFPU void on_if(void)
{
    if (on && talking)
        feed_player();
    const uint32_t s = DMA8_STATUS;
    if ((s & 0x41u) != 0x41u || !on || !ring)
        return;
    const uint32_t half = s & 0x80u ? 0u : 1u;
    const uint32_t at = IF_BUFFER + half * IF_HALF;
    if (half == last_half)
        missed += IF_FRAMES;
    last_half = half;
    for (uint32_t a = at; a < at + IF_HALF; a += 32u)            /* as the stock handler, which runs after us */
        __asm__ volatile("mcr p15, 0, %0, c7, c6, 1\n\tdmb" :: "r"(a) : "memory");
    const volatile uint32_t *p = (const volatile uint32_t *)at;
    uint32_t w = wr;
    for (uint32_t i = 0; i < IF_FRAMES; i++, p += 4, w++) {
        int16_t *q = ring[w % RING];
        q[0] = (int16_t)(p[0] >> 16);
        q[1] = (int16_t)(p[1] >> 16);
    }
    wr = w;
}

/* ---- the worker ---- */

static char *put(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
    *p = 0;
    return p;
}

static char *num(char *p, int32_t v, uint32_t digits)            /* at least that many digits */
{
    char b[12];
    uint32_t n = 0, u = v < 0 ? 0u - (uint32_t)v : (uint32_t)v;
    if (v < 0)
        *p++ = '-';
    do {
        b[n++] = (char)('0' + u % 10u);
        u /= 10u;
    } while (u || n < digits);
    while (n)
        *p++ = b[--n];
    *p = 0;
    return p;
}

static void write_dump(void)
{
    char name[40];
    struct ic_clock c;
    ic_clock(&c);
    put(num(num(num(put(name, "C:\\IC-705\\IF"), c.hour, 2), c.min, 2), c.sec, 2), ".RAW");
    const uint32_t bytes = DUMP_FRAMES * 4u;
    uint32_t done = 0;
    int h = ic_file_open(name, 1);
    if (h >= 0) {
        while (done < bytes) {
            const uint32_t n = bytes - done > 8192u ? 8192u : bytes - done;
            if (ic_file_write(h, (const char *)dump + done, n) != (int)n)
                break;
            done += n;
        }
        ic_file_close(h);
    }
    ic_log_u32("dmr.dump", h < 0 ? (uint32_t)h : done);
    dump_state = done == bytes ? 3 : 4;
}

static int32_t whole(float x) { return (int32_t)(x < 0 ? x - 0.5f : x + 0.5f); }

/* ---- names ---- */

static int list(const char *file, uint32_t at, void *to, uint32_t n)
{
    char path[40];
    put(put(path, "C:\\IC-705\\DMR\\"), file);                   /* IC-9700\DMR on the card: the SDK changes the folder */
    const int h = ic_file_open(path, 0);
    if (h < 0)
        return -1;
    uint32_t done = 0;
    if (!at || ic_file_seek(h, at) >= 0)
        while (done < n) {
            const int got = ic_file_read(h, (char *)to + done, n - done > 8192u ? 8192u : n - done);
            if (got <= 0)
                break;
            done += (uint32_t)got;
        }
    ic_file_close(h);
    return (int)done;
}

static void librarian(void *arg)
{
    (void)arg;
    struct names *s = ic_alloc(sizeof *s);                       /* large, so cached */
    uint32_t loaded = 0;
    if (!s)
        return;
    while (!ic_module_stopping()) {
        if (!on) {
            loaded = 0;                                          /* chosen again: the card may be another one */
            ic_sleep_ms(50);
            continue;
        }
        if (!loaded) {
            names_load(s, list);
            loaded = 1;
            ic_log_u32("dmr.users", s->users);
            __asm__ volatile("dmb" ::: "memory");
            names = s;
            names_gen++;
        }
        for (uint32_t i = 0; i < 4u && on; i++)
            if (ask[i]) {
                if (!names_fetch(s, list, ask[i]))
                    ic_sleep_ms(1000);                           /* the card is out, or busy: asked again at the next drawing */
                ask[i] = 0;
                names_gen++;
            }
        ic_sleep_ms(20);
    }
}

/* ---- speech ---- */

/* May this call be heard? 0 = no, else the larger the more important. Also for ui.tick, to colour the lines. */
NOFPU static uint32_t allowed(uint32_t hz, int32_t colour, int32_t type, uint32_t slot, uint32_t known, uint32_t group, uint32_t target, uint32_t source)
{
    if (held.valid) {
        if (!known || held.slot != slot || held.group != group)
            return 0;
        if (group)
            return held.target == target;
        return (held.target == target && held.source == source) || (held.target == source && held.source == target);
    }
    const struct names *s = names;
    if (!s)
        return 1;
    const struct names_repeater *at = type == 0 ? names_repeater(s, hz, colour) : 0;
    if (!names_rules(s, at))
        return 1;
    return known ? names_play(s, at, slot, group, target) : 0;      /* joined in the middle: the group comes within half a second */
}

struct speech { int32_t word, slot; uint32_t hz, place, seen[2][2], quiet; int16_t old[15 + VOICE_FRAME]; };

static void queue(struct speech *s, const int16_t *x, uint32_t n)         /* 8 kHz -> 16 kHz */
{
    static const int16_t half[8] = {-26, 97, -236, 481, -893, 1618, -3178, 10329};       /* halfway between two samples, of 16384 */
    uint32_t w = play_wr;
    for (uint32_t i = 0; i < n; i++)
        s->old[15u + i] = x[i];
    for (uint32_t i = 0; i < n; i++) {
        const int16_t *o = s->old + i;
        int32_t y = 0;
        for (uint32_t k = 0; k < 8u; k++)
            y += half[k] * (o[k] + o[15u - k]);
        y >>= 14;
        play[w++ % PLAY] = o[7];
        play[w++ % PLAY] = (int16_t)(y > 32767 ? 32767 : y < -32768 ? -32768 : y);
    }
    for (uint32_t i = 0; i < 15u; i++)
        s->old[i] = s->old[n + i];
    __asm__ volatile("dmb" ::: "memory");
    play_wr = w;
}

static void hush(struct speech *s)
{
    talking = 0;
    s->slot = -1;
    s->quiet = 0;
}

/* after each block: a new voice burst in the call we follow, or in any when we follow none */
static void speak(struct speech *s)
{
    if (!play || !voice)
        return;
    if (s->slot >= 0 && ++s->quiet > HANG)
        hush(s);
    const uint32_t want = choice;
    if (want == 3u || (s->slot >= 0 && want && (int32_t)want != s->slot + 1))
        hush(s);
    for (int32_t k = 0; k < 2; k++)
        for (int32_t i = 0; i < 2; i++) {
            const struct dmr_slot *q = &rx[k].slot[i];
            if (q->voice == s->seen[k][i])
                continue;
            s->seen[k][i] = q->voice;
            const int ours = s->slot == i && s->word == k;
            const uint32_t place = !q->clear || want == 3u || (want && (int32_t)want != i + 1) ? 0
                : allowed(s->hz, rx[k].colour, rx[k].source_type, (uint32_t)i + 1u, q->lc_ok, q->group, q->target, q->source);
            if (ours && !place)
                hush(s);
            if (!place || (s->slot >= 0 && !ours && place <= s->place))
                continue;
            if (!ours && s->slot >= 0)
                hush(s);                                         /* a more important one cuts in */
            s->place = place;
            if (q->lc_ok && !(last.valid && last.slot == (uint32_t)i + 1u && last.group == q->group && last.target == q->target && last.source == q->source)) {
                last.valid = 0;
                __asm__ volatile("" ::: "memory");
                last.slot = (uint32_t)i + 1u;
                last.group = q->group;
                last.target = q->target;
                last.source = q->source;
                __asm__ volatile("" ::: "memory");
                last.valid = 1;
            }
            if (s->slot < 0) {
                s->word = k;
                s->slot = i;
                voice_restart(voice);
                memset(s->old, 0, sizeof s->old);
                play_rd = play_wr;
            }
            s->quiet = 0;
            uint32_t w = play_wr;
            if (w == play_rd || w - play_rd < PLY_BYTES / 4u) {          /* the start, or the queue ran dry */
                if (talking)
                    dmr_gaps++;
                for (uint32_t n = 0; n < LEAD; n++)
                    play[w++ % PLAY] = 0;
                play_wr = w;
            }
            for (uint32_t n = 0; n < 3u && play_wr - play_rd < PLAY - 2u * VOICE_FRAME; n++) {
                int16_t x[VOICE_FRAME];
                voice_frame(voice, q->sound + 72u * n, x);
                queue(s, x, VOICE_FRAME);
            }
            talking = 1;
        }
}

/* what the screen shows, from the receiver with the most recent sync */
struct track { uint32_t start, counted; uint8_t on; };
static void publish(struct track *t, uint32_t *seen, uint32_t load, uint32_t speech, uint32_t *peak)
{
    const struct view *old = &views[gen & 1u];
    struct view *v = &views[(gen + 1u) & 1u];
    struct ic_clock c;
    *v = *old;
    v->hz = ic_frequency_hz();
    v->missed = missed;
    v->load = load;
    v->speech = speech;
    v->gaps = dmr_gaps;
    for (uint32_t k = 0; k < 2u; k++) {
        if (rx[k].syncs != seen[k] && !(k != v->word && rx[v->word].syncs != seen[v->word]))
            v->word = k;
        v->syncs[k] = rx[k].syncs;
        v->level[k] = peak[k];
        peak[k] = 0;
    }
    seen[0] = rx[0].syncs;
    seen[1] = rx[1].syncs;
    const struct dmr *d = &rx[v->word];
    v->colour = d->colour;
    v->type = d->source_type;
    v->offset = whole(d->offset_hz);
    v->deviation = whole(d->deviation_hz);
    v->error = whole(100 * d->symbol_error);
    v->emb_ok = d->slot[0].emb_ok + d->slot[1].emb_ok;
    v->emb_bad = d->slot[0].emb_bad + d->slot[1].emb_bad;
    v->bad = d->slot[0].bad + d->slot[1].bad + d->slot_type_bad;
    for (uint32_t i = 0; i < 2u; i++) {
        const struct dmr_slot *s = &d->slot[i];
        const int fresh = s->bursts && d->time - s->last < 24000u;            /* 1 s */
        const int voice = fresh && (s->state == DMR_VOICE || s->state == DMR_VOICE_HEADER);
        v->slot[i].state = fresh ? s->state : DMR_NONE;
        v->slot[i].lc_ok = s->lc_ok;
        v->slot[i].group = s->group;
        v->slot[i].encrypted = s->encrypted;
        v->slot[i].target = s->target;
        v->slot[i].source = s->source;
        if (voice && !t[i].on) {
            t[i].start = d->time;
            t[i].counted = 0;
        }
        t[i].on = (uint8_t)voice;
        if (!voice)
            continue;
        v->slot[i].secs = (d->time - t[i].start) / 24000u;
        if (!s->lc_ok)
            continue;
        struct call *h = &v->heard[0];
        if (!t[i].counted) {                                                  /* a new line, or the same talker again */
            if (h->target != s->target || h->source != s->source || h->slot != i + 1u) {
                v->heard[1] = v->heard[0];
                h->target = s->target;
                h->source = s->source;
                h->slot = (uint8_t)(i + 1u);
                h->group = s->group;
            }
            ic_clock(&c);
            h->hh = c.hour;
            h->mm = c.min;
            t[i].counted = 1;
        }
        if (h->slot == i + 1u)
            h->secs = v->slot[i].secs;
    }
    __asm__ volatile("dmb" ::: "memory");
    gen++;
}

static void worker(void *arg)
{
    (void)arg;
    uint32_t rd = 0, busy = 0, busy2 = 0, frames = 0, seen[2] = {0, 0}, peak[2] = {0, 0}, still[2] = {STILL, STILL}, load = 0, load2 = 0, hz = 0, running = 0, frames_load = 0;
    struct track track[2] = {{0, 0, 0}, {0, 0, 0}};
    struct speech speech;
    memset(&speech, 0, sizeof speech);
    hush(&speech);
    /* One piece: ic_alloc gives less than 32 KiB from memory without cache, which the emulator
     * doesn't show: the first version ran out of time on a radio. */
    struct memory { struct dmr rx[2]; struct voice voice; int16_t play[PLAY]; } *all = ic_alloc(sizeof *all);
    _Static_assert(sizeof *all >= 32768u, "must come from cached memory");
    rx = all ? all->rx : 0;
    dump = ic_alloc(DUMP_FRAMES * 4u);
    int16_t (*r)[2] = ic_alloc(RING * 4u);
    if (!rx || !r) {
        dmr_status = 2;
        ic_log("dmr.no_memory");
        return;
    }
    if (voice_available()) {
        voice = &all->voice;
        voice_init(voice);
        play = all->play;
    }
    ring = r;
    dmr_status = 1;
    ic_log("dmr.ready");
    while (!ic_module_stopping()) {
        if (!on) {
            running = signal = 0;
            hush(&speech);
            ic_sleep_ms(50);
            continue;
        }
        if (!running || hz != ic_frequency_hz()) {               /* started, or tuned: count from zero */
            running = 1;
            hz = ic_frequency_hz();
            for (uint32_t k = 0; k < 2u; k++) {
                dmr_init(&rx[k]);
                seen[k] = 0;
            }
            signal = 0;
            held.valid = last.valid = 0;
            speech.hz = hz;
            track[0].on = track[1].on = 0;
            memset(speech.seen, 0, sizeof speech.seen);
            hush(&speech);
            rd = wr;
        }
        const uint32_t n = wr - rd;
        if (n > RING - 2u * BLOCK) {                             /* too slow: say so, and go on from now */
            missed += n;
            rd = wr;
            continue;
        }
        if (n < BLOCK) {
            ic_sleep_ms(5);
            continue;
        }
        const uint32_t at = rd % RING, m = RING - at < BLOCK ? RING - at : BLOCK;      /* even: RING and BLOCK are */
        for (uint32_t k = 0; k < 2u; k++) {
            uint32_t most = 0;
            for (uint32_t i = 0; i < m; i++) {
                const int32_t x = ring[at + i][k];
                const uint32_t a = (uint32_t)(x < 0 ? -x : x);
                if (a > most)
                    most = a;
            }
            if (most > peak[k])
                peak[k] = most;
            still[k] = most ? 0 : still[k] < STILL ? still[k] + 1u : STILL;
        }
        if (dump_state == 1u) {
            const uint32_t room = DUMP_FRAMES - dump_n, take = room < m ? room : m;
            memcpy(dump[dump_n], ring[at], take * 4u);
            if ((dump_n += take) == DUMP_FRAMES)
                dump_state = 2;
        }
        const uint32_t t0 = TIMER_TICKS;
        uint32_t heard = 0;
        for (uint32_t k = 0; k < 2u; k++) {
            if (still[k] >= STILL)
                continue;
            dmr_feed(&rx[k], &ring[at][k], 2, m);
            for (uint32_t i = 0; i < 2u; i++)
                heard |= rx[k].slot[i].bursts && rx[k].time - rx[k].slot[i].last < 9600u;      /* 0.4 s */
        }
        signal = heard;
        const uint32_t t1 = TIMER_TICKS;
        speak(&speech);
        busy += t1 - t0;
        busy2 += TIMER_TICKS - t1;
        rd += m;
        frames += m;
        frames_load += m;
        dmr_blocks++;
        if (frames_load >= 48000u) {                             /* 1 s = 4000 ticks */
            load = busy * 1200u / frames_load;
            load2 = busy2 * 1200u / frames_load;
            busy = busy2 = frames_load = 0;
        }
        if (frames >= 12000u) {
            frames = 0;
            publish(track, seen, load, load2, peak);
        }
        if (dump_state == 2u) {
            hush(&speech);
            write_dump();
            rd = wr;                                             /* the card took its time: not the receiver's fault */
            missed = 0;
        }
    }
}

/* ---- the screen ---- */

/* What is on the screen, so that only characters that change are painted: wiping it all at each update would flicker. */
#define WIDTH 65u
static struct { char s[WIDTH]; uint32_t colour; } lines[7];
static struct { uint32_t key, colour; } buttons[3];

NOFPU static void wipe(void)
{
    ic_gfx_fill(0, TOP, IC_SCREEN_W, IC_SCREEN_H - TOP, IC_COL_BG);
    ic_gfx_fill(0, TOP, IC_SCREEN_W, 1, IC_COL_FRAME);
    for (uint32_t n = 0; n < 7u; n++)
        for (uint32_t i = 0; i < WIDTH; i++)
            lines[n].s[i] = ' ';
    buttons[0].key = buttons[1].key = buttons[2].key = 0;
}

NOFPU static void line(uint32_t n, uint32_t y, const char *s, int scale, uint32_t colour)
{
    const uint32_t k = (uint32_t)scale, most = k == 1u ? WIDTH : n ? SHORT : 39u;
    for (uint32_t i = 0; i < most; i++) {
        const char c[2] = {*s ? *s++ : ' ', 0};
        if (c[0] == lines[n].s[i] && (c[0] == ' ' || colour == lines[n].colour))
            continue;
        lines[n].s[i] = c[0];
        ic_gfx_fill(4u + 6u * k * i, y, 6u * k, 7u * k, IC_COL_BG);
        ic_gfx_text(4u + 6u * k * i, y, c, scale, colour);
    }
    lines[n].colour = colour;
}

/* key: another one for another text, not 0 */
NOFPU static void button(uint32_t n, uint32_t y, uint32_t key, const char *s, uint32_t colour)
{
    if (buttons[n].key == key && buttons[n].colour == colour)
        return;
    buttons[n].key = key;
    buttons[n].colour = colour;
    ic_gfx_fill(BUTTON_X, y, 82, 24, IC_COL_BG);
    ic_gfx_frame(BUTTON_X, y, 82, 24, 0, IC_COL_FRAME);
    ic_gfx_text(BUTTON_X + 41u - 6u * (uint32_t)strlen(s) / 2u, y + 8u, s, 1, colour);
}

NOFPU static char *part(char *p, const char *s, uint32_t most)
{
    while (*s && most--)
        *p++ = *s++;
    *p = 0;
    return p;
}

NOFPU static const struct names_user *user(uint32_t id)          /* 0 = not known, or not yet */
{
    const struct names_user *u = names ? names_kept(names, id) : 0;
    if (u)
        return u->call[0] ? u : 0;
    if (!names || !names->users || !id)
        return 0;
    for (uint32_t i = 0; i < 4u; i++)
        if (ask[i] == id)
            return 0;
    for (uint32_t i = 0; i < 4u; i++)
        if (!ask[i]) {
            ask[i] = id;
            break;
        }
    return 0;
}

/* large: "OH0ABC Name > Finland"; small: "1234567 OH0ABC Name, City > 244 Finland" */
NOFPU static char *who(char *p, const struct names_repeater *at, uint32_t small, uint32_t group, uint32_t target, uint32_t source)
{
    const struct names_user *u = user(source);
    if (!u || small)
        p = num(p, (int32_t)source, 1);
    if (u) {
        p = part(part(part(p, " ", small), u->call, 8), " ", u->first[0] != 0);
        p = part(p, u->first, small ? 10 : 8);
        if (small && u->city[0])
            p = part(put(p, ", "), u->city, 20);
    }
    p = put(p, " > ");
    const char *name = 0;
    if (group)
        name = names ? names_group(names, at, target) : 0;
    else if ((u = user(target)) != 0)
        name = u->call;
    if (!name || small)
        p = num(put(p, group ? "TG " : "ID "), (int32_t)target, 1);
    if (name)
        p = part(part(p, " ", small), name, 19);
    return p;
}

NOFPU static void draw(const struct view *v)
{
    static const char *const state[] = {"-", "IDLE", "CONTROL", "DATA", "CALL", "VOICE", "END"};
    static const char *const type[] = {"REPEATER", "HANDHELD", "DIRECT 1", "DIRECT 2"};
    char b[140], *p;
    const struct names_repeater *at = names && v->colour >= 0 && v->type == 0 ? names_repeater(names, v->hz, v->colour) : 0;
    p = put(num(put(num(put(b, "DMR "), (int32_t)(v->hz / 1000000u), 1), "."), (int32_t)(v->hz / 100u % 10000u), 4), "  ");
    if (at)
        p = put(put(num(put(b, "CC "), v->colour, 1), "  "), at->name);
    else if (v->colour >= 0)
        p = put(put(num(put(p, "CC "), v->colour, 1), "  "), v->type >= 0 && v->type < 4 ? type[v->type] : "");
    else
        p = put(p, "NO SIGNAL");
    line(0, ROW(0), b, 2, v->colour >= 0 ? IC_COL_TEXT : GREY);
    for (uint32_t i = 0; i < 2u; i++) {
        const uint32_t s = v->slot[i].state;
        const int talk = s == DMR_VOICE || s == DMR_VOICE_HEADER;
        p = put(num(put(b, "S"), (int32_t)i + 1, 1), " ");
        if (talk && v->slot[i].encrypted)
            p = put(p, "ENC ");
        if (talk && v->slot[i].lc_ok)
            p = who(p, at, 0, v->slot[i].group, v->slot[i].target, v->slot[i].source);
        else
            p = put(p, s < 7u ? state[s] : "?");
        const uint32_t heard = talk && allowed(v->hz, v->colour, v->type, i + 1u, v->slot[i].lc_ok, v->slot[i].group, v->slot[i].target, v->slot[i].source);
        line(1u + i, ROW(1u + i), b, 2, heard ? IC_COL_ORANGE : talk ? IC_COL_TEXT : GREY);      /* white: somebody talks, but is filtered out */
    }
    for (uint32_t i = 0; i < HEARD; i++) {
        const struct call *h = &v->heard[i];
        if (!h->slot) {
            line(3u + i, ROW(3) + 10u * i, "", 1, IC_COL_TEXT);
            continue;
        }
        p = put(num(put(num(b, h->hh, 2), ":"), h->mm, 2), " S");
        p = put(num(put(num(p, h->slot, 1), " "), (int32_t)h->secs, 1), "S ");
        p = who(p, at, 1, h->group, h->target, h->source);
        line(3u + i, ROW(3) + 10u * i, b, 1, IC_COL_TEXT);
    }
    p = num(put(b, "OFFSET "), v->offset, 1);
    p = num(put(p, "  DEV "), v->deviation, 1);
    p = put(num(put(p, "  ERROR "), v->error, 1), "%");
    p = num(put(num(put(p, "  LC "), (int32_t)v->emb_ok, 1), "/"), (int32_t)v->emb_bad, 1);
    p = num(put(p, "  BAD "), (int32_t)v->bad, 1);
    num(put(p, "  GAPS "), (int32_t)v->gaps, 1);
    line(5, ROW(3) + 24u, b, 1, GREY);
    p = num(put(b, "WORD "), (int32_t)v->word, 1);
    p = num(put(num(put(p, "  SYNC "), (int32_t)v->syncs[0], 1), "/"), (int32_t)v->syncs[1], 1);
    p = num(put(num(put(p, "  PEAK "), (int32_t)v->level[0], 1), "/"), (int32_t)v->level[1], 1);
    p = put(num(put(num(put(p, "  LOAD "), (int32_t)v->load, 1), "+"), (int32_t)v->speech, 1), "%");
    num(put(p, "  LOST "), (int32_t)v->missed, 1);
    line(6, ROW(3) + 36u, b, 1, v->missed ? IC_COL_WARN : GREY);
    static const char *const record[] = {"RECORD", "...", "WRITING", "SAVED", "FAILED"};
    const uint32_t ds = dump_state;
    if (dump)
        button(0, BUTTON_Y, ds + 1u, record[ds], ds == 4u ? IC_COL_WARN : IC_COL_TEXT);
    if (play && voice) {
        const uint32_t h = held.valid;
        p = put(b, "HOLD");
        if (h)
            num(put(p, held.group ? " " : " ID "), (int32_t)held.target, 1);
        button(2, HOLD_Y, h ? held.target * 2u + 2u + held.group : 1u, b, h ? IC_COL_ORANGE : last.valid ? IC_COL_TEXT : GREY);
    }
    static const char *const sound[] = {"VOICE AUTO", "VOICE S1", "VOICE S2", "VOICE OFF"};
    if (play && voice)
        button(1, VOICE_Y, (choice & 3u) + 1u, sound[choice & 3u], talking ? IC_COL_ORANGE : IC_COL_TEXT);
}

NOFPU static int hidden(void) { return ic_ui_two_bands() || ic_launcher_open(); }

NOFPU void on_tick(void)
{
    static uint32_t drawn_dump, drawn_voice, drawn_names;
    const uint32_t v = choice | talking << 2 | (held.valid != 0) << 3 | (last.valid != 0) << 4;
    if (!started) {
        started = 1;
        if (!ic_overlay_open(0, IC_SCREEN_H))
            ic_log("dmr.no_overlay");
        ic_log_u32("dmr.thread", ic_thread_start(worker, 0, 16384));
        ic_log_u32("dmr.thread2", ic_thread_start(librarian, 0, 4096));
    }
    if (ic_launcher_epoch() != epoch) {
        epoch = ic_launcher_epoch();
        shown = 0;
    }
    if (!on || hidden()) {
        if (shown)
            ic_overlay_show(0);
        shown = 0;
        return;
    }
    const uint32_t g = gen, n = names_gen;
    if (shown && g == drawn_gen && n == drawn_names && dump_state == drawn_dump && v == drawn_voice)
        return;
    drawn_gen = g;
    drawn_names = n;
    drawn_dump = dump_state;
    drawn_voice = v;
    if (!shown)
        wipe();
    if (dmr_status == 2u)
        line(0, ROW(0), "DMR: NO MEMORY", 2, IC_COL_WARN);
    else
        draw(&views[g & 1u]);
    if (!shown) {
        ic_overlay_window(TOP, IC_SCREEN_H - TOP);
        ic_overlay_show(1);
        shown = 1;
    }
}

/* A touch that begins on the app's rows is not for the radio's screen below them (the full spectrum
 * scope: a tap tunes, and its buttons are under ours). Holding the input for one reading is enough: the
 * SDK then keeps that finger from the radio until it is lifted, and the keys and dials stay the radio's. */
NOFPU void on_touch(void)
{
    static uint32_t holding;
    uint32_t x, y;
    const uint32_t t = (uint32_t)ic_touch(&x, &y), press = t && !touching;
    touching = t;
    if (holding) {
        ic_input_grab(0);
        holding = 0;
    }
    if (!press || !on || !shown || hidden() || y < TOP)
        return;
    ic_input_grab(1);
    holding = 1;
    if (x < BUTTON_X)
        return;
    if (y >= BUTTON_Y && dump && (dump_state == 0u || dump_state > 2u)) {
        dump_n = 0;
        dump_state = 1;
    } else if (y >= VOICE_Y && y < BUTTON_Y && play && voice)
        choice = (choice + 1u) & 3u;
    else if (y >= HOLD_Y && y < VOICE_Y && play && voice) {
        if (held.valid)
            held.valid = 0;
        else if (last.valid) {
            held.slot = last.slot;
            held.group = last.group;
            held.target = last.target;
            held.source = last.source;
            __asm__ volatile("" ::: "memory");
            held.valid = 1;
        }
    }
}

NOFPU void on_launch(void)
{
    if (!on) {
        missed = 0;
        last_half = 2;
        ic_ui_band_notice("DMR");
    }
    on = !on;
    ic_log(on ? "dmr.on" : "dmr.off");
}

NOFPU void on_stop(void)
{
    on = 0;
}
