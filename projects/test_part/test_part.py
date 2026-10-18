import os

from build123d import Axis, Box, BuildPart, GridLocations, Hole, Locations, chamfer, export_step, export_stl, fillet
from ocp_viewer import show, set_port

from preview import preview

set_port(3939)

# Parameters (mm)
length, width, thickness = 60, 40, 8
hole_d = 5
fillet_r = 4

with BuildPart() as plate:
    Box(length, width, thickness)
    fillet(plate.edges().filter_by(Axis.Z), radius=fillet_r)
    with Locations(plate.faces().sort_by(Axis.Z)[-1]):
        with GridLocations(length - 16, width - 16, 2, 2):
            Hole(hole_d / 2)
    chamfer(plate.edges().group_by(Axis.Z)[-1], length=0.8)

show(plate)
preview(plate, "test_part")
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")
os.makedirs(EXPORTS, exist_ok=True)
export_step(plate.part, os.path.join(EXPORTS, "test_part.step"))
export_stl(plate.part, os.path.join(EXPORTS, "test_part.stl"))
