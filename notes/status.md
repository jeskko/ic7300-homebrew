# Project status

Where the reverse-engineering stands. The top-level [README.md](../README.md) is the usage guide
(emulator, SDK); this file is the RE scoreboard. Older status entries and the full narrative live in
[../README-history.md](../README-history.md) and the per-topic `*-history.md` files.

Last updated: 2026-12-31.

## Summary

The container/compression/update-mechanism/boot-sequence groundwork is done, most of the firmware's
static structure is mapped, and a custom QEMU machine boots real, unmodified firmware to a fully-drawn,
interactively-drivable main screen. On top of that, a homebrew SDK runs custom C apps from the SD card,
live-tested in the emulator; other projects report firmware built on it running on real radios. The stock DSP
firmware runs in its own simulator, and every signal between CPU, DSP and FPGA is traced.

## Firmware format and boot — fully understood

- Container format accounts for **100%** of every firmware file's bytes across all 11 releases (1.43 compared with 1.42:
  [firmware-versions.md](firmware-versions.md)); LZSS
  compression fully documented with a working compressor and a checksum-correct container packer,
  round-trip-verified against all 11 releases ([container-format.md](container-format.md),
  [decompression-lzss.md](decompression-lzss.md), `tools/icom_fw/`).
- Boot ROM/vector table and the full boot sequence traced through to `body.bin`'s entry point
  (`0x20005000` in RAM, correctly based in Ghidra); firmware update mechanism traced end-to-end
  (SD card → dual A/B flash slots → SPI-NOR erase/program) with **no cryptographic signature check
  found anywhere in the traced path** — the only integrity check is an unkeyed MD5
  ([base-loader.md](base-loader.md), [memory-map.md](memory-map.md),
  [firmware-update.md](firmware-update.md)).

## Main firmware — deeply mapped

- Kernel is Keil RTX (CMSIS-RTOS v1), which is open source; the earlier FreeRTOS identification was wrong. All 11
  tasks are known, they run privileged and without memory protection ([kernel-rtos.md](kernel-rtos.md)).
- CI-V transport and the real 43-entry command dispatcher fully traced, including one genuine
  undocumented command (`0x2A`/`0x01`, gates the antenna-tuner engage hardware); real service/factory
  mode fully decoded end to end ([kernel-rtos.md](kernel-rtos.md)).
- UI icon/bitmap resource format fully solved (708 icons extracted/rendered, 150 individually
  identified, [bitmaps.md](bitmaps.md)); UI menu/touchscreen list-widget and physical-button dispatch
  chain traced end-to-end ([ui-menu.md](ui-menu.md)).
- Region diodes: every reader of the diode word is traced, with flow charts and tables ([diode-matrix.md](diode-matrix.md), [band-plans.md](band-plans.md)). `tools/diodes.py` predicts what any
  set of diodes does and agrees with the firmware's own code. D408, D411 and D414 are fitted but no version reads them. Wanted: `1A D5` from real radios.
- Full hardware BOM for the IC-7300 (all 5 boards) and, as a side investigation, the IC-9700
  ([ic7300-hardware.md](ic7300-hardware.md), [ic9700-hardware.md](ic9700-hardware.md)); hardware JTAG
  debug access identified and a connector confirmed populated, but not used yet
  ([hardware-debug-access.md](hardware-debug-access.md)).
- RZ/A1H peripheral SVD imported into Ghidra (70 peripherals, real register names/structs).
- Coverage, 2026-12-31: Icom's own code is 4,763 functions, and about 100 of them have no caller. The 1,000 functions missing in Ghidra were added.
  Of the 3,771 that ran in the emulator, all but 33 are named now; the other 992 never ran, and most of those have no name (745 names in the list are only likely), with 544 variables, in
  [main_142.tsv](../tools/symbols/main_142.tsv) ([code-coverage.md](code-coverage.md))
- 79 % of Icom's functions have run in the emulator (3,771 of 4,763; 39 % before). Partial and All Reset were swapped in the notes until 2026-12-31, corrected and tried live ([reset-emergency.md](reset-emergency.md)). Hidden CI-V commands, among them reading and writing the
  calibration over USB, hidden power-on keys and the limit of the USB scope data: [civ-hidden-commands.md](civ-hidden-commands.md)

## Multi-CPU images

- SCIF5 is the DSP command/data link. The container's three extra parts are the DSP Program, the DSP Data (voice
  announcements) and the FPGA image ([multi-cpu-images.md](multi-cpu-images.md)).
