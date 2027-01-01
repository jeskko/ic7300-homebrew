# DMR RX for the IC-9700

Shows who talks on a DMR channel (colour code, both time slots, group and radio numbers, privacy flag) and plays the speech. **Receive only.**
**Runs on a real IC-9700** (Japanese, 1.50) since 2027-01-01: installing, receiving, smooth speech, RECORD and the way back to stock work.

For **Japanese firmware 1.50** only, because it is an app for JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps), which is made for that version. E radios and 1.60 don't take it.

| File | |
|---|---|
| `src/dmr.c`, `src/dmr.h` | the receiver, plain C, no radio in it: IF samples in, calls out |
| `src/voice.c`, `src/voice.h` | the voice decoder (AMBE+2, 3600 bit/s with error correction), plain C: 72 received bits in, 20 ms of sound out |
| `src/names.c`, `src/names.h` | callsigns, talkgroup and repeater names from lists on the SD card, plain C |
| `src/main.c`, `module.toml` | the app: takes the IF, runs the receiver, plays the speech, draws |
| `hooks.patch` | adds two hooks to ic_cfw_apps: `if.rx`, the firmware's own call at 0x20005cf0, just after its hook `audio.rx` in the same interrupt; `play.route`, its question "is the voice player on?" at 0x20054f40 |
| `test/host.c` | runs the receiver and the decoder on a recording |
| `test/names.py`, `test/names.c` | tests the lists and the filter on a PC |
| `test/dmr_signal.py` | makes the IF of a repeater with any calls on it, for tests without other people's voices |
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
- **Small print:** frequency offset (Hz), deviation (1944 is right), symbol error, embedded messages right/wrong, bad bursts. Then the word that carries the signal, syncs and peak level of both words, CPU time used (receiver + voice), samples lost. GAPS counts holes in the speech. Tuning starts the counters again.
- **Names:** with the lists below on the card, the lines show callsign, first name and group instead of numbers, and the top line the repeater's name.
- **HOLD** stays on the group that is heard, or was heard last, on its slot, until it is pressed again or the frequency changes. It goes before the filter below. On a private call it holds the two stations.
- **Orange** lines are calls you may hear; **white** ones are filtered out.
- **VOICE** button: AUTO plays the slot where somebody talks first, S1 and S2 only that slot, OFF nothing. Orange while it plays. Encrypted calls stay silent.
- A touch on the app's half of the screen stays in the app: the radio's own screen under it, such as the full spectrum scope, doesn't get it. Keys, dials and the upper half work as usual.
- **While a DMR signal is there, the radio's own sound is off**, so the undecoded buzz isn't heard between calls. Without a DMR signal, and with VOICE OFF, the radio sounds as always.
- **RECORD** saves 4 seconds of both words to the card as `IC-9700/IFhhmmss.RAW` (16 bit, 48 kHz, 2 channels), for the PC.

## Names

```
python3 tools/dmr/dmr_lists.py /path/to/card/IC-9700/DMR --near LOCATOR
```

downloads three lists and writes them to the card. The app reads them when it is started. It works without them, or with only some.

