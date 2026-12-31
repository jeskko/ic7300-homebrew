# Calibration data and the factory adjustment mode (2026-12-31)

What the radio's per-unit calibration contains, and how the firmware measures it. From the 1.42 code, the service manual's adjustment
chapter and complete runs of the adjustment mode in the emulator. Addresses are for 1.42.
✅ checked in the code and live in the emulator, 🟢 clear from the code, 🟡 inferred. **Not compared with a real radio's EEPROM.**

## Where it is

| | |
|---|---|
| EEPROM | 0x3ec0, 180 bytes (0xb4) ✅ |
| RAM | 0x203dee04 ✅; loaded by 0x20006c74, saved by 0x2000790c |
| Default in the firmware | 0x20189740, the same bytes in all 11 versions from 1.11 to 1.43 ✅ |
| Valid marker | 16 bytes at EEPROM 0x3fc0, `SX3765 V0.30-000` |

If the marker is missing at power-on, the firmware writes the default block to the EEPROM (0x2002b0bc → 0x20008328) ✅. It also fills in the other
defaults: memory channels, message texts, transmit band edges. **The defaults have no bias values** (0x94–0x96 are 0), so they don't replace a real calibration.
On a radio: save 0x3ec0–0x3fcf before any experiment that writes the EEPROM. The firmware can read the 180 calibration bytes out over CI-V, USB included
(`1A E0`, `1A E6`, `1A E1`; ✅ emulator, not tried on a radio): [civ-hidden-commands.md](civ-hidden-commands.md).

## Registers

Offset in the block; multi-byte values are little-endian. "Default" is the firmware's.

| Offset | Size | Meaning | Default |
|---|---|---|---|
| 00, 02, 04 | u16 | Received level at S0 / S9 / S9+60 dB (DSP level field, 10.15 counts per dB). No adjustment item writes S0 | 0, 220, 786 |
| 06–0f | 5 × u16 | HF forward power (`FORL`) at 0 / 1 / 10 / 50 / 100 % | 0, 71, 209, 511, 756 |
| 10–19 | 5 × u16 | Same for 50 MHz | 0, 72, 214, 524, 758 |
| 1a–23 | 5 × u16 | Same for 70 MHz | 0, 71, 150, 367, 534 |
| 24–28 | 5 × u8 | HF power control (`POCV`) for 0 / 1 / 10 / 50 / 100 % | 0, 0, 63, 147, 215 |
| 29–2d, 2e–32 | 5 × u8 | Same for 50 and 70 MHz | 0, 0, 64, 150, 215; 0, 0, 45, 107, 154 |
| 33, 34, 35 | u8 | `POCV` for tuning power, HF / 50 / 70 MHz | 63, 64, 65 |
| 36 | u8 | POWER DOWN factor, /255 | 128 |
| 37 | u8 | not used 🟢 | |
| 38 + 4b, 3a + 4b | u16 | ALC meter: first and third reading, band b = 0 HF, 1 = 50, 2 = 70 MHz | 0, 378; 0, 393; 0, 411 |
| 44 + 2b | u16 | ALC meter: second reading | 297, 318, 341 |
| 4a + 8b | 4 × u16 | SWR meter: `FORL` and `REFL` at 100 % power, then the same two with the mismatched load ("SWR2") | |
| 62–8b | 14 × 3 × u8 | Drive gain (`DRIV`) at 0 / 50 / 100 % power, for the 14 frequencies below | |
| 8c, 8d | u8 | **Receive gain**, preamp off / on (DSP word `27` byte 1) | 0x8e, 0x4b |
| 8e, 8f, 90 | u8 | DSP transmit gain, HF / 50 / 70 MHz (`27` byte 0) | 255 |
| 91 | u8 | REF OSC: reference oscillator frequency (`REFV`) | 72 |
| 92, 93 | u8 | Idle current wanted, finals / driver, × 100 mA | 10, 10 |
| 94, 95, 96 | u8 | Bias of final 1 / final 2 / driver (`HFID1V`, `HFID2V`, `DIDV`) | 0, 0, 0 |
| 97, 98, 99 | u8 | ID APC: PA current limit (`ICCV`), HF / 50 / 70 MHz | 107 |
| 9a, 9b | u8 | VD APC: supply voltage where power reduction starts / reaches 75 % 🟢 | 119, 111 |
| 9c | u16 | `IDL` with no current (zero of the current meter) | 0 |
| 9e | u16 | `VDL` reference | 744 |
| a0, a1, a2 | u8 | AM carrier power ratio, /255, HF / 50 / 70 MHz | 124 |
| a3–ad | 11 × u8 | Tuner reference (`IREFV`) at 1.91, 3.56, 5.405, 7.1, 10.1, 14.1, 18.1, 21.2, 24.9, 28.5, 52.0 MHz | 183–197 |
| ae | u8 | Same at 70.1 MHz | 174 |
| af–b3 | | not used 🟢 | 0 |

