#!/usr/bin/env python3
"""Netlist from the IC-7300 schematic PDF or the IC-9700 service manual: parts, pins and nets of all sheets, as JSON.

    netlist.py build PDF OUT.json [--all]            read the sheets, join them, write the netlist (default: MAIN unit)
    netlist.py build MANUAL.pdf OUT.json --radio 9700   the same for the IC-9700 (all units)
    netlist.py part  OUT.json IC1351 PA:J301 [...]   a part's pins and what each one connects to
    netlist.py net   OUT.json DCCLK [...]            everything on a net (any of its names)
    netlist.py trace OUT.json IC901 [...] [--caps]   where a part's signals end, through series resistors, beads and coils

The same reference is used on several boards, so parts outside the main unit are written BOARD:REF (boards: FRONT,
RF, TUNER, PA, and the small ones PHONE, MIC, PBT, RIT, VR, SD; IC-9700: PA-A, PA-B, PA-C, DISPLAY, PHONE, MIC,
RIT, VR-A, VR-B, SD). Main unit parts have no prefix. Nets are joined
through the cables between the boards.

The drawing rules are in extract.py. The output is derived from Icom's schematic: keep it out of git.
"""
import argparse, json, math, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.optimize import linear_sum_assignment
from extract import DSU, REF, Sheet, Grid, bbox, inside, near, pdist

# What differs between the radios: sheets (page -> name), small boards and cables. use() picks one; the IC-7300 is the default.
# boards: small boards drawn inside another unit's sheet: name -> sheet, area (points).
# cables, from the general wiring sheets. With n pins, 'x' = pin 1 goes to pin n, '=' = pin 1 to pin 1.
# Coax connectors have no pin numbers: 'c' joins the inner conductors (the pin on the side of the symbol).
RADIOS = {
    '7300': dict(
        sheets={6: 'FRONT', 7: 'MAIN-1', 8: 'MAIN-2', 9: 'MAIN-3', 10: 'MAIN-4', 11: 'MAIN-5', 12: 'MAIN-6',
                13: 'RF', 14: 'TUNER-1', 15: 'TUNER-2', 16: 'PA-1', 17: 'PA-2'},
        manual=56,              # the same sheets in the service manual: page + 56
        boards={'PHONE': ('FRONT', (53, 407, 288, 492)), 'MIC': ('FRONT', (53, 577, 302, 685)), 'PBT': ('FRONT', (323, 154, 418, 205)),
                'RIT': ('FRONT', (856, 152, 981, 201)), 'VR': ('FRONT', (309, 344, 408, 392)), 'SD': ('MAIN-1', (922, 685, 1127, 778))},
        # J1231 is called J8 on the wiring sheet. That sheet also numbers SD:J2 the other way round than sheet 7, which is used here.
        cables=[('W21', 'J21', 'RF:J1311', 30, 'x'), ('W22', 'J1', 'PA:J301', 40, 'x'), ('W23', 'J51', 'TUNER:J1801', 30, 'x'),
                ('W24', 'J71', 'FRONT:J601', 40, 'x'), ('W25', 'J101', 'SD:J2', 12, '='), ('W11', 'J761', 'FRONT:J421', 4, '='),
                ('mic', 'FRONT:J451', 'MIC:J2', 10, 'x'), ('phone', 'FRONT:J401', 'PHONE:J2', 4, '='),
                ('rit', 'FRONT:J71', 'RIT:J1', 6, 'x'), ('vr', 'FRONT:J61', 'VR:J1', 6, 'x'), ('pbt', 'FRONT:J51', 'PBT:J1', 6, 'x'),
                ('W7', 'RF:J1001', 'PA:J101', 0, 'c'), ('W3', 'RF:J1071', 'PA:J801', 0, 'c'), ('W1', 'PA:J961', 'TUNER:J1001', 0, 'c'),
                ('W5', 'J1231', 'RF:J1431', 0, 'c')]),
    '9700': dict(               # page numbers of the service manual
        sheets={**{73 + i: f'MAIN-{i}' for i in range(1, 14)}, 87: 'PA-A', 88: 'PA-B', 89: 'PA-C', 90: 'DISPLAY', 91: 'SMALL'},
        manual=0,
        boards={'VR-A': ('SMALL', (43, 28, 269, 142)), 'VR-B': ('SMALL', (326, 28, 553, 142)), 'RIT': ('SMALL', (43, 167, 269, 281)),
                'PHONE': ('SMALL', (43, 306, 354, 440)), 'MIC': ('SMALL', (43, 465, 553, 635)), 'SD': ('SMALL', (43, 659, 467, 816))},
        cables=[('W201', 'J9001', 'PA-A:J1', 30, 'x'), ('W202', 'J9101', 'PA-B:J1', 30, 'x'), ('W203', 'J9201', 'PA-C:J501', 30, 'x'),
                ('W204', 'J9301', 'DISPLAY:J601', 40, 'x'), ('W205', 'J9401', 'SD:J2', 12, '='), ('W31', 'J9501', 'DISPLAY:J421', 6, '='),
                ('W11', 'J9151', 'PA-B:J41', 5, '='), ('W21', 'PA-C:J61', 'PA-B:J61', 8, '='),
                ('W4', 'DISPLAY:J451', 'MIC:J2', 10, 'x'), ('W1', 'DISPLAY:J401', 'PHONE:J2', 5, '='), ('W3', 'DISPLAY:J71', 'RIT:J1', 6, 'x'),
                ('W2', 'DISPLAY:J51', 'VR-A:J1', 6, 'x'), ('W1b', 'DISPLAY:J61', 'VR-B:J1', 6, 'x'),
                ('W101', 'J3101', 'PA-A:J1201', 0, 'c'), ('W102', 'J3071', 'PA-A:J101', 0, 'c'), ('W111', 'J3111', 'PA-B:J1201', 0, 'c'),
                ('W112', 'J3081', 'PA-B:J101', 0, 'c'), ('W121', 'J3121', 'PA-C:J431', 0, 'c'), ('W122', 'J3091', 'PA-C:J251', 0, 'c'),
                ('W123', 'J8661', 'PA-C:J301', 0, 'c')],
        # Sheet MAIN-6 names three serial lines one row off at the arrows (USSPD1 stands beside the wire called UDRXD2, and
        # so on), which would join all three. The names on the bus are used.
        bad_ports={('MAIN-6', 'USSPD1'), ('MAIN-6', 'UDRXD2'), ('MAIN-6', 'UDTXD2')},
        types={'MP7741'}),      # part types that look like references
}
SHEETS, BOARDS, CABLES = {}, {}, []


