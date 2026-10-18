"""Connector link for the world map: flat bar with two square alignment pins.

Fits the underside pockets made by world_map.py (pocket 17 x 6.5 x 1.1 mm, pin holes 3.5 x 3.5,
1.2 mm deep, centres +-4.75 mm). Print flat, pins up. Glue into one piece, press the neighbour on.
"""
import os

import numpy as np
from build123d import Align, Axis, Box, BuildPart, Locations, chamfer, export_step, export_stl
from ocp_viewer import set_port, show

from preview import preview, report

HERE = os.path.dirname(os.path.abspath(__file__))

# --- parameters (mm) ---
PLATE_L, PLATE_W, PLATE_T = 16.6, 6.1, 1.0      # pocket 17 x 6.5 -> 0.2 mm clearance
PIN = 3.3                                        # hole 3.5 -> 0.1 mm clearance per side
PIN_H = 1.0                                      # hole depth 1.2
PIN_X = 4.75
TIP = 0.3

with BuildPart() as link:
    Box(PLATE_L, PLATE_W, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
    with Locations((-PIN_X, 0, PLATE_T), (PIN_X, 0, PLATE_T)):
        Box(PIN, PIN, PIN_H, align=(Align.CENTER, Align.CENTER, Align.MIN))
    chamfer(link.edges().group_by(Axis.Z)[-1], length=TIP)

part = link.part
part.label = "verbinder"

if __name__ == "__main__":
    report(part)
    set_port(3939)
    show(part)
    preview(part, "verbinder")
    os.makedirs(os.path.join(HERE, "exports"), exist_ok=True)
    export_step(part, os.path.join(HERE, "exports", "verbinder.step"))
    export_stl(part, os.path.join(HERE, "exports", "verbinder.stl"))
    verts, tris = part.tessellate(0.01)
    v = np.array([(p.X, p.Y, p.Z) for p in verts], dtype=np.float32)
    np.savez(os.path.join(HERE, "exports", "verbinder.npz"), v=v, f=np.array(tris, dtype=np.int32))
