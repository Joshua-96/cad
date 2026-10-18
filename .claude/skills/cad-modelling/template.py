"""<Part name> — <one-line purpose>. All dimensions in mm."""
import os

from build123d import Box, BuildPart, export_step, export_stl  # explicit imports (flake8), extend as needed
from ocp_viewer import show, set_port

from preview import preview, report

NAME = os.path.splitext(os.path.basename(__file__))[0]
EXPORTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "exports")   # projects/<project>/exports

# --- Parameters ---------------------------------------------------------
length = 60
width = 40
height = 8

# --- Model --------------------------------------------------------------
with BuildPart() as part:
    Box(length, width, height)

# --- Output -------------------------------------------------------------
set_port(3939)
show(part)
report(part)
preview(part, NAME)
os.makedirs(EXPORTS, exist_ok=True)
export_step(part.part, os.path.join(EXPORTS, f"{NAME}.step"))
export_stl(part.part, os.path.join(EXPORTS, f"{NAME}.stl"))
