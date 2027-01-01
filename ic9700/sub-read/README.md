# SUB READ: the sub CPU's program out of an IC-9700, onto the SD card

Japanese update files carry no program for the sub CPU (IC311, an STM32F030C6), so the only copy of `2.10-J00` is in the radio. This app reads it out through the chip's own boot loader. Japanese firmware 1.50, next to [DMR RX](../dmr-rx/README.md), on JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps).

⚠ **Not yet run on a radio.** In the emulator it reads the real E program (`2.10-E00`) byte for byte. Nobody has seen the J chip's loader: that it is the same is likely, not proven.

## How it works

Icom's loader can't be asked to read, and it erases the program before it starts what it was sent. But it believes any length. The app announces 65,535 bytes and sends 4,088, all that fits into the chip's RAM. They cover the loader's stack; when it has waited long enough, it returns into our small program ([stub/stub.c](stub/stub.c)) instead of erasing. That program sends the 32 KB of flash and the option bytes, again and again. Then the app resets the chip, which starts its own program as always. Nothing is written into the chip. Details: [notes/ic9700-hardware.md](../../notes/ic9700-hardware.md), "Sub CPU IC311".

## What can go wrong

| | |
|---|---|
| The J loader differs | CHECK stops at the first unexpected answer and resets the chip. If it greets the same but its insides differ, most likely our program doesn't start: after 30 s the app resets the chip |
| **It erases after all** | The radio then lacks its sub CPU program: no temperatures, no transmission, perhaps no reception. The loader itself stays. No J file could repair it, and **no restore tool exists yet**; with E's loader in the chip one is possible ([notes](../../notes/ic9700-hardware.md#if-the-program-in-the-chip-is-wiped)). In a simulator of the E loader: none of 1,490 broken-off uploads erased, none of 400 with a byte lost or doubled, 3 of 480 with one wrong bit. What a different J loader would do, nobody can say |
| Power fails meanwhile | Harmless: nothing is being written |
| The reset doesn't work | The app says SUB CPU SILENT. Switch off, cut the DC power, switch on |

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

1. QUICK held, SUB READ. Press **CHECK**: only the loader's greeting, then a reset. `LOADER ANSWERS AS EXPECTED` is what we want. Anything else: stop here.
2. Press **READ**, and again at `SURE?`. Our program is sent, then about 11 s of waiting, then two readings. They must be the same and their checksum right, else it reads up to three times more.
3. `DONE: FILE SUBCPU1`. Switch the radio off and on.

The card then has `IC-9700/SUBCPU1.BIN` (32,768 bytes, the flash from 0x08000000) and `SUBCPU1.TXT` (versions, chip, option bytes, checksums). STOP, or closing the app, ends it at any moment with a reset of the chip. **The file is Icom's program: don't publish it.**

## Checked in the emulator, 2027-01-01

Icom's J 1.50 main program and its real link routines, against the real E sub CPU program in OpenHamShack's model of the chip (MIT). After every scenario: flash unchanged, no page erased, stock's link alive again, its settings sent again.

| | |
|---|---|
| whole | everything in its own time: the file is the chip's flash, byte for byte |
| quick | the same with a J version text, one file already on the card, and a clock that runs on after each byte |
| away | one wrong byte in the first reading: a third one is taken |
| stop | STOP while sending and while waiting, app closed while reading |
| other | a loader that greets otherwise or answers the length wrongly: reset, READ not offered |
| broken | a byte lost, a bit wrong on the way in: our program doesn't start, no erase |
| onair | the radio transmits: refused; starts to transmit: chip reset at once |
| card | no room for a file: no byte to the loader |

The model counts one cycle per instruction, so its loader gives up after 4 s; about 11 s are expected on the chip.

MIT.
