/*
 * RZ/A1H 10-bit wired A/D converter (ADC, 0xE8005800) with a rough PA board
 * stand-in behind it (see "What is modeled").
 *
 * 2026-09-21, continued (OpenVG-rendering thread). Why this exists:
 *
 *   A full `-d unimp,guest_errors` survey of a 180s PWRK-hold boot (well past main_idle_loop and
 *   the one render-dispatch pass, per README.md's own Status section) found exactly ONE region
 *   still being touched continuously in steady state, out of everything this machine models:
 *   `io-e8000000` at offset 0x5800-0x580e, ~433 hits/sec for the entire run (78090 total reads,
 *   vs. every other region's one-time boot-config few-dozen hits). Every other unimplemented
 *   region this project has ever found this way (VDC50/LVDS, MTU2 TGI4D, the RX-8803LC RTC) turned
 *   out to be a real missing peripheral gating forward progress -- this is the same pattern.
 *
 *   Cross-referenced against the RZ/A1H SVD: 0xE8005800 is the ADC (DRA-DRH data registers at
 *   +0x00-+0x0e, ADCSR at +0x60). Decompiling the real driver confirms it end to end:
 *   `FUN_200b0678` (ADC init) writes ADCSR=0x20bf ONCE (continuous-scan mode, no completion
 *   polling ever follows -- the driver trusts free-running conversion and just rereads whatever's
 *   there), then `FUN_200b5124` (the periodic front-panel/DSP-settings-scan tick, called from
 *   `FUN_200b517c`) unconditionally rereads DRA/DRB/DRC/DRE/DRG/DRH every pass (DRD/DRF are
 *   skipped this boot -- gated on a mode byte that reads clear here, exactly matching the 6-not-8
 *   offsets actually seen in the survey) and right-shifts each raw 16-bit value by 6 before
 *   feeding `dsp_param_table_rebuild_from_settings`. RZ/A1H's ADC left-justifies its 10-bit result
 *   in the top bits of a 16-bit register (bits 15:6), matching that >>6 exactly -- confirms this
 *   is a real 10-bit conversion result, not an arbitrary shift.
 *
 *   Before this device existed, every DRx read fell through to plain unimplemented-device
 *   handling and returned 0 -- permanently, every single pass, forever. Any downstream logic that
 *   only reacts to a control's value *changing* (an S-meter deflection, a knob position, a level
 *   bar) could never see anything happen, since the input never varies from a degenerate all-zero
 *   reading. Not yet confirmed as *the* reason the OpenVG command FIFO stays silent after bring-up
 *   (see README.md's Status section on that), but a real, previously-unmodeled gap in exactly the
 *   subsystem most likely to feed a "does the screen need to redraw" decision, so worth fixing on
 *   its own merits regardless of whether it turns out to be the missing link.
 *
 * What is modeled (2026-12-31): a rough stand-in for the RF and PA boards, so that transmitting and
 * the factory adjustment routine have something to measure. Inputs AN0-AN7 are VDL, IDL, THML, FORL,
 * REFL, ALCL, TPWRL, SWRL (notes/ic7300-signal-chain.md). The numbers are GUESSES fitted to the default
 * calibration block in the firmware's ROM (0x20189740, notes/calibration.md), not measurements:
 *   - receive: no power, no current; REFL must read low there, or the receiver protection holds the
 *     T/R relay in the transmit position.
 *   - transmit (TXS high): forward power is the lowest of what POCV allows, what the drive (DRIV)
 *     gives and what the current limit ICCV allows; ALCL is how far the drive is above POCV; the
 *     current is the idle current of each transistor (from its bias) plus a part for the power.
 * Every input can be fixed from outside with the properties an0..an7 (0xffff = use the model):
 *   qom-set /machine/adc an2 700
 * audio-pct scales the drive (transmit audio level), refl-pct is reflected / forward, and s-meter
 * is the DSP's S-meter field (0xffff = leave it alone).
 */

#include "qemu/osdep.h"
#include "hw/core/sysbus.h"
#include "qemu/module.h"
#include "qom/object.h"

#include "rz_a1h.h"

OBJECT_DECLARE_SIMPLE_TYPE(RZA1HAdcState, RZA1H_ADC)

struct RZA1HAdcState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    uint8_t regs[RZA1H_ADC_SIZE];
    uint16_t fixed[8];
    uint16_t audio_pct, refl_pct;
};

static uint16_t s_meter = 0xffff, irefv_threshold = 186;

int rza1h_s_meter(void)
{
    return s_meter == 0xffff ? -1 : s_meter;
}

int rza1h_irefv_threshold(void)
{
    return irefv_threshold;
}

enum { VDL, IDL, THML, FORL, REFL, ALCL, TPWRL, SWRL };         /* analog inputs */
enum { HFID1V, HFID2V, DIDV, IREFV, POCV, ICCV, FANV, BANV, REFV, DRIV };  /* IC121 outputs */

/* Straight lines between points (x rising). */
static double interp(const double (*p)[2], int n, double x)
{
    for (int i = 1; i < n; i++) {
        if (x <= p[i][0] || i == n - 1) {
            return p[i - 1][1] + (x - p[i - 1][0]) * (p[i][1] - p[i - 1][1]) /
                   (p[i][0] - p[i - 1][0]);
        }
    }
    return 0;
}

