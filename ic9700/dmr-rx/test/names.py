#!/usr/bin/env python3
"""The app's name lookup against the lists themselves:  test/names.py FOLDER USER.CSV   (FOLDER from tools/dmr/dmr_lists.py)
And, with made-up lists, the odd cases. No names are printed."""
import csv
import random
import subprocess
import sys
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[2] / "tools/dmr"))
import dmr_lists as lists  # noqa: E402

work = Path(tempfile.mkdtemp())
exe = work / "names"
subprocess.run(["gcc", "-O1", "-g", "-fsanitize=address,undefined", "-Wall", "-Wextra", "-o", exe, here / "names.c", here.parent / "src/names.c"], check=True)
wrong = 0


def ask(folder, questions, *more):
    r = subprocess.run([exe, folder, *more], input="\n".join(questions) + "\n", capture_output=True, text=True)
    if r.returncode or r.stderr:
        sys.exit(r.stderr)
    return r.stdout.splitlines()


def check(what, ok):
    global wrong
    wrong |= not ok
    print("ok   " if ok else "WRONG", what)


odd = work / "odd"
odd.mkdir()
rows = [(n, f"OH{n}", f"Nimi{n}", "Kylä") for n in range(1000, 1000 + 2 * 129, 2)]
(odd / "USERS.BIN").write_bytes(lists.users_bin(rows))
(odd / "GROUPS.CSV").write_bytes("\ufeff9,Local\r\n244,Finland\r\nno number,x\r\n\"2448\",\"FI OH8\"\r\n0,zero\r\n5,\r\n7;Seven\r\n99999999999,long\r\n".encode() + b"x" * 9000 + b"\n91,World-wide")
(odd / "REPEATER.TXT").write_text("rx = 1\n# note\n[OH0AAA Jämsä] # 3 km\nRX=438,075\ncc = 2\ngroup = 9 Äänekoski   # note\n\n[OH0BBB Far]\nrx = 438.0750\ncc = 1\ntx = x\n[OH0CCC]\nrx = 438.0750\n[OH0DDD no frequency]\n")
q = [f"u {n}" for n in (999, 1000, 1001, 1126, 1128, 1256, 1258, 16777215, 0)] + ["g 9", "g 244", "g 2448", "g 7", "g 91", "g 5", "g 3", "g 9 438075000 2", "g 9 438075000 1",
     "r 438075000 2", "r 438075000 1", "r 438077900 1", "r 438075000 7", "r 438078000 1", "r 438072000 1", "r 438075000 -1", "r 1000000 1"]
want = ["||", "OH1000|Nimi1000|Kyla", "||", "OH1126|Nimi1126|Kyla", "OH1128|Nimi1128|Kyla", "OH1256|Nimi1256|Kyla", "||", "||", "unreadable", "Local", "Finland", "FI OH8", "Seven", "World-wide", "-", "-",
        "Aanekoski", "Local", "OH0AAA Jamsa", "OH0BBB Far", "OH0BBB Far", "OH0CCC", "-", "-", "OH0AAA Jamsa", "-"]
for step in ("4096", "7"):
    got = ask(odd, q, step)
    check(f"odd cases, the card gives up to {step} bytes at once", got[1:] == want if step == "4096" else got[10:] == want[9:])
    if got[1:] != want and step == "4096":
        print([(a, b, c) for a, b, c in zip(q, got[1:], want) if b != c])
check("no files", ask(work / "none", ["u 5", "g 5", "r 438075000 1"])[1:] == ["||", "-", "-"])
(odd / "REPEATER.TXT").write_text("""play = 7, *
mute = 91
[A]
rx = 430
play = ts2:9 Local, TS1:244 , private,,x, 5   # note, 6
[B]
rx = 431
mute = ts1:9,91
[C]
rx = 432
[D]
rx = 433
PLAY = 9
mute = ts1:9
[E]
rx = 434
play =
""")
ask_play = {"430000000 2 9": 4, "430000000 1 9": 0, "430000000 1 244": 3, "430000000 2 244": 0, "430000000 1 -9": 2, "430000000 1 5": 1, "430000000 1 6": 0,
            "431000000 1 9": 0, "431000000 2 9": 1, "431000000 2 91": 0, "431000000 2 -91": 1, "432000000 1 7": 2, "432000000 1 8": 1, "432000000 1 -8": 1, "432000000 2 91": 0,
            "433000000 1 9": 0, "433000000 2 9": 1, "433000000 2 8": 0, "434000000 1 7": 2, "435000000 1 7": 2, "435000000 1 91": 0}
