/* SUB WRITE: fills the IC-9700's sub CPU (IC311, STM32F030C6) again after its program was wiped. An app for JJ1BBY's ic_cfw_apps
 * on an IC-9700 with Japanese firmware 1.50, whose update files have nothing to repair it with. MIT.
 *
 * The first 8 KB of the sub CPU are its loader, which the radio's own updater talks to. At every start it looks at the last word of
 * flash; blank = no program, and it stays and waits. It takes a small program into RAM, erases the 24 KB behind itself and starts
 * that program, which then takes flash in records of 256 bytes. We send what Icom's updater sends, with three differences:
 *   - only to a sub CPU that is wiped: silent after a reset, while its loader answers unasked. One that runs is left alone
 *   - never record type 8, which compares the loader and can erase it
 *   - the sum is asked for before the first page (is it the loader this file was made for? is all erased?), before the last page,
 *     and at the end. The last page holds the word the loader looks at, so whatever goes wrong before leaves a chip that waits again
 *
 *   CHECK  the file on the card, then the sub CPU: is it wiped? Up to the greeting, nothing is erased
 *   WRITE  all of it. Can be chosen once CHECK found both right; pressed twice
 *
 * The file, IC-9700/SUBWRITE.BIN, is made by ../card.py from the owner's own files. Notes: notes/ic9700-hardware.md, "Sub CPU". */
#include <stdint.h>
#include <string.h>
#include "ic705.h"
#include "ic705_ui.h"

#define APP_NAME    "subwrite"
#define SECOND      "WRITE"
#define HEAD        32u                          /* "SUBWRIT1", two lengths, 8 characters of version, where from, 0 */
#define LOADER_RAM  1288u                        /* Icom's program for the sub CPU's RAM */
#define RAM_CRC     0xD50DD3A4u                  /* of the only one there is, in all E files: nothing else is sent */
#define FLASH       32768u
#define AREA        0x2000u                      /* what is written begins here; before it the loader */
#define PAGE        256u
#define LAST_PAGE   (FLASH - PAGE)
#define TOTAL       (HEAD + LOADER_RAM + FLASH + 4u)
#define OK          0xFB                         /* the RAM program's answers; 0xFA = no */

enum {                                           /* why it ended */
    FINE, CHECKED, STOPPED, NO_MEMORY, NO_FILE, BAD_FILE, TRANSMITS, LINK_BUSY, IT_RUNS, NO_LOADER, OTHER_ANSWER, NOT_SENT, NOT_ERASED,
    OTHER_LOADER, PAGE_WRONG, SUM_WRONG, END_WRONG, NO_START, LINK_TAKEN
};

static uint8_t *room;
static const uint8_t *ram, *image;
static volatile uint32_t file_good, erased;      /* erased: the sub CPU has no program now, whatever it had */
static uint32_t before, counter;                 /* the scrambling */

#include "sublink.h"

/* ---- the card ---- */

static uint32_t load(void)
{
    file_good = 0;
    if (!room && !(room = ic_alloc(TOTAL + 1u)))
        return NO_MEMORY;
    const int f = ic_file_open("C:\\IC-705\\SUBWRITE.BIN", 0);   /* IC-9700 on the card: the SDK changes the folder */
    if (f < 0)
        return NO_FILE;
    uint32_t n = 0;
    int got = 1;
    while (n <= TOTAL && got > 0) {
        got = ic_file_read(f, room + n, TOTAL + 1u - n > 4096u ? 4096u : TOTAL + 1u - n);
        if (got > 0)
            n += (uint32_t)got;
    }
    ic_file_close(f);
    ram = room + HEAD;
    image = ram + LOADER_RAM;
    if (n != TOTAL || memcmp(room, "SUBWRIT1", 8) || word(room + 8) != LOADER_RAM || word(room + 12) != FLASH)
        return BAD_FILE;
    if (~check(0xFFFFFFFFu, room, TOTAL - 4u) != word(room + TOTAL - 4u) || ~check(0xFFFFFFFFu, ram, LOADER_RAM) != RAM_CRC)
        return BAD_FILE;
    if (memcmp(room + 16, "2.10-J00", 8) || word(image) != 0x20001000u || word(image + FLASH - 4u) >> 15 != 0x08000000u >> 15)
        return BAD_FILE;
    uint32_t named = 0;
    for (uint32_t i = AREA; i < FLASH - 8u && !named; i++)       /* what this radio's main program asks for */
        named = !memcmp(image + i, "2.10-J00", 8);
    file_good = named;
    return named ? 0 : BAD_FILE;
}

