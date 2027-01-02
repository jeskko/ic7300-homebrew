# TX TEST: a measuring app for the IC-9700, for a dummy load only

Answers questions of [notes/ic9700-dmr-tx.md](../../notes/ic9700-dmr-tx.md): how an app can switch the carrier, how fast, how far the D-STAR input reaches, and what the FM path does to samples of our own. Japanese firmware 1.50, next to [DMR RX](../dmr-rx/README.md), on JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps). **All plans ran on a radio, 2027-01-01: GATE with 0.1.0, LEVEL with 0.2.0, KEY and SOUND with 0.2.2. BURSTS with 0.3.0. SLOTS with 0.4.0 and GRID with 0.5.0, 2027-01-02.** GRID and SLOTS (10 W) of 0.6.0 too. Of 0.7.0 GRID, read over USB. Of 0.8.0 SLOTS, three times at 10 W and twice at 50 W: all edges at their step. Of 0.9.0 TIMING, once at 10 W: in step with a handheld, 1.55 ms late. Of 0.9.1 the same: in the middle, 0.01 ms off. Of 0.10.0 CALL, three times at 10 W, played by a DP4800: 225 of 609 speech frames lost in the first call, 95 of 579 in the second, 83 of 612 in the third (the files' fault, not the app's).

**The app can't key the radio.** GRID measures in receive and stops if anybody transmits. In all other plans the app waits until somebody else transmits, and then changes that one transmission at fixed times. It only acts

- after ARM was pressed, for one transmission, and for 3 minutes at most;
- while the radio sends DV (GATE, LEVEL) or FM (KEY, SOUND, BURSTS, SLOTS, TIMING), with MAIN between 430 and 440 MHz;
- with RF POWER at 0. At any other power it lets go at once. For BURSTS, SLOTS and TIMING a touch on the RF POWER line raises the limit to 20, 50 or 100 % **for one run**; the dummy load must take it.

| Plan | Seconds after the carrier came on | What |
|---|---|---|
| GATE | 1 to 3 | FPGA word `+0x600` bit 4 off and on, 30 ms each |
| | 3.5 to 5.5 | bit 16, the CW mark, the same way |
| | 6 to 8 | bit 4 again, with the CW rise time at 8 ms |
| LEVEL | 2 to 4 | first value of the D-STAR DSP's command `12 30`, the amplitude: 0x7fff (stock: 0x6000) |
| | 4 to 6 | second value 0x1000 (stock: 0) |
| | 6 to 8 | first 0x3000, second 0x4000 |
| KEY | 1 to 2.2 | 20 gaps of 30 ms, one every 60 ms: the FPGA in CW mode, 2 ms later the CW mark off, 30 ms later on, and **0.5 ms** later FM again |
| | 2.6 to 3.8, 4.2 to 5.4, 5.8 to 7 | the same with FM 1 ms, 1.5 ms and 2 ms after the mark |
| | 7.4 to 8.6 | 1.5 ms again, with a 1 kHz tone on the carrier (7.2 to 8.8) |
| SOUND | 1 to 2.5, 2.5 to 4, 4 to 5.5 | 69 tones at once, 20 Hz to 4.5 kHz ([tones.py](tones.py)), at 1/24, 1/6 and 2/3 of the 32-bit range |
| | 6 to 7, 7 to 8, 8 to 9 | a small 1 kHz tone with 30 Hz below it at 1/16, 1/4 and 11/12 of the range |
| BURSTS, needs 20 s | 1 to 2 | noise below the limiter, 10 Hz to 3.3 kHz, steady carrier |
| | 2 to 15.2 | 220 bursts as DMR needs them, one every 60 ms: CW mode and mark off, 29.5 ms later the mark on, 2 ms later FM for 28.5 ms. The noise goes on all the time |
| | 15.2 to 18.8 | 60 more, with the noise at half the level |
| SLOTS, needs 20 s; counted from the moment stock begins to transmit, before its carrier | 0 to 1 | **no carrier:** CW mode without the mark, sent 3 ms before stock opens the gate |
| | 1 to 2 | steady carrier with BURSTS' noise |
| | 2 to 17.6 | 260 bursts as in BURSTS, FM at the same place, but the mark only 2 (65 bursts), 1, 1.5 and 2 ms before it (until 0.7.0 the first was 0.5). In the first 65 bursts 0 to 12 words that change nothing go out before the mark, so that some marks miss their step: the recording shows whether the carrier follows the step the app believes in |
| | 17.6 to the end | no carrier until 20 ms after stock has closed the gate |
| TIMING, needs 14 s and a DMR handheld sending a simplex call on the same frequency | armed, in receive | listens to the receiver's IF with [DMR RX's receiver](../dmr-rx/src/dmr.c) and notes when the handheld's bursts come. Nothing heard in the last 2 s: the transmission is left alone |
| CALL, needs the call's length and 2 s (15 s for 13.5) | FM | plays a finished DMR call from the card, `IC-9700/DMR/CALL.SND`: no carrier until 1 s, then the call's bursts, FM 1.5 ms after the mark and for 29 ms, then no carrier until stock has ended. Without a good file it can't be armed |
| | 0 to 1.05 | no carrier, as in SLOTS |
| | 1.05 to 12 | 183 bursts with BURSTS' noise, FM 1.5 ms after the mark, planned into the middle between two of the handheld's |
| | 12 to the end | no carrier until 20 ms after stock has closed the gate |
| GRID, **in receive**, from ARM to STOP, 10 min at most | | when does the FPGA take over what was sent to it? 62 commits a second without any change in the words, sent at different moments within its steps of 0.5 ms; the app reads back from `+0x7e8` which commit the FPGA has |

