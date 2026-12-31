# CPU, DSP and FPGA: every signal between them, and what an open replacement needs

Made 2026-12-31 from the joined netlist (`tools/schematic/netlist.py trace`), TI's pin and pin-mux tables (datasheet SPRS377, manual SPRUH91D),
the CPU and DSP code, the DSP simulator and the emulator. ✅ = two independent sources or a live run agree, 🟢 = one source, unambiguous,
🟡 = inferred. **Nothing here was measured on a radio.** Ball-by-ball FPGA list: [fpga-pins.md](fpga-pins.md). Command words:
[dsp-protocol.md](dsp-protocol.md). DSP code: [dsp-firmware.md](dsp-firmware.md). Scope link: [fpga-link.md](fpga-link.md).

## In short

- **The FPGA hears every command word the CPU sends to the DSP** ✅. It sits on the same clock and data line, and the CPU gives both chips their
  frame pulse in one register write. That is how it learns frequency, mode and transmit state.
- Some fields are **only** for the FPGA: the DSP ignores them ✅ (table below).
- The CPU never asks the FPGA for an answer on that link, though the wiring and the driver allow it ✅.
- The FPGA makes all audio and converter clocks. The DSP loads it, releases it from reset, and can't work without its clocks.
- Both chips have a JTAG port on an unfitted connector: J902 (DSP), J1411 (FPGA) ✅ copper.

## The command link

| Net | CPU | DSP | FPGA | Meaning |
|---|---|---|---|---|
| `DSPCK` | P8_0 | 162 + 165 (ACLKX1, ACLKR1) | Y1 | clock, from the CPU |
| `DSPR` | P8_1 | 175 (AXR1[2]) | AA1 | command words, CPU → DSP **and** FPGA |
| `DCSR` | P8_13 | 166 (AFSR1) | – | frame pulse: "DSP, a command follows" |
| `FPSR` | P8_15 | – | V1 | frame pulse: "FPGA, a command follows" |
| `DSPX` | P8_2 | 176 (AXR1[1]) | – | answers, DSP → CPU |
| `DCSX` | P8_12 | 163 (AFSX1) | – | frame pulse: "DSP, answer now" |
| `FPDX` | P8_11 | – | W1 | answers, FPGA → CPU (never used) |
| `FPSX` | P8_14 | – | U1 | frame pulse: "FPGA, answer now" (never used) |

**Framing** ✅ (CPU code 0x200b2440 and 0x200b0cd4, live in the emulator). The driver takes DSPCK away from the serial port, clocks it by hand
through the port 8 set/clear register (PSR8, 0xFCFE3120), and gives it back:

1. three clock pulses with all frame lines low;
2. clock low and frame line(s) high in the same write, clock high, frame line(s) low;
3. 32 bits, most significant first, from SCIF5 in clocked mode (SCSMR 0x80, SCBRR 7: P1 clock / 32).

Step 2 is `a001a000` for a command (DCSR + FPSR) and `10011000` for a read (DCSX). A read from the FPGA would be `40014000` (FPSX) with
P8_11 as the input; that is what the driver's argument selects, and every caller passes 0. In a 22 s emulator run all 47 commands pulsed DCSR and FPSR
together, and all 18,557 reads pulsed DCSX.

The transmit routine also takes an argument, and only the two frequency words at power-up (0x200b5b24, 0x200b5b40) pass 1 instead of 0. The routine
overwrites it at once, so it has no effect. It looks like a left-over from separate addressing.

### Who uses what

Checked by reading which bits the DSP code uses, and by flipping them in the simulator: same input, all eight output lanes and all answer slots
compared bit for bit.

| Field | DSP | So the FPGA |
|---|---|---|
| `10` frequency (two words) | receive: no effect at all ✅. Transmit: only the gain step on 6 m ✅ | tunes from it 🟢: no other line carries the frequency |
| `01` bit 8, **IP+** | ignored ✅ | drives the ADC's dither pin (DITH, AA5) 🟡. Icom's IP+ means better intermodulation, which is what ADC dither gives |
| `01` bit 5, calibration marker | ignored ✅ | makes the marker signal 🟢 |
| `00` bit 9, one-shot | ignored ✅ | purpose unknown. Sent once at power-on and on two screen events; the CPU clears it after sending |
| `01` bits 15–10 | ignored ✅ | always 0 |
| `00` bits 23, 22 (transmit, receive), 4 and 16 (key) | used | probably also used: T/R switches, and the CW carrier, which the DSP leaves to the FPGA 🟡 |
| `22` mode | used | must know FM and CW 🟡 |

Attenuator and preamp are not on this link: the RF unit's shift registers get them directly from the CPU.

## All DSP pins in use

