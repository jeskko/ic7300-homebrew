/* TX TEST: how the IC-9700 switches its carrier and sets its deviation. An app for JJ1BBY's ic_cfw_apps on an IC-9700 with
 * Japanese firmware 1.50. For a DUMMY LOAD at the lowest power. MIT.
 *
 * The app never keys the radio. Somebody starts a transmission (../dmr-tx/test/radio_capture.py does, with its checks), and the
 * app, once armed, changes that one transmission at fixed times after the carrier came on. Seconds:
 *
 *   GATE   DV  1 - 3      word +0x600 bit 4 (carrier gate) off and on every 30 ms
 *              3.5 - 5.5  bit 16 (CW mark) on and off every 30 ms
 *              6 - 8      bit 4 again, with the CW rise time at its longest (+0x620 bits 24, 25 = 3, which is 8 ms)
 *   LEVEL  DV  the D-STAR DSP's command 12 30, first value (amplitude) and second (an offset?); stock 0x6000 and 0:
 *              2 - 4      0x7fff, 0      4 - 6  0x6000, 0x1000      6 - 8  0x3000, 0x4000
 *   KEY    FM  20 gaps of 30 ms in each part, every 60 ms, made in the FPGA's CW mode: +0x620 says CW (mark on), 2 ms later no
 *              mark, 30 ms later the mark again, and FM again this long after it (the FPGA stumbles there for 0.2 ms):
 *              1 - 2.2    0.5 ms        2.6 - 3.8  1 ms        4.2 - 5.4  1.5 ms        5.8 - 7  2 ms
 *              7.4 - 8.6  1.5 ms, with a 1 kHz tone on the carrier from 7.2 to 8.8
 *   SOUND  FM  own samples into DR_MOD, the FPGA's input for the main CPU's sound (48 kHz), everything else silent:
 *              1 - 2.5    many tones at once (tones.py), full scale of 16 bits / 4; 2.5 - 4 full scale; 4 - 5.5 times 4
 *              6 - 9      1 kHz small, with 30 Hz at 1/16, 1/4 and nearly all of 32 bits, 1 s each
 *   BURSTS FM  a transmission of 20 s: noise below the limiter (tones.py), 1 - 2 with a steady carrier, then bursts as DMR
 *              needs them, every 60 ms: CW mode and mark off, 29.5 ms later the mark, 2 ms after it FM for 28.5 ms:
 *              2 - 15.2   220 bursts      15.2 - 18.8   60 bursts, noise at half the level. Its samples are tied to the gaps
 *   SLOTS  FM  20 s, how close to its burst the carrier can come up, and whether the radio can be keyed without one. From the
 *              moment stock begins to transmit: 0 - 1 no carrier (CW mode, no mark), 1 - 2 steady with the noise of BURSTS,
 *              2 - 17.6 bursts as in BURSTS, but FM comes 0.5 (2 - 5.9), 1 (- 9.8), 1.5 (- 13.7) and 2 ms (- 17.6) after the
 *              mark; then no carrier until stock has ended, and 20 ms more
 *   GRID   receive, nobody may transmit: when does the FPGA take over what was sent? Until STOP, 10 min at most: a commit every 16 ms
 *              without any change in the words, after 0 to 15 of stock's pauses between words and on odd and even ticks; then reads
 *              which commit the FPGA has. Shows the place of its steps of 0.5 ms after the ticks on which BURSTS and SLOTS send, for
 *              the first 4 s and the last
 *
 * Except for GRID it acts only while stock firmware itself transmits in the plan's mode, in 430-440 MHz, with the RF power at 0. For one run of
 * BURSTS or SLOTS a higher limit can be chosen by a touch on the power line; after the run it is 0 again. It lets go at
 * the end of the transmission, or when any of that stops being true; then it must be armed again.
 *
 * While the app is open, the hidden CI-V command 1A D6 (read the temperature of the power stage) answers with our state and the
 * last probes of GRID, as text, for a PC on USB. Nothing can be set or started that way. Closing the app gives the command back.
 *
 * The gate: the "on" value is always the word stock sent last, read at that moment. Stock stores a word before it queues it,
 * and we run in an interrupt, so we can't switch on after stock has switched off. Addresses: notes/ic9700-dmr-tx.md. */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"
#include "tones.h"

#define NOFPU __attribute__((target("general-regs-only")))       /* interrupts and ui.tick must leave the FPU alone */

