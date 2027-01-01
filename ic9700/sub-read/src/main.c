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

#define APP_NAME    "subread"
#define VERSION     "0.4.0"
#define SECOND      "READ"
#define FLASH       32768u
#define INFO        32u
#define RECORD      (INFO + FLASH + 4u)
#define RAM_FROM    0x20000008u                  /* where the loader puts what it is sent */
#define RAM_BYTES   4088u
#define STUB_AT     0x20000100u
#define STACK_FROM  0x20000810u                  /* from here up every word is the stub's address */
#define OWN_COUNTER 0x802u                       /* the loader's counter for the scrambling lies here, in the way */
#define PASSES      5u
#define WAYS        4u
#define NOTHING     1u                           /* in ways[]: who was there instead of the loader */
#define SLEPT       2u
#define RUNS        3u
#define SEEN        6000u

enum {                                           /* why it ended */
    FINE, CHECKED, STOPPED, NO_MEMORY, NO_CARD, TRANSMITS, LINK_BUSY, NO_LOADER, OTHER_ANSWER, NOT_SENT, NO_STUB, LOST, DIFFERS, NOT_SAVED, LINK_TAKEN
};

static volatile uint32_t pass, crc_ok, file_no, way, log_no;
static uint8_t *room, *image, *again;            /* again: one pass's record; image: the one before */

#include "sublink.h"

/* ---- the loader ---- */

/* What CHECK sees, for the card: on a real radio this is the only way to know. */
static char *seen;
static uint32_t seen_n, seen_from;
static volatile uint8_t ways[WAYS];              /* what each way in gave: the byte, NOTHING, SLEPT, RUNS, or 0 = not tried */

static void tell(const char *w)
{
    while (*w && seen_n < SEEN - 1u)
        seen[seen_n++] = *w++;
    seen[seen_n] = 0;
}

static void tell_hex(uint32_t b)
{
    const char w[4] = {' ', "0123456789ABCDEF"[b >> 4 & 15u], "0123456789ABCDEF"[b & 15u], 0};
    tell(w);
}

static void tell_time(void)                      /* a new line, with ms since the start */
{
    char w[16];
    tell("\r\n");
    num(w, (QUARTERS - seen_from) / 4u);
    tell(w);
    tell(PORT0_IN & 0x20u ? " R" : " r");        /* ready, and "I have something": small = low */
    tell(PORT5_IN & 0x10u ? "O " : "o ");
    if (lost_link())
        tell("LINK TAKEN ");
}

/* How fast does it get ready for a letter? Nine times the request line low, until it answers, and high again; no letter is sent.
 * Before the slash the turns of 1 us until it is ready to be asked, behind it until it takes the request, - = not within 1,000.
 * E's loader looks at the line all the time (about 10 each); a program misses every second one (chip model). */
static void paces(void)
{
    const uint32_t from = QUARTERS;
    spin(20000);
    tell_time();
    tell("20000 TURNS: ");
    char w[16];
    num(w, (QUARTERS - from) / 4u);
    tell(w);
    tell(" MS. READY");
    for (uint32_t i = 0; i < 9u; i++) {
        uint32_t a = 0, b = 0;
        while (a < 1000u && !(PORT0_IN & 0x20u)) {
            spin(1);
            a++;
        }
        LOW(REQUEST);
        while (b < 1000u && PORT0_IN & 0x20u) {
            spin(1);
            b++;
        }
        HIGH(REQUEST);
        tell(" ");
        num(w, a);
        tell(a < 1000u ? w : "-");
        tell("/");
        num(w, b);
        tell(b < 1000u ? w : "-");
    }
    ic_sleep_ms(20);
}

static int name(uint32_t pause)                  /* its name, with so many turns between the letters. The answer, or -1 */
{
    uint32_t k = 0;
    while (k < 9u && !put_byte((uint8_t)"ICOM3913S"[k])) {
        k++;
        if (pause >= 1000u)
            ic_sleep_ms(1);
        else if (pause)
            spin(pause);
    }
    tell("NAME");
    tell_hex(k);
    const int b = get_byte(200);
    tell(" ->");
    if (b < 0)
        tell(" -");
    else
        tell_hex((uint32_t)b);
    return b;
}

