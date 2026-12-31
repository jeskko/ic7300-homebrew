#!/usr/bin/env python3
"""Explore the radio's user interface in the emulator and record which firmware code each action runs for the first time.

Built 2026-12-31. QEMU logs every block of code when it first translates it (-d in_asm), so the log grows only when
something new runs. The explorer reads the current screen, dialog, popup and menu from memory, takes the touch areas from
the firmware's own tables, and works through every key and button of every state it finds. When a state has nothing new
left, it walks to the nearest one that has.

Usage: explore_ui.py --out DIR [--minutes 10] [--sd CARD.img] [--profile rx|tx|sd] [--seed N] [--known FILE] [--entries FILE]
  --known    addresses that already count as executed (one hex per line)
  --entries  function addresses; the first action that reaches each one is written to DIR/first.tsv
  --profile  what is mixed in: rx = modes, bands and knobs over CI-V; tx = also transmitting and PA readings; sd = SD card work;
             menu = on the main screens only the keys and tiles that lead into menus, so the time goes to the menus and editors
Writes DIR/executed.txt (addresses), DIR/first.tsv and DIR/states.txt. The EEPROM and card images are copied first.
Runs without -icount. (It was chosen because -icount used to be slow and stall SD cards; since 2026-12-31 it isn't.) Addresses are for firmware 1.42.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from civ import Civ  # noqa: E402
from fp import KEYS, FrontPanel, resolve_key  # noqa: E402
from qemu_launch import FLASH, HERE, QEMU  # noqa: E402

TICK = 0x20390A78                       # 1 kHz
RADIO, DIALOG, DIALOG_ITEMS = 0x203DE174, 0x2039C584, 0x2018B8F0
SCREENS, ITEMS = 0x2018FE24, 0x20190ECC
BY_TYPE, BY_SCREEN, BY_POPUP, BY_MULTI, BY_DIALOG = 0x2019D328, 0x2019D418, 0x2019D4B0, 0x2019D508, 0x2019D518
TYPE_SETS = {6: [0xD], 9: [5, 0x10, 0x11, 0x12], 0xA: [6], 0xB: [7], 0xC: [7], 0xD: [8], 0xE: [9], 0xF: [0xA], 0x10: [0xB],
             0x11: [0x1A, 0x1B], 0x12: [0x1C, 0x1D], 0x14: [0xC], 0x15: [0x13, 0x14, 0x15, 0x16], 0x16: [0x18], 0x17: [0x18],
             0x18: [0x19], 0x19: [0x17], 0x1A: [0xE, 0xF]}
SCREEN_SETS = {1: [8], 2: [3], 3: [5], 4: [4], 5: [0xB], 6: [7], 7: [6], 8: [9, 0xA], 0xC: [0xC, 0xD], 0xD: [0xE], 0xE: [0xF],
               0xF: [0x10], 0x10: [0x11], 0x11: [0x12]}
LONG = [k for k in KEYS if not k.startswith(("EXT", "MIC", "M-CH"))]
FREQS = [0x05, 0x018, 0x035, 0x052, 0x070, 0x101, 0x142, 0x181, 0x212, 0x249, 0x285, 0x500, 0x701]   # 100 kHz, as BCD


def freq(f: int) -> tuple[int, ...]:
    return (0x05, 0, 0, (f & 0xF) << 4, f >> 4 & 0xFF, 0)


class Emulator:
    """One emulator with copies of the EEPROM and card images. Optional: extra QEMU arguments, environment, bytes to change in
    the EEPROM copy, and power_on(emulator), which gets the machine stopped at reset and has to start it."""
    def __init__(self, a, extra=(), env=None, eeprom_bytes=None, power_on=None):
        self.dir = Path(tempfile.mkdtemp(prefix="exp", dir=a.work))
        d = self.dir
        data = bytearray(Path(a.eeprom).read_bytes())
        for at, value in (eeprom_bytes or {}).items():
            data[at:at + len(value)] = value
        (d / "ee.img").write_bytes(data)
        cmd = [str(QEMU), "-M", "rz-a1h", "-nographic", "-kernel", str(a.flash), "-monitor", "none",
               "-drive", f"if=none,id=ee,format=raw,file={d}/ee.img", "-global", "rza1h-riic.eeprom-drive=ee", "-qmp", f"unix:{d}/qmp,server=on,wait=off",
               "-chardev", f"socket,id=civ,path={d}/civ,server=on,wait=off", "-serial", "chardev:civ",
               "-chardev", f"socket,id=fpctl,path={d}/fp,server=on,wait=off", "-d", "in_asm", "-D", f"{d}/asm",
               *[x.replace("DIR", str(d)) for x in extra], *(["-S"] if power_on else [])]
        if a.sd:
            shutil.copy(a.sd, d / "sd.img")
            cmd += ["-drive", f"if=sd,format=raw,file={d}/sd.img"]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(d / "log", "w"),
                                     env=dict(os.environ, **(env or {})))
        for _ in range(100):
            if all((d / n).exists() for n in ("qmp", "civ", "fp")):
                break
            time.sleep(0.1)
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(str(d / "qmp"))
        self.io = self.sock.makefile("rw")
        self.io.readline()
        self.qmp("qmp_capabilities")
        self.fp, self.civ = FrontPanel(str(d / "fp")), Civ(str(d / "civ"))
        self.asm = None
        self.tail = b""
        t0 = time.time()
        if power_on:
            power_on(self)
            return
        while time.time() - t0 < 90 and not self.civ.cmd(3, timeout=2):
            time.sleep(0.5)
        self.wait(2500)

    def qmp(self, cmd: str, **args):
        self.io.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.io.flush()
        while True:
            r = json.loads(self.io.readline())
            if "error" in r:
                raise RuntimeError(r["error"])
            if "return" in r:
                return r["return"]

    def mem(self, addr: int, size: int) -> bytes:
        self.qmp("pmemsave", val=addr, size=size, filename=str(self.dir / "mem"))
        return (self.dir / "mem").read_bytes()

    def pc(self) -> int:
        return int(self.qmp("human-monitor-command", **{"command-line": "info registers"}).split("R15=")[1][:8], 16)

    def shot(self, path) -> None:
        from PIL import Image
        self.qmp("screendump", filename=str(self.dir / "s.ppm"))
        Image.open(self.dir / "s.ppm").save(path)

    def tick(self) -> int:
        return struct.unpack("<I", self.mem(TICK, 4))[0]

    def wait(self, ms: int) -> None:
        """Let the firmware run for ms of its own time; raises TimeoutError if it doesn't."""
        t0, n, limit = self.tick(), time.time(), 8 + ms / 200
        while (self.tick() - t0) & 0xFFFFFFFF < ms:
            if time.time() - n > limit:
                raise TimeoutError("the firmware's clock stands still")
            time.sleep(0.004)

    def new_code(self) -> set[int]:
        if self.asm is None:
            self.asm = open(self.dir / "asm", "rb")
        data = self.tail + self.asm.read()
        cut = data.rfind(b"\n") + 1
        self.tail = data[cut:]
        return {int(m, 16) for m in re.findall(rb"^0x(20[0-9a-f]{6}):", data[:cut], re.M)}

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


