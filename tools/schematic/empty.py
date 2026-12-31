#!/usr/bin/env python3
"""List part positions on a board that nothing is fitted to: pads that no part outline covers.

  empty.py MANUAL.pdf TOP BOTTOM [--netlist scratch/netlist.json] [--marked OUT_PREFIX] [--cache DIR]

TOP and BOTTOM are the page numbers of the two sides (IC-7300: tuner 49 50, RF 51 52, main 53 54, PA 55 56;
IC-9700: main 55 56, PA-A 57 58, PA-B 59 60, PA-C 61 62, front boards 63 64).
Pads are grouped into places; each pad is given with the fitted parts on its copper. --netlist adds signal names (main
board only). --marked writes both sides as PNG with the empty pads in red. Bare test pads and pins of parts without
a closed outline are listed too: look at the picture before believing a place.
"""
import argparse
import json
import re
import subprocess
from collections import Counter, defaultdict

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.cluster.hierarchy import fcluster, linkage

from board import Board, GRAY

REF = re.compile(r'(?![HV]\d)[A-Z]{1,3}\d{1,4}')


def pads(side):
    """(x, y, w, h, drawn as a line) of everything that can be a part's pad: filled shapes, small closed strokes, thick short strokes."""
    out, grid = [], defaultdict(list)
    for p in side.paths:
        if not GRAY.match(p.color or '') or (p.stroke and p.width < 0.2):
            continue
        for s in p.subs:
            xs, ys = [q[0] for q in s.flat], [q[1] for q in s.flat]
            e = p.width if p.stroke else 0
            w, h = max(xs) - min(xs) + e, max(ys) - min(ys) + e
            if max(w, h) > 30 or min(w, h) < 1.1 or max(w, h) < 1.7:
                continue
            oval = p.stroke and len(s.flat) == 2 and max(w, h) < 9 and p.width > 1.2 and min(w, h) < p.width * 1.05
            if p.stroke and not (s.closed or oval):
                continue
            if (s.curved or len(s.flat) > 8) and abs(w - h) < 0.15 and w < 7:
                continue                                        # round: a via or test point
            x, y = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
            k = int(x), int(y)
            if any(abs(x - a) < 1 and abs(y - c) < 1 for i in (-1, 0, 1) for j in (-1, 0, 1) for a, c in grid[k[0] + i, k[1] + j]):
                continue
            grid[k].append((x, y))
            out.append((x, y, w, h, oval))
    return out


