"""Holzrahmen mit LED-Streifen für die Relief-Weltkarte. Alle Maße in mm.

Aufbau (Schnitt durch eine Leiste, von außen nach innen, z = Tiefe ab Rahmenrückseite):
  Seitenleiste  Kiefer 20 x 60   (Rechteckleiste aus dem Baumarkt), steht hochkant, z 0..60
  Blende        Kiefer 10 x 40   liegt vorne flach auf der Seitenleiste und steht 20 mm nach innen über
  Dreikantleiste 19 x 19         innen unter der Blende; ihre 45°-Fläche trägt den LED-Streifen, der schräg nach
                                 hinten-innen auf die Karte leuchtet und von vorne hinter der Blende verschwindet
  Anschlagleiste 10 x 10         innen, vor der MDF-Platte: bildet mit der Seitenleiste den Falz für die Rückwand;
                                 liegt um MDF_T vor der Rahmenrückseite, so schließt die Platte hinten bündig ab
Die vier Bauteile werden je Seite zu einem Profil verleimt und gemeinsam auf Gehrung gekappt.

Die rechteckige MDF-Platte (Karte zentriert, umlaufender Rand) wird von hinten in den Falz gelegt und von
gedruckten Teilen gehalten, die auf der Rückkante der Seitenleisten verschraubt sind (Senkkopf-Holzschrauben 4 mm):
  4 Eckwinkel (verstärken auch die Gehrung), Drehriegel (zum Öffnen drehen, Anzahl aus MAX_GAP), 2 Aufhänger mit
  Schlüsselloch, 1 Kabelhalter (Zugentlastung). Kabel: Bohrung durch die MDF-Platte in der Ecke unten rechts.

Rückwand: exports/rueckwand.dxf (world_map_3mf.py) ist der Kartenumriss (McBryde-Thomas, 1200 x 482,1 mm);
die MDF-Platte ist das umschließende Rechteck plus Rand. Sie ist 3 mm MDF/HDF und trägt nicht: das Gewicht wirkt
beim Aufhängen in der Plattenebene, die aufgeklebten Kartenteile versteifen sie. Damit die dünne Platte rundum am
Anschlag anliegt, sitzen die Halteteile höchstens MAX_GAP auseinander.
"""
import math
import os

import ezdxf
from build123d import (Align, Box, Cone, Cylinder, Plane, Polygon, Pos, Rectangle, Rot, SlotCenterToCenter,
                       export_step, export_stl, extrude)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
HERE = os.path.dirname(os.path.abspath(__file__))
EXPORTS = os.path.join(HERE, "exports")

# --- Karte (aus world_map.py / rueckwand.dxf) -------------------------------------------------
MAP_W, MAP_H = 1200.0, 482.1   # Umriss-Bounding-Box, wird aus rueckwand.dxf gelesen, falls vorhanden
MAP_RELIEF = 3.0 + 12.0        # BASE + RELIEF in world_map.py (gedruckt real max. 11,7 mm)
OCEAN_T = 1.6                  # Ozeanplatten

# --- Rückwand (MDF) ----------------------------------------------------------------------------
MDF_T = 3.0                    # vom Nutzer festgelegt, MDF/HDF 3 mm, nicht tragend
VIS_MARGIN = 15.0              # sichtbarer MDF-Rand zwischen Karte und Blenden-Innenkante (mindestens)
AIR = 1.0                      # Luft zwischen MDF-Kante und Seitenleiste, je Seite
ROUND_TO = 5.0                 # MDF-Zuschnitt auf 5 mm aufrunden

# --- Rahmenprofil (Baumarkt-Leisten, Kiefer) ----------------------------------------------------
WALL_T, WALL_D = 20.0, 60.0    # Seitenleiste: Dicke (quer) x Tiefe
BL_W, BL_T = 40.0, 10.0        # Blende: Breite (liegt außen bündig) x Dicke
DK = 19.0                      # Dreikantleiste, Kathete
AN_W, AN_H = 10.0, 10.0        # Anschlagleiste: Breite (nach innen) x Höhe (in Tiefe)
STOCK_LEN = 2400.0             # Lieferlänge der Leisten
KERF = 3.0                     # Sägeschnitt

