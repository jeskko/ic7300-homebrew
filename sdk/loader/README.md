# `sdk/loader/` — the homebrew loader firmware (flash once)

`build.py` takes a stock **1.42 or 1.43** container and produces `scratch/hb_loader_142.dat` (or `_143`): the
stock firmware plus `loader.c`, appended at `0x20600000` and wired in with two patches. Install
it once with SET > SD Card > Firmware Update. From then on, an app is just a `.BIN` file in
`\homebrew\` on the SD card, built from C with `sdk/tools/build_app.py`. MENU > SET > SD Card >
**Homebrew Apps** opens a list of them; tap one to run it.

> **This exact build is untested on real hardware.** Derived builds are reported to work on several radios
> ([list](../../README.md#built-with-this-project)). Before flashing this to a radio, read the warning in the top-level [README](../../README.md#scope): prepare and verify a way to re-flash a radio that no longer boots first.

![The app picker](screenshots/picker.png)

This replaces the proof-of-concept chain in `sdk/examples/{civ-hello-world,sd-card-app,
homebrew-apps-menu}`. The menu row, file I/O and fail-closed read checks are the same, and it
adds what a real app needs:

| | proof-of-concept examples | this loader |
|---|---|---|
| App language | hand-written ARM assembly | C, with `sdk/include/hb/` + `sdk/runtime/` |
| APP.BIN check | none, any bytes were executed | 16-byte header: magic `HB01`, ABI version, entry and RAM end, all bounds-checked |
| App lifetime | one call, must return immediately | may run as long as it likes, via the idle tick |
| Blocking calls | impossible (would freeze the UI) | `ui_message_box()`, `hb_wait_until()`, `hb_yield()` |
| Which app | one fixed `C:\IC-7300\APP.BIN` | any `\homebrew\*.BIN`, picked from a list |
| Relaunch while running | n/a | refused (no reload over resident code) |
| Graphics / touch | none | full-screen overlay canvas + input grab (ABI v2) |

## Firmware versions (1.42 and 1.43)

`build.py [CONTAINER] [OUTPUT]` recognises the version from the program itself and refuses any other. The two
programs are the same code, slightly moved (see [firmware-versions.md](../../notes/firmware-versions.md)):
[`sdk/tools/fwaddr.py`](../tools/fwaddr.py) holds the moves, `build.py` applies them to the patch sites, and
`fw_at()` in `hb/firmware.h` applies them to every firmware address used from C. All addresses in the sources
and in this document are the 1.42 ones.

- **One app file runs on both.** The runtime asks the loader which firmware it is on.
- Apps built before December 2026 run on 1.42 only; on 1.43 they return at once. Rebuild them with `build_app.py`.
- Emulator-tested on both versions (`test_emu.py --fw 143`), not on a radio.

## Patches (`build.py`, each checked against the stock bytes first)

1. **Idle tick**: `main_idle_loop`'s `bl civ_tx_pump` (`0x20052f64`) becomes `bl hb_idle_hook`.
   The hook runs `civ_tx_pump` exactly as before, restores the borrowed picker screen once it
   has been left (below), then runs the resident app's `idle_hook`, if one is set.
2. **Input grab**: `main_idle_loop`'s `bl ui_input_poll_tick` (`0x20052f24`) becomes
   `bl hb_input_hook`. The hook runs the stock function unless the app has set
   `api->input_grab`. The TRANSMIT key still works then, if the radio is transmitting.
3. **Menu row**: the same two data patches as `homebrew-apps-menu`. The SD CARD registry goes
   8 → 9 items, and a new catalog record's action is `hb_menu_action`. The list, label and
   record live in the image's confirmed-unused padding gap. The 14 catalog slots right after
   the record (`0x882`–`0x88f`) are left zero for the picker's rows.
4. **RX audio** (ABI v4): `ssif0_rx_pump_dx_rec`'s `bl ssif_rx0L_ring_push36` (`0x200606d8`)
   becomes `bl hb_audio_hook`. It runs from the 250 µs tick ISR. The hook queues the
   36-sample 48 kHz block for the firmware's own reader as before, then passes it to the
   app's `api->audio_hook`, if set. The runtime wraps this as `hb/audio.h` (12 kHz, gap-filled).
5. **Catalog index width** (PR #3, by IZ0IEN): the `add r0, r0, r0, lsl #2` at `0x20041430`
   becomes `bl hb_catalog_flags_index`, which re-reads the row's index as a u16. The stock code
   cuts it to 8 bits, so our rows (`0x881`–`0x88f`) got another address's flags and the QUICK
   menu offered bogus Edit/Clear/Default entries on them (`notes/ui-menu.md`).

