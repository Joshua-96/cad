"""Kabelkassette: Ringkassette mit Twist-Release-Rastdeckel (Konzept K3). All dimensions in mm.

Prinzip: Das Kabel wird lose als Ring in den Kanal zwischen Nabe und Außenwand gelegt, die Stecker liegen als
Sehne im Kanal (unter bzw. auf dem Wickel). Der Deckel ist ein flacher Teller, der mit drei nachgiebigen
Rastklingen (in der Ebene biegend, PETG) in Sägezahn-Nuten der Außenwand einrastet: Drücken = Klick nach
Klick nach unten (2-mm-Teilung), Abheben blockiert (Haken liegt unter der waagerechten Nutdecke). Lösen durch
Drehen um 30°: Die Nuten liegen nur in sechs Sektoren, dazwischen ist die Wand glatt; die Nutenden sind in der
Draufsicht 45° abgeschrägt und drücken die Haken beim Drehen nach innen. Griff: zwei Nocken auf dem Deckel.
Stapeln: Ring auf der Wandoberkante greift in eine Rille unter dem Boden der nächsten Kassette.

Keine Klemme am Kabel, kein Schlitz: Kabel-Ø und Steckergröße gehen nur in Kanalbreite/-höhe ein. Alles
formschlüssig; die Klingen tragen nur beim Klick/Drehen (0.8 mm Hub), nie die Haltekraft.

Koordinaten: Boden auf Z=0, Nabe in der Z-Achse. Druckausrichtung = Modellausrichtung (Boden aufrecht, Deckel
mit der flachen Unterseite auf dem Bett, Klingen/Ring/Griffe nach oben).
"""
import math
import os

from build123d import (
    Align,
    Axis,
    Box,
    Circle,
    Cylinder,
    Mesher,
    Plane,
    Polyline,
    Pos,
    RectangleRounded,
    Rot,
    export_step,
    export_stl,
    extrude,
    make_face,
    revolve,
)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)

C, MIN = Align.CENTER, Align.MIN
BED, BED_MARGIN = 256, 3

# --- Varianten (nur S wird gebaut, L/XL sind Parametersätze) --------------
# plug = größtes Steckergehäuse (Länge inkl. Knickschutz, Breite, Dicke), cable = (Ø min, Ø max)
VARIANTS = {
    "S": dict(size=88, corner_r=28, floor_t=2.0, hub_r=15.0, chan_ro=40.0, bundle_max=22.0, lid_min=4.0,
              plug=(45.0, 17.0, 9.0), cable=(3.0, 6.0), text="USB-A, USB-C, Micro-USB, Lightning, Mini-DP"),
    "L": dict(size=136, corner_r=40, floor_t=2.0, hub_r=32.0, chan_ro=64.0, bundle_max=28.0, lid_min=6.0,
              plug=(55.0, 25.0, 13.5), cable=(6.0, 8.5), text="HDMI, DisplayPort bis ca. 2 m"),
    "XL": dict(size=176, corner_r=50, floor_t=2.0, hub_r=45.0, chan_ro=84.0, bundle_max=34.0, lid_min=6.0,
               plug=(55.0, 25.0, 13.5), cable=(6.0, 9.5), text="HDMI, DisplayPort 3 m / sehr steif"),
}
BUILD = ["S"]

# --- gemeinsame Parameter -------------------------------------------------
lid_t = 1.5                 # Deckelteller
ring_w, ring_h = 4.5, 4.5   # Versteifungsring oben auf dem Teller (Breite, Höhe über Teller)
handle = (16.0, 5.0)        # Griffnocken (tangential x radial), Höhe = ring_h
clear_hub = 0.3             # Deckelbohrung - Nabe (zentriert den Deckel)
clear_wall = 0.6            # Wand - Deckelrand
stack_clear = 1.5           # Wandoberkante über Deckeloberkante in höchster Raststellung
pitch = 2.0                 # Rastteilung
groove_d = 1.2              # Nuttiefe in der Wand (radial)
hook_eng = 0.8              # Haken ragt so weit über die Wandfläche in die Nut (= Biegehub beim Drehen)
hook_w = 6.0                # Hakenbreite (tangential)
pawl_L, pawl_t = 20.0, 1.5  # freie Klingenlänge, Klingendicke (radial)
pawl_slot, pawl_gap = 1.2, 1.0  # Schlitz hinter der Klinge, Spalt am freien Ende
n_pawls, n_sectors, sector_deg = 3, 6, 32.0   # Klingen auf dem Deckel, Nutsektoren in der Wand
stack_ring = (0.6, 1.8, 0.6)    # Stapelring auf der Wand: r-Offset innen/außen zu chan_ro, Höhe
stack_trench = (0.4, 2.0, 0.8)  # Rille unter dem Boden: r-Offset innen/außen, Tiefe
E_PETG = 2000.0             # MPa, nur für die Dehnungs-/Kraftabschätzung


