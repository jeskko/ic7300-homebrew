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

enum {                                           /* why it ended */
    FINE, CHECKED, STOPPED, NO_MEMORY, NO_CARD, TRANSMITS, LINK_BUSY, NO_LOADER, OTHER_ANSWER, NOT_SENT, NO_STUB, LOST, DIFFERS, NOT_SAVED
};

static volatile uint32_t pass, crc_ok, file_no;
static uint8_t *room, *image, *again;            /* again: one pass's record; image: the one before */

#include "sublink.h"

/* ---- the loader ---- */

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
    add(num(add(name, "C:\\IC-705\\SUBCPU"), n), kind);          /* IC-9700 on the card: the SDK changes the folder */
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
    pass = 0;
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
            state = WORKING;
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

/* ---- the screen ---- */

NOFPU static void draw(void)
{
    static const char *const ends[] = {
        "DONE: FILE SUBCPU", "LOADER ANSWERS AS EXPECTED", "STOPPED", "NO MEMORY: SWITCH OFF AND ON", "NO CARD, OR 9 FILES ON IT",
        "RADIO IS TRANSMITTING", "LINK NEVER FREE", "NO LOADER ANSWERED", "LOADER ANSWERS OTHERWISE", "A BYTE WAS NOT TAKEN", "OUR PROGRAM DIDN'T START",
        "A BYTE WAS LOST", "READINGS DIFFER", "CARD: NOT WRITTEN"};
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
    else if (bad && step)
        num(add(b, "STEP "), step);
    line(2, b, IC_COL_TEXT);
    b[0] = 0;
    if (s == DONE && r == FINE)
        hex(add(b, "CHECKED TWICE, CRC "), word(image + INFO + FLASH));
    line(3, b, IC_COL_TEXT);
    line(4, s != DONE || r == NO_MEMORY || r == NO_CARD ? "" : !awake ? "SUB CPU SILENT: OFF AND ON" : r == TRANSMITS || r == LINK_BUSY ? "" : r == CHECKED ? "NEXT: READ" : "NOW SWITCH OFF AND ON", awake ? IC_COL_TEXT : IC_COL_WARN);
    buttons(busy);
}
