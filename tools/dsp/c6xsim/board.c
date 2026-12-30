/* The IC-7300 board around the DSP: just enough of EDMA3, the McASPs, SPI0 flash, the FPGA's configuration pins and the PSC for the
 * stock main loop to run.  Audio is exchanged a block at a time (8 frames of 96 kHz I2S). */
#define IPR_A 0x01c01068u
#define ICR_A 0x01c01070u
u8 *flash; u32 flash_len;
u32 ext_ipr;                       /* debug: event bits raised from Python */
static u32 ipr, spi_n, spi_cmd, spi_addr, spi_out = 0xff, rdata_ready, rbuf2;
u64 max_block_cyc, tot_block_cyc; u32 n_gpio; typedef struct { u64 cyc; u32 addr, val; } glog_t; glog_t glog[1 << 16];

static u32 io32(u32 a) { u32 v; memcpy(&v, IO + (a - IOB), 4); return v; }

/* FPGA configuration pins and the audio clock it makes.  fpga_mode: 0 works, 1 nSTATUS stuck high, 2 stuck low, 3 CONF_DONE never comes.
 * fpga_need = configuration bytes until CONF_DONE (small by default: the real 859 KB cost a second per boot). */
u32 fpga_mode, fpga_need = 256, fpga_bytes, ext_bclk = 1, ext_frm = 1, frwt, booting = 1, n_erase, n_prog;
static u32 gbl0, wel, wip, prog_n; static u64 audio_t0;
#define NCONFIG (io32(0x01e26064u) >> 24 & 1)
int fpga_done(void) { return fpga_mode == 0 && NCONFIG && fpga_bytes >= fpga_need; }
/* McASP0: is the bit clock running?  external = the FPGA's, internal = 12.288 MHz crystal through two dividers */
static int bclk0(void) {
    if (!(io32(0x01d000b0u) & 0x20)) return ext_bclk && fpga_done();
    return (io32(0x01d000b4u) >> 15 & 1) && (gbl0 >> 9 & 1);
}
/* 0 no audio blocks, 1 from the FPGA's clock, 2 from the DSP's own crystal at the right rate, -1 own clock at a wrong rate */
int audio_src(void) {
    u32 c = io32(0x01d000b0u), f = io32(0x01d000acu);
    if ((gbl0 & 0x1f1f) != 0x1f1f || !bclk0() || f >> 7 != 2) return 0;
    if (!(f & 2)) return !(ext_frm && fpga_done()) ? 0 : c & 0x20 ? -1 : 1;
    if (!(c & 0x20)) return -1;
    return ((io32(0x01d000b4u) & 0xfff) + 1) * ((c & 0x1f) + 1) == 2 && io32(0x01d00014u) == 85 ? 2 : -1;
}
static void gbl0_write(u32 v, u32 mask) {                      /* a reset bit changes only when its clock runs */
    u32 h = 0x202 & mask; gbl0 = (gbl0 & ~h) | (v & h);        /* AHCLK dividers run from AUXCLK in every setup used */
    if (bclk0()) { h = 0x1d1d & mask; gbl0 = (gbl0 & ~h) | (v & h); }
    if (audio_src() > 0) { if (!audio_t0) audio_t0 = cyc; } else audio_t0 = 0;
}
static u32 board_read(u32 a, u32 v) {
    if (a == IPR_A) { ipr |= ext_ipr; ext_ipr = 0; return ipr | (booting && audio_t0 && cyc - audio_t0 > 30720 ? 2 : 0); }
    if (a == 0x01d00044u || a == 0x01d00060u || a == 0x01d000a0u) return gbl0;     /* RGBLCTL and XGBLCTL are views of GBLCTL */
    if (a == 0x01e26070u) return (v & ~0x02200000u) | (fpga_mode == 1 || (fpga_mode != 2 && NCONFIG) ? 1u << 25 : 0) | (fpga_done() ? 1u << 21 : 0);
    if (a == 0x01e26098u) return (v & ~0x01000000u) | frwt << 24;
    if ((a >= 0x01c10800u && a < 0x01c10a00u) || (a >= 0x01e27800u && a < 0x01e27a00u)) return io32(a + 0x200) & 0x1f;   /* PSC MDSTAT = MDCTL.NEXT */
    if (a >= 0x01845000u && a < 0x01845100u) return 0;         /* L1/L2 cache writeback and invalidate commands: always finished */
    if (a == 0x01c41040u) return spi_out;                      /* SPIBUF: never busy */
    if (a == 0x01d04080u) return rdata_ready ? 0x20 : 0;       /* McASP1 RSTAT.RDATA */
    if (a == 0x01d04288u) { rdata_ready = 0; return rbuf2; }
    return v;
}
static void board_write(u32 a, u32 v) {
    if (a == ICR_A) ipr &= ~v;
    else if (a == 0x01d00044u) gbl0_write(v, 0x1f1f);
    else if (a == 0x01d00060u) gbl0_write(v, 0x1f);
    else if (a == 0x01d000a0u) gbl0_write(v, 0x1f00);
    else if (a == 0x01c4103cu && io32(0x01c41004u) >> 24 & 1) {    /* SPIDAT1, SPI enabled: CSHOLD = bit 28 */
        u32 b = v & 0xff; spi_out = 0xff;
        if (spi_n == 0) { spi_cmd = b; spi_addr = prog_n = 0; if (b == 0x06) wel = 1; }
        else if (spi_cmd == 0x05) { spi_out = wip ? 1 : 0; if (wip) wip--; }
        else if (spi_n < 4) spi_addr = spi_addr << 8 | b;
        else if (spi_cmd == 0x03 && spi_addr < flash_len) { if (spi_addr >= 0x100008u && spi_addr < 0x200000u) fpga_bytes++; spi_out = flash[spi_addr++]; }
        else if (spi_cmd == 0x02 && wel && !wip && spi_addr < flash_len) { flash[spi_addr] &= b; spi_addr = (spi_addr & ~255u) | ((spi_addr + 1) & 255); prog_n++; }
        if (v & 0x10000000u) spi_n++;
        else {                                                 /* the last byte goes out with CSHOLD already clear */
            u32 z = spi_cmd == 0x20 ? 0x1000 : spi_cmd == 0x52 ? 0x8000 : spi_cmd == 0xd8 ? 0x10000 : 0;
            if (z && spi_n == 3 && wel && !wip && (spi_addr & -z) + z <= flash_len) { memset(flash + (spi_addr & -z), 0xff, z); n_erase++; wel = 0; wip = 3; }
            if (prog_n) { n_prog++; wel = 0; wip = 3; }
            spi_n = 0;
        }
    } else if (a >= 0x01e26000u && a < 0x01e27000u && n_gpio < (1u << 16)) glog[n_gpio++] = (glog_t){cyc, a, v};
    if (a == 0x01e26064u && !(v >> 24 & 1)) fpga_bytes = 0;
}