def use(radio):
    """Fill the tables above in place, so that other modules may import them."""
    r = RADIOS[radio]
    SHEETS.clear(), BOARDS.clear(), CABLES.clear()
    SHEETS.update(r['sheets']), BOARDS.update(r['boards']), CABLES.extend(r['cables'])
    SHEETS.update({n + r['manual']: s for n, s in r['sheets'].items()})
    return r


use('7300')
OTHER = re.compile(r'^(MAIN|TUNER|PA|RF|FRONT)(-\d+(,\d+)*)?$')
FITS = {'res': 'R', 'cap': 'C', 'bead': 'EP L R', 'box': 'IC J FI X CP EP MP DS BT S SP MC T RL',
        'other': 'D Q L X RL S F BT J DS FI CP C IC T R W MC SP', 'circle': 'J CP TP W', 'array': 'R D C L Q RL', 'relay': 'RL', 'fet': 'Q'}
VALUE = re.compile(r'^((TC7|L?[12]S[A-Z]?|FTR-|EC2-|LA-|LR-|AS\d\d|DZ\d|SHORT\d|RX-|MAIN-|TUNER-|PA-)\w+|IC\d+|[A-Z]|\d+(\.\d+)?[PUNKMR]?|0|F93|CE-LX|SHORT|JPW|B|F|K|G|S|D|E|C|N\.?C\.?|[A-Z]{2,4}\d{2,}[A-Z0-9]*[A-Z]+\d*[A-Z]*)$')
PREFIX = re.compile(r'^[A-Z]+')


def gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


def center(b): return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


