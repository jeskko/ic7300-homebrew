# Custom apps: what else needs researching, per example app

Started 2026-08-30, following `sdk/roadmap.md`'s Phase 2/3 (app design/build). Scope of
this file: for four representative example apps, what RTOS/hardware-interface/graphics-library knowledge
this project already has vs. what still needs research — **deliberately excluding** the app-launching
mechanism and memory placement (Phase 2's own open questions), since that's expected to get much easier
once a full live-device memory dump is available via JTAG. Ordered roughly by dependency (each app builds
on the previous one's requirements).

**See also `sdk/api/`** (added 2026-08-30, a synthesis sweep of `notes/*.md` into per-subsystem reference
docs) — `task-model.md`, `serial-civ.md`, `display.md`, `input.md`, `filesystem.md`, `audio.md`,
`settings.md`. Each open question below has a matching, more detailed writeup there with verified function
addresses; this file stays the per-app view, `api/` is the per-subsystem view of the same underlying facts.

## Shared infrastructure every app needs

- ✅ **Task creation**: fully understood. `osThreadCreate` (old name `itron_act_tsk`) creates a task from a
  `{entry_point, priority, flags, stack_size}` 16-byte descriptor (`notes/kernel-rtos.md`'s task catalog) —
  a custom app's own task can very plausibly be spun up the same way once a descriptor can be placed
  somewhere the scheduler reads it (the out-of-scope "launching" question).
- ✅ **Privilege model**: nothing special is needed. The kernel is Keil RTX, all tasks run privileged and share one
  memory map (2026-12-31, `notes/kernel-rtos.md`), so ordinary direct calls work from any task. The older idea of isolated
  user-mode tasks was wrong.
- ✅ **Task-local timing**: RTX's tick and delay functions are available (`osDelay` at 0x20186D0C, 1 ms ticks,
  `notes/kernel-rtos.md`) — no additional research needed for basic game
  loop / periodic-task timing.

## App 1 — Hello world to a serial port

✅ **Done:** [`examples/civ-hello-world/`](examples/civ-hello-world/) sends a CI-V frame. The bullets below
are the 2026-08-30 survey. Since then: the launching mechanism exists, and `civ_tx_byte_send` (0x20011598) only writes a byte
to SCIF0 (CI-V), so it is not a generic channel helper.

**Closest to already-buildable of the four.** Two ways to get text out:

- ✅ **Reuse the CI-V transport as-is.** The full RX *and* TX path is understood:
  `civ_frame_rx_statemachine` for RX framing, and a real TX buffer/preamble-building mechanism already
  traced on the CI-V dispatcher work (`notes/kernel-rtos.md`'s CI-V section — the same `FE FE <dst> <src>`
  framing, sent out through the driver on genuine command replies). A "hello world" that just emits text
  as a CI-V-framed message over the existing REMOTE/USB link needs **no new hardware research at all** —
  every piece (SCIF0 driver init, TX framing, the physical REMOTE-jack/USB path) is already confirmed.
  This is the standout candidate for a genuine first working "app," even before the launching-mechanism
  question is settled, since it could plausibly be tested as a modification to an *existing* handler
  first.
- 🔎 **A truly independent UART "hello world"** (not piggybacking on CI-V's own framing/semantics) needs
  one thing confirmed: the exact low-level SCFTDR/SCFSR polling or the shared TX-queue mechanism
  (`civ_tx_byte_send`, seen called from multiple SCIF0-adjacent sites — plausibly a generic "queue this byte
  for TX on whichever channel" helper, exact register-level behavior not individually re-derived) needs a
  clean, standalone trace so a new task could call it directly without going through the CI-V frame-state
  machine. Low effort — this function is already located, just not documented as its own primitive yet.
- 🔎 **Coexistence**: SCIF0 is *actively used* for real CI-V traffic. A custom app wanting to share it
  needs to either queue politely alongside existing traffic (using the shared TX primitive above, which
  should already serialize correctly) or accept that a naive "hello world" might garble a legitimate CI-V
  session in progress — worth deciding by which failure mode is acceptable for a first test.

## App 2 — Hello world on the display

✅ **Done:** [`examples/hello-gui/`](examples/hello-gui/) (firmware dialog) and the GR3 canvas
([`examples/cube/`](examples/cube/), [`api/display.md`](api/display.md)). The bullets below are the
2026-08-30 survey. VDC5 is now documented ([display-vdc5](../notes/display-vdc5.md)), and apps don't need
the icon blit.

Builds on genuine confirmed infrastructure, but at a level of sophistication ("real EGL/OpenVG") that's
more than a minimal hello-world needs — the research question is really "how much of that can we skip."

- ✅ **The graphics stack is real and already running**: `graphics_stack_startup_egl_openvg` brings up a
  genuine EGL+OpenVG context at boot (`ui_graphics_lifecycle_task`, `notes/kernel-rtos.md`), creating a
  real 480×272 on-screen window surface (the actual touchscreen resolution) plus a 960×552 off-screen
  pixmap. This proves pixels-on-screen is achievable in principle.
- ✅ **A simpler, already-understood primitive exists**: `icon_blit_by_id_v1`/`_v2`
  (`notes/bitmaps.md`) blit a 32-byte-header-plus-BGRA8888-pixel-data icon (708 of them catalogued and
  individually identified) to screen, with a known, simple pixel format (tightly packed, row stride
  padded to 4 pixels). **This is very plausibly the fastest realistic path to "hello world on the
  display"** — if an app can call this existing function with a target coordinate and one of the 708
  known icons (or a hand-built same-format bitmap), it sidesteps needing to touch EGL/OpenVG at all for a
  first test.
- 🔎 **Not yet confirmed**: what buffer `icon_blit_by_id_v1`/`_v2` actually writes into — is it the live
  on-screen EGL window surface directly (meaning a blit shows up immediately), the 960×552 pixmap (which
  per the graphics-lifecycle finding has *no* confirmed path to the display at all — see
  `notes/kernel-rtos.md`'s multi-display investigation), or some other intermediate buffer? Settling this
  is the single most valuable next step for this app specifically.
- 🔎 **The display controller itself (RZ/A1H's VDC5 peripheral) has not been researched at all** in this
  project — no register addresses, no framebuffer base/format/stride derived independently of the EGL
  layer. Not necessarily needed if the icon-blit path pans out, but would matter for anything wanting
  direct pixel access without going through existing app-level primitives (relevant for Tetris below,
  which needs more than pre-baked icons).
- 🔎 **Whether a new task can call into the already-running EGL/OpenVG context** (real Khronos-shaped API
  calls like `eglCreateWindowSurface`/`vgDrawPath`) or whether that context is effectively owned/private to
  `ui_graphics_lifecycle_task` and not safely shareable from a second task — not examined. The EGL/OpenVG
  library's own exported function table/addresses haven't been catalogued either.

## App 3 — A simple game (e.g. Tetris)

**✅ Done 2026-09-25, as a 10×10 Minesweeper instead of Tetris: `sdk/examples/minesweeper/`.** It
uses touch only, drawn as raw raster on the SDK canvas. That README explains why the firmware's
list screens, dialogs and tiles can't express the board. The bullets below are the original
2026-08-30 survey. Their input gaps were closed by `notes/front-panel-report.md` (the full key,
dial and touch field table) and the loader's input grab. The icon-blit idea was superseded by
the GR3 canvas (`sdk/api/display.md`).

Builds on App 2's display access plus real-time input, which is the substantial new research area here.

- 🔎 **Front-panel input is only partially decoded.** `scif3_frame_dispatch_by_type`
  (`notes/front-panel-firmware.md`) parses front-panel packets into a shared status buffer, but **only 2
  of up to 32 message types have any field meaning attached** (the MENU+FUNCTION combo, from the
  service-mode investigation). A game needs at minimum: main-dial rotation (direction + step count),
  and some kind of confirm/rotate/drop action (a soft key, physical button, or touchscreen tap) — none of
  these specific message types are decoded yet. This is the largest concrete research gap for this app.
- 🔎 **The touchscreen controller is unidentified.** `IC152` (`UC6528XBNQ4GRC`) is flagged in the hardware
  BOM as "likely display/touch controller — function not confirmed" (`notes/ic7300-hardware.md`) — its
  actual protocol (I2C? SPI? which main-CPU pins?) hasn't been traced at all. Not required if the game
  uses only the physical main dial + a couple of buttons instead of touch, which is a reasonable scope
  reduction for a first version.
- ✅ **Simple shape drawing**: if the icon-blit path from App 2 pans out, a Tetris board can likely be
  built entirely from small solid-color square icons (easy to synthesize in the confirmed BGRA8888
  format) without needing real vector drawing — avoids depending on the less-understood OpenVG path
  entirely for a first version.
- ✅ **Game loop timing**: covered by the shared RTX functions above — no new research needed.
- ⏭️ **Sound effects**: deliberately worth deferring — would need understanding the DSP-side audio
  playback pipeline (SSIF0/1, `notes/ic7300-signal-chain.md`), which is real infrastructure but adds
  scope without being essential to a first playable version.

## App 4 — An SSTV receiving app

Researched 2026-09-25: [`sstv-app-design.md`](sstv-app-design.md). The requirement text from
before that is kept in [`api/audio-history.md`](api/audio-history.md).

- ✅ **Audio source**: DX_REC L, the demodulated RX audio, in the firmware's 48 kHz ring. It has a
  single reader and is 6 ms deep, so the app needs a loader hook on `ssif_rx0L_ring_push36`
  (ABI v4) that copies it into an app ring at 12 kHz.
- ✅ **Decode algorithm**: reuse slowrx-cli's mode table, channel layout, VIS rules and colour
  conversion (ISC-style licence). Replace its FFT-per-6-samples estimator with a quadrature
  discriminator plus per-line sync lock. The host prototype decodes the Scottie 2 sample
  cleanly.
- ✅ **Real-time budget**: the discriminator costs about 1.2 MFLOP/s at 12 kHz, under 1% of the
  CPU (estimate, not measured on hardware).
- ✅ **Display**: GR3 overlay, as in Apps 2/3.
- ✅ Built: [`examples/sstv-rx/`](examples/sstv-rx/) (emulator).
- ✅ Audio filters (DSP simulator, not on a radio): DX_REC has a 3.6 kHz low-pass and follows narrower
  filter settings. ✅ The audio hook is cleared when the app ends.
- 🔎 Open: the idle-loop gap under load.

## Summary table

| App | Display needed | Input needed | New HW/RTOS research required |
|---|---|---|---|
| 1. Serial hello world | no | no | ✅ Done (`examples/civ-hello-world/`) |
| 2. Display hello world | yes (minimal) | no | ✅ Done (`examples/hello-gui/`, `examples/cube/`) |
| 3. Tetris → Minesweeper | yes | yes (real-time) | ✅ Done (`examples/minesweeper/`): touch + EXIT key on the GR3 canvas; the input research gap closed via `notes/front-panel-report.md` |
| 4. SSTV receiver | yes (reuse #2) | no | ✅ Built (`examples/sstv-rx/`): loader audio hook (ABI v4), slowrx-cli tables + a quadrature discriminator |
