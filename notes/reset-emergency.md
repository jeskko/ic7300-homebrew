# Factory reset and Emergency mode

Moved out of [diode-matrix.md](diode-matrix.md) on 2026-12-31; that file has what the region diodes do. Firmware 1.42.
Marks: ✅ confirmed (code read or tried live), 🟢 very likely, 🟡 a guess.

## Partial Reset and All Reset

The real manual (`IC-7300_ENG_FM_12b.pdf` pp. 14-3/14-4) documents `MENU > SET > Others > Reset` →
**Partial reset** and **All reset**. How it was found: [diode-matrix-history.md](diode-matrix-history.md), 10th session.

**Trigger chain** (corrected 2026-12-31, ✅ live: screenshots of the dialogs, and which code ran after each):

| | Partial Reset | All Reset |
|---|---|---|
| Row on the RESET screen | `reset_partial_row_press` 0x20041BF8 | `reset_all_row_press` 0x20041C5C |
| Dialogs | 0x58 "Partial Reset?" | 0x56 "All Reset? Carefully read the next caution.", then 0x57 "Clears all settings and memories." |
| Mode request (0x20390310) | 5 | 3 |
| Runs | `reset_partial_run` 0x2002A678 | `reset_all_run` 0x2002A698 |
| EEPROM 0x3E80 meanwhile | the text "Partial" | FF bytes |
| `factory_reset_apply_defaults` 0x2002A4C8 with `reset_type` | **1** | **0** |
| MY CALL afterwards | kept | erased |

Until 2026-12-31 all these names were swapped here and in the Ghidra project. The list table at 0x2018ED48 had been read one row off: each 20-byte
record is action, query, kind, English label, Japanese label. The code that uses it (0x2003F184) settles that. Also, a dialog's text number
is in its record (0x2018B8F0, 16 bytes each, at +6) and is not the dialog number. (1.43 adds an argument to 0x2002A4C8, see [[firmware-versions]].)

**An All Reset also happens without the menu** (✅ live, all of them erased MY CALL):

- `CLEAR` and `V/M` held at power-on, as the manual says (`boot_all_reset_keys_are_held` 0x2002AEB4).
- CI-V `1A D0` ([civ-hidden-commands.md](civ-hidden-commands.md)).
- **At power-on after a diode change that makes the receive range smaller.** `rx_band_table_has_mismatch` (0x2003c174) builds the receive table for the diodes stored in
  EEPROM 0x3E44 and asks whether each of its ranges still fits inside one range of the new table. A wider or equal range doesn't reset. ✅ live: matrix now empty (receive ends at
  30 MHz) and stored 0x13ee9, 0x1 or 0xffffffff gives the reset; stored 0 or 0xffffffff with matrix 0x13ee9 doesn't. So in practice: losing D401 erases the settings, the usual changes
  between countries shouldn't. Save the settings to the SD card before changing diodes anyway.

**The defaults table**: `factory_reset_apply_defaults` calls `FUN_2003ddd4(reset_type)`, which loops all 326 item codes
(`0`–`0x145`) calling `reset_apply_item_default(item_code, reset_type)`. `reset_apply_item_default` indexes a **64-byte-stride,
326-entry table at `0x20190ecc`** (the settings records, also used by the scope Fixed Edge handlers as `DAT_2000f0c4`) —
each record holds a live-value pointer, a type byte, and a literal default value, normally just copied
straight into the live setting. `reset_apply_item_default` also calls `memo_pad_reset` (`0x20045800`), which clears the 11 memo pad entries, for
**both** Partial and All reset. (Until 2026-12-31 those entries were taken for the User Band Edge list.)

**These items get a special default instead of the table value**, by diode or region code ([diode-matrix.md](diode-matrix.md)):

| Item code | Special-cased when | Forced default |
|---|---|---|
| `0x73` | **D423** (bit 15 of the diode-scan-value alias `DAT_2003ea4c`) present | `1` |
| `0x22` | region_code == 0 (`diode_region_code_lookup(...) == 0`) | `3` |
| `0x32` | region_code == 0 | `1` |
| `0x79` | region_code == 0 | `0x6c` (108) |
| `0x4b` | All Reset only (`reset_type == 0`) | copied from a live-mirror byte, not the table — not traced further |

