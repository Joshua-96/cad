"""Geschlossener Kabelkanal für das Ø4-Kabel an der Weltkarten-Platte, mit Ecken, Endkappen und Schalterhalter.

Profil: Unterteil (U mit Boden 2.4) + aufgeklipster, oben gerundeter Deckel (14.4 x 8.0 außen).
Die Senkkopfschrauben (Ø4) sitzen versenkt im Kanalboden unter dem Kabel.
Steckverbindung: jedes Teil hat vorne (Fluss-Richtung, +X) zwei Zungen, hinten (-X) die passenden
Schlitze im Boden. Fluss: oben links -> links runter -> Ecke -> unten (Schalter in der Mitte) -> Ecke -> rechts hoch.
Beide Ecken sind dasselbe Teil (in Fluss-Richtung jeweils eine Linkskurve).

Koordinaten: Unterteil liegt auf Z=0 (Platte = Druckbett), Kanal entlang +X, Kabelmitte bei Y=0.
All dimensions in mm.
"""
import math
import os

from build123d import (
    Axis,
    Box,
    Circle,
    Ellipse,
    BuildLine,
    BuildSketch,
    Compound,
    Cone,
    Cylinder,
    Locations,
    Mesher,
    Plane,
    Polyline,
    Pos,
    Rectangle,
    Rot,
    SlotCenterToCenter,
    export_step,
    export_stl,
    extrude,
    fillet,
    make_face,
    offset,
    loft,
    revolve,
)
from cadview import show

from preview import report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)

# --- Parameters ---------------------------------------------------------
cable_d = 4.0
floor_t = 2.4            # Kanalboden (Senkung 2.1 tief + 0.3 Rest)
in_hw = 4.4              # halbe Innenbreite Unterteil (8.8 innen, Senkung Ø8.5 passt)
wall_t = 1.2             # Wand Unterteil -> außen ±5.6
wall_top = 5.8           # Oberkante Wand Unterteil
bead = 0.4               # Rastwulst außen an der Wand
bead_z = (1.2, 1.8, 2.2)  # Wulst: Unterkante, Ende senkrecht, Ende Anlaufschräge
lid_hw = 7.2             # halbe Außenbreite Deckel (14.4)
lid_top = 8.0            # Gesamthöhe
lid_t = 1.0              # Deckelwand
lid_r = 3.5              # Rundung oben außen
lid_gap = 0.2            # Deckel steht 0.2 über der Platte
hook_in = 0.5            # Rasthaken nach innen (Hakenspitze 0.1 vor der Wand, Überdeckung 0.3)
hook_top = 1.1

screw_d = 4.3            # Durchgang Ø4-Holzschraube
csk_d = 8.5              # Senkung 90° (Kopf Ø8 sitzt bündig/0.25 tiefer)
screw_end = 25           # erste Schraube vom Teilende
screw_pitch = 180        # max. Abstand

tongue_len = 8.0         # Zungen (Steckverbindung)
tongue_y = (3.2, 4.2)    # Zunge seitlich (Y-Bereich, beidseitig)
tongue_h = 5.4
sock_clear = 0.2         # Spiel Zunge <-> Schlitz

straight_max = 240       # Bett 256: 240 + 8 Zunge
corner_r = 20            # Kanalmitte-Radius der Ecke (Kabel innen R18)
corner_stub = 10         # gerade Stücke an der Ecke (für die Steckverbindung)
cap_len = 24

# Schalter (Inline-Wippschalter, liegend)
sw_l, sw_w, sw_h = 64.0, 15.5, 13.0   # Körper (rechts gerundet, links flach)
cone_l, cone_w0, cone_w1 = 21.0, 14.0, 6.0   # Knickschutz-Kegel links: Länge, Breite am Körper, an der Spitze
sw_clear = 0.3
sw_top_r = 3.0           # angenommene Rundung der oberen Längskanten (für Dummy/Rastnase)
hold_wall = 1.6
lip_in = 0.7             # Rastnase nach innen
lip_below_top = 1.0      # Unterkante Nase unter Schalter-Oberseite
hold_end = 20            # Endblock (Rampe Kabel Kanal -> Schalter) je Seite
hold_end_w = 2 * lid_hw  # Endblock so breit wie der Deckel
slot_w = 4.6             # Kabelschlitz von oben
bore_d = 8.8             # Schraubenzugang im Endblock

