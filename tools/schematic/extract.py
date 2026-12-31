#!/usr/bin/env python3
"""Turn one sheet of an Icom schematic PDF (vector drawing with real text) into parts, pins and nets.

How it reads the drawing (all sizes in units of the drawing grid, g):
  wires    thin horizontal/vertical strokes; they join where ends meet or where a junction dot sits
  buses    thick strokes; a wire enters a bus with a curved corner and carries a name there
  boxes    thin rectangles: ICs, connectors, "to other sheet" boxes
  symbols  everything else (zigzags, capacitor plates, diagonals, curves), grouped by contact
A wire that ends on a symbol or a box without a dot is a pin of it.
"""
import math, re, statistics
from collections import Counter, defaultdict
from svgprim import page

REF = re.compile(r'^(IC|EP|CP|RL|FI|DS|BT|MC|SP|MP|TP|WS|VR|[CRLDQJXSWFJPT])\d{1,4}$')
PINNO = re.compile(r'^([A-Z]{0,2}\d{1,3}|[A-Z])$')


class DSU:
    def __init__(self): self.p = []
    def new(self):
        self.p.append(len(self.p))
        return len(self.p) - 1
    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a
    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def pdist(p, a, b):
    """Distance from p to segment ab."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0 if l2 == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def near(p, q, t): return abs(p[0] - q[0]) <= t and abs(p[1] - q[1]) <= t
def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)
def inside(p, b, m=0): return b[0] - m <= p[0] <= b[2] + m and b[1] - m <= p[1] <= b[3] + m
def overlap(a, b, m=0): return a[0] <= b[2] + m and b[0] <= a[2] + m and a[1] <= b[3] + m and b[1] <= a[3] + m
def hv(a, b, t=0.03):
    """Horizontal or vertical? Some long wires in the drawing are very slightly slanted."""
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    lo, hi = min(dx, dy), max(dx, dy)
    return lo < t or (hi > 1 and lo < 0.045 * hi and lo < 0.25)


class Wire:
    """One straight wire piece."""
    __slots__ = ('a', 'b', 'node', 'order')
    def __init__(self, a, b, node, order): self.a, self.b, self.node, self.order = a, b, node, order
    def len(self): return math.hypot(self.a[0] - self.b[0], self.a[1] - self.b[1])
    def horiz(self): return abs(self.a[1] - self.b[1]) < abs(self.a[0] - self.b[0])


class Sym:
    """A group of touching symbol strokes, or a box."""
    def __init__(self, kind, lines, box):
        self.kind, self.lines, self.box = kind, lines, box
        self.pins = []          # dicts: node, at, dir, no, name
        self.ref = self.value = None
        self.fills = []


class Text:
    def __init__(self, w, g):
        self.t = w.text
        self.box = (w.x0 / g, w.y0 / g, w.x1 / g, w.y1 / g)
        self.c = ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)
        self.w, self.h = self.box[2] - self.box[0], self.box[3] - self.box[1]
        self.vert = self.h > self.w * 1.2 if len(self.t) > 1 else False
        self.role = None


class Sheet:
    def __init__(self, pdf, n, cache=None):
        self.n = n
        self.paths, words, self.size = page(pdf, n, cache)
        zz = []
        for p in self.paths:
            for s in p.subs:
                z = self.zigzag(s.pts)
                if p.stroke and not s.curved and z:
                    b = bbox(s.pts[z[0]:z[1] + 1])
                    zz.append(max(b[2] - b[0], b[3] - b[1]) / 1.8)
        self.g = statistics.median(zz) if len(zz) > 3 else 5.1
        g = self.g
        self.texts = [Text(w, g) for w in words]
        self.dsu = DSU()
        self.wires, self.dots, self.buses, self.syms, self.dashed = [], [], [], [], []
        self.warn = []
        self.classify()
        self.find_relays()
        self.connect()
        self.group()
        self.pins()

    @staticmethod
    def zigzag(pts):
        """(first, last) vertex index of a resistor zigzag inside a polyline, or None."""
        d = [not hv(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        i = 0
        while i < len(d):
            j = i
            while j < len(d) and d[j]:
                j += 1
            if j - i >= 6:
                return i, j
            i = j + 1
        return None

    def add_wire(self, a, b, node, order):
        w = Wire(a, b, node, order)
        self.wires.append(w)
        return w

    # -- 1: what is each stroke ------------------------------------------------------------------
    def classify(self):
        g = self.g
        self.strokes, self.boxes, self.fills = [], [], []
        entries, thick = [], []
        for order, p in enumerate(self.paths):
            for s in p.subs:
                pts = [(x / g, y / g) for x, y in s.pts]
                flat = [(x / g, y / g) for x, y in s.flat]
                b = bbox(flat)
                w, h = b[2] - b[0], b[3] - b[1]
                if not p.stroke:
                    if s.curved and abs(w - h) < 0.06 and 0.3 < min(w, h) and max(w, h) < 0.42:      # a dot drawn as a disc
                        self.dots.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
                    if max(w, h) < 4:
                        self.fills.append(b)
                    continue
                if 0.8 < p.width < 1.3:
                    if s.curved and max(w, h) < 0.35:
                        self.dots.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
                    else:
                        thick.append(flat)
                    continue
                if p.width > 0.6:
                    continue
                if s.curved and p.fill and p.width > 0.42 and max(w, h) < 0.25:      # a small filled ring (IC-9700)
                    self.dots.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
                    continue
                if p.dash:
                    self.dashed.append(b)
                    continue
                curved = s.curved
                if curved and not s.closed and math.hypot(w, h) > 0.5 and hv(flat[0], flat[-1]) \
                        and all(pdist(p, flat[0], flat[-1]) < 0.02 for p in flat):
                    curved, pts = False, [flat[0], flat[-1]]     # a straight wire written as a curve
                closed = s.closed or (len(pts) > 3 and near(pts[0], pts[-1], 0.03))
                if curved:
                    pts = pts[:1] + [q for p, q in zip(pts, pts[1:]) if not near(p, q, 0.005)]
                    entries.append((order, pts, flat))
                elif closed and len(pts) == 5 and all(hv(pts[i], pts[i + 1]) for i in range(4)):
                    self.boxes.append((order, b))
                elif (z := self.zigzag(pts)):
                    self.strokes.append((order, 'zigzag', pts[z[0]:z[1] + 1]))
                    self.poly(pts[:z[0] + 1], order)
                    self.poly(pts[z[1]:], order)
                elif closed:
                    self.strokes.append((order, 'shape', pts))
                else:
                    self.poly(pts, order)
        self.close_boxes()
        self.buses = [(a, b) for f in thick for a, b in zip(f, f[1:])]
        self.entries = []
        for order, pts, flat in entries:
            for q, end in ((pts, 0), (pts[::-1], 1)):       # a wire that ends in a curve on a bus
                onbus = lambda p: any(pdist(p, a, b) < 0.06 for a, b in self.buses)
                while len(q) > 2 and onbus(q[-1]) and onbus(q[-2]) and hv(q[-2], q[-1]):     # drawn on along the bus
                    q = q[:-1]
                if onbus(q[-1]) and not hv(q[-2], q[-1]):
                    node = self.poly(q[:-1], order) if len(q) > 2 else self.dsu.new()
                    if len(q) == 2:
                        self.add_wire(q[0], q[0], node, order)
                    self.entries.append((q[-2], q[-1], node))
                    break
            else:
                self.strokes.append((order, 'curve', flat))

    def find_relays(self):
        """Relays: a dashed frame around square coils and contacts with arrow heads. An arrow that rests on an
        arm is a closed contact, not a joint."""
        self.relays = []
        for d in self.dashed:
            coils = [b for _, b in self.boxes if inside(b[:2], d) and inside(b[2:], d)
                     and all(0.8 < v < 1.25 for v in (b[2] - b[0], b[3] - b[1]))]
            heads = [s for s in self.strokes if s[1] in ('diag', 'shape', 'curve', 'bar') and all(inside(p, d) for p in s[2])]
            if coils and len(heads) >= 4:
                self.relays.append((d, coils))

    def rests(self, p):
        """An end inside a relay with no dot on it."""
        return any(inside(p, d) for d, _ in self.relays) and not any(near(p, q, 0.08) for q in self.dots)

    def crossing(self, b, m=0.1):
        """Wires that enter a frame: (end inside, other end, node)."""
        out = []
        for w in self.wires:
            for p, q in ((w.a, w.b), (w.b, w.a)):
                if inside(p, b, m) and not inside(q, b, m):
                    out.append((p, q, w.node))
        return out

    def close_boxes(self):
        """Boxes drawn as three sides and a separate fourth one, or as four strokes one after the other."""
        three = defaultdict(list)
        for w in self.wires:
            three[w.node].append(w)
        single = {v[0].order: v[0] for v in three.values() if len(v) == 1}
        for o, w in single.items():
            ws = [single.get(o + i) for i in range(4)]
            if None in ws or min(x.len() for x in ws) < 1.2 or len({x.horiz() for x in ws[:2]}) == 1 or len({x.horiz() for x in ws[1:3]}) == 1:
                continue
            b = bbox([p for x in ws for p in (x.a, x.b)])
            corners = [(b[0], b[1]), (b[0], b[3]), (b[2], b[1]), (b[2], b[3])]
            if all(sum(near(p, c, 0.03) for x in ws for p in (x.a, x.b)) == 2 for c in corners):
                self.boxes.append((o, b))
                gone = {id(x) for x in ws}
                self.wires = [x for x in self.wires if id(x) not in gone]
                for x in ws:
                    three.pop(x.node, None)
        ends = defaultdict(list)
        for w in self.wires:
            for p, q in ((w.a, w.b), (w.b, w.a)):
                ends[round(p[0]), round(p[1])].append((p, q, w))
        def line(p, q):
            return next((w for i in (0, -1, 1) for j in (0, -1, 1) for a, b, w in ends.get((round(p[0]) + i, round(p[1]) + j), ())
                         if near(a, p, 0.06) and near(b, q, 0.06)), None)
        drop = set()
        for node, ws in three.items():
            if len(ws) != 3:
                continue
            p, q = ws[0].a, ws[2].b
            w4 = line(p, q)
            if w4 is None or len(three[w4.node]) != 1 or min(w.len() for w in ws) < 1.2:
                continue
            self.boxes.append((ws[0].order, bbox([ws[0].a, ws[0].b, ws[1].b, ws[2].b])))
            drop |= {id(w) for w in ws} | {id(w4)}
        self.wires = [w for w in self.wires if id(w) not in drop]

    def poly(self, pts, order):
        """Straight strokes: horizontal/vertical pieces become wires, diagonals symbol strokes."""
        node = first = None
        for a, b in zip(pts, pts[1:]):
            if near(a, b, 0.005):
                continue
            if hv(a, b):
                node = self.dsu.new() if node is None else node
                first = node if first is None else first
                self.add_wire(a, b, node, order)
            else:
                self.strokes.append((order, 'diag', [a, b]))
                node = None
        return first

    # -- 2: which wires are joined ---------------------------------------------------------------
    def connect(self):
        T = 0.06
        # Free bars (capacitor plates, ground bars, transistor bases) are symbols: both ends touch
        # nothing. Find them first.
        ends = defaultdict(list)
        key = lambda p: (round(p[0] * 4), round(p[1] * 4))
        def at(p, skip=None):
            k = key(p)
            return [o for i in (-1, 0, 1) for j in (-1, 0, 1) for q, o in ends[k[0] + i, k[1] + j]
                    if o is not skip and near(p, q, T)]
        for w in self.wires:
            ends[key(w.a)].append((w.a, w))
            ends[key(w.b)].append((w.b, w))
        for o, k, pts in self.strokes:
            for p in (pts[0], pts[-1]):
                ends[key(p)].append((p, (o, k)))
        for e in self.entries:
            ends[key(e[0])].append((e[0], 'entry'))
        boxlines = [((b[i], b[j]), (b[k], b[l])) for _, b in self.boxes
                    for i, j, k, l in ((0, 1, 2, 1), (2, 1, 2, 3), (2, 3, 0, 3), (0, 3, 0, 1))]
        self.boxlines = boxlines
        index = Grid(4)
        for w in self.wires:
            index.add(bbox([w.a, w.b]), w)
        dots = Grid(4)
        for d in self.dots:
            dots.add((d[0], d[1], d[0], d[1]), d)
        def onwire(p, skip):
            return [w for w in index.at(p) if w is not skip and pdist(p, w.a, w.b) < T
                    and not near(p, w.a, T) and not near(p, w.b, T)]
        bars = []
        for w in self.wires:
            if w.len() < 0.03 or w.len() > 9:
                continue
            free = all(all(isinstance(o, tuple) and o[1] in ('diag', 'shape', 'curve') for o in at(p, w)) and not onwire(p, w) and not dots.at(p, 0.05) for p in (w.a, w.b))
            if w.len() > 3 and not (at(w.a, w) and at(w.b, w)):
                continue                    # long: only the back of an amplifier triangle
            if free and not any(pdist(w.a, a, b) < T or pdist(w.b, a, b) < T for a, b in boxlines) \
                    and not any(near(d, w.a, 0.1) or near(d, w.b, 0.1) or pdist(d, w.a, w.b) < T
                                for d in dots.at(w.a, w.len() + 0.2)):
                bars.append(w)
        # A bar next to nothing is still a wire if it is long and nothing touches it from the side.
        barset = set(map(id, bars))
        self.wires = [w for w in self.wires if id(w) not in barset]
        for w in bars:
            self.strokes.append((w.order, 'bar', [w.a, w.b]))
        index = Grid(4)
        for w in self.wires:
            index.add(bbox([w.a, w.b]), w)
        ends.clear()
        for w in self.wires:
            for p in (w.a, w.b):
                for o in at(p):
                    self.dsu.join(o.node, w.node)
                ends[key(p)].append((p, w))
        for d in self.dots:
            hit = [w for w in index.at(d, 0.25) if pdist(d, w.a, w.b) < 0.21]
            for w in hit[1:]:
                self.dsu.join(hit[0].node, w.node)
            if len(hit) < 2:
                self.warn.append(f'dot with {len(hit)} wires at {self.pt(d)}')
        self.tjoins = 0
        for w in self.wires:            # an end on the middle of a wire, no dot
            for p in (w.a, w.b):
                for o in index.at(p, 0.1):
                    if o is not w and pdist(p, o.a, o.b) < T and self.dsu.find(o.node) != self.dsu.find(w.node) \
                            and not self.passes(index, w, p, o) and not self.rests(p):
                        self.dsu.join(o.node, w.node)
                        self.tjoins += 1
                        self.warn.append(f'T without dot at {self.pt(p)}')
        for p, q, node in self.entries:
            for w in index.at(p, 0.1):
                if near(p, w.a, T) or near(p, w.b, T):
                    self.dsu.join(node, w.node)
        self.index = index

    def passes(self, index, w, p, o):
        """w ends at p on the middle of o, and another wire goes on from there in the same line, with no dot:
        the two pieces cross o without touching it."""
        if near(p, o.a, 0.05) or near(p, o.b, 0.05) or any(near(p, d, 0.08) for d in self.dots):
            return False
        if any(near(p, e[0], 0.05) for e in self.entries):      # goes on as the curve into a bus
            return True
        q = w.b if near(p, w.a, 0.001) else w.a
        for x in index.at(p, 0.1):
            if x is w or x is o:
                continue
            if x.horiz() == w.horiz() != o.horiz() and pdist(p, x.a, x.b) < 0.03 and x.len() > w.len() \
                    and not near(p, x.a, 0.1) and not near(p, x.b, 0.1):
                return True                 # w is a piece of x drawn a second time
            for a, b in ((x.a, x.b), (x.b, x.a)):
                if near(a, p, 0.05) and (b[0] - p[0]) * (q[0] - p[0]) + (b[1] - p[1]) * (q[1] - p[1]) < -0.001 \
                        and x.horiz() == w.horiz() != o.horiz():
                    return True
        return False

    def pt(self, p): return f'{p[0] * self.g:.1f},{p[1] * self.g:.1f}'

    # -- 3: group symbol strokes -----------------------------------------------------------------
    def group(self):
        S = self.strokes
        d = DSU()
        for _ in S:
            d.new()
        grid = Grid(4)
        for i, (_, k, pts) in enumerate(S):
            grid.add(bbox(pts), i)
        lines = [list(zip(p, p[1:])) for _, _, p in S]
        for i, (_, k, pts) in enumerate(S):
            if k == 'zigzag':
                continue
            for j in grid.box(bbox(pts), 0.06):
                if j <= i or S[j][1] == 'zigzag':
                    continue
                if any(pdist(p, a, b) < 0.06 for p in pts for a, b in lines[j]) or \
                   any(pdist(p, a, b) < 0.06 for p in S[j][2] for a, b in lines[i]) or \
                   any(cross(a, b, c, e) for a, b in lines[i] for c, e in lines[j]):
                    d.join(i, j)
        # capacitor plates, and the shrinking bars of a ground sign: parallel bars 0.2-0.6 g apart
        bars = [i for i, s in enumerate(S) if s[1] == 'bar']
        for i in bars:
            a, b = S[i][2]
            h = abs(a[1] - b[1]) < 0.03
            for j in grid.box(bbox([a, b]), 0.75):
                if j == i or S[j][1] != 'bar':
                    continue
                c, e = S[j][2]
                if (abs(c[1] - e[1]) < 0.03) != h:
                    continue
                m = (lambda p, q: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
                mi, mj = m(a, b), m(c, e)
                along, across = (abs(mi[0] - mj[0]), abs(mi[1] - mj[1])) if h else (abs(mi[1] - mj[1]), abs(mi[0] - mj[0]))
                if along < 0.12 and 0.1 < across < 0.75:
                    d.join(i, j)
        groups = defaultdict(list)
        for i in range(len(S)):
            groups[d.find(i)].append(i)
        syms = []
        for ids in groups.values():
            kinds = Counter(S[i][1] for i in ids)
            pts = [p for i in ids for p in S[i][2]]
            sy = Sym('?', [l for i in ids for l in lines[i]], bbox(pts))
            sy.kinds, sy.ids = kinds, ids
            sy.kind = self.kind(sy, [S[i] for i in ids])
            syms.append(sy)
        for o, b in self.boxes:
            sy = Sym('box', [((b[i], b[j]), (b[k], b[l])) for i, j, k, l in
                             ((0, 1, 2, 1), (2, 1, 2, 3), (2, 3, 0, 3), (0, 3, 0, 1))], b)
            sy.kinds, sy.ids = Counter(), []
            if abs(b[2] - b[0] - 0.8) < 0.1 and abs(b[3] - b[1] - 0.8) < 0.1:
                sy.kind = 'bead'
            syms.append(sy)
        self.syms = syms
        fg = Grid(4)
        for f in self.fills:
            fg.add(f, f)
        for s in syms:
            s.filled = [f for f in fg.box(s.box, 0.02) if inside((f[0], f[1]), s.box, 0.05) and inside((f[2], f[3]), s.box, 0.05)]

    def kind(self, sy, parts):
        k, n = sy.kinds, len(parts)
        w, h = sy.box[2] - sy.box[0], sy.box[3] - sy.box[1]
        if k['zigzag']:
            return 'res'
        if k['diag'] == n == 2:
            (a, b), (c, e) = parts[0][2], parts[1][2]
            if abs(w - h) < 0.1 and cross(a, b, c, e):
                return 'nc'
        if k['bar'] == n == 1:
            return 'bar'
        if k['bar'] == n == 3 or k['bar'] == 1 and k['diag'] == 3 == n - 1:
            ls = sorted(math.hypot(p[2][0][0] - p[2][1][0], p[2][0][1] - p[2][1][1]) for p in parts)
            if k['bar'] == 1:
                return 'gnd/'
            if ls[2] - ls[1] > 0.1 and ls[1] - ls[0] > 0.1:
                return 'gnd='
        if k['bar'] >= 2 and k['bar'] + k['diag'] == n and k['curve'] == 0 and k['shape'] == 0:
            return 'cap'
        if k['shape'] == n == 1 and len(parts[0][2]) in (6, 7):
            return 'arrow'
        if k['shape'] == n == 1 and len(parts[0][2]) == 5 and 0.8 < w < 1.6 and 0.6 < h < 1.2 and any(near(f[:2], sy.box[:2], 0.1) and near(f[2:], sy.box[2:], 0.1) for f in self.fills):
            return 'arrow'                  # a diamond: a signal both ways
        if k['shape'] == n == 1 and len(parts[0][2]) == 4:
            return 'tri'
        if k['curve'] == n == 1 and abs(w - h) < 0.1:
            return 'circle'
        return 'other'

    # -- 4: pins ---------------------------------------------------------------------------------
    def pins(self):
        T = 0.07
        g = Grid(4)
        for s in self.syms:
            g.add(s.box, s)
        # a bead is a box drawn over a wire that runs through: cut the wire in two
        for s in self.syms:
            if s.kind != 'bead':
                continue
            cx, cy = (s.box[0] + s.box[2]) / 2, (s.box[1] + s.box[3]) / 2
            thru = [w for w in self.wires if pdist((cx, cy), w.a, w.b) < 0.05]
            s.thru = thru
        beads = [s for s in self.syms if s.kind == 'bead' and s.thru]
        if beads:
            self.rebuild_with_cuts(beads)
        for s in self.syms:
            if s.kind == 'bead':
                continue
            seen = set()
            for w in self.index.box(s.box, 0.1):
                for p, q in ((w.a, w.b), (w.b, w.a)):
                    if not any(pdist(p, a, b) < (0.15 if s.kind == 'arrow' else T) for a, b in s.lines) \
                            and not (s.kind == 'arrow' and s.box[3] - s.box[1] < 0.8 and inside(p, s.box) and not inside(q, s.box)):
                        continue
                    if s.kind == 'box' and inside(q, s.box, -0.05) and w.len() > 0.02:
                        continue                    # drawn inside the box
                    if s.kind == 'other' and inside(q, s.box, 0.02) and inside(p, s.box, 0.02):
                        inner = True
                    else:
                        inner = False
                    k = (round(p[0], 1), round(p[1], 1), self.dsu.find(w.node))
                    if k in seen:
                        continue
                    seen.add(k)
                    n = max(math.hypot(p[0] - q[0], p[1] - q[1]), 1e-6)
                    s.pins.append(dict(node=w.node, at=p, dir=((q[0] - p[0]) / n, (q[1] - p[1]) / n), inner=inner))

    def rebuild_with_cuts(self, beads):
        """Cut the wires under beads, then join everything again."""
        for s in beads:
            for w in list(self.wires):
                cx, cy = (s.box[0] + s.box[2]) / 2, (s.box[1] + s.box[3]) / 2
                if pdist((cx, cy), w.a, w.b) >= 0.05:
                    continue
                if w.horiz():
                    a, b = sorted((w.a, w.b))
                    p, q = (s.box[0], cy), (s.box[2], cy)
                else:
                    a, b = sorted((w.a, w.b), key=lambda t: t[1])
                    p, q = (cx, s.box[1]), (cx, s.box[3])
                self.wires.remove(w)
                self.wires.append(Wire(a, p, 0, w.order))
                self.wires.append(Wire(q, b, 0, w.order))
        self.wires = [w for w in self.wires]
        self.dsu = DSU()
        poly = {}
        for w in self.wires:
            w.node = self.dsu.new()
        self.entries = [(p, q, self.dsu.new()) for p, q, _ in self.entries]
        self.warn = []
        self.strokes_keep = self.strokes
        self.connect_again()
        for s in beads:
            for w in self.index.box(s.box, 0.1):
                for p, q in ((w.a, w.b), (w.b, w.a)):
                    if any(pdist(p, a, b) < 0.03 for a, b in s.lines) and not inside(q, s.box, 0.01):
                        n = max(math.hypot(p[0] - q[0], p[1] - q[1]), 1e-6)
                        s.pins.append(dict(node=w.node, at=p, dir=((q[0] - p[0]) / n, (q[1] - p[1]) / n), inner=False))

    def connect_again(self):
        T = 0.06
        index = Grid(4)
        for w in self.wires:
            index.add(bbox([w.a, w.b]), w)
        for w in self.wires:
            for p in (w.a, w.b):
                for o in index.at(p, 0.1):
                    if o is w or pdist(p, o.a, o.b) >= T or self.passes(index, w, p, o):
                        continue
                    mid = not (near(p, o.a, T) or near(p, o.b, T))
                    if mid and self.rests(p):
                        continue
                    if mid and self.dsu.find(o.node) != self.dsu.find(w.node) and not any(near(p, d, 0.08) for d in self.dots):
                        self.warn.append(f'T without dot at {self.pt(p)}')
                    self.dsu.join(o.node, w.node)
        for d in self.dots:
            hit = [w for w in index.at(d, 0.25) if pdist(d, w.a, w.b) < 0.21]
            for w in hit[1:]:
                self.dsu.join(hit[0].node, w.node)
            if len(hit) < 2:
                self.warn.append(f'dot with {len(hit)} wires at {self.pt(d)}')
        for p, q, node in self.entries:
            for w in index.at(p, 0.1):
                if near(p, w.a, T) or near(p, w.b, T):
                    self.dsu.join(node, w.node)
        self.index = index


def cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return o(a, b, c) * o(a, b, d) < 0 and o(c, d, a) * o(c, d, b) < 0


class Grid:
    """Finds boxes near a point or a box."""
    def __init__(self, cell): self.c, self.d = cell, defaultdict(list)
    def cells(self, b, m):
        return ((i, j) for i in range(math.floor((b[0] - m) / self.c), math.floor((b[2] + m) / self.c) + 1)
                for j in range(math.floor((b[1] - m) / self.c), math.floor((b[3] + m) / self.c) + 1))
    def add(self, b, o):
        for k in self.cells(b, 0):
            self.d[k].append((b, o))
    def box(self, b, m=0.0):
        seen, out = set(), []
        for k in self.cells(b, m):
            for bb, o in self.d.get(k, ()):
                if id(o) not in seen and overlap(bb, b, m):
                    seen.add(id(o))
                    out.append(o)
        return out
    def at(self, p, m=0.06): return self.box((p[0], p[1], p[0], p[1]), m)


if __name__ == '__main__':
    import sys
    pdf, cache = sys.argv[1], sys.argv[2]
    for n in map(int, sys.argv[3:]):
        s = Sheet(pdf, n, cache)
        nets = {s.dsu.find(w.node) for w in s.wires}
        print(f'p{n} g={s.g:.3f} wires {len(s.wires)} nets {len(nets)} dots {len(s.dots)} entries {len(s.entries)}',
              dict(Counter(x.kind for x in s.syms)))
        print('   pins per kind', {k: dict(Counter(len(x.pins) for x in s.syms if x.kind == k)) for k in ('res', 'cap', 'bead', 'gnd/', 'gnd=', 'arrow', 'nc', 'tri', 'circle', 'bar')})
        c = Counter(w.split(' at ')[0] for w in s.warn)
        print('   warn', dict(c), s.warn[:6])