/* What stock sent to the FPGA last (a copy in RAM), and what it wants to send: J and E 1.50 */
#define SENT(reg)   (*(const volatile uint32_t *)(0x204B6A9Cu + (reg)))
#define WANT_COMMIT (*(volatile uint32_t *)0x204B6DD8u)          /* +0x73c */
#define SENT_COMMIT (*(volatile uint32_t *)0x204B71D8u)
#define FPGA        0x04000000u
#define GATE        0x10u
#define MARK        0x10000u
#define SENDING     0x800000u
#define QUIET       6u                                           /* microphone and analogue inputs off */
#define OUR_SOUND   0x80FFu                                      /* +0x704 as stock has it for sound from the LAN. Byte 0 must not be 0, see the notes */
#define RISE        0x3000000u                                   /* in +0x620 */
#define MODE        0xFF0000u
#define TAKEN       (*(const volatile uint32_t *)(FPGA + 0x7E8u))    /* low 4 bits: the last commit the FPGA has; stock reads it the same way */
#define TICKS       (*(const volatile uint8_t *)0x20410006u)     /* stock's count of the timer's interrupts, one up before we run. When it is even stock
                                                                    has just done its work with the FPGA, and the FPGA takes over what was sent */
#define QUEUE_IN    (*(const volatile uint8_t *)0x204B7638u)     /* of the 74 places; equal = nothing waits */
#define QUEUE_OUT   (*(const volatile uint8_t *)0x204B7639u)
#define QUEUE_BUSY  (*(const volatile uint8_t *)0x204109B8u)
#define CW          0x020000u
#define DMA4_STATUS (*(const volatile uint32_t *)0xE8200124u)    /* DR_MOD; bit 7 = which half is being sent, bit 6 = one is done and stock hasn't seen it */
#define DMA4_LEFT   (*(const volatile uint32_t *)0xE8200120u)    /* bytes of that half still to go */
#define MOD_BUFFER  0x204ABD40u                                  /* two halves of 36 samples, 4 words each: w, 0, w, 0 */
#define queue       ((void (*)(uint32_t value, uint32_t address))0x200FC584u)
#define set_first   ((void (*)(uint32_t))0x2020D2C0u)            /* command 12 30, sent from the main loop */
#define set_second  ((void (*)(uint32_t))0x2020D2F0u)
#define DSP_FIRST   (*(const volatile uint16_t *)0x20664036u)    /* big-endian */
#define DSP_SECOND  (*(const volatile uint16_t *)0x20664038u)
#define RF_POWER    (*(const volatile uint8_t *)0x20410624u)     /* the setting, 0-255 */

#define MS(n)       ((n) * 4u)                                   /* the hook runs every 0.25 ms */
#define HALF        MS(30u)
#define DARK_END    MS(17600u)                                   /* SLOTS */
#define LINGER      MS(20u)                                      /* SLOTS: FM again only when stock's own ramp is surely over */
#define PATIENCE    MS(180000u)                                  /* armed, and nobody transmits */

enum { PLAN_GATE, PLAN_LEVEL, PLAN_KEY, PLAN_SOUND, PLAN_BURSTS, PLAN_SLOTS, PLAN_GRID, PLANS };
enum { OFF, ARMED, RUNNING, DONE, REFUSED };

static volatile uint32_t limit;                                  /* the RF power the next run may have; 0 again after it */
static volatile uint32_t on, plan, state, now;                   /* now: ticks since the carrier came on */
static uint32_t changed;                                         /* which words are ours at the moment: 1 = +0x600, 2 = +0x620, 8 = +0x704 */
static uint32_t last_gate, settle, waited, lingers, seen_600, seen_704;
static uint32_t dsp_ours;                                        /* the values are ours */
static uint16_t stock_first, stock_second;
static uint32_t at, last_half;                                   /* DR_MOD: the next sample of our sound */
static int32_t ours_first, ours_last;                            /* in the half we filled last */
static uint32_t shown, started, epoch, touching;

/* for the test and the screen */
volatile uint32_t tx_switches, tx_dsp, tx_runs, tx_halves, tx_lost, tx_zero, tx_first;    /* tx_zero: the sample that left at 0.9 s, BURSTS */

/* ---- the FPGA, from the timer interrupt ---- */

NOFPU static void commit(void)                                   /* as stock's 0x200FD3BC: the FPGA takes over what was sent */
{
    const uint32_t n = (WANT_COMMIT & 15u) + 1u;
    WANT_COMMIT = n;
    SENT_COMMIT = n;
    queue(n, FPGA + 0x73Cu);
}

