# FPGA (IC1351, EP4CE55F23I7N) pins and the RF converters

What a custom bitstream would have to connect to. Made 2026-12-30 with `tools/schematic/` from the schematic PDF and the board
drawings in the service manual (outer copper layers). ✅ = traced on the copper or in both sources, 🟢 = schematic only.
Not measured on a radio. What each signal is for, and what drives it: [[digital-interfaces]].

The schematic shows the receive ADC as an empty box and leaves its lines and the transmit DAC's lines unnamed; the parts list
calls IC1261 and IC1301 just "RF ADC". The copper shows the rest.

I/O supply: banks 4 and 5 are at 2.5 V (LVDS inputs), all others at 3.3 V 🟢.

## Receive ADC (IC1301)

Fits the pinout of an **LTC2208-14** (64 pins) pin for pin (14 bits, up to 130 MS/s): supplies, grounds, the
unused pins 21–24, input, clock and all control pins 🟢. The marking hasn't been read: the chip has a heat sink on it (user's
report), which suits this ADC (about 1.3–1.5 W typical in the datasheet). IC1261 is not a second ADC but the
driver in front of it: its output goes through R1275/R1276 and R1291/R1292 to the ADC's inputs.

Pinout from the [LTC2208-14 datasheet](https://www.analog.com/en/products/ltc2208-14).

LVDS pairs, "+" on the ball's p side, each with 100 Ω across it at the FPGA ✅:

| Signal | − / + | R | Signal | − / + | R |
|---|---|---|---|---|---|
| D0 | M20 / M19 | R1358 | D8 | Y22 / Y21 | R1380 |
| D1 | M22 / M21 | R1357 | D9 | AB20 / AA20 | R1381 |
| D2 | N22 / N21 | R1356 | D10 | AB17 / AA17 | R1382 |
| D3 | P22 / P21 | R1355 | D11 | AB16 / AA16 | R1383 |
| D4 | R22 / R21 | R1354 | D12 | AB15 / AA15 | R1384 |
| D5 | U22 / U21 | R1353 | D13 | AB14 / AA14 | R1385 |
| D6 | V22 / V21 | R1352 | OF (overflow) | AB13 / AA13 | R1386 |
| D7 | W22 / W21 | R1351 | CLKOUT | T22 / T21 (DIFFCLK_3) | R1359 |

Control pins:

| ADC pin | Goes to | Meaning (datasheet) |
|---|---|---|
| LVDS, MODE, RAND | R1302, R1303, R1304 (10 kΩ) to its supply ✅ | standard LVDS; two's complement, clock duty-cycle stabiliser off; **output randomiser on: D1–D13 arrive XORed with D0**, the FPGA must undo it |
| SENSE | R1314 to its supply ✅ | internal reference |
| SHDN | R1313 to ground ✅ | always on |
| **DITH** | R1321 to FPGA **AA5** ✅ | internal dither, switched by the FPGA |
| **PGA** | R1308 to FPGA **AA7** ✅ | input range 2.25 or 1.5 Vpp, switched by the FPGA |

## Transmit DAC (IC1331, ISL5857, 12 bits) ✅

| D11 (MSB) | D10 | D9 | D8 | D7 | D6 | D5 | D4 | D3 | D2 | D1 | D0 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| B22 | B21 | C22 | C21 | D22 | D21 | E22 | E21 | F22 | F21 | H22 | H21 |

## Clocks

- In: 41.344 MHz oscillator X1201 → IC1211 → IC1212 (LVDS) → AB12 / AA12, with 100 Ω R1371 across ✅.
- Out: `DACLK` from **A20 (PLL2_CLKOUTn)** → buffer IC1221 → the DAC's clock pin ✅ and, through LVDS driver IC1315 (not in the schematic), the ADC's
  clock input ✅. The block diagram gives 124.032 MHz there, 3 × 41.344. **So the FPGA makes the sample clock of both converters**: with an unconfigured
  FPGA neither runs, and a custom bitstream has to make it, with low jitter.
- Back: the ADC's CLKOUT on T22 / T21 clocks the data in.

## Other pins

| Ball | Signal | | Ball | Signal |
|---|---|---|---|---|
| AB12 / AA12 (DIFFCLK_7) | 41.344 MHz in (`CLK41M_N/_P`) | | K2, K1, K5, K6, M18 | configuration from the DSP: SPCK, SPDO, CFG (nCONFIG), STAT, DONE 🟢 |
| **AA8** | `FTXS` through R1387 ✅ | | G1, F1, E1, C1 | CPU RSPI2: SCPCK (P8_3), SCPSS (P8_4), SCPR (P8_5), SCPX (P8_6) ✅ |
| **AB8** | `FRXS` through R1388 ✅ | | Y1, AA1 | DSPCK (P8_0), DSPR (P8_1), listening on the CPU↔DSP link ✅ |
| A18 | MCLK (audio) ✅ | | W1 | FPDX (P8_11) ✅ |
| A19, A16 | BCLK through R1366, FRM through R1367 ✅ | | U1, V1 | FPSX (P8_14), FPSR (P8_15) ✅ |
| B2, B1 | DCCLK, /DCCLK to the switching regulators ✅ | | H2, D2, F2, E2 | SRAM IC1401: FFCLK, FFCS, FFDI, FFDO 🟢 |
| A7, A9, A8 | DFX_AGC, DFR_MOD, DFX_DET 🟢 | | A14, A15 | FPR_MOD, FPX_DET 🟢 |
| A3, A4 | `/CAL` and `FPRES` (reset), from the DSP 🟢 | | D13 | RSSI from the DSP's pin 122, which its code never reads 🟢 |
| A13 | `/FPCAL` to FSYNC of the microphone ADC IC1001 🟢 | | **B19** | `FPX_AGC` to the AGC DAC IC971 🟢 |
| L1, L2, L4, L5 | JTAG: TMS, TCK, TDO, TDI, to the unfitted J1411 ✅ | | H1, J1 | spare, to J1411 ✅ |

FTXS and FRXS (MAIN-5) arrive at two arrows without a name on MAIN-6; each switches 8 V for the T/R diodes on the main board. AB10 (to MAIN-5) would switch an unfitted network at the ADC input: [[unpopulated-parts]].
No connected ball is left without a known destination.

## Where the schematic is wrong or silent

- **FPDX and RTD are drawn as one net** (MAIN-2: one pull-down resistor line has dots on both). On the copper they are apart: RTD is CPU pin 51 with
  pull-up R504, FPDX is CPU pin 57 to FPGA W1. Inner layers can't be seen, but one net would have a pull-up and a pull-down, so it's almost
  certainly a drawing mistake 🟢.
- **J1 pin 24 is marked NC but isn't**: it goes through EP19 to CPU pin 30 (P7_10), with C19 and pull-down R305 ✅. It's an abandoned
  line to the antenna relay driver on the PA unit: [[ic7300-signal-chain]], "T/R relay".
- The diode matrix is left out: [[diode-matrix]].

## How sure is the tracing

`tools/schematic/crosscheck.py` compares every copper area of the main board with the netlist made from the schematic: 934 two-pin parts and the pins of FPGA,
CPU and ADC; 423 areas with two or more parts agree, 5 don't. Three of the five are the omissions above (P7_10, FTXS, FRXS), one is a closed solder jumper (CP151),
and one is ground, which the drawing shows touching four signals at the CI-V and microphone connectors and the filtered 3.3 V at J21: not explained, and impossible
in a working radio, so don't trust the tracing there.

The schematic PDF and the schematic pages in the service manual are the same drawing: all text on all 12 sheets is equal except titles and the manual's coloured signal paths.
