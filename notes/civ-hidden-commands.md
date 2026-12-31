# CI-V commands that aren't in the manual, hidden power-on keys, and the USB port

Firmware 1.42, 2026-12-31. From the command table in the firmware and live runs in the emulator (`qemu-machine/tools/explore_features.py`).
✅ seen working in the emulator, 🟢 clear from the code, 🟡 inferred. **Nothing here has been tried on a real radio.**

## The command table

43 entries at 0x2018AA2C (`handler index`, `subcommand list`), handlers at 0x2018AB84, 16 bytes each: flags, set function, read function, check
function. The flags word: bit 0 allowed in normal use, bit 1 allowed in adjustment mode, bit 4 allowed in standby, bits 7–8 data length of a
read, 9–13 shortest and 14–20 longest data of a set. A command with a wrong length or in the wrong mode gets NG (`FA`).

## Commands not in the manual

| Command | Does | Checked |
|---|---|---|
| `1A D0` | **All Reset, at once, without asking: erases all settings, MY CALL, memory channels, keyer memories and User Band Edges.** Until 2026-12-31 this table wrongly said partial reset | ✅ |
| `1A D1 0n` | sets the 4630 kHz option and restarts; only if diode D420 is fitted | 🟢 |
| `1A D3` | clears the internal tuner's memory | 🟢, accepted ✅ |
| `1A D5` | reads the diode matrix (region diodes), 3 bytes as 6 half bytes, decoded by `tools/diodes.py civ:…` ([diode-matrix.md](diode-matrix.md)) | ✅ |
| `1A D6` | reads the PA temperature input, 0–255 | ✅ |
| `1A E0` + `SX-3765 Adjust` | enters the factory adjustment mode (exact text, 14 characters) | ✅ |
| `1A E1` | leaves it | ✅ |
| `1A E2 00 nn` | selects adjustment item nn (two BCD digits; numbers in [calibration.md](calibration.md) are hexadecimal) | ✅ |
| `1A E3` | runs the selected item. **Many items transmit** | ✅ |
| `1A E4` | result: 01 passed, 02 failed | ✅ (01) |
| `1A E5 …` | sets the value that the dial would set | 🟢 |
| `1A E6 aa aa nn` | **reads nn calibration bytes** (1–16) from offset aaaa (binary) | ✅ |
| `1A E6 aa aa nn` + data | **writes them, to RAM and EEPROM at once** | ✅ |
| `2A 01 0n` | antenna tuner start by another route, see [kernel-rtos.md](kernel-rtos.md) | 🟢, n = 0 and 1 accepted ✅ |

`E1`–`E6` work only in adjustment mode. In `E6`, bytes from FA up are sent as `FF 0x`, both ways and also in the address. The OK for `E0` and `E1` can
come seconds late, after the mode change, so read until the expected answer comes.
`1A E2` with 06–09 (mode request 6–9) switches to the board test mode instead 🟢.

### Saving a radio's calibration over CI-V

`1A E0`, then `1A E6` twelve times (180 bytes), then `1A E1`. In the emulator ✅:

- the 180 bytes are the same as the RAM copy at 0x203DEE04;
- no EEPROM byte changed, before or after leaving;
- frequency, mode, key speed, CW pitch, preamp and RF power set after power-on were still there afterwards, and no byte of the settings block differed;
- the transmit state stayed at "receive" the whole time.

So this needs no jig, no grounded [REMOTE] jack and no opened case. Don't send `E3` or `E6` with data on a real radio.

## Keys held at power-on

Checked once in `cold_boot_hw_init`, only when the radio is switched on with its power key.

| Keys | Effect | Checked |
|---|---|---|
| MENU + FUNCTION, [REMOTE] grounded | adjustment mode ([calibration.md](calibration.md)) | ✅ |
| MENU + EXIT | touch screen calibration (run mode 5) | ✅ screen shown; touching the squares did nothing in the emulator |
| VOX/BK-IN + P.AMP/ATT + A/B + ΔTX, with MY CALL = `@@//@@//@@` | the normal screen, with "ICOM INC. (C)2016" in the lower part | ✅; not with another call sign |

The last one is `boot_check_challenge_response` 0x2002AD18: `(MY CALL[i] + 3(i+1)) & 0xff` must match ten bytes at 0x2018D80E. It sets bit 6 of 0x203902D8, which
`ui_model_build_copyright_text` 0x2003ABB0 reads.

## The USB port and its scope data

The USB port is SCIF1 through a CP2102. It answers only while `P7_12` (`/UDBSY`) is high ✅.

`27 11 01` (scope data output) is accepted only over USB and only with "CI-V USB Baud Rate" at 115200, or at Auto if it found 115200 ✅.

**What limits it is a wait, not the baud rate** ✅ emulator. A sweep is 475 points in 11 frames, about 600 bytes. After each frame the firmware waits 22 ms
(`mov #0x16` at 0x200126BC in `scif1_svc_frame_rx_statemachine`; 242 ms after the single frame of an out-of-range sweep).

| Firmware | Sweeps/s | Bytes/s |
|---|---|---|
| stock, 115200 | 2.5 | 1,500 |
| wait 1 ms, 115200 | about 20 | about 12,000 (the link is full) |
| wait 1 ms, 500,000 | about 18–21 | not limited by the link; the emulator was the limit |

- The rate table is at 0x20335EC8, 4 bytes per rate (SMR, BRR, 16 bit each), for a 64 MHz clock: rate = 64 MHz / 32 / (BRR + 1). 115200 has BRR 16 (really 117,647).
  Exact higher rates are 250,000, 500,000, 1 and 2 Mbaud. 921,600 isn't possible with this divider.
- The CP2102 is specified up to 921,600, so 500,000 (BRR 3) is the highest rate that suits both.
- With the wait gone at 115200 there is no room left for other commands. At 500,000 there is.
- More sweeps, not more detail: a sweep already has all 475 points. How many sweeps the real FPGA makes isn't measured (the emulator assumes 30/s).
- Whether PC programs take it is open.
