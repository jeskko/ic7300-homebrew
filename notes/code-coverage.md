# How much of the main CPU code is decompiled, called and understood

Firmware 1.42, `body.bin`, checked 2026-12-31. Three sources compared: a copy of the Ghidra project, an own recursive disassembler for ARM and Thumb
(follows branches, literals, pointer tables, switch tables and the ARM/Thumb stubs), and the addresses the emulator really executed in five
runs (boot, CI-V settings sweep, factory adjustment in two halves, SD card menus with the homebrew loader). All 86,755 executed instruction
addresses agree with the disassembler's instruction mode, and all lie in its map except six start-up functions that are called through
addresses computed at boot.

Code runs from 0x20005000 to 0x20188BCC; everything after that is data, except six small code pieces at 0x20360ADC.

| | Icom's program, kernel, C library | File system and third-party libraries (0x200BC000–0x20184B00) |
|---|---|---|
| Reached code | 723 KB | 753 KB |
| Functions | about 4,680 | about 3,530 |
| Named, or mentioned in a note, before the naming below | 834 (25 % of the bytes) | 122 (4 %) |
| Not decoded in the Ghidra project before the repair below | 25 KB | 25 KB |
| No caller found | about 100 functions, 20 KB | about 300 functions, 42 KB |
| Executed in the five runs | 205 KB | 117 KB |

## Repair of the Ghidra project (2026-12-31)

Missing were about 50 KB, 1,000 functions. Nearly all are callbacks that are only reached through a table of pointers, which Ghidra didn't follow. They
are ordinary code. `tools/ghidra_scripts/RepairCoverage.java` added 1,000 functions and set 64 spots right (address lists in `scratch/coverage/`). Before and after:

| | before | after |
|---|---|---|
| Functions in the project | 6,993 | 8,005 |
| Executed instructions that weren't decoded | 1,322 | 0 |
| Executed instructions decoded in the wrong mode | 37 | 0 |

No function, name or comment was lost, and every added or changed function decompiles without bad data. Five functions got shorter because they had
included another function's end. The state before is in `ghidra_project/backup-2026-12-31/` (not in git).

In an earlier trial that decompiled everything, 7,932 of 8,206 functions gave no warning. The rest:

- 146 have only the "could not recover jumptable" warning; the four largest in Icom's part are plain jumps through a pointer at the end, not lost code.
- 127 had bad data in them: strings taken for code by the disassembler (left out of the repair), or wrong-mode spots (repaired).
- One (0x20174CEC, 12 KB, library) didn't finish in 20 s.

**Wrong mode**: about 60 spots of ARM code were stored as Thumb, so they showed nonsense. The largest was the function at 0x2006DBA4
(844 bytes); others were at 0x20007D38, 0x20035514, 0x20065BEC, 0x200665AC, 0x2005DB08 and 0x2004F748. The emulator executed 153 of these instructions, as ARM.

## No caller

No branch, literal, pointer or address calculation leads to these, and none ran in the emulator. They look like library leftovers and dropped functions. A caller
that computes an address in a way neither method follows can't be ruled out.

| Where | Functions | What |
|---|---|---|
| 0x20071000–0x2007EFFF | 72, 14 KB | unused parts of the display controller driver and of the text drawing (`TxtRender`) 🟡 |
| 0x200675B4–0x20068597 | 7, 4 KB | sample rate conversion of 16-bit stereo sound, both directions; the voice code uses none of it |
| rest of Icom's part | about 25, 2 KB | small helpers, e.g. 0x2001C804 and 0x20022970 (text), 0x20013874 |
| libpng, zlib, FreeType, EGL/OpenVG, file system | about 300, 42 KB | functions the program doesn't use |

## Caller known only as a table

About 950 functions in Icom's part are only reached through a pointer in a data table (menus, screens, settings, CI-V, tasks). The table is known,
but for 827 of them no note says which key, command or event picks the entry.

## Libraries