NOFPU static int stock_sends(void)
{
    const uint32_t mode = SENT(0x620u) >> 16 & 0xFFu;
    if (plan == PLAN_SLOTS)                                      /* from before the gate opens to after it has closed */
        return (SENT(0x600u) & SENDING) && mode == 0x0Cu;
    return (SENT(0x600u) & (SENDING | GATE)) == (SENDING | GATE) && mode == (plan == PLAN_GATE || plan == PLAN_LEVEL ? 0x10u : 0x0Cu);
}

NOFPU static void restore(void)                                  /* what stock sent last, whatever that is now */
{
    if (changed & 1u)
        queue(SENT(0x600u), FPGA + 0x600u);
    if (changed & 2u)
        queue(SENT(0x620u), FPGA + 0x620u);
    if (changed & 8u)
        queue(SENT(0x704u), FPGA + 0x704u);
    if (changed)
        commit();
    changed = 0;
}

NOFPU static uint32_t phase(uint32_t from, uint32_t to)          /* 0 outside, 1 first half of a period (off), 2 second half */
{
    return now < from || now >= to ? 0u : 1u + ((now - from) / HALF & 1u);
}

NOFPU static void gate_plan(void)
{
    const uint32_t a = phase(MS(1000u), MS(3000u)), b = phase(MS(3500u), MS(5500u)), c = phase(MS(6000u), MS(8000u));
    const uint32_t slow = now >= MS(5900u) && now < MS(8100u);
    const uint32_t what = (a == 1u || c == 1u ? 1u : 0u) | (b == 1u ? 2u : 0u) | (slow ? 4u : 0u);
    if (what == last_gate)
        return;
    if ((what ^ last_gate) & 3u) {
        uint32_t w = SENT(0x600u);
        if (what & 1u)
            w &= ~GATE;
        if (what & 2u)
            w ^= MARK;
        queue(w, FPGA + 0x600u);
        changed = (changed & ~1u) | (what & 3u ? 1u : 0u);
        tx_switches++;
    }
    if ((what ^ last_gate) & 4u) {
        queue(slow ? SENT(0x620u) | RISE : SENT(0x620u), FPGA + 0x620u);
        changed = (changed & ~2u) | (slow ? 2u : 0u);
    }
    commit();
    last_gate = what;
}

/* The whole state the FPGA should have now, as bits; what differs from the last one is sent. */
enum { AS_CW = 2, NO_MARK = 4, NO_INPUT = 16, TONE = 32 };

NOFPU static uint32_t key_state(void)
{
    static const struct { uint16_t from, lead; } part[5] = {{1000, 2}, {2600, 4}, {4200, 6}, {5800, 8}, {7400, 6}};     /* ms, ticks */
    uint32_t what = NO_INPUT | (now >= MS(7200u) && now < MS(8800u) ? TONE : 0u);
    for (uint32_t i = 0; i < 5u; i++) {
        if (now < MS((uint32_t)part[i].from) || now >= MS(part[i].from + 1200u))
            continue;
        const uint32_t t = (now - MS((uint32_t)part[i].from)) % MS(60u);
        if (t < HALF + MS(2u) + part[i].lead)
            what |= AS_CW;
        if (t >= MS(2u) && t < HALF + MS(2u))
            what |= NO_MARK;
    }
    return what;
}

/* BURSTS. The carrier's first edge comes from the mark, its second from CW mode without the mark */
NOFPU static uint32_t burst_state(void)
{
    uint32_t what = TONE;                                        /* our sound all the time, or silence of ours */
    if (now >= MS(2000u) && now < MS(18800u)) {
        const uint32_t t = (now - MS(2000u)) % MS(60u);
        what |= (t < MS(31u) + 2u ? AS_CW : 0u) | (t < MS(29u) + 2u ? NO_MARK : 0u);
    }
    return what;
}

NOFPU static uint32_t slot_state(void)
{
    static const uint8_t lead[4] = {2, 4, 6, 8};                 /* ticks from the mark to FM: even, as all the others */
    const uint32_t fm = MS(31u) + 2u;
    if (now < MS(1000u) || now >= DARK_END)
        return TONE | AS_CW | (now >= MS(998u) && now < MS(1000u) ? 0u : NO_MARK);
    if (now < MS(2000u))
        return TONE;
    const uint32_t t = (now - MS(2000u)) % MS(60u), part = (now - MS(2000u)) / MS(3900u);
    return TONE | (t < fm ? AS_CW : 0u) | (t < fm - lead[part] ? NO_MARK : 0u);
}