class Named(Sheet):
    """A sheet with names on its pins, parts and nets."""
    def __init__(self, pdf, n, cache=None, radio='7300'):
        super().__init__(pdf, n, cache)
        self.radio = radio
        self.name = SHEETS.get(n, f'p{n}')
        self.texts = [t for t in self.texts if t.h < 3.2 or t.vert]
        self.texts = [t for t in self.texts if t.t not in RADIOS[radio].get('types', ())]
        self.mend()
        self.pin_numbers()
        self.arrows()
        self.circles()
        self.refs()
        self.power()
        self.labels()

    def mend(self):
        """Put references together that the PDF has in pieces (Q 1 5 13)."""
        flat = sorted((t for t in self.texts if not t.vert), key=lambda t: t.box[0])
        gone = set()
        for t in flat:
            if not re.fullmatch('R|C|Q|D|L|IC|EP|X', t.t):
                continue
            for o in flat:
                if o.t.isdigit() and abs(o.c[1] - t.c[1]) < 0.05 and abs(o.box[0] - t.box[2]) < 0.2:
                    t.t += o.t
                    t.box = (*t.box[:2], *o.box[2:])
                    t.c, t.w = center(t.box), t.box[2] - t.box[0]
                    gone.add(id(o))
        self.texts = [t for t in self.texts if id(t) not in gone]
        # "MAIN UNIT (5/13)" at a bracket: the sheet's name, MAIN-5
        for t in self.texts:
            m = re.fullmatch(r'\((\d+)/13[),]', t.t)
            if m and 0.5 < t.h < 1.5:
                t.t = f'MAIN-{m[1]}'

    # Pin numbers sit outside the box just above the wire (left of it for vertical pins), names inside.
    def pin_numbers(self):
        cand = []
        tg = Grid(4)
        # J2 is a plug and never a pin, except on the sheet where the FPGA has a row J
        ball = sum(bool(re.fullmatch(r'J\d\d?', t.t)) for t in self.texts) > 15 or \
            self.radio != '7300' and sum(bool(re.fullmatch(r'J[12]\d', t.t)) for t in self.texts) > 4
        for t in self.texts:
            if not re.fullmatch(r'EP\d+' if ball else r'(J|EP)\d+', t.t):
                tg.add(t.box, t)
        for s in self.syms:
            if s.kind == 'box':
                for p in s.pins:
                    if p['inner']:
                        continue
                    (x, y), (dx, dy) = p['at'], p['dir']
                    p['side'] = (id(s), round(dx), round(dy))
                    for t in tg.at((x, y), 3.5):
                        along = (t.c[0] - x) * dx + (t.c[1] - y) * dy
                        perp = (t.c[1] - y) if abs(dx) > .5 else (t.c[0] - x)
                        half = (t.w if abs(dx) > .5 else t.h) / 2
                        if along > 0 and along - half < 0.75 and re.fullmatch(r'[A-Z]{0,2}\d{1,3}|[A-Z]{1,2}', t.t):
                            cand.append((abs(perp + 0.32) + 0.1 * abs(along - half), 'no', p, t))
                        elif along < 0 and -along - half < 1.6:
                            cand.append((abs(perp - 0.12) + 0.1 * abs(-along - half), 'name', p, t))
        used = set()
        for c, k, p, t in sorted((c for c in cand if c[1] == 'name'), key=lambda c: c[0]):
            if c < 0.6 and k not in p and id(t) not in used:
                p[k] = t.t
                t.role = k
                used.add(id(t))
        sides = defaultdict(list)
        for c, k, p, t in cand:
            if k == 'no':
                sides[p['side']].append((p, t))
        for side, pt in sides.items():
            npins = len({id(p) for p, t in pt})
            best = None
            for off in [i / 20 for i in range(-14, 15)]:
                got, up, ut, err = [], set(), set(), 0
                for e, p, t in sorted(((abs(self.perp(p, t) - off), p, t) for p, t in pt), key=lambda x: x[0]):
                    if e < 0.3 and id(p) not in up and id(t) not in ut and id(t) not in used:
                        got.append((p, t))
                        up.add(id(p))
                        ut.add(id(t))
                        err += e
                score = len(got) - err / (len(got) or 1) - 0.1 * abs(off)
                if best is None or score > best[0]:
                    best = score, got
            for p, t in best[1]:
                p['no'], t.role = t.t, 'no'
                used.add(id(t))
        for s in self.syms:             # numbers printed inside the box, as on plugs
            for p in s.pins:
                if p.get('no') is None and re.fullmatch(r'\d{1,2}', p.get('name') or ''):
                    p['no'] = p.pop('name')

    @staticmethod
    def perp(p, t):
        return (t.c[1] - p['at'][1]) if abs(p['dir'][0]) > .5 else (t.c[0] - p['at'][0])

    def arrows(self):
        """Arrows at a 'to other sheet' box: which sheet, which signal, which way."""
        boxes = [s for s in self.syms if s.kind == 'box']
        self.ports = []
        for b in boxes:
            b.title = [t for t in self.texts if OTHER.match(t.t) and inside(t.c, b.box)]
        rest = []
        for s in self.syms:
            if s.kind != 'arrow' or not s.pins:
                continue
            s.pins.sort(key=lambda p: (abs(p['dir'][1]) > .5, abs(p['at'][1] - center(s.box)[1]),
                                       min(pdist(p['at'], a, b) for a, b in s.lines)))
            c = center(s.box)
            home = [b for b in boxes if inside(c, b.box, 0.6)]
            home = min(home, key=lambda b: (round(gap((*c, *c), b.box), 1), (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]))) if home else None
            title = None
            if home:
                home.isport = True
                ts = home.title or [t for t in self.texts if OTHER.match(t.t) and gap(t.box, home.box) < 1]
                if ts:
                    title = min(ts, key=lambda t: gap(t.box, s.box)).t
                    for t in ts:
                        t.role = 'title'
            if title is None:           # tables divided by plain lines: the sheet name nearest in height
                ts = [t for t in self.texts if OTHER.match(t.t) and abs(t.c[0] - c[0]) < 10 and abs(t.c[1] - c[1]) < 2.5]
                title = min(ts, key=lambda t: abs(t.c[1] - c[1])).t if ts else None
            lab = [(gap(t.box, s.box) + 2 * abs(t.c[1] - c[1]), t) for t in self.texts
                   if t.role is None and gap(t.box, s.box) < 1.2 and abs(t.c[1] - c[1]) < 0.55
                   and (home and inside(t.c, home.box, 0.3) or gap(t.box, s.box) < 0.5)]
            lab = min(lab, key=lambda x: x[0])[1] if lab else None
            if lab:
                lab.role = 'port'
            p = s.pins[0]
            tip = any(sum(near(p['at'], q, 0.07) for q in ln) for ln in s.lines) and \
                sum(near(p['at'], q, 0.07) for ln in s.lines for q in ln) >= 2
            both = len(s.lines) == 4 and all(abs(a[0] - b[0]) > 0.2 and abs(a[1] - b[1]) > 0.2 for a, b in s.lines)
            if lab and (self.name, lab.t) in RADIOS[self.radio].get('bad_ports', ()):
                home, lab = None, None
            s.port = dict(sheet=title, name=lab.t if lab else None, dir='both' if both else 'in' if tip else 'out', node=p['node'], at=c)
            self.ports.append(s.port)
            if home and not lab:
                rest.append((s, home, c))
        for s, home, c in rest:         # a name printed further off its line, and no other arrow took it
            lab = [(gap(t.box, s.box) + abs(t.c[1] - c[1]), t) for t in self.texts
                   if t.role is None and inside(t.c, home.box, 0.3) and gap(t.box, s.box) < 1.2 and abs(t.c[1] - c[1]) < 0.9]
            if lab:
                t = min(lab, key=lambda x: x[0])[1]
                t.role, s.port['name'] = 'port', t.t

    def circles(self):
        """Small circles on the edge of a connector: its pins; number inside the box, name over the wire."""
        boxes = [s for s in self.syms if s.kind == 'box']
        for s in self.syms:
            if s.kind != 'circle' or not s.pins:
                continue
            for b in boxes:
                if gap(s.box, b.box) < 0.08 and not inside(center(s.box), b.box, -0.3) and b.box[3] - b.box[1] > 0.9:
                    p = dict(s.pins[0])
                    c = center(s.box)
                    horiz = abs(p['dir'][0]) > .5
                    no = [(gap(t.box, s.box), t) for t in self.texts if t.role is None and re.fullmatch(r'[A-Z]?\d{1,2}', t.t)
                          and inside(t.c, b.box) and abs((t.c[1] - c[1]) if horiz else (t.c[0] - c[0])) < 0.45 and gap(t.box, s.box) < 1.5]
                    p.pop('no', None)
                    if no:
                        t = min(no, key=lambda x: x[0])[1]
                        t.role, p['no'] = 'no', t.t
                    nm = [(gap(t.box, s.box), t) for t in self.texts if t.role is None and not inside(t.c, b.box) and not re.match(r'EP\d', t.t)
                          and gap(t.box, s.box) < 1.2 and -0.75 < ((t.c[1] - c[1]) if horiz else (t.c[0] - c[0])) < -0.1]
                    if nm:
                        t = min(nm, key=lambda x: x[0])[1]
                        t.role, p['name'] = 'name', t.t
                    b.pins.append(p)
                    b.conn = True
                    s.kind = 'pin'
                    break

    def whole(self, kind, box, pins):
        """One part out of the symbols in a frame; pins: (name, end inside, end outside, node)."""
        for s in self.syms:
            if inside(center(s.box), box, 0.05):
                s.inarray = True
        a = type('A', (), {})()
        a.kind, a.box = kind, box
        a.pins = [dict(node=n, at=p, dir=(q[0] - p[0], q[1] - p[1]), inner=False, name=t) for t, p, q, n in pins]
        return a

    def relay_parts(self):
        """Relay pins: 1com, 1nc (closed as drawn), 1no, 2com, ... and coil1a, coil1b, coil2a, ..."""
        out = []
        for d, coils in self.relays:
            arms = sorted((w for w in self.wires if inside(w.a, d, -0.1) and inside(w.b, d, -0.1) and 0.7 < w.len() < 2.5
                           and not any(inside(w.a, b, 0.1) or inside(w.b, b, 0.1) for b in coils)), key=lambda w: w.a[::-1])
            pins = []
            for p, q, n in self.crossing(d, -0.1):
                c = [i for i, b in enumerate(sorted(coils)) if inside(p, b, 0.1)]
                if c:
                    name = f"coil{c[0] + 1}{'ab'[(q[0] + q[1]) > (p[0] + p[1])]}"
                elif arms:
                    k = min(range(len(arms)), key=lambda i: pdist(p, arms[i].a, arms[i].b))
                    w = arms[k]
                    name = f'{k + 1}' + ('com' if near(p, w.a, 0.1) or near(p, w.b, 0.1) else 'nc' if pdist(p, w.a, w.b) < 0.1 else 'no')
                else:
                    continue
                pins.append((name, p, q, n))
            out.append(self.whole('relay', d, pins))
        return out

    def fets(self):
        """MOSFET in a circle: the gate ends on the plate, the source is on the side of the small circle."""
        out = []
        for c in self.syms:
            b = c.box
            if c.kind != 'circle' or not 2.1 < b[2] - b[0] < 2.4:
                continue
            small = [s for s in self.syms if s.kind == 'circle' and s is not c and inside(center(s.box), b)]
            ends = self.crossing(b)
            if len(small) != 1 or len(ends) != 3:
                continue
            m, o = center(b), center(small[0].box)
            gate = min(ends, key=lambda e: math.dist(e[0], m))
            s, dr = sorted((e for e in ends if e is not gate), key=lambda e: math.dist(e[0], o))
            out.append(self.whole('fet', b, [('G', *gate), ('S', *s), ('D', *dr)]))
        return out

    def refs(self):
        """Give every symbol its reference (one-to-one, smallest total distance)."""
        arrays = self.relay_parts() + self.fets()
        for d in self.dashed:           # resistor/diode arrays: symbols in a dashed frame
            sub = [s for s in self.syms if s.kind in ('res', 'other', 'cap') and inside(center(s.box), d, 0.05)
                   and not getattr(s, 'inarray', False)]
            if len(sub) > 1:
                a = type('A', (), {})()
                a.kind, a.box, a.sub, a.pins = 'array', d, sub, [p for s in sub for p in s.pins]
                for s in sub:
                    s.inarray = True
                arrays.append(a)
        self.arrays = arrays
        todo = arrays + [s for s in self.syms if s.kind in ('res', 'cap', 'bead', 'other', 'circle', 'box')
                         and not getattr(s, 'inarray', False) and not getattr(s, 'isport', False)
                         and (s.pins or s.kind == 'box')]
        # symbols drawn as several pieces (transistor + its circle, coil halves): merge overlapping leftovers
        self.parts = todo
        texts = [t for t in self.texts if t.role is None and REF.match(t.t)]
        if not todo or not texts:
            return
        BIG = 50.0
        cost = np.full((len(texts), len(todo)), BIG)
        for j, s in enumerate(todo):
            fits = FITS[s.kind].split()
            c = center(s.box)
            for i, t in enumerate(texts):
                g = gap(t.box, s.box)
                if g > 4 or PREFIX.match(t.t)[0] not in fits:
                    continue
                m = 0.25 * min(abs(t.c[0] - c[0]), abs(t.c[1] - c[1])) if s.kind != 'box' else 0
                extra = 0 if FITS[s.kind].split()[0] == PREFIX.match(t.t)[0] or s.kind in ('other', 'box') else 0.7
                cost[i, j] = g + m + extra + (0.5 if s.kind == 'box' and not s.pins else 0)
        for i, j in zip(*linear_sum_assignment(cost)):
            if cost[i, j] < BIG:
                todo[j].ref, todo[j].cost = texts[i].t, float(cost[i, j])
                texts[i].role = 'ref'
        self.lost = [t.t for t in texts if t.role is None]

    def power(self):
        """Supply arrows (open triangles) and named test circles: a net name next to the symbol."""
        self.names = []                 # (node, name, kind)
        units = [t.box for t in self.texts if t.t == 'UNIT']
        for t in self.texts:            # "To the PA UNIT" is a note, not a supply called PA
            if t.role is None and OTHER.match(t.t) and any(gap(t.box, b) < 1.5 for b in units):
                t.role = 'note'
        for s in self.syms:
            if s.kind in ('gnd/', 'gnd='):
                for p in s.pins:
                    self.names.append((p['node'], 'GND' if s.kind == 'gnd/' else 'GND=', 'gnd'))
            elif len(s.pins) == 1 and getattr(s, 'ref', None) is None and (s.kind in ('tri', 'circle') or
                    s.kind == 'other' and max(s.box[2] - s.box[0], s.box[3] - s.box[1]) < 1.2):
                ts = [(gap(t.box, s.box), t) for t in self.texts if t.role is None and gap(t.box, s.box) < 0.9
                      and re.fullmatch(r'[A-Z0-9/+_.-]{2,9}', t.t) and not VALUE.match(t.t)]
                if ts:
                    t = min(ts, key=lambda x: x[0])[1]
                    t.role = 'power'
                    s.sign = True               # a sign, not a part
                    self.names.append((s.pins[0]['node'], t.t, 'power'))

    def labels(self):
        """Signal names: text standing on a wire. At a bus entry they join wires with the same name."""
        entry = {}
        for p, q, node in self.entries:
            entry.setdefault(self.dsu.find(node), []).append((p, q))
        cand = []
        for t in self.texts:
            if t.role or VALUE.match(t.t) or not re.fullmatch(r"[/A-Z][A-Za-z0-9_/+.*-]*|\d+(R\d+)?V[A-Z]*\d*|[A-Z0-9_/-]+", t.t):
                continue
            ref = REF.match(t.t)        # a signal may look like a reference (L1, R3), but only at a bus
            for w in self.index.box(t.box, 0.5):
                if t.vert and not w.horiz():
                    d, lap = w.a[0] - t.c[0], min(max(w.a[1], w.b[1]), t.box[3]) - max(min(w.a[1], w.b[1]), t.box[1])
                    ln = t.h
                elif not t.vert and w.horiz():
                    d, lap = w.a[1] - t.c[1], min(max(w.a[0], w.b[0]), t.box[2]) - max(min(w.a[0], w.b[0]), t.box[0])
                    ln = t.w
                else:
                    continue
                if 0.1 < d < 0.75 and lap > 0.5 * ln:
                    root = self.dsu.find(w.node)
                    e = min((gap(t.box, (p[0], p[1], p[0], p[1])) for p, q in entry.get(root, ())), default=99)
                    if ref:
                        if e > 3:
                            continue
                        e = 0
                    cand.append((abs(d - 0.35) + (0 if e < 1.2 else 0.6), e, t, root))
        for c, e, t, root in sorted(cand, key=lambda c: c[0]):
            if t.role is None:
                t.role = 'label'
                self.names.append((root, t.t, 'bus' if e < 1.2 else 'wire'))

        # A bus wire still without a name: a name beside its end that also stands on another wire
        named = {self.dsu.find(n) for n, _, _ in self.names}
        known = {t for _, t, k in self.names if k == 'bus'}
        for root, ends in entry.items():
            if root not in named:
                ts = [(min(gap(t.box, (*p, *p)) for p, _ in ends), t) for t in self.texts if t.role is None and t.t in known]
                e, t = min(ts, key=lambda x: x[0], default=(9, None))
                if e < 1:
                    t.role = 'label'
                    self.names.append((root, t.t, 'bus'))

    def result(self):
        f = self.dsu.find
        parts = []
        for s in self.parts:
            pins = []
            b = s.box
            if getattr(s, 'sign', False):
                continue
            if s.kind == 'array':
                for k, x in enumerate(s.sub):
                    for p in x.pins:
                        pins.append(dict(net=f(p['node']), no=p.get('no'), name=f"{k + 1}{self.side(p, x.box)}"))
            else:
                for p in s.pins:
                    if p['inner']:
                        continue
                    name = p.get('name')
                    if s.kind not in ('box', 'relay', 'fet'):
                        name = self.side(p, b)
                    pins.append(dict(net=f(p['node']), no=p.get('no'), name=name))
            parts.append(dict(ref=getattr(s, 'ref', None), kind=s.kind, sheet=self.name, at=[round(v * self.g) for v in center(b)],
                              cost=round(getattr(s, 'cost', 0), 2), pins=pins))
        nc = [f(p['node']) for s in self.syms if s.kind == 'nc' for p in s.pins]
        return dict(page=self.n, sheet=self.name, parts=parts, names=[(f(n), t, k) for n, t, k in self.names],
                    ports=[dict(p, node=f(p['node'])) for p in self.ports], nc=nc, lost=getattr(self, 'lost', []), warn=self.warn,
                    nets=sorted({f(w.node) for w in self.wires}),
                    unused=[t.t for t in self.texts if t.role is None])

    @staticmethod
    def side(p, b):
        """Which side of the symbol: L R T B."""
        x, y = p['at']
        c = center(b)
        dx, dy = p['dir']
        if abs(dx) > abs(dy):
            return 'L' if dx < 0 else 'R'
        return 'T' if dy < 0 else 'B'


