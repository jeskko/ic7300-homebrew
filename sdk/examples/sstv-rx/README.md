# sstv-rx — SSTV receiver (App 4, first version)

Decodes **Scottie 1/2/DX** and **Martin 1/2** images from the radio's receive audio and draws
them line by line. Tune to an SSTV frequency in USB (e.g. 14.230 MHz), then MENU > SET >
SD Card > Homebrew Apps > **SSTV**. The app listens for a VIS header, shows the mode, and
receives the image. CLEAR drops the image and listens again, and EXIT (or the X) quits.
Research and design: [`../../sstv-app-design.md`](../../sstv-app-design.md).

![The project's Scottie 2 test card, decoded in the emulator](screenshots/done.png)

**Status:** runs in the emulator; not yet tried on hardware. It needs the loader built
from this tree (ABI v4, audio hook), so flash `sdk/loader/`'s output again.

## Files

| File | What |
|---|---|
| `sstv_core.c/.h` | The decoder: integer-only, no SDK dependencies. Quadrature FM discriminator at 12 kHz (1900 Hz NCO, 33-tap FIR, CORDIC phase difference), VIS decode, per-line sync re-lock, G/B/R pixel sampling. Mode timings from slowrx (ISC licence). |
| `sstv_tables.h`, `gen_tables.py` | Generated fixed-point tables (sine, FIR, CORDIC). |
| `main.c` | The app: `hb_audio_*` → `sstv_feed()` → a 320×256 image on the GR3 overlay, plus a status panel (mode, line, sync quality, live tone bar, audio gaps). |
| `host_test.c` | Runs the core on a 12 kHz file on the PC and writes a PPM. |
| `test_emu.py` | End to end in the emulator (below). |
| `audio_continuity.py` | Checks the app's audio ring against a stimulus file for lost or repeated blocks (`test_emu.py --noise FILE`). |
| `prototype/` | The Python prototype the core was checked against, and its decode of the test card. |

## Test

```
cd sdk/examples/sstv-rx                         # host decode: run from this directory
mkdir -p build
cc -O2 -Wall -o build/host_test host_test.c sstv_core.c
build/host_test ../../../scratch/samples/SSTV.test.au build/host.ppm     # VIS 56, 256 lines
cd ../../..                                     # emulator test: run from the repo root
python3 sdk/examples/sstv-rx/test_emu.py        # about 5 min
```

`scratch/samples/SSTV.test.au` is synthetic: `qemu-machine/tools/gen_samples.py` sends this
project's own test card in Scottie 2 (or any mode with `--sstv-mode`), and writes the transmitted
image next to it as `SSTV.test.png`. `test_emu.py` generates it if it's missing. Any other 12 kHz
mono 16-bit .au/.wav recording works too, via `--sample FILE`.

`test_emu.py` builds the loader, flash, app and SD card. Then it boots with `-icount shift=1,sleep=off`,
launches SSTV from the picker, and checks that the audio hook delivers 12 kHz per emulated
second. It plays `scratch/samples/SSTV.test.au` into DX_REC L through the fake DSP, waits for
DONE (VIS 56, 256 lines), and compares the image in guest RAM with `host_test`'s decode of the
same file. EXIT must clear the hook. Without `-icount` the guest falls behind and about 19% of
the audio blocks are lost.

With `sleep=off` the emulator loses no audio blocks, even on a busy computer: 34.5 dB PSNR against the PC decode (2026-12-31). With plain `-icount shift=1` it loses 0.1–20 % of them, more on a busy
computer, and can miss the picture's start code; the test then plays the file again, up to six times.

## Audio gaps

If the firmware's audio pump comes too late, a 0.75 ms DMA block is overwritten and lost. Each lost block shifts the rest of its line by 9 samples, about 3 pixels: speckles that a median filter
can't remove, 19.6 dB. So the runtime's audio ISR (`sdk/runtime/audio.c`) tracks the earliest time each block can arrive, with `hb_clock32()`. A lost block shows up as a whole block of lateness and
is filled with 9 interpolated samples. `hb_audio_gaps()` counts them, shown as GAPS on screen.
More than 4 lost in a row aren't filled; `hb_audio_resyncs()` counts those stalls (not shown on screen).

In the emulator the losses came from the computer, not from the firmware: with plain `-icount shift=1` an idle guest's clock follows real time and jumps when the computer is late. Such a jump also costs
RTOS ticks, which `hb_clock32()` counts with, so there not every gap is filled (22.5 dB on a busy computer). To test the filling, use `--icount shift=1`.

Until 2026-12-31 the ISR read OSTM0's counter directly, as if it never started over. Only the emulator of that time did that; on a radio nothing would have been filled. Apps built before then need a rebuild.

Whether a real radio loses blocks at all is open.

## Next

- Hardware: check that DX_REC L's low-pass and the IF filter keep 1100–2300 Hz, and measure
  the CPU load and GAPS.
- More modes: Robot 36/72 (YUV), PD 90/120/180; save to SD.
- Slant is handled by the per-line sync re-lock only. A fit over all syncs would help weak
  signals.