/* ---- the sub CPU ---- */

/* Reset it, wake it as stock does at switch-on. A program that runs then reports within a few ms. The loader takes the bytes and
 * says nothing, for it waits for its greeting. 1 = it has something to say */
static int reports(void)
{
    reset_sub();
    (void)wake_sub();
    for (uint32_t i = 0; i < 1500u && !quit(); i++) {
        if (!(PORT5_IN & 0x10u))
            return 1;
        ic_sleep_ms(1);
    }
    return 0;
}

static uint32_t greet(void)                      /* without FB 02 FE, with which stock sends a running program to the loader */
{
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
    static const uint8_t length[2] = {LOADER_RAM >> 8, LOADER_RAM & 0xFFu};
    uint32_t r;
    if ((r = say((const uint8_t *)"\0", 1, 0)))
        return r;
    if ((r = say((const uint8_t *)"\x55", 1, 0xAA)))             /* start value of the scrambling */
        return r;
    if ((r = say((const uint8_t *)"\x63", 1, 0xAA)))             /* 99: take any version */
        return r;
    if ((r = say((const uint8_t *)"2.10-E00", 8, 0xAA)))
        return r;
    if ((r = say(length, 2, length[0])))                         /* it sends the length back */
        return r;
    return get_byte(500) == length[1] ? 0 : OTHER_ANSWER;
}

static int hide(uint32_t p)                      /* one byte, scrambled. 0 = sent */
{
    const int r = put_byte((p ^ (before + counter)) & 0xFFu);
    before = p;
    counter = (counter + 1u) & 0xFFu;
    return r;
}

static uint32_t pause(void)                      /* now and then: may we go on? */
{
    ic_sleep_ms(1);
    return quit() ? STOPPED : on_air() ? TRANSMITS : 0;
}

static uint32_t upload(void)
{
    uint32_t r;
    before = 99u ^ 0x55u;
    counter = 13;
    for (uint32_t i = 0; i < LOADER_RAM; i++) {
        if (i == LOADER_RAM - 1u)
            erased = 1;                          /* with this byte it begins to erase */
        if (hide(ram[i]))
            return NOT_SENT;
        if (i % 64u == 63u && (r = pause()))
            return r;
    }
    return get_byte(8000) == 0xAA ? 0 : quit() ? STOPPED : NOT_ERASED;
}

static uint32_t record(const uint8_t *head, uint32_t n, const uint8_t *data, uint32_t m, uint32_t why)   /* 0, or `why` if it says no */
{
    if (hide(0xFE))
        return NOT_SENT;
    for (uint32_t i = 0; i < n + m; i++) {
        uint32_t b = i < n ? head[i] : data[i - n];
        if (b >= 0xFDu) {
            if (hide(0xFF))
                return NOT_SENT;
            b &= 15u;
        }
        if (hide(b))
            return NOT_SENT;
    }
    if (hide(0xFD))
        return NOT_SENT;
    const int b = get_byte(2000);
    if (b != OK)
        ic_log_u32(APP_NAME ".said", (uint32_t)b);
    return b == OK ? 0 : quit() ? STOPPED : why;
}

static uint32_t sum(uint32_t from, uint32_t why) /* is the flash the image up to `from`, and blank behind it? */
{
    uint32_t s = (FLASH - from) * 0xFFu;
    for (uint32_t i = 0; i < from; i++)
        s += image[i];
    const uint8_t head[3] = {1, (uint8_t)(s >> 8), (uint8_t)s};
    step++;
    return record(head, 3, 0, 0, why);
}

