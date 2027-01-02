#!/usr/bin/env python3
"""radio_capture.py against a pretended IC-9700 on a pseudo terminal and a pretended HackRF: the good case and what can go wrong.
No hardware is used."""
import os
import pty
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tty
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDRESS = 0x94                                                   # not the factory's A2, as on the radio this is for


class Pretended:
    def __init__(self, fault="", app=None):
        self.made = time.monotonic()
        self.app = app                                           # (plan, state, limit) of TX TEST
        self.fault, self.tx, self.log, self.longest, self.since = fault, 0, [], 0, 0
        self.freq, self.mode, self.lv, self.bk = 145600000, b"\x05\x00\x01", {0x0A: 128, 0x0C: 90}, b"\x01"
        self.first = self.now()
        self.fd, slave = pty.openpty()
        tty.setraw(slave)
        self.port = os.ttyname(slave)
        self.keep = slave
        threading.Thread(target=self.run, daemon=True).start()

    def now(self):
        return self.freq, self.mode, dict(self.lv), self.bk

    def key(self, on):
        if on and not self.tx:
            self.since = time.monotonic()
        if not on and self.tx:
            self.longest = max(self.longest, time.monotonic() - self.since)
        self.tx = on

    def answer(self, c):
        ok, b = b"\xfb", lambda n: bytes.fromhex(f"{n:04d}")
        le = lambda n: bytes.fromhex(f"{n:010d}")[::-1]
        if c == b"\x19\x00":
            return c + b"\xa2"
        if c == b"\x03":
            return c + le(self.freq)
        if c == b"\x1c\x03":
            return c + le(self.freq + (5000000 if self.fault == "shift" else 0))
        if c == b"\x0f":
            return c + (b"\x12" if self.fault == "duplex" else b"\x10")
        if c[0] == 5:
            self.freq = int(c[1:][::-1].hex())
            return ok
        if c == b"\x26\x00":
            return c + self.mode
        if c[:2] == b"\x26\x00":
            self.mode = c[2:]
            return ok
        if c[0] == 0x14:
            if len(c) == 2:
                return c + b(self.lv[c[1]])
            if self.fault != "power stuck" or c[1] != 0x0A:
                self.lv[c[1]] = int(c[2:].hex())
            return ok
        if c == b"\x15\x11":
            return c + b(213 if self.fault == "hot" and time.monotonic() - self.since > .5 else 4)
        if c == b"\x15\x12":
            return c + b(200 if self.fault == "swr" and time.monotonic() - self.since > .5 else 10)
        if c in (b"\x16\x42", b"\x16\x43", b"\x16\x4b"):                                  # and 16 5D is refused
            return c + bytes([self.fault == "tone" and c[1] == 0x42 and self.mode[0] == 5])
        if c == b"\x1a\x05\x00\x23":                                                      # and the treble is refused
            return c + b"\x07"
        if c == b"\x16\x47":
            return c + self.bk
        if c[:2] == b"\x16\x47":
            self.bk = c[2:]
            return ok
        if c == b"\x1c\x00":
            return c + bytes([self.tx])
        if c[:2] == b"\x1c\x00":
            self.key(c[2])
            return ok
        if c == b"\x1a\xd6" and self.app is not None:
            plan, state, limit = self.app
            last = "" if plan != 7 else "" .join(("-1000,", "9" if time.monotonic() - self.made > 3 and self.fault != "nobody" and not (self.fault == "stops" and time.monotonic() - self.made > 4) else "0", ",100,-700,3,0"))
            return c + f"TXTEST 3 {plan} {state} {limit} {self.lv[0x0A]} 0 0 0 0 0 0 0 {int(time.monotonic() - self.made > 2 and self.fault != 'no steps')} 0 -3487 {last}".encode()
        if c == b"\x1a\xd6" and self.fault == "no app":
            return c + b"\x49"                                                       # stock's answer: a temperature
        return ok if c[0] == 0x17 else b"\xfa"

    def run(self):
        buf = b""
        while True:
            try:
                buf += os.read(self.fd, 256)
            except OSError:
                return
            while b"\xfd" in buf:
                f, buf = buf.split(b"\xfd", 1)
                self.log.append(f[4:])
                os.write(self.fd, f + b"\xfd")                                       # the echo
                if f[2] not in (0, ADDRESS):
                    continue
                if self.fault == "deaf" and self.tx and time.monotonic() - self.since > .5 and f[4:6] != b"\x1c\x00":
                    continue
                os.write(self.fd, bytes([0xFE, 0xFE, 0, ADDRESS, 0, 0, 0xFD, 0xFE, 0xFE, 0xE0, ADDRESS]) + self.answer(f[4:]) + b"\xfd")


