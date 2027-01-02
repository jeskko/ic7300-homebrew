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
 *   SLOTS  FM  20 s, bursts as in BURSTS, and the radio keyed without a carrier. From the moment stock begins to transmit:
 *              0 - 1 no carrier (CW mode, no mark), 1 - 2 steady with the noise of BURSTS, 2 - 17.6 bursts, but FM comes 2 (2 - 5.9),
 *              1 (- 9.8), 1.5 (- 13.7) and 2 ms (- 17.6) after the mark; then no carrier until stock has ended, and 20 ms more.
 *              In the first 65 bursts 0 to 12 words without any change go out before the mark, so that some marks miss their step:
 *              a recording then shows whether the carrier follows the step that we think it does
 *   TIMING FM  12 s, in time with somebody else. While armed the app listens to a DMR handheld in direct mode and notes when its bursts
 *              come. Once stock transmits: no carrier until 1 s, then bursts as in SLOTS (FM 1.5 ms after the mark) in the middle between
 *              two of the handheld's, until 12 s; then no carrier until stock has ended. Without a handheld heard in the last 2 s it does nothing
 *   CALL   FM  a finished call from the card, IC-9700/DMR/CALL.SND (../dmr-tx/test/call_file.py makes it: sound already corrected for the FM
 *              path). No carrier until 1 s, then its bursts, FM 1.5 ms after the mark and for 29 ms, then no carrier until stock has ended
 *   GRID   receive, nobody may transmit: when does the FPGA take over what was sent? Until STOP, 10 min at most: a commit every 16 ms
 *              without any change in the words, after 0 to 15 of stock's pauses between words and on odd and even ticks; then reads
 *              which commit the FPGA has. Shows where its steps of 0.5 ms are now and how fast they move
 *
 * The FPGA takes over what was sent in steps of 0.5 ms of its own clock, which also gives the sound its pace. Our ticks are the
 * processor's; the two part by 13 us a second. BURSTS and SLOTS are planned in steps, and each edge goes out on the tick that
 * gets it there near the middle between two steps. For that the app finds the steps while it is armed (6 s or more; a transmission
 * before that is left alone), and goes on with one commit in every gap.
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
#include "dmr.h"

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
#define QUEUE_IN    (*(const volatile uint8_t *)0x204B7638u)     /* of the 74 places; equal = nothing waits */
#define QUEUE_OUT   (*(const volatile uint8_t *)0x204B7639u)
#define QUEUE_BUSY  (*(const volatile uint8_t *)0x204109B8u)
#define CW          0x020000u
#define DMA8_STATUS (*(const volatile uint32_t *)0xE8200424u)    /* DX_IF, the receiver's IF; bits as below, but bit 7 = which half is being filled */
#define DMA8_LEFT   (*(const volatile uint32_t *)0xE8200420u)
#define IF_BUFFER   0x204AC640u                                  /* two halves of 36 samples, 4 words each: MAIN, SUB, 0, 0 */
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
#define DARK_END    (plan == PLAN_TIMING ? MS(12000u) : plan == PLAN_CALL ? MS(1020u) + call_bursts * MS(60u) : MS(17600u))      /* SLOTS, TIMING, CALL */
#define LINGER      MS(20u)                                      /* SLOTS: FM again only when stock's own ramp is surely over */
#define PATIENCE    MS(180000u)                                  /* armed, and nobody transmits */

enum { PLAN_GATE, PLAN_LEVEL, PLAN_KEY, PLAN_SOUND, PLAN_BURSTS, PLAN_SLOTS, PLAN_GRID, PLAN_TIMING, PLAN_CALL, PLANS };
#define DARK_PLAN   (plan == PLAN_SLOTS || plan == PLAN_TIMING || plan == PLAN_CALL)          /* keyed without a carrier */
enum { OFF, ARMED, RUNNING, DONE, REFUSED };

