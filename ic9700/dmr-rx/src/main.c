/* DMR RX: the radio side of the DMR receiver. An app for JJ1BBY's ic_cfw_apps on an IC-9700 with Japanese firmware 1.50. MIT.
 *
 * if.rx (timer interrupt)  copies the receiver's IF from the DMA buffer into a ring, both words of each sample
 * the worker (own thread)  runs one receiver per word, and writes a short recording to the SD card when asked
 * ui.tick                  draws the lower 120 lines of the screen; integers only
 *
 * Receive only: no permission to transmit, tune or change a setting. */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"
#include "dmr.h"

#define NOFPU __attribute__((target("general-regs-only")))       /* interrupts and ui.tick must leave the FPU alone */

/* DMA channel 8 = DX_IF (notes/ic9700-hardware.md); the same addresses in E and J 1.50 */
#define DMA8_STATUS   (*(const volatile uint32_t *)0xE8200424u)  /* bit 0 running, 6 a half is ready, 7 which one */
#define IF_BUFFER     0x204AC640u
#define IF_HALF       0x240u
#define IF_FRAMES     36u                                        /* 4 words each, sound in the top 16 bits of words 0 and 1 */
#define TIMER_TICKS   (*(const volatile uint32_t *)0x20410008u)  /* the stock timer interrupt's counter, 250 us */

#define RING          32768u                                     /* 0.68 s */
#define BLOCK         960u                                       /* 20 ms */
#define DUMP_FRAMES   (48000u * 4u)                              /* 4 s, 768 KB */

#define TOP           152u
#define ROW(n)        (TOP + 5u + 19u * (n))
#define BUTTON_X      396u
#define BUTTON_Y      246u
#define GREY          IC_COL_TEXT_SUB
#define HEARD         2u

static int16_t (*ring)[2], (*dump)[2];
static struct dmr *rx;                                           /* one receiver for each word */
static volatile uint32_t wr, on, missed, last_half = 2;
static volatile uint32_t dump_state;                             /* 0 idle, 1 filling, 2 writing, 3 written, 4 failed */
static uint32_t dump_n, started, epoch, shown, drawn_gen, touching;

/* For tests and a debugger. status: 0 not started, 1 ready, 2 no memory */
volatile uint32_t dmr_status, dmr_blocks;

struct call { uint32_t target, source, secs; uint8_t slot, group, hh, mm; };
struct view {
    uint32_t hz, syncs[2], level[2], word, load, missed;
    int32_t  colour, type, offset, deviation, error;
    struct { uint8_t state, lc_ok, group, encrypted; uint32_t target, source, secs; } slot[2];
    uint32_t emb_ok, emb_bad, bad;
    struct call heard[HEARD];
};
static struct view views[2];
static volatile uint32_t gen;                                    /* views[gen & 1] is the finished one */