def read(job):
    use(job[0])
    return Named(*job[1:], radio=job[0]).result()


def read_all(radio, pdf, pages, cache=None):
    with ProcessPoolExecutor(5) as ex:
        return list(ex.map(read, [(radio, pdf, n, cache) for n in pages]))


def board(p):
    """The board a part is on."""
    for b, (sheet, box) in BOARDS.items():
        if p['sheet'] == sheet and inside(p['at'], box):
            return b
    return re.sub(r'-\d+$', '', p['sheet'])


def full(b, name): return name if b == 'MAIN' else f'{b}:{name}'


def join(sheets):
    """One netlist from the sheets. Nets join by name (within a board) at bus entries, wire labels, supply and
    ground signs, at sheet-to-sheet arrows (within a unit), and pin to pin through the cables between boards."""
    d, ids = DSU(), {}
    def node(s, n):
        k = (s['sheet'], n)
        if k not in ids:
            ids[k] = d.new()
        return ids[k]
    first, open_ports = {}, []
    unit = lambda sh: re.sub(r'-\d+$', '', sh)
    names = defaultdict(Counter)
    plugs = {c for _, a, b, *_ in CABLES for c in (a, b)}
    small = {}                          # nets on a small board
    for s in sheets:
        for p in s['parts']:
            p['board'] = board(p)
            if p['ref'] and full(p['board'], p['ref']) in plugs:        # the line between two plugs is the cable, not a wire
                p['pins'] = [q for q in p['pins'] if q['no'] or q['name']]
            if p['board'] in BOARDS:
                small.update({(s['sheet'], q['net']): p['board'] for q in p['pins']})
    on = lambda s, n: small.get((s['sheet'], n)) or unit(s['sheet'])
    for s in sheets:
        for n in s['nets']:
            node(s, n)
        for n, t, k in s['names']:
            if k == 'wire':
                continue                # below, after the arrows
            key = ('unit', on(s, n), t)
            if key in first:
                d.join(first[key], node(s, n))
            first.setdefault(key, node(s, n))
    # A signal may pass through several sheets and each arrow names only the next one, so arrows join by
    # name within the unit; the sheet on the arrow is used as a check.
    ends, label = defaultdict(list), defaultdict(list)
    for s in sheets:
        for n, t, k in s['names']:
            label[s['sheet'], t].append(node(s, n))
    have = {s['sheet'] for s in sheets}
    for s in sheets:
        for p in s['ports']:
            if p['name']:
                ends[unit(s['sheet']), p['name']].append((s['sheet'], p['sheet'], node(s, p['node'])))
    for (u, t), v in ends.items():
        for _, to, n in v:
            d.join(v[0][2], n)
            if to in have and unit(to) == u and (to, t) not in label and to not in {sh for sh, _, _ in v}:
                open_ports.append(f'{[sh for sh, x, m in v if m == n][0]} -> {to}: {t}')
        k = ('unit', u, t)
        if k in first:
            d.join(first[k], v[0][2])
        first.setdefault(k, v[0][2])
    # A name standing on a wire belongs to the net of that name, but the same name is also used on both
    # sides of a bead or resistor (connector side and inside): those stay apart.
    bridge = [(node(s, p['pins'][0]['net']), node(s, p['pins'][1]['net']))
              for s in sheets for p in s['parts'] if len(p['pins']) == 2]
    for s in sheets:
        for n, t, k in s['names']:
            if k == 'wire':
                key, m = ('unit', on(s, n), t), node(s, n)
                o = d.find(first.setdefault(key, m))
                if all({d.find(x), d.find(y)} != {o, d.find(m)} for x, y in bridge):
                    d.join(o, m)
    weight = {'power': 5, 'gnd': 9, 'bus': 3, 'wire': 1}
    cables = through_cables(d, sheets, node)
    for s in sheets:
        for n, t, k in s['names']:
            names[d.find(node(s, n))][t] += weight[k]
        for p in s['ports']:
            if p['name']:
                names[d.find(node(s, p['node']))][p['name']] += 2
    where = defaultdict(set)
    for s in sheets:
        for p in s['parts']:
            for q in p['pins']:
                where[d.find(node(s, q['net']))].add(p['board'])
    title, used = {}, Counter()
    parts = defaultdict(lambda: dict(sheets=[], pins=[]))
    nets = defaultdict(lambda: dict(names=[], pins=[], nc=False))
    def name(r):
        if r not in title:
            best = names[r].most_common(1)
            t = best[0][0] if best else f'N{len(title)}'
            if where[r] and 'MAIN' not in where[r]:
                t = full(min(where[r], key=lambda b: (b in BOARDS, b)), t)
            used[t] += 1
            title[r] = t if used[t] == 1 else f'{t}~{used[t]}'
            nets[title[r]]['names'] = sorted(names[r])
        return title[r]
    for s in sheets:
        nc = set(s['nc'])
        for i, p in enumerate(s['parts']):
            if not p['pins']:
                continue
            ref = full(p['board'], p['ref']) if p['ref'] else f"?{p['kind']}{s['page']}_{i}"
            P = parts[ref]
            P['kind'] = p['kind']
            P['sheets'].append(s['sheet'])
            for q in p['pins']:
                t = name(d.find(node(s, q['net'])))
                P['pins'].append(dict(no=q['no'], name=q['name'], net=t))
                nets[t]['pins'].append([ref, q['no'] or q['name'] or '?'])
                if q['net'] in nc:
                    nets[t]['nc'] = True
        for p in s['ports']:
            if p['sheet'] is None or p['name'] is None:
                nets[name(d.find(node(s, p['node'])))].setdefault('unnamed', []).append(f"{s['sheet']} {p['dir']} {p['sheet']}")
    return dict(parts=dict(sorted(parts.items(), key=lambda x: (re.sub(r'\d', '', x[0]), int(re.sub(r'\D', '', x[0]) or 0)))),
                nets=dict(nets), open_ports=sorted(open_ports), cables=cables)