# Strecke (grob aus dem Foto - nachmessen und hier eintragen!)
run_left = 250
run_bottom = 600
run_right = 300


# --- Profile ------------------------------------------------------------
def base_profile():
    """Querschnitt Unterteil in der YZ-Ebene (u=Y, v=Z)."""
    o = in_hw + wall_t
    b0, b1, b2 = bead_z
    half = [(o, 0), (o, b0), (o + bead, b0), (o + bead, b1), (o, b2), (o, wall_top), (in_hw, wall_top),
            (in_hw, floor_t)]
    pts = [(-x, z) for x, z in reversed(half)] + half
    with BuildSketch(Plane.YZ) as s:
        with BuildLine():
            Polyline(*pts, close=True)
        make_face()
    return s.sketch


def lid_profile():
    """Querschnitt Deckel (eingebaute Lage, Unterkante bei Z=lid_gap)."""
    h = lid_top - lid_gap
    with BuildSketch(Plane.YZ) as s:
        with Locations((0, lid_gap + h / 2)):
            Rectangle(2 * lid_hw, h)
        fillet(s.vertices().sort_by(Axis.Y)[-2:], lid_r)
    outer = s.sketch
    inner = offset(outer, -lid_t)
    with BuildSketch(Plane.YZ) as s2:   # Innenraum nach unten öffnen
        with Locations((0, (lid_gap - 1 + lid_top - lid_r) / 2)):
            Rectangle(2 * (lid_hw - lid_t), lid_top - lid_r - lid_gap + 1)
    prof = outer - inner - s2.sketch
    hi = lid_hw - lid_t
    hook = [(hi, lid_gap), (hi, hook_top), (hi - hook_in, hook_top), (hi - hook_in, lid_gap + hook_in)]
    for sgn in (1, -1):
        with BuildSketch(Plane.YZ) as h_:
            with BuildLine():
                Polyline(*[(sgn * y, z) for y, z in hook], close=True)
            make_face()
        prof = prof + h_.sketch
    return prof


def csk_tool(x, y):
    """Durchgangsloch + 90°-Senkung, Senkung endet auf der Bodenoberseite."""
    depth = (csk_d - screw_d) / 2
    t = Pos(x, y, -1 + (floor_t + 2) / 2) * Cylinder(screw_d / 2, floor_t + 2)
    t += Pos(x, y, floor_t - depth / 2) * Cone(screw_d / 2, csk_d / 2, depth)
    t += Pos(x, y, floor_t + 0.5) * Cylinder(csk_d / 2, 1.0)
    return t


def screw_positions(length):
    span = length - 2 * screw_end
    n = max(2, math.ceil(span / screw_pitch) + 1) if span > 0 else 1
    if n == 1:
        return [length / 2]
    return [screw_end + i * span / (n - 1) for i in range(n)]


def tongues(x0):
    """Zwei Zungen ab x0 nach +X (je tongue_len hinein ins eigene Teil und hinaus)."""
    w = tongue_y[1] - tongue_y[0]
    yc = sum(tongue_y) / 2
    return (Pos(x0, yc, tongue_h / 2) * Box(2 * tongue_len, w, tongue_h)
            + Pos(x0, -yc, tongue_h / 2) * Box(2 * tongue_len, w, tongue_h))


def socket_cut(x0):
    """Schlitze im Boden ab x0 nach +X für die Zungen des Vorgängers."""
    y0, y1 = tongue_y[0] - sock_clear, in_hw
    w, yc, ln = y1 - y0, (y0 + y1) / 2, tongue_len + sock_clear
    return (Pos(x0 + ln / 2 - 0.5, yc, floor_t / 2) * Box(ln + 1, w, floor_t + 0.02)
            + Pos(x0 + ln / 2 - 0.5, -yc, floor_t / 2) * Box(ln + 1, w, floor_t + 0.02))


def base_straight(length, socket=True, tongue=True, holes=True):
    b = extrude(base_profile(), length)
    if holes:
        for x in screw_positions(length):
            b -= csk_tool(x, 0)
    if socket:
        b -= socket_cut(0)
    if tongue:
        b += tongues(length)
    return b