NOFPU static void key_plan(void)
{
    const uint32_t what = plan == PLAN_SLOTS ? slot_state() : plan == PLAN_BURSTS ? burst_state() : key_state();
    uint32_t diff = what ^ last_gate;
    if (plan >= PLAN_BURSTS && (!changed || SENT(0x600u) != seen_600 || SENT(0x704u) != seen_704)) {
        seen_600 = SENT(0x600u), seen_704 = SENT(0x704u);        /* all of it, at the start and should stock send its own in between */
        diff = AS_CW | NO_MARK | TONE;
    }
    if (!diff)
        return;
    if (diff & (AS_CW | NO_MARK)) {
        const uint32_t w = SENT(0x600u) | QUIET;                 /* the mark does nothing outside CW */
        queue(what & NO_MARK ? w & ~MARK : w | MARK, FPGA + 0x600u);
        changed |= 1u;
        tx_switches++;
    }
    if (diff & AS_CW) {
        const uint32_t w = SENT(0x620u);
        queue(what & AS_CW ? (w & ~(MODE | RISE)) | CW : w, FPGA + 0x620u);      /* rise time 2 ms */
        changed |= 2u;
    }
    if (diff & (NO_INPUT | TONE)) {
        queue(what & TONE ? OUR_SOUND : 0u, FPGA + 0x704u);
        changed |= 8u;
    }
    commit();
    last_gate = what;
}

NOFPU static int32_t sound(uint32_t n)                           /* sample n of our sound, at this moment of the plan */
{
    const int32_t t = (int32_t)(now / 4u), low = sine[n * 3u % 4800u], tone = sine[n * 100u % 4800u];
    if (plan >= PLAN_BURSTS) {
        const int32_t k = (int32_t)(n - tx_zero) - 4800;         /* from 1 s on, counted in samples: now only says when to begin */
        return !tx_zero || k < 0 || k >= 48 * (plan == PLAN_SLOTS ? 16600 : 17800) ? 0 : noise[(uint32_t)k % 4769u] * (k < 48 * 14200 || plan == PLAN_SLOTS ? 600 : 300);
    }
    if (plan == PLAN_KEY)
        return t >= 7200 && t < 8800 ? tone * 2731 : 0;
    if (t >= 1000 && t < 5500)
        return many[n % 4800u] * (t < 2500 ? 2731 : t < 4000 ? 10922 : 43690);
    if (t >= 6000 && t < 9000)
        return tone * 2731 + low * (t < 7000 ? 4096 : t < 8000 ? 16384 : 60000);
    return 0;
}

/* which of our samples is leaving right now: `at` is the one after the half we filled last */
NOFPU static uint32_t leaving(void)
{
    uint32_t left, status;
    do {
        status = DMA4_STATUS;
        left = DMA4_LEFT;
    } while ((DMA4_STATUS ^ status) & 0x80u);
    const uint32_t sent = (576u - left) / 16u;
    return at - (last_half == (status >> 7 & 1u) ? 36u : 72u) + sent;    /* the half we filled last is the one on its way, if it changed just now */
}

/* Stock fills a half with zeros when it sees "one is done", and clears that bit. It runs before us in the same interrupt, but the
 * half can change in between. Then we have to wait for the next interrupt: what we write before stock has been there, it wipes out. */
NOFPU static void fill(void)
{
    const uint32_t status = DMA4_STATUS, half = status & 0x80u ? 0u : 1u;
    if (status & 0x40u || half == last_half)
        return;
    volatile int32_t *q = (volatile int32_t *)(MOD_BUFFER + half * 576u), *sent = (volatile int32_t *)(MOD_BUFFER + (half ^ 1u) * 576u);
    if (last_half < 2u) {                                        /* is the half being sent now still as we left it? */
        tx_halves++;
        if (sent[0] != ours_first || sent[140] != ours_last)
            tx_lost++;
    }
    last_half = half;
    for (uint32_t i = 0; i < 36u; i++, at++)
        q[4u * i] = q[4u * i + 2u] = sound(at);
    ours_first = q[0], ours_last = q[140];
    for (uint32_t a = (uint32_t)q; a < (uint32_t)q + 576u; a += 32u)
        __asm__ volatile("mcr p15, 0, %0, c7, c10, 1\n\tdmb" :: "r"(a) : "memory");
}

