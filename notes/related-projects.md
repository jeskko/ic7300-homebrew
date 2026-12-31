# Other projects on these radios

Read on 2026-12-31. Their claims are theirs until checked here; what was checked is marked ✅. Mind the licences before taking anything over.

| Project | Radios | Licence | What it is |
|---|---|---|---|
| [OpenHamShack/icom-emu](https://github.com/OpenHamShack/icom-emu) | IC-7300, 9700, 705, 7610 | MIT | A credited fork of this project (GM4BRI). One QEMU with shared CPU models. More than ours: tuner and power amplifier models, market versions (`-M region=`), web front panel, transmit audio for apps with a power limit and a crash guard, own tiles on the MENU and FUNCTION screens, loader for 1.40–1.42 |
| [OpenHamShack/icom-docs](https://github.com/OpenHamShack/icom-docs) | the same | CC BY-SA 4.0 | Reference pages with evidence marks, built partly on our notes; a test plan for real radios. IC-7300 results are from the emulator, not a radio |
| [VK3TR/HB-7300](https://github.com/VK3TR/HB-7300) | IC-7300 | none: read only | Container, updater, flash backup, CI-V tables |
| [zarthur/ic-7300_firmware](https://github.com/zarthur/ic-7300_firmware) | IC-7300 | MIT | FT8 in the radio; reports a modified 1.42 (one changed screen text) running on a real radio, and there a capture of 3,024 receive samples equal to the recorder's. Much on the updater's order of writes, native receive audio path and DSP input; its going back to stock is untested |
| [crisemme/IC7300-ICAP-Port](https://github.com/crisemme/IC7300-ICAP-Port) | IC-7300 | see there | CW decoder on our loader, on a real radio (IZ0IEN) |
| [sq6emm/icom-custom-firmware](https://github.com/sq6emm/icom-custom-firmware) | IC-9700, 705 | MIT | Transverters, FT8/Q65/JT4/WSPR, APRS, apps from the SD card, on real radios. Its boot loader can start the previous firmware: hold POWER while connecting DC |
| [m6c7l/icom-ic-9700-custom-firmware](https://github.com/m6c7l/icom-ic-9700-custom-firmware) | IC-9700 | MIT parts | DF4MC's patcher on top of the former: themes, wider and finer scope, CI-V command `29` for MAIN/SUB. `RE.md` explains how it was done |
| [sq6emm/ic705-ic9700-ic905-bring-your-own-firmware](https://github.com/sq6emm/ic705-ic9700-ic905-bring-your-own-firmware) | IC-705, 9700, 905 | MIT | File format, repacker, flash layouts, band plans and hidden CI-V commands. ✅ The 9700 format works here too. The IC-905 is signed with RSA-2048 |
| [va3bpf/Open705](https://github.com/va3bpf/Open705) | IC-705 | MIT | Own ARM and DSP firmware started from the SD card |

**A signature in new firmware:** DF4MC says that Icom signed IC-9700 firmware 1.60 and that the radio can't go back to 1.50. ✅ By the code: only 1.60's own updater checks the signature ([ic9700-firmware.md](ic9700-firmware.md)). The patches above are for 1.50.

## What we took from them

- ✅ **D401** was read backwards here: without it nothing works above 30 MHz ([diode-matrix.md](diode-matrix.md)).
- ✅ **SDK audio timer.** `sdk/runtime/audio.c` read OSTM0 as a counter that runs up for ever; it counts down and starts over at every tick (CPU manual, table 11.6), and our emulator had the same mistake. On a radio
  a lost audio block would not have been filled. Fixed 2026-12-31 with their clock (`sdk/runtime/clock.c`) and a corrected timer model ([README-history.md](../qemu-machine/README-history.md)).
- ✅ **IC371**, not IC373, is the reset chip (our netlist agrees).
- They found the swapped Partial and All Reset on their own four days before us, with the same result.

## To do from them

- Compare: their tuner model and tuner pin order, the 10 dB pad behind `NATT1`/`NATT2`, the caller of the CI-V transceive messages.
