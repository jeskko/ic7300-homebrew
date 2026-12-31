# Diode matrix — full session history

Full session-by-session narrative and evidence trail for the base-configuration
diode matrix (P5 GPIO) investigation. See
[notes/diode-matrix.md](diode-matrix.md) for the current living-reference
summary — what's confirmed, the up-to-date tables, and open questions.

This file is the permanent record: every session's findings, false starts,
and corrections, in chronological order. Nothing here is cut or summarized;
`diode-matrix.md` is the condensed, current-state view built from this.

## Initial investigation

The foundational scan-mechanism writeup, initial bit-layout derivation, first
confirmed consumers, and the first round of decoded tables/hypotheses,
before any of the numbered follow-up sessions below. (The scan routine,
confirmed bit layout, and living-reference tables from this investigation
are kept up to date in `diode-matrix.md`; this section preserves the
original narrative as first written.)

### Living reference: region code from diodes 404/407/410/413

4-bit index = `8×D404 + 4×D407 + 2×D410 + 1×D413` (1 = diode present, 0
= absent), looked up in `DAT_2003c7fc` → `region_code`. Only 7 of 16
combinations produce a non-zero code:

| D404 | D407 | D410 | D413 | Index | Region code | Notes |
|---|---|---|---|---|---|---|
| — | — | — | — | 0 | 0 (default) | |
| — | — | — | ✓ | 1 | 1 | |
| — | — | ✓ | — | 2 | 2 | |
| — | — | ✓ | ✓ | 3 | 0 | |
| — | ✓ | — | — | 4 | 3 | |
| — | ✓ | — | ✓ | 5 | 4 | |
| — | ✓ | ✓ | — | 6 | **5** | Combined with D416 → general-coverage RX unlock |
| — | ✓ | ✓ | ✓ | 7 | **6** | Combined with D416 → general-coverage RX unlock |
| ✓ | — | — | — | 8 | 0 | |
| ✓ | — | — | ✓ | 9 | 7 | |
| ✓ | * | * | * | 10-15 | 0 | All remaining combinations with D404 present (except idx 9) |

Country/market name correlation (JAP/USA/EUR/ITR/ESP/TPE/KOR/EXP from
the user's photo) to these region codes 1-7 is **not yet confirmed** —
see the "real-world confirmation" section below for the open numbering
mismatch (internal codes only go to 7, Icom's public numbering goes to
at least 12).

### The scan routine: `FUN_2003bb88` (body.bin, RAM)

Uses the RZ/A1H manual's documented Port 5 data register, `P5` at
`0xFCFE3014` (found via `grep` against the manual text — `PM5`/`PMC5`
mode-control registers are at `0xFCFE3314`/`0xFCFE3414`, not directly
referenced by this routine, so pin direction setup for P5 happens
elsewhere, not traced). Located by searching `body.bin` for the register
block's base literal `0xFCFE3000` — found 14 candidate references,
checked each; this was the one touching offset `+0x14`.

```c
uVar1 = P5;                          // save current P5 value
for (bVar4 = 0; bVar4 < 8; bVar4++) {
    P5 = sVar7;                      // sVar7 = 1,2,4,...,128 — one-hot column drive
    // debounced read loop: wait for P5 bits 8/9/10 (rows) to read stable
    local_28 = (local_28 & mask) | (row_top<<24 | row_mid<<16 | row_bot<<8);
    local_28 = local_28 >> 1;        // shift accumulator right every iteration
    sVar7 <<= 1;
}
P5 = uVar1;                          // restore original P5 value
*DAT_2003c7f8 = local_28;            // store final scan result
```

Drives columns `P5_0`→`P5_7` one at a time (one-hot), reads rows
`P5_8`/`P5_9`/`P5_10` each time with a debounce/stability loop, packs the
result into a 32-bit accumulator via repeated right-shift.

### Confirmed bit layout of the scan result (`DAT_2003c7f8`)

Worked out from the shift math (each iteration's data shifts right once
per *remaining* iteration, so earlier columns end up at lower final bit
positions): final result packs as **bits `[0-7]` = row-bottom (`P5_8`)
results for columns 8,7,6,5,4,3,2,1** (bit0=col8, bit7=col1), **bits
`[8-15]` = row-middle (`P5_9`)** same column order, **bits `[16-23]` =
row-top (`P5_10`)** same order (only col6/7/8 meaningful — cols 1-5 are
the schematic's N/A positions). Mapped onto the user's diode numbers:

| Bit | Diode | Row/col |
|---|---|---|
| 0 | 401 | bottom, col8 |
| 1 | 404 | bottom, col7 |
| 2 | 407 | bottom, col6 |
| 3 | 410 | bottom, col5 |
| 4 | 413 | bottom, col4 |
| 5 | 416 | bottom, col3 |
| 6 | 419 | bottom, col2 |
| 7 | 422 | bottom, col1 |
| 8 | 402 | middle, col8 |
| ... | ... | (same pattern, +402 per bit within the row) |
| 16 | 403 | top, col8 |
| 17 | 406 | top, col7 |
| 18 | 409 | top, col6 |

### Confirmed consumers — this firmware only actually reads a few of these

- **`FUN_2003bca8(value)`** — extracts **bits 1-4** (weighted 8,4,2,1)
  into a 4-bit index, looks up a byte from a table at `DAT_2003c7fc`.
  Bits 1-4 = **diodes 404, 407, 410, 413** (row-bottom, columns 7-4).
  **Read as: a 4-bit binary-coded selector (16 possible values) into a
  configuration table** — the classic pattern for a factory-set
  region/market variant selector (different frequency allocations per
  country). Table contents at `DAT_2003c7fc` not yet decoded.
- **`FUN_2003c634`/`FUN_2003c6c0`** — both test **bit 0 (diode 401)** to
  gate whether the region-mode value (from `FUN_2003bca8`) is checked at
  all, and separately test **bit 5 (diode 416)** — when the mode value is
  5 or 6 *and* diode 416 is present, a feature gets force-disabled
  (return value flips to 0). Reads as: diode 401 = "region check
  applies", diode 416 = some kind of override/service flag interacting
  with specific region-mode values.
- **`FUN_2003c5d4`** — tests **bit 5 (diode 416)** standalone; if
  present, returns a value from a different table (`DAT_2003c85c`,
  indexed by a byte at `DAT_2003c800+2`) — diode 416 gates a second,
  separate lookup.
- **`FUN_2003c5c4`** — returns **bit 16 (diode 403)** directly as a raw
  value (not just tested as boolean) — used as data somewhere, not yet
  traced further.
- **`FUN_2003bc68`** — ties the whole thing to persistent storage: reads
  a previously-saved 4-byte value under parameter tag **`0x3e44`** (via
  `FUN_2001e510`, a generic settings-store getter), `memcmp`s it against
  the live scan (`DAT_2003c7f8`), and writes the new value back (via
  `FUN_2001e484`, the setter) if it changed. **The diode-matrix state is
  persisted to the EEPROM every boot** — confirms the diode matrix and
  general EEPROM settings storage share the same underlying
  parameter-ID-keyed get/set API, tying together both parts of the
  user's original question.

Not yet confirmed by this firmware *(as of the 2nd session; superseded —
402, 405, 406, 409, and 423 are now all confirmed, see the 3rd- and
4th-session sections below)*: diodes 402, 405, 408, 411, 414, 417,
419, 420, 422, 423, 406, 409 (middle row entirely, most of top row, and
the higher bottom-row columns) — no reference to those specific bit
positions found in `body.bin`. Either genuinely unused in this
build/market, reserved for other hardware variants, or read by code not
yet located (e.g. via the same "3.4.2024" era functions not yet
traced, or possibly base.dat rather than body.bin — not checked).

### Decoded: this is Icom's regulatory/regional feature-restriction system

Traced the lookup tables and callers. `DAT_2003c7fc` (the 4-bit
region-code table diodes 404/407/410/413 index into) contains, at
indices 0-15: `[0,1,2,0,3,4,5,6,0,7,0,0,0,0,0,0]` — only 7 of the 16
possible 4-diode combinations map to a non-zero region code (1-7); the
rest (including "no diodes populated") map to 0/default. `DAT_2003c85c`
(diode 416's separate table) is `[0×13, 2, 0, 3]` — only two non-zero
entries, at indices 13 and 15 (index itself comes from a runtime value,
not statically known).

**Diode 403 is a clean, direct confirmation**: `FUN_200134b4` returns
ASCII `'1'` if diode 403 is present, else `'2'` — **this is Icom's real
"Type 1"/"Type 2" market/regulatory variant designation**, the same one
printed on their spec sheets and manuals.

**`FUN_2003df34`** (called from at least 4 places) is a large
feature/menu-item gatekeeper: takes a numeric item code (~40+ distinct
values seen, ranging `0x24`–`0xf6`) and returns whether that item is
enabled, via a big dispatch checking:
- diode 401 (`uVar2 & 1`) — "does the region restriction apply at all"
- the region code (1-7, from diodes 404/407/410/413) via
  `FUN_2003c634`/`FUN_2003c6c0` — different codes gate different items
  differently (some check the code is in `{2,3,4}`, others treat
  `{5,6}` as special — see `FUN_2003bd04`, reused consistently to mean
  "special region" across the gating system)
- diode 416 (`uVar2 & 0x20`) combined with `FUN_2003bd04`
  (region code 5 or 6) — a secondary override path

This is exactly the shape of Icom's real-world regulatory feature
restriction (extended/out-of-band TX range, band-plan restrictions, etc.
— the kind of thing that legitimately varies by country's amateur radio
licensing rules), gated by a factory-set hardware strap (the diode
matrix) rather than firmware alone — consistent with needing to survive
a firmware *update* without the region designation changing (matches
why it's persisted to EEPROM and re-synced every boot, not just held in
RAM).

**Not yet decoded**: which of the ~40+ numeric item codes (`0x24`-`0xf6`)
corresponds to which actual named feature/menu item — would need
cross-referencing these codes against wherever the menu system's own
item-ID scheme is defined (not yet located). Also not decoded: what
region codes 1-7 correspond to as actual country/market names (no
string table found tied to these small integers directly — would need
tracing further, or may simply not be spelled out anywhere in the
firmware as human-readable strings at all).

### Found the menu-item table — CORRECTED: byte0 is a value-format code, not a "gate category"

`get_next_hidden_menu_item` (`FUN_2000d380`) indexes a table at
`DAT_2000e230` (real address `0x2018a698`) by **menu item number**
(0-based, up to `0xda`-1 = 217 items — so **216 menu items total**),
4 bytes per entry: `[format_type_byte, flag_byte, region_code_lo,
region_code_hi]`. `region_code` (the 2-byte value) is passed directly to
`is_feature_enabled_for_region`. Dumped and decoded all 216 entries —
distribution by the first byte:

- **128 items**: `0x00`
- **52 items** (menu indices 111-215): `0x0a`
- **8 items** (indices 103-171): `0x0b`
- **Remaining ~28 items**: spread across `0x01`-`0x09`, mostly 1-4 items
  each

**Correction, found by tracing further**: `get_next_hidden_menu_item`'s
own caller, `FUN_2000ffb0`, feeds this table's first byte into
`FUN_2000fd48` as `param_2` of a `switch` — and `DAT_20010854`
(referenced there) resolves to the **exact same address**
(`0x2018a698`) as `DAT_2000e230`. **This is the same table, and that
first byte is a value-formatting type code**, not a region-gate
category: `0`=byte, `1`=word, `4`/`5`=BCD-like time/frequency scaling
(note the `%60` — classic minutes/seconds formatting), `8`=raw blob
copy, `0xa`=formats *two* values back-to-back (a min/max pair). The
correlation with region-gating I originally read as "gate category" is
real but indirect: band-edge/frequency-limit settings naturally need
*both* a min/max-pair format *and* region gating — same underlying
setting, two separate properties of it, not one causing the other.

This also reframes what this code path is for: it builds a byte-packed
**value representation** of a setting (not a display string) — plausibly
the serialization for CI-V get/set-setting commands or EEPROM read/write,
not the UI menu label. **Menu item *names* are therefore still a
separate, not-yet-found table** — correlating against the "Set Mode"
menu string table (`~0x2032f000`-`0x20360000`, see [[firmware-update]])
remains open, and this value-formatting table isn't the bridge to it
after all.

### Real-world confirmation: Icom sells/documents named regional "Version" variants

User found a reference image (3rd-party site) showing 8 labeled IC-7300
"Versions" with their diode-population patterns: `JAP #01`, `USA #02`,
`EUR #03`, `ITR #05`, `ESP #06`, `TPE #07`, `KOR #08`, `EXP #12`
(numbers skip 4, 9, 10, 11 — likely more variants exist beyond these 8).
Matrix in that image is rotated 90° clockwise relative to the user's own
PCB-derived layout above, but the diode numbers (401-423) are the same
scheme. **This independently confirms the region/variant mechanism is
real, not just a plausible reading of the disassembly** — Icom really
does ship country-specific hardware-strapped variants of this exact
shape.

**Upgraded to official confirmation, 2026-08-27**: the service manual
itself (§ Introduction, page 1, user-supplied) has an authoritative
`MODEL/VERSION/VERSION NUMBER/OPERATABLE BANDS` table, matching the
third-party photo's numbers exactly (`USA #02`, `EUR #03`, `ITR #05`,
`ESP #06`, `TPE #07`, `KOR #08`, `EXP #12` — no `JAP #01` row in this
particular manual, otherwise identical) — no longer a third-party-photo
claim, this is Icom's own documentation. It adds one new fact the photo
didn't give us: **band access grouped by version** — `EUR`/`ITR`/`ESP`
are `HF/50/70 MHz` (70 MHz/4m band unlocked), while `USA`/`TPE`/`KOR`/
`EXP` are `HF/50 MHz` only (no 70 MHz). This lines up with the confirmed
D405 60m-band finding and [[ic7300-signal-chain]]'s spec-sheet numbers
(`70.000000~70.500000 MHz` transmit, marked "depending on the
transceiver version" — same page also independently confirms the 60m
segment as `5.255000~5.405000 MHz`, exactly matching this file's D405
finding, and general-coverage receive as `0.030000~74.800000 MHz`,
matching D416's finding to within rounding — see [[ic7300-signal-chain]]
for the source).

**Not yet reconciled precisely**: our internally-decoded 4-bit region
code (diodes 404/407/410/413) only produces valid values 1-7 (`DAT_2003c7fc`'s
table, see above) — 9 of 16 possible diode combinations map to 0/invalid.
But Icom's own public "Version #" numbering goes at least to 12. Possible
explanations, not yet checked: this firmware version's table doesn't
cover all variants ever made; the public "Version #" catalog number
differs from the internal `region_code` value and there's another
translation step between them; or the numbering schemes are simply
unrelated (Version # = a service/parts catalog identifier, region_code =
purely internal firmware logic). Worth deliberately reading a couple of
diode patterns pixel-by-pixel from a higher-res version of that image
(or the user's own board) and computing the resulting region_code via
the confirmed formula (bits 1-4 of the diode-matrix scan, weighted
8,4,2,1) to check whether they line up directly.

### User lead: D423/D420 are JP-model-only — likely Language / Emergency Mode

User's domain knowledge: diodes 423 and 420 are populated only on the JP
(Japan) variant, hypothesized as enabling (a) a language-related setting
and (b) Japan's "Emergency Mode" (permits transmitting into a
poorly-matched antenna at reduced power — a real Japanese amateur radio
regulatory allowance for disaster/emergency communication).

Mapped to bits via the confirmed formula (row-middle, bit = `16 -
column`): **D423 (middle, col1) → bit 15**, **D420 (middle, col2) → bit
14**.

Checked all 8 known consumers of the live diode-scan value
(`DAT_2003c7f8`) — none test bits 14/15 *(superseded, 4th session: bit 15/D423
**is** now a confirmed consumer, in `FUN_2003df34`/`FUN_2003dcc0` — see the
4th-session section above; bit 14/D420 is still unconfirmed)*. Independently
confirmed both named features are real and present in this firmware via
string search:
`"SPEECH Language"`/`"Display Language"` (menu items), `"EMERGENCY
MODE"` (banner string) and `"EMERGENCY"` (a top-level Set Mode category
alongside RX/TX/DISPLAY/KEYER MEMORY). The `"EMERGENCY MODE"` banner is
drawn by `FUN_2009060c`, a screen-rendering function — it displays the
banner based on an already-computed flag, but doesn't itself test the
diode bits, so its setter is what would need to be found.

**Not resolved (D420 only) — the setter for that flag isn't among the 8
known diode-scan consumers** *(D423's half of this is now resolved, see
4th-session section above — real, direct bit-15 consumer found in
`FUN_2003df34`/`FUN_2003dcc0`)*. Two explanations not yet distinguished for
D420: (1) it's read via the EEPROM parameter path (`0x3e44` through the
generic `FUN_2001e510` getter) independently of the live RAM copy we've
been tracing — haven't exhaustively checked all callers of that generic
getter; or (2) it's in a code path/task not yet reached by any trace so
far. Good candidate for live verification once JTAG access is available
(watch bit 14, or `0x3e44` EEPROM reads, and see what touches it) rather
than more static tracing.

### Major finding: the band-edge table is the general-coverage RX unlock, confirms D416

User provided several more real-world claims: D416 = "open RX
0.030-74.8MHz", D422 = "open TX 0.1-74.8MHz", D419 = "must not be
removed", and (conflicting external sources) D403 vs D405 both claimed
for 60m/5MHz.

**Checked `is_feature_enabled_for_region`'s 13-row×4-column band-edge
table directly** (`FUN_2000edb0`/`FUN_2000f330`, base `DAT_2000f0c4` =
`0x20190ecc`, row `r` col `0` code = `0x8f + r*8`, min/max stored at
struct offsets `+12`/`+16`). Dumped all 13 rows' min values:

| Row | Min (MHz) | Max (MHz) |
|---|---|---|
| 0 | 0.030 | 1.595 |
| 1 | 1.600 | 1.995 |
| 2 | 2.000 | 5.995 |
| 3 | 6.000 | 7.995 |
| 4 | 8.000 | 10.995 |
| 5 | 11.000 | 14.995 |
| 6 | 15.000 | 19.995 |
| 7 | 20.000 | 21.995 |
| 8 | 22.000 | 25.995 |
| 9 | 26.000 | 29.995 |
| 10 | 30.000 | 44.995 |
| 11 | 45.000 | 59.995 |
| 12 | 60.000 | **74.795** |

**Row 0's min (0.030 MHz) and row 12's max (74.795 MHz) match the user's
quoted D416 range ("0.030-74.8MHz") almost exactly.** This settles what
this table actually is: not separate ham bands, but the **entire
general-coverage receiver spectrum split into 13 contiguous gated
segments** — row 2 (2.0-5.995 MHz) happens to contain the 60m/5.3MHz
allocation, but the table's real purpose is the general-coverage RX
unlock as a whole, not band-specific TX permission.

Traced `is_feature_enabled_for_region`'s dispatch for these row-start
codes: several (`0x8f`, `0x90-0x93`, `0x95-0x96`, `0xdf-0xf6`) require
**both** diode 416 (bit 5) present **and** the region code being exactly
5 or 6 (`FUN_2003bd04`) to return enabled — real, direct confirmation
that diode 416 gates this table, matching the user's claim. Diode 416 is
a necessary but not sufficient condition (needs region 5/6 too, i.e.
diodes 404/407/410/413 landing on that specific code — plausibly the
"EXP"/export variant per the real-world photo evidence).

**Caveat, not glossed over**: tracing one specific row-start code
(`0x97`, row 1) appeared to hit an *unconditional* deny in the dispatch
regardless of any diode. Haven't verified all 13 rows individually — the
core finding (table range matches D416) is solid; whether every row
follows the same diode416+region5/6 rule isn't confirmed.

**D403 vs D405 for 60m — checked D403, doesn't hold up for the
consumer traced.** `get_type1_type2_designation()` (diode 403's only
confirmed consumer) is used elsewhere as a loop bound over a table whose
values (670, 693, 719, 744, 770...) are the **standard 50-tone CTCSS
frequency table** (in 0.1 Hz units) — diode 403 controls whether a 51st,
non-standard tone (150.0 Hz) is available, not band/TX permission. This
doesn't support the "D403 enables 60m" claim for the path traced (though
Type 1/Type 2 could still matter elsewhere, unconfirmed). D405 not yet
checked directly — no consumer found for its bit (9) among the 8 known
`DAT_2003c7f8` references, same situation as D420/D423.

**D422 ("open TX 0.1-74.8MHz") and D419 ("must not be removed") — not
yet confirmed.** Correcting an earlier bit mix-up: bottom row col1=422,
col2=419 (not the reverse), so **D422 = bit 7, D419 = bit 6**. Neither
found among the 8 known consumers. D422's claimed range being so close
to the confirmed
RX table's range (0.1 vs 0.030 MHz low end, same 74.8 MHz high end)
suggests a parallel TX-specific table might exist nearby in memory —
worth checking `DAT_2000f0c4`'s table for a second nearby table, or
searching for a second 13-row structure with min starting at 100,000 Hz
instead of 30,000 Hz, if pursued further.

## D422 dig (2nd session) — still unconfirmed, ruled out two hypotheses

Tried three angles to find D422's ("open TX 0.1–74.8MHz") consumer,
given D416's confirmed RX table as a template:

1. **Sibling functions in the same dispatch table as the RX check**
   (`FUN_2000edb0`/`FUN_2000f330` live in a function-pointer table at
   `0x2018b430` alongside `FUN_2000ef5c`, `FUN_2000ed7c`, `FUN_2000ef1c`
   — checked all three as TX-check candidates). Dead end: `FUN_2000ef5c`
   is a trivial `return 0` stub, `FUN_2000ed7c` is an unrelated small
   config-setter, `FUN_2000ef1c` is also unrelated. None do a
   frequency-range check.
2. **TX-denial user-facing strings** (`"TX Inhibit"`, `"band edge"`,
   `"User Band Edge"`) — found all three as real strings, but none have
   any static reference (same wall as everywhere else), and "TX Inhibit"
   reads as a manual PTT-disable menu item (unrelated to region gating)
   while "User Band Edge" is a *user-configurable inner limit* — a
   different concept from the diode/region system's factory-set outer
   bound, not the mechanism itself.
3. **Structural parallel to the RX table** — checked whether the
   menu-item table's `0x104`/`0x105`/`0x10e`/`0x114`/`0x117` codes
   (initially flagged as a candidate parallel table) share the RX
   table's min/max-pair format (`gate_type=0x0a`). They don't — they use
   `0x01`/`0x02`/`0x0b` (single-value formats), so they're unrelated
   individual settings, not a structurally-parallel TX table.

**Correction from user**: the TX-capable indicator updates continuously
as you tune, *before* PTT is pressed — so it's evaluated in the same
"frequency changed, update display" path as the RX check, not a
separate PTT/key-down function. Retracted the "check the PTT path"
suggestion above accordingly.

**Also retracting part of angle 1 above**: re-examined `0x200105c0`,
`0x2000f314`, `0x20010654`, `0x20010664` (the other addresses I'd read
out of the `0x2018b430` table) directly — they're not function pointers
at all, just data words that happen to *decode* as plausible-looking
single instructions when read as code (e.g. `asrs r0,r4,#0xa`). My
original reading of that table as a `{function, tag}` dispatch was
mistaken.

**Not resolved, and genuinely hit diminishing returns on static tracing
for this specific question** — four distinct angles tried (dispatch-table
siblings, TX-denial strings, structural table matching, the corrected
table re-read above), all dead ends. Good candidate to set aside for
live verification (watchpoint on the TX-indicator state variable, or
single-stepping the display-update routine while tuning across a band
edge) rather than continue speculative static searching.

**Resolved, 5th session** — see "D419/D422 resolved" section below. `FUN_2003bd34`/`FUN_2003be94`,
neither of which existed in this project's notes until then. Turns out the real "0.1-74.8MHz open TX"
effect is D419's, not D422's — D422 alone only extends TX to 1.6-54 MHz.

## D405/D402 found, D419 still not found (3rd session)

Traced the master diode-init routine, `FUN_2003c530` (calls
`scan_diode_matrix_p5` → `sync_diode_matrix_to_eeprom` → two previously
unexplored functions `FUN_2003c0ec`/`FUN_2003c4dc`). `FUN_2003c0ec`
feeds bits 0 (D401), 5 (D416, inverted), 8 (D402, inverted), and 9
(D405, inverted) into `FUN_2003bd80`, an interval-merge algorithm that
builds a list of allowed frequency ranges from a source table (selected
per-region when D416 is present, a shared default table when absent).

**D405 resolved**: its (inverted) bit gates a single-value exclusion
check against `DAT_2003c81c` = **5.255 MHz** — confirmed as a real band
boundary, not a coincidence (`DAT_2003c81c`'s neighboring memory holds
7.000 MHz / 7.300 MHz, the 40m band edges). D405 present → the 5.255 MHz
range is excluded from the allowed list; D405 absent → included. This
directly confirms the "D405, not D403" external claim for 60m/5MHz band
access — first hard evidence resolving that specific conflict.

**D402 resolved (partially this session, fully in the 6th — see that section below for the concrete
effect)**: also a real input to the same function (inverted), gating a boundary-snap/clamp behavior — when
a range edge is within a threshold distance of some boundary, D402 controls whether that edge gets
replaced with an alternate value from `DAT_2003c820`/`DAT_2003c824`. Confirmed real; the practical
end-user effect (what those alternate values represent) not yet traced. **Correction, 6th session**: the
threshold constants are `DAT_2003c80c`/`DAT_2003c810` (not `DAT_2003c814`/`DAT_2003c818` as first
written here — those are a *different* pair, used by the unrelated D401 absent-fallback check found in
the 6th session).

**D419 (bit 6) still not found** — checked `FUN_2003c530`'s full call
chain (`scan_diode_matrix_p5`, `sync_diode_matrix_to_eeprom`,
`FUN_2003c0ec`, `FUN_2003bd80`) and re-confirmed the same 8 references to
`DAT_2003c7f8` as before (no new xrefs from recent disassembly fixes).
Bit 6 doesn't appear in any consumer found so far, across two separate
digging sessions from different angles.

**Resolved, 5th session** — see "D419/D422 resolved" section below. The consumer wasn't in any of the
functions already traced from this call chain; it's `FUN_2003be94`'s TX-table selector, a sibling function
to `FUN_2003bd80` not fully examined until then.

**Started a broader EEPROM parameter catalogue** (see
[[eeprom-catalogue]]) on the theory that some diode bits might be read
via the EEPROM-persisted value (parameter `0x3e44`) directly rather than
the live RAM copy (`DAT_2003c7f8`) we've been tracing. Found a genuine
third consumer of `0x3e44` this way (`FUN_2006cb84`, part of a versioned
settings-format loader), but traced it to a struct field
(`+0x1a7c`) with no further consumer found either — same wall, different
path. D419 still open.

## D406/D409/D423 found via raw ARM disassembly, three of twelve unresolved diodes resolved (4th session)

