"""Schalterhalter für den Inline-Wippschalter (64 x 15.5 x 13 + Knickschutz-Kegel 21 mm, 14 -> 6) im ovalen S-Kanal.

Offene Tasche mit Rastnasen für den Schalter (unverändert zur ersten, getesteten Version), davor und dahinter je ein
Rampenblock: Das Kabel fällt in einem von oben offenen Schlitz von der Schalter-Mitte auf den Kanalboden. Die Stirnseiten
der Blöcke haben die Außenkontur des S-Kanals (Deckel-Oval 20.6 x 8.6) und dieselbe Steckverbindung wie die Kanalteile:
-X Schlitze im Boden (für die Zungen des Teils davor), +X flache Bodenzungen (in die Schlitze des Teils danach). Der Halter
lässt sich daher zwischen beliebige S-Teile (Geraden, Bögen, Endkappen) setzen; die Kanaldeckel enden an der Stirnseite.
Schrauben (Ø4.3, Senkung Ø8.5) und Nägel (Ø1.8) sitzen im Taschenboden unter dem Schalter/Kabel.

Koordinaten: Unterteil liegt auf Z=0 (Druckbett), Kanal entlang +X, Kabelmitte bei Y=0. All dimensions in mm.
"""
import math
import os
import sys

from build123d import (
    Axis,
    Box,
    BuildLine,
    BuildSketch,
    Circle,
    Cone,
    Cylinder,
    Ellipse,
    Locations,
    Mesher,
    Plane,
    Polyline,
    Pos,
    Rectangle,
    Rot,
    export_step,
    export_stl,
    extrude,
    fillet,
    loft,
    make_face,
    offset,
)
from cadview import show

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PROJECT, "kanal"))
import kanal_oval as ko  # noqa: E402
from kanal_geo import csk, ell, face, lid_chain, nail, vol  # noqa: E402

EXPORTS = os.path.join(PROJECT, "exports", "schalterhalter")
V = ko.build_size("S", ko.SIZES["S"])       # S-Kanalprofil (Anschluss)

# --- Parameters ---------------------------------------------------------
cable_d = 4.5            # Kabel durch den Halter (mind. Ø4.5, wie Kanal S)
floor_t = 2.4            # Taschenboden (Senkung 2.1 tief + 0.3 Rest)
ft = V["p"]["ft"]        # Kanalboden S (2.2) -> Kabelhöhe am Anschluss
slot_w = 5.0             # Kabelschlitz in den Rampen (von oben offen)
ramp_len = 22.0          # Rampenblock je Seite (Taschenende -> Stirnseite)

# Schalter (Inline-Wippschalter, liegend) - Tasche und Rastung wie in der getesteten Version
sw_l, sw_w, sw_h = 64.0, 15.5, 13.0
cone_l, cone_w0, cone_w1 = 21.0, 14.0, 6.0
sw_clear = 0.3
sw_top_r = 3.0
hold_wall = 1.6
lip_in = 0.7
lip_below_top = 1.0

cone_x0 = -(sw_l + cone_l) / 2                  # Kegelspitze (links)
body_x0 = cone_x0 + cone_l                      # flaches Körperende = Kegelbasis
sw_x1 = (sw_l + cone_l) / 2                     # rechte Körperspitze (gerundet)
lip_z = floor_t + sw_h - lip_below_top          # Unterkante Rastnase
hold_top = lip_z + 0.6                          # Oberkante Taschenwand
tip_x = sw_x1 + sw_clear                        # Taschenende je Seite (symmetrisch)
x_end = tip_x + ramp_len                        # Stirnseite
z_exit = floor_t + sw_h / 2                     # Kabelmitte am Schalteraustritt
tip_bot = z_exit - cable_d / 2 - 0.2            # Schlitzboden am Schalteraustritt

# Löcher im Taschenboden unter dem Schalterkörper (y = 0, unter dem Kabelweg)
body_mid = (body_x0 + sw_x1 - sw_w / 2) / 2
screws = [body_mid - 17, body_mid + 17]
nails = [body_mid - 27, body_mid + 27]


