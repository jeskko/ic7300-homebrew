# IC-9700: could it transmit DMR voice?

Desk study, PC chain and two measurements on a real IC-9700, 2027-01-01. The IC-9700 has sent only stock D-STAR and CW into a dummy load, no DMR. **A HackRF sent our voice call to a real handheld: received to the end, speech clear.** So the signal and the speech encoder are right; what is left is getting them out of this radio. Receive works: [ic9700/dmr-rx](../ic9700/dmr-rx/README.md). Hardware: [ic9700-hardware.md](ic9700-hardware.md).

Marks: N = our netlist or the service manual's drawings. **O** = OpenHamShack's [icom-docs](https://github.com/OpenHamShack/icom-docs) (`ic9700/firmware-implementation.md`, 27 Dec 2026), not checked by us; **O-radio** = measured by them on a real IC-9700.
M = measured by us on a real IC-9700 (J 1.50, 434.400 MHz, lowest power, 2027-01-01; `radio_capture.py` and `radio_analyse.py` in `ic9700/dmr-tx/test`). S = our calculation ([tools/dmr/tx_path_sim.py](../tools/dmr/tx_path_sim.py)). I = conclusion.

**Short answer:** probably yes, and the two measurements went well. The sound and the call data are ordinary software. The D-STAR input is a clean way into the modulator (M), but needs an own program in the D-STAR DSP. The CW keying switches the carrier almost fast enough and completely (M); whether it works outside CW mode is the main open question.

| Piece | State |
|---|---|
| Microphone samples at the main CPU | there: `DX_MIC`, SSIF4 (O) |
| Speech encoder (AMBE+2) | exists: [mbelib-neo](https://github.com/arancormonk/mbelib-neo) has one since October 2026, GPL. A handheld plays its speech clearly (2027-01-01). Load on the radio's CPU not known |
| Call set-up, error correction, framing, waveform | **done on the PC**: [ic9700/dmr-tx](../ic9700/dmr-tx/README.md). 658 of 658 bursts the same as a real repeater's, a real handheld's voice calls built the same way, all received by our receiver |
| Into the modulator | two ways, below. B measured: flat |
| Time slots | the hardware can switch its carrier fast enough in CW (M), below |
| Time of our slot | taken from the repeater's signal before the call. Same clock for both directions, so it stays in step for a call of a minute (I) |
| Repeater shift, permission to transmit | the radio's own |

## Into the modulator

### A. The normal path, `DR_MOD`

Main CPU only, nothing else to replace. But it is made for speech. O-radio: 6 dB per octave pre-emphasis, high-pass at about 200 Hz, low-pass at about 3 kHz, limiter at 4.4 kHz; FM-D is the same. They sent 4-level FSK with a correction to a commercial handheld, at about 2 % bit errors.

S, with a model fitted to their numbers within 0.8 dB. Error in % of what a wrong decision takes; "input" against a 1 kHz tone with 1944 Hz deviation:

| | Error | Wrong symbols | Largest input |
|---|---|---|---|
| Not corrected | 158 % | 48 % (they saw about 45 %) | 2 |
| Continuous, corrected down to 50 Hz | 33 % | 0.2 % | 66 |
| Continuous, corrected down to 20 Hz | 21 % | 0 | 740 |
| **Bursts of 27.5 ms** | 2 % to 11 % | | 40 to 110 |
| Bursts, filter known to 3 % only | 8 % to 14 % | | the same |
| Bursts, filter known to 10 % only | 22 % to 26 % | | the same |

The same with a whole voice call of 13 s and our own receiver (`ic9700/dmr-tx/test/fm_path.py`; 666 speech frames):

| | Bad bursts of 226 | Call data lost | Speech frames lost | Largest input, usual / most |
|---|---|---|---|---|
| Not corrected | all | all | all | |
| Corrected | 0 | 1 of 37 | 0 | 144 / 466 |
| Corrected, filter known to 3 % only | 0 | 1 of 37 | 2 | 144 / 466 |
| Corrected, little headroom | 12 | 4 of 25 | 10 | 17 / 40 |

More input than in the table above: a receiver takes the centre frequency from the first burst of six and keeps it, so a burst may not have an offset of its own. With too little headroom the call is still understandable, not clean.

- Bursts are easier than continuous sending: with the carrier off, the input can take any value and prepare the filter for the next burst.
- **Open: the headroom, the weak point of this way.** 144 times is 43 dB, 466 times 53 dB, above an ordinary tone. How much input the FPGA takes before its filters is not known. The 24-bit link has room for 6 times the full scale of 16-bit sound (O).
- The filter must be measured on the radio in question, to about 3 %.

### B. The D-STAR input, `DR_DVTX`: the better way

O: the D-STAR DSP (IC502) sends the modulator finished frequency samples, 16 bits, 48,000 a second, past the speech chain. D-STAR's 4800 symbols a second are also DMR's. So the DSP would only have to make four levels instead of two, with DMR's filter.

- Needs an own DSP program, or a change to Icom's, in flash IC331. The stock update file carries that part too. It lies apart from the FPGA's, and a bad one should cost only the DV mode (I, never tried).
- Not possible from the main CPU alone: no stock command sends own samples or four levels (O). The command link is fast enough for 9600 bit/s of symbols.
- The codec part of Icom's DSP program isn't needed and stays untouched: its licence forbids taking it apart.
- **The path is flat (M).** 10 s of stock D-STAR, 48,071 bits: the response is that of ideal GMSK (BT 0.5) within 0.1 dB from 8 Hz to 3.2 kHz, only 0.8 dB lower in all (1090 Hz deviation instead of 1200). Runs of up to 13 equal bits keep their deviation; the normal path's 200 Hz high-pass would pull them down within a few bits. DMR's signal ends at 2.9 kHz. So no correction, and no headroom problem as in A. (The sum of DSP and FPGA was measured. That one undoes a filter in the other is unlikely, not excluded.)
- **Open: the range.** DMR needs about twice D-STAR's deviation and more at the peaks. Whether the input takes that isn't known.

## Time slots

A handheld sends 27.5 ms, then is silent for 32.5 ms so that the other slot is free. On a repeater this is a must: a continuous signal would block the other slot's users.

- **The antenna switch stays in transmit** for the whole call. On 2 m it is a mechanical relay (RL401), on 70 cm diodes, 1.2 GHz has RL51 (N). A relay can't follow 17 changes a second for long. Key-up takes about 15–100 ms and release 15–50 ms in O's traces, too slow for slots anyway.
- **So only the carrier is switched.** Candidates:
  1. The CW keying in the FPGA (word `+0x600`, bit 16; O). Icom's rise times are 2, 4, 6 and 8 ms, and the fastest dots last 25 ms, about one burst. **Measured, below.** Open: does it also work in FM or DV mode?
  2. The drive voltage `DRIV`: filtered by 47 kΩ and 10 nF, so 0.5 ms (N). Open: how far down it takes the carrier.
  3. The DAC's enable pin `DATXE`, from the FPGA (ball K7, N). No known command.
- DMR allows 1.5 ms for the rise and the fall (from memory of ETSI TS 102 361-1), a little less than CW's fastest. A real handheld: on for 29.0 ms at half amplitude, rise 0.3 ms, fall 0.4 ms (HackRF recording, August 2026).
- The power control loop sees the carrier go at every gap. In CW it doesn't overshoot; each dot starts low and climbs (M, below).

CW keying at 48 WPM, rise time set to 2 ms, transmit held by PTT, 196 dots (M):

| | IC-9700 | Real handheld, DMR |
|---|---|---|
| Rise, 10 to 90 % | 1.6 ms (1.7 ms from -40 dB) | 0.3 ms |
| Fall, 90 to 10 % | 1.25 ms (1.4 ms to -40 dB) | 0.4 ms |
| Level during the dot | climbs by 2.8 dB over the first 17 ms, the same in every dot | |
| Carrier left in the gap | nothing above the receiver's noise, -80 dB for a single gap. All gaps added in phase: -110 dB | |
| Phase | runs on from dot to dot | |
| Length of a dot | 25.05 ms, varies by 0.5 ms either way | |

So the gap is clean and the edges fit between two bursts, if barely. The climb was seen at the lowest power only; higher power may differ, and so may the carrier left over against a repeater's very low limit. Timing to 0.5 ms is too coarse for slots if it comes from the switching itself and not from Icom's message keyer.

## Patent

The pages of Google Patents, 2027-01-01 (not a legal opinion): Europe EP1465158 and EP1748425, "expired", 26 March 2024. USA [US8359197](https://patents.google.com/patent/US8359197B2/en) "active" until 20 May 2028. So no built app with the encoder for others; build from source at home, as with the decoder's tables.

## Order of work

1. **Done. On the PC:** microphone recording → encoder → frames → waveform → our own receiver. No radio.
   Also done: sent by a HackRF at its lowest gain, received by a handheld.
2. **Done. Stock firmware, dummy load, lowest power, recorded by a HackRF:** (a) D-STAR: long runs of equal bits keep their deviation, so B. (b) CW at 48 WPM with 2 ms rise time: edges 1.3 to 1.6 ms, nothing left in the gaps.
3. Own app, same set-up: does the CW keying bit switch the carrier in DV or FM mode, how exactly in time, and what does the power do? If not, the other two ways. Desk work before that: where the D-STAR DSP's program makes its frequency samples, and their scale.
4. Bursts into the dummy load, decoded by another DMR receiver.
5. A hotspot at lowest power. A repeater only when slot timing and the gap are proven.

The transmit app should be separate from `dmr-rx`, which has no transmit permission and should stay so. Needed from the user: own DMR ID in the settings, and a yes before each new kind of transmission.
