#!/usr/bin/env python3
"""Follow copper on the board drawings of the service manual (vector PDF, outer layers only).

The drawing has every trace as a stroke of its real width and pads and vias as filled shapes
(pads of unfitted parts as small closed strokes). This
draws just the copper of one side as a bitmap, labels the connected areas, and answers "what touches what".
Inner layers are not in the manual: a net that leaves through a via is followed to the other side only.
"""
import re
import numpy as np
from PIL import Image, ImageChops, ImageDraw
from collections import defaultdict
from scipy import ndimage
from scipy.spatial import cKDTree
from svgprim import page

GRAY = re.compile(r'rgb\((7[45]\.|82\.69)')      # copper: the grey of the IC-7300 and of the IC-9700 manual


class Side:
    def __init__(self, pdf, n, scale=14, cache=None):
        self.paths, self.words, self.size = page(pdf, n, cache, colors=True)
        k = self.k = scale
        cu = [p for p in self.paths if GRAY.match(p.color or '')]
        pts = [q for p in cu for s in p.subs for q in s.flat]
        self.x0, self.y0 = min(q[0] for q in pts) - 2, min(q[1] for q in pts) - 2
        w, h = max(q[0] for q in pts) + 2 - self.x0, max(q[1] for q in pts) + 2 - self.y0
        im = Image.new('L', (int(w * k), int(h * k)))
        d = ImageDraw.Draw(im)
        self.pads = []
        for p in cu:
            if not p.stroke and len(p.subs) > 1:            # a plane with holes in it
                box = [((x - self.x0) * k, (y - self.y0) * k) for s in p.subs for x, y in s.flat]
                u, v = int(min(b[0] for b in box)) - 1, int(min(b[1] for b in box)) - 1
                shape = Image.new('1', (int(max(b[0] for b in box)) - u + 3, int(max(b[1] for b in box)) - v + 3))
                for s in p.subs:
                    one = Image.new('1', shape.size)
                    ImageDraw.Draw(one).polygon([((x - self.x0) * k - u, (y - self.y0) * k - v) for x, y in s.flat], fill=1)
                    shape = ImageChops.logical_xor(shape, one)
                im.paste(255, (u, v), shape)
                continue
            for s in p.subs:
                f = [((x - self.x0) * k, (y - self.y0) * k) for x, y in s.flat]
                if p.stroke:
                    r = p.width * k / 2
                    if p.width < 0.15:
                        continue                    # outline of a filled pad
                    d.line(f, fill=255, width=max(1, round(2 * r)))
                    for x, y in f:
                        d.ellipse((x - r, y - r, x + r, y + r), fill=255)
                else:
                    d.polygon(f, fill=255)
                    xs, ys = [q[0] for q in s.flat], [q[1] for q in s.flat]
                    self.pads.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys), s.curved))
        self.im = im
        self.lab, self.n = ndimage.label(np.asarray(im) > 0)

    def at(self, x, y):
        i, j = int((y - self.y0) * self.k), int((x - self.x0) * self.k)
        return int(self.lab[i, j]) if 0 <= i < self.lab.shape[0] and 0 <= j < self.lab.shape[1] else 0

    def word(self, t):
        return [((w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2) for w in self.words if w.text == t]


class Board:
    """Both sides joined through the vias (round pads at the same place on both sides)."""
    def __init__(self, pdf, top, bottom, cache=None):
        self.top, self.bot = Side(pdf, top, 14, cache), Side(pdf, bottom, 14, cache)
        self.align()
        self.p = list(range(self.top.n + self.bot.n + 2))
        self.off = self.top.n + 1
        self.vias = defaultdict(list)
        # how far apart (points) the two pads of a via may be drawn; vias are closer together on a drawing made smaller
        self.reach = 0.12 if getattr(self, 'mm', None) and abs(self.ruler(self.top, 'V')[1]) < 4 else 0.4
        for x, y, w, h, c in self.bot.pads:
            u, v = self.to_top(x, y)
            d, i = self.tree.query((u, v))
            if d < self.reach:
                la, lb = self.top.at(*self.tpad[i]), self.bot.at(x, y)
                if la and lb:
                    self.join(la, lb + self.off)
        for x, y, w, h, c in self.bot.pads:
            self.vias[self.find(self.bot.at(x, y) + self.off)].append(self.to_top(x, y))

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def join(self, a, b): self.p[self.find(a)] = self.find(b)

    @staticmethod
    def ruler(side, c):
        """The millimetre ruler along the drawing: position = a * mm + b, and the axis it runs along."""
        d = {int(w.text[1:]): ((w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2) for w in side.words if re.fullmatch(c + r'\d+', w.text)}
        k = np.array(sorted(d))
        v = np.array([d[i] for i in k])
        ax = int(np.ptp(v[:, 1]) > np.ptp(v[:, 0]))
        a, b = np.polyfit(k, v[:, ax], 1)
        return ax, a, b

    def align_by_vias(self):
        """For pages without usable rulers (several boards on a page): the shift at which most round pads meet."""
        round_ = lambda side: np.array([p[:2] for p in side.pads if abs(p[2] - p[3]) < 0.1])
        a, b = round_(self.top), round_(self.bot)
        tree, best = cKDTree(a), (0,)
        for sign in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            q = b * sign
            step = np.round((a[None] - q[:, None]).reshape(-1, 2)).astype(int)
            u, n = np.unique(step, axis=0, return_counts=True)
            for shift in u[np.argsort(-n)[:3]].astype(float):
                for tol in (1.5, .8, .4):
                    d, i = tree.query(q + shift)
                    if (d < tol).any():
                        shift = shift + np.median((a[i] - q - shift)[d < tol], 0)
                n_fit = int((tree.query(q + shift)[0] < 0.3).sum())
                if n_fit > best[0]:
                    best = n_fit, sign, shift
        n_fit, (sx, sy), shift = best
        self.tpad = [p[:2] for p in self.top.pads]
        self.tree = cKDTree(self.tpad)
        self.fit = (n_fit, len(b))
        self.to_top = lambda x, y: (x * sx + shift[0], y * sy + shift[1])

    def align(self):
        try:
            self.align_by_rulers()
        except (TypeError, ValueError, np.linalg.LinAlgError):
            self.fit = (0, 1)
        if self.fit[0] < self.fit[1] / 2:
            self.align_by_vias()

    def align_by_rulers(self):
        rt = [self.ruler(self.top, c) for c in 'VH']
        rb = [self.ruler(self.bot, c) for c in 'VH']
        self.mm = lambda x, y: tuple(((x, y)[ax] - b) / a for ax, a, b in rt)      # page point -> V, H in mm (top side)
        shift = np.zeros(2)
        def to_top(x, y):
            o = [0, 0]
            for (ax, a, b), (bx, c, d) in zip(rt, rb):
                o[ax] = a * (((x, y)[bx] - d) / c) + b
            return o[0] + shift[0], o[1] + shift[1]
        self.tpad = [p[:2] for p in self.top.pads]
        self.tree = cKDTree(self.tpad)
        for tol in (5, 2, 1, .5, .3):
            q = np.array([to_top(p[0], p[1]) for p in self.bot.pads])
            d, i = self.tree.query(q)
            g = d < tol
            if not g.any():
                raise ValueError('the rulers do not line up')
            shift += np.median(np.array(self.tpad)[i[g]] - q[g], 0)
        d, _ = self.tree.query([to_top(p[0], p[1]) for p in self.bot.pads])
        self.fit = (int((d < 0.3).sum()), len(d))
        self.to_top = to_top

    def net(self, x, y):
        """Copper at a point of the top side (0: none)."""
        l = self.top.at(x, y)
        return self.find(l) if l else 0

    # -- parts -----------------------------------------------------------------------------------
    def outlines(self):
        """reference -> bounding box of the outline drawn around its text (top side)."""
        dark = []
        for p in self.top.paths:
            if p.stroke and p.width < 1.0 and not GRAY.match(p.color or ''):
                for s in p.subs:
                    xs, ys = [q[0] for q in s.flat], [q[1] for q in s.flat]
                    if len(s.pts) >= 4 or s.closed:
                        dark.append((min(xs), min(ys), max(xs), max(ys), s))
        self.dark = dark
        out = {}
        for w in self.top.words:
            if re.fullmatch(r'[A-Z]{1,2}\d{1,4}', w.text) and w.text[0] not in 'HV':
                cx, cy = (w.x0 + w.x1) / 2, (w.y0 + w.y1) / 2
                f = [b for b in dark if b[0] < cx < b[2] and b[1] < cy < b[3] and min(b[2] - b[0], b[3] - b[1]) > 1.2]
                if f:
                    out[w.text] = min(f, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))[:4]
        return out

    def runs(self, p, q):
        """Copper met along a line on the top side: [(net, distance of its middle, width)]."""
        D = float(np.hypot(q[0] - p[0], q[1] - p[1]))
        n = int(D * self.top.k)
        out, prev = [], None
        for i in range(n + 1):
            l = self.top.at(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n)
            if l != prev:
                out.append([l, i, i])
                prev = l
            out[-1][2] = i
        return [(self.find(l), (a + b) / 2 / n * D, (b - a) / n * D) for l, a, b in out if l]

    def quad(self, box, n, corner, out=0.35):
        """Pins of a four-sided package seen from above, counted against the clock from `corner`
        ('tl' 'tr' 'bl' 'br' on the page). n: pins per side. Returns {number: net}, by position."""
        x0, y0, x1, y1 = box
        e = out
        walk = {'tl': [((x0 - e, y0), (x0 - e, y1)), ((x0, y1 + e), (x1, y1 + e)), ((x1 + e, y1), (x1 + e, y0)), ((x1, y0 - e), (x0, y0 - e))]}
        walk['bl'] = walk['tl'][1:] + walk['tl'][:1]
        walk['br'] = walk['tl'][2:] + walk['tl'][:2]
        walk['tr'] = walk['tl'][3:] + walk['tl'][:3]
        res = {}
        for s, (p, q) in enumerate(walk[corner]):
            D = float(np.hypot(q[0] - p[0], q[1] - p[1]))
            r = [c for l, c, w in self.runs(p, q)]
            best = None                 # pins are evenly spaced and centred: find the pitch that fits
            for pitch in np.arange(0.93 * D / (n + 3), D / (n - 0.5), 0.003):
                pos = [D / 2 + (i - (n - 1) / 2) * pitch for i in range(n)]
                err = sum(min(min(abs(c - x) for c in r), 0.6) for x in pos) if r else 99
                if best is None or err < best[0]:
                    best = err, pos
            for i, d in enumerate(best[1]):
                x, y = p[0] + (q[0] - p[0]) * d / D, p[1] + (q[1] - p[1]) * d / D
                res[s * n + i + 1] = self.net(x, y)
        return res
