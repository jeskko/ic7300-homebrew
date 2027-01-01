/* See names.h. MIT. */
#include "names.h"
#include <string.h>

#ifdef __arm__
#define ANSWER __attribute__((target("general-regs-only")))     /* called from ui.tick, which must leave the FPU alone */
#else
#define ANSWER
#endif
#define BARRIER() __asm__ volatile("" ::: "memory")             /* one CPU: only the compiler may not reorder */

static uint32_t le(const uint8_t *p) { return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }

/* ---- text ---- */

/* The small letters of the radio are ASCII. Latin letters with marks (UTF-8 C3 80 to C3 BF) lose the mark, others become '?' */
static const char *const base = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYTsaaaaaaaceeeeiiiidnooooo/ouuuuyty";

static void copy(char *to, uint32_t size, const char *s, const char *end)       /* trimmed */
{
    uint32_t n = 0;
    while (s < end && (*s == ' ' || *s == '\t'))
        s++;
    while (end > s && (end[-1] == ' ' || end[-1] == '\t'))
        end--;
    while (s < end && n + 1 < size) {
        uint8_t c = (uint8_t)*s++;
        if (c == 0xC3 && s < end && ((uint8_t)*s & 0xC0) == 0x80)
            c = (uint8_t)base[(uint8_t)*s++ & 0x3F];
        else if (c >= 0x80) {
            while (s < end && ((uint8_t)*s & 0xC0) == 0x80)
                s++;
            c = '?';
        }
        to[n++] = (char)(c < ' ' ? ' ' : c);
    }
    to[n] = 0;
}

static const char *number(const char *p, const char *end, uint32_t *v)          /* 0 = none there, or too long */
{
    uint32_t n = 0;
    *v = 0;
    while (p < end && (*p == ' ' || *p == '\t' || *p == '"'))
        p++;
    for (; p < end && *p >= '0' && *p <= '9'; p++, n++)
        *v = *v * 10 + (uint32_t)(*p - '0');
    return n && n < 10 ? p : 0;
}

static uint32_t megahertz(const char *p, const char *end)                       /* "438.0750" -> Hz; 0 = not a frequency */
{
    uint32_t mhz, hz = 0, unit = 100000;
    p = number(p, end, &mhz);
    if (!p || mhz < 1 || mhz > 4000)
        return 0;
    if (p < end && (*p == '.' || *p == ','))
        for (p++; p < end && *p >= '0' && *p <= '9'; p++, unit /= 10)
            hz += unit * (uint32_t)(*p - '0');
    return mhz * 1000000 + hz;
}

static void group_line(struct names *s, const char *p, const char *end)
{
    struct names_group *g = &s->group[s->groups];
    if (s->groups == NAMES_GROUPS || !(p = number(p, end, &g->id)) || !g->id)
        return;
    while (p < end && (*p == '"' || *p == ',' || *p == ';' || *p == ' ' || *p == '\t'))
        p++;
    const char *e = p;
    while (e < end && *e != '"' && *e != ',' && *e != ';')
        e++;
    copy(g->name, sizeof g->name, p, e);
    BARRIER();
    if (g->name[0])
        s->groups++;
}

static int word(const char **p, const char *end, const char *w)                 /* "w =", whatever the case */
{
    const char *q = *p;
    for (; *w; w++, q++)
        if (q == end || (*q | 0x20) != *w)
            return 0;
    while (q < end && (*q == ' ' || *q == '\t'))
        q++;
    if (q == end || *q != '=')
        return 0;
    *p = q + 1;
    return 1;
}

#define ALL 0xFFFFFFFFu
#define PRIVATE 0xFFFFFFFEu

