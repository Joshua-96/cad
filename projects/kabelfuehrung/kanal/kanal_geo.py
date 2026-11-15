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


S45 = math.sqrt(.5)


def lid_chain(lo, z0, top, f2, n=12):
    """Außen-/Innenkontur Deckel oben (rechts -> links): senkrecht bei y=lo bis z0, Kreisbogen bis zur 45°-Tangente,
    45°-Fase bis zur flachen Bahn (Halbbreite f2) auf Höhe top, gespiegelt zurück. Kopfüber gedruckt (Bahn aufs Bett)
    hängt nichts mehr als 45° über. Bogenradius ergibt sich aus Höhe und Breite (0 = reine Fase)."""
    hz, vt = lo - f2, top - z0
    r = max(0.0, (vt - hz) / (2 * S45 - 1))
    cy = lo - r
    arc = [(cy + r * math.cos(math.radians(45 * i / n)), z0 + r * math.sin(math.radians(45 * i / n)))
           for i in range(n + 1)]
    right = arc + [(f2, top)]
    return right + [(-y, z) for y, z in reversed(right)], r


def inside(pt, poly):
    """Punkt im Polygon (Strahlverfahren)."""
    x, y = pt
    c = False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            c = not c
    return c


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