static uint32_t page(uint32_t a)
{
    uint32_t blank = 1;
    for (uint32_t i = 0; i < PAGE; i++)
        blank &= image[a + i] == 0xFFu;
    at = a - AREA + PAGE;
    if (blank)
        return 0;                                /* as stock */
    const uint8_t head[4] = {0, (uint8_t)(a >> 16), (uint8_t)(a >> 8), (uint8_t)a};
    return record(head, 4, image + a, PAGE, PAGE_WRONG);
}

static uint32_t fill(void)
{
    uint32_t r;
    if ((r = upload()) || (r = sum(AREA, OTHER_LOADER)))
        return r;
    for (uint32_t a = AREA; a < LAST_PAGE; a += PAGE)
        if ((r = page(a)) || (r = pause()))
            return r;
    if ((r = sum(LAST_PAGE, SUM_WRONG)) || (r = page(LAST_PAGE)))
        return r;
    erased = 0;
    if ((r = sum(FLASH, END_WRONG)))
        return r;
    return reports() ? 0 : NO_START;
}

static uint32_t work(uint32_t what)
{
    uint32_t r;
    erased = 0;
    if (on_air())
        return TRANSMITS;
    if ((r = load()))
        return r;
    if (!take_link())
        return LINK_BUSY;
    if (reports())
        r = IT_RUNS;
    else if (!(r = greet()) && what == 2u) {
        state = WORKING;
        r = fill();
    }
    give_link();
    if (what == 1u)
        return r ? r : CHECKED;
    checked = r != FINE && erased;               /* still wiped: WRITE can be pressed again */
    return r;
}

/* ---- the screen ---- */

NOFPU static void draw(void)
{
    static const char *const ends[] = {
        "DONE: THE SUB CPU RUNS", "SUB CPU IS WIPED, FILE GOOD", "STOPPED", "NO MEMORY: SWITCH OFF AND ON", "NO SUBWRITE.BIN ON THE CARD",
        "SUBWRITE.BIN IS NOT RIGHT", "RADIO IS TRANSMITTING", "LINK NEVER FREE", "SUB CPU IS FINE", "SILENT, AND NO LOADER", "LOADER ANSWERS OTHERWISE",
        "A BYTE WAS NOT TAKEN", "NO WORD AFTER ERASING", "FILE IS FOR ANOTHER LOADER", "A PAGE WAS NOT WRITTEN", "SUM WRONG BEFORE THE END", "SUM WRONG AT THE END",
        "WRITTEN, BUT SILENT", "RADIO USED THE LINK TOO"};
    char b[64];
    const uint32_t s = state, busy = order || (s != IDLE && s != DONE), r = result, bad = s == DONE && r > CHECKED && r != IT_RUNS;
    line(0, busy ? "SUB WRITE: DON'T SWITCH OFF" : "SUB WRITE", busy ? IC_COL_WARN : IC_COL_TEXT);
    line(1, s == IDLE ? "FIRST: CHECK" : s == CHECKING ? "FILE, THEN THE SUB CPU" : s == WORKING ? at ? "WRITING" : "ERASING" : ends[r], bad ? IC_COL_WARN : busy ? IC_COL_ORANGE : IC_COL_TEXT);
    b[0] = 0;
    if (at)
        add(num(add(b, "BYTE "), at), " OF 24576");
    else if (bad && step)
        num(add(b, "STEP "), step);
    line(2, b, IC_COL_TEXT);
    b[0] = 0;
    if (s != IDLE && file_good)
        add(add(b, "FILE 2.10-J00, "), word(room + 24) ? "READ OUT" : "MADE FROM E");
    line(3, b, IC_COL_TEXT);
    line(4, s != DONE ? "" : r == IT_RUNS ? "NOTHING TO DO" : r == CHECKED ? "NEXT: WRITE" : r == FINE ? "NOW SWITCH OFF AND ON" : erased ? "STILL WIPED: WRITE AGAIN" : !awake ? "SUB CPU SILENT: OFF AND ON" : "",
         erased || !awake ? IC_COL_WARN : IC_COL_TEXT);
    buttons(busy);
}
