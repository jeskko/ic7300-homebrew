# SUB READ: the sub CPU's program out of an IC-9700, onto the SD card

Japanese update files carry no program for the sub CPU (IC311, an STM32F030C6), so the only copy of `2.10-J00` is in the radio. This app reads it out through the chip's own boot loader. Japanese firmware 1.50, next to [DMR RX](../dmr-rx/README.md), on JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps).

⚠ **Doesn't work on the real radio it was made for.** 2027-01-01, J 1.50: CHECK gets no answer from a loader, on any of four ways. By its timing the chip's ordinary program goes on listening after the order to enter the loader, so the J program likely isn't E's. Stock firmware doesn't disturb the link (checked). A CHECK on a European radio, whose program is known, would confirm that the app itself works. READ hasn't been run. In the emulator it reads the real E program (`2.10-E00`) byte for byte. Nobody has seen the J chip's loader: that it is the same is likely, not proven.

## How it works

Icom's loader can't be asked to read, and it erases the program before it starts what it was sent. But it believes any length. The app announces 65,535 bytes and sends 4,088, all that fits into the chip's RAM. They cover the loader's stack; when it has waited long enough, it returns into our small program ([stub/stub.c](stub/stub.c)) instead of erasing. That program sends the 32 KB of flash and the option bytes, again and again. Then the app resets the chip, which starts its own program as always. Nothing is written into the chip. Details: [notes/ic9700-hardware.md](../../notes/ic9700-hardware.md), "Sub CPU IC311".

## What can go wrong

| | |
|---|---|
| The J loader differs | CHECK stops at the first unexpected answer and resets the chip. If it greets the same but its insides differ, most likely our program doesn't start: after 30 s the app resets the chip |
| **It erases after all** | The radio then lacks its sub CPU program: no temperatures, no transmission, perhaps no reception. The loader itself stays. No J file could repair it, and [SUB WRITE](../sub-write/README.md) is made for that: it works if the chip's loader is like E's. Have it and its file on the card before READ. In a simulator of the E loader: none of 1,490 broken-off uploads erased, none of 400 with a byte lost or doubled, 3 of 480 with one wrong bit. What a different J loader would do, nobody can say |
| Power fails meanwhile | Harmless: nothing is being written |
| The reset doesn't work | The app says SUB CPU SILENT. Switch off, cut the DC power, switch on |
| Link stuck after CHECK | Up to 0.2.0 (SUB WRITE: 0.1.0) the sub CPU could stay busy for good if stock firmware spoke to it within 0.2 ms of its waking. Same cure. Fixed in 0.3.0 (0.1.1) |

While it runs (half a minute) the radio has no sub CPU: **don't transmit**. The app has no permission to, refuses while the radio does, and stops if it starts. Microphone unplugged, USB SEND off, lowest power, dummy load.

## Build and test

```sh
ic9700/dmr-rx/build.sh 9700J150.dat                   # once
ic9700/sub-read/build.sh
ic9700/sub-read/test/chip/build.sh HYPERVISOR         # once: a checkout of OpenHamShack's hypervisor, for its model of the chip
ic9700/sub-read/test/run.sh sub_flash.bin             # the 32 KB sub CPU image out of an E file; about 3 minutes
```

For the card: `scratch/dmr-rx/card-subread/IC-9700/MODS/`, as [TX TEST](../tx-test/README.md) says (the DC power has to be cut once before a new app shows up).

## Use

1. QUICK held, SUB READ. Press **CHECK**: only the loader's greeting, then a reset. `LOADER ANSWERS AS EXPECTED` is what we want. Anything else: stop here. Each CHECK writes `IC-9700/SUBLOG1.TXT` (then 2, 3 …), see below.
2. Press **READ**, and again at `SURE?`. Our program is sent, then about 11 s of waiting, then two readings. They must be the same and their checksum right, else it reads up to three times more.
3. `DONE: FILE SUBCPU1`. Switch the radio off and on.

The card then has `IC-9700/SUBCPU1.BIN` (32,768 bytes, the flash from 0x08000000) and `SUBCPU1.TXT` (versions, chip, option bytes, checksums). STOP, or closing the app, ends it at any moment with a reset of the chip. **The file is Icom's program: don't publish it.**

### What CHECK writes down

It tries these ways one after the other, until the loader answers its name (`ICOM3913S`) with 55:

| | |
|---|---|
| A | the program as it runs: its report is asked for, then `FB 02 FE`, the order to enter the loader |
| B | reset, `FB 02 FE` while the program still sleeps |
| C | reset, `FB 01 FE` to wake it, its first report, then `FB 02 FE` |
| D | reset and no order at all: for comparison |

`NO LOADER ANSWERED` takes 9 to 15 s. The screen then says for each way who was there instead:

| | |
|---|---|
| `SL` | the program, asleep: it sent its full report once woken |
| `RU` | the program, awake: it answered a request |
| `--` | nobody |
| two hexadecimal digits | the last answer to the name |

In the file, every line starts with the time in ms and two levels: R/r = the sub CPU is ready or not, O/o = it has nothing to say or something. `REPORT` is what the running program sent; `NAME 09 -> 55` = nine letters taken, answer 55. READ then goes the way that worked.

The program takes only every second letter if they come without a pause, the loader takes all nine (chip model; the program's half also seen on the radio). So since 0.3.0 it pauses 1 ms between them.

Since 0.4.0, if nobody answers, it also measures who is there (and, for comparison, a loader that did answer):

- `READY 0/10 17/18 …`: nine times the request line low and high again, with no letter. Before the slash the turns until the sub CPU can be asked, behind it until it takes the request; `-` = not within 1,000. `20000 TURNS: 16 MS` tells how long a turn is. E's loader, in the chip model, is there every time within about 15 µs, E's program misses most second ones.
- `PAUSE n`: the name with n turns between the letters. `IN ONE PIECE`: all nine letters at once.
- `LINK TAKEN`: stock firmware used the link although we held it. The app then stops with `RADIO USED THE LINK TOO`. None of this sends more than the name.

## Checked in the emulator, 2027-01-01

Icom's J 1.50 main program and its real link routines, against the real E sub CPU program in OpenHamShack's model of the chip (MIT). After every scenario: flash unchanged, no page erased, stock's link alive again, its settings sent again.

| | |
|---|---|
| whole | everything in its own time: the file is the chip's flash, byte for byte |
| quick | the same with a J version text, one file already on the card, and a clock that runs on after each byte |
| away | one wrong byte in the first reading: a third one is taken |
| stop | STOP while sending and while waiting, app closed while reading |
| other | a loader that greets otherwise or answers the length wrongly: reset, READ not offered |
| ways | the record of a good CHECK, and a running program that is deaf to `FB 02 FE`: way B reaches the loader, and READ goes that way at once |
| shared | stock gets onto the link just as we take it: the app waits and takes it again; in the middle: noticed, chip reset |
| asleep | a chip that starts again at `FB 02 FE`, as the real one seems to: no loader, `SL` four times |
| broken | a byte lost, a bit wrong on the way in: our program doesn't start, no erase |
| onair | the radio transmits: refused; starts to transmit: chip reset at once |
| card | no room for a file: no byte to the loader |

The model counts one cycle per instruction, so its loader gives up after 4 s; about 11 s are expected on the chip.

MIT.
