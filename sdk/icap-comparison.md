# ICAP and this SDK

Read on 2026-12-31: [sq6emm/icap-sdk](https://github.com/sq6emm/icap-sdk) (`icap.h`, ABI 3, last changed 2026-12-05) and Cristiano's [IC7300-ICAP-Port](https://github.com/crisemme/IC7300-ICAP-Port) v1.0. From their source and documents; nothing was run here.

## They solve different problems

| | This SDK (`hb/*.h`) | ICAP (`icap.h`) |
|---|---|---|
| Radios | IC-7300, 1.42 and 1.43 | IC-705 and 9700; IC-7300 through Cristiano's port (1.42, without transmit and network) |
| Screen | 480×272 pixels, any drawing | 8 lines of text, the radio's own DECODE screen, a popup |
| Touch and keys | yes | no; the radio's STOP and EXIT, and in QSO mode taps on decoded lines |
| Runs as | coroutine on the radio's UI thread | own task below all of the radio's, stopped by force after 3 s |
| A crash in the app | can freeze the radio: nothing catches it | ends the app only (IC-705/9700, by their README) |
| Receive audio | 12 kHz | 8 kHz |
| Transmit | no (LA5VNA has added it) | yes, armed by the owner, with time and band limits |
| Files | no API of its own; the firmware's calls | yes |
| Network, spots, clock, call sign | no | yes, where the radio has them |
| App file | fixed address | relocatable, one file for several radios if small |
| Floating point | software | hardware. Cristiano measured about ten times less load for their CW decoder |
| Existing apps | demos, SSTV; several by others | FT8, Q65, JT4, PI4, WSPR, APRS, SKIM (mostly GPL-3.0) |

So a decoder or beacon with text output fits ICAP. A program with its own screen (spectrum, game, waterfall) can't be written in ICAP.

## What is really split up: this loader's own interface

Four projects have added fields to `struct hb_loader_api` after our version 4, at the same offsets:

| Offset | Cristiano, "5" and "6" | LA5VNA, "5" and "6" | walker6253, still "4" |
|---|---|---|---|
| +0x14 | `spectrum_decoder` | `tx` (pointer) | `exit_request` |
| +0x18 | `show_window` (pointer) | `rx_mute` | `runtime_flags` |
| +0x1c | `refresh_window` (pointer) | `ptt_claim` | |
| +0x20 | `hide_window` (pointer) | `ptt` | |

K9KJ's fields for a panel over part of the screen (`touch_top`, `touch`, `tap`) are at the same place too, but their decoder is built into the loader, so it doesn't meet other loaders.

The version check doesn't catch this. By their code, Cristiano's and LA5VNA's loaders would each accept the other's version 6 apps, which can then call a wrong pointer or overwrite one. An app of walker6253's is accepted by our loader and writes 8 bytes past the end of its interface, into the loader's own memory. Not tried in the emulator.

## Proposal ([discussion #5](https://github.com/jeskko/ic7300-homebrew/discussions/5); LA5VNA, Cristiano and K9KJ agree, sq6emm and walker6253 haven't answered)

1. **One loader for the IC-7300, both APIs on top.** Keep this loader and the pixel API as the base, and offer `icap.h` as a second API for apps that should also run on the IC-705 and 9700. Cristiano's port already works that way (MIT). No new competitor to ICAP.
2. **Version 7: extensions by name instead of by offset.** Version 4's fields stay as they are, plus one function, `find(name)`, that returns the table of an extension such as "tx", "window" or "task", or 0. Projects can then add things without colliding.
   The loader still runs version 4 apps, and refuses 5 and 6.
3. **Take in what already exists**, with credit: the own task (Cristiano), transmit with its guards (LA5VNA), leaving an app on request (walker6253), hardware floating point.
4. **Ask SQ6EMM about ICAP's future first.** Their work since mid-December goes into [open705](../notes/related-projects.md), whose documents don't mention running ICAP apps. Worth asking for a reserved IC-7300 model number too: the port uses `0x7300`, which `icap.h` doesn't list.

## Answers so far (2027-01-02)

LA5VNA and Cristiano agree to version 7 with `find(name)` and won't use 5 or 6 for anything new. K9KJ has no wishes of their own and will make the changes we suggest. LA5VNA and Cristiano can each test on one IC-7300 with 1.42. Nothing is built yet.

| Point | From | State |
|---|---|---|
| "tx" with `end_with`, "ptt", "rxmute", "mic" | LA5VNA | agreed 2027-01-02, from reading the code |
| "decoder": `spectrum_decoder`, `launch_mode` and the metadata trailer of the app file | Cristiano | new |
| A version and a size at the start of every extension table | Cristiano | new; "tx" then gets two words in front of LA5VNA's table |
| A list of required extensions in the app file, so the loader can refuse the app before starting it | Cristiano | new |
| The loader resets every extension when an app ends | Cristiano | new; LA5VNA's loader already clears `rx_mute` and `ptt_claim` |
| Changes to the DSP program stay a separate build option, off by default | Cristiano | LA5VNA's `--tx-mic` already is |

**Draft (2027-01-02): [drafts/abi-v7.h](drafts/abi-v7.h).** Header only; no loader or app uses it. It compiles, and so does sample code that uses every extension the way the projects do today. Differences from what was written in the discussion:

- **Required extensions stand in the app header, not in Cristiano's trailer.** Version 7 headers are 32 bytes instead of 16; the loaders out there refuse version 7 before they would read more. The trailer stays as it is, and a loader needn't refuse trailers it doesn't know.
- **`find("mic")` says that the microphone is there at all; its field `while_tx` says whether also during the app's own transmission.** LA5VNA's apps get it with Icom's DSP program too, just not while they transmit.
- **`find` is at +0x1c, not +0x14:** walker6253's version 4 apps write to +0x14 and +0x18 when they start and end, and would overwrite it.
- New: "exit" (walker6253), "panel" (K9KJ), apps of up to 1984 KB (LA5VNA). Hardware floating point needs nothing from the loader; it is a build option of the app.
- **LA5VNA agrees (2027-01-02)**, with one addition, now in the draft: `HB_PANEL_FB`, 128 KB below the loader at `0x205dd000`, where RADERX and MICTEST2 draw the lower half of the screen. The firmware leaves it alone on 1.42 and 1.43 ([memory-map.md](../notes/memory-map.md)), and the sources of the other projects here don't use it. icom-emu's longer menu texts start inside it, at `0x205f0000`; they would fit in the 12 KB above it, from `0x205fd000`. icom-emu hasn't been told yet.
- Open: whether "task" needs more than a free place and the task's number.

Cristiano's loader also refuses version 4 apps (`HB_ABI_MIN_APP` is 5), which version 7 would end. They would like to rebuild once, when the interface is settled.
