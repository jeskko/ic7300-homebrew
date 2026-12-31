/* Touch and time (see hb/input.h). */
#include "hb/firmware.h"
#include "hb/input.h"
#include "runtime_internal.h"

#define NO_POSITION 9999        /* X and Y while nothing touches: stock's touch_input_poll (0x20064944) checks it */

void hb_touch_read(hb_touch *t)
{
    volatile uint8_t *r = fw_fp_regs;
    /* The SCIF3 RX path can update the register file between these reads; a torn X/Y pair
     * is at worst one sample off, the next read is whole. */
    t->x = r[FW_FP_TOUCH_X] << 8 | r[FW_FP_TOUCH_X + 1];
    t->y = r[FW_FP_TOUCH_Y] << 8 | r[FW_FP_TOUCH_Y + 1];
    /* The tag alone isn't enough: it can say "touching" without a position. All zero is what the main CPU
     * fills in at power-on (scif3_rx_buffer_reset_defaults, 0x2002aeec), until the panel first reports. */
    t->down = r[FW_FP_TOUCH_TAG] == 0 && t->x != NO_POSITION && t->y != NO_POSITION && (t->x | t->y) != 0;
}

/* The radio's own test for a touch is only "tag 0 and not 9999/9999" (0x200640c8, 0x20064944), and while it sees
 * one it skips its key scanner (0x2002fca8). So a touch that never ends, or tag 0 at 0/0, would leave the radio
 * without keys. Say "no position" instead. The tag stays: a panel that never changes it wouldn't send it again,
 * but any new position overwrites this. One store, so the SCIF3 interrupt can't get in between. */
void hb__touch_forget(void)
{
    if (fw_fp_regs[FW_FP_TOUCH_TAG] == 0)
        *(volatile uint32_t *)&fw_fp_regs[FW_FP_TOUCH_X] = 0x0f270f27;      /* 9999, 9999 big-endian */
}

bool hb_key_down(int key)
{
    if (key < 0 || key >= 8 * (FW_FP_KEYS_LAST - FW_FP_KEYS_FIRST + 1))
        return false;
    return fw_fp_regs[FW_FP_KEYS_FIRST + key / 8] >> (key % 8) & 1;
}

uint32_t hb_millis(void)
{
    return fw_tick_ms;
}