By their strings: file system 0x200BC000–0x200CF000 (FAT, `GRP_FS`), libpng 1.6.12 and zlib up to about 0x200F2C00, FreeType and Renesas EGL up to 0x2015CAD4 (mixed), then
zlib 1.1.4 and Renesas R-GPVG 2.6.2 (OpenVG). Borders are approximate. Source or documentation exists for all but the Renesas parts, so naming them by hand isn't worthwhile.

## Least known part of Icom's own code

0x20070000–0x200AFFFF: screen drawing. 6–24 % of the bytes are named or noted. The largest unnamed functions are there (0x2007F290, 0x2007F3B8, 0x2009D4C8, 0x20083F44).
The unnamed functions that ran in the five runs are the ones to look at first, see below.

## Naming the executed functions (from 2026-12-31)

In the repaired project 1,453 functions of Icom's part, the kernel and the C library ran without having a name (the 1,229 counted earlier were without the
repair and the C library). Order: most callers first, since their names make the callers readable.

| | Functions |
|---|---|
| Named | 1,425 of the 1,453, plus 14 that were missing from the list and 80 that didn't run but were clear from the context |
| Left | 28, looked at but not understood well enough |

- The names are in [main_142.tsv](../tools/symbols/main_142.tsv) (this round: 1,519 functions and 493 variables) and in the Ghidra project. `ApplySymbols.java` puts them in and keeps existing
  names, except those in the section "wrong names". For 18 places that already had a name, the new one is a second label.
- 342 names are marked "likely". "live" means the behavior was seen in the emulator. All others are read from the code only, most with the first lines of the function and its callers, not
  every line. So trust the name of a function for finding your way, and read the function before building on it.
- The settings variables (`g_set_…`) take their names from the firmware's own settings table, so they are certain. `g_preset_…` is the copy that the preset screen edits.
- The names of the Renesas display driver (0x20070000 and up) match Renesas' published source: 35 of 35 public functions come in the same order.
- Not named in this round: about 2,700 functions of Icom's part that hadn't run in the emulator at that time (most have now, see the last section), and the third-party libraries (0x200BC000–0x20184B00) apart from the file functions.

### Names that were wrong

35 existing names were replaced (old names are in the fourth column of the list):

| Old | New | Why |
|---|---|---|
| `vfs_open` 0x200CB278 | `vfs_remove` | **deletes** the file or empty folder; the delete commands call it and it returns no handle. The one that opens is `vfs_open_ex` |
| `vfs_read_record`, `vfs_write_record` | `vfs_stat`, `vfs_set_attributes` | they copy the 0x34-byte file information record, not file contents |
| `civ_table_id00`–`1a` | `file_job_…` | the 27 commands of the SD card file task ([filesystem.md](../sdk/api/filesystem.md)), nothing to do with CI-V |
| `user_band_edges_reset_all` 0x20045800 and two related | `memo_pad_reset` … | the 11 entries are the memo pads. The User Band Edge list is at 0x203DE24C |
| `digital_mode_log_writer_tick` | `sd_ui_state_tick` | runs the SD card screens |
| `g_rtc_shadow` 0x2039027C | `g_recorder_state` | QSO recorder state; a copy of the clock starts at +0x3F |

One earlier reading was also wrong: bit 0 of 0x203DEAAC means "this memory channel is blank" (✅ live, by clearing a channel). Memory mode is bit 0 of 0x203DEAC1.

### Found on the way

- **SWR graph**: bit 0 of 0x203FC5E5 is set while the SWR graph is measured. During that time the operating frequency is the sweep point at 0x203FC5E8. The record at 0x203FC5C8 has center,
  step and 13 values, and one is stored per band from 0x203DE35C.
- **External tuner**: the firmware does drive `ESTA` (P6_3), at 0x200662E0 and 0x20066514.
- **Fan**: `fan_control_update` 0x2001F9B8 steps the fan voltage by PA temperature, with a short kick at the start.
- **Power reduction at low supply voltage**: `vd_apc_power_limit` 0x200203FC, with thresholds from calibration bytes 0x9A and 0x9B.
- The SD card's write protect switch is read through the SD controller, to 0x2039080C.

These are read from the code; what has been seen live since is in the next section.