# --- Geometrie ------------------------------------------------------------
def switch_plan(clear):
    """Draufsicht Schalter (Körper mit flachem linken Ende + Kegel links), um clear vergrößert."""
    r = sw_w / 2 + clear
    xr = sw_x1 - sw_w / 2
    with BuildSketch() as s:
        with Locations(((body_x0 - clear + xr) / 2, 0)):
            Rectangle(xr - body_x0 + clear, 2 * r)
        with Locations((xr, 0)):
            Circle(r)
        with BuildLine():
            Polyline((body_x0 + clear, cone_w0 / 2 + clear), (cone_x0 - clear, cone_w1 / 2 + clear),
                     (cone_x0 - clear, -cone_w1 / 2 - clear), (body_x0 + clear, -cone_w0 / 2 - clear), close=True)
        make_face()
    return s.sketch


def xz_poly(pts, half_w):
    with BuildSketch(Plane.XZ) as s:
        with BuildLine():
            Polyline(*pts, close=True)
        make_face()
    return extrude(s.sketch, half_w, both=True)


def oval_section(x, z_s, top, n=40):
    """Querschnitt bei x: unten flach (volle Breite des S-Deckels), oben wie der S-Deckel (Rundung + Fase + flache
    Bahn) bis Höhe top; Bogenradius ergibt sich aus der Höhe."""
    lo = V["lo"]
    chain, _ = lid_chain(lo, z_s, top, V["p"]["flat"] / 2)
    return Pos(x, 0, 0) * face([(-lo, 0), (lo, 0)] + chain)


def ramp_block(sgn):
    """Rampenblock: Oval in Taschenhöhe am Taschenende -> Oval des S-Kanals an der Stirnseite."""
    p = V["p"]
    xa = sgn * (tip_x - 6)                      # beginnt im Taschenbereich (wird dort ausgeschnitten)
    xb = sgn * (tip_x + hold_wall + 2)
    xe = sgn * x_end
    s_a = oval_section(xa, hold_top - 6, hold_top)
    s_b = oval_section(xb, hold_top - 6, hold_top)
    s_e = oval_section(xe, V["z0"], V["H"])
    blk = loft([s_a, s_b], ruled=True) + loft([s_b, s_e], ruled=True)
    return blk


def switch_holder():
    h = extrude(offset(switch_plan(sw_clear), hold_wall), hold_top)
    for sgn in (1, -1):
        h += ramp_block(sgn)
    h -= Pos(0, 0, floor_t) * extrude(switch_plan(sw_clear), 30)
    # Rastnasen an den geraden Längsseiten des Körpers (unverändert)
    straight0, straight1 = body_x0, sw_x1 - sw_w / 2
    lip_len = 0.8 * (straight1 - straight0)
    lip_xc = (straight0 + straight1) / 2
    for sgn in (1, -1):
        y0 = sw_w / 2 + sw_clear
        pts = [(sgn * y0, lip_z), (sgn * (y0 - lip_in), lip_z), (sgn * (y0 - lip_in), lip_z + 0.15),
               (sgn * y0, hold_top)]
        with BuildSketch(Plane.YZ) as s:
            with BuildLine():
                Polyline(*pts, close=True)
            make_face()
        h += Pos(lip_xc - lip_len / 2, 0, 0) * extrude(s.sketch, lip_len)
    # Kabelrampen (von oben offen): Schalteraustritt -> Kanalboden S, letzte 6 mm eben auf Kanalbodenhöhe
    for sgn in (1, -1):
        pts = [(sgn * (x_end + 1), ft), (sgn * (x_end - 6), ft), (sgn * (tip_x - 1), tip_bot),
               (sgn * (tip_x - 1), 40), (sgn * (x_end + 1), 40)]
        h -= xz_poly(pts, slot_w / 2)
    # Steckverbindung wie Kanal S: -X Schlitze, +X Zungen
    for s in ko.sockets_at(V, -x_end):
        h -= s
    for t in ko.tongues_at(V, x_end):
        h += t
    for x in screws:
        h -= csk(x, 0, floor_t)
    for x in nails:
        h -= nail(x, 0, floor_t)
    return h


