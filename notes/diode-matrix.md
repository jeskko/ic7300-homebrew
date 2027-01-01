# Region diodes: what the IC-7300's diode matrix does

A grid of small diodes on the main board tells the firmware which country's version the radio is. This page lists every diode, what the firmware does with it, and where in the code.
Addresses are for main firmware 1.42; the same bits are tested in all eleven versions from 1.11 to 1.43.

To see what a given set of diodes does: `python3 tools/diodes.py eur`, or `0x13fe9`, `civ:09070F0C0800`, `401,402,…`, or a change such as `eur -422`. `tools/diodes_check.py` compares that tool with
Icom's own code for 1,280 combinations, and they agree. **We haven't changed diodes on a real radio.** What others report from theirs is [below](#reports-from-real-radios).

Marks: ✅ confirmed (code read, and run in the emulator where it says *live*), 🟢 very likely, 🟡 a guess. "Fitted" = the diode is there, its bit is 1.

> Diodes and this page say what the firmware *allows*. Where you may transmit is decided by your licence.

Older text and how this was found: [diode-matrix-history.md](diode-matrix-history.md). Band tables: [band-plans.md](band-plans.md). Resets and Emergency mode: [reset-emergency.md](reset-emergency.md).

## Every diode at a glance

| Diode | Bit | Fitted in | Fitted | Not fitted | |
|---|---|---|---|---|---|
| **D401** | 0 | all | 30–74.8 MHz works | nothing at or above 30 MHz, receive or transmit; the menu items for it disappear | ✅ live |
| **D402** | 8 | all | 40 m edges as in the country's table (Europe 7.0–7.2) | 40 m is widened to 7.0–7.3 for every country | ✅ live |
| **D403** | 16 | all | 50 CTCSS tones | 51: 150.0 Hz too | ✅ |
| **D404** | 1 | export | region code, weight 8 | | ✅ |
| **D405** | 9 | all | 60 m (5.255–5.405) removed from transmit, except with region code 1 | 60 m stays | ✅ live |
| **D406** | 17 | none listed | power class 1 | | ✅ code, 🟡 which model |
| **D407** | 2 | Italy, Spain, Taiwan, Korea | region code, weight 4 | | ✅ |
| **D408** | 10 | all | nothing reads it | | ✅ |
| **D409** | 18 | none listed | power class 2 (if D406 isn't fitted) | | ✅ code, 🟡 which model |
| **D410** | 3 | Europe, Taiwan, Korea | region code, weight 2 | | ✅ |
| **D411** | 11 | all | nothing reads it | | ✅ |
| **D413** | 4 | USA, Spain, Korea, export | region code, weight 1 | | ✅ |
| **D414** | 12 | all | nothing reads it | | ✅ |
| **D416** | 5 | all | Taiwan and Korea receive only their ham bands | they receive 0.03–74.8 MHz like the others | ✅ live |
| **D417** | 13 | Europe, Italy, Spain | with ∆TX on, the shifted transmit frequency must be in the band too | only the dial frequency is checked | ✅ live |
| **D419** | 6 | all | see [transmit table](#4-transmit-table-d419-and-d422) | | ✅ |
| **D420** | 14 | Japan | "4630kHz" emergency option in the menu, CI-V `1A D1` accepted | option hidden, and switched off if it was on | ✅ |
| **D422** | 7 | all | see [transmit table](#4-transmit-table-d419-and-d422) | | ✅ |
| **D423** | 15 | Japan | display language is Japanese after a reset; Japanese text entry always offered | English | ✅ |
| (D424) | 23 | never | driver for another type of clock chip | RX-8803 | ✅ |

- "Fitted in" is from the parts list of the service manual. A diode without a version tag there is in every radio. D406 and D409 aren't in the list.
- D408, D411 and D414 are read by the scan and reported by CI-V `1A D5`, and no version of the firmware tests them.
- Bits 19–22 (D412, D415, D418, D421: pads only) aren't tested either. Bit 23 is the position that would be D424.

## The matrix

Columns are driven high one at a time, rows are read. The diode's anode is on the column and its cathode on the row; R401 (47 kΩ array) pulls the rows down ✅ (board copper, `tools/schematic/`).

| Row | `P5_7` | `P5_6` | `P5_5` | `P5_4` | `P5_3` | `P5_2` | `P5_1` | `P5_0` | Bits |
|---|---|---|---|---|---|---|---|---|---|
| **top, `P5_10`** | (424) | (421) | (418) | (415) | (412) | 409 | 406 | 403 | 23–16 |
| **middle, `P5_9`** | 423 | 420 | 417 | 414 | 411 | 408 | 405 | 402 | 15–8 |
| **bottom, `P5_8`** | 422 | 419 | 416 | 413 | 410 | 407 | 404 | 401 | 7–0 |

So for the diode on column `P5_n` and row r (0 bottom, 1 middle, 2 top): number = 401 + 3n + r, bit = 8r + n. CPU pins: columns `P5_0`–`P5_7` = 224, 226, 227, 229, 230, 232, 233, 235; rows `P5_8`–`P5_10` = 240, 241, 242.

The scan runs once, at start-up. For each column it waits, then reads until ten readings in a row agree (0x2003bb88). What else the pins could do: [digital-interfaces.md](digital-interfaces.md).

**CI-V `1A D5`** returns the same bits as six half bytes, in the order D401, D404, D407, D410 / D413, D416, D419, D422 / D402, D405, D408, D411 / D414, D417, D420, D423 / D403, D406, D409, – / –.
The first diode of each group is the 8. The adjustment mode screen shows the same.

## What happens at power-on

```mermaid
flowchart TD
    A["Load the old word<br>from EEPROM 0x3E44"] --> B["Scan the matrix<br>8 columns x 3 rows"]
    B --> C["Store in EEPROM<br>if it changed"]
    C --> D["Region code<br>D404 D407 D410 D413"]
    D --> E["Receive table<br>D416 picks the source"]
    E --> F["Transmit table<br>D419 and D422 pick the source"]
    F --> G["Rules for both tables<br>D401 D402 D405"]
    G --> H["Transmit is cut to<br>what receive covers"]
    H --> I["Power class<br>D406 D409"]
    I --> J{"Did an old transmit range<br>stop fitting?"}
    J -- yes --> K["User Band Edges<br>go back to defaults"]
    J -- no --> L
    K --> L{"Did an old receive range<br>stop fitting?"}
    L -- yes --> M["ALL RESET<br>settings and memories erased"]
    L -- no --> N["Normal start"]
    M --> N
```

| Step | Code |
|---|---|
| The whole sequence, called once from the start-up code (0x2002b114) | 0x2003c530 |
| Load and store the word in EEPROM | 0x2003bc58, 0x2003bc68 |
| Scan | 0x2003bb88 |
| Tables: region code, receive, transmit | 0x2003c0ec → 0x2003bca8, 0x2003bd80, 0x2003bd34, 0x2003be94, 0x2003bfc8 |
| Power class | 0x2003c55c |
| Check of the old transmit table, and of the old receive table | 0x2003c27c, 0x2003c174 |

**When does changing diodes erase the radio?** ✅ live. When a range that the old diodes gave for *receive* no longer fits inside one range of the new ones:

| Change | Result |
|---|---|
| D401 taken out | All Reset |
| All diodes taken out | All Reset |
| Taiwan or Korea from general receive to D416 fitted | All Reset |
| D402 in or out, D417 in or out, D422 out, one country to another with general receive | no reset |

**The User Band Edges are also checked at every start** (0x2003c320, called from 0x2002a8a0) ✅: every pair must be in rising order and inside one transmit range. If one isn't, the *whole list* goes back to the defaults. The Japanese
default list has 50–54 MHz in it, so a radio with region code 0 and no D401 fails this check every time, and no change to the list survives a power cycle. Without the 50–54 MHz entry the change stays.

When the *transmit* table gets narrower, only the User Band Edges are reloaded. An All Reset doesn't touch the diode word. Save your settings to the SD card before any change anyway.

## How the word becomes band tables

```mermaid
flowchart TD
    W["Diode word"] --> RC["Region code 0-7<br>D404 D407 D410 D413"]
    RC --> R1{"Code 5 or 6<br>and D416 fitted?"}
    R1 -- yes --> R2["Receive = the country's<br>ham bands"]
    R1 -- no --> R3["Receive = 0.03-74.8"]
    RC --> T1{"D419 and D422"}
    T1 -- "both" --> T2["Transmit = the<br>country's ham bands"]
    T1 -- "D419 only" --> T3["0.1-74.8"]
    T1 -- "D422 only" --> T4["1.6-54"]
    T1 -- "neither" --> T5["1.6-30 and 50-54"]
    R2 --> P
    R3 --> P
    T2 --> P
    T3 --> P
    T4 --> P
    T5 --> P["For each range:<br>(1) no D401: drop it if it starts at 30-74.8<br>(2) D405: drop it if it starts at 5.255, except code 1<br>(3) no D402: an edge inside 40 m moves to 7.0 or 7.3<br>(4) join ranges that touch"]
    P --> Q["Transmit is cut to receive"]
```

### 1. Region code (D404, D407, D410, D413)

Index = 8·D404 + 4·D407 + 2·D410 + 1·D413, looked up at 0x20198a40 ✅.

| D404 | D407 | D410 | D413 | Region code | Country |
|---|---|---|---|---|---|
| – | – | – | – | **0** | Japan |
| – | – | – | ● | **1** | USA |
| – | – | ● | – | **2** | Europe |
| – | ● | – | – | **3** | Italy |
| – | ● | – | ● | **4** | Spain |
| – | ● | ● | – | **5** | Taiwan |
| – | ● | ● | ● | **6** | Korea |
| ● | – | – | ● | **7** | export |
| | | | | 0 | every other combination |

**Code 0 is Japan, code 1 the USA** ✅. In the firmware, code 0 gets Japanese speech, the UTC +9 clock offset, a Japanese preset name and the Japanese band plan as defaults. Code 1 is the only one that keeps 60 m, and
it has a list of US 60 m channels. On the boards, N5YIZ's diagram of all versions and an owner's description of photos of US boards both have D413 on the US radio ([forum thread](https://www.worldwidedx.com/threads/ic-7300-confusion.265600/), posts 11 and 13); the same owner's
radio, bought in Japan, has exactly the Japanese set. The parts list doesn't give D413 to #02 (USA), so it is wrong or incomplete there.

What else the region code decides:

| Code | Effect | Code address |
|---|---|---|
| 0 | After a reset: "Band Edge Beep" = ON (User) & TX Limit, speech in Japanese, UTC +9:00. Preset 1 has a Japanese name. The User Band Edges start as the Japanese band plan, so **transmit is limited to it** until the setting is changed ✅ live | 0x2003dcc0, 0x2004bf2c, 0x2003c20c |
| 1 | 60 m stays in spite of D405. A list of five US channels for USB: 5.3305, 5.3465, 5.3665, 5.3715, 5.4035 MHz. The third is the old one: the US moved it to 5.357 in 2012 and no firmware version has the new value. The band itself is open from 5.255 to 5.405, so 5.357 works too ✅ live. The list only matters when the owner's User Band Edges leave these frequencies out: they transmit even then | 0x2003be94, 0x200133d8 |
| 2, 3, 4 | 70 MHz: its band button, SWR graph band and "TX Delay (70M)" (needs D401) | 0x2003c634 |
| 3–6 | other start-up frequencies in the band stacking registers for some bands | 0x2003c600 |
| 5, 6 | with D416: ham bands only on receive | 0x2003bd80 |

### 2. Receive table (D416)

| Region code | D416 | Receive, before the rules |
|---|---|---|
| 0–4, 7 | either | 0.03–74.8 MHz |
| 5, 6 | – | 0.03–74.8 MHz |
| 5, 6 | ● | the same ranges as transmit for that country. Also hidden: "MF Band ATT", the scope's Fixed Edges below 2 MHz and at 30–45 and 60–74.8 MHz, and the general-coverage band button |

### 3. Rules for both tables (D401, D402, D405)

| Rule | When | Effect |
|---|---|---|
| D401 | not fitted | ranges that start at 30–74.8 MHz are dropped |
| D405 | fitted, and region code isn't 1 | the range that starts at 5.255 MHz is dropped |
| D402 | not fitted | an edge strictly between 7.0 and 7.3 MHz moves out to 7.0 or 7.3 MHz |

Then ranges that touch are joined. The rules also run on the wide-open transmit tables below.

### 4. Transmit table (D419 and D422)

| D419 | D422 | Transmit, before the rules |
|---|---|---|
| ● | ● | **the country's ham bands** (every factory radio) |
| ● | – | 0.1–74.8 MHz |
| – | ● | 1.6–54 MHz |
| – | – | 1.6–30 and 50–54 MHz |

Receive always limits transmit. Without D401, all of these end at 30 MHz.

## The factory versions

The diodes are from the service manual's parts list and from [N5YIZ's diagram](https://www.worldwidedx.com/threads/ic-7300-confusion.265600/) of the eight versions. They agree except for D413: only the diagram gives it to the USA, only the parts list to the export version.
The firmware has a region code for each of the two with D413 (1 and 7) and none for D404 alone, so both should have it 🟢. The number and `1A D5` follow from that; nobody has sent us an answer from a radio yet.

| Version | Diodes besides the ten in every radio | Code | Number | CI-V `1A D5` |
|---|---|---|---|---|
| #01 Japan | D420 D423 | 0 | 0x1dfe1 | `08 07 0F 0B 08 00` |
| #02 USA | D413 | 1 | 0x11ff1 | `08 0F 0F 08 08 00` |
| #03 Europe | D410 D417 | 2 | 0x13fe9 | `09 07 0F 0C 08 00` |
| #05 Italy | D407 D417 | 3 | 0x13fe5 | `0A 07 0F 0C 08 00` |
| #06 Spain | D407 D413 D417 | 4 | 0x13ff5 | `0A 0F 0F 0C 08 00` |
| #07 Taiwan | D407 D410 | 5 | 0x11fed | `0B 07 0F 08 08 00` |
| #08 Korea | D407 D410 D413 | 6 | 0x11ffd | `0B 0F 0F 08 08 00` |
| #12 export | D404 D413 | 7 | 0x11ff3 | `0C 0F 0F 08 08 00` |

In every radio: D401, D402, D403, D405, D408, D411, D414, D416, D419, D422. The 50 W and 10 W Japanese models probably have D406 or D409 too 🟡.

**Correction, 2026-12-31**: these notes used to say that D402 is never fitted, and gave 0x13ee9 (`09 07 07 0C 08 00`) for a European radio. That value lets it transmit up to 7.3 MHz. The parts list has D402 without a tag, so it is
in every radio, and the European value is **0x13fe9**.

What each version may transmit on: [band-plans.md](band-plans.md).

## Where each diode is used

| Diode | Where | What it does there |
|---|---|---|
| D401 | 0x2003bd80, 0x2003be94 | the rule above |
| | 0x2003df34 | hides "TX Delay (50M)", "TX Delay (70M)", item 0x2b, and the Fixed Edges from 30 MHz up |
| | 0x2000a604, 0x2003c634 | no band button for 6 m; no 70 MHz |
| D402, D405 | 0x2003bd80, 0x2003be94 | the rules above |
| D403 | 0x2003c5c4 → 0x200134b4 | number of CTCSS tones, for CI-V (0x2000b98c), the dial (0x20017db8) and the tone list (0x20065dec) |
| D404, D407, D410, D413 | 0x2003bca8 | region code |
| D406, D409 | 0x2003c55c | power class, see below |
| D416 | 0x2003c0ec, 0x2003c5d4, 0x2003c634, 0x2003df34 | receive table, general-coverage band button, 70 MHz off for codes 5 and 6, hidden items |
| D417 | 0x20013398 | transmit check with ∆TX |
| D419, D422 | 0x2003bd34 | transmit table |
| D420 | 0x2003e244 | shows "4630kHz" in the Emergency menu |
| | 0x2000de74 | accepts CI-V `1A D1` |
| | 0x2002ae78 | without it, the 4630 kHz mode is switched off |
| D423 | 0x2003dcf0 | default display language |
| | 0x2003dc8c, 0x2000d5b0 | Japanese text entry offered in any display language |
| | 0x2003a828 | a byte in the screen model, only seen compared for a full redraw |
| bit 23 | 14 places in the clock and I²C code, e.g. 0x200519f0 | registers of the other clock chip |

**Transmit check** (0x20013348, D417) ✅ live with 14.3495 MHz, USB:

| ∆TX | Transmit at | Without D417 | With D417 |
|---|---|---|---|
| off | 14.3495 | transmits | transmits |
| −1 kHz | 14.3485 | transmits | transmits |
| +1 kHz | 14.3505, out of the band | **transmits** | no power |
| −1 kHz, dial at 14.3505 | 14.3495 | no power | no power |

The dial frequency must be in the band in all cases.

**Power class** (D406 and D409; RAM 0x20390211) ✅ code, not compared on a radio:

| | 0: neither | 1: D406 | 2: D409 |
|---|---|---|---|
| Which model | 100 W | 50 W or 10 W? 🟡 | 50 W or 10 W? 🟡 |
| Thresholds from the PA's supply voltage (0x200206a8) | row 1 of 0x2018c5a4 | row 2 | row 3 |
| "Tuner" emergency option (0x20020508, 0x20041d20) | limits to 50 W and says so | no limit, other text | as class 1 |
| DSP word 0x22, bits 7..6 | 0 | 1: other AM level | 2 |

## Copies of the word

| Where | Used for |
|---|---|
| RAM 0x20390214 | the word that everything above reads (0x20390204 in 1.11–1.30). Before it, 0x20390210: number of receive ranges, power class, region code |
| EEPROM 0x3E44 | the word from the last start, for the reset check. Rewritten from the matrix at every start, so changing it changes nothing |
| Settings file on the SD card | a copy goes into each file, at offset 0x2018 ✅ (buffer 0x203a2ff8, word 0x203a5010; EI3HG found it there in files from a real radio). Loading "all" writes the file's word to EEPROM (0x200226a0), and the next start compares against it. So a file from a radio with wider receive should cause an All Reset 🟡 (not tried) |
| DSP word 0x22 | only the power class |

The DSP, the FPGA and the front panel never get the word itself.

## A fixed value instead of the diodes

`sdk/loader/build.py --diodes` puts a value in the firmware and leaves the matrix alone, which frees 11 CPU pins: [sdk/loader/README.md](../sdk/loader/README.md). In the emulator, `-global rza1h-gpio.diodes=0x13fe9`
fits the diodes of a European radio.

## EI3HG's radio: 0x8040 from one short? (issue #2)

A European radio, bought used, with D422 lifted at one end for wide transmit. Its settings files hold **0x8040**: only D419 and D423, though D423 isn't fitted in Europe. What its owner sees is what the tables say for that value ✅: nothing from
30.000 MHz up (29.999999 is accepted), no 50 or 70 MHz, Japanese menus after a reset, the gaps in 80 m (Japanese User Band Edges), and edges that go back at every start (see [above](#what-happens-at-power-on)). In the emulator, too, receive and transmit end at 30 MHz with it; with D401 added
(0x8041) both go to 74.8 MHz.

**One short between `P5_7` and `P5_9` would give exactly this value** 🟢 (calculated, not measured):

- `P5_7` is the column of D422 and D423, `P5_9` the middle row. Joined, they read as "D423 fitted".
- The scan drives one column high and the other seven *low* (outputs, PM5 = 0x700). So `P5_7` then holds the middle row down whenever another column is scanned. That hides D402, D405, D408, D411, D414 and D417, and loads their
  columns `P5_0`–`P5_5` so much that D401, D403, D410 and D416 on them read as missing too.
- `P5_6` has no middle diode in a European radio, so D419 is still seen.

`tools/diodes_short.py 0x8040 eur -422` tries all 77 single shorts between the 11 lines, ground and 3.3 V: only this one gives 0x8040, with four sets of values for the CPU's outputs and input threshold. And it is a likely place: D422's
upper pad (anode, `P5_7`) lies right below the copper strip of the middle row, where a lifted diode leaves solder. Without the short such a radio reads 0x13f69; with D422 back, 0x13fe9.

## Reports from real radios

Not checked by us. All fit the tables above unless noted.

- **D422 out** opens transmit to 0.1–74.8 MHz (EI3HG's radio had it lifted for that, and 70 MHz worked then), and **D405 out** opens 60 m, on a European radio ([YO3HJV](https://yo3hjv.blogspot.com/2016/03/icom-ic-7300-marscap-extended-tx.html), after PA2DB).
- **D416 out** "opens receive", says the same page. Only Taiwanese and Korean radios need that; others already receive 0.03–74.8 MHz.
- **Japanese radio, D420 and D423 out** is described as making a US radio ([thread](https://www.worldwidedx.com/threads/ic-7300-confusion.265600/), quoting a seller). It doesn't ✅ live (0x11fe1): the region code stays 0, so 60 m is missing and a reset brings back the Japanese band plan and speech. That needs
  D413 as well. The seller's "gaps in 80 m" are the Japanese User Band Edges.
- **D413 removed by mistake** lost 6 m, and putting it back didn't help (YO3HJV's page). The tables don't explain that; perhaps something else was damaged.

## Open

- `1A D5` from any real radio, and whether a Japanese 50 W or 10 W model has D406 or D409.
- What D408, D411 and D414 were meant for. They are fitted everywhere and no firmware reads them.
- Is D413 really fitted on the export version? If not, it has region code 0 with the Japanese defaults, which is unlikely.