def through_cables(d, sheets, node):
    """Join nets through the cables whose both ends were read. Returns, per cable, each wire with its names on the two
    boards (empty if none) as they were before joining, so a cable read the wrong way round shows there. A wire's names
    are those of its net, of the plug's pin, and of the nets behind one resistor or coil."""
    at, called, pin, behind = defaultdict(dict), defaultdict(set), defaultdict(set), defaultdict(set)
    for s in sheets:
        for n, t, k in s['names']:
            called[d.find(node(s, n))].add(t)
        for p in s['ports']:
            if p['name']:
                called[d.find(node(s, p['node']))].add(p['name'])
        for p in s['parts']:
            if re.match('R\\d|L|EP', p['ref'] or ''):
                one = defaultdict(list)             # of a resistor pack, each resistor
                for q in p['pins']:
                    one[(q['name'] or '')[:-1]].append(d.find(node(s, q['net'])))
                for v in one.values():
                    if len(v) == 2:
                        behind[v[0]].add(v[1])
                        behind[v[1]].add(v[0])
            if p['ref']:
                for q in p['pins']:
                    if q['no'] and q['name']:
                        pin[full(p['board'], p['ref']), q['no']].add(q['name'])
                    # coax: the shield pins are above and below, the inner conductor to the side
                    at[full(p['board'], p['ref'])][q['no'] or ('in' if q['name'] in ('L', 'R') else q['name'])] = node(s, q['net'])
    def known(plug, no, v):
        t = set(called[v]) | pin[plug, no]
        if not t & {'GND', 'GND='}:
            t = t.union(*(called[x] for x in behind[v])) - {'GND', 'GND='}
        return sorted({x.strip('_') for x in t if not REF.match(x) and not x.isdigit()})
    out, todo = {}, []
    for w, a, b, n, how in CABLES:
        if a not in at or b not in at:
            continue
        pairs = [('in', 'in')] if how == 'c' else [(str(i), str(n + 1 - i if how == 'x' else i)) for i in range(1, n + 1)]
        out[w] = dict(ends=[a, b], wires=[])
        if how == 'c':              # inner conductor drawn upwards or downwards: the one pin that isn't ground
            for c in (a, b):
                live = [v for v in at[c].values() if not called[d.find(v)] & {'GND', 'GND='}]
                if len(live) == 1:
                    at[c]['in'] = live[0]
        for i, j in pairs:
            x, y = at[a].get(i), at[b].get(j)
            out[w]['wires'].append([i, j] + [None if v is None else known(c, k, d.find(v)) for c, k, v in ((a, i, x), (b, j, y))])
            if x is not None and y is not None:
                todo.append((x, y))
    for x, y in todo:
        d.join(x, y)
    return out


