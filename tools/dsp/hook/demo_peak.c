/* Example of code loaded into DSP RAM: a peaking filter (+12 dB at 700 Hz, Q 5) in the receive audio of SSB and CW.
 * hb_start is called once by the loader (D3).  hb_af then runs once per 12 kHz sample instead of the stock 0.25 * x stage. */
extern far float (*volatile stk_af_func)(float);
extern float hb_af_entry(float);
/* RBJ peaking EQ, fs 12000, f0 700, Q 5, +12 dB: computed by hook.py --peak */
#include "peak_coef.h"
static far float x1 = 0, x2 = 0, y1 = 0, y2 = 0;
float hb_af(float x) {
    float y = B0_ * x + B1_ * x1 + B2_ * x2 - A1_ * y1 - A2_ * y2;
    x2 = x1; x1 = x; y2 = y1; y1 = y;
    return 0.25f * y;
}
unsigned hb_start(void) { stk_af_func = hb_af_entry; return 0x7300; }
