#!/usr/bin/env python3
"""Recordings of an IC-9700 for notes/ic9700-dmr-tx.md: a D-STAR transmission, fast CW dots, or FM for ../../tx-test. The radio is run
over USB (CI-V), a HackRF a few metres away records. DUMMY LOAD on the radio's 430 MHz connector; no cable between the two.

    test/radio_capture.py --freq 434400000            shows the radio's state and the plan; nothing is changed or sent
    test/radio_capture.py --freq 434400000 --transmit dstar|cw|both|fm

Set by hand before (menu numbers differ between firmware versions, so they aren't touched here): CW rise time 2 ms, time-out timer
3 min, USB SEND and USB keying off. Lowest power unless --power says more (FM only, 20 s at most). The transmitter is switched off after --seconds, on any error, on Ctrl-C, and when the
SWR or the power reads too high; the old frequency, mode, power, key speed and break-in come back at the end."""
import argparse
import glob
import signal
import subprocess
import sys
import time
from pathlib import Path

import serial

RATE, UP = 2880000, 500000
MODE = {"dstar": b"\x17\x00\x01", "cw": b"\x03\x00\x01", "fm": b"\x05\x00\x01"}      # mode, data mode off, filter 1
SHAPE = {b"\x1a\x05\x00\x23": "bass", b"\x1a\x05\x00\x24": "treble"}     # SET > Tone Control > TX > FM; 5 is the middle
TONES = {b"\x16\x42": "repeater tone", b"\x16\x43": "tone squelch", b"\x16\x4b": "DTCS", b"\x16\x5d": "tone function"}


class Refused(Exception):
    pass


class Radio:
    def __init__(self, port, baud, address):
        self.s = serial.Serial()
        self.s.port, self.s.baudrate, self.s.timeout, self.s.dtr, self.s.rts = port, baud, .05, False, False
        self.address = address
        self.s.open()
        self.s.reset_input_buffer()
        if address is None:
            self.address = self.find()

    def find(self):
        """The CI-V address is a setting (A2 from the factory): ask everybody for the model, take the sender's address."""
        for _ in range(3):
            self.s.write(b"\xfe\xfe\x00\xe0\x19\x00\xfd")
            end, buf = time.monotonic() + .6, b""
            while time.monotonic() < end:
                buf += self.s.read(64)
                at = buf.find(b"\xfe\xfe\xe0")
                if at >= 0 and buf[at + 4:at + 8] == b"\x19\x00\xa2\xfd":
                    return buf[at + 3]
        raise TimeoutError("no IC-9700 answers on this port")

    def ask(self, command, tries=3):
        """Send a command; -> what follows the command in the answer, b"" for a plain OK."""
        head = command[:4] if command[:2] == b"\x1a\x05" else command[:2] if command[0] in (0x14, 0x15, 0x16, 0x1A, 0x1C, 0x26, 0x19) else command[:1]
        for _ in range(tries):
            self.s.write(b"\xfe\xfe" + bytes([self.address, 0xE0]) + command + b"\xfd")
            end, buf = time.monotonic() + .6, b""
            while time.monotonic() < end:
                buf += self.s.read(64)
                while b"\xfd" in buf:
                    frame, buf = buf.split(b"\xfd", 1)
                    frame = frame[frame.rfind(b"\xfe\xfe") + 2:]
                    if frame[:2] != bytes([0xE0, self.address]):
                        continue                            # our own echo, or news for everybody
                    if frame[2:] == b"\xfb":
                        return b""
                    if frame[2:] == b"\xfa":
                        raise Refused(command.hex(" "))
                    if frame[2:].startswith(head):
                        return frame[2 + len(head):]
        raise TimeoutError("no answer to " + command.hex(" "))

    def level(self, command):                               # 4 BCD digits, 0 to 255
        return int(self.ask(command).hex())

    def frequency(self, command=b"\x03"):
        return int(self.ask(command)[:5][::-1].hex())

    def off(self):
        """Receive, and make sure of it."""
        for _ in range(10):
            try:
                self.ask(b"\x1c\x00\x00", 1)
                if self.ask(b"\x1c\x00", 1) == b"\x00":
                    return True
            except (TimeoutError, Refused, serial.SerialException):
                pass
            time.sleep(.1)
        print("\n*** THE RADIO DOES NOT CONFIRM RECEIVE: switch it off by hand ***\n", file=sys.stderr)
        return False


