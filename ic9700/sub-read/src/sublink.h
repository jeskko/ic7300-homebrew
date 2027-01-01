/* The link to the IC-9700's sub CPU (IC311) for SUB READ and SUB WRITE, and the little drawing they share. Japanese firmware 1.50. MIT.
 * While the worker has the link, stock firmware believes that its own transfer is going on (BUSY), and waits.
 * Addresses, and how all this is known: notes/ic9700-hardware.md, "Sub CPU". Included once, by main.c, after its enum of results and APP_NAME. */
#define NOFPU __attribute__((target("general-regs-only")))       /* interrupts and ui.tick must leave the FPU alone */
#define REG32(a)    (*(volatile uint32_t *)(a))
#define REG16(a)    (*(volatile uint16_t *)(a))
#define REG8(a)     (*(volatile uint8_t *)(a))

/* stock firmware, J 1.50 */
#define BUSY        REG8(0x204B806Eu)            /* the link's state: 0 idle, 1 sending, 2 receiving. 3 is ours */
#define OURS        3u
#define WANTED      ((const volatile uint8_t *)0x204B806Fu)      /* 19 bytes of settings for the sub CPU */
#define SENT_LAST   ((volatile uint8_t *)0x204B80B6u)            /* as sent last: only what differs is sent */
#define STATUS      ((const volatile uint8_t *)0x204B8082u)      /* 52 bytes from the sub CPU */
#define SUB_VERSION ((const volatile char *)0x204799DCu)         /* 8 letters, read at switch-on */
#define LDR_VERSION ((const volatile char *)0x204799E4u)
#define FPGA_600    (*(const volatile uint32_t *)0x204B709Cu)    /* +0x600 as sent to the FPGA last: bits 23 and 4 = on the air */
#define ON_AIR      0x800010u
#define QUARTERS    (*(const volatile uint32_t *)0x20410008u)    /* stock's timer interrupt counts every 250 us */
#define send_block  ((uint32_t (*)(const void *, uint32_t))0x2005D928u)      /* with the request line; 1 = no answer, nothing was sent */
#define pins        ((void (*)(uint32_t))0x2005D7F8u)            /* 0: the link's pins as ports, 1: as SCIF3 */
#define spin        ((void (*)(uint32_t))0x20063118u)            /* about a microsecond each */
#define irq_on      ((void (*)(uint32_t))0x20105CDCu)
#define irq_off     ((void (*)(uint32_t))0x20105CFCu)

#define PORT5_SET   REG32(0xFCFE3114u)           /* mask << 16 | levels */
#define PORT5_DIR   REG32(0xFCFE3814u)           /* mask << 16 | directions, 1 = input */
#define PORT0_IN    REG16(0xFCFE3200u)           /* bit 5: the sub CPU is ready */
#define PORT5_IN    REG16(0xFCFE3214u)           /* bit 4 low: it has a byte for us */
#define SEND_NOW    0x0008u
#define REQUEST     0x0020u
#define RESET       0x0400u                      /* the sub CPU's reset, with a pull-up. Stock leaves it an input */
#define HIGH(b)     (PORT5_SET = (b) << 16 | (b))
#define LOW(b)      (PORT5_SET = (b) << 16)
#define SCR         REG16(0xE8008808u)           /* SCIF3 */
#define FSR         REG16(0xE8008810u)
#define RDR         REG8(0xE8008814u)
#define FDR         REG16(0xE800881Cu)
#define LSR         REG16(0xE8008824u)
#define GIC_ENABLED(i) (REG32(0xE8201100u + 4u * ((i) / 32u)) >> (i) % 32u & 1u)

enum { IDLE, CHECKING, WORKING, SAVING, DONE };
static volatile uint32_t on, state, result, order, sure, checked, give_up;     /* order: 1 = CHECK, 2 = the second button, given by the finger */
static volatile uint32_t step, at, awake, ours, taken;      /* ours: we have the link; taken: somebody else used it meanwhile */
static uint32_t started, shown, epoch, touching, sure_since;
#define IRQS 6u
static uint32_t was_on[IRQS];
static const uint8_t irqs[IRQS] = {235, 236, 233, 234, 56, 159};         /* as the stock updater */

/* ---- the link, in the worker ---- */

