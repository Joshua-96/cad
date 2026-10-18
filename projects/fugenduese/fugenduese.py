"""Fugendüse für Bosch Unlimited (Serie 6/7/8) — passt auf den Stutzen nach
aufsatzhalter.py v3 (Ø35, Rasttasche mit senkrechter Wand bei 39 auf der Vorderseite -Y).

Rastung wie beim Original: Wippe in der Wand, gelagert auf zwei Torsionsstegen.
Haken (innen, Mundseite) fällt in die Rasttasche und greift hinter deren Wand,
ovale Taste (Düsenseite) drücken -> Haken hebt aus der Tasche. Gegenüber der Taste (+Y)
die Nase wie bei den Original-Aufsätzen: steht 15 über die Öffnung vor und steckt im
Schlitz des Halter-Kragens bzw. am Sauger (Verdrehschutz).

Koordinaten: Öffnung bei z=0, Spitze oben; gesteckt entspricht z der Höhe über der
Zapfen-Wurzel in aufsatzhalter.py (dort z - seat).
Druck: Nase nach unten aufs Bett, Stützen nur vom Bett (unter dem Öffnungsrand).
All dimensions in mm.  Empfohlen: PETG (Torsionsstege federn).
"""
import os

from build123d import (
    Align,
    Axis,
    BuildLine,
    BuildSketch,
    Cone,
    Cylinder,
    Locations,
    Plane,
    Polygon,
    Polyline,
    Rectangle,
    SlotOverall,
    Spline,
    export_step,
    export_stl,
    extrude,
    make_face,
    revolve,
)
from ocp_viewer import show, set_port

from preview import preview, report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")

# --- Parameters ---------------------------------------------------------
total_len = 160         # Gesamtlänge Öffnung -> Spitze
tip_od = 10             # Außen-Ø an der Spitze
tip_wall = 1.2

# Aufnahme (Gegenstück zum Ø35-Stutzen, 59 lang)
ri = 17.75              # Innenradius (0.25 Spiel auf Ø35)
ro = 20.75              # Außenradius Rastkörper
sock_len = 84           # gerader Rastkörper (Zapfen 59 + Wippe/Taste)
mouth_chamfer = 0.8

# Übergang + Rohr
neck_z = 110            # Ende des geschwungenen Übergangs
neck_ro = 7             # Rohr-Außenradius am Übergang
neck_wall = 1.4

# Rasttasche am Zapfen (aus aufsatzhalter.py, ab Wurzel): Rampe -> ebener Grund -> Wand
catch_z = 39            # senkrechte Rastwand
pocket_r = 15.0         # Taschengrund
pocket_flat_z = 34      # ebener Grund 34..39
pocket_slope = 8 / 2.5  # Rampe: dz pro dr (läuft bei r=17.5 / z=26 aus)

# Haken (fällt in die Tasche)
hook_z = catch_z - 0.3  # Rastkante, 0.3 Spiel zur Wand
hook_r = 15.7           # Haken-Innenfläche -> 1.8 von 2.5 Taschentiefe, 0.7 Luft zum Grund
hook_flat_z = 34.0      # ebener Teil; Rampe davor parallel zur Taschenrampe (0.67 Luft)
hook_w = 9.0            # Tasche 12 breit

# Wippe (Vorderseite -Y)
tongue_w = 9.0          # = Hakenbreite
slot_gap = 0.6          # Luft um die Wippe
pivot_z = 56            # Drehachse (Torsionsstege), 17 über der Rastkante
pivot_hw = 11           # Fenster für Stege -> Steglänge = pivot_hw - tongue_w/2
pivot_win = 6           # Fensterhöhe
bridge_w = 2.4          # Steg-Breite (axial)
bridge_t = 1.6          # Steg-Dicke (radial)
btn_z0, btn_z1 = 61, 79  # ovale Taste (oberhalb der Zapfenspitze bei 59)
btn_w = 14
btn_gap = 0.7
pad_h = 1.0             # Taste steht so weit vor

# Nase gegenüber der Taste (+Y), wie Original: 20 breit, 7 dick, 15 über die Öffnung
nose_w = 20
nose_y0 = ri + 2        # 2 mm außerhalb der Bohrung
nose_y1 = nose_y0 + 7
nose_len = 15
nose_up = 6             # gerader Teil oberhalb der Öffnung, darüber 45° zurück zum Rohr

# --- Body (revolved profile in r/z) -------------------------------------
tip_ro = tip_od / 2
tip_ri = tip_ro - tip_wall
neck_ri = neck_ro - neck_wall
taper = (neck_ro - tip_ro) / (total_len - neck_z)