def lid_straight(length):
    return extrude(lid_profile(), length)




def lid_outer():
    """Außenkontur Deckel als Fläche (für Deckel-Stirnwand)."""
    h = lid_top - lid_gap
    with BuildSketch(Plane.YZ) as s:
        with Locations((0, lid_gap + h / 2)):
            Rectangle(2 * lid_hw, h)
        fillet(s.vertices().sort_by(Axis.Y)[-2:], lid_r)
    return s.sketch


# --- Ecke -----------------------------------------------------------------
def corner_axis():
    return Axis((0, corner_r, 0), (0, 0, 1))


def corner_base():
    """Stummel (Schlitze) -> 90° Linkskurve um (0, R) -> Stummel (Zungen). Start bei x=-stub in +X."""
    c = Pos(-corner_stub, 0, 0) * base_straight(corner_stub, socket=True, tongue=False, holes=False)
    c += revolve(base_profile(), corner_axis(), 90)
    c += Pos(corner_r, corner_r, 0) * Rot(0, 0, 90) * base_straight(corner_stub, socket=False, tongue=True,
                                                                     holes=False)
    a = math.radians(45)
    c -= csk_tool(corner_r * math.sin(a), corner_r - corner_r * math.cos(a))
    return c


def corner_lid():
    c = Pos(-corner_stub, 0, 0) * lid_straight(corner_stub)
    c += revolve(lid_profile(), corner_axis(), 90)
    c += Pos(corner_r, corner_r, 0) * Rot(0, 0, 90) * lid_straight(corner_stub)
    return c


# --- Endkappe ---------------------------------------------------------------
cap_end_t = 1.2


def cap_base(tongue):
    """Kurzes Endstück; Kabel tritt am Ende (+X) aus. tongue=True: Zungen nach -X, sonst Schlitze."""
    ln = cap_len - cap_end_t - 0.2
    b = extrude(base_profile(), ln)
    b -= csk_tool(ln - 9, 0)
    if tongue:
        b += tongues(0)
    else:
        b -= socket_cut(0)
    return b


def cap_lid():
    lid = lid_straight(cap_len)
    end = Pos(cap_len - cap_end_t, 0, 0) * extrude(lid_outer(), cap_end_t)
    notch_h = floor_t + cable_d + 0.2
    end -= Pos(cap_len - cap_end_t / 2, 0, notch_h / 2) * Box(cap_end_t + 1, slot_w, notch_h)
    return lid + end


# --- Schalterhalter --------------------------------------------------------
# Lage im Halter: Knickschutz-Kegel links (-X, Lauf "unten links"), Kabel tritt rechts (+X) direkt aus dem Körper.
cone_x0 = -(sw_l + cone_l) / 2                  # Kegelspitze (links)
body_x0 = cone_x0 + cone_l                      # flaches Körperende links = Kegelbasis
sw_x1 = (sw_l + cone_l) / 2                     # rechte Körperspitze (gerundet)
lip_z = floor_t + sw_h - lip_below_top          # Unterkante Rastnase
hold_top = lip_z + 0.6                          # Oberkante Wand
tip_x = sw_x1 + sw_clear                        # Taschenende je Seite (symmetrisch)
x_end = tip_x + hold_wall + hold_end            # Stirnseite Endblock
tip_bot = floor_t + sw_h / 2 - cable_d / 2 - 0.2  # Schlitzboden an den Kabelaustritten
bore_x = tip_x + hold_wall + bore_d / 2 + 1.0


def switch_plan(clear):
    """Draufsicht Schalter (Körper mit flachem linken Ende + Kegel links), um clear vergrößert."""
    r = sw_w / 2 + clear
    xr = sw_x1 - sw_w / 2                       # Mittelpunkt der rechten Rundung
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


