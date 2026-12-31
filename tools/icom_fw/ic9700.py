#!/usr/bin/env python3
"""IC-9700 update files: list the parts, check their MD5s and the signature, unpack the programs.

    python3 tools/icom_fw/ic9700.py FILE.dat ...            check only
    python3 tools/icom_fw/ic9700.py FILE.dat --out DIR      also write bootstrap.bin, main.bin, graphics.bin and the other parts (those still packed)
    python3 tools/icom_fw/ic9700.py FILE.dat --plain OUT    the same file with the byte transform removed, as ic_cfw_apps wants it
    python3 tools/icom_fw/ic9700.py PLAIN.dat --pack OUT    the way back: transform and MD5s. Refuses files with a signature field

Layout, key and packing: notes/ic9700-container-format.md. The byte transform and the LZSS settings were first published by
SQ6EMM (github.com/sq6emm/ic705-ic9700-ic905-bring-your-own-firmware, MIT); this is a separate implementation.
"""
import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

HEADER = 0x38
FOOTER, SIG = 18, 256
# NIST P-384
P = 2**384 - 2**128 - 2**96 + 2**32 - 1
CB = 0xb3312fa7e23ee7e4988e056be3f82d19181d9c6efe8141120314088f5013875ac656398d8a2ed19d2a85c8edd3ec2aef
N = 0xffffffffffffffffffffffffffffffffffffffffffffffffc7634d81f4372ddf581a0db248b0a77aecec196accc52973
G = (0xaa87ca22be8b05378eb1c71ef320ad746e1d3b628ba79b9859f741e082542a385502f25dbf55296c3a545e3872760ab7,
     0x3617de4a96262c6f5d9e98bf9292dc29f8f41dbd289a147ce9da3113b5f0b8c00a60b1ce1d7e819d7a431d7c90ea0e5f)


def add(p, q):
    if p is None or q is None:
        return p or q
    if p[0] == q[0]:
        if (p[1] + q[1]) % P == 0:
            return None
        m = (3 * p[0] * p[0] - 3) * pow(2 * p[1], -1, P)
    else:
        m = (q[1] - p[1]) * pow(q[0] - p[0], -1, P)
    x = (m * m - p[0] - q[0]) % P
    return x, (m * (p[0] - x) - p[1]) % P


def mul(k, p):
    r = None
    while k:
        if k & 1:
            r = add(r, p)
        p, k = add(p, p), k >> 1
    return r


def public_key(main: bytes):
    """The updater's key: 0x04, x, y as hex text. None before 1.60."""
    for m in re.finditer(rb"04([0-9A-F]{96})([0-9A-F]{96})\0", main):
        x, y = int(m[1], 16), int(m[2], 16)
        if (y * y - x**3 + 3 * x - CB) % P == 0:
            return x, y


def signature(raw: bytes):
    """(r, s) from the field before the footer: a length byte, then DER. None if there is none."""
    f = raw[-FOOTER - SIG:-FOOTER]
    d = f[1:1 + f[0]]
    if d[:1] != b"\x30" or len(d) < 8 or d[1] != len(d) - 2 or any(f[1 + f[0]:]):
        return None
    n = d[3]
    return int.from_bytes(d[4:4 + n], "big"), int.from_bytes(d[6 + n:], "big")


def verify(raw: bytes, key, sig) -> bool:
    r, s = sig
    if not (0 < r < N and 0 < s < N):
        return False
    h = hashlib.sha384(raw[:-FOOTER - SIG] + bytes(SIG) + raw[-FOOTER:]).digest()   # hashed with the field zeroed
    w = pow(s, -1, N)
    p = add(mul(int.from_bytes(h, "big") * w % N, G), mul(r * w % N, key))
    return p is not None and p[0] % N == r


def plain(data: bytes, version: bytes) -> bytes:
    """Undo the byte transform, which starts from the sum of the part's version text and then follows the plain bytes."""
    out, prev = bytearray(len(data)), sum(version) & 0xFF
    for i, b in enumerate(data):
        out[i] = prev = b ^ ((prev + i + 13) & 0xFF)
    return bytes(out)


def hidden(data: bytes, version: bytes) -> bytes:
    """The transform itself, the inverse of plain()."""
    out, prev = bytearray(len(data)), sum(version) & 0xFF
    for i, b in enumerate(data):
        out[i], prev = b ^ ((prev + i + 13) & 0xFF), b
    return bytes(out)