# --- LED ---------------------------------------------------------------------------------------
LED_W, LED_T = 10.0, 2.0       # Streifenbreite / -dicke (COB 10 mm)
LED_W_PER_M = 10.0             # typ. Leistung COB 24 V

# --- Gedruckte Teile (PETG) und Schrauben ------------------------------------------------------
PLATE_T = 5.0                  # alle Halteteile gleich dick -> Rahmen liegt gerade an der Wand
OVER = 12.0                    # so weit greifen die Halteteile über die MDF-Kante (Seitenleiste 20 + Luft 1 + 11)
LEG = 80.0                     # Schenkellänge Eckwinkel (ab Außenecke)
CORNER_SCREWS = (35.0, 65.0)   # Schraubenabstand von der Außenecke, je Schenkel
RIEGEL_W, RIEGEL_REACH = 16.0, 22.0   # Drehriegel: Breite, Reichweite ab Drehpunkt
HANG_LEN = 48.0                # Aufhänger: Länge entlang der Leiste
KEY_HEAD_D, KEY_SLOT_W = 10.0, 5.0    # Schlüsselloch: Kopfloch / Schlitz (Wandschraube 4-4,5 mm, Kopf <= 9 mm)
KEY_U = (12.0, 24.0)           # Schlitzende oben / Kopfloch (ab Außenkante der oberen Leiste)
KEY_POCKET = 3.0               # Tasche für den Schraubenkopf auf der Rahmenseite
HANG_X = 0.25                  # Aufhänger bei +-HANG_X * Rahmenbreite
# Halteteile höchstens MAX_GAP auseinander (Mitte zu Mitte, Eckwinkel: Schenkelende), damit die 3-mm-Platte rundum
# am Anschlag anliegt
MAX_GAP = 300.0
CABLE_D = 8.0                  # Kabelbohrung in der MDF-Platte
CABLE_INSET = 16.0             # ... Abstand von den Innenflächen der Seitenleisten (Ecke unten rechts)
CLIP_LEN, CLIP_CH_W, CLIP_CH_D = 30.0, 6.0, 3.0   # Kabelhalter: Länge, Kanal Breite x Tiefe
CLIP_POS = 100.0               # Kabelhalter-Mitte ab rechter Außenkante
BED = 256.0

SCREW_D, SCREW_HEAD = 4.0, 8.0          # Senkkopf-Holzschraube 4 mm, 90°
HOLE_D = 4.5                            # Durchgangsloch im Druckteil
SCREW_LONG, SCREW_SHORT = 40, 20        # Vorrat: 4 x 40 (Teilgewinde) und 4 x 20
MIN_REST = 3.0                          # so viel Holz bleibt mindestens vor der Spitze

# --- abgeleitete Maße --------------------------------------------------------------------------
dxf_path = os.path.join(EXPORTS, "rueckwand.dxf")
outline = None
if os.path.exists(dxf_path):
    ent = next(iter(ezdxf.readfile(dxf_path).modelspace()))
    outline = [(float(x), float(y)) for x, y in ent.get_points("xy")]
    xs, ys = zip(*outline)
    MAP_W, MAP_H = max(xs) - min(xs), max(ys) - min(ys)
    outline = [(x - min(xs) - MAP_W / 2, y - min(ys) - MAP_H / 2) for x, y in outline]

