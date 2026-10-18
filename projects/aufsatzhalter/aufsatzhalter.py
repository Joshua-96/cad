"""Aufsatzhalter — wird unter das Regalbrett geschraubt, Bosch-Unlimited-Aufsätze
(Serie 6/7/8) hängen nach unten und rasten wie am Sauger ein.

v3: Zapfen nach dem Original-Stutzen (Foto mit Zollstock): Ø35, 59 lang ab Wurzel,
Rasttasche mit senkrechter Wand bei 39 statt Nut mit Mini-Nocken. Die Wurzel ist ein
Kragen, auf dem der Rand der Aufsatz-Öffnung aufsitzt; darin ein Schlitz für die Nase
(~15 lang), die jeder Aufsatz gegenüber der Taste hat (v1: Nase stieß auf die Platte).
Koordinaten = Druckorientierung: Platte auf dem Bett (z<0), Zapfen nach oben.
Montiert: Platte oben am Brett, Zapfen zeigen nach unten. Taste/Tasche = Vorderseite (-Y).
All dimensions in mm.
"""
import os
import sys

from build123d import (
    Align,
    Axis,
    Box,
    BuildSketch,
    Circle,
    Compound,
    Cone,
    Cylinder,
    Keep,
    Part,
    Plane,
    Polygon,
    Pos,
    Rectangle,
    Rot,
    export_step,
    import_step,
    export_stl,
    extrude,
    fillet,
)
from ocp_viewer import show, set_port

from preview import preview, report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")

# --- Parameters ---------------------------------------------------------
n_pegs = int(sys.argv[1]) if len(sys.argv) > 1 else 3  # Anzahl Aufsätze (python aufsatzhalter.py 1 -> Teststück)
# Achsabstände und Belegung je Leistenlänge. Bodendüse <-> Bodendüse 120 (~20 mm Luft, Dicke nur geschätzt),
# kleiner Aufsatz (Fugendüse) daneben 95. Die 3er-Leiste (283 mm) passt nur diagonal aufs 256er Bett.
LAYOUTS = {
    1: ([], ["boden"]),
    2: ([120], ["boden", "boden"]),
    3: ([95, 120], ["fuge", "boden", "boden"]),
}
peg_gaps, slots = LAYOUTS[n_pegs]
bed = 256
peg_rot = 45            # Zapfen um die Hochachse gedreht -> Bodendüsen hängen schräg versetzt nebeneinander

# Zapfen (Nachbau des Original-Stutzens, gemessen ab dessen Wurzel = Auflage der Aufsatz-Öffnung)
peg_r = 17.5            # Außenradius (Ø35)
peg_len = 59            # Wurzel -> Spitze
bore_r = 13.5           # hohl
bore_flat = 12.0        # Innen abgeflacht auf Taschenseite (3 mm Wand unter der Tasche)
pocket_w = 12           # Rasttasche (Vorderseite -Y), Haken fällt hinein
pocket_r = 15.0         # Taschengrund (2.5 tief)
catch_z = 39            # Rastwand, senkrecht (ab Wurzel)
pocket_flat = 5         # ebener Grund vor der Wand
pocket_z0 = 26          # hier läuft die Rampe aus der Oberfläche
tip_r = 15.75           # Einführschräge: Radius an der Spitze
lead_len = 9
lead_start = 14         # ab Spitze gemessen
# Spitze 45° schräg wie am Sauger: die Ebene schneidet die Oberkante bei bevel_off (Tastenseite) und fällt zur
# Nasenseite um ~30 mm ab -> Platz für die Verjüngung in Rohr und Bodendüse (Kabelführung)
bevel_off = -12

# Kragen = Wurzel des Stutzens; darin der Schlitz für die Nase gegenüber der Taste (+Y)
seat = 16               # Kragenhöhe = Taschentiefe für die Nase (15 lang + 1 Luft)
collar_r = 22           # Auflagefläche für den Rand der Aufsatz-Öffnung
nose_slot_w = 22        # Schlitzbreite (Nase ~20)
slot_funnel = 2.5       # 45°-Einführtrichter oben am Schlitz
cheek_t = 3             # Führungswangen neben dem Schlitz
guide_y1 = 28           # Wangen reichen bis hier nach hinten (Nase ~19.75..26.75)
nose_w, nose_t = 20, 7  # Nase (nur für die Freiraum-Prüfung): Breite, Dicke
nose_gap = 2            # Nase steht so weit außerhalb der Aufsatz-Bohrung (r=17.75)

# Montageplatte
plate_t = 6
plate_d = 64            # Tiefe: gedrehte Führungswangen (bis ~30 ab Achse) + Rand
side_margin = 34        # Zapfenachse -> Außenkante
end_screw_off = 27.5    # äußere Schrauben: Abstand zur Zapfenachse (Kopf frei vom Kragen)
edge_r = 5
screw_d = 4.5           # 4-mm-Spanplattenschraube, Senkkopf
screw_head_d = 9

