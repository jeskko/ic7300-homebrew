# DMR RX for the IC-9700

Shows who talks on a DMR channel: colour code, both time slots, group and radio numbers, privacy flag. **Receive only, no voice yet.**
**Not tried on a radio.** Tested on a PC and in an emulator, with one recording from a real IC-9700.

For **Japanese firmware 1.50** only, because it is an app for JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps), which is made for that version. E radios and 1.60 don't take it.

| File | |
|---|---|
| `src/dmr.c`, `src/dmr.h` | the receiver, plain C, no radio in it: IF samples in, calls out |
| `src/main.c`, `module.toml` | the app: takes the IF, runs the receiver, draws |
| `if-hook.patch` | adds the hook `if.rx` to ic_cfw_apps: the firmware's own call at 0x20005cf0, just after its hook `audio.rx` in the same interrupt |
| `test/host.c` | runs the receiver on a recording |
| `test/emulator/` | builds and runs the app in JJ1BBY's [ic705-emulator](https://github.com/JJ1BBY/ic705-emulator), on Linux |

How the IF reaches the main CPU: [ic9700-hardware.md](../../notes/ic9700-hardware.md#dx_if-the-receivers-if-at-the-main-cpu-firmware-150).

## Build and test

Needs `arm-none-eabi-gcc`, Python 3.14 and your own `9700J150.dat`; `cmake` for the emulator; `bwrap` is used if it is there, to keep other people's code off the network and out of your files.

```
ic9700/dmr-rx/build.sh 9700J150.dat                              # -> scratch/dmr-rx/card/
ic9700/dmr-rx/test/emulator/run.sh RECORDING.wav                 # the app in the emulator
cd ic9700/dmr-rx && gcc -O2 -o /tmp/dmr test/host.c src/dmr.c -lm && /tmp/dmr RECORDING.wav
```

A recording is the radio's USB sound with "USB AF/IF Output" set to IF (48 kHz, two channels). Radio numbers are hidden in the tests' output unless `SHOW_ID` is set; recordings and screenshots do contain them.

## Use

Hold QUICK for a second and choose DMR RX; choose it again to stop. Mode FM, filter FIL1. Dualwatch must be off: with two bands on the screen the app has no room.

- **Top line:** frequency, colour code, repeater or handheld. **S1, S2:** the slots. Below: the last two calls.
- **Small print:** frequency offset (Hz), deviation (1944 is right), symbol error, embedded messages right/wrong, bad bursts. Then the word that carries the signal, syncs and peak level of both words, CPU time used, samples lost. Tuning starts the counters again.
- **RECORD** saves 4 seconds of both words to the card as `IC-9700/IFhhmmss.RAW` (16 bit, 48 kHz, 2 channels), for the PC.

## Results so far (2026-12-31)

| | |
|---|---|
| PC, recording of 20 s | all 43 embedded messages and 3 headers right, symbol error 0.10; no sync in 2 minutes of noise |
| Emulator, same recording | the same call; no sample lost; 14 % of the emulated CPU for two receivers. A real Cortex-A9 needs more time per instruction than the emulator counts |
| Way back | firmware on side B, stock on side A, POWER held at switch-on: back in stock, side A untouched. In the emulator only |

## On a radio: what is known and what is not

- **The word that carries MAIN** differs between the stock code (first) and what others saw on a radio (second), so the app listens to both.
- ic_cfw_apps has been written to one real IC-9700, by its author, from a build slightly different from the public one.
- **Write it from stock 1.50**, never from the modified side: the update overwrites the side that is not running. Don't use the build options that change the boot loader; `build.sh` doesn't.
- **Back to stock:** switch off, switch on with POWER held until about 3 s after the screen appears. Leave the SD card in: without one the switch is made, but the radio restarts only after up to a minute (cutting its DC power then does the same). Its author has not tried this on a real IC-9700. The pin is right: P1_5 is `PWRK` in the schematic.
- If the modified side doesn't reach the main screen, there is no known way back without opening the radio.

The app has no permission to transmit, tune or change settings. The framework around it can transmit for other apps, so build it with this app alone, as `build.sh` does.

MIT. ic_cfw_apps' core and SDK are MIT, its build tool and the emulator GPL-2.0; nothing of theirs is copied here.