RAND_MIN = AIR + (BL_W - WALL_T) + VIS_MARGIN          # MDF-Kante bis Karte
MDF_W = math.ceil((MAP_W + 2 * RAND_MIN) / ROUND_TO) * ROUND_TO
MDF_H = math.ceil((MAP_H + 2 * RAND_MIN) / ROUND_TO) * ROUND_TO
W_OUT = MDF_W + 2 * (AIR + WALL_T)
H_OUT = MDF_H + 2 * (AIR + WALL_T)
DEPTH = WALL_D + BL_T
U_MDF = WALL_T + AIR                                    # MDF-Kante, gemessen ab Rahmen-Außenkante

assert AN_H + MDF_T < WALL_D - DK, "Anschlag stößt an die Dreikantleiste"
assert DK <= BL_W - WALL_T, "Dreikantleiste steht unter der Blende hervor"
assert MDF_T + MAP_RELIEF < WALL_D - DK, "Relief reicht bis an die LED-Leiste"


# --- Leisten -------------------------------------------------------------------------------------
def mitred(pts, length):
    """Prisma aus dem Profil pts [(u, z)] (u ab Außenkante nach innen) entlang x, an beiden Enden 45° gekappt.
    Lokal: Außenkante bei y=0, innen +y."""
    bar = extrude(Plane.YZ * Polygon(*pts, align=None), amount=length / 2 + 1, both=True)
    big = 200.0
    trap = Polygon((-length / 2, 0), (length / 2, 0), (length / 2 - big, big), (-length / 2 + big, big), align=None)
    return bar & (Pos(0, 0, -50) * extrude(trap, amount=DEPTH + 100))


PROFILE = {
    "Seitenleiste": [(0, 0), (WALL_T, 0), (WALL_T, WALL_D), (0, WALL_D)],
    "Blende": [(0, WALL_D), (BL_W, WALL_D), (BL_W, DEPTH), (0, DEPTH)],
    "Dreikantleiste": [(WALL_T, WALL_D - DK), (WALL_T + DK, WALL_D), (WALL_T, WALL_D)],
    "Anschlagleiste": [(WALL_T, MDF_T), (WALL_T + AN_W, MDF_T), (WALL_T + AN_W, MDF_T + AN_H),
                       (WALL_T, MDF_T + AN_H)],
}
U_RANGE = {k: (min(p[0] for p in v), max(p[0] for p in v)) for k, v in PROFILE.items()}

# LED-Streifen auf der 45°-Fläche, Mitte der Fläche, Rückseite 0,05 mm vor dem Holz
_m = (WALL_T + DK / 2, WALL_D - DK / 2)
_d = (1 / math.sqrt(2), 1 / math.sqrt(2))       # entlang der Schräge
_n = (1 / math.sqrt(2), -1 / math.sqrt(2))      # Leuchtrichtung: nach innen und hinten
LED_PTS = [(_m[0] + s * _d[0] + t * _n[0], _m[1] + s * _d[1] + t * _n[1])
           for s, t in ((-LED_W / 2, 0.05), (LED_W / 2, 0.05), (LED_W / 2, 0.05 + LED_T), (-LED_W / 2, 0.05 + LED_T))]
U_LED = _m[0] + _n[0] * (0.05 + LED_T / 2)

# Seiten: (Name, Länge außen, Platzierung lokal -> Welt)
SIDES = [("unten", W_OUT, Pos(0, -H_OUT / 2, 0)),
         ("oben", W_OUT, Pos(0, H_OUT / 2, 0) * Rot(0, 0, 180)),
         ("rechts", H_OUT, Pos(W_OUT / 2, 0, 0) * Rot(0, 0, 90)),
         ("links", H_OUT, Pos(-W_OUT / 2, 0, 0) * Rot(0, 0, -90))]
SIDE_LOC = {n: loc for n, _, loc in SIDES}

wood = {}           # (Seite, Bauteil) -> Solid in Weltkoordinaten
leds = {}
for side, length, loc in SIDES:
    for comp, pts in PROFILE.items():
        wood[side, comp] = loc * mitred(pts, length)
    leds[side] = loc * mitred(LED_PTS, length)
