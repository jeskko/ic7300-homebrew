# Empty part positions: history

Entry in dsp-firmware.md "Open" until 2026-12-31, before the outputs were followed to DCCLK:

- **Unpopulated clock circuit** near C51–C58, C257, D454/D458 (traced on the board by the user): HC-49 crystal, a 5-pin single gate (probably an
  inverter as oscillator) and a 14-pin part wired like a 74HC74 dividing by 4. It fits DCCLK and /DCCLK (pins 9 and 8, opposite phase) 🟡, with a crystal of
  3.2–5.6 MHz; where pin 9 goes isn't traced. Not an audio clock: it makes one frequency, and the audio needs two.
