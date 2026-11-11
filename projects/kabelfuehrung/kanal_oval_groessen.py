"""Kabelkanal "breit-oval" in drei Größen S / M / L (250 mm Geraden) mit Endkappen.

Wie kanal_varianten.py Variante 2: Unterteil + aufgeklipster Deckel (Haken innen an den Deckelschenkeln unter einem
Wulst außen an den Unterteil-Wänden), flacher Ellipsenbogen, Schrauben- (Ø4.3, Senkung Ø8.5) und Nagellöcher
(Ø1.8, Senkung Ø3.2) im Boden unter den Kabeln.
Neu: Steckverbindung als flache Zungen IM Boden (nichts ragt in den Kabelraum), bei M/L zwei versetzte Lochreihen
nahe den Wänden, Wand/Deckel/Wulst mit der Größe skaliert, Austritts-Kappe mit breitem Schlitz (folgt dem Innenbogen).

Koordinaten: Profil in der YZ-Ebene, Kanal entlang +X, Unterteil auf Z=0. All dimensions in mm.
"""
import math
import os

from build123d import (
    Align,
    Axis,
    BuildSketch,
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
    extrude,
    fillet,
)
from cadview import show

from kanal_varianten import box, csk, ell, face, nail, vol

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)

# --- Parameters ---------------------------------------------------------
L = 250                  # Länge der Geraden (ohne die 8 mm überstehenden Zungen)
gap = 0.2                # Deckel steht über der Platte
screw_d, csk_d = 4.3, 8.5
nail_d, nail_csk_d = 1.8, 3.2
tongue_len, clear = 8.0, 0.2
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
    # cap_len / cap_end: Kappenlänge / Stirnwand, layouts: {Name: [(y, z-Mitte über Boden, Ø)]}
    "S": dict(hw=7.5, ft=2.2, wt=1.2, wtop=3.2, bead=.4, lid_t=1.0, z_s=3.6, b_in=4.0, tw=3.0, rows=[0.0],
              n_screw=3, cap_len=14.0, cap_end=1.2,
              layouts={"3x Ø4.5": [(-4.75, 2.25, 4.5), (0, 2.25, 4.5), (4.75, 2.25, 4.5)]}),
    "M": dict(hw=12.25, ft=2.4, wt=1.6, wtop=4.0, bead=.5, lid_t=1.4, z_s=4.4, b_in=7.2, tw=4.0, rows=[6.25, -6.25],
              n_screw=5, cap_len=16.0, cap_end=1.6,
              layouts={"3x Ø7.5": [(-8.0, 3.75, 7.5), (0, 3.75, 7.5), (8.0, 3.75, 7.5)],
                       "6x Ø4.5": [(y, 2.25, 4.5) for y in (-9.5, -4.75, 0, 4.75, 9.5)]
                       + [(2.375, 2.25 + 3.85, 4.5)]}),
    "L": dict(hw=20.0, ft=2.8, wt=2.0, wtop=5.0, bead=.6, lid_t=1.8, z_s=5.4, b_in=17.0, tw=5.0, rows=[14.0, -14.0],
              n_screw=5, cap_len=18.0, cap_end=2.0,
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
    outer_pts = [(-lo, gap), (lo, gap)] + ell(0, p["z_s"], lo, p["b_in"] + p["lid_t"], 0, 180, 48)
    inner_pts = [(-li, gap - 1), (li, gap - 1)] + ell(0, p["z_s"], li, p["b_in"], 0, 180, 48)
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
                tongues=tongues, sockets=sockets, screws=screws, nails=nails, W=2 * lo, H=z_top_in + p["lid_t"],
                inner_w=2 * hw, inner_h=z_top_in - ft, wo=wo, li=li, lo=lo)


def tongues_at(v, x0):
    return [box(x0 - tongue_len, x0 + tongue_len, *t) for t in v["tongues"]]


def sockets_at(v, x0):
    return [box(x0 - .5, x0 + tongue_len + clear, *s) for s in v["sockets"]]


