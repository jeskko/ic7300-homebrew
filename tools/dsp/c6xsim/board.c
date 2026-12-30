/* The IC-7300 board around the DSP: just enough of EDMA3, McASP1, SPI0 flash and the PSC for the
 * stock main loop to run.  Audio is exchanged a block at a time (8 frames of 96 kHz I2S). */
#define IPR_A 0x01c01068u
#define ICR_A 0x01c01070u
u8 *flash; u32 flash_len;
u32 ext_ipr;                       /* debug: event bits raised from Python */
static u32 ipr, spi_n, spi_cmd, spi_addr, spi_out = 0xff, rdata_ready, rbuf2;
u64 max_block_cyc, tot_block_cyc; u32 n_gpio; typedef struct { u64 cyc; u32 addr, val; } glog_t; glog_t glog[1 << 16];

static u32 io32(u32 a) { u32 v; memcpy(&v, IO + (a - IOB), 4); return v; }
static u32 board_read(u32 a, u32 v) {
    if (a == IPR_A) { ipr |= ext_ipr; ext_ipr = 0; return ipr; }
    if ((a >= 0x01c10800u && a < 0x01c10a00u) || (a >= 0x01e27800u && a < 0x01e27a00u)) return io32(a + 0x200) & 0x1f;   /* PSC MDSTAT = MDCTL.NEXT */
    if (a >= 0x01845000u && a < 0x01845100u) return 0;         /* L1/L2 cache writeback and invalidate commands: always finished */
    if (a == 0x01c41040u) return spi_out;                      /* SPIBUF: never busy */
    if (a == 0x01d04080u) return rdata_ready ? 0x20 : 0;       /* McASP1 RSTAT.RDATA */
    if (a == 0x01d04288u) { rdata_ready = 0; return rbuf2; }
    return v;
}
static void board_write(u32 a, u32 v) {
    if (a == ICR_A) ipr &= ~v;
    else if (a == 0x01c4103cu) {                               /* SPIDAT1: CSHOLD = bit 28 */
        u32 b = v & 0xff; spi_out = 0xff;
        if (spi_n == 0) { spi_cmd = b; spi_addr = 0; }
        else if (spi_n < 4) spi_addr = spi_addr << 8 | b;
        else if (spi_cmd == 0x03 && spi_addr < flash_len) spi_out = flash[spi_addr++];
        spi_n = v & 0x10000000u ? spi_n + 1 : 0;               /* the last byte goes out with CSHOLD already clear */
    } else if (a >= 0x01e26000u && a < 0x01e27000u && n_gpio < (1u << 16)) glog[n_gpio++] = (glog_t){cyc, a, v};
}

#define LOOP_TOP 0x11812680u
#define RXB 0x1181e550u
#define TXB 0x1181e6d0u
static int to_idle(u64 lim) {                                  /* run until two passes of the main loop find nothing to do */
    u32 i = (LOOP_TOP - L2B) >> 1; u8 old = bpmap[i]; int idle = 0, r; u64 end = cyc + lim;
    for (;;) {
        bpmap[i] = 1; r = run(lim); bpmap[i] = old;
        if (r != STOP_BP || pc != LOOP_TOP) return r;
        u32 wr_, rd_; memcpy(&wr_, L2 + 0x19308, 4); memcpy(&rd_, L2 + 0x1930c, 4);
        if (!(ipr & 6) && !irq_pending && wr_ == rd_) { if (++idle >= 3) return 0; } else idle = 0;
        if (cyc > end) return STOP_LIMIT + 10;
    }
}
int settle(void) { return to_idle(3000000); }
/* deliver one link frame: rx = command word (have != 0) or none; returns the DSP's word for that frame */
int link_frame(u32 w, int have) {
    rbuf2 = w; rdata_ready = have; irq_pending |= 1u << 7; return to_idle(3000000);
}
/* n blocks; rx[n][2 slots][8 frames][3 = AXR3,5,7], tx[n][2][8][4 = AXR0,2,4,6] */
static u32 pp;
int blocks(u32 n, const s32 *rx, s32 *tx) {
    for (u32 k = 0; k < n; k++) {
        memcpy(L2 + (RXB - L2B) + pp * 0xc0, rx + k * 48, 192);
        ipr |= 2u << pp; u64 c0 = cyc;
        int r = to_idle(3000000); if (r) return r;
        c0 = cyc - c0; tot_block_cyc += c0; if (c0 > max_block_cyc) max_block_cyc = c0;
        if (tx) memcpy(tx + k * 64, L2 + (TXB - L2B) + pp * 0x100, 256);
        pp ^= 1;
    }
    return 0;
}