# Mock Bodendüse (nur für die Kollisionsprüfung), grob aus Foto 4 mit Zollstock, ab Öffnungskante gemessen.
# Liegt wie im Foto: Breite quer zur Tastenrichtung, Sohle auf der Nasenseite (+Y).
bd_sock_r, bd_sock_len = 23, 77     # Anschlussrohr Ø46
bd_bore_r = 17.75
bd_neck_r, bd_neck_end = 33, 105    # Verdickung bis zum Gelenk
bd_fork_w, bd_fork_t = 75, 60       # Gelenk
bd_wing_w, bd_wing_t = 140, 25      # Flügel/Stützen neben dem Gelenk (auf der Sohlenseite)
bd_head_z = 160                     # Düsenkörper beginnt hier
bd_head_w, bd_head_t, bd_head_d = 268, 60, 130  # Breite gemessen; Dicke und Tiefe geschätzt

# --- Derived ------------------------------------------------------------
L = seat + peg_len
width = sum(peg_gaps) + 2 * side_margin
peg_xs = [sum(peg_gaps[:i]) - sum(peg_gaps) / 2 for i in range(n_pegs)]
screw_xs = [(a + b) / 2 for a, b in zip(peg_xs, peg_xs[1:])]
screw_xs += [peg_xs[0] - end_screw_off, peg_xs[-1] + end_screw_off]