#define LOOP_TOP 0x11812680u
#define RXB 0x1181e550u
#define TXB 0x1181e6d0u
static int to_idle(u64 lim) {                                  /* run until two passes of the main loop find nothing to do */
    u32 i = (LOOP_TOP - L2B) >> 1; u8 old = bpmap[i]; int idle = 0, r; u64 end = cyc + lim;
    for (;;) {
        bpmap[i] = 1; r = run(lim); bpmap[i] = old;
        if (r == STOP_LIMIT) return STOP_LIMIT + 10;           /* a command that takes this long is an error, not idle */
        if (r != STOP_BP || pc != LOOP_TOP) return r;
        u32 wr_, rd_; memcpy(&wr_, L2 + 0x19308, 4); memcpy(&rd_, L2 + 0x1930c, 4);
        if (!(ipr & 6) && !irq_pending && wr_ == rd_) { if (++idle >= 3) return 0; } else idle = 0;
        if (cyc > end) return STOP_LIMIT + 10;
    }
}
int settle(void) { return to_idle(3000000); }
/* deliver one link frame: rx = command word (have != 0) or none; returns the DSP's word for that frame */
u64 link_limit = 3000000;                                      /* the copy that ends a DSP update needs more */
int link_frame(u32 w, int have) {
    rbuf2 = w; rdata_ready = have; irq_pending |= 1u << 7; return to_idle(link_limit);
}
/* n blocks; rx[n][2 slots][8 frames][3 = AXR3,5,7], tx[n][2][8][4 = AXR0,2,4,6] */
static u32 pp;
int blocks(u32 n, const s32 *rx, s32 *tx) {
    if (audio_src() <= 0) return -20;                          /* no (or a wrong) audio clock: no blocks */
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
