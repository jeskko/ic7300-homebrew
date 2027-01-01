# IC-9700 hardware: chips, boot, debug connectors, region diodes

From the service manual's schematics, board drawings and parts lists (2026-12-31), read with `tools/schematic` (`--radio 9700`). **Nothing was measured on a radio.**
Firmware side: [ic9700-firmware.md](ic9700-firmware.md), [ic9700-container-format.md](ic9700-container-format.md).

How each claim was checked: **N** = netlist read from the schematic, **C** = copper on the board drawing, **R** = seen in the rendered page, **P** = parts list, **D** = the chip's
own manual or datasheet, **F** = read in firmware 1.50, **I** = inference.
Positions are millimetres on the manual's main board pages: V along the vertical ruler, H along the horizontal one.

## Summary

- Same platform as the IC-7300: Renesas RZ/A1H, started from a serial flash (boot mode 3).
- Recovery: the CPU's flash IC181 is an SO-8 on the top side, and the CPU's JTAG connector J101 is fitted. Reset button S171 should keep the CPU off the flash.
- A small CPLD is the only chip wired to IC331, the flash of the FPGA and the D-STAR DSP. CPU and CPLD load the FPGA together.
- Three debug headers are on the board but not fitted: FPGA, D-STAR DSP, sub CPU. None is in the schematic.
- Region diodes hang on the sub CPU (STM32), not on the main CPU.

## Chips against the IC-7300

| Role | IC-9700 | IC-7300 |
|---|---|---|
| Main CPU | IC101 R7S721001VCBG: RZ/A1H, 324 balls (P, D) | IC301 R7S721000VCFP: the same RZ/A1H, 256-pin flat package |
| Boot flash | IC181 S25FL127S, 16 MB (N, P) | see [[memory-map]] |
| SDRAM | IC102 MT48LC4M16, 8 MB, on CS3 (N, P) | |
| EEPROM | IC191 and IC192, GT24C1024, 128 KB each (N, P) | one GT24C128B, 16 KB ([[eeprom-catalogue]]) |
| Clock chip (RTC) | IC251 RX-8803 (N, P) | |
| FPGA | IC7601 Cyclone V E 5CEFA9F23I7N (P) | Cyclone IV EP4CE55 |
| DSP | IC502 TMS320C5517, **D-STAR only** (codec and probably modem) (block diagram calls it DV-DSP) | C674x, does the radio's signal processing |
| CPLD | IC301 LCMXO256C, a MachXO (P) | |
| Sub CPU | IC311 STM32F030C6T6 (P) | |
| Second flash | IC331 S25FL127S, 16 MB: FPGA and DV-DSP (N, block diagram) | separate DSP flash |
| Ethernet | IC1901 LAN8710A (N, P) | none |

There is no counterpart to the IC-7300's large DSP, so the FPGA and main CPU must do that work (I).