/* Idle current in A: nothing below a threshold, then a straight line. */
static double idle_amps(int bias)
{
    return bias > 60 ? (bias - 60) * 0.025 : 0;
}

static int adc_model(RZA1HAdcState *s, int ch)
{
    /* FORL for the default calibration's POCV values, and FORL for DRIV */
    static const double pocv[][2] = { { 0, 71 }, { 63, 209 }, { 147, 511 }, { 215, 756 }, { 255, 900 } };
    static const double driv[][2] = { { 0, 0 }, { 60, 200 }, { 76, 354 }, { 118, 587 }, { 175, 718 }, { 255, 900 } };
    double limit, drive, icc, forward, amps;

    switch (ch) {
    case VDL:
        return 744;
    case THML:
        return 150;
    case TPWRL:
    case SWRL:
        return 0x200;
    }
    if (!rza1h_txs()) {
        return 0;
    }
    limit = interp(pocv, ARRAY_SIZE(pocv), rza1h_dac_value(POCV));
    drive = interp(driv, ARRAY_SIZE(driv), rza1h_dac_value(DRIV)) * s->audio_pct / 100;
    icc = 6.8 * rza1h_dac_value(ICCV);                          /* full limit = no effect */
    forward = MAX(0, MIN(MIN(limit, drive), icc));
    switch (ch) {
    case FORL:
        return MIN(1023, forward);
    case REFL:
        return MIN(1023, forward * s->refl_pct / 100);
    case ALCL:
        return CLAMP((drive - limit) * 0.5, 0, 1023);
    default:                                                    /* IDL: 10.42 A per volt, 3.3 V */
        amps = idle_amps(rza1h_dac_value(HFID1V)) + idle_amps(rza1h_dac_value(HFID2V)) +
               idle_amps(rza1h_dac_value(DIDV)) + forward / 756 * 18;
        return MIN(1023, amps * 1000 / 10.42 * 1023 / 3300);
    }
}

#define ADC_DRA 0x00
#define ADC_DRH 0x0e

static uint64_t rza1h_adc_read(void *opaque, hwaddr offset, unsigned size)
{
    RZA1HAdcState *s = RZA1H_ADC(opaque);
    uint64_t val = 0;

    if (offset <= ADC_DRH && (offset % 2) == 0) {
        int ch = offset / 2;

        /* the 10-bit result is left-aligned in bits 15:6 */
        return (s->fixed[ch] == 0xffff ? adc_model(s, ch) : s->fixed[ch] & 0x3ff) << 6;
    }

    memcpy(&val, &s->regs[offset], size);
    return val;
}

static void rza1h_adc_write(void *opaque, hwaddr offset, uint64_t value,
                            unsigned size)
{
    RZA1HAdcState *s = RZA1H_ADC(opaque);

    memcpy(&s->regs[offset], &value, size);
}

static const MemoryRegionOps rza1h_adc_ops = {
    .read = rza1h_adc_read,
    .write = rza1h_adc_write,
    .valid.min_access_size = 1,
    .valid.max_access_size = 4,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void rza1h_adc_reset(DeviceState *dev)
{
    RZA1HAdcState *s = RZA1H_ADC(dev);

    memset(s->regs, 0, sizeof(s->regs));
}

static void rza1h_adc_init(Object *obj)
{
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);
    RZA1HAdcState *s = RZA1H_ADC(obj);

    memory_region_init_io(&s->iomem, obj, &rza1h_adc_ops, s,
                          TYPE_RZA1H_ADC, RZA1H_ADC_SIZE);
    for (int i = 0; i < 8; i++) {
        g_autofree char *name = g_strdup_printf("an%d", i);

        s->fixed[i] = 0xffff;
        object_property_add_uint16_ptr(obj, name, &s->fixed[i], OBJ_PROP_FLAG_READWRITE);
    }
    s->audio_pct = 110;
    s->refl_pct = 1;
    object_property_add_uint16_ptr(obj, "audio-pct", &s->audio_pct, OBJ_PROP_FLAG_READWRITE);
    object_property_add_uint16_ptr(obj, "refl-pct", &s->refl_pct, OBJ_PROP_FLAG_READWRITE);
    object_property_add_uint16_ptr(obj, "irefv-threshold", &irefv_threshold, OBJ_PROP_FLAG_READWRITE);
    object_property_add_uint16_ptr(obj, "s-meter", &s_meter, OBJ_PROP_FLAG_READWRITE);
    sysbus_init_mmio(sbd, &s->iomem);
}

static void rza1h_adc_class_init(ObjectClass *oc, const void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);

    device_class_set_legacy_reset(dc, rza1h_adc_reset);
}

static const TypeInfo rza1h_adc_info = {
    .name          = TYPE_RZA1H_ADC,
    .parent        = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(RZA1HAdcState),
    .instance_init = rza1h_adc_init,
    .class_init    = rza1h_adc_class_init,
};

static void rza1h_adc_register_types(void)
{
    type_register_static(&rza1h_adc_info);
}

type_init(rza1h_adc_register_types)