**Methodology note, worth recording**: this session's `ghidra` MCP server connection failed at startup (confirmed the Ghidra process itself was alive and answering HTTP on `127.0.0.1:8080` — `curl` got a normal MCP protocol response — but the session's tool registration was stale/refused and could not be revived without a session restart). Rather than block, did this entire round of digging via **raw disassembly of the extracted `body.bin` with `arm-none-eabi-objdump -D -b binary -m arm --adjust-vma=0x20005000`**, no Ghidra involved at all. Cross-checked the technique against already-documented functions first (`FUN_2003c530`'s call chain matched the existing notes exactly) before trusting new reads. This worked well for straight-line ARM decoding but has none of Ghidra's xref database — "does anything else reference this address" had to be answered by grepping a full linear disassembly for literal pc-relative loads of the address in question, which only finds direct/simple references, not computed ones. Once Ghidra access is back, these new leads (especially the bit-reversal export function below) are exactly the kind of thing its xref search would finish off in minutes.

**D406 (bit 17) and D409 (bit 18) — confirmed.** `FUN_2003c530` (the master diode-init routine, already documented below) does more than orchestrate the scan: right after the scan and its two follow-up calls (`FUN_2003c0ec`, `FUN_2003c4dc`), it re-reads the live scan value and tests these two bits directly:
```
tst  r0, #0x20000      ; bit 17 = D406
beq  <D406 absent>
mov  r0, #1                    ; D406 present -> classification = 1
b    <store>
<D406 absent>:
tst  r0, #0x40000      ; bit 18 = D409
beq  <neither>
mov  r0, #2                    ; D409 present -> classification = 2
b    <store>
<neither>:
mov  r0, #0                    ; classification = 0
<store>:
strb r0, [r4, #1]              ; r4 = pointer at DAT_2003c800, i.e. the same
                                ; control struct whose +4 is the live scan value
```
The resulting byte is then also mirrored to a second struct (`*DAT_2003c858 + 0x29`). **D406 takes priority if both are present.** Confirmed the bit-17/18 read really is the live diode-scan value: `DAT_2003c800`'s stored word is a pointer (0x20390210 in this firmware build), and `[that pointer + 4]` resolves to the exact same live address that `DAT_2003c7f8` and `DAT_2003ea4c` also point to — three different globally-named pointers all aliasing the one live scan cell. What the resulting 0/1/2 classification actually *drives* isn't traced yet (would need to find readers of `struct+1`/`struct+0x29` — no xref tool available this session to chase that, see methodology note above).

**D423 (bit 15) — confirmed, and it's a strong hit.** Found directly in `FUN_2003df34`, the "is_feature_enabled_for_region" master gatekeeper documented further below, and its sibling `FUN_2003dcc0` (a generic "read a setting's current value, formatted per its type descriptor" function — same value-format-byte scheme as the already-documented menu-item table). Both load the live scan value via yet another alias pointer, `DAT_2003ea4c` (confirmed to resolve to the same live cell as above), and `tst r2, #0x8000` (bit 15) directly gates hard-coded special-case overrides for several item codes (at least `0x22`, `0x32`, `0x4b`, `0x71`, `0x73`, `0x79`, and the `0x8f`-`0x93`/`0x94`/`0xe5` range inside `FUN_2003df34`'s dispatch) — these bypass the generic type-formatted read path entirely, consistent with them being synthetic/computed values rather than plain stored settings. This is D423 sitting directly inside the *same* function that gates every other confirmed regional/regulatory feature in this firmware — about as strong a piece of static evidence as this project has found for "D423 gates a real regulatory feature," matching the user's Emergency Mode hypothesis, though the specific item code that *means* Emergency Mode isn't pinned down yet (would need the Set Mode string table cross-reference, still open per below).

**New lead for the remaining unknowns — a likely full-settings export/clone path.** Found two new, previously-undocumented functions while chasing the above:
- **`FUN_2003c70c`**: takes the full 24-bit live scan value and **reverses the bit order within each of its three row-bytes** (bit 0↔bit 7, 1↔6, etc., independently per byte), writing 3 output bytes — i.e. repacking the internal scan-shift bit order into the "natural" column-reading order (D401 as the high bit, not the low bit). Called from exactly two places: (1) `0x200100a4`, inside a small helper that looks like it's encoding the diode bytes as two BCD-style nibbles; (2) `0x200397d8`, inside a much larger function that first calls **seven** other field-builder functions at fixed offsets (`+1`, `+0x29`, `+0x51`, `+0x79`, `+0x39`, `+0x61`, `+0x89` — evenly spaced, classic fixed-record layout) before appending the reversed diode bytes and passing everything through a generic copy/format routine (`FUN_2003903c`).
- **`FUN_2003ddd4`**: loops item codes `0` through `0x146` (326 total) calling `FUN_2003dcc0` (the value-formatted setting reader that also tests D423 above) for every single one — reads unmistakably like a **bulk "dump every setting" export**, the shape of Icom's clone/backup-to-another-radio or factory-test full-dump mechanism, not a single menu screen.

Neither function's own caller has been traced further up (what triggers the export, where the output buffer ends up — CI-V response, SD card, EEPROM). But a function that touches *all* diode/region bits at once and feeds into what looks like a full clone/settings dump is exactly the kind of place D408/D411/D414/D417/D419/D420/D422 (the remaining fully-unconfirmed diodes) would plausibly surface, if they're read at all outside the region-code/RX-table/D423 paths already found. **Top lead for next session, especially once Ghidra access is back** — xref-searching these two functions' callers and `FUN_2003903c`'s other callers would likely resolve this quickly.

**Also identified**: `FUN_2003c530`'s very first call, to a previously-undocumented tiny function now readable as `FUN_2003bc58` — it tail-calls the generic settings getter for parameter `0x3e44` *into the live scan buffer*, **before** the hardware scan runs, capturing the last-persisted value as `r5`/`[sp]` for the change-detection pass (`FUN_2003c27c`/`FUN_2003c174`) that happens at the end of the function, after the fresh scan has overwritten the buffer. Minor completeness addition to the already-documented call chain, not a new finding in its own right.

**Bits 19-23 (top row's non-existent columns 1-5, i.e. diodes 424/421/418/415/412) — re-checked 5th session across the *entire* firmware, not just the diode cluster.** Grepped the complete ~902K-line `objdump` disassembly of `body.bin` for every immediate bit-mask (`tst`/`and`/`bic` with `#0x80000`/`#0x100000`/`#0x200000`/`#0x400000`/`#0x800000`) and every `ubfx`/`lsr`/`asr` extracting bit positions 19-23: zero genuine hits. Two `lsr`-by-19/22 instructions turned up outside the cluster (`0x2006378c`, `0x2002ba48`) but both are unrelated — a compiler multiply-by-constant division idiom and an RTC-style byte-packing routine, neither touching the scan-value aliases. The **only** place any of these 5 bits are read at all is `FUN_2003c70c` (the bit-reversal/repack helper documented above) — but it mechanically reverses *all 24* scan bits into natural column order for its two callers (a BCD-nibble encoder and the likely clone/settings-export builder); it doesn't branch or gate on any bit's value, it just echoes whatever these floating/pad GPIO lines happen to read into the output blob. So: technically touched by one generic repack routine, but never tested/acted on by any real feature check anywhere in the firmware — this reinforces rather than overturns the "genuinely unused hardware N/A pads" conclusion.

**Updated tally**: of the 12 diodes that were "no consumer found"/"unconfirmed" going into this session (402 was already partial), **3 are now confirmed** (406, 409, 423). **7 remain fully unresolved**: D408, D411, D414, D417 (never had any hypothesis), D419, D420, D422 (all three have hypotheses, still no code consumer found by any method tried across 4 sessions now).

## D419/D422 resolved, and D401-absent behavior fully traced (5th session)

Triggered by the user asking what happens when D401 is absent. Traced `FUN_2003c0ec` (the diode-scan
follow-up already documented above) end to end via Ghidra (MCP back up this session): it builds **two**
frequency-range lists — an RX list via `FUN_2003bd80` and a TX list via `FUN_2003be94` — then intersects
them with `FUN_2003bfc8`. Both list-builders share an identical structure and, critically, a previously
unexamined table-selector call.

**D419 (bit 6) and D422 (bit 7) — confirmed, first consumer found in 4 sessions.** `FUN_2003be94`'s TX
table selection calls `FUN_2003bd34(scan_value)`, which extracts exactly these two bits (D422 = bit 7,
D419 = bit 6 — nobody else's bits) and returns a 0-3 selector:

| D419 | D422 | Selector | TX table (decoded from data, both HF ranges merge into one continuous range where adjacent) |
|---|---|---|---|
| absent | absent | 1 | `1.6–30 MHz` + `50–54 MHz` (standard HF ham bands + 6m, gap between them) |
| absent | **present** | 2 | `1.6–54 MHz` continuous (HF/6m gap filled) |
| **present** | absent | 3 | **`0.1–74.8 MHz` continuous** — the exact figure from the mod-guide/service-manual "open TX" claim |
| **present** | **present** | 0 | defers to a per-region-code table array (region 0 decoded: textbook USA plan — 160/80/60(5.255-5.405)/40(7.0-7.3 full)/30/20/17/15/12/10/6m(50-54)) |

**Reassigns which diode the "0.1-74.8MHz open TX" folklore actually describes.** The user's external
lead attributed that figure to D422; the code shows it's actually **D419 present with D422 absent** that
produces it — D422 alone (D419 absent) only fills the HF/6m gap (1.6–54 MHz), a narrower effect. Also
notable: since the (corrected, see population-data section below) parts list shows **both D419 and D422 populated on every
shipping version**, every real unmodified radio hits the selector-0 row (per-region table) — the flat
"open" ranges above only apply if a diode has been physically removed, i.e. this is precisely the
mechanism the mod-community folklore is describing. This also gives a concrete, code-level reason for
the service manual's "D419 must not be removed" caution beyond just "it's a factory-set strap": removing
it (with D422 still present) moves the radio onto an unswept/uncharacterized TX range outside the
per-region table's tested band segments.

Region-code table array cross-check: region 5 and 6's TX-table pointers are the *same addresses* as
their RX-table pointers in the already-documented D416 general-coverage array — i.e. the same enumerated
ham-band table (160m through 10m, decoded: 1.8-1.9/3.5-3.5125/5.255-5.405/7.0-7.1/10.1-10.15/14.0-14.35/
18.068-18.168 MHz for region 5) serves both RX and TX gating there, a solid internal-consistency check
that the table parsing here is correct. Region 0's TX table (decoded above) matches the textbook USA
band plan exactly (full 7.0-7.3 MHz 40m, 28-29.7 MHz 10m, no 70 MHz/4m) — first concrete evidence for
what region-code 0 (the arithmetic-derived "USA" guess) actually corresponds to. Regions 1 and 7 were
also spot-checked: region 1 is byte-for-byte identical to region 0 (same plan); region 7 differs only in
160m's lower edge (1.81 MHz instead of 1.80 MHz) — plausibly EXP, since it's the only version whose
diode combination (D404 present, which is EXP-exclusive per the parts list) can reach region-code 7 at
all. Regions 2/3/4's tables not yet pulled.

**D401 absent — traced precisely, not just asserted.** Both `FUN_2003bd80` and `FUN_2003be94` gate each
source-table entry on: `(D401 present) OR (entry's min frequency >= ~74.906 MHz)` (constants
`DAT_2003c814`/`DAT_2003c818` resolve to this threshold). When D401 is present this is always true
(normal operation). When D401 is **absent**, every real table checked — the default HF/6m table, the
region 5/6 ham-band table, and all four D419/D422 TX tables above — has every entry's minimum well below
74.9 MHz, so **no entry survives the filter for either list**. The loop's unconditional tail then writes
a single output range `[0, 0xFFFFFFFF]` regardless — i.e. **D401 absent doesn't select a more permissive
table, it makes the entire RX+TX range-restriction mechanism degenerate into "every frequency is valid."**
Consistent with `is_feature_enabled_for_region`'s other D401-gated menu/feature codes, essentially all of
which resolve to their permissive "enabled" arm when D401 is absent rather than performing the
region-code check at all.

**Caveat**: the general-coverage RX-unlock table (`0x8f`/`0x90-0x93`/`0x95`/`0x96`/`0xdf`-`0xf6` item
codes, documented in the 3rd-session section above) is gated by a wholly separate condition — D416
present + region-code 5-or-6 — that never tests D401. That specific table's behavior is unaffected by
D401 either way.

**Updated tally**: 2 more of the long-unresolved diodes confirmed this session (D419, D422). Remaining
fully unresolved: D408, D411, D414, D417, D420 (D420 now has confirmed Japan-only population data but
still no code consumer found).

## D402 fully resolved — the practical effect, precisely (6th session)

Follow-up to the 3rd session's partial finding (real input, effect untraced) and the 5th session's D401
work, which required re-reading `FUN_2003bd80`'s clamp logic closely enough to nail this down. Verified
by direct computation (brute-forced the C unsigned-arithmetic semantics, not hand arithmetic — worth
noting since a first pass at this by hand got the window wrong before checking it programmatically) rather
than asserted.

**The clamp window, precisely**: `DAT_2003c80c` (signed) = -7,000,001; `DAT_2003c810` = 299,999. The
guarded condition `(uVar6 + DAT_2003c80c) < DAT_2003c810`, evaluated with C's unsigned-arithmetic
promotion rules (both are cast to `uint` before the add), is true exactly when
**7,000,000 < uVar6 < 7,300,000** — i.e. any range edge that falls *strictly inside* the 7.000-7.300 MHz
window (not "anywhere below 7.3 MHz", which is what a naive signed-subtraction reading suggests). When
true, a min-edge gets replaced with `DAT_2003c820` = 7,000,000 Hz exactly, a max-edge with
`DAT_2003c824` = 7,300,000 Hz exactly. This clamp is shared, byte-identical, between `FUN_2003bd80` (RX)
and `FUN_2003be94` (TX) — same constants, same effect on both.

**What actually falls in that window, in the real per-region tables**: pulled the raw bytes for the
region 5 and region 6 tables (`0x20198cb4`/`0x20198d20`, the two per-region tables that differ from the
plain default — see the "Official per-version population data" / region-code sections above/below). Both
store an unusually **narrow 40m allocation**: region 5 = `7.000-7.100 MHz`, region 6 = `7.000-7.200 MHz`
(everything else in both tables — 160m/80m/60m/30m/20m/17m — is outside the clamp window and unaffected).
Both max edges (7.1 MHz, 7.2 MHz) sit inside the (7.0, 7.3) window and so get snapped up to 7.300000 MHz
exactly by the clamp; the min edges (both exactly 7.000000 MHz) sit right at the window's excluded lower
bound and are never touched.

**The answer**: **D402 gates whether the region 5/6 (export/general-coverage) variant's 40m band gets the
full 7.0-7.3 MHz allocation or a narrower stored one.** D402 **absent** → clamp active → both regions'
40m upper edge forced to 7.300 MHz (full standard allocation) for both RX and TX. D402 **present** →
clamp disabled → the narrower raw value (7.1 MHz for region 5, 7.2 MHz for region 6) applies instead,
restricting 40m TX/RX to that slice.

Per the parts list, **D402 is never populated on any of the 8 documented shipping variants** (same
never-populated status D406/D409 had before those were resolved in the 4th session) — meaning on every
real radio that lands on region-code 5 or 6, this clamp is always active and 40m always gets the full
7.0-7.3 MHz allocation via this mechanism. The narrower stored values, and D402's "populated" state that
would enforce them, are apparently unused by any currently-documented market — plausibly a service/factory
option for some narrower-40m-allocation market not covered by the 8 named variants, or a vestigial
fallback value.

## D408 exhaustive search — genuinely no consumer found anywhere (7th session)

Requested follow-up chase. D408 = bit 10 (middle row, col6). Searched the complete ~902K-line firmware
disassembly from multiple angles, not just the diode cluster (learned from the 5th session that a real
consumer, D419/D422's, turned out to live entirely outside the cluster):

1. **Direct immediate mask** (`tst`/`and`/`bic`/`orr`/`eor`/`cmp` with `#0x400`) — zero hits anywhere in
   the firmware.
2. **Single-bit `ubfx` at start-bit 10** — 5 hits total. One (`0x2003c778`) is inside the already-known
   `FUN_2003c70c` bit-reversal/repack function (same mechanical echo that touches the N/A bits 19-23,
   confirmed by its position — the instruction immediately before the already-documented top-row-byte
   block). The other 4 (`0x200f59d8`, `0x20109660`, `0x2013745c`, plus a byte-level check) all operate on
   registers loaded from completely unrelated struct fields (a `ldrh` from an unrelated offset, and two
   near-identical UI/menu-building routines with large stack frames) — none trace back to any of the four
   known scan-value alias pointers (`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`).
3. **Wider `ubfx` fields starting at bit 10** (`#10,#21` and `#10,#5`) — both ruled out: the width-21 one
   is on a value computed as `n*5` right after a `-19` offset (reads as a date/calendar/BCD calculation),
   and the width-5 one is a textbook RGB555/565 colour-channel unpack (paired with a second `#5,#5`
   extract and an `and #31`, classic R/G/B split). Neither is diode-related.
4. **Register-mediated mask** (load `#1024` into a register, then `and`/`tst` against it) — 1024 is an
   extremely common generic constant in this firmware (buffer sizes, offsets: 42+ hits, almost all
   `cmp`/`add`/`rsb` against buffer-length-shaped values). Not checked instance-by-instance because every
   confirmed diode consumer found across this whole project uses a **direct** immediate mask or `ubfx` in
   the same instruction — never a register preloaded elsewhere — so a register-mediated bit test would be
   inconsistent with this codebase's established compiler pattern for these checks.
5. **EEPROM-persisted path** (`notes/eeprom-catalogue.md`) — already checked in the 3rd session: the
   diode value's EEPROM-persisted copy (parameter `0x3e44`, landing at struct offset `+0x1a7c` /
   `0x203b4c5c` in `FUN_2006cb84`'s loaded struct) has **no reader at all**, for any bit — dead end, not
   specific to D408.

**Conclusion**: unlike the confirmed-N/A top-row pads, **D408 is populated on every shipping version**
per the parts list — a real, soldered component on every radio anyone will ever see — yet no code
anywhere branches on its value. Only genuinely new information: it's touched (mechanically, not
meaningfully) by the same bit-reversal repack that echoes all 24 scan bits into the likely clone/
settings-export blob (see the 4th-session section above), so its raw state does end up *somewhere* in
whatever consumes that blob's output — just not tested by any conditional logic found so far. Good
candidate for live verification once JTAG access exists (toggle the position, watch what changes) rather
than further static searching — the same conclusion the 2nd/3rd sessions reached for D422 before it
turned out to have a real (if surprising) consumer, so this isn't necessarily final, just exhausted for
now.

## Cross-version exhaustive search — D408/D411/D414/D417/D420 checked against all 10 known firmware versions (8th session)

User asked whether the `objdump`/raw-binary-grep technique could reach firmware content Ghidra hasn't
disassembled — a good prompt, since every search up to this point (this file's 5th-7th sessions) only
ever covered **one** firmware version. Worth recording precisely what "not currently disassembled in
Ghidra" turns out to mean here:

- **The live Ghidra project (`icom1`) already has more loaded than just `body.bin`** — checked via
  `memory.list_blocks`: it also has `base.dat` (66000 B boot loader, at `0x17ffffd4`) and both update
  slots' `chunk1.ttf`/`chunk2.ttf`/`chunk3.dat` (at `0x18210000`/`0x18600000` and neighbors) loaded as
  memory blocks. Not checked for diode consumers this session (implausible location — boot loader and
  what look like font/resource blobs, not application settings logic — but not literally verified).
- **`chunk5_tail.bin` (~1.6-1.7 MB per version) is not loaded in Ghidra at all**, and was never covered
  by the `objdump` sweeps either — it's LZSS-compressed raw tail data, not a flat binary, and
  `notes/bitmaps.md`/`container-format.md` flag it as the leading candidate for a **second processor's**
  firmware image (a different architecture entirely, most likely) — decompressing and correctly
  identifying it is its own undertaking, not attempted here.
- **`body.bin`'s loaded size (3,738,392 bytes) matches firmware version `142` exactly** — the newest of
  10 versions sitting unpacked in `scratch/unpacked/` (`111`/`112`/`113`/`114`/`120`/`121`/`130`/`140`/
  `141`/`142`). Every `objdump`-based search in this file through the 7th session, and every Ghidra
  query, only ever checked this one version. **This is the part of the question actually worth chasing.**

**Method note — raw byte-diffing across versions is a trap, don't reach for it first.** Tried a direct
`sha256`/byte diff of the diode-cluster region across all 10 versions first: every single version differs
(different hash), and a full-file diff between adjacent versions of *identical size* (e.g. 111 vs 112)
shows **millions of differing bytes** starting almost immediately (offset `0x4a`). This looks alarming
but is a known false signal for ARM binaries: a single unrelated size change anywhere upstream shifts the
PC-relative encoding of every `bl`/literal-pool load downstream, even when the actual logic is completely
unchanged — so raw-byte diffs are dominated by address-encoding noise, not real edits. **The fix**:
`objdump` each version and diff the disassembly text with the address column and raw opcode bytes
stripped, comparing only mnemonics + operands.

**Result, using the correct method**: ran the same bit-mask/`ubfx` sweep from the 7th session (masks
`#0x400`/`#0x800`/`#0x1000`/`#0x2000`/`#0x4000` for bits 10-14, plus every `ubfx` at start-bits 10-14)
against all 10 versions' `body.bin`. Every version returns exactly the same 20 hits, and — after
stripping addresses — **19 of the 20 are textually identical across all 10 versions, start to finish**;
the one exception is an unrelated 7-bit field (`ubfx r0,r0,#13or14,#7` on a value loaded via `ldr r0,[r4,#4]`,
nothing to do with the diode scan) that shifts by one bit position between versions — clearly an unrelated
struct-layout change, not width-1 so never a diode candidate regardless. Checked the previously-unexamined
single-bit hits for bits 11/13/14 too (`0x200b3578`, `0x200b4f24`, `0x200b4f34` in v142): all three load
their value from a literal pool address resolving to **`0xFCFE3200`** — a different GPIO port's data
register entirely (P5, the diode-scan port, is `0xFCFE3014`) — confirming they're unrelated hardware
inputs, not diode tests. The remaining multi-bit-width candidates (`ubfx` widths 4/5/8 at these start
bits) were spot-checked and are the same RGB555 color-unpack and jump-table dispatch-code patterns
already ruled out for D408.

**Conclusion**: D408, D411, D414, D417, and D420 all have **zero** consumers, checked identically across
every firmware version from the earliest available (`111`) to the newest (`142`) — this isn't a gap that
got fixed or introduced at some point in the update history; the code testing these bits (or rather, not
testing them) has been stable across the entire known version range. `chunk5_tail.bin` and `base.dat`
remain the only genuinely unchecked firmware content, and both are low-probability locations for
application-level region/settings logic. Live JTAG verification remains the most promising next step for
any of these five diodes.

## Official per-version population data from the service manual Parts List (2026-08-27)

User found it: service manual §5 Parts List, Main Unit, page 5-1, has
per-diode `[#NN]` version tags directly against each `D4xx` line —
authoritative population data (which physical variant each diode
position is actually populated on), not something we've had to infer
indirectly before. Read from a user-supplied page screenshot; small
bracket text carries real misread risk on a table this dense, so
confidence is noted per row — **treat anything not marked "high
confidence" as worth a second look before leaning on it hard.**

Version numbers per [[ic7300-signal-chain]]'s official table: `USA #02`,
`EUR #03`, `ITR #05` (Italy), `ESP #06` (Spain), `TPE #07` (Taiwan),
`KOR #08` (Korea), `EXP #12`. This parts list also uses `#01`, not
present in that table — almost certainly `JAP` (Japan domestic), simply
not listed as an export "Version" in that particular table.

| Diode | Population per parts list | Confidence |
|---|---|---|
| D401 | all versions (no tag) | high |
| D403 | all versions (no tag) | high |
| **D404** | **`Only [#12]`** — EXP alone | high (machine-text confirmed) |
| D405 | all versions (no tag) | high (machine-text confirmed — **corrected, see below**) |
| D407 | `[#05]`, `[#06]`, `[#07]`, `[#08]` — ITR/ESP/TPE/KOR | high (machine-text confirmed) |
| D408 | all versions (no tag) | high |
| D410 | `[#03]`, `[#07]`, `[#08]` — EUR/TPE/KOR | high (machine-text confirmed) |
| D411 | all versions (no tag) | high |
| D413 | `[#06]`, `[#08]`, `[#12]` — ESP/KOR/EXP | high (machine-text confirmed) |
| D414 | all versions (no tag) | high |
| D416 | all versions (no tag) | high (machine-text confirmed — **corrected, see below**) |
| D417 | `[#03]`, `[#05]`, `[#06]` — EUR/ITR/KOR | high (machine-text confirmed — **corrected, see below**) |
| D419 | all versions (no tag) | high (machine-text confirmed — **corrected, see below**) |
| **D420** | **`Only [#01]`** — JAP alone | high (machine-text confirmed — **corrected, see below**) |
| D422 | all versions (no tag) | high |
| **D423** | **`Only [#01]`** — JAP alone | high (machine-text confirmed) |

**Correction (2026-08-28), superseding the rows above and the discussion below that relied on them.** The
original reads of this table came from a user-supplied *page screenshot* — real OCR/visual-read risk on a
dense table, which is exactly what happened. Re-extracted the actual parts list this session via
`pdftotext -layout` directly against `IC-7300_Servicio.pdf` (machine text, not an image read — far more
reliable, and the right method to reach for first next time this document needs checking). Comparing
line-for-line:
- **D405**: no tag at all (populated on *every* version) — **not** Italy-only. The "Only `[#05]`" read was
  wrong; most likely visual bleed from `D404`'s real `[#12]` tag sitting directly above it in the table.
- **D416 / D417**: the tags belong to **D417**, not D416 — `D416` has no tag (all versions), `D417` is
  `[#03][#05][#06]` (EUR/ITR/KOR). The previous read had these two adjacent rows' data swapped.
- **D419 / D420**: same swap pattern one row down — `D419` has no tag (all versions), `D420` is
  **`Only [#01]`** (JAP alone). The previous read had D419 carrying D420's real tag and vice versa.

Net effect: of the 5 rows corrected, the errors weren't confined to the "medium confidence, 4-stacked-tags"
rows flagged at the time (D407/D410/D413 — which all check out exactly as originally read, upgraded to
high confidence) — they were rows marked *high* confidence, in unflagged single-tag or no-tag rows. Take
this as a caution against trusting a screenshot read's own confidence self-assessment on this document; a
`pdftotext` extraction is cheap enough to just always do instead going forward.

**`D402`/`D406`/`D409`/`D412`/`D415`/`D418`/`D421` don't appear in this
parts list at all** — not populated on *any* currently-documented
variant. Strong confirmation of the existing "R&D-reserved pads" theory
above for 412/415/418/421, and extends the same conclusion to 402/406/409
(previously just "no consumer found", now also "not populated on any
shipping variant" — consistent, not contradictory, with D402 already
being a confirmed *live* input in `FUN_2003c0ec`: the bit exists and is
read by firmware, it's just apparently never asserted on real hardware
in production, at least across the versions this manual covers).

**Conflict — resolved 2026-08-28, in the opposite direction from the original writeup.** The
"D420 has no tag, contradicting the JP-only claim" conclusion above was itself based on a misread (see the
correction note in the population-data section above): re-extracted via `pdftotext`, **D420 really is
`Only [#01]`** — Japan alone, exactly like D423. The user's original domain-knowledge lead ("D423 and D420
are both JP-model-only") is now **fully confirmed by the official parts list**, not contradicted. Both
halves of the original hypothesis (D423 = Emergency Mode, D420 = Language) are back on equal footing as
population-confirmed Japan-only diodes; D420's code consumer is still not found (see the 3rd/5th/8th
session sections above), but "populated everywhere so can't be a JP/export differentiator" is no longer a
reason to doubt the Language hypothesis.

**D419 Japan-only lead — retracted (2026-08-28).** The "New, sharply-focused lead for D419: it's Japan-only"
conclusion from the previous pass was based on the same misread that swapped D419/D420's rows (see
correction note above). Re-extracted via `pdftotext`: **D419 has no version tag — populated on every
variant**, same as most of the unresolved diodes. This reframing doesn't hold; back to D419 being a genuine
"no consumer found in 4 sessions across every angle tried" diode with no distinguishing population data to
narrow the search by. The user's service-manual caution ("must not be removed") remains the only lead, still
consistent with a hardware-relevant rather than software-feature-gate role.

**Derived region-code hypothesis — NOT verified, arithmetic only, check
before trusting**: combining this table with the already-confirmed
4-bit region-code weights (`D404`=8, `D407`=4, `D410`=2, `D413`=1,
present=1/absent=0) gives an apparent code per version: `USA`→0,
`EUR`→2, `ITR`→4, `ESP`→5, `TPE`→6, `KOR`→7, `EXP`→9. Two of those
(`USA`=0, `EXP`=9) fall **outside** the previously-confirmed valid range
(1–7, from `DAT_2003c7fc`'s 16-entry table).

**Update (2026-08-28): a parts-list misread is no longer a live explanation for this.** All four of
`D404`/`D407`/`D410`/`D413` were independently re-confirmed exactly as originally read, via direct
`pdftotext` extraction of the manual (see the population-data correction note above — the misreads found
this session were all in *other* rows: D405/D416/D417/D419/D420). So the anomaly is real: either the
bit-weight formula itself is wrong (inverted polarity, wrong bit order, or an offset not accounted for), or
the region-code table's mapping to named versions isn't the simple direct one assumed here. **Don't treat
this derived table as fact** — still worth checking directly (e.g. against the user's own board's diode
population and its known market variant), just not via re-reading the parts list again — that's now been
done as carefully as it can be from this document.

## 9th session — three long-open "consumer not traced" questions resolved (Open Questions 3/4/5); D408/411/414/417/420 re-confirmed unresolved via fresh fallback tooling and cross-thread checks

Picked up specifically to re-attack the 5 fully-unknown diodes plus 4 open questions, prompted by a large
amount of unrelated RE work (menu-system tracing, RTTY/SSTV thread, front-panel-protocol work, CI-V dispatch
work, UI touchscreen widget work) having happened since this file was last touched — on the theory that some
of that work may have incidentally disassembled or documented a missing link back to this investigation.
Read `notes/ui-menu.md`, `notes/kernel-rtos.md`'s RTTY thread, `notes/front-panel-firmware.md`, and the
README Status section first for full context on what's new.

**Method, before touching any specific diode**: re-ran `references_to` fresh (live Ghidra xrefs) on all 5
known alias/table addresses (`DAT_2003c7f8`, `DAT_2003c800`, `DAT_2003ea4c`, `DAT_2003c858`, `DAT_2003c85c`)
— returned the exact same closed set of consumer addresses as every previous session, confirming Ghidra's own
analysis hasn't picked up anything new since the last sweep. Cross-checked this independently against
`scratch/superset_142.sqlite` (the full ARM+Thumb superset disassembly built by `tools/superset_disasm.py`,
regenerated 2026-09-07 per `tools/README.md` — confirmed current) via direct SQL queries for literal-pool
loads (`ldr Rd,[pc,#imm]`) targeting these 5 addresses: identical closed set, zero new hits — this
independently confirms Ghidra isn't missing anything the superset tool would catch (per this project's own
methodology lesson about code that exists in the binary but was never disassembled by Ghidra). Went one step
further than any previous session: swept the whole image for `movw`/`movt` immediate-pair loads of these
same 5 addresses' 16-bit halves (in case some function forms the pointer without ever using a PC-relative
literal load) — zero hits. Also directly searched for hardcoded literal loads of the *live* runtime addresses
these pointers resolve to this build (`0x20390214`/`0x20390210`/`0x20390212`/`0x203def29`) — zero hits, ruling
out any function bypassing the alias-pointer indirection entirely.

### Open Question 5 resolved: the D406/D409 classification byte feeds a live DSP command word

`*DAT_2003c858` resolves (read directly, this build) to `0x203def00` — recognized this address immediately:
it's the exact same "live DSP shadow config" struct base `notes/kernel-rtos-history.md`'s RTTY thread already
mapped as `DAT_200b1ca0`, read by `dsp_param_table_rebuild_from_settings` (`0x200b232c`, real entry
`0x200b18c0`). Decompiling that function again with this specific offset in mind: it reads
`*(char*)(iVar4+0x29)` (`iVar4` = the same `0x203def00` base) — exactly the byte `FUN_2003c530` writes the
D406/D409 classification result to (`*(undefined1*)(DAT_2003c858+0x29)` in `FUN_2003c530`'s own decompile,
confirmed address-identical). The read value is shifted `<<6` and OR'd together with 3 other 2-bit fields
(struct offsets `+0x2a6`, `+0x2a7`, `+0x2a8`, each masked `&3`) into one packed word, tagged with opcode byte
`0x22` (`CONCAT13(0x22, ...)`) and stored to `DAT_200b1cb8[3]` — slot 3 of the same 24-word DSP command table
`dsp_cmd_table_init`/`dsp_param_sync_tick` already fully mapped by the multi-cpu-images/RTTY threads. The
function's last statement is an unconditional call to `dsp_param_sync_tick()`, which diffs this table against
its last-synced shadow and pushes any changed word to the DSP chip over `SCIF5`.

**What this means**: D406/D409's post-scan classification (0=neither, 1=D406 present, 2=D409-present-only) is
not just local CPU-side bookkeeping — it's packed as a real 2-bit sub-field of a live DSP configuration word
that gets continuously synced to the DSP chip, the same mechanism this project's RTTY thread already
confirmed drives things like passband edges and mode-specific parameters. The other 3 packed 2-bit fields
(`+0x2a6`/`+0x2a7`/`+0x2a8`) weren't identified — out of scope for this specific question, but a plausible
next lead if this word's DSP-side meaning (opcode `0x22`) is ever recovered (e.g. from the DSP's own object
code, `dsp_program.bin`/`dsp_data.bin`, referenced in `notes/multi-cpu-images-history.md`).

### Open Question 4 resolved: D403's raw bit value only ever bounds a CTCSS-tone cycle

`FUN_2003c5c4`'s only caller was already known (`get_type1_type2_designation`/`FUN_200134b4`). Chased one
level further this session: that function itself has exactly 3 real callers, all decompiled in full —
`FUN_2000b98c` (`0x2000b9d0`), `FUN_200189e8` (`0x20017db8`), `FUN_20065dec` (`0x20065d74`). All 3 use the
`'1'`/`'2'` (`0x31`/`0x32`) return value purely as the upper bound of a linear search / cycling loop over a
CTCSS-tone table, passed straight into the same generic "select item N with wraparound" helpers
(`FUN_20017c50`, `FUN_20006398`) already seen gating the meter-cycle function in the next section below.
`FUN_2000b98c` in particular is a clean confirmation: it parses a 3-character command string, looks up a tone
frequency in a table (`DAT_2000c288`) bounded by `get_type1_type2_designation()`'s 49-vs-50 count, and returns
the matched index — textbook CI-V/menu "resolve CTCSS tone name to table index" code. `FUN_20065dec` does the
same bounding for what looks like an encoder/dial-driven tone-selection UI handler. **No consumer beyond the
already-documented CTCSS-tone-count mechanism exists anywhere** — this closes the question definitively rather
than just re-asserting the existing finding.

### Open Question 3 resolved: `DAT_2003c85c`'s consumer found, but it's unreachable dead code

`FUN_2003c5d4`'s only caller was already known to be inside `FUN_2000a5f0` (renamed nowhere yet) — but tracing
one level further: `FUN_2000a5f0(param_1)` is a boolean gate checked against a numeric `param_1`, with two
special cases — `param_1==9` (gated on an unrelated flag, `*DAT_2000a7ec & 1`) and `param_1==10` (gated on
`FUN_2003c5d4() != 0`, i.e. D416 present AND the `DAT_2003c85c` lookup is non-zero). `FUN_2000a5f0` itself has
5 real callers (`FUN_2000a774`→`FUN_2000a6d8`, `FUN_2000a794`, `FUN_2000ba54`→`FUN_2000ba0c`,
`FUN_20032fb0`→`FUN_20032f8c`, `FUN_20033078`→`FUN_20033054`), several of which visibly cycle through an
11-item list (`param_1` / loop bound `0`-`0xa`/`10`) skipping any item for which `FUN_2000a5f0` returns
nonzero — the shape of a "select next enabled item, wrapping" UI selector, structurally similar to (but not
confirmed to be) a settings/mode cycling widget. Exact feature identity of items 9/10 not pinned down.

**The key finding, though**: `DAT_2003c85c`'s index (`DAT_2003c800+2`) was independently confirmed this
session to be the region_code byte, not some separate raw diode index — `FUN_2003c0ec` (already documented,
re-read closely this session) contains `puVar1[2] = (char)diode_region_code_lookup(*(undefined4*)(DAT_2003c800+4))`,
i.e. it writes the *resolved* region_code (the same 0-7-valid-range value from `DAT_2003c7fc`'s table used
throughout this whole file) into that exact offset, confirmed by a second independent reader
(`FUN_2003c4a4`, which indexes a per-region table array, `DAT_2003c808`, with the identical
`*(byte*)(DAT_2003c800+2)` expression). Since `DAT_2003c85c`'s only non-zero entries sit at indices 13 and 15,
and region_code's confirmed valid range is 0-7 (`DAT_2003c7fc` = `[0,1,2,0,3,4,5,6,0,7,0,0,0,0,0,0]`), **this
specific D416-gated path can never evaluate non-zero on any diode combination this firmware's own tables can
produce** — a real, traced consumer, but one that is dead code in practice on any real hardware. Worth
flagging as a genuinely new *kind* of finding for this project: not "no consumer found" and not "confirmed
live effect," but "consumer found, and it's provably unreachable" — a third bucket this file hadn't needed
before.

### D408/D411/D414/D417/D420 — re-confirmed unresolved, including targeted checks of every new cross-thread lead the task specifically flagged

With the alias-address reference set reconfirmed closed (see Method above), specifically checked each
lead the orchestrating session's brief called out as a possible missing link, rather than relying on the
closed-reference-set argument alone:

- **The touchscreen list-menu widget's per-item availability callback**, `FUN_2004f250` (`notes/ui-menu.md`)
  — decompiled: it only tests the widget's own record table (`DAT_2004f728`-based) byte at offset `+0x1c`,
  bit 0. No reference to any diode-scan alias, no plausible indirect path either (the value it tests comes
  from the widget's own static per-item data, not a runtime diode read). Ruled out cleanly.
- **`g_system_command_table`** (`0x2018d9e0`, 279 entries, `notes/ui-menu.md`) — dumped and parsed all 279
  `{command_id, handler}` pairs directly from memory. Zero handler addresses fall inside the diode-matrix
  code cluster (`0x2003b000`-`0x2003f000`), and none match any of the already-enumerated diode-consumer
  function addresses. Doesn't rule out a handler calling *into* the already-known consumer chain (e.g.
  `FUN_2003df34` is already known to be called from "at least 4 places" per the existing notes), but no
  *direct* new consumer sits in this table.
