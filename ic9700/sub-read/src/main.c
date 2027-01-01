/* SUB READ: reads the program of the IC-9700's sub CPU (IC311, STM32F030C6) out to the SD card. An app for JJ1BBY's ic_cfw_apps
 * on an IC-9700 with Japanese firmware 1.50, whose sub CPU program is in no update file. MIT.
 *
 * The sub CPU has a loader that the radio's own updater talks to. It has no command to read anything, and it erases the program
 * before it starts what it was sent. But it believes any length: we announce 65,535 bytes, send the 4,088 that fit into its RAM,
 * and stop. They run over its stack; when it gives up waiting, 11 s later, it returns into our small program (../stub), before
 * anything was erased. That program sends the flash, we reset the chip, and it is back as it was. Nothing is written into it.
 *
 *   CHECK  only the loader's greeting up to the length, then a reset: does this loader answer as the known one (E) does?
 *   READ   all of it. Can be chosen once CHECK was good; pressed twice
 *
 * While the worker has the link, stock firmware believes that its own transfer is going on (BUSY), and waits.
 * Any answer that isn't the expected one, and any byte that can't be sent, ends in a reset of the sub CPU at once: the loader
 * can't time out into something half sent. Addresses, and how all this is known: notes/ic9700-hardware.md, "Sub CPU". */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"
#include "stub.h"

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

#define FLASH       32768u
#define INFO        32u
#define RECORD      (INFO + FLASH + 4u)
#define RAM_FROM    0x20000008u                  /* where the loader puts what it is sent */
#define RAM_BYTES   4088u
#define STUB_AT     0x20000100u
#define STACK_FROM  0x20000810u                  /* from here up every word is the stub's address */
#define OWN_COUNTER 0x802u                       /* the loader's counter for the scrambling lies here, in the way */
#define PASSES      5u

enum { IDLE, CHECKING, READING, SAVING, DONE };
enum {                                           /* why it ended */
    FINE, CHECKED, STOPPED, NO_MEMORY, NO_CARD, TRANSMITS, LINK_BUSY, NO_LOADER, OTHER_ANSWER, NOT_SENT, NO_STUB, LOST, DIFFERS, NOT_SAVED
};

static volatile uint32_t on, state, result, order, sure, checked, give_up;     /* order: 1 = CHECK, 2 = READ, given by the finger */
static volatile uint32_t step, pass, at, crc_ok, awake, file_no;
static uint8_t *room, *image, *again;            /* again: one pass's record; image: the one before */
static uint32_t started, shown, epoch, touching, sure_since;
static uint32_t was_on[5];
static const uint8_t irqs[5] = {235, 236, 233, 234, 56};         /* as the stock updater */

/* ---- the link, in the worker ---- */

static int quit(void) { return give_up || ic_module_stopping(); }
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
            for (uint32_t k = 0; k < 5u; k++) {
                was_on[k] = GIC_ENABLED(irqs[k]);
                irq_off(irqs[k]);
            }
            return 1;
        }
        ic_sleep_ms(1);
    }
    return 0;
}