def convert(raw: bytes, pack: bool) -> bytes:
    """Every part with the transform removed (MD5s left as they are) or put back (MD5s written anew)."""
    if raw[-FOOTER:-FOOTER + 4] >= b"5.50" or signature(raw):
        raise SystemExit("a signed file (1.60 or later): not converted")
    out = bytearray(raw)
    for _, o, n, version in parts(raw):
        if n:
            out[o:o + n] = part = (hidden if pack else plain)(raw[o:o + n], version)
            if pack:
                out[o + n:o + n + 16] = hashlib.md5(part).digest()
    return bytes(out)


def lzss(src: bytes, n: int) -> bytes:
    ring, r, out, i, flags = bytearray(4096), 0xFEE, bytearray(), 0, 0
    while len(out) < n:
        flags >>= 1
        if not flags & 0x100:
            flags = src[i] | 0xFF00
            i += 1
        if flags & 1:
            out.append(src[i])
            ring[r] = src[i]
            r, i = (r + 1) & 0xFFF, i + 1
        else:
            o, c = src[i] | (src[i + 1] & 0xF0) << 4, (src[i + 1] & 15) + 3
            i += 2
            for k in range(c):
                b = ring[(o + k) & 0xFFF]
                out.append(b)
                ring[r] = b
                r = (r + 1) & 0xFFF
    return bytes(out[:n])


def parts(raw: bytes):
    """-> [(name, offset, length, version text)] in file order, as the updater finds them; an MD5 follows each."""
    size, a, _, b, _, c, _ = struct.unpack_from("<7I", raw, 0x1C)
    o, out = HEADER, [("main", HEADER, size, raw[-FOOTER:-FOOTER + 8])]
    o += size + 16
    if a + b:
        out.append(("front", o, a + b, raw[0x0C:0x14]))
    o += a + b + 16
    out.append(("part3", o, c, raw[0x18:0x1C]))
    o += c + 16
    if o + 4 < len(raw) - FOOTER:                       # from 1.60 on
        out.append(("part4", o + 4, struct.unpack_from("<I", raw, o)[0], raw[0x18:0x1C]))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--plain", type=Path)
    ap.add_argument("--pack", type=Path)
    args = ap.parse_args()
    if args.plain or args.pack:
        if len(args.files) != 1 or bool(args.plain) == bool(args.pack):
            ap.error("--plain and --pack take one file, and not both")
        new = args.plain or args.pack
        new.write_bytes(convert(args.files[0].read_bytes(), bool(args.pack)))
        print(f"{new} written")
        return 0
    ok = True
    for path in args.files:
        raw = path.read_bytes()
        print(f"{path.name}: {len(raw):#x} bytes, {raw[-FOOTER:-1].decode('latin1')}")
        for name, o, n, _ in parts(raw):
            if n > len(raw) - o:
                print(f"  {name} {o:#x} {n:#x} is outside the file")
                ok = False
                continue
            good = hashlib.md5(raw[o:o + n]).digest() == raw[o + n:o + n + 16]
            ok &= good
            print(f"  {name:6} {o:#9x} {n:#9x}  MD5 {'ok' if good else 'WRONG'}")
        sig = signature(raw)
        if not sig and not args.out:
            print("  not signed")
            continue
        _, o, n, version = parts(raw)[0]
        body = plain(raw[o:o + n], version)
        packed, size = struct.unpack_from("<II", body, 0x10000)
        image = lzss(body[0x10008:0x10008 + packed], size)
        print(f"  main program {len(image)} bytes, {image[0x40:0x60].decode('latin1')}")
        key = public_key(image)
        if sig and key:
            good = verify(raw, key, sig)
            ok &= good
            print(f"  signature (ECDSA P-384, SHA-384) with the key in this file: {'valid' if good else 'NOT VALID'}")
        else:
            print("  signature field:", "yes" if sig else "none", "| key in the program:", "yes" if key else "none")
        if args.out:
            args.out.mkdir(parents=True, exist_ok=True)
            g = 0x10008 + packed
            gp, gs = struct.unpack_from("<II", body, g)
            for n, d in (("bootstrap", body[:0x10000]), ("main", image), ("graphics", lzss(body[g + 8:g + 8 + gp], gs))):
                (args.out / f"{n}.bin").write_bytes(d)
            for name, o, n, version in parts(raw)[1:]:
                (args.out / f"{name}.bin").write_bytes(plain(raw[o:o + n], version))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
