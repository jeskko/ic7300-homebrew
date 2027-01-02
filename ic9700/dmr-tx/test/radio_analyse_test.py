#!/usr/bin/env python3
"""radio_analyse.py's "gate", "level", "key", "sound", "bursts" and "slots" on made signals: what was put in must come out. About a minute, no radio."""
import contextlib
import io
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import scipy.signal as sg

import radio_analyse as ra

sys.path.append(str(Path(__file__).resolve().parents[2] / "dmr-rx" / "test"))

FS, WHOLE = 96000, ra.RATE // 96000                      # made at 96 kHz, then brought to the recording's rate


def carrier(ramp_on, ramp_off, late, jitter, follows, rng):
    """10 s on the air; straight ramps of these lengths in ms, switched at the plan's times"""
    n = 10 * FS
    a = np.ones(n)
    for start, which in ((1, 0), (3.5, 1), (6, 2)):
        if not follows[which]:
            continue
        on, off = ramp_on[which], ramp_off[which]
        for i in range(34):
            s = start + .06 * i + (late + rng.uniform(-jitter, jitter)) / 1e3
            e = (min(start + .06 * i + .03, start + 2) * 1e3 + late + rng.uniform(-jitter, jitter)) / 1e3
            k = np.arange(int((s - .01) * FS), int((e + .02) * FS))
            t = k / FS * 1e3
            a[k] *= np.clip(np.maximum(1 - (t - s * 1e3 + off / 2) / off, (t - e * 1e3 + on / 2) / on), 0, 1)
    return a


