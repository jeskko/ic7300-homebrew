# IC-9700 firmware: signature, flash slots, J against E

From the code of 1.50 and 1.60 (E and J), 2026-12-31. The user's radio has 1.50. **Nothing here was tried on a radio.** ✅ = calculated on the real files; the rest is read in the code.
File format and tool: [ic9700-container-format.md](ic9700-container-format.md). Addresses are for E unless noted.

## Is the 1.60 signature "soft"? Yes

1.60 is the first signed release, and only the updater inside the running 1.60 checks it.

| Who | Checks | Signature |
|---|---|---|
| Boot loader (ROM starts it from flash) | nothing: compares the 16-byte slot marker, unpacks that slot, jumps | no. ✅ Same bytes in 1.44, 1.50 and 1.60; no hash constants in it |
| Updater of 1.50 | MD5s, identity text, header | no. SQ6EMM's and DF4MC's changed firmware is installed this way on real radios |
| Updater of 1.60 | the same and the signature | **yes** |
| 1.60 at power-on | no call to its hash or signature functions found | no |

- **What:** ECDSA on P-384 over SHA-384 of the whole file, with the 256-byte signature field taken as zeros. The field is a length byte, a DER signature and zeros.
- **Key:** as hex text in the main program (0x2032d1ea; J 0x2032d212), the same in J and E. ✅ Both 1.60 files verify with it; one changed bit anywhere, footer included, makes it fail.
- **Where:** `0x2005f614` checks the MD5 of the main part, then calls `0x2005f440` (hash, signature) without any condition, then checks the other parts. mbedTLS does the arithmetic; it came with 1.60, which
  also uses it for HTTPS to `www.icom.co.jp` (update notice).
- The IC-905 has a different scheme: RSA-2048 per part (SQ6EMM).

### What follows

- **1.50 → own firmware:** as before. The SQ6EMM and DF4MC patches are for this.
- **1.50 → a changed 1.60:** should install; 1.50 asks only for right MD5s. To accept unsigned files later, such a build must have the check taken out as well.
- **Stock 1.60 → anything unsigned:** refused with "Illegal Data.", Icom's own 1.50 included. There is no comparison of versions; old files just have no signature. Icom says so too: "you will no longer be able to
  revert to firmware Version 1.50 or earlier", the signature is for "cybersecurity requirements" ([Icom's 1.60 page](https://www.icomjapan.com/support/firmware_driver/4836/)).
- **Way back from 1.60:** the update goes to the unused slot, so the earlier firmware is still in the other one. Changing the marker at flash 0xff0000 starts it. That needs access to the flash chip
  (`IC181`; SQ6EMM had to unsolder it, a clip didn't work), perhaps the fitted JTAG connector J101 (both: [ic9700-hardware.md](ic9700-hardware.md#recovery-of-the-boot-flash)), or own code that runs in the radio.
- **SQ6EMM's boot loader**, which can start the other slot with a key, is replaced: an update writes the first 64 KB whenever they differ, and 1.60 brings the stock ones.
- The install step (`0x200600d0`) opens the file again and checks only its MD5s. Whether the file could be exchanged between check and install was not looked into.

**Advice for now:** stay on 1.50 while own firmware is of interest.

## Update sequence

The DSP is new in 1.60, the FPGA is not. Three jobs, one after another: read the header (`0x2005ede8`), check (`0x2005f614`), write (`0x200600d0`).

1. The first 0x80 bytes of the main program are unpacked. The 16 characters at 0x20005040 must be the running firmware's own or the universal `7UY80CILDA8G3JO2` (`0x2002627c`). ✅ J and E have different
   ones, so a J file doesn't install on an E radio or the other way round.
2. Main part: 64 KB blocks that differ are written, to the slot that is not running. Then the marker at 0xff0000 is set (`SX3913 V0.10-000` = slot B at 0x800000) or erased (slot A at 0x10000).
3. Front CPU, FPGA and DSP only if their version text differs from what the radio has.

If the running firmware itself has the universal text, any file is accepted and the other slot is erased afterwards. No released file has it.

**1.60 from older versions:** updaters before 1.60 don't know part 4 and write only part 3, the new DSP program. From 1.40 or later that is enough, the FPGA is the same. From 1.32 or earlier the old
FPGA stays, 1.60 shows "FPGA firmware is wrong version. Retry updating the firmware.", and the second update, by 1.60 itself, writes part 4. Icom's page says the same about 1.32.

**Online update** is on by default in 1.60 (MENU » SET > Online Update). It asks before it installs. A dialog for security updates comes even when it is off.

## J against E

`tools/fw_diff.py` on J150/E150 and J160/E160: apart from moved addresses the main programs are the same code. Everything that differs:

| What | J | E |
|---|---|---|
| Identity text at 0x20005040 | `Q70RBTXTFUZ0LTF2` | `JEBA88IP1BQAY3AV` |
| Version texts | `…-J00` | `…-E00` |
| Region | always 0; the region diodes' four bits are ignored | four bits select one of nine band plans |
| Transmit bands (MHz) | 144–146, 430–440, 1260–1300 | see below |
| Bands without a limit | 144–148, 430–450, 1240–1300 | the same |
| Update notice (1.60) | reads `firm:jpn` | reads `firm:exp` |
| Front/sub CPU part in the file | none | 15,961 bytes, `SX3913 SUB V2.10-E00` |
| A few instructions: 0x20007cd8–0x20007f4c, 0x20025bbc, 0x2005a5b0 | | the last puts one more region bit into a status word; the others not traced |

No menu, text, language or screen is only in one of them. Boot loader, graphics, DSP and FPGA parts are the same bytes in J and E (checked for 1.50 and 1.60).

E band plans (table at 0x203086e0 in 1.50, chosen through the byte map at 0x20308728; ✅ read from the image, equal to SQ6EMM's list):

| Plan | 2 m | 70 cm | 23 cm |
|---|---|---|---|
| 0, 6 | 144–146 | 430–440 | 1260–1300 |
| 1, 7 | 144–148 | 430–450 | 1240–1300 |
| 2, 4 | 144–146 | 430–440 | 1240–1300 |
| 3 | 144–146 | 430–434, 435–438 | 1240–1245, 1270–1298 |
| 5 | 144–146 | 430–432 | 1260–1265 |
| 8 | 144–147 | 430–440 | 1260–1270 |

So an E firmware already contains Japan's bands (plan 0 or 6), but a J firmware has no other region's.
