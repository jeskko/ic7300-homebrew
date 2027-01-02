# IC-9700: could it transmit DMR voice?

Desk study, PC chain and measurements on a real IC-9700, 2027-01-01 and 02. **The IC-9700 has sent its first DMR call, into a dummy load: a DP4800 next to it played it, with more than a third of the speech frames lost.** A better corrected file waits for its run. **A HackRF sent our voice call to a real handheld: received to the end, speech clear.** So the signal and the speech encoder are right; the losses come from this radio's sound path. Receive works: [ic9700/dmr-rx](../ic9700/dmr-rx/README.md). Hardware: [ic9700-hardware.md](ic9700-hardware.md).

Marks: N = our netlist or the service manual's drawings. **O** = OpenHamShack's [icom-docs](https://github.com/OpenHamShack/icom-docs) (`ic9700/firmware-implementation.md`, 27 Dec 2026), not checked by us; **O-radio** = measured by them on a real IC-9700.
M = measured by us on a real IC-9700 (J 1.50, 434.400 MHz, lowest power, 2027-01-01; `radio_capture.py` and `radio_analyse.py` in `ic9700/dmr-tx/test`). S = our calculation ([tools/dmr/tx_path_sim.py](../tools/dmr/tx_path_sim.py)). I = conclusion.

**Short answer:** yes, through the FM sound path: a first call was played by a handheld (M, 10 W, simplex), with more than a third of the speech frames lost; by calculation almost all of it can get through. The path's behaviour within a burst is measured (M, plan BURSTS) and can be corrected. Our own sound goes out through it, and its filter and its largest input are measured (M). The sound and the call data are ordinary software. The D-STAR input is a clean way into the modulator, but ends at 1.45 kHz where DMR needs 3.2 (M). So the sound path (A) is the way; it needs the main CPU only. An app on the main CPU can switch the carrier completely and exactly. **In FM it can borrow CW's fast edges: off in 1.2 ms, on in 2.0 ms (M)**; by the ordinary gate, in FM and DV, coming on takes 12 to 17 ms.

| Piece | State |
|---|---|
| Microphone samples at the main CPU | there: `DX_MIC`, SSIF4 (O) |
| Speech encoder (AMBE+2) | exists: [mbelib-neo](https://github.com/arancormonk/mbelib-neo) has one since October 2026, GPL. A handheld plays its speech clearly (2027-01-01). Load on the radio's CPU not known |
| Call set-up, error correction, framing, waveform | **done on the PC**: [ic9700/dmr-tx](../ic9700/dmr-tx/README.md). 658 of 658 bursts the same as a real repeater's, a real handheld's voice calls built the same way, all received by our receiver |
| Into the modulator | A, the sound path: first call sent and played, with losses. B, the D-STAR input: flat, but ends too low |
| Time slots | the hardware has two switches for the carrier, one fast (CW), one slower (DV), below |
| Time of our slot | **done against a handheld in simplex: our bursts 0.01 ms from the middle of its gaps** (M, TX TEST 0.9.1, 10 W, 12 s), with 1.548 ms for the radio's own delays. With a repeater the time is taken from its signal before the call; same clock for both directions, so it stays in step for a call of a minute (I) |
| Repeater shift, permission to transmit | the radio's own |

## Into the modulator

### A. The normal path, `DR_MOD`

Main CPU only, nothing else to replace. But it is made for speech. O-radio: 6 dB per octave pre-emphasis, high-pass at about 200 Hz, low-pass at about 3 kHz, limiter at 4.4 kHz; FM-D is the same. They sent 4-level FSK with a correction to a commercial handheld, at about 2 % bit errors.

**Measured with our own sound in `DR_MOD` (M, TX TEST 0.2.2, plan SOUND, FM, lowest power):**

| Hz | 60 | 70 | 80 | 100 | 140 | 200 | 300 | 500 | 1000 | 2000 | 2500 | 2800 | 3000 | 3100 | 3200 | 3300 | 3400 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| kHz deviation at full scale | 0.05 | 1.5 | 4.5 | 9.4 | 26 | 54 | 88 | 137 | 301 | 797 | 972 | 1014 | 979 | 809 | 367 | 114 | 33 |

- All of it, with the phase: [tools/dmr/ic9700_fm_path.txt](../tools/dmr/ic9700_fm_path.txt). The low end is much steeper than O-radio's numbers say: nothing at 60 Hz and below. The top is flat enough to 3.1 kHz, and DMR ends at 2.9.
- It is linear: at 1/24 of full scale what isn't in the tones is at -40 dB, and the response predicts the signal at 1/24 and 1/6 within 3 % and 4 %.
- **The largest input is 1/6 of full scale** (0.1675, fitted from where the overload falls), the same as stock's own full-scale 16-bit sound. Above it the numbers wrap around; they aren't just cut, so an overload is heard as loud bursts. That is **26 times a 1 kHz tone with 1944 Hz**. Whether the gains in `+0x704` come before or after that place isn't known.
- The limiter behind it is at 4.39 kHz. It works like an automatic gain: a sine comes out as a sine, and after an overload it stays turned down for a while. From two recorded calls (10 W, M, model fitted):
  - It sits behind the filter and before the delay, and **looks about 14 ms ahead**: the sound gets quieter before the peak that causes it. It then holds for about 12 ms and comes back with about 7 ms. Gain x peak is 4.2 to 4.4 kHz.
  - It works on what the filter of the moment gives, also while the carrier is off.
  - **For 10 to 15 ms after the change to CW it also hears low notes**, mostly 80 to 200 Hz, which the settled filter takes out. Why isn't known.
- **FM's path is the 6 dB pre-emphasis and then the same filter as in CW** (the two measured filters agree to 0.9999).
- **Above 3.4 kHz nothing was measured.** So a correction must not send anything there.
- **The radio's TX tone settings are in the FPGA** (emulator): SET > Tone Control > TX > FM, CI-V `1A 05 00 23` bass and `00 24` treble, go to `+0x640` as `0xTTBB`, 5 each for the middle, also while sending. The user's radio has 8 and 8 (+3, +3), read on 2027-01-02, so the path here was most likely measured with that. Whether that stage also shapes `DR_MOD` or only the microphone isn't known. So leave them alone after a path was learned; `radio_capture.py` prints them with each FM run.

**What that means for DMR, as long as the FPGA stays in FM (S, `ic9700/dmr-tx/test/fm_path.py`: a whole voice call of 13 s through the measured path, heard by our own receiver; one computer voice):**

| | Bad bursts of 226 | Call data right / wrong | Speech frames lost of 666 |
|---|---|---|---|
| Not corrected | all | none | all |
| Corrected | 13 | 23 / 4 | 10 |
| **Corrected, bursts balanced** | 12 | 22 / 7 | 3 |
| the same, filter 3 % off in level and phase | 10 | 20 / 9 | 3 |
| the same, all its frequencies 3 % higher | 16 | 15 / 6 | 3 |
| the same, 3 % lower | 16 | 19 / 5 | 12 |

One call says little: one changed bit alters all speech data after it. Over 18 calls (five computer voices and one human, three balance settings each) 0.5 to 0.7 % of the speech frames are lost, 1.5 to 1.9 % with the frequencies 3 % lower.

- **The headroom is enough.** The usual burst needs 15 times the 1 kHz tone, the worst 45, and cutting those costs little. Without balancing, a slower search for the best input lost 6 frames within 0.95 of the limit, 8 within half and 11 within a quarter of it.
- **The weak point is each burst's mean frequency.** Nothing below 70 Hz gets through, so a burst comes out around the carrier, whatever its mean was: 170 Hz (standard deviation) away from what the receiver expects, where 648 Hz make a wrong decision. Our receiver takes the centre from the first burst of six and keeps it. One that looks for the centre in each burst may do better or worse; not tried.
- **Balancing** (`tx_balance` in `ic9700/dmr-tx/src/tx.c`) changes the last bits of loudness and spectrum in the speech data until every burst has about the same mean; two bits a frame on average, more in pauses, where the encoder's silence leans by 500 Hz. The speech spectrum changes by 2 dB (middle value) for it. A handheld plays balanced speech to the end, and measured on its speaker it is as intelligible as unbalanced speech ([README](../ic9700/dmr-tx/README.md)).
- **The encoder must know about the changed bits** (advice of mbelib-neo's author, [discussion 284](https://github.com/arancormonk/mbelib-neo/discussions/284)): each frame is predicted from the one before. `test/chain.c` therefore decodes the three changed frames, from the state before the burst, and goes on encoding from there. Measured with six voices and ten balance settings each (mbelib-neo 2.4.0): the spectrum is 1.3 dB from what the encoder aims at without balancing, 2.7 to 3.2 dB with it, and the advice takes 3 to 5 % off that (2.6.16: 3 to 4 %). Reception is the same with and without it.
- The correction is one multiplication by a fixed matrix of 720 x 354 for a burst, 4 million products a second and 1 MB: bearable for the radio's CPU (I).
- Filter known to 10 % only (not balanced, slower search): 20 frames lost when level and phase are off, 182 when all frequencies are. So it must be measured per radio, perhaps also per temperature and power.

Before the measurement this was calculated with a model of O-radio's numbers ([tools/dmr/tx_path_sim.py](../tools/dmr/tx_path_sim.py)); it let low frequencies through more easily, and so asked for 144 to 466 times the 1 kHz tone and promised a clean call. Still true from it: bursts are easier than continuous sending, because with the carrier off the input can take any value and prepare the filter for the next burst.

**How an app gets its samples in (J 1.50, code; every sample checked in the emulator ✅):**

- `DR_MOD` is SSIF0, DMA channel 4, buffer 0x204abd40: two halves of 576 bytes, each 36 samples (0.75 ms at 48 kHz) of four 32-bit words `w, 0, w, 0`. Status 0xe8200124 bit 7 tells which half is being sent; the other one is free.
- The stock function that fills it (0x200e6f20) runs in the same timer interrupt as the `if.rx` hook of ic_cfw_apps, just before it. So a hook writes its 36 samples over stock's and cleans the cache. **But only after stock has been there:** stock fills a half when status bit 6 ("one is done") is set, and clears the bit. If the half changes between stock's look and ours, we must wait for the next interrupt, or stock's zeros come on top.
- Stock's source is byte 0x204107c1: 0 silence, 1 the voice memory (16 kHz), 2 LAN (48 kHz, factor 10922, so full 16-bit sound is 1/6 of the 32-bit range).
- Gains in FPGA word `+0x704`: byte 0 microphone (O), 1 `DR_MOD`, 2 analogue inputs. **Byte 0 must not be 0, or `DR_MOD` is silent too** 🟢: with 0x8000 the radio sent nothing of our sound, at any of three levels (M, two transmissions). Stock never does that: for LAN sound it sets byte 0
  to 0xFF, for the voice memory to the microphone's gain, and switches the microphone itself off with bit 2 of `+0x600` (function at 0x20054340 ✅). So for our sound: **`+0x704` = 0x80FF, `+0x600` = 0x01800016**, the same as stock's with LAN as the source in the emulator ✅. **The radio
  then sends it (M).**

### B. The D-STAR input, `DR_DVTX`: flat, but too small

O: the D-STAR DSP (IC502) sends the modulator finished frequency samples, 16 bits, 48,000 a second, past the speech chain. D-STAR's 4800 symbols a second are also DMR's. So the DSP would only have to make four levels instead of two, with DMR's filter.

- Needs an own DSP program, or a change to Icom's, in flash IC331. The stock update file carries that part too. It lies apart from the FPGA's, and a bad one should cost only the DV mode (I, never tried).
- Not possible from the main CPU alone: no stock command sends own samples or four levels (O). The command link is fast enough for 9600 bit/s of symbols.
- The codec part of Icom's DSP program isn't needed and stays untouched: its licence forbids taking it apart.
- **The path is flat (M).** 10 s of stock D-STAR, 48,071 bits: the response is that of ideal GMSK (BT 0.5) within 0.1 dB from 8 Hz to 3.2 kHz, only 0.8 dB lower in all (1090 Hz deviation instead of 1200). Runs of up to 13 equal bits keep their deviation; the normal path's 200 Hz high-pass would pull them down within a few bits. DMR's signal ends at 2.9 kHz. So no correction, and no headroom problem as in A. (The sum of DSP and FPGA was measured. That one undoes a filter in the other is unlikely, not excluded.)
- **Open: the range.** DMR's outer symbols are at 1944 Hz, its peaks at about 3.2 kHz (99.9 % of the time below) and 3.7 kHz at most (S). D-STAR as measured has 1090 Hz.
  The main CPU sends the DSP its output settings once at start, command `12 30` (O and icom-emu): six 16-bit values 0x6000, 0, 0x2af8 (11000), 10, 80, 80, then three more. OpenHamShack: this command sets amplitude, offset and polarity. **M: the first is the amplitude** (0x3000 halves the deviation, 1092 → 551 Hz; the third does nothing up to 32767, also during a transmission):
  0x6000 makes 1092 Hz.
- **M: the ceiling is about 1.45 kHz, too little for DMR.** With the amplitude at 0x7fff the steady parts get higher, but the peaks run over the 16 bits and come out on the other side: the bits are spoilt, and the frequency never leaves
  ±1.45 kHz (99.9 % within 1.4 kHz). Where the overflow happens, in the DSP or after it, doesn't matter: a sample can't carry more. The second value does nothing (0x1000 and 0x4000, centre the same within 15 Hz).
  So B needs another scale for this input inside the FPGA; no word for that is known.

## Time slots

A handheld sends 27.5 ms, then is silent for 32.5 ms so that the other slot is free. On a repeater this is a must: a continuous signal would block the other slot's users.

- **The antenna switch stays in transmit** for the whole call. On 2 m it is a mechanical relay (RL401), on 70 cm diodes, 1.2 GHz has RL51 (N). A relay can't follow 17 changes a second for long. Key-up takes about 15–100 ms and release 15–50 ms in O's traces, too slow for slots anyway.
- **So only the carrier is switched.** Candidates:
  1. The CW keying in the FPGA (word `+0x600`, bit 16; O). Icom's rise times are 2, 4, 6 and 8 ms, and the fastest dots last 25 ms, about one burst. **Measured, below.** Probably only in CW mode (I): stock sets the bit in CW only, and FM and DV send their carrier without it.
  2. **Bit 4 of the same word, the best candidate for DV.** See "The word `+0x600`" below.
  3. The drive voltage `DRIV`: filtered by 47 kΩ and 10 nF, so 0.5 ms (N). Open: how far down it takes the carrier.
  4. The DAC's enable pin `DATXE`, from the FPGA (ball K7, N). No known command.
- DMR allows 1.5 ms for the rise and the fall (ETSI TS 102 361-1, 10.2.3.1.1), a little less than CW's fastest. A real handheld: on for 29.0 ms at half amplitude, rise 0.3 ms, fall 0.4 ms (HackRF recording, August 2026).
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

So the gap is clean and the edges fit between two bursts, if barely. The climb was seen at the lowest power only; higher power may differ, and so may the carrier left over against a repeater's very low limit. The dots' 0.5 ms steps come from the stock keyer, which counts in 0.5 ms (O), not from the switching.

### The word `+0x600` (J 1.50, from the code)

Read in the listing of E 1.50; J has the same code 0x10 further on and the same RAM addresses ✅.

- **Bit 16, CW mark:** copied from byte 0x204109ae (at 0x200fe350) without a look at the mode. But the only code that sets the byte (0x200ff71c) does so in CW and CW-R only. In CW with transmit held and no mark there is no carrier, in FM and DV there is one without the bit. So the FPGA looks at it in CW only (I).
- **Bit 4:** set in every mode while the signal is on. In DV the word is 0x00800010 on the air and 0x00800000 just before and after (O, from traced overs; the same in our emulator ✅). Bit 24 is the voice modulator. O has it at 0 in DV; in our emulator stock sets it 0.22 s after bit 4, when byte 0x2041068e is set (0x200545fc) ✅, so a program has to take the word as stock sent it last. Not known if a radio does the same. The time from the one to the other at the start is where TX Delay goes, "holds RF off". So bit 4 is presumably the gate (I).
- **M, from the end of our D-STAR recording:** the carrier goes down in a straight line, 3.6 ms from full to nothing. That is a made ramp, not a stage losing its supply. CW has the same straight line, 1.6 ms. The rise time was set to 2 ms both times, and stock sends that setting (`+0x620` bits 24 and 25) in all modes but one, so in DV the FPGA seems to use a ramp of its own.
- **M, start of D-STAR:** the gate opens to about a third of the level, the power control needs another 12 ms to full.
- **Timing:** words for the FPGA go through a queue (0x200fc584), one every 35 µs, by a timer interrupt ✅ (code). The stock main loop makes the word (0x200fe26c) and sends it only when it differs from what it sent last (0x200fd384). So an app can put its own values into the queue, followed by the stock "take over" step (0x200fd3bc), and stock doesn't undo them until something changes. Good enough for slots: 0.1 ms, plus what the FPGA's own processor takes (not known).

### From PTT to the carrier (J 1.50, code and emulator ✅)

- Byte 0x20410874 is the step: 0 receive, 1 asked, 2 and 3 on the way, 4 to 7 back (handlers in a table of pairs, at E 0x200f1a18; copy in 0x20479a3d). Step 1 stays as long as the check at 0x20025b8c (E 0x20025b34) says no.
- One reason for no: the frequency is not in the list of transmit bands at 0x2047156c, pairs of first and last Hz, ended by 0xffffffff. The list comes from the SUB CPU; JJ1BBY's emulator has none, so there the radio never transmits. With the three amateur bands written into it, a D-STAR transmission runs from start to end: +0x600 = 0x00800000 at 5 ms, 0x00800010 at 8 ms after PTT; at the end 0x00800000, 5 ms later receive.
- Low byte of `+0x610` = the RF POWER setting, 0 to 255, also at 0x20410624. A plain copy, by way of 0x20479f15 (0x200b7ed4, 0x200fe448; O).

### Switched by an app in DV (M, [ic9700/tx-test](../ic9700/tx-test/README.md), lowest power)

Bit 4 off and on every 30 ms in a stock D-STAR transmission, two parts of 2 s:

| | |
|---|---|
| Bit 4 | **is the gate.** The carrier follows each time |
| Bit 16 | does nothing in DV |
| Gaps | -47 dB in 8 kHz, the same as the HackRF's noise |
| Off | straight line, 3.5 ms from full to nothing; each within 0.03 ms |
| On | 5 % to 10 % 1 ms, to half 6.3 ms, to 90 % 15 ms, full after about 17 ms; each within 0.2 ms. The same climb as at the start of a stock transmission |
| From the word to the carrier | the same for on and off within 0.2 ms |
| Rise time 8 ms in `+0x620` | no difference |

So the time is exact enough for slots, but the level climbs through more than half of a burst of 27.5 ms. CW on the same hardware needs 1.6 ms. It looks like a soft start or the power control beginning from zero after each gap (I); what sets its speed isn't known. A receiver near by that looks at frequency only may not mind, a repeater would. Higher power may differ.

**What a ramp of 3.6 ms means:** between two bursts there are 2.5 ms. Either the edges of our own burst are weaker (a receiver that looks at frequency only hardly minds), or the other slot hears our ramp for up to 1 ms on each side. Fine for a hotspot or direct mode, not clean for a repeater.

### Why the carrier climbs slowly in DV: not by the main CPU (J 1.50, emulator ✅)

All words the main CPU sends to the FPGA in a transmission, compared for FM, DV, CW and USB. While the signal is on:

| Word | FM | DV | CW |
|---|---|---|---|
| `+0x404` | 0x8200 | 0x38200 | 0x100200 |
| `+0x600` | 0x01800010 | 0x00800010, later 0x01800010 | 0x01800016, **bit 4 on all the time, only bit 16 follows the key** |
| `+0x620`, bits 16 to 23 = mode | 0x010c0003 | 0x01100003 | 0x01020003 |
| `+0x704` | 0x00640080 | 0x00640080 | 0 |

- Nothing is sent during the climb, and no word holds a time for it but the CW rise time, which does nothing in DV (M). So the ramp is the FPGA's own (I).
- CW is fast because it doesn't use the gate at all: the gate stays open and the keying bit switches inside it (✅ for the words, I for the FPGA).
- **Way round it:** send the burst in FM, and change only the mode in `+0x620` to CW around the gap, with the keying bit off in it. The edges are then CW's.

### CW's edges in FM (M, TX TEST 0.2.0, plan KEY, FM, 20 gaps of 30 ms in each part)

| How the gap is made | Off, 90 to 10 % | On, 10 to 90 % | Level right after | Full level after |
|---|---|---|---|---|
| Bit 4, FM all the time | 2.8 ms | 12.3 ms | climbs from nothing | 12 ms |
| CW mode without the keying bit, and straight back to FM | 1.24 ms | 0.08 ms, a step with a spike of 1.75 times full level | 64 % | 20 ms |
| **CW mode, keying bit off and on again, FM 2 ms later** | **1.24 ms** | **2.0 ms** | 68 % | 20 ms |
| The same with CW's `+0x404` and bits 1 and 2 of `+0x600` | 1.24 ms | 2.0 ms | 68 % | 20 ms |

- **So it works:** edges nearly as in CW, nothing left in the gaps (-42.5 dB, the receiver's noise), each edge within 0.04 ms, the carrier's frequency the same before and after within 1 Hz.
- **The jump:** going back to FM, the level drops to nothing for about 0.1 to 0.2 ms, 2 ms after the edge. 25 kHz beside the channel the worst millisecond is then -32 dB instead of -38 dB (the HackRF's own noise). It belongs in the rise, before the first symbol; how early FM can come back is the next plan's question.
- **The climb of 3.3 dB over 17 ms stays.** CW has the same. It looks like the power control (I). A receiver for frequency only doesn't mind.
- **The 1 kHz tone of the last part wasn't there** (below 1 Hz), and with 0.2.1 the whole plan SOUND wasn't either: the gain word, see A. (0.2.0 had a second fault: it could write its samples just before stock wiped the buffer. Forced in the emulator that is silent too ✅, but it wasn't the reason.) With 0.2.2 it is there, next table.

**How early FM can come back, and the sound across the gaps (M, TX TEST 0.2.2, KEY again):**

| FM after the keying bit | On, 10 to 90 % | Highest level in the first 3 ms | Dropout |
|---|---|---|---|
| 0.5 ms | 0.5 ms | 1.77 times full level | none, but the level jumps from a fifth |
| 1 ms | 1.0 ms | 1.58 | 0.10 ms |
| 1.5 ms | 1.5 ms | 1.19 | 0.09 ms |
| **2 ms** | 1.8 ms | 0.97 | 0.09 ms |

- **2 ms is the best of them:** earlier, the level shoots over. The frequency is right about 0.5 ms after FM is back, in all of them, and stays within 1 Hz.
- **The sound goes on through the gaps, but not unchanged.** A 1 kHz tone (louder than the limiter allows) is there at once when FM is back, but with 0.81 of its level and 30 degrees behind. 22 ms after FM came back there is a second jolt of about 2 ms, and then it is as before the gaps.
- Likely reason (I): the sound path has a delay of about 22 ms in the FPGA (the tone also begins about 23 to 25 ms after the app writes it), and a stage before that delay works differently in CW mode. So what comes out in the first 22 ms of a burst was treated as in CW, the rest as in FM.
- **For DMR this matters:** a burst is 27.5 ms long, so the change falls into it, and the correction calculated above is for the FM part only. That the path runs on in the gap is good, the correction needs that. Measured since, next section.

### The sound path within a burst (M, TX TEST 0.3.0, plan BURSTS: noise across 280 gaps; error = what the found filters don't predict)

Time from the gap's start; the keying bit comes at 29.5 ms, FM at 31.5 ms (the jump in level is seen at 30.8, because the gap is counted from half level).

| ms | What the path does | Error |
|---|---|---|
| to about 33 | settles after FM came back | 100 Hz |
| 33 to 52 | **CW mode's filter: the same path without pre-emphasis** | 28 Hz, the receiver's noise |
| 52 to 54 | change to FM's filter | 250 to 280 Hz on average, most of it within 0.5 ms |
| 54 to 59 | FM's filter, as with a steady carrier | 50 to 80 Hz |

- The idea from KEY holds: the sound is filtered first, then delayed by 21.7 ms. What went in during CW mode comes out without pre-emphasis.
- **CW's filter is better for DMR.** At 100 Hz it passes 10 times as much as FM's, at 200 Hz 5 times; the same at 1 kHz; 0.4 times at 2.5 kHz. So most of a burst keeps its mean frequency, which was the weak point of pure FM.

| Hz | 60 | 80 | 100 | 150 | 200 | 300 | 500 | 1000 | 1500 | 2000 | 2500 | 3000 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CW mode, kHz deviation at full scale | 11 | 45 | 106 | 200 | 262 | 291 | 280 | 310 | 372 | 423 | 420 | 356 |
| FM | 0 | 5 | 10 | 31 | 54 | 89 | 141 | 304 | 544 | 817 | 991 | 991 |

- It is linear: filters found at one level predict the bursts at half of it as well.
- The change at 53 ms depends on the sound up to 60 ms before. Half a millisecond of it isn't predicted, 2 or 3 of 132 symbols. The cause isn't known; the jitter of the FM command (0.07 ms in all) doesn't explain it.
- **The call of 13 s again (S), with these filters, one fixed matrix, and the recorded errors of the change added:** 226 bursts, none bad, call data 37 right and 0 wrong, **0 of 666 speech frames lost**, 319 bits corrected (139 without the change's errors). Not balanced: 2 lost. The largest input is 0.4 of what the path takes. Our own receiver, one computer voice. The script is not in the repository yet; it comes with the plan that sends the call.
- **Timing:** this call had FM back 2.3 ms before the first symbol and the keying bit 2 ms before that, so a carrier 4 ms before the burst, over the end of the other slot's burst (2.5 ms before ours). It can be much shorter, next section.

### How close to the burst can the carrier come up? (2027-01-02)

First from the recordings of KEY and BURSTS:

Times from the gap's start at half level, as above; FM is seen back at 30.8.

- **The sound is usable about 1.5 ms after FM is back.** From 30.8 to 32.3 the frequency is nearly held, whatever we send (spread 290 Hz); then it follows, and has settled by 33.5 (M).
- **Starting earlier costs little.** The same 13 s call with the recorded errors of the start added as well (S), first symbol at:

| | 33.1 (as above) | 32.8 | 32.5 | 32.2 | 31.9 | 31.5 |
|---|---|---|---|---|---|---|
| Speech frames repeated, of 666 | 0 to 1 | 4 | 5 to 6 | 1 | 4 to 5 | 2 to 4 |
| Bits corrected | 225 to 255 | | | 314 to 357 | | 295 to 343 |

- **The carrier's edge with FM sooner after the keying bit** (M, KEY, 45 kHz wide, no sound), peak against the burst's mean:

| FM after the keying bit | 0.5 ms | 1 ms | 1.5 ms | 2 ms |
|---|---|---|---|---|
| Highest level (1 = steady carrier) | 1.78 | 1.59 | 1.20 | 0.97 |
| Against the burst's mean; the mask allows +4 dB before the first symbol | +6.4 dB for 0.1 ms | +5.4 dB | +3.0 dB | |

- Level in the burst with the first symbol at 31.5: -2.5 dB at its start, +0.9 dB at most. The mask allows -3 to +1.

**Tried on the radio (M, TX TEST 0.4.0, plan SLOTS, 260 bursts with noise, 434.400 MHz, lowest power, 2027-01-02):**

- **The radio can be keyed and released without any carrier.** In the second before the first wanted carrier and in the 2.5 s after the last, nothing above the receiver's noise (-35 dB over 0.5 ms; the recording can't see lower).
- **The edges fall on a grid of 0.5 ms.** The FPGA takes over what was sent with the next step, not at once:

| Asked: keying bit before FM | On the air | Highest level against the burst's mean |
|---|---|---|
| 0.5 ms | none in the first 50 bursts: the carrier jumps up with FM; 0.5 ms in the other 15, FM 0.5 ms later | +5.4 dB, above +4 for 0.04 ms |
| 0.75 and 1 ms | both 1.04 ms | +4.9 dB, above +4 for 0.02 ms |
| 1.5 ms | 1.54 ms | +2.4 dB: within the mask |

- The reason for the change after 50 bursts (I): stock sends queued words one at a time, 35 us or a little more apart, so the commit of a longer change leaves later. Ours was due right at a step, and a small shift in the interrupt moved it to the next. **In a call that would put the burst 0.5 ms off its sound.** The same grid explains why stock's CW dots vary by 0.5 ms.
- **The FPGA says which commit it has:** `0x040007E8`, low 4 bits, repeats the number written to `+0x73c`. Stock checks it before it trusts a reading (`0x200FC70C`, `0x200FCB34`). So an app can find the steps itself, in receive too, and keep away from them. **M (TX TEST 0.5.0, plan GRID, in receive, three runs, one of them after a power cut):** the number appears in steps of 0.5 ms too, and each time a step lay within about 40 us after a tick of our 0.25 ms timer. So chance decided which tick saw it: only 339 to 484 of 512 probes agree with one place.
- Stock does its own work with the FPGA every 0.5 ms (O): the timer's interrupt `0x20005C74` comes every 0.25 ms and counts in the byte `0x20410006`; on even counts it calls `0x200EC738`, `0x201050F8` and the status request `0x200FC770`. Our code runs later in the same interrupt. We took this for the cause of the steps; the next point speaks against it.
- **Sending on stock's odd ticks is not enough (M, TX TEST 0.6.0, 2027-01-02).** GRID before it read STEP 268/255, so 0.25 ms of room on either side. In SLOTS some time later, at 10 W, the fall and the change to FM still came 0.5 ms late from about burst 175 of 261 on, after some going back and forth from burst 169; the mark came late in the whole last part (burst 196 on). Between those points each edge keeps its place within 0.01 to 0.03 ms, and the steps keep time with the HackRF's clock to 0.1 ppm.
- **The steps drift against the processor's timer by -13.3 us a second (M, TX TEST 0.7.0, GRID read over USB for 108 s, 2027-01-02).** 6,771 probes, none lost or spoilt; one straight line explains 93.5 % of them, and no stretch of 8 s lies more than about 12 us off it. The same place comes round every 38 s, so no fixed tick of the timer can work. The late edges of the 10 W run fit this: they came one after the other as the step passed them (I). Pause between two queued words 38.8 us; the FPGA's answer shows a commit about 199 us later than writing alone explains. All of it matters for an edge (measured with 0.8.0, below).
- **The sound runs on the same clock as the steps (M):** the noise of SLOTS keeps its place against an even 60 ms to -0.4 +- 0.35 and +0.3 +- 0.33 ppm in two recordings, and the edges do so too. So a burst's edges and its samples stay together for good once both are counted in steps (0.5 ms = 24 samples, a frame of 60 ms = 120 steps); only the choice of the tick has to follow the drift.
- Remedy, **built as TX TEST 0.8.0, works on the radio (next point):** the app follows the steps with commits that change nothing, as GRID does, plans the edges in steps, and sends each one on the tick that reaches the FPGA about the middle between two steps. Known to 0.1 us a second, the line stays good for minutes without new probes.
- **With that no edge slips any more (M, TX TEST 0.8.0, SLOTS at 10 W for 20 s, 2027-01-02):** all 260 falls and the last 195 marks came at their step, within 0.01 and 0.02 ms, in the recording; the app itself counted 785 edges, none late, and lost no sound. The run was long enough for a step to move 220 us against the timer, not for a whole turn of 38 s (I: the rest follows from the same method, which followed GRID's 108 s through almost three turns on the PC).
- **The FPGA's answer tells the truth about the carrier (M, same run):** in the first 65 bursts 0 to 12 extra words went out before the mark, to push it over a step. In all 65 the recording shows the same step as the FPGA's answer, also where five bursts with the same number of words lay right at the limit and only the last went over it. So the 199 us belong to the change itself, and the app can check each of its edges without a receiver.
- **Levels and peaks are as in the 10 W run before:** +4.0, +3.9 and +2.3 dB before the first symbol with 1, 1.5 and 2 ms from the mark to FM; first ms of the burst -0.5 to 0.0 dB.
- **A second run, 8 minutes later, gave the same (M):** no edge at another step, 65 of 65 in agreement with the FPGA's answer, though the sweep met its steps at other places, and the same levels within 0.1 dB.
- **At 50 W (M, SLOTS at 100 % for 20 s, HackRF not overloaded, 2027-01-02):** no edge at another step (within 0.02 ms), 65 of 65 in agreement with the FPGA's answer, no sound lost. The peak before the first symbol is smaller than at 10 W: +2.2, +2.1 and +1.6 dB with 1, 1.5 and 2 ms from the mark to FM; the first ms of the burst is at its mean within 0.05 dB. The mark's half level comes 0.1 to 0.2 ms earlier than at 10 W. Sound against edges 22.42 ms.
- **Sound against edges: 22.54 and 22.50 ms in the two runs at 10 W, so two samples apart (M), 22.42 at 50 W.** It was 21.62 (0.4.0), 21.73 (BURSTS, 0.3.0) and 22.06 ms (0.6.0) before; those versions counted from the processor's tick, 0.8.0 counts from the step. That explains most of their scatter (I). A call can use 22.5 ms as a constant; a symbol lasts 0.21 ms. Whether the 0.1 ms at 50 W is the sound or the shape of the fall, whose half level is the reference, is open. Not tried: after the radio's power was cut, and on another day. A recording with an overloaded HackRF is no good for this: it showed 21.69 ms, and the two clean recordings clipped in the computer give 21.82, because a clipped carrier seems to fall later.
- **At 10 W the bursts are better than at the lowest power (M, same recording):** the level in a burst's first ms is 0.0 to 0.7 dB below its mean (the climb of 3.3 dB is a matter of the lowest power), the peak before the first symbol is +4.0, +4.0, +3.9 and +2.1 dB for 0.5, 1, 1.5 and 2 ms from the mark to FM. No carrier before the first and after the last burst, as far as the low gain shows (-52 dB).
- **The sound behaves as in BURSTS, whatever the lead:** the errors after FM are the same. The 13 s call simulated with the filters and errors of this recording alone (S; two calls, three draws each, 666 speech frames):

| First symbol after FM | 0.7 ms | 1.1 | 1.4 | 1.7 | 2.3 |
|---|---|---|---|---|---|
| Speech frames repeated, 1.5 or 1 ms lead | 1 to 8 | 6 to 12 | 6 to 11 | 4 to 14 | 1 to 4 |
| carrier together with FM | 2 to 9 | 6 to 14 | 2 to 11 | 6 to 14 | 0 to 1 |

- The sound lay 0.1 ms earlier against the gaps than in BURSTS. The app ties it to its own clock, not to the steps, so this can differ from one transmission to the next.
- **So (I):** keying bit 1.5 ms before FM, first symbol 0.7 ms after it: the carrier begins 2.2 ms before the burst, within the 2.5 ms between the slots, with the peak inside the mask and about 1 % of the speech lost. The mask's 1.5 ms is missed by 0.7 ms, at less than half the level. With the carrier together with FM it would be 0.7 ms, but with a peak 1.4 dB too high and a sudden edge, whose width in frequency hasn't been looked at.

## What the DMR standard asks for

Read in ETSI TS 102 361-1 V2.7.1 (May 2026; "1:" below) and 102 361-2 V2.5.1 (May 2023; "2:").

**Listening between our own bursts is not required.** Every radio must implement only the "feature not supported" answer; all other services are optional (2: 5). Listening while sending serves the reverse channel, by which another radio can ask us to stop (1: 5.1.5, 2: 6.3). Timing may be renewed during a call, but needn't be (1: 10.2.3.1.3). But a radio that doesn't listen can't be stopped, not even by the emergency command, which one that hears it must obey whatever its settings (2: 6.3.4).

| Required or described | Where | This radio |
|---|---|---|
| **Before sending through a repeater:** hear it, find its timing, match the colour code, know the slots. A signal on the frequency isn't enough | 1: 5.2.2.2.1 | yes, `dmr-rx` does it |
| Polite: don't send while the slot is busy. The CACH's AT bit says so, one slot ahead | 1: 4.5, 5.2.1.6 | yes; AT still to be read from bits `dmr-rx` already has |
| Repeater asleep: one wake-up burst, then listen up to 360 ms for its sync; 2 tries suggested, then give up | 1: 5.2.2.2.4, F | should work, not tried: stock keys up in 15 to 100 ms and lets go in 15 to 50 ms (O) |
| **In the repeater's hang time: send one voice header, go back to receive, and send on only when the repeater repeats it with our ID** (180 ms to wait, 360 ms for linked sites; the repeater holds the place for 720 ms) | 2: 5.1.1.6.2, A.1 | probably, same turn-round times. This is the standard's own "does it take us", and it comes before the speech |
| Direct mode: check the level for at least 40 ms before sending. No common timing needed | 1: 5.2.1.1, 5.2.1.3, F.1 | yes |
| A limit for the length of an over | 2: 6.1 | yes |
| **Power: from 1.5 ms before the burst's first symbol to 1.5 ms after its last; below -57 dBm outside of that; -3 to +1 dB of the average within it** | 1: 10.2.3.1.1 | nearly, by calculation, below |
| Radios that do support the reverse channel through a repeater: on the other frequency within 6.25 ms | 1: 10.2.3.3 | **no.** The antenna switch stays in transmit; its line `UTXS` (70 cm, diodes) comes from the sub CPU IC311 (N), whose program we don't change. 2 m has a relay. SUB can't receive on the band MAIN sends on |

**The power mask is the harder condition, not the listening:**

- Bursts of the two slots are 2.5 ms apart. Our carrier can come up 2.2 ms before the first symbol with a clean edge (the mask says 1.5), so it leaves the other slot alone ("How close to the burst").
- **Keying up must not show either.** Stock's own start and end of a transmission would put a carrier over both slots for tens of ms. **Solved (M):** with the FPGA in CW mode without the mark for that time there is no carrier.
- **Nothing is left in the gaps at the lowest power, as far down as we can see (M, 2027-01-02).** SLOTS recorded again with 44 dB more gain in the HackRF, whose overload in the bursts doesn't matter. Against the carrier, whose level comes from the recording before (gains as set, so within a few dB): at most -77 dB in 12.5 kHz and -88 dB in 80 Hz at the carrier's frequency, the same as before anybody keyed the radio. It holds in the dark second after keying, in 244 gaps from 0.5 ms after the edge has passed -25 dB, and after the last burst. At 0.5 W (+27 dBm), -57 dBm means 84 dB down: met by a leftover carrier, 7 dB short of proof for noise over the whole channel. At 10 W it takes 97 dB, at 50 W 104 dB.
- **Nor at 10 W (M, TX TEST 0.8.0, SLOTS with 44 dB more gain, 2027-01-02):** 1 to 26 ms after the fall, over 258 gaps, at most **-97.2 dB** in 12.5 kHz (average noise 0.03 dB over that before keying, two standard deviations added); 80 Hz at the carrier's frequency -102 dB, the same as before keying. In the first ms the limit is only -90 dB, because there is less to average, not because anything was seen. So the 97 dB are met on average over the gap, just. Limits of the method: the HackRF hears the radio through the air, so carrier and leftover may not reach it by the same path as a connected receiver; the carrier's level comes from the recording before. Again all edges at their step.
- **Nor at 50 W (M, same with 50 dB more gain than its level recording):** 258 gaps, 1 to 26 ms after the fall: 0.07 dB *under* the noise before keying, by statistics at most -105.2 dB in 12.5 kHz. The receiver's noise itself isn't known better than about 0.1 dB, which is -103 dB here, so the 104 dB for noise over the whole channel are met about as far as this can be shown. A leftover carrier (80 Hz at its frequency) is at most about -113 dB. In pieces of 0.5 ms the noise stays flat until the mark of the next burst.
- **Pulses in the recordings are not ours (M):** 0.25 to 0.5 ms long, every 50 ms, over the whole 2.88 MHz, about 12 dB over the noise in 8 kHz. They are also there when the radio only receives, and at 437.6 as at 433.9 MHz. In the gaps single lines of them looked stronger, 3.3 kHz below the carrier by 20 dB, at 0.5 W as at 10 W. Source not known (the radio, the computer, something else in the room). Cut out for the numbers above; the analysis at the lowest power had missed them. Redone without them, 0.5 W gives at most -84 dB (5 to 15 ms; later parts hold the handheld that was on the air then).
- Within the burst the level climbs by 3.3 dB. The mask allows 4 dB in all, but only 1 dB above the average: about at the limit.

**So:**

- **Direct mode (simplex)** has no other slot to disturb in its plain form, and asks for listening before sending only. Nothing found so far stands against it except the mask's letter.
- **A repeater** only when the mask is met and the header-first procedure works. Sending on without hearing the repeater is then within the standard.
- The app must refuse to send without the repeater's signal, the right colour code and a free slot; give up after 2 wake-ups; in hang time wait for its own header to come back; stop after a fixed time; say after each over whether the repeater's hang time carries our ID.

## Patent

The pages of Google Patents, 2027-01-01 (not a legal opinion): Europe EP1465158 and EP1748425, "expired", 26 March 2024. USA [US8359197](https://patents.google.com/patent/US8359197B2/en) "active" until 20 May 2028. So no built app with the encoder for others; build from source at home, as with the decoder's tables.

## Order of work

1. **Done. On the PC:** microphone recording → encoder → frames → waveform → our own receiver. No radio.
   Also done: sent by a HackRF at its lowest gain, received by a handheld.
2. **Done. Stock firmware, dummy load, lowest power, recorded by a HackRF:** (a) D-STAR: long runs of equal bits keep their deviation, so B. (b) CW at 48 WPM with 2 ms rise time: edges 1.3 to 1.6 ms, nothing left in the gaps.
3. **Done. A small test app, same set-up, stock D-STAR as the signal ([ic9700/tx-test](../ic9700/tx-test/README.md)). Bit 4 is the gate, with a slow start; the first value is the amplitude, and too small.** The questions were: (a) bit 4 off and on every 30 ms: does the carrier follow, how steep, how exact; (b) bit 16 and the rise time the same way; (c) the first and third value of `12 30` changed: which one is the amplitude, and does the deviation reach 3.2 kHz. All three needed the main CPU only.
   Then done: the main CPU's words don't explain the climb; the way into `DR_MOD` is found.
4. **KEY done: CW's edges work in FM. LEVEL done: B ends at 1.45 kHz. SOUND done: filter and headroom of A are good enough by calculation.** KEY again: FM 2 ms after the keying bit, and the sound path changes with the mode, 22 ms late. BURSTS done: the path's filters within a burst, good for DMR by calculation. SLOTS done (0.4.0): carrier 2.2 ms before the burst, keying without a carrier, a grid of 0.5 ms. GRID done (0.5.0): the steps lie right after our ticks. The gaps are clean at the lowest power. SLOTS of 0.6.0 at 10 W: level and peak better than at the lowest power, but edges still slip by 0.5 ms; the steps drift against the timer by 13 us a second, steadily (GRID over USB, 0.7.0). TX TEST 0.8.0 follows them: SLOTS at 10 W without a single late edge, and the FPGA's answer agrees with the carrier. At 50 W the same, with smaller peaks. The sound's delay after the edges is 22.42 to 22.54 ms in three runs. Gaps: nothing left at 10 W (at most -97 dB, 97 asked) and at 50 W (about -103 to -105 dB, 104 asked). Not looked at: the DSP's own program and the FPGA's contents.
5. **First try done, works with losses:** a finished call from a file, corrected on the PC, through `DR_MOD` with the gaps: bursts into the dummy load, recorded and decoded by our receiver, then by a handheld. This is the proof of A.
   **First call on the radio (TX TEST 0.10.0, plan CALL, 10 W, dummy load, 2027-01-02; private call, computer voice, 12.5 s):** a DP4800 in simplex took the call and played it, not cleanly by ear. The HackRF's recording in our receiver: 207 of 208 bursts found, colour and call data right, 7 bursts bad, **220 of 609 speech frames repeated and 5 muted**. No edge slipped (626), no sound lost. So A works from end to end, and bursts, timing and edges are good; the symbols aren't yet.

   Why so much more than calculated (0 to 5 of 600), from comparing the recording with the prediction:

   - **The limiter (M, model fitted):** the file asked for 6 to 9 kHz deviation in the first 2 ms of each burst. The path then had only 0.5 to 0.6 of its level and came back over the burst. The limiter's model alone explains about a third of the losses.
   - **Sound above 3.3 kHz (I):** a fifth of the file's power was there, where the path hadn't been measured and the calculation took it for silent. The radio let some of it through.

   **Second call (same set-up, same day; nothing above 3.3 kHz, less deviation in the gaps):** 207 of 208 bursts, 4 bad, **93 of 579 speech frames repeated and 2 muted**, where 10 to 16 had been calculated. No edge slipped (626), no sound lost. The limiter was still at work in two thirds of the bursts, from two places that the tool didn't look at:

   - **The seam between two bursts' inputs** (1 to 2 ms at 63 ms on the clock): up to 9.4 kHz in some bursts, and the limiter's look ahead turned down the end of the burst before. Gain x peak 4.2 to 4.4 kHz.
   - **Low notes after the change to CW:** the correction used notes below 150 Hz three to five times as strong as the noise that the path was learned from.

   Wherever the limiter was not at work, the level was right within 1 %.

   **Third call (same set-up, same day; seam covered, whole sound below 3.3 kHz from 16 to 42 ms):** 207 of 208 bursts, 4 bad, **83 of 612 speech frames repeated**, 15 to 22 calculated. No edge slipped, no sound lost.

   - The seam is solved: after 46 ms the limiter is out in nearly every burst.
   - At 36 to 40 ms it was still at work in 61 % of the bursts. Where it wasn't, the error is only 50 to 60 Hz.
   - **The limiter hears the low notes after the change to CW from about 65 Hz up, 80 to 200 Hz most, and nothing below.** The third file had notes below 65 Hz that cancelled those above for the tool, but not for the limiter. Fitted to calls 2 and 3 together (error 0.20 without a limiter, 0.125 with it, 0.086 at best); the exact form isn't settled.

   **The fourth file, not yet sent:** `call_file.py` keeps the sound below the limiter for four such forms at once (`HEARS`), and uses a smaller input. Its check: 74, 65 and 43 frames lost for the three calls sent (225, 95 and 83 in reality), and **17 to 25 of about 600 for the new files, with 1 or 2 bad bursts**, limiter never at work (S; two voices, three sets of errors each).

   **How the files are made (`ic9700/dmr-tx/test/call_file.py`).** The path was learned again from both SLOTS recordings at 10 W (0.8.0). Found on the way:

   - **The sound stops with the command that ends the carrier (M, both powers):** at 59.25 ms in the clock of "The sound path within a burst", 0.75 ms before the level is at half. The last symbol ends at 59.7. So the plans so far would have lost the last two or three symbols of each burst; CALL holds FM for one step (0.5 ms) longer. The carrier is then gone about 0.9 ms before the other slot's first symbol, where the mask asks for 1.0.
   - **The limiter has to be kept in mind between bursts too.** The correction may send anything while the carrier is off, and asked the path for up to 15 kHz just before a burst, 3.4 times the limiter, which stays turned down for a while after an overload. The first file was held to 4 kHz there and around the change at 53 ms only, which wasn't enough (above).
   - The first symbol still comes while the path starts up: errors of 370 Hz from 32.25 to 32.75 ms, where 648 is a wrong decision.
   - **The first file by calculation, without the limiter (S; three computer voices of 12 to 15 s, recorded errors added, our receiver):** all 654 bursts good, all call data right, 0 to 5 of 600 speech frames repeated in each try. Largest input 0.7 of what the path takes.

   **The time of the slot is done** (two runs, below). The question was: receive and transmit delays of the radio together, to within a few tenths of a ms (the standard leaves 1 ms for distance and clocks together). Idea: a handheld sends a simplex call, the radio takes the timing from it and puts its bursts into the handheld's gaps, into the dummy load; one HackRF recording shows both. **Built as plan TIMING in TX TEST:** the syncs found in `DX_IF` are counted in the FPGA's steps, which should share their clock with the IF's samples (I; the app reports over USB if they part). The recording gives the one number still missing, the radio's delays in both directions together; `radio_analyse.py timing` finds it.

   **First run on the radio (0.9.0, 10 W, dummy load, a DP4800 in simplex, 2027-01-02):** locked on the handheld, no edge slipped, no sound lost, and a burst of ours in all 182 places between the handheld's. **The middle of our bursts came 1.548 ms after the middle between two of its**, the thirds of the run within 0.003 ms of each other. 0.9.1 sends that much earlier.

   **Second run (0.9.1, same set-up, HackRF not overloaded, 2027-01-02): the middle of our bursts is 0.010 ms before the middle of the gap ✅**, the thirds of the run within 0.004 ms, 182 of 182 places, no edge slipped (551), no half of the IF missed. So the radio's delays in both directions together are 1.55 ms, in two runs on one day, at 10 W, in FM with FIL1. Not tried: another day, 50 W, another filter.

   About the first run:

   - The app lost count of the IF in that run: 727 halves of the buffer missed before the transmission, and the count moved by 789.9 samples during it (22 halves less 2.1 samples). In the second run it moved by 2.00 samples in all, so IF and steps share their clock ✅; where the 2 samples come from is open.
   - Cause (I, reproduced in the emulator, test `missed`): the app waited for the DMA's bit "a half is done". Stock's handler runs a little after the app's in the same interrupt and clears the bit, also for a half that ended in between. Two lost in a row aren't noticed: 72 samples, 1.5 ms. 0.9.1 goes by which half is being filled; stock can't change that.
   - The lock wasn't hit: the second run confirms the 1.548 ms.
   - Not seen in either recording: our carrier's edges, hidden by the stronger handheld.
6. Direct mode or a hotspot at lowest power. First calls through a repeater: a short one to a local talkgroup that isn't passed on to the network, then a private call to the network's parrot, which repeats the speech back. A repeater only when the standard's power mask is met and the header-first procedure works ("What the DMR standard asks for").

The transmit app should be separate from `dmr-rx`, which has no transmit permission and should stay so. Needed from the user: own DMR ID in the settings, and a yes before each new kind of transmission.
