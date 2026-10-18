"""Holzrahmen mit LED-Streifen für die Relief-Weltkarte. Alle Maße in mm, z = Tiefe ab Rahmenrückseite.

Aufbau (Kastenrahmen, nur Baumarkt-Leisten, keine Druckteile):
  Rückwand      3 mm MDF/HDF in Rahmen-Außenmaß, z 0..3. Die Karte ist vorne aufgeklebt. Die Platte wird hinten
                auf die Seitenleisten geleimt und geschraubt (Senkkopf 4 x 20 mittig in die 20 mm breite Rückkante)
                und macht den Kasten steif und rechtwinklig.
  Seitenleiste  Kiefer 20 x 60 hochkant, z 3..63, Ecken auf Gehrung.
  Blende        Kiefer 10 x 40 vorne flach aufgeleimt, z 63..73, außen bündig, ragt 20 mm nach innen
                und verdeckt den LED-Streifen. Ecken auf Gehrung.
  LED           COB-Streifen (<= 8 mm, ca. 5 W/m) nur oben, innen auf die Seitenleiste geklebt, knapp hinter der Blende.
                Er leuchtet flach über das Relief (Streiflicht). Das Kabel geht durch eine Bohrung oben rechts.
  Aufhängen     2 Zackenaufhänger hinten oben auf der Platte, genagelt in die obere Seitenleiste.
"""
import math
import os

import ezdxf
from build123d import Align, Box, Cone, Cylinder, Polygon, Pos, Rectangle, Rot, export_step, extrude
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
HERE = os.path.dirname(os.path.abspath(__file__))
EXPORTS = os.path.join(HERE, "exports")

MAP_W, MAP_H = 1200.0, 482.1   # Kartenumriss, wird aus exports/rueckwand.dxf gelesen, falls vorhanden
MAP_RELIEF = 15.0              # max. Aufbauhöhe der Karte über der Platte (world_map.py: BASE 3 + RELIEF 12)
VIS_MARGIN = 18.0              # sichtbarer Plattenrand zwischen Blenden-Innenkante und Karte (mindestens)
ROUND_TO = 10.0                # Außenmaß auf 10 mm aufrunden
MDF_T = 3.0
WALL_T, WALL_D = 20.0, 60.0    # Seitenleiste
BL_W, BL_T = 40.0, 10.0        # Blende
LED_W, LED_T, LED_LEN = 8.0, 2.0, 1250.0   # Streifen (max. Breite) inkl. Klebeband; Länge im Raster 50 mm
LED_GAP = 1.0                  # Luft zwischen Streifen und Blende
LED_W_PER_M = 5.0              # sparsamer COB-Streifen, Akzentlicht
CABLE_D, CABLE_U = 8.0, 30.0   # Kabelbohrung, Mitte ab Außenkante oben und rechts (DC-Buchse kommt hinten dran)
SCREW_D, SCREW_HEAD, SCREW_L = 4.0, 8.0, 20.0
SCREW_END, SCREW_GAP = 50.0, 250.0   # erste Schraube ab Außenecke, max. Abstand
STOCK_LEN, KERF = 2400.0, 3.0

dxf_path = os.path.join(EXPORTS, "rueckwand.dxf")
outline = None
if os.path.exists(dxf_path):
    pts = [(float(x), float(y)) for x, y in next(iter(ezdxf.readfile(dxf_path).modelspace())).get_points("xy")]
    xs, ys = zip(*pts)
    MAP_W, MAP_H = max(xs) - min(xs), max(ys) - min(ys)
    outline = [(x - min(xs) - MAP_W / 2, y - min(ys) - MAP_H / 2) for x, y in pts]

W = math.ceil((MAP_W + 2 * (BL_W + VIS_MARGIN)) / ROUND_TO) * ROUND_TO
H = math.ceil((MAP_H + 2 * (BL_W + VIS_MARGIN)) / ROUND_TO) * ROUND_TO
DEPTH = MDF_T + WALL_D + BL_T
LED_Z = MDF_T + WALL_D - LED_GAP - LED_W        # Unterkante (hinten) des Streifens