static void give_link(void)
{
    SCR = 0;
    pins(0);
    HIGH(SEND_NOW);
    HIGH(REQUEST);
    LOW(RESET);                                  /* whatever it is doing: start from its own flash again */
    PORT5_DIR = RESET << 16;
    ic_sleep_ms(10);
    PORT5_DIR = RESET << 16 | RESET;
    awake = 0;
    for (uint32_t i = 0; i < 20u && !awake; i++) {
        static const uint8_t wake[3] = {0xFB, 1, 0xFE};          /* as stock does at switch-on */
        ic_sleep_ms(50);
        if ((PORT0_IN & 0x20u) && !send_block(wake, 3))
            awake = 1;
    }
    for (uint32_t i = 0; i < 19u; i++)           /* stock sends all its settings again */
        SENT_LAST[i] = (uint8_t)~WANTED[i];
    for (uint32_t k = 0; k < 5u; k++)
        if (was_on[k])
            irq_on(irqs[k]);
    BUSY = 0;
    ic_log_u32("subread.awake", awake);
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

/* ---- the loader ---- */

static uint32_t say(const uint8_t *bytes, uint32_t n, int answer)        /* 0, or why not. answer < 0: none expected */
{
    step++;
    for (uint32_t i = 0; i < n; i++)
        if (put_byte(bytes[i]))
            return NOT_SENT;
    if (answer < 0)
        return 0;
    const int b = get_byte(500);
    if (b != answer)
        ic_log_u32("subread.answer", (uint32_t)b);
    return b == answer ? 0 : quit() ? STOPPED : OTHER_ANSWER;
}

static uint32_t greet(void)
{
    static const uint8_t enter[3] = {0xFB, 2, 0xFE};
    step = 0;
    if (send_block(enter, 3))
        return NOT_SENT;
    int b = -1;
    for (uint32_t i = 0; i < 20u && b != 0x55; i++) {
        ic_sleep_ms(20);
        if (quit())
            return STOPPED;
        for (uint32_t k = 0; k < 9u; k++)
            if (put_byte((uint8_t)"ICOM3913S"[k]))
                break;
        b = get_byte(50);
    }
    if (b != 0x55)
        return NO_LOADER;
    uint32_t r;
    if ((r = say((const uint8_t *)"\0", 1, 0)))
        return r;
    if ((r = say((const uint8_t *)"\x55", 1, 0xAA)))             /* start value of the scrambling */
        return r;
    if ((r = say((const uint8_t *)"\x63", 1, 0xAA)))             /* 99: take any version */
        return r;
    if ((r = say((const uint8_t *)"2.10-E00", 8, 0xAA)))
        return r;
    if ((r = say((const uint8_t *)"\xFF\xFF", 2, 0xFF)))         /* the length. It sends it back, two bytes */
        return r;
    return get_byte(500) == 0xFF ? 0 : OTHER_ANSWER;
}

static uint32_t plain(uint32_t i)                /* what shall lie at RAM_FROM + i */
{
    const uint32_t a = RAM_FROM + i;
    if (a >= STACK_FROM)
        return (STUB_AT | 1u) >> 8u * (a & 3u) & 0xFFu;
    if (a >= STUB_AT && a - STUB_AT < sizeof stub)
        return stub[a - STUB_AT];
    return a & 1u ? 0xBFu : 0;                   /* nop */
}

static uint32_t upload(void)
{
    uint32_t before = 99u ^ 0x55u, counter = 13;
    for (uint32_t i = 0; i < RAM_BYTES; i++) {
        const uint32_t p = plain(i);
        if (put_byte((p ^ (before + counter)) & 0xFFu))
            return NOT_SENT;
        before = p;
        counter = i == OWN_COUNTER ? p : (counter + 1u) & 0xFFu;
        at = i + 1u;
        if (i % 64u == 63u) {
            ic_sleep_ms(1);
            if (quit())
                return STOPPED;
            if (on_air())
                return TRANSMITS;
        }
    }
    return 0;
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

static uint32_t read_pass(uint32_t patience)     /* into `again`; 0 or why not */
{
    static const char magic[] = "SUB1READ";
    uint32_t m = 0, n = 0;
    at = 0;
    while (m < 8u) {                             /* should a byte ever be lost, the next pass is found again */
        const int b = get_byte(n ? 1000u : patience);
        if (b < 0)
            return quit() ? STOPPED : n ? LOST : NO_STUB;
        m = b == magic[m] ? m + 1u : b == magic[0];
        if (++n > 2u * RECORD)
            return LOST;
    }
    for (n = 0; n < RECORD; n++) {
        const int b = get_byte(1000);
        if (b < 0)
            return quit() ? STOPPED : LOST;
        again[n] = (uint8_t)b;
        at = n + 1u;
        if (n % 64u == 63u) {
            ic_sleep_ms(1);
            if (quit())
                return STOPPED;
            if (on_air())
                return TRANSMITS;
        }
    }
    return 0;
}

static uint32_t read_all(void)                   /* two passes in a row that are the same, and whose check is right */
{
    uint32_t good = 0;
    for (pass = 1; pass <= PASSES; pass++) {
        const uint32_t r = read_pass(pass == 1u ? 30000u : 1000u);
        if (r)
            return r;
        crc_ok = ~check(0xFFFFFFFFu, again, INFO + FLASH) == word(again + INFO + FLASH);
        const int same = good && !memcmp(image, again, RECORD);
        good = crc_ok;
        uint8_t *t = image;
        image = again;
        again = t;
        if (same && good)
            return 0;
    }
    return DIFFERS;
}

/* ---- the card ---- */

static char *put(char *p, const char *s)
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

NOFPU static char *hex(char *p, uint32_t u)
{
    for (uint32_t i = 0; i < 8u; i++, u <<= 4)
        *p++ = "0123456789ABCDEF"[u >> 28];
    *p = 0;
    return p;
}

static char *text(char *p, const volatile char *s, uint32_t n)
{
    for (; n--; s++)
        *p++ = *s >= ' ' && *s < 127 ? *s : '.';
    *p = 0;
    return p;
}

static int new_file(const char *kind, uint32_t n)
{
    char name[40];
    put(num(put(name, "C:\\IC-705\\SUBCPU"), n), kind);          /* IC-9700 on the card: the SDK changes the folder */
    return ic_file_open(name, 1);
}

static int save(int bin, int txt)                /* 1 = both written */
{
    uint32_t done = 0;
    while (done < FLASH) {
        const uint32_t n = FLASH - done > 8192u ? 8192u : FLASH - done;
        if (ic_file_write(bin, (const char *)image + INFO + done, n) != (int)n)
            return 0;
        done += n;
    }
    static const char *const names[8] = {"CHIP ", "OBR ", "WRPR ", "OPTION0 ", "OPTION1 ", "OPTION2 ", "OPTION3 ", "SIZE "};
    char b[400], *p = b;
    p = text(put(p, "SUB CPU "), SUB_VERSION, 8);
    p = text(put(p, "\r\nLOADER "), LDR_VERSION, 8);
    for (uint32_t i = 0; i < 8u; i++)
        p = hex(put(put(p, "\r\n"), names[i]), word(image + 4u * i));
    p = hex(put(p, "\r\nCRC32 OF INFORMATION AND FLASH "), word(image + INFO + FLASH));
    p = hex(put(p, "\r\nCRC32 OF THE FILE "), ~check(0xFFFFFFFFu, image + INFO, FLASH));
    p = put(num(put(p, "\r\nPASSES "), pass), "\r\n");
    const uint32_t n = (uint32_t)(p - b);
    return ic_file_write(txt, b, n) == (int)n;
}

/* ---- the worker ---- */

static uint32_t work(uint32_t what)
{
    int bin = -1, txt = -1;
    uint32_t r;
    if (on_air())
        return TRANSMITS;
    if (what == 2u) {                            /* all that can fail without the sub CPU comes first */
        if (!room && !(room = ic_alloc(2u * RECORD)))
            return NO_MEMORY;
        image = room;
        again = room + RECORD;
        for (file_no = 1; file_no < 10u && bin < 0; file_no++) {
            bin = new_file(".BIN", file_no);
            if (bin >= 0 && (txt = new_file(".TXT", file_no)) < 0) {
                ic_file_close(bin);
                return NO_CARD;
            }
        }
        file_no--;
        if (bin < 0)
            return NO_CARD;
    }
    if (!take_link())
        r = LINK_BUSY;
    else {
        r = greet();
        if (!r && what == 2u) {
            state = READING;
            r = upload();
            if (!r)
                r = read_all();
        }
        give_link();
    }
    if (what == 1u)
        return r ? r : CHECKED;
    state = SAVING;
    if (!r && !save(bin, txt))
        r = NOT_SAVED;
    ic_file_close(bin);
    ic_file_close(txt);
    for (uint32_t i = 0; i < 40u && !ic_module_stopping(); i++)  /* stock writes the folder's entries a little later */
        ic_sleep_ms(50);
    return r;
}

static void worker(void *arg)
{
    (void)arg;
    while (!ic_module_stopping()) {
        const uint32_t what = order;
        if (what) {
            give_up = 0;
            pass = at = step = 0;
            awake = 1;
            state = CHECKING;
            result = work(what);
            if (what == 1u)
                checked = result == CHECKED;
            ic_log_u32("subread.result", result);
            __asm__ volatile("dmb" ::: "memory");
            state = DONE;
            order = 0;
        }
        ic_sleep_ms(20);
    }
}

/* ---- the screen ---- */

#define TOP       152u
#define BUTTON_X  360u
#define CHECK_Y   196u
#define READ_Y    232u
#define WIDTH     29u

static struct { char s[WIDTH]; uint32_t colour; } lines[5];
static uint32_t drawn[2];

NOFPU static char *add(char *p, const char *s)
{
    while (*s)
        *p++ = *s++;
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
    static const char *const ends[] = {
        "DONE: FILE SUBCPU", "LOADER ANSWERS AS EXPECTED", "STOPPED", "NO MEMORY: SWITCH OFF AND ON", "NO CARD, OR 9 FILES ON IT",
        "RADIO IS TRANSMITTING", "LINK NEVER FREE", "NO LOADER ANSWERED", "LOADER ANSWERS OTHERWISE", "A BYTE WAS NOT TAKEN", "OUR PROGRAM DIDN'T START",
        "A BYTE WAS LOST", "READINGS DIFFER", "CARD: NOT WRITTEN"};
    char b[64], *p;
    const uint32_t s = state, busy = order || (s != IDLE && s != DONE), r = result, bad = s == DONE && r > CHECKED;
    line(0, busy ? "SUB READ: DON'T SWITCH OFF" : "SUB READ", busy ? IC_COL_WARN : IC_COL_TEXT);
    p = add(b, s == IDLE ? "FIRST: CHECK" : s == CHECKING ? "ASKING THE LOADER" : s == READING ? pass ? at ? "READING" : "WAITING, ABOUT 11 S" : "SENDING OUR PROGRAM" : s == SAVING ? "WRITING THE CARD" : ends[r]);
    if (s == DONE && r == FINE)
        num(p, file_no);
    line(1, b, bad ? IC_COL_WARN : busy ? IC_COL_ORANGE : IC_COL_TEXT);
    b[0] = 0;
    if (s == READING || (s == DONE && at))
        add(num(add(num(add(b, pass ? "PASS " : "PART "), pass ? pass : 1u), "  BYTE "), at), "");
    else if (bad && step)
        num(add(b, "STEP "), step);
    line(2, b, IC_COL_TEXT);
    b[0] = 0;
    if (s == DONE && r == FINE)
        hex(add(b, "CHECKED TWICE, CRC "), word(image + INFO + FLASH));
    line(3, b, IC_COL_TEXT);
    line(4, s != DONE || r == NO_MEMORY || r == NO_CARD ? "" : !awake ? "SUB CPU SILENT: OFF AND ON" : r == TRANSMITS || r == LINK_BUSY ? "" : r == CHECKED ? "NEXT: READ" : "NOW SWITCH OFF AND ON", awake ? IC_COL_TEXT : IC_COL_WARN);
    button(0, CHECK_Y, busy ? 2u : 1u, busy ? "STOP" : "CHECK", IC_COL_ORANGE);
    button(1, READ_Y, busy || !checked ? 1u : sure ? 2u : 3u, sure && !busy ? "SURE?" : "READ", busy || !checked ? IC_COL_TEXT_OFF : sure ? IC_COL_WARN : IC_COL_TEXT);
}

NOFPU static int hidden(void) { return ic_ui_two_bands() || ic_launcher_open(); }

NOFPU void on_tick(void)
{
    if (!started) {
        started = 1;
        if (!ic_overlay_open(0, IC_SCREEN_H))
            ic_log("subread.no_overlay");
        ic_log_u32("subread.thread", ic_thread_start(worker, 0, 4096));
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
    if (y >= READ_Y) {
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
    ic_log(on ? "subread.on" : "subread.off");
}

NOFPU void on_stop(void)                         /* the worker cleans up: the SDK waits 5 s for it */
{
    on = 0;
    give_up = 1;
}