- **CI-V `1A 05` settings bridge** (`dsp_param_table_rebuild_from_settings`'s sibling, `civ_cmd_1a05_handler`
  / `0x2000dcb4`, per `notes/kernel-rtos-history.md`'s RTTY thread) — re-read the existing trace: it feeds the
  same 216-item value table (`DAT_2000e230`) and passes the item's own code straight through to
  `menu_item_value_set_by_format_type`/`menu_item_value_set_simple`. Dumped the full 216-entry table this
  session (see below) and confirmed the field that trace called `region_code` is actually just the item's own
  numeric code (`0x24`-`0xf6` range, matching `FUN_2003df34`'s dispatch codes exactly) passed through
  verbatim — no additional masking or gating logic beyond what's already documented; not a new bridge into
  the diode bits.
- **`ui_show_message_dialog`** (`0x200198bc`) — has ~38 real callers; not walked individually (would be
  redundant given the closed alias-reference-set result above — none can test a diode bit without going
  through one of the 5 now-conclusively-enumerated alias addresses). Flagging this explicitly as a
  **shortcut taken**, not an exhaustive per-caller check, in case a future session wants to verify it
  directly rather than trust the inference.
- **The menu-item name string table** (`~0x2035a000`-`0x2035f000`) vs. the 216-item value table
  (`DAT_2000e230`/`0x2018a698`) — dumped and parsed the full 216-entry table directly from memory (4
  bytes/entry: format_type_byte, flag_byte, item_code 16-bit). Spot-checked `references_to` on two sample name
  strings already found by the RTTY thread (`"RTTY Decode USOS"` @ `0x2035c390`, `"RTTY Mark Frequency"` @
  `0x2035cfd1`): **zero static references to either**, matching the RTTY thread's own "computed-table-access
  wall" finding exactly. No static bridge from the name pool to the value table found this session either —
  Open Question 6 remains open (see diode-matrix.md's Open Questions for the precise wording).

**Conclusion**: D408, D411, D414, D417, D420 remain genuinely unresolved. This is now the *third* session
(7th, 8th, 9th) to reach this conclusion via a different set of methods each time, most recently including a
whole-image superset-disassembly cross-check and a dedicated sweep of every specific new lead this session's
brief called out — a strong, well-supported negative result, not a gap in searching. `chunk5_tail.bin` and
`base.dat` remain the only literally-unchecked firmware content (not attempted this session either — out of
scope given the time spent on the resolved questions above). Live JTAG verification remains the most
promising next step for any of these five diodes, same conclusion as every prior session.

**Not reached this session**: Open Questions 1 and 2 (region-code-to-country-name reconciliation, the
0-7-vs-public-Version-#-up-to-12 mismatch) and Open Question 7 (`chunk5_tail.bin`/`base.dat` never checked)
— no new work done on these, time was spent entirely on Questions 3/4/5 and the D408/411/414/417/420
re-confirmation above.

## 10th session — the factory-reset/defaults mechanism found and decompiled end to end; D423 gets a new, concrete consumer; D408/411/414/417/420 checked against this genuinely new code path, still nothing

Prompted by the observation that this project had never actually identified the Partial-reset/All-reset
functions the real manual documents (`IC-7300_ENG_FM_12b.pdf` pp. 14-3/14-4), nor the hardware
`CLEAR`+`V/M`-at-power-on forced-reset path — a new thread, not a continuation of the diode-hunt proper, but
one whose defaults-selection logic was worth checking against the diode matrix per the task brief. Found and
traced the whole chain; the hardware boot-time combo was **not** found (see below).

### Finding the two confirm-dialog strings and the message-ID table that owns them

Raw string search turned up all four of the manual's quoted UI strings in one small cluster:
`"Reset All Edges?"` (`0x2035ec24`), `"Reset to the default settings?"` (`0x2035ec58`),
`"Partial Reset?"` (`0x2035ec8c`), `"All Reset?"` (`0x2035ec9c`) — right alongside the SD-card file-manager's
own confirm strings (`"Delete all memo pads?"` etc.), confirming these all share one generic confirm-dialog
message-ID table. Walking each string's single `DATA` xref back one level (the string pointer sits inside a
record, not referenced directly by code) and cross-checking against `ui_status_message_render_rows`
(`0x200aa750`, already named from the firmware-update thread) — which indexes
`DAT_200ab2d0 + message_id*0x4c` (a **76-byte-stride table**, base resolves to `0x2032c91c` this build) —
pins down the message IDs precisely: **`0x52`** = "Reset to the default settings?" (a generic string, reused
by an unrelated per-item confirm-and-cycle feature elsewhere — not reset-specific despite the name), **`0x54`**
= "Reset All Edges?", **`0x57`** = "Partial Reset?", **`0x59`** = "All Reset?". Confirmed `ui_show_message_dialog`
(`0x200198bc`)'s first argument really is this same message-ID space by checking `FUN_200199d0` (a second,
narrower entry point that just stages `{id, callback}` into the dialog struct for a widget's generic
"activate" handler to pick up and forward) — only 12 real callers project-wide, making this a far more
tractable search surface than every `ui_show_message_dialog` call site directly.

### "Reset All Edges" (User Band Edge screen) — fully traced, confirms the widget-table hypothesis

`FUN_2003331c` (a previously-undefined function — Ghidra had never disassembled these bytes; created it fresh
the same way `notes/ui-menu.md`'s "empty function list doesn't mean no code" lesson describes) is the
User-Band-Edge screen's "Reset All Edges" button/list-item, referenced only from a table entry
(`0x20033408`, `PARAM` reference) exactly matching the generic touchscreen list-widget infrastructure
`notes/ui-menu.md` documents. It unconditionally calls `FUN_20045e94()`, which shows the `"Reset All Edges?"`
(`0x54`) confirm dialog with callback `FUN_20045e68`. On confirm, that callback calls `FUN_20045800()`, which
loops all 11 user band-edge slots (`FUN_200457ec(i)`: `*(u32*)(DAT_20045ea8 + i*8 + 0xde4) = 0xFFFFFFFF` — the
same sentinel this project already knows means "blank/unused" for these slots) and clears a handful of
trailer/header bytes, then calls `FUN_2004577c` to recompute which slot index is "current" after the wipe.
This is a small, self-contained, fully-confirmed reset function in its own right — not diode-gated at all,
no scan-value reference anywhere in this specific chain.

### Partial Reset / All Reset — the real trigger chain, end to end

**Partial Reset** (`0x57`): `FUN_20041c38` unconditionally calls `FUN_200199d0(0x57, PTR_FUN_20042670)`.
The callback (`PTR_FUN_20042670` → `FUN_20041c0c`) calls `FUN_2000a17c(1)` then `FUN_2002b818(3)`.
`FUN_2002b818(param_1)` does `*DAT_2002b4fc = param_1` (`= 3` here) then two generic UI-transition calls.

**All Reset** (`0x59`): its trigger, `FUN_20041c9c`, was **another undisassembled gap** — Ghidra had left the
whole function (52 bytes, right after `FUN_20041c70`) as raw undefined bytes; the project's own fallback
(`arm-none-eabi-objdump -D -b binary -m arm --adjust-vma=0x20005000` on the real `body.bin`, per
`tools/README.md`) confirmed it as real ARM code and gave ground truth before creating the function in Ghidra.
It checks a flag byte (`[0x20390218+5]`): if already set, tail-calls `FUN_2003e5f0(0)` directly (a
skip-the-dialog fast path); otherwise it tail-calls `ui_show_message_dialog(0x59, 0x20041c70, 0, 0)` directly
— explaining why this specific call didn't show up in the initial `references_to(ui_show_message_dialog)`
sweep (38 hits, all direct `bl`s) at all: it's a `b` inside code Ghidra hadn't disassembled yet, invisible to
any static reference search until the gap is fixed. The confirm callback, `FUN_20041c70`, sets that same flag
to 1 and calls `FUN_2003e5f0(0)`.

**The key link**: `*DAT_2002b4fc` (resolves to `0x20390310`) turned out to be the *exact same* address as
`DAT_2002a158`, the "system mode request" byte `system_mode_request_dispatch` (`0x2002a6b8`, already fully
documented in `notes/kernel-rtos-history.md`'s 30th session) switches on — just two different literal-pool
copies of one pointer, this project's standard pattern. So writing `*DAT_2002b4fc = 3` is a real, if indirect
(polled, not called), trigger: the next time `sys_monitor_task`'s poll loop runs `system_mode_request_dispatch`,
its `case 3` fires `FUN_2002a698()` (Partial), and (independently, via whatever sets the same variable to `5`
for All Reset — not traced back further than "some path reaches value 5 too, given `case 5` exists and does
the parallel All-Reset-shaped work"; the All-Reset button's own path to writing `5` specifically into this
variable, as opposed to Partial's directly-observed `3`, wasn't nailed down to a single instruction this
session — a real gap, flagged honestly rather than assumed) `FUN_2002a678()` runs instead. Both call the same
EEPROM write (`FUN_2001e484`, tag `16000`) with different source buffers/lengths, then both call
**`FUN_2002a4c8(param_1)`** — 0 for Partial, 1 for All — which is the real bulk-reset function.

### `FUN_2002a4c8` — the actual bulk-reset function, and the real defaults table

`FUN_2002a4c8(reset_type)` clears a large number of live-state struct fields directly (channel/mode/squelch
working state, DSP-adjacent flags, etc.) and, critically, calls `FUN_2003ddd4(reset_type)`, which loops item
codes `0`–`0x145` (326 items) calling `FUN_2003dcc0(item_code, reset_type)` for each. **This is the literal
default-value table the task asked about.**

`FUN_2003dcc0` indexes `DAT_2003ea50 + item_code*0x40` — a **64-byte-stride, 326-entry table** whose base
(`0x20190ecc` this build) is the *same address* `notes/diode-matrix.md`'s already-documented 13-row band-edge
min/max table uses (there as `DAT_2000f0c4`, read by `is_feature_enabled_for_region`/`FUN_2000edb0`) — i.e.
this is one canonical per-item-code record table serving double duty: min/max sub-fields for band-edge-shaped
items, and (freshly read this session, item 0's record) a live-value pointer (`+0`), a type byte (`+4`:
1=byte/2=short/4=word/else=blob-copy via `FUN_2017c710`), a literal default value (`+8`), and — unexpectedly —
string pointers at `+0x28`/`+0x2c`/`+0x34`/`+0x38` landing squarely in the `0x2035axxx`–`0x2035fxxx` name-string
pool this file's Open Question 6 has been chasing. **Not confirmed as the missing name-table link** (didn't
chase further this session — out of scope for this thread — but flagged here since it's a real, concrete new
lead for that question, worth a fresh look).

For each item, `FUN_2003dcc0` normally just writes the table's own literal default (`+8`) into the live
pointer (`+0`) per its type byte. **Six item codes get special-cased instead of the generic table default** —
and this is where the diode matrix comes back in:

- **Item `0x73`: `if ((*DAT_2003ea4c & 0x8000) == 0 || item != 0x73) { normal path } else { *live = 1; }`**
  — `DAT_2003ea4c` is one of the diode-scan-value's confirmed aliases (`DAT_2003c7f8`/`DAT_2003c800`/
  `DAT_2003ea4c`/`DAT_2003c858`), and bit `0x8000` is bit 15 = **D423**. So: **when D423 is present, item
  `0x73`'s default on reset (either Partial or All — this branch doesn't check `reset_type`) is forced to `1`
  instead of whatever the generic table says.** This is a real, new, concrete consumer of D423 — not just
  "gates feature-code checks" (the existing, vaguer characterization) but specifically "picks item `0x73`'s
  factory-reset default value." Item `0x73`'s actual menu-item identity is still unresolved (same open
  problem as the rest of `is_feature_enabled_for_region`'s item codes), so this doesn't yet name the Emergency
  Mode feature, but it's a materially stronger, more specific piece of evidence for the same hypothesis.
- **Items `0x22`/`0x32`/`0x79`: gated on `FUN_2003bcdc()`**, which is `diode_region_code_lookup(...) == 0` —
  i.e. **region_code == 0** (the diode-matrix.md region table's "no diode combination maps here" default/
  unmapped code). When true, these three items' reset defaults are forced to `3`, `1`, and `0x6c` (108)
  respectively, overriding the generic table value. **A second, independent, real consumer of the diode-derived
  region_code inside the reset/defaults path** — not just band/TX tables and the menu-enable gatekeeper, but
  the factory-reset default-value selection itself.
- **Item `0x4b`: on Partial reset only (`reset_type == 0`)**, its default comes from a live-mirror byte
  (`*(byte*)(0x203dee04 + 0x91)`, a single, un-traced-further reference — `references_to` on its own
  literal-pool address found exactly one hit, inside this same function) instead of the table value; on All
  reset it uses the generic table default like everything else. Not chased further (single reference, low
  value for the time spent) — flagged as a loose end, not a diode/region consumer as far as traced.
- Checked `is_feature_enabled_for_region` (`0x2003df34`, the sibling function `notes/diode-matrix.md` had
  previously described together with `FUN_2003dcc0` as one "master gatekeeper" pair) fresh, specifically to
  see whether it also participates in the *defaults* path — it doesn't: it only ever tests bit 0 (D401) and
  bit 5 (D416) for its own, disjoint set of item codes (`0x24`–`0xf6`, matching its existing documentation
  exactly), never bit 15. **Correction to the existing note's phrasing**: "`FUN_2003df34`/`FUN_2003dcc0`...
  real, direct input (bit 15)" reads as if both functions test bit 15 — only `FUN_2003dcc0` does; `df34`'s own
  gating is bits 0/5 only, for entirely different item codes. Not a factual reversal of anything already
  concluded (D423 is still real, still bit 15, still gates item-code overrides), just a precision fix on
  which of the two functions does which part.

**A real discrepancy worth flagging, not resolved this session**: `FUN_2002a4c8` calls `FUN_20045800()` (the
same "Reset All Edges" wipe documented above) **unconditionally**, regardless of `reset_type` — i.e. by this
reading, **both Partial and All Reset wipe every user band edge**, even though the real manual explicitly
lists "User Band Edge" among the settings **Partial reset preserves**. Possible explanations not
distinguished here: the manual is right and something else (not reached this session) restores/skips this for
Partial reset specifically; the call is conditioned on something upstream of what was traced; or this is a
genuine firmware behavior the manual's wording doesn't quite match. Flagging honestly as unresolved rather
than picking one.

Also confirmed, more positively, that `FUN_2002a4c8` **does** implement an asymmetry matching the manual's
framing: three calls (`FUN_2003d5e4`/`FUN_2004bf24`/`FUN_2001f400`) run only when `reset_type == 0` (Partial)
and are skipped for All Reset — not decompiled further this session, but structurally consistent with
"Partial reset does less than All reset," the manual's core distinction.

### D408/D411/D414/D417/D420 against this new code path — still nothing

Checked every function in this newly-traced chain (`FUN_2003dcc0`, `FUN_2003df34`/`is_feature_enabled_for_region`,
`FUN_2002a4c8`, `FUN_2003ddd4`, `system_mode_request_dispatch`, both button-trigger functions and both confirm
callbacks) for any test of bits 10/11/12/13/14 (D408/D411/D414/D417/D420) against any of the diode-scan-value
aliases. Found none — the only bits tested anywhere in this whole reset/defaults path are bit 0 (D401), bit 5
(D416), and bit 15 (D423), plus the derived region_code (weight bits 1/2/4/8 = D404/D407/D410/D413). This is a
genuinely new code path (never previously examined by this project, since the reset mechanism itself had never
been located) reaching the same negative result as every prior session's whole-firmware sweep — a real,
independent reconfirmation, not a repeat of old ground.

### The hardware `CLEAR`+`V/M`-at-power-on forced-reset path — not found this session

Went looking for this specifically (the task's third target) but did not find it. `cold_boot_hw_init`
(`0x2002afc0`) does contain a cluster of real, already-named-from-a-prior-session boot-time button-combo
checks (`boot_check_mode1_combo`, `boot_check_mode5_combo`, `boot_check_challenge_response` — all three fully
documented in `notes/kernel-rtos.md`'s "Factory/service mode" section, 30th session) that run in the same
place `*DAT_2002b4fc` gets zero-initialized at cold boot — but all three are **service-mode entry combos**
(`MENU`+`FUNCTION`+shorted REMOTE jack, and two others), not the manual's `CLEAR`+`V/M` all-reset combo, and
none of them touch `*DAT_2002b4fc`/`*DAT_2002a158` at all (they write a different variable, `DAT_2002a4a4`,
the idle-loop-selector). No fourth, `CLEAR`+`V/M`-shaped combo check was found nearby or elsewhere this
session — genuinely not located, not just unconfirmed. This remains open for a future session (or JTAG): the
manual's boot-time forced-reset path may poll physical key-matrix state through a completely different
mechanism than the SCIF3 front-panel-status-buffer bits `boot_check_mode1_combo`'s cluster reads (e.g. a
dedicated GPIO read of `CLEAR`/`V-M` specifically, not yet located), or may not exist as a distinct boot-time
code path in `body.bin` at all (possibly handled entirely by the front-panel's own separate firmware/MCU
before the main CPU is even up — consistent with this project's existing multi-CPU findings).

**Files touched this session**: `notes/diode-matrix.md` (new "Factory reset / restore-defaults mechanism"
section, D423's living-table entry updated, Open Questions updated) and this history file. No git commit made
— left for the user's own review, per this project's standing instruction. Two previously-undefined code
regions were disassembled and named in the live Ghidra project as part of this work (`FUN_2003331c`,
`FUN_20041c9c` — the latter recovered via `arm-none-eabi-objdump` ground truth before being defined in Ghidra,
per this project's established ARM/Thumb-gap workflow); no `.bin`/binary files were modified, only the Ghidra
project's own analysis database.

## 11th session — testing a new user lead: Japan's 4630 kHz/CW-only Emergency behavior. Confirmed real via firmware strings; exact gating code not found

Prompted by a specific, concrete piece of the user's own domain knowledge (real amateur radio operator): Japan's
IC-7300 variant reportedly has a special emergency-frequency function tied to **4630 kHz, CW-only**, layered on
top of an all-regions Emergency-Mode-shaped behavior (**reduced TX power, tuner accepting worse SWR/match**).
4630 kHz is Japan's real disaster-communication frequency (JARL's network) — a concrete, testable claim, not
vague. Read this file's own D423 row and the 9th/10th session entries first per the task brief.

### Confirming the frequency-encoding convention before searching

Checked how this firmware actually stores frequency literals before guessing at 4630's representation:
decompiled `FUN_2003bd80` (RX band-edge clamp, already in this file) and confirmed via `mcp__ghidra__memory`
decimal search that known band edges (`7300000`, `7000000`, `5255000` — 7.3 MHz/7.0 MHz/5.255 MHz) all hit
cleanly as **plain 32-bit little-endian Hz integers** at the expected `0x20193xxx`/`0x20198xxx` band-table
addresses. This is the confirmed convention this firmware uses for frequency comparisons — searched for 4630
kHz in this exact form (`4630000` / `0x46A6D0`) first, then kHz-scale (`4630`), then float/double
(`4.630`/`4630000.0`). **All came back with zero hits** — a real negative, not a search-method failure (the
sanity-check literals above prove the method works on this exact kind of value).

### Found the feature anyway — as real UI strings, not a numeric literal

Broadened to string search (`"4630"`, `"Emergency"`, `"EMG"`) across the whole image and got immediate, strong
hits, all inside the already-known `~0x2035a000`-`0x2035f000` UI name/message pool (the same pool this file's
Open Question 6 has been chasing) plus one more small cluster at `0x2032a000`:

- `"You can transmit on 4630 kHz for "` (`0x2035e518`) directly followed in memory by `"Emergencies."`
  (`0x2035ea7c`) — these are two separate null-terminated strings concatenated at render time into **"You can
  transmit on 4630 kHz for Emergencies."**, confirmed by reading the raw bytes directly (not an OCR/inference
  read — this is a literal ASCII string in `body.bin`).
- Three more standalone `"4630kHz"` strings (`0x20359ae0`, `0x2035fac0`, `0x2032a036`).
- `"EMERGENCY"` (`0x2035a5c4`) and `"Emergency"` (`0x2035a81c`) as standalone strings.
- Reading wider context around `0x2035a5c4` turned up something unexpected and useful: `"EMERGENCY"` sits
  **inside a real menu-category name list** — `...RX..TX..TX DELAY....DISPLAY.EMERGENCY...KEYER
  MEMORY....RTTY MEMORY.RTTY...` — i.e. it reads as a genuine SET-mode category name sitting in sequence with
  other real IC-7300 category names, not just a one-off status message.
- The `0x2032a000` cluster is a small, self-contained **bilingual status-indicator string table**: Shift-JIS
  `"非常通信モード"` (literally "Emergency Communication Mode" — 非常 hijō/emergency, 通信 tsūshin/
  communication, モード mōdo/mode) with **no English translation** (a blank padded field, where the table's
  other rows, e.g. `"TUNER"`/`"チューナー"`, have both languages populated), plus `"4630kHz"`, `"TUNER"`, and
  two pre-combined display strings `"4630kHz / TUNER"` and `"4630kHz / チューナー"`. The missing English
  string is itself real, if circumstantial, evidence this is JP-only — consistent with D423/D420 being the two
  confirmed JP-only diodes.

Decoded the Shift-JIS by hand from the raw hex bytes (`94 f1 8f ed 92 ca 90 4d 83 82 81 5b 83 68` →
非常通信モード) — cross-checked against the standard Shift-JIS code table, not guessed from vibes.

### Tracing the status-indicator code — real, but hit a wall past one layer

`references_to` on the `0x2032a09c`/`0x2032a058` string addresses found a real code consumer:
`FUN_2009060c`, a status-bar/icon-text renderer. It reads a byte from a global UI-status struct
(`DAT_20090a18` → `0x2040376c` this build; `+0x7f8` = icon "kind" selector, `+0x7f9` = a separate
English/Japanese display-language byte) and switches on it — `case 6` is confirmed, by walking the real ARM
listing at `0x20090790`-`0x200907cc` (`ldr r2,[0x20090a40]` etc.), to be the "4630 kHz / Tuner" indicator,
picking between the Japanese-only string cluster based on the language byte. This confirms the string cluster
is live, referenced UI code, not orphaned data — a real, if partial, win.

Tried to go one level further — find what sets that `+0x7f8` byte to `6` (i.e. what actually *triggers* this
indicator) — and hit a genuine dead end: `references_to` on the computed absolute address (`0x20403f64`)
returned a long list of "WRITE" hits, but decompiling several of them showed completely unrelated code (a
meter/frequency-display string-building switch statement on an unrelated variable, `DAT_2003a538`/
`DAT_2003a4a8`, nothing resembling the expected struct or offset). Concluded this is very likely a coincidental
address match rather than a real trace (possibly a mislabeled switch-table data reference, per this project's
existing "Ghidra reference type on computed addresses can be misleading" experience) — flagged honestly as an
unresolved trace rather than forced into a story. **D423's own known consumers were checked directly instead**:
item `0x73` (the one concrete, already-traced D423 consumer) resolved via its own name-string field
(`+0x28` in the 326-item defaults table, same table/mechanism this file's Open Question 6 flagged as a new lead
last session) to **`"Display Language"`** — not Emergency Mode, not a frequency, ruling it out cleanly. Checked
the other D423-gated item codes the same way (`0x22`, `0x32`, `0x71`, `0x79`, and the `0x94`/`0xe5` pair from
the `0x8f-0x93/0x94/0xe5` range) — none have name strings or record shapes matching this feature either;
`0x94`/`0xe5` are word-typed records with plausible-looking large numeric values but no name string at all, and
`0xe5`'s own gating in `is_feature_enabled_for_region` (re-read fresh) tests bits 0/5 (D401/D416) only, matching
that function's already-documented general-coverage-style gating — not D423.

### What this session did and didn't establish

Also searched directly for `"CW mode"` / `"only in CW"` near the 4630 kHz strings and read ~700 bytes of the
surrounding string-pool context by hand — no CW-restriction wording found anywhere nearby. The user's CW-only
recollection is **not disconfirmed**, just not independently corroborated by any firmware string this session
found — worth being precise about, since the frequency and tuner/emergency wording *did* get directly
confirmed while the CW-specific detail didn't.

**Not attempted this session**: any search for the broader, all-regions "reduced power + relaxed tuner
matching" Emergency-Mode-shaped behavior the user described as separate from the JP-specific 4630 kHz/CW case.
Time went entirely into confirming/tracing the JP-specific lead. This remains genuinely open — a real next
step would start from `notes/kernel-rtos.md`'s `tuner_engage_gpio_toggle`/`tuner_freq_and_txstate_precheck`
section looking for a TX-power-scaling table or a tuner SWR/matching-tolerance constant, neither of which was
searched for this session.

**Bottom line**: the user's lead is **confirmed real** — this is not a coincidence or a misremembered detail.
The firmware contains a genuinely named, JP-flavored "Emergency Communication Mode" (非常通信モード) feature
concretely tied to 4630 kHz and to the tuner, referenced from live status-bar-rendering code. What remains
unresolved: the precise trigger/gating logic (attempted and hit a real wall, not skipped), whether it's
D423-specific as opposed to something else, the CW-only detail specifically, and the broader all-regions
reduced-power behavior (not investigated this session, not the same thing as a negative result).

**Files touched this session**: `notes/diode-matrix.md` (D423 living-table entry corrected — item `0x73` is
"Display Language", not Emergency Mode; new "4630 kHz Emergency Communication Mode" section added; Open
Question 6 updated) and this history file. No git commit made — left for the user's own review. No ARM/Thumb
disassembly gaps were hit this session (all code inspected was already disassembled by Ghidra), so nothing was
queued in `scratch/armthumb_fix_requests.txt`. No `.bin` files or the Ghidra project's binary contents were
modified — only comments/notes in this repo.

## 12th session — systematic Shift-JIS sweep, per the "turn the 4630kHz technique into a tool" task brief

Task: take the 11th session's by-hand discovery method (a Shift-JIS status string with no adjacent English
translation, unlike its sibling rows, was the real signal that led to the 4630 kHz "Emergency Communication
Mode" find) and turn it into a systematic, repeatable, whole-image sweep, then chase whatever it flags.

### The tool

Built `tools/sjis_string_scan.py`. Confirmed the real firmware path first (`tools/README.md` + existing
`scratch/unpacked/` contents) rather than re-deriving it — `scratch/unpacked/142/body.bin`, base `0x20005000`,
matching `superset_disasm.py`'s own default/example usage.

Single left-to-right tokenizer walks the whole 3,738,392-byte image once, greedily consuming runs of printable
ASCII (`0x20`-`0x7E`) and/or Shift-JIS lead/trail pairs (lead `0x81`-`0x9F`/`0xE0`-`0xFC`, trail `0x40`-`0x7E`/
`0x80`-`0xFC` excluding `0x7F`) that actually decode under Python's `shift_jis` codec — precomputed once into a
~30k-entry lookup table so the hot loop is dict lookups, not repeated try/except decodes. Runs under 3 real
characters are discarded (`--min-chars 3`, the project's own "adjust as needed" threshold — chosen because an
earlier `--min-chars=2` trial was dominated by stray 2-byte coincidences, while 3 still keeps real short labels).
Every kept run is classified `jp` (contains at least one real kanji/kana codepoint — Hiragana/Katakana, half-
width kana, CJK ideographs, or fullwidth forms — the plausibility filter the task asked for, since plenty of
byte pairs decode "validly" as Shift-JIS without ever landing on a real character), `ascii` (pure printable
ASCII), or `sjis_other` (valid Shift-JIS pairs, no real kanji/kana — kept for audit, not treated as a candidate).

Result: **126,603 total runs** — 107,785 `ascii`, **18,474 `jp`**, 344 `sjis_other`.

### Sanity-checking against the known-good calibration hits

`--check 0x2032a014 0x2032a07a` (非常通信モード / チューナー) confirmed both addresses show up as `jp`
candidates before trusting anything else the tool produced, per the task's explicit instruction. Both did.

### A real bug caught during calibration, not after

The pairing check ("does the preceding NUL-delimited field contain plausible English") initially computed the
span between the single nearest preceding NUL and the run's own start — which is trivially empty by
construction in these back-to-back tables, since a field's text begins immediately after its own opening NUL.
Manually re-verifying the known 非常通信モード/チューナー calibration pair against a byte-exact hex dump (not
just trusting the tool's own report) caught this: `find_preceding_field` needed to look at the field bounded by
the *second*-nearest NUL, not the nearest one. Fixed before trusting the sweep's "unpaired" output at all — see
the tool's own docstring for the full before/after. This also **overturned the 11th session's own headline
finding**: 非常通信モード does have a real English pair, `"EMERGENCY MODE"`, sitting exactly one 0x22-byte slot
back — the 11th session's by-hand read had made the identical off-by-one mistake, stopping at the (trivially
empty) span immediately before the Japanese text rather than checking one slot further back. Full narrative,
and the live-code confirmation via `FUN_2009060c`'s cases 1/2/4/5/6 all sharing the same `+lang_byte*0x22`
indexing convention, is in `notes/diode-matrix.md`'s new 12th-session section — not duplicated here.

### Characterizing the noise honestly

Of the 18,474 `jp` candidates: **7,110 + 1,372 = 8,482 (46%) fall inside the two large, already-confirmed pure-
ARM-code blocks** (`0x20005000`-`0x200ca000`, `0x200d1000`-`0x200fd000`) — almost certainly coincidental decodes
of instruction bytes, not real text, given those blocks contain no known string data. Only **4,920 (27%)** fall
inside the known real string-pool/data range (`0x2018e000`-`0x2035d000`); the rest scatter across font/glyph
data and other non-text blocks. Within the string-pool range, 3,492 of 4,920 (71%) are flagged `paired=0`
("no adjacent English found").

Ranking the longest unpaired candidates (a natural first instinct for "most interesting") turned out to
surface almost entirely a **Shift-JIS character/glyph enumeration table** around `0x20336000`-`0x20341000` —
long, dense runs of what look like most of the common-use kanji set in near-sequential JIS code order,
clearly font/glyph metadata, not UI strings. Recognized this from the output itself (not assumed) by hex-
dumping a sample and recognizing it as an enumeration, not prose — a real, correctly-identified noise source,
worth calling out explicitly since naive "longest string" ranking would otherwise waste an entire session
chasing font tables.

Narrowing to the three known real-text ranges (`0x20329000`-`0x2032c000`, `0x2032c000`-`0x2032e000`,
`0x20359000`-`0x20360000`) and reading the unpaired hits directly surfaced two more candidate clusters, both
chased and both resolved as **false positives of the pairing heuristic, not new features**:

1. A run of ~13 consecutive JP-only SET-menu category names (`0x2035a880`-`0x2035a9b8`: "トーンコントロール/
   送信帯域幅" [Tone Control/TX Bandwidth], "RTTYデコードログ表示" [RTTY Decode Log Display], "交信録音/再生"
   [QSO Recording/Playback], "VOICE送信録音", "ディスプレイ設定" [Display Settings], "VOICE送信設定",
   "RTTYデコードログ設定", "CW-KEY設定", "機能設定" [Function Settings, appears twice], "RTTYデコード設定",
   "オーディオスコープ設定" [Audio Scope Settings], "スコープ設定", "スキャン設定") — all ordinary, already-
   public IC-7300 SET-menu items, not hidden features. Hex-dumping the wider region (`0x2035a600`-`0x2035a9c0`)
   showed why: this part of the pool is **not** per-item English/Japanese pairs at all — it's a flat list of
   distinct menu/category names where each entry is monolingual (some entries English-only, like `"User Band
   Edge"`/`"Preset Name"`/`"Date/Time"`, others Japanese-only, like this cluster), evidently because each name
   is simply stored in whichever language it was authored in for this particular breadcrumb level, not a
   bilingual-pair table like `0x2032a000`.
2. `0x2035fac0` (`"4630kHz非常通信用周波数での送信ができ..."`) — already covered above/in diode-matrix.md:
   genuinely paired with the known English 4630 kHz message, just via the `0x2032c91c` pointer table rather
   than adjacency. Confirmed by hex-dumping the *English* message-table region (`0x2035e480`-`0x2035eb00`)
   directly and finding it is itself a long, separate, contiguous **all-English** run (RTTY Decode Log, QSO
   Recorder, Voice TX, "You can transmit on 4630 kHz for ", "Emergencies.", dozens more dialog/error strings)
   sitting well before the corresponding **all-Japanese** run this sweep flagged (`0x2035ed9c`-`0x2035fd04`,
   same messages, same relative order, confirmed by eye) — i.e. this whole message pool is genuinely
   block-separated by language for long stretches, not interleaved, so a proximity check will systematically
   misfire across most of it. `references_to` on `0x2035fac0` resolving to record 90/field `+0x28` of the
   `0x2032c91c` table (whose `+0x04`/`+0x08` fields are the already-known English message) confirmed the real
   pairing mechanism directly, not just inferred it.

**Net characterization, stated plainly per the task's ask for an honest negative**: outside the one small,
genuinely interleaved table this whole thread started from (`0x2032a000`), proximity-based pairing is
unreliable across this image — both large clusters checked here turned out to be tool false positives, not
new findings. The sweep's real value this session was (a) catching and correcting the 11th session's own
off-by-one error inside the one table where proximity pairing *does* apply, and (b) a clean, well-characterized
negative for the broader "spray the whole image and expect more hidden features to fall out" hope — nothing
else flagged panned out as new.

### Chasing the corrected finding with real Ghidra analysis

Full chain, condensed in `notes/diode-matrix.md`'s 12th-session section (not repeated in full here):
`FUN_2009060c` cases 4/5/6 all read the same field (`DAT_20090a20` → `"EMERGENCY MODE"`/`0x22`-offset
"非常通信モード", by language byte) that cases 1/2 use for the already-trusted ALL RESET/PARTIAL RESET
pairs — confirming the pairing structurally and by shared code convention. The case-selector byte itself
(icon "kind", `0x20403f64` this build) is set by `FUN_20037c10` from bits 2/3 of a status byte at
`0x203de175` (aliased `DAT_2002b45c[1]`/`*(DAT_20038290+1)`). That byte is cleared by the already-documented
`factory_reset_apply_defaults` (`0x2002a4c8`) and set by the already-documented `system_mode_request_dispatch`
(`0x2002a6b8`)'s previously-uncommented mode-request-value-4 branch, which in turn depends on two variables
(`DAT_2002b46c`/`DAT_2002b470`) with **no writer found anywhere in the image** — the same "populated via an
untraced message/event mechanism, or needs JTAG" dead end `notes/kernel-rtos-history.md`'s 30th session already
hit one variable earlier in this same chain (`DAT_2002a158`). Not a new dead end, just one level further into
an already-known one.

**D408/D411/D414/D417/D420 checked against this entire chain — a real, independent negative.** Read all four
functions' full decompiled bodies end to end (not a keyword grep): zero references to any diode-scan-value
alias or `region_code` anywhere in `FUN_2009060c`, `FUN_20037c10`, `system_mode_request_dispatch`, or
`factory_reset_apply_defaults`. This specific Emergency-Mode-indicator toggle mechanism is region-independent
as far as this chain reaches — consistent with, though not proof of, the user's own point (made mid-session)
that the broader reduced-power/relaxed-tuner-matching behavior might be an all-regions feature rather than
diode-gated at all.

### The separate "Emergency" SET-menu category — bounded check only, per the user's mid-session correction

The user corrected an earlier conflation risk mid-session: the standalone `"EMERGENCY"`/`"Emergency"` SET-
menu-category strings (`0x2035a5c4`/`0x2035a81c`) are a different feature from the JP-only 4630 kHz cluster,
despite sharing the English word "Emergency," and shouldn't be assumed diode-gated. Did a bounded (not
exhaustive) follow-up: both strings resolve via `references_to` to one record in a 24-byte-stride generic
SET-category table starting near `0x20190200` (`{type-tag byte (mostly 0x09), 4 name-pointer fields, 1
callback pointer}`); the Emergency record's callback (`0x20042f3c`) is a generic "render up to 4 sub-items"
page handler shared by several neighboring categories, parameterized by an external page-type byte, not by
anything specific to Emergency. Did not trace further (would need the specific item-list data this generic
renderer walks for the Emergency page, out of scope for remaining session time) — a real, partial structural
placement, not a gating answer. Still genuinely open.

**Files touched this session**: `tools/sjis_string_scan.py` (new tool), `tools/README.md` (new documentation
section), `notes/diode-matrix.md` (new 12th-session section, Open Question 6 addendum, correcting the 11th
session's "no English counterpart" claim), this history file. No git commit made — left for the user's own
review, per this project's standing instruction. No ARM/Thumb disassembly gaps were hit this session (all
code inspected was already disassembled correctly by Ghidra), so nothing was queued in
`scratch/armthumb_fix_requests.txt`. No `.bin` files or the Ghidra project's binary contents were modified —
only comments/notes in this repo and the two new/edited files under `tools/`.

## 13th session — Emergency Mode / Tuner traced end to end for the 4630kHz side; real user manual text sharpens and confirms the whole feature; EEPROM-write and boot-populate steps still not found

Task brief asked to pick up the 12th session's dead end (`FUN_2009060c`'s trigger bottoming out in two
read-only variables, `DAT_2002b46c`/`DAT_2002b470`, no writer found) using a brand-new, concrete lead: the
user described the real menu flow from actual hardware use — `MENU > SET > Others > Emergency > Tuner > OK`,
device restarts, an orange "E" badge appears top-left. Partway through the session the user additionally
pasted the real Japanese manual page for "非常通信モードの運用" (Emergency Communication Mode operation),
which sharpened the task significantly — see below.

### The manual text, and what it changed

The pasted manual confirmed: `MENU > SET > Others > Emergency` (非常通信) is **one shared screen** with two
independent checkboxes, `"4630kHz"` and `"チューナー"` (Tuner) — not two separate menu categories, correcting
an ambiguity the 11th/12th session entries left open (they treated "Emergency" the SET-menu category and
"4630kHz Emergency Communication Mode" as two separate, only loosely related threads; they're the same
screen, two checkboxes on it). The manual explicitly states: 4630kHz mode **forcibly switches the operating
mode to CW**, and Tuner mode **expands the antenna tuner's matching range to start tuning even at SWR ≥ 3**
(normally requires ≤3) and, **specifically for the IC-7300, limits max TX output to 50 W**. Both directly
confirm the user's original domain-knowledge claim (predating this whole project thread) about the "reduced
power + relaxed tuner matching" all-regions Emergency Mode. The flow for either checkbox: tap it, tap `OK`
(dismisses a warning dialog), tap a *separate* `"≪再起動してセット≫"` ("Restart to Set") button, the radio
reboots, mode is now active; un-checking both and repeating cancels it.

### Locating the Emergency category's actual sub-items (task 1)

Picked up from the 12th session's placement of the Emergency category's home record (`0x2019024c`, inside
the 24-byte-stride category table starting `~0x20190200`) and its generic renderer, `FUN_20042f3c` — a
"render up to 4 sub-items" handler parameterized by a byte at `DAT_20042658+0xb`. Traced `DAT_20042658`
itself: it's a **fixed pointer constant** (`0x203de174`, the *same* physical struct base already known as
`DAT_2002b45c` from the 12th session's Emergency-indicator chain) — not a per-category cursor as the 12th
session's phrasing implied. So `DAT_20042658+0xb` = `0x203de17f`, a single fixed byte.

Traced who writes `0x203de17f`: only one direct writer besides `factory_reset_apply_defaults` (which zeros
it) — `emergency_screen_checkbox_state_sync`'s neighbor `FUN_2005815c` (called from
`system_mode_request_dispatch`'s tail, right before `operating_mode_change_dispatch`), which syncs this byte
from a companion field at offset+0x13 (`0x203de187`) whenever the current value exceeds `0x12` (18) — i.e.
this byte doubles as "current operating mode" (values 0-18) and "current SET-menu page ID" (values ≥19, the
renderer subtracts `0x13` to get a 0-based page index) in the same physical byte. This reconciles cleanly
with `FUN_20042f3c`'s own `- 0x13` arithmetic, but tracing *which* literal page-ID value corresponds to
Emergency specifically, and how the outer category-list navigation writes offset+0x13 per-category, was not
completed (the one writer found for offset+0x13, `FUN_2003dcac`, only zeroes it as part of factory reset).

Rather than keep chasing this generic page-index plumbing, pivoted to the newly-supplied manual text and
worked from the two checkboxes' own warning-dialog strings instead — a much more direct and productive path
(see below). **Net for task 1**: did not cleanly nail the item-list data structure the generic renderer walks
for the Emergency page specifically (that remains open, same as the 12th session left it), but *did* locate
and confirm both real sub-item names ("4630kHz" and "Tuner") via their warning-dialog text, and traced both
items' actual UI-action code — arguably a more useful resolution to the spirit of the question than the
literal item-list table would have been.

### The Tuner warning dialog — a new firmware string, confirms the manual's "50 W" claim directly

The existing 12th-session message-ID table work (`0x2032c91c`, 76-byte stride, already pinned `0x54`/`0x57`/
`0x59` for the Reset dialogs and `0x5a` for the 4630kHz warning, "You can transmit on 4630 kHz for
Emergencies.") was extended one message ID further: **`0x5b`** reads, assembled from 4 fragments at
`0x2035f7dc`/`0x2035f8a0`/`0x2035f7b8`/`0x2035e6f8`: *"Expands max. matching ratio for Emergencies. Output
power is limited to max. 50W. Danger! Never get close to the antenna during TX."* This is the Tuner-mode
warning dialog, and its text is a **direct firmware-string confirmation** of the manual's 50 W claim (and
close paraphrase of the SWR-matching-range claim) — stronger evidence than a numeric constant would have
been, since it's literally the on-screen warning text.

### The confirm-callback chain — hit and resolved a real ARM/Thumb disassembly gap

Searched for what calls `ui_show_message_dialog` with these two message IDs (`0x5a`/`0x5b`) via a hex search
for the ARM `mov r0,#imm` encodings (`5a 00 a0 e3`/`5b 00 a0 e3`) — found both at `0x20041d4c`/`0x20041d38`.
Ghidra's own `inspect.listing`/`inspect.decompile` at this address range (`0x20041cfc`-`0x20041d68`) returns
**raw undefined bytes**, not instructions — a real ARM/Thumb-adjacent disassembly gap, this project's
established pattern. Followed the documented fallback: ran `arm-none-eabi-objdump -D -b binary -m arm
--adjust-vma=0x20005000` against `scratch/unpacked/142/body.bin`, which disassembles this region cleanly as
plain ARM32 (`ldrb`/`cmp`/`beq`/`ldr`/`b` — a checkbox-state dispatch that decides whether to show `0x5b` or
`0x5a` based on a separate context byte at `0x20390211`, then tail-calls `ui_show_message_dialog` with the
callback loaded from literal-pool slot `0x20042680` in both branches). Queued
`0x20041cfc 108 arm` in `scratch/armthumb_fix_requests.txt` for the user to apply via the Ghidra GUI script.

Confirmed via this ground truth: **both** the `0x5a` and `0x5b` dialogs use the *same* confirm-callback,
`0x20041cd0` (renamed `emergency_screen_warning_ok_callback`) — it just sets a generic "confirmed" flag
(`*(DAT_20042664+6)` = `*0x2039021e` = 1), not distinguishing which checkbox. Its sibling
`all_reset_confirm_callback` (already named, 10th session) is structurally identical but writes
`*(DAT_20042664+5)` = `*0x2039021d` instead — confirming this pair of bytes (`0x2039021d`/`0x2039021e`,
offsets +5/+6 of the shared page-context struct `0x20390218`) is reused as a generic "OK confirmed for
current item slot" scratch flag across *several* different confirm dialogs (Partial Reset, All Reset,
4630kHz, Tuner), not a dedicated pair of "is 4630kHz checked"/"is Tuner checked" bits as first hypothesized.

### The real bit-specific commit — found, for the 4630kHz side

Since the shared OK-callback doesn't set the bit-specific target, looked instead at the *separate*
"restart to set" button, per the manual's distinct step. Found a small cluster of generic "Others"-list
OK-handlers referenced from a literal-pool/table region around `0x2018b1a8` (the same infrastructure
already used for Partial/All Reset): `FUN_2000de50` unconditionally calls `FUN_2002b818(3)` — confirming
this cluster really is the shared "Others" action list (`FUN_2002b818(3)` is the already-documented Partial
Reset trigger). Its immediate neighbor, `0x2000de64` (renamed `emergency_mode_restart_commit`): guarded by
`*DAT_2000e238 & 0x4000`, reads a pending 0/1 value from `*(DAT_2000d23c+3)`, and if valid, writes it via
`*DAT_2000e24c` — confirmed (by reading the literal pool value directly) to be the **exact same physical
address** as `*DAT_2002b46c` (`0x2039021d`), the 4630kHz-target byte `system_mode_request_dispatch`'s
already-documented `uVar11==4` branch reads — then calls `FUN_2002b818(4)`, writing mode-request value 4
into `DAT_2002a158`/`DAT_2002b4fc` and running the shared restart machinery.

This is a real, concrete, ground-truth confirmation of the task brief's predicted shape for the 4630kHz
checkbox: **checkbox tap → warning dialog OK → restart-to-set button → stages pending value → requests
system-mode-4 → (already-documented) `system_mode_request_dispatch`'s mode-4 branch commits the value into
the persistent status bits (`0x203de175` bit 3) → full subsystem restart.** Decompiled `FUN_2002b818` itself
(`*DAT_2002b4fc = param_1; FUN_20041dd8(); FUN_20017390();`) and both of its callees — **neither is an EEPROM
call**: `FUN_20041dd8` sets an interrupt-guarded notification bit, `FUN_20017390` clears an unrelated
11-slot pointer array. **No EEPROM write was found anywhere in this specific commit chain** — a real,
honest negative for half of the task 2 hypothesis.

Also found and renamed `emergency_screen_checkbox_state_sync` (`0x2002ae6c`) — runs in the *opposite*
direction (guarded by the same `0x4000` bit under a different alias, `DAT_2002b4e0`, matching this project's
established "one physical flag, several DAT_ names" pattern): when the Emergency screen opens, it reads the
live persistent bits (`0x203de175` bits 2/3) and copies them **into** the two staging bytes, seeding the
checkbox display from the currently-committed mode. This confirms `0x2039021d`/`0x2039021e` are UI scratch
state, refreshed from the live bits on screen-open, not themselves EEPROM-backed — consistent with (and
explaining) why no direct EEPROM consumer was ever found for them.

**Could not isolate a Tuner-specific sibling of `emergency_mode_restart_commit`** (something writing
`0x2039021e`/`*DAT_2002b470` the same way, from a pending checkbox value). Checked the next two candidates in
the same OK-handler cluster — `FUN_2000de28` (calls `FUN_20030008`, an unrelated bit-3 set in a totally
different `DAT_200306c4` struct) and `FUN_2000dea4` (calls `FUN_2002b818(1)`, mode-request value 1, also a
different feature) — neither fits. Genuinely not found this session, open for a future one.

### Boot-time EEPROM populate (task 3) — still not found; one assumption in the brief corrected