/* A whole report of the running program, as stock takes it: one window, the clock runs until its FE */
static uint32_t report(uint32_t ms)              /* bytes read, 0 = it has nothing to say */
{
    for (uint32_t i = 0; PORT5_IN & 0x10u; i++) {
        if (i >= ms || quit())
            return 0;
        ic_sleep_ms(1);
    }
    uint8_t b[72];
    uint32_t n = 0, wait = 0;
    pins(0);
    while (FDR & 0x1Fu)
        (void)RDR;
    FSR = (uint16_t)(FSR & ~0x93u);
    LOW(SEND_NOW);
    spin(50);
    const uint32_t f = lock();
    SCR = 0x10u;
    while (n < sizeof b && ++wait < 20000u)
        if (FDR & 0x1Fu) {
            b[n] = RDR;
            if (b[n++] == 0xFEu)
                break;
        }
    SCR = 0;
    unlock(f);
    while (FDR & 0x1Fu)
        (void)RDR;
    FSR = (uint16_t)(FSR & ~0x93u);
    LSR = (uint16_t)(LSR & ~1u);
    HIGH(SEND_NOW);
    tell_time();
    tell("REPORT");
    for (uint32_t i = 0; i < n; i++)
        tell_hex(b[i]);
    ic_sleep_ms(5);
    return n;
}

static uint32_t ask_report(void)                 /* stock's own request for all of it. Only the program knows it */
{
    const uint8_t all[4] = {0xFC, 6, (uint8_t)(WANTED[6] | 0x20u), 0xFE};
    const uint32_t no = send_block(all, 4);
    tell_time();
    tell(no ? "ASKED, NOT TAKEN" : "ASKED");
    return no ? 0 : report(300);
}

/* What the two lines do in the 30 ms after the order: a restart of the chip may show here */
static void watch(void)
{
    uint32_t was = 2, n = 0;
    for (const uint32_t from = QUARTERS; QUARTERS - from < 120u && n < 12u; spin(5)) {
        const uint32_t now = (PORT0_IN & 0x20u) << 8 | (PORT5_IN & 0x10u);
        if (now != was) {
            was = now;
            n++;
            tell_time();
        }
    }
}

/* Who is there, if nobody answered to the name? A program that slept reports everything once it is woken; one that runs takes no
 * notice of that, but answers stock's request. Neither: something else. To the loader both are just bytes. */
static uint32_t who(void)
{
    static const uint8_t wake[3] = {0xFB, 1, 0xFE};
    const uint32_t no = send_block(wake, 3);
    tell_time();
    tell(no ? "FB 01 FE NOT TAKEN" : "FB 01 FE");
    uint32_t r = NOTHING;
    if (!no && report(1000))
        r = SLEPT;
    else if (ask_report())
        r = RUNS;
    tell_time();
    tell(r == SLEPT ? "IT SLEPT" : r == RUNS ? "PROGRAM STILL RUNS" : "NO REPORT");
    return r;
}

/* Four ways to the loader: 0 the program as it runs; 1 after a reset, while it still sleeps; 2 after a reset and its first report;
 * 3 after a reset without a word, should the loader itself wait a moment. Then its greeting, a few times. 1 = it said 0x55.
 * 1 ms between the letters: the program misses every second one otherwise (the radio, 2027-01-01, and the chip's model), so
 * nine letters taken and no answer tells that it isn't simply too slow.
 * "ICOM3913S" again and again is harmless to a loader that is already past it: read as a header it announces 20,301 bytes. */