static void rules(struct names *s, const char *p, const char *end, uint8_t mute)   /* "ts2:9 Local, 244, *" */
{
    while (p < end && *p != '#' && s->rules < NAMES_RULES) {
        struct names_rule *r = &s->rule[s->rules];
        uint32_t v = 0;
        while (p < end && (*p == ' ' || *p == '\t' || *p == ','))
            p++;
        r->slot = 0;
        r->mute = mute;
        if (end - p > 4 && (p[0] | 0x20) == 't' && (p[1] | 0x20) == 's' && (p[2] == '1' || p[2] == '2') && p[3] == ':') {
            r->slot = (uint8_t)(p[2] - '0');
            p += 4;
        }
        if (p < end && *p == '*')
            v = ALL;
        else if (p < end && (*p | 0x20) == 'p')
            v = PRIVATE;
        else
            number(p, end, &v);
        while (p < end && *p != ',' && *p != '#')
            p++;
        r->id = v;
        BARRIER();
        if (v) {
            s->rules++;
            if (s->repeaters)
                s->repeater[s->repeaters - 1].rules++;
            else
                s->common++;
        }
    }
}

static void repeater_line(struct names *s, const char *p, const char *end)
{
    while (p < end && (*p == ' ' || *p == '\t'))
        p++;
    if (p == end || *p == '#' || *p == ';')
        return;
    if (*p == '[') {
        const char *e = ++p;
        while (e < end && *e != ']')
            e++;
        if (s->repeaters == NAMES_REPEATERS)
            return;
        struct names_repeater *r = &s->repeater[s->repeaters];
        memset(r, 0, sizeof *r);                                /* no frequency yet: fits nowhere */
        BARRIER();
        s->repeaters++;
        r->cc = -1;
        r->own = (uint16_t)s->owns;
        r->rule = (uint16_t)s->rules;
        copy(r->name, sizeof r->name, p, e);
        return;
    }
    if (word(&p, end, "play")) {
        rules(s, p, end, 0);
        return;
    }
    if (word(&p, end, "mute")) {
        rules(s, p, end, 1);
        return;
    }
    if (!s->repeaters)
        return;
    struct names_repeater *r = &s->repeater[s->repeaters - 1];
    uint32_t v;
    if (word(&p, end, "rx"))
        r->hz = megahertz(p, end);
    else if (word(&p, end, "cc")) {
        if (number(p, end, &v) && v < 16)
            r->cc = (int16_t)v;
    } else if (word(&p, end, "group") && s->owns < NAMES_OWN && (p = number(p, end, &v)) && v) {
        struct names_group *g = &s->own[s->owns];
        const char *e = p;
        while (e < end && *e != '#')
            e++;
        g->id = v;
        copy(g->name, sizeof g->name, p, e);
        if (g->name[0]) {
            s->owns++;
            r->owns++;
        }
    }
}

static void each_line(struct names *s, names_read read, const char *file, void (*each)(struct names *, const char *, const char *))
{
    uint32_t at = 0, n = 0;                                     /* in buf: the n bytes of the file before `at` not used yet */
    int skip = 0;                                               /* in the rest of a line that is too long */
    for (;;) {
        int got = read(file, at, s->buf + n, sizeof s->buf - n);
        if (got < 0)
            return;
        at += (uint32_t)got;
        n += (uint32_t)got;
        uint32_t from = 0;
        for (uint32_t i = 0; i < n; i++)
            if (s->buf[i] == '\n' || s->buf[i] == '\r') {
                const char *p = (const char *)s->buf + from, *end = (const char *)s->buf + i;
                if (end - p >= 3 && (uint8_t)p[0] == 0xEF && (uint8_t)p[1] == 0xBB)     /* a byte order mark */
                    p += 3;
                if (!skip)
                    each(s, p, end);
                skip = 0;
                from = i + 1;
            }
        if (!got) {
            if (from < n && !skip)
                each(s, (const char *)s->buf + from, (const char *)s->buf + n);
            return;
        }
        n -= from;
        if (n == sizeof s->buf) {
            n = 0;
            skip = 1;
        } else
            for (uint32_t i = 0; i < n; i++)
                s->buf[i] = s->buf[from + i];
    }
}

/* ---- files ---- */