Checked `notes/kernel-rtos.md` directly for the "general EEPROM-settings-load-at-boot mechanism" the task
brief said this project had already mapped there — **it hasn't**: a direct grep for "eeprom" in that file
returns zero hits. This is a correction to the brief's assumption, not a finding about the firmware.
Checked `notes/eeprom-catalogue.md` instead — its one documented combined-settings loader (`FUN_2006cb84`,
loading into a struct based at `0x203b31e0`, roughly `0x1a80` bytes total) does **not** reach `0x203de174`
(the offset would be ~`0x2af94` bytes, far past that struct's end) — ruled out by simple address arithmetic,
not exhaustive search. Spot-checked two `PARAM`-tagged references to the `0x203de174` struct base
(`FUN_200092f0`, `FUN_200278f0`) that looked superficially promising — neither turned out to be an EEPROM
call; both are small, unrelated field-setters. Did not have session budget to sweep the ~50 of 73 total
`FUN_2001e510` call sites `notes/eeprom-catalogue.md` itself flags as still unsampled, nor to read
`cold_boot_hw_init` line-by-line looking for this specific struct. **Net: the 12th session's dead end for
`DAT_2002b46c`/`DAT_2002b470` (no writer besides `system_mode_request_dispatch`'s own mode-4 branch) is
NOT closed.** What's new is a concrete, real UI-side *caller* of that mode-4 request
(`emergency_mode_restart_commit`) — genuine forward progress — but the EEPROM round-trip (write at menu-OK
time, read back at a real cold boot) that would explain how this survives an actual power cycle remains
unconfirmed, flagged honestly rather than forced to fit.

### Diode/region gating (task 5) — checked, real clean negative, same as always

Read the full decompiled bodies of every function newly traced this session
(`emergency_screen_warning_ok_callback`, `emergency_mode_restart_commit`, `emergency_screen_checkbox_state_sync`,
`FUN_2002b818`, `FUN_20041dd8`, `FUN_20017390`, `FUN_20042f3c`, `FUN_20041f20`) — **zero references** to any
diode-scan-value alias (`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`) or to `region_code` in
any of them. D408/D411/D414/D417/D420 specifically: none of these functions touch any diode bit at all
(not just these five), so this new chain neither confirms nor further narrows those five diodes — same
shape as every prior session's check. Looked for, but did not find, a region-conditional visibility check
specifically hiding the "4630kHz" checkbox for non-JP regions (the structurally natural prediction, since
4630kHz is JP-only per D420/D423 while Tuner should be universal) — the one plausible "is this item enabled"
gate reachable from the generic renderer, `FUN_20041f20`, tests unrelated item codes (`0x5d`/`0x5e`/`0x5f`/
`0x61`/`0x129`-`0x138`) against a **different** struct (base `0x203de4cc`, not `0x203de174`), and is only
called for "type 2" items in `FUN_20042f3c`'s render loop — the checkboxes render as "type 1" items, which
never reach this gate at all. So `FUN_20041f20` is very likely the wrong function regardless of its own
content, and no better candidate was found in the time available. Region-conditional visibility for the
4630kHz checkbox remains unconfirmed — not found, not disconfirmed.

### Orange "E" badge (task 4) — not investigated

No time was spent on this; genuinely open, not a negative result.

### Bonus — functional confirmation (task 6)

**50 W power limit: confirmed directly via firmware string** (message `0x5b`'s text, above) — stronger
evidence than a numeric constant would have been. **SWR≥3 threshold**: not searched for at all this session.
**CW-mode force**: not conclusively found, but one real, new, partial lead: `FUN_200132c4` —
`if ((*(byte*)(DAT_200134e0+1) & 8) != 0 && param_1 == DAT_200134f4) return 0` (called from `FUN_200132f0`,
an "is candidate operating-mode value selectable" gate) — is a genuine consumer of bit 3 (4630kHz) of the
same `0x203de175` status byte, not found by any prior session. Could not confirm this actually implements
"force CW" specifically: the excluded value's static RAM content this build (`0x46a5f0`) doesn't read as a
small mode-enum constant, so either `DAT_200134f4` is populated dynamically at runtime with a real mode
value, or this reading of the gate's purpose/direction is incomplete. Recorded as a real, partial lead, not
a confirmed closure — worth a fresh look in a future session (start by finding who writes `DAT_200134f4`).

### Renames and comments (Ghidra database)

- `FUN_2000de64` → `emergency_mode_restart_commit` (+ plate comment with the full chain).
- `FUN_20041cd0` → `emergency_screen_warning_ok_callback` (+ plate comment, including the objdump-verified
  dual dialog-ID wiring and the ARM/Thumb gap).
- `FUN_2002ae6c` → `emergency_screen_checkbox_state_sync` (+ plate comment).

**Files touched this session**: `scratch/armthumb_fix_requests.txt` (queued one fix line, `0x20041cfc 108
arm`), `notes/diode-matrix.md` (new "Emergency Mode / Tuner (all-regions)" section, Open Question 6/11
updates), `notes/diode-matrix-history.md` (this entry). Ghidra database: 3 renames + 3 plate comments (listed
above), no destructive changes. No git commit made — left for the user's own review, per this project's
standing instruction.

## 14th session — the "restart" traced end to end and confirmed as a genuine software-only soft restart; a deeper structural search for the 4630kHz visibility gate finds the real per-item records but still no gate

Two sharp, concrete corrections/refinements from the user, both aimed at the 13th session's two biggest
remaining gaps. No re-derivation needed — picked up exactly where that session left off.

### Direction 1: "restart" is very likely soft/warm, not a power-cycle — traced and confirmed

The user, who has actually used this feature on real hardware, said the radio does not really power-cycle
when entering Emergency Mode — it only appears to restart. Traced the already-found call chain
(`emergency_mode_restart_commit` → `FUN_2002b818(4)` → `system_mode_request_dispatch`'s mode-4 branch) all
the way down through the ~80 unconditional function calls in that function's own tail (already described,
30th kernel-rtos session, as "a full subsystem restart"). Read every one of those callees' names/addresses
against two already-fully-documented hardware-reset primitives this project separately mapped in
`notes/firmware-update.md`'s "system restart mechanism" section: `FUN_20052bd0` (the `P1_6`-gated brownout
watchdog-reset in `main_idle_loop`) and `FUN_20029ca4` (the second, independent watchdog-reset path found
via the `Fup_AutoEnd_3765` marker thread). **Neither appears anywhere in `system_mode_request_dispatch`'s
call tree**, and neither does `cold_boot_hw_init` (`0x2002afc0`) itself.

Confirmed this structurally, not just by absence, by walking the caller graph directly:
- `cold_boot_hw_init` has **exactly one caller** in the whole image: `0x2002b1d8`, inside
  `cold_boot_mode_dispatch` (`0x2002b1c8`, previously unnamed `FUN_2002b1c8` — renamed this session).
  `cold_boot_mode_dispatch`'s body: `*DAT_2002b500=1; cold_boot_hw_init(); ... while (system_mode_request_
  dispatch(), *pcVar3=='\0') { pick an idle loop from DAT_2002a4a4; main_operating_loop(0,1); }` —
  i.e. `cold_boot_hw_init` runs exactly once, then the function loops forever calling
  `system_mode_request_dispatch` on every iteration.
- `cold_boot_mode_dispatch` itself has **exactly one caller**: `0x2002b554`, inside `FUN_2002b29c` — the
  real top-level cold-boot/power-state entry dispatcher (already has its own detailed plate comment from an
  earlier session: "references_to finds ZERO direct callers of this function anywhere in body.bin... most
  likely reached via first_task_entry's message-dispatch loop" — i.e. genuinely runs once per real hardware
  boot/reset). Decompiled `FUN_2002b29c` fully: it picks between `cold_boot_mode_dispatch()` and
  `FUN_20029ca4()` as two **mutually exclusive, sibling** branches based on a wake/mode-source byte chain
  — `FUN_20029ca4` (the watchdog-reset path) is a completely separate top-level choice, never reachable
  from inside `cold_boot_mode_dispatch`'s own loop.

**Conclusion: this is a real, well-evidenced, positive closure, not an open gap.** Emergency Mode's
"restart" (and every other `system_mode_request_dispatch` request value, by the same evidence) is pure
software task-teardown-and-reinit within the *same continuously-running process* — no CPU reset, no
watchdog trigger, no re-entry to `cold_boot_hw_init` at all. This directly confirms the user's own hardware
observation. It also means the 13th session's "no EEPROM write found, no boot-time EEPROM-populate found"
finding doesn't describe an open dead end after all: there's no EEPROM round-trip to look for, because
`0x203de174`'s persistent status bits are never at risk of being cleared or reloaded in the first place —
RAM simply isn't touched by this kind of "restart." Added a substantial addendum to
`system_mode_request_dispatch`'s existing plate comment documenting this (original text preserved intact,
not overwritten, per this project's correction-handling convention).

### Direction 2: hunting the 4630kHz visibility gate, specifically testing D420 — deeper search, still not found

The user's own hypothesis: the 4630kHz checkbox (JP-only per the earlier-documented D420/D423 population
data) must be hidden from the menu in non-JP builds by *something* — possibly region_code, possibly D420
directly, since D420 has never had a confirmed consumer across 13 prior sessions. Confirmed the basic
premise first: `scratch/unpacked/*/body.bin` is organized per firmware *version* (`111`-`142`), not per
region — this project's whole diode-matrix premise is one image, region selected by physical diodes at
runtime — so a real gate, if it exists, must be runtime code somewhere in this same image.

**New structural find**: traced past the 13th session's dead-end ("`FUN_20041f20` — wrong struct, unrelated
item codes, and type-1 items never call it anyway") to the *actual* list-item records for "4630kHz" and
"Tuner." These live in a previously undocumented **20-byte-stride list-widget table** — a different, larger
mechanism from the "up to 4 sub-items" generic renderer (`FUN_20042f3c`/`DAT_200426b0`) the 12th/13th
sessions had been exploring; that 4-byte-per-entry mechanism appears to serve the top-level SET-menu
*category* grid (RX/TX/Display/Emergency/etc., shown 4 tiles at a time), while this new 20-byte-record table
is the "Others" screen's *own* scrollable item list (Firmware Update, Load Setting, Touch Screen
Calibration, an unrelated "Tuner" calibration item, Play Files, CI-V Address, Format, Partial Reset, All
Reset, Unmount, REF Adjust, ..., and — found this session — "4630kHz" and a second "Tuner" row, distinct
from the earlier unrelated one). Confirmed the record shape empirically against known-good anchors
(`all_reset_button_handler` lands exactly at offset+8 of its 20-byte-aligned record, and the two new
handlers below land at the identical offset in theirs): `{name_EN, name_JP, tap_handler, secondary(always 0
in every record sampled), flags}`.

- **"4630kHz"** record (`0x2018edb8`): `name_EN`/`name_JP` both `0x20359ae0` ("4630kHz" itself — a
  language-neutral string reused for both fields), `tap_handler` = `0x20041cfc` (renamed
  `emergency_4630khz_item_tap_handler`), `secondary` = 0, `flags` = `0x1071e`.
- **"Tuner"** record (`0x2018edcc`): `name_EN` = `0x20359a3c` ("Tuner"), `name_JP` = `0x2035997c`
  (Shift-JIS), `tap_handler` = `0x20041d54` (renamed `emergency_tuner_item_tap_handler`), `secondary` = 0,
  `flags` = `0x10709`.
- Confirmed `emergency_4630khz_item_tap_handler` is the same function already partly reverse-engineered
  last session (still inside the queued ARM/Thumb gap at `0x20041cfc`, ground truth via `objdump`): checks
  Tuner's own checked-state (`*0x2039021e`) first (an early uncheck-and-refresh path), then a selector byte
  at `*0x20390211` to pick warning dialog `0x5b` or fall through to `0x5a`.
  `emergency_tuner_item_tap_handler` is a trivial 2-instruction stub, `mov r0,#4; b FUN_2002b818` —
  unconditionally requesting system-mode-4, no dialog call visible from this address directly (an honest
  loose end — its own warning-dialog trigger, if separate, wasn't traced this session).

**Checked directly for a diode/region-code test, real thorough negative**:
- Both tap-handlers' bodies (`objdump`-verified) — zero diode/region references in either.
- The record's `secondary` field — structurally the position analogous to `notes/ui-menu.md`'s QUICK MENU
  `+0x14` "am I available" callback — is null (`0`) in every one of the ~8 records sampled, including both
  checkbox rows. No per-item availability callback is populated here at all.
- `references_to` on the `flags` field address and the 4630kHz name field address, individually
  (`0x2018edb8`/`0x2018edc8`/`0x2018eddc`) — zero hits on all three. No code anywhere reads these fields via
  a resolvable literal address — the same "computed-table-access wall" this project has hit for the
  216-item table, the 326-item defaults table, and others: the real per-row walker almost certainly computes
  `base + index*20 + field_offset` at runtime, invisible to static xref analysis.
- Ruled out the `flags` field's low byte (`0x00`/`0x1e`/`0x09`/`0x16` across the rows sampled) as a
  disguised item code for the already-known `is_feature_enabled_for_region` gatekeeper — that function's
  item-code range starts at `0x24`; feeding it any of these smaller values would hit its unconditional
  `return 0` path, which can't be right for items that render at all.
- **Could not locate the table's own base pointer / driving walker function** (the equivalent of
  `notes/ui-menu.md`'s `DAT_2004f728` for QUICK MENU) within the session's budget — sampled roughly 20
  records in both directions from the two known handlers with no header/sentinel record found. Without the
  walker, a region/diode-conditional item count or skip-list applied *before* the generic renderer reaches
  these records can't be ruled out — only everything currently reachable from the records/handlers
  themselves.

**Net**: real, meaningfully deeper progress (concrete records + real tap-handlers, a materially better
target than the 13th session's wrong-struct dead end), but the visibility gate itself — and D420
specifically — remains genuinely not found, not disconfirmed. Flagged as a concrete next step (find the
table's base/walker) rather than left as a vague "still open."

### Renames and comments (Ghidra database)

- `FUN_20041cfc` → `emergency_4630khz_item_tap_handler` (+ PRE comment with the record/field addresses).
- `FUN_20041d54` → `emergency_tuner_item_tap_handler` (+ PRE comment).
- `system_mode_request_dispatch`'s existing plate comment: appended a new paragraph (original text kept
  intact) documenting the soft-restart closure with full addresses/evidence.
- No new symbols created as `FUN_2002b1c8`/`cold_boot_mode_dispatch`/`FUN_2002b29c` were already named or
  already carried a sufficient plate comment from earlier sessions — read, not re-annotated.

**Files touched this session**: `notes/diode-matrix.md` (new 14th-session section, EEPROM-gap correction,
Open Question 11), `notes/diode-matrix-history.md` (this entry). Ghidra database: 2 renames + 2 PRE
comments + 1 plate-comment addendum, listed above. No destructive changes. No ARM/Thumb fix newly queued —
the one gap touched this session (`0x20041cfc`) was already queued last session and covers it. No git
commit made, per the user's standing instruction (they handle commits themselves).

## 15th session — found the real per-item render dispatch (`settings_list_item_kind_renderer`) for "4630kHz"/"Tuner"; strongest negative yet on the visibility-gate question, one concrete "false lead" ruled out

The user pointed at a specific address, `DAT_2018ed50` — 4 bytes before the 14th session's mapped
table-record area, i.e. that record's own field the 14th session had (mis-)labeled "flags" — and ran
`references_to` on it directly, finding exactly 2 hits. Asked for both to be traced fully.

### Hit 1 (`0x20042498`, inside `FUN_20042458`) — real, and the missing piece of the render chain

Decompiled `FUN_20042458` fully and renamed it `settings_list_item_kind_renderer`. Confirmed it's called
from `FUN_20042f3c` (the already-known "up to 4 items" page renderer) for type-3 items specifically —
`settings_list_item_kind_renderer(uVar5, uVar8)`, `uVar5` = page start index, `uVar8` = slot 0-3. It
resolves an absolute item index via `uVar11 = *(ushort*)(DAT_200426b0 + (uVar5+uVar8)*4 + 2)` (the same
`DAT_200426b0` index-resolution array already known from the 13th session), then reads a "kind" byte via
`*(byte*)(DAT_2004196c + uVar11*0x14 + 8)`.

`DAT_2004196c` resolves to `0x2018ed48` this build — confirmed via direct memory read. This is **the exact
same physical ROM table** the 13th/14th sessions already explored for the "Others" screen's per-item
name/tap-handler records — a genuine, useful reconciliation, not two separate tables. The 14th session's
"record" model (name_EN/name_JP/tap_handler/secondary/flags at offsets 0/4/8/12/16, base found by aligning
`all_reset_button_handler` etc. to offset+8) and this function's own "kind byte at base+8" read are simply
**two different consumers reading two different fields of the same 20-byte-stride records**, with base
pointers 8 bytes apart (`DAT_2004196c` = `0x2018ed48`; the 14th session's inferred name/handler record base
for the same logical row = `0x2018ed48 + 8` further in). Not a contradiction — the 14th session's
handler/name field identifications (independently confirmed via real `DATA` xrefs, e.g.
`all_reset_button_handler` at `0x2018edac`) remain solid; this session just adds the "kind" field on top,
read via its own, separately-confirmed base.

**Read the actual kind bytes directly from ROM** at the computed addresses: `uVar11==5` → kind byte at
`0x2018edb4` = `0x1e`; `uVar11==6` → kind byte at `0x2018edc8` = `0x1e`. Both hit the function's
`case 0x1e: goto LAB_200429fc;` block, which switches again on `uVar11` itself:
```c
if (uVar11 == 5) { *pbVar13 = 1; *(byte*)(iVar7+0xad) = *(byte*)(DAT_20042664 + 5); return; }
if (uVar11 == 6) { *pbVar13 = 1; *(byte*)(iVar7+0xad) = *(byte*)(DAT_20042664 + 6); return; }
```
`DAT_20042664+5`/`+6` are `0x2039021d`/`0x2039021e` — the already-known 4630kHz/Tuner checked-state target
bytes. **This is the first fully confident confirmation that item index 5 = "4630kHz" and index 6 =
"Tuner"** (previously inferred only from name-string proximity to tap-handlers), and it directly shows —
by reading the actual code, not by absence — that `*pbVar13` (the "is this item available/shown" output)
is set to `1` **unconditionally** for both. No diode, region_code, or any other test appears anywhere in
this dispatch path.

### `DAT_200426b8` — traced per the user's specific request, real negative, and moot for these two items anyway

The user flagged `case 0x16`/`0x18`/`0x20`'s shared pattern (`*(char*)(iVar10 + param_2*0x1c) != '\0'`,
`iVar10 = DAT_200426b8`) as a strong candidate visibility-gate array. Read `DAT_200426b8`'s resolved value
(`0x203a2f88`) and found its 8 real writers via `references_to` filtered to `WRITE`: `FUN_20023d74` (a
simple 4-slot zero-initializer) and `FUN_20059754` plus 5 siblings in the `0x20059xxx`-`0x2005axxx`
cluster. Decompiled both representative ones fully: they copy fields from a **different**, unrelated
0x34-byte source struct (`DAT_20058fb8`) into this 0x1c-stride cache, 4 slots at a time, gated on a
condition (`*(DAT_20058fac+0xb)=='0'` and `*(DAT_20058f9c+6)==0`) that shifts/rotates the 4 cached slots —
the shape of a generic "recent items" or similar rolling list cache for some other feature entirely. No
diode or `region_code` reference in any writer checked. **Also structurally moot regardless**: cases
`0x16`/`0x18`/`0x20` are different kind values from the `0x1e` our two checkbox items actually use — this
array is never even consulted for "4630kHz"/"Tuner" specifically.

Checked the three sibling gate calls in those same cases too (`FUN_2005ea60`/`FUN_2005eab0`/`FUN_2005e8ac`,
per the user's request to understand what they test): all three read a single-char mode/status byte at
`*DAT_2005dfb0` against values `'\0'`/`'\b'`(0x08)/`'K'`/`'R'`/`'S'` — plausibly a CI-V/operating-mode
compatibility check, confirmed to have nothing to do with diodes or `region_code`. Orthogonal, as the user
suspected might be the case.

### Hit 2 (`0x2008a4d4`, inside `FUN_2008cff8`) — checked and ruled out as a coincidental false lead

Per the user's explicit warning not to assume this one's real just because `references_to` flagged it,
decompiled the full ~10,000-byte function. It's a completely unrelated CI-V/service-mode
display-synchronization dispatcher (switches on an entirely different selector byte space — `9`-`0xf` and
`'\t'`/`'\n'` — full of `FUN_2008xxxx`/`FUN_200acxxx`/`FUN_200adxxx` calls that read like a front-panel or
sub-display diff/sync protocol) with no visible relationship whatsoever to the settings-list table, its
kind bytes, or the two Emergency-mode items. Confirmed as a coincidental address match, the same "false
lead" failure mode the 13th session flagged for a different address.

### Net assessment

This session reaches the strongest negative yet on the "who hides 4630kHz for non-JP regions" question:
every reachable function that touches these two specific items by name, index, or state — the kind-based
render dispatch (this session), the tap-handlers (14th session), and the checkbox-state bytes themselves
(13th/14th sessions) — has now been read in full and is clean of any diode or `region_code` reference. If a
real gate exists, it has to live in whatever populates `DAT_200426b0` (the index-resolution array) for the
relevant page, or in the page's own item count/bounds — the same "table's own base/walker function is not
yet found" gap the 14th session already flagged, now narrowed considerably (a hide-by-omission from the
resolved index list, not a per-item disable, since disabling isn't wired up for kind `0x1e` at all).

### Renames and comments (Ghidra database)

- `FUN_20042458` → `settings_list_item_kind_renderer` (+ a substantial plate comment covering the whole
  trace: the kind-table reconciliation, the `uVar11==5/6` confirmation, `DAT_200426b8`'s real writers and
  why it's moot here, the three mode-byte gate functions, and the ruled-out false lead).

**Files touched this session**: `notes/diode-matrix.md` (new 15th-session section, Open Question 11
addendum), `notes/diode-matrix-history.md` (this entry). Ghidra database: 1 rename + 1 plate comment, listed
above. No destructive changes. No new ARM/Thumb disassembly gaps were hit this session (both functions
inspected were already fully disassembled/decompiled by Ghidra), so nothing new was queued in
`scratch/armthumb_fix_requests.txt`. No git commit made, per the user's standing instruction.

## 16th session — D420 confirmed: found the settings-list "walker," and it's a direct diode-bit test, not a region-code test

The user asked, directly, the exact question this whole 13th-16th-session thread had been circling without
answering: for the "4630kHz" visibility gate, is the enabler a diode, or is it the region code resolved
*from* the diode matrix? Delegated the remaining trace (finding whatever populates `DAT_200426b0`/item
count, the one piece sessions 13-15 never reached) to a subagent, then independently re-verified every
material claim by direct decompile/memory read before writing anything up — this session's finding is a
positive, not another negative, and the bar for accepting it needed to be high.

### Why the walker was invisible to 9 sessions of `references_to` sweeps

Two separate, compounding blind spots, both confirmed directly rather than assumed:

1. `DAT_200426b0`/`DAT_20042664`/`DAT_200426ac`/`DAT_20042658` (the symbols the 13th-15th sessions' xref
   sweeps were built around) are never write targets *under those names* anywhere in the program — all-READ,
   confirmed by a fresh `references_to` sweep on all four. They're compile-time-fixed pointers into a
   shared, reusable "current settings screen" singleton; the real writer holds its own private literal-pool
   copies of the identical pointer values under different symbol names (`DAT_2003ea44`/`DAT_2003ea48`/
   `DAT_2003ea64`/`DAT_2003ea60`/`68`/`6c`/`70`) roughly `0x4400` bytes away, so Ghidra's xref database never
   linked the two call sites even though they touch the same RAM. Confirmed identical by direct memory read:
   `DAT_20042664`(`0x20390218`)==`DAT_2003ea48`, `DAT_20042658`(`0x203de174`)==`DAT_2003ea44`,
   `DAT_200426b0`(`0x203da12e`)==`DAT_2003ea64`.
2. Separately — and this is the more consequential one — the diode-bit consumer itself reads
   `DAT_2003ea4c`, an address that *is* one of the 5 diode-scan aliases every prior session's exhaustive
   sweep explicitly targeted, and **`references_to` on it still doesn't surface the read**. Directly
   re-verified this session: `references_to(0x2003ea4c)` → 4 hits (`0x2003dc84`/`0x2003dce8`/`0x2003df3c`/
   `0x2003e23c`); the real consumer at `0x2003e108`, whose decompile plainly shows `*DAT_2003ea4c & 0x4000`,
   is not among them. A genuine, confirmed gap in Ghidra's own reference analysis for this load site — not
   a methodology mistake by sessions 4-15, whose "no consumer found for D420" conclusions were accurate
   given the tooling available. Worth remembering going forward: an exhaustive `references_to` sweep is
   only as complete as Ghidra's own analysis of that address's readers.

### The chain: `settings_list_builder` → `settings_item_visibility_filter` → `settings_item_diode_region_gate`

`settings_list_builder` (`FUN_2003e5f0`, `0x2003e5f0` — Ghidra's auto-detected function boundary for this
entry point is corrupted, running implausibly to `0x2005ea37`; the real logic lives in
`~0x2003e690`-`0x2003e858`, everything past that is a mis-merged jump-table region and was not trusted)
clears the 152-slot `DAT_2003ea64` scratch array, then loops over the current category's items (source:
`DAT_2003ea70[category_id]`, a ROM registry of `{item_count; quick_flags_table_ptr; reserved}` triples,
base `0x201993e0` — read directly, confirmed) calling `settings_item_visibility_filter(item_index)` per
item. A failing item is never appended to the output array — genuinely removed, not disabled — matching the
15th session's structural prediction exactly. Passing items get their raw `{kind:u16, val:u16}` record
copied verbatim; `val` becomes the catalog index (`uVar11`) `settings_list_item_kind_renderer` later reads
against the `0x2018ed48` table, tying this directly back to the already-confirmed catalog indices 5/6 =
"4630kHz"/"Tuner".

`settings_item_visibility_filter` (`FUN_2003e29c`, `0x2003e29c`) has a few category-specific special cases
(all confirmed operating-mode/hardware checks, unrelated to diodes), but always falls through to one
universal call: `settings_item_diode_region_gate(&quick_flags_table[item_index])`.

`settings_item_diode_region_gate` (`FUN_2003e108`, `0x2003e108`) is the actual gate. Re-decompiled directly
to confirm (not taken from the subagent's report alone):

```c
else if (cVar1 == '\x03') {
    if (*(short *)(param_1 + 2) == 5) {
        if ((*DAT_2003ea4c & 0x4000) == 0) { uVar4 = 1; }   // D420 absent -> EXCLUDE
        else                                { uVar4 = 0; } // D420 present -> include
    }
    else if (*(short *)(param_1 + 2) == 7) {
        // unrelated hardware/model nibble-compare, DAT_2003ea44+1 vs DAT_2003ea48+5/+6
    }
}
```

`0x4000` = bit 14 = D420 per this project's own confirmed scan-bit layout (row-middle, column 2). Read with
the established "1 = diode present" convention: **D420 absent → item excluded from the built list entirely
(never inserted) → checkbox doesn't appear; D420 present → included.** This is a raw diode-bit test, sitting
in the same function as (but structurally distinct from) `is_feature_enabled_for_region()` calls used for
neighboring `kind 1`/`kind 2` items — so the firmware author had `is_feature_enabled_for_region()` available
right there and deliberately used a direct bit test instead for this specific item.

### Independently re-verified, byte-for-byte, this session

`DAT_2003ea70` → `0x201993e0`. Category `0x22`'s registry record at `0x201993e0 + 0x22*0xc = 0x20199578` →
`item_count=3, table_ptr=0x20199160`. Table at `0x20199160`: `{kind=3,val=5}`, `{kind=3,val=6}`,
`{kind=3,val=7}` — `val=5` is the diode-gated record (matches the already-confirmed "4630kHz" catalog index
5), `val=6` matches no case in the gate → always included (matches the already-confirmed-clean "Tuner",
catalog index 6), `val=7` hits the separate hardware/model nibble-compare (an unidentified third item in
this category, not investigated further this session).

### The one remaining inferential step

Category `0x22` → "the Emergency screen" isn't closed by a literal string/label xref: the 13th-session
"Emergency" category record (`0x20190248`, `0x18`-byte stride, holding the `"EMERGENCY"`/`"Emergency"`
string pointers) doesn't itself store a numeric category id in any of its 6 fields — re-checked directly,
they're padding, string pointers, or the generic page-renderer address (`0x20042f3c`). Instead this rests
on two independent, convergent, non-inferential matches: `settings_list_builder(0)` is called directly from
`emergency_screen_warning_ok_callback` (`0x20041cd0`, the already-confirmed OK-handler for both the 4630kHz
and Tuner warning dialogs), and the category's 3-item shape (one diode-gated, one clean, one hardware-gated)
lines up exactly with the independently-confirmed catalog indices 5/6. Strongly evidenced, not
string-xref-closed — the one honest gap in an otherwise fully byte-verified chain.

### Net assessment

The 4630kHz-visibility question this thread opened with is answered: **it's the diode (D420), not the
resolved region code, and not `is_feature_enabled_for_region()`.** D420 moves from "❓ unconfirmed, no
consumer found across 15 sessions" to "✅ confirmed" in the living-reference table — the first real
consumer ever found for it, reached via a route (the settings-list walker/filter machinery) that no prior
session's search had tried, one level upstream of every path those sessions correctly found clean
(tap-handlers, render dispatch, checkbox-state reads, the name/kind catalog itself).

### Renames and comments (Ghidra database)

- `FUN_2003e5f0` → `settings_list_builder` (+ plate comment: the walker's role, why it was invisible to
  prior xref sweeps, the item-copy mechanism, the corrupted auto-detected function-boundary warning).
- `FUN_2003e29c` → `settings_item_visibility_filter` (+ plate comment on the category special-cases and the
  universal fallthrough call).
- `FUN_2003e108` → `settings_item_diode_region_gate` (+ plate comment with the full kind-1/2/3 breakdown,
  the D420 bit-14 identification, and the registry-table cross-check).
- `EOL` comment at `0x20199160` documenting the 3-record quick-flags table and its category/registry
  linkage.

**Files touched this session**: `notes/diode-matrix.md` (D420 living-reference row updated to confirmed,
"No consumer found" list corrected with an explanation of the xref-analysis gap, Open Question 11
addendum, new 16th-session section), `notes/diode-matrix-history.md` (this entry). Ghidra database: 3
renames + 4 plate/EOL comments, listed above, all independently re-verified by direct decompile/memory
reads rather than accepted from the tracing subagent's report alone. No new ARM/Thumb disassembly gaps
queued. No git commit made, per the user's standing instruction.

## 17th session — D417 ruled out as the 70 MHz/4m gate: it's purely `region_code`-driven, confirmed with real ROM band-table bytes

Straight follow-up question after D420's resolution: D417 is populated only on `EUR`/`ITR`/`ESP`
(`[#03][#05][#06]` per the parts list), exactly Icom's official "HF/50/70 MHz" (4m-unlocked) country group
— first caught and fixed a stale error in this file's own living table, which had misread `#06` as `KOR`
instead of `ESP`. Does D417 gate 70 MHz directly, the way D420 gates 4630kHz, or is 70 MHz access just a
consequence of the already-resolved `region_code`?

Delegated the trace to a subagent with the fresh D420-session lesson built into the brief (Ghidra's
`references_to` can miss a real diode-bit read — don't trust it alone), then independently re-verified the
central claim by hand: read the raw bytes of `tx_band_table_ptrs_by_region_code` (`0x20198a20`, an 8-entry
pointer array indexed directly by `region_code`) and every table it points to for region codes 0, 2, 3, and
4, and manually decoded each `{min_hz, max_hz}` row (little-endian u32 pairs, `0xffffffff` sentinel) by
hand rather than trusting any tool's summary.

**Confirmed by direct byte decode**: region 0's table (`0x20198ad0`, region 1 shares it — its data starts
immediately after region 0's own sentinel) runs 1.8-2.0/3.5-4.0/5.255-5.405/7.0-7.3/10.1-10.15/14.0-14.35/
18.068-18.168/21.0-21.45/24.89-24.99/28.0-29.7/50-54 MHz then sentinel — **no 70 MHz row at all**. Regions
2 (`0x20198b88`) and 3 (`0x20198bec`) both carry the identical band plan except a narrower 160m/80m/40m/6m
(1.81 or 1.83-2.0/3.5-3.8/7.0-7.2/50-52) **plus a `70.000-70.500 MHz` row** right before their sentinel.
Region 4 (`0x20198c50`) matches 2/3's narrowed HF/6m shape but gets a **visibly different, narrower**
70 MHz slice: `70.150-70.250 MHz`. Regions 5/6 (spot-checked structurally, not fully hand-decoded this
session) are the already-known heavily channelized/restrictive tables — no 70 MHz row.

**Exactly 3 region codes (2, 3, 4) carry a 70 MHz row — matching the exactly-3-country 70MHz-unlocked group
from the parts list, one-to-one.** `FUN_2003be94` (TX)/`FUN_2003bd80` (RX) select these tables purely by
indexing `tx_band_table_ptrs_by_region_code`/`rx_band_table_ptrs_by_region_code` with `region_code` (itself
computed only from D404/407/410/413, confirmed no D417 involvement anywhere in that formula); the
functions' other diode-bit inputs (D401/D416/D402/D405) only adjust clamping/merging of already-selected
rows. **No bit-13 (`0x2000`, D417) test exists anywhere in this selection chain** — checked by full
decompile plus a targeted raw-listing sweep of the neighborhood where D420's gate turned up, not by
`references_to` alone.

### Net assessment

**It's `region_code`, not D417.** `region_code` alone fully determines 70 MHz access; D417 plays no role
anywhere in this mechanism. The D417-population/70MHz-country correlation looks coincidental in the causal
sense — Icom populates D417 on the same 3 country PCBs that get region codes 2/3/4, but nothing found so
far shows D417 itself driving any software behavior. This also **corrects** this file's own previously-
derived, never-verified `EUR`=2/`ITR`=4/`ESP`=5 guess: region 5's table is the heavily-restricted one
grouped with region 6, not CEPT-shaped, so `ESP` can't be region 5 — the real 70MHz-unlocked set is
`{2,3,4}` as a set, matching `{EUR,ITR,ESP}` as a set, with region 4's distinctly narrower 70MHz slice
(and tighter 1.81-1.85 MHz 160m allocation) as a real fingerprint difference between the three, still not
pinned to a specific country name.

D417 itself remains genuinely unconfirmed — this session narrows what it *isn't* (definitively not the
4m-band gate, checked with real ROM data rather than another `references_to` negative) without finding
what it *is*. New leads for a future session: the raw-listing bit-13 sweep only covered the
`0x2003e0xx`-`0x2003ecxx` neighborhood and the already-known diode/region-code function list, not the full
~110KB of the still-corrupted `settings_list_builder` auto-detected function range
(`0x2003e5f0`-`0x2005ea37`); a non-frequency EUR/ITR/ESP-specific behavior (compliance string, duty-cycle/
power table, regulatory label) is a more promising direction than more band-edge searching, since
`region_code` already fully explains the band-access angle; live JTAG toggling of bit 13 remains the most
direct fallback if static analysis keeps coming up empty.

### Renames and comments (Ghidra database)

- `DAT_2003c82c`/`0x20198a20` and its RX counterpart `0x20198a00` → `tx_band_table_ptrs_by_region_code` /
  `rx_band_table_ptrs_by_region_code`, with plate comments documenting the per-region-code table layout.
- Per-region table addresses labeled: `0x20198ad0` (region 0/1, no 70MHz), `0x20198b88` (region 2, full
  70MHz), `0x20198bec` (region 3, full 70MHz), `0x20198c50` (region 4, narrow 70MHz), `0x20198cb4`/
  `0x20198d20` (regions 5/6, no 70MHz, channelized).
- Plate comment on `FUN_2003be94` documenting the region-code-only selection logic and the confirmed
  absence of any D417/bit-13 test.

**Files touched this session**: `notes/diode-matrix.md` (D417 living-reference row, Open Question 1
correction, the `#06`=ESP not KOR fix in two places, new 17th-session section), `notes/diode-matrix-history.md`
(this entry). Ghidra database: 2 renames + 6 plate/label comments, listed above, all independently
re-verified this session by direct memory reads and hand-decoded table bytes, not accepted from the tracing
subagent's report alone. No new ARM/Thumb disassembly gaps queued. Committed (`81e2eb2`).

## 18th session — new consolidated `notes/band-plans.md`; region_code-to-country mapping finally resolved; region 5/6 identified as TPE/KOR

User asked for a single file gathering every region's band plan/channel list, and whether region 5/6 could
be identified now that their tables were on the table (so to speak) from the 17th session. Did all the
remaining hand-decoding directly this session (no subagent delegation needed — this was arithmetic and
memory reads, not a broad search) and it resolved two of this file's oldest open questions as a side
effect.

### The region_code mapping bug, found and fixed

`diode_region_code_lookup` (`FUN_2003bca8`) computes a raw 4-bit weighted index
(`8*D404+4*D407+2*D410+1*D413`) and looks it up in a real table — its own decompile shows
`*(byte*)(DAT_2003c7fc + index)` plainly. The "derived arithmetic hypothesis" that had sat unresolved in
this file since an early session was computing that raw index and calling it `region_code` directly,
**skipping the lookup step entirely** — that's the whole source of the years-old "USA=0 and EXP=9 fall
outside the valid 1-7 range" mystery (Open Questions 1 and 2). Found the real table this session: read
`DAT_2003c7fc`'s own stored value directly (it's a pointer variable, not the table itself) — it holds
`0x20198a40`, sitting right after the already-known TX band-table pointer array. Read that address
directly: `00 01 02 00 03 04 05 06 00 07 00 00 00 00 00 00` — index→region_code
`[0,1,2,0,3,4,5,6,0,7,0,0,0,0,0,0]`, exactly matching what this file's own "Living reference: region code"
section had already documented structurally (just never connected to the country-mapping question).

Redone through the *real* lookup, cross-referencing each of the 8 named variants' own D404/D407/D410/D413
population tags (already sitting in this file's own parts-list table, no new data needed) against this
table:

```
USA(#02): none            -> index 0 -> region_code 0
JAP(#01): none (no tag)   -> index 0 -> region_code 0  (shares USA's table)
EUR(#03): D410            -> index 2 -> region_code 2
ITR(#05): D407            -> index 4 -> region_code 3
ESP(#06): D407,D413       -> index 5 -> region_code 4
TPE(#07): D407,D410       -> index 6 -> region_code 5
KOR(#08): D407,D410,D413  -> index 7 -> region_code 6
EXP(#12): D404,D413       -> index 9 -> region_code 7
```

**Every one of the 8 documented variants resolves to a clean, valid, unique region_code 0-7 — the
mystery evaporates once the lookup step is included.** Each variant's diode-presence tuple is distinct from
every other's, so this isn't a coincidental fit — it's the only self-consistent assignment. Only
`region_code` 1 is unclaimed by any of the 8 — genuinely open (an undocumented 9th variant, given gaps in
Icom's public numbering at `#04`/`#09`/`#10`/`#11`, or simply unused).

This also directly answers the 17th session's leftover "which of {2,3,4} is which of {EUR,ITR,ESP}"
question: `EUR`=2, `ITR`=3, `ESP`=4 (not yet cross-checked against real national band plans, but no longer
an open *derivation* question — just an unconfirmed final check).

### Region 5 = TPE, region 6 = KOR, with their band tables fully hand-decoded

Same derivation identifies region 5 (TPE, the only variant with D407+D410 but not D413) and region 6 (KOR,
the only variant with all of D407/D410/D413). Read both tables directly, byte by byte (the 17th session had
only structurally spot-checked their shape via the tracing subagent, not fully decoded them):

- **Region 5 (TPE)**, `0x20198cb4`: 160m 1.800-1.900, 80m split into two ~12.5kHz slices
  (3.500-3.5125 & 3.550-3.5625), 40m 7.000-7.100 (pre-D402-clamp), 30m trimmed to 10.130-10.150 (its top
  20kHz only), 6m split into two ~12.5kHz slices (50.000-50.0125 & 50.110-50.1225) — the more heavily
  channelized of the two, restricting almost every band.
- **Region 6 (KOR)**, `0x20198d20`: 160m trimmed to a 25kHz sliver (1.800-1.825), 80m in two segments
  (3.500-3.550 & 3.790-3.800), 40m 7.000-7.200 (pre-clamp) — but 30m/20m/17m/15m/12m/10m/6m are all
  completely unrestricted, a clearly different and less-restrictive shape than region 5's, a solid
  independent fingerprint distinguishing the two beyond just the diode-presence derivation.

Confidence is high on the derivation (clean, exhaustive, no ambiguity); not yet independently cross-checked
against real Taiwanese/Korean national band plans, flagged as the natural next step rather than treated as
fully closed.

### New file: `notes/band-plans.md`

Consolidates: the 8-variant table (version #, country, manual's stated band access); the region_code
derivation above with full reasoning; a single table with every region's complete band-by-band frequencies
(all 8 regions, hand-decoded and cross-checked across this session and the 17th); the general-coverage RX
table; and a summary of the diode overlays that turn the raw tables into as-shipped reality
(D401/D402/D405/D416/D419/D422), cross-referenced from `notes/diode-matrix.md` rather than re-derived. Also
notes, from already-known facts newly read together: D419 and D422 are **both present on every real unit**
(both "all versions, no tag" in the parts list), so neither one's documented "continuous coverage" TX
override (0.1-74.8 MHz or 1.6-54 MHz) ever fires on stock hardware — very likely the real mechanism behind
the well-known "open TX" hardware mod (physically removing D422 to leave only D419 present).

### Renames and comments (Ghidra database)

- `DAT_2003c7fc`'s target, `0x20198a40` → `region_code_lookup_table`, with a plate comment giving the full
  derivation table above.
- `0x20198ad0` → `tx_band_table_region0_usa_jap`, `0x20198b2c` → `tx_band_table_region1_unclaimed`,
  `0x20198c50` → `tx_band_table_region4_esp_narrow_70mhz`, `0x20198cb4` →
  `rxtx_band_table_region5_tpe_channelized`, `0x20198d20` → `rxtx_band_table_region6_kor`, `0x20198d84` →
  `tx_band_table_region7_exp`.

**Files touched this session**: `notes/band-plans.md` (new), `notes/diode-matrix.md` (Open Questions 1/2
resolved, new 18th-session section), `notes/diode-matrix-history.md` (this entry). Ghidra database: 6
renames + 1 plate comment, listed above, all backed by direct memory reads performed this session, not
taken from any subagent report (no subagent was used this session). No new ARM/Thumb disassembly gaps
queued. Committed (`fd5113a`).

## 19th session — externally verified ITR/ESP/KOR against real national band plans; caught an unsourced "ITR=Italy" claim

Two sharp follow-up questions from the user: what's the actual source for "`ITR`=Italy," and why does the
EUR/ITR difference show up only in the 160m edge rather than somewhere else? Worth taking seriously rather
than defending the prior write-up — went back to the primary source and then checked externally.

**The manual itself never says "Italy."** Re-extracted the real service-manual PDF page directly
(`pdftotext -layout` on `IC-7300_Servicio.pdf`'s actual `MODEL/VERSION/VERSION NUMBER/OPERATABLE BANDS`
table) rather than trusting the prior session's paraphrase — confirmed the table prints only the bare
3-letter codes (`USA`/`EUR`/`ITR`/`ESP`/`TPE`/`KOR`/`EXP`), never a spelled-out country name anywhere. The
"(Italy)"/"(Spain)"/"(Taiwan)"/"(Korea)" parentheticals this file has carried since an early session were
always this project's own inference (`ESP`→Spain and `KOR`→Korea are essentially unambiguous; `ITR`→Italy
was the shakiest of the four, never independently confirmed until now). Corrected `notes/band-plans.md`'s
variant table to flag this plainly instead of stating it as manual-sourced fact.

**Then checked it — and it holds up, with the 160m difference being exactly the right explanation.** Web
search against real national amateur-radio band plans, three exact matches:

- **Spain (region 4)**: real allocation extended to exactly `70.150-70.250 MHz` on 27 October 2017 (ARRL
  news) — an exact match to region 4's ROM table, not just "narrower."
- **Italy (region 3)**: real 160m allocation starts at `1.830 MHz`, not the general European/CEPT
  `1.810 MHz` edge — an exact match to region 3's 160m row. Directly answers the user's second question:
  re-checked region 2 vs region 3's full ROM tables byte-by-byte (already done in the 17th/18th sessions,
  re-confirmed here), and the 160m edge is the *only* difference between them — every other band is
  byte-identical. That's not a weirdly narrow way to distinguish EUR from Italy; it's the actual, correct,
  single real-world distinguishing feature between the general-European and Italian national allocations
  on this specific band. `region_code` 2 = EUR follows by elimination, no longer just a derivation.
- **Korea (region 6)**: real band plan (Korea Amateur Radio League, `karl.or.kr`) gives 160m
  `1.800-1.825 MHz` and 80m `3.500-3.550 kHz` — both exact matches to region 6's table.

**Taiwan (region 5) remains unconfirmed** — no citable Taiwanese national allocation table turned up in
search to check its channelized 80m/30m/6m slices against. The diode-presence derivation itself stays
exhaustive and unambiguous either way (TPE is the only variant with D407+D410 but not D413).

These are `WebSearch` results, not primary regulatory PDFs pulled and read directly — flagged in the notes
as strong corroborating evidence (three independent exact numeric matches), not the same evidentiary tier
as the ROM reads or the service-manual PDF text itself.

**Files touched this session**: `notes/band-plans.md` (country-name sourcing caveat, new "External
verification" section, Open Questions 2/3 updated), `notes/diode-matrix.md` (Open Question 1 addendum),
`notes/diode-matrix-history.md` (this entry). No Ghidra database changes this session (no new RE, just
external verification of an existing finding). No new ARM/Thumb disassembly gaps queued. Committed
(`8d03bc4`).

## 20th session — Japan's real band plan found in ROM; D420/D423 don't gate it, and neither does anything else found

Direct follow-up: JAP and USA both resolve to `region_code` 0 and share the literal same ROM band table,
but Japan's real (JARL) band plan is known to be substantially different — especially 80m, which is a set
of narrow non-contiguous segments, not a plain continuous band. Does populating the JP-only diodes D420
and/or D423 actually change the enforced band edges? Delegated the initial trace to a subagent, then
independently re-verified every material claim by direct decompile and memory read before writing anything
up (this project's standing practice whenever a subagent's finding is this consequential).

### A real, deliberately-authored JP band table exists in ROM

Found by searching ROM directly for JARL's published 80m segment edges as raw little-endian Hz bytes —
code-first tracing hadn't turned this up in any prior session. `tx_band_table_jp_narrow_region0_override`
(`0x20198940`), a 16-segment `{min,max}` Hz-pair table, independently re-decoded byte-by-byte in this
session (not taken from the subagent's summary):

```
160m: 1.800-1.875 & 1.9075-1.9125 MHz   (split, vs. region0's plain 1.800-2.000)
80m:  3.500-3.580, 3.599-3.612, 3.662-3.687, 3.702-3.716, 3.745-3.770, 3.791-3.805 MHz
      (6 narrow segments, vs. region0's plain 3.500-4.000)
60m:  (no entry at all — region0 has 5.255-5.405)
40m:  7.000-7.200 MHz (vs. region0's 7.000-7.300)
30m and up: byte-identical to region0
```

Cross-checked against JARL's own published band plan: 4 of 5 checked 80m segment edges
(`3.599-3.612`/`3.702-3.716`/`3.745-3.770`/`3.791-3.805`) match exactly; the fifth
(`3.662-3.687` here vs. JARL's current `3.680-3.687`) differs only on the low edge — possibly an older
JARL revision, not independently dated. The missing 60m entry and the 7.0-7.2 MHz 40m cap both match
Japan's real allocations too. Unambiguous: this is genuine, deliberately-encoded Japanese regulatory data,
not filler or coincidence.

### Traced its wiring — no D420/D423 test anywhere in the chain

- `FUN_2003c20c`, the function that loads this table, branches purely on `is_region_code_zero()`
  (`region_code==0`) — re-decompiled directly, confirmed no D420 (`0x4000`)/D423 (`0x8000`) test anywhere
  in it.
- `FUN_2003c0ec`, the function that builds the actual "live" TX/RX tables (`DAT_2003c83c`/`DAT_2003c838`)
  that real operating code is presumed to consult, uses only `region_code` plus the already-known
  D401/D402/D405/D416 bits — re-decompiled directly, same result: no D420/D423 test.
- The JP table gets copied not into the live table but into a separate scratch buffer (`DAT_2003c840`,
  `0x203de24c`) whenever `region_code==0` — identically for USA and JAP, since neither diode distinguishes
  them at this point in the chain.
- Did a whole-ROM raw hex search for `DAT_2003c840`'s own literal address (`4c e2 3d 20`), independent of
  Ghidra's `references_to` (given this project's prior, confirmed experience of real reads that xrefs
  miss, from the 16th session) — found only 2 hits total: the buffer's own storage slot, and one
  self-consistency check. Decompiled that check (`FUN_2003c27c`/`FUN_2003c320`): it re-validates that the
  buffer's segments still classify cleanly into single ham bands (`FUN_20013218`) and, if not, just
  reloads the buffer — a self-healing sanity check, not a path to enforcement. **No real-time
  TX-permission consumer of this buffer was found anywhere.**

### Net assessment

**No** — as far as every function reachable in this trace goes, populating D420 and/or D423 on top of a
`region_code=0` configuration does not change the enforced TX/RX band tables. The selection logic only
ever looks at `region_code` (from D404/407/410/413) plus D401/D402/D405/D416; USA and JAP get identical
treatment. Japan's correct, real band plan genuinely exists in this ROM image and does get loaded into RAM
under the right condition, but this session could not find where — or whether — it actually reaches the
real go/no-go transmit decision. Treated as a real, honest open gap rather than either overclaiming
resolution or dismissing the JP table as dead/unused: the next concrete step is finding the actual
VFO/TX-frequency-validation function (what runs when the user tunes or presses PTT) and checking which
buffer *it* reads, or whether `region_code` itself could be altered upstream of `FUN_2003c0ec` for
D420/D423-populated hardware in a way not yet checked. Live JTAG verification (populate D420/D423 on a
region_code=0 test board, watch which buffer actually changes / whether TX gets blocked on JARL-restricted
frequencies) remains the most direct fallback.

### Renames and comments (Ghidra database)

- `0x20198940` → `tx_band_table_jp_narrow_region0_override`, with a full plate comment (table contents,
  JARL cross-check, the wiring trace, and the open enforcement question).
- Plate comment on `FUN_2003c20c` documenting the copy mechanism and its callers.

**Files touched this session**: `notes/band-plans.md` (new dedicated section, D420/D423 overlay-table rows
updated), `notes/diode-matrix.md` (new 20th-session section — also fixed a self-inflicted slip caught while
re-reading the file: the 18th-session edit had accidentally dropped the `## Open questions` header,
restored), `notes/diode-matrix-history.md` (this entry). Ghidra database: 1 rename + 2 plate comments,
listed above, all independently re-verified this session by direct decompile/memory reads, not taken from
the subagent's report alone. No new ARM/Thumb disassembly gaps queued. Committed (`3832650`).

## 21st session — found the missing link: real enforcement runs through one master classifier, and a real feature (Band Edge Beep) can consult the JP table

Direct continuation of the 20th session's open gap, this time traced entirely firsthand (no subagent) —
the user pushed back that "if we can't find how it's used, we don't have good enough understanding," which
was exactly right and worth taking seriously rather than settling for the 20th session's negative.

### Placed the diode-matrix refresh precisely in the real boot sequence

Decompiled `cold_boot_hw_init` (`0x2002afc0`) directly and found it calls `FUN_2003c530()` — the master
"rescan the diode matrix and rebuild everything" routine (this project already knew this function
partially, from session 9's D406/D409 classification-byte work, but had never placed it in the boot
sequence). Read its raw listing (not just decompile) to get the exact order:
`bl 0x2003bc58` → capture the pre-scan diode value into `r5` (`ldr r5,[r4,#4]` at `0x2003c540`, *before*
the fresh scan) → `bl 0x2003bb88` (`scan_diode_matrix_p5`, the real GPIO scan) → `bl 0x2003bc68`
(`sync_diode_matrix_to_eeprom`) → `bl 0x2003c0ec` (builds the live TX/RX tables) → `bl 0x2003c4dc` → the
D406/D409 classification byte write → `bl 0x2003c27c`, called with the *pre-scan* value (`r5`) still in
`r0`, not the fresh post-scan one → `bl 0x2003c174`. The pre-scan-vs-fresh-scan distinction in the
`FUN_2003c27c` call is a genuine, confirmed subtlety (some kind of "did this change since an earlier
capture" check) that doesn't change this session's main finding but is worth remembering for whoever
picks this up next.

### The missing link: `classify_frequency_to_band`

Found by asking a different question than prior sessions: not "what reads `DAT_2003c840`" but "what is
`region_code` actually FOR, downstream of the live-table construction — is there a consumer at all?" Ran
`references_to` on `FUN_20013218` and got 21 call sites spread across the whole firmware — the
user-band-edge setter `FUN_2000e448`, a general frequency/range validity checker `FUN_20040508`
(itself called from contexts that look like "is this a legal single frequency or {min,max} pair"), the
diode-matrix self-checks already known from the 20th session, and many more. Decompiled `FUN_20013218`
itself:

```c
uint FUN_20013218(uint param_1,int param_2)
{
  if (param_2 == 0) {
    return FUN_20013154(param_1, DAT_200134ec);
  }
  // else: walk DAT_200134e8 directly, an inline {min,max}-pair classifier
}
```

Read `DAT_200134ec`'s actual stored value directly: `0x203d9ff4` — **exactly** `DAT_2003c83c`'s target,
the live TX table `FUN_2003c0ec` builds from `region_code` (D404/407/410/413) plus D401/D402/D405/D416.
Renamed `FUN_20013218` → `classify_frequency_to_band`. **This is the piece the 20th session's trace was
missing**: the diode/region_code mechanism isn't a dead end that only feeds a scratch buffer nobody reads
— it's the literal, sole basis for "is this frequency in a valid ham band" used by dozens of call sites
across the entire firmware, confirmed end-to-end from the GPIO scan to this one classifier.

### A real feature reaches the JP table too — Band Edge Beep

The *other* branch of `classify_frequency_to_band` (`param_2!=0`) reads `DAT_200134e8` directly instead —
read its value: `0x203de24c`, exactly `DAT_2003c840`'s target (the JP-narrow-table scratch buffer from the
20th session). Searched the raw listing around every one of the 21 call sites for a nonzero second
argument and found exactly one: `0x20017864` (`bl 0x20013218`), preceded at `0x20017850` by `mov r1,#0x1`.
That call sits inside `FUN_20017830`. Decompiled it fully:

```c
void FUN_20017830(int param_1) {
  if (*(byte*)(DAT_200183b8 + 0x22) != 0) {
    bVar1 = FUN_20013218(*DAT_200183c4, 1 < *(byte*)(DAT_200183b8 + 0x22));
    if (param_1 == 0) { *(byte*)(DAT_200183a4 + 6) = bVar1; }
    else {
      bVar2 = *(byte*)(DAT_200183a4 + 6) ^ bVar1;
      if (/* classification changed */) {
        if (bVar1 & 0x80) FUN_2000a17c(7); else FUN_2000a17c(6);
      }
    }
  }
}
```

`FUN_20017830` (renamed `band_edge_beep_check_and_fire`) is called twice from `FUN_20017a78` — a
per-tuning-tick VFO-frequency-change handler (`FUN_20017830(0)` to snapshot the new classification,
some work, then `FUN_20017830(1)` to compare against the snapshot and fire on a change). Decompiled
`FUN_2000a17c` to see what events 6/7 actually do: it indexes a beep-pattern table and pushes tones into
an audio sequencer — **a beep player, confirmed by decompile, not inferred from the name**. Searched ROM
for the string "Band Edge" and found two real hits (`0x2035a6b1`, `0x2035cca8`) — this is Icom's actual
**"Band Edge Beep"** feature (a real IC-7300 menu setting: beep when tuning crosses a band boundary), not
a guessed label.

### The one piece still open

`band_edge_beep_check_and_fire`'s JP-table mode only fires when `*(0x203de4cc + 0x22)` is greater than 1
(the expression is literally `1 < *(byte*)(DAT_200183b8 + 0x22)`, and `DAT_200183b8` itself resolves to
`0x203de4cc`). Tried to find the writer: a raw hex search for `0x203de4cc` as a 4-byte literal returned
**over 50 hits** scattered across the firmware — by far the widest fan-out any single base pointer has
shown in this project, evidently a giant, widely-shared "current operating state" struct touched from
dozens of unrelated subsystems. Checking each candidate site for a `STR`-family write to offset `+0x22`
was not completed this session — a real, precisely-scoped next step, not a vague one. So: confirmed that
Band Edge Beep *can* classify against the JP-narrow table; not yet confirmed *when* it actually does, or
whether that's tied to `region_code`/D420/D423 at all versus being a plain, hardware-independent
user-selectable beep mode.

### Net assessment

A substantially better position than the 20th session's clean negative. The diode/region_code mechanism is
now confirmed to reach real, broad, everyday frequency validation (not merely to build tables nobody
reads), and the JP-narrow table is now confirmed reachable by a real, named, findable feature — Band Edge
Beep — under a condition that's precisely identified even though its trigger isn't yet nailed down. This
directly answers the user's standing worry: we now do have a concrete, verified understanding of the
process, with one well-scoped remaining unknown rather than an open-ended "we don't know if this is used
at all."

### Renames and comments (Ghidra database)

- `FUN_20013218` → `classify_frequency_to_band`, with a full plate comment covering both modes, the
  live-table link, and the Band Edge Beep consumer.
- `FUN_20017830` → `band_edge_beep_check_and_fire`.

**Files touched this session**: `notes/band-plans.md` (new 21st-session subsection with full trace and
next steps), `notes/diode-matrix.md` (new 21st-session section), `notes/diode-matrix-history.md` (this
entry). Ghidra database: 2 renames + 1 plate comment, listed above, all from direct decompile/memory reads
performed live this session (no subagent used). No new ARM/Thumb disassembly gaps queued. Committed
(`b481b12`).

## 22nd session — closed: found the flag's writer, and it's a factory-reset default keyed on region_code==0

Direct continuation, same day, following the user's "proceed with next steps." Instead of grinding through
the 21st session's "50+ literal-pool copies of `0x203de4cc`" brute-force plan, asked a sharper question:
"Band Edge Beep" is a real, named settings item — it must have a record in the already-documented 326-item
factory-reset defaults table (`0x20190ecc`, 64-byte-stride records). That table's 10th-session write-up had
already found, years ago, that item code `0x22`'s factory-reset default is force-set to `3` specifically
when `region_code==0` — without ever identifying which settings item `0x22` actually was. Went looking for
that connection directly.

Searched ROM for the literal string `"Band Edge Beep"` (the full string, not the truncated "Band Edge"
fragment from the 21st session) and got exactly one hit. It landed precisely at the confirmed name-field
offset (`+0x28`) of a 64-byte record at `0x2019174c`. Computed the item code directly from the table's own
addressing formula: `(0x2019174c - 0x20190ecc) / 0x40 = 34 = 0x22`. **Exact match** to the already-known
special-cased item code.

Read the record directly, confirming every field:
- `+0x00` (live-value byte pointer): `0x203de4ee` — **exactly** `band_edge_beep_check_and_fire`'s
  `DAT_200183b8 + 0x22` flag address, found in the 21st session.
- `+0x28` (name): `"Band Edge Beep"`.
- `+0x3c` (option-string table pointer, `0x2019074c`): 4 real mode names, read directly —
  `"OFF"` (0), `"ON (Default)"` (1), `"ON (User)"` (2), `"ON (User) & TX Limit"` (3).

Re-decompiled `reset_apply_item_default` (`0x2003dcc0`, previously found in the 10th session but never
connected to this item) to confirm the exact code, not just the table row: `if (item_code == 0x22) {
*(byte*)puVar3 = 3; return; }`, inside the `is_region_code_zero()` branch, `puVar3` read straight from this
exact record's own live-value pointer field — a byte-for-byte match, no ambiguity.

### The full, closed chain

1. `reset_apply_item_default` forces Band Edge Beep (item `0x22`) to mode `3` ("ON (User) & TX Limit")
   whenever `region_code==0` — on factory reset (and, presumably, first-ever EEPROM initialization).
2. `band_edge_beep_check_and_fire` (21st session) reads that stored mode; since `3 > 1`, it calls
   `classify_frequency_to_band(freq, 1)`.
3. That classifies against `DAT_2003c840` (21st session) — the buffer `FUN_2003c20c` (20th session) loads
   with `tx_band_table_jp_narrow_region0_override` (Japan's real JARL-matching band plan) precisely when
   `region_code==0`.

**Both the beep-mode default (step 1) and the JP-table load condition (step 3) key off the identical
`region_code==0` test — the same bucket both USA and JAP diode configurations resolve to.** So: by factory
default, a `region_code=0` unit's Band Edge Beep checks against Japan's real, narrow band segments — for
USA hardware exactly as much as for JAP hardware. This is a genuine, fully-confirmed, mildly surprising
consequence of the firmware's design (not spun as either a bug or an intentional feature — just reported as
what the code does), and it's user-changeable via the normal settings UI like any other item, not a
permanent hard-code.

**As with every single step traced across this entire multi-session thread, D420 and D423 play no role
anywhere in this chain.** USA and JAP hardware get identical Band Edge Beep behavior; the diode/region_code
mechanism that does the actual work is the same one that drives every other piece of band-edge logic in
this firmware, and it has never once, at any point in this investigation, tested D420 or D423.

### Net assessment

This closes the JP-band-table mystery this thread opened at the 20th session. The original question — is
there a real, findable consumer of Japan's ROM-resident band data, and does it involve D420/D423 — now has
a complete, decompile-verified answer: yes, a real consumer (Band Edge Beep), and no, D420/D423 are not
involved anywhere. No further open link remains in this specific chain.

### Renames and comments (Ghidra database)

- `0x2019174c` → `band_edge_beep_item_record` (label), with a full plate comment covering the record
  layout, the option names, and the closed-loop trace.

**Files touched this session**: `notes/band-plans.md` (new 22nd-session subsection, closing the mystery),
`notes/diode-matrix.md` (new 22nd-session section), `notes/diode-matrix-history.md` (this entry). Ghidra
database: 1 label + 1 plate comment, listed above, from direct decompile/memory reads performed live this
session (no subagent used). No new ARM/Thumb disassembly gaps queued. No git commit made yet this session.

## Archived from diode-matrix.md on 2026-09-24

## 4630 kHz "Emergency Communication Mode" — real, firmware-confirmed feature (11th session)

The user's domain-knowledge lead (Japan's IC-7300 variant has a special emergency-frequency behavior tied to
4630 kHz, CW-only, layered on top of the all-regions "reduced power + relaxed tuner matching" Emergency-Mode
shape) is **confirmed to exist in the firmware as a real, named feature** — this is not a coincidental string
match. Full evidence trail in `notes/diode-matrix-history.md`'s 11th-session entry; condensed here.

**Real strings found** (all inside the same `~0x2035a000`-`0x2035f000` UI name/message-string pool this file's
Open Question 6 already tracks):
- `"You can transmit on 4630 kHz for "` (`0x2035e518`) + `"Emergencies."` (`0x2035ea7c`) — concatenated at
  render time into **"You can transmit on 4630 kHz for Emergencies."**, a real UI message string.
- Three standalone `"4630kHz"` strings (`0x20359ae0`, `0x2035fac0`, `0x2032a036`).
- `"EMERGENCY"` (`0x2035a5c4`) / `"Emergency"` (`0x2035a81c`) as standalone strings.
- **`"EMERGENCY"`** also appears as a plain item in what reads as a real **menu-category name list** at
  `0x2035a500`-ish: `...RX..TX..TX DELAY....DISPLAY.EMERGENCY...KEYER MEMORY....RTTY MEMORY.RTTY...` — sitting
  in sequence with real, known IC-7300 SET-mode category names, strongly suggesting "Emergency" is a genuine
  named menu category (plausibly `MENU > SET > Others > Emergency`), not just a status message.
  **Correction, per the user's own domain knowledge**: this `SET > Others > Emergency` category is a
  **different, separate feature from the JP-only 4630 kHz mode below** — plausibly the standard (all-regions)
  "reduced power + relaxed tuner matching" Emergency-Mode-shaped behavior the user described, not the JP-only
  4630 kHz/CW one. Don't conflate the two just because both use the English word "Emergency" — they are
  presented here as two separate bullets/threads for a reason, and this note previously ran the risk of reading
  as if they might be the same menu item. Whether this generic "Emergency" category itself is diode-gated
  (region_code, or none at all if it's genuinely universal) is unexamined — a real, distinct open item, not
  covered by anything below.
- A dedicated **bilingual status-indicator string cluster** at `0x2032a000`: Shift-JIS `"非常通信モード"`
  ("Emergency Communication Mode") with **no English counterpart** (blank field where a translation would sit
  — every other row in the same cluster, e.g. `"TUNER"`/`"チューナー"`, has both), plus `"4630kHz"`, `"TUNER"`,
  and two combined display strings `"4630kHz / TUNER"` and `"4630kHz / チューナー"`. The missing English
  translation is itself circumstantial evidence this is a JP-only display item, consistent with D423/D420 being
  JP-only diodes.

**Real code consumer found for the status-indicator cluster**: `FUN_2009060c` (a status-bar/icon-text
renderer) switches on a byte read from a global UI-status struct (base `DAT_20090a18` → `0x2040376c` this
build, field `+0x7f8` selects the icon "kind", `+0x7f9` selects English/Japanese by a separate display-language
byte). **`case 6`** is the "4630 kHz / Tuner" indicator — it picks between the English-less Japanese string
cluster above based on the language byte, confirmed by walking the actual ARM listing at `0x20090790`-`0x200907cc`
(`ldr r2,[0x20090a40]` etc., literal-pool loads resolving into the `0x2032a0xx` cluster). This confirms the
indicator is live UI code, not dead/unreferenced data.

**What was not found, honestly** (real negative results, not gaps left unchecked):
- **No raw Hz-integer literal `4630000`** (`0x46A6D0`) anywhere in the image — checked via `mcp__ghidra__memory`
  decimal search across the whole program. Sanity-checked the search method itself against three *known-good*
  band-edge literals from this file's own tables (`7300000`, `7000000`, `5255000` all hit cleanly, at the
  expected `0x20193xxx`/`0x20198xxx` table addresses) — so this is a real, clean negative for that specific
  representation, not a search-method failure. Also tried `4630` (kHz-scale) and `4.630`/`4630000.0` (float/
  double) — zero hits on all of them.
- **No "CW mode only" (or similar) text** found anywhere near the 4630 kHz strings — searched `"CW mode"`,
  `"only in CW"` directly, plus manually read ~700 bytes of surrounding string-pool context. The user's
  CW-only recollection is not disconfirmed, just **not independently corroborated by any firmware string** —
  the mode restriction, if real, isn't spelled out in UI text the way the frequency and tuner/emergency wording
  is.
- **No conclusive trace from D423 (or region_code) to this feature's trigger code.** The `case 6` icon-kind
  byte (`iVar2+0x7f8`) is a UI-status field, not (as far as traced) itself gated by any diode-scan-value alias —
  a search for its setter(s) turned up only what looks like an unrelated code cluster (byte-for-byte address
  coincidence, not a real match; flagged honestly rather than forced into a narrative). **Item `0x73`, the one
  concretely-known D423 consumer, is ruled out** (see the D423 living-table correction above — it's "Display
  Language", not this feature). None of the other D423-gated item codes checked this session (`0x22`, `0x32`,
  `0x71`, `0x79`, `0x94`, `0xe5`) have name strings or record shapes ( checked via the same 326-item table
  read used for item `0x73`) matching "Emergency"/"4630"/tuner either — `0x94`/`0xe5` in particular are
  word-typed records with plausible-looking frequency-shaped values but no name string at all, and `0xe5`'s own
  gating in `is_feature_enabled_for_region` tests bits 0/5 (D401/D416) only, matching that function's already-
  documented general-coverage-style gating, not D423.
- **The broader, all-regions "reduced power + relaxed tuner matching" Emergency-Mode-shaped behavior the user
  described was not investigated this session** — no time was spent searching for TX-power-scaling tables or
  tuner SWR/matching-tolerance constants. Genuinely open, not a negative result either way; a real next step
  for a future session (start from `notes/kernel-rtos.md`'s `tuner_engage_gpio_toggle`/
  `tuner_freq_and_txstate_precheck` section per the task brief that prompted this one).

**Net assessment**: this is a real, named, JP-flavored ("Emergency Communication Mode" / 非常通信モード)
firmware feature tied concretely to 4630 kHz and to the tuner — the user's lead is confirmed to exist, not a
coincidence or misremembering. What remains unconfirmed is the precise gating mechanism (D423-specific vs.
something else), the CW-only restriction specifically, and any link to a broader all-regions reduced-power
mode. Worth a dedicated follow-up session with JTAG or a deeper static trace of `FUN_2009060c`'s callers and
whatever sets its icon-kind byte to 6.

**Correction, straight from the user**: the standalone `"EMERGENCY"`/`"Emergency"` SET-menu-category strings
(`0x2035a5c4`/`0x2035a81c`) are **not** the same feature as this 4630 kHz/非常通信モード one — two genuinely
separate things that happen to share the English word "Emergency." Treat the menu-category "Emergency" as its
own, likely all-regions, still-untraced feature (see the correction inline above), and this section's
非常通信モード/4630kHz/tuner cluster as the specific JP-only one. Don't merge them in any future write-up.

## 12th session — systematic Shift-JIS sweep tool; corrects the "no English counterpart" claim; gating chain traced to a still-unwritten trigger variable

Built `tools/sjis_string_scan.py` (documented in `tools/README.md`) to turn the 11th session's by-hand "JP
string with no adjacent English = signal" technique into a repeatable whole-image sweep, per this session's
task brief. Ran it against `scratch/unpacked/142/body.bin`. Full numbers, methodology, and the tool's own
documented caveats are in the new `tools/README.md` section; the diode-relevant findings are below.

**Correction to the 11th session's headline claim**: 非常通信モード (`0x2032a014`) **does have a real English
pair** — `"EMERGENCY MODE"` (`0x20329ff2`) — contrary to that session's "no English counterpart" read. Hex-
dumping the full `0x20329f48`-`0x2032a0e0` cluster directly (not just the immediate two fields the 11th
session's by-hand read stopped at) shows a flat sequence of fixed **0x22-byte (34-byte)** NUL-terminated,
space-padded slots, consistently alternating English-then-Japanese: `"- ADJUST -"` / `"ALL RESET"` /
`"オールリセット"` / `"PARTIAL RESET"` / `"パーシャルリセット"` / **`"EMERGENCY MODE"`** / **`"非常通信モード"`**
/ `"4630kHz"` (language-neutral, stands alone) / `"TUNER"` / `"チューナー"` / `"4630kHz / TUNER"` /
`"4630kHz / チューナー"`. The 11th session's method checked only the single NUL-delimited span immediately
before 非常通信モード's own text — which is trivially empty by construction, since that text begins
immediately after its own field's opening NUL — and read that emptiness as "no translation." The real
preceding *slot* (bounded by the *next* NUL back, i.e. skip one field further) is "EMERGENCY MODE". First
implementation of the sweep tool's own pairing check made the identical off-by-one mistake before being
caught by cross-checking the two known-good hits against a hand-verified expectation and fixed (see the
tool's own `find_preceding_field` docstring for the exact before/after).

**This is independently confirmed by live code, not just structural pattern-matching.** `FUN_2009060c` (the
status-bar/icon-text renderer this file already knew handles this cluster's `case 6`) actually has a `switch`
over 7 cases (0-6); cases 1/2 use `DAT_20090a2c`/`DAT_20090a30` + `lang_byte*0x22` to select
ALL RESET/オールリセット and PARTIAL RESET/パーシャルリセット respectively (`lang_byte`=0 → English slot,
=1 → next slot = Japanese) — confirming `+lang*0x22` is the function's own real English/Japanese selection
convention, not something this session invented. **Cases 4, 5, and 6 all read the exact same "value" field**,
`DAT_20090a20 + lang_byte*0x22` — and `DAT_20090a20`'s stored content is `0x20329ff2`, i.e. **the address of
"EMERGENCY MODE" itself** (`+0x22` = `0x2032a014` = 非常通信モード for `lang_byte==1`). So the same shared
code path that already-confirmed-real cases 1/2 use for their bilingual pairs uses this exact field for the
Emergency indicator too — case 4 combines it with the constant `"4630kHz"` suffix, case 5 with `"TUNER"`
(bilingual pair), and case 6 (the already-confirmed one) with the pre-combined `"4630kHz / TUNER"` pair. All
three are genuinely the same "Emergency Mode" value, just with a different trailing "kind" fragment appended.

**New: found and traced the actual case-selector (icon "kind" byte) setter, closing a gap the 11th session
explicitly flagged as a dead end.** The byte at `iVar2+0x7f8` (`iVar2` = `*DAT_20090a18` = `0x2040376c` this
build, so the byte lives at `0x20403f64`) is written by `FUN_20037c10`, which derives cases 4/5/6 from bits
2 (`0x4`) and 3 (`0x8`) of a *different* status byte at `0x203de175` this build (aliased in the live project
as `DAT_2002b45c[1]` and `*(DAT_20038290+1)`/`*(DAT_200382e4)` depending which function reads it — same
established "several DAT_ aliases, one physical struct" pattern this file already uses for the diode-scan
value):
- bit 2 set, bit 3 clear → case 5 (`"EMERGENCY MODE"` + `"TUNER"` / `"非常通信モード"` + `"チューナー"`)
- bit 3 set, bit 2 clear → case 4 (`"EMERGENCY MODE"` + `"4630kHz"` / `"非常通信モード"` + `"4630kHz"`)
- both set → case 6, the already-confirmed full combo (`"EMERGENCY MODE"` + `"4630kHz / TUNER"` /
  `"非常通信モード"` + `"4630kHz / チューナー"`)
- neither set → indicator not shown (falls through to whatever case 0-3 last set, e.g. a reset indicator)

**Both bits trace to already-documented functions, tightening the chain further**:
- `factory_reset_apply_defaults` (`0x2002a4c8`, named 10th session) clears both bits (`pbVar1[1] &= 0xa3`,
  which clears bits 2/3/4/6) as part of Partial/All Reset — confirming `DAT_2002b45c` (its own `pbVar1`) is
  the same struct base as `0x203de174`.
- `system_mode_request_dispatch` (`0x2002a6b8`, named/fully documented 30th kernel-rtos session) *sets* both
  bits, in its `uVar11==4` branch (mode-request value 4, not previously called out by name in that function's
  own comment): bit 3 is toggled via `FUN_2002a5f8(...)` when the byte's current bit-3 state doesn't match a
  target read from `*DAT_2002b46c`; bit 2 is set directly from `*DAT_2002b470 & 1`.

**Hits the identical, already-documented dead end one level further down, not a new one**: `DAT_2002b46c` and
`DAT_2002b470` are read-only everywhere in the image (2 READ references each, both inside
`system_mode_request_dispatch`/its sibling, zero WRITEs) — the same "populated via some message/event
mechanism this session didn't trace, or needs live JTAG" wall `notes/kernel-rtos-history.md`'s 30th session
already hit trying to find who writes `DAT_2002a158` (the mode-request byte itself, request value 4 being
this exact branch). Not re-litigating that dead end — just confirming this newly-found branch shares it, one
variable further into the same unreached mechanism.

**D408/D411/D414/D417/D420 checked against this entire newly-traced chain — none found, real negative.**
Read the full decompiled bodies of all four functions in this chain (`FUN_2009060c`, `FUN_20037c10`,
`system_mode_request_dispatch`, `factory_reset_apply_defaults`) end to end: zero references anywhere to any
diode-scan-value alias (`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`) or to `region_code`. This
whole Emergency-Mode-indicator toggle mechanism is, as far as this chain goes, region-independent code — which
is at least consistent with (though doesn't prove) the user's own separate point that the broader "reduced
power + relaxed tuner matching" behavior might be an all-regions feature, not something D423/D420-gated. It
does NOT rule out the *display string* or the *4630 kHz-specific* framing being JP-only some other way (e.g.
gated earlier, at whatever populates `DAT_2002a158`/`DAT_2002b46c`/`DAT_2002b470` — still unreached).

**One more string confirmed as the same already-known feature, not a new one** — worth recording as a real
demonstration of the sweep tool's own documented pairing-heuristic limits (see `tools/README.md`): the sweep
flagged `0x2035fac0` (`"4630kHz非常通信用周波数での送信ができ..."`) as having no adjacent English, but
`references_to` on it resolves to `0x2032e3fc` — field `+0x28` of record index 90 in the already-documented
`0x2032c91c`, 76-byte-stride bilingual message table (`notes/firmware-update.md`). That same record's `+0x04`
field is `0x2035e518`, the already-known `"You can transmit on 4630 kHz for "` string, and `+0x08` is
`"Emergencies."` — i.e. this Japanese text **is** genuinely paired with the already-confirmed English message,
just through this pointer-table mechanism rather than physical proximity, which is exactly the kind of
"paired but not adjacent" case the sweep tool's own documentation warns it can miss.

**Bounded check on the separate, still-open "Emergency" SET-menu category** (`0x2035a5c4`/`0x2035a81c`, per
the user's correction above that this is a distinct feature): both strings resolve via `references_to` to a
single record (`0x2035a5c4`→`0x2019024c`'s pointer field, `0x2035a81c`→`0x20190250`'s) inside a **0x18-byte
(24-byte) fixed-stride table** starting around `0x20190200` — each record is `{packed byte flags/type-tag
(mostly `0x09`), 4 name-pointer fields, 1 callback function pointer}`. The Emergency record's callback,
`0x20042f3c`, is a generic "render a page of up to 4 sub-items" SET-menu-category handler shared by several
neighboring category records (not specific to Emergency) — decompiled it, and it's parameterized entirely by
a page-type byte read from elsewhere (`DAT_20042658+0xb`), not by anything in the Emergency record itself.
Genuinely did not trace further (would need the specific item-list data this generic renderer walks for the
Emergency page specifically, out of scope for the remaining session budget) — this is a real, if partial,
structural placement (its home table + a generic, non-diagnostic renderer), not a gating answer. Still open,
not diode-tested by what was found; don't assume diode-gated per the user's own caution.

**Files touched this session**: `tools/sjis_string_scan.py` (new), `tools/README.md` (new section documenting
it), `notes/diode-matrix.md` (this section, Open Question 6 addendum below), `notes/diode-matrix-history.md`
(12th-session narrative entry). No git commit made — left for the user's own review. No ARM/Thumb
disassembly gaps were hit this session (all code inspected was already disassembled by Ghidra), so nothing
was queued in `scratch/armthumb_fix_requests.txt`.

## Emergency Mode / Tuner (all-regions) — the shared 非常通信 screen (13th session)

**Ground truth from the user, pasted directly from the real Japanese manual** (non-negotiable — this
supersedes any structural guess in the 11th/12th-session entries above about "4630kHz" and "Emergency
Mode" possibly being separate menu items): `MENU > SET > Others > Emergency` (非常通信) is **one screen**
holding **two independent checkboxes** — `"4630kHz"` and `"Tuner"` (`"チューナー"`) — not two categories.
Flow for either: touch the checkbox → touch `OK` (dismisses a warning dialog) → touch
`"≪再起動してセット≫"` ("Restart to Set", a separate button) → **the radio actually reboots** → the mode is
now active. Un-checking both and repeating the same flow cancels it. The manual states outright: 4630kHz
mode **forcibly switches the operating mode to CW**; Tuner mode **expands the tuner's matching range so it
starts tuning even at SWR ≥ 3** (normally requires SWR ≤ 3) and, **specifically for the IC-7300, limits max
TX output to 50 W**. This directly matches — and firmware-confirms — the user's original domain-knowledge
claim from before this project started tracing either feature.

**New firmware string found this session, independently confirming the manual's "50 W" claim**: message ID
`0x5b` in the `0x2032c91c` (76-byte-stride) confirm-dialog table reads, in full: *"Expands max. matching
ratio for Emergencies. Output power is limited to max. 50W. Danger! Never get close to the antenna during
TX."* — assembled from 4 fragments at `0x2035f7dc`/`0x2035f8a0`/`0x2035f7b8`/`0x2035e6f8`. This is the
Tuner-mode warning dialog, sibling to the already-known message `0x5a` ("You can transmit on 4630 kHz for
Emergencies.", the 4630kHz warning dialog). Both dialogs sit in the same message-ID range as the
already-documented Partial Reset (`0x57`)/All Reset (`0x59`) confirms, right next to each other — real,
concrete evidence this is the same generic "Others" list-widget infrastructure the Reset thread already
mapped, just two more items in it.

**Real code chain traced, verified against ARM ground truth (Ghidra listing gap hit and fixed the
established way)**:
- Both warning dialogs are wired via `ui_show_message_dialog(0x5b, emergency_screen_warning_ok_callback, 0)`
  (`0x20041d38`) and `ui_show_message_dialog(0x5a, emergency_screen_warning_ok_callback, 0)` (`0x20041d4c`)
  — **the exact same confirm-callback for both**, confirmed twice independently via
  `arm-none-eabi-objdump` against `scratch/unpacked/142/body.bin` (Ghidra's own listing/decompile silently
  degrades `0x20041cfc`-`0x20041d68` to raw undefined bytes — a real ARM/Thumb-adjacent disassembly gap,
  queued in `scratch/armthumb_fix_requests.txt` for the user to apply). `emergency_screen_warning_ok_callback`
  (renamed from `FUN_20041cd0`) just sets a generic "confirmed" flag (`*(DAT_20042664+6)` = `*0x2039021e` = 1)
  — it does **not** itself distinguish which checkbox was confirmed; both items share this one OK-dismiss
  step.
- The actual bit-specific commit happens at the **separate** "restart to set" button tap, traced to
  `emergency_mode_restart_commit` (renamed from `FUN_2000de64`) — a peer, in the same generic "Others"
  OK-handler dispatch table (`0x2018b1a8`-ish literal-pool cluster) as the already-documented Partial Reset
  trigger (`FUN_2000de50`, unconditionally `FUN_2002b818(3)`). `emergency_mode_restart_commit`: guarded by
  `*DAT_2000e238 & 0x4000` (probably "Emergency screen is open"), reads a pending 0/1 value from
  `*(DAT_2000d23c+3)`, commits it via `*DAT_2000e24c` — confirmed to be the **exact same physical address**
  as `*DAT_2002b46c` (`0x2039021d`), the "4630kHz target" byte `system_mode_request_dispatch`'s already-
  documented `uVar11==4` branch reads — then calls `FUN_2002b818(4)`, which writes mode-request value `4`
  into `DAT_2002a158`/`DAT_2002b4fc` (the same "system mode request" variable Partial/All Reset use with
  values 3/5) and runs the same soft-restart machinery. **This confirms the predicted shape concretely, for
  the 4630kHz side**: menu OK/restart button → stages a pending value → requests system-mode-4 →
  `system_mode_request_dispatch`'s mode-4 branch (already documented, 12th session) commits it into the
  persistent status bits (`0x203de175` bit 3) and runs the full task-restart sequence.
- **`emergency_screen_checkbox_state_sync`** (renamed from `FUN_2002ae6c`) runs the *opposite* direction,
  guarded by the same `0x4000` bit under a different alias (`DAT_2002b4e0`): when the Emergency screen opens,
  it reads the LIVE persistent bits (`0x203de175`, bit 3=4630kHz/bit 2=Tuner) and copies them **into**
  `0x2039021d`/`0x2039021e` — i.e. it seeds the checkbox display from the currently-committed mode. This
  confirms those two staging bytes are UI scratch state, not themselves EEPROM-backed, and explains why they
  read as "always in sync" with the persistent bits outside of an active edit.

**Honest gaps — real negatives, not forced**:
- **No EEPROM write found anywhere in this specific commit chain.** `FUN_2002b818` → `FUN_20041dd8` (sets a
  notification/interrupt-guarded flag, not EEPROM) / `FUN_20017390` (clears an unrelated 11-slot pointer
  array) — neither calls `FUN_2001e510`/`FUN_2001e484`. The predicted "menu OK → EEPROM write" half of the
  task 2 hypothesis is **not confirmed** — genuinely not found this session, despite a real, concrete restart
  trigger being found.
- **Could not isolate a Tuner-specific sibling of `emergency_mode_restart_commit`** (something committing
  into `0x2039021e`/`*DAT_2002b470` the same way). Checked the two next candidates in the same OK-handler
  cluster (`FUN_2000de28`→`FUN_20030008`, unrelated feature entirely; `FUN_2000dea4`, mode-1 request, also
  unrelated) — neither fits. Not found; open for a future session.
- **Task 3, the "boot-time EEPROM populate" dead-end closure, is NOT closed.** Checked `notes/kernel-rtos.md`
  directly — contrary to this session's own task brief, it does **not** document an EEPROM-settings-load-at-
  boot mechanism (zero "eeprom" mentions in the file at all — a correction to the brief's assumption, not a
  finding). Checked `notes/eeprom-catalogue.md`'s one documented combined-settings loader
  (`FUN_2006cb84`, base `0x203b31e0`, ~0x1a80 bytes) — ruled out directly by address arithmetic
  (`0x203de174` is ~0x2af94 bytes past that struct's end, nowhere near it). Spot-checked two `PARAM`-tagged
  references to the `0x203de174` struct base (`FUN_200092f0`, `FUN_200278f0`) — neither is an EEPROM call.
  Did not have budget to sweep the remaining ~50 of 73 total `FUN_2001e510` call sites the EEPROM catalogue
  flags as unsampled, nor to read `cold_boot_hw_init` line-by-line for this specific struct. **Net: the
  12th session's "no writer besides system_mode_request_dispatch's own mode-4 branch" dead end for
  `DAT_2002b46c`/`DAT_2002b470` still stands** — what's new this session is a concrete, real UI-side *caller*
  of mode-4 (`emergency_mode_restart_commit`), not the EEPROM round-trip itself.
- **Diode/region gating: real, clean negative, extended.** Every newly-traced function this session
  (`emergency_screen_warning_ok_callback`, `emergency_mode_restart_commit`, `emergency_screen_checkbox_state_sync`,
  `FUN_2002b818`, `FUN_20041dd8`, `FUN_20017390`, `FUN_20042f3c`, `FUN_20041f20`) — zero references to any
  diode-scan-value alias (`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`) or to `region_code`.
  Confirms this whole chain is region-independent code, consistent with (not proof of) the user's claim that
  Tuner-mode is all-regions. **Did not find a conditional-visibility check hiding the "4630kHz" checkbox for
  non-JP regions specifically** — checked the one plausible "is this item enabled" gate reachable from the
  generic renderer (`FUN_20041f20`, called for "type 2" items only) — it tests unrelated item codes
  (`0x5d`/`0x5e`/`0x5f`/`0x61`/`0x129`-`0x138`) against a **different** struct (base `0x203de4cc`, not
  `0x203de174`), and the checkboxes render as "type 1" items in `FUN_20042f3c`'s loop anyway, which never
  calls this gate at all — so it's very likely the wrong function regardless. The predicted
  region-conditional-visibility check for 4630kHz specifically remains **unconfirmed, not found**, not
  disconfirmed either.
- **D408/D411/D414/D417/D420**: none of this session's newly-traced functions reference any diode bit
  at all (not just these five) — same real negative shape as every other session, extended to this new
  chain, no new information either way.
- **Orange "E" badge rendering**: not investigated this session — genuinely no time spent, not a negative
  result.
- **CW-mode-force / SWR≥3 threshold**: not conclusively found. One real, new, partial lead: `FUN_200132c4`
  (`if ((*(byte*)(DAT_200134e0+1) & 8) != 0 && param_1 == DAT_200134f4) return 0`, called from
  `FUN_200132f0`, a "is candidate operating-mode value selectable" gate) is a genuine consumer of bit 3
  (4630kHz) of the same `0x203de175` status byte, beyond what any prior session found — but this session
  could not confirm its semantics actually amount to "force CW" (the excluded value's static RAM content,
  `0x46a5f0`, doesn't read as a small mode-enum constant, so either it's populated dynamically at runtime or
  this reading of the gate's direction is incomplete). Recorded as a real lead, not a confirmed closure. No
  SWR~3.0 threshold constant was searched for at all this session.

**Net assessment**: this session upgrades the 4630kHz/Tuner Emergency-Mode chain from "named feature +
disconnected status-bar indicator" (11th/12th sessions) to a real, traced, end-to-end UI action chain for
at least the 4630kHz side (checkbox → warning dialog → restart-to-set button → system-mode-4 request →
already-documented persistent-bit commit + restart), with a firmware-string-level confirmation of the
manual's 50 W claim as a bonus. The EEPROM-persistence half of the mechanism and the Tuner-specific mirror
of the restart-commit function remain genuinely open — flagged honestly rather than forced to fit the
predicted shape.

**Correction, 14th session — the "EEPROM-persistence gap" above doesn't need closing after all.** The
user (who has used this exact feature on real hardware) said the "restart" does not actually power-cycle
the radio — it only appears to. Traced this directly (see the 14th-session section below): the "restart"
never calls `cold_boot_hw_init` or either of this firmware's two hardware-watchdog-reset primitives. It's
pure software task-teardown/reinit within the same continuously-running process. **There is no EEPROM
round-trip to find, because the persistent status bits (`0x203de175`) are never at risk in the first
place** — RAM is simply never cleared or reloaded across this "restart." Treat the "no EEPROM write found"
bullet above as resolved (a real closure), not an open gap.

## 14th session — the "restart" traced end to end: a real, confirmed soft/warm restart, not a hardware reset; a deeper structural search for the 4630kHz visibility gate comes up empty, but finds the real per-item records

Two sharp, concrete follow-ups from the user, both chased directly against the 13th session's remaining
gaps.

### 1. The restart is a genuine software-only soft restart — closed, not open

Traced `emergency_mode_restart_commit` → `FUN_2002b818(4)` → `system_mode_request_dispatch`'s mode-4
branch all the way down through the ~80 unconditional function calls in that function's tail (the "full
subsystem restart" its own 30th-session plate comment already described). **None of them call
`cold_boot_hw_init` (`0x2002afc0`), or either of this firmware's two documented hardware-watchdog-reset
primitives** (`FUN_20029ca4`/`FUN_20052bd0`, both fully decompiled and confirmed in
`notes/firmware-update.md`'s "system restart mechanism" section — the standard RZ/A1H `WRCSR`/`WTCNT`/
`WTCSR` unlock-and-arm sequence at `0xFCFE0000`).

Confirmed this structurally, not just by absence: `cold_boot_hw_init` has **exactly one caller** in the
entire image (`0x2002b1d8`), inside `cold_boot_mode_dispatch` (`0x2002b1c8`, previously `FUN_2002b1c8`) —
which itself has exactly one caller (`0x2002b554`, inside `FUN_2002b29c`, the real top-level cold-
boot/power-state entry dispatcher, itself only reachable via message-dispatch per its own existing plate
comment, i.e. genuinely once per real hardware boot). `cold_boot_mode_dispatch`'s own body is: call
`cold_boot_hw_init()` once, then loop `while (system_mode_request_dispatch(), ...)` forever, picking an
idle-loop variant each iteration from `DAT_2002a4a4`. **`system_mode_request_dispatch` runs entirely inside
this same loop, on every iteration, for every request value including 4 — it never causes the loop (or the
function containing it) to exit or restart.** `FUN_20029ca4` (the function that does hold a real watchdog-
arm sequence) is reached only as `FUN_2002b29c`'s *other* branch, a sibling alternative to
`cold_boot_mode_dispatch`, not something `system_mode_request_dispatch` or any of its callees ever invoke.

**This is a clean, direct, positive confirmation of the user's own hardware observation**: entering
Emergency Mode does not power-cycle the radio, and does not even trigger a CPU/watchdog reset of any kind —
it's pure software task-teardown-and-reinit (task re-activation, SCIF0/SCIF1 reopen, UI/display re-init)
within the exact same continuously-running process image. RAM — including the `0x203de174` struct holding
the persistent status bits — is never cleared or reloaded, so of course it survives; there was never
anything to persist across in the first place. Added a plate-comment addendum on
`system_mode_request_dispatch` documenting this with full addresses.

### 2. The 4630kHz visibility gate — real, deeper structural progress, but genuinely not found

Confirmed the basic premise first: this project's `scratch/unpacked/*/body.bin` directories are all
per-*version* (`111`-`142`), not per-region — one firmware image serves every region, region behavior
selected entirely by the diode matrix at runtime. So if the 4630kHz checkbox is hidden for non-JP builds,
it has to be a runtime gate somewhere in this one image, not a compile-time omission.

**Found the real, concrete list-item records for "4630kHz" and "Tuner"** — a genuinely new, deeper
structural find than the 13th session had (which only reached the two items' *warning-dialog* wiring, not
their list-entry records). They sit in a previously-undocumented **20-byte-stride list-widget table**
starting somewhere before `0x2018ec00` and continuing past `0x2018ee20` (base/driving code not
found — see below), record shape confirmed empirically against two independent, verified anchors
(`all_reset_button_handler` and the two new handlers below, all landing exactly at each record's
offset+8): `{name_EN(4), name_JP(4), tap_handler(4), secondary(4, always 0 in every record sampled),
flags(4)}`.

- **"4630kHz"** row: record at `0x2018edb8` — `name_EN`/`name_JP` both `0x20359ae0` ("4630kHz", a
  language-neutral string used for both fields), `tap_handler` = `0x20041cfc` (renamed
  `emergency_4630khz_item_tap_handler`), `secondary` = `0`, `flags` = `0x1071e`.
- **"Tuner"** row: record at `0x2018edcc` — `name_EN` = `0x20359a3c` ("Tuner"), `name_JP` = `0x2035997c`
  (Shift-JIS, presumably "チューナー"), `tap_handler` = `0x20041d54` (renamed
  `emergency_tuner_item_tap_handler`), `secondary` = `0`, `flags` = `0x10709`.
- For comparison, the already-known `all_reset_button_handler` row sits immediately before these two
  (record at `0x2018eda4`, `flags` = `0x1071e` — same low bits as the 4630kHz row) and a `partial_reset`-
  adjacent row before that (`flags` = `0x10700`, matching several other plain, non-confirm-dialog rows
  sampled). The `flags` field's low byte varies per row (`0x00`/`0x1e`/`0x09`/`0x16` seen) but is a small
  **static, compiled-in integer**, not a pointer — ruled out as a direct region/diode bitmask or as an item
  code for the already-known `is_feature_enabled_for_region` gatekeeper (its item-code range starts at
  `0x24`; codes `0x09`/`0x1e`/`0x16` all fall below that and would hit its unconditional `return 0` path if
  fed in, which can't be right for items that are visible at all — ruled out directly, not just assumed).
- `emergency_4630khz_item_tap_handler` (`0x20041cfc`) is still inside the ARM/Thumb disassembly gap this
  project already queued a fix for last session (`0x20041cfc`, 108 bytes) — confirmed again via the same
  `objdump` ground truth: checks Tuner's own checked-state (`*0x2039021e`) first (an early "uncheck and
  refresh" path), then a selector byte at `0x20390211` to decide between warning dialogs `0x5b`/`0x5a`.
  `emergency_tuner_item_tap_handler` (`0x20041d54`) is a trivial 2-instruction stub —
  `mov r0,#4; b FUN_2002b818` — unconditionally requesting the same system-mode-4 restart, no dialog call
  visible directly from this address (its dialog-showing, if any, must happen through a different path not
  traced this session — flagged honestly rather than assumed).

**Checked directly for a diode/region-code test — real, thorough negative**:
- Both tap-handler bodies (verified via the same `objdump` ground truth used to confirm them) —
  zero references to any diode-scan-value alias or `region_code`.
- The record's own `secondary` field (the position structurally analogous to `notes/ui-menu.md`'s
  `+0x14` "am I available" callback for the *other*, already-documented 72-byte QUICK MENU widget) is
  `0` (null) for every record sampled, including both checkbox rows — no per-item availability callback
  is populated here at all, for any of the ~8 rows checked.
- `references_to` on the `flags` field's own address, for both the 4630kHz and Tuner records
  (`0x2018edc8`/`0x2018eddc`) and on the 4630kHz name field (`0x2018edb8`) — **zero references** in every
  case. No code anywhere reads these fields by a resolvable literal address — the same
  "computed-table-access wall" this project has hit repeatedly for other flat tables (the 216-item table,
  the 326-item defaults table, etc.): the real walker/driver function for this list almost certainly
  computes `base + index*20 + offset` at runtime, which Ghidra's static analysis can't resolve back to
  individual field xrefs.
- Could not locate the table's own base pointer / driving "walker" function (the equivalent of
  `notes/ui-menu.md`'s `DAT_2004f728` for QUICK MENU) within the session budget — the table extends well
  beyond the ~20 records sampled in both directions, with no obvious header/sentinel record found nearby.
  Without the walker, there's no way to check whether *it* applies a region/diode-conditional item count
  or skip-list before ever reaching the generic renderer.

**Net for this question: still genuinely not found, despite a real, deeper, targeted search** — this
session went past the 13th session's "wrong struct, wrong item type" negative and reached the actual,
correct "4630kHz"/"Tuner" list records and their real tap-handlers, and still found no runtime
region/diode gate anywhere in what's reachable. D420 specifically remains completely unconfirmed by this
new chain, same as by every other chain this project has checked it against across 14 sessions now. Not
disconfirmed either — the table's own base/walker function is a concrete, named next step for a future
session (this table is real new territory, not yet in `notes/ui-menu.md`).

**Files touched this session**: `notes/diode-matrix.md` (this section, EEPROM-gap correction above),
`notes/diode-matrix-history.md` (14th-session narrative entry). Ghidra database: 2 new renames
(`emergency_4630khz_item_tap_handler`, `emergency_tuner_item_tap_handler`) + PRE comments on both, plus a
substantial addendum appended to `system_mode_request_dispatch`'s existing plate comment (original text
preserved, not overwritten). No new ARM/Thumb fix queued — the one gap hit (`0x20041cfc`) was already
queued last session and covers this session's findings too. No git commit made.

## 15th session — found the real per-item renderer for "4630kHz"/"Tuner" (`settings_list_item_kind_renderer`); confirms no visibility gate exists in this specific path either, the strongest negative yet

The user pointed at a specific address (`DAT_2018ed50`, 4 bytes before the table-record area the 14th
session mapped) and ran `references_to` on it themselves, finding exactly 2 hits — a genuinely productive,
concrete lead worth the full trace.

**Hit 1 (`0x20042498`, inside `FUN_20042458`) is real and important — the "kind"-based item renderer this
project didn't have before.** Renamed `FUN_20042458` → `settings_list_item_kind_renderer`. It's called
from `FUN_20042f3c` (the "up to 4 items" page renderer, already known) for type-3 items specifically:
`settings_list_item_kind_renderer(uVar5, uVar8)` where `uVar5` = page start index, `uVar8` = slot 0-3.
Resolves an absolute item index `uVar11` via `*(ushort*)(DAT_200426b0 + (uVar5+uVar8)*4 + 2)`, then reads a
"kind" byte via `*(byte*)(DAT_2004196c + uVar11*0x14 + 8)`. `DAT_2004196c` resolves to `0x2018ed48` this
build — **the exact same ROM table** the 13th/14th sessions already explored for the "Others" screen's
per-item name/tap-handler records (`all_reset_button_handler`, `emergency_4630khz_item_tap_handler`,
`emergency_tuner_item_tap_handler` — all independently confirmed via real `DATA` xrefs at their own table
positions, unaffected by anything below). This is a **second, independent field read** over the same
physical 20-byte-stride table, with its own base/offset convention (kind byte at `+8` from a base that's 4
bytes earlier than where the 14th session's name/handler numbering put record boundaries) — two different
consuming functions reading two different fields of the same records, not a contradiction, and a genuine
correction to the 14th session's structural model (which only had the name/handler fields, not this kind
byte).

**Directly confirmed, by reading the raw table bytes at the computed addresses**: kind byte for `uVar11==5`
(at `0x2018edb4`) = `0x1e`; kind byte for `uVar11==6` (at `0x2018edc8`) = `0x1e`. Both dispatch to the same
`case 0x1e` block (`LAB_200429fc`), which switches again on `uVar11` itself: `uVar11==5` sets
`*pbVar13 = 1` (item always considered available) and copies its checkbox state directly from
`*(DAT_20042664+5)` (`0x2039021d`, the already-known 4630kHz target byte); `uVar11==6` does the identical
thing from `*(DAT_20042664+6)` (`0x2039021e`, the Tuner target byte). **This nails down, for the first
time with full confidence, that item index 5 = "4630kHz" and item index 6 = "Tuner,"** and confirms —
directly, not by absence — that **this render path never gates on anything: `*pbVar13` is set to `1`
unconditionally for both items, with no diode, region_code, or any other test in between.**

**Traced `DAT_200426b8` (the 0x1c-stride "is this row available" array used by kind cases `0x16`/`0x18`/
`0x20`) per the user's specific request — real, clean negative, and structurally moot for our two items
anyway** (those cases are for different kind values, never reached by kind `0x1e`). Found and decompiled
all 8 real writers (`FUN_20023d74`, `FUN_20059754`, and 6 siblings in the `0x20059xxx`-`0x2005axxx`
cluster) — they mirror a *different*, unrelated `0x34`-byte source struct (`DAT_20058fb8`) into this 4-slot
cache, with a condition testing `*(DAT_20058fac+0xb)`/`*(DAT_20058f9c+6)` that looks like a generic
"shift/rotate a 4-slot recent-items list" mechanism for some other feature entirely — no diode or
region_code reference anywhere in the writers checked.

**Checked `FUN_2005ea60`/`FUN_2005eab0`/`FUN_2005e8ac`** (the sibling gating calls in cases `0x16`/`0x18`/
`0x20`, alongside the `DAT_200426b8` check) — all three test a single-char mode/status byte at
`*DAT_2005dfb0` against values like `'\0'`/`'\b'`(0x08)/`'K'`/`'R'`/`'S'` — an operating-mode or
hardware-compatibility check (plausibly CI-V/radio-state related given the character codes), confirmed
unrelated to any diode alias or `region_code`. Orthogonal, as the user suspected might be the case.

**Hit 2 (`0x2008a4d4`, inside `FUN_2008cff8`) checked and ruled out as a coincidental false lead**, per the
user's own explicit warning to check rather than assume. Decompiled the full ~10,000-byte function: a
completely unrelated CI-V/service-mode display-synchronization dispatcher (switches on a totally different
selector byte, `9`-`0xf` and `'\t'`/`'\n'`, all `FUN_2008xxxx`/`FUN_200acxxx`/`FUN_200adxxx` calls pushing
diffs to what looks like a front-panel/sub-display sync protocol) with no visible connection to the
settings-list table, its kind bytes, or the 4630kHz/Tuner items at all — the same "coincidental address
match in `references_to`, not a real xref" failure mode this project flagged for a different address in the
13th session.

**Net: the strongest negative yet, and a real structural gain.** This session found the actual, correct
per-item *render* dispatch for both checkboxes (not just their tap-handlers, found last session) and
confirmed it unconditionally shows both — no gate of any kind in this path. Combined with the 14th
session's finding that the tap-handlers themselves have no diode/region test either, **every reachable
piece of code that touches these two specific items (kind-render, tap-handler, checkbox-state read) has
now been checked and is clean.** If a real visibility gate exists at all, it must live one level further
up than anything reached so far: in whatever populates `DAT_200426b0` (the index-resolution array feeding
`uVar11`) or the page's item *count*/bounds for the specific `uVar5` that corresponds to this page — i.e.
still the same "table's own base/walker function" gap the 14th session already flagged, now narrowed
further (it would have to omit index 5 or 6 from the resolved list entirely, not merely disable them, since
disabling isn't wired up for kind `0x1e` at all).

**Files touched this session**: `notes/diode-matrix.md` (this section), `notes/diode-matrix-history.md`
(15th-session narrative entry). Ghidra database: 1 rename (`FUN_20042458` →
`settings_list_item_kind_renderer`) + 1 substantial plate comment. No ARM/Thumb fix newly queued — no new
disassembly gaps were hit this session (both `FUN_20042458` and `FUN_2008cff8` were already fully
disassembled/decompiled by Ghidra). No git commit made.

## 16th session — found the walker; D420 confirmed as a direct raw diode-bit gate on the "4630kHz" item, not a region-code test

Picked the 15th session's remaining thread back up: the last unreached piece was whatever populates
`DAT_200426b0` (the resolved index array `settings_list_item_kind_renderer` reads `uVar11` from) and/or the
page's item count/bounds. Found it, and it resolves the D420 question outright.

**Why 9 sessions of `references_to` sweeps missed this.** `DAT_200426b0`, `DAT_20042664`, `DAT_200426ac`,
and `DAT_20042658` are never write targets anywhere in the program *under those symbol names* — confirmed
directly, all-READ, 0 WRITE hits on all four. Not because no writer exists, but because these four are
compile-time-fixed pointers into a shared, reusable "current settings screen" singleton (never repointed;
only the pointed-to *contents* get rewritten per category switch), and the real writer's own private
literal-pool copies of the *same pointer values* — `DAT_2003ea44`, `DAT_2003ea48`, `DAT_2003ea64`,
`DAT_2003ea60`/`68`/`6c`/`70` — live roughly `0x4400` bytes away, in a different part of ROM, so Ghidra's
xref database never linked the two call sites together even though they read/write the exact same RAM.
Confirmed identical by direct memory read: `DAT_20042664` (`0x20390218`) == `DAT_2003ea48`;
`DAT_20042658` (`0x203de174`) == `DAT_2003ea44`; `DAT_200426b0` (`0x203da12e`) == `DAT_2003ea64`. Separately,
and worse: **the diode-bit consumer itself sits behind an address (`DAT_2003ea4c`) that *is* one of the
project's 5 already-tracked alias addresses, and Ghidra's own `references_to` on it still misses the read**
— directly re-verified this session: `references_to(0x2003ea4c)` returns only 4 hits
(`0x2003dc84`/`0x2003dce8`/`0x2003df3c`/`0x2003e23c`), and the real consumer at `0x2003e108` (whose decompile
plainly shows `*DAT_2003ea4c & 0x4000`) is not among them. A genuine gap in Ghidra's static xref database
for this particular load site — worth remembering for any future "no consumer found despite exhaustive
`references_to` sweep" negative in this file; the sweep is only as complete as Ghidra's own analysis.

**`settings_list_builder`** (renamed from `FUN_2003e5f0`, entry `0x2003e5f0` — Ghidra's own auto-detected
function boundary for this address is corrupted, implausibly running to `0x2005ea37` [~115 KB], almost
certainly a mis-merged jump-table region; treat any full-range decompile with suspicion, the analysis below
is from the real item-loop block, `~0x2003e690`-`0x2003e858`) is the long-sought walker. Body: clears the
152-slot (`0x98`) `DAT_2003ea64`/`DAT_200426b0` scratch array, then loops `item_index = 0..N-1` over the
*current category*'s raw item source (`DAT_2003ea70[category_id]`, a ROM registry of
`{u32 item_count; u32 quick_flags_table_ptr; u32 reserved}`, 12 bytes/entry, base `0x201993e0` — confirmed
directly by reading `DAT_2003ea70`'s own pointer value), calling `settings_item_visibility_filter(item_index)`
per item. An item that fails the filter is **never appended** — a real remove-from-list, not a disabled
flag — confirming the 15th session's structural prediction exactly. Items that pass get their raw
`{kind:u16, val:u16}` quick-flags record copied *verbatim* into the output array; `val` becomes the
`uVar11` catalog index `settings_list_item_kind_renderer` later uses against the `0x2018ed48` name/kind
table — i.e. **this confirms the gate operates on the exact same catalog indices sessions 13-15 already
pinned down** (5 = "4630kHz", 6 = "Tuner").

**`settings_item_visibility_filter`** (renamed from `FUN_2003e29c`, `0x2003e29c`) has a handful of
category-specific "hide item 0" special cases (categories `0x19`/`0x1a`/`0x1d`/`0x3d`/`0x3e`, all confirmed
operating-mode/hardware-state checks via `FUN_2005e714`/`FUN_2005e8ac`/`FUN_200588d0`/`FUN_2005eab0` —
unrelated to diode/region), but every category, including these, always falls through to one universal
per-item check: `settings_item_diode_region_gate(&quick_flags_table[item_index])`.

**`settings_item_diode_region_gate`** (renamed from `FUN_2003e108`, `0x2003e108`) — **this is the gate**.
Full decompile (directly re-verified, not taken on trust):

```c
undefined4 settings_item_diode_region_gate(char *param_1)
{
  ...
  if (cVar1 == '\x01') {           // kind 1: pure region-feature gating
      // val ∈ {0x21,0x42,0x4c,0x4d,0x4e,0x6a} → is_feature_enabled_for_region(code), excludes when enabled
      // val==0x21 inverted: excludes on a config byte at DAT_2003ea3c+0x22
  }
  else if (cVar1 == '\x02') {      // kind 2: val itself is the is_feature_enabled_for_region() code
      iVar3 = is_feature_enabled_for_region(*(undefined2 *)(param_1 + 2));
      if (iVar3 != 0) { uVar4 = 1; }
  }
  else if (cVar1 == '\x03') {
      if (*(short *)(param_1 + 2) == 5) {
          if ((*DAT_2003ea4c & 0x4000) == 0) { uVar4 = 1; }   // D420 absent → EXCLUDE
          else                                { uVar4 = 0; } // D420 present → include
      }
      else if (*(short *)(param_1 + 2) == 7) {
          // unrelated hardware/model nibble-compare between DAT_2003ea44+1 and DAT_2003ea48+5/+6
      }
  }
  return uVar4;      // 0/0xff = include, 1 = exclude
}
```

`DAT_2003ea4c` is one of this project's four confirmed diode-scan-value aliases (alongside
`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003c858`). **Bit `0x4000` = bit 14 = D420**, per this file's own
confirmed scan-bit layout table (row-middle, `16-col` = `16-2` = bit 14) — read using this project's
established "1 = diode present" convention throughout. So: **D420 absent (bit clear) → item excluded from
the built list entirely (never inserted — not merely disabled/grayed) → the "4630kHz" checkbox is not on
the Emergency screen at all. D420 present (bit set) → included, checkbox appears.** This is a direct raw
bit-14 test on the live diode-scan value — **not** a resolved `region_code` (`DAT_2003c800+2`) test, and
**not** an `is_feature_enabled_for_region()` call (that gatekeeper is used right next to it, for `kind`
1/2 items, in the very same function — so this isn't "the only kind of gate available here," it's a
deliberate different mechanism for this specific item). Directly answers the session's opening question:
**it's the diode, not the resolved region code.**

