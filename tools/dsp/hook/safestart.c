/* Startup that can't be stopped by the FPGA, for the IC-7300 DSP.
 *
 * The stock startup waits without a timeout for the FPGA's configuration pins and for the audio clock the FPGA makes.  Without
 * them it never reaches the main loop, so the radio can't send it a new image.  And the main loop raises HSK1 ("ready", GP7[6])
 * only after three audio blocks.  Here every wait on the FPGA has a limit, the command link comes up first, and if no audio block
 * arrives the audio port is restarted from the DSP's own 12.288 MHz crystal: / 2 = 6.144 MHz bit clock, / 64 = 96 kHz frames.
 * The clock pins stay inputs, so nothing is driven onto the FPGA's lines.
 *
 * hook.py points two calls in init_all here (through tramp.asm, which saves every register). */
#include <c6x.h>
typedef unsigned int u32; typedef unsigned char u8; typedef volatile unsigned int vu32;
#define R(a)     (*(vu32 *)(a))
#define GPIO     0x01e26000u
#define OUT45    R(GPIO + 0x64)
#define IN45     R(GPIO + 0x70)
#define NCONFIG  (1u << 24)          /* GP5[8]  out */
#define NSTATUS  (1u << 25)          /* GP5[9]  in  */
#define CONFDONE (1u << 21)          /* GP5[5]  in  */
#define EDMA_IPR R(0x01c01068u)      /* bit 1, 2: receive block in half A, B */
#define MCASP0   0x01d00000u
#define MCASP1   0x01d04000u
#define MS       368640u             /* CPU cycles per millisecond */
#define FPGA_LIMIT  (10 * MS)        /* nSTATUS answers within microseconds */
#define CLOCK_LIMIT (100 * MS)       /* the FPGA's clock after configuration: its PLL locks within about 1 ms */

extern far volatile u8 stk_fpga_tag_valid;
extern far void stk_fpga_configure(void);

/* What happened, for the loader's D4 (peek), at a fixed address: 0 = as stock.
 * bit 0 no valid FPGA tag, 1 nSTATUS didn't answer, 2 CONF_DONE low, 3 no clock (reset bits), 4 clock but no audio blocks,
 * bit 5 running from the DSP's own crystal, 6 not even that gave audio blocks */
#pragma DATA_SECTION(hb_boot, ".hbstat")
far volatile u32 hb_boot = 0;

static int wait_bits(u32 a, u32 mask, u32 want, u32 t0, u32 limit) {
    while ((R(a) & mask) != want) if (TSCL - t0 > limit) return 0;
    return 1;
}

void hb_fpga(void) {
    u32 t; TSCL = 0;                                           /* starts the counter */
    if (!stk_fpga_tag_valid) { hb_boot |= 1; return; }         /* stock does nothing either */
    OUT45 &= ~NCONFIG; t = TSCL;
    if (wait_bits(GPIO + 0x70, NSTATUS, 0, t, FPGA_LIMIT)) {
        OUT45 |= NCONFIG; t = TSCL;
        if (wait_bits(GPIO + 0x70, NSTATUS, NSTATUS, t, FPGA_LIMIT)) {
            stk_fpga_configure();                              /* pulses nCONFIG again; its CONF_DONE loop ends at flash 0x2fffff */
            if (!(IN45 & CONFDONE)) hb_boot |= 4;
            return;
        }
    }
    OUT45 |= NCONFIG; hb_boot |= 2;
}

/* register offset, value: the stock settings, in the stock order */
static far const unsigned short off0[] = {0x04, 0x64, 0x68, 0x6c, 0x70, 0x74, 0x78, 0x7c, 0x88, 0xa4, 0xa8, 0xac, 0xb0, 0xb4, 0xb8, 0xbc, 0xc8,
    0x180, 0x188, 0x18c, 0x190, 0x194, 0x198, 0x19c, 0x10, 0x14, 0x50, 0x4c, 0x48};
