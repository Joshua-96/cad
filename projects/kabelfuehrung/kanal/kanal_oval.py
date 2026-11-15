"""Kabelkanal "breit-oval" in drei Größen S / M / L: 250 mm Geraden, 90°/45°-Bögen, Endkappen.

Unterteil + aufgeklipster Deckel (Haken innen an den Deckelschenkeln unter einem Wulst außen an den Unterteil-Wänden),
Deckel: oben flache Bahn, seitlich 45°-Fase + Kreisbogen, wird kopfüber gedruckt (stützenfrei); Schrauben- (Ø4.3, Senkung Ø8.5) und Nagellöcher (Ø1.8, Senkung Ø3.2) im Boden unter den Kabeln.
Steckverbindung: flache Zungen im Boden nahe den Wänden (nichts ragt in den Kabelraum); jedes Teil hat hinten (-X,
Fluss-Anfang) die Schlitze und vorne die Zungen. Bei M/L zwei versetzte Lochreihen nahe den Wänden.
Bögen: gerade Stummel (für die Steckverbindung) + Kreisbogen um die Hochachse, Mittellinien-Radius R je Größe.
Unterteil Links-/Rechtsbogen sind Spiegelbilder (Schlitz/Zunge geben die Richtung vor), der Deckel ist für beide gleich.

Koordinaten: Profil in der YZ-Ebene, Kanal entlang +X, Unterteil auf Z=0. All dimensions in mm.
"""
import math
import os

from build123d import (
    Align,
    Axis,
    BuildSketch,
    Circle,
    Cone,
    Cylinder,
    Locations,
    Mesher,
    Plane,
    Pos,
    Rot,
    Text,
    export_step,
    export_stl,
    chamfer,
    extrude,
    revolve,
)
from cadview import show

from kanal_geo import S45, box, csk, csk_d, ell, extent, face, inside, lid_chain, nail, nail_d, vol

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
OUT = os.path.join(PROJECT, "exports", "kanal")          # STEP/STL/3MF je Größe: exports/kanal/<S|M|L>/
# Viewer-Dateien (.tcv) schreibt show() flach nach projects/kabelfuehrung/exports/ (so verlangt es cadview)

# --- Parameters ---------------------------------------------------------
L = 250                  # Länge der Geraden (ohne die 8 mm überstehenden Zungen)
gap = 0.2                # Deckel steht über der Platte
tongue_len, clear = 8.0, 0.2
stub = 12.0              # gerade Stummel an den Bögen (Schlitze 8.2 / Zungen 8 tief)
bed, bed_margin = 256, 3


def row_holes(rows, n_screw):
    """Schrauben 25 mm von den Enden + gleichmäßig dazwischen, Nägel dazwischen; bei 2 Reihen abwechselnd."""
    sx = [25 + i * (L - 50) / (n_screw - 1) for i in range(n_screw)]
    if len(rows) == 1:
        nx = [a + (b - a) * f for a, b in zip(sx, sx[1:]) for f in (.25, .75)]
    else:
        nx = [(a + b) / 2 for a, b in zip(sx, sx[1:])]
    screws = [(x, rows[i % len(rows)]) for i, x in enumerate(sx)]
    nails = [(x, rows[(i + 1) % len(rows)]) for i, x in enumerate(nx)]
    return screws, nails