**Independently re-verified, this session, byte-for-byte** (not taken from the trace alone): `DAT_2003ea70`
resolves to `0x201993e0`; category `0x22`'s registry record, at `0x201993e0 + 0x22*0xc = 0x20199578`, reads
`item_count=3, table_ptr=0x20199160`; the quick-flags table at `0x20199160` reads
`03 00 05 00 | 03 00 06 00 | 03 00 07 00` — three real `{kind=3, val}` records, `val` = 5/6/7, matching the
decompile exactly (record 0 = the diode-gated one, `val=5`; record 1, `val=6`, matches no case in the gate
→ always included, consistent with the already-confirmed-clean "Tuner" item; record 2, `val=7`, hits the
separate hardware/model nibble-compare, an as-yet-unidentified third settings item in this same category —
open, minor, not investigated this session).

**One remaining inferential step, flagged honestly**: the link from registry category id `0x22` to the
*Emergency* screen specifically was not closed via a hard string/label xref (the 13th session's known
`0x18`-byte-stride "Emergency" category record at `0x20190248`, holding the `"EMERGENCY"`/`"Emergency"`
name-string pointers, doesn't itself store a numeric category id anywhere in its fields — directly
re-checked, all 6 fields are either `0x01010009`-shaped padding, string pointers, or the generic page
renderer `0x20042f3c`). The identification instead rests on **two independent, convergent, non-inferential
matches**: (1) `settings_list_builder(0)` — the exact function whose category-scoped item list this whole
chain traces — is called directly from `emergency_screen_warning_ok_callback` (`0x20041cd0`, the confirmed,
13th-session-verified OK-handler for *both* the 4630kHz and Tuner warning dialogs, messages `0x5a`/`0x5b`)
right after it sets the Tuner "confirmed" flag; (2) the category's own item shape — exactly 3 quick-flags
records, one diode-gated (`val=5`), one clean (`val=6`), one hardware-gated (`val=7`) — lines up with
`val=5`/`val=6` being the already-independently-confirmed catalog indices 5/6 = "4630kHz"/"Tuner" (nailed
down directly by the 15th session via the checkbox-state byte identity, not by anything in this session's
chain). Treat "category `0x22` = the Emergency screen" as very strongly evidenced but not closed by a
literal string xref — the one honest gap left in an otherwise fully-traced, byte-verified chain.