static int way_in(uint32_t how)
{
    static const uint8_t enter[3] = {0xFB, 2, 0xFE};
    tell_time();
    tell("WAY");
    tell_hex(how);
    ways[how] = NOTHING;
    if (how == 0)
        (void)ask_report();                      /* can we read at all? */
    else
        reset_sub();
    if (how == 1u)
        ic_sleep_ms(50);
    if (how == 2u) {
        tell(wake_sub() ? " WOKEN" : " NOT WOKEN");
        (void)report(1500);
        ic_sleep_ms(100);
    }
    if (how < 3u) {
        const uint32_t no = send_block(enter, 3);
        tell_time();
        tell(no ? "FB 02 FE NOT TAKEN" : "FB 02 FE");
        if (!no)
            watch();
    }
    for (uint32_t i = 0; i < 3u && !quit(); i++) {
        ic_sleep_ms(i ? 50 : 20);
        tell_time();
        const int b = name(1000);
        if (b < 0)
            continue;
        ways[how] = (uint8_t)b;
        if (b == 0x55)
            return 1;
    }
    if (quit())
        return 0;
    paces();                                     /* nobody: what is it like? Nothing of this can erase, it is never more than the name */
    static const uint16_t turns[] = {0, 20, 50, 100, 300};
    for (uint32_t i = 0; i < sizeof turns / sizeof *turns && !quit(); i++) {
        ic_sleep_ms(20);
        char w[16];
        tell_time();
        tell("PAUSE ");
        num(w, turns[i]);
        tell(w);
        tell(" ");
        (void)name(turns[i]);
    }
    ic_sleep_ms(20);
    tell_time();
    tell(send_block("ICOM3913S", 9) ? "IN ONE PIECE: NOT TAKEN" : "IN ONE PIECE");
    const int b = get_byte(200);
    tell(" ->");
    if (b < 0)
        tell(" -");
    else
        tell_hex((uint32_t)b);
    ic_sleep_ms(20);
    if (quit())
        return 0;
    const uint32_t w = who();
    if (ways[how] == NOTHING)
        ways[how] = (uint8_t)w;
    return 0;
}

static uint32_t greet(void)
{
    step = 0;
    uint32_t in = 0;
    for (uint32_t k = 0; k < WAYS && !in; k++) { /* the way that worked last time first */
        const uint32_t how = k == 0 ? way : k <= way ? k - 1u : k;
        if (quit())
            return STOPPED;
        if (on_air())
            return TRANSMITS;
        in = (uint32_t)way_in(how);
        if (in)
            way = how;
    }
    if (!in)
        return quit() ? STOPPED : NO_LOADER;       /* LINK_TAKEN: work() */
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
    add(num(add(name, *kind == '.' ? "C:\\IC-705\\SUBCPU" : "C:\\IC-705\\SUBLOG"), n), *kind == '.' ? kind : ".TXT");          /* IC-9700 on the card: the SDK changes the folder */
    return ic_file_open(name, 1);
}

static void settle(void)                         /* stock writes the folder's entries a little later */
{
    for (uint32_t i = 0; i < 40u && !ic_module_stopping(); i++)
        ic_sleep_ms(50);
}

static void save_seen(uint32_t r)
{
    char w[24];
    num(add(w, "\r\nRESULT "), r);
    tell(w);
    num(add(w, " STEP "), step);
    tell(w);
    tell("\r\n");
    int f = -1;
    for (log_no = 1; log_no < 100u && f < 0; log_no++)
        f = new_file("LOG", log_no);
    log_no--;
    if (f < 0) {
        log_no = 0;
        return;
    }
    if (ic_file_write(f, seen, seen_n) != (int)seen_n)
        log_no = 0;
    ic_file_close(f);
    settle();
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
    p = text(add(p, "SUB CPU "), SUB_VERSION, 8);
    p = text(add(p, "\r\nLOADER "), LDR_VERSION, 8);
    for (uint32_t i = 0; i < 8u; i++)
        p = hex(add(add(p, "\r\n"), names[i]), word(image + 4u * i));
    p = hex(add(p, "\r\nCRC32 OF INFORMATION AND FLASH "), word(image + INFO + FLASH));
    p = hex(add(p, "\r\nCRC32 OF THE FILE "), ~check(0xFFFFFFFFu, image + INFO, FLASH));
    p = add(num(add(p, "\r\nPASSES "), pass), "\r\n");
    const uint32_t n = (uint32_t)(p - b);
    return ic_file_write(txt, b, n) == (int)n;
}

/* ---- the worker ---- */

