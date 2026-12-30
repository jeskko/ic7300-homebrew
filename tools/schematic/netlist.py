#!/usr/bin/env python3
"""Netlist from the IC-7300 schematic PDF: parts, pins and nets of all sheets, as JSON.

    netlist.py build PDF OUT.json [--first 7 --last 12]    read the sheets, join them, write the netlist (default: MAIN unit)
    netlist.py part  OUT.json IC1351 [R202 ...]            a part's pins and what each one connects to
    netlist.py net   OUT.json DCCLK [...]                  everything on a net (any of its names)

The drawing rules are in extract.py. The output is derived from Icom's schematic: keep it out of git.
"""
import argparse, json, math, re, sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import numpy as np
from scipy.optimize import linear_sum_assignment
from extract import DSU, REF, Sheet, Grid, bbox, inside, near, pdist

SHEETS = {6: 'FRONT', 7: 'MAIN-1', 8: 'MAIN-2', 9: 'MAIN-3', 10: 'MAIN-4', 11: 'MAIN-5', 12: 'MAIN-6',
          13: 'RF', 14: 'TUNER-1', 15: 'TUNER-2', 16: 'PA-1', 17: 'PA-2'}
OTHER = re.compile(r'^(MAIN|TUNER|PA|RF|FRONT)(-\d(,\d)*)?$')
FITS = {'res': 'R', 'cap': 'C', 'bead': 'EP L R', 'box': 'IC J FI X CP EP MP DS BT S SP MC T RL',
        'other': 'D Q L X RL S F BT J DS FI CP C IC T R W MC SP', 'circle': 'J CP TP W', 'array': 'R D C'}
VALUE = re.compile(r'^((TC7|RX-|MAIN-|TUNER-|PA-)\w+|IC\d+|[A-Z]|\d+(\.\d+)?[PUNKMR]?|0|F93|CE-LX|SHORT|JPW|B|F|K|G|S|D|E|C|N\.?C\.?|[A-Z]{2,4}\d{2,}[A-Z0-9]*[A-Z]+\d*[A-Z]*)$')
PREFIX = re.compile(r'^[A-Z]+')


def gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


def center(b): return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


class Named(Sheet):
    """A sheet with names on its pins, parts and nets."""
    def __init__(self, pdf, n, cache=None):
        super().__init__(pdf, n, cache)
        self.name = SHEETS.get(n) or SHEETS.get(n - 56, f'p{n}')     # +56: the same sheets in the service manual
        self.texts = [t for t in self.texts if t.h < 3.2 or t.vert]
        self.pin_numbers()
        self.arrows()
        self.circles()
        self.refs()
        self.power()
        self.labels()

    # Pin numbers sit outside the box just above the wire (left of it for vertical pins), names inside.
    def pin_numbers(self):
        cand = []
        tg = Grid(4)
        for t in self.texts:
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

    @staticmethod
    def perp(p, t):
        return (t.c[1] - p['at'][1]) if abs(p['dir'][0]) > .5 else (t.c[0] - p['at'][0])

    def arrows(self):
        """Arrows at a 'to other sheet' box: which sheet, which signal, which way."""
        boxes = [s for s in self.syms if s.kind == 'box']
        self.ports = []
        for b in boxes:
            b.title = [t for t in self.texts if OTHER.match(t.t) and inside(t.c, b.box)]
        rows = defaultdict(list)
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
            s.port = dict(sheet=title, name=lab.t if lab else None, dir='in' if tip else 'out', node=p['node'], at=c)
            self.ports.append(s.port)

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
                    nm = [(gap(t.box, s.box), t) for t in self.texts if t.role is None and not inside(t.c, b.box)
                          and gap(t.box, s.box) < 1.2 and -0.75 < ((t.c[1] - c[1]) if horiz else (t.c[0] - c[0])) < -0.1]
                    if nm:
                        t = min(nm, key=lambda x: x[0])[1]
                        t.role, p['name'] = 'name', t.t
                    b.pins.append(p)
                    b.conn = True
                    s.kind = 'pin'
                    break

    def refs(self):
        """Give every symbol its reference (one-to-one, smallest total distance)."""
        arrays = []
        for d in self.dashed:           # resistor/diode arrays: symbols in a dashed frame
            sub = [s for s in self.syms if s.kind in ('res', 'other', 'cap') and inside(center(s.box), d, 0.05)]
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
            if t.role or VALUE.match(t.t) or not re.fullmatch(r"[/A-Z][A-Za-z0-9_/+.*-]*|\d+(R\d+)?V[A-Z]*\d*|[A-Z0-9_/-]+", t.t) or REF.match(t.t):
                continue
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
                    cand.append((abs(d - 0.35) + (0 if e < 1.2 else 0.6), e, t, root))
        for c, e, t, root in sorted(cand, key=lambda c: c[0]):
            if t.role is None:
                t.role = 'label'
                self.names.append((root, t.t, 'bus' if e < 1.2 else 'wire'))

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
                    if s.kind != 'box':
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


