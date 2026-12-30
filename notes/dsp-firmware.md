# Inside the DSP Program (3.11, v1.42), and what custom DSP or FPGA code would take

Companion to [dsp-protocol.md](dsp-protocol.md), which has the command words, telemetry and measured behaviour.
This note is about the code itself. Confidence: ✅ checked in the simulator or by two independent routes, 🟢 read
from the code and unambiguous, 🟡 inferred. **Nothing here has been tried on a radio.**

## Status

- All 301 functions are lifted to C-like text and cover 21,266 of 21,400 execute packets; the rest is padding and
  library fragments. The lifter is tested against the simulator: 8 modes, 0 differences ✅ (26–40 blocks per mode
  could not be evaluated).
- 166 functions have names (`tools/dsp/symbols.tsv`). Of the 135 without, 112 have no caller: the compiler inlined
  them and left the original behind. The other 23 are library parts, constructor wrappers and the `62` handler.
- Not understood: who sets `L18`/C4 outside the calibration command, what GP7[0] drives, and the purpose of modes 0x0b, 0x0d–0x10.

| Tool (`tools/dsp/`) | Does |
|---|---|
| `lift.py all` | lifts everything into `scratch/dsp/lift/` (derived from Icom's code: never commit it) |
| `lift_test.py MODE 6` | runs stock code and lifted code on the same machine state and compares |
| `profile.py run MODE`, `report` | cycles per block, function × mode table |
| `ramuse.py MODE...` | which RAM is really touched |
| `filters.py [FS]` | the 56 constant biquad filters with their responses and users |
| `hook/hook.py safe` | builds stock + safe startup + RAM loader with TI's compiler; boots stock and patched image through 8 FPGA fault cases, then does whole updates with a dead FPGA |
| `hook/hook.py test` | the same image: loads a demo filter over the command link and measures it |

## Structure

One main loop, no RTOS. EDMA moves 8-frame audio blocks (96 kHz, so 12,000 blocks/s); one interrupt serves the CPU link.

```
main_loop 11812668
 ├ audio_block_io 11812324      unpack 6 input lanes, process, pack 8 output lanes
 │  └ process_block 118104c0
 │     ├ rx_block 1180e918      96 kHz IF -> one 12 kHz sample
 │     │   agc_detector · noise_blanker · decimate to 48 k · manual_notch · if_filter (14 biquads)
 │     │   · rx_gain_and_level · cw_tuning_meter · demodulator (rx_func) · NR / auto notch (LMS) · tone
 │     ├ beep_and_sidetone, speech decoder (ADPCM from flash), monitor_and_speaker, limiter
 │     └ tx_block 1180a2e4      mic -> tone -> tx_func -> 36 kHz TX IF
 └ cmd_table[opcode](word)      256 entries at 11818100 in RAM; 192 of them ignore the word
```

Function pointers in RAM, which make natural hook points 🟢: `rx_func` 11831e04 (demodulator), `af_func` 11831be4
(`float f(float)`, the last stage of SSB/CW/RTTY receive, once per 12 kHz sample), `tx_func` 11831cf4 (modulator),
and every entry of `cmd_table`. `cmd_22_mode` rewrites the first three on each mode change.

**Filters.** One class, `biquad_run(filter*, x)` 118007cc: per stage `w = x + c0·s0 + c1·s1; y = w + c2·s0 + c3·s1`.
The IF filters aren't tables: `if_filter_design_20` computes 14 biquads from the two passband edges with quadratic
polynomials, and the manual notch uses cubic ones. That is why `build.py --wide-ssb` can widen SSB by changing limits only.

**Two AGC loops** (they match the service manual's block diagram, "AGC DET" and "IF AMP"):
- `agc_detector` works on the raw 96 kHz IF, before noise blanker and filters, and drives the PIN-diode attenuator ahead of the ADC through the
  FPGA and a DAC. It is overload protection: in the simulator the word stays at +0.496 up to −10 dBFS and reaches −0.989 at −1 dBFS ✅.
  `agc_excess` holds a 13-point curve of that attenuator (0 to 44 dB), so the level reading can be corrected for it. It also sends the
  attenuation to the FPGA in half-dB steps (82 at −1 dBFS ✅), perhaps to keep the scope level right 🟡.
- `agc_and_level`, after the filters, holds the audio level for all normal signals: within 1 dB from −60 to −10 dBFS ✅.

## Resources

| | |
|---|---|
| RAM | L2 0x11800000–0x1183ffff, all plain RAM (no cache is configured 🟢). **0x118325a0–0x1183ffff = 55.9 KB is never read or written** ✅ (15 setups). Stack: 992 bytes used ✅. Between the heap (reaches 0x11826a10) and the stack about 33 KB more is untouched ✅ |
| CPU | 30,720 cycles available per block. Used: 19,100–25,100 by mode, peak 25,470 in FM and 22,926 in SSB; no cache or bus stalls counted ✅. That leaves at most 17 % in FM and 25 % in SSB |
| Clock | X901 = 12.288 MHz, connected only to the DSP (user, from the schematic), PLL ×30 = **368.64 MHz**; the part (…DPTPA**3**) is TI's 375 MHz grade. The code can also select ×15 (GP2[14] strap high), but that gives 15,360 cycles per block, too few for any mode, so the strap must be low |
| Where the time goes | about 40 % is `biquad_run`, one sample and one stage at a time. Processing blocks would free a lot |

## Rules for added code

1. **Save every register.** The stock code was built with whole-program register allocation: callers keep values in
   registers that the C convention lets a function overwrite. `hook/tramp.asm` is a wrapper that saves them all; it
   costs about 100 cycles per call.
2. Move B15 down before storing below it: the link interrupt pushes there.
3. After writing code to RAM: write back L1D (0x01845040), then invalidate L1P (0x01845028).
4. Build with `-mv6740 --abi=eabi`, far data and an interrupt threshold.

**Proof ✅ (simulator).** `hook.py` adds one boot section at 0x11832600 (2.7 KB: loader and safe startup), points five ignored opcodes
(D0–D4) at the loader and changes two stock instructions, the calls to `fpga_configure` and `init_mcasp`. The simulated CPU then sends a C function over the normal command link,
checks its checksum, and starts it. The demo, a +12 dB peak at 700 Hz, measures +11.92 dB against a design value of
+11.92 (relative to 2 kHz), and the other five test frequencies agree to 0.01 dB. Cost: 106 cycles per block.

## Boot, flash and recovery

**Flash IC902 (EN25QH32A, 4 MB), corrected map** 🟢

| Range | Contents |
|---|---|
| 0x000000–0x027FFF | DSP Program, loaded by the boot ROM |
| 0x028000–0x04FFFF | **staging copy for DSP updates** (earlier notes guessed "settings") |
| 0x050000–0x0FFFFF | **voice announcements**: directory of (offset, length), 4 variants per phrase, then ADPCM; played by `48` ✅ (three phrases played in the simulator; earlier notes said nothing reads it) |
| 0x100000–0x1D1D13 | FPGA tag and bitstream |
| 0x1D8000–0x3FFFFF | not used by any code found: about 2.2 MB. E2 takes any 24-bit address, so the stock firmware could write it 🟢 |

**How an update runs.** `E2` (needs FRWT, CPU P8_10, high) sets the address and erases 32 KB. `B0` words carry the data
and `C5` returns a checksum. DSP Program data goes to the staging area; `E3` then copies all 160 KB over the boot area. The
FPGA tag is held back and written last, so a broken FPGA transfer leaves no valid tag. `E1`/`A0` is a second route to the same staging area.

**What can go wrong**

- *A DSP image that doesn't boot, or power lost during the `E3` copy:* **no software way back.** The DSP does its own
  flashing, and the CPU can only reset it. Recovery means writing IC902 directly (clip or desolder; the CPU can hold the
  DSP in reset with P2_6).
- *A bad FPGA image:* **the same with the stock DSP firmware** 🟢 (from code and schematic, not tried). `fpga_configure` gives up at address 0x2FFFFF, but `init_mcasp`
  then waits without a timeout for reset bits that need the external audio clock, which comes from the FPGA (below). It
  sets up the audio port before the command link, so the DSP would never listen for an update. In the simulator the stock
  image hangs with a blank FPGA tag, no CONF_DONE, nSTATUS stuck either way, or no BCLK; with BCLK but no FRM it
  reaches the main loop but never raises HSK1, because that waits for three audio blocks ✅. **The safe startup below solves this.**

**Safe startup** (`tools/dsp/hook/safestart.c`, ✅ simulator, not tried on a radio). Two calls in `init_all` go to new code:

- FPGA load: nSTATUS must answer within 10 ms, then the stock loader runs; otherwise it goes on without the FPGA.
- Command link first, then the audio port, every wait limited. If no audio block has arrived after 100 ms, the port restarts from the DSP's own
  crystal: McASP internal clock AUXCLK = 12.288 MHz before the PLL (TI manual SPRUH91D), / 2 = 6.144 MHz = BCLK, / 64 = 96 kHz = FRM
  (ACLKXCTL 0xA0, AFSXCTL 0x113). The clock pins stay inputs, so nothing is driven onto the FPGA's net. HSK1 then rises as usual.
- Status word at 0x11832600, readable with the loader's `D4`: 0 = as stock, bit 5 = running from the crystal, the others say why (see the source).

Results: main loop, HSK1 and command link in all 8 cases, after 100–110 ms (546 ms if CONF_DONE never comes, since the stock loader
reads on to 0x2fffff). With a blank FPGA tag, a full FPGA image and a full DSP Program each went in over the link with E2/B0/C5/E3; flash was
then identical to stock and the next boot used the FPGA clock again. With a working FPGA: all McASP, EDMA, GPIO and SPI registers
equal stock at the main loop, output bit-identical in 8 modes, startup 0.1 ms longer.

**The radio's CPU with a dead FPGA** (emulator, stock 1.42 on the CPU, stock `7300_142.dat` on the card) ✅:

| | safe startup | stock DSP, hung |
|---|---|---|
| Boot | normal, then "DSP/FPGA firmware is wrong version. Retry updating the firmware." | 6–8 s longer, then "DSP is not working correctly" (or the message on the left, depending on what the dead link reads) |
| Menus, SD card, updater | all work | all work |
| Update | sends only the FPGA image (27 blocks of 32 KB), restarts, no error message any more | first page gets no answer: "Failed to update DSP/FPGA firmware" |

The roughly 289,000 command words of that update, played into the patched DSP image in the simulator with a wrong FPGA image in flash (`hook.py replay`): flash identical
to stock, next boot on the FPGA clock. The patched DSP Program stays, because it still reports 3.11 ([[firmware-update]]).

What it doesn't cover: a bad DSP image or power loss during the `E3` copy; and the simulator's rule that McASP reset bits only
latch with a running clock is from TI's manual, not measured.

**Safer order of work, if someone does this on a radio**

1. Have a tested way to write IC902 first, and a dump of it.
2. Flash **once**: stock plus safe startup and loader (`front_cpu_hb.bin`). Everything after that goes into RAM, and a power cycle brings stock back.
3. FPGA work only with the safe startup in place, and after an update with a blank FPGA tag has worked on that radio. Keep the stock bitstream
   at 0x100000 and put test bitstreams in the upper 2 MB.
4. Receive only, until the transmit path is understood. A wrong TX IF or key signal can damage the finals or put out-of-band signals on the air.

## FPGA (IC1351, EP4CE55F23I7N)

**Configuration** 🟢 is passive serial. The DSP pulses nCONFIG (GP5[8]), checks nSTATUS (GP5[9]), then reads its own flash from
0x100008 while the FPGA listens to the same clock and data lines, until CONF_DONE (GP5[5]). After that it sets GP5[10] high.
The image is an 8-byte tag plus a raw binary file with the bits of each byte reversed: undoing that gives 32 × FF and then `6A F7 F7…` ✅.
It is about 859 KB, so it's probably compressed.

**What the FPGA must do for the rest of the radio**

| Interface | Content |
|---|---|
| → DSP, AXR0[3] | L = receive IF at 36 kHz, 24 bits at 96 kHz; low byte = `index<<4 \| nibble` into a 16-entry table (version digits; entry 15 bit 0 → C1 bit 31). R = mic |
| ← DSP, AXR0[0] R | AGC word for the attenuator DAC; its low byte is the attenuation the DSP expects, in half dB (below) |
| ← DSP, AXR0[2] L | transmit IF, 36 kHz; in CW only the keying envelope, so the FPGA must make the carrier 🟡; in FM also an equally strong 12 kHz image that the FPGA must remove ✅ |
| ← DSP | detector audio and speaker audio, to the DACs |
| clocks | **source of BCLK (6.144 MHz) and FRM (96 kHz)** 🟢, by elimination: CPU and DSP are set as listeners, the PCM1754 DACs IC971/IC991 can only listen, the PCM1802 ADC IC1001 has MODE0 = MODE1 = ground = listener, and X901 goes only to the DSP (wiring: user, schematic). Probably also the audio `MCLK` 🟡 |
| ↔ CPU, RSPI2 | scope registers and sweeps ([fpga-link.md](fpga-link.md)); frequency, filters and TX control go over the other CPU lines |
| RF side | ADC, transmit DAC, clocks: every ball traced, [[fpga-pins]]. The FPGA also makes the 124.032 MHz sample clock of both. The ADC's output is scrambled (randomiser on), and its dither and input range are FPGA outputs |
| → switching regulators | **DCCLK** on B2 (DIFFIO_L2p) → SYNC of IC221 (ADP2370) and IC251 (TPS62110); **/DCCLK** on B1 (DIFFIO_L2n), the inverse → IC201 and IC261 (both TPS62110), so the pairs switch half a period apart (user, schematic). Frequency unknown; datasheets allow 0.8–1.4 MHz for the TPS62110 and up to 1.2 or 1.6 MHz for the ADP2370 (text and table differ), so it must be within 0.8–1.4 MHz 🟢. Without a clock both types run on their own oscillator 🟢, which they must do anyway until the DSP has loaded the FPGA. A custom bitstream should make both, or the switching noise wanders through the receive range |

**What this means for a custom bitstream.** Everything on the DSP side is now known. The FPGA's own logic isn't: the
bitstream format is undocumented, so reading the design out of it as was done for the DSP isn't realistic. A custom bitstream is a
new design (down- and up-conversion, AGC gain, scope FFT, clocks, DAC and ADC interfaces), and it needs the complete
CPU↔FPGA command set and pin list first. **Custom DSP code is within reach; a custom FPGA is a much larger project.**

## Open

- **Unpopulated clock circuit** near C51–C58, C257, D454/D458 (traced on the board by the user): HC-49 crystal, a 5-pin single gate (probably an
  inverter as oscillator) and a 14-pin part wired like a 74HC74 dividing by 4. It fits DCCLK and /DCCLK (pins 9 and 8, opposite phase) 🟡, with a crystal of
  3.2–5.6 MHz; where pin 9 goes isn't traced. Not an audio clock: it makes one frequency, and the audio needs two.
- **DCCLK frequency**: measure at a SYNC pin.
- Unused clock dividers in the firmware (both audio ports are listeners): DSP /2, /2 = 3.072 MHz (48 kHz × 64) from 12.288 MHz; CPU SSICR divider code 3
  (/8 in the SH7264 manual, same register layout; not checked for the RZ/A1H). Meaning unknown, no known link to the circuit above.
- Which FPGA pin drives the audio `MCLK` net (SCKI of IC1001). Same name as the shift-register clock on CPU P2_1, which can't be the same signal: SCKI needs a steady clock.
- Cache and bus stalls: the real CPU margin can only be measured on hardware.
- How a CPU app would get at the command link to run the loader (the SCIF5 driver is known; no SDK call exists yet).
