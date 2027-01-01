# TX TEST: a measuring app for the IC-9700, for a dummy load only

Answers three questions of [notes/ic9700-dmr-tx.md](../../notes/ic9700-dmr-tx.md) with the radio's own D-STAR transmission: which bit switches the carrier in DV, how fast, and which value of the D-STAR DSP's command `12 30` sets the deviation. Japanese firmware 1.50, next to [DMR RX](../dmr-rx/README.md), on JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps). **GATE and LEVEL run once each on a radio, 2027-01-01.**

**The app can't key the radio.** It waits until somebody else transmits, and then changes that one transmission at fixed times. It only acts

- after ARM was pressed, for one transmission, and for 3 minutes at most;
- while the radio sends DV, with MAIN between 430 and 440 MHz;
- with RF POWER at 0. At any other power it lets go at once.

| Plan | Seconds after the carrier came on | What |
|---|---|---|
| GATE | 1 to 3 | FPGA word `+0x600` bit 4 off and on, 30 ms each |
| | 3.5 to 5.5 | bit 16, the CW mark, the same way |
| | 6 to 8 | bit 4 again, with the CW rise time at 8 ms |
| LEVEL | 2 to 4, 4 to 6 | third value of `12 30`: 22000, then 32767 (stock: 11000) |
| | 7 to 9 | first value: 0x3000 (stock: 0x6000) |
| 3RD PRE | all | third value 22000 from before the transmission, in case LEVEL shows nothing because the DSP reads it only at the start |
| 1ST PRE | all | first value 0x3000, the same way |

At the end, on STOP and when the app is closed, everything is as stock had it. None of it is stored; switching the radio off clears it too.

## Build and test

```sh
ic9700/dmr-rx/build.sh 9700J150.dat       # once
ic9700/tx-test/build.sh
ic9700/tx-test/test/run.sh                # in the emulator, about a minute; needs one run of ic9700/dmr-rx/test/emulator/run.sh before
```

The radio keeps the program it got with DMR RX; the build script checks that it is the same. Copy `scratch/dmr-rx/card-txtest/IC-9700/MODS/` (the app and `LIST.TXT`) over the same folder on the card, then **cut the radio's DC power** (off with POWER first) and switch on again. POWER alone is only standby: the loader keeps the list of apps it read at the last real start (`make_list` in ic_cfw_apps' `sdk/src/loader.c`), and a new app doesn't show up. To remove it: delete `TXTEST.ICM` and its line in `LIST.TXT`.

## A measurement

Set-up as for the first two recordings: dummy load on the 430 MHz connector, HackRF with a small antenna a few metres away, no cable between them.

1. Close DMR RX. QUICK held, TX TEST. Choose the plan, press ARM.
2. `ic9700/dmr-tx/test/radio_capture.py --freq 434400000 --transmit dstar --name gate` keys the radio for 10 s and records. It sets DV and the lowest power before, and the old settings after.
3. `ic9700/dmr-tx/test/radio_analyse.py gate scratch/dmr-tx/radio/dstar-gate.cs8`, or `level` for the other plans.

## Checked in the emulator, 2027-01-01

| | |
|---|---|
| GATE | 68 switches in each part, 30.0 ms ± 0.1 (the last one shorter), only the bit meant, each followed by its commit word |
| LEVEL and the two PRE plans | the DSP is sent exactly the values of the table, and stock's at the end |
| The transmission ends while we switch, at 8 points | no carrier after stock has closed it |
| STOP, or closed from the menu, while we switch | stock's carrier is back at once |
| Armed without a transmission | nothing is sent; off after 3 minutes |
| Power above 0, FM, not armed | not touched |
| Together with DMR RX, and with the program built for it | both load |

## Measured on a radio, 2027-01-01

| | |
|---|---|
| Bit 4 | switches the carrier in DV: off in 3.5 ms, on in about 17 ms, nothing left in the gaps |
| Bit 16, rise time | no effect in DV |
| First value | the amplitude: 0x3000 instead of 0x6000 halves the deviation, 1092 to 551 Hz, at once |
| Third value | no effect, so the two PRE plans weren't needed |

Everything was back to stock afterwards. What it means: [notes/ic9700-dmr-tx.md](../../notes/ic9700-dmr-tx.md).

MIT.