static volatile uint32_t limit;                                  /* the RF power the next run may have; 0 again after it */
static volatile uint32_t on, plan, state, now;                   /* now: ticks since the carrier came on */
static uint32_t changed;                                         /* which words are ours at the moment: 1 = +0x600, 2 = +0x620, 8 = +0x704 */
static uint32_t last_gate, settle, waited, lingers, seen_600, seen_704;
static uint32_t dsp_ours;                                        /* the values are ours */
static uint16_t stock_first, stock_second;
static uint32_t at, last_half;                                   /* DR_MOD: the next sample of our sound */
static int32_t ours_first, ours_last;                            /* in the half we filled last */
static uint32_t shown, started, epoch, touching, unfound;       /* refused because 1 the steps weren't known, 2 no handheld was heard, 3 there is no call */
enum { CALL_MOST = 250, CALL_ROOM = (CALL_MOST + 2) * 720 };      /* bursts, 15 s; samples of 12 kHz */
static int16_t *call;
volatile uint32_t call_bursts, call_samples;                    /* 0 = not read, or not good */
static volatile uint32_t call_tried;

/* for the test and the screen */
volatile uint32_t tx_switches, tx_dsp, tx_runs, tx_halves, tx_lost, tx_zero, tx_late;    /* tx_late: edges that weren't taken over at their step; tx_zero: the sample that left at 0.9 s, BURSTS */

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
    if (DARK_PLAN)                                               /* from before the gate opens to after it has closed */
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

/* ---- the FPGA's steps (tried on a recording of the radio first) ---- */

#define US(x)       ((int32_t)(x) * 1048576)                     /* times here: us * 2^20; a tick is 250 us, a step 500 */
#define STEP        US(500)
#define TICK        US(250)
#define PACE        (-3487)                                      /* how much a step moves from tick to tick: -13.3 us a second, measured */
#define PACE_MOST   10486                                        /* 40 us a second */
enum { FIRST = 199, PAUSE = 39, EDGE = FIRST + 2 * PAUSE };      /* us until a commit counts: alone, for each word before it, for our edges */
enum { RING = 64, FOUND = 400, HOLD = 300, NEVER = 99 };

static uint32_t clock;                                           /* ticks, all the time */
volatile int32_t step_in = STEP, step_pace = PACE;               /* from this tick to the next step; how that changes with each tick */
static uint32_t step_no;                                         /* the next step's number */
static uint32_t step_miss = 32768, step_since, step_tries;       /* share of wrong forecasts * 65536; observations since we began; beginnings */
static uint32_t sent_at, sent_as = NEVER, sent_edge;             /* the commit being watched */
static int32_t sent_there, sent_for;                             /* when it gets there, and the step meant for it, from the tick it was sent */
volatile uint32_t probe_last, probe_bad, probe_run;              /* how many were watched; spoilt by stock's own words; the first of this run */
static volatile uint8_t probe_seen[RING];                        /* the last ones: seen at the 1st to 5th tick after, or later; 0 = spoilt */

NOFPU static uint32_t found(void) { return step_since >= FOUND && step_miss < 6554u; }

NOFPU static void step_tick(void)
{
    clock++;
    step_in += step_pace - TICK;
    if (step_in <= 0)
        step_in += STEP, step_no++;
}

NOFPU static void watch_over(uint32_t seen)
{
    if (!seen)
        probe_bad++;
    probe_seen[probe_last % RING] = (uint8_t)seen;
    probe_last++;
    sent_as = NEVER;
}

/* just committed, after `words` other words */
NOFPU static void watch(uint32_t words, uint32_t edge, int32_t step)
{
    if (sent_as != NEVER)
        watch_over(0);
    sent_as = WANT_COMMIT, sent_at = clock, sent_edge = edge, sent_for = step;
    sent_there = US(FIRST) + (int32_t)words * US(PAUSE);
}

/* The commit was seen n ticks after it was sent. So the first step after it got there lies in the last of these ticks. Where our
 * forecast says something else, it moves a little. */