| File | | From |
|---|---|---|
| `USERS.BIN` | number → callsign, first name, city; about 320,000 users, 15 MB | [radioid.net](https://radioid.net) |
| `GROUPS.CSV` | `244,Finland`; yours to edit, up to 4096 | [BrandMeister](https://brandmeister.network) |
| `REPEATER.TXT` | Finnish DMR repeaters; yours to edit, up to 256 | [SRAL](https://automatic.sral.fi) |

`REPEATER.TXT` is plain text, so repeaters of other countries are easy to add:

```
[OH0XYZ Town]
rx = 438.0750
cc = 1
group = 9 Local        # a name for this repeater only, before the one in GROUPS.CSV
```

**What is heard** is up to `play` and `mute`, for one repeater or, before the first `[`, for all that have none of their own:

```
play = ts2:9, 244, private, *     # the first is the most important, and cuts into the others; * = everything else
mute = 91, ts1:92                 # not these
```

`play` without `*` means only these. `ts1:` and `ts2:` are for one slot, without them both. With neither line, everything is heard, and who speaks first is heard to the end.
When the app comes into the middle of a call, the group is known after about half a second; with a filter, or HOLD, it is silent until then.

- **Frequency and colour code don't tell repeaters apart:** nearly all in Finland use colour code 1. The first entry that fits is shown, so the list is sorted by distance from your locator. Put yours at the top if it isn't.
- Running the tool again renews `USERS.BIN` and leaves the other two alone. `--force` renews them too, but keeps your `play`, `mute` and `group` lines and the repeaters you added (these go to the top).
  Changes to other lines, to the order and to `GROUPS.CSV` are lost. `--force-all` keeps nothing. Both leave the old files as `.BAK`.
- The radio's small letters are ASCII, so Jyväskylä becomes Jyvaskyla. `shift` is written but not used yet.
- The lists hold people's names and are not in this repository.

## Results so far (2027-01-01)

| | |
|---|---|
| PC, recording of 20 s | all 43 embedded messages and 3 headers right, symbol error 0.10; no sync in 2 minutes of noise |
| Voice, PC | 780 frames, no bit to correct. Close to what [mbelib-neo](https://github.com/arancormonk/mbelib-neo) makes of the same frames (loudness over time: correlation 0.97). With strong noise added, 338 bits corrected in 675 frames and one frame repeated |
| Emulator, same recording | the same call; no sample lost; speech to the speaker's queue without a gap, the same as on the PC; speaker given back at the end of a call and when the app stops; 5 % of the emulated CPU with one band on the screen (the first version: 16 %). A real Cortex-A9 needs more time per instruction than the emulator counts |
| Names | 8,235 users of the real list looked up on a PC, all right; damaged files and a slow card do no harm. In the emulator with a made-up list; on the radio with the real ones |
| Filter, priority, HOLD | in the emulator, with two made-up calls at once; not yet on a radio |
| Touches | in the emulator with the full scope under the app: taps on the buttons and the text change neither the frequency nor the scope (before the fix they did, as a user saw on a radio) |
| Way back | POWER held at switch-on: back in stock, and it stays so after a power cut. Same with the app on side B and stock on A, and the other way round; boot loader and both sides unchanged. That is the emulator; on the radio it worked too |

## On a radio: what is known and what is not

Tried 2027-01-01 on repeaters on 2 m and 70 cm, both strong: symbol error 3 %, all embedded messages right, deviation 1945 Hz.

- **CPU:** 30 % for the receiver and 12 % for the voice, nothing lost, no gaps. The emulator says 3 % and 2 %. The first version took 113 % (emulator: 16 %), lost samples and sounded choppy. The emulator counts instructions; it knows nothing of waiting for memory. Likely causes, not measured one by one: the voice decoder's data was in memory without cache (`ic_alloc` gives pieces under 32 KiB from there), the second, silent word was decoded too, and everything was compiled for size.
- **Speaker:** the radio plays our sound instead of its own: the buzz was heard only between calls.
- **New app, same firmware:** as long as `hooks.patch` and ic_cfw_apps stay the same, a new build needs only its `MODS` folder on the card, no firmware update.
- **The word that carries MAIN** is the first, as in the stock code; the second is all zeros with one band on the screen. Others saw MAIN in the second, so the app listens to both.
- ic_cfw_apps had been written to one real IC-9700 before, by its author, from a build slightly different from the public one.
- **Write it from stock 1.50**, never from the modified side: the update overwrites the side that is not running. Don't use the build options that change the boot loader; `build.sh` doesn't.
- **Back to stock:** switch off, switch on with POWER held until about 3 s after the screen appears. Leave the SD card in: without one the switch is made, but the radio restarts only after up to a minute (cutting its DC power then does the same). Works on a real IC-9700 (2027-01-01). The pin is right: P1_5 is `PWRK` in the schematic.
- It doesn't matter which side stock is on when you install: the way back works in both directions.
- The boot loader in the built firmware is the same as in stock 1.50, so the update should leave it alone.
- If the modified side doesn't reach the main screen, there is no known way back without opening the radio.

The app has no permission to transmit, tune or change settings. The framework around it can transmit for other apps, so build it with this app alone, as `build.sh` does.

MIT. ic_cfw_apps' core and SDK are MIT, its build tool and the emulator GPL-2.0; nothing of theirs is copied here. A built app contains mbelib's tables (ISC).