Function = what the pin multiplexer is set to (0x11815c04, checked against TI's tables). All pins not listed are unconnected, power or ground.

| Pin | Function | Net → other end | Used for |
|---|---|---|---|
| 111 | AXR0[0] out | `DFX_AGC` → FPGA A7 | L ACC/USB audio, R AGC word, low byte = attenuation |
| 113 | AXR0[2] out | `DFX_DET` → FPGA A8 | L transmit IF, R speaker |
| 115 | AXR0[3] in | `DFR_MOD` ← FPGA A9 | L receive IF, low byte = FPGA status; R microphone |
| 116, 118 | AXR0[4], [6] out | `DX_REC`, `DX_FMT` → CPU P2_10, P3_6 | audio for recorder, tuning scope, CTCSS |
| 117, 120 | AXR0[5], [7] in | `DR_AF`, `DR_RSV` ← CPU P2_11, P3_7 | playback; reserve |
| 126, 127 | ACLKX0, AFSX0 in | `BCLK`, `FRM` ← FPGA A19, A16 | audio clocks, also to CPU and converters |
| 162, 165, 163, 166, 175, 176 | McASP1 | command link, above | |
| 11, 17, 18, 9 | SPI0 | `SPCK`, `SPDO`, `SPDI`, `SPCS` – flash IC902; clock and data also FPGA K2, K1 | boot, flash, FPGA loading |
| 2 | GP5[8] out | `CFG` → FPGA nCONFIG | start of loading |
| 3 | GP5[9] in | `STAT` ← FPGA nSTATUS | |
| 13 | GP5[5] in | `DONE` ← FPGA CONF_DONE | |
| **4** | **GP5[10] out** | **`FPRES` → FPGA A4** ✅ | the FPGA's reset: low from pin setup until loading is over |
| **106** | **GP7[0] out** | **`/CAL` → FPGA A3** ✅ | low from power-up, high after 80 × 96 blocks = 0.64 s of audio ✅ simulator, never low again |
| 122 | GP3[9] in | `RSSI` – FPGA D13 | never read ✅ |
| 98 | GP7[6] out | `HSK1` → CPU P8_9 | DSP ready / flash busy |
| 100 | GP7[5] out | `HSK0` → CPU P8_8 | never changed, stays low ✅ |
| 97 | GP7[7] out | `RTD` → CPU P8_7 | RTTY mark/space bit |
| 96 | GP7[8] in | `FRWT` ← CPU P8_10 | allows flash writing |
| 129 | GP2[14] in | strap, other end not in the netlist | clock choice; must be low ([dsp-firmware.md](dsp-firmware.md)) |
| 146 | RESET | `DRESD` ← CPU P2_6 | also write-protects the flash |
| 143, 145 | crystal | X901, 12.288 MHz | |
| 150, 152, 153, 155, 156 | JTAG | J902, not fitted | |

## FPGA signals by job

| Job | Signals |
|---|---|
| Sample clocks | 41.344 MHz in (AB12/AA12); `DACLK` 124.032 MHz out (A20) to both converters; ADC data clock back in (T22/T21) |
| Receive | ADC D0–D13 and overflow (LVDS); out: `DITH` AA5, `PGA` AA7 |
| Transmit | DAC D0–D11 |
| T/R switching | `FTXS` AA8 and `FRXS` AB8: each switches 8 V on through two transistors (Q1234/Q1235, Q1231/Q1232). `FRXS` feeds the diode D1231, which joins the coax from the RF unit (J1231) to the receive input 🟢. **Receive and transmit share that coax**, so the FPGA's outputs and the CPU's own `TXS` must agree |
| Audio | out: `MCLK` A18, `BCLK` A19, `FRM` A16; `FPX_DET` A15 → DAC IC991, `FPX_AGC` B19 → DAC IC971, `FPR_MOD` A14 ← microphone ADC IC1001 |
| Microphone ADC gate | `/FPCAL` A13 → FSYNC (pin 9) of IC1001. In slave mode that pin is an input that must be high while data is read (PCM1802 datasheet, figure 23) 🟢. With `/CAL` low for the first 0.64 s, the FPGA probably just passes `/CAL` through and keeps the microphone silent until its ADC has settled 🟡 |
| Scope | SPI from the CPU: G1, F1, E1, C1 |
| Own memory | IC1401 (23LC1024, 1 Mbit serial SRAM): H2, D2, F2, E2 |
| Power supplies | `DCCLK` B2, `/DCCLK` B1 |
| JTAG, spare | L1 TMS, L2 TCK, L4 TDO, L5 TDI, and H1, J1: to the unfitted J1411 |
| Unused or unknown | `RSSI` D13 (the DSP doesn't read it), AB10 (unfitted network), `FPDX`/`FPSX` (never asked) |

**Overflow warning** ✅ from the DSP to the screen, 🟢 the FPGA's part: ADC overflow pin → FPGA AB13/AA13 → low byte of the receive lane, entry 15 bit 0 → the DSP
holds it for seven blocks → answer word C1 bit 31 → CPU 0x203df1ce → red **OVF** on the main screen (seen in the emulator with the bit set).

### Clock arithmetic

- 124.032 MHz / 96 kHz = **1292 exactly** (4 × 17 × 19). So the receive IF can be made by whole-number decimation, and all audio clocks can be locked to the
  sample clock.
- BCLK = 64 × 96 kHz = 6.144 MHz. MCLK must be 256, 384 or 512 × 96 kHz = 24.576, 36.864 or 49.152 MHz and locked to FRM (PCM1802 slave mode at 96 kHz); which
  one Icom uses isn't known. The converters' format pins are all set to I2S.
- 6.144 and 24.576 MHz are 48/323 and 192/323 of 41.344 MHz. 323 = 17 × 19, so one PLL can't do it with a legal phase detector frequency (5 MHz minimum,
  from memory: check the handbook). Dividing 124.032 MHz by 17 first (7.296 MHz) and using a second PLL would.

## Start-up order

1. CPU sets port 8 and holds the DSP in reset (`DRESD`), then releases it.
2. DSP boots from IC902, sets pins and PLL. `/CAL`, `HSK1`, `FPRES` low.
3. DSP pulses `CFG`, sends the bitstream, waits for `DONE`, raises `FPRES`.
4. FPGA starts `BCLK`, `FRM`, `MCLK` and the sample clock. The DSP's audio port waits for these, without a time limit in the stock code.
5. After three audio blocks `HSK1` goes high. The CPU sends version queries and the whole command set, which the FPGA hears too.
6. After 0.64 s `/CAL` goes high: microphone on.

An FPGA that is reloaded later (JTAG) has missed step 5, so it needs the settings again: a restart of the CPU's command set, or own code.

## How far to a completely open stack

| Part | Known | Missing |
|---|---|---|
| CPU firmware | SDK, loader and drivers run next to the stock firmware; all links to DSP and FPGA are described | a replacement for the radio's own functions: sequencing, protection, calibration use. Large, but nothing hidden |
| DSP firmware | all code mapped, all pins, all words; own C code runs in the simulator; free compilers exist | own signal processing. **Closest to done** |
| FPGA | where every pin goes, clocks, all inputs with their format, most outputs | see below. The stock design stays closed; an own one must be written from this description |

**What an FPGA design still needs to know**, and what would answer it:

| Question | How |
|---|---|
| Scale of the receive IF (ADC level → 24-bit value), sign, filter width | measure on a radio: signal generator, DSP level reading |
| AGC word: from the DSP's lane to the DAC, unchanged? | logic analyser on `DFX_AGC` and `FPX_AGC` (both 96 kHz I2S, outer pads at R925 and R971) |
| Speaker and ACC audio: how the lanes are regrouped | same, `DFX_DET` and `FPX_DET` |
| Status table in the low byte: entries besides version (0–6) and overflow (15) | log `DFR_MOD` |
| When `FTXS`/`FRXS` switch against word `00` bits 23/22/4 | log with `DSPR`, `FPSR`; **before any transmit test** |
| What sets `PGA`, and does IP+ drive `DITH` | meter on R1308 and R1321 while switching IP+ |
| `MCLK` and `DCCLK` frequency | counter at R971 and R221. `DCCLK` matters for reception: on the IC-705 a still sync line cost 30 dB of SINAD |
| Scope: window, averaging, scale | known level at the antenna, sweep data from CI-V |
| IC1401: what is stored | log at its pins; it may not be needed |
| `00` bit 9 | compare the RF output and scope with and without it |

**Order that keeps the risk low**

1. On a table: write the FPGA design against test benches. The stock DSP code (`tools/dsp/c6xsim`) can be the other end for all DSP lanes, the emulator for the CPU links.
2. On the radio, listen only: take the measurements above with stock firmware.
3. Own DSP code in RAM, over the command link or J902, with the stock FPGA.
4. First a bitstream that only listens and counts edges on every ball, then the own design, both through **J1411's JTAG** (needs the unfitted parts or wires to L1, L2, L4, L5). It is lost at power-off, so the stock one comes back by itself. Clocks first,
   then receive, then scope.
5. Transmit last, into a dummy load at low power, after the T/R timing is known.
6. Only then anything in flash, with the safe start-up from [dsp-firmware.md](dsp-firmware.md) in place.

**It has been done on the IC-705**: open705 has own code in the FPGA and every processor, on real radios. What went wrong there and what that means here: [related-projects.md](related-projects.md).

**Tools** (from memory, not tried): the FPGA family is supported by Intel's free but closed Quartus Lite, and there is no open-source flow for it, so the design's source can be
open but not the tool chain. For the DSP, GCC has a C6000 port besides TI's free compiler.

## Network connection: what the CPU pins allow (2026-12-31)

From the netlist, the board copper and the CPU manual (R01UH0403 Rev. 7.00). Nothing tried on a board.

- **Ethernet PHY: no.** The CPU has MII only, no RMII. Every pin that can be `ET_TXCLK` is in use: `P2_0` (`MDAT`), `P3_0` (LCD clock), `P7_1` (`TSTB1`, tuner). The rest of the three groups
  is taken too: P2 receiver/transmitter control and audio, P3 display and audio, P7 tuner and CI-V.
- **USB host: fine rework.** Both ports are wired as the manual says for unused ones: `DM1`, `DP1`, `VBUS1` = pins 89, 90, 91 and `DM0`, `DP0`, `VBUS0` = 96, 97, 98 on ground, `REFRIN` (101) through R314 to 3.3 V.
  ✅ copper: pins 88–91 are joined by a thin bar about 0.2 mm inside the edge of the chip body, 95–102 by a wide area. So lift legs 89–91 (0.4 mm pitch), move R314 to ground (5.6 kΩ, 1 %) and
  give `VBUS1` 5 V, which host mode needs. Clock (X301, 48 MHz) and supplies are there.
- **SPI on the diode matrix: ordinary soldering** 🟡. `P5_0`–`P5_3` = columns 8–5 are also `RSPCK3`, `SSL30`, `MOSI3`, `MISO3` (RSPI channel 3), and `P5_6` (column 2) is `IRQ6`. Pads: D401–403, D404–406, D407–409, D410/411,
  on the top side 11–16 mm from the CPU. The module (e.g. W5500) must be held in reset during the diode scan at start-up, with a series resistor in MISO. Supply current of the 3.3 V rail isn't checked.
- **SPI in the SD slot: no soldering** 🟡. `P4_11`, `P4_12`, `P4_13` are also `SCK1`, `TxD1`, `RxD1` (SCIF1, clock synchronous, least significant bit first), `P4_10` is `IRQ2`. No SD card meanwhile, and no USB CI-V, which
  uses SCIF1 too; driving the pins in software avoids that but is slow.
- The free hub port on J1411 belongs to the PC's side; the radio can't be host there.

## Free pins when the diodes aren't needed (2026-12-31)

With fully own firmware the region setup can sit in the firmware or in the EEPROM, so the diode matrix can go. That gives 11 CPU pins, all at 3.3 V. The netlist shows nothing on them
but the diodes, and the 47 kΩ array R401 to ground on the rows ✅. Alternate functions from the CPU manual (table of the 256-pin package) ✅; not tried on a board.

| Pins (CPU leg) | Matrix line | Could be |
|---|---|---|
| `P5_0` (224), `P5_1` (226) | columns 8, 7 | SPI clock and select (RSPI 3), or UART 4 TX/RX, or timer |
| `P5_2` (227), `P5_3` (229) | columns 6, 5 | SPI MOSI and MISO, or timer; `P5_3` also UART 3 TX |
| `P5_4` (230) | column 4 | UART 3 RX, or timer |
| `P5_5` (232) | column 3 | timer (PWM), `AUDIO_XOUT` |
| `P5_6` (233), `P5_7` (235) | columns 2, 1 | **S/PDIF in and out**, or UART 6 TX/RX; `P5_6` also `IRQ6`, `P5_7` also timer |
| `P5_8` (240) | bottom row | `IRQ0` |
| `P5_9` (241), `P5_10` (242) | middle, top row | **CAN 1** RX/TX, or `IRQ2` on `P5_9` |

These fit together at the same time: SPI on `P5_0`–`P5_3` with `IRQ0` on `P5_8` and a reset line on `P5_4` (for example an Ethernet chip), S/PDIF or a UART on `P5_6`/`P5_7`, CAN or two
plain lines on `P5_9`/`P5_10`, and one PWM output on `P5_5`. CAN needs a transceiver, S/PDIF an optical part or a level converter. The LVDS display outputs on `P5_0`–`P5_7` aren't usable: their
reference pin `LVDSREFRIN` (222) isn't connected.

- The diode pads are the soldering points. All fitted diodes must come out: one left in joins a column to a row.
- **Icom's own firmware must not run on a radio like that.** With an empty matrix it doesn't receive or transmit above 30 MHz, transmits anywhere from 1.6 to 30 MHz, not only in the amateur
  bands, and erases all settings at the first start ([diode-matrix.md](diode-matrix.md)). It also drives the eight columns at every start.
- **A smaller step, done** (2026-12-31, emulator only): `sdk/loader/build.py --diodes` puts a fixed value in place of the scan (0x2003BB88) and leaves all 11 pins as inputs, with Icom's firmware
  otherwise unchanged ([sdk/loader/README.md](../sdk/loader/README.md)).