def dims(v):
    """Abgeleitete Maße einer Variante."""
    d = dict(v)
    d["wall_h"] = v["floor_t"] + v["bundle_max"] + lid_t + ring_h + stack_clear
    d["z_lid_min"] = v["floor_t"] + v["lid_min"]
    d["z_lid_max"] = v["floor_t"] + v["bundle_max"]
    zc0 = d["z_lid_min"] + lid_t                      # Nutdecke = Hakenoberseite = Telleroberseite
    n = int((d["z_lid_max"] - d["z_lid_min"]) / pitch) + 1
    d["zc"] = [zc0 + k * pitch for k in range(n)]
    d["r_lid"] = v["chan_ro"] - clear_wall
    d["r_bore"] = v["hub_r"] + clear_hub
    d["r_hook"] = v["chan_ro"] + hook_eng
    d["r_groove"] = v["chan_ro"] + groove_d
    d["lid_h"] = lid_t + ring_h
    d["hw_deg"] = math.degrees(hook_w / (v["chan_ro"] + hook_eng / 2))
    d["blade_deg"] = math.degrees(pawl_L / (d["r_lid"] - pawl_t / 2))
    d["gap_deg"] = math.degrees(pawl_gap / d["r_lid"])
    return d


# --- Geometrie-Helfer -----------------------------------------------------
def face_xz(pts):
    """Fläche aus Punkten (r, z) in der XZ-Ebene (für revolve um Z)."""
    return Plane.XZ * make_face(Polyline(*[(r, z) for r, z in pts], close=True))


def face_xy(pts):
    return make_face(Polyline(*pts, close=True))


def sector(r0, r1, z0, z1, a0, a1):
    """Ringsektor r0..r1, z0..z1 von Winkel a0 bis a1 (Grad)."""
    f = face_xz([(r0, z0), (r1, z0), (r1, z1), (r0, z1)])
    return Rot(0, 0, a0) * revolve(f, Axis.Z, a1 - a0)


def arc_pts(r, a0, a1, n=14):
    return [(r * math.cos(math.radians(a0 + (a1 - a0) * i / n)), r * math.sin(math.radians(a0 + (a1 - a0) * i / n)))
            for i in range(n + 1)]


def groove_mask(d, a, z0, z1):
    """Sektor in der Draufsicht mit 45°-schrägen Enden: begrenzt die Nuten auf den Sektor und bildet die Rampen."""
    ri, ro = d["chan_ro"] - 0.3, d["r_groove"] + 0.3
    h = sector_deg / 2
    slant = math.degrees((ro - ri) / ro)
    pts = arc_pts(ri, a - h, a + h) + arc_pts(ro, a + h - slant, a - h + slant)
    return Pos(0, 0, z0) * extrude(face_xy(pts), z1 - z0)


