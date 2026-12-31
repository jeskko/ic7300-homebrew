# IC-7300 band plans by country

What each version of the radio may transmit and receive on, from the tables in main firmware 1.42. How the diodes pick these tables: [diode-matrix.md](diode-matrix.md). `python3 tools/diodes.py eur` prints the result for a
version or any other set of diodes. Frequencies in MHz. In the firmware they are 32-bit numbers in Hz, low and high in pairs, ending with 0xffffffff; "2.0", "4.0" and "30" are 1 Hz less there (1.999999).

Older text: [band-plans-history.md](band-plans-history.md). Marks: ✅ confirmed, 🟢 very likely, 🟡 a guess.

## What a factory radio does

With its own diodes fitted ✅ (firmware code run for every version; Europe, USA, Japan and Taiwan also live in the emulator):

| Band | Japan | USA | Europe | Italy | Spain | Taiwan | Korea | export |
|---|---|---|---|---|---|---|---|---|
| Region code | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| 160 m | 1.8–2.0 | 1.8–2.0 | 1.81–2.0 | **1.83**–2.0 | 1.81–**1.85** | 1.8–**1.9** | 1.8–**1.825** | 1.81–2.0 |
| 80 m | 3.5–4.0 | 3.5–4.0 | 3.5–3.8 | 3.5–3.8 | 3.5–3.8 | 3.5–3.5125, 3.55–3.5625 | 3.5–3.55, 3.79–3.8 | 3.5–4.0 |
| 60 m | – | **5.255–5.405** | – | – | – | – | – | – |
| 40 m | 7.0–7.3 | 7.0–7.3 | 7.0–7.2 | 7.0–7.2 | 7.0–7.2 | 7.0–**7.1** | 7.0–7.2 | 7.0–7.3 |
| 30 m | 10.1–10.15 | 10.1–10.15 | 10.1–10.15 | 10.1–10.15 | 10.1–10.15 | **10.13**–10.15 | 10.1–10.15 | 10.1–10.15 |
| 20 m | 14.0–14.35 | same | same | same | same | same | same | same |
| 17 m | 18.068–18.168 | same | same | same | same | same | same | same |
| 15 m | 21.0–21.45 | same | same | same | same | same | same | same |
| 12 m | 24.89–24.99 | same | same | same | same | same | same | same |
| 10 m | 28.0–29.7 | same | same | same | same | same | same | same |
| 6 m | 50–54 | 50–54 | 50–52 | 50–52 | 50–52 | 50–50.0125, 50.11–50.1225 | 50–54 | 50–54 |
| 4 m | – | – | 70–70.5 | 70–70.5 | 70.15–70.25 | – | – | – |
| **Receive** | 0.03–74.8 | 0.03–74.8 | 0.03–74.8 | 0.03–74.8 | 0.03–74.8 | only the bands above | only the bands above | 0.03–74.8 |