NOFPU void on_if(void)
{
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

/* what the screen shows, from the receiver with the most recent sync */
struct track { uint32_t start, counted; uint8_t on; };
static void publish(struct track *t, uint32_t *seen, uint32_t busy, uint32_t *peak)
{
    const struct view *old = &views[gen & 1u];
    struct view *v = &views[(gen + 1u) & 1u];
    struct ic_clock c;
    *v = *old;
    v->hz = ic_frequency_hz();
    v->missed = missed;
    v->load = busy;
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
    uint32_t rd = 0, busy = 0, frames = 0, seen[2] = {0, 0}, peak[2] = {0, 0}, load = 0, hz = 0, running = 0, frames_load = 0;
    struct track track[2] = {{0, 0, 0}, {0, 0, 0}};
    rx = ic_alloc(2u * sizeof *rx);
    dump = ic_alloc(DUMP_FRAMES * 4u);
    int16_t (*r)[2] = ic_alloc(RING * 4u);
    if (!rx || !r) {
        dmr_status = 2;
        ic_log("dmr.no_memory");
        return;
    }
    ring = r;
    dmr_status = 1;
    ic_log("dmr.ready");
    while (!ic_module_stopping()) {
        if (!on) {
            running = 0;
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
            track[0].on = track[1].on = 0;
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
        for (uint32_t i = 0; i < m; i++)
            for (uint32_t k = 0; k < 2u; k++) {
                const int32_t x = ring[at + i][k];
                const uint32_t a = (uint32_t)(x < 0 ? -x : x);
                if (a > peak[k])
                    peak[k] = a;
            }
        if (dump_state == 1u) {
            const uint32_t room = DUMP_FRAMES - dump_n, take = room < m ? room : m;
            memcpy(dump[dump_n], ring[at], take * 4u);
            if ((dump_n += take) == DUMP_FRAMES)
                dump_state = 2;
        }
        const uint32_t t0 = TIMER_TICKS;
        for (uint32_t k = 0; k < 2u; k++)
            dmr_feed(&rx[k], &ring[at][k], 2, m);
        busy += TIMER_TICKS - t0;
        rd += m;
        frames += m;
        frames_load += m;
        dmr_blocks++;
        if (frames_load >= 48000u) {                             /* 1 s = 4000 ticks */
            load = busy * 1200u / frames_load;
            busy = frames_load = 0;
        }
        if (frames >= 12000u) {
            frames = 0;
            publish(track, seen, load, peak);
        }
        if (dump_state == 2u) {
            write_dump();
            rd = wr;                                             /* the card took its time: not the receiver's fault */
            missed = 0;
        }
    }
}

/* ---- the screen ---- */

NOFPU static uint32_t line(uint32_t x, uint32_t row, const char *s, uint32_t colour)
{
    return ic_gfx_text(x, ROW(row), s, 2, colour);
}

NOFPU static char *who(char *p, uint32_t group, uint32_t target, uint32_t source)
{
    p = put(p, group ? "TG " : "TO ");
    p = put(num(p, (int32_t)target, 1), " DE ");
    return num(p, (int32_t)source, 1);
}

NOFPU static void draw(const struct view *v)
{
    static const char *const state[] = {"-", "IDLE", "CONTROL", "DATA", "CALL", "VOICE", "END"};
    static const char *const type[] = {"REPEATER", "HANDHELD", "DIRECT 1", "DIRECT 2"};
    char b[96], *p;
    ic_gfx_fill(0, TOP, IC_SCREEN_W, IC_SCREEN_H - TOP, IC_COL_BG);
    ic_gfx_fill(0, TOP, IC_SCREEN_W, 1, IC_COL_FRAME);
    p = put(num(put(num(put(b, "DMR "), (int32_t)(v->hz / 1000000u), 1), "."), (int32_t)(v->hz / 100u % 10000u), 4), "  ");
    if (v->colour >= 0)
        p = put(put(num(put(p, "CC "), v->colour, 1), "  "), v->type >= 0 && v->type < 4 ? type[v->type] : "");
    else
        p = put(p, "NO SIGNAL");
    line(4, 0, b, v->colour >= 0 ? IC_COL_TEXT : GREY);
    for (uint32_t i = 0; i < 2u; i++) {
        const uint32_t s = v->slot[i].state;
        const int talk = s == DMR_VOICE || s == DMR_VOICE_HEADER;
        p = put(num(put(b, "S"), (int32_t)i + 1, 1), " ");
        p = put(p, s < 7u ? state[s] : "?");
        if (talk && v->slot[i].lc_ok) {
            p = who(put(p, " "), v->slot[i].group, v->slot[i].target, v->slot[i].source);
            if (v->slot[i].encrypted)
                p = put(p, " ENC");
        }
        line(4, 1u + i, b, talk ? IC_COL_ORANGE : GREY);
    }
    for (uint32_t i = 0; i < HEARD; i++) {
        const struct call *h = &v->heard[i];
        if (!h->slot)
            continue;
        p = put(num(put(num(b, h->hh, 2), ":"), h->mm, 2), " S");
        p = who(put(num(p, h->slot, 1), " "), h->group, h->target, h->source);
        p = put(num(put(p, " "), (int32_t)h->secs, 1), "S");
        *p = 0;
        ic_gfx_text(4, ROW(3) + 10u * i, b, 1, IC_COL_TEXT);
    }
    p = num(put(b, "OFFSET "), v->offset, 1);
    p = num(put(p, "  DEV "), v->deviation, 1);
    p = put(num(put(p, "  ERROR "), v->error, 1), "%");
    p = num(put(num(put(p, "  LC "), (int32_t)v->emb_ok, 1), "/"), (int32_t)v->emb_bad, 1);
    num(put(p, "  BAD "), (int32_t)v->bad, 1);
    ic_gfx_text(4, ROW(3) + 24u, b, 1, GREY);
    p = num(put(b, "WORD "), (int32_t)v->word, 1);
    p = num(put(num(put(p, "  SYNC "), (int32_t)v->syncs[0], 1), "/"), (int32_t)v->syncs[1], 1);
    p = num(put(num(put(p, "  PEAK "), (int32_t)v->level[0], 1), "/"), (int32_t)v->level[1], 1);
    p = put(num(put(p, "  LOAD "), (int32_t)v->load, 1), "%");
    num(put(p, "  LOST "), (int32_t)v->missed, 1);
    ic_gfx_text(4, ROW(3) + 36u, b, 1, v->missed ? IC_COL_WARN : GREY);
    static const char *const button[] = {"RECORD", "...", "WRITING", "SAVED", "FAILED"};
    const uint32_t ds = dump_state;
    if (dump) {
        ic_gfx_frame(BUTTON_X, BUTTON_Y, 82, 24, 0, IC_COL_FRAME);
        ic_gfx_text(BUTTON_X + 41u - 6u * (uint32_t)strlen(button[ds]) / 2u, BUTTON_Y + 8u, button[ds], 1, ds == 4u ? IC_COL_WARN : IC_COL_TEXT);
    }
}

NOFPU static int hidden(void) { return ic_ui_two_bands() || ic_launcher_open(); }

NOFPU void on_tick(void)
{
    static uint32_t drawn_dump;
    if (!started) {
        started = 1;
        if (!ic_overlay_open(0, IC_SCREEN_H))
            ic_log("dmr.no_overlay");
        ic_log_u32("dmr.thread", ic_thread_start(worker, 0, 8192));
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
    const uint32_t g = gen;
    if (shown && g == drawn_gen && dump_state == drawn_dump)
        return;
    drawn_gen = g;
    drawn_dump = dump_state;
    if (dmr_status == 2u) {
        ic_gfx_fill(0, TOP, IC_SCREEN_W, IC_SCREEN_H - TOP, IC_COL_BG);
        line(4, 0, "DMR: NO MEMORY", IC_COL_WARN);
    } else
        draw(&views[g & 1u]);
    if (!shown) {
        ic_overlay_window(TOP, IC_SCREEN_H - TOP);
        ic_overlay_show(1);
        shown = 1;
    }
}

NOFPU void on_touch(void)
{
    uint32_t x, y;
    const uint32_t t = (uint32_t)ic_touch(&x, &y), press = t && !touching;
    touching = t;
    if (press && on && shown && !hidden() && x >= BUTTON_X && y >= BUTTON_Y && dump && (dump_state == 0u || dump_state > 2u)) {
        dump_n = 0;
        dump_state = 1;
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