def switch_dummy():
    """Körper 64x15.5x13 (oben R3 gerundet) + Knickschutz-Kegel links (14 -> 6)."""
    body = Pos(0, 0, floor_t) * extrude(switch_plan(0) - Pos(body_x0 - cone_l / 2, 0) * Rectangle(cone_l + 0.01, 30),
                                        sw_h)
    try:
        body = fillet(body.edges().group_by(Axis.Z)[-1], sw_top_r)
    except Exception as e:  # noqa: BLE001
        print("fillet Dummy übersprungen:", e)
    with BuildSketch(Plane.YZ.offset(body_x0)) as s0:
        with Locations((0, z_exit)):
            Ellipse(cone_w0 / 2, sw_h / 2)
    with BuildSketch(Plane.YZ.offset(cone_x0)) as s1:
        with Locations((0, z_exit)):
            Circle(cone_w1 / 2)
    return body + loft([s0.sketch, s1.sketch])


def cable_path():
    """Kabel Ø4.5 je Seite: Kanal (Mitte ft+2.25) -> Rampe -> Schalteraustritt, als Kette kurzer Zylinder."""
    zc = ft + cable_d / 2 + 0.05                # 0.05 Luft, damit Berührung nicht als Überschneidung zählt
    out = []
    for sgn in (1, -1):
        pts = [(sgn * (x_end + 30), zc), (sgn * (x_end - 6), zc), (sgn * (x_end - 7), zc + 0.35), (sgn * (tip_x - 1), tip_bot + 0.3 + cable_d / 2),
               (sgn * (tip_x - 3), z_exit)]
        for (x0, z0), (x1, z1) in zip(pts, pts[1:]):
            ln = math.hypot(x1 - x0, z1 - z0)
            ang = math.degrees(math.atan2(z1 - z0, x1 - x0))
            seg = Pos((x0 + x1) / 2, 0, (z0 + z1) / 2) * Rot(0, -ang + 90, 0) * Cylinder(cable_d / 2, ln)
            out.append(seg)
    return out


# --- Prüfungen (gemessen) ---------------------------------------------------
def checks(hold):
    ok = True

    def say(name, good, info):
        nonlocal ok
        ok &= bool(good)
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    print("Prüfungen:")
    sw = switch_dummy()
    v = vol(sw, hold)
    say("Schalter passt in die Tasche", v < 1e-3, f"Überschneidung {v:.4f} mm³, Spiel {sw_clear} je Seite")
    cover = sw_w / 2 - (sw_w / 2 + sw_clear - lip_in)
    say("Rastnasen halten Schalter", cover > 0, f"Überdeckung {cover:.2f} mm, {lip_below_top} mm unter Oberseite")
    cs = cable_path()
    vc = sum(vol(c, hold) for c in cs)
    say(f"Kabel Ø{cable_d} durch Rampen bis Kanal", vc < 1e-3,
        f"Überschneidung {vc:.4f} mm³, Schlitz {slot_w} breit, Boden {ft} -> {tip_bot:.2f}")
    sink = ko.csk_d / 2 - 4.0
    for x in screws:
        v = vol(ko.head_at(x, 0, floor_t), hold)
        say(f"Schraubenkopf Ø8 versenkt (x {x:.1f})", v < 0.05, f"{sink:.2f} unter Taschenboden, Übersch. {v:.3f}")
        say(f"Schraube unter Schalterkörper (x {x:.1f})", body_x0 + ko.csk_d / 2 < x < sw_x1 - ko.csk_d / 2,
            f"Körper x {body_x0:.1f}..{sw_x1:.1f}")
    for x in nails:
        pin = Pos(x, 0, floor_t / 2) * Cylinder(.75, floor_t + 2)
        say(f"Nagelloch durch (x {x:.1f})", vol(pin, hold) < 1e-3, f"Ø{ko.nail_d}")
    # Anschluss an S-Gerade: davor (ihre Zungen in unsere Schlitze) und danach (unsere Zungen in ihre Schlitze)
    base, lid = ko.straight_base(V, holes=False), ko.straight_lid(V)
    pb, pl = Pos(-x_end - ko.L, 0, 0) * base, Pos(-x_end - ko.L, 0, 0) * lid
    nb, nl = Pos(x_end, 0, 0) * base, Pos(x_end, 0, 0) * lid
    v1 = vol(pb, hold) + vol(pl, hold)
    v2 = vol(nb, hold) + vol(nl, hold)
    say("Gerade S davor (Zungen -> Schlitze)", v1 < 1e-3, f"Überschneidung {v1:.4f}")
    say("Gerade S danach (Zungen -> Schlitze)", v2 < 1e-3, f"Überschneidung {v2:.4f}")
    # Spiel Zunge/Schlitz messen (seitlich und oben)
    side = min(tt.distance_to(hold) for tt in ko.tongues_at(V, -x_end))
    say("Spiel Zunge im Schlitz", abs(side - ko.clear) < 0.02, f"min. Abstand {side:.3f} (Soll {ko.clear})")
    caps_b = ko.cap_base(V, "buchse")
    caps_z = ko.cap_base(V, "zunge")
    v3 = vol(Pos(x_end, 0, 0) * caps_b, hold) + vol(Pos(-x_end, 0, 0) * caps_z, hold)
    say("Endkappen S passen an beide Enden", v3 < 1e-3, f"Überschneidung {v3:.4f}")
    # Kabel im Kanal läuft fluchtend in den Rampenschlitz
    zc = ft + cable_d / 2
    say("Kabelhöhe am Anschluss = Kanal S", abs(zc - (ft + ko.SIZES['S']['layouts']['3x Ø4.5'][1][1])) < 1e-6,
        f"Kabelmitte {zc:.2f} über Z=0")
    say("gültiger Einzelkörper", hold.is_valid and len(hold.solids()) == 1, f"solids={len(hold.solids())}")
    return ok