CASES = (("only look", "", [], 0, False), ("address given", "", ["--address", "94"], 0, False), ("wrong address", "", ["--address", "a2"], 1, False), ("both", "", ["--transmit", "both"], 0, True), ("named file", "", ["--transmit", "dstar", "--name", "gate"], 0, True), ("FM", "", ["--transmit", "fm", "--name", "key"], 0, True), ("FM with a tone", "tone", ["--transmit", "fm"], 1, False),
         ("20 % power", "", ["--transmit", "fm", "--power", "20"], 0, True, (5, 1, 51)), ("power in D-STAR", "", ["--transmit", "dstar", "--power", "20"], 1, False), ("too long at power", "", ["--transmit", "fm", "--power", "20", "--seconds", "25"], 1, False),
         ("more power than asked", "hot", ["--transmit", "fm", "--power", "20"], 1, True, (5, 1, 51)), ("full power", "hot", ["--transmit", "fm", "--power", "100"], 0, True, (4, 1, 255)),
         ("without the app", "no app", ["--transmit", "fm"], 0, True), ("20 %, without the app", "no app", ["--transmit", "fm", "--power", "20"], 1, False),
         ("app not armed", "", ["--transmit", "fm"], 1, False, (5, 0, 0)), ("20 %, app's limit 0", "", ["--transmit", "fm", "--power", "20"], 1, False, (5, 1, 0)),
         ("app armed for D-STAR", "", ["--transmit", "fm"], 1, False, (0, 1, 0)), ("steps not found", "no steps", ["--transmit", "fm"], 1, False, (5, 1, 0)), ("TIMING", "", ["--transmit", "fm", "--power", "20"], 0, True, (7, 1, 51)), ("TIMING, nobody heard", "nobody", ["--transmit", "fm", "--wait", "4"], 1, False, (7, 1, 0)), ("TIMING, handheld stops", "stops", ["--transmit", "fm"], 1, False, (7, 1, 0)),
         ("app armed for GRID", "", ["--transmit", "fm"], 1, False, (6, 1, 0)),
         ("bad antenna", "swr", ["--transmit", "dstar"], 1, True),
         ("repeater shift found while sending", "shift", ["--transmit", "dstar"], 1, True), ("repeater shift set", "duplex", ["--transmit", "dstar"], 1, False),
         ("power can't be set", "power stuck", ["--transmit", "dstar"], 1, False), ("no HackRF", "no hackrf", ["--transmit", "cw"], 1, False),
         ("radio stops answering", "deaf", ["--transmit", "dstar"], 1, True), ("stopped from outside", "", ["--transmit", "dstar", "--seconds", "8"], 1, True))


def one(case, t, hack):
    name, fault, args, code, sent, *app = case
    r = Pretended(fault, *app)
    env = dict(os.environ, **({"NO_HACKRF": "1"} if fault == "no hackrf" else {}))
    p = subprocess.Popen([sys.executable, str(HERE / "radio_capture.py"), "--freq", "434400000", "--port", r.port, "--seconds", "2", "--out", str(Path(t, name)), "--hackrf", str(hack), *args],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    if name.startswith("stopped"):
        time.sleep(4)
        p.send_signal(signal.SIGTERM)
    out = p.communicate(timeout=60)[0]
    good = (p.returncode != 0) == code and not r.tx and (r.longest > 0) == sent and r.longest < 4 and (r.now() == r.first or fault == "power stuck")
    if name == "named file":
        good = good and [f.name for f in Path(t, name).iterdir()] == ["dstar-gate.cs8"]
    if name == "FM":
        good = good and [f.name for f in Path(t, name).iterdir()] == ["fm-key.cs8"] and b"\x26\x00\x05\x00\x01" in r.log and "FM TX tone: bass +2, treble unknown" in out
    if "power" in name and sent and code == 0:
        good = good and b"\x14\x0a" + bytes.fromhex("0255" if name == "full power" else "0051") in r.log
    print(f"{'ok   ' if good else 'FAIL '} {name}: exit {p.returncode}, sent {r.longest:.1f} s, off {not r.tx}, settings back {r.now() == r.first}; {out.strip().splitlines()[-1][:110]}")
    return good


def main():
    with tempfile.TemporaryDirectory() as t:
        hack = Path(t, "hackrf")
        hack.write_text("#!/bin/sh\n[ -n \"$NO_HACKRF\" ] && exit 1\nhead -c 1000 /dev/zero >\"$2\"; exec sleep 3.5\n")
        hack.chmod(0o755)
        with ThreadPoolExecutor(len(CASES)) as pool:                                 # they mostly wait
            good = list(pool.map(lambda c: one(c, t, hack), CASES))
    sys.exit(good.count(False))


if __name__ == "__main__":
    main()
