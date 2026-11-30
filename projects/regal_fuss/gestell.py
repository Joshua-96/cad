"""Gestell (Untergestell für den Bambu P2S) aus zwei Holzplatten 1200 x 600 x 15 und gedruckten Stützen.

Aufbau pro Ecke (von unten):
    Lenkrolle (53) -> Stütze 100 -> Platte 1 (Ablage) -> Stütze 200 -> Platte 2 (Drucker)
Die Stützen sitzen in den Plattenecken, ihre zwei Außenflächen bündig mit den Plattenkanten.

Verbindungen (nur gekaufte Beschläge, keine Fasen/Rundungen am Druckteil):
  - Stütze 200 <-> Platte 2: eine Senkkopf-Holzschraube 4 x 40 von oben mittig (Loch Ø3.5 x 28 in der Stütze)
  - Stütze 100 / 200 <-> Platte 1: je ein Stuhlwinkel NUTKIT 25 x 25 x 15 auf beiden Innenflächen
    (unten 5 mm Richtung Außenfläche, oben 5 mm nach innen versetzt, damit sich die 4 x 12-Schrauben
    in der 15-mm-Platte nicht treffen)
  - Außenflächen: Flachverbinder 100 x 15 über Stütze 100 -> Plattenkante -> Stütze 200
  - Rolle <-> Stütze 100: 4 Holzschrauben 4 x 15 in Vorbohrungen Ø3.2 x 15

Koordinaten: Ecke 1 der Baugruppe liegt im Ursprung, Platten in +X (1200) / +Y (600).
Stützen-Teile: lokale Koordinaten x, y in [0, 50], Außenflächen x = 0 und y = 0, Innenflächen x = 50 und y = 50,
gedruckt stehend (Höhe in Z). Die anderen Ecken entstehen durch Drehen um Z (gleiches Teil an allen 4 Ecken).
Alle Maße in mm.
"""
import itertools
import os

from build123d import (
    Align,
    Box,
    Color,
    Compound,
    Cone,
    Cylinder,
    Location,
    Plane,
    Pos,
    Rot,
    Vector,
    export_step,
    export_stl,
)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")

# --- Parameter ----------------------------------------------------------
sq = 50.0                       # Stützen-Querschnitt 50 x 50
h_low, h_up = 100.0, 200.0      # Stütze unten / oben
board_l, board_w = 1200.0, 600.0
board_t = 15.0                  # Plattendicke (vom Nutzer: 15 mm)
board_hole_d, board_cs_d = 4.5, 8.5     # Platte 2: Durchgang + 90°-Senkung für die 4 x 40 (nur Mock)

# Lenkrolle (Maße vom Nutzer)
caster_h = 53.0                 # Gesamthöhe
caster_plate = (46.08, 39.57, 2.0)      # Anschraubplatte (Dicke geschätzt)
caster_pattern = (35.7, 26.9)   # Lochbild
caster_hole_d = 5.15
caster_wheel_d, caster_wheel_w = 38.0, 16.0
caster_len = 84.18              # Bauteillänge mit Bremse
caster_screw_l = 15.0           # Holzschraube 4 x 15 (Flachkopf, Länge unter Kopf)
caster_pilot_depth = 15.0       # 15 - 2 Platte = 13 in der Stütze + 2 Reserve

# Stuhlwinkel NUTKIT 25 x 25 x 15 x 1.5 (Amazon B0G5YHW2B4), 2 Löcher Ø5 je Schenkel, Sicke im Knick
angle_leg, angle_w, angle_t = 25.0, 15.0, 1.5
angle_holes = (8.0, 18.5)       # aus Produktfoto ausgemessen (±1): Lochmitten ab Außenkante des Winkels
angle_hole_d, angle_cs_d = 5.0, 8.0     # versenkt
angle_shift = 5.0               # unten Flächenmitte - 5, oben + 5 (Plattenschrauben dürfen sich nicht treffen)

# Flachverbinder DIOS24 100 x 15 x 2 (Amazon B0B869SZV1), 4 Löcher Ø4 beidseitig versenkt, versetzt
flat_len, flat_w, flat_t = 100.0, 15.0, 2.0
flat_holes = (12.0, 35.0, 65.0, 88.0)   # aus Produktfoto ausgemessen (±1): Lochmitten ab einem Ende
flat_stagger = 1.5                      # Löcher abwechselnd ± quer zur Mitte (Zickzack laut Herstellerskizze, ±1)
flat_hole_d, flat_cs_d = 4.0, 7.5