- DSP disassembly working: the DSP is a TMS320C6745 (TI C674x VLIW); three independent disassemblers
  (mainline binutils `tic6x`, Capstone, TI's own `dis6x`) agree byte for byte.
- The stock DSP firmware **runs in our own C674x simulator** (`tools/dsp/c6xsim`, 2026-12-30): boots, demodulates USB/CW/AM/FM and
  transmits SSB/AM/FM. Every setting's DSP command word is decoded, filter widths and the S-meter path are measured
  ([dsp-protocol.md](dsp-protocol.md)). SSB receive width is limited to 3.6 kHz by the CPU, not the DSP;
  `sdk/loader/build.py --wide-ssb` raises it to 4.5 kHz (speaker, USB and ACC audio), emulator- and simulator-tested only.
- All of the DSP firmware is lifted to readable text (tested against the simulator) and mapped: structure, filters, free RAM, CPU budget,
  boot, flash and FPGA loading. Our own C code runs next to it **in the simulator**, loaded into RAM over the command link; not tried on a
  radio ([dsp-firmware.md](dsp-firmware.md))
- A safe DSP startup that survives a dead FPGA and still takes updates: works in the simulator (`tools/dsp/hook/hook.py safe`), and in the
  emulator the stock CPU firmware then repairs the FPGA from a stock update file; not tried on a radio
- The region diodes can be replaced by a fixed value in the firmware (`sdk/loader/build.py --diodes`), which frees 11 CPU pins; emulator only ([diode-matrix.md](diode-matrix.md))
- Other projects on this radio and its sisters, and what to take from them: [related-projects.md](related-projects.md)
- Calibration data: all registers in the EEPROM block at 0x3ec0 are named, and the factory adjustment mode runs from start to finish in the emulator
  against a guessed PA board model ([calibration.md](calibration.md)). Not compared with a real radio's EEPROM.
- FPGA pins: receive ADC, transmit DAC, clocks and CPU/DSP links are mapped ball by ball from schematic and board copper ([fpga-pins.md](fpga-pins.md)), not
  measured. The FPGA's own logic remains closed
- Every signal between CPU, DSP and FPGA has a known source and destination, and a job (some inferred, none measured), with a list of what an open replacement of each part still lacks
  ([digital-interfaces.md](digital-interfaces.md)). The FPGA hears all DSP commands; frequency, IP+ and the calibration marker are only for it
- Unfitted parts on all boards: a JTAG connector for the DSP (J902), one for the FPGA (J1411, with USB), a transmit frequency
  divider on the tuner unit and more, from board copper only ([unpopulated-parts.md](unpopulated-parts.md))
- Front-panel MCU (RL78, `IC501`) firmware's own location is still unidentified, but the `SCIF3` link,
  the key-press path, the version handshake, and the update-progress dialogs are all fully traced
  ([front-panel-firmware.md](front-panel-firmware.md)). It isn't in the update file as far as known.
- IC-9700 (different radio, side investigation): the container is solved ([ic9700-container-format.md](ic9700-container-format.md), tool `tools/icom_fw/ic9700.py`). 1.60 is signed (ECDSA P-384), but only
  the updater inside 1.60 checks it, not the boot loader and not 1.50. J and E differ in identity text and band plans only ([ic9700-firmware.md](ic9700-firmware.md)).
  Netlist from its service manual, boot and debug connectors, FPGA loading: [ic9700-hardware.md](ic9700-hardware.md)
  First own app for it: a DMR receiver with voice on the 12 kHz IF, J 1.50, runs on a real radio since 2027-01-01 ([ic9700/dmr-rx](../ic9700/dmr-rx/README.md)). Transmitting: speech to finished signal works on the PC ([ic9700/dmr-tx](../ic9700/dmr-tx/README.md)), and a handheld plays it clearly when a HackRF sends it; measured on the radio: its D-STAR input is flat, and CW keying switches the carrier cleanly in 1.3 to 1.6 ms; a [test app](../ic9700/tx-test/README.md) switches the carrier in DV to 0.2 ms, but it needs 17 ms to full level, and the D-STAR input ends at 1.45 kHz, too little for DMR (measured); in FM an app gets CW's fast edges (1.2 and 2.0 ms, measured); own samples go out through the FM sound path, whose filter and largest input are measured: also within bursts: first DMR calls sent that way on 2027-01-02 (10 W, dummy load): a handheld played the first, with 225 of 609 speech frames lost; 95 of 579 in the second, 83 of 612 in the third; a fourth file is made, not yet sent ([ic9700-dmr-tx.md](ic9700-dmr-tx.md))
  Sub CPU: the Japanese program is in no update file; an app that reads it out of the chip works in the emulator, but the J chip on the radio does not start a loader when told to (2027-01-01) ([ic9700/sub-read](../ic9700/sub-read/README.md)), and so does one that fills a wiped chip again ([ic9700/sub-write](../ic9700/sub-write/README.md))

## Emulation

See [../qemu-machine/README.md](../qemu-machine/README.md) and [../emu/README.md](../emu/README.md).

- `emu/` — a minimal Unicorn Engine-based emulator; boots real firmware to `body.bin`'s entry point,
  then hit a genuine Unicorn limitation delivering periodic timer interrupts. Superseded by
  `qemu-machine/` for anything interrupt-dependent; still the fast tool for everything else.
- `qemu-machine/` — a custom QEMU machine for the same SoC boots real, unmodified firmware all the way
  to a fully-drawn main screen (14.100.00 USB) and a stable idle steady state. The front panel is
  drivable from a desktop window (mouse/keyboard/wheel, `tools/fp.py`), the band scope draws (a fake
  FPGA model), the CPU↔DSP link (command + audio) is behaviourally modelled, and the emulated SD card
  mounts a FAT image, creates folders, and saves settings files. Since 2026-12-31, with icom-emu's QEMU patches, it
  boots in 3 s, runs at 1.8 times real time with exact timing, and SD cards mount in 4-6 s. It can also play a dead FPGA.
- The firmware's own SD updater installs and boots a modified image in the emulator: MD5 ok, slot B
  written, marker committed, watchdog restart, boots the new slot — Phase 0 fully rehearsed in
  emulation ([firmware-update.md](firmware-update.md)).

## Homebrew SDK

See [../sdk/README.md](../sdk/README.md) and [../sdk/loader/README.md](../sdk/loader/README.md).

- `sdk/loader/` is a one-time loader firmware, for 1.42 or 1.43, emulator-tested on both ("Homebrew Apps" row in SET > SD Card, an idle tick, a
  header-checked `APP.BIN` ABI). Apps are plain C (`sdk/tools/build_app.py`); blocking UI calls work
  via a coroutine runtime. Any number of apps sit in `\homebrew\` on the card and are listed in a
  firmware list screen (up to 14). Apps can take over the whole screen (a full-screen canvas on the
  top VDC5 plane with touch input), get a 448 KB heap, and (ABI v4) tap RX audio.
- Bugs that only showed on real radios (touch and key lockouts, TRANSMIT hidden by an app, lost audio not noticed) were reported by
  other projects and fixed 2026-12-31 ([related-projects.md](related-projects.md)). Apps built before that must be rebuilt.
- Several projects have extended the loader's interface in ways that clash. Version 7, with extensions by name, is proposed and agreed by two of
  them, not built ([icap-comparison.md](../sdk/icap-comparison.md)).
- Example apps, all live-tested in the emulator: `hello-gui` (firmware dialog), `about-box`, `cube`
  (spinning 3D cube), `minesweeper` (App 3, playable 10×10), `sstv-rx` (App 4, Scottie/Martin SSTV
  receiver decoding to an image).

## Open / next

- **Phase 0 on real hardware** — reported done by Cristiano (IZ0IEN), 2026-12-12: a repacked 1.42 built on
  our loader, installed with the stock SD updater, runs on an EU radio
  ([IC7300-ICAP-Port](https://github.com/crisemme/IC7300-ICAP-Port), `sdk/roadmap.md` Phase 0). Owner-reported,
  not reproduced here. By 2026-12-31 K9KJ, LA5VNA (1.42) and walker6253 (1.43) report real radios too ([list](../README.md#built-with-this-project)).
  This repo's own builds are still emulator-tested only. Going back
  to stock with the same updater is also reported to work ([PR #3](https://github.com/jeskko/ic7300-homebrew/pull/3), 2026-12-30). Still open
  anywhere: recovery of a radio that no longer boots.
- Waiting for a radio: the 4.5 kHz SSB filter, a comparison of the calibration data, the DSP safe startup, and the voltages and clocks
  listed in [digital-interfaces.md](digital-interfaces.md). Save the calibration first ([civ-hidden-commands.md](civ-hidden-commands.md)).
- Fixed-mode (VFO-offset) scope behaviour is not yet checked against the fake FPGA.
- Unknown: what D408, D411 and D414 were meant for, and where the front panel's own firmware is updated from.
- A handful of emulator-only glitches noted in [../qemu-machine/README.md](../qemu-machine/README.md)
  (SD drop-out during Save + Load Setting; a one-off hang after a CI-V band change).
