/* Test of src/names.c on a PC:  names FOLDER < lines "u NUMBER", "g NUMBER [HZ CC]", "r HZ CC", "p HZ SLOT GROUP" (-1 = private)  -> one line of answer each */
#include <stdio.h>
#include <string.h>
#include "../src/names.h"
static const char *folder;
static int reads, scale = 4096;
static int rd(const char *file, uint32_t at, void *to, uint32_t n)
{
    char p[500];
    snprintf(p, sizeof p, "%s/%s", folder, file);
    FILE *f = fopen(p, "rb");
    if (!f) return -1;
    fseek(f, at, SEEK_SET);
    if ((int)n > scale) n = (uint32_t)scale;                    /* a card may give less than asked for */
    int k = (int)fread(to, 1, n, f);
    fclose(f);
    reads++;
    return k;
}
static int whole(const char *file, uint32_t at, void *to, uint32_t n) { int s = scale; scale = 1 << 30; int k = rd(file, at, to, n); scale = s; return k; }
int main(int c, char **v)
{
    static struct names s;
    char l[200];
    unsigned a, b; int cc;
    folder = v[1];
    if (c > 2) sscanf(v[2], "%d", &scale);
    names_load(&s, scale == 4096 ? whole : rd);
    printf("%u users, %u groups, %u + %u for one repeater, %zu bytes, %d reads\n", s.users, s.groups, s.repeaters, s.owns, sizeof s, reads);
    while (fgets(l, sizeof l, stdin)) {
        if (sscanf(l, "u %u", &a) == 1) {
            const struct names_user *u = names_fetch(&s, whole, a) ? names_kept(&s, a) : 0;
            u ? printf("%s|%s|%s\n", u->call, u->first, u->city) : puts("unreadable");
        } else if (sscanf(l, "r %u %d", &a, &cc) == 2) {
            const struct names_repeater *r = names_repeater(&s, a, cc);
            puts(r ? r->name : "-");
        } else if (sscanf(l, "p %u %u %d", &a, &b, &cc) == 3) {
            const struct names_repeater *r = names_repeater(&s, a, -1);
            printf("%u %d\n", names_play(&s, r, b, cc > 0, (uint32_t)(cc > 0 ? cc : -cc)), names_rules(&s, r));
        } else if (l[0] == 'g') {
            int n = sscanf(l, "g %u %u %d", &a, &b, &cc);
            const char *g = names_group(&s, n == 3 ? names_repeater(&s, b, cc) : 0, a);
            puts(g ? g : "-");
        }
    }
}