# Holzschrauben (Senkkopf 90°)
screw_d, screw_head_d = 4.0, 8.0
post_screw_d, post_screw_head_d = 3.5, 7.0
screw_post_l = 14.0             # Winkel/Flachverbinder -> Stütze: 3.5 x 14 Senkkopf (liegen den Winkeln bei)
screw_board_l = 12.0            # Winkel -> Platte 1: 4 x 12 Flachkopf (PDKKFF)
screw_top_l = 40.0              # Platte 2 -> Stütze 200
pilot_d, pilot_depth = 2.8, 15.0        # Vorbohrung in der Stütze für 3.5-mm-Holzschrauben
top_hole_d, top_hole_depth = 3.5, 28.0  # 40 - 15 = 25 in der Stütze + 3 Reserve

min_wall = 3.0                  # Mindestmaterial zwischen Bohrungen / zur Außenfläche / über Schraubenspitze
reserve = 2.0                   # Bohrtiefe über Schraubenspitze
bed = 256.0                     # Druckbett P2S

# Durchbiegung (nur Abschätzung)
E_board = 2500.0                # Spanplatte, MPa
load_kg = 20.0                  # Drucker + AMS, als Einzellast in Feldmitte
rho_board = 650e-9              # kg/mm^3

# Abgeleitete Höhen
z_low = caster_h                        # Unterkante Stütze 100
z_b1 = z_low + h_low                    # Unterkante Platte 1
z_up = z_b1 + board_t                   # Unterkante Stütze 200 = Oberkante Platte 1
z_b2 = z_up + h_up                      # Unterkante Platte 2
z_top = z_b2 + board_t                  # Oberkante Platte 2
C = sq / 2
MIN3 = (Align.MIN, Align.MIN, Align.MIN)
CCMIN = (Align.CENTER, Align.CENTER, Align.MIN)
CCMAX = (Align.CENTER, Align.CENTER, Align.MAX)

COL = {"platte": "#c8a27a", "stuetze": "#8a8f96", "winkel": "#d9c45c", "flach": "#2a2a2a",
       "rolle": "#c4c7cc", "rad": "#5a3a22", "schraube": "#b8b8b0"}


# --- Hilfsfunktionen ----------------------------------------------------
def place(shape, p, d):
    """Kanonisches Teil (Achse -Z ab Ursprung) an Punkt p in Richtung d legen."""
    d = Vector(*d)
    return Location(Plane(origin=Vector(*p), z_dir=-d)) * shape


def box(x0, x1, y0, y1, z0, z1):
    return Pos(min(x0, x1), min(y0, y1), min(z0, z1)) * Box(abs(x1 - x0), abs(y1 - y0), abs(z1 - z0), align=MIN3)


def wood_screw(length, kind="senk", d=screw_d, hd=screw_head_d):
    """Holzschraube, Achse -Z. senk: Kopf oben bündig bei z=0, Länge inkl. Kopf.
    flach: Kopfauflage bei z=0, Kopf darüber, Länge unter Kopf."""
    r, hr, tip = d / 2, hd / 2, 2.5
    if kind == "senk":
        hh = hr - r
        head = Cone(r, hr, hh, align=CCMAX)
    else:
        hh = 0.0
        head = Cylinder(hr, 3.0, align=CCMIN)
    shank = Pos(0, 0, -hh) * Cylinder(r, length - hh - tip, align=CCMAX)
    point = Pos(0, 0, -(length - tip)) * Cone(0.2, r, tip, align=CCMAX)
    return head + shank + point


def drill(dia, depth):
    return Cylinder(dia / 2, depth, align=CCMAX)


def cs_cutter(hole_d, cs_d, t, both=False):
    """Senkbohrung für ein Blech der Dicke t, Achse -Z, Senkung bei z=0 (und bei z=-t falls both)."""
    hr, cr = hole_d / 2, cs_d / 2
    cut = Pos(0, 0, 1) * Cylinder(hr, t + 2, align=CCMAX)
    cut += Cone(hr, cr, cr - hr, align=CCMAX)
    if both:
        cut += Pos(0, 0, -t) * Cone(cr, hr, cr - hr, align=CCMIN)
    return cut