NOFPU static void watch_tick(void)
{
    const uint32_t n = clock - sent_at;
    if (sent_as == NEVER || !n)
        return;
    if (WANT_COMMIT != sent_as) {
        watch_over(0);
        return;
    }
    if (((TAKEN ^ sent_as) & 15u) && n < 6u)
        return;
    watch_over(n < 6u ? n : 6u);
    const int32_t seen = (int32_t)(n < 6u ? n : 6u) * TICK, low = seen - TICK > sent_there ? seen - TICK : sent_there;
    const int32_t high = seen < sent_there + STEP ? seen : sent_there + STEP;
    if (sent_edge && (sent_for + US(60) < seen - TICK || sent_for - US(60) > seen))
        tx_late++;
    if (low > high)
        return;
    int32_t x = step_in + seen;
    while (x > sent_there + STEP)
        x -= STEP;
    while (x <= sent_there)
        x += STEP;
    int32_t e = x < low ? low - x : x > high ? high - x : 0;
    if (e > STEP / 2)
        e -= STEP;
    if (e < -STEP / 2)
        e += STEP;
    step_miss = (uint32_t)((int32_t)step_miss + (((e > US(20) || e < -US(20) ? 65536 : 0) - (int32_t)step_miss) >> 6));
    step_since++;
    e = e > US(60) ? US(60) : e < -US(60) ? -US(60) : e;
    step_in += e >> 4;
    if (step_since > HOLD || step_tries >= 6u)                   /* first the place alone: the pace is known well from a radio. Twice round without success: another pace? */
        step_pace += e / 131072;
    step_pace = step_pace > PACE_MOST ? PACE_MOST : step_pace < -PACE_MOST ? -PACE_MOST : step_pace;
    if (step_since >= 160u && step_miss > 16384u && (state != RUNNING || plan == PLAN_GRID)) {     /* settled in a wrong place, from where the corrections don't lead out: begin somewhere else */
        step_in += US(170);
        step_pace = PACE, step_miss = 32768u, step_since = 0, step_tries++;
    }
    if (step_in <= 0)
        step_in += STEP, step_no++;
    else if (step_in > STEP)
        step_in -= STEP, step_no--;
}

NOFPU static uint32_t sound_word(void) { return changed & 8u ? OUR_SOUND : SENT(0x704u); }      /* what the FPGA has there already */

/* a commit that changes nothing, after 0 to 15 words that change nothing */
NOFPU static void probe(uint32_t words)
{
    if (QUEUE_IN != QUEUE_OUT || QUEUE_BUSY || ((TAKEN ^ SENT_COMMIT) & 15u)) {
        watch_over(0);
        return;
    }
    for (uint32_t n = 0; n < words; n++)
        queue(sound_word(), FPGA + 0x704u);
    commit();
    watch(words, 0, 0);
}

enum { PROBE = 64 };                                             /* in receive: ticks from one to the next. Number i: on tick 8 or 9, i / 2 mod 16 words */

NOFPU static void probes(uint32_t t)
{
    const uint32_t i = t / PROBE;
    if (t % PROBE == 8u + (i & 1u))
        probe(i >> 1 & 15u);
}

/* Is this the tick for something that shall count from a step on? Each step has one; -> that step's number, and when it comes */
static uint32_t step_sent, step_base;                            /* the last one we had; the one at which the plan began */
NOFPU static uint32_t step_turn(int32_t *when)
{
    int32_t x = step_in;
    uint32_t n = step_no;
    while (x - US(EDGE) < US(60))
        x += STEP, n++;
    if (x - US(EDGE) >= US(375) || (int32_t)(n - step_sent) <= 0)
        return 0;
    step_sent = n;
    *when = x;
    return 1;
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
    static const uint8_t lead[4] = {8, 4, 6, 8};                 /* ticks from the mark to FM: even, two to a step, as all the others */
    const uint32_t fm = MS(31u) + 2u;
    if (now < MS(1000u) || now >= DARK_END)
        return TONE | AS_CW | (now >= MS(998u) && now < MS(1000u) ? 0u : NO_MARK);
    if (now < MS(2000u))
        return TONE;
    const uint32_t t = (now - MS(2000u)) % MS(60u), part = (now - MS(2000u)) / MS(3900u);
    return TONE | (t < fm ? AS_CW : 0u) | (t < fm - lead[part] ? NO_MARK : 0u);
}

