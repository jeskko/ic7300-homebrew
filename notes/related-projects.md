# Other projects on these radios

Read on 2026-12-31, second search the same day (their README files, and the source where this page says so). Their claims are theirs until checked here; what was checked is marked ✅. Mind the licences before taking anything over.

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
| [JJ1BBY/ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps) | IC-705, 7300 (1.43), 9700 (1.50) | SDK MIT, build tools GPL-2.0, apps per `module.toml` | Own loader and apps (FT8, MSK144, APRS, mahjong). **Way back:** holding POWER at switch-on makes its resident code start the other flash slot, tried on a real IC-7300. An optional boot loader change does the same even if the main program doesn't start; tried on a real IC-9700 only |
| [EA2OY/LINCE-7300](https://github.com/EA2OY/LINCE-7300) | IC-7300 (1.43) | GPL-3.0 | 33 apps on JJ1BBY's loader: FT8, JS8, SSTV, WSPR, RTTY, antenna analyser, games. Version 0.9 on their real radio; an ESP32 on the USB port gives it a network. The copyleft licence means: don't copy into this repo |
| [LA5VNA/ic7300-rade-v2](https://github.com/LA5VNA/ic7300-rade-v2) | IC-7300 (1.42) | MIT, exceptions in `NOTICE` | Built on this project. RADE V2 digital voice both ways, **with a changed DSP program on a real radio**, see below. Transmit, PTT and microphone for apps |
| [K9KJ/IC7300-CW-Decoder](https://github.com/K9KJ/IC7300-CW-Decoder) | IC-7300 (1.42) | MIT | Built on this project. CW decoder without SD card, on a real US radio; four fixes to our loader and SDK, see below |
| [walker6253/ic7300-firmware-mod](https://github.com/walker6253/ic7300-firmware-mod) | IC-7300 (1.43) | MIT parts; `NOTICE` lists material derived from Icom's: don't copy that | Built on this project. CW, FT8/FT4 with transmit, time signals, 3D spectrum; says CW and FT8/FT4 with transmit work on a real radio |
| [lw7dfm/ic9700-qemu](https://github.com/lw7dfm/ic9700-qemu) | IC-9700 (1.50) | MIT, GPL parts | Our emulator adapted to the IC-9700; boots stock or changed files to the main screen, no DSP, FPGA or sub CPU |
| [OpenHamShack/hypervisor](https://github.com/OpenHamShack/hypervisor) | IC-7300, 705, 9700, 7610 | MIT | Emulator in Rust with its own CPU core, no QEMU. The IC-7300 device models are ported from icom-emu, so partly from ours (credited in its `ATTRIBUTION.md`). See "Emulators compared" |
| [JJ1BBY/ic705-emulator](https://github.com/JJ1BBY/ic705-emulator) | IC-705, 7300 (1.43), 9700 | GPL-2.0 | Independent, on a patched Unicorn. See "Emulators compared" |
| [Billytech-org/bicat-ic705-emulator](https://github.com/Billytech-org/bicat-ic705-emulator) | IC-705 | MIT, GPL parts | Our QEMU machine adapted to the IC-705: USB, web panel, Windows installer, a version that runs in the browser. Slower than real time by its own README |
| [liuweiasia-sketch/icom-ic7610J-flash-recovery](https://github.com/liuweiasia-sketch/icom-ic7610J-flash-recovery) | IC-7610 | docs CC BY-NC-SA, code MIT | A dead radio repaired with a clip programmer: a broken slot header in the **second** flash (DSP side) was the cause |
| [sq6emm/ic7610-bring-your-own-firmware](https://github.com/sq6emm/ic7610-bring-your-own-firmware) | IC-7610 | MIT | The same author's format notes and tools for the IC-7610 |
| [sp9uob/ic9700-lan](https://github.com/sp9uob/ic9700-lan) | IC-9700 | GPL-3.0 | I/Q about 17 kHz wide over the network from a stock radio (its 12 kHz IF output), on a real radio |
| [sq6emm/open705](https://github.com/sq6emm/open705) | IC-705 | GPL-3.0 | **Own code in every chip**: boot loader, main CPU, sub CPU, FPGA, both DSPs. Receives and transmits on real radios, see below |
| [va3bpf/Open705](https://github.com/va3bpf/Open705) | IC-705 | MIT | Own ARM and DSP firmware started from the SD card. Same name as the one above, another project |

**A signature in new firmware:** DF4MC says that Icom signed IC-9700 firmware 1.60 and that the radio can't go back to 1.50. ✅ By the code: only 1.60's own updater checks the signature ([ic9700-firmware.md](ic9700-firmware.md)). The patches above are for 1.50.

## Emulators compared (IC-7300)

Read 2026-12-31 from their source and README files; **none was run here**, so speeds and test results are their claims. Only icom-emu's QEMU patches were tried, with our device models, and taken over ✅: 1.8 times real time instead of 0.48, and heavy SD mounts in 4-6 s
([README-history.md](../qemu-machine/README-history.md)).

| | Better than ours | Missing against ours |
|---|---|---|
| **icom-emu** (`91a1cd2`) | QEMU patches, most for speed and `-icount` pacing (all 19 taken over here since): exact timing at 2.6-2.8 times real time, or held to real time with `align=on`; power off and on to standby; tuner and PA model; region diodes fitted by default; speaker sound; real receivers (KiwiSDR, SDRconnect, I/Q file); web panel; CI-V over TCP; no SD mount stall in 92 boots | broken FPGA/DSP/clock scenarios, `explore_ui.py`/`explore_features.py`, the adjustment routine by touch, recording DSP commands, the DSP simulator |
| **hypervisor** (`08e8808`) | Ready programs for Linux, Windows and macOS; takes Icom's update file as it is; 11 IC-7300 versions (1.11-1.43) listed as booting; clickable front, sound, live receivers, virtual serial port for WSJT-X etc.; about 730 unit tests over the parts the IC-7300 uses | Transmit is refused on purpose; no homebrew app tests. Its DSP interpreter runs the stock DSP program in a separate test program only, not behind the emulated radio |
| **JJ1BBY** (`f3f7581`) | Says 5.7 times real time; starts from an empty EEPROM; snapshots of the whole machine; switching flash slots tested | No DSP, FPGA, USB or transmit; only 1.43. GPL-2.0-only: don't copy into this repo |

**Conclusion:** for using an emulated radio, hypervisor is clearly better. For developing firmware and apps none replaces ours; icom-emu is the closest. Its patches are in
`qemu-machine/patches/icom-emu/`; its power-off and tuner work (MIT) could be taken over with credit too.

## What we took from them

- **QEMU speed and timing patches** (GM4BRI, icom-emu `91a1cd2`, 2026-12-31): all 19, unchanged, in `qemu-machine/patches/icom-emu/`. They made a rare hang in our own `riic.c` visible, fixed in `c5672cf`.
- ✅ **D401** was read backwards here: without it nothing works above 30 MHz ([diode-matrix.md](diode-matrix.md)).
- ✅ **SDK audio timer.** `sdk/runtime/audio.c` read OSTM0 as a counter that runs up for ever; it counts down and starts over at every tick (CPU manual, table 11.6), and our emulator had the same mistake. On a radio
  a lost audio block would not have been filled. Fixed 2026-12-31 with their clock (`sdk/runtime/clock.c`) and a corrected timer model ([README-history.md](../qemu-machine/README-history.md)).
- ✅ **IC371**, not IC373, is the reset chip (our netlist agrees).
- They found the swapped Partial and All Reset on their own four days before us, with the same result.

## Found on real radios by projects built on this one

Four bugs in our SDK and loader, ✅ confirmed in our source and **fixed 2026-12-31** (own code, their findings). The first three were reproduced in the emulator, and `sdk/loader/test_emu.py` now checks them on 1.42 and 1.43:

- **Touch lockout** (K9KJ, LA5VNA). `hb_touch_read` took touch tag 0 alone as "finger down". The firmware's `touch_input_poll` (0x20064944) takes 9999/9999 as no touch even then. If the panel sends that, `hb_gfx_close` waited
  for ever with the keys grabbed. K9KJ's first build locked their radio's touch and buttons until its power was removed; this is their best explanation, not measured on the radio. The wait now also ends after 2 s.
  walker6253 also ignores an all-zero report; ✅ that is what the main CPU fills in at power-on (0x2002aeec), so ours does too.
- **EXIT lockout** (Cristiano, IZ0IEN). Our Minesweeper waited without a time limit for EXIT to be released, with the touchscreen and keys grabbed. Cristiano's SKIMCFG app copied that and locked a real radio until its DC power was
  removed. `hb_gfx_close()` now waits for the finger and EXIT together, 2 s at most, and the example has no wait of its own. The forks of LA5VNA, walker6253 and icom-emu still had the old example on 2026-12-31.
- **TRANSMIT key hidden** (K9KJ). While an app had the keys, TRANSMIT couldn't end a transmission started by CI-V, PTT or VOX. Ours now calls the key's stock function while the radio is on the air; K9KJ runs the whole stock key poll.
- **Cache order** (K9KJ, Cristiano). `cache_sync` cleaned and invalidated line by line; ARM wants all cleans finished first. No failure reported, and the emulator can't show it.

Apps must be **rebuilt** for the first two fixes; the other two are in the loader.

Earlier, in [PR #3](https://github.com/jeskko/ic7300-homebrew/pull/3) (merged 2026-12-30), Cristiano fixed wrong QUICK menu entries on app rows: the firmware reads the row's index as one byte.

Cristiano also noticed that `hb_audio_gaps()` says 0 when more than 4 blocks in a row are lost, because such a stall isn't filled. ✅ (PC model of the code) `hb_audio_resyncs()` counts those since 2026-12-31.

- **A changed DSP program runs on a real radio** (LA5VNA, 2026-12-30/31, source read, not tested here): 1.42's DSP program plus a 112-byte stub at 0x118325a0, called from 0x1180b16c, gives the CPU the microphone during transmit. It is
  installed with the radio's own updater; the version text must change (3.11 → 3.13) or the updater skips it. Their 3.12 lost all microphone sound: two loads on one data path in the same packet. `dsp_check.py` now looks for such
  mistakes. One radio, one contact on 80 m. A power cut while the DSP is written, and going back to stock, are untested.

## open705: a completely open radio, and what it teaches for the IC-7300

SQ6EMM, repository since 2026-12-17, release 0.18 on 2026-12-29. Read from their documents at commit e604e0b, **nothing tried here**. GPL-3.0: use the facts, don't copy code into this repo.
`fpga/README.md` still says that nothing was ever loaded into a radio; `docs/STATUS.md` and `fpga/STATUS.md` are newer and record the runs.

**By their log:** first own FPGA design on the radio 2026-12-08, reception with own code in all chips 2026-12-09 (SINAD 62 dB at 7 MHz, the same as with Icom's), first transmit power with own code 2026-12-13, at the sixth attempt. Others run it too, and
one of them went back to Icom's firmware (their issue 18).

**Different hardware:** the IC-705 has a Cyclone 10 LP FPGA, a SHARC DSP (ADSP-21478) and a second DSP for D-STAR; the IC-7300 has a Cyclone IV E and a TI C6000. So no FPGA or DSP code carries over as it is. The CPU is the same
family, and their `docs/RX_CONTROL.md` finds many DSP command words equal to ours.

**Lessons for the plan in [digital-interfaces.md](digital-interfaces.md):**

| What happened there | For the IC-7300 |
|---|---|
| Their first bitstream only listened: it drove almost nothing and counted edges on every ball. It found the clocks and a reversed ADC bit order | A good first step for ours too, loaded through J1411. Our ball list comes from the schematic and copper, never measured |
| With the switching regulators' sync outputs held still, SINAD was 32 dB; with a proper clock 57–61 dB | We have the same kind of outputs: `DCCLK` B2, `/DCCLK` B1. Measure their frequency and **drive them from the start** |
| Their command decoder heard nothing: the CPU sends each word as four separate bytes, their test bench sent 32 bits in one go | Test benches must use the CPU's real timing: take it from the emulator or a logic analyser |
| The ADC needed 14 register writes that Icom's DSP sends through the FPGA; without them the level varied from start to start | Not here: our LTC2208 has no registers, only pins. `PGA`, `DITH` and the randomiser are what to get right |
| Transmit was locked out in the FPGA design itself until reception worked | Do the same |
| On another owner's radio there was no transmit power: one band's calibration failed their check, and the fallback table had no bias for the final stage. Their power meter was corrected for one radio only (their issue 16) | An own firmware must take calibration per band and be tried on several radios. Our own calibration notes: [calibration.md](calibration.md) |

**Tools:** Quartus Lite for the FPGA works for them. They wrote their own SHARC assembler, since there is no free one; for our DSP free compilers exist, so that part is easier here.

## To do from them

- One interface for all loaders derived from ours, and ICAP beside our SDK: [icap-comparison.md](../sdk/icap-comparison.md).
- A way back for our loader like JJ1BBY's: a key at switch-on that starts the other slot.
- LA5VNA's `dsp_check.py` for any own DSP change, and their transmit interface (`hb/tx.h`).
- Compare: their tuner model and tuner pin order, the 10 dB pad behind `NATT1`/`NATT2`, the caller of the CI-V transceive messages.
