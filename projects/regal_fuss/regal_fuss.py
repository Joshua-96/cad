"""Regal aus zwei Verstärker-Füßen (Sanduhr-Profil wie "Verstärker Fuß.step").

Aufbau (pro Ecke):  Boden -> Fuß 10 cm (Zapfen oben) -> Brett (gebohrt) -> Fuß 20 cm (Buchsen unten)
Die Zapfen des unteren Fußes gehen durch die Bohrungen im Brett und stecken in den
Buchsen des oberen Fußes. Oben bleibt das Ø3.5-Schraubloch des Originals.

Bohrschablone (50x50) auf die Brettstelle legen und mit Ø10 bohren.
Koordinaten = Druckorientierung (Fase/Boden auf dem Bett). All dimensions in mm.
"""
import os

from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    Cylinder,
    Polyline,
    Pos,
    Rot,
    Spline,
    chamfer,
    export_step,
    export_stl,
    extrude,
    fillet,
    make_face,
)

from preview import preview, report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")

# --- Parameters ---------------------------------------------------------
h_lower = 100           # Fuß unter dem Brett
h_upper = 200           # Fuß auf dem Brett
end_hw = 25.0           # halbe Kantenlänge an den Enden (50x50)
waist_hw = 17.5         # halbe Kantenlänge in der Mitte (35x35)
# Normiertes Profil aus dem Original: f(d), d = Abstand zur Mitte / halbe Höhe (Schritt 0.05)
profile = [0.0, 0.0035, 0.0141, 0.0316, 0.0555, 0.0855, 0.1212, 0.1621, 0.208, 0.2583, 0.3128,
           0.3709, 0.4324, 0.4969, 0.564, 0.6333, 0.7045, 0.7771, 0.8509, 0.9254, 1.0]
foot_hw = 21.42         # Fase unten: halbe Kantenlänge auf dem Boden
corner_r = 3.5          # Kantenrundung senkrecht (wie Original)
foot_slope = 0.79       # Fase: mm nach außen pro mm Höhe (wie Original)
screw_d, screw_depth = 3.5, 25

board_t = 12            # Brettdicke
n_pegs = 4              # 4 = alle Ecken, 2 = diagonal
peg_pitch = 24          # Zapfen-Raster (Mitte-Mitte)
drill_d = 10            # Bohrer fürs Brett
peg_d = 9.6             # Zapfen (0.2 Spiel pro Seite im Brett)
peg_in = 12             # so weit steckt der Zapfen im oberen Fuß
peg_tip = 1.0           # Fase an der Zapfenspitze
sock_d = 10.2           # Buchse (gedruckte Löcher fallen etwas kleiner aus)
sock_depth = peg_in + 1

tmpl_t = 10             # Bohrschablone: Dicke = Führungslänge
tmpl_hole = 10.3


def xz(x, z):
    return (x, 0, z)


def hourglass(height):
    """Quadratische Sanduhr: Schnitt zweier extrudierter Seitenprofile -> scharfe Kanten wie das Original."""
    n = len(profile) - 1
    pts = [xz(waist_hw + (end_hw - waist_hw) * profile[abs(i)], height / 2 * (1 + i / n)) for i in range(-n, n + 1)]
    with BuildLine() as ln:
        Spline(*pts)
        Polyline(pts[-1], xz(-end_hw, height))
        Spline(*[xz(-x, z) for x, _, z in reversed(pts)])
        Polyline(xz(-end_hw, 0), pts[0])
    side = extrude(make_face(ln.edges()), amount=end_hw + 5, both=True)
    # Fase unten, ebenfalls als Schnitt zweier Trapez-Prismen
    top = foot_hw + foot_slope * height
    fase = extrude(make_face(Polyline(xz(-foot_hw, 0), xz(foot_hw, 0), xz(top, height), xz(-top, height),
                                      close=True).edges()), amount=end_hw + 5, both=True)
    body = side & (Rot(0, 0, 90) * side) & fase & (Rot(0, 0, 90) * fase)
    return fillet(body.edges().filter_by(lambda e: e.bounding_box().size.Z > 1), corner_r)


def peg_locs():
    p = peg_pitch / 2
    locs = [(p, p), (-p, -p), (p, -p), (-p, p)]
    return locs[:n_pegs]


# --- Unterer Fuß: Zapfen oben -------------------------------------------
lower = hourglass(h_lower)
peg_len = board_t + peg_in
peg = Cylinder(peg_d / 2, peg_len, align=(Align.CENTER, Align.CENTER, Align.MIN))
peg = chamfer(peg.edges().sort_by(Axis.Z)[-1], peg_tip)
for x, y in peg_locs():
    lower += Pos(x, y, h_lower) * peg

# --- Oberer Fuß: Buchsen unten, Schraubloch oben ------------------------
upper = hourglass(h_upper)
sock = Cylinder(sock_d / 2, sock_depth, align=(Align.CENTER, Align.CENTER, Align.MIN))
for x, y in peg_locs():
    upper -= Pos(x, y, 0) * sock
upper -= Pos(0, 0, h_upper - screw_depth) * Cylinder(screw_d / 2, screw_depth + 1,
                                                     align=(Align.CENTER, Align.CENTER, Align.MIN))

# --- Bohrschablone ------------------------------------------------------
tmpl = Box(2 * end_hw, 2 * end_hw, tmpl_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
for x, y in peg_locs():
    tmpl -= Pos(x, y, 0) * Cylinder(tmpl_hole / 2, tmpl_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
# Kerben in Kantenmitte zum Anreißen von Mittellinien
for a in (0, 90, 180, 270):
    tmpl -= Rot(0, 0, a) * Pos(end_hw, 0, 0) * Rot(0, 0, 45) * Box(3, 3, 3 * tmpl_t)

# --- Output -------------------------------------------------------------
parts = {"10cm": lower, "20cm": upper, "bohrschablone": tmpl}
board = Pos(0, 0, h_lower) * Box(160, 120, board_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
board -= [Pos(x, y, h_lower) * Cylinder(drill_d / 2, board_t, align=(Align.CENTER, Align.CENTER, Align.MIN))
          for x, y in peg_locs()]
assembly = [lower, board, Pos(0, 0, h_lower + board_t) * upper]

preview([("Fuß 10 cm", assembly[0]), ("Brett", assembly[1], "#c8a27a", 0.4), ("Fuß 20 cm", assembly[2])],
        f"{NAME}_montage")
os.makedirs(EXPORTS, exist_ok=True)
for key, p in parts.items():
    print(key)
    report(p)
    preview(p, f"{NAME}_{key}")
    export_step(p, f"{EXPORTS}/{NAME}_{key}.step")
    export_stl(p, f"{EXPORTS}/{NAME}_{key}.stl")
