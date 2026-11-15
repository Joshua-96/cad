"""Geometrie-Helfer für den Kabelkanal (2D-Profile in der YZ-Ebene, Bohrwerkzeuge, Messfunktionen).

All dimensions in mm.
"""
import math

from build123d import Align, Box, BuildLine, BuildSketch, Cone, Cylinder, Plane, Polyline, Pos, make_face

screw_d, csk_d = 4.3, 8.5          # Ø4-Holzschraube, Senkung 90° (Kopf Ø8 sitzt 0.25 unter der Bodenfläche)
nail_d, nail_csk_d = 1.8, 3.2      # Stifte/Nägel Ø1.4-1.6, kleine Senkung für den Kopf


def face(pts):
    """Geschlossenes Polygon [(y, z), ...] -> Fläche in Plane.YZ (doppelte Punkte werden entfernt)."""
    clean = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, clean[-1]) > 1e-4:
            clean.append(p)
    if math.dist(clean[0], clean[-1]) < 1e-4:
        clean.pop()
    with BuildSketch(Plane.YZ) as s:
        with BuildLine():
            Polyline(*clean, close=True)
        make_face()
    return s.sketch


def ell(cy, cz, a, b, t0, t1, n=32):
    """Punkte auf einer Ellipse (Halbachsen a in Y, b in Z) von t0 bis t1 Grad."""
    return [(cy + a * math.cos(math.radians(t0 + (t1 - t0) * i / n)),
             cz + b * math.sin(math.radians(t0 + (t1 - t0) * i / n))) for i in range(n + 1)]


def dome_inner(li, zs, b, n=20):
    """Innenkontur Deckel (rechts -> links) über der Ellipse (Halbachsen li, b, Mitte (0, zs)): Ellipse bis zur
    45°-Tangente, dann 45°-Fase bis zur Ellipsenspitze, oben flache Brücke. Schließt die Ellipse ganz ein
    (Innenraum wird nur größer) und druckt mit dem Wulst nach oben ohne Stützen (max. 45° Überhang + Brücke)."""
    t45 = math.atan2(b, li)
    yt, zt = li * math.cos(t45), zs + b * math.sin(t45)
    yb = yt - (zs + b - zt)
    right = [(li * math.cos(t45 * i / n), zs + b * math.sin(t45 * i / n)) for i in range(n + 1)]
    return right + [(yb, zs + b), (-yb, zs + b)] + [(-y, z) for y, z in reversed(right)], 2 * yb


def superell(cy, cz, a, b, ex, t0, t1, n=48):
    """Punkte auf einer Superellipse |y/a|^ex + |z/b|^ex = 1 von t0 bis t1 Grad."""
    out = []
    for i in range(n + 1):
        t = math.radians(t0 + (t1 - t0) * i / n)
        c, s = math.cos(t), math.sin(t)
        out.append((cy + a * math.copysign(abs(c) ** (2 / ex), c), cz + b * math.copysign(abs(s) ** (2 / ex), s)))
    return out


def dome_height(inner, lo, zs, t, ex, b0):
    """Kleinste Halbachse b der äußeren Superellipse, bei der die Deckelschale überall >= t dick ist."""
    def dense(pts, step=.05):
        out = []
        for a, b in zip(pts, pts[1:]):
            k = max(2, int(math.dist(a, b) / step))
            out += [(a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k) for i in range(k)]
        return out + [pts[-1]]
    pin = dense(inner)
    b = b0
    while True:
        po = superell(0, zs, lo, b, ex, 0, 180, 400)
        if min(math.dist(p, q) for p in pin[::4] for q in po) >= t - 1e-3:
            return b
        b += .05


def box(x0, x1, y0, y1, z0, z1):
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN))


def _sink(x, y, zt, d, dk):
    depth = (dk - d) / 2
    t = Pos(x, y, (zt - 1) / 2) * Cylinder(d / 2, zt + 1)
    t += Pos(x, y, zt - depth / 2) * Cone(d / 2, dk / 2, depth)
    t += Pos(x, y, zt + .25) * Cylinder(dk / 2, .5)
    return t


def csk(x, y, zt):
    """Schnittwerkzeug Schraubenloch: Durchgang Ø4.3 + 90°-Senkung Ø8.5 bis zur Bodenoberfläche zt."""
    return _sink(x, y, zt, screw_d, csk_d)


def nail(x, y, zt):
    """Schnittwerkzeug Nagelloch Ø1.8 + kleine Senkung Ø3.2."""
    return _sink(x, y, zt, nail_d, nail_csk_d)


def vol(a, b):
    """Volumen der Überschneidung (0 wenn keine)."""
    r = a & b
    return 0.0 if r is None else r.volume


def extent(shapes):
    """(xmin, ymin), (xmax, ymax) über die vernetzten Punkte (Fallback Hüllquader)."""
    pts = []
    for s in shapes:
        try:
            pts += s.tessellate(0.05, 0.3)[0]
        except AttributeError:   # Fläche lässt sich nicht vernetzen -> Hüllquader
            bb = s.bounding_box()
            pts += [bb.min, bb.max]
    return (min(q.X for q in pts), min(q.Y for q in pts)), (max(q.X for q in pts), max(q.Y for q in pts))