**Net assessment**: the 4630kHz visibility question is resolved. **D420 is confirmed** — status updated in
the living-reference table above from "❓ unconfirmed" to "✅ confirmed." It is a genuine, direct diode-bit
consumer (the first ever found for D420 across 16 sessions), reached through a completely different route
(the settings-list walker/filter machinery) than every prior session's search targets (tap-handlers, render
dispatch, checkbox-state reads, the name/kind catalog table itself) — all of which really were clean, as
those sessions concluded; the gate was simply one level further upstream, in the per-item *inclusion*
decision the walker makes before any of those other paths ever run.

**Files touched this session**: `notes/diode-matrix.md` (D420 living-reference row, the "No consumer
found" correction, Open Question 11 addendum, this section), `notes/diode-matrix-history.md` (16th-session
narrative entry). Ghidra database: 3 renames (`FUN_2003e5f0` → `settings_list_builder`, `FUN_2003e29c` →
`settings_item_visibility_filter`, `FUN_2003e108` → `settings_item_diode_region_gate`) + substantial plate
comments on all three plus an `EOL` comment at `0x20199160`, all independently re-verified this session by
direct decompile/memory reads rather than taken on the tracing subagent's word alone. No new ARM/Thumb fix
queued. No git commit made.

## 17th session — the 70 MHz "4m" band is purely `region_code`-driven, not gated by D417 (or any diode bit); real per-region TX band tables pulled and independently byte-verified

