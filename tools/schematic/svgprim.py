"""Read the drawing primitives and the text of one PDF page (via pdftocairo and pdftotext)."""
import hashlib, html, os, re, subprocess, tempfile
from collections import namedtuple

Path = namedtuple('Path', 'subs stroke width fill dash cap color')   # subs: list of Sub
Sub = namedtuple('Sub', 'pts curved closed flat')            # pts: end points; curved: has Beziers; flat: with curves flattened
Word = namedtuple('Word', 'x0 y0 x1 y1 text')

TOK = re.compile(r'[MLCZHV]|-?[\d.]+(?:e-?\d+)?')
ATTR = re.compile(r'([\w-]+)="([^"]*)"')


def _subs(d, m):
    a, b, c, e, tx, ty = m
    tr = lambda x, y: (a * x + c * y + tx, b * x + e * y + ty)
    toks, i, out, cur, flat, curved, op = TOK.findall(d), 0, [], [], [], False, None
    def end(closed):
        nonlocal cur, flat, curved
        if len(cur) > 1:
            out.append(Sub(cur, curved, closed, flat))
        cur, flat, curved = [], [], False
    while i < len(toks):
        if toks[i] in 'MLCZ':
            op = toks[i]
            i += 1
            if op == 'Z':
                first = cur[0] if cur else None
                if first and cur[-1] != first:
                    cur.append(first)
                    flat.append(first)
                end(True)
                continue
        if op == 'M':
            end(False)
            cur = [tr(float(toks[i]), float(toks[i + 1]))]
            flat = cur[:]
            i, op = i + 2, 'L'
        elif op == 'L':
            cur.append(tr(float(toks[i]), float(toks[i + 1])))
            flat.append(cur[-1])
            i += 2
        elif op == 'C':
            curved = True
            c1, c2, p3 = (tr(float(toks[i + k]), float(toks[i + k + 1])) for k in (0, 2, 4))
            p0 = cur[-1]
            for t in (0.25, 0.5, 0.75, 1):
                w = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
                flat.append(tuple(sum(k * p[j] for k, p in zip(w, (p0, c1, c2, p3))) for j in (0, 1)))
            cur.append(p3)
            i += 6
        else:
            raise ValueError(op)
    end(False)
    return out


def page(pdf, n, cache=None, colors=False):
    """Return (paths, words, (width, height)) of page n."""
    cache = cache or os.path.join(tempfile.gettempdir(), 'schematic-cache')
    os.makedirs(cache, exist_ok=True)
    st = os.stat(pdf)               # one cache serves several PDFs, so their pages must not share names
    key = hashlib.sha1(f'{os.path.realpath(pdf)} {st.st_size} {st.st_mtime_ns}'.encode()).hexdigest()[:8]
    svg, txt = f'{cache}/{key}-p{n}.svg', f'{cache}/{key}-p{n}.html'
    for out, cmd in ((svg, ['pdftocairo', '-svg']), (txt, ['pdftotext', '-bbox'])):
        if not os.path.exists(out):
            tmp = f'{out}.{os.getpid()}'        # renamed when complete: another process may want the same page
            subprocess.run([*cmd, '-f', str(n), '-l', str(n), pdf, tmp], check=True)
            os.replace(tmp, out)
    s = open(svg).read()
    size = tuple(map(float, re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', s).groups()))
    s = s[s.index('</defs>'):] if '</defs>' in s else s
    paths = []
    for t in re.findall(r'<path ([^>]*)/>', s):
        a = dict(ATTR.findall(t))
        if 'clip-rule' in a:
            continue
        m = [1, 0, 0, 1, 0, 0]
        if 'transform' in a:
            m = [float(v) for v in re.findall(r'-?[\d.]+(?:e-?\d+)?', a['transform'])]
        stroke = 'stroke' in a and a['stroke'] != 'none'
        paths.append(Path(_subs(a['d'], m), stroke, float(a.get('stroke-width', 0)) if stroke else 0,
                          a.get('fill', 'none') != 'none', 'stroke-dasharray' in a, a.get('stroke-linecap'),
                          (a['stroke'] if stroke else a.get('fill')) if colors else None))
    words = [Word(*map(float, m[:4]), html.unescape(m[4])) for m in re.findall(
        r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', open(txt).read())]
    return paths, words, size