/* ---- GRID, in receive ---- */

enum { PROBE = 64, WINDOW = 256, WINDOWS = 150, RING = 64 };      /* ticks from one to the next; probes in 4 s; the longest run: 10 min */
volatile uint8_t grid[3][2][16][6];                              /* [this and the last two 4 s, in turn][odd tick][extra words]: seen at the 1st to 5th tick after, or later */
volatile uint32_t grid_bad, grid_step[2], grid_fit[2], grid_pause;           /* spoilt by stock's own words; us after an even tick, the first 4 s and the last; how many probes agree */
volatile uint32_t probe_last;                                    /* how many probes are over */
static volatile uint8_t probe_seen[RING];                        /* the last ones: as in grid, 1 to 6, or 0 = spoilt */
static uint32_t fitted;                                          /* windows the screen has seen */
static uint32_t sent_at, sent_as;

NOFPU static void probe_over(uint32_t i, uint32_t seen)
{
    if (seen)
        grid[i / WINDOW % 3u][i & 1u][i >> 1 & 15u][seen - 1u]++;
    else
        grid_bad++;
    probe_seen[i % RING] = (uint8_t)seen;
    probe_last = i + 1u;
    sent_as = 99u;
}

NOFPU static void grid_plan(void)
{
    const uint32_t i = now / PROBE, odd = i & 1u, words = i >> 1 & 15u, t = now % PROBE;
    if (i >= WINDOW * WINDOWS) {
        state = DONE;
        return;
    }
    if (t < 2u && i % WINDOW == 0u) {                            /* a new window: the older one goes */
        volatile uint8_t *const g = (volatile uint8_t *)grid[i / WINDOW % 3u];
        for (uint32_t n = 0; n < sizeof grid[0]; n++)
            g[n] = 0;
    }
    if (t == 8u + odd) {
        if (QUEUE_IN != QUEUE_OUT || QUEUE_BUSY || ((TAKEN ^ SENT_COMMIT) & 15u))
            probe_over(i, 0);
        else {
            for (uint32_t n = 0; n < words; n++)
                queue(SENT(0x704u), FPGA + 0x704u);              /* what it has already */
            commit();
            sent_as = WANT_COMMIT, sent_at = now;
        }
    } else if (sent_as < 99u && now > sent_at) {
        const uint32_t later = now - sent_at;
        if (WANT_COMMIT != sent_as)
            probe_over(i, 0);
        else if (!((TAKEN ^ sent_as) & 15u) || later >= 6u)
            probe_over(i, later < 6u ? later : 6u);
    }
    now++;
}

/* From the main loop, after every window: the place of the steps and the pause between two words (35 us by stock's timer, and its interrupt)
 * that explain most probes; the middle where several do equally well */
NOFPU static void grid_result(uint32_t windows)                  /* so many are over; the last two are looked at */
{
    static uint16_t places[100];
    uint32_t most = 0;
    static const uint8_t pauses[7] = {40, 42, 38, 44, 36, 46, 48};   /* the likeliest first: it stays if others fit no better */
    for (uint32_t i = 0; i < 7u; i++) {
        const uint32_t pause = pauses[i];
        uint32_t fit[2] = {0, 0}, place[2] = {0, 0};
        for (uint32_t half = 0; half < 2u; half++) {
            uint32_t longest = 0, run = 0;
            for (uint32_t b = 0; b < 500u; b += 5u) {
                uint32_t n = 0;
                for (uint32_t k = 0; k < 32u; k++) {
                    const uint32_t tick = (k >> 4) * 250u, there = tick + (k & 15u) * pause + 3u;
                    uint32_t step = b, seen = 1;                 /* the first step after it got there, and the first tick after that */
                    while (step < there)
                        step += 500u;
                    while (tick + seen * 250u < step)
                        seen++;
                    if (seen <= 6u)
                        n += grid[(windows - 2u + half) % 3u][k >> 4][k & 15u][seen - 1u];
                }
                places[b / 5u] = (uint16_t)n;
                if (n > fit[half])
                    fit[half] = n;
            }
            for (uint32_t i2 = 0; i2 < 200u; i2++) {             /* the longest row of equally good places, also past 500 = 0 */
                run = places[i2 % 100u] == fit[half] ? run + 1u : 0u;
                if (run > longest)
                    longest = run, place[half] = (i2 * 5u + 500u - (run - 1u) * 5u / 2u) % 500u;
            }
        }
        if (fit[0] + fit[1] > most) {
            most = fit[0] + fit[1];
            grid_pause = pause;
            if (windows == 2u)
                grid_step[0] = place[0];                         /* stays: the first 4 s */
            grid_step[1] = place[1], grid_fit[0] = fit[0], grid_fit[1] = fit[1];
        }
    }
}

