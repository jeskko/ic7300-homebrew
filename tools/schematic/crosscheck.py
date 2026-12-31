#!/usr/bin/env python3
"""Compare a board's copper (service manual) with the netlist made from the schematic.

    crosscheck.py MANUAL.pdf NETLIST.json                      every copper area that joins two schematic nets
    crosscheck.py MANUAL.pdf NETLIST.json --unit RF            another board (FRONT, RF, TUNER, PA); needs a netlist made with --all
    crosscheck.py MANUAL.pdf NETLIST.json --radio 9700         the IC-9700 (units MAIN, PA-A, PA-B, PA-C, DISPLAY)
    crosscheck.py MANUAL.pdf NETLIST.json --show IC1301 C763    what the copper joins to each pin of a part

Two parts on one piece of copper must be on one net in the schematic. The opposite isn't checked: a net can
be in several pieces here, because the inner layers aren't in the manual. Which end of a two-pin part is
which isn't printed on the board, so each part is turned the way that agrees best with its neighbours.
The four-sided packages and the FPGA are placed by hand (LAYOUTS), each with the only orientation
that agrees with the schematic; the ADC isn't in the schematic, so its corner is from the pin-1 mark.
On the other boards only two-pin parts are compared, on both sides, starting from the ground copper.
"""
import argparse, json, re, sys
import numpy as np
from collections import Counter, defaultdict
from board import Board
import netlist
from netlist import BOARDS

# pages: unit -> (top, bottom). packages: pins per side, corner of pin 1 on the page. bga: balls per side, pad size from/to,
# corner of ball A1, pitch in points if needed. The IC-9700's corners are the ones that agree with the netlist (best_corner), and the pin-1 marks.
LAYOUTS = {
    '7300': dict(pages={'MAIN': (53, 54), 'RF': (51, 52), 'TUNER': (49, 50), 'PA': (55, 56), 'FRONT': (47, 48)},
                 packages={'IC301': (64, 'tl'), 'IC1301': (16, 'tr')}, bga={'IC1351': (22, 1.9, 2.2, 'bl')}),
    '9700': dict(pages={'MAIN': (55, 56), 'PA-A': (57, 58), 'PA-B': (59, 60), 'PA-C': (61, 62), 'DISPLAY': (63, 64)},
                 packages={'IC301': (25, 'tl'), 'IC1901': (8, 'bl')},
                 bga={'IC7601': (22, 1.6, 1.8, 'tr', 3.366), 'IC101': (22, 1.25, 1.4, 'tl'), 'IC502': (14, 1.1, 1.25, 'tr', 2.188)}),
}
PAGES, PACKAGES, BGA = {}, {}, {}


def use(radio):
    for d, k in ((PAGES, 'pages'), (PACKAGES, 'packages'), (BGA, 'bga')):
        d.clear()
        d.update(LAYOUTS[radio][k])


use('7300')
ROWS = 'A B C D E F G H J K L M N P R T U V W Y AA AB'.split()
GROUND = ('GND', 'GND=')                                     # two grounds in the schematic, joined on the board