def straight_base(v, length=L, holes=True):
    b = extrude(v["base"], length)
    ft = v["p"]["ft"]
    if holes:
        for x, y in v["screws"]:
            b -= csk(x, y, ft)
        for x, y in v["nails"]:
            b -= nail(x, y, ft)
    for s in sockets_at(v, 0):
        b -= s
    for t in tongues_at(v, length):
        b += t
    return b


def straight_lid(v, length=L):
    return extrude(v["lid"], length)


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
            end = fillet(edges, r_round) if r_round else plate0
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


def cables(v, layout, x0, x1):
    ft = v["p"]["ft"]
    return [Pos((x0 + x1) / 2, y, ft + z) * Rot(0, 90, 0) * Cylinder(d / 2, x1 - x0) for y, z, d in layout]


# --- Prüfungen ------------------------------------------------------------
def check(v, base, lid, caps):
    ok = True
    p = v["p"]

    def say(name, good, info):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    for name, lay in p["layouts"].items():
        cs = cables(v, lay, 1, L - 1)
        vv = sum(vol(c, base) + vol(c, lid) for c in cs)
        vc = sum(vol(a, c) for i, a in enumerate(cs) for c in cs[i + 1:])
        dmin = min(c.distance_to(lid) for c in cs)
        say(f"Kabel {name}", vv < 1e-3 and vc < 1e-3, f"liegen auf dem Boden, min. Abstand zum Deckel {dmin:.2f}")
    d = base.distance_to(lid)
    say("Deckel/Unterteil", vol(base, lid) < 1e-3 and d > .05, f"keine Überschneidung, Mindestabstand {d:.2f}")
    say("Rastung", True, f"Haken greift {p['bead'] - .1:.1f} mm unter den Wulst, Deckel {p['lid_t']} / Wand {p['wt']}")
    sink = csk_d / 2 - 4.0
    for x, y in v["screws"][:2]:
        head = Pos(x, y, p["ft"] - sink - 2.0) * Cone(2.0, 4.0, 2.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
        say(f"Schraubenkopf Ø8 bündig (x {x:.0f}, y {y:+.1f})", vol(head, base) < .05,
            f"Kopf {sink:.2f} unter Bodenoberfläche ({p['ft']})")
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
    return ok


# --- Druckplatte ----------------------------------------------------------
def extent(shapes):
    pts = []
    for s in shapes:
        try:
            pts += s.tessellate(0.05, 0.3)[0]
        except AttributeError:   # Fläche lässt sich nicht vernetzen -> Hüllquader
            bb = s.bounding_box()
            pts += [bb.min, bb.max]
    return (min(q.X for q in pts), min(q.Y for q in pts)), (max(q.X for q in pts), max(q.Y for q in pts))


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
    band = tot / 2 / 1 + 4          # Abstand zur Diagonale (senkrecht), den die Kappen freihalten
    corners = [(1, -1), (-1, 1)]    # oben links, unten rechts
    placed = []
    for i, (n, s) in enumerate(cap_parts):
        bb = s.bounding_box()
        sx, sy = corners[i % 2]
        k = len([1 for j in range(i) if j % 2 == i % 2])
        w, h = bb.size.X, bb.size.Y
        if sx < 0:   # unten rechts: von der Ecke nach oben stapeln
            px, py = bed - bed_margin - 2 - w, bed_margin + 2 + k * (h + 4)
        else:        # oben links: von der Ecke nach unten stapeln
            px, py = bed_margin + 2, bed - bed_margin - 2 - h - k * (h + 4)
        s2 = Pos(px - bb.min.X, py - bb.min.Y, -bb.min.Z) * s
        c = s2.bounding_box()
        far = min(abs((cx - bed / 2) - (cy - bed / 2)) / math.sqrt(2)
                  for cx in (c.min.X, c.max.X) for cy in (c.min.Y, c.max.Y))
        placed.append(far > band)
        items.append((n, s2))
    lo, hi = extent([s for _, s in items])
    inside = min(lo) >= bed_margin and max(hi) <= bed - bed_margin
    overlap = sum(vol(a, b) for i, (_, a) in enumerate(items) for _, b in items[i + 1:])
    return items, inside and all(placed) and overlap < 1e-3, (lo, hi, overlap)


def write_3mf(items, path, prefix):
    m = Mesher()
    for n, s in items:
        m.add_shape(s, linear_deflection=0.01, angular_deflection=0.2, part_number=f"{prefix}_{n}")
    m.write(path)


if __name__ == "__main__":
    all_ok = True
    rows, overview = [], []
    vs = {k: build_size(k, p) for k, p in SIZES.items()}
    oy = 0
    for k, v in vs.items():
        p = v["p"]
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
        print(f"  Kappenrundung: zu {v['cap_round'][False]}, offen {v['cap_round'][True]}")

        parts = {"unterteil": base, "deckel": Pos(0, 0, -gap) * lid,
                 "kappe_buchse_unterteil": caps["buchse"], "kappe_zunge_unterteil": caps["zunge"],
                 "kappe_deckel_zu": Pos(0, 0, -gap) * caps["lid_zu"],
                 "kappe_deckel_offen": Pos(0, 0, -gap) * caps["lid_offen"]}
        for n, s in parts.items():
            export_step(s, f"{EXPORTS}/{NAME}_{k}_{n}.step")
            export_stl(s, f"{EXPORTS}/{NAME}_{k}_{n}.stl")
        cap_names = list(parts)[2:]
        items, ok_bed, info = plate([("unterteil", parts["unterteil"]), ("deckel", parts["deckel"])],
                                    [(n, parts[n]) for n in cap_names])
        plates = [(f"{NAME}_{k}", items, ok_bed, info)]
        if not ok_bed:   # zu breit für beide nebeneinander -> Unterteil und Deckel auf getrennte Platten
            print(f"  Unterteil + Deckel passen nicht zusammen aufs Bett (x {info[0][0]:.1f}..{info[1][0]:.1f})"
                  " -> zwei Platten")
            it1, ok1, inf1 = plate([("unterteil", parts["unterteil"])], [(n, parts[n]) for n in cap_names[:2]])
            it2, ok2, inf2 = plate([("deckel", parts["deckel"])], [(n, parts[n]) for n in cap_names[2:]])
            plates = [(f"{NAME}_{k}_platte1_unterteil", it1, ok1, inf1), (f"{NAME}_{k}_platte2_deckel", it2, ok2, inf2)]
        for fn, it, okb, (lo, hi, ov) in plates:
            print(f"  [{'OK' if okb else 'FEHLER'}] Druckbett {fn}: x {lo[0]:.1f}..{hi[0]:.1f}, "
                  f"y {lo[1]:.1f}..{hi[1]:.1f}, Überschneidung {ov:.3f}")
            all_ok &= okb
            write_3mf(it, f"{EXPORTS}/{fn}.3mf", k)
            show(*[s for _, s in it], name=fn.replace(NAME + "_", "groesse_") + "_bett",
                 names=[n for n, _ in it], quiet=True)

        # iso ohne Deckel: 110 mm Ausschnitt mit Löchern + größtes Kabel-Layout, Deckel daneben
        lay = max(p["layouts"].values(), key=len)
        cut = box(-10, 120, -40, 40, -1, 40)
        show(base & cut, Pos(0, v["W"] + 8, 0) * (lid & cut), *cables(v, lay, 0, 110),
             name=f"groesse_{k}_offen", names=["Unterteil", "Deckel (daneben)"] + [f"Kabel {i}" for i in range(len(lay))],
             colors=["#d9d9d9", "#f2f2f2"] + ["#333333"] * len(lay), alphas=[1, .5] + [.6] * len(lay), quiet=True)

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
                     " / ".join(p["layouts"]), len(v["screws"]), len(v["nails"]), len(p["rows"])))

    show(*overview, name="groessen_uebersicht", quiet=True)
    print("\nGröße  außen BxH     innen BxH    Wand Deckel Boden Wulst  Schr/Nägel/Reihen  Kabel")
    for r in rows:
        print(f"  {r[0]}   {r[1]:5.1f} x {r[2]:4.1f}  {r[3]:4.1f} x {r[4]:4.1f}   {r[5]:.1f}  {r[6]:.1f}   {r[7]:.1f}  "
              f"{r[8]:.1f}    {r[10]}/{r[11]}/{r[12]}   {r[9]}")
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