def bcd(n):
    return bytes.fromhex(f"{n:04d}")


def state(r):
    mode = r.ask(b"\x26\x00")
    return {"frequency": r.frequency(), "mode": mode[:3], "power": r.level(b"\x14\x0a"), "speed": r.level(b"\x14\x0c"), "break-in": r.ask(b"\x16\x47"),
            "duplex": r.ask(b"\x0f")}


def restore(r, old):
    ok = True
    for name, command in (("frequency", b"\x05" + bytes.fromhex(f"{old['frequency']:010d}")[::-1]), ("mode", b"\x26\x00" + old["mode"]),
                          ("power", b"\x14\x0a" + bcd(old["power"])), ("speed", b"\x14\x0c" + bcd(old["speed"])), ("break-in", b"\x16\x47" + old["break-in"])):
        try:
            r.ask(command)
        except (TimeoutError, Refused) as e:
            ok = False
            print(f"could not set back {name}: {e}", file=sys.stderr)
    return ok


APP = ("plan", "state", "limit", "power", "runs", "ticks", "switched", "lost", "late", "probes", "first", "found", "step", "pace")
APP_PLANS, APP_STATES = ("GATE", "LEVEL", "KEY", "SOUND", "BURSTS", "SLOTS", "GRID", "TIMING", "CALL"), ("not armed", "armed", "running", "done", "stopped")


def app(r):
    """What TX TEST (0.9.0 and later) says while it is open: it answers CI-V 1A D6 with text. -> None without it"""
    try:
        words = r.ask(b"\x1a\xd6").split(b" ")
    except Refused:
        return None
    if words[:2] != [b"TXTEST", b"3"] or len(words) != len(APP) + 3:
        return None
    says, last = dict(zip(APP, map(int, words[2:]))) | {"seen": words[-1].decode()}, words[-1].split(b",")
    if says["plan"] == 7:                                   # TIMING: place and number of the handheld's syncs, ms since the last, ...
        says |= {"seen": ""} | dict(zip(("slot", "syncs", "age", "fine", "moved", "missed"), map(int, last)))
    return says


def handheld(r, seconds):
    """TIMING: wait until the app knows when the handheld's bursts come"""
    print(f"waiting for the handheld: press its PTT now, and hold it until the radio has stopped ({seconds} s at most)", flush=True)
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        says = app(r)
        if not says or says["state"] != 1:
            break
        if says["syncs"] >= 5 and says["age"] < 800:
            print(f"heard: {says['syncs']} syncs in step, at {says['slot'] / 256 / 48:+.3f} ms of the steps' 60 ms; {says['missed']} blocks of the IF missed", flush=True)
            return
        time.sleep(.2)
    raise RuntimeError("TX TEST has not heard a handheld: nothing was sent")