SIZES = {
    # hw: halbe Innenbreite, ft: Boden, wt: Wand, wtop: Wandhöhe, bead: Wulst (Rast-Überdeckung = bead - 0.1),
    # lid_t: Deckel, z_s: Beginn Bogen, b_in: Bogenhöhe innen, tw: Zungenbreite, rows: Lochreihen (y),
    # cap_len / cap_end: Kappenlänge / Stirnwand, R: Mittellinien-Radius der Bögen (~6x größtes Kabel),
    # layouts: {Name: [(y, z-Mitte über Boden, Ø)]}
    "S": dict(hw=7.5, ft=2.2, wt=1.6, wtop=3.2, bead=.4, lid_t=1.6, z_s=3.6, b_in=4.0, tw=3.0, flat=12.0, r_out=3.5, rows=[0.0],
              n_screw=3, cap_len=14.0, cap_end=1.2, R=30.0,
              layouts={"3x Ø4.5": [(-4.75, 2.25, 4.5), (0, 2.25, 4.5), (4.75, 2.25, 4.5)]}),
    "M": dict(hw=12.25, ft=2.4, wt=2.0, wtop=4.0, bead=.5, lid_t=2.0, z_s=4.4, b_in=7.2, tw=4.0, flat=18.0, r_out=5.0, rows=[6.25, -6.25],
              n_screw=5, cap_len=16.0, cap_end=1.6, R=45.0,
              layouts={"3x Ø7.5": [(-8.0, 3.75, 7.5), (0, 3.75, 7.5), (8.0, 3.75, 7.5)],
                       "6x Ø4.5": [(y, 2.25, 4.5) for y in (-9.5, -4.75, 0, 4.75, 9.5)]
                       + [(2.375, 2.25 + 3.85, 4.5)]}),
    "L": dict(hw=20.0, ft=2.8, wt=2.4, wtop=5.0, bead=.6, lid_t=2.4, z_s=5.4, b_in=17.0, tw=5.0, flat=27.0, r_out=7.0, rows=[14.0, -14.0],
              n_screw=5, cap_len=18.0, cap_end=2.0, R=65.0,
              layouts={"Ø10 + 3x Ø7.5": [(-12.0, 5.0, 10), (-3.0, 3.75, 7.5), (5.0, 3.75, 7.5), (13.0, 3.75, 7.5)],
                       "13x Ø4.5": [(-14.25 + i * 4.75, 2.25, 4.5) for i in range(7)]
                       + [(-11.875 + i * 4.75, 2.25 + 3.85, 4.5) for i in range(6)]}),
}


# --- Profil -----------------------------------------------------------------
def build_size(key, p):
    hw, ft, wt, wtop, b = p["hw"], p["ft"], p["wt"], p["wtop"], p["bead"]
    wo = hw + wt                       # Wand außen
    li = wo + b + .2                   # Deckelschenkel innen
    lo = li + p["lid_t"]               # Deckel außen
    base = face([(-wo, 0), (wo, 0), (wo, 1.2), (wo + b, 1.2), (wo + b, 1.8), (wo, 2.2), (wo, wtop), (hw, wtop),
                 (hw, ft), (-hw, ft), (-hw, wtop), (-wo, wtop), (-wo, 2.2), (-wo - b, 1.8), (-wo - b, 1.2),
                 (-wo, 1.2)])
    z_top_in = p["z_s"] + p["b_in"]
    # Oben flache Bahn (Breite flat), seitlich Kreisbogen + 45°-Fase; Deckel wird kopfüber gedruckt (Bahn aufs Bett).
    # Innen Parallelkurve im Abstand lid_t. z0 (Beginn der Rundung) so tief wie möglich, aber so, dass der alte
    # Ellipsen-Innenraum (Kabel) und der Unterteil-Rand ganz im Deckel liegen.
    t, f2, r = p["lid_t"], p["flat"] / 2, p["r_out"]
    old_in = ell(0, p["z_s"], li - .01, p["b_in"] - .01, 0, 180, 64)
    base_pts = [q for q in base.vertices()]
    z0 = gap + 1.0
    while True:
        top = z0 + (lo - f2) + (2 * S45 - 1) * r
        oc, _ = lid_chain(lo, z0, top, f2)
        ic, _ = lid_chain(li, z0, top - t, f2 - (math.sqrt(2) - 1) * t)
        ipoly = [(-li, gap - 1), (li, gap - 1)] + ic
        if all(inside(q, ipoly) for q in old_in) and all(inside((q.Y, q.Z + .1), ipoly) for q in base_pts):
            break
        z0 += .05
    outer_pts = [(-lo, gap), (lo, gap)] + oc
    inner_pts = ipoly
    seg = [(a, b) for a, b in zip(oc, oc[1:]) if abs(b[1] - a[1]) > 1e-6]
    overhang = max(math.degrees(math.atan2(abs(b[0] - a[0]), abs(b[1] - a[1]))) for a, b in seg)
    lid = face(outer_pts) - face(inner_pts)
    tip = wo + .1                      # Hakenspitze 0.1 vor der Wand -> Überdeckung bead - 0.1
    for s in (1, -1):
        lid += face([(s * li, gap), (s * li, 1.1), (s * tip, 1.1), (s * tip, gap + (li - tip))])
    ty = hw - p["tw"] / 2 - 1.0        # Zungen im Boden nahe den Wänden
    tongues = [(s * ty - p["tw"] / 2, s * ty + p["tw"] / 2, 0, ft - .2) for s in (1, -1)]
    sockets = [(s * ty - p["tw"] / 2 - clear, s * ty + p["tw"] / 2 + clear, -.1, ft + .01) for s in (1, -1)]
    screws, nails = row_holes(p["rows"], p["n_screw"])
    # Austritt: Innenbogen, abgeschnitten 0.6 über dem höchsten Kabel (Rand + Steg oben bleiben stehen)
    h_exit = max(z + d / 2 for lay in p["layouts"].values() for _, z, d in lay) + .6
    exit_face = face(inner_pts) & face([(-hw, -1), (hw, -1), (hw, ft + h_exit), (-hw, ft + h_exit)])
    return dict(key=key, p=p, base=base, lid=lid, outer=face(outer_pts), exit=exit_face, h_exit=h_exit,
                tongues=tongues, sockets=sockets, screws=screws, nails=nails, W=2 * lo, H=top, z0=z0, overhang=overhang, hook=li - (wo + .1),
                inner_w=2 * hw, inner_h=z_top_in - ft, wo=wo, li=li, lo=lo)