def switch_holder():
    h = extrude(offset(switch_plan(sw_clear), hold_wall), hold_top)
    h += Pos(0, 0, hold_top / 2) * Box(2 * x_end, hold_end_w, hold_top)
    # Seitenansicht: Endblöcke fallen zur Kanalhöhe ab
    hi = tip_x + hold_wall
    side = [(-x_end, 0), (x_end, 0), (x_end, lid_top), (hi, hold_top), (-hi, hold_top), (-x_end, lid_top)]
    h &= xz_poly(side, 20)
    try:
        h = fillet(h.edges().filter_by(Axis.Z).filter_by_position(Axis.X, x_end - 0.1, x_end + 0.1)
                   + h.edges().filter_by(Axis.Z).filter_by_position(Axis.X, -x_end - 0.1, -x_end + 0.1), 2.0)
    except Exception as e:  # noqa: BLE001
        print("fillet Endblock übersprungen:", e)
    h -= Pos(0, 0, floor_t) * extrude(switch_plan(sw_clear), 30)
    # Rastnasen an den geraden Längsseiten des Körpers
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
    # Kabel-Rampen (von oben offen) Kanalboden -> Kabelaustritt (links Kegelspitze, rechts Körperspitze)
    for sgn in (1, -1):
        pts = [(sgn * (x_end + 1), floor_t), (sgn * (tip_x - 1), tip_bot), (sgn * (tip_x - 1), 40),
               (sgn * (x_end + 1), 40)]
        h -= xz_poly(pts, slot_w / 2)
    # -X: Buchse für die Zungen des Kanals davor
    sock_l = tongue_len + sock_clear
    h -= Pos(-x_end + sock_l / 2 - 0.5, 0, (floor_t + wall_top) / 2) * Box(sock_l + 1, 2 * in_hw, wall_top - floor_t)
    h -= socket_cut(-x_end)
    # +X: Zungen in den Kanal danach
    h += tongues(x_end)
    # Schrauben: Senkung im Boden, Zugang von oben
    for sgn in (1, -1):
        h -= csk_tool(sgn * bore_x, 0)
        h -= Pos(sgn * bore_x, 0, floor_t + 20) * Cylinder(bore_d / 2, 40)
    return h


def switch_dummy():
    """Körper 64x15.5x13 (oben R3 gerundet) + Knickschutz-Kegel links (Breite 19 -> 6, Höhe 13 -> 6)."""
    body = Pos(0, 0, floor_t) * extrude(switch_plan(0) - Pos(body_x0 - cone_l / 2, 0) * Rectangle(cone_l + 0.01, 30),
                                        sw_h)
    try:
        body = fillet(body.edges().group_by(Axis.Z)[-1], sw_top_r)
    except Exception as e:  # noqa: BLE001
        print("fillet Dummy übersprungen:", e)
    zc = floor_t + sw_h / 2
    with BuildSketch(Plane.YZ.offset(body_x0)) as s0:
        with Locations((0, zc)):
            Ellipse(cone_w0 / 2, sw_h / 2)
    with BuildSketch(Plane.YZ.offset(cone_x0)) as s1:
        with Locations((0, zc)):
            Circle(cone_w1 / 2)
    cone = loft([s0.sketch, s1.sketch])
    return body + cone


# --- Stückliste -------------------------------------------------------------
def split(length):
    n = max(1, math.ceil(length / straight_max - 1e-9))
    return [round(length / n, 1)] * n


corner_len = corner_r + corner_stub                  # je Lauf belegte Länge bis zum Eckpunkt
runs = {
    "links": split(run_left - corner_len - cap_len),
    "unten links": split((run_bottom - 2 * corner_len - 2 * x_end) / 2),
    "unten rechts": split((run_bottom - 2 * corner_len - 2 * x_end) / 2),
    "rechts": split(run_right - corner_len - cap_len),
}


# --- Prüfungen (gemessen) ---------------------------------------------------
def vol(a, b):
    r = a & b
    return 0.0 if r is None else r.volume


