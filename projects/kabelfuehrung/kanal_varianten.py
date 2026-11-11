"""Kabelkanal-Varianten (300 mm Geraden) mit verschiedenen Querschnitten, plus Endkappen.

Alle Varianten: Unterteil + aufgeklipster Deckel (gleiches Rastprinzip wie kabelfuehrung.py: Haken innen an den
Deckelschenkeln greifen unter einen 0.4-Wulst außen an den Unterteil-Wänden), Zungen/Schlitz-Steckverbindung
innerhalb einer Variante, Schrauben- und Nagellöcher im Boden UNTER dem Kabel (unsichtbar mit Deckel).

Varianten: 1 rund (Referenz), 2 breit-oval (flacher Bogen), 3 viertelrund (für die Ecke Platte/Wand, flacher
Rücken bei y=0), 4 trapez (flache Oberseite, 45°-Fasen).
Endkappen je Variante: Unterteil "buchse" (steckt auf das Zungen-Ende) und "zunge" (steckt in das Schlitz-Ende),
Deckel "offen" (Kabelaustritt) und "zu".

Koordinaten: Profil in der YZ-Ebene, Kanal entlang +X, Unterteil auf Z=0. All dimensions in mm.
"""
import math
import os

from build123d import (
    Align,
    Axis,
    Box,
    BuildLine,
    BuildSketch,
    Circle,
    Cone,
    Cylinder,
    Locations,
    Mesher,
    Plane,
    Polyline,
    Pos,
    Rot,
    Text,
    export_step,
    export_stl,
    extrude,
    fillet,
    make_face,
)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)

# --- Parameters ---------------------------------------------------------
L = 300                  # Länge der Geraden
gap = 0.2                # Deckel steht über der Platte
lid_t = 1.0
cable_d = 4.0
screw_d, csk_d = 4.3, 8.5          # Ø4-Holzschraube, Senkung 90°
nail_d, nail_csk_d = 1.8, 3.2      # Stifte/Nägel Ø1.4-1.6, kleine Senkung für den Kopf
screw_x = [25, L / 2, L - 25]
nail_x = [50, 100, L - 100, L - 50]
tongue_len, clear = 8.0, 0.2       # Steckverbindung
cap_len = 14.0                     # Endkappe (Deckel); Unterteil endet 1.4 davor
cap_end_t = 1.2
cap_round = 1.0                    # Rundung der Stirnkante
bed = 256
bed_margin = 3


# --- 2D-Helfer ------------------------------------------------------------
def face(pts):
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


