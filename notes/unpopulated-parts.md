# Empty part positions on the main board

Found by listing pads on the top-side board drawing that no part outline covers, and following their copper on the outer layers (2026-12-31).
None of this is in the schematic. What connects to what is read from copper (✅); purposes are inferred from pinouts (🟢/🟡). Nothing was
measured on a radio. The PA unit has one too, for `P7_10`: [[ic7300-signal-chain]], "T/R relay".

## J902: JTAG of the DSP

10 pads (2 × 5) above the DSP (IC901), next to X901. Pads counted as in the drawing, left to right:

| Row | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| upper | empty pull-up to 3.3 V | **TRST** (150) | **TDI** (153) | **TCK** (155) | empty pull-up to 3.3 V |
| lower | not followed (no outer copper) | **TMS** (152) | **TDO** (156) | 3.3 V through an empty 0402 | GND |

DSP pin numbers in brackets, ✅ for all five against TI's datasheet, counted along the pin row from RESET (146) and the crystal (143, 145). The two
pulled-up pads would be EMU0/EMU1 of the debug probe, which this package doesn't bring out 🟢. TCK has an empty 0402 to ground as well.
**Use**: loading and debugging DSP code without writing the DSP's flash, and a way back from a bad flash. Whether JTAG is usable on
this board is untested.

## J1411: expansion or development connector at the FPGA

14 pads (2 × 7) between J1 and J21, all accounted for:

| Pads | Signal |
|---|---|
| 2 | USB D−/D+ of **port 3 of the USB hub** IC621 (pins 19, 20; the schematic says not connected) ✅ |
| 4 | `SCPCK`, `SCPSS`, `SCPR`, `SCPX`: the SPI link between CPU and FPGA ✅ |
| 2 | FPGA H1 and J1, each through an empty 0402 series position ✅ |
| 3 | to FPGA L5, L1, L2 through empty buffers and an empty resistor array ✅ (direction from the pinout 🟢) |
| 1 | from FPGA L4 through an empty buffer ✅ (direction 🟢) |
| 2 | 3.3 V through an empty 0402, and GND ✅ |

The buffers are two 6-pin parts wired like dual buffers (74LVC2G34 style: ground and supply on the middle pins) 🟢. So something with its own USB
device, able to listen to or drive the CPU–FPGA SPI, plus six FPGA lines: a development board or a dropped option 🟡. The hub is full speed (12 Mbit/s).
For a custom FPGA image these are six free lines and a USB port in one place.

## Switched network in front of the receive ADC

Between the ADC driver (IC1261) and the ADC (IC1301), across the differential input ✅: capacitor (0402) – large two-pad part, probably an inductor –
two-pad part (about 0603) – capacitor (0402), all empty. Both ends of the third part have a bias feed through an empty 0402. The feeds come from two empty
SOT-23 positions: **FPGA AB10** → NPN → PNP → regulator IC1241's output (N913). C1278 and C1279 (0.1 µF) filter the feeds and are fitted.
So the third part is a switching diode 🟢 and AB10 would have switched an LC branch across the ADC input, for instance a trap or a band-dependent
correction 🟡. This also answers what AB10 was for; whether the FPGA still drives it is unknown.

Straps at the ADC: empty positions let PGA (pin 64) and RAND (pin 63) be tied to ground, and DITH (pin 20) to the supply or ground, instead of today's
R1308, R1304 and R1321 ✅.

## Clock for the switching regulators

Near C257, traced by the user first. Now followed pin by pin ✅:

- HC-49 crystal, 5-pin inverter (NC, in, GND / out, supply), feedback and series resistor, two load capacitors: a Pierce oscillator.
- 14-pin dual flip-flop with the 74HC74 pinout: /Q to D in both halves, first Q clocks the second, so divided by 4. Clear and preset are tied high.
- Its outputs, pins 9 and 8, go through empty 0402 positions to **DCCLK** and **/DCCLK**. Supply is 5 V through empty two-pad positions.

The FPGA makes the same pair (B2, B1) and feeds it through the fitted EP1364 and EP1365. So this is the alternative to the FPGA clock: one source or the
other 🟢. The regulators' SYNC range calls for a crystal of 3.2–5.6 MHz ([[dsp-firmware]]).

## FPGA status LED

Near IC1325: DONE (FPGA M18) → empty transistor (supply side at 3.3 V) → 0402 resistor → LED → GND ✅. Lit when configured with an NPN, when not
configured with a PNP; the drawing can't tell.

## Small ones

- Empty pull-ups to the DSP's supply at several DSP pins (left and lower side), not matched to pin names yet.
- Not looked at: bottom side, RF unit, front unit, tuner.