NOFPU void on_time(void)
{
    if (settle && --settle == 0u)                                /* once more, should stock's own commit have met ours */
        commit();
    const uint32_t s = state;
    if (s != ARMED && s != RUNNING) {
        waited = 0;
        if (changed) {
            restore();
            settle = MS(2u);
        }
        return;
    }
    if (plan == PLAN_GRID) {
        if (!on || (SENT(0x600u) & SENDING)) {
            state = REFUSED;
            return;
        }
        if (s == ARMED) {
            for (uint32_t i = 0; i < sizeof grid; i++)
                ((volatile uint8_t *)grid)[i] = 0;
            now = ~TICKS & 1u;                                   /* even = stock's odd ticks, where BURSTS and SLOTS send */
            grid_bad = grid_fit[0] = grid_fit[1] = probe_last = fitted = 0;
            sent_as = 99u;
            tx_runs++;
            state = RUNNING;
        }
        grid_plan();
        return;
    }
    if (!stock_sends()) {
        if (s == RUNNING) {                                      /* the end of the transmission */
            if (plan == PLAN_SLOTS && now >= DARK_END && !(SENT(0x600u) & GATE) && lingers++ < LINGER)
                return;
            restore();
            state = DONE;
            settle = MS(2u);
        } else if (++waited >= PATIENCE)
            state = OFF;
        return;
    }
    const uint32_t hz = ic_frequency_hz();
    if (!on || (SENT(0x610u) & 0xFFu) > limit || RF_POWER > limit || hz < 430000000u || hz > 440000000u) {
        restore();
        state = REFUSED;
        settle = MS(2u);
        return;
    }
    if (s == ARMED) {
        now = plan >= PLAN_BURSTS ? ~TICKS & 1u : 0u;            /* even ticks of ours = stock's odd ones: as far from the FPGA's steps as can be */
        tx_first = now;
        last_gate = at = lingers = 0;
        last_half = 2;
        tx_halves = tx_lost = tx_zero = 0;
        tx_runs++;
        state = RUNNING;
    }
    if (plan == PLAN_GATE)
        gate_plan();
    else if (plan == PLAN_KEY || plan >= PLAN_BURSTS)
        key_plan();
    else if (plan == PLAN_SOUND && (!(changed & 8u) || SENT(0x600u) != seen_600 || SENT(0x704u) != seen_704)) {
        seen_600 = SENT(0x600u), seen_704 = SENT(0x704u);        /* again, should stock send its own in between */
        queue(seen_600 | QUIET, FPGA + 0x600u);
        queue(OUR_SOUND, FPGA + 0x704u);
        changed |= 9u;
        commit();
    }
    if (plan >= PLAN_KEY)
        fill();
    if (plan >= PLAN_BURSTS && now == MS(900u))
        tx_zero = leaving();
    now++;
}

/* ---- the DSP's command, from the main loop ---- */

NOFPU static uint32_t swap(uint16_t x) { return (uint32_t)(x >> 8 | (x & 0xFFu) << 8); }

NOFPU static void dsp(void)
{
    static const struct { uint16_t first, second; } step[3] = {{0x7FFF, 0}, {0x6000, 0x1000}, {0x3000, 0x4000}};
    const uint32_t t = now, ours = on && state == RUNNING && plan == PLAN_LEVEL && t >= MS(2000u) && t < MS(8000u);
    if (!ours && !dsp_ours)
        return;
    if (ours && !dsp_ours) {
        stock_first = (uint16_t)swap(DSP_FIRST);
        stock_second = (uint16_t)swap(DSP_SECOND);
    }
    const uint32_t k = ours ? (t - MS(2000u)) / MS(2000u) % 3u : 0u;
    const uint32_t first = ours ? step[k].first : stock_first, second = ours ? step[k].second : stock_second;
    if (swap(DSP_FIRST) != first)
        set_first(first), tx_dsp++;
    if (swap(DSP_SECOND) != second)
        set_second(second), tx_dsp++;
    dsp_ours = ours;
}