## Optional: SSB filters up to 4.5 kHz (`build.py --wide-ssb`)

`python3 sdk/loader/build.py --wide-ssb` writes `scratch/hb_loader_142_wide.dat`: the same loader, plus SSB and
SSB-DATA receive filters up to 4.5 kHz instead of 3.6. It is off by default, and without the flag the output
doesn't change. **Tested in the emulator and the DSP simulator only, never on a radio.**

**Using it.** Set the width as usual: FILTER screen > BW and the MAIN DIAL, or CI-V `1A 03`, which now takes
41–49 for 3.7–4.5 kHz. The defaults and all widths up to 3.6 kHz are as before. CW, RTTY, AM and FM don't change,
and neither does transmit. Above 3.6 kHz:

- The filter runs from 0 Hz to its width (0–4500), not centred on 1500 Hz like the stock ones (3.6 kHz is really
  −300..3300).
- It is always sharp, even if the screen says SOFT. The DSP's soft shape loses everything above about 3.3 kHz.
- In LSB, when PBT moves the lower edge above 0 Hz, at most 3.6 kHz above that edge gets through. The screen shows
  the full width.
- With PBT at the end of its range, the PBT bars on the FILTER screen run a little past their outline.

**Where the wide audio goes:** the speaker, the USB audio and the ACC socket. The recorder, the audio scope and
SDK apps don't get it: the DSP limits their feed to 3.6 kHz.

**Before going back to stock,** set the width to 3.6 kHz or less. Stock doesn't check the stored value. With 4.5 kHz
stored it runs the filter from −750 to 3750 Hz, letting in some of the other sideband, until you change the width.

**Patches**, checked against the stock bytes like the rest:

1. The maximum width index for SSB and SSB data, in the table at `0x2018d250`: 40 → 49. The stock width formula, the
   dial, CI-V and the screens all follow from it.
2. The SSB case of the filter centre (`0x2002796c`) → `b hb_filter_centre`: width/2 above 3.6 kHz.
3. The filter shape lookup in the DSP parameters (`0x20052a34`) → `bl hb_filter_params`: forces sharp, and mirrors
   the edges in LSB. With edges more than 3600 Hz apart, the DSP ignores the sideband bit (`notes/dsp-protocol.md`,
   command 0x20).

**Test:** `python3 sdk/loader/test_wide_ssb.py FLASH.bin` turns the width up on the front panel and checks the DSP
words, in about a minute. On 2026-12-30 it passed, and so did `test_emu.py` with its default card on this build. CI-V
sweeps of both builds (`qemu-machine/tools/civ_dsp_sweep.py --flash`) differed only in SSB widths above 3.6 kHz and
in when the CW key bit flips, which varies between runs anyway.

## Optional: fixed region diodes (`build.py --diodes`)

At every start the firmware reads a dozen small diodes on the main board that tell which country's version the radio is. With `--diodes` it uses a value you give instead, and never touches
the diodes' 11 CPU pins (`P5_0`–`P5_10`, all inputs then), so they are free for something else once the diodes are out
([notes/digital-interfaces.md](../../notes/digital-interfaces.md)). Off by default. **Tested in the emulator only, never on a radio.**

> **This value decides where the radio may transmit.** Use the one your radio has now. You are responsible for staying inside your licence.