class Explorer:
    def __init__(self, a):
        self.a, self.rng, self.out = a, random.Random(a.seed), Path(a.out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.known = {int(x, 16) for x in open(a.known)} if a.known else set()
        self.entries = {int(x, 16) for x in open(a.entries)} if a.entries else set()
        self.found: set[int] = set()
        self.todo: dict[tuple, list] = {}
        self.edges: dict[tuple, dict] = collections.defaultdict(dict)
        self.visits: collections.Counter = collections.Counter()
        self.first = open(self.out / "first.tsv", "w")
        self.e = Emulator(a)
        self.steps = 0
        self.last: collections.deque = collections.deque(maxlen=20)
        self.end = time.time() + 60 * a.minutes
        self.take("power on", ())

    def rects(self, table: int, i: int) -> list[tuple]:
        p, n = struct.unpack("<IB", self.e.mem(table + 8 * i, 5))
        r = []
        if 0x20000000 <= p < 0x20A00000 and n < 60:
            for q in struct.unpack(f"<{n}I", self.e.mem(p, 4 * n)):
                c, x0, x1, y0, y1 = struct.unpack("<5H", self.e.mem(q, 10))
                if x1 < 480 and y1 < 272 and x1 > x0:
                    r.append(("touch", (x0 + x1) // 2, (y0 + y1) // 2))
        return r

    def state(self) -> tuple:
        m = self.e.mem
        screen, dialog, popup = m(RADIO + 0xB, 1)[0], m(DIALOG, 1)[0], m(0x2039035E, 1)[0]
        multi, quick = m(0x20390279, 1)[0], m(0x203DCA40, 8)
        s = [screen, dialog, popup, multi, quick[0] and quick[4:8].hex()]
        lst = m(0x20390218, 0x10)
        if screen >= 0x13:
            s.append(("item", struct.unpack_from("<H", lst, 8)[0]) if screen == 0x68 else ("page", struct.unpack_from("<H", lst, 0xC)[0] >> 2))
        else:
            s.append(("mode", 0 if self.a.profile == "menu" else m(0x203DEEB8 + 6, 1)[0] >> 4))
        s.append(m(0x203902FD, 1)[0])
        return tuple(s)

    def actions(self, s: tuple) -> list[tuple]:
        screen, dialog, popup, multi, quick, page, _ = s
        a: list[tuple] = []
        m = self.e.mem
        if self.a.profile == "menu" and screen < 0x13 and not (dialog or popup or multi):
            ways = [("key", "MENU"), ("key", "QUICK"), ("key", "FUNCTION")]
            for i in SCREEN_SETS.get(screen, []):
                ways += self.rects(BY_SCREEN, i)
            return ways
        if dialog:
            kind = m(DIALOG_ITEMS + dialog * 0x10, 1)[0] & 3
            if kind:
                a += self.rects(BY_DIALOG, kind - 1)
            return a + [("key", "EXIT")]
        if popup and popup < 13:
            a += self.rects(BY_POPUP, min(popup, 11) - 1)
        elif multi:
            a += self.rects(BY_MULTI, 0) + self.rects(BY_MULTI, 1) + [("multi", 3), ("multi", -3)]
        elif screen < 0x13:
            for i in (1, 2, 3, 4):
                a += self.rects(BY_TYPE, i)
            for i in SCREEN_SETS.get(screen, [1]):
                a += self.rects(BY_SCREEN, i)
        else:
            kind = m(SCREENS + (screen - 0x13) * 24 + 4, 1)[0]
            if kind == 0xA:
                kind = m(ITEMS + 0x40 * struct.unpack("<H", m(0x20390220, 2))[0] + 0x1A, 1)[0]
            for i in TYPE_SETS.get(kind, [5, 9]):
                a += self.rects(BY_TYPE, i)
            a += [("multi", 1), ("multi", -1), ("dial", 2), ("key", "QUICK"), ("key", "EXIT"), ("key", "MULTI")]
        a = list(dict.fromkeys(a))
        a += [("hold", *x[1:]) for x in a if x[0] == "touch"]
        if screen < 0x13 and not popup:
            a += [("key", k) for k in KEYS] + [("long", k) for k in LONG]
            a += [("dial", 7), ("dial", -90), ("multi", 2), ("multi", -2), ("pbt_inner", 4), ("pbt_outer", -4)]
        return a

    def background(self) -> tuple:
        r = self.rng
        c = [("civ", 0x06, r.randrange(9), 1 + r.randrange(3)), ("civ", *freq(r.choice(FREQS))), ("af", r.randrange(256)),
             ("rfsql", r.choice((0, 40, 0x60, 128, 200, 255))), ("dial", r.randrange(-400, 400)), ("civ", 0x1A, 0x06, r.randrange(2), 1),
             ("civ", 0x0F, r.randrange(2)), ("civ", 0x07, r.choice((0, 1, 0xA0, 0xB0))), ("civ", 0x08), ("civ", 0x0E, r.choice((0, 1, 2, 3, 0x12, 0x13, 0x22, 0x23, 0xB0, 0xB1)))]
        if self.a.profile == "tx":
            c += [("civ", 0x1C, 0, 1), ("civ", 0x1C, 0, 1), ("civ", 0x1C, 0, 0), ("civ", 0x1C, 0, 0), ("civ", 0x1C, 1, 2),
                  ("adc", "refl-pct", r.choice((1, 1, 60, 125, 400))), ("adc", "s-meter", r.choice((60, 220, 500, 800))),
                  ("adc", "audio-pct", r.choice((0, 50, 100, 200))), ("civ", 0x17, 0x43, 0x51, 0x20, 0x54), ("civ", 0x17, 0xFF)]
        return r.choice(c)

    def do(self, act: tuple) -> None:
        e, k, v = self.e, act[0], act[1:]
        if k in ("touch", "hold"):
            e.fp.raw(f"touch {v[0]} {v[1]}")
            e.wait(1300 if k == "hold" else 70)
            e.fp.raw("release")
        elif k in ("key", "long"):
            off, bit = resolve_key(v[0])
            e.fp._bit(off, bit, 1)
            e.wait(1300 if k == "long" else 70)
            e.fp._bit(off, bit, 0)
        elif k == "civ":
            e.civ.send(*v)
        elif k == "adc":
            e.qmp("qom-set", path="/machine/adc", property=v[0], value=v[1])
        else:
            getattr(e.fp, k)(*v)
        e.wait(self.a.settle)

    def take(self, state, act) -> int:
        new = self.e.new_code() - self.known
        self.known |= new
        self.found |= new
        f = sorted(new & self.entries)
        if f:
            self.first.write(f"{self.steps}\t{state}\t{act}\t{' '.join('%x' % x for x in f)}\n")
            self.first.flush()
        return len(new)

    def path(self, s: tuple) -> tuple | None:
        """First action on the shortest known way to a state with untried actions."""
        seen, q = {s}, collections.deque([(s, None)])
        while q:
            x, first = q.popleft()
            if x != s and self.todo.get(x):
                return first
            for act, y in self.edges[x].items():
                if y not in seen:
                    seen.add(y)
                    q.append((y, first or act))
        return None

    def alive(self) -> bool:
        """The clock interrupt also runs when the main task hangs, so ask for something over CI-V."""
        return any(self.e.civ.cmd(3, timeout=2) for _ in range(3))

    def restart(self) -> None:
        print(f"{self.steps}: restart", flush=True)
        self.e.close()
        self.e = Emulator(self.a)
        self.take("power on again", ())

    def progress(self, t: float, gain: int) -> float:
        if time.time() - t < 60:
            return t
        print(f"{self.steps} steps, {len(self.todo)} states, {sum(map(len, self.todo.values()))} untried, {gain} addresses, "
              f"{len(self.found & self.entries)} new functions", flush=True)
        self.save()
        return time.time()

    def run(self) -> None:
        gain, t = 0, time.time()
        while time.time() < self.end:
            try:
                s = self.state()
                self.visits[s] += 1
                if self.a.path and s[0] < 3 and not any(s[1:5]):
                    for step in self.a.path.split(";"):
                        act = ("touch", *map(int, step.split(","))) if "," in step else ("civ", *bytes.fromhex(step[4:])) if step.startswith("civ ") else ("key", step)
                        self.do(act)
                        self.e.wait(500)
                        gain += self.take("path", act)
                    self.steps += 1
                    t = self.progress(t, gain)
                    continue
                if s not in self.todo:
                    self.todo[s] = self.actions(s)
                    self.rng.shuffle(self.todo[s])
                if self.rng.random() < self.a.mix:
                    act = self.background()
                elif self.todo[s]:
                    act = self.todo[s].pop()
                else:
                    act = self.path(s) if self.rng.random() < 0.85 else None
                    act = act or self.rng.choice(self.actions(s) + [("key", "EXIT")] * 3)
                self.steps += 1
                self.last.append(act)
                self.do(act)
                gain += self.take(s, act)
                if act[0] not in ("civ", "adc", "af", "rfsql"):
                    self.edges[s][act] = self.state()
                if self.steps % 20 == 0 and not self.alive():
                    raise TimeoutError(f"no CI-V answer; last actions {list(self.last)}")
            except (TimeoutError, OSError, RuntimeError, ValueError, struct.error) as x:
                print(f"{self.steps}: {type(x).__name__} {x} after {locals().get('act')}", flush=True)
                self.take("crash", locals().get("act"))
                self.restart()
            t = self.progress(t, gain)
        self.save()
        self.e.close()

    def save(self) -> None:
        (self.out / "executed.txt").write_text("".join("%x\n" % x for x in sorted(self.found)))
        (self.out / "states.txt").write_text("".join(f"{n}\t{s}\t{len(self.todo.get(s, []))}\n" for s, n in self.visits.most_common()))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--out", required=True)
    p.add_argument("--minutes", type=float, default=10)
    p.add_argument("--profile", choices=("rx", "tx", "sd", "menu"), default="rx")
    p.add_argument("--sd")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--known")
    p.add_argument("--entries")
    p.add_argument("--mix", type=float, default=0.06, help="share of random CI-V, knob and PA actions")
    p.add_argument("--path", help="with this, go here again whenever the main screen shows: keys, touches and CI-V, such as "
                                  "'civ 060301;MENU;180,244;240,90'")
    p.add_argument("--settle", type=int, default=150, help="ms of radio time after each action")
    p.add_argument("--eeprom", default=str(HERE / "riic2_eeprom_cal.img"))
    p.add_argument("--flash", default=str(FLASH))
    p.add_argument("--work", default=None, help="folder for temporary files")
    a = p.parse_args()
    Explorer(a).run()


if __name__ == "__main__":
    main()
