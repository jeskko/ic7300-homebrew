/* RAM loader for the IC-7300 DSP: four handlers for command opcodes the stock firmware ignores.
 * Nothing here writes flash: whatever is loaded is gone after a power cycle.
 *   D0 aaaaaa   address = 0x11800000 + a, checksum = 0
 *   D1 b2 b1 b0 store three bytes (b0 first), add them to the checksum
 *   D2 ......   reply: bytes stored since D0 (12 bits) << 16 | checksum (16 bits)
 *   D3 aaaaaa   make the caches coherent, call 0x11800000 + a, reply with its return value (28 bits)
 *   D4 aaaaaa   reply: the three bytes at 0x11800000 + a
 * Replies use telemetry word C6 (class F), like the answers to the E0 identity query. */
typedef unsigned int u32; typedef unsigned char u8; typedef volatile unsigned int vu32;
extern far vu32 stk_C6, stk_C6_stamp;
#define L2      0x11800000u
#define L1PINV  (*(vu32 *)0x01845028)
#define L1DWB   (*(vu32 *)0x01845040)
static far u32 addr = L2 + 0x34000, sum = 0, count = 0;

static void reply(u32 v) { stk_C6 = (stk_C6 & 0xf0000000u) | (v & 0x0fffffffu); stk_C6_stamp++; }
void hb_cmd_addr(u32 w) { addr = L2 + (w & 0x3ffff); sum = count = 0; }
void hb_cmd_data(u32 w) {
    int i;
    for (i = 0; i < 3; i++, w >>= 8) if (addr < L2 + 0x40000) { *(volatile u8 *)addr++ = (u8)w; sum += w & 0xff; count++; }
}
void hb_cmd_sum(u32 w) { reply((count & 0xfff) << 16 | (sum & 0xffff)); }
void hb_cmd_call(u32 w) {
    L1DWB = 1; while (L1DWB & 1) ;
    L1PINV = 1; while (L1PINV & 1) ;
    reply(((u32 (*)(void))(L2 + (w & 0x3fffe)))());
}
void hb_cmd_peek(u32 w) { volatile u8 *p = (volatile u8 *)(L2 + (w & 0x3ffff)); reply(p[0] | p[1] << 8 | (u32)p[2] << 16); }