/* ---- the screen ---- */

#define TOP       152u
#define BUTTON_X  360u
#define PLAN_Y    196u
#define ARM_Y     232u
#define WIDTH     29u

static struct { char s[WIDTH]; uint32_t colour; } lines[5];
static uint32_t drawn[2];

NOFPU static char *put(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
    *p = 0;
    return p;
}

NOFPU static char *num(char *p, uint32_t u)
{
    char b[12];
    uint32_t n = 0;
    do {
        b[n++] = (char)('0' + u % 10u);
        u /= 10u;
    } while (u);
    while (n)
        *p++ = b[--n];
    *p = 0;
    return p;
}

NOFPU static void line(uint32_t n, const char *s, uint32_t colour)     /* only what differs, against flicker */
{
    for (uint32_t i = 0; i < WIDTH; i++) {
        const char c[2] = {*s ? *s++ : ' ', 0};
        if (c[0] == lines[n].s[i] && (c[0] == ' ' || colour == lines[n].colour))
            continue;
        lines[n].s[i] = c[0];
        ic_gfx_fill(4u + 12u * i, TOP + 6u + 22u * n, 12, 14, IC_COL_BG);
        ic_gfx_text(4u + 12u * i, TOP + 6u + 22u * n, c, 2, colour);
    }
    lines[n].colour = colour;
}

NOFPU static void button(uint32_t n, uint32_t y, uint32_t key, const char *s, uint32_t colour)
{
    if (drawn[n] == key)
        return;
    drawn[n] = key;
    ic_gfx_fill(BUTTON_X, y, 116, 30, IC_COL_BG);
    ic_gfx_frame(BUTTON_X, y, 116, 30, 0, IC_COL_FRAME);
    ic_gfx_text(BUTTON_X + 58u - 6u * (uint32_t)strlen(s), y + 8u, s, 2, colour);
}

NOFPU static void draw(void)
{
    static const char *const plans[PLANS] = {"GATE", "LEVEL", "KEY", "SOUND", "BURSTS", "SLOTS", "GRID"};
    const char *const states[] = {"NOT ARMED", plan < PLAN_KEY ? "ARMED, WAITING FOR DV TX" : "ARMED, WAITING FOR FM TX", "RUNNING", "DONE", plan == PLAN_GRID ? "STOPPED: TRANSMITTING" : "STOPPED: POWER OR BAND"};
    char b[64], *p;
    const uint32_t s = state, power = RF_POWER;
    if ((s != OFF && s != ARMED && s != RUNNING) || plan < PLAN_BURSTS || plan == PLAN_GRID)
        limit = 0;
    line(0, "TX TEST  DUMMY LOAD ONLY", IC_COL_WARN);
    line(1, states[s], s == ARMED || s == RUNNING ? IC_COL_ORANGE : s == REFUSED ? IC_COL_WARN : IC_COL_TEXT);
    if (plan != PLAN_GRID) {
        p = put(num(put(b, "TIME "), now / MS(1000u)), ".");
        num(put(num(p, now / MS(100u) % 10u), "  SWITCHED "), tx_switches);
        line(2, b, IC_COL_TEXT);
    }
    if (plan == PLAN_GRID) {                                     /* even ticks, 0 to 15 extra words; the digit: seen at which tick after, X = not always the same */
        p = b;
        for (uint32_t k = 0; k < 16u; k++) {
            char c = '-';
            for (uint32_t d = 0; d < 6u; d++)
                if (grid[0][0][k][d] + grid[1][0][k][d] + grid[2][0][k][d])
                    c = c == '-' ? (char)('1' + d) : 'X';
            *p++ = c;
        }
        num(put(p, "  BAD "), grid_bad);
        line(2, b, IC_COL_TEXT);
        const uint32_t windows = probe_last / WINDOW;
        if (windows >= 2u && windows != fitted)
            grid_result(windows), fitted = windows;
        if (fitted) {
            p = num(put(b, "STEP "), grid_step[0]);
            p = num(put(num(put(p, "/"), grid_step[1]), " FIT "), grid_fit[0] + grid_fit[1]);
            num(put(p, " P"), grid_pause);
        } else
            num(put(b, "PROBE "), probe_last);
    } else if (plan < PLAN_KEY) {
        p = num(put(b, "DSP "), swap(DSP_FIRST));
        num(put(p, " / "), swap(DSP_SECOND));
    } else
        num(put(num(put(b, "SOUND "), tx_halves), "  LOST "), tx_lost);
    line(3, b, dsp_ours ? IC_COL_ORANGE : plan >= PLAN_KEY && tx_lost ? IC_COL_WARN : IC_COL_TEXT);
    if (plan == PLAN_GRID)
        put(num(put(b, "TIME "), now / MS(1000u)), " S");
    else
        put(num(put(num(put(b, "RF POWER "), (power * 100u + 127u) / 255u), "%  LIMIT "), limit * 100u / 255u), "%");
    line(4, b, plan != PLAN_GRID && (power || limit) ? IC_COL_WARN : IC_COL_TEXT);
    button(0, PLAN_Y, plan + 1u, plans[plan], IC_COL_TEXT);
    button(1, ARM_Y, s == ARMED || s == RUNNING ? 2u : 1u, s == ARMED || s == RUNNING ? "STOP" : "ARM", IC_COL_ORANGE);
}

