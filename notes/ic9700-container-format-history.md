# IC-9700 firmware container format — full session history

Full narrative and evidence trail behind [notes/ic9700-container-format.md](ic9700-container-format.md),
which carries only the current-state summary and open questions. Kept verbatim for the exact reasoning,
offsets, and negative results behind each conclusion — this is a genuine cold-start effort with no prior
art, so the specific things already ruled out matter as much as what's confirmed.

## Initial recon (unresolved at the time, still unresolved)

**Status: cold start, not cracked.** Unlike the IC-7300 side of this repo,
there was no prior art to lean on here — no existing unpacker script, no
pre-decompressed reference image, nothing in `firmware/9700/`
except raw `.dat`/`.zip` release files (confirmed by search). This note
exists so a future session doesn't repeat the same dead ends.

Files examined: `9700J150.dat` (Japan, 15,613,952 B) and `9700E150.dat`
(Europe, 15,629,913 B), the two SD-card update images for the IC-9700 —
a separate product line from the IC-7300. **Main CPU confirmed as
Renesas RZ/A1 series (R7S721001VCBG), same Cortex-A9 family as the
IC-7300's R7S721000** — see [[ic9700-hardware]] for the full parts list
and why this container almost certainly packs firmware for multiple
chips (main CPU + FPGA + separate MCU + DSP), not just one image.

### What's confirmed

- **Header struct differs from IC-7300's**, not just shifted — at the
  offset where IC-7300 has numeric `size1..size7` fields (`0x10` +),
  IC-9700 embeds a literal ASCII substring `"3.623.27"` (a build-tool
  version, presumably) at `0x14`. IC-7300's `0x1002c` body-length field
  reads as garbage here (4.2 billion) — confirms the whole struct shape
  moved, this isn't a simple offset translation job.
- **J and E variants are byte-identical from `0x1000` to `0x10000`** —
  same "common header/boot region shared across regional variants"
  pattern as IC-7300's `base.dat`, confirmed via block-level diff.
- Unlike IC-7300's `base.dat` (mostly real ARM bootloader code across
  its 66000 B), **this shared `0x1000`–`0x10000` region is almost
  entirely flash-erase-style filler** — a smooth decrementing byte-value
  ramp (`2b 2a 29 28 ... 00 ff fe fd ...`, wrapping mod 256), not real
  content. Verified precisely by walking 256-byte blocks and checking
  for continuation of the ramp from the previous block's last byte.
  Only two small islands of genuine high-entropy content break the
  ramp:
  - `0x4038`–`0x48c8` (~2193 bytes) — high entropy, no readable strings,
    no recognizable ARM/Thumb instruction patterns found by inspection.
    Isolated placement in an otherwise near-empty region + high entropy
    is more consistent with an embedded **signature or certificate**
    than boot code — IC-9700 (2019) postdates the IC-7300 and may have
    added real update-signing IC-7300 never had (see
    [[firmware-update]] for the 7300's confirmed no-signature, MD5-only
    mechanism — worth checking whether 9700 differs here, since a
    header-adjacent isolated crypto-sized blob is exactly what real
    signing would look like). **Not confirmed, just the best-fitting
    hypothesis at the time** — see the cross-version comparison below,
    which ruled this out.
  - `0x4f38`–`0x4f3f` (8 bytes) — smaller high-entropy fragment, purpose
    unknown.
  - Both islands are within the J/E-shared region, so whatever they are,
    they're common to both regional variants.
- **Real "body" content starts at `0x10038`** (right after the ramp
  filler ends) — high entropy, presumably compressed and/or encrypted.
- Also present in the shared header: a value `0x800000` (8388608)
  appears as a literal field in both J and E headers, **and** a
  block-level J/E diff shows the two variants come back byte-identical
  again at exactly that same offset (`0x800000`) after a large
  region-specific stretch (`0x10000`–`0x2a6000` differs, `0x2a6000`–
  `0x800000` is identical again) — strong evidence `0x800000` is a real
  fixed-slot boundary constant, same design idiom as IC-7300's hardcoded
  chunk offsets (see [[container-format]]).

### What's NOT resolved — the actual blocker

Tried decompressing at `0x10038` (and every 4-byte-aligned offset from
`0x10000`–`0x10040`) with IC-7300's exact Okumura LZSS parameters
([[decompression-lzss]]) — degenerate, mostly-zero output every time,
not plausible. Also tried structural variants at `0x10038`: inverted
literal/match control-bit polarity, swapped match offset/length byte
order, alternate window sizes and initial ring-buffer cursor positions.
None produced plausible output. So either:
- the compression algorithm itself differs from IC-7300's (used a
  different vendor library, or Icom changed it for this product line),
  or
- the real body doesn't actually start at `0x10038` and the true offset/
  length field lives somewhere not yet identified in the new header
  shape.

**No way to resolve this from the `.dat` file alone.** The code that
would actually decompress this container lives inside the *device's own
already-installed firmware* (exactly parallel to how IC-7300's update
logic lived in `body.bin`, not in the update `.dat` itself — see
[[firmware-update]]) — which is precisely the thing we can't reach
without cracking the compression first. There's no shortcut through
"load the `.dat` into Ghidra and find the decompressor" — the
decompressor isn't in this file. Confirmed no existing IC-9700 firmware
dump, JTAG access, or any other route to the installed firmware exists
yet.

## Cross-version comparison (2026-08-27, all 37 known releases)

Checked all available `.dat` files: J102, J103, J105, J106, J110, J111,
J113, J120, J121, J124, J130–J132, J140–J144, J150 (19 files) and E105,
E106, E110, E111, E113, E120, E121, E123, E124, E130–E132, E140–E144,
E150 (18 files) — every version in `firmware/9700/`.

