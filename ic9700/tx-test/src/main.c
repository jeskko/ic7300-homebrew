/* TX TEST: how the IC-9700 switches its carrier and sets its deviation. An app for JJ1BBY's ic_cfw_apps on an IC-9700 with
 * Japanese firmware 1.50. For a DUMMY LOAD at the lowest power. MIT.
 *
 * The app never keys the radio. Somebody starts a D-STAR transmission (../dmr-tx/test/radio_capture.py does, with its checks),
 * and the app, once armed, changes that one transmission at fixed times after the carrier came on:
 *
 *   GATE     1.0 - 3.0 s  word +0x600 bit 4 (carrier gate) off and on every 30 ms
 *            3.5 - 5.5 s  bit 16 (CW mark) on and off every 30 ms
 *            6.0 - 8.0 s  bit 4 again, with the CW rise time at its longest (+0x620 bits 24, 25 = 3, which is 8 ms)
 *   LEVEL    2 - 4 s      third value of the D-STAR DSP's command 12 30 = 22000 (stock 11000)
 *            4 - 6 s      the same = 32767
 *            7 - 9 s      first value = 0x3000 (stock 0x6000)
 *   3RD PRE  third value = 22000 from before the transmission to its end, should the DSP read it only at the start
 *   1ST PRE  first value = 0x3000, the same way
 *
 * It acts only while stock firmware itself transmits in DV, in 430-440 MHz, with the RF power at 0. It lets go at the end of
 * the transmission, or when any of that stops being true; then it must be armed again.
 *
 * The gate: the "on" value is always the word stock sent last, read at that moment. Stock stores a word before it queues it,
 * and we run in an interrupt, so we can't switch on after stock has switched off. Addresses: notes/ic9700-dmr-tx.md. */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"

#define NOFPU __attribute__((target("general-regs-only")))       /* interrupts and ui.tick must leave the FPU alone */

/* What stock sent to the FPGA last (a copy in RAM), and what it wants to send: J and E 1.50 */
#define SENT(reg)   (*(const volatile uint32_t *)(0x204B6A9Cu + (reg)))
#define WANT_COMMIT (*(volatile uint32_t *)0x204B6DD8u)          /* +0x73c */
#define SENT_COMMIT (*(volatile uint32_t *)0x204B71D8u)
#define FPGA        0x04000000u
#define GATE        0x10u
#define MARK        0x10000u
#define SENDING     0x800000u
#define RISE        0x3000000u                                   /* in +0x620 */
#define queue       ((void (*)(uint32_t value, uint32_t address))0x200FC584u)
#define set_first   ((void (*)(uint32_t))0x2020D2C0u)            /* command 12 30, sent from the main loop */
#define set_third   ((void (*)(uint32_t))0x2020D320u)
#define DSP_FIRST   (*(const volatile uint16_t *)0x20664036u)    /* big-endian */
#define DSP_THIRD   (*(const volatile uint16_t *)0x2066403Au)
#define RF_POWER    (*(const volatile uint8_t *)0x20410624u)     /* the setting, 0-255 */

#define MS(n)       ((n) * 4u)                                   /* the hook runs every 0.25 ms */
#define HALF        MS(30u)
#define PATIENCE    MS(180000u)                                  /* armed, and nobody transmits */

enum { PLAN_GATE, PLAN_LEVEL, PLAN_THIRD, PLAN_FIRST, PLANS };
enum { OFF, ARMED, RUNNING, DONE, REFUSED };

static volatile uint32_t on, plan, state, now;                   /* now: ticks since the carrier came on */
static uint32_t changed;                                         /* which words are ours at the moment: 1 = +0x600, 2 = +0x620 */
static uint32_t last_gate, settle, waited;
static uint32_t dsp_ours;                                        /* 1 first, 2 third value are ours */
static uint16_t stock_first, stock_third;
static uint32_t shown, started, epoch, touching;

/* for the test and the screen */
volatile uint32_t tx_switches, tx_dsp, tx_runs;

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
    return (SENT(0x600u) & (SENDING | GATE)) == (SENDING | GATE) && (SENT(0x620u) >> 16 & 0xFFu) == 0x10u;
}