walls = {side: wood[side, "Seitenleiste"] for side, _, _ in SIDES}

# --- Rückwand und Karten-Mock -----------------------------------------------------------------------
cable_xy = (W_OUT / 2 - U_MDF - CABLE_INSET, -H_OUT / 2 + U_MDF + CABLE_INSET)
mdf = Box(MDF_W, MDF_H, MDF_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
mdf -= Pos(*cable_xy, 0) * Cylinder(CABLE_D / 2, MDF_T, align=(Align.CENTER, Align.CENTER, Align.MIN))

map_face = Polygon(*outline, align=None) if outline else Rectangle(MAP_W, MAP_H)
map_ocean = Pos(0, 0, MDF_T) * extrude(map_face, amount=OCEAN_T)
map_relief = Pos(0, 0, MDF_T) * extrude(map_face, amount=MAP_RELIEF)   # Hüllkörper maximale Aufbauhöhe


# --- Gedruckte Teile (lokal: Außenkante y=0, innen +y, Rahmenrückseite z=0, Teil in z -PLATE_T..0) -------------
def countersink(x, y):
    """Loch + 90°-Senkung von der Rückseite (z = -PLATE_T)."""
    cs = (SCREW_HEAD + 0.6 - HOLE_D) / 2
    hole = Pos(x, y, -PLATE_T - 1) * Cylinder(HOLE_D / 2, PLATE_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    cone = Pos(x, y, -PLATE_T - 0.01) * Cone(SCREW_HEAD / 2 + 0.3, HOLE_D / 2, cs + 0.01,
                                             align=(Align.CENTER, Align.CENTER, Align.MIN))
    return hole + cone


PW = U_MDF + OVER - 1          # Plattenbreite ab Außenkante (= 32)
SCREW_U = WALL_T / 2           # Schrauben mittig in der Seitenleisten-Rückkante


def eckwinkel():
    """L-Platte, Außenecke im Ursprung, Schenkel entlang +x und +y."""
    p = Box(LEG, PW, PLATE_T, align=(Align.MIN, Align.MIN, Align.MAX))
    p += Box(PW, LEG, PLATE_T, align=(Align.MIN, Align.MIN, Align.MAX))
    holes = [(a, SCREW_U) for a in CORNER_SCREWS] + [(SCREW_U, a) for a in CORNER_SCREWS]
    for x, y in holes:
        p -= countersink(x, y)
    return p, holes


def drehriegel():
    """Drehpunkt (Schraube) im Ursprung, Riegel zeigt nach +y (über die MDF-Kante)."""
    s = SlotCenterToCenter(RIEGEL_REACH - RIEGEL_W / 2, RIEGEL_W, rotation=90)
    p = Pos(0, (RIEGEL_REACH - RIEGEL_W / 2) / 2, -PLATE_T) * extrude(s, amount=PLATE_T)
    return p - countersink(0, 0), [(0, 0)]


def aufhaenger():
    """Platte entlang x, u 0..PW; Schlüsselloch: Kopfloch bei KEY_U[1], Schlitz nach außen bis KEY_U[0]."""
    p = Box(HANG_LEN, PW, PLATE_T, align=(Align.CENTER, Align.MIN, Align.MAX))
    u0, u1 = KEY_U
    slot = SlotCenterToCenter(u1 - u0, KEY_SLOT_W, rotation=90)
    p -= Pos(0, (u0 + u1) / 2, -PLATE_T - 1) * extrude(slot, amount=PLATE_T + 2)
    p -= Pos(0, u1, -PLATE_T - 1) * Cylinder(KEY_HEAD_D / 2, PLATE_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
    pocket = SlotCenterToCenter(u1 - u0, KEY_HEAD_D, rotation=90)
    p -= Pos(0, (u0 + u1) / 2, -KEY_POCKET) * extrude(pocket, amount=KEY_POCKET + 1)
    holes = [(-14.0, SCREW_U), (14.0, SCREW_U)]
    for x, y in holes:
        p -= countersink(x, y)
    return p, holes


def kabelhalter():
    """Platte entlang x mit Kabelkanal quer zur Leiste auf der Rahmenseite."""
    p = Box(CLIP_LEN, PW, PLATE_T, align=(Align.CENTER, Align.MIN, Align.MAX))
    channel = Box(CLIP_CH_W, PW + 2, CLIP_CH_D + 1, align=(Align.CENTER, Align.CENTER, Align.MIN))
    p -= Pos(6.0, PW / 2, -CLIP_CH_D) * channel
    p -= countersink(-7.0, SCREW_U)
    return p, [(-7.0, SCREW_U)]


def screw(length):
    """Senkkopf-Holzschraube, Kopfoberseite bei z=0, Schaft nach +z."""
    head_h = (SCREW_HEAD - SCREW_D) / 2
    tip = 2.5
    s = Cone(SCREW_HEAD / 2, SCREW_D / 2, head_h, align=(Align.CENTER, Align.CENTER, Align.MIN))
    s += Pos(0, 0, head_h) * Cylinder(SCREW_D / 2, length - head_h - tip, align=(Align.CENTER, Align.CENTER, Align.MIN))
    s += Pos(0, 0, length - tip) * Cone(SCREW_D / 2, 0.3, tip, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return s


# Platzierung: (Name, Teil, Löcher, Platzierung, Schraubenlänge, Seiten, in die geschraubt wird)
CORNERS = [("unten links", Pos(-W_OUT / 2, -H_OUT / 2, 0), ("unten", "links")),
           ("unten rechts", Pos(W_OUT / 2, -H_OUT / 2, 0) * Rot(0, 0, 90), ("rechts", "unten")),
           ("oben rechts", Pos(W_OUT / 2, H_OUT / 2, 0) * Rot(0, 0, 180), ("oben", "rechts")),
           ("oben links", Pos(-W_OUT / 2, H_OUT / 2, 0) * Rot(0, 0, -90), ("links", "oben"))]
ecke, ecke_holes = eckwinkel()
riegel, riegel_holes = drehriegel()
haenger, haenger_holes = aufhaenger()
kabel, kabel_holes = kabelhalter()

printed = []        # (Name, Teil-Typ, lokales Teil, Platzierung, Löcher lokal, Schraubenlänge)
for n, loc, _ in CORNERS:
    printed.append((f"Eckwinkel {n}", "eckwinkel", ecke, loc, ecke_holes, SCREW_LONG))
HANG_AT = (-W_OUT * HANG_X, W_OUT * HANG_X)       # lokales x auf der oberen Leiste


def riegel_positions(length, fixed):
    """Haltepunkte einer Seite (lokales x): Schenkelenden der Eckwinkel + feste Teile; in jede Lücke > MAX_GAP
    kommen gleichmäßig verteilt Drehriegel. Gibt (Riegel-Positionen, größter Abstand) zurück."""
    pts = sorted([-length / 2 + LEG, length / 2 - LEG] + list(fixed))
    out = []
    for a, b in zip(pts, pts[1:]):
        n = math.ceil((b - a) / MAX_GAP) - 1
        out += [a + (b - a) * (i + 1) / (n + 1) for i in range(n)]
    allp = sorted(pts + out)
    return out, max(b - a for a, b in zip(allp, allp[1:]))


# Der Kabelhalter sitzt 20 mm neben dem Eckwinkel und zählt nicht als eigener Haltepunkt (Riegel bleiben symmetrisch)
riegel_at, riegel_gap = [], {}
for side, length, _ in SIDES:
    pos, riegel_gap[side] = riegel_positions(length, HANG_AT if side == "oben" else ())
    riegel_at += [(side, s) for s in pos]
for side, s in riegel_at:
    printed.append((f"Drehriegel {side} {s:+.0f}", "drehriegel", riegel, SIDE_LOC[side] * Pos(s, SCREW_U, 0),
                    riegel_holes, SCREW_SHORT))
for s in HANG_AT:     # obere Leiste ist um 180° gedreht: lokales x = -Welt-x
    printed.append((f"Aufhänger {s:+.0f}", "aufhaenger", haenger, SIDE_LOC["oben"] * Pos(s, 0, 0),
                    haenger_holes, SCREW_LONG))
printed.append(("Kabelhalter", "kabelhalter", kabel, SIDE_LOC["unten"] * Pos(W_OUT / 2 - CLIP_POS, 0, 0),
                kabel_holes, SCREW_SHORT))

# --- Prüfungen ------------------------------------------------------------------------------------
frame_all = [s for s in wood.values()]
for (a, sa), (b, sb) in [(x, y) for i, x in enumerate(wood.items()) for y in list(wood.items())[i + 1:]]:
    v = (sa & sb).volume
    assert v < 1e-3, f"Holzteile {a} / {b} überschneiden sich: {v:.2f} mm^3"
for n, obj in (("MDF", mdf), ("Karte (Relief-Hülle)", map_relief)):
    for k, s in wood.items():
        assert (obj & s).volume < 1e-3, f"{n} stößt an {k}"
for side in walls:
    assert abs(walls[side].bounding_box().min.Z) < 1e-6, f"Seitenleiste {side} nicht bei z=0"
    an = wood[side, "Anschlagleiste"].bounding_box().min.Z
    assert abs(an - MDF_T) < 1e-6, f"Anschlag {side} bei z={an:.2f}, Platte nicht bündig/anliegend"
assert abs(mdf.bounding_box().min.Z) < 1e-6, "MDF-Rückseite nicht bündig mit der Rahmenrückseite"
assert max(riegel_gap.values()) <= MAX_GAP, f"Haltepunkte zu weit auseinander: {riegel_gap}"
for side, led in leds.items():
    for k, s in wood.items():
        assert (led & s).volume < 1e-3, f"LED {side} steckt in {k}"
    assert (led & map_relief).volume < 1e-3, f"LED {side} im Relief"

placed, screws, screw_info = [], [], []
for name, kind, part, loc, holes, slen in printed:
    world = loc * part
    placed.append((name, kind, world))
    for k, s in wood.items():
        assert (world & s).volume < 1e-3, f"{name} stößt an {k}"
    assert (world & mdf).volume < 1e-3, f"{name} stößt an die MDF-Platte"
    assert abs(world.bounding_box().max.Z) < 1e-6, f"{name} liegt nicht flach auf der Rahmenrückseite"
    assert ((Pos(0, 0, 0.5) * world) & mdf).volume > 1.0, f"{name} greift nicht über die MDF-Platte"
    for x, y in holes:
        sc = loc * Pos(x, y, -PLATE_T) * screw(slen)
        assert (sc & world).volume < 1e-3, f"Schraube in {name} klemmt im Loch"
        hit = [k for k, s in wood.items() if (sc & s).volume > 1e-3]
        assert len(hit) == 1 and hit[0][1] == "Seitenleiste", f"Schraube in {name} trifft {hit}"
        wall = wood[hit[0]]
        in_wood = sc & Box(4 * W_OUT, 4 * H_OUT, DEPTH * 2, align=(Align.CENTER, Align.CENTER, Align.MIN))  # z > 0
        outside = (in_wood - wall).volume
        assert outside < 1e-3, f"Schraube in {name} tritt aus der Seitenleiste aus ({outside:.2f} mm^3)"
        tip_z = sc.bounding_box().max.Z
        rest = DEPTH - tip_z
        assert rest >= MIN_REST, f"Schraube in {name} kommt vorne durch (Rest {rest:.1f} mm)"
        assert (sc & mdf).volume < 1e-3, f"Schraube in {name} trifft die MDF-Platte"
        screws.append(sc)
        screw_info.append((name, slen, tip_z, rest))

for _, kind, part, *_ in printed:
    bb = part.bounding_box()
    assert max(bb.size.X, bb.size.Y) <= BED - 10, f"{kind} passt nicht aufs Bett"

# --- Ausgabe ----------------------------------------------------------------------------------------
print(f"Karte (Umriss) {MAP_W:.1f} x {MAP_H:.1f} mm, Aufbau über MDF max. {MAP_RELIEF:g} mm")
print(f"MDF-Rückwand {MDF_W:.0f} x {MDF_H:.0f} x {MDF_T:g} mm, Rand um die Karte "
      f"{(MDF_W - MAP_W) / 2:.1f} / {(MDF_H - MAP_H) / 2:.1f} mm, Kabelbohrung Ø{CABLE_D:g} unten rechts")
print(f"Rahmen außen {W_OUT:.0f} x {H_OUT:.0f} x {DEPTH:g} mm, Lichte (Blende) {W_OUT - 2 * BL_W:.0f} x "
      f"{H_OUT - 2 * BL_W:.0f} mm, Ansichtsbreite {BL_W:g} mm")
print(f"Tiefe: MDF 0..{MDF_T:g} (hinten bündig), Anschlag {MDF_T:g}..{MDF_T + AN_H:g}, "
      f"Relief bis {MDF_T + MAP_RELIEF:g}, Dreikant/LED {WALL_D - DK:g}..{WALL_D:g}, Blende {WALL_D:g}..{DEPTH:g}")
print(f"Drehriegel (lokales x ab Leistenmitte, max. Abstand der Haltepunkte {MAX_GAP:g} mm):")
for side in riegel_gap:
    pos = [s for sd, s in riegel_at if sd == side]
    print(f"  {side:6s} {len(pos)}x bei " + ", ".join(f"{s:+.0f}" for s in pos)
          + f" -> größter Abstand {riegel_gap[side]:.0f} mm")
print("\nZuschnittliste (Gehrung 45°, Länge außen / innen, je 2 Stück):")
stock_need = {}
for comp, pts in PROFILE.items():
    u0, u1 = U_RANGE[comp]
    w = u1 - u0
    h = max(p[1] for p in pts) - min(p[1] for p in pts)
    for side, length in (("lang", W_OUT), ("kurz", H_OUT)):
        print(f"  {comp:15s} {w:4.0f} x {h:3.0f}  {side}: {length - 2 * u0:7.1f} / {length - 2 * u1:7.1f} mm")
    stock_need[comp] = 2 if W_OUT + H_OUT + 2 * KERF <= STOCK_LEN else 4
print("  Leisten à {:.0f} mm: ".format(STOCK_LEN)
      + ", ".join(f"{k} {v} Stück" for k, v in stock_need.items())
      + f" (je Leiste eine lange + eine kurze Seite = {W_OUT + H_OUT + 2 * KERF:.0f} mm)")
led_len = sum(length - 2 * U_LED for _, length, _ in SIDES)
led_w = led_len / 1000 * LED_W_PER_M
print(f"\nLED-Streifen: {led_len / 1000:.2f} m (Mitte der 45°-Fläche), bei {LED_W_PER_M:g} W/m "
      f"{led_w:.0f} W -> Netzteil 24 V >= {math.ceil(led_w * 1.3 / 10) * 10} W")
counts = {}
for _, kind, *_ in printed:
    counts[kind] = counts.get(kind, 0) + 1
print("Druckteile: " + ", ".join(f"{v}x {k}" for k, v in counts.items()))
sc_count = {}
for _, slen, _, _ in screw_info:
    sc_count[slen] = sc_count.get(slen, 0) + 1
print("Schrauben: " + ", ".join(f"{v}x Senkkopf 4 x {k}" for k, v in sorted(sc_count.items())))
for slen in sorted(sc_count):
    r = min(i[3] for i in screw_info if i[1] == slen)
    t = max(i[2] for i in screw_info if i[1] == slen)
    print(f"  4 x {slen}: Spitze bei z={t:.1f} mm (Rahmen-Tiefe {DEPTH:g}), mind. {r:.1f} mm Holz bleiben vorne stehen")

frame = None
for s in frame_all:
    frame = s if frame is None else frame + s
report(frame)
for kind, part in (("eckwinkel", ecke), ("drehriegel", riegel), ("aufhaenger", haenger), ("kabelhalter", kabel)):
    print(kind, end=" ")
    report(part)

colors = {"Seitenleiste": "#d9b382", "Blende": "#c99d66", "Dreikantleiste": "#e3c08f", "Anschlagleiste": "#e3c08f"}
objs, names, cols, alphas = [], [], [], []
objs += [mdf, map_ocean, map_relief]
names += ["MDF-Rückwand", "Karte (Mock)", "Relief-Hülle 15 mm"]
cols += ["#a8875e", "#1e4a73", "#5e8c4a"]
alphas += [1, 1, 0.25]
for (side, comp), s in wood.items():
    objs.append(s)
    names.append(f"{comp} {side}")
    cols.append(colors[comp])
    alphas.append(1)
for side, led in leds.items():
    objs.append(led)
    names.append(f"LED {side}")
    cols.append("#ffe066")
    alphas.append(0.7)
for name, _, world in placed:
    objs.append(world)
    names.append(name)
    cols.append("#4a4f57")
    alphas.append(1)
for i, sc in enumerate(screws):
    objs.append(sc)
    names.append(f"Schraube {i + 1}")
    cols.append("#c0c0c0")
    alphas.append(1)
show(*objs, names=names, colors=cols, alphas=alphas, name=NAME)

# Detail: Ecke unten rechts (Kabelbohrung, Kabelhalter, Eckwinkel, Gehrung), zum Anschauen mit Schnitt
DETAIL = 170.0
cut = Pos(W_OUT / 2 - DETAIL, -H_OUT / 2, -20) * Box(DETAIL, DETAIL, DEPTH + 40,
                                                     align=(Align.MIN, Align.MIN, Align.MIN))
to0 = Pos(-(W_OUT - DETAIL) / 2, (H_OUT - DETAIL) / 2, 0)        # Detail in den Ursprung (Ansicht zentriert)
det = [(o & cut, n, c, a) for o, n, c, a in zip(objs, names, cols, alphas)]
det = [(to0 * d[0],) + d[1:] for d in det if d[0].volume > 1e-3]
show(*[d[0] for d in det], names=[d[1] for d in det], colors=[d[2] for d in det], alphas=[d[3] for d in det],
     name=f"{NAME}_ecke")

os.makedirs(EXPORTS, exist_ok=True)
export_step(frame, os.path.join(EXPORTS, f"{NAME}.step"))
for side in ("unten", "rechts"):
    leiste = None
    for comp in PROFILE:
        leiste = wood[side, comp] if leiste is None else leiste + wood[side, comp]
    export_step(leiste, os.path.join(EXPORTS, f"{NAME}_leiste_{'lang' if side == 'unten' else 'kurz'}.step"))
flip = Rot(180, 0, 0)       # Rahmenseite (z=0) aufs Druckbett, Senkungen oben
for kind, part in (("eckwinkel", ecke), ("drehriegel", riegel), ("aufhaenger", haenger), ("kabelhalter", kabel)):
    p = flip * part
    p = Pos(0, 0, -p.bounding_box().min.Z) * p
    export_stl(p, os.path.join(EXPORTS, f"{NAME}_{kind}.stl"))
    export_step(p, os.path.join(EXPORTS, f"{NAME}_{kind}.step"))