def outlines(side):
    """reference -> box: the smallest dark outline around the text that has no other reference in it."""
    refs = [(w.text, (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2) for w in side.words if REF.fullmatch(w.text)]
    out = {}
    boxes = []
    for p in side.paths:
        if p.stroke and p.width < 1 and not GRAY.match(p.color or ''):
            for s in p.subs:
                xs, ys = [q[0] for q in s.flat], [q[1] for q in s.flat]
                b = min(xs), min(ys), max(xs), max(ys)
                if (len(s.pts) >= 4 or s.closed) and min(b[2] - b[0], b[3] - b[1]) > 1.2:
                    n = [r for r, x, y in refs if b[0] < x < b[2] and b[1] < y < b[3]]
                    if len(n) == 1:
                        boxes.append((n[0], b))
    for r, b in sorted(boxes, key=lambda t: (t[1][2] - t[1][0]) * (t[1][3] - t[1][1])):
        out.setdefault(r, b)
    # outlines drawn in several strokes: the enclosed area the text stands in
    k = 6
    im = Image.new('L', (int(side.size[0] * k), int(side.size[1] * k)))
    d = ImageDraw.Draw(im)
    for p in side.paths:
        if p.stroke and p.width < 1 and not GRAY.match(p.color or ''):
            for s in p.subs:
                f = [(x * k, y * k) for x, y in s.flat]
                d.line(f + f[:1] if s.closed else f, fill=255, width=2)
    lab, n = ndimage.label(np.asarray(im) == 0)
    size = ndimage.find_objects(lab)
    for r, x, y in refs:
        if r in out:
            continue
        for dx, dy in ((0, 0), (1.5, 0), (-1.5, 0), (0, 1.5), (0, -1.5)):
            l = lab[min(int((y + dy) * k), lab.shape[0] - 1), min(int((x + dx) * k), lab.shape[1] - 1)]
            if not l:
                continue
            v, u = size[l - 1]
            b = u.start / k, v.start / k, u.stop / k, v.stop / k
            if 2 < max(b[2] - b[0], b[3] - b[1]) < 160 and sum(b[0] < p < b[2] and b[1] < q < b[3] for _, p, q in refs) == 1 and min(b[2] - b[0], b[3] - b[1]) > 2.5:
                out[r] = b
                break
    return out, {r for r, *_ in refs} - set(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('manual')
    ap.add_argument('top', type=int)
    ap.add_argument('bottom', type=int)
    ap.add_argument('--netlist')
    ap.add_argument('--radio', choices=('7300', '9700'), default='7300', help='with --netlist')
    ap.add_argument('--marked')
    ap.add_argument('--cache')
    a = ap.parse_args()
    b = Board(a.manual, a.top, a.bottom, a.cache)
    box, bare = outlines(b.top)
    print(f'{len(box)} parts, vias matched {b.fit}; no outline found: {" ".join(sorted(bare))}')
    on = defaultdict(set)
    for r, (x0, y0, x1, y1) in box.items():
        nx, ny = max(3, int((x1 - x0 + 3) / .5)), max(3, int((y1 - y0 + 3) / .5))
        for i in range(nx + 1):
            for j in range(ny + 1):
                if i in (0, 1, 2, 3, nx, nx - 1, nx - 2, nx - 3) or j in (0, 1, 2, 3, ny, ny - 1, ny - 2, ny - 3):
                    n = b.net(x0 - 1.5 + (x1 - x0 + 3) * i / nx, y0 - 1.5 + (y1 - y0 + 3) * j / ny)
                    if n:
                        on[n].add(r)
    name = {}
    if a.netlist:
        import crosscheck
        crosscheck.use(a.radio)
        pins, two = crosscheck.collect(b)
        for c, v in crosscheck.compare(json.load(open(a.netlist)), pins, two)[0].items():
            name[c] = Counter(t for t, _ in v).most_common(1)[0][0]
    gnd = max(on, key=lambda n: len(on[n]))
    name[gnd] = 'GND'
    label = lambda n: 'GND' if n == gnd else f'{n}{"=" + name[n] if n in name else ""}[{",".join(sorted(on[n])[:6])}{"+" if len(on[n]) > 6 else ""}]'
    for side, page in ((b.top, a.top), (b.bot, a.bottom)):
        E = []
        cover = box if side is b.top else outlines(side)[0]
        for x, y, w, h, line in pads(side):
            if any(B[0] - 1.2 < x < B[2] + 1.2 and B[1] - 1.2 < y < B[3] + 1.2 for B in cover.values()):
                continue
            l = side.at(x, y)
            n = 0 if not l else b.find(l) if side is b.top else b.find(l + b.off)
            if n == gnd and (line or min(w, h) < 1.35):
                continue                                        # strokes that draw the ground plane
            E.append((x, y, w, h, n))
        print(f'\npage {page}: {len(E)} empty pads')
        if len(E) > 1:
            cl = fcluster(linkage(np.array([e[:2] for e in E]), 'single'), 7, 'distance')
            for k in sorted(set(cl), key=lambda k: min(E[i][1] for i in np.where(cl == k)[0])):
                m = [E[i] for i in np.where(cl == k)[0]]
                if len({e[4] for e in m}) < 2:
                    continue
                print(f'({np.mean([e[0] for e in m]):.0f},{np.mean([e[1] for e in m]):.0f}) {len(m)} pads: ' + '  '.join(f'{x:.0f},{y:.0f}:{w:.1f}x{h:.1f} {label(n)}' for x, y, w, h, n in m[:24]))
        if a.marked:
            f = f'{a.marked}-{page}'
            subprocess.run(['pdftoppm', '-singlefile', '-png', '-r', '216', '-f', str(page), '-l', str(page), a.manual, f], check=True)
            im = Image.open(f + '.png').convert('RGB')
            d = ImageDraw.Draw(im)
            for x, y, w, h, n in E:
                d.rectangle([(x - w / 2) * 3, (y - h / 2) * 3, (x + w / 2) * 3, (y + h / 2) * 3], fill=(230, 30, 30))
            im.save(f + '.png')


if __name__ == '__main__':
    main()