def read(job): return Named(*job).result()


def read_all(pdf, pages, cache=None):
    with ProcessPoolExecutor(5) as ex:
        return list(ex.map(read, [(pdf, n, cache) for n in pages]))


def join(sheets):
    """One netlist from the sheets. Nets join by name (within a unit) at bus entries, wire labels,
    supply and ground signs, and at sheet-to-sheet arrows (within a unit)."""
    d, ids = DSU(), {}
    def node(s, n):
        k = (s['sheet'], n)
        if k not in ids:
            ids[k] = d.new()
        return ids[k]
    first, open_ports = {}, []
    unit = lambda sh: re.sub(r'-\d$', '', sh)
    names = defaultdict(Counter)
    for s in sheets:
        for n in s['nets']:
            node(s, n)
        for n, t, k in s['names']:
            if k == 'wire':
                continue                # below, after the arrows
            key = ('unit', unit(s['sheet']), t)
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
                key, m = ('unit', unit(s['sheet']), t), node(s, n)
                o = d.find(first.setdefault(key, m))
                if all({d.find(x), d.find(y)} != {o, d.find(m)} for x, y in bridge):
                    d.join(o, m)
    weight = {'power': 5, 'gnd': 9, 'bus': 3, 'wire': 1}
    for s in sheets:
        for n, t, k in s['names']:
            names[d.find(node(s, n))][t] += weight[k]
        for p in s['ports']:
            if p['name']:
                names[d.find(node(s, p['node']))][p['name']] += 2
    title, used = {}, Counter()
    parts = defaultdict(lambda: dict(sheets=[], pins=[]))
    nets = defaultdict(lambda: dict(names=[], pins=[], nc=False))
    def name(r):
        if r not in title:
            best = names[r].most_common(1)
            t = best[0][0] if best else f'N{len(title)}'
            used[t] += 1
            title[r] = t if used[t] == 1 else f'{t}~{used[t]}'
            nets[title[r]]['names'] = sorted(names[r])
        return title[r]
    for s in sheets:
        nc = set(s['nc'])
        for i, p in enumerate(s['parts']):
            if not p['pins']:
                continue
            ref = p['ref'] or f"?{p['kind']}{s['page']}_{i}"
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
                nets=dict(nets), open_ports=sorted(open_ports))


def show(n, ref):
    p = n['parts'][ref]
    print(f"{ref}  {p.get('value', '')}  ({', '.join(dict.fromkeys(p['sheets']))})")
    order = lambda q: (re.sub(r'\d', '', q['no'] or 'zz'), int(re.sub(r'\D', '', q['no'] or '') or 0))
    for q in sorted(p['pins'], key=order):
        net = n['nets'][q['net']]
        on = [f'{r}.{x}' for r, x in net['pins'] if r != ref]
        print(f"  {q['no'] or '':>4} {q['name'] or '':<22} {'not connected' if net['nc'] and not on else q['net']:<14} "
              + ' '.join(on[:8]) + (f' ... {len(on)}' if len(on) > 8 else ''))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for c in ('raw', 'build'):
        b = sub.add_parser(c)
        b.add_argument('pdf')
        b.add_argument('out')
        b.add_argument('--first', type=int, default=7)
        b.add_argument('--last', type=int, default=12)
        b.add_argument('--cache')
    for c in ('part', 'net'):
        b = sub.add_parser(c)
        b.add_argument('file')
        b.add_argument('what', nargs='+')
    a = ap.parse_args()
    if a.cmd in ('raw', 'build'):
        r = read_all(a.pdf, range(a.first, a.last + 1), a.cache)
        if a.cmd == 'build':
            r = join(r)
            real = [k for k in r['parts'] if k[0] != '?']
            print(f"{len(real)} parts, {len(r['nets'])} nets; symbols without a reference: {len(r['parts']) - len(real)}; "
                  f"arrows without a partner: {len(r['open_ports'])}")
        json.dump(r, open(a.out, 'w'), indent=1)
        return
    n = json.load(open(a.file))
    for w in a.what:
        if a.cmd == 'part':
            show(n, w)
        else:
            for t, v in n['nets'].items():
                if t == w or w in v['names']:
                    print(f"{t}  {', '.join(v['names'])}\n   " + ' '.join(f'{r}.{x}' for r, x in v['pins']))


if __name__ == '__main__':
    main()