def tongues_at(v, x0):
    return [box(x0 - tongue_len, x0 + tongue_len, *t) for t in v["tongues"]]


def sockets_at(v, x0):
    return [box(x0 - .5, x0 + tongue_len + clear, *s) for s in v["sockets"]]


def piece_base(v, length, sockets=True, tongues=True, holes=True):
    b = extrude(v["base"], length)
    ft = v["p"]["ft"]
    if holes:
        for x, y in v["screws"]:
            b -= csk(x, y, ft)
        for x, y in v["nails"]:
            b -= nail(x, y, ft)
    if sockets:
        for s in sockets_at(v, 0):
            b -= s
    if tongues:
        for t in tongues_at(v, length):
            b += t
    return b


def straight_base(v, length=L, holes=True):
    return piece_base(v, length, holes=holes)


def straight_lid(v, length=L):
    return extrude(v["lid"], length)


# --- Endkappen --------------------------------------------------------------
def cap_base(v, kind):
    p = v["p"]
    lb = p["cap_len"] - p["cap_end"] - .2
    if kind == "buchse":
        b = extrude(v["base"], lb)
        for s in sockets_at(v, 0):
            b -= s
        xn = lb - 3
    else:
        b = Pos(-lb, 0, 0) * extrude(v["base"], lb)
        for t in tongues_at(v, 0):
            b += t
        xn = -lb + 3
    for y in p["rows"]:
        b -= nail(xn, y, p["ft"])
    return b


def cap_lid(v, kind, open_):
    p = v["p"]
    cl, ce = p["cap_len"], p["cap_end"]
    lid = extrude(v["lid"], cl - ce)
    plate0 = Pos(cl - ce, 0, 0) * extrude(v["outer"], ce)
    edges = [e for e in plate0.edges().filter_by_position(Axis.X, cl - .01, cl + .01) if e.center().Z > gap + .05]
    for r_round in (ce - .2, (ce - .2) / 2, 0):
        try:
            end = chamfer(edges, r_round) if r_round else plate0   # Fase statt Rundung: kopfüber ohne Überhang
            if open_:
                end -= Pos(cl - ce - 1, 0, 0) * extrude(v["exit"], ce + 2)
            c = lid + end
            Mesher().add_shape(c, linear_deflection=0.01, angular_deflection=0.2)
            if c.is_valid and len(c.solids()) == 1:
                break
        except Exception:  # noqa: BLE001
            continue
    v.setdefault("cap_round", {})[open_] = r_round
    return c.mirror(Plane.YZ) if kind == "zunge" else c


# --- Bögen ------------------------------------------------------------------
def bend_frame(v, ang):
    """Drehachse (Mittelpunkt bei (stub, R)) und Lage des Ausgangs-Stummels für einen Linksbogen um ang Grad."""
    R, a = v["p"]["R"], math.radians(ang)
    axis = Axis((stub, R, 0), (0, 0, 1))
    exit_loc = Pos(stub + R * math.sin(a), R - R * math.cos(a), 0) * Rot(0, 0, ang)
    return axis, exit_loc


