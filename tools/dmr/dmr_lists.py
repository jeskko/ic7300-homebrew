#!/usr/bin/env python3
"""Make the name lists of the IC-9700 DMR app (ic9700/dmr-rx), on the radio's SD card or in any folder.

    python3 tools/dmr/dmr_lists.py /media/CARD/IC-9700/DMR --near KP20LE

USERS.BIN     DMR number -> callsign, first name, city       from radioid.net
GROUPS.CSV    talkgroup number, name                         from brandmeister.network
REPEATER.TXT  Finnish DMR repeaters, the nearest first       from automatic.sral.fi

The lists are downloaded; --users, --groups and --repeaters take files instead (user.csv, JSON, JSON). GROUPS.CSV and REPEATER.TXT are
yours to edit: they are left alone when they exist, unless --force is given. USERS.BIN is always made new. Only the standard library.
The lists hold people's names: keep them out of repositories."""
import argparse
import csv
import io
import json
import math
import re
import struct
import sys
import unicodedata
import urllib.request
from pathlib import Path

USERS = "https://radioid.net/static/user.csv"
GROUPS = "https://api.brandmeister.network/v2/talkgroup"
REPEATERS = "https://automatic.sral.fi/api/stations"
RECORD, EVERY = struct.Struct("<I8s16s20s"), 64            # names.c has the same
LETTERS = str.maketrans({"ß": "ss", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "þ": "th", "’": "'", "‘": "'", "–": "-"})


def get(source: str | None, url: str) -> bytes:
    if source:
        return Path(source).read_bytes()
    print("downloading", url, file=sys.stderr)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "dmr_lists", "Accept": "*/*"}), timeout=120) as r:
        return r.read()


def plain(s: str) -> str:
    """The radio's small letters are ASCII: ä -> a; '' when most of it has no such form (Greek, Chinese)."""
    s = " ".join((s or "").split())
    t = "".join(c for c in unicodedata.normalize("NFKD", s.translate(LETTERS)) if not unicodedata.combining(c))
    u = "".join(c if " " <= c <= "~" else "?" for c in t)
    return "" if u.count("?") - t.count("?") > len(u) // 3 else u


def users_bin(rows) -> bytes:
    """rows: (number, callsign, first name, city)"""
    best = {int(n): (c, f, t) for n, c, f, t in rows if 0 < int(n) < 1 << 24}
    numbers = sorted(best)
    index = numbers[::EVERY]
    out = [struct.pack("<8sIIII8x", b"DMRUSER1", len(numbers), RECORD.size, EVERY, 32 + 4 * len(index)), struct.pack(f"<{len(index)}I", *index)]
    out += (RECORD.pack(n, *(plain(x).encode()[:w] for x, w in zip(best[n], (8, 16, 20)))) for n in numbers)
    return b"".join(out)


def position(locator: str) -> tuple[float, float]:
    m = re.fullmatch(r"([A-Ra-r]{2})(\d\d)([A-Xa-x]{2})?", locator)
    if not m:
        raise SystemExit(f"{locator}: not a locator like KP20LE")
    f, s, q = m[1].upper(), m[2], (m[3] or "").upper()
    lon, lat = 20 * (ord(f[0]) - 65) - 180 + 2 * int(s[0]), 10 * (ord(f[1]) - 65) - 90 + int(s[1])
    return (lat + (ord(q[1]) - 64.5) / 24, lon + (ord(q[0]) - 64.5) / 12) if q else (lat + .5, lon + 1)


def distance(a, b) -> float:
    (p, l), (q, m) = (map(math.radians, x) for x in (a, b))
    return 12742 * math.asin(math.sqrt(math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin((m - l) / 2) ** 2))


def repeaters_txt(stations, near: str | None) -> str:
    here = position(near) if near else None
    found = []
    for s in stations:
        cc = [a["code_value"] for a in s.get("repeater_access") or [] if a.get("type_code") == "DMR_CC"]
        if s.get("status") != "QRV" or not s.get("tx_freq") or not (cc or 2 in (s.get("radio_modes") or [])):    # mode 2 = DMR
            continue
        try:
            at = float(s["wgs84_lat"]), float(s["wgs84_lon"])
        except (TypeError, ValueError, KeyError):
            at = None
        found.append((distance(here, at) if here and at else 1e9 if here else 0, s, cc))
    found.sort(key=lambda x: x[0])
    out = ["# DMR repeaters for the IC-9700 DMR app. Several share a frequency and a colour code: the first that fits is shown, so the",
           "# nearest come first" + (f" (from {near})." if near else ": put yours at the top, or make this list with --near LOCATOR."),
           "# Names for groups on one repeater only, before those of GROUPS.CSV:   group = 9 Local",
           "# What is heard, the most important first; before the first [ it counts for all repeaters:   play = ts2:9, 244, private, *",
           "# ... or all but these:   mute = 91, 92", ""]
    for km, s, cc in found:
        out.append(f"[{' '.join((s['callsign'] + ' ' + (s.get('station_name') or '')).split())}]" + (f"   # {km:.0f} km" if 0 < km < 1e9 else ""))
        out.append(f"rx = {float(s['tx_freq']):.4f}")
        if s.get("rep_shift"):
            out.append(f"shift = {s['rep_shift']}")
        if cc:
            out.append(f"cc = {cc[0]}")
        out.append("")
    return "\n".join(out)


def groups_csv(groups: dict) -> str:
    f = io.StringIO()
    w = csv.writer(f, lineterminator="\n")
    for n, name in sorted((int(n), plain(name).replace(",", " ").replace('"', "")) for n, name in groups.items()):
        if name:
            w.writerow((n, " ".join(name.split())))
    return f.getvalue()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("folder", type=Path)
    p.add_argument("--near", metavar="LOCATOR", help="your Maidenhead locator, 4 or 6 characters")
    p.add_argument("--users"), p.add_argument("--groups"), p.add_argument("--repeaters")
    p.add_argument("--force", action="store_true", help="make GROUPS.CSV and REPEATER.TXT new as well")
    a = p.parse_args()
    if a.near:
        position(a.near)
    a.folder.mkdir(parents=True, exist_ok=True)

    def write(name, make, keep=True):
        f = a.folder / name
        if keep and f.exists() and not a.force:
            print(f"{name}: kept as it is (--force makes it new)")
            return
        data = make()
        f.write_bytes(data)
        print(f"{name}: {len(data):,} bytes")

    def users():
        rows = csv.DictReader(io.StringIO(get(a.users, USERS).decode("utf-8", "replace")))
        data = users_bin((r["RADIO_ID"], r["CALLSIGN"], r["FIRST_NAME"], r["CITY"]) for r in rows if r["RADIO_ID"].isdigit())
        n = struct.unpack_from("<I", data, 8)[0]
        if n < 1000:
            raise SystemExit("the list of users is too short: not written")
        print(f"{n:,} users")
        return data
    write("USERS.BIN", users, keep=False)
    write("GROUPS.CSV", lambda: groups_csv(json.loads(get(a.groups, GROUPS))).encode())
    write("REPEATER.TXT", lambda: repeaters_txt(json.loads(get(a.repeaters, REPEATERS)), a.near).encode())


if __name__ == "__main__":
    main()
