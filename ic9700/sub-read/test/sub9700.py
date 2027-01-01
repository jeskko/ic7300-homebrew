"""The real sub CPU program of an IC-9700 on the emulated main CPU's link, in place of JJ1BBY's inferred model.
The chip is OpenHamShack's STM32F030 model (see chip/), the program the user's own file."""
import ctypes as C

from emu_unicorn.sublink import refresh_cbus

BYTE = 192                                               # of the sub's 48 MHz: 8 bits at 2 Mbit/s
REQUEST, SEND_NOW, NRST = (5, 5), (5, 3), (5, 10)        # main CPU's pins; the sub's PB6, PB5, NRST
READY, OFFER = (0, 5), (5, 4)                            # the sub's PB7, PB4


class Chip:
    def __init__(self, lib, rom):
        self.L = L = C.CDLL(str(lib))
        u32, u64, p = C.c_uint32, C.c_uint64, C.c_void_p
        for n, r, a in (("new", p, [C.c_char_p]), ("run", None, [p, u64]), ("ticks", u64, [p]), ("reset", None, [p, u64]), ("pin", None, [p, u32, u32, u32]),
                        ("out", u32, [p, u32, u32]), ("offer", u32, [p]), ("byte", u32, [p, u32]), ("mem", u32, [p, u32]), ("info", u64, [p, u32])):
            f = getattr(L, "sub_" + n)
            f.restype, f.argtypes = r, a
        self.m = L.sub_new(rom)

    def __getattr__(self, n):
        f = getattr(self.L, "sub_" + n)
        return lambda *a: f(self.m, *a)

    def flash(self):
        return b"".join(self.mem(0x08000000 + a).to_bytes(4, "little") for a in range(0, 32768, 4))


class Link:
    PORT_WINDOW = SEND_NOW                               # names the board's plan asks for
    PORT, low = 5, False

    def __init__(self, machine, chip, greedy=1):
        self.bus, self.chip, self.scif, self.greedy = machine.bus, chip, machine.bus.scif[3], greedy
        bus, ports = self.bus, machine.bus.ports
        self.t0, self.seen, self.req, self.win, self.rst = bus.ticks, len(self.scif.tx), 1, 1, 1
        self.frames_in, self.frames_out, self.part, self.back = [], [], bytearray(), bytearray()
        self.resets, self.bytes_in, self.bytes_out = [], 0, 0
        self.garble = None                               # a test's own: f(number of the byte, byte) -> byte, or None = lost
        self.reply = None                                # the same for the bytes to the main CPU, while ours are on the link
        self.status = None
        ports.out_writes[:] = [f for f in ports.out_writes if getattr(f, "__self__", None) is not getattr(bus, "panel_hs", None)]
        ports.pull_downs[READY] = self.ready
        ports.pull_downs[OFFER] = self.offer
        chip.pin(1, 2, 0)
        self.last = -1
        bus.panel = bus.panel_hs = self
        refresh_cbus(bus)

    def now(self):
        return (self.bus.ticks - self.t0) * 3 // 2

    def ready(self):
        self.update()
        return self.chip.out(1, 7)

    def offer(self):
        self.update()
        return 0 if self.chip.offer() else self.chip.out(1, 4)

    def quiet(self):
        return 0                                         # at every slice

    def lines(self):
        p = self.bus.ports
        rst, req, win = p.driven(*NRST), p.driven(*REQUEST), p.driven(*SEND_NOW)
        if req and self.seen < len(self.scif.tx):        # stock raises it after the last byte; ours may lag behind
            req = 0
        c = self.chip
        if rst != self.rst:
            self.rst = rst
            c.reset(c.ticks())
            self.resets.append((self.bus.ticks / 32e6, rst))
            self.seen = len(self.scif.tx)
        if req != self.req:
            self.req = req
            c.pin(1, 6, req)
        if win != self.win:
            self.win = win
            c.pin(1, 5, win)

    def skip(self, seconds):
        """time passes for the sub CPU only"""
        self.t0 -= int(seconds * 32e6)
        self.last = -1
        self.update()

    def update(self):
        if self.bus.ticks == self.last:
            return
        self.last = self.bus.ticks
        c, until, tx = self.chip, self.now(), self.scif.tx
        self.lines()
        if not self.rst:
            c.reset(until)
            return
        t = c.ticks()
        while self.seen < len(tx) and t + BYTE <= until:
            t += BYTE
            c.run(t)
            b = tx[self.seen]
            self.seen += 1
            self.bytes_in += 1
            if self.garble:
                b = self.garble(self.bytes_in, b)
                if b is None:
                    continue
            c.byte(b)
            self.part.append(b)
            if b == 0xFE:
                self.frames_in.append(bytes(self.part))
                self.part.clear()
        self.lines()
        while self.bus._get(self.scif.base + 8, 2) & 0x10 and len(self.scif.rx) < self.greedy and t + BYTE <= until and (c.offer() or self.scif.rx):
            t += BYTE
            c.run(t)
            b = c.byte(0xFF)
            if self.reply:
                b = self.reply(len(self.scif.rx), b)
            self.scif.rx.append(b)
            self.bytes_out += 1
            self.back.append(b)
            if b == 0xFE or len(self.back) > 300:
                self.frames_out.append(bytes(self.back))
                self.back.clear()
        c.run(until)
        self.lines()