static far const u32 val0[] = {1, ~0u, 0x180f0, 0x111, 0x81, 0x8001, 3, 0, 0xff0008, ~0u, 0x180f0, 0x111, 0x81, 0x8001, 3, 0, 0xff0008,
    13, 13, 14, 13, 14, 13, 14, 0, 85, 0, 0, 0};
static far const unsigned short off1[] = {0x04, 0x64, 0x68, 0x6c, 0x70, 0x74, 0x78, 0x7c, 0x88, 0xa4, 0xa8, 0xac, 0xb0, 0xb4, 0xb8, 0xbc, 0xc8,
    0x48, 0x10, 0x14, 0x188, 0x184};
static far const u32 val1[] = {1, ~0u, 0x180f8, 0, 0x80, 0, 1, 32, 0, ~0u, 0x180f0, 0, 0xc0, 0, 1, 32, 0, 0, 505, 2, 2, 1};

/* the five reset releases, transmit then receive each; 0 = the clock isn't there */
static int release(u32 m, int port1, u32 t0, u32 limit) {
    static far const u8 step[] = {1, 0, 2, 3, 4};              /* high clock, clock, serializers, state machine, frame sync */
    int i, k;
    for (i = 0; i < 5; i++) {
        u32 x = 0x100u << step[i], r = 1u << step[i];
        if (i == 2) { R(m + 0xc0) = 0xffff; R(m + 0x80) = 0xffff; }
        if (i == 3) {
            if (port1) { R(m + 0x204) = 0; R(m + 0x288) = 0; }
            else { for (k = 0; k < 8; k += 2) R(m + 0x200 + 4 * k) = 0; for (k = 3; k < 8; k += 2) R(m + 0x280 + 4 * k) = 0; }
        }
        R(m + 0xa0) |= x; if (!wait_bits(m + 0xa0, x, x, t0, limit)) return 0;
        R(m + 0x60) |= r; if (!wait_bits(m + 0x60, r, r, t0, limit)) return 0;
    }
    return 1;
}
static void setup(u32 m, const unsigned short *o, const u32 *v, int n) {
    int i; R(m + 0x44) = 0; R(m + 0x60) = 0; R(m + 0xa0) = 0;
    for (i = 0; i < n; i++) R(m + o[i]) = v[i];
}
static int blocks_arrive(u32 t0, u32 limit) {
    while (!(EDMA_IPR & 6)) if (TSCL - t0 > limit) return 0;
    return 1;
}

void hb_mcasp(void) {
    u32 t;
    /* The command link first.  Its clock comes from the CPU: without it there is nothing to wait for, so no limit (as stock). */
    setup(MCASP1, off1, val1, sizeof off1 / sizeof *off1);
    do t = TSCL; while (!release(MCASP1, 1, t, CLOCK_LIMIT));

    setup(MCASP0, off0, val0, sizeof off0 / sizeof *off0); t = TSCL;
    if (!release(MCASP0, 0, t, CLOCK_LIMIT)) hb_boot |= 8;
    else if (!blocks_arrive(t, CLOCK_LIMIT)) hb_boot |= 16;
    else return;

    hb_boot |= 32;
    R(MCASP0 + 0x44) = 0; t = TSCL; wait_bits(MCASP0 + 0x44, 0x1f1f, 0, t, MS);     /* only takes effect if a clock runs */
    setup(MCASP0, off0, val0, sizeof off0 / sizeof *off0);
    R(MCASP0 + 0xac) = 0x113;                                  /* AFSXCTL: own frame sync */
    R(MCASP0 + 0xb0) = 0xa0;                                   /* ACLKXCTL: own bit clock, / 1; AHCLKXCTL is 0x8001 already: crystal / 2 */
    R(MCASP0 + 0x44) = 0; t = TSCL; wait_bits(MCASP0 + 0x44, 0x1f1f, 0, t, MS);
    /* The DMA channels are left alone: receive hasn't moved without a clock, and init_edma would also reset the live command link. */
    t = TSCL;
    if (!release(MCASP0, 0, t, CLOCK_LIMIT) || !blocks_arrive(t, CLOCK_LIMIT)) hb_boot |= 64;
}
