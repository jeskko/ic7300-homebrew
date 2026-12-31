/* Clock test app (sdk/loader/test_clock.py): hb_clock32() read as hard as an app can.
 * By GM4BRI, from the OpenHamShack fork (github.com/OpenHamShack/icom-emu, MIT).
 *
 * Two readers at once, each checking every reading against the one before it and against the
 * RTOS tick count read around it:
 *  - the audio hook, in the 250 us system-tick ISR, about 1333 times a second. It is the reader
 *    that can land while an OSTM0 reload is still owed to the tick count (sdk/runtime/clock.c);
 *  - the UI loop, 200 back to back between yields. (Without the yields, a loop of peripheral
 *    reads under -icount slowed the whole emulator to a fiftieth of real time.)
 * A reading is "off" if it is not within the tick count's window: from the count read before
 * it, to one tick past the count read after it (a reload the RTOS has not counted yet). The
 * test also compares the ISR's latest reading with QEMU's virtual clock while the guest is
 * stopped. Nothing is drawn; EXIT ends it.
 */
#include "hb/abi.h"
#include "hb/app.h"
#include "hb/input.h"

struct hb_loader_api *hb__runtime_api(void);    /* sdk/runtime/runtime.c */

#define OSTM0_CMP       (*(volatile uint32_t *)0xFCFEC000u)

struct reader {
    uint32_t n, back, off, max_step, last;
    bool have;
};

/* Read by the test; ISR fields are written only by the ISR, UI fields only by the loop. */
volatile struct reader g_isr, g_ui;
volatile uint32_t g_isr_last_ms;

static void check(volatile struct reader *r, uint32_t before, uint32_t t, uint32_t after)
{
    uint32_t per = OSTM0_CMP + 1;
    if (r->have) {
        uint32_t step = t - r->last;
        if ((int32_t)step < 0)
            r->back++;
        else if (step > r->max_step)
            r->max_step = step;
    }
    if (t - before * per >= (after - before + 2) * per)
        r->off++;
    r->last = t;
    r->have = true;
    r->n++;
}

static void isr(const int16_t *s, uint32_t n)
{
    (void)s;
    (void)n;
    uint32_t before = hb_millis(), t = hb_clock32(), after = hb_millis();
    check(&g_isr, before, t, after);
    g_isr_last_ms = after;
}

int main(void)
{
    struct hb_loader_api *api = hb__runtime_api();
    if (!api || api->abi_version < 4)
        return 0;
    api->audio_hook = isr;
    while (!hb_key_down(HB_KEY_EXIT)) {
        for (int i = 0; i < 200; i++) {
            uint32_t before = hb_millis(), t = hb_clock32(), after = hb_millis();
            check(&g_ui, before, t, after);
        }
        hb_yield();
    }
    api->audio_hook = 0;
    return 0;
}