def bend_holes(v, ang):
    """[(Winkel, y, 'csk'|'nail')]: Schrauben in Bogenmitte (je Reihe), Nägel davor/dahinter."""
    rows, R = v["p"]["rows"], v["p"]["R"]
    mid, d = ang / 2, math.degrees(9 / (R - max(rows)))
    out = [(mid, y, "csk") for y in rows]
    if len(rows) == 1:
        out += [(mid - d, rows[0], "nail"), (mid + d, rows[0], "nail")]
    else:
        out += [(mid - d, rows[0], "nail"), (mid + d, rows[1], "nail")]
    return out


def bend_point(v, ang_deg, y):
    """Punkt im Bogen bei Winkel ang_deg, seitlich y (positiv = zur Bogenmitte hin)."""
    R, a = v["p"]["R"], math.radians(ang_deg)
    return stub + (R - y) * math.sin(a), R - (R - y) * math.cos(a)


def sweep(v, prof, ang, start=True, end=True):
    """Profil (Fläche in Plane.YZ bei x=0) als Stummel + Bogen + Stummel."""
    axis, exit_loc = bend_frame(v, ang)
    s = revolve(Pos(stub, 0, 0) * prof, axis, ang)
    if start:
        s = extrude(prof, stub) + s
    if end:
        s += exit_loc * extrude(prof, stub)
    return s


def bend_base(v, ang, right=False):
    axis, exit_loc = bend_frame(v, ang)
    b = piece_base(v, stub, tongues=False, holes=False) + revolve(Pos(stub, 0, 0) * v["base"], axis, ang)
    b += exit_loc * piece_base(v, stub, sockets=False, holes=False)
    ft = v["p"]["ft"]
    for a, y, kind in bend_holes(v, ang):
        x_, y_ = bend_point(v, a, y)
        b -= (csk if kind == "csk" else nail)(x_, y_, ft)
    return b.mirror(Plane.XZ) if right else b


def bend_lid(v, ang):
    return sweep(v, v["lid"], ang)


def bend_cables(v, layout, ang, right=False):
    ft = v["p"]["ft"]
    out = []
    for y, z, d in layout:
        with BuildSketch(Plane.YZ) as s:
            with Locations((y, ft + z)):
                Circle(d / 2)
        c = sweep(v, s.sketch, ang)
        out.append(c.mirror(Plane.XZ) if right else c)
    return out


def cables(v, layout, x0, x1):
    ft = v["p"]["ft"]
    return [Pos((x0 + x1) / 2, y, ft + z) * Rot(0, 90, 0) * Cylinder(d / 2, x1 - x0) for y, z, d in layout]


# --- Prüfungen ------------------------------------------------------------
def sayer():
    state = {"ok": True}

    def say(name, good, info):
        state["ok"] &= bool(good)
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")
    return say, state


def head_at(x, y, ft):
    sink = csk_d / 2 - 4.0
    return Pos(x, y, ft - sink - 2.0) * Cone(2.0, 4.0, 2.0, align=(Align.CENTER, Align.CENTER, Align.MIN))


