/* hb_clock32(): a monotonic 32 MHz clock built from the RTOS tick and OSTM0 (hb/input.h).
 *
 * Written by GM4BRI for the OpenHamShack fork (github.com/OpenHamShack/icom-emu, MIT), taken over
 * unchanged but for this line and the paths. sdk/loader/test_clock.py tests it.
 *
 * Why this is not just a counter read. The firmware runs OSTM0 in interval mode as RTX's tick
 * (R01UH0403EJ0700 ch. 11): CNT counts DOWN from CMP at P0phi = 32 MHz, and at the bottom it
 * reloads CMP and raises GIC 134, so one tick is CMP + 1 counts. CMP is 32000 (1.42), a tick every 1.00003 ms. Until December
 * 2026 the emulator counted CNT up forever and the SDK read it as a free-running clock; on
 * silicon that reading wraps every tick and is useless for anything longer than one. OSTM1 is
 * no better: the firmware starts, stops and clock-gates it around each busy-wait.
 *
 * So the whole ticks come from the firmware's tick counter (fw_tick_ms, RTX's os_time) and the
 * fraction from OSTM0: clock = ticks * (CMP + 1) + (CMP - CNT). That counts P0 exactly, with
 * no drift between the two parts, and wraps at 2^32 counts (134 s) like any 32-bit timer.
 *
 * The hard part is the reload. The tick handler increments os_time some time after CNT has
 * reloaded, and for that interval the naive sum is a whole tick behind. Read in the 1.42
 * listing: RTX's IRQ_Handler (0x200051b8) acknowledges the interrupt (ICCIAR), re-enables IRQs
 * (cpsie i, 0x20005240) and calls the OS tick handler (0x200059b4), which writes ICCEOIR and
 * only then runs rt_systick (0x20188084), whose os_time++ comes after rt_put_rdy_first and
 * rt_chk_robin. A tick is therefore "owed" in three stretches:
 *   1. pending: reloaded, not yet acknowledged (IRQs masked, or a higher-priority ISR running);
 *   2. active: acknowledged, before the EOI;
 *   3. after the EOI, the ~100 instructions before os_time++, with IRQs enabled.
 * Thread code sees none of these (the handler finishes before any task runs again) except 1
 * inside a critical section; ISR code (the loader's audio hook runs in the 250 us MTU2 tick,
 * which nests inside the OS tick) can land in any of them.
 *
 * 1 and 2 are read straight from the GIC: GIC 134's bits in ICDISPR4 and ICDABR4. 3 leaves no
 * trace in hardware, so the clock remembers its last reading: if the tick counter has not moved
 * since a reading that was further into the tick than this one (or that already counted the
 * reload as owed), the counter must have reloaded in between, and the tick is owed. This
 * catches 3 whenever anything read the clock earlier in the tick, which the audio hook, at
 * 0.75 ms intervals, always has; a first-ever reading inside the ~1 us window can come out one
 * tick late, but never earlier than a reading before it.
 *
 * The GIC correction is not taken while CNT reads 0. If TINT is raised as CNT reaches 0, one
 * count before the reload (the manual does not settle it to the count, and the emulator reads 0
 * for one count after the reload), the pending bit appears while the fraction still says "end
 * of tick", and counting it then would put the clock a tick ahead and step it back at the
 * reload. Anywhere else in the tick a pending or active OSTM0 interrupt means an uncounted
 * reload, however late it is being served. (An earlier version took it only in the first half
 * of the tick, reasoning that the latency is microseconds. The emulator without -icount runs
 * its timers late on a busy host: CNT sits at 0 past the deadline, then resumes mid-tick with
 * the interrupt pending, and the probe's tick ISR saw the clock step back once on the build host.)
 *
 * The remembered-reading correction applies only in the first half of a tick (CMP - CNT <
 * half): the window it covers is ~100 instructions after a reload, and the guard stops a wrong
 * correction from feeding itself through the remembered reading for longer than that.
 *
 * Tried first: "CNT near CMP" alone. It cannot tell "reloaded, os_time owed" from "reloaded,
 * os_time already incremented"; both look the same for the whole first part of the tick.
 *
 * Not handled: two reloads owed at once (an interrupt held off for over a millisecond). The
 * RTX tick would lose time then too.
 *
 * The retry loop: os_time read before and after CNT must agree, and CNT is read again after
 * the GIC and must not have reloaded in between (a reload between the CNT read and the GIC
 * read would credit a tick to a fraction from before it).
 */
#include "hb/firmware.h"
#include "hb/input.h"

#define OSTM0_CMP       (*(volatile uint32_t *)0xFCFEC000u)
#define OSTM0_CNT       (*(volatile uint32_t *)0xFCFEC004u)
/* GIC distributor (PL390 at 0xE8201000): set-pending and active bits for IDs 128..159. */
#define GICD_ISPENDR4   (*(volatile uint32_t *)0xE8201210u)
#define GICD_ISACTIVER4 (*(volatile uint32_t *)0xE8201310u)
#define OSTM0_GIC_BIT   (1u << (134 - 128))

/* The last reading, as (tick, fraction). The check above needs it to be no later than the
 * time of this reading's CNT read, so it is read before CNT. Written fraction first and read
 * tick first, so that a pair torn by an interrupt matches a newer fraction with an older or
 * equal tick: a time no later than one really read. A preempted reading that stores late
 * overwrites a newer one with an older one, which is merely weaker evidence. */
static volatile uint32_t s_seen_tick, s_seen_frac;

/* How often each correction fired (not atomic between ISR and thread: a lost count at worst): diagnostics for the probe and the clock test. */
volatile uint32_t hb__clock_owed_gic, hb__clock_owed_seen;

uint32_t hb_clock32(void)
{
    uint32_t ticks, cmp, cnt, frac, seen_tick, seen_frac;
    bool owed;
    for (;;) {
        /* Before CNT: a reading stored after this one's CNT read (an ISR nested here) is
         * legitimately further into the tick, and taking it as evidence of a reload put the
         * UI loop a tick ahead for half a tick at a time in the first emulator run. */
        seen_tick = s_seen_tick;
        seen_frac = s_seen_frac;
        ticks = fw_tick_ms;
        cmp = OSTM0_CMP;
        cnt = OSTM0_CNT;
        if (cnt > cmp)                  /* CMP rewritten under us; never seen */
            cnt = cmp;
        frac = cmp - cnt;
        owed = false;
        if (cnt != 0) {
            owed = ((GICD_ISPENDR4 | GICD_ISACTIVER4) & OSTM0_GIC_BIT) != 0;
            if (OSTM0_CNT > cnt)        /* reloaded since: the GIC bit may be the new tick's */
                continue;
        }
        if (fw_tick_ms == ticks)
            break;
    }
    if (owed) {
        hb__clock_owed_gic++;
    } else if (frac < cmp / 2) {
        if (seen_tick == ticks + 1 || (seen_tick == ticks && seen_frac > frac)) {
            owed = true;
            hb__clock_owed_seen++;
        }
    }
    ticks += owed;
    s_seen_frac = frac;
    s_seen_tick = ticks;
    return ticks * (cmp + 1) + frac;
}