def rot_pt(p, k=1):
    """Punkt um die Stützenmitte (C, C) um k*90° drehen (lokale Stützen-Koordinaten)."""
    x, y, z = p
    for _ in range(k):
        x, y = 2 * C - y, x
    return (x, y, z)


def rot_dir(d, k=1):
    x, y, z = d
    for _ in range(k):
        x, y = -y, x
    return (x, y, z)


R90 = Pos(C, C, 0) * Rot(0, 0, 90) * Pos(-C, -C, 0)     # Stützen-Hälfte -> andere Hälfte


def corner_loc(k):
    """Ecke k (0..3, gegen den Uhrzeigersinn ab Ursprung): Teil der Ecke 0 dorthin drehen."""
    cx = [C, board_l - C, board_l - C, C][k]
    cy = [C, C, board_w - C, board_w - C][k]
    return Pos(cx, cy, 0) * Rot(0, 0, 90 * k) * Pos(-C, -C, 0)


def flat_hole_z():
    """Globale Höhen der Flachverbinder-Löcher (Verbinder symmetrisch zur Plattenmitte)."""
    zc = z_b1 + board_t / 2
    return [zc - flat_len / 2 + f for f in flat_holes]


def flat_hole_pts():
    """(z global, y-Versatz) je Flachverbinder-Loch, Zickzack ±flat_stagger."""
    return [(z, flat_stagger * (1 if i % 2 == 0 else -1)) for i, z in enumerate(flat_hole_z())]


# --- Stützen ------------------------------------------------------------
def post_drills(which):
    """Bohrungen einer Stütze in lokalen Koordinaten: Liste (Name, Punkt, Richtung, Ø, Tiefe)."""
    h = h_low if which == "unten" else h_up
    z0 = z_low if which == "unten" else z_up
    half = []
    # Stuhlwinkel auf der Innenfläche x = 50 (Platte 1 an der Ober- bzw. Unterkante der Stütze)
    for a in angle_holes:
        if which == "unten":
            half.append(("Winkel", (sq, C - angle_shift, h - a), (-1, 0, 0), pilot_d, pilot_depth))
        else:
            half.append(("Winkel", (sq, C + angle_shift, a), (-1, 0, 0), pilot_d, pilot_depth))
    # Flachverbinder auf der Außenfläche x = 0
    for zg, dy in flat_hole_pts():
        zl = zg - z0
        if 0 < zl < h:
            half.append(("Flachverbinder", (0, C + dy, zl), (1, 0, 0), pilot_d, pilot_depth))
    drills = half + [(n, rot_pt(p), rot_dir(d), dia, dep) for n, p, d, dia, dep in half]
    if which == "unten":
        px, py = caster_pattern
        for sx, sy in itertools.product((-1, 1), (-1, 1)):
            drills.append(("Rolle", (C + sx * px / 2, C + sy * py / 2, 0), (0, 0, 1), pilot_d, caster_pilot_depth))
    else:
        drills.append(("Schraube oben", (C, C, h), (0, 0, -1), top_hole_d, top_hole_depth))
    return drills


def make_post(which):
    h = h_low if which == "unten" else h_up
    drills = post_drills(which)
    cutters = [place(drill(dia, dep), p, d) for _, p, d, dia, dep in drills]
    post = Box(sq, sq, h, align=MIN3)
    for c in cutters:
        post -= c
    return post, drills, cutters


post_low, drills_low, cutters_low = make_post("unten")
post_up, drills_up, cutters_up = make_post("oben")


# --- Beschläge (Mock), alles in globalen Koordinaten der Ecke 0 ----------
def make_angle(yc, z_plate, up):
    """Stuhlwinkel an der Innenfläche x = 50, Außenecke an der Kante Stütze/Platte.
    Gibt Teil, Schrauben 3.5x14 (Stütze), Schrauben 4x12 (Platte) und Lochachsen zurück."""
    s = 1 if up else -1
    w2 = angle_w / 2
    part = box(sq, sq + angle_t, yc - w2, yc + w2, z_plate, z_plate + s * angle_leg)
    part += box(sq, sq + angle_leg, yc - w2, yc + w2, z_plate, z_plate + s * angle_t)
    holes_post = [((sq + angle_t, yc, z_plate + s * a), (-1, 0, 0)) for a in angle_holes]
    holes_board = [((sq + a, yc, z_plate + s * angle_t), (0, 0, -s)) for a in angle_holes]
    for p, d in holes_post + holes_board:
        part -= place(cs_cutter(angle_hole_d, angle_cs_d, angle_t, both=True), p, d)
    scr_post = [place(wood_screw(screw_post_l, d=post_screw_d, hd=post_screw_head_d), p, d) for p, d in holes_post]
    scr_board = [place(wood_screw(screw_board_l, "flach"), p, d) for p, d in holes_board]
    return part, scr_post, scr_board, holes_post, holes_board