NOFPU static int hidden(void) { return ic_ui_two_bands() || ic_launcher_open(); }

NOFPU void on_tick(void)
{
    dsp();
    if (!started) {
        started = 1;
        if (!ic_overlay_open(0, IC_SCREEN_H))
            ic_log("txtest.no_overlay");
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
    if (!shown) {
        ic_gfx_fill(0, TOP, IC_SCREEN_W, IC_SCREEN_H - TOP, IC_COL_BG);
        ic_gfx_fill(0, TOP, IC_SCREEN_W, 1, IC_COL_FRAME);
        memset(lines, ' ', sizeof lines);
        drawn[0] = drawn[1] = 0;
    }
    draw();
    if (!shown) {
        ic_overlay_window(TOP, IC_SCREEN_H - TOP);
        ic_overlay_show(1);
        shown = 1;
    }
}

NOFPU void on_touch(void)                                        /* as dmr-rx: our rows' touches stay with us */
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
    const uint32_t busy = state == ARMED || state == RUNNING;
    if (x < BUTTON_X) {
        if (y >= ARM_Y && !busy && (plan == PLAN_BURSTS || plan == PLAN_SLOTS)) {     /* 0, 20, 50, 100 % */
            state = OFF;                                         /* a result on the screen goes, or it would set the limit back */
            limit = limit == 0u ? 51u : limit == 51u ? 128u : limit == 128u ? 255u : 0u;
        }
        return;
    }
    if (y >= ARM_Y)
        state = busy ? OFF : ARMED;
    else if (y >= PLAN_Y && !busy)
        plan = (plan + 1u) % PLANS;
}

/* ---- for the PC ---- */

/* The CI-V table's entry of 1A D6: flags, set, READ, check. The program runs from RAM, and so does this table. A read function gets
 * the place for its answer and returns the end of it. Text only: FA to FF mean something in CI-V. At most 110 characters. */
#define CIV_READ    (*(volatile uint32_t *)0x202E974Cu)
#define CIV_STOCK   0x2001B874u
enum { SHOWN = 40 };

NOFPU static uint8_t *civ_answer(uint8_t *out)
{
    const uint32_t over = probe_last, values[] = {plan, state, limit, RF_POWER, tx_runs, now, tx_switches, tx_lost, over};
    char *p = put((char *)out, "TXTEST 1");
    for (uint32_t i = 0; i < sizeof values / sizeof *values; i++)
        p = num(put(p, " "), values[i]);
    p = put(p, " ");
    for (uint32_t i = over > SHOWN ? over - SHOWN : 0u; i < over; i++)      /* the last of them is probe number `over` - 1 */
        *p++ = (char)('0' + probe_seen[i % RING]);
    return (uint8_t *)p;
}

NOFPU static void civ_ours(uint32_t ours)
{
    const uint32_t from = ours ? CIV_STOCK : (uint32_t)civ_answer;
    if (CIV_READ == from)                                        /* never over somebody else's */
        CIV_READ = ours ? (uint32_t)civ_answer : CIV_STOCK;
}

NOFPU void on_launch(void)
{
    state = OFF;
    limit = 0;
    on = !on;
    civ_ours(on);
    ic_log(on ? "txtest.on" : "txtest.off");
}

NOFPU void on_stop(void)                                         /* our hooks may not run again: put everything back here */
{
    state = OFF;
    on = 0;
    civ_ours(0);
    if (changed)
        restore();
    dsp();
}