if __name__ == "__main__":
    os.makedirs(EXPORTS, exist_ok=True)
    hold = switch_holder()
    all_ok = checks(hold)
    bb = hold.bounding_box().size
    print(f"Schalterhalter {bb.X:.1f} x {bb.Y:.1f} x {bb.Z:.1f} mm (Stirnseiten {2 * V['lo']:.1f} x {V['H']:.1f})")
    export_step(hold, f"{EXPORTS}/schalterhalter.step")
    export_stl(hold, f"{EXPORTS}/schalterhalter.stl")
    m = Mesher()
    bed_h = Pos(128, 128, -hold.bounding_box().min.Z) * hold
    bbb = bed_h.bounding_box()
    print(f"  [{'OK' if bbb.min.X > 3 and bbb.max.X < 253 else 'FEHLER'}] Druckbett: x {bbb.min.X:.1f}..{bbb.max.X:.1f}")
    m.add_shape(bed_h, linear_deflection=0.01, angular_deflection=0.2, part_number="schalterhalter")
    m.write(f"{EXPORTS}/schalterhalter.3mf")
    sw = switch_dummy()
    base, lid = ko.straight_base(V, holes=False), ko.straight_lid(V)
    seg = ko.box(0, 40, -20, 20, -1, 20)
    prev_b, prev_l = Pos(-x_end - 40, 0, 0) * (base & seg), Pos(-x_end - 40, 0, 0) * (lid & seg)
    nxt_b, nxt_l = Pos(x_end, 0, 0) * (base & seg), Pos(x_end, 0, 0) * (lid & seg)
    show(hold, name="schalterhalter", quiet=True)
    show(hold, sw, *cable_path(), name="schalterhalter_mit_schalter",
         names=["Schalterhalter", "Schalter"] + [f"Kabel {i}" for i in range(len(cable_path()))],
         colors=["#e8e8e8", "#2b2b2b"] + ["#555555"] * 6, quiet=True)
    show(hold, sw, prev_b, prev_l, nxt_b, nxt_l, name="schalterhalter_im_kanal",
         names=["Schalterhalter", "Schalter", "Kanal davor", "Deckel davor", "Kanal danach", "Deckel danach"],
         colors=["#e8e8e8", "#2b2b2b", "#bfbfbf", "#f2f2f2", "#bfbfbf", "#f2f2f2"], alphas=[1, 1, 1, .6, 1, .6],
         quiet=True)
    print("alle Prüfungen OK" if all_ok else "PRÜFUNG FEHLGESCHLAGEN")