## Running more features (2026-12-31)

After the five runs above, the emulator was driven through as much of the radio as possible, with `explore_ui.py` (tries keys, buttons and menus by itself)
and `explore_features.py` (directed scenarios), both in `qemu-machine/tools/`. Same measure for all runs, Icom's part including kernel and C library:

| | Five runs | Now |
|---|---|---|
| Functions that ran | 1,778 of 4,615 (39 %) | 3,623 of 4,615 (79 %) |
| Different instructions that ran | 52,423 | 128,736 |
| CI-V handlers | | 295 of 311 |
| Menu settings, screen functions, dialogs | | 296 of 326, 168 of 195, 9 of 15 |

- For each newly run function it is logged which key, button or command ran it first, which is good evidence for naming
  (`scratch/coverage/2026-12-31-features/tsv/`, not in git).
- **992 functions never ran.** 161 of them are at 0x20070000–0x2007FFFF (display driver and text drawing), where 72 have no caller at all. Others: the rest of the functions
  without a caller, the Fixed Edges screens, the two "Overwrite?" dialogs, tone squelch over CI-V, and power-on over CI-V.
- Seen live, and until now only read from the code: a low supply voltage cuts the transmit power (`vd_apc_power_limit`; power meter 216 → 143), a too high PA temperature blocks transmit, and
  the screens for a dead DSP or FPGA ("DSP is not working correctly.", "DSP/FPGA firmware is wrong version. Retry updating the firmware.").
- With an erased EEPROM the screen stays black and CI-V doesn't answer within 20 s. Not looked into; it may be the emulator.
- The radio's own firmware update ran from the menu to the end: file check, DSP/FPGA and main CPU written, restart, main screen (1.42 → 1.43, about 70 s).
- Three emulator bugs came up and are fixed ([README-history](../qemu-machine/README-history.md)). Commands and power-on keys that aren't in the manual:
  [civ-hidden-commands.md](civ-hidden-commands.md).

## Naming the newly run functions (2026-12-31)

| Icom's part, kernel, C library | Functions |
|---|---|
| Total (148 more than counted above) | 4,763 |
| Ran in the emulator | 3,771 (79 %) |
| Named by this round | 1,832 (and 22 outside this part) |
| Ran, but still without a name | 33 |
| Never ran and without a name | 944 |

- **148 functions had been missing from the project.** They are reached only by a jump at the end of another function, and Ghidra had made them part of that function. All
  148 ran. `tools/ghidra_scripts/AddTailCalled.java` with `tools/symbols/tail_called_142.txt` separates them; the functions they were in got shorter.
- [main_142.tsv](../tools/symbols/main_142.tsv) now has 3,370 functions and 544 variables; 745 function names are marked "likely". The 177 CI-V handlers are named after the command
  table and the manual (`civ_1a_05_…`).
- **How far to trust the names**: they are from reading the code, the tables that point to it, and the logged first trigger. About 100, picked at random, were compared with the code again and
  fit. Four outside that sample were wrong and are corrected. "Named" doesn't mean "understood in detail".

23 older names were wrong and are replaced. The important ones:

| Old | New | Why |
|---|---|---|
| `partial_reset_…` and `all_reset_…`, six functions | swapped, or `emergency_4630khz_…` | Partial and All Reset were the wrong way round, ✅ live ([reset-emergency.md](reset-emergency.md)) |
| `emergency_4630khz_…`, `emergency_tuner_…` | `emergency_tuner_…`, `emergency_restart_…` | the same list table, read one row off |
| `operating_mode_change_dispatch` 0x2005807C | `screen_open` | its number is a screen, not an operating mode |
| `digital_mode_log_file_io_states_22_37` and two related | `sd_ui_…` | SD card screens; the first saves the settings before a firmware update |
| `region_is_japan` 0x2003C61C | `region_code_is_1` | no known version of the radio has code 1; Japan and USA are 0 |

The state before is in `ghidra_project/backup-2026-12-31-before-names-3/` (not in git). No function or comment was lost.

The scripts and address lists are in `scratch/coverage/` (not in git).