def make_flat():
    """Flachverbinder auf der Außenfläche x = 0, mittig (y = 25), symmetrisch zur Plattenmitte."""
    zc = z_b1 + board_t / 2
    part = box(-flat_t, 0, C - flat_w / 2, C + flat_w / 2, zc - flat_len / 2, zc + flat_len / 2)
    holes = [((-flat_t, C + dy, z), (1, 0, 0)) for z, dy in flat_hole_pts()]
    for p, d in holes:
        part -= place(cs_cutter(flat_hole_d, flat_cs_d, flat_t), p, d)
    return part, [place(wood_screw(screw_post_l, d=post_screw_d, hd=post_screw_head_d), p, d) for p, d in holes], holes


def make_caster():
    """Lenkrolle vereinfacht, Mitte der Anschraubplatte bei (0, 0), Plattenoberseite bei z = caster_h."""
    pw, pd, pt = caster_plate
    px, py = caster_pattern
    r = caster_wheel_d / 2
    xw = 8.0                                            # Nachlauf der Radachse
    housing = Pos(0, 0, caster_h - pt) * Box(pw, pd, pt, align=CCMIN)
    for sx, sy in itertools.product((-1, 1), (-1, 1)):
        housing -= Pos(sx * px / 2, sy * py / 2, caster_h - pt - 1) * Cylinder(caster_hole_d / 2, pt + 2, align=CCMIN)
    housing += Pos(0, 0, caster_h - pt - 4) * Cylinder(17, 4, align=CCMIN)          # Drehkranz
    housing += box(-14, 20, -11, 11, caster_h - pt - 8, caster_h - pt - 4)         # Gabelkopf
    for sy in (-1, 1):                                                              # Gabelwangen
        housing += box(-6, 18, sy * 9, sy * 11, r - 5, caster_h - pt - 8)
    axle = Pos(xw, 0, r) * Rot(90, 0, 0) * Cylinder(3, 2 * 12)
    housing += axle
    x_end = -pw / 2 + caster_len
    housing += box(12, x_end, -6, 6, 2 * r + 1, caster_h - pt - 8)                 # Bremshebel über dem Rad
    housing += box(x_end - 12, x_end, -9, 9, 2 * r + 1, caster_h - pt - 8)         # Bremspedal
    wheel = Pos(xw, 0, r) * Rot(90, 0, 0) * Cylinder(r, caster_wheel_w) - axle
    holes = [((sx * px / 2, sy * py / 2, caster_h - pt), (0, 0, 1))
             for sx, sy in itertools.product((-1, 1), (-1, 1))]
    return housing, wheel, holes


caster_housing, caster_wheel, caster_holes_c = make_caster()