- **Container layout is byte-identical in shape across all 37 releases**
  spanning 2019–2025: same ramp-filler region, same island positions
  (`0x0`–`0x200`, `0x4038`–`0x48c8`, `0x4f38`-ish, real body starting at
  exactly `0x10038` in every single file), same `0x800000` slot-boundary
  constant. This is now a confirmed structural fact, not a
  single-version guess — worth trusting for any future unpacker attempt.
- **The `0x4038`–`0x48c8` blob (2193 bytes) is byte-for-byte identical
  (same SHA-256) in all 37 files**, both regions, across 6 years of
  releases. This rules out the "per-release signature" hypothesis from
  the initial recon — a real signature over changing firmware content
  would necessarily differ release to release. More consistent with a
  fixed embedded key, certificate, or lookup table used the same way
  every time.
- The `"N.NNN.NN"`-shaped build-tool version string at `0x14` (e.g.
  `3.623.27`) changes release to release and tracks consistently between
  matching J/E release pairs (e.g. both J140–J144 and E140–E144 show
  `3.623.27`) — genuine toolchain version tracking, not per-region.

**Tried and inconclusive**: seeded the LZSS ring buffer (at `0x10038`)
with the constant blob instead of Ghidra's/IC-7300's zero-init, on the
hypothesis that it might be a decompression seed rather than just inert
data. Output looked less degenerate by crude printable-ratio/repetition
metrics, but inspecting it directly showed why: it's mostly the seed
blob's own bytes being echoed back through match-copies, not genuinely
decoded content — an artifact of the test method (any structured
non-zero seed will score better on those metrics without actually being
correct), not real evidence for the seed hypothesis. Don't treat this as
a lead without a better validation method (e.g. checking for a
plausible ARM vector table shape, not just entropy/printable-ratio).

## Trailer / footer structure (2026-08-27)

Every one of the 37 files ends with a small structured plaintext footer,
found by inspecting raw tail bytes (not by trusting a printable-ASCII
regex — that gave false positives from coincidental byte values earlier
in this same investigation, worth remembering as a recurring trap with
this dataset). Exact layout, working backward from EOF:

```
... <6 bytes, "build family" field, see below>
    <4 ASCII bytes, "N.NN" version-ish field, e.g. "5.43">
    "-" <region letter, 'J' or 'E'> "001.00-0009"
    <1 non-printable byte (0x13)>                    -- EOF
```

- The `"N.NN"` field (e.g. `3.12` → `5.43` across J102 → J150) increases
  roughly monotonically with release order but isn't pure decimal — one
  value is `"3.8A"`, using a hex letter. Some kind of build/spec counter,
  not decoded further. **Confirmed identical between matching J/E pairs**
  at the same release (e.g. J150 and E150 both show `5.43`).
- The **6 bytes immediately before that field are identical across
  groups of releases that share the same underlying build** — e.g.
  E106/E110/E111/J106/J110/J111 (six files, both regions, three point
  releases) all share the exact same 6 bytes, while E113/J113 (a
  different build) share a different constant. **Initially misread this
  as tracking absolute file size** (sizes happened to cluster the same
  way for several groups) — checked properly and that's wrong: J and E
  files in the same group have *different* absolute sizes, so it's not
  a size-derived value. More consistent with a genuine build-ID stamp
  written once per internal Icom build and carried through unchanged
  across cosmetic re-releases/regional repackaging, similar in spirit to
  a git commit hash baked into every artifact of one build.
- **Not a whole-file checksum**: confirmed full-file SHA-256 differs
  between files sharing the same 6-byte value (their content genuinely
  differs — the version field alone proves that), and tried CRC32 of
  the file size (LE and BE encodings) against the field with no match.
  Whatever function produces these 6 bytes, it isn't simply "checksum of
  the whole file" or "derived from the size" — not resolved further.
- No standard compression magic bytes anywhere in the file (checked
  gzip/bzip2/xz/zstd/lz4/zip/zlib headers — zero genuine hits; the
  handful of 2-byte "zlib header" coincidences found are just noise in
  high-entropy data, not real headers).

## Compression algorithm: broad LZSS-family sweep, all negative (2026-08-27)

Systematically tried decompressing at `0x10038` across every combination
of: window size (`0x800`/`0x1000`/`0x2000`), minimum match length
(2/3/4), initial ring-buffer cursor (start/end-relative/last-byte),
literal-vs-match control-bit polarity, match offset/length byte order,
and control-bit read order (LSB-first vs MSB-first) — **216 total
combinations, using entropy + byte-repetition as a materially better
plausibility check than the crude printable-ASCII-ratio scorer used in
the initial recon session**. Genuine decoded ARM code should land around
4.5–7.0 bits/byte entropy with low single-byte repetition; **zero of the
216 combinations landed in that range.** This is a real negative result,
not just "didn't get lucky" — strongly suggests either:
- a fundamentally different compression family (not a sliding-window
  LZ77/LZSS token scheme at all), or
- a whitening/XOR pass over the compressed byte stream that must be
  undone *before* any LZSS-style decode would produce sane output —
  which would also give the constant `0x4038`–`0x48c8` blob (see above
  in this file) a concrete functional role as an XOR key/keystream
  rather than inert data or a ring-buffer seed.

  **Tested and also negative**: XOR-whitened the compressed stream with
  the blob as a repeating keystream, across all 2193 possible byte
  rotations of the blob, then ran standard LZSS on each — zero produced
  plausible output (same entropy/repetition check as above). Combined
  with the buffer-seed test also being inconclusive/unproductive, the
  blob-as-decompression-key idea has no supporting evidence at this
  point despite being a reasonable guess from its position and
  constancy. Don't re-try XOR-with-blob variants without a new reason to
  suspect them.

## If picked up again