/* Stock sets the link's state back to 0 after each transfer, so this can't be missed */
static int lost_link(void)
{
    if (ours && BUSY != OURS)
        taken = 1;
    return taken != 0;
}

static int quit(void) { return give_up || ic_module_stopping() || lost_link(); }
static int on_air(void) { return (FPGA_600 & ON_AIR) != 0; }

static uint32_t lock(void)
{
    uint32_t f;
    __asm__ volatile("mrs %0, cpsr\n\tcpsid i" : "=r"(f) :: "memory");
    return f;
}

static void unlock(uint32_t f) { __asm__ volatile("msr cpsr_c, %0" :: "r"(f) : "memory"); }

static int take_link(void)
{
    for (uint32_t i = 0; i < 1000u; i++) {
        const uint32_t f = lock(), free = BUSY == 0 && (PORT5_IN & 0x10u) && (PORT0_IN & 0x20u);
        if (free)
            BUSY = OURS;
        unlock(f);
        if (free) {
            ic_sleep_ms(30);                     /* stock's main loop looks at the state first and sends a little later: let such a one pass */
            if (BUSY != OURS)
                continue;
            for (uint32_t k = 0; k < IRQS; k++) {
                was_on[k] = GIC_ENABLED(irqs[k]);
                irq_off(irqs[k]);
            }
            taken = 0;
            ours = 1;
            return 1;
        }
        ic_sleep_ms(1);
    }
    return 0;
}

static void reset_sub(void)
{
    SCR = 0;
    pins(0);
    HIGH(SEND_NOW);
    HIGH(REQUEST);
    LOW(RESET);
    PORT5_DIR = RESET << 16;
    ic_sleep_ms(10);
    PORT5_DIR = RESET << 16 | RESET;
}

static int wake_sub(void)                        /* after a reset its program sleeps until stock says this at switch-on. 1 = taken */
{
    static const uint8_t wake[3] = {0xFB, 1, 0xFE};
    for (uint32_t i = 0; i < 20u; i++) {
        ic_sleep_ms(50);
        if ((PORT0_IN & 0x20u) && !send_block(wake, 3))
            return 1;
    }
    return 0;
}

static void give_link(void)
{
    (void)lost_link();
    ours = 0;
    BUSY = OURS;                                 /* if it was taken: not while we reset the chip */
    /* Whatever it is doing: start from its own flash again. A frame from stock right after the waking can leave its program busy
     * for ever (seen in the emulator), so stock gets the link only once the first report is ready, as at switch-on. */
    for (uint32_t k = 0; k < 3u; k++) {
        reset_sub();
        awake = (uint32_t)wake_sub();
        for (uint32_t i = 0; awake && i < 300u && (PORT5_IN & 0x10u); i++)
            ic_sleep_ms(1);
        ic_sleep_ms(5);
        if (!awake || PORT0_IN & 0x20u)
            break;
    }
    for (uint32_t i = 0; i < 19u; i++)           /* stock sends all its settings again */
        SENT_LAST[i] = (uint8_t)~WANTED[i];
    for (uint32_t k = 0; k < IRQS; k++)
        if (was_on[k])
            irq_on(irqs[k]);
    BUSY = 0;
    ic_log_u32(APP_NAME ".awake", awake);
}

static int put_byte(uint32_t b)                  /* 0 = sent */
{
    const uint8_t x = (uint8_t)b;
    return (int)send_block(&x, 1);
}

/* One byte from the sub CPU, or -1: as the stock updater's 0x2005dac0, with a patience of our choice, and with no interrupt while
 * the clock runs, for it runs until we stop it. */
static int get_byte(uint32_t ms)
{
    for (uint32_t i = 0; PORT5_IN & 0x10u; i++) {
        if (i >= 50u) {                          /* 0.25 ms: then not so often, others want to work too */
            if (i - 50u >= ms || quit())
                return -1;
            ic_sleep_ms(1);
        } else
            spin(5);
    }
    pins(0);
    while (FDR & 0x1Fu)                          /* should anything be left from before */
        (void)RDR;
    FSR = (uint16_t)(FSR & ~0x93u);
    LOW(SEND_NOW);
    spin(50);
    const uint32_t f = lock();
    uint32_t n = 0;
    SCR = 0x10u;
    while (!(FSR & 2u) && ++n < 20000u) { }
    SCR = 0;
    unlock(f);
    int b = FSR & 2u ? RDR : -1;
    while (FDR & 0x1Fu)
        (void)RDR;
    FSR = (uint16_t)(FSR & ~0x93u);
    LSR = (uint16_t)(LSR & ~1u);
    for (n = 0; !(PORT5_IN & 0x10u); n++) {
        if (n >= 1000u) {
            b = -1;
            break;
        }
        spin(5);
    }
    HIGH(SEND_NOW);
    return b;
}