NOFPU static uint32_t timing_state(void)                         /* `now` began at a multiple of 60 ms of our slot's own time */
{
    const uint32_t t = now % MS(60u), fm = MS(31u) + 2u;
    if (now < MS(1020u) || now >= DARK_END)
        return TONE | AS_CW | NO_MARK;
    return TONE | (t < fm ? AS_CW : 0u) | (t < fm - 6u ? NO_MARK : 0u);
}

/* The sound stops with the command that ends the carrier, and the burst's last symbol ends 0.4 ms after the gap's old beginning: FM until 0.5 ms */
NOFPU static uint32_t call_state(void)
{
    if (now >= MS(1080u) && now < DARK_END + 2u && now % MS(60u) < 2u)
        return TONE;
    return now >= DARK_END ? TONE | AS_CW | NO_MARK : timing_state();
}

/* turn: this is a step's tick, and the step comes in `when`. Without it only what stock has overwritten is sent again */
NOFPU static void key_plan(uint32_t turn, int32_t when)
{
    const uint32_t what = plan == PLAN_SLOTS ? slot_state() : plan == PLAN_TIMING ? timing_state() : plan == PLAN_CALL ? call_state() : plan == PLAN_BURSTS ? burst_state() : key_state();
    uint32_t diff = what ^ last_gate;
    if (plan >= PLAN_BURSTS && (!changed || SENT(0x600u) != seen_600 || SENT(0x704u) != seen_704)) {
        seen_600 = SENT(0x600u), seen_704 = SENT(0x704u);        /* all of it, at the start and should stock send its own in between */
        diff = AS_CW | NO_MARK | TONE;
        turn = 0;
    }
    if (!diff)
        return;
    uint32_t words = 2;
    if (plan >= PLAN_BURSTS && diff & (AS_CW | NO_MARK)) {
        diff |= AS_CW;                                           /* always both words, so that all edges take equally long */
        if (plan == PLAN_SLOTS && turn && !(what & NO_MARK) && what & AS_CW && now >= MS(2000u) && now < MS(5900u))
            for (uint32_t n = (now - MS(2000u)) / MS(60u) % 13u; n; n--, words++)
                queue(OUR_SOUND, FPGA + 0x704u);
    }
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
    if (turn)
        watch(words, words == 2u, when);
}

NOFPU static int32_t call_sound(uint32_t n)                      /* the file's first sample leaves at 0.96 s */
{
    const int32_t k = (int32_t)(n - tx_zero) - 2880, m = k >> 2, last = (int32_t)call_samples;
    int32_t sum = 0;
    if (!tx_zero || k < 0 || m >= last)
        return 0;
    for (int32_t j = 0; j < 8; j++)
        if (m + j >= 3 && m + j - 3 < last)
            sum += call[m + j - 3] * between[k & 3][j];
    return sum / 3 * 2;                                          /* 16384 * 2 / 3 = 10922: 16 bits are 1/6 of the range */
}

