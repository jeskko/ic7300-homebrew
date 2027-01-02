# DMR voice, sending side: works from a PC and a HackRF

Speech → speech encoder → DMR call → signal, checked with our own receiver ([dmr-rx](../dmr-rx/README.md)). **A real handheld received a call made with this, sent by a HackRF. Nothing here runs on the IC-9700 yet**, and only `radio_capture.py` can transmit. What the radio would need: [notes/ic9700-dmr-tx.md](../../notes/ic9700-dmr-tx.md).

| File | |
|---|---|
| `src/tx.c`, `tx.h` | the call: link control, error correction, bursts, 4-level signal, edges of a burst. Plain C without allocation, meant to run on the radio later |
| `test/run.sh` | builds and checks everything, 10 to 30 s |
| `test/chain.c` | speech file in, call out: as the radio's IF, as frequency, as IQ |
| `test/bursts.c` | takes a real recording, builds each of its bursts again and counts the bits that differ |
| `test/fm_path.py` | sends the call through the IC-9700's normal FM path as measured (`tools/dmr/ic9700_fm_path.txt`), with correction |
| `test/call_file.py` | the same with the path at each moment of a burst, learned from recordings of tx-test's plan SLOTS: makes the file for its plan CALL, checks it against the recorded errors, and turns a recording of the radio into something our receiver reads |
| `test/to_hackrf.py` | makes a file for `hackrf_transfer` from the IQ. Only the file |
| `test/radio_capture.py` | the two recordings of a stock IC-9700 that the notes ask for: D-STAR and fast CW, the radio run over USB, a HackRF recording. **The only file here that can make a radio transmit**, and only with `--transmit`. Dummy load! Used once each on a real radio, 2027-01-01 |
| `test/radio_capture_test.py` | the same against a pretended radio, with faults |
| `test/radio_analyse.py` | what those two recordings say: response of the D-STAR input, edges and gaps of the CW dots. `gate`, `level`, `key`, `sound` and `bursts` are for those with [tx-test](../tx-test/README.md) |
| `test/radio_analyse_test.py` | those five on made signals |

```sh
MBELIB_NEO=~/src/mbelib-neo ic9700/dmr-tx/test/run.sh [SPEECH] [RECORDING.wav]
```

Needs a built [mbelib-neo](https://github.com/arancormonk/mbelib-neo) (the encoder), mbelib's tables as `dmr-rx/build.sh` fetches them, `ffmpeg`, numpy and scipy, and `espeak-ng` if you give no speech. Decoded speech goes to `scratch/dmr-tx`.

## Results, 2027-01-01

| Check | Result |
|---|---|
| Our bursts against a real repeater's | 658 of 658 the same, bit for bit: headers, terminators, idle, voice A to F with the link control in them. The speech bits themselves are copied. First superframe left out, its call isn't known yet |
| Against a real handheld's voice calls | 4 calls, 435 bursts, received weakly off the air in August 2026: 370 the same, in the others 80 bits differ in all, scattered as reception errors are. Such a call: 3 headers, superframes of 6 bursts, 1 terminator. Only the structure was looked at, the speech wasn't decoded |
| Speech bits coded for the air | as mbelib-neo does it, 0 bits differ |
| Call from a handheld, in direct mode, from a repeater | all received by `dmr-rx`, no bit to correct. Deviation 1.90 kHz and error 5 %, as for a real handheld |
| Another decoder, independent of ours | repeater call: all link control right. Handheld call: only 14 of 27 found, one of them wrong; its clock drifts in the gaps. It doesn't know direct mode |
| Length of a burst | 28.4 ms at half amplitude, edges 0.7 ms. A real handheld: 29.0 ms, rise 0.3 ms, fall 0.4 ms |
| Speech, encoded and decoded | loudness over time correlates 0.99 (recorded voice) and 0.96 (espeak) with the original |
| HackRF file, taken back down | the same bursts |
| Through the IC-9700's FM path as measured | calculation: 3 of 666 speech frames lost, 3 to 12 when the filter is 3 % off. Needs the balanced bursts (`tx_balance`, `chain ... CENTRE WIDTH`) |
| **On the air** | 434.400 MHz, private call of 17 s from a HackRF at its lowest gain: the handheld played it to the end, speech clear (computer voice, one call, one handheld) |

`test/air_files.sh` makes a file that sends one recording three times, to compare encoders by ear: old mbelib-neo, new one, new one with balanced bursts. With mbelib-neo 2.6.16 all tests pass as with 2.4.0.

**On the air, 2027-01-02:** such files sent by the HackRF with three computer voices, one old-fashioned (espeak-ng) and two natural ones (Piper: Ryan, Lessac), 12 to 14 s a call. The handheld, a Motorola DP4800, played every call to the end. Its speaker was recorded with a microphone and compared with the speech that went in (STOI, a measure of intelligibility from 0 to 1; only the differences count, the small speaker and the room lower all values):

| Call | espeak-ng (1) | Ryan (2) | Lessac | Our own decoder: espeak-ng, Ryan, Lessac |
|---|---|---|---|---|
| mbelib-neo 2.4.0 | 0.779 | 0.819 | 0.852 | 0.809, 0.898, 0.911 |
| 2.6.16 | 0.814 | 0.824 | 0.865 | 0.827, 0.896, 0.897 |
| 2.6.16, balanced bursts | 0.799 | 0.842 | 0.852 | 0.819, 0.882, 0.883 |

(1) The sound mixer processed this recording (dynamics, perhaps more), so its differences prove little. By ear, 2.6.16 with and without balancing was better than 2.4.0 there, and all three were readable.
(2) The recording level was still being adjusted during the first two calls.

- **With the natural voices the handheld shows no certain difference between the three:** 2.6.16 against 2.4.0 +0.008 (95 % range -0.003 to +0.019), balanced against not +0.002 (-0.010 to +0.014).
- **So balanced bursts do no measurable harm on a real handheld.** Our own decoder sees a small loss, 0.013. STOI measures how well speech is understood, not how pleasant it sounds. By ear there was no major difference between the three either.

Not checked: human speech, group calls and other handhelds on the air, a repeater, and the encoder's load on the radio's CPU. On a PC it takes 2.7 times as long as our decoder.

## Licence

This code: MIT. mbelib-neo is GPL-2.0-or-later, so a program linked with it (`chain`, or a later app) is GPL. Patents: see the notes; don't hand out built programs with the encoder.
