# SUB WRITE: fill a wiped sub CPU of an IC-9700 again, from the SD card

For a radio with Japanese firmware 1.50 whose sub CPU (IC311, an STM32F030C6) has lost its program. Japanese update files have nothing to repair it with. Made as the safety net for [SUB READ](../sub-read/README.md); same surroundings (JJ1BBY's [ic_cfw_apps](https://github.com/JJ1BBY/ic_cfw_apps), next to [DMR RX](../dmr-rx/README.md)).

⚠ **Don't count on it as a safety net yet:** SUB READ got no answer from the J chip's loader on a real radio (2027-01-01), and WRITE needs that loader. **WRITE has not yet run on a radio**; CHECK has (2027-01-01, J 1.50, healthy chip: `SUB CPU IS FINE`). In the emulator it fills a wiped chip with E's real loader. Nobody has seen the J chip's loader.

## When it helps

The chip's first 8 KB are its loader, the rest the program. Icom's loader erases only the program, and with the program gone it waits for a new one at every start. The radio itself still starts then (it says that the sub CPU's version is wrong), and runs apps from the card.

| | |
|---|---|
| Program wiped or half written, loader there | **yes**, as often as it takes |
| Program runs | refused, nothing is written |
| Loader gone too | no. The main CPU has no other way in: the radio has to be opened ([notes](../../notes/ic9700-hardware.md#if-the-program-in-the-chip-is-wiped)) |
| Last word of flash there, but the program doesn't run | no: the loader starts it and doesn't wait |

## What it does, and what it doesn't

It sends what Icom's own updater sends, to the same loader: Icom's 1,288-byte program for the chip's RAM, which then writes the flash page by page. What is different:

- It writes only to a chip that is silent after a reset **and** whose loader answers without being called. Both mean: wiped.
- It never sends record type 8, with which Icom's updater compares the loader and can erase it.
- It asks for the checksum before the first page (is this the loader the file was made for? is all erased?), before the last page, and at the end. The last page holds the word the loader looks at. So whatever goes wrong before it, power loss included, leaves a chip that waits for the next try.

## The file to write

`card.py` makes it from your own files and checks them. An E update file is needed in any case, for the program that does the writing.

```sh
ic9700/sub-write/card.py 9700E150.dat SUBWRITE.BIN --from SUBCPU1.BIN     # what SUB READ read out: the right one
ic9700/sub-write/card.py 9700E150.dat SUBWRITE.BIN                        # without that: E's program with the version text 2.10-J00
```

⚠ The second one is **not a full replacement** (found 2027-01-02): J's own program also sends the Japanese band edges, and J's main program builds one of its band lists (probably transmit) from nothing else; E's sends zeros. In the emulator J's main program accepts it, but the radio would probably not transmit. Both contain Icom's programs: **don't pass them on.**

## Build and test

```sh
ic9700/sub-write/build.sh                             # after dmr-rx/build.sh and sub-read/build.sh
ic9700/sub-write/test/run.sh 9700E150.dat             # after sub-read/test/chip/build.sh
```

For the card: `scratch/dmr-rx/card-subwrite/IC-9700/MODS/` (with SUB READ in it), and the file as `IC-9700/SUBWRITE.BIN`.

## Use

1. QUICK held, SUB WRITE, **CHECK**. It looks at the file, resets the sub CPU once and listens. `SUB CPU IS FINE` means there is nothing to do; that is also the way to try the app and the file on a healthy radio.
2. `SUB CPU IS WIPED, FILE GOOD`: press **WRITE**, and again at `SURE?`. Don't transmit meanwhile.
3. `DONE: THE SUB CPU RUNS`: switch the radio off and on.

`STILL WIPED: WRITE AGAIN` after anything else. `FILE IS FOR ANOTHER LOADER`: nothing was written; the file's first 8 KB aren't those of this chip.

## Checked in the emulator, 2027-01-01

Icom's J 1.50 main program with its real link routines, E's real loader in OpenHamShack's model of the chip (MIT), the program area blank, and the file made from E.

| | |
|---|---|
| whole | wiped while the radio is on: flash as in the file after 3.3 s, loader untouched, stock talks with the new program |
| cold | the radio switched on with a wiped chip: it starts, the app runs and fills it |
| after | the radio switched on with what was written: it reads `2.10-J00`, no message |
| healthy | a program that runs, E's and J's: refused, also with the button bypassed; flash unchanged |
| stop | STOP in the RAM program and in the pages, app closed in between: the last word stays blank, then all of it once more |
| bent | a wrong bit in the RAM program, in a page, in an answer, a lost byte: it stops, then all once more |
| other | a loader that differs in one byte: nothing written. No loader at all: it says so |
| card | no file, seven kinds of wrong files: the sub CPU isn't touched |
| onair | the radio transmits: refused; starts to: the chip is reset within 0.02 s |

Besides, in the chip model alone: 34 fills broken off at random places all came back at the next start, and 581 uploads with one wrong bit never changed the loader. The model counts one cycle per instruction and writes flash in no time; the real chip should need a second or so more to erase (estimate).
MIT.