def cables(n):
    """Compare the names at the two ends of every cable wire."""
    for w, c in n['cables'].items():
        same, bad, one, open_ = 0, [], [], 0
        for i, j, x, y in c['wires']:
            if x is None and y is None:
                open_ += 1
            elif x is None or y is None:
                one.append(f"{i}-{j} ({' '.join(x or y or ['?'])}, no wire at {c['ends'][x is not None]})")
            elif set(x) & set(y):
                same += 1
            else:
                bad.append(f"{i}-{j} ({' '.join(x) or 'no name'} / {' '.join(y) or 'no name'})")
        print(f"{w:<6} {c['ends'][0]} - {c['ends'][1]}: {same} wires with the same name, {open_} unused"
              + ''.join(f'\n       {t}: ' + ', '.join(v) for t, v in (('other names', bad), ('one end only', one)) if v))


def show(n, ref):
    if ref not in n['parts']:
        return print(f'{ref}: no such part')
    p = n['parts'][ref]
    print(f"{ref}  {p.get('value', '')}  ({', '.join(dict.fromkeys(p['sheets']))})")
    order = lambda q: (re.sub(r'\d', '', q['no'] or 'zz'), int(re.sub(r'\D', '', q['no'] or '') or 0))
    for q in sorted(p['pins'], key=order):
        net = n['nets'][q['net']]
        on = [f'{r}.{x}' for r, x in net['pins'] if r != ref]
        print(f"  {q['no'] or '':>4} {q['name'] or '':<22} {'not connected' if net['nc'] and not on else q['net']:<14} "
              + ' '.join(on[:8]) + (f' ... {len(on)}' if len(on) > 8 else ''))