# --- Teile ----------------------------------------------------------------
def make_base(d):
    size, floor_t, hub_r, ro, wall_h = d["size"], d["floor_t"], d["hub_r"], d["chan_ro"], d["wall_h"]
    body = extrude(RectangleRounded(size, size, d["corner_r"]), wall_h)
    chan = Pos(0, 0, floor_t) * (Cylinder(ro, wall_h, align=(C, C, MIN)) - Cylinder(hub_r, wall_h, align=(C, C, MIN)))
    body -= chan
    # Rastnuten: Sägezahnprofil (Decke waagerecht, Boden 45°) voll umlaufend, auf die Sektoren maskiert
    grooves = None
    for zc in d["zc"]:
        g = revolve(face_xz([(ro - 0.05, zc), (d["r_groove"], zc), (ro - 0.05, zc - groove_d - 0.05)]), Axis.Z, 360)
        grooves = g if grooves is None else grooves + g
    mask = None
    for i in range(n_sectors):
        m = groove_mask(d, i * 360 / n_sectors, floor_t - 1, wall_h + 1)
        mask = m if mask is None else mask + m
    body -= grooves & mask
    # Markierungen der Nutsektoren auf der Wandoberkante
    for i in range(n_sectors):
        a = math.radians(i * 360 / n_sectors)
        rn = ro + 3.0
        body -= Pos(rn * math.cos(a), rn * math.sin(a), wall_h) * Cylinder(0.9, 2.0)
    # Stapeln: Ring auf der Wandoberkante, Rille unter dem Boden
    body += Pos(0, 0, wall_h) * (Cylinder(ro + stack_ring[1], stack_ring[2], align=(C, C, MIN))
                                 - Cylinder(ro + stack_ring[0], stack_ring[2], align=(C, C, MIN)))
    body -= (Cylinder(ro + stack_trench[1], stack_trench[2], align=(C, C, MIN))
             - Cylinder(ro + stack_trench[0], stack_trench[2], align=(C, C, MIN)))
    return body


def hook_profile(d):
    """Haken (r, z) relativ zur Tellerunterseite: 45°-Fase unten (reitet über die Zahnrampen), oben waagerecht."""
    rb = d["r_lid"] - pawl_t
    r_start = d["chan_ro"] - 0.4
    return [(rb, 0), (r_start, 0), (d["r_hook"], d["r_hook"] - r_start), (d["r_hook"], lid_t), (rb, lid_t)]


def make_lid(d, hooks=True):
    r_lid, r_bore, lid_h = d["r_lid"], d["r_bore"], d["lid_h"]
    lid = extrude(Circle(r_lid) - Circle(r_bore), lid_t)
    lid += Pos(0, 0, lid_t) * (Cylinder(r_lid, ring_h, align=(C, C, MIN))
                               - Cylinder(r_lid - ring_w, ring_h, align=(C, C, MIN)))
    hy = r_lid - ring_w - handle[1] / 2 - 1.0
    for s in (1, -1):
        lid += Pos(0, s * hy, lid_t) * Box(handle[0], handle[1], ring_h, align=(C, C, MIN))
    hw, bl, gap = d["hw_deg"], d["blade_deg"], d["gap_deg"]
    for i in range(n_pawls):
        c = i * 360 / n_pawls
        a_free, a_hook0, a_root = c - hw / 2 - gap, c - hw / 2, c + hw / 2 + bl
        lid -= sector(r_lid - pawl_t - pawl_slot, r_lid + 0.5, -1, lid_h + 1, a_free, a_root)
        lid += sector(r_lid - pawl_t, r_lid, 0, lid_h, a_hook0, a_root + 0.5)
        if hooks:
            lid += Rot(0, 0, a_hook0) * revolve(face_xz(hook_profile(d)), Axis.Z, hw)
    return lid


def plug_box(d):
    """Größter Stecker als Sehne im Kanal (Innenkante tangential an der Nabe)."""
    pl, pw, pt = d["plug"]
    return Pos(0, d["r_bore"] + pw / 2, d["floor_t"]) * Box(pl, pw, pt, align=(C, C, MIN))


# --- Prüfungen ------------------------------------------------------------
def vol(a, b):
    r = a & b
    return 0.0 if r is None else r.volume