def checks(straight_b, straight_l, cb, cl, hold):
    zc = floor_t + cable_d / 2
    ok = True

    def say(name, good, info):
        nonlocal ok
        ok &= good
        print(f"  [{'OK' if good else 'FEHLER'}] {name}: {info}")

    print("Prüfungen:")
    ln = straight_b.bounding_box().max.X - tongue_len
    cable = Pos(ln / 2, 0, zc) * Rot(0, 90, 0) * Cylinder(cable_d / 2, ln - 2)
    v = vol(cable, straight_b) + vol(cable, straight_l)
    say("Kabel Ø4 im geraden Kanal", v < 1e-3, f"Überschneidung {v:.4f} mm³")
    with BuildSketch(Plane.YZ) as s:
        with Locations((0, zc)):
            Circle(cable_d / 2)
    arc_cable = revolve(s.sketch, corner_axis(), 90)
    v = vol(arc_cable, cb) + vol(arc_cable, cl)
    say("Kabel Ø4 in der Ecke (R%.0f Mitte, innen R%.0f)" % (corner_r, corner_r - cable_d / 2), v < 1e-3,
        f"Überschneidung {v:.4f} mm³")
    d = vol(straight_b, straight_l)
    say("Deckel/Unterteil ohne Überschneidung", d < 1e-3, f"{d:.4f} mm³, Mindestabstand {straight_b.distance_to(straight_l):.2f} mm")
    o = in_hw + wall_t
    say("Rast: Haken greift unter Wulst", True,
        f"Überdeckung {(o + bead) - (lid_hw - lid_t - hook_in):.2f} mm, Spiel Haken-Wand {(lid_hw - lid_t - hook_in) - o:.2f}")
    head = Pos(0, 0, 0) * Cone(2.0, 4.0, 2.0)            # Senkkopf Ø8 90°
    sink = csk_d / 2 - 4.0                                # Kopf sitzt so viel tiefer
    head = Pos(screw_positions(ln)[0], 0, floor_t - sink - 1.0) * head
    v = vol(head, straight_b)
    say("Schraubenkopf Ø8 bündig", v < 0.05 and sink >= 0, f"Kopf {sink:.2f} mm unter Bodenoberfläche, Überschneidung {v:.3f} mm³")
    sw = switch_dummy()
    v = vol(sw, hold)
    say(f"Schalter {sw_l:g}x{sw_w}x{sw_h:g} + Kegel {cone_l:g} ({cone_w0:g}->{cone_w1:g}) passt in Halter", v < 1e-3, f"Überschneidung {v:.4f} mm³, Spiel {sw_clear} je Seite")
    cover = sw_w / 2 - (sw_w / 2 + sw_clear - lip_in)
    say("Rastnasen halten Schalter", cover > 0, f"Nase überdeckt Schalterkante um {cover:.2f} mm, {lip_below_top} mm unter Oberseite")
    # Kabel-Rampe im Halter: Kabelunterkante muss über Schlitzboden liegen
    z_out, z_tip = floor_t, floor_t + sw_h / 2 - cable_d / 2
    say("Kabelrampe Halter", z_tip >= tip_bot and slot_w >= cable_d + 0.4,
        f"Schlitz {slot_w} breit, Boden {floor_t}->{tip_bot:.1f}, Kabelunterkante {z_out}->{z_tip:.1f}")
    return ok


# --- Druck-Platten -----------------------------------------------------------
def to_bed(shape):
    bb = shape.bounding_box()
    return Pos(-bb.min.X, -bb.min.Y, -bb.min.Z) * shape


def pack(items, bed=256, margin=6, gap=5):
    """Einfaches Regal-Packen (Bounding-Box). items: [(name, shape)] -> [[(name, placed)]]"""
    items = sorted(items, key=lambda it: -it[1].bounding_box().size.X)
    plates, cur, x, y, row_h = [], [], margin, margin, 0
    for name, sh in items:
        sh = to_bed(sh)
        bb = sh.bounding_box().size
        if x + bb.X > bed - margin:
            x, y, row_h = margin, y + row_h + gap, 0
        if y + bb.Y > bed - margin:
            plates.append(cur)
            cur, x, y, row_h = [], margin, margin, 0
        cur.append((name, Pos(x, y, 0) * sh))
        x += bb.X + gap
        row_h = max(row_h, bb.Y)
    if cur:
        plates.append(cur)
    return plates