Realistic paths forward, roughly in order of promise:
1. Check whether the compression scheme is shared with *other* Icom
   radios that might already have public dumps/tools (this container
   format idiom — version string + size table + fixed slots — might not
   be IC-7300-specific; worth a web search for other Icom firmware RE
   projects before assuming this needs solving from scratch again).
2. More systematic brute-force over LZSS-family parameter space
   (different min-match-length, different control-byte read order,
   different match encoding bit widths) rather than the handful of
   variants tried above.
3. If the `0x4038`–`0x48c8` blob really is a signature, its size/format
   might be identifiable (RSA modulus size, ECDSA, etc.) and could hint
   at the vendor toolchain/era, which might in turn narrow down what
   compression library they'd have paired it with. (Weakened by the
   cross-version finding that it's byte-identical across 37 releases —
   a real per-build signature would vary — but the format-identification
   idea itself still stands regardless of what the blob turns out to be.)
4. Actual IC-9700 hardware access (JTAG, if a unit is available) to dump
   installed firmware directly, bypassing the update-container problem
   entirely — same approach as the IC-7300 JTAG plan in
   [[hardware-debug-access]], but for a different radio.

This was a "quick tangent" that turned out to need a genuine cold-start
RE effort, not a quick adaptation of the existing IC-7300 tooling — flag
that honestly if resuming, rather than treating it as a small follow-up.

## Another go at the compression, 2026-08-30: zlib ruled out, but a real structural breakthrough instead

User's ask, after an intermission probing the live IC-9700 over the network: pick this thread back up,
we have both EN and JP versions of many releases to work with (all 37 already on disk, unchanged from the
earlier cross-version sweep).

### zlib/raw-DEFLATE: a well-motivated new hypothesis, thoroughly checked, negative