static uint32_t work(uint32_t what)
{
    int bin = -1, txt = -1;
    uint32_t r;
    pass = log_no = 0;
    memset((void *)ways, 0, sizeof ways);
    if (on_air())
        return TRANSMITS;
    if (!seen && !(seen = ic_alloc(SEEN)))
        return NO_MEMORY;
    seen_n = 0;
    seen_from = QUARTERS;
    tell("SUB READ " VERSION ", SUB CPU ");
    char w[20];
    text(w, SUB_VERSION, 8);
    tell(w);
    text(add(w, ", "), LDR_VERSION, 8);
    tell(w);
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
        if (!r && what == 1u)
            paces();                             /* of a loader we know, for comparison. Its first data, as in READ; then it is reset */
        if (!r && what == 2u) {
            state = WORKING;
            r = upload();
            if (!r)
                r = read_all();
        }
        give_link();
    }
    state = SAVING;
    if (taken)
        r = LINK_TAKEN;
    if (what == 1u) {
        save_seen(r);
        return r ? r : CHECKED;
    }
    if (!r && !save(bin, txt))
        r = NOT_SAVED;
    ic_file_close(bin);
    ic_file_close(txt);
    settle();
    return r;
}

/* ---- the screen ---- */

NOFPU static void draw(void)
{
    static const char *const ends[] = {
        "DONE: FILE SUBCPU", "LOADER ANSWERS AS EXPECTED", "STOPPED", "NO MEMORY: SWITCH OFF AND ON", "NO CARD, OR 9 FILES ON IT",
        "RADIO IS TRANSMITTING", "LINK NEVER FREE", "NO LOADER ANSWERED", "LOADER ANSWERS OTHERWISE", "A BYTE WAS NOT TAKEN", "OUR PROGRAM DIDN'T START",
        "A BYTE WAS LOST", "READINGS DIFFER", "CARD: NOT WRITTEN", "RADIO USED THE LINK TOO"};
    char b[64], *p;
    const uint32_t s = state, busy = order || (s != IDLE && s != DONE), r = result, bad = s == DONE && r > CHECKED;
    line(0, busy ? "SUB READ: DON'T SWITCH OFF" : "SUB READ", busy ? IC_COL_WARN : IC_COL_TEXT);
    p = add(b, s == IDLE ? "FIRST: CHECK" : s == CHECKING ? "ASKING THE LOADER" : s == WORKING ? pass ? at ? "READING" : "WAITING, ABOUT 11 S" : "SENDING OUR PROGRAM" : s == SAVING ? "WRITING THE CARD" : ends[r]);
    if (s == DONE && r == FINE)
        num(p, file_no);
    line(1, b, bad ? IC_COL_WARN : busy ? IC_COL_ORANGE : IC_COL_TEXT);
    b[0] = 0;
    if (s == WORKING || (s == DONE && at))
        add(num(add(num(add(b, pass ? "PASS " : "PART "), pass ? pass : 1u), "  BYTE "), at), "");
    else if (s == DONE && log_no)
        add(num(add(b, "WROTE SUBLOG"), log_no), ".TXT");
    else if (bad && step)
        num(add(b, "STEP "), step);
    line(2, b, IC_COL_TEXT);
    b[0] = 0;
    if (s == DONE && bad && ways[0]) {           /* what each way in gave */
        p = b;
        for (uint32_t i = 0; i < WAYS && ways[i]; i++) {
            const uint32_t v = ways[i];
            const char *const t = v == NOTHING ? "--" : v == SLEPT ? "SL" : v == RUNS ? "RU" : 0;
            const char w[6] = {(char)('A' + i), ':', t ? t[0] : "0123456789ABCDEF"[v >> 4], t ? t[1] : "0123456789ABCDEF"[v & 15u], ' ', 0};
            p = add(p, w);
        }
    }
    if (s == DONE && r == FINE)
        hex(add(b, "CHECKED TWICE, CRC "), word(image + INFO + FLASH));
    line(3, b, IC_COL_TEXT);
    line(4, s != DONE || r == NO_MEMORY || r == NO_CARD ? "" : !awake ? "SUB CPU SILENT: OFF AND ON" : r == TRANSMITS || r == LINK_BUSY ? "" : r == CHECKED ? "NEXT: READ" : r == NO_LOADER ? "NOTHING WAS CHANGED" : "NOW SWITCH OFF AND ON", awake ? IC_COL_TEXT : IC_COL_WARN);
    buttons(busy);
}