**What a Partial Reset leaves alone** (`reset_type` 1): item `0x71` (MY CALL) and items `0x8f`–`0xf6` keep their values, and the memory channels, preset memories,
CW keyer memories and the User Band Edges aren't touched. An All Reset sets all of them back. The manual (p. 14-4) lists the same as kept: memory channels, MY Call,
Memory Keyer, RTTY memory, User Band Edge, REF Adjust (item `0x4b`), Fixed Edges and PRESET memory. `0x8f`–`0xf6` are the scope Fixed Edges ✅; where the RTTY memories are is not checked. The contradiction noted here earlier came from the swapped labels.

**"Reset All Edges" (User Band Edge screen)** — the callback `user_band_edges_reset_callback` (`0x2003fc30`)
loads the default list with `tx_band_table_working_load` (`0x2003c20c`) into the 30 low/high pairs at `0x203de24c`.
The button at `0x2003331c`, described here before as this reset, asks "Delete all memo pads?" ✅ code.

## 4630 kHz "Emergency Communication Mode" and the Tuner option

The user's domain-knowledge lead (Japan's IC-7300 variant has a special emergency-frequency behavior tied
to 4630 kHz, CW-only, layered on top of an all-regions "reduced power + relaxed tuner matching"
Emergency-Mode shape) is **confirmed real and fully traced end to end**. Full session-by-session narrative
(11th-16th) in the history file; this is the condensed, current state.

**The screen and its two items.** `MENU > SET > Others > Emergency` (非常通信) is one screen with two
independent checkboxes, per the real Japanese manual (user-supplied): `"4630kHz"` (forces CW, TX allowed
on 4630 kHz for emergencies) and `"Tuner"`/`"チューナー"` (expands the tuner's matching range to start
tuning even at SWR ≥ 3, and — specifically on the IC-7300 — limits max TX output to 50 W). A firmware
string (message `0x5b` in the `0x2032c91c` confirm-dialog table) independently confirms the 50 W claim in
these exact words. Flow: check a box → `OK` (warning dialog) → `"Restart to Set"` → mode commits. This is
a genuine, named, JP-flavored firmware feature (非常通信モード/"Emergency Communication Mode", real
bilingual strings at `~0x2032a000`/`~0x2035axxx`), not a coincidental string match.

**Full UI→commit chain, real code, ARM-ground-truth-verified**:
- 4630kHz: `emergency_4630khz_row_press` (`0x20041c9c`) shows dialog `0x59`, whose OK (`0x20041c70`) ticks the box (`0x2039021d`).
- Tuner: `emergency_tuner_row_press` (`0x20041cfc`) shows dialog `0x5a` (with the 50 W limit) or `0x5b` (without), whose OK (`0x20041cd0`) ticks
  the box (`0x2039021e`).
- `<<Restart to SET>>`: `emergency_restart_row_press` (`0x20041d54`) requests mode 4. (These names were one row off until 2026-12-31.)
- The function at `0x2000de64`, described here before as the commit behind that row, is the CI-V command `1A D1`: it writes the 4630 kHz choice and requests mode 4.
- `system_mode_request_dispatch`'s mode-4 branch (already documented, `notes/kernel-rtos-history.md`'s
  30th session) commits the pending value into persistent status bits at `0x203de175` (bit 3 = 4630kHz,
  bit 2 = Tuner — the byte that also drives `ui_opening_screen_draw` (0x2009060c)'s status-bar "4630kHz / TUNER" indicator, whose
  case 4/5/6 dispatch and bilingual field sourcing (`EMERGENCY MODE`/非常通信モード + a suffix) is fully
  traced) and runs a full task-restart sequence.