1. **Read your radio's value** with CI-V `1A D5`, on stock firmware, before touching any diode. Keep it. The answer is `1A D5` and six bytes, for example `09 07 0F 0C 08 00` on a European radio.
2. **Save your settings** to the SD card.
3. **Build** with that value, in any of three forms. These are the same European radio:

   ```
   python3 sdk/loader/build.py --diodes civ:09070F0C0800
   python3 sdk/loader/build.py --diodes 0x13fe9
   python3 sdk/loader/build.py --diodes 401,402,403,405,408,410,411,414,416,417,419,422
   ```

   It writes `scratch/hb_loader_142_diodes.dat` and lists the diodes. It warns if D401 is missing (nothing above 30 MHz then), D402 (40 m transmit then goes to 7.3 MHz in every country), or D419 or D422 (transmit then isn't limited to the bands).
   `python3 tools/diodes.py civ:09070F0C0800` tells what a value means before you build.

   Until 2026-12-31 this page gave `09 07 07 0C 08 00` (0x13ee9) as the European value. That was wrong: D402 was missing from it.
4. **Flash it and check** that `1A D5` still gives the same answer. Only then take diodes out.

**Once the diodes are out, never install Icom's own firmware or a build without `--diodes`.** It would erase all settings at the first start, not work above 30 MHz, and transmit anywhere from 1.6 to 30 MHz.

**Patches**, checked against the stock bytes like the rest: the scan (`0x2003bb88`) becomes nine instructions that store the value and turn on the input buffers of the three row pins, as the stock
scan does; both port setups (`0x200b43cc`, `0x200b4728`) make the eight column pins inputs instead of outputs.

**Test** (2026-12-31): this build with an empty matrix against the normal build with the European diodes fitted. Same value, same `1A D5`, same transmit band edges (CI-V `1E 01`), on 1.42 and
1.43, and no reset. `test_emu.py` passed on it. That was with 0x13ee9. With 0x13fe9 and an empty matrix, on 1.42 and 1.43: right `1A D5`, 40 m ends at 7.2 MHz,
70 MHz works, no reset.

## The app picker

Tapping Homebrew Apps (`hb_menu_action`):

1. **Lists `C:\homebrew`** with the firmware's own directory RPCs: opendir, readdir by position
   cookie, closedir (ids 6/9/7; `sdk/api/filesystem.md`). It keeps regular files named
   `<1-8 chars>.BIN` (any case) whose size could hold a valid app, sorted alphabetically. It
   keeps the first 14 in that order. Directories, other extensions and empty files are skipped.
2. **Fills one catalog record per app** in the reserved slots. Each gets the label (the name
   without `.BIN`) and the shared action `hb_app_row_action`. With no apps, a single
   non-selectable "No apps in \homebrew" row is shown, using the stock placeholder query.
3. **Borrows a stock list screen.** The firmware has no free list screen: every category
   `0x00`–`0x49` belongs to one, and both screen tables run straight into other data
   (`notes/ui-menu.md`, "Screens"). So the loader borrows **PLAYER SET** (screen `0x63`,
   category `0x40`, one stock row, deep under the voice recorder). It saves and replaces that
   category's row list, the screen's title and the category's saved cursor, then calls
   `operating_mode_change_dispatch(0x63)`. The firmware's navigation stack makes back return to
   SD CARD.
4. **Restores it** on the first idle-hook pass after the current screen is no longer `0x63`.
   The screen is only ever ours while it's on display, and the rows, title and saved cursor
   return to their exact stock values (checked by the test).

A row tap calls `hb_app_row_action`. It reads the tapped row from the list cursor
(`*(u16*)0x20390222`, absolute across pages; tested on pages 2 and 3), then loads and runs
`C:\homebrew\<name>` with the checks below.

## ABI v4 (`sdk/include/hb/abi.h`)

- **Memory map.** Everything is inside `0x20600000`–`0x207fffff`, cached and executable RAM
  the firmware never uses (`notes/memory-map.md`: marker sweep, static trace, MMU map):

  | Address | Size | Use |
  |---|---|---|
  | `0x20600000` | 64 KB | the loader (about 3 KB) |
  | `0x20610000` | 1 MB | `HB_APP_REGION`: the app's code, data, bss and 16 KB stack |
  | `0x20710000`, `0x20750000` | 2 × 255 KB | `HB_FB0/1`, the graphics framebuffers |
  | `0x20790000`–`0x207fffff` | 448 KB | `HB_HEAP`, for `hb_malloc()` (`hb/heap.h`) |

  Above `0x20800000` the RAM is execute-never, then holds the firmware's page tables and
  uncached GPU/DMA memory.
- The chosen `.BIN` is read into `HB_APP_REGION` in 64 KB chunks until end of file, so no
  single file RPC moves more than 64 KB. A file bigger than the region is refused, and the
  picker doesn't list it.
- It starts with `struct hb_app_header {magic, abi_version, entry, image_end}`. The loader
  refuses the file unless the magic and version match, `entry` is word-aligned inside the bytes
  actually read, and `image_end` lies within the region.
- After cache maintenance, the loader calls `entry(&api)` from the menu tap, on the UI thread.
  `api` is `{abi_version, fw_build = 0x0142 or 0x0143, idle_hook, input_grab, audio_hook}`. While the app leaves
  `idle_hook` set, the loader calls it once per `main_idle_loop` pass and won't load another
  app. While `input_grab` is set, the firmware's touch/key handling is skipped (below).
- v1 → v2 (2026-09-25) added `input_grab`. v2 → v3 (same day) grew the region from 128 KB to
  1 MB, moved the framebuffers from `0x20640000`/`0x20680000` and added the heap. v3 → v4
  (same day) added `audio_hook` (the RX-audio tap, patch 4); the loader clears it along
  with `input_grab` once the app is gone. The loader
  accepts only its own version, and an app's runtime refuses an older loader, so apps need a
  rebuild each time. Since December 2026 derived loaders
  are in use on real radios, so further ABI changes can cost others work. They already use versions 5 and 6 with
  different meanings; the next version here will be 7 (proposed, not built). See
  [CONTRIBUTING](../../CONTRIBUTING.md) and [icap-comparison](../icap-comparison.md).

## The app runtime (`sdk/runtime/`)

The runtime lets apps make blocking calls without freezing the UI. Everything the firmware does
runs on one UI thread, `main_idle_loop`, including touch handling, dialog drawing and the menu
action that starts the app. A `while (!ok) {}` inside the app would therefore stop the very loop
that could set `ok`.

So `crt0.S` / `runtime.c` run `main()` as a **coroutine** on its own 16 KB stack, still on the
UI thread:

1. `_hb_start` zeroes bss, builds the coroutine's first frame and switches into `main()`.
2. A blocking call (`hb_wait_until(done, arg)`) records its condition and switches back to the
   host stack. The runtime then sets `api->idle_hook = hb_idle` and returns from the menu
   action, so the firmware carries on normally.
3. Each loop pass, `hb_idle()` checks the condition and, once it holds, switches back into the
   app, which continues right after its blocking call.
4. When `main()` returns, the runtime clears `idle_hook`; the app is gone.

Every firmware call an app makes therefore happens on the UI thread, as with the stock code.
There are no cross-task races, no new RTOS task, and no open ASID question
(`sdk/api/task-model.md`).

`ui_message_box(text)` (`ui_dialog.c`) uses the firmware's own popup machinery
(`notes/ui-menu.md`, "Popup message dialogs"):

- The message table has no free record past its last entry; it runs straight into string data.
  So the call borrows the stock one-button dialog, item `0x66` ("The USB SEND/Keying settings
  were corrected." [OK]).
- It first waits for any firmware dialog to go away. Then it saves record `0x53`, swaps in our
  up-to-6 text lines plus `OK`, and calls `ui_show_message_dialog(0x66, on_ok, 0, 0)`.
- It waits until item `0x66` is no longer the active dialog, then restores the stock text.
- It returns whether OK was tapped. The OK callback just notes the tap and returns 2, as the
  stock no-callback path does.

## Build and test

```
python3 sdk/loader/build.py                                   # -> scratch/hb_loader_142.dat
D=scratch/homebrew
python3 sdk/tools/build_app.py --keep sdk/examples/hello-gui/build -o $D/HELLO.BIN sdk/examples/hello-gui/main.c
python3 sdk/tools/build_app.py --keep sdk/examples/about-box/build -o $D/ABOUT.BIN sdk/examples/about-box/main.c
emu/.venv/bin/python3 qemu-machine/tools/build_flash.py scratch/hb_loader_142.dat $D/flash.bin
python3 qemu-machine/tools/build_sdcard.py -o $D/sdcard.img --size-mb 128
mmd   -i $D/sdcard.img@@1M ::homebrew
python3 sdk/tools/build_app.py --keep sdk/examples/cube/build -o $D/CUBE.BIN sdk/examples/cube/main.c
python3 sdk/tools/build_app.py --keep sdk/examples/minesweeper/build -o $D/MINES.BIN sdk/examples/minesweeper/main.c
mcopy -i $D/sdcard.img@@1M $D/HELLO.BIN $D/ABOUT.BIN $D/CUBE.BIN $D/MINES.BIN ::homebrew/
python3 sdk/tools/build_app.py --keep sdk/loader/test_apps/big/build -o $D/BIG.BIN sdk/loader/test_apps/big/main.c
python3 -c "d=open('$D/BIG.BIN','rb').read(); open('$D/TOOBIG.BIN','wb').write(d+bytes(0x100001-len(d)))"
python3 qemu-machine/tools/build_sdcard.py -o $D/sd_big.img --size-mb 128
mmd -i $D/sd_big.img@@1M ::homebrew; mcopy -i $D/sd_big.img@@1M $D/BIG.BIN $D/TOOBIG.BIN ::homebrew/

python3 sdk/loader/test_emu.py                                # scripted end-to-end test (--fw 143 for a 1.43 image)
python3 sdk/loader/test_clock.py $D/flash.bin $D/clock         # the SDK's 32 MHz clock, hb_clock32
python3 qemu-machine/tools/run_gui.py --no-pwrk --flash $D/flash.bin --sd $D/sdcard.img
```

The default scenario and `--grab` (only these checks) also cover the ways an app could lock the user out: a touch tag that
stays 0 without a position, a finger that never lifts (the radio's own keys must work after the app has let go), and TRANSMIT during a transmission started over CI-V. All pass on 1.42 and 1.43
(2026-12-31), and fail with the loader and SDK from before that day.

Every scenario also presses QUICK on Save Form (offers Default), on Homebrew Apps and on each
picker row (both offer nothing).

`test_emu.py` scenarios, all passing on 2026-09-25 (`--icount off`); the first three re-run with
the QUICK checks on 2026-12-30:

| Card | Flags | Checks |
|---|---|---|
| `ABOUT.BIN`, `CUBE.BIN`, `HELLO.BIN`, `MINES.BIN` | (default) | picker title and sorted rows; launch HELLO, ABOUT (two dialogs in a row), CUBE (overlay on, input grabbed, 30 frames/s, taps don't reach the picker underneath, tap toggles wireframe/filled, X exits and restores GR3), MINES (first dig lays 12 mines clear of it, hold/FLAG-mode flags, digging every safe cell wins, a mine loses and freezes, no tap reaches the picker, EXIT key quits without reaching the picker), HELLO again; each app's dialog text and callback, clean exit, stock dialog text restored; back → SD CARD with the borrowed screen's rows, title and saved cursor restored; picker reopens |
| `BIG.BIN` (789 KB), `TOOBIG.BIN` (1 MB + 1) | `--big` | only BIG listed; its 768 KB blob arrives whole (markers at start, middle and end, checksum), and its heap checks pass: four 80 KB blocks in bounds and holding their data, an oversize request fails, freed neighbours coalesce, realloc moves and keeps the data, and the heap is whole again at the end ("BIG OK", 2.4 s from tap to dialog) |
| `A01`–`A16.BIN`, written A09–A16 first | `--paging` | exactly A01–A14 listed (the cap keeps the alphabetically-first 14); page 2 row 2 launches the right app (A06 = about-box), page 3 row 3 too |
| no `\homebrew` folder | `--expect-no-apps` | placeholder row only; tapping it does nothing |
| `README.TXT`, a directory `DIR.BIN`, a 0-byte `EMPTY.BIN` | `--expect-no-apps` | all skipped |
| `SnakeGame.BIN`, `lower.bin` | `--expect-rows LOWER,SNAKEG~1` | short-name labels |
| no card at all | `--sd none --expect-no-apps` | directory open fails cleanly → placeholder |

## Graphics and input (`hb/gfx.h`, `hb/input.h`; `runtime/gfx.c`, `runtime/input.c`)

**The screen.** The firmware draws its whole UI with the OpenVG GPU into VDC5 graphics plane
GR2: RGB565, 480×272, framebuffer `0x20974fe0`, continuously redrawn. Drawing into that would
fight the firmware. The VDC5 stacks GR0 < GR1 < GR2 < GR3 in fixed hardware order, and the
firmware leaves GR3 configured but set to "show the lower layer". So:

- **`hb_gfx_open()`** copies GR2's geometry (the `FLM1/3/4/5/6` and `AB2–AB5` registers) onto
  GR3, and points GR3 at SDK framebuffer 0. It sets GR3's `DISP_SEL` to CURRENT, enables its
  read, and sets `UPDATE` bits `0x111`. This follows the Renesas VDC5 driver's own sequence
  (`R_VDC_ReadDataControl` + `R_VDC_StartProcess`). The firmware keeps drawing GR2 underneath,
  unseen.
- **`hb_gfx_present()`** cleans the D-cache over the back buffer, then writes the new base to
  `GR3_FLM2` with `IBUS_VEN`. It waits, yielding, until the bit reads back 0, which means the
  flip happened at vsync. A 50 ms timeout covers the wait in case the bit never clears. Then the
  front and back buffers swap.
- **`hb_gfx_close()`**, which also runs automatically when `main()` returns, puts GR3 back to
  LOWER with its read off (the stock state). It keeps the input grab until the finger lifts
  and EXIT is released, for 2 s at most. If the panel still reports a touch then, it writes "no
  position" (9999, 9999) over X and Y: while the radio's `touch_input_poll` sees a touch,
  `ui_input_poll_tick` skips the key scanner, so the keys would stay dead. The next position the
  panel sends overwrites it.
- There are two framebuffers, `HB_FB0/1` at `0x20710000` and `0x20750000` (ABI v3; they were
  at `0x20640000`/`0x20680000` in v2).
- The drawing is software: clear, rectangle, line and filled triangle, all clipped.

**Touch and keys.** `hb_touch_read()` reads the front-panel register file
(`notes/front-panel-report.md`): tag `+0x13`, then X/Y big-endian at `+0x14/+0x16`, in
calibrated pixels. Tag 0 means "touching", but X and Y at 9999 mean "no position", and the stock
`touch_input_poll` then takes it as no touch; so does the SDK. It ignores 0,0 too: the main CPU sets tag, X and Y to zero at
power-on, before the panel's first report. `hb_key_down()` reads a key's bit from the same file
(`+0x0d..+0x11`). While the app has grabbed input, `hb_input_hook` skips
`ui_input_poll_tick`, which handles touch, the key scanner, auto-repeat and long-press. It also
copies the live key bits into the scanner's latched shadow, so nothing held or released
meanwhile becomes a press afterwards. **TRANSMIT is the exception:** while the radio is on the air
(CI-V, PTT, VOX), the hook calls the key's stock function, so the user can always end a transmission. In
receive the key is only the app's and can't start one. The dials aren't grabbed: they're consumed elsewhere in
`main_idle_loop`, and still tune the radio.

**Time.** `hb_millis()` reads `g_rtos_tick_count` (`0x20390a78`), which the RTOS tick handler
increments. It was measured live at 1 kHz.

**Emulator.** `qemu-machine/src/vdc5.c` used to scan out only one plane. It now composites the
planes in order, and it clears `GRn_UPDATE` at each frame so the flip wait works. A stock boot
still screenshots pixel-identical to the reference.

## Open items

- **Graphics on real hardware**: the GR3 overlay and D-cache cleaning follow the Renesas driver
  and ARM rules but are untested on silicon; tearing and frame rate aren't known either. The
  whole homebrew area (`0x20600000`–`0x207fffff`: app region, framebuffers, heap) passed the
  emulator's whole-range marker sweep and a static trace (2026-09-25, `notes/memory-map.md`).
  It hasn't been tested on hardware. The dials still reach the radio
  while an app has input.
- **Real hardware**: the author hasn't run any of this on a radio; others have
  ([related-projects.md](../../notes/related-projects.md)). The cache maintenance before jumping into an app can't be tested
  in QEMU, which models no cache incoherency. Its order (all cleans, `dsb`, then invalidate) was corrected on 2026-12-31.
- **Coroutine stack vs. the RTOS**: while the app runs, the UI task's `sp` points into
  `0x2061xxxx`, outside the stack the kernel (Keil RTX) allocated for it. Preemption and IRQs during
  `main()` worked in every emulator run. This firmware has no stack overflow check: RTX's `rt_stk_check` is
  empty (0x200B9400 in 1.42).
- **Borrowed dialog**: if the firmware itself wants dialog `0x66` while ours is up (it shows it
  after a settings load that corrected USB SEND/Keying), it would briefly get our text. Nothing
  else ever sees the swap. A dedicated record would need the message table relocated.
- **Picker limits**: at most 14 apps (the padding gap's free catalog slots); labels are the
  8.3 short names, in upper case (tested: `SnakeGame.BIN` shows as `SNAKEG~1`, `lower.bin` as
  `LOWER`). The PLAYER SET screen's
  EEPROM-backed saved cursor is ours while the picker is up. It's restored in RAM when you leave,
  but a region-2 EEPROM write that happened to fire during that window would store our value;
  stock clamps an out-of-range cursor on the next visit.
- **Picker on real hardware**: the directory scan runs synchronously on the UI thread, like the
  stock SD-menu rows' own file checks. It's quick on the emulator; not measured on a real card.
- Inherited from the proof-of-concept loader and still open: `fw_rpc_wait` is unbounded if the
  SD RPC ring is full, and there's no SD-ready / recorder-busy gate before scanning or loading.
  With no card, the directory open simply fails and the picker shows "No apps".
- `--icount`: `test_emu.py` runs without it; the clock, SSTV and RTTY tests run with `shift=1,sleep=off`.