Drive gain frequencies, in order: 1.91, 3.56, 5.405, 7.1, 10.1, 14.1, 18.1, 21.2, 24.9, 28.5, 50.1, 52.0, 54.0, 70.1 MHz. The "TX Total Gain" items set the
100 % byte directly with the dial.

How the main ones are used:
- The S-meter interpolates between the three levels. All zero pins it at S9.
- `8c`/`8d` ✅ live: preamp off sends `27008eff`, P.AMP1 `27004bff`. P.AMP2 uses the P.AMP1 value. Zero means no receive audio.
- `94`–`96` go out only while transmitting (`TXS`), see [ic7300-signal-chain.md](ic7300-signal-chain.md).
- Current measurement: 10.42 mA per mV at the `IDL` input (from the idle current target, 0x92/0x93).

## The adjustment mode

**Entry** ✅ emulator: hold MENU and FUNCTION while switching on, with the [REMOTE] jack's CI-V line shorted to ground (`P6_10` low, checked at 0x2002ae18).
The same mode opens with the CI-V command `1A E0` + `SX-3765 Adjust`, and items can be selected and run over CI-V too ([civ-hidden-commands.md](civ-hidden-commands.md)).
0x203902de becomes 1 and the splash screen says "- ADJUST -". Then a menu: FRONT, Preset, TX/ID, TUNER/REF, RX. [SET] runs the shown item, the arrows step through the items.
**On a real radio several items transmit at up to full power, and a failed or careless item overwrites good values.** The manual's setup (dummy load,
power meter, signal generator) isn't optional.

| Menu | Items (number in the item table) | Writes |
|---|---|---|
| ID | VDL/IDL (15), final idle current (16–18), driver idle current (19–1a) | 9c, 9e, 92–96 |
| Power | per band: TX Total Gain, 1 %, 10 %, TUNE, 50 %, 100 %, AM ratio (1b–35) | 06–35, 4a.., 64.., a0–a2 |
| ALC | one per band (36–38) | 38–49 |
| DRIVE | one per band, every frequency × power in turn (39–3b) | 62–8b |
| SWR | SWR2 per band (3c–3e) | 4e.. |
| ID APC | 3f | 97–99 |
| TUNER | HF/50 MHz, 70 MHz (40–41) | a3–ae |
| REF | 42–43 | 91 |
| Gain | reference and set, preamp off and on (44–47) | 8c, 8d |
| S Meter | S9, S9+60 (48–49) | 02, 04 |
| Preset | POWER DOWN, idle current references, ID APC, VD APC, DSP TX gain | 36, 92, 93, 97–99, 9a, 9b, 8e–90 |

Code: state 0x20390b18 (+0 menu, +2 item, +4 step, +8 first step, +0xa result: 1 ok, 2 failed). Item table 0x20188ec8 (8 bytes: first step, routine, dial
type, name), step table 0x201892f6 (6 bytes: frequency, mode/tone, bias/power, …, wait), routines 0x2018921c, frequencies 0x20189274.

**The idle current search** raises the bias until `IDL` gives the wanted current. **The tuner reference** is raised until the comparator input `IMPI`
(`P7_9`) flips. Everything else is read with the 10-bit CPU inputs at a set power.

**Receive gain is measured by the DSP** ✅ both sides: command `6b`, answer class 8. See [dsp-protocol.md](dsp-protocol.md), "Receive gain calibration".

## In the emulator

- `qemu-machine/tools/adjust_mode.py` plays through all 53 measured items (about 5 minutes) and saves the calibrated EEPROM with `--out`.
  All passed on 2026-12-31, and the EEPROM matched the RAM copy afterwards. FRONT and Preset are not covered.
- The measurements come from a stand-in for the PA board in `qemu-machine/src/adc.c`, whose numbers are guesses fitted to the default block.
  The result is good enough to exercise the firmware and **means nothing for a real radio**.
- `build_riic_eeprom_image.py` puts the default block in the test EEPROM (`--cal IMAGE` takes a calibrated one). Until 2026-12-31 our images had the marker
  but zeros in the block: S-meter stuck at S9, receive gain 0.
- With either image the emulated radio receives and transmits: S9 level reads `15 02` = 0120, S9+60 = 0241; full power in RTTY reads `15 11` = 0216 with the
  calibrated image and 0168 with the defaults.

## Transmit band edges

Not calibration, but found on the way. The user's band edges are at EEPROM 0x1798, pairs of u32 in Hz, 0 = unused. The default list is ROM 0x20198940, the
narrow Japanese one (see [band-plans.md](band-plans.md)). With the "Band Edge Beep" setting at "ON (User) & TX Limit" (its default for region code 0), the firmware blocks
transmit outside them: 0x203906ef = 1 and transmit state a8 instead of be ✅ live. An empty list blocks every frequency, and the TX icon is dashed then. That kept our emulator from transmitting.