def check(v, base, lid, caps):
    say, st = sayer()
    p = v["p"]
    for name, lay in p["layouts"].items():
        cs = cables(v, lay, 1, L - 1)
        vv = sum(vol(c, base) + vol(c, lid) for c in cs)
        vc = sum(vol(a, c) for i, a in enumerate(cs) for c in cs[i + 1:])
        dmin = min(c.distance_to(lid) for c in cs)
        say(f"Kabel {name}", vv < 1e-3 and vc < 1e-3, f"liegen auf dem Boden, min. Abstand zum Deckel {dmin:.2f}")
    d = base.distance_to(lid)
    say("Deckel/Unterteil", vol(base, lid) < 1e-3 and d > .05, f"keine Überschneidung, Mindestabstand {d:.2f}")
    say("Rastung", True, f"Haken greift {p['bead'] - .1:.1f} mm unter den Wulst, Deckel {p['lid_t']} / Wand {p['wt']}")
    say("Kopfüber-Druck Außenkontur", v["overhang"] <= 45.01, f"max. Überhang {v['overhang']:.1f}° (Bahn {p['flat']} mm)")
    say("Kopfüber-Druck Haken", v["hook"] <= .71, f"Hakenfläche hängt {v['hook']:.2f} mm waagrecht über")
    for x, y in v["screws"][:2]:
        say(f"Schraubenkopf Ø8 bündig (x {x:.0f}, y {y:+.1f})", vol(head_at(x, y, p["ft"]), base) < .05,
            f"Kopf {csk_d / 2 - 4.0:.2f} unter Bodenoberfläche ({p['ft']})")
    for x, y in v["nails"][:2]:
        pin = Pos(x, y, p["ft"] / 2) * Cylinder(.75, p["ft"] + 2)
        say(f"Nagelloch durch (x {x:.0f}, y {y:+.1f})", vol(pin, base) < 1e-3, f"Ø{nail_d} durch {p['ft']} mm Boden")
    ys = [y for _, y in v["screws"]]
    say("Löcher unter Kabelraum", min(ys) - csk_d / 2 > -p["hw"] and max(ys) + csk_d / 2 < p["hw"],
        f"Senkungen y {min(ys) - csk_d / 2:.1f}..{max(ys) + csk_d / 2:.1f}, innen ±{p['hw']}")
    nxt = Pos(L, 0, 0) * base
    say("Gerade + Gerade", vol(base, nxt) < 1e-3, "Bodenzungen in Schlitzen ohne Überschneidung")
    cb_f, cl_f = Pos(L, 0, 0) * caps["buchse"], Pos(L, 0, 0) * caps["lid_zu"]
    cb_m, cl_m = caps["zunge"], caps["lid_offen_zunge"]
    v1 = vol(base, cb_f) + vol(lid, cl_f) + vol(cb_f, cl_f) + vol(lid, cb_f) + vol(base, cl_f)
    v2 = vol(base, cb_m) + vol(lid, cl_m) + vol(cb_m, cl_m) + vol(lid, cb_m) + vol(base, cl_m)
    say("Endkappe Buchse (zu) auf Zungen-Ende", v1 < 1e-3, f"Überschneidung {v1:.4f}")
    say("Endkappe Zunge (offen) in Schlitz-Ende", v2 < 1e-3, f"Überschneidung {v2:.4f}")
    for name, lay in p["layouts"].items():
        cs = cables(v, lay, -p["cap_len"] - 3, 20)
        v3 = sum(vol(c, cb_m) + vol(c, cl_m) for c in cs)
        say(f"Austritt offene Kappe: {name}", v3 < 1e-3, f"Schlitz {2 * p['hw']:.1f} breit, {v['h_exit']:.1f} hoch")
    return st["ok"]


def check_bend(v, ang, bl, br, lid, base, slid):
    """Bogen ang°: Kabel durch, Deckel frei, Löcher, Anschluss an Geraden (links und rechts)."""
    say, st = sayer()
    p = v["p"]
    for name, lay in p["layouts"].items():
        cs = bend_cables(v, lay, ang)
        vv = sum(vol(c, bl) + vol(c, lid) for c in cs)
        dmin = min(c.distance_to(lid) for c in cs)
        say(f"{ang}° Kabel {name} durch den Bogen", vv < 1e-3, f"Überschneidung {vv:.4f}, Abstand Deckel {dmin:.2f}")
    d = bl.distance_to(lid)
    say(f"{ang}° Deckel/Unterteil", vol(bl, lid) < 1e-3 and d > .05, f"Mindestabstand {d:.2f}")
    ft = p["ft"]
    for a, y, kind in bend_holes(v, ang):
        x_, y_ = bend_point(v, a, y)
        if kind == "csk":
            say(f"{ang}° Schraube bündig ({a:.1f}°, y {y:+.1f})", vol(head_at(x_, y_, ft), bl) < .05, "Kopf Ø8 versenkt")
        else:
            pin = Pos(x_, y_, ft / 2) * Cylinder(.75, ft + 2)
            say(f"{ang}° Nagelloch durch ({a:.1f}°, y {y:+.1f})", vol(pin, bl) < 1e-3, f"Ø{nail_d}")
    _, exit_loc = bend_frame(v, ang)
    prev_b, prev_l = Pos(-L, 0, 0) * base, Pos(-L, 0, 0) * slid
    v1 = vol(prev_b, bl) + vol(prev_l, lid) + vol(prev_b, lid) + vol(prev_l, bl)
    v2 = vol(prev_b, br)
    say(f"{ang}° Gerade -> Bogen (Zungen in Schlitze)", v1 + v2 < 1e-3, f"Überschneidung links {v1:.4f}, rechts {v2:.4f}")
    nb, nl = exit_loc * Pos(stub, 0, 0) * base, exit_loc * Pos(stub, 0, 0) * slid
    v3 = vol(nb, bl) + vol(nl, lid) + vol(nb, lid) + vol(nl, bl)
    v4 = vol(nb.mirror(Plane.XZ), br)
    say(f"{ang}° Bogen -> Gerade", v3 + v4 < 1e-3, f"Überschneidung links {v3:.4f}, rechts {v4:.4f}")
    for n, s in (("links", bl), ("rechts", br), ("Deckel", lid)):
        if not s.is_valid or len(s.solids()) != 1:
            say(f"{ang}° {n} gültiger Einzelkörper", False, f"valid={s.is_valid} solids={len(s.solids())}")
    return st["ok"]