def corner_kit():
    """Alle Teile einer Ecke (Ecke 0) als dict Name -> (Teil, Farbe, Alpha) plus Prüfdaten."""
    kit = {}
    a_lo, sp_lo, sb_lo, hp_lo, hb_lo = make_angle(C - angle_shift, z_b1, up=False)
    a_up, sp_up, sb_up, hp_up, hb_up = make_angle(C + angle_shift, z_up, up=True)
    flat, sf, hf = make_flat()

    def both_halves(shapes):
        return list(shapes) + [R90 * s for s in shapes]

    def both_axes(axes):
        return list(axes) + [(rot_pt(p), rot_dir(d)) for p, d in axes]

    kit["Stütze 100"] = (Pos(0, 0, z_low) * post_low, COL["stuetze"], 1.0)
    kit["Stütze 200"] = (Pos(0, 0, z_up) * post_up, COL["stuetze"], 1.0)
    kit["Winkel unten a"] = (a_lo, COL["winkel"], 1.0)
    kit["Winkel unten b"] = (R90 * a_lo, COL["winkel"], 1.0)
    kit["Winkel oben a"] = (a_up, COL["winkel"], 1.0)
    kit["Winkel oben b"] = (R90 * a_up, COL["winkel"], 1.0)
    kit["Flachverbinder a"] = (flat, COL["flach"], 1.0)
    kit["Flachverbinder b"] = (R90 * flat, COL["flach"], 1.0)
    kit["Rolle"] = (Pos(C, C, 0) * caster_housing, COL["rolle"], 1.0)
    kit["Rad"] = (Pos(C, C, 0) * caster_wheel, COL["rad"], 1.0)
    caster_holes = [((C + p[0], C + p[1], p[2]), d) for p, d in caster_holes_c]
    scr_caster = [place(wood_screw(caster_screw_l, "flach"), p, d)
                  for p, d in caster_holes]
    scr16 = both_halves(sp_lo + sp_up + sf)
    scr12 = both_halves(sb_lo + sb_up)
    scr40 = [place(wood_screw(screw_top_l), (C, C, z_top), (0, 0, -1))]
    kit["Schrauben 3.5x14"] = (Compound(scr16), COL["schraube"], 1.0)
    kit["Schrauben 4x12"] = (Compound(scr12), COL["schraube"], 1.0)
    kit["Schraube 4x40"] = (Compound(scr40), COL["schraube"], 1.0)
    kit["Schrauben 4x15"] = (Compound(scr_caster), COL["schraube"], 1.0)
    checks = {
        "post_holes": both_axes(hp_lo + hp_up), "flat_holes": both_axes(hf), "board_holes": both_axes(hb_lo + hb_up),
        "caster_holes": caster_holes, "n16": len(scr16), "n12": len(scr12), "n15": len(scr_caster),
            }
    return kit, checks


kit, chk = corner_kit()

# Platten
board1 = Pos(0, 0, z_b1) * Box(board_l, board_w, board_t, align=MIN3)
board2 = Pos(0, 0, z_b2) * Box(board_l, board_w, board_t, align=MIN3)
for k in range(4):
    board2 -= corner_loc(k) * place(cs_cutter(board_hole_d, board_cs_d, board_t), (C, C, z_top), (0, 0, -1))

# --- Prüfungen ----------------------------------------------------------
fails = []


def check(ok, text):
    print(("  OK    " if ok else "  FEHLER ") + text)
    if not ok:
        fails.append(text)


print("Höhen: Rolle 0..%.0f, Stütze 100 %.0f..%.0f, Platte 1 %.0f..%.0f, Stütze 200 %.0f..%.0f, Platte 2 %.0f..%.0f"
      % (caster_h, z_low, z_b1, z_b1, z_up, z_up, z_b2, z_b2, z_top))

print("Stützen:")
for which, post, h in (("100", post_low, h_low), ("200", post_up, h_up)):
    bb = post.bounding_box()
    check(post.is_valid and len(post.solids()) == 1, f"Stütze {which}: valid, 1 Solid")
    check(abs(bb.size.X - sq) < 1e-6 and abs(bb.size.Y - sq) < 1e-6 and abs(bb.size.Z - h) < 1e-6,
          f"Stütze {which}: {bb.size.X:.1f} x {bb.size.Y:.1f} x {bb.size.Z:.1f}")
    check(h <= bed - 10, f"Stütze {which}: passt stehend aufs {bed:.0f}er Bett")

print("Bohrungen in den Stützen (Abstand untereinander und zur Außenfläche >= %.1f):" % min_wall)
for which, drills, cutters, h in (("100", drills_low, cutters_low, h_low), ("200", drills_up, cutters_up, h_up)):
    dmin, pair = 1e9, None
    for (i, a), (j, b) in itertools.combinations(enumerate(cutters), 2):
        dist = a.distance_to(b)
        if dist < dmin:
            dmin, pair = dist, (drills[i][0], drills[j][0])
    check(dmin >= min_wall, f"Stütze {which}: {len(cutters)} Bohrungen, kleinster Abstand {dmin:.1f} ({pair[0]} / {pair[1]})")
    wmin = 1e9
    for (name, p, d, dia, dep), c in zip(drills, cutters):
        bb = c.bounding_box()
        gaps = {(-1, 0, 0): bb.min.X, (1, 0, 0): sq - bb.max.X, (0, -1, 0): bb.min.Y, (0, 1, 0): sq - bb.max.Y,
                (0, 0, -1): bb.min.Z, (0, 0, 1): h - bb.max.Z}
        entry = tuple(-int(round(v)) for v in d)       # Eintrittsfläche hat die Normale -d
        wmin = min(wmin, min(g for n, g in gaps.items() if n != entry))
    check(wmin >= min_wall, f"Stütze {which}: kleinste Wand Bohrung -> Außenfläche {wmin:.1f}")