got = [int(x.split()[0]) for x in ask(odd, [f"p {k}" for k in ask_play])[1:]]
pairs = [(k[:9], w, g) for (k, w), g in zip(ask_play.items(), got)]                  # the order counts, not the number
check("play and mute", all((w > 0) == (g > 0) for _, w, g in pairs) and all((w < x) == (g < h) for a, w, g in pairs for b, x, h in pairs if a == b))
check("no rules: everything is heard", ask(work / "none", ["p 430000000 1 9"])[1:] == ["1 0"])
made = "# head\n\n[OH0A One]   # 1 km\nrx = 430.0000\ncc = 1\n\n[OH0B Two]   # 2 km\nrx = 431.0000\n\n[OH0B Two]   # 2 km\nrx = 145.5000\n"
mine = "\ufeff# old head\r\nPLAY = 7, *\r\n\r\n[My spot]\r\nrx = 433.1\r\n\r\n[oh0b  two] # 90 km\r\nrx = 145,5\r\n#mute = 5\r\nplay = 1 # x\r\n\r\n[OH0A One]\r\nrx = 1\r\ngroup = 9 Kylä\r\n"
both = "# head\n\nPLAY = 7, *\n\n[My spot]\nrx = 433.1\n\n[OH0A One]   # 1 km\nrx = 430.0000\ncc = 1\ngroup = 9 Kylä\n\n[OH0B Two]   # 2 km\nrx = 431.0000\n\n" \
    "[OH0B Two]   # 2 km\nrx = 145.5000\n#mute = 5\nplay = 1 # x\n"
check("--force keeps what is the user's", lists.keep_own(mine.lstrip("\ufeff"), made) == (both, 4, ["My spot"]))
check("... and a second time changes nothing", lists.keep_own(both, made) == (both, 4, ["My spot"]))
check("nothing to keep: the new list as it is", lists.keep_own(made, made) == (made, 0, []))
tool = work / "tool"
tool.mkdir()
(work / "u.csv").write_text("RADIO_ID,CALLSIGN,FIRST_NAME,CITY\n" + "".join(f"{n},X{n},A,B\n" for n in range(1, 2000)))
(work / "g.json").write_text('{"9": "Local"}')
(work / "r.json").write_text('[{"callsign": "OH0A", "station_name": "One", "status": "QRV", "tx_freq": "430", "radio_modes": [2], "wgs84_lat": "60", "wgs84_lon": "25"}]')
start = "[OH0A One]\nrx = 1\nplay = 1\n[My spot \xe4]\nrx = 2\n".encode("cp1252")


def run(*more):
    subprocess.run([sys.executable, "-B", Path(lists.__file__), tool, "--users", work / "u.csv", "--groups", work / "g.json", "--repeaters", work / "r.json", *more], check=True, capture_output=True)
    return (tool / "REPEATER.TXT").read_text(errors="replace") if more else (tool / "REPEATER.TXT").read_bytes()


(tool / "REPEATER.TXT").write_bytes(start)
check("the tool, without --force: not touched", run() == start and not (tool / "REPEATER.BAK").exists())
got = run("--force")
check("--force", "play = 1" in got and "[My spot ä]" in got and "rx = 430.0000" in got and (tool / "REPEATER.BAK").read_bytes() == start)
got = run("--force-all")
check("--force-all", "play = 1" not in got and "My spot" not in got and "rx = 430.0000" in got and b"My spot" in (tool / "REPEATER.BAK").read_bytes())
bad = bytearray((odd / "USERS.BIN").read_bytes())
for at, v in ((0, 1), (8, 255), (11, 255), (12, 1), (16, 0), (17, 9), (20, 1)):
    b = bytearray(bad)
    b[at] = v
    (odd / "USERS.BIN").write_bytes(b)
    check(f"USERS.BIN spoiled at {at}: not used", ask(odd, [])[0].startswith("0 users"))
(odd / "USERS.BIN").write_bytes(bad[:-50])
check("USERS.BIN cut short: the end unreadable, the rest right", ask(odd, ["u 1000", "u 1256"])[1:] == [want[1], "unreadable"])

if len(sys.argv) > 2:
    folder = Path(sys.argv[1])
    rows = [(int(r["RADIO_ID"]), r["CALLSIGN"], r["FIRST_NAME"], r["CITY"]) for r in csv.DictReader(open(sys.argv[2], encoding="utf-8", errors="replace"))]
    some = rows[::40] + rows[:100] + rows[-100:]
    cut = lambda s, n: lists.plain(s)[:n].rstrip()
    ids = {r[0] for r in rows}
    got = ask(folder, [f"u {r[0]}" for r in some])
    print("    ", got[0])
    check(f"{len(some)} users of the real list", [x.split("|")[0] for x in got[1:]] == [cut(r[1], 8) for r in some]
          and sum(x == "|".join((cut(r[1], 8), cut(r[2], 16), cut(r[3], 20))) for x, r in zip(got[1:], some)) > .98 * len(some))
    none = [n for n in (random.randrange(1000000, 7600000) for _ in range(3000)) if n not in ids]
    check(f"{len(none)} numbers that are not in it", set(ask(folder, [f"u {n}" for n in none])[1:]) == {"||"})
sys.exit(wrong)
