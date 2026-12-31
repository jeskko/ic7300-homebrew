# IC-7300 regional band plans / channel lists — session history

Full session-by-session narrative and evidence trail behind [notes/band-plans.md](band-plans.md), which
carries only the current-state summary (confirmed facts, the living region/band tables, and open
questions). Sections below are archived verbatim, in their original order. This thread runs alongside
[notes/diode-matrix.md](diode-matrix.md)'s own investigation and is, like it, currently resting (run to
ground as of 2026-09-24).

## Archived from band-plans.md on 2026-09-24

## Japan's real band plan exists in ROM — but D420/D423 don't gate it, and neither does anything else found so far (20th session)

Direct user question: real JARL (Japan) band plans are known to differ substantially from the US's —
Japan's 80m allocation in particular is a set of narrow, non-contiguous segments, not a simple continuous
band. Since **JAP and USA both resolve to `region_code` 0** (neither has any of D404/D407/D410/D413
populated — see the mapping table above), and share the literal same ROM table
(`tx_band_table_region0_usa_jap`), does populating the JP-only diodes **D420**/**D423** change the enforced
band edges at all?

**A real, deliberately-authored JP-specific band table does exist in ROM**, found this session by
searching directly for JARL's published segment edges as raw bytes: **`tx_band_table_jp_narrow_region0_override`**
(`0x20198940`, a separate table, not part of the region_code-indexed array):

| Band | This table (JP) | region0 (USA/JAP shared table) |
|---|---|---|
| 160m | 1.800-1.875 & 1.9075-1.9125 | 1.800-2.000 |
| 80m | 3.500-3.580, 3.599-3.612, 3.662-3.687, 3.702-3.716, 3.745-3.770, 3.791-3.805 (6 segments) | 3.500-4.000 |
| 60m | *(no entry at all)* | 5.255-5.405 |
| 40m | 7.000-7.200 | 7.000-7.300 |
| 30m–6m | identical to region0 | identical to region0 |

Cross-checked against JARL's own published band plan: 4 of 5 checked 80m segment edges match exactly
(`3.599-3.612`/`3.702-3.716`/`3.745-3.770`/`3.791-3.805`); one (`3.662-3.687` here vs. JARL's currently
published `3.680-3.687`) differs on the low edge only, possibly an older JARL revision or an Icom-internal
margin — not independently dated. The missing 60m band and the 7.0-7.2 MHz 40m cap both match Japan's real
allocations too. This is unambiguous: Icom's engineers did encode Japan's actual regulatory band plan
somewhere in this firmware image.

**Not gated by D420 or D423 at the table-selection layer** — re-confirmed directly:

- `FUN_2003c20c` (loads this table) branches purely on `is_region_code_zero()` — no D420/D423 test.
- `FUN_2003c0ec` (builds the "live" TX/RX tables) uses only `region_code` plus D401/D402/D405/D416 — no
  D420/D423 test either.
- The JP table loads into a *separate* scratch buffer (`DAT_2003c840`, `0x203de24c`), identically for USA
  and JAP, whenever `region_code==0`.

### 21st session — the missing link found: real enforcement runs through one master classifier, and a real (if not fully pinned down) consumer of the JP buffer exists

Traced this fully via direct decompile — no subagent this round. Two findings close most of the remaining
gap.

**Finding 1 — the diode/region_code mechanism DOES reach broad, real enforcement**, through a single
function used everywhere: **`classify_frequency_to_band`** (renamed from `FUN_20013218`, `0x20013218`).
This is called from dozens of sites across the whole firmware — the user-band-edge setter
(`FUN_2000e448`), a general frequency-validity checker (`FUN_20040508`, used by whatever calls it to
decide if a proposed frequency/range falls inside one clean, currently-valid ham band), the diode-matrix
self-checks, and many more (21 call sites found via `references_to`). Its default mode (`param_2==0`,
essentially every caller) delegates to `FUN_20013154(freq, DAT_200134ec)`, and `DAT_200134ec` resolves
(confirmed by direct memory read) to `0x203d9ff4` — **the exact same live TX-table buffer**
`FUN_2003c0ec` builds from `region_code`+D401/402/405/416. So `region_code` is not a dead end sitting only
in a display feature — it's the actual, sole basis for "is this frequency in a valid band" everywhere in
the firmware that calls this one classifier. This had not been confirmed before this session.

**Finding 2 — a real, named feature can classify against the JP-narrow-table buffer, though its trigger
condition isn't fully pinned down.** `classify_frequency_to_band`'s *other* mode (`param_2!=0`) walks
`DAT_200134e8` directly, which resolves to `0x203de24c` — `DAT_2003c840`'s target, the JP-table scratch
buffer. Found exactly one real caller using this mode: **`band_edge_beep_check_and_fire`** (renamed from
`FUN_20017830`, called with a hardcoded `param_2=1` at its call site `0x20017864`), itself called from a
per-tuning-tick VFO-frequency-change handler (`FUN_20017a78`). Traced its effect fully: when the
classification of the current frequency changes or goes invalid across two successive calls, it invokes
`FUN_2000a17c(6)`/`FUN_2000a17c(7)` — confirmed, by decompile, to be a **beep-pattern player** (indexes a
beep-sequence table and pushes tones into an audio queue). Two "Band Edge" strings exist in ROM
(`0x2035a6b1`/`0x2035cca8`), confirming this is Icom's real **"Band Edge Beep"** feature (a real IC-7300
menu setting that beeps when tuning crosses into/out of a valid band) — not a cosmetic guess, a named,
findable feature.

**What's still open**: `band_edge_beep_check_and_fire` only uses the JP-buffer mode when a flag byte at a
shared state-struct offset (`*(0x203de4cc + 0x22)`) is greater than 1 (0/1 use the live table; the check
is `1 < flag`). This session could not find what *writes* that flag — `0x203de4cc` is an extremely
widely-shared "current operating state" struct pointer with 50+ separate literal-pool copies scattered
across the firmware (a scale of fan-out this project hasn't hit before), too many to exhaustively check by
hand in one session. So it's confirmed that Band Edge Beep *can* consult the JP table, but not yet
confirmed *when* — whether that's tied to `region_code`/D420/D423 at all, or is simply a generic
user-selectable beep-mode setting (e.g. "beep only at the edge of the currently active band" vs. "beep at
every classified boundary crossing including the JP-narrow segments") unrelated to which hardware variant
is running.

**Best current answer to the original question**: the diode-matrix mechanism (`region_code` +
D401/402/405/416) is now confirmed to drive real, broad frequency validation via
`classify_frequency_to_band` — this is a genuinely new, load-bearing finding, not previously confirmed.
D420/D423 still do not appear anywhere in that specific chain. Japan's real band plan is real, ROM-resident,
loaded into RAM at boot, and *is* reachable by at least one genuine feature (Band Edge Beep) under a
condition not yet fully traced — a meaningfully stronger position than "no consumer found" from the 20th
session, though the exact trigger for real JP hardware remains the one open piece.

### 22nd session — closed: the factory-reset default itself is the trigger, and it applies to USA and JAP alike

Found the flag's writer directly, without needing the "50+ literal-pool copies" brute-force search — asked
a more specific question instead: "Band Edge Beep" is a real, named settings item, so it must have an entry
in the already-documented **326-item factory-reset defaults table** (base `0x20190ecc`, 64-byte-stride
records, the same table this file's diode-matrix companion already fully decoded for six diode/region-
conditional item codes). Searched ROM directly for a second "Band Edge" string fragment
(`"Band Edge Beep"`, found at `0x2035cca8` — a different, more complete string than the truncated one used
elsewhere) and got exactly one hit, landing precisely at record-offset `+0x28` (the confirmed name-field
offset for this table) of the record at `0x2019174c` (item code **`0x22`**, computed directly from
`(0x2019174c - 0x20190ecc) / 0x40 = 34 = 0x22`).

**This is an exact, already-known item code** — `notes/diode-matrix.md`'s "Factory reset / restore-defaults
mechanism" section had documented years ago (10th session) that item `0x22`'s factory-reset default is
force-set to `3` specifically when `region_code == 0`, without ever having identified *which* settings item
`0x22` actually was. It's Band Edge Beep.

Read the record directly and confirmed every piece:

- Offset `+0x00` (the live-value byte pointer): `0x203de4ee` — **exactly** `DAT_200183b8 + 0x22`
  (`0x203de4cc + 0x22`), the flag `band_edge_beep_check_and_fire` reads to pick its classification mode.
- Offset `+0x28` (name): `"Band Edge Beep"`.
- Offset `+0x3c` (option-string table, `0x2019074c`): 4 real option strings —
  `"OFF"` (0), `"ON (Default)"` (1), `"ON (User)"` (2), `"ON (User) & TX Limit"` (3).
- Re-decompiled `reset_apply_item_default` (`0x2003dcc0`) directly and confirmed the literal code:
  `if (item_code == 0x22) { *(byte*)puVar3 = 3; return; }` inside the `is_region_code_zero()` branch,
  where `puVar3` is read straight from this exact record's own live-value pointer field.

**Full, closed chain, entirely confirmed by decompile — no inference left**: on factory reset (and
presumably first-ever EEPROM initialization), Band Edge Beep's value gets forced to `3`
("ON (User) & TX Limit") whenever `region_code == 0`. Since mode `3 > 1`, `band_edge_beep_check_and_fire`
calls `classify_frequency_to_band(freq, 1)`, which classifies against `DAT_2003c840` — the buffer that
holds `tx_band_table_jp_narrow_region0_override` (Japan's real JARL-matching band plan) precisely when
`region_code == 0`. **Both conditions key off the identical `region_code == 0` test — the same bucket both
USA and JAP diode configurations land in.** So: by factory default, Band Edge Beep on a `region_code=0`
unit — USA *or* JAP alike, not distinguished — beeps according to Japan's narrow band segments, not the
plain contiguous USA-shaped table. This is a real, confirmed, slightly surprising consequence of the
firmware's design, not a guess: as with everything else traced in this whole investigation, **D420 and
D423 play no role anywhere in this chain** — the behavior is undifferentiated between USA and JAP hardware.
(The user can change the setting away from mode 3 via the normal settings UI like any other item; this is
a factory default, not a hard-coded permanent state.)

**This closes the JP-band-table mystery this file opened two sessions ago.** Japan's real band plan exists
in ROM, is loaded at boot, and has a real, fully-traced, confirmed consumer — a beep-mode default — that
happens to apply equally to USA-market hardware. No further open link remains in this specific chain; the
only genuinely open items left are the ones listed below (region 5 TPE's external verification, and
region_code 1's unclaimed variant).

## The whole of band-plans.md as it was until 2026-12-31

Known errors in this old text: D402 "absent" (it is fitted in every version, so Europe, Italy, Spain and Korea stop at 7.2 MHz and Taiwan at 7.1), D416 the wrong way round (fitted, it limits Taiwan and Korea to their ham bands on receive), region code 0 = USA (it is Japan), D405 "narrow nuance" (it removes 60 m), D417 "no function".

## IC-7300 regional band plans / channel lists — consolidated reference

Single place for the actual RX/TX frequency tables the firmware selects per hardware variant, and how the
diode matrix ([notes/diode-matrix.md](diode-matrix.md), the mechanism-level reference — read that first for
*how* any of this is computed) picks between them. Everything in the tables below is a direct, hand-decoded
byte dump from ROM (`body.bin`), independently cross-checked address-by-address — not inference. Frequencies
are in MHz unless noted; ROM stores them as plain 32-bit Hz integers, little-endian, in `{min, max}` pairs
per band, terminated by an `0xffffffff` sentinel.

### The 8 official Icom variants

Per the service manual's own `MODEL/VERSION/VERSION NUMBER/OPERATABLE BANDS` table (§ Introduction, page 1
— re-extracted directly from the source PDF this session, `pdftotext -layout` on
`IC-7300_Servicio.pdf`) plus the §5 Parts List diode-population tags — see `notes/diode-matrix.md`'s
"Official per-version population data" section for the parts-list sourcing.

**Important caveat on the country names**: the manual's own table prints **only the 3-letter codes**
(`USA`/`EUR`/`ITR`/`ESP`/`TPE`/`KOR`/`EXP`) — it never spells out full country names anywhere. The full
names below (Italy, Spain, Taiwan, Korea) are this project's own inference, not manual text. `ESP`=Spain
and `KOR`=Korea are essentially unambiguous (standard abbreviations). `TPE`=Taiwan (Taipei) is very likely
right but unconfirmed. `ITR`=Italy was the least certain of the set — **now strongly corroborated
externally, see "External verification" below**, but still technically an inference, not a manual-stated
fact.

| Version # | Country/market | Manual's stated band access |
|---|---|---|
| `#01` | JAP (Japan) | not in this manual's table (JP-specific diodes D420/D423 layer JP-only features separately — see below) |
| `#02` | USA | HF/50 MHz |
| `#03` | EUR | **HF/50/70 MHz** |
| `#05` | ITR (Italy — inferred, see caveat above) | **HF/50/70 MHz** |
| `#06` | ESP (Spain) | **HF/50/70 MHz** |
| `#07` | TPE (Taiwan — inferred) | HF/50 MHz |
| `#08` | KOR (Korea) | HF/50 MHz |
| `#12` | EXP (export/general coverage) | HF/50 MHz |

### The region_code mapping — fully resolved this session

`region_code` (0-7) is computed by `diode_region_code_lookup` (`FUN_2003bca8`, called from
`region_band_tables_build` `0x2003c0ec`) from 4 diodes only — **D404** (weight 8), **D407** (weight 4), **D410** (weight 2), **D413**
(weight 1), 1 = diode present:

```c
index = 8*D404 + 4*D407 + 2*D410 + 1*D413;           // 0-15
region_code = *(byte*)(DAT_2003c7fc_pointer + index); // table at 0x20198a40, confirmed by direct read
```

The lookup table at **`0x20198a40`** (confirmed by direct memory read this session: bytes
`00 01 02 00 03 04 05 06 00 07 00 00 00 00 00 00`):

| index | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10-15 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| region_code | 0 | 1 | 2 | 0 | 3 | 4 | 5 | 6 | 0 | 7 | 0 |

**This resolves the two oldest open questions in `notes/diode-matrix.md`** (Open Questions 1 and 2, open
since early sessions). The old "derived region-code hypothesis" was computing the **raw 4-bit `index`**
(the weighted sum, 0-15) and mislabeling it as `region_code` directly, skipping the lookup-table step
entirely — that's why it produced out-of-range values (`USA`=0 valid but `EXP`=9 invalid) and never
reconciled. Redone correctly, cross-referencing each of the 8 variants' actual D404/D407/D410/D413
population tags (from `notes/diode-matrix.md`'s parts-list table) against this exact lookup, **every one of
the 8 named variants resolves cleanly to a valid `region_code` 0-7, with zero leftover wrinkle**:

| Variant | D404 | D407 | D410 | D413 | index | **region_code** |
|---|---|---|---|---|---|---|
| USA (#02) | – | – | – | – | 0 | **0** |
| JAP (#01) | – | – | – | – | 0 | **0** (shares USA's table/code — see note below) |
| EUR (#03) | – | – | ✓ | – | 2 | **2** |
| ITR (#05) | – | ✓ | – | – | 4 | **3** |
| ESP (#06) | – | ✓ | – | ✓ | 5 | **4** |
| TPE (#07) | – | ✓ | ✓ | – | 6 | **5** |
| KOR (#08) | – | ✓ | ✓ | ✓ | 7 | **6** |
| EXP (#12) | ✓ | – | – | ✓ | 9 | **7** |

(✓ = populated per the parts-list tags: D404 only-EXP; D407 on ITR/ESP/TPE/KOR; D410 on EUR/TPE/KOR; D413
on ESP/KOR/EXP — see `notes/diode-matrix.md`.) **`region_code` 1 is not claimed by any of the 8 documented
variants** — no combination of these 4 diodes' known population tags produces index 1 (D413-only, all
others absent). Either an undocumented 9th variant exists (Icom's public numbering goes to at least `#12`
with gaps at `#04`/`#09`/`#10`/`#11`), or region_code 1 is simply unused in practice. Open.

**JAP note**: Japan (`#01`) isn't in the manual's HF/50/70MHz table and has no D404/D407/D410/D413 tag at
all in the parts list, so by this formula it lands on `region_code` 0 — the same code/table as USA. That's
a real, structural finding, not a guess: Japan's actual distinguishing features (the 4630kHz Emergency mode,
factory-reset display-language default, etc.) are handled entirely by the separate JP-only diodes **D420**
and **D423** layered on top of this same base region_code=0 table, not by a unique region_code of their own
— consistent with everything found tracing D420/D423 in `notes/diode-matrix.md`.

### Per-region_code band tables (raw ROM, before diode overlays)

TX table selector: `tx_band_table_ptrs_by_region_code` (`0x20198a20`, 8 pointers, one per `region_code`).
RX table selector: `rx_band_table_ptrs_by_region_code` (`0x20198a00`). Selection logic: `tx_band_table_build` (0x2003be94)
(TX)/`rx_band_table_build` (0x2003bd80) (RX), confirmed to index purely by `region_code` — see `notes/diode-matrix.md`'s
17th-session section for the full trace. All values below hand-decoded directly from ROM bytes, independently
cross-checked (not taken from any single tool's summary).

| Band | region 0 (USA/JAP) | region 1 (unclaimed) | region 2 (EUR) | region 3 (ITR) | region 4 (ESP) | region 5 (**TPE**) | region 6 (**KOR**) | region 7 (EXP) |
|---|---|---|---|---|---|---|---|---|
| 160m | 1.800-2.000 | 1.800-2.000 | 1.810-2.000 | 1.830-2.000 | 1.810-1.850 | 1.800-1.900 | 1.800-1.825 | 1.810-2.000 |
| 80m | 3.500-4.000 | 3.500-4.000 | 3.500-3.800 | 3.500-3.800 | 3.500-3.800 | 3.500-3.5125 & 3.550-3.5625 | 3.500-3.550 & 3.790-3.800 | 3.500-4.000 |
| 60m | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 | 5.255-5.405 |
| 40m | 7.000-7.300 | 7.000-7.300 | 7.000-7.200 | 7.000-7.200 | 7.000-7.200 | 7.000-7.100 | 7.000-7.200 | 7.000-7.300 |
| 30m | 10.100-10.150 | 10.100-10.150 | 10.100-10.150 | 10.100-10.150 | 10.100-10.150 | 10.130-10.150 | 10.100-10.150 | 10.100-10.150 |
| 20m | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 | 14.000-14.350 |
| 17m | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 | 18.068-18.168 |
| 15m | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 | 21.000-21.450 |
| 12m | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 | 24.890-24.990 |
| 10m | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 | 28.000-29.700 |
| 6m | 50.000-54.000 | 50.000-54.000 | 50.000-52.000 | 50.000-52.000 | 50.000-52.000 | 50.000-50.0125 & 50.110-50.1225 | 50.000-54.000 | 50.000-54.000 |
| **4m (70MHz)** | none | none | **70.000-70.500** | **70.000-70.500** | **70.150-70.250** | none | none | none |

Table addresses (TX): region0 `0x20198ad0`, region1 `0x20198b2c` (byte-identical duplicate of region0's —
not a shared pointer, a separate copy), region2 `0x20198b88`, region3 `0x20198bec`, region4 `0x20198c50`,
region5 `0x20198cb4`, region6 `0x20198d20`, region7 `0x20198d84` (byte-identical to region0 except the
160m lower edge, 1.81 vs 1.80 — the one previously-known region7 quirk, reconfirmed this session). RX table
addresses are identical to TX for regions 5/6 only (`0x20198cb4`/`0x20198d20` again — same restrictive table
used for both directions); every other region's RX is the unrestricted general-coverage table below,
regardless of TX restrictions.

**General-coverage RX table** (`0x2019892c`, used by region_code 0/1/2/3/4/7's RX, and by 5/6's RX too once
D416 unlocks it — see overlays below): `0.030000-29.999999 MHz` + `30.000000-74.800000 MHz` (split into two
segments at the 30MHz boundary, presumably to avoid an exact-equality edge case — otherwise one continuous
0.03-74.8MHz range).

### Diode overlays that turn the raw tables above into as-shipped reality

The raw tables are only half the picture — several diodes adjust or override them at runtime. Full
derivations live in `notes/diode-matrix.md`; summarized here for a single reference:

| Diode | Real-hardware state | Effect |
|---|---|---|
| **D401** | present, all variants | Allows everything above 30 MHz. If absent, no receive or transmit there; the bands below 30 MHz don't change (corrected 2026-12-31, live; it said that every frequency becomes valid) |
| **D402** | **absent**, all documented variants | With D402 absent (the real shipping state), any 40m upper edge strictly between 7.000000-7.300000 MHz gets clamped up to the full 7.300000 MHz — so **region 5 (TPE)'s raw 7.0-7.1 and region 6 (KOR)'s raw 7.0-7.2 both actually ship as 7.0-7.3 MHz**, same as everyone else. The raw-table 7.1/7.2 values above are the pre-clamp numbers, not what real units transmit |
| **D405** | present, all documented variants | Gates a specific ~5.255 MHz point in the RX range table (`rx_band_table_build`) — a narrow RX-side edge-inclusion nuance, not a whole-band exclusion (60m 5.255-5.405 MHz TX is confirmed present in every region's raw table above). Exact real-hardware effect on the single 5.255 MHz point not fully pinned down; see `notes/diode-matrix.md` |
| **D416** | present, all documented variants | With D416 present, RX for region_code 5/6 (TPE/KOR) switches from their own restrictive/channelized table to the same unrestricted 0.03-74.8 MHz general-coverage table everyone else gets — **so real TPE/KOR units get full general-coverage RX despite their narrower, channelized TX allocations shown above** |
| **D419** / **D422** | **both present**, all documented variants | `region_tx_coverage_override_get` (0x2003bd34) selects a *third*, separate "continuous coverage" TX range depending on which of these two is present: D419-only → continuous TX 0.1-74.8 MHz; D422-only → continuous TX 1.6-54 MHz. **On real hardware both are always present together**, so neither override fires and the normal per-region_code table above applies — this pair is very likely the mechanism behind the well-known "open TX" hardware mod (physically removing D422 to leave only D419, unlocking continuous 0.1-74.8 MHz TX) |
| **D420** | JP-only (`#01`) | Gates visibility of the JP-exclusive "4630kHz" Emergency-mode checkbox (forces CW-only TX on 4630 kHz) — checked directly (20th session) against the band-edge/table-selection chain below: no test of this diode exists anywhere in it |
| **D423** | JP-only (`#01`) | Master gatekeeper for a large set of region-conditional menu items/features (`is_feature_enabled_for_region`) plus the factory-reset display-language default — also checked directly (20th session) against the band-edge chain: no test of this diode there either |
| **D417** | EUR/ITR/ESP only (`#03`/`#05`/`#06`) | **Checked directly this session and ruled out as a band-table gate of any kind** (see below) — its actual function is still unknown |

### Region 5/6 identity: TPE (Taiwan) and KOR (Korea)

Derived purely from the diode-presence intersection above (region_code 5 = TPE, region_code 6 = KOR — see
the mapping table), independently supported by the two tables' real content being clearly distinguishable
and each internally consistent:

- **Region 5 (TPE)** is the more restrictive of the two: narrow ~12.5 kHz slices on 80m (two of them) and
  6m (two of them), and 30m trimmed to just its top 20 kHz (10.130-10.150 instead of 10.100-10.150). This
  is a "channelized" shape, not a simple truncated continuous band — the kind of allocation pattern seen
  where amateur use shares spectrum with other licensed services in narrow permitted windows.
- **Region 6 (KOR)** restricts only 160m/80m/40m (160m to a 25 kHz sliver, 80m to two segments — one 50 kHz,
  one 10 kHz — 40m to 7.0-7.2 pre-clamp) but leaves 30m, 6m, and everything above fully open — a
  meaningfully different, less-restrictive shape than region 5's.

**KOR externally confirmed** (see "External verification" below) — Korea's real, published amateur band
plan is 160m `1.800-1.825 MHz` and 80m `3.500-3.550 kHz`, an **exact** match to region 6's 160m row and to
the first of its two 80m segments. **TPE still unconfirmed** — web search turned up no specific, citable
Taiwanese national allocation table for 80m/40m/6m to check the channelized slices against; the diode-
presence derivation (TPE is the only variant with D407+D410 but not D413) is exhaustive and unambiguous, so
confidence stays high, but this one specific piece is not independently verified the way KOR/ITR/ESP now are.

### D417 and the 70 MHz question — ruled out, still unexplained

D417 (populated only on EUR/ITR/ESP — exactly the three 70MHz-unlocked variants) does **not** gate the
4m band, or any other band-table row found so far. `region_code` alone (computed only from D404/407/410/413,
with zero D417 involvement in that computation) fully determines the 70MHz row's presence and content —
confirmed directly against the ROM tables above. The D417/70MHz-country correlation looks coincidental:
Icom populates D417 on the same 3 PCBs that happen to get region_code 2/3/4, not because D417 itself drives
that behavior. D417's real function remains unknown — see `notes/diode-matrix.md`'s 17th session for the
full negative trace and open leads.

### Japan's real band plan exists in ROM — reachable, but through Band Edge Beep, not D420/D423

Japan (`#01`) shares `region_code` 0's raw TX/RX tables with USA (`#02`) — neither diode-populates
D404/D407/D410/D413 — yet Icom's engineers did encode Japan's real, narrower JARL-matching band plan
separately in ROM: **`tx_band_table_jp_narrow_region0_override`** (`0x20198940`, not part of the
region_code-indexed array):

| Band | This table (JP) | region0 (USA/JAP shared table) |
|---|---|---|
| 160m | 1.800-1.875 & 1.9075-1.9125 | 1.800-2.000 |
| 80m | 3.500-3.580, 3.599-3.612, 3.662-3.687, 3.702-3.716, 3.745-3.770, 3.791-3.805 (6 segments) | 3.500-4.000 |
| 60m | *(no entry at all)* | 5.255-5.405 |
| 40m | 7.000-7.200 | 7.000-7.300 |
| 30m–6m | identical to region0 | identical to region0 |

Cross-checked against JARL's own published band plan: 4 of 5 checked 80m segment edges match exactly;
one (`3.662-3.687` here vs. JARL's currently published `3.680-3.687`) differs on the low edge only
(possibly an older JARL revision or an Icom-internal margin, not independently dated). The missing 60m
band and the 7.0-7.2 MHz 40m cap both match Japan's real allocations too.

**Not gated by D420/D423 at the table-selection layer**: `tx_band_table_working_load` (0x2003c20c) (loads this table) branches
purely on `is_region_code_zero()`; `region_band_tables_build` (0x2003c0ec) (builds the "live" TX/RX tables) uses only
`region_code` plus D401/D402/D405/D416 — no D420/D423 test anywhere. The table loads into a *separate*
scratch buffer (`DAT_2003c840`, `0x203de24c`), identically for USA and JAP, whenever `region_code==0`.
**That buffer is the User Band Edge list** (found 2026-12-31): "Band Edge Beep" set to "ON (User)" or "ON (User) & TX Limit"
makes the firmware classify against it, the second also for permission to transmit (`freq_is_out_of_band`, `0x200132f0`). "Reset All Edges" reloads it.
So the narrow Japanese table is only the default content of the user's own list ✅ code.

**The real enforcement path, and the real consumer, both fully traced**:
- **`classify_frequency_to_band`** (`0x20013218`) is a single, widely-used classifier (21 call sites via
  `references_to`, including the user-band-edge setter and a general frequency-validity checker) that
  underlies real, broad frequency validation everywhere in the firmware — its default mode classifies
  against the live TX-table buffer `region_band_tables_build` builds (`0x203d9ff4`); a second mode classifies against
  the User Band Edge buffer (`0x203de24c`, the JP-narrow default) instead. That mode is also used by the
  transmit check `freq_is_out_of_band` (`0x200132f0`) when Band Edge Beep is "ON (User) & TX Limit" 🟢.
- In the beep path, the buffer mode is used by **`band_edge_beep_check_and_fire`** (`0x20017830`,
  called from a per-tuning-tick VFO-frequency-change handler), Icom's real **"Band Edge Beep"** menu
  feature (confirmed via two "Band Edge" ROM strings) — it beeps (`FUN_2000a17c(6)`/`(7)`, a confirmed
  beep-pattern player) when the current frequency's classification changes across two successive calls.
  It only uses the JP-buffer mode when a flag byte (`*(0x203de4cc + 0x22)`) is `> 1`.
- **That flag's trigger is Band Edge Beep's own factory-reset default.** It's the 326-item factory-reset
  defaults table's item code `0x22` (`0x2019174c`, confirmed via its `"Band Edge Beep"` name-field
  string, option strings `"OFF"`/`"ON (Default)"`/`"ON (User)"`/`"ON (User) & TX Limit"`, and
  `reset_apply_item_default`'s literal `if (item_code == 0x22) { *(byte*)puVar3 = 3; }` inside the
  `is_region_code_zero()` branch) — **forced to value `3` whenever `region_code == 0`**, i.e. for both
  USA and JAP hardware alike, not just JAP.

**Closed**: by factory default, Band Edge Beep on any `region_code=0` unit — USA or JAP, undifferentiated
— beeps against Japan's real JARL-matching narrow band segments rather than the plain contiguous
USA-shaped table, and blocks transmit outside them ✅ ([calibration.md](calibration.md)), because both the beep-mode default and the JP-table selection key off the identical
`region_code == 0` test. **D420 and D423 play no role anywhere in this chain.** The user can change the
setting away from mode 3 via the normal settings UI like any other item — this is a factory default, not
a hard-coded permanent state. Full narrative (the multi-session search for the flag's writer, including a
ruled-out "50+ literal-pool copies" brute-force approach) in the history file.

### External verification (19th session)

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

### Open questions

1. **Region_code 1's owner is unknown** — no documented variant's diode tags produce it. Undocumented 9th
   variant, or genuinely unused? The gap in Icom's public Version# numbering (`#04`/`#09`/`#10`/`#11` never
   seen) is suggestive but unconfirmed.
2. ~~Region 4 (ESP)'s exact band-plan fingerprint hasn't been cross-checked~~ — **resolved, 19th session**,
   see "External verification" above: exact match to Spain's real, current 70.150-70.250 MHz allocation.
   `region2`=EUR/`region3`=ITR is also now resolved the same way (Italy's real 1.830 MHz 160m edge is an
   exact match to region 3, and is the *only* difference between region2/region3's tables).
3. **Region 5 (TPE) identification** — solid by diode-presence derivation, region 6 (KOR) now externally
   confirmed on two bands (see above), but TPE itself still has no independent national-band-plan check —
   the one piece of this file's identifications still resting on derivation alone.
4. **D405's exact real-hardware effect** on the single ~5.255 MHz RX edge point is still a narrow,
   unresolved nuance (see `notes/diode-matrix.md`) — doesn't affect anything in this file's tables, which
   are all TX-side or the unrestricted general-coverage RX range, but worth closing for completeness.
