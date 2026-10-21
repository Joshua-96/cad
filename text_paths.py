"""Single-stroke lettering as polylines for the non-planar overlay (gcode_overlay.py).

Fonts: the Hershey fonts of the ``Hershey-Fonts`` package (PyPI, MIT licence; the glyph data is A. V.
Hershey's NBS digitisation, public domain, see the package docstring). "futural" = Simplex Roman (the
map's lettering), "scripts" = Script Simplex, a connected single-stroke script: lower-case letters enter
and leave at the same height, so most letters of a word join end to end.

    strokes = glyph_strokes("Polen", cap=5.0, x0=3, y0=9, font="scripts", condense=1.0)
    paths, st = word_paths(strokes, mode="script", connect_max=0.2 * 5.0)

``word_paths`` modes:
- "strokes": strokes whose ends touch are chained, nothing else (variant A: what gcode_overlay's
  join_polylines makes of the plain strokes).
- "script": strokes whose ends touch are chained; then each chain is continued into the next one in
  reading order by a visible straight connector if the gap is at most ``connect_max`` mm (a pen-up
  otherwise, e.g. after a capital whose stroke ends inside its bowl). Dots (i, j, umlauts) and bars
  (t-bar: a short straight stroke that touches nothing) are never connected; they stay separate strokes
  and are counted in the stats.
Stats (dict): strokes (glyph strokes), dots, bars, chains (after joining touching ends), connectors,
connector_mm, paths (= stroke starts, bars included, dots not), pen_ups (= paths - 1 within the
word), mm. Dots are returned as separate paths at the end (the overlay drops them as too short).
"""
import numpy as np
from HersheyFonts import HersheyFonts

_FONTS = {}
CAP_UNITS = 21.0      # cap height in Hershey units (cap line -12, baseline 9)


def _font(name):
    if name not in _FONTS:
        f = HersheyFonts()
        f.load_default_font(name)
        _FONTS[name] = f
    return _FONTS[name]


def glyph_strokes(text, cap, x0, y0, font="futural", condense=0.78):
    """Polylines (N, 2) in mm of one text line, baseline at y0, left edge x0, in glyph and stroke order.
    Returns [(xy, letter index)]."""
    f = _font(font)
    k = cap / CAP_UNITS
    x, out = 0.0, []
    for i, ch in enumerate(text):
        g = next(iter(f.glyphs_for_text(ch)))
        ox = x - g.left_offset
        out += [(np.array([(x0 + (ox + px) * k * condense, y0 + (9.0 - py) * k) for px, py in st], float), i)
                for st in g.strokes]
        x += g.char_width
    return out


def _len(xy):
    return float(np.hypot(*np.diff(xy, axis=0).T).sum()) if len(xy) > 1 else 0.0


def _kind(xy, cap):
    ext = float(np.ptp(xy, axis=0).max()) if len(xy) else 0.0
    if len(xy) < 2 or ext < 0.1 * cap:
        return "dot"
    return "stroke"


def word_paths(strokes, mode="script", connect_max=1.0, tol=0.01, cap=5.0):
    """Polylines to draw for one word from ``glyph_strokes`` output (see module docstring)."""
    items = [(np.asarray(xy, float), li) for xy, li in strokes]
    stats = {"strokes": len(items), "dots": 0, "bars": 0, "connectors": 0, "connector_mm": 0.0}
    kinds = [_kind(xy, cap) for xy, _ in items]
    stats["dots"] = kinds.count("dot")
    # chain strokes whose ends touch (either end, reversing as needed), in reading order
    chains = []
    for (xy, li), kd in zip(items, kinds):
        if kd == "dot":
            continue
        chains.append([xy, li, False])
    merged = True
    while merged:
        merged = False
        for a in range(len(chains)):
            for b in range(len(chains)):
                if a == b or chains[a] is None or chains[b] is None:
                    continue
                pa, pb = chains[a][0], chains[b][0]
                for ra, rb in ((False, False), (False, True), (True, False), (True, True)):
                    qa = pa[::-1] if ra else pa
                    qb = pb[::-1] if rb else pb
                    if np.hypot(*(qa[-1] - qb[0])) <= tol:
                        chains[a][0] = np.vstack([qa, qb[1:]])
                        chains[a][1] = min(chains[a][1], chains[b][1])
                        chains[b] = None
                        merged = True
                        break
                if merged:
                    break
            if merged:
                break
        chains = [c for c in chains if c is not None]
    chains.sort(key=lambda c: (c[1], float(c[0][:, 0].min())))
    stats["chains"] = len(chains)
    # bars: a short, nearly straight chain that touches no other chain (t / f cross bar)
    def is_bar(c):
        xy = c[0]
        chord = float(np.hypot(*(xy[-1] - xy[0])))
        return _len(xy) < 0.45 * cap and chord > 0.9 * _len(xy)
    bars = [c for c in chains if is_bar(c)]
    main = [c for c in chains if not is_bar(c)]
    stats["bars"] = len(bars)
    paths, cur = [], None
    for c in main:
        xy = c[0]
        if cur is not None:
            gap = float(np.hypot(*(xy[0] - cur[-1])))
            if mode == "script" and gap <= connect_max:
                cur = np.vstack([cur, xy])             # straight visible connector from cur end to xy start
                stats["connectors"] += 1
                stats["connector_mm"] += gap
                continue
            paths.append(cur)
        cur = xy
    if cur is not None:
        paths.append(cur)
    paths += [c[0] for c in bars]
    stats["paths"] = len(paths)                  # stroke starts without the dots
    stats["pen_ups"] = max(len(paths) - 1, 0)
    stats["mm"] = sum(_len(p) for p in paths)
    paths += [xy for (xy, _), kd in zip(items, kinds) if kd == "dot"]   # the overlay drops what is too short
    return paths, stats