def check(d, base, lid, lid_nohook):
    ok = True

    def say(name, good, info):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    def placed(z, rot=0.0, dx=0.0, part=lid):
        return Pos(dx, 0, z) * Rot(0, 0, rot) * part

    zc = d["zc"]
    k_mid = len(zc) // 2
    z_mid = zc[k_mid] - lid_t
    for name, z in [("tiefste", zc[0] - lid_t), ("mittlere", z_mid), ("höchste", zc[-1] - lid_t)]:
        v = vol(placed(z), base)
        say(f"Deckel eingerastet, {name} Stufe", v < 1e-3, f"Tellerunterseite z={z:.1f}, Überschneidung {v:.4f}")
    v = vol(placed(z_mid + 0.4), base)
    say("Abheben blockiert", v > 0.05, f"Deckel 0.4 mm angehoben -> Haken trifft Nutdecke, Überschneidung {v:.2f}")
    v_h = vol(placed(z_mid, 30), base)
    v_n = vol(placed(z_mid, 30, part=lid_nohook), base)
    say("Drehen um 30° (glatter Sektor)", v_h > 0.05 and v_n < 1e-3,
        f"nur die Haken stoßen an ({v_h:.2f} mm³), sonst frei ({v_n:.4f}); nötiger Hub = {hook_eng} mm")
    v_free = vol(placed(z_mid + 0.4, 30, part=lid_nohook), base)
    say("Abheben im glatten Sektor frei", v_free < 1e-3, f"Überschneidung ohne Haken {v_free:.4f}")
    v_a = vol(placed(z_mid, 0, clear_hub - 0.05, part=lid_nohook), base)
    v_b = vol(placed(z_mid, 0, clear_hub + 0.1, part=lid_nohook), base)
    say("Deckel zentriert auf der Nabe", v_a < 1e-3 and v_b > 1e-3,
        f"ohne Haken radial {clear_hub - 0.05:.2f} frei, {clear_hub + 0.1:.2f} stößt an die Nabe "
        f"(Wandspiel {clear_wall}; die Hakenfasen haben nur 0.1 Luft zur Zahnrampe und federn)")
    plug = plug_box(d)
    lid_max = placed(d["z_lid_max"])
    say("Größter Stecker als Sehne im Kanal", vol(plug, base) < 1e-3 and vol(plug, lid_max) < 1e-3,
        f"{d['plug'][0]}x{d['plug'][1]}x{d['plug'][2]} zwischen Nabe r{d['r_bore']} und Wand r{d['chan_ro']}")
    pl, pw, _ = d["plug"]
    r_end = math.hypot(d["r_bore"] + pw, pl / 2)
    say("Sehnen-Rechnung", r_end <= d["chan_ro"], f"äußere Steckerecke r={r_end:.1f} <= {d['chan_ro']}")
    chan_w = d["chan_ro"] - d["hub_r"]
    say("Kabel Ø-Bereich", chan_w > d["cable"][1] * 2, f"Ø{d['cable'][0]}..{d['cable'][1]} im Kanal {chan_w:.0f} breit")
    say("Deckelhub", True, f"Tellerunterseite {d['z_lid_min']}..{d['z_lid_max']} über Z=0 "
                           f"({d['bundle_max'] - d['lid_min']:.0f} mm, {len(zc)} Stufen à {pitch})")
    say("Haken/Nut", hook_eng < groove_d, f"Haken {hook_eng} unter der Nutdecke, Nut {groove_d} tief, "
                                          f"Luft {groove_d - hook_eng:.1f}; Hakenfase steht 0.1 hinter der Zahnrampe")
    eps = 3 * hook_eng * pawl_t / (2 * pawl_L ** 2)
    f_tip = 3 * E_PETG * (d["lid_h"] * pawl_t ** 3 / 12) * hook_eng / pawl_L ** 3
    say("Klinge", eps < 0.01, f"L={pawl_L} t={pawl_t} h={d['lid_h']} Hub={hook_eng}: Randdehnung {eps * 100:.2f} %, "
                              f"Kraft je Klinge ca. {f_tip:.1f} N (PETG)")
    base2 = Pos(0, 0, d["wall_h"]) * base
    say("Stapeln", vol(base2, base) < 1e-3 and vol(base2, lid_max) < 1e-3,
        f"Ring {stack_ring[2]} hoch in Rille {stack_trench[2]} tief, Deckel oben bleibt {stack_clear} unter der Wand")
    return ok, z_mid


# --- Druckplatte ----------------------------------------------------------
def on_bed(part, cx, cy):
    bb = part.bounding_box()
    return Pos(cx - (bb.min.X + bb.max.X) / 2, cy - (bb.min.Y + bb.max.Y) / 2, -bb.min.Z) * part


def plate(items):
    lo = min(min(s.bounding_box().min.X, s.bounding_box().min.Y) for _, s in items)
    hi = max(max(s.bounding_box().max.X, s.bounding_box().max.Y) for _, s in items)
    inside = lo >= BED_MARGIN and hi <= BED - BED_MARGIN
    overlap = sum(vol(a, b) for i, (_, a) in enumerate(items) for _, b in items[i + 1:])
    return inside and overlap < 1e-3, (lo, hi, overlap)