def arc(cy, cz, r, a0, a1, n=16):
    return [(cy + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cz + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]


def ell(cy, cz, a, b, t0, t1, n=32):
    return [(cy + a * math.cos(math.radians(t0 + (t1 - t0) * i / n)),
             cz + b * math.sin(math.radians(t0 + (t1 - t0) * i / n))) for i in range(n + 1)]


def round_top(yl, yr, z0, zt, r):
    return [(yl, z0), (yr, z0), (yr, zt - r)] + arc(yr - r, zt - r, r, 0, 90) + arc(yl + r, zt - r, r, 90, 180)


def chamfer_top(yl, yr, z0, zt, c):
    return [(yl, z0), (yr, z0), (yr, zt - c), (yr - c, zt), (yl + c, zt), (yl, zt - c)]


def oval_top(yl, yr, z0, zs, zt):
    """Senkrechte Seiten bis zs, darüber halbe Ellipse bis zt."""
    a, b = (yr - yl) / 2, zt - zs
    return [(yl, z0), (yr, z0)] + ell((yl + yr) / 2, zs, a, b, 0, 180)


def u_base(yl, yr, wt, ft, wtop):
    """U-Unterteil mit Boden ft, Wänden wt bis wtop, Rastwulst 0.4 außen (z 1.2-1.8, Anlauf bis 2.2)."""
    return face([(yl, 0), (yr, 0), (yr, 1.2), (yr + .4, 1.2), (yr + .4, 1.8), (yr, 2.2), (yr, wtop),
                 (yr - wt, wtop), (yr - wt, ft), (yl + wt, ft), (yl + wt, wtop), (yl, wtop), (yl, 2.2),
                 (yl - .4, 1.8), (yl - .4, 1.2), (yl, 1.2)])


def hook(yi, side):
    """Rasthaken an der Schenkel-Innenseite yi; side=+1 rechter Schenkel (Haken zeigt nach -y)."""
    return face([(yi, gap), (yi, 1.1), (yi - side * .5, 1.1), (yi - side * .5, gap + .5)])


# --- Varianten ------------------------------------------------------------
def variant(key, title, look, base, outer, inner, legs, cable, ft, tongues, sockets):
    """legs: Schenkel-Innenseiten (y, side); cable: Kabelmitte (y, z); tongues/sockets: (y0, y1, z0, z1)."""
    lid = face(outer) - face(inner)
    for yi, side in legs:
        lid += hook(yi, side)
    return dict(key=key, title=title, look=look, base=base, lid=lid, outer=face(outer), cable=cable, ft=ft,
                tongues=tongues, sockets=sockets)


def u_joint(in_l, in_r, ft, ztop):
    """Zungen an den Wand-Innenseiten in_l/in_r, Schlitze im Boden."""
    return ([(in_l + .2, in_l + 1.2, 0, ztop), (in_r - 1.2, in_r - .2, 0, ztop)],
            [(in_l, in_l + 1.4, -.1, ft + .01), (in_r - 1.4, in_r, -.1, ft + .01)])


def make_variants():
    vs = []
    # 1 rund: wie kabelfuehrung.py
    t, s = u_joint(-4.4, 4.4, 2.4, 5.4)
    vs.append(variant("rund", "1 rund", "Halbrund-Leiste, R3.5 oben",
                      u_base(-5.6, 5.6, 1.2, 2.4, 5.8),
                      round_top(-7.2, 7.2, gap, 8.0, 3.5), round_top(-6.2, 6.2, gap - 1, 7.0, 2.5),
                      [(6.2, 1), (-6.2, -1)], (0, 4.4), 2.4, t, s))
    # 2 breit-oval: breiter, flacher Ellipsenbogen; Boden 2.2 (Senkung 2.1)
    t, s = u_joint(-6.0, 6.0, 2.2, 4.6)
    vs.append(variant("oval", "2 breit-oval", "flacher Ellipsenbogen",
                      u_base(-7.2, 7.2, 1.2, 2.2, 3.2),
                      oval_top(-8.8, 8.8, gap, 3.6, 7.5), oval_top(-7.8, 7.8, gap - 1, 3.6, 6.5),
                      [(7.8, 1), (-7.8, -1)], (0, 4.2), 2.2, t, s))
    # 3 viertelrund: Rücken flach bei y=0 (an Wand/Leiste), Viertel-Ellipse nach vorne
    t, s = u_joint(2.8, 11.6, 2.4, 4.2)
    inner_t = math.degrees(math.acos(1.0 / 13.4))
    vs.append(variant("viertelrund", "3 viertelrund", "flacher Rücken für die Ecke Platte/Wand",
                      u_base(1.6, 12.8, 1.2, 2.4, 4.6),
                      [(0, gap), (14.4, gap), (14.4, 5.0)] + ell(0, 5.0, 14.4, 4.5, 0, 90),
                      [(1.0, gap - 1), (13.4, gap - 1), (13.4, 5.0)] + ell(0, 5.0, 13.4, 3.5, 0, inner_t)
                      + [(1.0, 5.0)],
                      [(13.4, 1), (1.0, -1)], (7.2, 4.4), 2.4, t, s))
    # 4 trapez: flache Oberseite, 45°-Fasen (Wände niedriger, damit die Fase Platz hat)
    t, s = u_joint(-4.4, 4.4, 2.4, 4.8)
    vs.append(variant("trapez", "4 trapez", "flache Oberseite, 45°-Fasen",
                      u_base(-5.6, 5.6, 1.2, 2.4, 3.2),
                      chamfer_top(-7.2, 7.2, gap, 8.0, 4.0), chamfer_top(-6.2, 6.2, gap - 1, 7.0, 4.0 - 0.414),
                      [(6.2, 1), (-6.2, -1)], (0, 4.4), 2.4, t, s))
    return vs


# --- 3D-Teile -------------------------------------------------------------
def csk(x, y, zt):
    depth = (csk_d - screw_d) / 2
    t = Pos(x, y, (zt - 1) / 2) * Cylinder(screw_d / 2, zt + 1)
    t += Pos(x, y, zt - depth / 2) * Cone(screw_d / 2, csk_d / 2, depth)
    t += Pos(x, y, zt + .25) * Cylinder(csk_d / 2, .5)
    return t


def nail(x, y, zt):
    depth = (nail_csk_d - nail_d) / 2
    t = Pos(x, y, (zt - 1) / 2) * Cylinder(nail_d / 2, zt + 1)
    t += Pos(x, y, zt - depth / 2) * Cone(nail_d / 2, nail_csk_d / 2, depth)
    t += Pos(x, y, zt + .25) * Cylinder(nail_csk_d / 2, .5)
    return t


def box(x0, x1, y0, y1, z0, z1):
    return Pos(x0, y0, z0) * Box(x1 - x0, y1 - y0, z1 - z0, align=(Align.MIN, Align.MIN, Align.MIN))


def tongues_at(v, x0):
    """Zungen am Ende x0, zeigen nach +X (je tongue_len ins eigene Teil und hinaus)."""
    return [box(x0 - tongue_len, x0 + tongue_len, y0, y1, z0, z1) for y0, y1, z0, z1 in v["tongues"]]


def sockets_at(v, x0):
    """Schlitze ab x0 nach +X für die Zungen des Vorgängers."""
    return [box(x0 - .5, x0 + tongue_len + clear, y0, y1, z0, z1) for y0, y1, z0, z1 in v["sockets"]]


def straight_base(v, length=L, holes=True):
    b = extrude(v["base"], length)
    yc = v["cable"][0]
    if holes:
        for x in screw_x:
            b -= csk(x, yc, v["ft"])
        for x in nail_x:
            b -= nail(x, yc, v["ft"])
    for s in sockets_at(v, 0):
        b -= s
    for t in tongues_at(v, length):
        b += t
    return b


def straight_lid(v, length=L):
    return extrude(v["lid"], length)


def cap_base(v, kind):
    """kind 'buchse': Körper x 0..lb mit Schlitzen (steckt auf Zungen-Ende); 'zunge': Körper x -lb..0 mit Zungen."""
    lb = cap_len - cap_end_t - .2
    yc = v["cable"][0]
    if kind == "buchse":
        b = extrude(v["base"], lb)
        for s in sockets_at(v, 0):
            b -= s
        b -= nail(lb - 2.5, yc, v["ft"])
    else:
        b = Pos(-lb, 0, 0) * extrude(v["base"], lb)
        for t in tongues_at(v, 0):
            b += t
        b -= nail(-lb + 2.5, yc, v["ft"])
    return b


def cap_lid(v, kind, open_):
    """Deckel mit Stirnwand am freien Ende; open_: Kabelaustritt (von unten offen, oben rund Ø4.6)."""
    lid = extrude(v["lid"], cap_len - cap_end_t)
    plate0 = Pos(cap_len - cap_end_t, 0, 0) * extrude(v["outer"], cap_end_t)
    edges = [e for e in plate0.edges().filter_by_position(Axis.X, cap_len - .01, cap_len + .01)
             if e.center().Z > gap + .05]       # Unterkante (Platte) bleibt scharf
    for r_round in (cap_round, .6, 0):          # kleinere Rundung, falls Fillet/3MF-Netz scheitert
        try:
            end = fillet(edges, r_round) if r_round else plate0
            if open_:
                yc, zc = v["cable"]
                r = cable_d / 2 + .3
                end -= box(cap_len - cap_end_t - 1, cap_len + 1, yc - r, yc + r, -1, zc)
                end -= Pos(cap_len - cap_end_t / 2, yc, zc) * Rot(0, 90, 0) * Cylinder(r, cap_end_t + 2)
            c = lid + end
            Mesher().add_shape(c, linear_deflection=0.01, angular_deflection=0.2)
            if c.is_valid and len(c.solids()) == 1:
                break
        except Exception:  # noqa: BLE001
            continue
    v.setdefault("cap_round", {})[open_] = r_round
    if kind == "zunge":                 # gespiegelt in X: Körper -cap_len..0
        c = c.mirror(Plane.YZ)
    return c


# --- Prüfungen ------------------------------------------------------------
def vol(a, b):
    r = a & b
    return 0.0 if r is None else r.volume


def check(v, base, lid, caps):
    ok = True

    def say(name, good, info):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    yc, zc = v["cable"]
    cable = Pos(L / 2, yc, zc) * Rot(0, 90, 0) * Cylinder(cable_d / 2, L - 2)
    say("Kabel Ø4", vol(cable, base) + vol(cable, lid) < 1e-3, "keine Überschneidung mit Unterteil/Deckel")
    d = base.distance_to(lid)
    say("Deckel/Unterteil", vol(base, lid) < 1e-3 and d > .05, f"keine Überschneidung, Mindestabstand {d:.2f}")
    sink = csk_d / 2 - 4.0
    head = Pos(screw_x[0], yc, v["ft"] - sink - 2.0) * Cone(2.0, 4.0, 2.0,
                                                           align=(Align.CENTER, Align.CENTER, Align.MIN))
    say("Schraubenkopf Ø8 bündig", vol(head, base) < .05, f"Kopf {sink:.2f} unter Bodenoberfläche ({v['ft']})")
    pin = Pos(nail_x[0], yc, v["ft"] / 2) * Cylinder(.75, v["ft"] + 2)
    say("Nagelloch durch", vol(pin, base) < 1e-3, f"Ø{nail_d} durch {v['ft']} mm Boden, Senkung Ø{nail_csk_d}")
    bb = lid.bounding_box()
    covered = bb.min.Y < yc - csk_d / 2 and bb.max.Y > yc + csk_d / 2
    say("Löcher unter Deckel verdeckt", covered,
        f"Deckel y {bb.min.Y:.1f}..{bb.max.Y:.1f}, Senkung y {yc - csk_d / 2:.1f}..{yc + csk_d / 2:.1f}")
    nxt = Pos(L, 0, 0) * base
    say("Gerade + Gerade", vol(base, nxt) < 1e-3, "Zungen in Schlitzen ohne Überschneidung")
    cb_f, cl_f = Pos(L, 0, 0) * caps["buchse"], Pos(L, 0, 0) * caps["lid_zu"]
    cb_m, cl_m = caps["zunge"], caps["lid_offen_zunge"]
    v1 = vol(base, cb_f) + vol(lid, cl_f) + vol(cb_f, cl_f) + vol(lid, cb_f) + vol(base, cl_f)
    v2 = vol(base, cb_m) + vol(lid, cl_m) + vol(cb_m, cl_m) + vol(lid, cb_m) + vol(base, cl_m)
    say("Endkappe Buchse auf Zungen-Ende", v1 < 1e-3, f"Überschneidung {v1:.4f}")
    say("Endkappe Zunge in Schlitz-Ende", v2 < 1e-3, f"Überschneidung {v2:.4f}")
    exit_cable = Pos(-cap_len / 2, yc, zc) * Rot(0, 90, 0) * Cylinder(cable_d / 2, cap_len + 4)
    v3 = vol(exit_cable, cb_m) + vol(exit_cable, cl_m)
    say("Kabelaustritt offene Kappe", v3 < 1e-3, f"Kabel Ø4 durch Austritt Ø{cable_d + .6:.1f}")
    return ok


# --- Druckplatte ----------------------------------------------------------
def extent(shapes):
    pts = [p for s in shapes for p in s.tessellate(0.2)[0]]
    return (min(p.X for p in pts), min(p.Y for p in pts)), (max(p.X for p in pts), max(p.Y for p in pts))


def plate(base, lid, cap_parts):
    """Unterteil + Deckel diagonal (45°), Kappen in die freie Ecke oben links."""
    off = (base.bounding_box().size.Y + lid.bounding_box().size.Y) / 2 + 4

    def centred(s, dy):
        bb = s.bounding_box()
        return Pos(-(bb.min.X + bb.max.X) / 2, dy - (bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * s

    items = [("unterteil", centred(base, -off / 2)), ("deckel", centred(lid, off / 2))]
    items = [(n, Pos(bed / 2, bed / 2, 0) * Rot(0, 0, 45) * s) for n, s in items]
    for i, (n, s) in enumerate(cap_parts):
        bb = s.bounding_box()
        px, py = 8 + (i % 2) * 24, bed - 8 - (i // 2) * 24
        items.append((n, Pos(px - bb.min.X, py - bb.max.Y, -bb.min.Z) * s))
    lo, hi = extent([s for _, s in items])
    inside = min(lo) >= bed_margin and max(hi) <= bed - bed_margin
    overlap = sum(vol(a, b) for i, (_, a) in enumerate(items) for _, b in items[i + 1:])
    return items, inside and overlap < 1e-3, (lo, hi, overlap)


if __name__ == "__main__":
    vs = make_variants()
    all_ok = True
    rows = []
    overview, caps_view = [], []
    for i, v in enumerate(vs):
        k = v["key"]
        print(f"\n== Variante {v['title']} ==")
        base, lid = straight_base(v), straight_lid(v)
        caps = {"buchse": cap_base(v, "buchse"), "zunge": cap_base(v, "zunge"),
                "lid_zu": cap_lid(v, "buchse", False), "lid_offen": cap_lid(v, "buchse", True),
                "lid_offen_zunge": cap_lid(v, "zunge", True)}
        for n, p in [("unterteil", base), ("deckel", lid)] + list(caps.items()):
            if not p.is_valid or len(p.solids()) != 1:
                print(f"  [FEHLER] {n}: valid={p.is_valid} solids={len(p.solids())}")
                all_ok = False
        all_ok &= check(v, base, lid, caps)
        ob = lid.bounding_box()
        rows.append((v["title"], ob.size.Y, ob.max.Z, v["look"]))

        # Druckteile (Deckel mit Schenkeln aufs Bett)
        parts = {"unterteil": base, "deckel": Pos(0, 0, -gap) * lid,
                 "kappe_buchse_unterteil": caps["buchse"], "kappe_zunge_unterteil": caps["zunge"],
                 "kappe_deckel_zu": Pos(0, 0, -gap) * caps["lid_zu"],
                 "kappe_deckel_offen": Pos(0, 0, -gap) * caps["lid_offen"]}
        for n, p in parts.items():
            export_step(p, f"{EXPORTS}/{NAME}_{k}_{n}.step")
            export_stl(p, f"{EXPORTS}/{NAME}_{k}_{n}.stl")
        items, ok_bed, (lo, hi, ov) = plate(parts["unterteil"], parts["deckel"],
                                             [(n, parts[n]) for n in list(parts)[2:]])
        print(f"  [{'OK' if ok_bed else 'FEHLER'}] Druckbett {bed}x{bed}: x {lo[0]:.1f}..{hi[0]:.1f}, "
              f"y {lo[1]:.1f}..{hi[1]:.1f}, Überschneidung {ov:.3f}")
        all_ok &= ok_bed
        m = Mesher()
        for n, s in items:
            m.add_shape(s, linear_deflection=0.01, angular_deflection=0.2, part_number=f"{k}_{n}")
        m.write(f"{EXPORTS}/{NAME}_{k}.3mf")
        show(*[s for _, s in items], name=f"{k}_platte", names=[n for n, _ in items], quiet=True)

        # Ansichten: Stirnseite mit Deckel, iso ohne Deckel (Ausschnitt mit Löchern)
        show(base, lid, name=f"{k}_ende", names=["Unterteil", "Deckel"], colors=["#d9d9d9", "#f2f2f2"], quiet=True)
        cut = box(-10, 120, -30, 30, -1, 30)
        cab = Pos(55, v["cable"][0], v["cable"][1]) * Rot(0, 90, 0) * Cylinder(cable_d / 2, 110)
        show(base & cut, Pos(0, 25, 0) * (lid & cut), cab, name=f"{k}_offen",
             names=["Unterteil", "Deckel (daneben)", "Kabel"], colors=["#d9d9d9", "#f2f2f2", "#333333"],
             alphas=[1, .5, .35], quiet=True)

        # Übersicht: Profile nebeneinander (20 mm Stücke) + Beschriftung
        dy = i * 30
        with BuildSketch(Plane.YZ) as ts:
            with Locations((dy + 7, -5)):
                Text(v["title"], 3.5)
        overview += [Pos(0, dy, 0) * extrude(v["base"], 20), Pos(0, dy, 0) * extrude(v["lid"], 20),
                     Pos(-.5, 0, 0) * extrude(ts.sketch, .5)]
        # Kappen-Übersicht: Kappe Zunge (offen) - 60 mm Gerade - Kappe Buchse (zu), mit Deckeln
        g = [straight_base(v, 60, holes=False), straight_lid(v, 60), caps["zunge"], cap_lid(v, "zunge", True),
             Pos(60, 0, 0) * caps["buchse"], Pos(60, 0, 0) * caps["lid_zu"]]
        caps_view += [Pos(0, dy, 0) * s for s in g]

    show(*overview, name="varianten_uebersicht", colors=["#d9d9d9", "#f2f2f2", "#222222"] * len(vs), quiet=True)
    show(*caps_view, name="varianten_kappen",
         colors=["#d9d9d9", "#f2f2f2", "#bfbfbf", "#e6e6e6", "#bfbfbf", "#e6e6e6"] * len(vs), quiet=True)
    print("\nVariante            außen B x H     Optik")
    for t, w, h, look in rows:
        print(f"  {t:16s} {w:5.1f} x {h:4.1f}   {look}")
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
