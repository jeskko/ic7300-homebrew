/* Names for the numbers of DMR, from three files made by tools/dmr/dmr_lists.py (and a text editor):
 *   USERS.BIN     number -> callsign, first name, city; too long for the memory, so looked up in the file: one read each
 *   GROUPS.CSV    "244,Finland"
 *   REPEATER.TXT  "[OH0ABC Town]", then lines "rx = 438.0750", "cc = 1", "group = 9 Local"; others are left alone. The first that fits wins
 *                 "play = ts2:9, 244, *" = only these, the first the most important; * = all others, private = private calls
 *                 "mute = 91" = all but these. Before the first "[" they count for every repeater without its own
 * Plain C, integers only, no allocation, no library but memcpy/memset. MIT. */
#ifndef NAMES_H
#define NAMES_H
#include <stdint.h>

#define NAMES_GROUPS 4096
#define NAMES_OWN 1024                   /* "group =" lines of all repeaters together */
#define NAMES_REPEATERS 256
#define NAMES_RULES 1024                 /* entries of all "play" and "mute" lines */
#define NAMES_INDEX 16384                /* times 64 users: 1 million */
#define NAMES_KEPT 16                    /* users looked up last */

struct names_user { volatile uint32_t id; char call[9], first[17], city[21]; };     /* call "" = not in the list */
struct names_group { uint32_t id; char name[20]; };
struct names_repeater { uint32_t hz; int16_t cc; uint16_t own, owns, rule, rules; char name[34]; };    /* cc -1 = not given */
struct names_rule { uint32_t id; uint8_t slot, mute; };    /* slot 0 = both, 1, 2 */

struct names {
    uint32_t users, every, first;        /* records, records per index entry, where they start; users 0 = no list */
    uint32_t groups, owns, repeaters, rules, common;            /* common: rules for every repeater */
    uint32_t next;
    struct names_user kept[NAMES_KEPT];
    struct names_repeater repeater[NAMES_REPEATERS];
    struct names_group own[NAMES_OWN], group[NAMES_GROUPS];
    struct names_rule rule[NAMES_RULES];
    uint32_t index[NAMES_INDEX];
    uint8_t buf[4096];
};

/* n bytes of a file from a place on -> how many there were, < 0 = no such file */
typedef int (*names_read)(const char *file, uint32_t at, void *to, uint32_t n);

void names_load(struct names *s, names_read read);
/* look a user up in the file and keep the answer; 0 = the file could not be read (nothing kept) */
int names_fetch(struct names *s, names_read read, uint32_t id);

/* from what is in memory; 0 = nothing known. These may interrupt the two above. */
const struct names_user *names_kept(const struct names *s, uint32_t id);
const struct names_repeater *names_repeater(const struct names *s, uint32_t hz, int cc);      /* cc -1 = any */
/* may a call be heard? 0 = no, else the larger the more important; 1 when there are no rules. slot 1 or 2; group 0 = a private call */
uint32_t names_play(const struct names *s, const struct names_repeater *at, uint32_t slot, uint32_t group, uint32_t id);
int names_rules(const struct names *s, const struct names_repeater *at);        /* are there any for this repeater? */
const char *names_group(const struct names *s, const struct names_repeater *at, uint32_t id);
#endif