RAIL = 24       # a net with more pins than this is a supply


def trace(n, ref, caps=False, depth=6):
    """Follow each pin of a part through two-pin series parts to chips, transistors, plugs and test points.
    Yields pin, own net, ends as (ref, pin, net, parts passed), parts to a supply as (part, supply)."""
    other = {}                                  # (part, pin) -> (part name, net on its other side)
    for r, p in n['parts'].items():
        k = r.split(':')[-1]
        if not re.match(r'(R|L|EP|CP)\d|\?res' + (r'|C\d' if caps else ''), k):
            continue
        legs = defaultdict(list)                # of a resistor pack, each resistor
        for q in p['pins']:
            legs[(q['name'] or '')[:-1]].append(q)
        for leg, v in legs.items():
            if len(v) == 2:
                for a, b in (v, v[::-1]):
                    other[r, a['no'] or a['name'] or '?'] = (r + (f'/{leg}' if leg else ''), b['net'])
    supply = lambda t: t in ('GND', 'GND=') or len(n['nets'][t]['pins']) > RAIL
    for q in n['parts'][ref]['pins']:
        start = q['net']
        if supply(start) or n['nets'][start]['nc'] and len(n['nets'][start]['pins']) < 2:
            continue
        ends, pulls, seen, todo = [], [], {start}, [(start, ())]
        while todo:
            t, via = todo.pop(0)
            for r, x in n['nets'][t]['pins']:
                if (r, x) in other:
                    name, to = other[r, x]
                    if supply(to):
                        pulls.append((name, to))
                    elif to not in seen and len(via) < depth:
                        seen.add(to)
                        todo.append((to, via + (name,)))
                elif r != ref and not re.match(r'C\d|\?circle', r.split(':')[-1]):
                    ends.append((r, x, t, via))
        yield q, start, ends, pulls


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for c in ('raw', 'build'):
        b = sub.add_parser(c)
        b.add_argument('pdf')
        b.add_argument('out')
        b.add_argument('--first', type=int, default=7)
        b.add_argument('--last', type=int, default=12)
        b.add_argument('--all', action='store_true', help='all units (sheets 6 to 17)')
        b.add_argument('--cache')
        b.add_argument('--radio', choices=RADIOS, default='7300', help='9700: always all sheets of the service manual')
    for c in ('part', 'net', 'trace'):
        b = sub.add_parser(c)
        b.add_argument('file')
        b.add_argument('what', nargs='+')
        if c == 'trace':
            b.add_argument('--caps', action='store_true', help='also through series capacitors')
    b = sub.add_parser('cables', help='compare the signal names at the two ends of each cable')
    b.add_argument('file')
    a = ap.parse_args()
    if a.cmd in ('raw', 'build'):
        use(a.radio)
        pages = RADIOS[a.radio]['sheets'] if a.all or a.radio != '7300' else range(a.first, a.last + 1)
        r = read_all(a.radio, a.pdf, pages, a.cache)
        if a.cmd == 'build':
            r = join(r)
            real = [k for k in r['parts'] if k[0] != '?']
            print(f"{len(real)} parts, {len(r['nets'])} nets; symbols without a reference: {len(r['parts']) - len(real)}; "
                  f"arrows without a partner: {len(r['open_ports'])}")
        json.dump(r, open(a.out, 'w'), indent=1)
        return
    n = json.load(open(a.file))
    if a.cmd == 'cables':
        return cables(n)
    for w in a.what:
        if a.cmd == 'trace':
            for q, t, ends, pulls in trace(n, w, a.caps):
                print(f"{q['no'] or '':>4} {q['name'] or '':<22} {t}")
                for r, x, net, via in ends:
                    name = next((y['name'] for y in n['parts'][r]['pins'] if y['no'] == x), None) or ''
                    print(f"{'':30}{r}.{x} {name}  [{net}]" + (f"  via {' '.join(via)}" if via else ''))
                if pulls:
                    print(f"{'':30}to supply: " + ', '.join(f'{r} {v}' for r, v in dict.fromkeys(pulls)))
        elif a.cmd == 'part':
            for r in [w] + [r for r in n['parts'] if ':' not in w and r.endswith(':' + w)]:     # a bare name: all boards
                if r in n['parts'] or r == w and not any(k.endswith(':' + w) for k in n['parts']):
                    show(n, r)
        else:
            for t, v in n['nets'].items():
                if t == w or w in v['names']:
                    print(f"{t}  {', '.join(v['names'])}\n   " + ' '.join(f'{r}.{x}' for r, x in v['pins']))


if __name__ == '__main__':
    main()