print("Schraubtiefen:")
for text, pen, depth in (("Winkel 3.5x14 in Stütze", screw_post_l - angle_t, pilot_depth),
                         ("Flachverbinder 3.5x14 in Stütze", screw_post_l - flat_t, pilot_depth),
                         ("Rolle 4x15 in Stütze", caster_screw_l - caster_plate[2], caster_pilot_depth),
                         ("Platte 2 -> Stütze 4x40", screw_top_l - board_t, top_hole_depth)):
    check(pen + reserve <= depth + 1e-9, f"{text}: {pen:.2f} drin, Bohrung {depth:.1f} (Reserve {depth - pen:.2f})")
rest = board_t - (screw_board_l - angle_t)
check(rest >= min_wall, f"Winkel 4x12 in Platte 1: {screw_board_l - angle_t:.1f} drin, Restholz über Spitze {rest:.1f}")
shanks12 = [place(drill(screw_d, screw_board_l), p, d) for p, d in chk["board_holes"]]    # Schaft Ø4 ohne Kopf
dmin = min(a.distance_to(b) for a, b in itertools.combinations(shanks12, 2))
check(dmin >= min_wall, f"4x12 in Platte 1 (oben + unten): kleinster Abstand zwischen Schrauben {dmin:.1f}")

print("Flachverbinder-Löcher:")
for z in flat_hole_z():
    lo, hi = z - flat_cs_d / 2, z + flat_cs_d / 2
    in_low = z_low + min_wall <= lo and hi <= z_b1 - min_wall / 3
    in_up = z_up + min_wall / 3 <= lo and hi <= z_b2
    where = "Stütze 100" if in_low else "Stütze 200" if in_up else "PLATTENBEREICH"
    dist = (z_b1 - z) if z < z_b1 else (z - z_up)
    check(in_low or in_up, f"Loch z={z:.1f}: {where}, {dist:.1f} von der Plattenfläche")

print("Lochflucht (Hardware-Loch -> Bohrung in der Stütze, Rollenloch -> Vorbohrung):")
post_lo_g, post_up_g = kit["Stütze 100"][0], kit["Stütze 200"][0]


def post_at(z):
    return post_lo_g if z < z_b1 else post_up_g


bad = 0
n = 0
for (p, d), t in [(h, angle_t) for h in chk["post_holes"]] + [(h, flat_t) for h in chk["flat_holes"]]:
    q = Vector(*p) + Vector(*d) * (t + 5)                   # 5 mm tief in der Stütze auf der Lochachse
    n += 1
    bad += post_at(p[2]).is_inside(q)
for p, d in chk["caster_holes"]:
    n += 1
    bad += post_lo_g.is_inside(Vector(*p) + Vector(0, 0, 5)) or kit["Rolle"][0].is_inside(Vector(p[0], p[1], p[2] - 1))
q = Vector(C, C, z_up + h_up - 5)
n += 1
bad += post_up_g.is_inside(q) or board2.is_inside(Vector(C, C, z_b2 + board_t / 2))
check(bad == 0, f"{n} Lochachsen geprüft, {bad} ohne Bohrung")

print("Überschneidungen zwischen Teilen (Volumen, Ecke 1 + Platten):")
solid_parts = {k: v[0] for k, v in kit.items() if not k.startswith("Schraube")}
solid_parts["Platte 1"] = board1
solid_parts["Platte 2"] = board2
worst = 0.0
for (na, a), (nb, b) in itertools.combinations(solid_parts.items(), 2):
    v = (a & b).volume
    if v > 1e-3:
        print(f"        {na} / {nb}: {v:.3f} mm^3")
    worst = max(worst, v)
