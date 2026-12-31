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

- The names are in [main_142.tsv](../tools/symbols/main_142.tsv), 1,519 functions and 493 variables, and in the Ghidra project. `ApplySymbols.java` puts them in and keeps existing
  names, except those in the section "wrong names". For 18 places that already had a name, the new one is a second label.
- 342 names are marked "likely". "live" means the behavior was seen in the emulator. All others are read from the code only, most with the first lines of the function and its callers, not
  every line. So trust the name of a function for finding your way, and read the function before building on it.
- The settings variables (`g_set_…`) take their names from the firmware's own settings table, so they are certain. `g_preset_…` is the copy that the preset screen edits.
- The names of the Renesas display driver (0x20070000 and up) match Renesas' published source: 35 of 35 public functions come in the same order.
- Not named: about 2,700 functions of Icom's part that never ran in the emulator, and the third-party libraries (0x200BC000–0x20184B00) apart from the file functions.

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

All of these are read from the code, not seen live.

The scripts and address lists are in `scratch/coverage/` (not in git).