NOFPU static int32_t sound(uint32_t n)                           /* sample n of our sound, at this moment of the plan */
{
    const int32_t t = (int32_t)(now / 4u), low = sine[n * 3u % 4800u], tone = sine[n * 100u % 4800u];
    if (plan == PLAN_CALL)
        return call_sound(n);
    if (plan >= PLAN_BURSTS) {
        const int32_t k = (int32_t)(n - tx_zero) - 4800;         /* from 1 s on, counted in samples: now only says when to begin */
        return !tx_zero || k < 0 || k >= 48 * (plan == PLAN_TIMING ? 11000 : plan == PLAN_SLOTS ? 16600 : 17800) ? 0 : noise[(uint32_t)k % 4769u] * (k < 48 * 14200 || plan == PLAN_SLOTS ? 600 : 300);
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

/* ---- TIMING: when do the handheld's bursts come? ----
 * Times here: 1/256 of a sample of 48 kHz, in a circle of 60 ms. The IF has the same clock as the steps (so do all samples from and
 * to the FPGA), so the number of the sample that arrives with step 0 stays the same: `zero`. Then a sync found in the IF is so and
 * so many samples after a step whose number divides by 120, and our bursts can be planned in steps from there on. */
enum { CIRCLE = 2880 * 256, STEP_LONG = 24 * 256, IF_RING = 16384, SYNCS = 3 };
#define CENTRE      564634                                       /* the middle of our burst in the plan's 60 ms: FM at 31.5 ms, 0.7 ms, half of 27.5 ms */
#define DELAY       19022                                        /* from aerial to IF buffer and from a step to the aerial, together: 1.548 ms, measured against a DP4800 */
static int16_t *volatile if_ring;
static volatile uint32_t if_wr, zero_n;
static uint32_t if_half = 2, if_clock;
volatile int32_t zero, slot_at, slot_fine, zero_start;           /* zero * 64; the middle of the handheld's bursts after step 0; what the steps are too coarse for */
volatile uint32_t slot_good, slot_clock, slot_syncs, if_missed;  /* syncs at the same place; tick of the last one */

NOFPU static int32_t around(int32_t x)                           /* the short way round the circle */
{
    x %= CIRCLE;
    return x >= CIRCLE / 2 ? x - CIRCLE : x < -CIRCLE / 2 ? x + CIRCLE : x;
}

NOFPU static uint32_t heard(void) { return slot_good >= SYNCS && clock - slot_clock < MS(2000u); }

/* Which half is being filled tells that the other is done. Not bit 6, "a half is done": stock's handler runs after us in the same
 * interrupt and clears it, also for a half that ended since we looked. A half is 3 ticks, so none is missed unless the ticks stop. */
NOFPU static void listen(void)
{
    int16_t *const r = if_ring;
    const uint32_t s = DMA8_STATUS, half = s & 0x80u ? 0u : 1u;
    if (!r)
        return;
    if ((s & 1u) && half != if_half) {
        const uint32_t from = IF_BUFFER + half * 576u, gone = if_half > 1u ? 0u : (clock - if_clock) / 6u * 2u;
        if_missed += gone;
        if_wr += 36u * gone;
        if_half = half;
        if_clock = clock;
        for (uint32_t a = from; a < from + 576u; a += 32u)
            __asm__ volatile("mcr p15, 0, %0, c7, c6, 1\n\tdmb" :: "r"(a) : "memory");
        const volatile uint32_t *p = (const volatile uint32_t *)from;
        uint32_t w = if_wr;
        for (uint32_t i = 0; i < 36u; i++, w++)
            r[w % IF_RING] = (int16_t)(p[4u * i] >> 16);
        if_wr = w;
    }
    uint32_t left, status;
    do {
        status = DMA8_STATUS;
        left = DMA8_LEFT;
    } while ((DMA8_STATUS ^ status) & 0x80u);
    const uint32_t n = if_wr + ((status & 0x80u ? 0u : 1u) != if_half ? 36u : 0u) + (576u - left) / 16u;      /* the one arriving now */
    const int32_t x = (int32_t)(n % 2880u) * 256 + (step_in >> 8) * 3 / 1000 - (int32_t)(step_no % 120u) * STEP_LONG;
    if (!found() || if_half > 1u)
        zero_n = 0;
    else if (!zero_n)
        zero = around(x) * 64, zero_n = 1;
    else {
        zero += around(x - zero / 64);
        zero_n++;
    }
}

static void sync_heard(const struct dmr *d, uint32_t from)       /* `from`: the IF sample that was the receiver's first */
{
    slot_syncs++;
    if (d->source_type != 1 || zero_n < MS(100u))
        return;
    /* The middle of the sync is that of the burst: 11.5 symbols of 5 samples after the first. The filters of dmr.c take 82.5 samples of 48 kHz */
    const int32_t n = (int32_t)((from + 2u * d->sync_at) % 2880u) * 256 + (int32_t)((2.0f * d->sync_frac + 2.0f * 57.5f + 1.0f - 82.5f) * 256.0f);
    const int32_t x = around(n - zero / 64), e = around(x - slot_at);
    if (slot_good && e > -5 * 256 && e < 5 * 256) {
        slot_at = around(slot_at + e / 4);
        slot_good++;
    } else {
        slot_at = x;
        slot_good = 1;
    }
    slot_clock = clock;
}

static uint32_t call_read(int h)                                 /* -> bursts */
{
    struct { char name[8]; uint32_t bursts, samples; } head;
    if (ic_file_read(h, &head, sizeof head) != (int)sizeof head || memcmp(head.name, "DMRCALL1", 8) || !head.bursts || head.bursts > CALL_MOST ||
        head.samples < head.bursts * 720u || head.samples > CALL_ROOM)
        return 0;
    for (uint32_t done = 0, n; done < 2u * head.samples; done += n) {
        n = 2u * head.samples - done > 8192u ? 8192u : 2u * head.samples - done;
        if (ic_file_read(h, (char *)call + done, n) != (int)n)
            return 0;
    }
    call_samples = head.samples;
    return head.bursts;
}

static void call_load(void)
{
    if (!call && !(call = ic_alloc(2u * CALL_ROOM))) {
        ic_log("txtest.no_memory");
        return;
    }
    const int h = ic_file_open("C:\\IC-705\\DMR\\CALL.SND", 0);    /* IC-9700\DMR on the card: the SDK changes the folder */
    if (h < 0)
        return;
    const uint32_t bursts = call_read(h);
    ic_file_close(h);
    __asm__ volatile("dmb" ::: "memory");
    call_bursts = bursts;
    ic_log_u32("txtest.call", bursts);
}

static void worker(void *arg)
{
    (void)arg;
    struct memory { struct dmr d; int16_t ring[IF_RING]; } *all = ic_alloc(sizeof *all);     /* more than 32 KiB: cached */
    uint32_t running = 0, rd = 0, from = 0, seen = 0, hz = 0;
    if (!all) {
        ic_log("txtest.no_memory");
        return;
    }
    if_ring = all->ring;
    while (!ic_module_stopping()) {
        if (on && plan == PLAN_CALL && !call_tried) {
            call_load();
            call_tried = 1;
        }
        if (!on || plan != PLAN_TIMING || state != ARMED) {
            running = 0;
            ic_sleep_ms(20);
            continue;
        }
        if (!running || hz != ic_frequency_hz() || if_wr - rd > IF_RING - 960u) {
            running = 1;
            hz = ic_frequency_hz();
            dmr_init(&all->d);
            seen = slot_good = 0;
            from = rd = (if_wr + 1u) & ~1u;
        }
        if ((int32_t)(if_wr - rd) < 480) {
            ic_sleep_ms(3);
            continue;
        }
        const uint32_t at_ = rd % IF_RING, n = IF_RING - at_ < 480u ? IF_RING - at_ : 480u;       /* even, as rd and the ring are */
        dmr_feed(&all->d, all->ring + at_, 1, n);
        rd += n;
        if (all->d.syncs != seen) {
            seen = all->d.syncs;
            sync_heard(&all->d, from);
        }
    }
    if_ring = 0;
}

/* The step at which the plan's 60 ms begin, so that the middle of our bursts is 30 ms after that of the handheld's */
NOFPU static void slot_begin(void)
{
    int32_t x = around(slot_at + CIRCLE / 2 - DELAY - CENTRE);
    if (x < 0)
        x += CIRCLE;
    const int32_t b = (x + STEP_LONG / 2) / STEP_LONG;
    slot_fine = x - b * STEP_LONG;
    zero_start = zero / 64;
    step_base = step_no - (step_no + 120u - (uint32_t)b % 120u) % 120u;
}

/* BURSTS, SLOTS and TIMING: `now` counts two for each step */
NOFPU static void step_plan(uint32_t turn, int32_t when)
{
    if (turn)
        now = 2u * (step_sent - step_base);
    key_plan(turn, when);
    const uint32_t first = plan == PLAN_TIMING || plan == PLAN_CALL ? MS(1020u) : MS(2000u);
    if (!turn || !(last_gate & NO_MARK) || now < first || now >= DARK_END)
        return;
    const uint32_t k = (now - first) / MS(60u), t = (now - first) % MS(60u);
    if (t == MS(10u) + 2u * (k & 1u))                            /* in the gap: keep to the steps */
        probe(k >> 1 & 15u);
}

NOFPU void on_time(void)
{
    step_tick();
    watch_tick();
    if (on && plan == PLAN_TIMING)
        listen();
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
            tx_runs++;
            state = RUNNING;
        }
        if (now >= MS(600000u))
            state = DONE;
        else
            probes(now++);
        return;
    }
    if (!stock_sends()) {
        if (s == RUNNING) {                                      /* the end of the transmission */
            if (DARK_PLAN && now >= DARK_END && !(SENT(0x600u) & GATE) && lingers++ < LINGER)
                return;
            restore();
            state = DONE;
            settle = MS(2u);
        } else if (++waited >= PATIENCE)
            state = OFF;
        else if (plan >= PLAN_BURSTS && !(SENT(0x600u) & SENDING))
            probes(waited);
        return;
    }
    const uint32_t hz = ic_frequency_hz();
    if (s == ARMED)
        unfound = plan >= PLAN_BURSTS && !found() ? 1u : plan == PLAN_TIMING && !heard() ? 2u : plan == PLAN_CALL && !call_bursts ? 3u : 0u;
    if (!on || unfound || (SENT(0x610u) & 0xFFu) > limit || RF_POWER > limit || hz < 430000000u || hz > 440000000u) {
        restore();
        state = REFUSED;
        settle = MS(2u);
        return;
    }
    if (s == ARMED) {
        now = tx_late = 0;
        step_base = step_sent = step_no;
        if (plan == PLAN_TIMING)
            slot_begin();
        probe_run = probe_last;
        last_gate = at = lingers = 0;
        last_half = 2;
        tx_halves = tx_lost = tx_zero = 0;
        tx_runs++;
        state = RUNNING;
    }
    int32_t when = 0;
    uint32_t turn = 0;
    if (plan == PLAN_GATE)
        gate_plan();
    else if (plan == PLAN_KEY)
        key_plan(0, 0);
    else if (plan >= PLAN_BURSTS)
        turn = step_turn(&when), step_plan(turn, when);
    else if (plan == PLAN_SOUND && (!(changed & 8u) || SENT(0x600u) != seen_600 || SENT(0x704u) != seen_704)) {
        seen_600 = SENT(0x600u), seen_704 = SENT(0x704u);        /* again, should stock send its own in between */
        queue(seen_600 | QUIET, FPGA + 0x600u);
        queue(OUR_SOUND, FPGA + 0x704u);
        changed |= 9u;
        commit();
    }
    if (plan >= PLAN_KEY)
        fill();
    if (turn && !tx_zero && now >= MS(900u))                     /* the sample that leaves with this step */
        tx_zero = leaving() + ((uint32_t)when >> 20) * 6u / 125u + (plan == PLAN_TIMING ? (uint32_t)((slot_fine + 128) >> 8) : 0u);
    if (plan < PLAN_BURSTS)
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
    static const char *const plans[PLANS] = {"GATE", "LEVEL", "KEY", "SOUND", "BURSTS", "SLOTS", "GRID", "TIMING", "CALL"};
    const char *const states[] = {"NOT ARMED", plan < PLAN_KEY ? "ARMED, WAITING FOR DV TX" : plan >= PLAN_BURSTS && !found() ? "ARMED, FINDING THE STEPS" : plan == PLAN_TIMING && !heard() ? "ARMED, NO HANDHELD HEARD" : "ARMED, WAITING FOR FM TX", "RUNNING", "DONE", plan == PLAN_GRID ? "STOPPED: TRANSMITTING" : unfound == 3u ? "STOPPED: NO CALL" : unfound == 2u ? "STOPPED: NO HANDHELD HEARD" : unfound ? "STOPPED: NO STEPS YET" : "STOPPED: POWER OR BAND"};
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
    if (plan == PLAN_GRID) {
        const int32_t pace = step_pace / 262 * 10;               /* us in 100 s * 10: 2^20 / 4000 ticks = 262 */
        p = num(put(b, "STEP "), (uint32_t)step_in >> 20);
        p = num(put(p, pace < 0 ? "  PACE -" : "  PACE "), (uint32_t)(pace < 0 ? -pace : pace) / 10u);
        put(p, found() ? "  FOUND" : "  ...");
        line(2, b, IC_COL_TEXT);
        num(put(num(put(num(put(b, "PROBES "), probe_last), " BAD "), probe_bad), " MISS "), step_miss * 100u >> 16);
    } else if (plan < PLAN_KEY) {
        p = num(put(b, "DSP "), swap(DSP_FIRST));
        num(put(p, " / "), swap(DSP_SECOND));
    } else
        num(put(num(put(num(put(b, "SOUND "), tx_halves), " LOST "), tx_lost), " LATE "), tx_late);
    if (plan == PLAN_TIMING && s != RUNNING && s != DONE)
        num(put(num(put(b, "SYNCS "), slot_syncs), "  IN STEP "), slot_good);
    if (plan == PLAN_CALL && s != RUNNING && s != DONE) {
        if (call_bursts)
            put(num(put(num(put(b, "CALL.SND: "), call_bursts), " BURSTS, "), (call_bursts * 6u + 50u) / 100u), " S");
        else
            put(b, call_tried ? "NO GOOD DMR/CALL.SND" : "READING THE CARD");
    }
    line(3, b, dsp_ours ? IC_COL_ORANGE : plan >= PLAN_KEY && plan != PLAN_GRID && (tx_lost || tx_late) ? IC_COL_WARN : IC_COL_TEXT);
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
        ic_log_u32("txtest.thread", ic_thread_start(worker, 0, 16384));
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
        if (y >= ARM_Y && !busy && (plan == PLAN_BURSTS || DARK_PLAN)) {     /* 0, 20, 50, 100 % */
            state = OFF;                                         /* a result on the screen goes, or it would set the limit back */
            limit = limit == 0u ? 51u : limit == 51u ? 128u : limit == 128u ? 255u : 0u;
        }
        return;
    }
    if (y >= ARM_Y) {
        if (!busy) {                                             /* the steps are looked for anew */
            if (!found())
                step_pace = PACE;
            step_since = step_tries = probe_last = probe_bad = probe_run = now = waited = 0;
            step_miss = 32768u;
            slot_good = slot_syncs = zero_n = if_missed = 0;
            if_half = 2;
        }
        unfound = 3;
        state = busy ? OFF : plan == PLAN_CALL && !call_bursts ? REFUSED : ARMED;
    } else if (y >= PLAN_Y && !busy)
        plan = (plan + 1u) % PLANS;
}