def make_peg() -> Part:
    peg = Cylinder(peg_r, L, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # Rasttasche: Rampe ab pocket_z0, ebener Grund, senkrechte Rastwand bei catch_z
    # (die Wand druckt als 12-mm-Brücke zwischen den Taschenwänden -> scharfe Kante)
    ramp = (peg_r - pocket_r) / (catch_z - pocket_flat - pocket_z0)
    with BuildSketch(Plane.YZ) as s:
        Polygon((-peg_r - 1, seat + catch_z), (-pocket_r, seat + catch_z), (-pocket_r, seat + catch_z - pocket_flat),
                (-peg_r - 1, seat + pocket_z0 - 1 / ramp), align=None)
    peg -= extrude(s.sketch, amount=pocket_w / 2, both=True)
    # Einführschräge an der Spitze (Hüllkörper)
    env = Cylinder(peg_r + 5, L - lead_start, align=(Align.CENTER, Align.CENTER, Align.MIN))
    env += Pos(0, 0, L - lead_start) * Cone(peg_r + 0.7, tip_r, lead_len,
                                            align=(Align.CENTER, Align.CENTER, Align.MIN))
    env += Pos(0, 0, L - lead_start + lead_len) * Cylinder(tip_r, lead_start - lead_len + 1,
                                                           align=(Align.CENTER, Align.CENTER, Align.MIN))
    peg = peg & env
    # Kragen mit Nasenschlitz; Wangen links/rechts der Nase drehen den Aufsatz in Position,
    # bevor der Haken die Tasche erreicht (Nase greift ab 15 mm vor dem Aufsitzen)
    hw = nose_slot_w / 2
    collar = Cylinder(collar_r, seat, align=(Align.CENTER, Align.CENTER, Align.MIN))
    collar += Pos(0, guide_y1 / 2, seat / 2) * Box(nose_slot_w + 2 * cheek_t, guide_y1, seat)
    collar -= Pos(0, peg_r + collar_r, seat / 2) * Box(nose_slot_w, 2 * collar_r, seat + 2)
    # Einführtrichter oben am Schlitz: verdrehter Aufsatz gleitet mit der Nase hinein
    with BuildSketch(Plane.XZ) as s:
        Polygon((-hw, seat - slot_funnel), (hw, seat - slot_funnel), (hw + slot_funnel, seat),
                (hw + slot_funnel, seat + 1), (-hw - slot_funnel, seat + 1), (-hw - slot_funnel, seat), align=None)
    funnel = extrude(s.sketch, amount=2 * collar_r, both=True)
    collar -= funnel & Pos(0, peg_r + collar_r, seat / 2) * Box(4 * collar_r, 2 * collar_r, seat + 2)
    peg += collar
    # Bohrung mit Abflachung auf Taschenseite
    bore_sk = Circle(bore_r) - Pos(0, -bore_flat - 10) * Rectangle(40, 20)
    peg -= Pos(0, 0, 2) * extrude(bore_sk, amount=L)
    # Schräganschnitt der Spitze, tief auf der Nasenseite (+Y), wie Sauger-Stutzen
    peg = peg.split(Plane(origin=(0, bevel_off, L), z_dir=(0, 1, 1)), keep=Keep.BOTTOM)
    return peg


peg = make_peg()

plate = Pos(0, 0, -plate_t / 2) * Box(width, plate_d, plate_t)
plate = fillet(plate.edges().filter_by(Axis.Z), edge_r)
part = plate
for x in peg_xs:
    part += Pos(x, 0, 0) * Rot(0, 0, peg_rot) * peg

# Senkkopflöcher (Senkung auf der Zapfenseite, Schraube von unten ins Brett)
cs_depth = (screw_head_d - screw_d) / 2
for x in screw_xs:
    part -= Pos(x, 0, -plate_t - 1) * Cylinder(screw_d / 2, plate_t + 2,
                                               align=(Align.CENTER, Align.CENTER, Align.MIN))
    part -= Pos(x, 0, 0.01) * Cone(screw_d / 2, screw_head_d / 2 + 0.3, cs_depth + 0.3,
                                   align=(Align.CENTER, Align.CENTER, Align.MAX))

# Freiraum-Prüfung: Nase jedes Aufsatzes (gegenüber der Taste, +Y) darf nirgends anstoßen
nose = Pos(0, 17.75 + nose_gap + nose_t / 2, seat / 2) * Box(nose_w, nose_t, seat - 1)
hit = sum((part & (Pos(x, 0, 0) * Rot(0, 0, peg_rot) * nose)).volume for x in peg_xs)
assert hit < 1e-6, f"Nase stößt an: {hit:.2f} mm^3"


def make_floor_nozzle() -> Part:
    """Grobe Hüllform der Bodendüse, Öffnungskante bei z=0, aufgesteckt in Zapfenrichtung (+Z)."""
    def cyl(r, z0, z1):
        return Pos(0, 0, z0) * Cylinder(r, z1 - z0, align=(Align.CENTER, Align.CENTER, Align.MIN))

    def box(w, t, y, z0, z1):
        return Pos(0, y, z0) * Box(w, t, z1 - z0, align=(Align.CENTER, Align.CENTER, Align.MIN))

    m = cyl(bd_sock_r, 0, bd_sock_len) - cyl(bd_bore_r, -1, bd_sock_len - 1)
    m += Pos(0, 0, -seat) * nose
    m += cyl(bd_neck_r, bd_sock_len, bd_neck_end)
    m += box(bd_fork_w, bd_fork_t, 0, bd_neck_end, bd_head_z)
    m += box(bd_wing_w, bd_wing_t, bd_head_t / 2 - bd_wing_t / 2, bd_neck_end, bd_head_z)
    m += box(bd_head_w, bd_head_t, 0, bd_head_z, bd_head_z + bd_head_d)
    return m


# Virtuelle Montage: Aufsätze laut Belegung, Öffnung sitzt auf dem Kragen
FUGENDUESE = os.path.join(EXPORTS, "..", "..", "fugenduese", "exports", "fugenduese.step")  # Projekt fugenduese
MOCKS = {"boden": ("Bodendüse", make_floor_nozzle()), "fuge": ("Fugendüse", import_step(FUGENDUESE))}
mocks = [Pos(x, 0, seat + 0.01) * Rot(0, 0, peg_rot) * MOCKS[k][1] for x, k in zip(peg_xs, slots)]
labels = [f"{MOCKS[k][0]} {i + 1}" for i, k in enumerate(slots)]
for lab, m in zip(labels, mocks):
    v = (part & m).volume
    assert v < 1e-3, f"{lab} stößt an den Halter: {v:.1f} mm^3"
gaps = [a.distance_to(b) for a, b in zip(mocks, mocks[1:])]
assert all(g > 15 for g in gaps), f"Aufsätze zu dicht: Abstand {gaps} mm"
# Diagonal aufs Bett: Ausdehnung der verrundeten Platte unter 45°
diag = (width + plate_d - 4 * edge_r) / 2 ** 0.5 + 2 * edge_r
print(f"Bett: gerade {'passt' if width <= bed else 'zu lang'}, diagonal {diag:.0f} von {bed} mm")
assert diag <= bed - 5, "Leiste passt auch diagonal nicht aufs Bett"

# --- Output -------------------------------------------------------------
name = f"{NAME}_{n_pegs}"
set_port(3939)
# Viewer: montiert gezeigt (Platte oben unterm Brett, Düsen hängen nach unten)
up = Rot(180, 0, 0)
shelf = Pos(0, 0, 0.01) * Box(width + 120, 300, 18, align=(Align.CENTER, Align.CENTER, Align.MIN))
show(up * part, *[up * m for m in mocks], up * shelf,
     names=["Halter"] + labels + ["Brett"],
     alphas=[1] + [0.6] * n_pegs + [0.25])
y_ext = Compound(mocks).bounding_box()
print("Aufsätze: Luft", [round(g, 1) for g in gaps], "mm, reichen in y", round(y_ext.min.Y), "..", round(y_ext.max.Y),
      ", hängen", round(y_ext.max.Z), "mm unter dem Brett")
preview([("Halter", part)] + [(lab, m, "#9aa5b1", 0.6) for lab, m in zip(labels, mocks)],
        f"{NAME}_{n_pegs}_montage")
report(part)
preview(part, name)
os.makedirs(EXPORTS, exist_ok=True)
export_step(part, f"{EXPORTS}/{name}.step")
export_stl(part, f"{EXPORTS}/{name}.stl")
print("width", width, "peg_xs", peg_xs, "screw_xs", screw_xs)