def rz(r, z):
    return (r, 0, z)


with BuildLine() as prof:
    Polyline(rz(ri + mouth_chamfer, 0), rz(ro, 0), rz(ro, sock_len))
    Spline(rz(ro, sock_len), rz(neck_ro, neck_z), tangents=[rz(0, 1), rz(-taper, 1)])
    Polyline(rz(neck_ro, neck_z), rz(tip_ro, total_len), rz(tip_ri, total_len), rz(neck_ri, neck_z))
    Spline(rz(neck_ri, neck_z), rz(ri, sock_len), tangents=[rz(taper, -1), rz(0, -1)])
    Polyline(rz(ri, sock_len), rz(ri, mouth_chamfer), rz(ri + mouth_chamfer, 0))
body = revolve(make_face(prof.edges()), axis=Axis.Z)
bore = (Cylinder(ri, sock_len, align=(Align.CENTER, Align.CENTER, Align.MIN))
        + Cone(ri + mouth_chamfer, ri, mouth_chamfer, align=(Align.CENTER, Align.CENTER, Align.MIN)))

# Nase: unterhalb der Öffnung frei (Schlitz im Kragen), oberhalb an die Wand angeschlossen
with BuildSketch(Plane.YZ) as s:
    Polygon((nose_y0, -nose_len), (nose_y1, -nose_len), (nose_y1, nose_up), (15, nose_up + nose_y1 - 15),
            (15, 0), (nose_y0, 0), align=None)
body += extrude(s.sketch, amount=nose_w / 2, both=True) - bore


def prism(rects=(), slots=()):
    """Outline in X/Z (front view), extruded from y=0 towards -Y through the front wall."""
    with BuildSketch(Plane.XZ) as s:
        for x0, x1, z0, z1 in rects:
            with Locations(((x0 + x1) / 2, (z0 + z1) / 2)):
                Rectangle(x1 - x0, z1 - z0)
        for w, z0, z1 in slots:
            with Locations((0, (z0 + z1) / 2)):
                SlotOverall(z1 - z0, w, rotation=90)
    return extrude(s.sketch, amount=ro + 5)


# Wippe: reicht bis zur Öffnung (freies Ende liegt beim Druck auf der Stütze unter dem Rand)
tw = tongue_w / 2
slot_hw = tw + slot_gap
pz0, pz1 = pivot_z - pivot_win / 2, pivot_z + pivot_win / 2
cut = prism(
    rects=[(-slot_hw, slot_hw, -1, pz0), (-pivot_hw, pivot_hw, pz0, pz1), (-slot_hw, slot_hw, pz1, btn_z0 + 2)],
    slots=[(btn_w + 2 * btn_gap, btn_z0 - btn_gap, btn_z1 + btn_gap)],
)
tongue = body & prism(rects=[(-tw, tw, -1, btn_z0 + 3)], slots=[(btn_w, btn_z0, btn_z1)])
bridges = (body & prism(rects=[(-pivot_hw - 1, pivot_hw + 1, pivot_z - bridge_w / 2, pivot_z + bridge_w / 2)])
           & Cylinder(ri + bridge_t, total_len, align=(Align.CENTER, Align.CENTER, Align.MIN)))
part = body - cut + tongue + bridges

# Haken innen an der Wippe: Rampe zur Öffnung hin (parallel zur Taschenrampe), scharfe Kante bei hook_z
ramp_z0 = hook_flat_z - (ri + 0.5 - hook_r) * pocket_slope
with BuildSketch(Plane.YZ) as s:
    Polygon((-ri - 0.5, ramp_z0), (-ri - 0.5, hook_z), (-hook_r, hook_z), (-hook_r, hook_flat_z), align=None)
part += extrude(s.sketch, amount=hook_w / 2, both=True)

# Erhabene ovale Taste
pad_shell = (Cylinder(ro + pad_h, total_len, align=(Align.CENTER, Align.CENTER, Align.MIN))
             - Cylinder(ro - 0.3, total_len, align=(Align.CENTER, Align.CENTER, Align.MIN)))
part += pad_shell & prism(slots=[(btn_w - 2, btn_z0 + 1, btn_z1 - 1)])

# --- Output -------------------------------------------------------------
set_port(3939)
show(part)
report(part)
preview(part, NAME)
os.makedirs(EXPORTS, exist_ok=True)
export_step(part, f"{EXPORTS}/{NAME}.step")
export_stl(part, f"{EXPORTS}/{NAME}.stl")
