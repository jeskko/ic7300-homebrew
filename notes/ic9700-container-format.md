# IC-9700 firmware container format

Solved, 2026-12-31. `python3 tools/icom_fw/ic9700.py FILE.dat [--out DIR]` lists the parts, checks MD5s and the signature, and unpacks. All 41 local files (1.02 to 1.60, J and E) pass every MD5.
What the firmware does with these files (signature, two slots, J against E): [ic9700-firmware.md](ic9700-firmware.md). How we got here: [ic9700-container-format-history.md](ic9700-container-format-history.md).

## File

| Offset | Content |
|---|---|
| 0x00 | `33 99 11 33`, checked by the updater |
| 0x04 | 8 characters: version of the program at 0x3f0000 of the main part (`2.00-000`), which the updater sends to another chip over a serial link |
| 0x0C | 8 characters: version of the front/sub CPU program (`2.10-E00`); zeros in J files |
| 0x14 | 4 + 4 characters: DSP (`3.62`, in 1.60 `3.71`) and FPGA (`3.27`) versions |
| 0x1C | length of the main part, always 0x800000 |
| 0x20, 0x28 | lengths of the two sub CPU programs, together one part: its 32 KB flash image and the 1,288-byte program that writes it, run from RAM; after each its unpacked length |
| 0x30, 0x34 | packed and unpacked length of part 3 |
| 0x38 | main part, MD5 |
| then | front/sub part, MD5 (E only; J has the 16 bytes for the MD5, but no part) |
| then | part 3, MD5 |
| then, from 1.60 on | 4-byte length, part 4, MD5 |
| end − 0x112 | from 1.60 on: 256-byte signature field |
| end − 18 | footer: 8 characters main version (`5.56-E00`), 8 more (`1.00-000`), `39 13` (the model, SX-3913; checked) |

The versions are internal numbers: `5.43` is what Icom calls 1.50, `5.56` is 1.60. The two at 0x14 change exactly where Icom's table below has a new DSP or FPGA version
(1.21 → 1.23 only DSP, 1.23 → 1.24 only FPGA). The names at 0x04 and 0x0C are by their use in the updater.

**Byte transform.** Every part is transformed on its own: `plain = stored XOR (previous plain + counter)`, the counter starts at 13. In place of the first "previous" is the sum of the part's version text
(main: first 8 footer characters; front: 0x0C; parts 3 and 4: the FPGA version at 0x18). The MD5s are over the stored bytes, without a key.

**Packing.** LZSS as in the IC-7300 ([decompression-lzss.md](decompression-lzss.md)).

## Main part

| Offset | Content |
|---|---|
| 0x0 | boot loader, 64 KB, identical in 1.44, 1.50 and 1.60, J and E. Not packed |
| 0x10000 | packed and unpacked length, main program → 0x20005000 |
| behind it | packed and unpacked length, graphics |
| 0x3f0000, 0x7f0000 … | programs and data at fixed places, not looked into |

This is also what the flash holds, see [ic9700-firmware.md](ic9700-firmware.md). SQ6EMM's `IC9700_FLASH_LAYOUT.md` has more on the flash chip.

## Parts 3 and 4

Unpacked, part 3 up to 1.50 and part 4 in 1.60 are 0x8d455c bytes for the second flash (`IC331`), starting with a TI C55x boot header (0x09AA): the DSP program, then what should be the FPGA configuration.
1.60 differs from 1.50 in the first 0x3a000 bytes and one block at 0x3f000 only: a new DSP program and the same FPGA, as the version texts say. **Part 3 of 1.60 is just the first 64 KB of part 4**, which
is all of the new DSP program in this flash: from there to 0x40000 part 4 is empty (in 1.50 the program is 0x39e64 bytes; why it shrank is open). So it is a DSP-only update for the updaters before 1.60, which don't know part 4.

## Component versions by release

From Icom's support pages (2026-08-30; 1.60: 2026-12-31). Sub CPU, front CPU and FPGA data are 1.00 in all of these.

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
| 1.60 | 2026/12/25 | 1.08 | 1.11 |