NOFPU static void restore(void)                                  /* what stock sent last, whatever that is now */
{
    if (changed & 1u)
        queue(SENT(0x600u), FPGA + 0x600u);
    if (changed & 2u)
        queue(SENT(0x620u), FPGA + 0x620u);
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
    if (!stock_sends()) {
        if (s == RUNNING) {                                      /* the end of the transmission */
            restore();
            state = DONE;
            settle = MS(2u);
        } else if (++waited >= PATIENCE)
            state = OFF;
        return;
    }
    const uint32_t hz = ic_frequency_hz();
    if (!on || (SENT(0x610u) & 0xFFu) || RF_POWER || hz < 430000000u || hz > 440000000u) {
        restore();
        state = REFUSED;
        settle = MS(2u);
        return;
    }
    if (s == ARMED) {
        now = last_gate = 0;
        tx_runs++;
        state = RUNNING;
    }
    if (plan == PLAN_GATE)
        gate_plan();
    now++;
}

/* ---- the DSP's command, from the main loop ---- */

NOFPU static uint32_t swap(uint16_t x) { return (uint32_t)(x >> 8 | (x & 0xFFu) << 8); }

NOFPU static void dsp(void)
{
    uint32_t first = 0, third = 0;
    const uint32_t s = state, t = now;
    if (on && (s == ARMED || s == RUNNING)) {
        if (plan == PLAN_THIRD)
            third = 22000;
        else if (plan == PLAN_FIRST)
            first = 0x3000;
        else if (plan == PLAN_LEVEL && s == RUNNING) {
            if (t >= MS(2000u) && t < MS(6000u))
                third = t < MS(4000u) ? 22000u : 32767u;
            if (t >= MS(7000u) && t < MS(9000u))
                first = 0x3000;
        }
    }
    if (first && !(dsp_ours & 1u))
        stock_first = (uint16_t)swap(DSP_FIRST);
    if (third && !(dsp_ours & 2u))
        stock_third = (uint16_t)swap(DSP_THIRD);
    if (!first && (dsp_ours & 1u))
        first = stock_first, dsp_ours &= ~1u;
    else if (first)
        dsp_ours |= 1u;
    if (!third && (dsp_ours & 2u))
        third = stock_third, dsp_ours &= ~2u;
    else if (third)
        dsp_ours |= 2u;
    if (first && swap(DSP_FIRST) != first)
        set_first(first), tx_dsp++;
    if (third && swap(DSP_THIRD) != third)
        set_third(third), tx_dsp++;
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
    static const char *const plans[PLANS] = {"GATE", "LEVEL", "3RD PRE", "1ST PRE"};
    static const char *const states[] = {"NOT ARMED", "ARMED, WAITING FOR DV TX", "RUNNING", "DONE", "STOPPED: POWER OR BAND"};
    char b[64], *p;
    const uint32_t s = state, power = RF_POWER;
    line(0, "TX TEST  DUMMY LOAD ONLY", IC_COL_WARN);
    line(1, states[s], s == ARMED || s == RUNNING ? IC_COL_ORANGE : s == REFUSED ? IC_COL_WARN : IC_COL_TEXT);
    p = put(num(put(b, "TIME "), now / MS(1000u)), ".");
    num(put(num(p, now / MS(100u) % 10u), "  SWITCHED "), tx_switches);
    line(2, b, IC_COL_TEXT);
    p = num(put(b, "DSP "), swap(DSP_FIRST));
    num(put(p, " / "), swap(DSP_THIRD));
    line(3, b, dsp_ours ? IC_COL_ORANGE : IC_COL_TEXT);
    num(put(b, "RF POWER "), power);
    line(4, b, power ? IC_COL_WARN : IC_COL_TEXT);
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
    if (x < BUTTON_X)
        return;
    const uint32_t busy = state == ARMED || state == RUNNING;
    if (y >= ARM_Y)
        state = busy ? OFF : ARMED;
    else if (y >= PLAN_Y && !busy)
        plan = (plan + 1u) % PLANS;
}

NOFPU void on_launch(void)
{
    state = OFF;
    on = !on;
    ic_log(on ? "txtest.on" : "txtest.off");
}

NOFPU void on_stop(void)                                         /* our hooks may not run again: put everything back here */
{
    state = OFF;
    on = 0;
    if (changed)
        restore();
    dsp();
}