def one(r, a, kind):
    """One recording with one transmission in the middle."""
    r.ask(b"\x05" + bytes.fromhex(f"{a.freq:010d}")[::-1])
    r.ask(b"\x26\x00" + MODE[kind])
    setting = round(a.power * 255 / 100)
    r.ask(b"\x14\x0a" + bcd(setting))
    if kind == "cw":
        r.ask(b"\x14\x0c" + bcd(255))                       # 48 WPM: a dot is 25 ms
        r.ask(b"\x16\x47\x00")                              # break-in off: PTT holds the radio in transmit between the dots
    time.sleep(.3)
    now = state(r)
    if now["frequency"] != a.freq or now["mode"][0] != MODE[kind][0] or now["power"] != setting or r.ask(b"\x1c\x00") != b"\x00":
        raise RuntimeError(f"the radio is not set as asked: {now}")
    says = app(r)
    until = time.monotonic() + 25
    while says and says["state"] == 1 and says["plan"] in (4, 5, 7, 8) and not says["found"] and time.monotonic() < until:
        time.sleep(.5)                                      # it looks for the FPGA's steps, 6 s or more after ARM
        says = app(r)
    if says:
        print(f"TX TEST: {APP_PLANS[says['plan']]}, {APP_STATES[says['state']]}, limit {says['limit']} of 255, power {says['power']}")
        if says["state"] != 1:
            raise RuntimeError("TX TEST is open but not armed: nothing was sent")
        if (APP_PLANS[says["plan"]] in ("GATE", "LEVEL")) != (kind == "dstar") or says["plan"] == 6:
            raise RuntimeError("TX TEST's plan is for another mode: nothing was sent")
        if says["plan"] in (4, 5, 7, 8) and not says["found"]:
            raise RuntimeError("TX TEST has not found the FPGA's steps: nothing was sent")
        if setting > says["limit"]:
            raise RuntimeError("TX TEST's LIMIT is below the power asked for: nothing was sent")
    elif a.power:
        raise RuntimeError("more than the lowest power only with TX TEST 0.9.0 open and armed: nothing was sent")
    for command, name in TONES.items() if kind == "fm" else ():
        try:
            if r.ask(command).strip(b"\0"):
                raise RuntimeError(f"{name} is on: it would be in the recording, switch it off first")
        except Refused:                                     # not every model and version knows all four
            pass
    if kind == "fm":                                        # only read: a learned path belongs to these settings
        shape = []
        for command, name in SHAPE.items():
            try:
                shape.append(f"{name} {int(r.ask(command).hex()) - 5:+d}")
            except (Refused, TimeoutError, ValueError):
                shape.append(f"{name} unknown")
        print("FM TX tone: " + ", ".join(shape))
    timing = bool(says) and says["plan"] == 7
    if timing:
        handheld(r, a.wait)
    out, seen = a.out / f"{kind}{a.name and '-' + a.name}.cs8", {}
    total = a.seconds + 3.5
    hack = subprocess.Popen([a.hackrf, "-r", str(out), "-f", str(a.freq - UP), "-s", str(RATE), "-l", str(a.lna), "-g", str(a.vga), "-a", "0",
                             "-n", str(int(total * RATE))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        if hack.poll() is not None:
            raise RuntimeError("the HackRF does not record")
        if timing and ((says := app(r)) is None or says["state"] != 1 or says["syncs"] < 5 or says["age"] > 800):
            raise RuntimeError("the handheld has stopped: nothing was sent")
        start = time.monotonic()
        r.ask(b"\x1c\x00\x01", 1)
        sent = r.frequency(b"\x1c\x03")
        if sent != a.freq:
            raise RuntimeError(f"transmitting on {sent} Hz: repeater shift or split is on")
        swr = power = 0
        expected = a.power * 143 / 50 if a.power <= 50 else 143 + (a.power - 50) * 70 / 50     # the meter: 143 = half, 213 = full
        most = max(60, expected + 40)
        keyed = 0.
        while time.monotonic() - start < a.seconds:
            if kind == "cw" and time.monotonic() - start >= keyed:
                r.ask(b"\x17" + b"^" + b"5" * 24)           # 120 dots without a pause: 6 s
                keyed += 5.9
            power, swr = max(power, r.level(b"\x15\x11")), max(swr, r.level(b"\x15\x12"))
            if swr > 80 or power > most:
                raise RuntimeError(f"stopped: SWR reading {swr} (80 = 2.0), power reading {power} (143 = half)")
            if says and (now := app(r)):                    # what it saw of its own edges, 67 in a second, the last 32 each time
                seen.update({now["probes"] - len(now["seen"]) + k: int(c) for k, c in enumerate(now["seen"])})
            else:
                time.sleep(.1)
        if timing and now:
            print(f"TIMING: the handheld was at {says['slot'] / 256:.2f} samples, {says['syncs']} syncs; our sound shifted by {now['fine'] / 256:+.2f}, IF against the steps moved by {now['moved'] / 256:+.2f} samples of 48 kHz")
        elif says and now:
            first = now["first"]
            out.with_suffix(".txt").write_text("".join(f"{k - first} {seen[k]}\n" for k in sorted(seen) if k >= first))
        if says and now:
            print(f"TX TEST: {APP_STATES[now['state']]}, {now['switched']} edges, {now['late']} at another step than planned, {now['lost']} blocks of sound lost, found {now['found']}")
        print(f"{kind}: sent {time.monotonic() - start:.1f} s; highest readings: power {power}, SWR {swr} (0 = 1.0, 48 = 1.5)")
    finally:
        if kind == "cw":
            try:
                r.ask(b"\x17\xff", 1)                       # stop the message
            except (TimeoutError, Refused, serial.SerialException):
                pass
        r.off()
        try:
            hack.wait(total + 5)
        except subprocess.TimeoutExpired:
            hack.terminate()
    print(f"  {out}, {out.stat().st_size / 2 / RATE:.1f} s, signal {UP / 1000:+.0f} kHz from the HackRF's frequency")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--freq", type=int, required=True), p.add_argument("--transmit", choices=["dstar", "cw", "both", "fm"])
    p.add_argument("--port"), p.add_argument("--baud", type=int, default=115200), p.add_argument("--address", type=lambda v: int(v, 16), help="CI-V address in hex; found by itself when left out")
    p.add_argument("--seconds", type=float, default=10), p.add_argument("--out", type=Path, default=Path("scratch/dmr-tx/radio")), p.add_argument("--name", default="", help="added to the file name: gate -> dstar-gate.cs8")
    p.add_argument("--lna", type=int, default=16), p.add_argument("--vga", type=int, default=16), p.add_argument("--hackrf", default="hackrf_transfer")
    p.add_argument("--wait", type=float, default=90, help="TIMING: seconds to wait for the handheld")
    p.add_argument("--power", type=int, default=0, help="percent; the dummy load must take it")
    a = p.parse_args()
    if not 430000000 <= a.freq <= 440000000:
        p.error("70 cm only")
    if not 1 <= a.seconds <= 30:
        p.error("1 to 30 seconds")
    if not 0 <= a.power <= 100 or a.power and (a.transmit != "fm" or a.seconds > 20):
        p.error("more than the lowest power: 1 to 100 %, only --transmit fm, 20 s at most")
    if not a.name.replace("-", "").isalnum() and a.name:
        p.error("a name of letters, digits and -")
    ports = [a.port] if a.port else sorted(glob.glob("/dev/serial/by-id/*IC-9700*A-if00*"))
    if len(ports) != 1:
        p.error(f"which port? {ports}")
    r = Radio(ports[0], a.baud, a.address)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("stopped"))
    if r.ask(b"\x19\x00") != b"\xa2":
        sys.exit("this is not an IC-9700")
    old = state(r)
    print(f"the radio now (CI-V address {r.address:02X}):", {k: v.hex(" ") if isinstance(v, bytes) else v for k, v in old.items()})
    if r.ask(b"\x1c\x00") != b"\x00":
        sys.exit("the radio is transmitting already")
    if old["duplex"] not in (b"\x00", b"\x10"):
        sys.exit("split or repeater shift is on: switch it off first")
    print(f"plan: {a.transmit or 'dstar, cw'} on {a.freq / 1e6} MHz, {f'POWER {a.power} %' if a.power else 'lowest power'}, {a.seconds:.0f} s each")
    if not a.transmit:
        return print("nothing was changed or sent")
    a.out.mkdir(parents=True, exist_ok=True)
    try:
        for kind in ("dstar", "cw") if a.transmit == "both" else (a.transmit,):
            one(r, a, kind)
    finally:
        r.off()
        if restore(r, old):
            print("the radio is back as it was:", "yes" if state(r) == old else f"NOT QUITE: {state(r)}")


if __name__ == "__main__":
    main()