- **Japan** is narrower in practice: see below.
- **USA**: there is also a list of five channels for USB: 5.3305, 5.3465, 5.3665, 5.3715 and 5.4035 (0x20198e34, 0x200133d8). The third is the US channel from before 2012 (5.357 now), but the whole range is open anyway. How the USA was tied to code 1: [diode-matrix.md](diode-matrix.md#1-region-code-d404-d407-d410-d413).
- The service manual gives codes, not countries: JAP, USA, EUR, ITR, ESP, TPE, KOR, EXP. Taiwan for TPE (Taipei) is a reading of the code 🟢.
- The manual's "HF/50/70 MHz" for EUR, ITR and ESP and "HF/50 MHz" for the others match the 4 m row ✅.

## The tables in the firmware

Every table also has 60 m (5.255–5.405). D405, fitted in every radio, takes it out again, except with region code 1.

| Region code | Transmit (pointers at 0x20198a20) | Receive (pointers at 0x20198a00) |
|---|---|---|
| 0 Japan | 0x20198ad0 | 0x2019892c |
| 1 USA | 0x20198b2c, same content as code 0 | 0x2019892c |
| 2 Europe | 0x20198b88 | 0x2019892c |
| 3 Italy | 0x20198bec | 0x2019892c |
| 4 Spain | 0x20198c50 | 0x2019892c |
| 5 Taiwan | 0x20198cb4 | 0x20198cb4; without D416 0x2019892c |
| 6 Korea | 0x20198d20 | 0x20198d20; without D416 0x2019892c |
| 7 export | 0x20198d84 | 0x2019892c |
| Without D419 or D422 | 0x201989c4, 0x201989d8, 0x201989ec | |

0x2019892c is 0.03–29.999999 and 30.0–74.8. The tables that the running firmware uses are built from these at 0x203d9f88 (receive) and 0x203d9ff4 (transmit) at every start.

## Japan's own band plan

The transmit table of code 0 is wide, but a second table (0x20198940) has the Japanese (JARL) plan. It is the default content of the User Band Edge list (0x203de24c) when the region code is 0 ✅:

| Band | Japanese plan |
|---|---|
| 160 m | 1.8–1.875, 1.9075–1.9125 |
| 80 m | 3.5–3.58, 3.599–3.612, 3.662–3.687, 3.702–3.716, 3.745–3.77, 3.791–3.805 |
| 40 m | 7.0–7.2 |
| other bands | as in the table above, without 60 m |

With code 0 a reset also sets "Band Edge Beep" (item 0x22) to "ON (User) & TX Limit", so transmit is limited to this list ✅ live: 3.55 MHz transmits, 3.59 and 7.25 MHz don't. The owner can change both the
setting and the list. On other versions the list starts as a copy of the transmit table and the setting is "ON (Default)".

Code: `freq_is_out_of_band` (0x200132f0) and `classify_frequency_to_band` (0x20013218) choose between the transmit table and the user list; `tx_band_table_working_load` (0x2003c20c) fills the list; the beep is
`band_edge_beep_check_and_fire` (0x20017830).

## Checked against published band plans

Checked the diode-derived region_code↔country assignments against real, independently-published national
amateur band plans via web search. Three separate, exact matches found — strong, independent evidence the
identification is correct, not just a clean-looking coincidence of the diode arithmetic:

- **ESP (region 4) — confirmed.** Spain's real amateur 70 MHz allocation was extended to exactly
  **70.150-70.250 MHz** effective 27 October 2017 (ARRL/IARU reporting). This is an **exact** match to
  region 4's ROM table, down to the kHz — not just "narrower," the identical numbers.
- **ITR (region 3) — confirmed, and this directly answers the "why does EUR/ITR only differ in 160m"
  question below.** Italy's real amateur 160m allocation is `1.830-2.000 MHz`/`1.830-1.850 MHz` (per
  Italian regulatory sourcing found via search), not the general European/CEPT `1.810-2.000 MHz` edge —
  an **exact** match to region 3's 160m row, and the *only* thing that differs between region 2 and region
  3's ROM tables (every other band is byte-identical between them — re-checked directly, not assumed). So
  the 160m-only difference this project found is not a weirdly narrow way to distinguish EUR from ITR —
  it's the actual, correct, single real-world distinguishing feature between the general European and
  Italian national allocations on this particular band. `region_code` 2 = EUR follows by elimination.
- **KOR (region 6) — confirmed** on two independent bands: Korea's real published band plan (Korea Amateur
  Radio League, `karl.or.kr`) gives 160m `1.800-1.825 MHz` and 80m `3.500-3.550 kHz` — both an **exact**
  match to region 6's ROM table (160m row, and the first of its two 80m segments).
- **TPE (region 5)** — no specific, citable Taiwanese national allocation table found this session to check
  against; remains derived-but-unconfirmed (see above).

These are all `WebSearch` results, not primary regulatory documents pulled directly — treat as corroborating
evidence (three independent exact numeric matches is strong), not the same evidentiary tier as the ROM
reads or the service-manual PDF text itself. Worth pulling the actual Italian (ARI)/Korean (KARL)/Spanish
(URE) primary source documents directly if this ever needs to be airtight.

Sources: [ARRL: Spain Extends Amateur Privileges on 70 MHz](https://www.arrl.org/news/spain-extends-amateur-privileges-on-70-mhz), [Tourist Ham Radio in Italy — IW5EDI](https://www.iw5edi.com/ham-radio-reference/tourist-ham-radio-in-italy), [KARL Band Plan 1.8 MHz (160M)](https://myerseng.com/Publico/Korea-Band-Plan-2004.pdf), [Band Plan in Korea — karl.or.kr](https://www.karl.or.kr/bbs/board.php?bo_table=info&wr_id=15).

## Open

- No published Taiwanese band plan has been found to compare with code 5.