if __name__ == "__main__":
    all_ok = True
    for key in BUILD:
        d = dims(VARIANTS[key])
        print(f"\n== Variante {key} ({d['text']}) ==")
        base, lid, lid_nohook = make_base(d), make_lid(d), make_lid(d, hooks=False)
        for n, p in [("basis", base), ("deckel", lid)]:
            report(p)
            if not p.is_valid or len(p.solids()) != 1:
                print(f"  [FEHLER] {n}: valid={p.is_valid} solids={len(p.solids())}")
                all_ok = False
        ok, z_mid = check(d, base, lid, lid_nohook)
        all_ok &= ok

        # Coupons: Wandsegment mit einem Nutsektor + glatter Wand, Deckelsegment mit einer Klinge
        wall_h = d["wall_h"]
        cb = base & Pos(d["chan_ro"] - 3, 4, wall_h / 2) * Box(18, 52, wall_h + 4)
        cl = lid & sector(d["hub_r"] + 14, d["chan_ro"] + 5, -1, d["lid_h"] + 1, -22, 45)
        for n, p in [("coupon_wand", cb), ("coupon_deckel", cl)]:
            if not p.is_valid or len(p.solids()) != 1:
                print(f"  [FEHLER] {n}: valid={p.is_valid} solids={len(p.solids())}")
                all_ok = False
        v = vol(Pos(0, 0, z_mid) * cl, cb)
        print(f"  [{'OK' if v < 1e-3 else 'FEHLER'}] Coupon: Deckelsegment rastet im Wandsegment ({v:.4f})")

        parts = {"basis": base, "deckel": lid, "coupon_wand": cb, "coupon_deckel": cl}
        for n, p in parts.items():
            export_step(p, f"{EXPORTS}/{NAME}_{key}_{n}.step")
            export_stl(p, f"{EXPORTS}/{NAME}_{key}_{n}.stl")

        # Druckplatte: alles in Modellausrichtung
        s = d["size"]
        items = [("basis", on_bed(base, BED_MARGIN + 4 + s / 2, BED_MARGIN + 4 + s / 2)),
                 ("deckel", on_bed(lid, BED_MARGIN + 4 + s + 8 + d["r_hook"], BED_MARGIN + 4 + d["r_hook"])),
                 ("coupon_wand", on_bed(cb, 20, BED - 40)),
                 ("coupon_deckel", on_bed(cl, 70, BED - 40))]
        ok_bed, (lo, hi, ov) = plate(items)
        print(f"  [{'OK' if ok_bed else 'FEHLER'}] Druckbett {BED}x{BED}: {lo:.1f}..{hi:.1f}, Überschneidung {ov:.3f}")
        all_ok &= ok_bed
        m = Mesher()
        for n, p in items:
            m.add_shape(p, linear_deflection=0.01, angular_deflection=0.2, part_number=f"{key}_{n}")
        m.write(f"{EXPORTS}/{NAME}_{key}.3mf")

        # Ansichten
        grey, white, dark = "#d9d9d9", "#f2f2f2", "#333333"
        show(base, name=f"{key}_basis", colors=[grey], quiet=True)
        show(lid, name=f"{key}_deckel", colors=[white], quiet=True)
        show(base, Pos(0, 0, z_mid) * lid, plug_box(d), name=f"{key}_schnitt",
             names=["Basis", "Deckel (mittlere Stufe)", "Stecker 45x17x9"], colors=[grey, white, dark], quiet=True)
        show(cb, Pos(0, 0, z_mid) * cl, name=f"{key}_coupon", names=["Wandsegment", "Deckelsegment"],
             colors=[grey, white], quiet=True)
        show(*[p for _, p in items], name=f"{key}_platte", names=[n for n, _ in items], quiet=True)
        print(f"  Außenmaß {s}x{s}x{wall_h + stack_ring[2]:.1f}, Kanal r{d['hub_r']}..{d['chan_ro']}, "
              f"Deckel Ø{2 * d['r_lid']:.1f} (Haken Ø{2 * d['r_hook']:.1f}), Nuten z={d['zc'][0]}..{d['zc'][-1]}")
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