/* ---- for the PC ---- */

/* The CI-V table's entry of 1A D6: flags, set, READ, check. The program runs from RAM, and so does this table. A read function gets
 * the place for its answer and returns the end of it. Text only: FA to FF mean something in CI-V. At most 110 characters. */
#define CIV_READ    (*(volatile uint32_t *)0x202E974Cu)
#define CIV_STOCK   0x2001B874u
enum { SHOWN = 32 };

NOFPU static char *number(char *p, int32_t v) { return num(put(p, v < 0 ? "-" : ""), (uint32_t)(v < 0 ? -v : v)); }

NOFPU static uint8_t *civ_answer(uint8_t *out)
{
    const uint32_t over = probe_last;
    const int32_t pace = step_pace;
    const uint32_t values[] = {plan, state, limit, RF_POWER, tx_runs, now, tx_switches, tx_lost, tx_late, over, probe_run, found(), (uint32_t)step_in >> 20};
    char *p = put((char *)out, "TXTEST 3");
    for (uint32_t i = 0; i < sizeof values / sizeof *values; i++)
        p = num(put(p, " "), values[i]);
    p = num(put(p, pace < 0 ? " -" : " "), (uint32_t)(pace < 0 ? -pace : pace));
    p = put(p, " ");
    if (plan == PLAN_TIMING) {                                   /* instead of the observations */
        const uint32_t age = (clock - slot_clock) / 4u;
        p = number(put(num(put(num(put(number(p, slot_at), ","), slot_good), ","), slot_good && age < 60000u ? age : 60000u), ","), slot_fine);
        p = num(put(number(put(p, ","), around(zero / 64 - zero_start)), ","), if_missed);
        return (uint8_t *)p;
    }
    for (uint32_t i = over > SHOWN ? over - SHOWN : 0u; i < over; i++)      /* the last of them is number `over` - 1 */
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
    if (!on)
        call_bursts = call_tried = 0;                            /* read again: the card may be another one */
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