The user asked the natural next question after D420: D417 is populated only on `EUR`/`ITR`/`ESP`
(`[#03][#05][#06]` per the parts list — correcting a stale error in this file's own living-reference table,
which had misread `#06` as `KOR`; `#06` = ESP per this file's own version-number table), exactly Icom's
official "HF/50/70 MHz" (70 MHz/4m unlocked) country group. Does D417 gate the 70 MHz band directly, the
way D420 gates the 4630kHz checkbox — or is 70 MHz access just a consequence of the already-resolved
`region_code` (from D404/407/410/413), no separate diode needed?

**Answer: it's `region_code` alone. D417 tests nowhere in this chain.**

`FUN_2003be94` (TX) and its RX twin `FUN_2003bd80` each select a per-`region_code` ROM band table by a
plain pointer-array index — `puVar8 = *(uint **)(DAT_2003c82c + param_1*4)` where `param_1` is
`region_code` (0-7) and `DAT_2003c82c` resolves to `0x20198a20` (renamed
`tx_band_table_ptrs_by_region_code`, confirmed directly by memory read: `DAT_2003c82c`'s stored value is
exactly `0x20198a20`). The function's other parameters (diode bits 0/5/8/9 — D401/D416/D402/D405) only
adjust segment merging/clamping of table rows already selected by `region_code`; none of them, and no other
code reachable from here, tests bit 13 (`0x2000`, D417) — confirmed by full decompile of `FUN_2003be94`
plus a targeted raw-listing sweep of the neighborhood, not by `references_to` alone (given this project's
own fresh discovery, same session before this one, that `references_to` can miss a real diode-bit read).

**Pulled and independently re-verified, byte-for-byte, all three 70MHz-relevant region tables** (read
directly from ROM, decoded by hand, not taken from any tool's summary):

| Region code | Table address | 160m | 80m | 40m | 6m | 4m (70 MHz) |
|---|---|---|---|---|---|---|
| 0 (and 1, identical table) | `0x20198ad0` | 1.8-2.0 | 3.5-4.0 | 7.0-7.3 | 50-54 | **none** |
| 2 | `0x20198b88` | 1.81-2.0 | 3.5-3.8 | 7.0-7.2 | 50-52 | **70.000-70.500** |
| 3 | `0x20198bec` | 1.83-2.0 | 3.5-3.8 | 7.0-7.2 | 50-52 | **70.000-70.500** |
| 4 | `0x20198c50` | 1.81-1.85 | 3.5-3.8 | 7.0-7.2 | 50-52 | **70.150-70.250** (narrower slice) |
| 5/6 | `0x20198cb4`/`0x20198d20` | — | channelized, more restrictive throughout | | | **none** |

(Full row list for regions 0/2/3/4 spans 160/80/60/40/30/20/17/15/12/10/6m before the 4m row and
`0xffffffff` sentinel; 60/30/20/17/15/12/10m rows are identical — `5.255-5.405`/`10.1-10.15`/`14.0-14.35`/
`18.068-18.168`/`21.0-21.45`/`24.89-24.99`/`28.0-29.7` — across regions 0/2/3/4, only 160m/80m/40m/6m/4m
vary.) **Exactly the 3 region codes with a 70 MHz row (2, 3, 4) — no more, no fewer — matching the exactly-3
70MHz-unlocked country group (`EUR`/`ITR`/`ESP`) from the parts list.** Region 4 additionally gets a
visibly different, narrower 70.150-70.250 MHz slice instead of the full 70.000-70.500 MHz regions 2/3 get —
a genuine three-way distinction between the 3 countries in this group, worth keeping in mind for whichever
region code eventually gets pinned to which country name.

**Correction to Open Question 1's derived mapping**: the arithmetic-only `EUR`→2/`ITR`→4/`ESP`→5 guess
(from the D404/407/410/413 bit-weight formula, never independently verified) looks wrong in light of this
table data — region 5's table is the heavily-restricted/channelized one (grouped with region 6), not a
CEPT-shaped 70MHz table, so `ESP` (part of the 70MHz-unlocked trio) is very unlikely to be region 5. The
real 70MHz-unlocked set is the region-code set `{2, 3, 4}` — `EUR`/`ITR`/`ESP` map onto those three in some
order, not onto `{2, 4, 5}` as previously guessed. Which of 2/3/4 is which country is still open (see Open
Question 1's update below).

**So: D417 is not the answer to "what enables 70 MHz."** `region_code` (itself fully determined by
D404/407/410/413, with no D417 involvement anywhere in its own computation — confirmed, D417/bit 13 has
never been part of the region-code formula) is sufficient on its own. The D417-population/70MHz-country
correlation is very likely **coincidental in the causal sense**: Icom populates D417 on the same 3
country-specific PCBs that happen to carry region codes 2/3/4, not because D417 itself drives any 70MHz
(or other) software behavior found so far. D417 itself remains genuinely unconfirmed — this session
narrows what it *isn't* (definitely not the 4m-band gate, checked thoroughly with real ROM data, not just
another `references_to` negative) without finding what it *is*.

**New leads for a future D417 session**, none of them tried yet:
- The raw-listing sweep for bit-13 tests this session ran was targeted at the `0x2003e0xx`-`0x2003ecxx`
  neighborhood (where D420's gate turned up) and the diode/region-code functions already on this file's
  "confirmed consumers" list — it did **not** cover the full ~110 KB of the corrupted
  `settings_list_builder` auto-detected function range (`0x2003e5f0`-`0x2005ea37`), which is real,
  unexplored territory that could still hide something.
- Given D417's country group is a *subset* of the 70MHz group's own logic (region codes 2/3/4 already
  handle 70 MHz on their own), a more promising direction than band-edges might be some other EUR/ITR/ESP-
  specific behavior *not* already fully explained by `region_code` alone — e.g. a CE-marking/compliance
  string, a duty-cycle or power-limit table, or a display/regulatory-label difference specific to this
  3-country group, distinct from anything region_code already covers.
- Live JTAG toggling of D417 (watch bit 13 directly) remains the most direct way to settle this if static
  analysis keeps coming up empty — the same fallback this file has already suggested for D408/D411/D414.

**Files touched this session**: `notes/diode-matrix.md` (this section, D417 living-reference row, Open
Question 1 correction), `notes/diode-matrix-history.md` (17th-session narrative entry). Ghidra database:
labels/comments added by the tracing subagent (`rx_band_table_ptrs_by_region_code`/
`tx_band_table_ptrs_by_region_code` at `0x20198a00`/`0x20198a20`, per-region table labels at
`0x20198ad0`/`0x20198b88`/`0x20198bec`/`0x20198c50`/`0x20198cb4`/`0x20198d20`, a plate comment on
`FUN_2003be94`), all independently re-verified this session by direct memory reads and hand-decoding of
the raw table bytes, not taken on the subagent's word alone. Committed (`81e2eb2`).

## 18th session — new `notes/band-plans.md` consolidated reference; resolves the region_code-to-country mapping (a years-old open question) and identifies region 5/6 as TPE/KOR

User asked for a single dedicated file gathering every region's band plan/channel list in one place, and
to see if region 5/6 (the "heavily channelized" tables the 17th session found but didn't fully decode)
could be identified. Both landed cleanly.

**Found the actual bug behind Open Questions 1/2's years-old "USA=0/EXP=9 out of range" mystery.** The
region_code formula (`8*D404+4*D407+2*D410+1*D413`) produces a raw 4-bit *index* (0-15), which then has to
be looked up in a real table to get `region_code` — `diode_region_code_lookup`'s own decompile shows this
plainly (`*(byte*)(DAT_2003c7fc + index)`). The prior "derived arithmetic hypothesis" in this file was
computing the raw index and calling *that* `region_code` directly, silently skipping the lookup step. Found
the real table this session: `DAT_2003c7fc` is itself a pointer variable (confirmed by direct memory read:
its stored value is `0x20198a40`, immediately after the TX band-table pointer array) — the actual lookup
table lives at **`0x20198a40`**, renamed `region_code_lookup_table`, confirmed by direct byte read:
`00 01 02 00 03 04 05 06 00 07 00 00 00 00 00 00`. Redone through the real lookup, cross-referencing each
of the 8 named service-manual variants' own D404/D407/D410/D413 population tags (already in this file's
parts-list table), **every variant resolves cleanly, no leftover wrinkle**:

| Variant | D404/D407/D410/D413 present | raw index | **region_code** |
|---|---|---|---|
| USA (#02) | none | 0 | **0** |
| JAP (#01) | none (no tag at all) | 0 | **0** (shares USA's table — Japan's real distinguishing features are D420/D423, not a unique region_code) |
| EUR (#03) | D410 | 2 | **2** |
| ITR (#05) | D407 | 4 | **3** |
| ESP (#06) | D407,D413 | 5 | **4** |
| TPE (#07) | D407,D410 | 6 | **5** |
| KOR (#08) | D407,D410,D413 | 7 | **6** |
| EXP (#12) | D404,D413 | 9 | **7** |

This is a clean, exhaustive, zero-ambiguity derivation (each variant's diode-presence tuple is unique
against the other 7), not a guess — and it directly resolves the 17th session's remaining "which of
{2,3,4} is which of {EUR,ITR,ESP}" sub-question too: `EUR`=2, `ITR`=3, `ESP`=4. **Only `region_code` 1 is
unclaimed** by any of the 8 documented variants — genuinely open (undocumented variant, or unused).

**Region 5 = TPE (Taiwan), region 6 = KOR (Korea) — same derivation, now with their full band tables
hand-decoded for the first time** (the 17th session had only structurally spot-checked these, via the
tracing subagent, not fully byte-verified). Read and decoded both directly:

- **Region 5 (TPE)**, table `0x20198cb4` (renamed `rxtx_band_table_region5_tpe_channelized`, same address
  serves both RX and TX per the 17th session's finding): 160m 1.800-1.900, 80m in two ~12.5kHz slices
  (3.500-3.5125 & 3.550-3.5625), 60m unchanged (5.255-5.405), 40m 7.000-7.100 (pre-D402-clamp), 30m trimmed
  to its top 20kHz (10.130-10.150), 20m/17m/15m/12m/10m unchanged, 6m in two ~12.5kHz slices
  (50.000-50.0125 & 50.110-50.1225), no 70MHz.
- **Region 6 (KOR)**, table `0x20198d20` (renamed `rxtx_band_table_region6_kor`): 160m trimmed to a 25kHz
  sliver (1.800-1.825), 80m in two segments (3.500-3.550 & 3.790-3.800), 60m unchanged, 40m 7.000-7.200
  (pre-clamp), then **30m/20m/17m/15m/12m/10m/6m all fully unchanged/unrestricted** — a meaningfully
  different, less-restrictive shape than region 5's, a real distinguishing fingerprint between the two.

**Confidence**: high on the diode-presence-intersection derivation itself; **not yet cross-checked**
against real, independently-documented Taiwanese/Korean national amateur band plans — flagged as the
natural next step in the new file rather than treated as fully closed.

**New file: `notes/band-plans.md`** — consolidates the 8-variant table, the region_code derivation above,
a single markdown table with every region's complete band-by-band frequencies (all 8 region tables, hand-
decoded and cross-checked this session and the 17th), the general-coverage RX table, and a summary of every
diode overlay that adjusts the raw tables into as-shipped reality (D401/D402/D405/D416/D419/D422's role,
cross-referenced from this file rather than re-derived). Also works out, from already-known facts, that
D419+D422 being **simultaneously present on every real unit** (both are "all versions, no tag" in the
parts list) means neither one's documented "continuous coverage" override ever fires on stock hardware —
very likely the mechanism behind the well-known "open TX" hardware mod (removing D422 to leave only D419).

**Files touched this session**: `notes/band-plans.md` (new), `notes/diode-matrix.md` (Open Questions 1/2
resolved, this section), `notes/diode-matrix-history.md` (18th-session entry). Ghidra database: 1 rename +
1 plate comment (`region_code_lookup_table`, `0x20198a40`) plus 5 more table labels
(`tx_band_table_region0_usa_jap`/`region1_unclaimed`/`region4_esp_narrow_70mhz`, `rxtx_band_table_
region5_tpe_channelized`/`region6_kor`, `tx_band_table_region7_exp`), all backed by direct memory reads
performed in this session, not taken from any subagent report. No new ARM/Thumb fix queued.

## 20th session — Japan's real band plan found baked into ROM, but D420/D423 don't gate it (and neither does anything else found)

Sharp follow-up: since JAP and USA both resolve to `region_code` 0 and share the literal same ROM table,
and Japan's real band plan is known to differ substantially (especially the fragmented 80m allocation),
does populating the JP-only diodes D420/D423 change the enforced band edges?

Delegated the trace to a subagent, then independently re-verified every material claim by direct
decompile/memory read (this project's standing practice for subagent findings this significant).

**Found a real, deliberately-authored JP-specific band table**, `tx_band_table_jp_narrow_region0_override`
(`0x20198940`) — located by searching ROM directly for JARL's published 80m segment edges as raw bytes, not
by tracing code first. 16 `{min,max}` Hz pairs: 160m split into two slivers (1.800-1.875 &
1.9075-1.9125), 80m split into 6 narrow segments (3.500-3.580, 3.599-3.612, 3.662-3.687, 3.702-3.716,
3.745-3.770, 3.791-3.805), no 60m entry at all, 40m capped at 7.0-7.2 (vs. region0's 7.0-7.3), everything
30m-and-up byte-identical to region0. Cross-checked against JARL's own published band plan: 4 of 5 checked
80m edges match exactly; the fifth (3.662 here vs. JARL's current 3.680) differs only on the low edge,
possibly reflecting an older JARL revision. This is unambiguous, deliberate JP regulatory data — re-verified
directly by reading the raw ROM bytes and hand-decoding them myself, not taken from the subagent's summary.

**But traced its wiring and found no D420/D423 test anywhere.** `FUN_2003c20c` (the function that loads this
table) branches purely on `is_region_code_zero()` — confirmed by direct re-decompile. `FUN_2003c0ec` (the
function that builds the actual "live" TX/RX tables everything else is presumed to consult,
`DAT_2003c83c`/`DAT_2003c838`) uses only `region_code` plus D401/D402/D405/D416 — also re-decompiled
directly, no D420 (`0x4000`)/D423 (`0x8000`) test anywhere. The JP table gets copied not into the live
table but into a separate scratch buffer (`DAT_2003c840`) whenever `region_code==0` — for USA and JAP
alike, since nothing distinguishes them at this point. A whole-ROM raw hex search for that buffer's own
address (not just `references_to`, given this project's prior experience with real reads that xrefs miss)
found only 2 hits: the buffer's own storage slot, and a self-consistency check
(`FUN_2003c27c`/`FUN_2003c320`) that just re-validates and reloads the buffer if it looks internally
inconsistent — not an enforcement path. **No real-time TX-permission consumer of this buffer was found.**

**Net answer**: no — as far as every function reachable in this trace goes, populating D420/D423 on a
`region_code=0` board does not change the enforced TX/RX band tables. Japan's correct band plan is
genuinely present and gets loaded into RAM under the right condition, but this session could not find where
(or whether) it reaches the actual go/no-go transmit decision. Flagged as a real, honest open gap rather
than either overclaiming resolution or dismissing the JP table as unused — full detail, the exact table
contents, and concrete next steps in the new dedicated section of `notes/band-plans.md`.

**Files touched this session**: `notes/band-plans.md` (new section, D420/D423 overlay-table rows updated),
`notes/diode-matrix.md` (this section), `notes/diode-matrix-history.md` (20th-session entry). Also fixed a
self-inflicted slip caught while re-reading the file: the 18th-session edit had accidentally dropped the
`## Open questions` header separating it from the numbered list below — restored. Ghidra database: 1 rename
+ 1 plate comment (`tx_band_table_jp_narrow_region0_override`, `0x20198940`) plus a plate comment on
`FUN_2003c20c`, all independently re-verified this session by direct decompile/memory reads, not taken from
the subagent's report alone. No new ARM/Thumb fix queued.

## 21st session — found the missing link: real, broad enforcement runs through one master classifier; a real feature (Band Edge Beep) can consult the JP table

Direct continuation of the 20th session, all traced firsthand this time (no subagent). The user's framing
was exactly right: not finding a real consumer meant not yet understanding the process, so kept pulling on
the thread.

**Traced `cold_boot_hw_init` (`0x2002afc0`) itself and found the real boot-time entry point**: it calls
`FUN_2003c530()` — the master "rescan the diode matrix and rebuild everything" routine (already partially
known from session 9's D406/D409 work, now placed precisely in the boot sequence). Its body, read directly
from the listing: `scan_diode_matrix_p5()` (fresh GPIO read) → `sync_diode_matrix_to_eeprom()` →
`FUN_2003c0ec()` (builds the live TX/RX tables) → `FUN_2003c4dc()` → the D406/D409 classification byte →
`FUN_2003c27c()` (the self-check from the 20th session) → `FUN_2003c174()`. One genuine subtlety worth
flagging: `FUN_2003c27c` is called with the diode value captured *before* this boot's fresh scan (`r5`,
read at `0x2003c540`, prior to the `bl 0x2003bb88` scan call at `0x2003c548` — confirmed from the raw
listing, not just the decompile), not the freshly-scanned value — a "did the config change since
[whatever set that prior value]" shape, not yet fully explained, but doesn't affect the core finding below.

**The real missing link: `classify_frequency_to_band`** (renamed from `FUN_20013218`, `0x20013218`) — a
single function called from 21 sites across the entire firmware (found via `references_to`): the
user-band-edge setter (`FUN_2000e448`), a general "is this frequency/range valid" checker
(`FUN_20040508`), the diode-matrix self-checks, and many more. Its default mode (`param_2==0`, used by
every caller checked) delegates to `FUN_20013154(freq, DAT_200134ec)`, and `DAT_200134ec` — confirmed by
direct memory read — holds `0x203d9ff4`, **the exact live TX-table buffer `FUN_2003c0ec` builds from
`region_code`+D401/402/405/416**. This is the piece that was missing from the 20th session's trace:
`region_code` isn't a dead end feeding only a display feature — it's the actual basis for "is this
frequency in a valid band" used throughout the firmware, confirmed by a direct chain from the diode scan
to this one classifier.

**A second mode of the same function reaches the JP table.** `classify_frequency_to_band`'s other branch
(`param_2!=0`) walks `DAT_200134e8` directly — confirmed to hold `0x203de24c`, `DAT_2003c840`'s target
(the JP-narrow-table scratch buffer from the 20th session). Found its one real caller:
`band_edge_beep_check_and_fire` (renamed from `FUN_20017830`, called with a hardcoded `param_2=1`),
itself invoked from a per-tuning-tick VFO-frequency-change handler (`FUN_20017a78`). Traced its output:
when the classification changes between two successive calls, it fires `FUN_2000a17c(6)`/`FUN_2000a17c(7)`
— confirmed by decompile to be a beep-pattern player. Two real "Band Edge" strings exist in ROM
(`0x2035a6b1`/`0x2035cca8`) confirming this is Icom's actual **"Band Edge Beep"** menu feature, not a
guessed label.

**Still open**: `band_edge_beep_check_and_fire` only selects the JP-buffer mode when a flag byte at
`*(0x203de4cc + 0x22)` exceeds 1. Could not find who writes that flag this session — `0x203de4cc` turned
out to have over 50 separate literal-pool copies scattered through the firmware (the widest fan-out this
project has hit for a single base pointer), too many to check exhaustively by hand in the time available.
So it's now confirmed that Band Edge Beep *can* read the JP table, but not yet confirmed *whether* it does
so tied to `region_code`/D420/D423, or as a generic user-selectable beep mode unrelated to hardware
variant. Full write-up, including the exact next steps (search for the flag's writer, or find the "Band
Edge Beep" settings-item record and trace its handler), in `notes/band-plans.md`.

**Net assessment**: substantially deeper understanding than the 20th session's negative. The diode/
region_code mechanism is now confirmed to drive real, broad enforcement (not just table construction with
no visible consumer), and the JP table is now confirmed reachable by at least one real, named feature —
closing most, but not quite all, of the gap the user flagged.

**Files touched this session**: `notes/band-plans.md` (new 21st-session subsection), `notes/diode-matrix.md`
(this section). Ghidra database: 2 renames (`classify_frequency_to_band`, `band_edge_beep_check_and_fire`)
+ 1 substantial plate comment on `classify_frequency_to_band`, all from direct decompile/memory reads
performed live this session. No new ARM/Thumb fix queued.

## 22nd session — closed: item `0x22` is "Band Edge Beep," forced to JP-narrow-table mode on region_code==0 (USA and JAP alike)

Direct continuation, same day. Found the flag's writer by asking a sharper question than "who writes this
address" — "Band Edge Beep" is a real settings item, so it must have a record in the already-documented
326-item factory-reset table (`0x20190ecc`, 64-byte stride — this file's own 10th-session section had
already found that item `0x22`'s default is forced to `3` when `region_code==0`, without ever identifying
which item `0x22` was). Searched ROM for the full string `"Band Edge Beep"` and got exactly one hit, at the
confirmed name-field offset (`+0x28`) of the record at `0x2019174c` — `(0x2019174c - 0x20190ecc)/0x40 = 34
= 0x22`. It's the same item.

Read the record directly: offset `+0x00` (live-value pointer) = `0x203de4ee`, **exactly**
`band_edge_beep_check_and_fire`'s `DAT_200183b8+0x22` flag address from the 21st session. Offset `+0x3c`
(option table, `0x2019074c`) gives the 4 real mode names: `"OFF"`, `"ON (Default)"`, `"ON (User)"`,
`"ON (User) & TX Limit"`. Re-decompiled `reset_apply_item_default` (`0x2003dcc0`) and confirmed the exact
line: `if (item_code == 0x22) { *(byte*)puVar3 = 3; return; }`, inside the `is_region_code_zero()` branch,
`puVar3` read straight from this record's own live-value field.

**Fully closed, no inference left**: factory reset forces Band Edge Beep to mode `3`
("ON (User) & TX Limit") whenever `region_code==0`. Mode `3>1` makes `band_edge_beep_check_and_fire`
classify against `DAT_2003c840` — the buffer holding `tx_band_table_jp_narrow_region0_override` precisely
when `region_code==0`. **Both the beep-mode default and the JP-table load key off the exact same
`region_code==0` test — the bucket both USA and JAP land in.** So by factory default, Band Edge Beep beeps
according to Japan's real narrow band segments on `region_code=0` hardware regardless of whether it's a
USA or JAP unit — a real, confirmed, slightly surprising consequence, not a guess. As with every other step
in this whole investigation, **D420/D423 play no role anywhere in this chain** — USA and JAP get identical
treatment. (User-changeable via the normal settings UI, not a permanent hard-code.)

This closes the JP-band-table mystery this thread opened two sessions ago. Full write-up in
`notes/band-plans.md`'s 22nd-session subsection.

**Files touched this session**: `notes/band-plans.md` (22nd-session subsection), `notes/diode-matrix.md`
(this section). Ghidra database: 1 label (`band_edge_beep_item_record`, `0x2019174c`) + 1 plate comment,
from direct decompile/memory reads performed live this session. No new ARM/Thumb fix queued.


## Archived open-question narrative from diode-matrix.md on 2026-09-24

## Open questions

1. ~~Country/market name correlation to internal region codes 1-7~~ —
   **resolved, 18th session.** The old "derived arithmetic mapping" bug
   was computing the raw pre-lookup 4-bit index (0-15) and calling it
   `region_code` directly, skipping `region_code_lookup_table`
   (`0x20198a40`, confirmed by direct memory read: bytes
   `00 01 02 00 03 04 05 06 00 07 00 00 00 00 00 00`) — that's why it
   produced out-of-range values (`USA`=0 valid but `EXP`=9 invalid).
   Redone correctly (cross-referencing each of the 8 named variants' own
   D404/D407/D410/D413 population tags through the real lookup table),
   **every one of the 8 documented variants resolves cleanly to a valid
   region_code 0-7**: `USA`/`JAP`→0 (they share a table — Japan's real
   distinguishing features are the separate D420/D423 diodes, not a
   unique region_code), `EUR`→2, `ITR`→3, `ESP`→4, `TPE`→5, `KOR`→6,
   `EXP`→7. This also resolves the 17th session's "which of {2,3,4} is
   which of {EUR,ITR,ESP}" sub-question directionally (`EUR`=2, `ITR`=3,
   `ESP`=4) via the same clean diode-intersection method. **19th
   session: externally confirmed via web search against real published
   national band plans** — Spain's real 70MHz allocation is exactly
   `70.150-70.250 MHz` (exact match to region 4), Italy's real 160m
   allocation starts at exactly `1.830 MHz` (exact match to region 3,
   and the *only* difference between region 2 and region 3's tables —
   so `EUR`=2/`ITR`=3 is no longer just a clean derivation, it's
   independently verified), and Korea's real band plan matches region
   6 exactly on both 160m (`1.800-1.825 MHz`) and 80m (`3.500-3.550
   MHz`). Only `TPE`=5 still rests on the diode-derivation alone — no
   citable Taiwanese national allocation table found to check it
   against. `region_code` 1 remains unclaimed by any of the 8 documented
   variants (no diode combination among them produces it) — still open,
   see Open Question 2. Full derivation, every region's complete band
   table, and the external verification with sources:
   `notes/band-plans.md` (new consolidated reference file, 18th
   session).
2. ~~Icom's public "Version #" numbering goes at least to 12, but the
   internal 4-bit region code only reaches 7~~ — **mostly resolved, 18th
   session**, once Open Question 1's lookup-table bug is fixed: it's not
   that 9 of 16 combinations are "invalid," it's that the lookup table
   deliberately maps every combination not used by a real named variant
   to region_code 0 (the same shared default USA/JAP already use) — by
   design, not a gap. The one genuine remaining gap is `region_code` 1,
   unclaimed by any of the 8 documented variants — either an undocumented
   9th variant exists (Icom's numbering has gaps at `#04`/`#09`/`#10`/
   `#11`) or region_code 1 is simply defined but unused in practice.
3. ~~What `DAT_2003c85c` (diode 416's second lookup, indexed by
   `DAT_2003c800+2`) actually drives~~ — **resolved, 9th session.**
   `DAT_2003c800+2` is confirmed to be the region_code byte (written by
   `FUN_2003c0ec` via `diode_region_code_lookup`), same 0-7-valid-range
   value used everywhere else in this file. `DAT_2003c85c`'s lookup
   feeds `FUN_2000a5f0(10)`, one branch of a generic ~10/11-item
   menu-cycle "is item N enabled" gate (called from `FUN_2000a6d8`,
   `FUN_2000ba0c`, `FUN_20032f8c`, and 2 more sites — shape matches a
   settings/mode cycling selector, exact feature not pinned down). But
   since the table's only non-zero entries are at indices 13 and 15, and
   region_code never exceeds 7, **this D416-gated path can never fire on
   any real diode combination** — a real consumer, but dead in practice.
4. ~~Where diode 403's raw bit value (`FUN_2003c5c4`'s return) actually
   gets used~~ — **resolved, 9th session.** Its only caller,
   `get_type1_type2_designation` (`0x200134b4`), itself has exactly 3
   callers (`FUN_2000b98c`/`0x2000b9d0`, `FUN_200189e8`/`0x20017db8`,
   `FUN_20065dec`/`0x20065d74`), all decompiled: every one uses the
   `'1'`/`'2'` return purely as the 49-vs-50-tone CTCSS-cycle bound
   passed into the same generic "select item N with wraparound" helpers
   (`FUN_20017c50`/`FUN_20006398`) used elsewhere in the firmware. No
   other distinct consumer exists — D403 doesn't reach band/TX logic
   through this path, full stop.
5. ~~What the `FUN_2003c530` bit-17/18 (D406/D409) classification byte
   (mirrored to `*DAT_2003c858 + 0x29`) is read by~~ — **resolved, 9th
   session.** `*DAT_2003c858` resolves to `0x203def00`, the same live
   "DSP shadow config" struct `dsp_param_table_rebuild_from_settings`
   (`0x200b232c`) already reads from for RTTY/DSP settings (see
   `notes/kernel-rtos-history.md`'s RTTY thread). That function reads
   struct offset `+0x29` (= `0x203def29`, exactly the byte
   `FUN_2003c530` writes), shifts it `<<6`, and ORs it into DSP
   command-table word index 3 (tagged opcode `0x22` via
   `CONCAT13(0x22,...)`) alongside 3 other 2-bit fields from struct
   offsets `+0x2a6`/`+0x2a7`/`+0x2a8`. That word is pushed live to the
   DSP chip over SCIF5 by `dsp_param_sync_tick()` every tick — i.e.
   D406/D409's classification is a real, continuously-synced DSP
   configuration input, not merely local UI/CPU-side state. The other 3
   packed 2-bit fields' own meanings weren't traced (out of scope for
   this question).
6. Which of the ~40+ numeric item codes (`0x24`-`0xf6`) in
   `FUN_2003df34`'s gatekeeper corresponds to which actual named
   feature/menu item, and specifically which item code means Japan's
   "Emergency Mode" (D423's leading hypothesis). Would need the "Set
   Mode" menu string table cross-reference (`~0x2032f000`-`0x20360000`,
   see [[firmware-update]]). **Still open, 9th session** — the real name
   pool is now known to sit at `~0x2035a000`-`0x2035f000` (see
   `notes/kernel-rtos-history.md`'s RTTY thread and `notes/ui-menu.md`),
   but a fresh spot-check this session (`references_to` on two sample
   name strings, `"RTTY Decode USOS"`/`"RTTY Mark Frequency"`) found zero
   static references to either, same "computed-table-access wall" the
   RTTY thread already hit — no static link from the name pool to the
   216-item value table or to `FUN_2003df34`'s item codes found. Not
   exhaustively re-attempted this session beyond that spot-check.
   **New lead, 10th session**: the *326-item* defaults table `FUN_2003dcc0`
   uses for factory reset (`0x20190ecc`, see "Factory reset" section
   above — a different table from the 216-item one referenced here) has,
   at least for item 0, string-pointer fields (`+0x28`/`+0x2c`/`+0x34`/
   `+0x38`) landing directly in the same `0x2035a000`-`0x2035f000` name
   pool. Not confirmed as the missing link (not chased past item 0's
   record this session), but a genuinely new, concrete candidate worth a
   fresh look before assuming another "computed-table-access wall."
   **11th session**: chased this lead further — item `0x73`'s own name
   string (the concrete D423 consumer) resolved cleanly to `"Display
   Language"`, confirming the link is real and readable this way. But
   this closes off, rather than confirms, the "which item code is
   Emergency Mode" question: `0x73` isn't it. Checked `0x22`/`0x32`/
   `0x71`/`0x79`/`0x94`/`0xe5` the same way — none of their name-string
   fields read "Emergency" or anything 4630/tuner-shaped either (`0x94`/
   `0xe5` have no name string at all, just word-typed values). Separately,
   and probably more importantly: found the real "Emergency Communication
   Mode" feature directly as firmware strings (see the new "4630 kHz
   Emergency Communication Mode" section above) — Japan's Emergency Mode
   is now a **firmware-confirmed real feature**, just still not tied to
   any specific item code in either the 216-item or 326-item table. The
   answer to this open question may simply be "it isn't gated through
   either of these two tables at all" — the status-indicator code found
   this session (`FUN_2009060c`) looks like a separate UI-status
   mechanism, not a menu-item gate.
   **12th session**: confirmed `FUN_2009060c`'s mechanism is real and traced it two functions further (see
   the new "12th session" section above) — still not tied to `region_code`/any diode alias, and still not
   tied to an item code in either the 216- or 326-item table; the trigger bottoms out in two read-only
   variables (`DAT_2002b46c`/`DAT_2002b470`) with no writer found anywhere in the image, the same class of
   dead end `notes/kernel-rtos-history.md` already hit for `DAT_2002a158`. Separately, a systematic
   whole-image Shift-JIS sweep (`tools/sjis_string_scan.py`) found that the big `0x2035a000`-`0x2035f000`
   name/message pool this question also concerns is **not** structured as per-item interleaved English/
   Japanese pairs the way the small `0x2032a000` indicator table is — it's either block-separated (a long
   run of all-English fields, then a separate long run of all-Japanese fields in the same relative order,
   confirmed for the dialog/error-message section) or pointer-table-paired (the `0x2032c91c` message table,
   confirmed for at least one record). Worth remembering for any future attempt to pair names in this pool
   by proximity — it will not work the way it does for `0x2032a000`. Also located the separate "Emergency"
   SET-menu-category's home record (a generic 24-byte-stride category table around `0x20190200`) but did not
   trace it to a gating condition — see the new section above.
   **13th session**: the user supplied the real manual text for this screen directly — it's **one shared
   screen** (`MENU > SET > Others > Emergency`, i.e. the same "Emergency" category record found last
   session) holding both the 4630kHz checkbox AND the all-regions Tuner checkbox, not two separate menus.
   Traced the full UI chain for the 4630kHz side end to end (warning dialog → restart-to-set button →
   system-mode-4 request → already-documented persistent-bit commit) — see the new "Emergency Mode / Tuner
   (all-regions)" section above for the complete writeup, renamed functions, and honest remaining gaps
   (no EEPROM write found, no Tuner-specific restart-commit sibling isolated, boot-time EEPROM-populate
   still not found). Diode/region gating remains a clean negative across every newly-traced function.
11. **New, 13th session.** `notes/kernel-rtos.md` does **not** actually document an EEPROM-settings-load-
    at-boot mechanism (zero mentions of "eeprom" in that file) — a correction to an assumption a task brief
    made this session, worth remembering before citing that file for EEPROM-boot claims again. The real
    EEPROM catalogue lives in `notes/eeprom-catalogue.md`, whose one documented combined-settings loader
    (`FUN_2006cb84`) does not cover the `0x203de174` struct region the Emergency-Mode status bits live in
    (ruled out by address arithmetic — see the section above). Where (or whether) `0x203de175` bits 2/3 are
    EEPROM-backed at all remains open.
7. `chunk5_tail.bin` (~1.6-1.7 MB, LZSS-compressed, likely a second
   processor's firmware image) and `base.dat`/font-resource blocks
   remain completely unchecked for diode consumers — low-probability
   locations, but not literally verified for D408/D411/D414/D417/D420.
8. ~~Why P5's direction/mode registers weren't found being set~~ —
   partially resolved, see "Exhausted searches" above; final answer
   needs JTAG (see [[hardware-debug-access]]).
9. **New, 10th session.** `FUN_2002a4c8`'s Partial/All-reset defaults
   pass calls `FUN_20045800()` (wipes all 11 User Band Edge slots)
   **unconditionally, for both reset types** — but the real manual says
   Partial reset preserves User Band Edge. Not reconciled: either
   something else restores/skips this specifically for Partial reset
   (not found), the call is gated on something upstream of what was
   traced, or the manual's wording and the firmware's real behavior
   simply don't match. Worth a fresh, targeted look.
10. **New, 10th session.** The hardware `CLEAR`+`V/M`-held-at-power-on
    forced-reset path the manual documents was not found. The three
    real boot-time button-combo checks in `cold_boot_hw_init`
    (`boot_check_mode1_combo`/`_mode5_combo`/`_challenge_response`) are
    all **service-mode entry** combos, not this one, and none of them
    touch the Partial/All-Reset request variable. Genuinely unfound,
    not just unconfirmed — a real target for a future session or JTAG.

All five remaining unresolved diodes (D408, D411, D414, D417, D420) are
good candidates for live JTAG verification (toggle the position, watch
what changes) rather than further static searching — the same
conclusion earlier sessions reached for D419/D422 before those turned
out to have real consumers, so none of this is necessarily final.

11. **New, 14th session.** Specifically tested D420 against a deeper, more direct target than any prior
    session: the actual "4630kHz"/"Tuner" list-item records in the "Others" screen's 20-byte-stride
    list-widget table (see the new 14th-session section above), including both real tap-handler functions
    and the records' own `secondary`/`flags` fields. Real, thorough negative, same as every prior D420
    check — no diode/region reference found anywhere reachable from this chain either. The table's own
    base pointer / driving walker function was not located this session (a concrete next step, not yet
    attempted the way `notes/ui-menu.md`'s `DAT_2004f728` was found for QUICK MENU) — until that's found,
    D420 can't be fully ruled out as a gate on the *list itself* (e.g. an item-count or skip-list the
    walker applies before the generic renderer ever sees these records), only on everything currently
    reachable from the records and handlers themselves.
    **15th session**: found and traced the real per-item *render* dispatch too (`settings_list_item_kind_renderer`,
    `0x20042458`, previously `FUN_20042458`) — confirmed item index 5 = "4630kHz", index 6 = "Tuner", both
    unconditionally rendered as available (`*pbVar13=1`, no gate) via a shared "kind `0x1e`" checkbox-render
    path. Also traced a candidate "is this row available" array (`DAT_200426b8`) found via a fresh
    `references_to` sweep the user ran directly — confirmed unrelated (feeds a different, unrelated 4-slot
    list-cache feature, and structurally inapplicable to kind `0x1e` items regardless of gating content).
    Every reachable piece of code touching these two specific items (kind-render, tap-handler, checkbox-state
    read) is now checked and clean of any diode/region test. The gate, if real, has to live in the still-
    unfound `DAT_200426b0`-populating walker function — narrower than before, but still not found.
    **16th session: RESOLVED.** Found the walker (`settings_list_builder`, `0x2003e5f0`) and its per-item
    filter (`settings_item_visibility_filter`, `0x2003e29c` → `settings_item_diode_region_gate`,
    `0x2003e108`). D420 (bit 14, `0x4000`) is tested directly there — see the new 16th-session section
    below for the full, verified chain. D420 is now ✅ confirmed, not just narrowed.

## 2026-12-31: the "User Band Edge" reset was the memo pads

Naming the main CPU functions showed that `0x20045800` clears the memo pads (its entries are counted against the setting "Memo Pad Quantity", and its button asks "Delete all memo pads?").
The three passages below were removed from `diode-matrix.md` because they took those entries for band edges:

`FUN_2003dcc0` also unconditionally calls `FUN_20045800()` — the exact same
"wipe all 11 User Band Edge slots to `0xFFFFFFFF`" function found independently via the User-Band-Edge
screen's own "Reset All Edges" button (see below) — for **both** Partial and All reset, which appears to
contradict the manual's claim that Partial reset preserves User Band Edge data; not resolved, flagged as an
open discrepancy.

**"Reset All Edges" (User Band Edge screen)** — a separate, smaller, fully self-contained reset function,
not diode-gated: the screen's own "Reset All Edges" button (`FUN_2003331c`) shows a `0x54` confirm dialog
whose callback (`FUN_20045e68`) calls `FUN_20045800()`, writing `0xFFFFFFFF` to each of the 11 user band-edge
slots and recomputing the "current" slot index. This is the same `FUN_20045800()` the bulk Partial/All Reset
path above also calls unconditionally.

9. **10th session.** `FUN_2002a4c8`'s Partial/All-reset defaults pass calls `FUN_20045800()` (wipes all 11
   User Band Edge slots) **unconditionally, for both reset types** — but the real manual says Partial reset
   preserves User Band Edge. Not reconciled: either something else restores/skips this specifically for
   Partial reset (not found), the call is gated on something upstream of what was traced, or the manual's
   wording and the firmware's real behavior simply don't match. Worth a fresh, targeted look.


## Replaced 2026-12-31: Partial and All Reset were swapped

The text below was in `diode-matrix.md`. Its labels are wrong; see there for the corrected version and the live test.

**Trigger chain**: pressing "Partial Reset"/"All Reset" in the touchscreen list-widget (same generic
infrastructure `notes/ui-menu.md` documents) shows a confirm dialog (`ui_show_message_dialog`, message IDs
`0x57`/`0x59` respectively, resolved via the confirm-string table at `0x2032c91c`, 76-byte stride, indexed by
message ID — also home to `0x54` "Reset All Edges?" and the generic, reused `0x52` "Reset to the default
settings?"). On confirm, each writes a value (`3` for Partial, `5` for All — Partial's write directly traced
to `*0x20390310 = 3` via `FUN_2002b818`; All's path to writing `5` into the same shared variable not traced to
a single instruction) into a "system mode request" byte that turns out to be the *same* variable
`system_mode_request_dispatch` (`0x2002a6b8`, already documented in `notes/kernel-rtos-history.md`'s 30th
session) polls and switches on. Its `case 3`/`case 5` each write an EEPROM record (tag `16000`) and then call
**`FUN_2002a4c8(reset_type)`** — `0` for Partial, `1` for All — the real bulk-reset function. (1.43 adds an argument, see [[firmware-versions]].)


### The passage about MY CALL, also replaced 2026-12-31

**A seventh, `reset_type`-gated (not diode/region-gated) special case, found later while tracing
`SET → DISPLAY → MY CALL` for `notes/ui-menu.md`/`qemu-machine/`'s own boot-splash investigation**:
`FUN_2003dcc0`'s own outer condition for applying the *normal* table-default copy is
`(reset_type == 0) || (item_code != 0x71 && (item_code - 0x8f) unsigned > 0x67)` — i.e. for
`reset_type == 1` (All reset), item `0x71` (`MY CALL`, confirmed live-value pointer `0x203de53c` —
see `notes/ui-menu.md`) and the whole item-code range `0x90`-`0xf6` are skipped entirely (left
untouched), while for `reset_type == 0` (Partial reset) every item in that range, including `0x71`,
gets its normal default applied like anything else. **Read literally against this section's own
already-confirmed `0`=Partial/`1`=All labelling, that means All Reset preserves the configured
callsign and Partial Reset clears it — backwards from the intuitive expectation** (a full/all reset
wiping personal identity info, a partial reset leaving it alone). Not resolved — either real hardware
genuinely behaves this way (worth checking against the operating manual's own reset-scope table, pp.
14-3/14-4, next time it's in hand) or the `0`/`1` reset-type labelling itself needs re-verifying. The
`0x90`-`0xf6` range hasn't been individually characterized item-by-item; `0x71` is the only one
identified by name so far.


### The Emergency handlers, also replaced 2026-12-31

- Both warning dialogs (`0x5a` 4630kHz, `0x5b` Tuner) share one OK-callback,
  `emergency_screen_warning_ok_callback` (`0x20041cd0`), which just sets a "confirmed" flag.
- The actual commit happens at the separate "Restart to Set" tap: `emergency_mode_restart_commit`
  (`0x2000de64`) reads the pending 0/1 value, writes it to `0x2039021d`/`e` (the live checkbox-state
  bytes), and calls `FUN_2002b818(4)` — the same "system mode request" mechanism Partial/All Reset use
  with values 3/5 — which sets mode-request value 4.


## D401 was read backwards (corrected 2026-12-31)

The 5th session's reading ("D401 absent - traced precisely", above) took the filter in the range builders as "(D401 present) or (start >= about 74.906 MHz)" and concluded that no entry survives
without D401, which leaves one range from 0 to 0xFFFFFFFF. The test is `0x2ab9801 <= start - 30000000`, unsigned: a start below 30 MHz wraps around to a large number and passes. Only starts from 30 to
74.8 MHz are dropped. The OpenHamShack fork (icom-emu) had it right since 2026-11-23, from its emulator. Our emulator had shown it all along: with an empty matrix, CI-V `1E 01` gives one
transmit band, 1.6-29.999999 MHz (the D419/D422 table without its 50-54 MHz part).

The rows as they were:

| D401 | bottom, col8 | 0 | ✅ confirmed | Enables the region-restriction check itself (gate for D404/407/410/413's region code taking effect). When D401 is absent, the entire RX+TX range-restriction mechanism degenerates to "every frequency is valid" |

(band-plans.md)
| **D401** | present, all variants | Master switch for the whole region-restriction mechanism. If ever absent, every frequency becomes valid (no restriction at all) |

The reset rule was too wide as well: "a diode change that changes the receive range" is really one that makes it smaller. Four runs of the fixed-value patch that should have reset by the old
wording didn't.

## Moved from diode-matrix.md, 2026-12-31 (outdated)

**Derived region-code hypothesis — NOT verified, arithmetic only.**
Combining this table with the confirmed 4-bit region-code weights
(`D404`=8, `D407`=4, `D410`=2, `D413`=1) gives an apparent code per
version: `USA`→0, `EUR`→2, `ITR`→4, `ESP`→5, `TPE`→6, `KOR`→7, `EXP`→9.
Two of those (`USA`=0, `EXP`=9) fall **outside** the confirmed valid
range (1–7, from `DAT_2003c7fc`'s 16-entry table) — re-confirmed not a
parts-list misread, so either the bit-weight formula or the region-code
mapping itself has a wrinkle not yet found. Don't treat this derived
table as fact; still worth checking directly against a known board.

Bits 19-23 (the non-existent top-row N/A
pads) are likewise only ever touched by the `FUN_2003c70c` mechanical
echo, never gated on.

Region-code TX/RX tables decoded so far: region 0 = textbook USA plan
(160/80/60(5.255-5.405)/40(7.0-7.3 full)/30/20/17/15/12/10/6m); region 1
identical to region 0; region 7 differs only in 160m's lower edge
(1.81 MHz vs 1.80 MHz) — plausibly EXP (the only version whose diode
combination can reach region-code 7). Regions 2/3/4 not yet pulled.
Country/market name correlation (JAP/USA/EUR/ITR/ESP/TPE/KOR/EXP) to
region codes 1-7 is otherwise still open — see Open Questions.

## Band-edge table — the general-coverage RX unlock, confirms D416

`is_feature_enabled_for_region`'s 13-row×4-column table
(`FUN_2000edb0`/`FUN_2000f330`, base `DAT_2000f0c4` = `0x20190ecc`, row
`r` col `0` code = `0x8f + r*8`, min/max at struct offsets `+12`/`+16`):

| Row | Min (MHz) | Max (MHz) |
|---|---|---|
| 0 | 0.030 | 1.595 |
| 1 | 1.600 | 1.995 |
| 2 | 2.000 | 5.995 |
| 3 | 6.000 | 7.995 |
| 4 | 8.000 | 10.995 |
| 5 | 11.000 | 14.995 |
| 6 | 15.000 | 19.995 |
| 7 | 20.000 | 21.995 |
| 8 | 22.000 | 25.995 |
| 9 | 26.000 | 29.995 |
| 10 | 30.000 | 44.995 |
| 11 | 45.000 | 59.995 |
| 12 | 60.000 | **74.795** |

Row 0's min and row 12's max match the user's quoted D416 range
("0.030-74.8MHz") almost exactly — this is the **entire
general-coverage receiver spectrum split into 13 contiguous gated
segments**, not separate ham bands (row 2 happens to contain the
60m/5.3MHz allocation, but that's incidental). Several row-start codes
(`0x8f`, `0x90-0x93`, `0x95-0x96`, `0xdf-0xf6`) require **both** D416
present **and** region code exactly 5 or 6 (`FUN_2003bd04`) to return
enabled — direct confirmation D416 gates this table (necessary but not
sufficient — also needs region 5/6). One row-start code (`0x97`, row 1)
appeared to hit an unconditional deny regardless of diode state; not all
13 rows individually re-verified against the diode416+region5/6 rule.

early D423
   hypothesis). **Still open**, despite extensive searching across 4 sessions (9th-13th): no static link
   was found from the `~0x2032f000`-`0x20360000` name-string pool to either the 216-item value table or the
   326-item factory-reset table's item codes (the same "computed-table-access wall" this project has hit
   elsewhere) — checked `0x22`/`0x32`/`0x71`/`0x73`/`0x79`/`0x94`/`0xe5` individually, none read
   "Emergency"/4630/tuner (`0x73` = "Display Language" instead). The real Emergency Communication Mode
   feature is now firmware-confirmed directly via strings and a full UI chain (see the 4630 kHz section
   above) but was never tied to a specific item code in either table — the likeliest explanation is that
   it isn't gated through either table at all. Full multi-session search trail in the history file.

## The whole of diode-matrix.md as it was until 2026-12-31

Replaced by a reference written from the code of every reader of the diode word. Known errors in this old text: D402 "not fitted anywhere" (it is, in every version), D416 the wrong
way round and its table "dead", D417 "no consumer", region code 1 "unclaimed", USA = 0. The sections on resets and Emergency mode are in [reset-emergency.md](reset-emergency.md).

## Base-configuration diode matrix (P5 GPIO)

Physical layout deciphered by the user from PCB images (omitted from the
schematics deliberately) — 3 rows × 8 columns, diode numbers per
position:

| | col1 (P5_7) | col2 (P5_6) | col3 (P5_5) | col4 (P5_4) | col5 (P5_3) | col6 (P5_2) | col7 (P5_1) | col8 (P5_0) |
|---|---|---|---|---|---|---|---|---|
| **top (P5_10)** | N/A | N/A | N/A | N/A | N/A | 409 | 406 | 403 |
| **middle (P5_9)** | 423 | 420 | 417 | 414 | 411 | 408 | 405 | 402 |
| **bottom (P5_8)** | 422 | 419 | 416 | 413 | 410 | 407 | 404 | 401 |

Rows = `P5_8`/`P5_9`/`P5_10`, columns = `P5_0`–`P5_7`, all on the main
CPU's GPIO Port 5. EEPROM for general settings storage is separate:
`IC351` (`GT24C128B`), `SCL`/`SDA` → CPU pins `P1_4`/`P1_5` (`ECK`/`EDT`,
RIIC2 — see [[memory-map]]).

**Confirmed on the board's copper (2026-12-30, `tools/schematic/`)** ✅: all 19 diodes in the table sit between exactly the row and column given,
with the anode on the column and the cathode (band) on the row. Columns P5_0…P5_7 are CPU pins 224, 226, 227, 229, 230, 232, 233, 235; rows P5_8, P5_9, P5_10
are pins 240, 241, 242, with the 47 kΩ array R401 on the rows.

See [notes/diode-matrix-history.md](diode-matrix-history.md) for the full
session-by-session narrative and evidence trail behind everything below.

### Living reference: what each diode does (update this as findings change)

Bit numbering per the confirmed scan-result layout: row-bottom bit =
`8-col`, row-middle bit = `16-col`, row-top bit = `24-col`.

| Diode | Position | Bit | Status | Function |
|---|---|---|---|---|
| D401 | bottom, col8 | 0 | ✅ confirmed, live | **Allows everything above 30 MHz.** Without it both range builders (`rx_band_table_build` 0x2003bd80, `tx_band_table_build` 0x2003be94) leave out every segment that starts at 30-74.8 MHz, so no receive or transmit there; the bands below 30 MHz stay as the other diodes say. **Corrected 2026-12-31**: this row said that every frequency becomes valid (see the history file). Found by the OpenHamShack fork of this project; checked here by running 0x13ee9 with and without the diode: 11 transmit bands against 9, only 50 and 70 MHz gone |
| D402 | middle, col8 | 8 | ✅ confirmed | **Forces the region 5/6 (export/general-coverage) variant's 40m upper band edge to the full 7.300 MHz.** Their raw stored tables have a narrower 40m allocation (region 5: 7.000-7.100 MHz; region 6: 7.000-7.200 MHz) — any edge strictly between 7.000000 and 7.300000 MHz gets snapped to 7.000/7.300 MHz by `rx_band_table_build` (0x2003bd80)/`tx_band_table_build` (0x2003be94)'s shared clamp logic. D402 **absent** (its state on every currently-documented shipping variant) → clamp active → both regions get the full 7.0-7.3 MHz 40m allocation on real hardware. D402 present (never seen on real hardware) would disable the clamp, restricting 40m to the narrower stored value instead |
| D403 | top, col8 | 16 | ✅ confirmed | Selects Type 1 (present) vs Type 2 (absent) market designation (`FUN_200134b4`/`get_type1_type2_designation` returns ASCII `'1'`/`'2'`); also gates a 51st, non-standard CTCSS tone (150.0 Hz). **Ruled out** for 60m/5MHz via the one consumer traced — that path is CTCSS, not band access. **Fully traced, 9th session**: `get_type1_type2_designation` has exactly 3 real callers (`civ_tone_freq_bcd_to_index` (0x2000b98c), `main_dial_rotation_service` (0x200189e8), `FUN_20065dec`), all 3 use its return purely as the 49-vs-50-tone CTCSS-cycle bound passed to the same generic "select item N with wraparound" helpers (`u8_step_clamped` (0x20017c50)/`value_u8_step_wrap` (0x20006398)) — no other distinct consumer exists anywhere |
| D404 | bottom, col7 | 1 | ✅ confirmed | Region-code bit, weight 8 (see region table below) |
| D405 | middle, col7 | 9 | ✅ confirmed | **Gates a specific ~5.255 MHz (60m-area) frequency in `rx_band_table_build`'s range table** — D405 present excludes it, D405 absent includes it. Resolves the D403-vs-D405 conflict from external sources in favor of D405 |
| D406 | top, col7 | 17 | ✅ confirmed | Input to `FUN_2003c530`'s post-scan classification — present → classification byte = 1, takes priority over D409. **Consumer found, 9th session**: the classification byte (mirrored to `*DAT_2003c858+0x29` = `0x203def29`) is read by `dsp_param_table_rebuild_from_settings` (`0x200b232c`), shifted left 6 bits and packed into DSP command-table word index 3 (opcode `0x22`), pushed live to the DSP over SCIF5 every tick by `dsp_param_sync_tick()` — a real, continuously-synced DSP configuration input, not just local UI state. The word is 0x22 in [dsp-protocol.md](dsp-protocol.md), which doesn't list bits 7..6 |
| D407 | bottom, col6 | 2 | ✅ confirmed | Region-code bit, weight 4 |
| D408 | middle, col6 | 10 | ❓ unknown | **Exhaustively searched** — no feature-gate consumer found anywhere in the full firmware. Only touched by the mechanical bit-reversal echo (`diode_matrix_bits_reversed_get` (0x2003c70c)). Genuinely populated on every shipping version (unlike the confirmed-N/A pads), so its lack of any software consumer is a real open question, not just "not found yet" |
| D409 | top, col6 | 18 | ✅ confirmed | Input to `FUN_2003c530`'s post-scan classification — present (and D406 absent) → classification byte = 2 |
| D410 | bottom, col5 | 3 | ✅ confirmed | Region-code bit, weight 2 |
| D411 | middle, col5 | 11 | ❓ unknown | **Exhaustively searched across all 10 known firmware versions** — no consumer found |
| D413 | bottom, col4 | 4 | ✅ confirmed | Region-code bit, weight 1 |
| D414 | middle, col4 | 12 | ❓ unknown | **Exhaustively searched across all 10 known firmware versions** — no consumer found |
| D416 | bottom, col3 | 5 | ✅ confirmed | Gates the general-coverage RX unlock (`rx_band_table_build`): with it, region codes 5 and 6 receive 0.030–74.8 MHz. Also gates some scope Fixed Edge settings, see below. Also gates a separate 2-entry lookup (`DAT_2003c85c`, values 2/3 at indices 13/15) — **consumer found, 9th session, but the gate is provably dead code**: it feeds `FUN_2000a5f0(10)`, one branch of a generic ~10/11-item menu-cycle "is item N enabled" gate (called from at least 5 places, 🟢 `band_stack_band_is_unavailable` in [main_142.tsv](../tools/symbols/main_142.tsv): a band-stacking register availability check); but `DAT_2003c85c` is indexed by the confirmed region_code (`DAT_2003c800+2`, written by `region_band_tables_build` (0x2003c0ec) as `diode_region_code_lookup`'s result), whose confirmed valid range is 0-7 — indices 13/15 (the table's only non-zero entries) can never be reached by any real diode combination, so this D416-gated path always evaluates to disabled in practice |
| D417 | middle, col3 | 13 | ❓ unknown | **Exhaustively searched across all 10 known firmware versions** — no consumer found. Populated only on EUR/ITR/ESP (`[#03][#05][#06]`) per parts list — **note: this row previously misread `#06` as KOR; `#06` = ESP (Spain), confirmed against this file's own version-number table above.** EUR/ITR/ESP is exactly Icom's official "HF/50/70 MHz" (70 MHz/4m unlocked) band-access group — but **17th session: ruled out as the 70 MHz gate**, with real ROM band-table evidence. 70 MHz access is baked directly into `region_code` 2/3/4's TX/RX tables (`0x20198b88`/`0x20198bec`/`0x20198c50`) — no D417/bit-13 test exists anywhere in that selection chain. The country correlation is very likely coincidental (same 3 PCBs get both D417 and region codes 2/3/4), not causal. D417's actual function is still unknown |
| D419 | bottom, col2 | 6 | ✅ confirmed | **Selects the TX frequency-range table in `region_tx_coverage_override_get` (0x2003bd34)/`tx_band_table_build`, together with D422.** Present (D422 absent) → continuous TX 0.1–74.8 MHz, exactly the mod-guide's "open TX" figure. Populated on all versions per parts list |
| D420 | middle, col2 | 14 | ✅ confirmed (16th session) | **Gates visibility of the "4630kHz" Emergency-mode checkbox itself.** Direct raw-bit test (`*DAT_2003ea4c & 0x4000`, bit 14 = D420) in `settings_item_diode_region_gate` (`0x2003e108`, ex-`FUN_2003e108`) — D420 absent (bit clear) → item excluded from the settings list entirely (never inserted, not just disabled); D420 present (bit set) → included. Confirmed Japan-only (`Only [#01]`) per parts list, so this reads as "4630kHz Emergency Communication Mode is JP-exclusive," matching the manual/domain-knowledge framing from the start. See the new 16th-session section below for the full call chain |
| D422 | bottom, col1 | 7 | ✅ confirmed | **Selects the TX frequency-range table in `region_tx_coverage_override_get`/`tx_band_table_build`, together with D419.** Present (D419 absent) → continuous TX 1.6–54 MHz (fills the HF/6m gap only, not the full 0.1–74.8 MHz range the user's external claim attributed to D422 alone) |
| D423 | middle, col1 | 15 | ✅ confirmed | Real, direct input (bit 15) to `reset_apply_item_default` (0x2003dcc0) (`is_feature_enabled_for_region`/`FUN_2003df34` is a separate, sibling function gating bits 0/5 only for a disjoint set of item codes — see 10th-session correction below) — gates item-code overrides including at least `0x22/0x32/0x4b/0x71/0x73/0x79` and the `0x8f-0x93/0x94/0xe5` range. **10th session**: found a second, more concrete role — `reset_apply_item_default` is also the factory-reset defaults-table applicator (see "Factory reset / restore-defaults mechanism" below), and D423 present forces item `0x73`'s reset default to `1` there. **11th-session correction**: item `0x73`'s own name string (read directly out of the same 326-item table, offset `+0x28`) is **`"Display Language"`**, not a frequency or Emergency-Mode toggle — so this specific D423 consumer picks the factory-reset *display-language* default (almost certainly forcing Japanese on a JP-model unit), not the Emergency Mode feature itself. The "Emergency Mode" name is still real and still firmware-confirmed (see the new "4630 kHz Emergency Communication Mode" section below), but the *link* from that named feature back to a specific `is_feature_enabled_for_region`/`reset_apply_item_default` item code remains unresolved — don't read the 10th session's "sits directly in the same gatekeeper" framing as having identified *which* item code is Emergency Mode; it hadn't |

`D412`/`D415`/`D418`/`D421`: pads exist on the physical board (confirmed
by user) but are omitted from published diode-matrix references/photos —
don't assume they're unused; possibly reserved for R&D/factory use. Not
"N/A" in the sense of not existing, just undocumented. `D402`/`D406`/`D409`
join this "never populated on any documented shipping variant" group per
the parts list (see below), even though D402/D406/D409 are all confirmed
*live* code inputs — they're just apparently never asserted on real
hardware in production.

**D408/D411/D414/D417's own "no consumer found" mystery — a real, narrowing
PCB-level negative check (2026-09-09)**: the user checked the actual PCB
photos directly for these four diodes, since the schematic omits the diode
matrix entirely — found no visible trace/routing leading anywhere beyond
the matrix scan itself (no separate signal line, no second consumer trace
distinguishable from the other, already-confirmed diodes in the same
matrix). This doesn't prove there's no software consumer (a trace being
invisible in a photo isn't the same as a trace not existing, and the
already-confirmed diodes' own real consumers are all *firmware-side*
logic reading the matrix's scanned bit pattern, not separate physical
traces either — so this check couldn't have found a consumer even for a
diode that DOES have one). But it does rule out the one hardware-side
hypothesis that would have made further firmware searching moot (a
second, undocumented physical connection carrying these bits somewhere
the matrix-scan code never touches) — reinforcing that if these four
diodes do anything, the answer is still purely in firmware, not on the
board. Narrows the standing "vestigial vs. undiscovered code" question
without resolving it either way. The netlist and board copper show nothing on the matrix pins but the diodes and R401 ([digital-interfaces.md](digital-interfaces.md)).

### Official per-version population data (service manual Parts List)

Source: service manual §5 Parts List, Main Unit, page 5-1 — per-diode
`[#NN]` version tags against each `D4xx` line. Version numbers per
[[ic7300-signal-chain]]'s official table: `USA #02`, `EUR #03`,
`ITR #05` (Italy), `ESP #06` (Spain), `TPE #07` (Taiwan), `KOR #08`
(Korea), `EXP #12`. This parts list also uses `#01`, not present in that
table — almost certainly `JAP` (Japan domestic).

Final values below are from a direct `pdftotext -layout` machine-text
extraction of `IC-7300_Servicio.pdf`, which corrected 5 rows (D405,
D416/D417, D419/D420) that an earlier page-screenshot read had
misread/swapped — see the history file for the full correction story.

| Diode | Population per parts list | Confidence |
|---|---|---|
| D401 | all versions (no tag) | high |
| D403 | all versions (no tag) | high |
| **D404** | **`Only [#12]`** — EXP alone | high |
| D405 | all versions (no tag) | high |
| D407 | `[#05]`, `[#06]`, `[#07]`, `[#08]` — ITR/ESP/TPE/KOR | high |
| D408 | all versions (no tag) | high |
| D410 | `[#03]`, `[#07]`, `[#08]` — EUR/TPE/KOR | high |
| D411 | all versions (no tag) | high |
| D413 | `[#06]`, `[#08]`, `[#12]` — ESP/KOR/EXP | high |
| D414 | all versions (no tag) | high |
| D416 | all versions (no tag) | high |
| D417 | `[#03]`, `[#05]`, `[#06]` — EUR/ITR/ESP | high |
| D419 | all versions (no tag) | high |
| **D420** | **`Only [#01]`** — JAP alone | high |
| D422 | all versions (no tag) | high |
| **D423** | **`Only [#01]`** — JAP alone | high |

`D402`/`D406`/`D409`/`D412`/`D415`/`D418`/`D421` don't appear in this
parts list at all — not populated on *any* currently-documented variant.

**Region code per version**: through the lookup table below, `USA`/`JAP`=0, `EUR`=2, `ITR`=3, `ESP`=4, `TPE`=5, `KOR`=6, `EXP`=7 ([band-plans.md](band-plans.md)).

### The scan routine: `FUN_2003bb88` (body.bin, RAM)

Uses the RZ/A1H manual's documented Port 5 data register, `P5` at
`0xFCFE3014` (`PM5`/`PMC5` mode-control registers are at
`0xFCFE3314`/`0xFCFE3414`, not directly referenced by this routine, so
pin direction setup for P5 happens elsewhere, not traced).

```c
uVar1 = P5;                          // save current P5 value
for (bVar4 = 0; bVar4 < 8; bVar4++) {
    P5 = sVar7;                      // sVar7 = 1,2,4,...,128 — one-hot column drive
    // debounced read loop: wait for P5 bits 8/9/10 (rows) to read stable
    local_28 = (local_28 & mask) | (row_top<<24 | row_mid<<16 | row_bot<<8);
    local_28 = local_28 >> 1;        // shift accumulator right every iteration
    sVar7 <<= 1;
}
P5 = uVar1;                          // restore original P5 value
*DAT_2003c7f8 = local_28;            // store final scan result
```

Drives columns `P5_0`→`P5_7` one at a time (one-hot), reads rows
`P5_8`/`P5_9`/`P5_10` each time with a debounce/stability loop, packs the
result into a 32-bit accumulator via repeated right-shift.

### Confirmed bit layout of the scan result (`DAT_2003c7f8`)

Final result packs as **bits `[0-7]` = row-bottom (`P5_8`)** results for
columns 8,7,6,5,4,3,2,1 (bit0=col8, bit7=col1), **bits `[8-15]` =
row-middle (`P5_9`)** same column order, **bits `[16-23]` = row-top
(`P5_10`)** same order (cols 1-5 are the schematic's N/A positions, but
bit 23, col1, is read, see below). Mapped onto the user's diode numbers:

| Bit | Diode | Row/col |
|---|---|---|
| 0 | 401 | bottom, col8 |
| 1 | 404 | bottom, col7 |
| 2 | 407 | bottom, col6 |
| 3 | 410 | bottom, col5 |
| 4 | 413 | bottom, col4 |
| 5 | 416 | bottom, col3 |
| 6 | 419 | bottom, col2 |
| 7 | 422 | bottom, col1 |
| 8 | 402 | middle, col8 |
| ... | ... | (same pattern, +402 per bit within the row) |
| 16 | 403 | top, col8 |
| 17 | 406 | top, col7 |
| 18 | 409 | top, col6 |

### Confirmed consumers of the live scan value (`DAT_2003c7f8`, aliased as `DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`)

- **`FUN_2003bca8(value)`** — extracts bits 1-4 (weighted 8,4,2,1;
  diodes 404/407/410/413) into a 4-bit index, looks up `DAT_2003c7fc`
  → `region_code`. Table contents (decoded): `[0,1,2,0,3,4,5,6,0,7,0,0,0,0,0,0]`
  — only 7 of 16 combinations map to a non-zero region code (1-7).
- **`region_has_70mhz` (0x2003c634)/`FUN_2003c6c0`** — test bit 0 (D401, "does the region
  check apply at all") and bit 5 (D416 + region 5/6 → force-disable
  override).
- **`region_diode_d416_table_value_get` (0x2003c5d4)** — tests bit 5 (D416) standalone; gates a second
  lookup table `DAT_2003c85c` = `[0×13, 2, 0, 3]`, indexed by the region
  code (`DAT_2003c800+2`). Its one caller, `FUN_2000a5f0(10)`, is a
  branch of a band-stacking register availability check (🟢 `band_stack_band_is_unavailable`) — see Open
  Question 3, resolved (dead in practice: the table's only non-zero
  entries, indices 13/15, are outside the confirmed 0-7 region-code
  range).
- **`region_diode_d403_get` (0x2003c5c4)** — returns bit 16 (D403) as a raw value (see
  `FUN_200134b4`/`get_type1_type2_designation` Type1/Type2 designation
  above). Its only caller's (3) callers are now fully traced — see Open
  Question 4, resolved: all 3 just bound a CTCSS-tone-cycle.
- **`FUN_2003bc68`** — persists the scan value to EEPROM every boot
  under parameter tag `0x3e44` (via the generic `FUN_2001e510`/
  `FUN_2001e484` get/set API), confirming the diode matrix and general
  EEPROM settings storage share the same parameter-ID-keyed API.
- **`rx_band_table_build`** (RX)/**`tx_band_table_build`** (TX) — bit 5 (D416,
  inverted, selects per-region table), bit 8 (D402, inverted, 7.0-7.3 MHz
  40m clamp — see table above), bit 9 (D405, inverted, excludes
  ~5.255 MHz).
- **`region_tx_coverage_override_get`** — bits 6/7 (D419/D422) TX-table selector, 0-3 (see
  table above).
- **`FUN_2003c530`** — bits 17/18 (D406/D409) → post-scan classification
  byte, mirrored to `*DAT_2003c858 + 0x29` (= `0x203def29`, inside the
  live DSP-config struct). **Consumer found, 9th session** — see Open
  Question 5, resolved: `dsp_param_table_rebuild_from_settings`
  (`0x200b232c`) reads it, packs it (shifted `<<6`) into DSP command-word
  index 3 (opcode `0x22`) alongside 3 other 2-bit fields, and
  `dsp_param_sync_tick()` pushes it live to the DSP over SCIF5.
- **`FUN_2003df34`/`reset_apply_item_default`** — bit 15 (D423), the master
  "is_feature_enabled_for_region" gatekeeper (item codes `0x24`-`0xf6`);
  also dispatches on the region code (1-7) and D416+region-5/6 (see
  band-edge table below).
- **`diode_matrix_bits_reversed_get`** — mechanically reverses all 24 scan bits into
  natural column order for a likely full-settings clone/export path
  (`FUN_2003ddd4` dumps 326 item codes via `reset_apply_item_default`) — echoes
  every bit's raw state into that blob, but branches/gates on none of
  them.

**No consumer found** for D408, D411, D414, D417 despite this —
checked identically across all 10 known firmware versions (`111`
through `142`). D420 was on this list too until the 16th session: a real consumer exists
(`settings_item_diode_region_gate`, `0x2003e108`, tests `*DAT_2003ea4c & 0x4000`) that every
one of these `references_to`-based alias sweeps should have caught (`DAT_2003ea4c` is
explicitly one of the 5 swept addresses) and didn't — **directly verified this session**:
`references_to(0x2003ea4c)` returns only 4 hits (`0x2003dc84`/`0x2003dce8`/`0x2003df3c`/
`0x2003e23c`), and `0x2003e108` is not among them even though its decompile plainly shows
the read. A real, confirmed gap in Ghidra's static xref database for this load site, not a
methodology mistake by any prior session — worth remembering for any future "no consumer
found" negative in this file: an exhaustive `references_to` sweep is only as complete as
Ghidra's own reference analysis, which can silently miss a real read. See the 16th-session
section below for how this consumer was actually found (via the settings-list "walker"
function, not via any alias sweep). **Re-confirmed fresh, 9th session**, via 3 independent
methods, all agreeing: (1) `references_to` on all 5 alias addresses
(`DAT_2003c7f8`/`DAT_2003c800`/`DAT_2003ea4c`/`DAT_2003c858`/
`DAT_2003c85c`) returns the exact same closed set of consumers as
before, zero new hits; (2) a fresh SQL sweep of
`scratch/superset_142.sqlite` (the full ARM+Thumb superset disassembly,
independent of Ghidra's own analysis) for literal-pool loads targeting
these 5 addresses returns the identical closed set; (3) a whole-image
`movw`/`movt` immediate-pair search for these addresses (in case some
function forms the pointer without a literal-pool load) — zero hits
anywhere. Also spot-checked this session's newly-found UI-thread leads
specifically: the touchscreen widget's per-item availability callback
(`quick_menu_slot_item_is_submenu` (0x2004f250)) only tests the widget's own table byte, no diode
reference; none of `g_system_command_table`'s 279 handler-function
addresses fall inside the diode-matrix code cluster
(`0x2003b000`-`0x2003f000`). ✅ Bit 23 (top row, `P5_7`) does have a reader: 0x200519f0 tests it in the diode word 0x20390214 and selects the other RTC type (flag register
0x61, see [firmware-versions.md](firmware-versions.md)). Bits 19-22 are only echoed by `diode_matrix_bits_reversed_get`.

### Living reference: region code from diodes 404/407/410/413

4-bit index = `8×D404 + 4×D407 + 2×D410 + 1×D413` (1 = diode present, 0
= absent), looked up in `DAT_2003c7fc` → `region_code`. Only 7 of 16
combinations produce a non-zero code:

| D404 | D407 | D410 | D413 | Index | Region code | Notes |
|---|---|---|---|---|---|---|
| — | — | — | — | 0 | 0 (default) | |
| — | — | — | ✓ | 1 | 1 | |
| — | — | ✓ | — | 2 | 2 | |
| — | — | ✓ | ✓ | 3 | 0 | |
| — | ✓ | — | — | 4 | 3 | |
| — | ✓ | — | ✓ | 5 | 4 | |
| — | ✓ | ✓ | — | 6 | **5** | Combined with D416 → general-coverage RX unlock |
| — | ✓ | ✓ | ✓ | 7 | **6** | Combined with D416 → general-coverage RX unlock |
| ✓ | — | — | — | 8 | 0 | |
| ✓ | — | — | ✓ | 9 | 7 | |
| ✓ | * | * | * | 10-15 | 0 | All remaining combinations with D404 present (except idx 9) |

All eight region codes' band tables are decoded in [band-plans.md](band-plans.md), with the version-to-code mapping.

`get_type1_type2_designation` (`FUN_200134b4`, diode 403) returns ASCII
`'1'`/`'2'` — Icom's real "Type 1"/"Type 2" market designation, the same
one printed on their spec sheets/manuals.

### Found the menu-item table

`get_next_hidden_menu_item` (`FUN_2000d380`) indexes a table at
`DAT_2000e230` (`0x2018a698`) by menu item number (0-based, 216 items
total), 4 bytes/entry: `[format_type_byte, flag_byte, region_code_lo,
region_code_hi]`. `region_code` is passed to `is_feature_enabled_for_region`.

`format_type_byte` is a **value-formatting type code**, not a "gate
category" as first read: `0`=byte, `1`=word, `4`/`5`=BCD-like time/
frequency scaling, `8`=raw blob copy, `0xa`=min/max pair (52 items,
indices 111-215 — the scope Fixed Edge pairs, see below), `0xb`=8 items
(indices 103-171). The correlation with region-gating is real but
indirect — band-edge settings need both a min/max format *and* region
gating, one doesn't imply the other. This table builds a byte-packed
**value representation** (CI-V get/set or EEPROM serialization), not a
display string. Item names are in the 64-byte settings records at
`0x20190ecc` (see the defaults table below).

### Scope Fixed Edge ranges, partly gated by D416

✅ Settings items `0x8f`–`0xf6` are the scope Fixed Edges (CI-V `27 1E`): 13 ranges × 4 edges × low/high = 104 words from `0x203de560`. The record of
item n is at `0x20190ecc + 64*n`. Until 2026-12-31 this table was taken for the general-coverage RX unlock. The 13 ranges, in MHz:

0.030–1.595, 1.600–1.995, 2.000–5.995, 6.000–7.995, 8.000–10.995, 11.000–14.995, 15.000–19.995, 20.000–21.995, 22.000–25.995, 26.000–29.995,
30.000–44.995, 45.000–59.995, 60.000–74.795.

🟢 Some of these items (`0x8f`, `0x90-0x93`, `0x95-0x96`, `0xdf-0xf6`) are enabled only with D416 **and** region code 5 or 6 (`FUN_2003bd04`). One
(`0x97`) appeared to be denied regardless of the diodes; not all rows were checked.

Real-world confirmation: the service manual's official
`MODEL/VERSION/VERSION NUMBER/OPERATABLE BANDS` table (matching a
3rd-party photo of 8 labeled versions: `JAP #01`, `USA #02`, `EUR #03`,
`ITR #05`, `ESP #06`, `TPE #07`, `KOR #08`, `EXP #12`) shows
`EUR`/`ITR`/`ESP` get `HF/50/70 MHz` (70 MHz/4m unlocked) while the rest
get `HF/50 MHz` only — consistent with [[ic7300-signal-chain]]'s spec
numbers (70.000000-70.500000 MHz TX "depending on the transceiver
version", 60m as 5.255000-5.405000 MHz matching D405, general-coverage
RX as 0.030000-74.800000 MHz matching D416).

### Exhausted searches / dead ends (compressed)

- **D408** (7th session): exhaustive whole-firmware search (direct masks,
  `ubfx` at every plausible width/offset, register-mediated masks,
  EEPROM-persisted path) — no consumer found; only the mechanical
  bit-reversal echo touches it.
- **D411/D414/D417/D420** (8th session; D420's consumer was found later): same exhaustive sweep repeated
  across all 10 known firmware versions (`111`-`142`) — identical zero
  result on every version; not a gap introduced/fixed at some point in
  the update history.
- **D422** (2nd session, before its 5th-session resolution): three
  hypotheses ruled out — RX-table dispatch-table siblings, TX-denial
  strings (`"TX Inhibit"`, `"User Band Edge"`), and a structural parallel
  to the RX min/max-pair table.
- **D419** (3rd session, before its 5th-session resolution): not found
  in `FUN_2003c530`'s full call chain, nor via the EEPROM-persisted
  `0x3e44` path.
- **Bits 19-22** (top-row N/A positions): no reader but the mechanical echo
  in `diode_matrix_bits_reversed_get`. Bit 23 is read, see the consumers above.
- **P5 direction/mode registers**: checked all references to `PM5`/`PMC5`
  (`0xFCFE3300`/`0xFCFE3400` bases) and `PIBC5`/`PBDC5` (`0xFCFE7000`
  base) — none show a clean, simple `+0x14` (P5) offset. Very likely
  folded into one of two large generic bulk port-init functions
  (`FUN_200b4320`, `FUN_200b4494`) that configure dozens of ports
  together via bit-masked address computation — not reliably decodable
  by hand, best resolved via JTAG single-stepping.

### 17th-22nd sessions — 70 MHz/4m band and Japan's band plan: both purely `region_code`-driven, not gated by D417/D420/D423

Full band tables, all derivations, and the complete narrative now live in
[notes/band-plans.md](band-plans.md) (created 18th session as the consolidated region/band-plan
reference) and its own history file — summarized here for the diode-matrix-specific angle.

- **70 MHz ("4m") access is purely `region_code`-driven — D417 tests nowhere in the chain.** `region_code`
  (0-7, from D404/407/410/413 only) selects a per-region ROM band table via a plain pointer-array index;
  exactly region codes 2/3/4 have a 70 MHz row, matching the exactly-3-country `EUR`/`ITR`/`ESP`
  "HF/50/70 MHz" group — D417 (populated only on those same 3 variants) plays no role in the lookup or any
  reachable code path. Read as coincidental population overlap (same 3 PCBs), not a causal link. **D417's
  own real function remains unconfirmed** — new leads for a future session: the ~110 KB unexplored range
  of the (Ghidra-mis-bounded) `settings_list_builder` function, a non-band-edge EUR/ITR/ESP-specific
  behavior (compliance string, duty-cycle/power table), or live JTAG toggling of bit 13.
- **The region_code-to-country mapping bug (Open Questions 1/2, years open) is fixed.** The old "derived
  arithmetic hypothesis" computed the raw 4-bit diode-weight index (0-15) and used it directly as
  `region_code`, silently skipping a real lookup-table indirection (`region_code_lookup_table`,
  `0x20198a40`) — that's why it produced out-of-range values. Redone through the real lookup: `EUR`=2,
  `ITR`=3, `ESP`=4, `TPE`=5, `KOR`=6, `EXP`=7, `USA`/`JAP`=0 — see band-plans.md's own mapping table for
  the full per-variant derivation. Region 5 (TPE)/6 (KOR)'s full band tables were also hand-decoded and
  byte-verified for the first time this pass.
- **Japan's real, JARL-matching band plan exists in ROM** (`tx_band_table_jp_narrow_region0_override`,
  `0x20198940`) but **is not gated by D420 or D423 anywhere in the table-selection code** — it loads
  identically for USA and JAP whenever `region_code==0`. The real enforcement path and real consumer were
  both eventually traced (across 3 further sessions): a single classifier, `classify_frequency_to_band`
  (`0x20013218`, 21 call sites), underlies broad frequency validation everywhere and has a second mode
  that classifies against the JP table specifically; its one real caller is `band_edge_beep_check_and_fire`
  (Icom's real "Band Edge Beep" menu feature), which only uses JP-table mode when a flag exceeds 1 — and
  that flag is **factory-reset item `0x22`'s own default, forced to mode `3` whenever `region_code==0`**,
  i.e. for USA and JAP hardware alike. **D420/D423 play no role anywhere in this chain** — full derivation
  in `notes/band-plans.md`'s own "Japan's real band plan" section and its history file.
### Open questions

1. ~~Country/market name correlation to internal region codes 1-7~~ — **resolved, 18th session**
   (externally corroborated, 19th session): `USA`/`JAP`→0 (share a table — Japan's real distinguishing
   diodes are D420/D423, not a unique region_code), `EUR`→2, `ITR`→3, `ESP`→4, `TPE`→5, `KOR`→6, `EXP`→7.
   The old arithmetic mapping was skipping a real lookup-table indirection (`region_code_lookup_table`,
   `0x20198a40`), which is why it produced out-of-range values. EUR/ITR/ESP/KOR are independently confirmed
   against real published national band plans (exact numeric matches); `TPE`=5 still rests on
   diode-derivation alone. `region_code` 1 remains unclaimed by any of the 8 documented variants — see
   Open Question 2. Full derivation and every region's band table: `notes/band-plans.md`.
2. ~~Icom's public "Version #" numbering goes at least to 12, but the internal 4-bit region code only
   reaches 7~~ — **mostly resolved, 18th session**: the lookup table deliberately maps every combination
   not used by a real named variant to region_code 0 (by design, not a gap). The one genuine remaining gap
   is `region_code` 1, unclaimed by any of the 8 documented variants — either an undocumented 9th variant
   exists (Icom's numbering has gaps at `#04`/`#09`/`#10`/`#11`) or region_code 1 is defined but unused.
3. ~~What `DAT_2003c85c` (diode 416's second lookup, indexed by `DAT_2003c800+2`) actually drives~~ —
   **resolved, 9th session.** `DAT_2003c800+2` is the region_code byte. `DAT_2003c85c`'s lookup feeds
   `FUN_2000a5f0(10)`, a band-stacking register availability check (🟢 `band_stack_band_is_unavailable`) — but since
   the table's only non-zero entries are at indices 13/15 and region_code never exceeds 7, **this
   D416-gated path can never fire on any real diode combination** — a real consumer, but dead in practice.
4. ~~Where diode 403's raw bit value (`region_diode_d403_get`'s return) actually gets used~~ — **resolved, 9th
   session.** Its only caller, `get_type1_type2_designation`, has exactly 3 callers, all using the
   `'1'`/`'2'` return purely as a 49-vs-50-tone CTCSS-cycle bound. No other consumer exists — D403 doesn't
   reach band/TX logic through this path.
5. ~~What the `FUN_2003c530` bit-17/18 (D406/D409) classification byte is read by~~ — **resolved, 9th
   session.** It's mirrored into the live "DSP shadow config" struct (`0x203def00`) and pushed live to the
   DSP chip over SCIF5 every tick by `dsp_param_sync_tick()` — a real, continuously-synced DSP
   configuration input, not local UI/CPU-side state.
6. Which of the ~40+ numeric item codes (`0x24`-`0xf6`) in `FUN_2003df34`'s gatekeeper corresponds to which
   named feature/menu item — specifically, whether any of them is Japan's "Emergency Mode" (an early D423
   hypothesis). Item names are in the settings records (`0x20190ecc + 64*n`): `0x22` is "Band Edge Beep", `0x73` "Display Language", `0x8f`-`0xf6`
   the scope Fixed Edges. None of the special-cased items is an Emergency mode, so the 4630 kHz feature (see above) probably isn't gated through
   this table 🟡.
7. `base.dat` and the font blocks were not checked for diode consumers — low-probability locations for D408/D411/D414/D417. (The tail of the
   update file holds the DSP and FPGA parts, which can't read the CPU's pins.)
8. ~~Why P5's direction/mode registers weren't found being set~~ — partially resolved, see "Exhausted
   searches" above; final answer needs JTAG (see [[hardware-debug-access]]).
9. ~~Partial reset seems to wipe the User Band Edges, against the manual~~ — **RESOLVED 2026-12-31**: the 11
   entries cleared at `0x20045800` are the memo pads, not band edges.
10. ~~The `CLEAR`+`V/M` reset at power-on~~ — **RESOLVED 2026-12-31**: `boot_all_reset_keys_are_held` (`0x2002aeb4`), tried live, see the reset section.
11. ~~D420's role~~ — **RESOLVED, 16th session.** Found the settings-list walker
    (`settings_list_builder`) and its per-item filter chain down to `settings_item_diode_region_gate`,
    which tests D420 (bit 14, `0x4000`) directly to decide whether the "4630kHz" checkbox is included in
    the Emergency screen's item list at all. See the "4630 kHz Emergency Communication Mode / Tuner"
    section above and D420's living-reference row for the full, verified chain. Full multi-session search
    trail (14th-16th) in the history file.

All remaining unresolved diodes (D408, D411, D414, D417) are good candidates for live JTAG verification
(toggle the position, watch what changes) rather than further static searching — the same conclusion
earlier sessions reached for D419/D422 before those turned out to have real consumers, so none of this is
necessarily final.

**New, 13th session.** `notes/kernel-rtos.md` does **not** actually document an EEPROM-settings-load-at-
boot mechanism (zero mentions of "eeprom" in that file). The real EEPROM catalogue lives in
`notes/eeprom-catalogue.md`, whose one documented combined-settings loader (`FUN_2006cb84`) does not cover
the `0x203de174` struct region the Emergency-Mode status bits live in (ruled out by address arithmetic).
Where (or whether) `0x203de175` bits 2/3 are EEPROM-backed at all remains open.