New reason to suspect zlib specifically that didn't exist during the original 216-combination LZSS-family
sweep: a completely separate investigation this same day found **real, genuine zlib deflate/inflate code
embedded in the IC-7300's own firmware** (see [[kernel-rtos-history]]'s SLV5/graphics-stack thread — a
higher-level wrapper's error strings like "unexpected zlib return code" plus zlib's own verbatim internal
algorithm error strings, both found in `body.bin`). Since Icom's toolchain evidently uses zlib somewhere in
this era, and the IC-9700 postdates the IC-7300, it's a reasonable guess IC-9700's update container might
use it too — especially since "no standard compression magic bytes" was already established (a **raw**
DEFLATE stream, without the 2-byte zlib wrapper header, has no magic bytes at all, so that earlier check
wouldn't have ruled this out).

Checked properly with Python's `zlib` module against `9700J150.dat`:
- A clean 64KB-wide offset sweep (`0x10000`-`0x20000`, every byte offset) for plain raw-DEFLATE, requiring
  >4KB of clean decoded output: **zero candidates**.
- XOR-whitening the compressed stream against the constant blob (`0x4038`-`0x48c8`) across all 2192 byte
  rotations, at the confirmed real body-start offset (`0x10038`): **zero candidates** producing more than a
  trivial/degenerate decode. (One single-rotation hit at a different offset turned out to be a classic false
  positive — `eof=True` after only 64 bytes of a highly repetitive 5-byte pattern, exactly the kind of
  degenerate result this file's own earlier notes already warned about.)

**Real, thorough negative.** Not worth retrying without new evidence — recorded so a future session doesn't
redo this exact test.

### The actual breakthrough: real header fields never noticed before, and many more component boundaries than known

While double-checking the zlib test's target offset by eye, did a plain hex dump of the file header
(`0x0`-`0x40`) that the original cold-start session never happened to render this way. Found two 4-byte
fields at `0x30`/`0x34` sitting in what had previously been assumed to be inert space between the
already-known `0x14` version string and the `0x1c` `0x800000` constant — nobody had looked at `0x30`-`0x3f`
as structured numeric fields before.

**Checked across all 37 releases, not just eyeballed on one file**:
```
9700E106.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6b2  @0x3c=0x569cdaee
9700E110.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6b7  @0x3c=0x569cdaee
9700E111.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6b1  @0x3c=0x569cdaee
9700J106.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6b7  @0x3c=0x569cdaee
9700J110.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6ac  @0x3c=0x569cdaee
9700J111.dat  @0x30=7217626 (0x6e21da)  @0x34=9267776 (0x8d6a40)  @0x38=0x4a60d6b6  @0x3c=0x569cdaee
```
This exact six-file group is **the same build-family grouping already established from the footer's 6-byte
build-ID stamp** in the original cold-start session — `@0x30`/`@0x34` track it perfectly, varying together
release-to-release (roughly with overall file size) while `@0x38` varies even within an identical-build
group (checksum-shaped: constant high 3 bytes `0x4a60d6`, only the low byte differs, narrow range) and
`@0x3c` never varies at all across any of the 37 files (`0x569cdaee` everywhere — same "fixed constant"
character as the already-known blob).

**Tried using `@0x30`/`@0x34` as real candidate {compressed, decompressed} sizes for the IC-7300's own LZSS
decoder** (`tools/icom_fw/lzss.py`, which supports a target `out_len` and reports bytes actually consumed):
neither assignment (`out_len=@0x34`/expect consumed≈`@0x30`, or the reverse) produced a real decode — output
starts with a long run of zero bytes (a classic degenerate-ring-buffer-echo signature, not real content) and
consumed byte counts don't match either candidate. A cleaner, more targeted negative than the original
216-combination blind sweep, but still negative — these fields probably describe something real, just not
"feed directly into IC-7300's own LZSS with these as sizes."

**The bigger find**: swept the *entire* file (not just the header) for the same flash-erase-style
decrementing-byte-value ramp pattern already known from the header, using a proper run-detection scan rather
than assuming it only exists near the start. Found large (thousands-of-bytes) ramp regions — real component
boundaries, not noise — ending at:
- `0x10038` (already known — this is where "the body" was always assumed to start)
- `0x3f0038` (**new**)
- `0x400038` (**new** — only `0x4000`/16KB past the previous one)
- `0x7f0038` (**new**)
- `0x7fc038` (**new**)
- `0x800028` (already known as the J/E-convergence boundary, `0x800000`, but its own short ramp/header shape
  hadn't been individually characterized before — see below)

Every one of these breaks its ramp with the identical tail bytes `fb fa f9 f8 f7 f6 f5 f4` — matching the
main header's own ramp-end exactly — then a short region of structured-looking bytes before real
high-entropy content resumes, the same shape as the already-documented `0x800000` boundary. **This
completely changes the picture from "one big compressed blob from `0x10038` to somewhere past `0x2a6000`,
converging with the other region again at the already-known `0x800000` slot boundary" to "a container
segmented into at least 5-6 pieces"**, most plausibly one per physically-separate chip needing its own
firmware/bitstream image — directly analogous to the IC-7300's own already-solved multi-component update
container ([[multi-cpu-images]]) and consistent with [[ic9700-hardware]]'s chip list (main CPU, Cyclone V
FPGA, STM32 MCU, TMS320C55x DSP — four independently-programmable components, a very natural fit for
~5 boundaries marking ~4-5 segments).

**Strongest single piece of evidence this session**: dumped the bytes immediately following each ramp's end
and found `0x400038` and `0x7f0038` share an **identical** 13-byte sequence
(`11 13 14 14 15 04 28 19 19 1e 1f 3c`) despite being over 4MB apart in the file. This is not coincidental
noise in two independent high-entropy regions — it's direct evidence of a **fixed, repeating per-component
header/descriptor template** reused at multiple points in the file. `0x3f0038`'s and `0x7fc038`'s own
post-ramp bytes look different from this pair and from each other — not yet characterized, a natural next
step (do they also match some other template, or is each genuinely distinct?).

**Where this leaves the thread**: compression is still not cracked, but the container's true shape is now
understood to be meaningfully more complex than previously documented, with a concrete, well-evidenced lead
(the repeating header template) that a future session could decode without needing to solve the compression
first — knowing the real component boundaries and having a byte-identical template to compare against other
occurrences is a solid, self-contained next step. See [[ic9700-container-format]] for the condensed current
state.

## Correction, same day: the "5-6 component boundaries" framing was wrong — here's what's actually there

Re-checked the ramp-boundary finding above against 4 different releases spanning the full 2019-2025 range
(`J102`, `J124`, `J150`, `E150`) before building further on it, the same discipline that caught the RIIC
xref-tool mislabeling in an earlier session. **Every single ramp offset, run-length, and post-ramp byte
sequence found above is byte-for-byte identical across all four files, including the oldest vs. newest.**
That's a direct contradiction of "these mark where per-release firmware for a different chip lives" — fixed,
non-version-specific content can't be a per-release component boundary. The `0x400038`/`0x7f0038` 12-byte
template match is still real (confirmed, not coincidental), but it's a fixed template at fixed locations,
not evidence of per-chip segmentation.

**Found what actually varies, by going back to first principles**: direct byte-level diff of `9700J102.dat`
(oldest, 2019) against `9700J150.dat` (newest, 2025) in 4KB blocks from `0x10038` onward, collapsed into
contiguous differing ranges:
```
0x10038 - 0x2a6038   (2,711,552 bytes)   -- matches the already-known J/E-divergence boundary almost exactly
0x800038 - 0x801038  (4,096 bytes)        -- component 2's own small per-release header/version field
0x802038 - 0xee3038  (7,213,056 bytes)    -- a second large varying region, never noticed before
```
Everything else — including all of the "5-6 boundary" ramp regions from the earlier (wrong) framing, and
the large stretch `0x2a6038`-`0x800038` — is completely fixed across every release tested. So is the region
right after `0xee3038` up to close to EOF (the small remaining difference there is already-understood
footer content — build-ID stamp and version string, not a new mystery).

**This directly explains `0x30`'s value** (≈7.2-7.3M, varying release to release, tracking the known
build-family grouping): it's within ~0.2% of the measured size of the *second* varying region
(7,213,056 bytes measured at 4KB granularity vs. `0x30`'s ~7,225,222 for this same release) — a much better
fit than my own first guess that it described component 1. Checked `0x34` and component-1's real size
(2,711,552 = `0x296000`) against the header too — no match, so `0x34`'s exact role is still open.

**Tried compression against this newly-found second component too** (confirmed real start `0x800038`, not
guessed): both IC-7300's exact LZSS parameters and raw-DEFLATE, same as component 1 — both negative.
Checked entropy of both components at a large-enough sample (256KB) to be meaningful: both converge to
~7.999 bits/byte, indistinguishable from each other — the entropy angle doesn't help tell them apart or
support any particular hypothesis about which is more "compressed" vs. "encrypted."

**Updated working picture**: this container has exactly two real, per-release-varying regions — a ~2.7MB
one (`0x10038`, very likely main CPU firmware, matches the existing J/E-divergence fact) and a ~7.2MB one
(`0x800038`, newly found) — separated and followed by large fixed, non-varying stretches whose purpose is
still unclear (reserved space? a genuinely frozen secondary image nobody has updated in 6 years?). The
second region's size is much larger than a typical MCU/DSP firmware image and matches the right order of
magnitude for an FPGA configuration bitstream — [[ic9700-hardware]] already documents a Cyclone V
(`IC7601`) on this board — making "component 2 = FPGA bitstream" a reasonable working hypothesis, but this
is a size argument only, not independently confirmed (the real Cyclone V part's actual bitstream size
hasn't been checked against the measured ~7.2MB).

Recorded here as a visible correction rather than silently editing the earlier entry, per how this project
tracks mistakes — the ramp-sweep technique itself was sound and did find something real (the fixed
template), just not what it was first read as.

## Ground truth arrives: live radio version readout, then Icom's own published history (2026-08-30)

The user plugged their own IC-9700 into the network for an unrelated side-thread (network port probing —
not covered in this repo) and, in the course of that, read off the
radio's own firmware-info screen: **Main CPU 1.50, Sub CPU 1.00, Front CPU 1.00, FPGA Program 1.08, FPGA
Data 1.00, DV DSP 1.10**. This was the single most valuable fact this thread had received since its cold
start — up to this point, every "component" claim in this file was inferred purely from byte-diffing
patterns and size arguments, with no independent confirmation that the container really carries 6 (not 2,
not "5-6 boundaries") separately-versioned sub-images, or of what any of their real names are. The `1.50`
Main CPU reading also immediately confirmed the naming-convention guess: `J150`/the newest file in this
project's dataset is exactly this radio's currently-running version, so the file-naming scheme (`Jnnn`/
`Ennn`) directly encodes Main CPU version — not a coincidence, a real 1:1 mapping.

Given a real 6-component structure and a way to read one real version snapshot, the obvious next move was
to get many snapshots across the product's release history rather than just one. The user provided three
Icom support-page URLs to fetch (both the EN/EUR/USA `icomjapan.com` page and the JP `icom.co.jp` page for
the IC-9700, plus later an equivalent IC-7300 page): each release's row on these pages expands to show the
full post-update version of every component, not just the headline Main CPU version.

**A tooling lesson surfaced immediately**: the first WebFetch attempt at pulling individual per-release
detail-page URLs (to check whether *those* pages had even more granular data) had the underlying fetch
model **fabricate a URL** — `https://www.icom.co.jp/support/firmware_driver/4424/` — following what looked
like a plausible numbering pattern rather than reporting a real link it had seen; this returned a 404. Fixed
by re-prompting explicitly: "reproduce the raw markdown link syntax exactly as it appears... do not
construct, guess, or infer any URL... if no real hrefs are present, say so explicitly instead of guessing a
pattern." That got real relative URLs back correctly. Worth remembering for any future scrape of this kind:
**WebFetch must be explicitly told not to construct URLs**, or it will pattern-match a plausible-looking one
that doesn't exist. (Also worth noting the two Icom domains are different real sites, not a typo: EN/global
support lives on `icomjapan.com`, JP-market support on `icom.co.jp`.)

With that fixed, both pages came back cleanly. Combined (the JP page additionally listing two very early
2019 releases, v1.02 and v1.03, since removed from the EN page but still present as actual files in this
project's local archive), this gave **all 20 publicly documented IC-9700 releases (v1.02 through v1.50)**,
each with a full 6-component version breakdown and release date — now recorded as the version table in
[[ic9700-container-format]].

**Validation result**: cross-referencing this official data against the byte-diffing findings already in
this file (the "component 2 changes at only 7 of 18 consecutive-release transitions" result, from the
7-of-18 check earlier in this thread) produced a **perfect, zero-discrepancy match** — every one of the 7
byte-diff-detected "changed" transitions corresponds to a real FPGA Program and/or DV DSP version bump in
Icom's own changelog, and all 11 "unchanged" transitions correspond to both staying flat (checked
specifically: `J140`-`J144`-`J150` all show FPGA `1.08`/DSP `1.10` on both sides, matching the found freeze;
`J130`-`J132` all show FPGA `1.07`/DSP `1.06`, also matching). This is about as strong a confirmation as
static byte-diffing methodology can get without device access — an entirely independent, officially-published
dataset agreeing with a from-scratch reverse-engineered structural claim on every single checkable point
across the product's full 2019-2025 public history.

**Follow-up attempt: isolating FPGA Program's byte range from DV DSP's inside "component 2"**. With the
official table in hand, two adjacent transitions were picked as isolation tests: `E121→E123` (DV DSP bumps
`1.05→1.06`, FPGA Program unchanged) and `E123→E124` (FPGA Program bumps `1.06→1.07`, DV DSP unchanged) —
the idea being that a diff localized to only one of these transitions should mark that one component's real
byte range. This didn't cleanly work: checking actual file sizes for the three releases involved
(`E121`=15,626,632 bytes, `E123`=15,626,956 bytes, `E124`=15,628,630 bytes) confirmed they're all slightly
different sizes from each other. In a straightforwardly-concatenated container, a size change in one
component shifts the byte offset of everything packed after it — so a diff against `E121→E123` came back
spanning almost the entire component-2 bundle (`0x806038`-`0xedf038`), far too broad to be DV DSP's image
alone, and is much more likely dominated by this shift artifact than by DV DSP's real footprint.
`E123→E124`'s diff was more localized (a small 4KB stub, three small clusters totalling ~94KB around
`0x8e0038`-`0x8fa038`, then a large tail `0x9ca038`-`0xedf038`) but its own large tail likely still includes
shifted content rather than being purely FPGA Program's real range. **Net conclusion**: real, separable
sub-component boundaries clearly exist inside "component 2" — the official data proves both components
really do version independently — but a raw fixed-offset byte-diff can't cleanly isolate them while overall
file sizes vary release to release. The fix isn't a different diff strategy so much as accounting for the
size delta explicitly first (find where bytes were actually inserted/removed, re-align everything after that
point, then diff) — not yet implemented, now the top item on [[ic9700-container-format]]'s "if picked up
again" list.

**Also fetched, on the user's request, the equivalent IC-7300 EN support page** (a check of the already
long-settled IC-7300 side of the project against Icom's own public data, not a new investigation) — see
[[firmware-versions]] for what that turned up: initially a minor discrepancy (the EN page lists only 9
releases, v1.12-v1.42, missing v1.11 despite v1.11 being a real file in this project's own archive),
resolved by fetching the JP page too — v1.11 is there (2016/02/18, the oldest entry on that page), same
"JP page keeps older history the EN page has trimmed" pattern already seen on the IC-9700 side (v1.02/v1.03).
Also confirmed the "other entries" the user had spotted at the end of the EN page are unrelated IC-PW2
(linear amplifier) firmware listings sharing the same page layout, not an IC-7300 data problem.

## The current-state note as it was until 2026-12-31 (before the format was known)

Moved here unchanged when the format was solved. Its size fields and part borders were right; what it calls ramps is packed erased flash, and the "constant blob" at 0x4038 is the boot loader.

See [notes/ic9700-container-format-history.md](ic9700-container-format-history.md) for the full
narrative, offsets, and negative results behind every finding below.

Separate product line from the IC-7300, genuine cold-start effort — no prior art, no existing
unpacker, nothing in `firmware/9700/` except raw `.dat`/`.zip` release files. Main CPU
confirmed as Renesas RZ/A1 series (R7S721001VCBG), same Cortex-A9 family as the IC-7300's
R7S721000 — see [[ic9700-hardware]].

**Ground truth, read directly off the user's own live IC-9700 (2026-08-30)** — the radio's own
firmware-info screen lists **6 independently-versioned components**: Main CPU 1.50, Sub CPU 1.00,
Front CPU 1.00, FPGA Program 1.08, FPGA Data 1.00, DV DSP 1.10. This is the single most important
fact this thread has had since the cold start — it confirms the container really does bundle
multiple independently-updated sub-images (not 2, not "5-6 boundaries" — see the corrections below),
and that three of them (Sub CPU, Front CPU, FPGA Data) have **never been revised past their initial
v1.00** as of this radio's current firmware.

**Then independently confirmed and massively extended via Icom's own public support pages**
(`icomjapan.com`/`icom.co.jp`, both the EN/EUR/USA page and the JP page — the JP page additionally
listed 2 early-2019 releases, v1.02/v1.03, since removed from the EN page but still present in this
project's local file archive): every one of the 20 publicly documented IC-9700 firmware releases
(v1.02 through v1.50) has its own page listing the exact post-update version of **all 6 components**.
This directly confirms the release-file naming convention (`J102`...`J150`, `E105`...`E150`) *is* the
**Main CPU version number** (`J150` = Main CPU v1.50) — Main CPU is the only component that increments
on every single release without exception, and the newest file in this project's dataset (`J150`)
exactly matches the version currently running on the user's own radio. Full per-release table below.

| Version | Date | FPGA Program | DV DSP |
|---|---|---|---|
| 1.02 | 2019/02/08 | 1.01 | 1.00 |
| 1.03 | 2019/03/08 | 1.02 | 1.01 |
| 1.05 | 2019/03/29 | 1.02 | 1.01 |
| 1.06 | 2019/04/19 | 1.03 | 1.02 |
| 1.10 | 2019/06/07 | 1.03 | 1.02 |
| 1.11 | 2019/06/14 | 1.03 | 1.02 |
| 1.13 | 2019/08/30 | 1.04 | 1.03 |
| 1.20 | 2019/10/11 | 1.05 | 1.04 |
| 1.21 | 2019/12/13 | 1.06 | 1.05 |
| 1.23 | 2020/04/03 | 1.06 | 1.06 |
| 1.24 | 2020/05/22 | 1.07 | 1.06 |
| 1.30 | 2021/02/26 | 1.07 | 1.06 |
| 1.31 | 2021/07/09 | 1.07 | 1.06 |
| 1.32 | 2022/08/05 | 1.07 | 1.06 |
| 1.40 | 2023/03/22 | 1.08 | 1.10 |
| 1.41 | 2023/04/06 | 1.08 | 1.10 |
| 1.42 | 2023/05/18 | 1.08 | 1.10 |
| 1.43 | 2023/07/21 | 1.08 | 1.10 |
| 1.44 | 2023/09/15 | 1.08 | 1.10 |
| 1.50 | 2025/08/21 | 1.08 | 1.10 |

(Sub CPU/Front CPU/FPGA Data omitted — confirmed `1.00` in every single one of these 20 releases,
never once revised across the product's whole public history to date.)

### Confirmed structural facts (checked across all 37 known releases, J102–J150/E105–E150)

- Header differs from the IC-7300's shape entirely (not just shifted) — embeds a literal ASCII
  build-tool version string (`"3.623.27"`-shaped) at `0x14` instead of IC-7300's numeric
  `size1..size7` fields.
- **Two previously-unexamined 4-byte fields at header offset `0x30`/`0x34` are genuine, real
  size-shaped values** (2026-08-30) — confirmed by checking all 37 releases: both vary with actual
  release content and track **exactly** with the already-known build-family grouping from the
  footer (e.g. E106/E110/E111/J106/J110/J111 all show the identical pair, matching their shared
  6-byte footer build-ID). `0x30` ≈ 7.2–7.3M, `0x34` ≈ 9.2–9.3M — plausibly a
  {compressed, decompressed} size pair for a sub-component, not yet confirmed (an LZSS decode
  attempt using these as a target size, see below, didn't validate it). A third field at `0x38` has
  a **constant high 3 bytes** (`0x4a60d6`) with only the low byte varying per-build in a narrow
  range — checksum-shaped, not decoded. A fourth field at `0x3c` (`0x569cdaee`) is **byte-identical
  across all 37 releases**, the same "fixed constant" character as the already-known blob below.
- A structured plaintext footer at EOF in every file: a 6-byte build-ID stamp (identical within a
  build across regional/point releases, e.g. shared by E106/E110/E111/J106/J110/J111), a `"N.NN"`
  version-ish field that increases roughly monotonically release-to-release, then
  `"-{J|E}001.00-0009"`. Confirmed **not** a whole-file checksum or size-derived value.
- **Correction, same day**: an earlier pass this session read a sweep for the ramp-filler pattern
  across the whole file (finding large ramp regions ending at `0x10038`, `0x3f0038`, `0x400038`,
  `0x7f0038`, `0x7fc038`, `0x800028`) as "5-6 per-chip component boundaries." **Checked properly
  against 4 different releases (J102/J124/J150/E150) and that's wrong**: every one of those ramp
  offsets, run-lengths, and post-ramp bytes is **byte-for-byte identical across all of them**,
  including the oldest (2019) vs. newest (2025) release. Fixed, non-version-specific content can't
  be a "component boundary" marking where per-release firmware for a different chip lives — it's
  more likely inert reserved space or a genuinely frozen sub-image nobody has updated in 6 years.
  `0x400038` and `0x7f0038` do share an identical 12-byte sequence after a 4-byte varying prefix
  (`11 13 14 14 15 04 28 19 19 1e 1f 3c`) — real, not coincidental — but this is a fixed template
  occurring at fixed locations, not evidence of per-release content there.
- **What actually varies release-to-release, found by direct byte-level diffing of the oldest
  (2019, `J102`) against later releases rather than trusting the ramp-sweep's framing**: exactly
  **two** real, per-release-varying regions — `0x10038`–`0x2a6038` (~2.71 MB, matches the
  already-known J/E-divergence boundary almost exactly) and **`0x800038`–`~0xee3038`
  (~7.2 MB, newly found)** — separated and followed by large stretches that are completely fixed
  across every release. `0x30`'s ≈7.2–7.3M value from the point above now has a much better-supported
  candidate meaning: **the size of this second, larger varying region**, not the first — a coarse
  4KB-granularity diff of that region measured ~7,213,056 bytes, within ~0.2% of `0x30`'s value
  (exact byte-level boundary not yet pinned down). Both real, per-release regions read as maximally
  high-entropy either way (~7.999 bits/byte at a 256KB sample) — no entropy-based distinction
  between them, that avenue is a dead end for telling them apart.
- Given the second region's size (~7.2 MB) is much larger than typical MCU/DSP firmware and
  [[ic9700-hardware]] documents a Cyclone V FPGA (`IC7601`) on this board, **the working hypothesis
  is component 1 (~2.7 MB) = main CPU firmware and component 2 (~7.2 MB) = the FPGA bitstream** —
  a size argument only, not yet independently confirmed. Tried compression against this fresh
  region too (both IC-7300's exact LZSS parameters and raw-DEFLATE, at the confirmed real start
  `0x800038`): both negative, same as component 1.
- **"Component 2" is itself a bundle of multiple components, not one image** — directly explained by
  the 6-component ground truth above (Sub CPU/Front CPU/FPGA Data never revised past v1.00 would
  produce exactly this "large fixed region" signature). Checked by diffing **consecutive** release
  pairs across the whole 19-release J sequence (not just oldest-vs-newest): component 2's body
  changes at only **7 of 18** transitions (`J102→J103`, `J105→J106`, `J111→J113`, `J113→J120`,
  `J120→J121`, `J121→J124`, `J132→J140`) and is **completely frozen** for the other 11, including
  every transition from `J140` through `J150` (the current release).
- **Validated against Icom's own published per-release data with a perfect, zero-discrepancy
  match**: every one of those 7 "changed" transitions corresponds to a real FPGA Program and/or DV
  DSP version bump in the table above, and every one of the 11 "unchanged" transitions corresponds to
  *both* staying flat (e.g. `J140`-`J144`-`J150` are all FPGA `1.08`/DSP `1.10`, matching the found
  freeze exactly; `J130`-`J132` are all FPGA `1.07`/DSP `1.06`, also matching). This is about as
  strong a validation as static analysis gets — the byte-diffing methodology and Icom's own
  changelog data agree on every single checkable transition across the product's full public history
  (2019–2025), with no exceptions found.
- **Attempted to isolate FPGA Program's byte range from DV DSP's using a transition where only one of
  them changed** (`E121→E123`: DV DSP `1.05→1.06`, FPGA Program unchanged; `E123→E124`: FPGA Program
  `1.06→1.07`, DV DSP unchanged) — partially informative, but complicated by a real methodological
  wrinkle: **overall file size shifts slightly release to release** (confirmed: `E121`/`E123`/`E124`
  are 15,626,632 / 15,626,956 / 15,628,630 bytes respectively), so a size change in an earlier
  component cascades into an apparent byte-diff across *everything packed after it*, even where the
  later component's own logical content didn't change. `E121→E123`'s diff span (`0x806038`-`0xedf038`,
  nearly the whole bundle) is too broad to be DV DSP's image alone under this container's basic
  concatenation layout — it's very plausibly this shift artifact, not DV DSP's real footprint.
  `E123→E124`'s diff (a 4KB stub, three small clusters `0x8e0038`-`0x8fa038` totalling ~94KB, then a
  large tail `0x9ca038`-`0xedf038`) is more localized but still likely includes shifted content in its
  own large tail. **Net result: real sub-component boundaries exist inside the bundle, but a raw
  byte-diff can't cleanly separate them while sizes vary — would need to account for the size delta
  explicitly (e.g. find the exact insertion/growth point first) rather than just diffing block-by-block.**
- Two small high-entropy islands break the *main header's own* filler ramp: `0x4038`–`0x48c8`
  (~2193 bytes) and `0x4f38`–`0x4f3f` (8 bytes). Both are **byte-for-byte identical across all 37
  releases** — rules out "per-release signature", more consistent with a fixed embedded
  key/certificate/lookup table.

### The actual blocker: compression scheme not identified

Real body content starts at `0x10038` (component 1) and `0x800038` (component 2, see above), both
high entropy, presumably compressed and/or encrypted — but nothing decodes either one:

- IC-7300's exact Okumura LZSS parameters ([[decompression-lzss]]): degenerate output. Retried
  2026-08-30 using the newly-found `0x30`/`0x34` header fields as a real target decompressed size
  (rather than an arbitrary guess) — still degenerate (output starts with a long run of zero bytes,
  consumed-byte count doesn't match the candidate compressed size either). A real negative, not
  just "didn't try the right size."
- A **216-combination systematic sweep** of the LZSS-family parameter space (window size, min-match
  length, ring-buffer cursor init, control-bit polarity/order, offset/length byte order): zero
  plausible results (entropy/repetition-based check, not just eyeballing).
- XOR-whitening the compressed stream against the constant blob (all 2193 byte rotations) before
  LZSS: also negative. Using the blob as a ring-buffer seed instead of zero-init: inconclusive by a
  weak metric, not real evidence — not confirmed.
- **zlib/raw-DEFLATE, checked thoroughly for the first time 2026-08-30** (motivated by finding real
  embedded zlib code elsewhere in the *IC-7300's* own firmware, a different but related Icom
  product — see [[kernel-rtos-history]]'s SLV5/graphics-stack thread): a clean 64KB-wide offset
  sweep for plain raw-DEFLATE found zero candidates producing more than a trivial garbage decode;
  XOR-whitening with the constant blob across all 2192 rotations before raw-DEFLATE, at the
  confirmed body-start offset, also zero candidates. A real, thorough negative — not worth
  re-trying without a new reason to suspect it.
- No standard compression magic bytes anywhere (gzip/bzip2/xz/zstd/lz4/zip/zlib all checked, no
  genuine hits).

**No way to resolve this from the `.dat` file alone** — the decompressor lives in the device's own
already-installed firmware (same pattern as the IC-7300, see [[firmware-update]]), which we can't
reach without cracking the compression first. No IC-9700 firmware dump, JTAG access, or other route
to installed firmware exists yet.

### If picked up again, roughly in order of promise

1. **Isolate the exact size-shift per transition and re-diff accounting for it**, rather than raw
   fixed-offset block diffing — for each of the 7 confirmed-changed transitions, compute the total
   file-size delta, then look for the specific point where inserted/removed bytes would explain it
   (a real component growing/shrinking), re-aligning everything *after* that point before diffing
   further. This should cleanly separate genuinely-changed sub-images from shift-artifact "noise" in
   a way the raw per-transition diffs (see above) couldn't — the single most promising concrete next
   step, now that the per-release component version ground truth (above) tells us exactly which
   transitions are "DV DSP only", "FPGA Program only", or "both" to test against.
2. **Pin down component 2's exact byte-level start/end** (currently known only to ~4KB granularity:
   starts `0x800038`, ends somewhere near `0xee3038`) and check whether its size, once exact, matches
   a real Cyclone V bitstream size for the specific FPGA part on this board (`5CEFA9F23I7N` — check
   the real Intel/Altera `.rbf`/`.sof` size for that exact device) — would meaningfully strengthen or
   kill the "component 2 = FPGA bitstream" hypothesis beyond the current size-only argument.
3. ~~Get per-release component version ground truth to validate the byte-diffing~~ — **done,
   2026-08-30, and better than hoped**: scraped Icom's own public support pages (EN and JP) for all
   20 published releases' full 6-component version breakdown (see the table above) — a perfect,
   zero-discrepancy match against every checkable byte-diff transition.
4. Web search for other Icom-radio RE projects that might share this compression scheme or vendor
   library — this container idiom (version string + size table + fixed slots) may not be
   IC-7300-specific. Tried 2026-08-30, came back empty (no public prior art found for any Icom
   amateur-radio firmware format) — worth retrying periodically, not worth repeating right away.
5. Wider LZSS-family parameter sweep (different min-match-length, control-byte read order, match
   encoding bit widths) than the 216 combinations already tried, against **both** real components now
   — with real candidate sizes (`0x30` for component 2) to validate against instead of guessing blind.
6. If the constant blob is a signature/certificate/key, identifying its format (RSA modulus size,
   ECDSA, etc.) might narrow down the vendor toolchain/era — weakened as a *signature* specifically
   by its being identical across 37 releases, but the format-ID angle stands regardless of what it
   turns out to be.
7. Decode the fixed 12-byte template shared by `0x400038`/`0x7f0038` (`11 13 14 14 15 04 28 19 19 1e
   1f 3c`) and check whether it (or a variant) recurs anywhere else — since it's fixed and
   non-version-specific, it won't reveal per-release content, but understanding what it *is* would
   help characterize the large fixed regions it sits inside.
8. Actual IC-9700 JTAG hardware access, bypassing the update-container problem entirely — same
   approach as [[hardware-debug-access]]'s IC-7300 plan, different radio. **Resolved, 2026-08-30**:
   JTAG connector *and* pinout confirmed identical to the IC-7300's own `J491` (`10FLT-SM2-TB`,
   standard ARM JTAG) — the already-ordered adapter should work for both radios as-is. See
   [[hardware-debug-access]] for the full pinout.

Treat this as a genuine cold-start RE effort if resuming, not a quick adaptation of existing
IC-7300 tooling.

## Solved, 2026-12-31

SQ6EMM's repositories had the byte transform and the LZSS settings (`sq6emm/ic705-ic9700-ic905-bring-your-own-firmware`, MIT). The LZSS was the IC-7300's after all: the sweeps above failed because
the byte transform sits on top of it, and because each packed program starts 8 bytes later, after its two size words. The rest (start value, part list, signature) was read in the updater of 1.50 and 1.60.
The transform's start value first looked like a fixed key 0x2b per radio model; the code shows a counter from 13 and the sum of the version text.