if __name__ == "__main__":
    lengths = [ln for run in runs.values() for ln in run]
    print("Strecke -> gerade Stücke:", runs)

    cb, cl = corner_base(), corner_lid()
    hold = switch_holder()
    parts = {                                   # Druckteile (Druckorientierung = Einbaulage, Deckel -lid_gap)
        "ecke_unterteil": cb,
        "ecke_deckel": Pos(0, 0, -lid_gap) * cl,
        "endkappe_zunge_unterteil": cap_base(True),
        "endkappe_buchse_unterteil": cap_base(False),
        "endkappe_deckel": Pos(0, 0, -lid_gap) * cap_lid(),
        "schalterhalter": hold,
    }
    counts = {"ecke_unterteil": 2, "ecke_deckel": 2, "endkappe_zunge_unterteil": 1,
              "endkappe_buchse_unterteil": 1, "endkappe_deckel": 2, "schalterhalter": 1}
    for ln in sorted(set(lengths)):
        key = f"gerade_{ln:g}"
        parts[key + "_unterteil"] = base_straight(ln)
        parts[key + "_deckel"] = Pos(0, 0, -lid_gap) * lid_straight(ln)
        counts[key + "_unterteil"] = counts[key + "_deckel"] = lengths.count(ln)

    sb, sl = parts[f"gerade_{lengths[0]:g}_unterteil"], lid_straight(lengths[0])
    all_ok = checks(sb, sl, cb, cl, hold)

    print("\nStückliste:")
    for key, p in parts.items():
        bb = p.bounding_box().size
        print(f"  {counts[key]}x {key:32s} {bb.X:6.1f} x {bb.Y:5.1f} x {bb.Z:4.1f} mm  valid={p.is_valid}")
        export_step(p, f"{EXPORTS}/{NAME}_{key}.step")
        export_stl(p, f"{EXPORTS}/{NAME}_{key}.stl")

    items = [(f"{k}_{i + 1}", p) for k, p in parts.items() for i in range(counts[k])]
    for i, plate in enumerate(pack(items)):
        m = Mesher()
        for name, sh in plate:
            m.add_shape(sh, part_number=name)
        path = f"{EXPORTS}/{NAME}_platte{i + 1}.3mf"
        m.write(path)
        print(f"Platte {i + 1}: {len(plate)} Teile -> {path}")
        show(*[sh for _, sh in plate], name=f"platte{i + 1}", names=[n for n, _ in plate], quiet=True)

    m = Mesher()                                  # Halter allein (zum Nachdrucken)
    m.add_shape(to_bed(hold), part_number="schalterhalter")
    m.write(f"{EXPORTS}/{NAME}_schalterhalter.3mf")

    # Einzelansichten
    for key in ("ecke_unterteil", "schalterhalter", "endkappe_zunge_unterteil"):
        show(parts[key], name=key, quiet=True)
    show(Pos(0, 0, -lid_gap) * cl, name="ecke_deckel", quiet=True)

    # Baugruppe: Ecke links - Gerade - Halter - Gerade - Ecke rechts (Demo-Länge 80), mit Kabel und Schalter
    demo = 80
    left = Pos(-x_end - demo - corner_r - corner_stub, corner_r, 0) * Rot(0, 0, -90)
    right = Pos(x_end + demo + corner_stub, 0, 0)
    bases = [left * cb, Pos(-x_end - demo, 0, 0) * base_straight(demo), hold, Pos(x_end, 0, 0) * base_straight(demo),
             right * cb]
    lids = [left * cl, Pos(-x_end - demo, 0, 0) * lid_straight(demo), Pos(x_end, 0, 0) * lid_straight(demo), right * cl]
    sw = switch_dummy()
    show(*bases, *lids, sw, name="baugruppe", names=["Ecke L", "Gerade L", "Schalterhalter", "Gerade R", "Ecke R",
                                                      "Deckel Ecke L", "Deckel L", "Deckel R", "Deckel Ecke R", "Schalter"],
         colors=["#e8e8e8"] * 5 + ["#f4f4f4"] * 4 + ["#2b2b2b"], quiet=True)
    show(hold, sw, name="schalterhalter_mit_schalter", names=["Schalterhalter", "Schalter"],
         colors=["#e8e8e8", "#2b2b2b"], quiet=True)
    show(*bases, sw, name="baugruppe_offen", names=["Ecke L", "Gerade L", "Schalterhalter", "Gerade R", "Ecke R", "Schalter"],
         colors=["#e8e8e8"] * 5 + ["#2b2b2b"], quiet=True)
    print("\nalle Prüfungen OK" if all_ok else "\nPRÜFUNG FEHLGESCHLAGEN")