- **The "restart" is a genuine software-only soft restart, not a hardware reset — confirmed structurally,
  not by absence.** `cold_boot_hw_init` has exactly one caller in the whole image, unreachable from this
  chain; neither of this firmware's two watchdog-reset primitives (`power_off_shutdown_and_wait_pwrk` (0x20029ca4)/`FUN_20052bd0`) is ever
  invoked either. It's pure task teardown/reinit within the same continuously-running process — RAM,
  including the persistent status bits, is never cleared or reloaded. (This also closes an earlier "no
  EEPROM write found" question as moot: there was never anything to persist across.)
- `emergency_screen_checkbox_state_sync` (`0x2002ae6c`) runs the reverse direction, seeding the checkboxes
  from the live persistent bits when the screen opens — confirms `0x2039021d`/`e` are UI scratch, not
  themselves EEPROM-backed.

**D420 confirmed as the "4630kHz" checkbox's real visibility gate** — a direct raw diode-bit test, not a
`region_code`/`is_feature_enabled_for_region()` test, and the first ever consumer found for D420 across 16
sessions of searching. The gate sits well upstream of everything the tap-handler/render-dispatch/
checkbox-state code paths do (all independently confirmed clean of any diode/region test): the Emergency
screen's item list is built by **`settings_list_builder`** (`0x2003e5f0`), which calls
**`settings_item_visibility_filter`** (`0x2003e29c`) per item — an item that fails is never appended to
the list at all, not merely disabled — which for every category falls through to
**`settings_item_diode_region_gate`** (`0x2003e108`):
```c
else if (cVar1 == '\x03') {
    if (*(short *)(param_1 + 2) == 5) {                 // catalog index 5 = "4630kHz"
        if ((*DAT_2003ea4c & 0x4000) == 0) { uVar4 = 1; }   // D420 (bit 14) absent -> EXCLUDE
        else                                { uVar4 = 0; } // D420 present -> include
    }
    ...
}
```
`DAT_2003ea4c` is one of this file's four confirmed diode-scan-value aliases; bit `0x4000` = bit 14 = D420
per the confirmed scan-bit layout table. Catalog index 5 = "4630kHz", index 6 = "Tuner" (which hits no
case in the gate and is therefore always included, unconditionally) — both indices independently nailed
down via the checkbox-state-byte identity in `settings_list_item_kind_renderer` (`0x20042458`), the
per-item kind-based renderer found the session before the walker. The Emergency screen's own registry
category (`0x22`, 3 items: `val`=5/6/7) is tied to this specific screen by two convergent, non-inferential
matches (`settings_list_builder(0)` is called directly from `emergency_tuner_warning_ok`; the
item shape matches indices 5/6 exactly) rather than a literal string/label xref — strongly evidenced, the
one honest gap left in an otherwise fully byte-verified chain. Why 16 sessions of `references_to` sweeps
missed this: the walker's own key pointers are compile-time-fixed into a shared "current settings screen"
singleton whose *private* literal-pool copies live ~0x4400 bytes away in ROM from the symbols this project
had been sweeping — plus a genuine gap in Ghidra's own static xref database for the `DAT_2003ea4c` load
site itself (`references_to` on it misses the real consumer). Worth remembering for any future
"exhaustive sweep, zero hits" negative in this file.

**What's still open**: D423's own role (if any) in this specific chain remains unconfirmed — the broader
Emergency-Mode indicator/status-bit toggle machinery (`ui_opening_screen_draw`, `FUN_20037c10`,
`system_mode_request_dispatch`'s mode-4 branch, `factory_reset_apply_defaults`) was checked end to end and
is region-independent code, consistent with (not proof of) Tuner-mode being all-regions; who writes
`DAT_2002b46c`/`DAT_2002b470` (read-only everywhere traced) is unknown.
🟢 `freq_is_not_emergency_4630` (`0x200132c4`) returns 0 only with the 4630 kHz mode on and the frequency 4630000; it is the exception in
`freq_is_out_of_band`. `emergency_4630khz_mode_set` (`0x2002a5f8`) loads both VFOs with 4630 kHz. The CW-mode force and the SWR≥3 threshold were
not located. The separate,
all-regions `SET > Others > Emergency` *menu-category* item (distinct from this 非常通信 feature — see the
user's correction — sharing only the English word "Emergency") is structurally placed (a 24-byte-stride
table near `0x20190200`, generic page renderer) but its own gating was not traced. The Hz literal
`4630000` is at `0x200134f4` (also `0x2018d7cc`, `0x2018d7d4`). No "CW mode only" text was
found near the 4630 kHz strings — the CW-only restriction, if real, isn't spelled out in UI text.