**FPGA link**: here the FPGA is a memory device on the CPU's bus: CS1, 16 data lines, A1–A12, read and write strobes (N). In the IC-7300 it has only serial links to the CPU (N, both netlists).
The four load lines `RBT_*` also stay connected to the CPU, see [FPGA](#fpga-ic7601).

## Main CPU

**Boot straps** (N; meaning D): MD_BOOT0 up (R101), MD_BOOT1 down (R102), MD_BOOT2 up (R125) = boot mode 3, serial flash. MD_CLK up (R103), MD_CLKS down (R104). Same mode as the IC-7300.
The CPU's clock is the 48 MHz crystal X101 on USB_X1; EXTAL is grounded. Its own USB port is grounded too, so there is no USB boot path to it.

**IC181** (V71.8 / H158.9, top side): CS P9_3, clock P9_2, data P9_4–P9_7, so all four data lines are used (N). Supply is the always-on 3.3 V rail `H3R3V` through bead EP181 (N).
Contents and the two firmware slots: [ic9700-firmware.md](ic9700-firmware.md).

**EEPROMs**: on P1_0/P1_1, write protect grounded, so always writable (N). Calculated addresses: IC191 0x50/0x51, IC192 0x52/0x53 (D from the address pins; not seen on a bus).
**RTC** on P1_2–P1_4. **SD card** on P11_4–P11_11. **Ethernet** full MII on P3_3–P3_6, P5_9, P8_7, P9_0, P10_0–P10_11 (all N).

**J101, JTAG, fitted**, V39.0 / H182.6 (N): 1 `H3R3V`, 2 reset, 3 TDO, 4 resistor R161, 5 TCK, 6 TMS, 7 TDI, 8 TRST, 9 free, 10 GND.

Unused CPU pins on test pads (N): CP101 P2_3, CP102 P2_7, CP103 P8_15.

### Recovery of the boot flash

1. **JTAG at J101.** No soldering. Whether the port is open on this radio is untested.
2. **Clip or wires on IC181.** Button S171 (V33.6 / H186.2) shorts the CPU's reset to ground (R); J101 pin 2 is the same net, and D171 resets the sub CPU with it (N). Holding it should stop the CPU from driving the flash (I).
   The clip also feeds the whole `H3R3V` rail through EP181, which may be why SQ6EMM's clip failed and the chip had to come off (I). Try: radio's own standby supply on, reset held, clip without its 3.3 V wire.
   Lifting EP181 separates the chip's supply.
3. **IC331** (V107.8 / H112.6) holds FPGA and DV-DSP data only. A bad write there should not stop the main CPU from starting (I).

## CPLD IC301

- On the CPU bus: CS2, A1–A4, D0–D7 (N).
- The only chip wired to IC331 (`RFL_*`, N). So the CPU reaches that flash only through the CPLD, which also has the load lines of the FPGA (`RBT_*`) and the DV-DSP (`DBT_*`).
- Its registers are at 0x08000000–0x0800000e, even addresses (F; CS2 area, D).
- Also handles power, amplifier standby, USB handshake and DSP control lines (N).
- **J301, JTAG, fitted**, V88.8 / H101.8 (N): 1 GND, 2 TMS, 3 TDI, 4 TDO, 5 TCK, 6 `H3R3V`.

## FPGA IC7601

**Configuration**: passive serial. DCLK and DATA0 (through CP7902 and CP7901) are on `RBT_CLK` and `RBT_DI`; nCONFIG, nSTATUS and CONF_DONE go to the CPLD only (N).
`RBT_CLK`, `RBT_CS`, `RBT_DO` and `RBT_DI` are shared by three chips: the CPLD, normal pins of the FPGA (H8, G6, H6, G8) and the CPU's P2_4, P2_5, P2_0 and P2_1, its second serial-flash controller (N, D).

How 1.50 starts the FPGA (`0x20101060`, called from `0x2006b068`; F):

1. It clears bit 0 of CPLD register 0x08000002 and waits for bit 4 of 0x08000008 to go high, then low.
2. It switches exactly those four CPU pins to the flash controller at 0x3fefb000 and sends a flash read command (0x03) for address 0x100000, leaving the flash selected. Then it gives one clock pulse by hand and sets bit 0 again.
3. The rest is waiting for CPLD status bits, so the CPLD presumably clocks the data from IC331 into the FPGA (I). At the end the CPU's pins go back to normal.

So the FPGA data should start at 0x100000 in IC331 (I). An own bitstream could be sent by the CPU over the same lines if the CPLD lets go of them; untested.

MSEL = 10000: 0, 2, 3 to ground, 4 up; 1 has a pull-up (R7903), but jumper CP7903 to ground is closed on the board (N, C). That code as "passive serial, fast" is from memory; the wiring says the same.
With CP7903 open the code is 10010, active serial (D), and test pads CP7904–CP7909 are the signals of a flash for that mode (N). No such flash is fitted.

**Unfitted JTAG header**, 10 pads, V110.8 / H41.9, beside buffers IC7931 and IC7932, which are fitted. Laid out like Altera's USB-Blaster plug:

| Pad | Signal | Checked |
|---|---|---|
| 1 | TCK | C |
| 2 | GND | C |
| 4 | 3.3 V (`DA3R3V`) | C |
| 10 | GND | C |
| 3, 5, 9 | TDO, TMS, TDI | I (from the standard layout) |

**Jumper CP7931 in the TMS line is open** (R, part `CF20OPEN`): close it before using the header.

Debug UART pads: CP7603 `DB_TXD` (ball B11), CP7604 `DB_RXD` (A12) (N).

## D-STAR DSP IC502

- **Starts from SPI** (N, D): GP26–GP21 are strapped 0 1 0 1 1 0 = SPI boot below 10 MHz with a 12 or 12.288 MHz clock (CLK_SEL is tied high through CP536). Its SPI pins go to the CPLD (`DBT_*`), not to a flash.
- Link to the main CPU: `DSP_CK/STB/SO/SI` on P2_12–P2_15 (N). Reset and handshake lines go to the CPLD.
- **Unfitted JTAG header**, 10 pads, V117.9 / H135.5: EMU0, EMU1, TRST and 3.3 V found (C); the others leave through vias, presumably TCK, TMS, TDI, TDO, GND (I).
- UART pads: CP511 RXD, CP512 TXD (N).

### The D-STAR voice codec is software (2026-12-31)

- **No codec chip**: the parts list has none (P). AMBE runs in IC502, twice (icom-emu's notes also found two copies of one library).
- **D-STAR's codebooks only** (F): in the 1.50 DSP program, the voice codebooks of D-STAR's AMBE (as published in mbelib, `ambe3600x2400`) are there with every value matching, for example 1,536 values at 0x1c490 and
  again at 0x2bfda in the unpacked part 3. DMR's codebooks (`ambe3600x2450`, AMBE+2) aren't. So the radio's codec can't decode or make DMR voice as it is.
- In 1.60 these tables aren't in the DSP program any more, nor in plain form (16-bit, 32-bit or float) in the main program. Where the codec went is open.
- IC502 also does the GMSK modem, according to icom-emu's reading of the link; the main CPU only gets headers and voice frames. The wiring fits: two serial sample links to the FPGA (N).

### Could it do DMR? Receive works on a PC

✅ **Tried on the user's own IC-9700, stock firmware, 2026-12-31.** 20 seconds of a DMR repeater, recorded from the radio's USB sound card with "USB AF/IF Output" set to IF (FM, FIL1), decode with
`tools/dmr/dmr_if.py`: 447 of 447 frame syncs in step, colour code the same in all 403 data frames, call headers readable, and speech clear: all 780 voice frames that `dmr-rx` takes from it arrive without one bit error. (The tool swapped two bits of each voice frame until 2027-01-01; the error correction hid it.) Outer deviation 1947 Hz (standard: 1944), frequency
offset 10 Hz, symbol error 13 % of what a wrong decision takes. The FIL1 filter is flat over 12 kHz ± 8.5 kHz. Left channel = MAIN, right = SUB.

So the receiver and its filter pass DMR without harm. A receive-only app for inside the radio exists, with voice, on the user's radio since 2027-01-01: [ic9700/dmr-rx](../ic9700/dmr-rx/README.md). The pieces of a whole DMR mode:

| Piece | State |
|---|---|
| 4-level FSK, 4800 symbols/s, 12.5 kHz | the radio path is wide enough for FM and DV. Own code on the main CPU or in IC502 |
| Samples for the main CPU | ✅ the 12 kHz IF arrives there all the time, on `DX_IF` (next section). No FPGA or DSP change needed for receive |
| Transmit audio from the main CPU (`DR_MOD`) | not flat: OpenHamShack measured pre-emphasis, nothing below about 100 Hz and a limiter (their radio, December 2026). They got 4-level FSK through it to a handheld with a correction filter, at about 2 % bit errors. The D-STAR input from the DSP (`DR_DVTX`) is the candidate for a clean path; not measured |
| AMBE+2 | decoding: done in `dmr-rx` with mbelib's tables and an own synthesis. Encoding: mbelib-neo has an encoder since October 2026 (GPL). Patent: expired in Europe in March 2024, in the USA listed until May 2028 |
| Speaker | ✅ on the radio: the voice player's path, `DR_PLY` (below) |
| Transmitting | desk study and PC chain: [ic9700-dmr-tx.md](ic9700-dmr-tx.md). Measured: the D-STAR input is flat but ends at 1.45 kHz, too little for DMR; in FM an app can switch the carrier with CW's fast edges (1.2 and 2.0 ms). Open: the FM sound path |

### `DX_IF`: the receiver's IF at the main CPU (firmware 1.50)

Read from the listing of E 1.50 on 2026-12-31 (J 1.50: [ic9700-firmware.md](ic9700-firmware.md#a-japanese-radio-and-other-peoples-firmware)). Icom-emu had marked it as a guess; OpenHamShack's `icom-docs` (`ic9700/signal-chain.md`) reached the same result separately and measured it on a radio.

- **Wire** (N): FPGA ball E10 → R8127 → CPU ball G19, P4_14. The pin set-up at 0x200e5a3c selects its function 6, which is `SSIRxD3` in the RZ/A1H manual ✅.
- **Transfer** ✅: DMA channel 8 (set up at 0x200e5e38) fills two buffers in turn, 0x204ac640 and 0x204ac880, 0x240 bytes each = 36 samples = 0.75 ms. Four 32-bit words per 48 kHz sample; the firmware uses the top 16 bits of the first two.
- **Always running** ✅ (code): all seven audio channels start together. Handler 0x200e721c, called from the timer interrupt (call at 0x20005cf0), marks each half as done whatever the settings are.
- **What the stock firmware does with it** ✅: only "LAN Output Select" (byte 0x20481235, CI-V `1A 05 0110`). AF = the handler of `DX_AF` (0x200e6d60) feeds the LAN sender, IF = this one does. With IF the LAN squelch setting is skipped (0x20054fc0).
- **The setting stays in the CPU** ✅ (code): it is copied to the parameter block (0x20479f1f), but no reader was found there. The USB and ACC selections are read and become bits 9 and 4 of an FPGA register for each receiver (0x200fe950, 0x200fe764). So `DX_IF` doesn't depend on the menu.
- **Content**: a real IF around 12 kHz. OpenHamShack recorded it over the LAN on their radio and decoded 4-level FSK (C4FM) without errors. Not measured on ours; our recording is the USB output, which is chosen inside the FPGA.
- **Which word is MAIN**: the first, as in the stock code ✅ (the user's radio, 2027-01-01); the second is all zeros with one band on the screen. OpenHamShack's own DMA set-up on a radio found MAIN in the second. An app must find out for itself; ours listens to both.
- `DX_FMT` (SSIF5) is no substitute: OpenHamShack measured it as cut off at about 300 Hz in FM, and `DX_REC` at about 3 kHz.

**For an app:** replace the call at 0x20005cf0 with a wrapper. It reads channel 8's status (0xe8200424: bit 6 = a half is ready, bit 7 = which one) before calling the stock handler, which clears bit 6, and copies that half into a queue for a task.
[ic9700/dmr-rx](../ic9700/dmr-rx/README.md) does this for J 1.50 and decodes DMR from our recording: ✅ in JJ1BBY's emulator (2026-12-31), 48,000 samples a second, none lost; ✅ on the user's radio (2027-01-01). The same interrupt calls the receive audio's handler (0x20005cec) just before, so the stack and the rules are those of a receive audio hook.

### `DR_PLY`: sound from the main CPU to the speaker (firmware 1.50)

How the stock firmware plays its recordings. Read from the listing of J 1.50 and watched in JJ1BBY's emulator on 2027-01-01; addresses J.

- **Wire** (N): CPU ball F22, P4_15 (set to its function 6 at 0x200e5a4c, beside `DX_IF` on P4_14) → R169 → FPGA ball J11. `DR_MOD` (ball E19, SSIF0, DMA channel 4) is the other output, for transmit audio.
- **Transfer** ✅: DMA channel 9 to SSIF3, buffers 0x204acac0 and 0x204acd00. Its handler 0x200e73e4 (called at 0x20005cf4, right after the one of `DX_IF`) takes 12 stereo samples of 16 bits, 16 kHz, from a queue every 0.75 ms and puts
  them into every third 48 kHz frame. An empty queue gives silence.
- **Queue** ✅: 13 blocks of 48 bytes at 0x204ad840, write index 0x204adab0, read index 0x204adab1. The only writer is the voice player's task (0x200f5604), which keeps at least 6 blocks in it.
- **Switch to the speaker** ✅ (code and emulator): bit 27 of FPGA word +0x684 (MAIN) and +0x6c4 (SUB), the only FPGA words that change when a recording starts. The main loop asks at 0x20054f40 whether the player is on the screen
  (0x200d8268: screens 0x70, 0x7f, 0xb3) and stores the answer in 0x20479eb4 and 0x20479ef0; 0x200fe178 makes the bit from it, except while transmitting. The squelch gates (+0x738) stay as they are, so the sound comes past the squelch (I).
- **It replaces the received sound** (the user's radio, 2027-01-01: the DMR buzz is heard only while the switch is off).

**For an app:** put blocks into the queue when it is empty and answer "yes" at 0x20054f40. [ic9700/dmr-rx](../ic9700/dmr-rx/README.md) does so; ✅ in the emulator and on the user's radio.

## Sub CPU IC311

Reads the region diodes, power amplifier temperatures, paddle and transmit lines; three lines to the FPGA; serial link to the main CPU on P5_2–P5_5, P0_5, P5_10 (N).

- **Unfitted header**, 14 pads, V39.8 / H203.5: GND, 3.3 V and SWDIO (on two pads) found (C); others leave through vias, likely SWCLK, serial lines and reset (I).
- BOOT0 is pulled down by 47 kΩ (R321) and the main CPU has no line to it (N). It ends at open jumper CP302 (V47.8 / H186.6), whose other half has no wire in the schematic (R). High at reset would start
  ST's own boot loader (from memory), so CP302 is presumably where the factory applies 3.3 V (I).
- Open jumper CP311 (V36.5 / H199.5) sits between its reset line and a header pad (C); the schematic shows the header side unconnected (R).

### Reading the J program out of the chip

J files carry no sub CPU program (all 20 local ones, 1.02 to 1.60: version field zeros, length 0; E150 is longer than J150 by exactly the 15,961 bytes of that part). So the only copy of `2.10-J00` is in the radio. **An app for it exists: [ic9700/sub-read](../ic9700/sub-read/README.md)**, tested in the emulator against the real E program; the addresses are from the E program `2.10-E00` (2027-01-01).

**On the real J radio (2027-01-01, SUB READ 0.2.0 to 0.4.0): the order `FB 02 FE` doesn't bring up a loader.** Link, reset, `FB 01 FE` and the reports work from an app ✅ (the full report carries the region diodes `E1 17 03`, `210J00` and `100J00`). Afterwards it is the ordinary *program* that listens, by its timing (I, two CHECKs with 0.4.0 alike):

| | J chip, measured (turns of about 5 µs) | E's code in the chip model at 8 instructions per µs |
|---|---|---|
| awake, then `FB 02 FE` | `0/16 5/- 0/37 2/- 0/32`, name without a pause: 1 letter | program awake: `0/16 18/- 0/15 18/- 0/23`, 1 letter |
| asleep, with or without the order | `0/18 -/0 1/- 0/18 -/0 1/-`, 1 or 2 letters | program asleep: `0/13 -/0 1/- 0/13 -/0 1/-`, 1 letter |
| E's loader, for comparison | never seen | `0/8 1/15 1/16`: ready every time, all letters |

- Asleep, the J chip ignores the order; E's code enters the loader from there too. So the J program is likely not E's (I).
- Awake, it sends no more reports after the order and the letters, though E's program would after letters alone. Which of the two silences it isn't known: a control without the order is missing.
- An earlier reading ("a loader that doesn't know the name, or gets it spoilt") is withdrawn.
- **Timing:** one turn of stock's delay 0x20063118 takes about 5 µs on the radio (0.8 in the emulator), so stock waits about 1 ms for an answer; the chip answers several times slower than the model at 48 instructions per µs.
- Other orders than `FB 01`, `FB 02` and `FC` aren't known. Trying some out on the only copy of the program would be a gamble: don't.

**Does stock firmware talk in between?** No: 0.4.0 would have noticed, in two CHECKs it never did ✅. Listing, J 1.50: only the normal driver (0x20104xxx, one caller in the main loop) and the updater's routines use `SCIF3` and the link's lines; the driver looks at the state byte 0x204b806e each round and leaves the link alone unless it is 0. One gap: it looks first and sends up to a few hundred instructions later, then sets the state to 0. Since SUB READ 0.4.0 / SUB WRITE 0.1.2 our apps wait 30 ms after taking the link, look again, and stop if the state ever changes.

**How the sub CPU is updated** ✅ (listing, and E's loader run in a Cortex-M0 simulator): the E part unpacks to a full 32 KB flash image and a 1,288-byte program for RAM. The loader sits in the first 8 KB, the program behind it from 0x08002000.
The main CPU sends `ICOM3913S`, a start value, a type byte (99 = take any version), 8 characters of version, a 16-bit length, then the RAM program, scrambled. The loader stores it from 0x20000008 on, **erases 0x08002000–0x08007fff**, and only then starts it.

- ⚠ **The regular way destroys what we want to read**: 14 pages were erased in the simulator before the RAM program's first instruction.
- **A way before the erase** ✅ in the simulator: the loader doesn't check the length, and RAM is only 4 KB. Announce 0xffff bytes, let the data run over the stack, stop sending; the loader times out and returns into our code. Worked at all 65 stack depths tried, no erase, flash unchanged. Our program there sends the whole flash and the option bytes over the same link ✅ (emulator).
  Uploads that break off never erased (1,490 tried), nor did a lost or doubled byte (400); one wrong bit did in 3 of 480, because the scrambling carries an error on through all that follows.
  Read-out protection shouldn't stop it: the chip has started from its own flash (from memory of ST's manual).
- **Open:** is the J chip's loader the same as E's? If not, the likely result is a hang until the next reset, with the program intact, because the erase comes only after a complete transfer.
- **The main CPU's side, J 1.50** ✅ (listing and emulator; E's routines are 0x10 lower): link state byte 0x204b806e, 0 = idle; any value but 0, 1 and 2 keeps stock off the link. Settings wanted 0x204b806f and as sent last 0x204b80b6, 19 bytes each, only differences are sent; the sub CPU's 52 status bytes 0x204b8082.
  The updater's routines: send a block 0x2005d928, receive a byte 0x2005dac0, pins as port or `SCIF3` 0x2005d7f8.
- **Reset `SCRES` is `P5_10`** (ball B7, N), low = reset, with a pull-up and D171 from the main reset. Stock firmware leaves the pin an input and isn't seen driving it in a start-up in the emulator ✅. An app can: pull it low for 10 ms, then make it an input again.
- **After a reset the program sleeps until it is sent `FB 01 FE`** ✅ (E program in the chip model): then it reports all 52 bytes. Before that it acknowledges frames but answers none. `FB 02 FE` starts the loader.
  ⚠ A frame that arrives 10 to 200 µs after `FB 01 FE` leaves it busy (`P0_5` low) until the next reset ✅ (E program in the chip model; none of 160 frames once its first report was ready). Our apps up to SUB READ 0.2.0 / SUB WRITE 0.1.0 could run into that when they gave the link back.
- **Over the header (SWD):** needs the radio opened, GND, SWDIO, SWCLK (pin 37, its pad not found yet) and reset. Works at once if read-out protection is off. ⚠ If it is on, **never let the tool "unlock" it: that erases the chip.** Read the option bytes first, nothing else.
- Scripts: `scratch/ic9700-sub/` (not in git).

### If the program in the chip is wiped

Checked 2027-01-01 with E's loader and RAM program in the chip model and the J 1.50 main program in the emulator. All of it assumes that J's loader is E's.

- **The main CPU can fill it again, as long as the loader is there** ✅. At every start the loader looks at the last word of flash (0x08007ffc); blank = it stays and waits for `ICOM3913S`. The program area was wiped and filled again over the link: flash as wanted, sum right, the program runs and reports.
  That word is written last, so an unfinished fill counts as blank too: 34 fills broken off at random places, all 34 chips came back after another start, loader never changed.
- **The radio still starts** with a wiped sub CPU ✅ (emulator): it shows the message that the sub CPU's version differs and the update should be done again, the program from the card runs and its apps open. J files have no sub CPU part, so stock can't repair it; **an app can: [ic9700/sub-write](../ic9700/sub-write/README.md)** ✅ (emulator; on the radio only its CHECK, on a healthy chip).
- **The loader itself can be erased** ✅: record type 8 of the RAM program compares the first 8 KB with what is sent and **erases all of it if one byte differs**. Icom's updater always sends these records, and then writes the loader from the file (J 1.50, 0x2005e3a8–0x2005e594). A break in between leaves a chip without a loader.
  So a restore tool must never send type 8, and an E file forced onto a J radio would also replace its loader if it is another one.
- **Without a loader the main CPU can do nothing**: it has only the serial link and the reset line, not BOOT0 or SWD (N). Then the radio has to be opened: SWD, or ST's boot loader in ROM with CP302 closed to 3.3 V. Its serial port is on PA14/PA15 (from memory), which are the nets `SWCLK/STTXD` and `STRXD` (N); this fits CP302 being the factory's way in (I).
- One wrong bit on the way never touched the loader ✅: 535 tries in the RAM program, 46 in the first pages. In a page the scrambling carries the error on to the record's end mark, so the record never counts.
- Wiped or not, as the app tells them apart ✅: after a reset and `FB 01 FE` a program that runs reports; the loader of a wiped chip says nothing, but answers `ICOM3913S` without `FB 02 FE` before it.
- Order of the fill: loader dialogue and RAM program as above (this erases 0x08002000–0x08007fff), then records type 0 (address, 256 bytes) from 0x08002000 up, then type 1 (16-bit sum of all 32 KB, so it also tells whether the loader is E's).

**What other projects have about it** (read 2027-01-01): OpenHamShack's icom-docs has the most: the same E part in every file and none in J, the loader's dialogue, `SCRES`, the link's timing, and that there is no command to read the chip. Its hypervisor runs the real E program in a model of the chip, which our test uses. It doesn't mention the erase before the RAM program starts, nor a way around it.
JJ1BBY's emulator runs the IC-705's real sub CPU program, for the IC-9700 only a model inferred from the main program. open705 has its own sub CPU program for the IC-705. No copy of the J program was found anywhere, two web searches included.

### J against E

Compared 2027-01-01, and again word by word 2027-01-02 (main programs J 1.50 and E 1.50, branches and pointers followed to their targets).

- **One sub CPU program for all E versions** ✅: flash image and RAM program are the same bytes in all 19 E files, 1.05 to 1.60. Every J main program from 1.02 to 1.60 asks for `2.10-J00`, so Icom presumably never changed the J one either (I).
- **The code that talks to it is the same in J and E** ✅ (1.50): normal driver (1,084 words), updater (2,156) and the caller in the main loop (55) have no difference but moved addresses. That shows only that both speak the same protocol. J still contains the whole updater, though no J file gives it anything to send, so nothing shows that J's sub CPU ever answers it.
- **Three differences in what is done with the answers** ✅ (every use of the received data listed in both, also by base address plus offset; addresses calculated at run time would be missed):
  - the version text expected at switch-on (`2.10-J00` / `2.10-E00`);
  - the region diodes: E uses the four band-plan bits, J skips them;
  - **J takes band edges from the sub CPU** (missed until 2027-01-02): bytes 17–40 of the report (counted from 0, `FC` included) are three pairs of 32-bit frequencies. The real J chip sends 144–146, 430–440 and 1260–1300 MHz. J's 0x20084698 builds a list only from these, its own table there is empty; E has seven tables of its own, one per region, and ignores the bytes. E's tables look like the transmit bands (Italy: 430–434, 435–438, 1240–1245, 1270–1298), so J's are too (I). In all 20 J main programs, in none of the 19 E ones.
- **In the E sub CPU program** the version texts go only into the reports (three references); the only comparisons with a region letter are in the loader's version reader, which takes `A`, `E` and `J` alike. So loader and protocol were written for all regions.
- **The J sub CPU program is another build, not E's with another text** ✅: E's program fills those 24 bytes with zeros in fixed code (0x08004088). The same three pairs lie unused in its flash (0x08005320), so both come from one source (I). How far the rest differs, loader included, only reading the chip can show; the tries on the radio (above) speak against E's way into the loader.
- ⚠ **So an E image with the text changed to `2.10-J00` is no full replacement**: J's main program would accept it, but get no band edges and probably not transmit (I). It would also have to send the table at 0x08005320. (The version text it reports is the one at 0x08005360; the one at 0x08005378 isn't reported ✅.)

## Region diodes

Eight row lines `IMS0`–`IMS7` (PB8–PB15) and three column lines `IMR0`–`IMR2` (PC13–PC15, pulled down by R317–R319), diodes L1SS400 (N). At V34–56 / H208–211 (R).
Fitted per version (P). The manual covers USA, EUR, ITA, TPE, KOR and EXP; **the Japanese version is not in it**.

| Row | Fitted in all | Only in some |
|---|---|---|
| 0 | D311, D312, D313 | |
| 1 | D315 | D314: EXP. D316: KOR |
| 2 | D318 | D317: ITA, TPE, KOR |
| 3 | | D320: EUR, TPE, KOR. D321: EUR, ITA |
| 4 | D324 | D323: USA, KOR |
| 5 | D326 | |
| 6 | D329 | D330: EUR, ITA |
| 7 | D332 | |

D319 and D322 are drawn but in no version's parts list; D333 and D334 are only in the board drawing's legend.
**Diode to bit** ✅ (2026-12-31): the sub CPU sends three bytes, one per return line `IMR0`–`IMR2`, bit n = row `IMS`n. The schematic's nets, the plan code in E 1.50 (0x20084530) and the parts list fit together for all six versions; OpenHamShack's emulator uses the same European value.

| Version | Bytes | Plan in E firmware (MHz: [ic9700-firmware.md](ic9700-firmware.md#j-against-e)) |
|---|---|---|
| USA | F1 17 01 | 1 |
| EUR | E9 5F 01 | 2 |
| ITA | E5 5F 01 | 3 |
| TPE | ED 17 01 | 5 |
| KOR | FD 17 03 | 6 |
| EXP | E3 17 01 | 7 |
| Japan ✅ (read from the user's radio, J 1.50, 2026-12-31) | E1 17 03: the nine common diodes and D316 | 0 |

The plan comes from D314, D317, D320 and D323 (weights 8, 4, 2, 1; map at 0x20308728). D316 (Japan and Korea) picks item 57 instead of 56 for the Auto Repeater setting (0x20087f80 and around) and other defaults (0x2000ac88) ✅ (code). Without D326 the transmit segments, without D332 the default band edges become 144–148, 430–450, 1240–1300.

**Reading them without opening the radio:** CI-V `1A D5` returns the three bytes, in E and J firmware (0x2001b7cc, J 0x2001b824) ✅ (code). `python3 tools/ic9700_region.py --port /dev/ttyUSB0` asks and decodes; ✅ on a radio. If only the request comes back, the radio has another CI-V address: `--address 00` (needs CI-V Transceive ON). ⚠ `1A D0` is an all reset without a question.

Other region differences (P): EUR and ITA have 22 Ω parts R306–R309 and R8140–R8144, extra shielding, and front panel (B) instead of (A).

## Radio path and interfaces

| Ref | Part | Role |
|---|---|---|
| IC7501 | LTC2156-14 | receive ADC (P) |
| IC7201 | DAC3482 | transmit DAC (P) |
| IC8701 | AD9518-1 | clock distribution (P) |
| IC2101 | PCM1802 | audio ADC (P) |
| IC1601 | TUSB2046 | USB hub (N) |
| IC1551, IC1571 | CP2102N | USB serial ports, behind the hub (N) |
| IC1532 | PCM2901 | USB sound (N) |
| IC3151, IC3351 | PGA-103+ | preamplifiers (P) |
| IC3031 | BGA616 | gain block (P) |
| IC3101, 3111, 3121, 3181, 3182, 3381, 3382 | NJG1801 | RF switches (P) |
| IC3061 | NJG1650 | RF switch (P) |

## How good is the netlist

| Board | Copper areas that agree | that join different nets |
|---|---|---|
| Main | 782 | 10 |
| PA-A | 101 | 3 |
| PA-B | 132 | 0 |
| PA-C | 172 | 2 |
| Display | 49 | 1 |

- Of the main board's ten, some are grounds joined by copper and FPGA balls on ground copper, some probably parts the tool turned the wrong way. Not all are explained.
- Boards are joined through the cables; wire names match at both ends almost everywhere. Coax wires have no names to compare.
- **Icom left parts of the schematic blank**: the receive ADC, the clock chip and some of the RF path. 249 parts-list entries are on no sheet, so nothing about their wiring is known from here.
- Not read by the tool: D2202, D2222, D2591, crystals X101, X1531, X1611, X1901 (values from the parts list or the page), CP8661, CP8662.

## Open

- The three unfitted headers: pads that go through vias need a meter.
- J101 and IC181 access on a real radio.
- Region bits: diode to firmware value.

## Corrected here

An earlier version (2026-08-27, from the parts list alone, kept in [ic9700-hardware-history.md](ic9700-hardware-history.md)) called IC301 a MachXO2, gave IC502 the radio's main signal processing,
and had no role for IC301, IC311 and IC331.
