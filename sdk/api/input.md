# Input: front-panel controls and touch

Front-panel input is decoded: keys, dials, pots and touch arrive from the front-panel MCU (`IC501`) as one
register file over SCIF3 ([front-panel-report](../../notes/front-panel-report.md)). The touch controller
(`IC152`) is resistive and sits behind `IC501`. The older research is in [input-history.md](input-history.md).

## ✅ Available in the SDK now: touch, with an input grab (2026-09-25)

`hb_touch_read()` (`sdk/include/hb/input.h`) returns touch down/X/Y in screen pixels from the
front-panel register file. While an app holds the screen (`hb_gfx_open()`), the loader skips the
firmware's own touch and key handling so the UI underneath doesn't react. Live-tested with
`sdk/examples/cube/`. `hb_key_down(HB_KEY_…)` reads a front-panel key's live bit (the key
names are from `notes/front-panel-report.md`'s key-code table). `sdk/examples/minesweeper/`
quits on EXIT, and the test checks the press doesn't reach the picker afterwards. The dials
aren't wrapped yet, and aren't grabbed either. `notes/front-panel-report.md` has the full
field and key tables.

TRANSMIT is an exception to the grab: while the radio transmits, it still works, so the user can end the
transmission. For time there are `hb_millis()` (1 ms) and `hb_clock32()` (32 MHz).