# --- Druckplatten ---------------------------------------------------------
def flip(s):
    """Deckel kopfüber in Druckorientierung: flache Bahn auf Z=0, Schenkel mit Haken nach oben."""
    s = Rot(180, 0, 0) * s
    return Pos(0, 0, -s.bounding_box().min.Z) * s


def plate(long_parts, cap_parts):
    """Lange Teile nebeneinander diagonal (45°) in der Bettmitte, Kappen in die freien Ecken."""
    def centred(s, dy):
        bb = s.bounding_box()
        return Pos(-(bb.min.X + bb.max.X) / 2, dy - (bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * s

    widths = [s.bounding_box().size.Y for _, s in long_parts]
    tot = sum(widths) + 4 * (len(widths) - 1)
    items, y = [], -tot / 2
    for (n, s), w in zip(long_parts, widths):
        items.append((n, Pos(bed / 2, bed / 2, 0) * Rot(0, 0, 45) * centred(s, y + w / 2)))
        y += w + 4
    band = tot / 2 + 4               # Abstand zur Diagonale (senkrecht), den die Kappen freihalten
    placed = []
    for i, (n, s) in enumerate(cap_parts):
        bb = s.bounding_box()
        k = i // 2
        w, h = bb.size.X, bb.size.Y
        if i % 2:    # unten rechts: von der Ecke nach oben stapeln
            px, py = bed - bed_margin - 2 - w, bed_margin + 2 + k * (h + 4)
        else:        # oben links: von der Ecke nach unten stapeln
            px, py = bed_margin + 2, bed - bed_margin - 2 - h - k * (h + 4)
        s2 = Pos(px - bb.min.X, py - bb.min.Y, -bb.min.Z) * s
        c = s2.bounding_box()
        far = min(abs((cx - bed / 2) - (cy - bed / 2)) / math.sqrt(2)
                  for cx in (c.min.X, c.max.X) for cy in (c.min.Y, c.max.Y))
        placed.append(far > band)
        items.append((n, s2))
    return items, verify(items, all(placed))


def shelf(parts, gap_=5):
    """Regal-Packen nach Hüllquader, ggf. mehrere Platten -> [[(name, shape)]]."""
    parts = sorted(parts, key=lambda it: -it[1].bounding_box().size.Y)
    plates, cur, x, y, row_h = [], [], bed_margin + 2, bed_margin + 2, 0
    for n, s in parts:
        bb = s.bounding_box()
        if x + bb.size.X > bed - bed_margin - 2:
            x, y, row_h = bed_margin + 2, y + row_h + gap_, 0
        if y + bb.size.Y > bed - bed_margin - 2:
            plates.append(cur)
            cur, x, y, row_h = [], bed_margin + 2, bed_margin + 2, 0
        cur.append((n, Pos(x - bb.min.X, y - bb.min.Y, -bb.min.Z) * s))
        x += bb.size.X + gap_
        row_h = max(row_h, bb.size.Y)
    return plates + [cur] if cur else plates


def verify(items, extra=True):
    lo, hi = extent([s for _, s in items])
    inside = min(lo) >= bed_margin and max(hi) <= bed - bed_margin
    overlap = sum(vol(a, b) for i, (_, a) in enumerate(items) for _, b in items[i + 1:])
    return inside and extra and overlap < 1e-3, (lo, hi, overlap)


def write_3mf(items, path, prefix):
    m = Mesher()
    for n, s in items:
        m.add_shape(s, linear_deflection=0.01, angular_deflection=0.2, part_number=f"{prefix}_{n}")
    m.write(path)


def report_plate(fn, ok, info):
    lo, hi, ov = info
    print(f"  [{'OK' if ok else 'FEHLER'}] Druckbett {fn}: x {lo[0]:.1f}..{hi[0]:.1f}, y {lo[1]:.1f}..{hi[1]:.1f}, "
          f"Überschneidung {ov:.3f}")
    return ok


if __name__ == "__main__":
    all_ok = True
    rows, overview, bends_view = [], [], []
    vs = {k: build_size(k, p) for k, p in SIZES.items()}
    oy, bx = 0, 0
    for k, v in vs.items():
        p = v["p"]
        out = os.path.join(OUT, k)
        os.makedirs(out, exist_ok=True)
        print(f"\n== Größe {k} ==")
        base, lid = straight_base(v), straight_lid(v)
        caps = {"buchse": cap_base(v, "buchse"), "zunge": cap_base(v, "zunge"),
                "lid_zu": cap_lid(v, "buchse", False), "lid_offen": cap_lid(v, "buchse", True),
                "lid_offen_zunge": cap_lid(v, "zunge", True)}
        for n, s in [("unterteil", base), ("deckel", lid)] + list(caps.items()):
            if not s.is_valid or len(s.solids()) != 1:
                print(f"  [FEHLER] {n}: valid={s.is_valid} solids={len(s.solids())}")
                all_ok = False
        all_ok &= check(v, base, lid, caps)
        print(f"  Kappenrundung: zu {v['cap_round'][False]:.1f}, offen {v['cap_round'][True]:.1f}")

        bends = {}
        for ang in (90, 45):
            bl, br, bd = bend_base(v, ang), bend_base(v, ang, right=True), bend_lid(v, ang)
            all_ok &= check_bend(v, ang, bl, br, bd, base, lid)
            bends[ang] = (bl, br, bd)

        parts = {"gerade_unterteil": base, "gerade_deckel": flip(lid),
                 "kappe_buchse_unterteil": caps["buchse"], "kappe_zunge_unterteil": caps["zunge"],
                 "kappe_deckel_zu": flip(caps["lid_zu"]),
                 "kappe_deckel_offen": flip(caps["lid_offen"])}
        for ang, (bl, br, bd) in bends.items():
            parts[f"bogen{ang}_links_unterteil"] = bl
            parts[f"bogen{ang}_rechts_unterteil"] = br
            parts[f"bogen{ang}_deckel"] = flip(bd)
        for n, s in parts.items():
            export_step(s, f"{out}/kanal_{k}_{n}.step")
            export_stl(s, f"{out}/kanal_{k}_{n}.stl")

        # Geraden-Platte(n): Unterteil + Deckel diagonal, Kappen in den Ecken; zu breit -> getrennt
        cap_names = [n for n in parts if n.startswith("kappe")]
        items, (okb, info) = plate([("gerade_unterteil", parts["gerade_unterteil"]),
                                    ("gerade_deckel", parts["gerade_deckel"])], [(n, parts[n]) for n in cap_names])
        plates = [(f"kanal_{k}_geraden", items, okb, info)]
        if not okb:
            print(f"  Unterteil + Deckel passen nicht zusammen aufs Bett -> zwei Platten")
            it1, (ok1, inf1) = plate([("gerade_unterteil", parts["gerade_unterteil"])],
                                     [(n, parts[n]) for n in cap_names[:2]])
            it2, (ok2, inf2) = plate([("gerade_deckel", parts["gerade_deckel"])],
                                     [(n, parts[n]) for n in cap_names[2:]])
            plates = [(f"kanal_{k}_geraden_unterteil", it1, ok1, inf1), (f"kanal_{k}_geraden_deckel", it2, ok2, inf2)]
        # Bögen: je Richtung Unterteil + Deckel, 90° und 45°, Regal-gepackt
        bend_items = []
        for ang in (90, 45):
            for d in ("links", "rechts"):
                bend_items += [(f"bogen{ang}_{d}_unterteil", parts[f"bogen{ang}_{d}_unterteil"]),
                               (f"bogen{ang}_deckel_{d}", parts[f"bogen{ang}_deckel"])]
        packed = shelf(bend_items)
        for i, it in enumerate(packed):
            okb, info = verify(it)
            plates.append((f"kanal_{k}_boegen" + (f"_{i + 1}" if len(packed) > 1 else ""), it, okb, info))
        for fn, it, okb, info in plates:
            all_ok &= report_plate(fn, okb, info)
            write_3mf(it, f"{out}/{fn}.3mf", k)
            show(*[s for _, s in it], name=f"{fn}_bett", names=[n for n, _ in it], quiet=True)

        # Ansichten: Gerade ohne Deckel (110 mm Ausschnitt), 90°-Bogen mit Kabeln und abgehobenem Deckel
        lay = max(p["layouts"].values(), key=len)
        cut = box(-10, 120, -40, 40, -1, 40)
        show(base & cut, Pos(0, v["W"] + 8, 0) * (lid & cut), *cables(v, lay, 0, 110),
             name=f"kanal_{k}_offen", names=["Unterteil", "Deckel (daneben)"] + [f"Kabel {i}" for i in range(len(lay))],
             colors=["#d9d9d9", "#f2f2f2"] + ["#333333"] * len(lay), alphas=[1, .5] + [.6] * len(lay), quiet=True)
        piece = box(0, 40, -40, 40, -1, 40)
        show(flip(lid & piece), name=f"kanal_{k}_deckel_druck", names=["Deckel (kopfüber, Druckorientierung)"],
             quiet=True)
        show(base & piece, lid & piece, *cables(v, lay, 0, 40), name=f"kanal_{k}_einbau",
             names=["Unterteil", "Deckel"] + [f"Kabel {i}" for i in range(len(lay))],
             colors=["#d9d9d9", "#7fb8e6"] + ["#333333"] * len(lay), quiet=True)
        bl, br, bd = bends[90]
        cs = bend_cables(v, lay, 90)
        show(bl, Pos(0, 0, v["H"] + 6) * bd, *cs, name=f"kanal_{k}_bogen90",
             names=["Unterteil", "Deckel (abgehoben)"] + [f"Kabel {i}" for i in range(len(cs))],
             colors=["#d9d9d9", "#f2f2f2"] + ["#333333"] * len(cs), alphas=[1, .45] + [.7] * len(cs), quiet=True)
        # Bogen-Übersicht (Draufsicht): je Größe 90° links, 45° links, 90° rechts mit Deckel
        for j, (s1, s2) in enumerate(((bl, bd), (bends[45][0], bends[45][2]), (br, bd.mirror(Plane.XZ)))):
            loc = Pos(bx, -j * (p["R"] + stub + 30) * 1.0, 0)
            bends_view += [loc * s1, loc * s2]
        bx += p["R"] + stub + v["W"] + 30

        # Übersicht Stirnseite: je Layout ein 20 mm Stück mit Kabeln
        for name, lay in p["layouts"].items():
            dy = oy + v["W"] / 2
            with BuildSketch(Plane.YZ) as ts:
                with Locations((dy, -6)):
                    Text(f"{k}: {name}".replace("Ø", ""), 3.5)
            overview += [Pos(0, dy, 0) * extrude(v["base"], 20), Pos(0, dy, 0) * extrude(v["lid"], 20),
                         Pos(-.5, 0, 0) * extrude(ts.sketch, .5)] + [Pos(0, dy, 0) * c for c in cables(v, lay, 0, 20)]
            oy += v["W"] + 12
        rows.append((k, v["W"], v["H"], v["inner_w"], v["inner_h"], p["wt"], p["lid_t"], p["ft"], p["bead"],
                     " / ".join(p["layouts"]), len(v["screws"]), len(v["nails"]), len(p["rows"]), p["R"],
                     p["R"] - p["hw"], p["R"] + v["lo"], 2 * stub + p["R"] + v["lo"]))

    show(*overview, name="kanal_uebersicht", quiet=True)
    show(*bends_view, name="kanal_boegen_uebersicht", colors=["#d9d9d9", "#f2f2f2"] * (len(bends_view) // 2),
         alphas=[1, .55] * (len(bends_view) // 2), quiet=True)
    print("\nGröße  außen BxH     innen BxH    Wand Deckel Boden Wulst  Schr/Nägel/Reihen  Kabel")
    for r in rows:
        print(f"  {r[0]}   {r[1]:5.1f} x {r[2]:4.1f}  {r[3]:4.1f} x {r[4]:4.1f}   {r[5]:.1f}  {r[6]:.1f}   {r[7]:.1f}  "
              f"{r[8]:.1f}    {r[10]}/{r[11]}/{r[12]}   {r[9]}")
    print("\nBögen: Größe  R Mitte  R innen  R außen  90°-Schenkel (Eckpunkt -> Ende)")
    for r in rows:
        print(f"  {r[0]}   R{r[13]:.0f}   R{r[14]:.1f}   R{r[15]:.1f}   {r[13] + stub:.0f} mm")
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