# Seiten: Name, Länge außen, Platzierung (lokal: Außenkante y=0, innen +y, Leiste entlang x)
SIDES = [("unten", W, Pos(0, -H / 2, 0)), ("oben", W, Pos(0, H / 2, 0) * Rot(0, 0, 180)),
         ("rechts", H, Pos(W / 2, 0, 0) * Rot(0, 0, 90)), ("links", H, Pos(-W / 2, 0, 0) * Rot(0, 0, -90))]


def leiste(width, z0, z1, length):
    """Leiste mit 45°-Gehrung an beiden Enden, Außenkante (Länge außen) bei y=0."""
    trap = Polygon((-length / 2, 0), (length / 2, 0), (length / 2 - width, width), (-length / 2 + width, width),
                   align=None)
    return Pos(0, 0, z0) * extrude(trap, amount=z1 - z0)


def screw():
    """Senkkopf-Holzschraube, Kopf bündig bei z=0, Schaft nach +z."""
    head = (SCREW_HEAD - SCREW_D) / 2
    s = Cone(SCREW_HEAD / 2, SCREW_D / 2, head, align=(Align.CENTER, Align.CENTER, Align.MIN))
    s += Pos(0, 0, head) * Cylinder(SCREW_D / 2, SCREW_L - head - 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return s + Pos(0, 0, SCREW_L - 2) * Cone(SCREW_D / 2, 0.3, 2, align=(Align.CENTER, Align.CENTER, Align.MIN))


plate = Box(W, H, MDF_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
cable_hole = Cylinder(CABLE_D / 2, MDF_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
plate -= Pos(W / 2 - CABLE_U, H / 2 - CABLE_U, 0) * cable_hole
map_face = Polygon(*outline, align=None) if outline else Rectangle(MAP_W, MAP_H)
map_ocean = Pos(0, 0, MDF_T) * extrude(map_face, amount=1.6)
map_relief = Pos(0, 0, MDF_T) * extrude(map_face, amount=MAP_RELIEF)   # Hüllkörper der Kartenhöhe

walls, blenden, screws, screw_x = {}, {}, [], {}
for side, length, loc in SIDES:
    walls[side] = loc * leiste(WALL_T, MDF_T, MDF_T + WALL_D, length)
    blenden[side] = loc * leiste(BL_W, MDF_T + WALL_D, DEPTH, length)
    n = math.ceil((length - 2 * SCREW_END) / SCREW_GAP)
    screw_x[side] = [-length / 2 + SCREW_END + i * (length - 2 * SCREW_END) / n for i in range(n + 1)]
    screws += [(side, loc * Pos(x, WALL_T / 2, 0) * screw()) for x in screw_x[side]]
led = SIDES[1][2] * Pos(0, WALL_T, LED_Z) * Box(LED_LEN, LED_T, LED_W, align=(Align.CENTER, Align.MIN, Align.MIN))
# Zackenaufhänger (55 x 9 x 3 mm) über der oberen Leiste, mittig zwischen zwei Schrauben bei etwa +-W/4
mids = [(a + b) / 2 for a, b in zip(screw_x["oben"], screw_x["oben"][1:])]
hang_x = min((m for m in mids if m > 0), key=lambda m: abs(m - W / 4))
hangers = [Pos(x, H / 2 - 10, -3) * Box(55, 9, 3, align=(Align.CENTER, Align.CENTER, Align.MIN))
           for x in (-hang_x, hang_x)]

# --- Prüfungen ---------------------------------------------------------------------------------
assert (W - MAP_W) / 2 >= BL_W + VIS_MARGIN and (H - MAP_H) / 2 >= BL_W + VIS_MARGIN, "Karte unter der Blende"
assert MDF_T + MAP_RELIEF < LED_Z, "Relief reicht bis zum LED-Streifen"
assert LED_LEN <= W - 2 * WALL_T - 2 * LED_T, "LED-Streifen zu lang für die obere Leiste"
for name, obj in [("Blende " + s, b) for s, b in blenden.items()] + [("LED", led)]:
    assert (map_relief & obj).volume < 1e-3, f"Relief stößt an {name}"
for side, sc in screws:
    outside = (sc - plate - walls[side]).volume     # ganz in Platte + eigener Leiste: nicht vorne raus, nicht daneben
    assert outside < 1e-3, f"Schraube {side} tritt aus der Leiste aus ({outside:.2f} mm^3)"

# --- Ausgabe -----------------------------------------------------------------------------------
print(f"Karte {MAP_W:.1f} x {MAP_H:.1f} mm, Relief bis z={MDF_T + MAP_RELIEF:g}, LED z={LED_Z:g}..{LED_Z + LED_W:g}")
print(f"Rahmen außen = Rückwand {W:.0f} x {H:.0f} mm, Tiefe {DEPTH:g} mm, Lichte {W - 2 * BL_W:.0f} x "
      f"{H - 2 * BL_W:.0f} mm, sichtbarer Rand {(W - MAP_W) / 2 - BL_W:.1f} / {(H - MAP_H) / 2 - BL_W:.1f} mm")
print("\nZuschnittliste (Gehrung 45°, Maß außen / innen):")
print(f"  Rückwand 3 mm MDF/HDF   1x {W:.0f} x {H:.0f}, Bohrung Ø{CABLE_D:g} oben rechts ({CABLE_U:g} / {CABLE_U:g})")
for name, width, thick in (("Seitenleiste 20 x 60", WALL_T, WALL_D), ("Blende 10 x 40", BL_W, BL_T)):
    print(f"  {name:22s}  2x {W:.0f} / {W - 2 * width:.0f}   2x {H:.0f} / {H - 2 * width:.0f}")
print(f"  je Profil 2 Leisten à {STOCK_LEN:.0f} (lang + kurz = {W + H + 2 * KERF:.0f} mm)")
print(f"  LED-Streifen 1x {LED_LEN:.0f} mm (oben), ca. {LED_LEN / 1000 * LED_W_PER_M:.1f} W bei {LED_W_PER_M:g} W/m")
print(f"Schrauben 4 x {SCREW_L:g}: {len(screws)} Stück (" + ", ".join(f"{s} {len(x)}" for s, x in screw_x.items())
      + f", Abstand max. {max((b - a) for x in screw_x.values() for a, b in zip(x, x[1:])):.0f} mm)")
print(f"Zackenaufhänger bei x = ±{hang_x:.0f} mm")

frame = None
for s in list(walls.values()) + list(blenden.values()):
    frame = s if frame is None else frame + s
report(frame)

objs = ([plate, map_ocean, map_relief, led] + hangers + list(walls.values()) + list(blenden.values())
        + [sc for _, sc in screws])
names = (["Rückwand", "Karte (Mock)", "Relief-Hülle 15 mm", "LED oben", "Zackenaufhänger 1", "Zackenaufhänger 2"]
         + [f"Seitenleiste {s}" for s in walls] + [f"Blende {s}" for s in blenden]
         + [f"Schraube {s} {i + 1}" for i, (s, _) in enumerate(screws)])
cols = ["#a8875e", "#1e4a73", "#5e8c4a", "#ffe066", "#8a8a8a", "#8a8a8a"] + ["#d9b382"] * 4 + ["#c99d66"] * 4
cols += ["#c0c0c0"] * len(screws)
alphas = [1, 1, 0.25, 1, 1, 1] + [1] * (8 + len(screws))
show(*objs, names=names, colors=cols, alphas=alphas, name=NAME)

# Detail: Ecke oben rechts (Kabelbohrung, LED-Ende, Gehrung), in den Ursprung verschoben
D = 170.0
cut = Pos(W / 2 - D, H / 2 - D, -20) * Box(D, D, DEPTH + 40, align=(Align.MIN, Align.MIN, Align.MIN))
det = [(o & cut, n, c, a) for o, n, c, a in zip(objs, names, cols, alphas)]
det = [(Pos(-(W - D) / 2, -(H - D) / 2, 0) * d[0],) + d[1:] for d in det if d[0].volume > 1e-3]
show(*[d[0] for d in det], names=[d[1] for d in det], colors=[d[2] for d in det], alphas=[d[3] for d in det],
     name=f"{NAME}_ecke")

os.makedirs(EXPORTS, exist_ok=True)
export_step(frame + plate, os.path.join(EXPORTS, f"{NAME}.step"))