def balls(board, ref, side, lo, hi, corner, pitch=None):
    """ball -> copper. The pads are the only round ones of their size in a square grid. With a pitch (points): vias are as
    large as the balls, so the grid is laid around the middle of the outline."""
    x0, y0, x1, y1 = board.outlines()[ref]
    pads = [p for p in board.top.pads if lo < p[2] < hi and lo < p[3] < hi and x0 - 9 < p[0] < x1 + 9 and y0 - 9 < p[1] < y1 + 9]
    def lines(v):
        out = []
        for a in sorted(v):
            if out and a - out[-1][-1] < 1:
                out[-1].append(a)
            else:
                out.append([a])
        return [sum(o) / len(o) for o in out]
    X, Y = lines(p[0] for p in pads), lines(p[1] for p in pads)
    if pitch:
        def grid(middle, k):            # the shift at which most pads are on the grid
            at = lambda s: [middle + s + (i - (side - 1) / 2) * pitch for i in range(side)]
            v = np.array([p[k] for p in pads])
            return at(max(np.arange(-pitch, pitch, .05), key=lambda s: (np.abs(v[:, None] - np.array(at(s))).min(1) < 0.12).sum() - abs(s) / 100))
        X, Y = grid((x0 + x1) / 2, 0), grid((y0 + y1) / 2, 1)
    if (len(X), len(Y)) != (side, side):
        sys.exit(f'{ref} pads: {len(X)} x {len(Y)} lines, expected {side} x {side}')
    n = side - 1
    turn = {'tl': lambda i, j: (j, i), 'bl': lambda i, j: (i, n - j), 'br': lambda i, j: (n - j, n - i), 'tr': lambda i, j: (n - i, j)}[corner]
    return {f'{ROWS[a]}{b + 1}': board.net(x, y) for i, x in enumerate(X) for j, y in enumerate(Y) for a, b in [turn(i, j)]}


def best_corner(board, net, ref, two, place):
    """The corner of pin 1 at which most pins share copper with a two-pin part that the netlist puts on the same net:
    [(hits, corner)], best first. place(corner) -> {pin: copper}. Used once per package to fill in LAYOUTS."""
    on = defaultdict(set)
    for r, cs in two.items():
        for c in cs:
            on[c].add(r)
    out = []
    for corner in ('tl', 'bl', 'br', 'tr'):
        pin = place(corner)
        hits = 0
        for q in net['parts'][ref]['pins']:
            c = pin.get(q['no'])
            if c and len(on[c]) < 12 and q['net'] not in GROUND:
                hits += bool(on[c] & {r for r, _ in net['nets'][q['net']]['pins']})
        out.append((hits, corner))
    return sorted(out, reverse=True)


def collect(board):
    """(reference, pin) -> copper for the placed packages, reference -> (copper, copper) for two-pin parts."""
    box = board.outlines()
    pins = {(r, b): c for r, how in BGA.items() for b, c in balls(board, r, *how).items()}
    for r, (n, corner) in PACKAGES.items():
        pins.update({(r, str(i)): c for i, c in board.quad(box[r], n, corner).items()})
    two = {}
    for r, b in box.items():
        w, h = b[2] - b[0], b[3] - b[1]
        if re.match(r'^(R|C|EP|L)\d', r) and max(w, h) < 12 and min(w, h) > 1.2:
            cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
            ends = ((b[0] + .6, cy), (b[2] - .6, cy)) if w > h else ((cx, b[1] + .6), (cx, b[3] - .6))
            two[r] = tuple(board.net(*e) for e in ends)
    return pins, two


def two_pin(board):
    """reference -> (copper, copper) for the two-pin parts on both sides."""
    import empty
    two = {}
    for side, net in ((board.top, board.net), (board.bot, lambda x, y: (l := board.bot.at(x, y)) and board.find(l + board.off))):
        for r, b in empty.outlines(side)[0].items():
            w, h = b[2] - b[0], b[3] - b[1]
            if re.match(r'^(R|C|EP|L)\d', r) and min(w, h) > 1.2:
                cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                ends = ((b[0] + .6, cy), (b[2] - .6, cy)) if w > h else ((cx, b[1] + .6), (cx, b[3] - .6))
                two[r] = tuple(net(*e) for e in ends)
    seen = Counter(w.text for side in (board.top, board.bot) for w in side.words)
    return {r: v for r, v in two.items() if seen[r] == 1}       # the front pages hold several boards with an R1