def bits(n, deviation, offset=300):
    """-> frequency over time: random bits with a Gaussian filter"""
    rng = np.random.default_rng(1)
    b = np.repeat(rng.choice([-1., 1.], n // 20 + 1), 20)[:n]
    t = np.arange(-40, 41) / 20
    g = np.exp(-2 * (np.pi * .5 * t) ** 2 / np.log(2))
    return np.convolve(b, g / g.sum(), "same") * deviation + offset


def signal(path, a, f):
    """this level and frequency, recorded as by a HackRF"""
    z = np.r_[np.zeros(FS // 2), a * np.exp(2j * np.pi * np.cumsum(f) / FS), np.zeros(FS // 2)].astype(np.complex64)
    x = sg.resample_poly(z, WHOLE, 1).astype(np.complex64)
    x *= np.tile(np.exp(2j * np.pi * np.arange(144) * ra.UP / ra.RATE).astype(np.complex64), len(x) // 144 + 1)[:len(x)]
    r = np.random.default_rng(2)
    noise = r.standard_normal((2, 1 << 20), dtype=np.float32) * 1.5
    k = len(x)
    out = np.empty((k, 2), np.int8)
    for c, part in enumerate((x.real, x.imag)):
        out[:, c] = np.clip(np.rint(part * 40 + np.resize(noise[c], k)), -127, 127)
    out.tofile(path)


def gate_case(name, follows, ramp_on, ramp_off, late, jitter):
    with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(t, "x.cs8")
        signal(p, carrier(ramp_on, ramp_off, late, jitter, follows, np.random.default_rng(3)), bits(10 * FS, 1090))
        got = list(ra.gate(p).values())
    good = True
    for g, f, on, off in zip(got, follows, ramp_on, ramp_off):
        good &= bool(g) == f
        if g and f:
            good &= abs(g["rise"] - .8 * on) < .15 + .05 * on and abs(g["fall"] - .8 * off) < .15 + .05 * off and g["left"] < -30
            good &= all(abs(g[k][0] - late) < .1 + jitter / 2 and max(-g[k][1], g[k][2]) < jitter * 2 + .1 for k in ("on", "off"))
            good &= jitter < .3 or max(-g["on"][1], g["on"][2]) > jitter * .6
    return good, name, said.getvalue()


def level_case(name):
    steps = ((0, 1090, 300), (2, 2180, 300), (4, 3250, 300), (6, 1090, 300), (7, 545, 900), (9, 1090, 300))
    dev, off = np.zeros(10 * FS), np.zeros(10 * FS)
    for s, d, o in steps:
        dev[int(s * FS):], off[int(s * FS):] = d, o
    with tempfile.TemporaryDirectory() as t, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(t, "x.cs8")
        signal(p, np.ones(10 * FS), bits(10 * FS, dev, off))
        got = ra.level(p)
    good = len(got) >= 17
    for at, d, c in got:
        want = [x for x in steps if x[0] <= at + .01][-1]
        good &= abs(d / want[1] - 1) < .1 and abs(c - want[2]) < 60
    return good, name, said.getvalue()


def key_case(name):
    """gaps with a dropout of 0.2 ms where FM comes back; none in the third part, no gaps at all in the fourth"""
    n = 10 * FS
    a, f, t = np.ones(n), np.full(n, 300.), np.arange(n) / FS * 1e3
    for start, lead in ((1000, .5), (2600, 1), (4200, 1.5), (7400, 1.5)):
        for i in range(20):
            s, e = start + 60 * i + 2, start + 60 * i + 32
            k = slice(int((s - 10) * 96), int((e + 25) * 96))
            a[k] *= np.clip(np.maximum(1 - (t[k] - s) / 1.25, (t[k] - e) / 1.6), 0, 1)
            if start != 4200:
                a[int((e + lead + 1) * 96):int((e + lead + 1.2) * 96)] = .1
    a = np.r_[a[22 * 96:], np.ones(22 * 96)]                                             # the app's clock started 22 ms before the carrier
    k = slice(7200 * 96, 8800 * 96)
    f[k] += 700 * np.sin(2 * np.pi * t[k])
    f = np.r_[f[22 * 96:], np.full(22 * 96, 300.)]
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(d, "x.cs8")
        signal(p, a, f)
        one, two, three, four, five = ra.key(p).values()
    good = not four and all(o and abs(o["rise"] - 1.28) < .4 and abs(o["fall"] - 1) < .2 and o["left"] < -30 and abs(o["off"][0]) < .5 for o in (one, two, three, five))
    good = good and all(o["low"] < .2 and abs(o["short"] - .2) < .06 for o in (two, five)) and three["low"] > .35 and three["short"] < .03
    return good and abs(three["later"]) < 10 and abs(five["tone"] / 700 - 1) < .03 and abs(five["steady"] / 700 - 1) < .03, name, said.getvalue()


def sound_case(name, wraps=None):
    """a path like the real one: numbers that wrap around at `wraps`, pre-emphasis, high-pass at 200 Hz, low-pass, limiter at 4.4 kHz, 7.3 ms late;
    response and largest input must come back"""
    fs = ra.tones.RATE
    many, sine, n = ra.tones.many(), ra.tones.sine(), np.arange(10 * fs)
    t, x = n / fs, np.zeros(10 * fs)
    for a, b, g in ((1, 2.5, 2731), (2.5, 4, 10922), (4, 5.5, 43690)):
        k = (t >= a) & (t < b)
        x[k] = many[n[k] % 4800] * g
    for a, g in ((6, 4096), (7, 16384), (8, 60000)):
        k = (t >= a) & (t < a + 1)
        x[k] = sine[n[k] * 100 % 4800] * 2731. + sine[n[k] * 3 % 4800] * g
    hp, pre = sg.butter(2, 200, "high", fs=fs), (np.array([1, -.9]) * (600000 if wraps else 30000), [1.])
    x /= 2 ** 31
    if wraps:
        x = (x + wraps) % (2 * wraps) - wraps
        pre = (np.convolve(pre[0], sg.firwin(65, 3300, fs=fs)), [1.])                    # the real one has nothing above, and largest() counts on it
    f = np.clip(sg.lfilter(*pre, sg.lfilter(*hp, x)), -4400, 4400)
    f = np.r_[np.zeros(350), f[:-350]] + 300
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(d, "x.cs8")
        signal(p, np.ones(10 * FS), sg.resample_poly(f, 2, 1, padtype="line"))
        got, low, limit = ra.sound(p)
    w = ra.tones.TONES
    want = sg.freqz(*hp, worN=w, fs=fs)[1] * sg.freqz(*pre, worN=w, fs=fs)[1]
    ratio = got / want
    turn = np.angle(ratio * np.exp(-2j * np.pi * w * np.polyfit(w[20:], np.unwrap(np.angle(ratio[20:])), 1)[0] / 2 / np.pi))
    strong = (w >= 100) & (w <= (3000 if wraps else 4500))
    good = np.abs(20 * np.log10(np.abs(ratio[strong]))).max() < .3 and np.ptp(np.unwrap(turn)[strong]) < .15
    tone = np.abs(sg.freqz(*hp, worN=[30, 1000], fs=fs)[1] * sg.freqz(*pre, worN=[30, 1000], fs=fs)[1])
    if wraps:
        return good and abs(limit / wraps - 1) < .02, name, said.getvalue() + f"largest input {limit}, made with {wraps}\n"
    good = good and limit is None and all(abs(l[1] / (32767 * 2731 / 2 ** 31 * tone[1]) - 1) < .03 for l in low) and abs(low[2][0] / (32767 * 60000 / 2 ** 31 * tone[0]) - 1) < .1
    return good, name, said.getvalue() + f"worst level error {np.abs(20 * np.log10(np.abs(ratio[strong]))).max():.2f} dB, phase {np.ptp(np.unwrap(turn)[strong]):.2f} rad\n"


def bursts_case(name, save=None):
    """BURSTS through a path whose first stage has another filter in CW mode, 22 ms before the rest"""
    fs = ra.tones.RATE
    n = np.arange(20 * fs)
    k = n - fs
    x = np.where((k >= 0) & (k < 17.8 * fs), ra.tones.noise()[k % ra.tones.LONG] * np.where(k < 14.2 * fs, 600, 300), 0) / 2 ** 31
    t = (n - 2 * fs) % 2880 / 48
    on = (n >= 2 * fs) & (n < 18.8 * fs)
    cw = on & (t < 31.5)
    hp, pre, other = sg.butter(2, 200, "high", fs=fs), (np.array([1, -.9]) * 600000, [1.]), sg.butter(1, 1000, fs=fs)
    s = np.where(cw, sg.lfilter(*other, x) * 1.5, x)                                     # the first stage
    s = np.r_[np.zeros(1056), s[:-1056]]
    f = np.clip(sg.lfilter(*pre, sg.lfilter(*hp, s)), -4400, 4400) * ~cw + 300
    off = on & (t < 29.5)
    a = np.convolve(np.repeat(~off, 2), np.ones(144) / 144, "same")
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(d, "x.cs8")
        signal(p, a, np.repeat(f, 2))
        o = ra.bursts(p, save)
    return abs(o["delay"] - 22) < .1 and o["steady"][:200].mean() > .3 and o["own"][12:-12].max() < .1 and o["half"][12:-12].max() < .2, name, said.getvalue()


def timing_case(name, late, apart, louder):
    """TIMING: a handheld whose clock is 3 ppm fast and carrier 900 Hz off, and our noise between its bursts, `late` ms off the middle"""
    import dmr_signal
    fs = ra.tones.RATE
    n = np.arange(15 * fs)
    rng = np.random.default_rng(5)
    i = np.arange(250 * 288)
    s, place = np.zeros(len(i)), i % 288
    b = np.array(dmr_signal.voice_burst(1, 0, None, [0] * 216, dmr_signal.HANDHELD)).reshape(-1, 2)
    data = (1 - 2 * b[:, 0]) * (1 + 2 * b[:, 1])
    random = rng.choice((-3., -1., 1., 3.), len(i))
    on = (place >= 66) & (place < 198)
    sync = on & (place >= 66 + 54) & (place < 66 + 78) & (i // 288 % 6 == 0)
    s[on] = random[on]
    s[sync] = np.tile(data[54:78], sync.sum() // 24)
    t = np.arange(len(i) * 10) / 10
    u = (np.arange(-60, 61) + 1e-7) / 10
    rrc = (np.sin(np.pi * u * .8) + .8 * u * np.cos(np.pi * u * 1.2)) / (np.pi * u * (1 - (.8 * u) ** 2))
    f1 = 648 * np.convolve(np.kron(s, np.r_[1, np.zeros(9)]), rrc, "same")
    a1 = np.convolve(np.roll(np.repeat(on, 10), -5), np.ones(49) / 49, "same")
    k1 = n * (1 + 3e-6)
    f1, a1 = np.interp(k1, np.arange(len(f1)), f1), np.interp(k1, np.arange(len(a1)), a1) * apart
    start = int(3 * fs) + int(round((1315 / 48 + 30 + late - 65.95) * 48))               # the noise's first sample, before the path's delay. 3 s: 50 of its bursts
    x = np.where((n >= start) & (n < start + 11 * fs), ra.tones.noise()[(n - start) % ra.tones.LONG] * 600., 0) / 2 ** 31
    table = np.loadtxt(ra.Path(ra.__file__).resolve().parents[3] / "tools/dmr/ic9700_fm_path.txt").T
    q = np.arange(len(n) // 2 + 1) * fs / len(n)
    f2 = np.fft.irfft(np.fft.rfft(x) * (np.interp(q, table[0], table[1]) + 1j * np.interp(q, table[0], table[2])) * ((q > 70) & (q < 3290)) * np.exp(-2j * np.pi * q * .0225), len(n))
    t = (n - start) / 48 - 20                                                            # the plan's 60 ms begin at 1.02 s
    a2 = np.convolve((t >= 0) & (t < 180 * 60) & (t % 60 >= 30.3), np.ones(48) / 48, "same") * louder
    z = a1 * np.exp(2j * np.pi * np.cumsum(f1 + 900) / fs) + a2 * np.exp(2j * np.pi * np.cumsum(f2 - 300) / fs)
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as said:
        p = Path(d, "x.cs8")
        z = sg.resample_poly(z, 2, 1)
        signal(p, np.abs(z), np.r_[0, np.angle(z[1:] * np.conj(z[:-1]))] * FS / 2 / np.pi)
        o = ra.timing(p)
    drift = 11 / 2 * 3e-6 * 1e3                                                          # ms, at the middle of the run
    return abs(o["sound"] - late) < .03 + drift and abs(o["ppm"] + 3) < .5 and ("rise" not in o or abs(o["rise"] - o["sound"] + 15.7) < .2), name, said.getvalue() + f"made with {late:+} ms\n"


def slots_case(name):
    """SLOTS: as above, no carrier before and after, edges that overshoot with the shortest lead, every second of the first 65 marks a step late; a weak one is left before (-30 dB)"""
    fs = ra.tones.RATE
    n = np.arange(21 * fs)                                                               # the app begins at 0.5 s
    now = n / fs - .5
    k = n - int(1.5 * fs)
    x = np.where((k >= 0) & (k < 16.6 * fs), ra.tones.noise()[k % ra.tones.LONG] * 600., 0) / 2 ** 31
    t = (n - int(2.5 * fs)) % 2880 / 48
    on = (now >= 2) & (now < 17.6)
    lead = np.array(ra.LEADS)[np.clip((now - 2) // 3.9, 0, 3).astype(int)]
    cw = on & (t < 31.5)
    hp, pre, other = sg.butter(2, 200, "high", fs=fs), (np.array([1, -.9]) * 600000, [1.]), sg.butter(1, 1000, fs=fs)
    s = np.where(cw, sg.lfilter(*other, x) * 1.5, x)
    s = np.r_[np.zeros(1056), s[:-1056]]
    f = np.clip(sg.lfilter(*pre, sg.lfilter(*hp, s)), -4400, 4400) * ~cw + 300
    burst = ((now - 2) // .06).astype(int)
    slow = on & (burst < 65) & (burst % 2 == 1)
    lit = (now >= 1) & (now < 17.6) & ~(on & (t < 31.5 - lead + .5 * slow))
    a = np.convolve(np.repeat(lit, 2), np.ones(96) / 96, "same")
    a = a * (1 + .8 * np.repeat(on & (lead == 1) & (t > 31.5) & (t < 31.7), 2))
    a[(np.repeat(now, 2) > 0) & (np.repeat(now, 2) < .9)] = 10 ** (-30 / 20)
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as said:
        p, known = Path(d, "x.cs8"), Path(d, "known.npz")
        bursts_case("", known)                                                           # the same path: its filters must fit here
        signal(p, a, np.repeat(f, 2))
        o = ra.slots(p, known)
    good = abs(o["from"] - 1) < .002 and abs(o["to"] - 17.6) < .002 and abs(o["before"] + 30) < 1.5 and o["after"] < -35
    good = good and all(abs(o[v][1] + ra.LEADS[v]) < .12 for v in (1, 2, 3)) and o[1][5] > .1 and o[2][5] == 0 and abs(o["delay"] - 22) < .1
    good = good and not o["steps"][0].any() and not o["steps"][1][65:].any() and (o["steps"][1][:65] == np.arange(65) % 2).all()
    return good and o["known"][:, 24:-12].max() < .2 and o["own"][:, 24:-12].max() < .15, name, said.getvalue()


def main():
    cases = [(gate_case, "all three follow, the third with 8 ms", (True,) * 3, (3.6, 1.6, 8), (3.6, 1.6, 8), .4, .05),
             (gate_case, "bit 16 does nothing, switching uneven by 0.5 ms", (True, False, True), (1.6, 1, 3.6), (3.6, 1, 3.6), 1.2, .5),
             (gate_case, "nothing follows", (False,) * 3, (1, 1, 1), (1, 1, 1), 0, 0),
             (level_case, "deviation and centre in steps"), (key_case, "KEY: dropouts where FM comes back, one part without, one that does nothing, a tone"),
             (sound_case, "SOUND: a known filter comes back"), (sound_case, "SOUND: numbers that wrap around, filter and limit come back", .2),
             (bursts_case, "BURSTS: a path that changes within the burst comes back"),
             (slots_case, "SLOTS: edges, overshoot, what is left before and after, and the path come back"),
             (timing_case, "TIMING: 4.3 ms late, ours 6 dB weaker", 4.3, 1., .5), (timing_case, "TIMING: 0.4 ms early, ours 6 dB louder", -.4, .5, 1.)]
    with ProcessPoolExecutor(4) as pool:
        done = [f.result() for f in [pool.submit(*c) for c in cases]]
    for good, name, said in done:
        print("ok   " if good else "FAIL ", name)
        if not good or "-v" in sys.argv:
            print(said)
    sys.exit(sum(not g for g, _, _ in done))


if __name__ == "__main__":
    main()