void names_load(struct names *s, names_read read)
{
    s->users = s->groups = s->owns = s->repeaters = s->rules = s->common = s->next = 0;
    for (uint32_t i = 0; i < NAMES_KEPT; i++)
        s->kept[i].id = 0;
    BARRIER();
    each_line(s, read, "GROUPS.CSV", group_line);
    each_line(s, read, "REPEATER.TXT", repeater_line);

    uint8_t h[32];
    if (read("USERS.BIN", 0, h, sizeof h) != (int)sizeof h || memcmp(h, "DMRUSER1", 8) || le(h + 12) != 48)
        return;
    uint32_t users = le(h + 8), every = le(h + 16), first = le(h + 20);
    if (!users || users > 1u << 24 || !every || every * 48 > sizeof s->buf)
        return;
    uint32_t n = (users + every - 1) / every;
    if (n > NAMES_INDEX || first != 32 + 4 * n || read("USERS.BIN", 32, s->index, 4 * n) != (int)(4 * n))
        return;
    s->every = every;
    s->first = first;
    BARRIER();
    s->users = users;
}

int names_fetch(struct names *s, names_read read, uint32_t id)
{
    const uint8_t *found = 0;
    if (s->users && id >= s->index[0]) {
        uint32_t lo = 0, hi = (s->users + s->every - 1) / s->every;
        while (hi - lo > 1) {                                   /* the last block that starts at or below id */
            uint32_t m = (lo + hi) / 2;
            if (s->index[m] <= id)
                lo = m;
            else
                hi = m;
        }
        uint32_t n = s->users - lo * s->every;
        if (n > s->every)
            n = s->every;
        if (read("USERS.BIN", s->first + 48 * s->every * lo, s->buf, 48 * n) != (int)(48 * n))
            return 0;
        for (uint32_t i = 0; i < n && !found; i++)
            if (le(s->buf + 48 * i) == id)
                found = s->buf + 48 * i;
    }
    struct names_user *u = &s->kept[s->next];
    s->next = (s->next + 1) % NAMES_KEPT;
    u->id = 0;                                                  /* a reader may come at any time: the number first and last */
    BARRIER();
    memset(u->call, 0, sizeof u->call);
    memset(u->first, 0, sizeof u->first);
    memset(u->city, 0, sizeof u->city);
    if (found) {
        memcpy(u->call, found + 4, 8);
        memcpy(u->first, found + 12, 16);
        memcpy(u->city, found + 28, 20);
    }
    BARRIER();
    u->id = id;
    return 1;
}

/* ---- answers ---- */

ANSWER const struct names_user *names_kept(const struct names *s, uint32_t id)
{
    for (uint32_t i = 0; i < NAMES_KEPT && id; i++)
        if (s->kept[i].id == id)
            return &s->kept[i];
    return 0;
}

ANSWER const struct names_repeater *names_repeater(const struct names *s, uint32_t hz, int cc)
{
    for (uint32_t i = 0; i < s->repeaters; i++) {
        const struct names_repeater *r = &s->repeater[i];
        if (r->hz + 3000 > hz && r->hz < hz + 3000 && (cc < 0 || r->cc < 0 || r->cc == cc))
            return r;
    }
    return 0;
}

ANSWER int names_rules(const struct names *s, const struct names_repeater *at)
{
    return (at && at->rules) || s->common;
}

ANSWER uint32_t names_play(const struct names *s, const struct names_repeater *at, uint32_t slot, uint32_t group, uint32_t id)
{
    const int own = at && at->rules;
    const struct names_rule *r = s->rule + (own ? at->rule : 0);
    const uint32_t n = own ? at->rules : s->common;
    uint32_t place = 0, only = 0;
    for (uint32_t i = 0; i < n; i++) {
        const int fits = (!r[i].slot || r[i].slot == slot) && (r[i].id == ALL || (group ? r[i].id == id : r[i].id == PRIVATE));
        if (fits && r[i].mute)
            return 0;
        if (fits && !place)
            place = NAMES_RULES + 1 - i;
        only |= !r[i].mute;
    }
    return place ? place : !only;
}

ANSWER const char *names_group(const struct names *s, const struct names_repeater *at, uint32_t id)
{
    for (uint32_t i = 0; at && i < at->owns; i++)
        if (s->own[at->own + i].id == id)
            return s->own[at->own + i].name;
    for (uint32_t i = 0; i < s->groups; i++)
        if (s->group[i].id == id)
            return s->group[i].name;
    return 0;
}