def compare(net, pins, two, ground=None):
    P = net['parts']
    g = lambda t: 'GND' if t in GROUND else t
    on = defaultdict(list)                  # copper -> [(net, part)]
    for (r, no), c in pins.items():
        for q in P.get(r, {}).get('pins', ()):
            if q['no'] == no and c:
                on[c].append((g(q['net']), f'{r}.{no}'))
    ends = {r: [g(q['net']) for q in P[r]['pins']] for r in two if r in P and len(P[r]['pins']) == 2 and all(two[r])}
    votes = {c: Counter(t for t, _ in v) for c, v in on.items()}
    if ground:
        votes[ground] = Counter(GND=9)
    share = Counter((c, t) for r, e in ends.items() for c in set(two[r]) for t in set(e))     # parts that touch both: breaks ties
    fit = lambda c, t: 2 * votes.get(c, {}).get(t, 0) - sum(votes.get(c, {}).values()) + share[c, t] / 100
    todo = set(ends)
    while todo:                             # the clearest part first
        def rank(r):
            (a, b), (x, y) = two[r], ends[r]
            s, t = fit(a, x) + fit(b, y), fit(a, y) + fit(b, x)
            return abs(s - t), max(s, t), r, s >= t
        _, _, r, straight = max(map(rank, todo))
        for c, t in zip(two[r], ends[r] if straight else ends[r][::-1]):
            on[c].append((t, r))
            votes.setdefault(c, Counter())[t] += 1
        todo.discard(r)
    return on, len(ends)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('manual')
    ap.add_argument('netlist')
    ap.add_argument('--unit', choices=[u for v in LAYOUTS.values() for u in v['pages']], default='MAIN')
    ap.add_argument('--radio', choices=LAYOUTS, default='7300')
    ap.add_argument('--show', nargs='+', metavar='REF')
    ap.add_argument('--cache')
    a = ap.parse_args()
    use(a.radio)
    netlist.use(a.radio)
    front = [u for u in ('FRONT', 'DISPLAY') if u in PAGES][0]
    net = json.load(open(a.netlist))
    board = Board(a.manual, *PAGES[a.unit], a.cache)
    ground = None
    if a.unit == 'MAIN':
        pins, two = collect(board)
    else:
        pins, two = {}, {}
        for r, c in two_pin(board).items():     # the front pages also show the small boards
            k = [k for k in net['parts'] if k.endswith(f':{r}') and (k.split(':')[0] in (a.unit, *BOARDS) if a.unit == front else k == f'{a.unit}:{r}')]
            two[k[0] if len(k) == 1 else f'{a.unit}:{r}'] = c
        ground = Counter(c for r, v in two.items() if ':C' in r for c in v if c).most_common(1)[0][0]
    if a.show:
        there = defaultdict(list)
        for (r, no), c in pins.items():
            name = next((q['name'] for q in net['parts'].get(r, {}).get('pins', ()) if q['no'] == no), None)
            there[c].append(f'{r}.{no}' + (f'({name})' if name else ''))
        for r, cs in two.items():
            for c in cs:
                there[c].append(r)
        for r in a.show:
            print(r)
            for no, c in [(n, c) for (q, n), c in pins.items() if q == r] or list(enumerate(two.get(r, ()), 1)):
                o = [t for t in there[c] if t.split('.')[0] != r] if c else []
                print(f"  {no:>4}  {' '.join(o[:12]) or '-'}{f' ... {len(o)}' if len(o) > 12 else ''}")
        return
    on, n = compare(net, pins, two, ground)
    good = 0
    for c, v in on.items():
        by = defaultdict(list)
        for t, r in v:
            by[t].append(r)
        good += len(by) == 1 and len(v) > 1
        if len(by) > 1:
            print(' | '.join(f"{t}: {' '.join(r[:6])}{' ...' if len(r) > 6 else ''}" for t, r in sorted(by.items(), key=lambda x: -len(x[1]))))
    print(f'{n} two-pin parts' + (f' and {len(pins)} pins of {", ".join([*BGA, *PACKAGES])}' if pins else '') + ' compared')
    print(f'copper areas with two or more parts: {good} agree with the schematic, {sum(len({t for t, _ in v}) > 1 for v in on.values())} join different nets')
    print('on the board but not in the netlist:', ' '.join(sorted((r for r in two if r not in net['parts']), key=lambda r: (re.sub(r'\d', '', r), int(re.sub(r'\D', '', r))))))


if __name__ == '__main__':
    main()