static uint32_t say(const uint8_t *bytes, uint32_t n, int answer)        /* 0, or why not. answer < 0: none expected */
{
    step++;
    for (uint32_t i = 0; i < n; i++) {
        if (i && n < 16u)                        /* greetings are short: give it time */
            ic_sleep_ms(1);
        if (put_byte(bytes[i]))
            return NOT_SENT;
    }
    if (answer < 0)
        return 0;
    const int b = get_byte(500);
    if (b != answer)
        ic_log_u32(APP_NAME ".answer", (uint32_t)b);
    return b == answer ? 0 : quit() ? STOPPED : OTHER_ANSWER;
}

static uint32_t check(uint32_t c, const uint8_t *p, uint32_t n)
{
    while (n--) {
        c ^= *p++;
        for (uint32_t k = 0; k < 8u; k++)
            c = c >> 1 ^ (c & 1u ? 0xEDB88320u : 0);
    }
    return c;
}

static uint32_t word(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }

/* ---- text and screen ---- */

NOFPU static char *add(char *p, const char *s)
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

#define TOP       152u
#define BUTTON_X  360u
#define CHECK_Y   196u
#define SECOND_Y  232u
#define WIDTH     29u

static struct { char s[WIDTH]; uint32_t colour; } lines[5];
static uint32_t drawn[2];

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

NOFPU static void buttons(uint32_t busy)
{
    const uint32_t off = busy || !checked;
    button(0, CHECK_Y, busy ? 2u : 1u, busy ? "STOP" : "CHECK", IC_COL_ORANGE);
    button(1, SECOND_Y, off ? 1u : sure ? 2u : 3u, sure && !busy ? "SURE?" : SECOND, off ? IC_COL_TEXT_OFF : sure ? IC_COL_WARN : IC_COL_TEXT);
}

NOFPU static int hidden(void) { return ic_ui_two_bands() || ic_launcher_open(); }

/* ---- both apps: the worker, and what the SDK calls. main.c has work() and draw() ---- */

static uint32_t work(uint32_t what);
NOFPU static void draw(void);

static void worker(void *arg)
{
    (void)arg;
    while (!ic_module_stopping()) {
        const uint32_t what = order;
        if (what) {
            give_up = 0;
            at = step = taken = 0;
            awake = 1;
            state = CHECKING;
            result = work(what);
            if (taken)
                result = LINK_TAKEN;
            if (what == 1u)
                checked = result == CHECKED;
            ic_log_u32(APP_NAME ".result", result);
            __asm__ volatile("dmb" ::: "memory");
            state = DONE;
            order = 0;
        }
        ic_sleep_ms(20);
    }
}

NOFPU void on_tick(void)
{
    if (!started) {
        started = 1;
        if (!ic_overlay_open(0, IC_SCREEN_H))
            ic_log(APP_NAME ".no_overlay");
        ic_log_u32(APP_NAME ".thread", ic_thread_start(worker, 0, 4096));
    }
    if (sure && QUARTERS - sure_since > 5u * 4000u)
        sure = 0;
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

NOFPU void on_touch(void)                        /* as dmr-rx: our rows' touches stay with us */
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
    const uint32_t busy = order || (state != IDLE && state != DONE);
    if (y >= SECOND_Y) {
        if (busy || !checked)
            return;
        if (sure)
            order = 2;
        sure = !sure;
        sure_since = QUARTERS;
    } else if (y >= CHECK_Y) {
        sure = 0;
        if (busy)
            give_up = 1;
        else
            order = 1;
    }
}

NOFPU void on_launch(void)                       /* closing it while it works: it stops, and resets the sub CPU */
{
    on = !on;
    sure = 0;
    if (!on)
        give_up = 1;
    ic_log(on ? APP_NAME ".on" : APP_NAME ".off");
}

NOFPU void on_stop(void)                         /* the worker cleans up: the SDK waits 5 s for it */
{
    on = 0;
    give_up = 1;
}