check(worst <= 1e-3, f"größte Überschneidung zwischen Bauteilen {worst:.4f} mm^3")
sheets = {k: v for k, v in solid_parts.items() if k.startswith(("Winkel", "Flach", "Rolle", "Platte 2"))}
worst = 0.0
for ns, s in [(k, v[0]) for k, v in kit.items() if k.startswith("Schraube")]:
    for nb, b in sheets.items():
        v = (s & b).volume
        if v > 1e-3:
            print(f"        {ns} / {nb}: {v:.3f} mm^3")
        worst = max(worst, v)
check(worst <= 1e-3, f"Schrauben in den Blech-/Plattenlöchern frei (max. {worst:.4f} mm^3)")

print("Durchbiegung Platte 2 (Abschätzung, Balken auf 2 Stützen):")
L = board_l - sq
I_b = board_w * board_t ** 3 / 12
F = load_kg * 9.81
d_point = F * L ** 3 / (48 * E_board * I_b)
q_self = rho_board * board_w * board_t * 9.81           # N/mm
d_self = 5 * q_self * L ** 4 / (384 * E_board * I_b)
L6 = (board_l - 3 * sq) / 2
d_point6 = F * L6 ** 3 / (48 * E_board * I_b)
print(f"        I = {I_b:.0f} mm^4, L = {L:.0f} mm")
print(f"        {load_kg:.0f} kg Einzellast Mitte: {d_point:.1f} mm, Eigengewicht {d_self:.1f} mm, "
      f"zusammen {d_point + d_self:.1f} mm (kurzzeitig; Spanplatte kriecht, langfristig etwa x2)")
print(f"        mit 6 Stützen (Feld {L6:.0f} mm, Last in Feldmitte): {d_point6:.1f} mm")

n16, n12, n15 = 4 * chk["n16"], 4 * chk["n12"], 4 * chk["n15"]
print(f"Stückliste: 4x Stütze 100, 4x Stütze 200, 2 Platten, 4 Rollen, 16 Stuhlwinkel NUTKIT 25x25, "
      f"8 Flachverbinder 100x15, {n16}x 3.5x14 Senk, {n12}x 4x12 Flachkopf, 4x 4x40 Senk, {n15}x 4x15 Flachkopf")

# --- Ausgabe ------------------------------------------------------------
os.makedirs(EXPORTS, exist_ok=True)
for key, post in (("stuetze_100", post_low), ("stuetze_200", post_up)):
    print(key)
    report(post)
    export_step(post, os.path.join(EXPORTS, f"{NAME}_{key}.step"))
    export_stl(post, os.path.join(EXPORTS, f"{NAME}_{key}.stl"))

# Komplette Baugruppe
objs, names, colors, alphas = [], [], [], []
for k in range(4):
    loc = corner_loc(k)
    for nm, (shape, col, al) in kit.items():
        objs.append(loc * shape)
        names.append(f"Ecke {k + 1} {nm}")
        colors.append(col)
        alphas.append(al)
for nm, b in (("Platte 1", board1), ("Platte 2", board2)):
    objs.append(b)
    names.append(nm)
    colors.append(COL["platte"])
    alphas.append(0.45)
show(*objs, names=names, colors=list(colors), alphas=alphas, name="gestell")   # show() ändert die Liste

labeled = []
for obj, nm, col in zip(objs, names, colors):
    obj.label = nm
    obj.color = Color(col)
    labeled.append(obj)
export_step(Compound(children=labeled, label="Gestell"), os.path.join(EXPORTS, f"{NAME}_baugruppe.step"))

# Detail einer Ecke (Plattenausschnitt 160 x 160)
cut = box(-5, 160, -5, 160, -1, z_top + 50)
d_objs = [v[0] for v in kit.values()] + [board1 & cut, board2 & cut]
d_names = list(kit.keys()) + ["Platte 1", "Platte 2"]
d_colors = [v[1] for v in kit.values()] + [COL["platte"]] * 2
d_alphas = [v[2] for v in kit.values()] + [0.45] * 2
show(*d_objs, names=d_names, colors=list(d_colors), alphas=d_alphas, name="gestell_ecke")

# Einzelteile für Renders
show(post_low, names=["Stütze 100"], colors=[COL["stuetze"]], name="gestell_stuetze_100")
show(post_up, names=["Stütze 200"], colors=[COL["stuetze"]], name="gestell_stuetze_200")

print("ALLE PRÜFUNGEN BESTANDEN" if not fails else f"{len(fails)} PRÜFUNG(EN) FEHLGESCHLAGEN: {fails}")