GRID shows `STEP`: us from now to the next step; `PACE`: how many us the steps move against the timer in a second; `FOUND` once it knows them (6 s or more); `PROBES`, `BAD` (spoilt by stock's own words) and `MISS`, the per cent of wrong forecasts (up to 15 is normal: chance decides when a step lies right on a tick).

**Read over USB (since 0.7.0; the answer's form is new in 0.9.0).** While the app is open, the hidden CI-V command `1A D6` (stock: temperature of the power stage, read only) answers with text: plan, state, limit, power, runs, ticks, switches, lost blocks, late edges, and for the steps the number of observations, the first of this run, found or not, the next step, the pace and the last 32 observations; in TIMING instead of these the place of the handheld's bursts, how many syncs agree, ms since the last one, the shift of our sound, how far the IF has moved against the steps, and lost blocks. Closing the app gives the command back to stock. It only reads; choosing a plan, the limit and ARM stay on the radio's screen.

- `ic9700/tx-test/grid_usb.py --seconds 120 --out FILE`, after GRID and ARM on the radio: collects all probes and says where the steps lie and how fast they move.
- `radio_capture.py` asks before it keys the radio. It doesn't transmit if the app is open but not armed, armed for another mode, hasn't found the steps (it waits 25 s), or its LIMIT is below `--power`; more than the lowest power only with the app. During BURSTS and SLOTS it keeps what the app saw of its own edges in a `.txt` beside the recording.

KEY, SOUND, BURSTS and SLOTS switch the microphone and the analogue inputs off for the time. In all of them, the screen counts the blocks of sound (`SOUND`) and those that stock wrote over (`LOST`, must be 0).

The FPGA takes changes over in steps of 0.5 ms of its own clock, which part from the processor's timer by 13 us a second. **Since 0.8.0 BURSTS and SLOTS are planned in steps.** The app finds the steps while it is armed, and sends each edge on the tick that gets it there at least 60 us after one step and 125 us before the next. It goes on watching: its own edges, and one commit that changes nothing in every gap. `LATE` counts edges that weren't taken over at their step. A transmission that begins before the steps are found is left alone.

In BURSTS and SLOTS the samples are tied to the gaps: the app reads from the DMA's counter which sample is leaving at 0.9 s, adds the time to the step, and counts from there. The sound has the same clock as the steps (measured to 0.4 ppm), so they stay together.

**TIMING:** the IF's samples are counted against the steps the same way. A sync found in the IF is then so and so many samples after a step, and our bursts are planned from there. A step is 0.5 ms, so the edges can be up to 0.25 ms off; the sound makes up for the rest, to one sample. What the signal needs from the aerial to the IF buffer and from a step to the aerial is `DELAY` in the source: 1.548 ms, from a recording of both signals, confirmed by a second one (0.010 ms off).

**CALL (0.10.0):** the PC makes the file, [dmr-tx/test/call_file.py](../dmr-tx/test/call_file.py): the sound is corrected there for the FM path as recorded from this very radio. The app reads it when CALL is chosen (15 s of call at most, 362 KB), brings it from 12 to 48 kHz and plays it in step with the bursts. It holds our radio ID and the other's: **don't publish such a file**. In simplex it keeps its own time and listens to nobody, so check that the frequency is free.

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
   With `--power`, touch the RF POWER line until LIMIT shows that power, **then** press ARM; otherwise `radio_capture.py` refuses.
2. `ic9700/dmr-tx/test/radio_capture.py --freq 434400000 --transmit dstar --name gate` (or `level`; for KEY and SOUND `--transmit fm --name key`, `sound`; for BURSTS and SLOTS `--transmit fm --name bursts --seconds 20`, `slots`; `--power 20` for more than the lowest power, in per cent) keys the radio for 10 s and records. It sets the mode and the lowest power before, and the old settings after. In FM it refuses while a repeater tone, tone squelch or DTCS is on.
   TIMING: `--transmit fm --name timing --seconds 14`. The script waits until the app has heard the handheld (`--wait`, 90 s), and sends nothing if it stops before. Hold the handheld's PTT until the radio has stopped.
3. `ic9700/dmr-tx/test/radio_analyse.py gate scratch/dmr-tx/radio/dstar-gate.cs8`, and the same with `level`, `key` (`fm-key.cs8`) `sound` (`fm-sound.cs8`) `bursts` (`fm-bursts.cs8`, and a file for the filters it finds) and `slots` (`fm-slots.cs8`, and that same file), `timing` (`fm-timing.cs8`).

## Checked in the emulator, 2027-01-01 and 02

| | |
|---|---|
| GATE | 68 switches in each part, 30.0 ms ± 0.1 (the last one shorter), only the bit meant, each followed by its commit word |
| LEVEL | the DSP is sent exactly the values of the table, and stock's at the end |
| KEY | 100 periods in five parts, each word at its time, followed by its commit word |
| SOUND | every sample at the `DR_MOD` output is the one meant, silence before, between and after; the same when the buffer's half always changes at the worst moment (`late`; 0.2.0 was silent then) |
| BURSTS | 280 bursts, each word at its time; each of 854,400 samples right; at each gap's start the sample meant for it is leaving, within 3 |
| GRID against an FPGA that takes commits over in steps, at five places, moving by -30, -13.3, 0 and 9 us a second | found after 6 to 22 s, and from then on the forecast within 60 us. (Until 0.8.0 GRID never began anew from a wrong place, and could go on with a wrong pace; SLOTS and BURSTS did begin anew. Since 0.9.0 GRID does too, and the pace is let go only after six wrong places, not three: in a simulation of 900 beginnings the worst error at this radio's pace is 22 us instead of 56.) The app begins with the pace of the radio it was made for (-13.3); another radio's may take longer, or in rare cases (2 of 900 in the simulation, at 0) not be found, and then nothing is sent; the same pace from the probes read over CI-V, none missing; no word changed; stops when somebody transmits |
| CI-V `1A D6` | our text while the app is open, stock's answer after closing; can't be set; the command beside it unchanged |
| SLOTS against the same FPGA, at two places and paces | carrier 261 times; apart from the 65 marks that are meant to be late every edge exactly at its step; none before 1 s and after 17.6 s; each of 796,800 samples right |
| SLOTS, and the transmission ends at 8 points, also before the first carrier | no carrier after stock has closed the gate |
| TIMING with a made handheld call in the IF, at two places | locked after 3 syncs; 183 bursts, each edge at its step, the middle of ours 1.55 ms (`DELAY`) before the middle between two of the handheld's, within 0.02 ms once the sound's shift is counted in; every sample right |
| The same, with stock clearing "a half is done" before the app sees it, for 60 % of the IF's halves | the same result, none missed. 0.9.0 doesn't lock then |
| TIMING without a handheld, with a repeater, 2.5 s after a handheld | nothing is sent |
| CALL with 30 bursts of meaningless samples, at two places of the steps | every burst at its step, every sample right and where it belongs (within 1 sample) |
| CALL with a file of another name or size | can't be armed, nothing is sent |
| The transmission ends while we switch, at 8 points | no carrier after stock has closed it |
| STOP, or closed from the menu, while we switch | stock's carrier is back at once |
| Armed without a transmission | nothing is sent; off after 3 minutes |
| RF power above the limit touched on the screen, or a second run without touching it again | not touched |
| Power above 0, the other mode, not armed | not touched |
| Together with DMR RX, and with the program built for it | both load |

## Measured on a radio with 0.1.0, 2027-01-01

| | |
|---|---|
| Bit 4 | switches the carrier in DV: off in 3.5 ms, on in about 17 ms, nothing left in the gaps |
| Bit 16, rise time | no effect in DV |
| First value | the amplitude: 0x3000 instead of 0x6000 halves the deviation, 1092 to 551 Hz, at once |
| Third value | no effect (its plans are gone in 0.2.0) |

**LEVEL of 0.2.0:** at 0x7fff the samples overflow, and the deviation never passes about 1.45 kHz. The second value does nothing.

**KEY of 0.2.0** (gaps by bit 4, by CW mode without and with the mark): CW's edges work in FM, 1.2 ms off and 2.0 ms on, with a jump of 0.1 to 0.2 ms where FM comes back. The tone was missing.

**SOUND of 0.2.1:** silence at all levels. The app had set the microphone's gain in `+0x704` to 0, and that very likely mutes this path too. 0.2.2 sets what stock sets for sound from the LAN.

**SOUND of 0.2.2:** our sound goes out. Nothing below 70 Hz and above 3.4 kHz; samples above 1/6 of full scale wrap around, 26 times what a 1 kHz tone with DMR's deviation needs. Enough for DMR by calculation. 

**KEY of 0.2.2:** FM 2 ms after the mark is best; earlier, the level shoots over by up to 1.8 times. The tone goes on through the gaps, but for 22 ms after FM is back it has 0.81 of its level and is 30 degrees late: the sound path works differently in CW mode.

**BURSTS of 0.3.0:** for 21.7 ms after FM is back the sound comes out without pre-emphasis, then there is a change of half a millisecond that can't be predicted, then FM's filter. All of it is linear. Good enough for DMR by calculation, without losing speech.

**SLOTS of 0.4.0:** no carrier while stock keys up and lets go. The FPGA takes changes over in steps of 0.5 ms, so 0.75 and 1 ms look the same, and with 0.5 ms the carrier came together with FM in 50 of 65 bursts. 1.5 ms is the one whose peak (+2.4 dB) stays within DMR's mask.

**GRID of 0.5.0:** the FPGA's steps lie within about 40 us after one of our ticks, in three runs, also after a power cut. FIT 339 to 484, because chance decides which tick sees them.

**GRID of 0.6.0:** STEP 268/255, FIT 475, BAD 0. **SLOTS of 0.6.0 at 10 W:** the edges still slipped by 0.5 ms late in the run, so the steps don't stay where GRID found them. **GRID of 0.7.0, read over USB for 108 s:** they drift against the timer by -13.3 us a second, along a straight line within about 12 us.

**SLOTS again with the HackRF's gain at 76 dB** (`--lna 40 --vga 36`): nothing above the noise in the gaps and before the first carrier, -77 dB in 12.5 kHz. Listen for others on the frequency: a handheld's 16 bursts in one recording looked at first like our carrier coming on 6 ms early.

Everything was back to stock afterwards. What it means: [notes/ic9700-dmr-tx.md](../../notes/ic9700-dmr-tx.md).

MIT.
