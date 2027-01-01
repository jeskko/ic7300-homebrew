# DMR RX for the IC-9700

Shows who talks on a DMR channel (colour code, both time slots, group and radio numbers, privacy flag) and plays the speech. **Receive only.**
**Not tried on a radio.** Tested on a PC and in an emulator, with one recording from a real IC-9700. Nobody has heard it from the radio's speaker yet.

For **Japanese firmware 1.50** only, because it is an app for JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps), which is made for that version. E radios and 1.60 don't take it.

| File | |
|---|---|
| `src/dmr.c`, `src/dmr.h` | the receiver, plain C, no radio in it: IF samples in, calls out |
| `src/voice.c`, `src/voice.h` | the voice decoder (AMBE+2, 3600 bit/s with error correction), plain C: 72 received bits in, 20 ms of sound out |
| `src/main.c`, `module.toml` | the app: takes the IF, runs the receiver, plays the speech, draws |
| `hooks.patch` | adds two hooks to ic_cfw_apps: `if.rx`, the firmware's own call at 0x20005cf0, just after its hook `audio.rx` in the same interrupt; `play.route`, its question "is the voice player on?" at 0x20054f40 |
| `test/host.c` | runs the receiver and the decoder on a recording |
| `test/emulator/` | builds and runs the app in JJ1BBY's [ic705-emulator](https://github.com/JJ1BBY/ic705-emulator), on Linux |

How the IF reaches the main CPU, and the sound the speaker: [ic9700-hardware.md](../../notes/ic9700-hardware.md#dx_if-the-receivers-if-at-the-main-cpu-firmware-150), sections `DX_IF` and `DR_PLY`.

**The voice tables are not here.** `build.sh` fetches them from [mbelib](https://github.com/szechyjs/mbelib) (ISC licence); the rest of the decoder is our own. `NO_VOICE=1` before the command builds the app without speech.
The codec may still be covered by a patent where you live: US 8,359,197 was granted in 2013, and one list gives May 2028 as its end (not checked).

## Build and test

Needs `arm-none-eabi-gcc`, Python 3.14 and your own `9700J150.dat`; `cmake` for the emulator; `bwrap` is used if it is there, to keep other people's code off the network and out of your files.

```
ic9700/dmr-rx/build.sh 9700J150.dat                              # -> scratch/dmr-rx/card/
ic9700/dmr-rx/test/emulator/run.sh RECORDING.wav                 # the app in the emulator
cd ic9700/dmr-rx && gcc -O2 -I ../../scratch/dmr-rx/mbelib -o /tmp/dmr test/host.c src/dmr.c src/voice.c -lm
VOICE=/tmp/voice /tmp/dmr RECORDING.wav                          # the receiver on a PC; speech to /tmp/voice1.wav, voice2.wav
```

A recording is the radio's USB sound with "USB AF/IF Output" set to IF (48 kHz, two channels). Radio numbers are hidden in the tests' output unless `SHOW_ID` is set; recordings, speech files and screenshots do contain other people.

## Use

Hold QUICK for a second and choose DMR RX; choose it again to stop. Mode FM, filter FIL1. Dualwatch must be off: with two bands on the screen the app has no room.

- **Top line:** frequency, colour code, repeater or handheld. **S1, S2:** the slots. Below: the last two calls.
- **Small print:** frequency offset (Hz), deviation (1944 is right), symbol error, embedded messages right/wrong, bad bursts. Then the word that carries the signal, syncs and peak level of both words, CPU time used, samples lost. Tuning starts the counters again.
- **VOICE** button: AUTO plays the slot where somebody talks first, S1 and S2 only that slot, OFF nothing. Orange while it plays. Encrypted calls stay silent.
- With the squelch open you may also hear the undecoded buzz: whether the FPGA replaces the received sound with ours or adds them is not known. If it adds them, close the squelch or set a tone squelch (TSQL); as far as we can tell the app receives all the same.
- **RECORD** saves 4 seconds of both words to the card as `IC-9700/IFhhmmss.RAW` (16 bit, 48 kHz, 2 channels), for the PC.

## Results so far (2027-01-01)

| | |
|---|---|
| PC, recording of 20 s | all 43 embedded messages and 3 headers right, symbol error 0.10; no sync in 2 minutes of noise |
| Voice, PC | 780 frames, no bit to correct. Close to what [mbelib-neo](https://github.com/arancormonk/mbelib-neo) makes of the same frames (loudness over time: correlation 0.97). With strong noise added, 338 bits corrected in 675 frames and one frame repeated |
| Emulator, same recording | the same call; no sample lost; speech to the speaker's queue without a gap, the same as on the PC; speaker given back at the end of a call and when the app stops; 16 % of the emulated CPU for two receivers and the voice. A real Cortex-A9 needs more time per instruction than the emulator counts |
| Way back | POWER held at switch-on: back in stock, and it stays so after a power cut. Same with the app on side B and stock on A, and the other way round; boot loader and both sides unchanged. In the emulator only |

## On a radio: what is known and what is not

- **The word that carries MAIN** differs between the stock code (first) and what others saw on a radio (second), so the app listens to both.
- **Speaker:** the app uses the way the stock voice player takes. In the emulator the FPGA gets the same commands as for a stock recording; what the FPGA does with them is not known.
- ic_cfw_apps has been written to one real IC-9700, by its author, from a build slightly different from the public one.
- **Write it from stock 1.50**, never from the modified side: the update overwrites the side that is not running. Don't use the build options that change the boot loader; `build.sh` doesn't.
- **Back to stock:** switch off, switch on with POWER held until about 3 s after the screen appears. Leave the SD card in: without one the switch is made, but the radio restarts only after up to a minute (cutting its DC power then does the same). Its author has not tried this on a real IC-9700. The pin is right: P1_5 is `PWRK` in the schematic.
- It doesn't matter which side stock is on when you install: the way back works in both directions.
- The boot loader in the built firmware is the same as in stock 1.50, so the update should leave it alone.
- If the modified side doesn't reach the main screen, there is no known way back without opening the radio.

The app has no permission to transmit, tune or change settings. The framework around it can transmit for other apps, so build it with this app alone, as `build.sh` does.

MIT. ic_cfw_apps' core and SDK are MIT, its build tool and the emulator GPL-2.0; nothing of theirs is copied here. A built app contains mbelib's tables (ISC).
