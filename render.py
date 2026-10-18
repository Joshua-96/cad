"""Offscreen preview renderer so Claude can inspect parts as PNG images.

Usage in a part script:
    from render import render
    render(part, "name")          # -> <project>/renders/name.png (iso, front, top, right)

Or from the shell:
    python render.py part.stl [name]
"""
import os
import sys
import tempfile

import pyvista as pv

# renders/ next to the running script (projects/<name>/renders), else in the current directory
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(getattr(sys.modules["__main__"], "__file__", "x"))),
                       "renders")

VIEWS = [
    ("Isometric", "iso"),
    ("Front (-Y)", "xz"),
    ("Top (+Z)", "xy"),
    ("Right (+X)", "yz"),
]


def _to_mesh(obj):
    if isinstance(obj, str):
        return pv.read(obj)
    from build123d import export_stl

    part = getattr(obj, "part", obj)  # accept BuildPart or Part
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "part.stl")
        export_stl(part, path, tolerance=0.01, angular_tolerance=0.1)
        return pv.read(path)


def render(obj, name="preview", size=1600):
    """Render a 2x2 grid of standard views and return the PNG path."""
    os.makedirs(OUT_DIR, exist_ok=True)
    mesh = _to_mesh(obj)
    b = mesh.bounds
    dims = f"{b[1]-b[0]:.1f} x {b[3]-b[2]:.1f} x {b[5]-b[4]:.1f} mm"

    pl = pv.Plotter(off_screen=True, shape=(2, 2), window_size=(size, size))
    for i, (title, view) in enumerate(VIEWS):
        pl.subplot(i // 2, i % 2)
        pl.set_background("white")
        pl.add_mesh(mesh, color="#8fb4d9", smooth_shading=False,
                    show_edges=False, specular=0.3)
        pl.add_mesh(mesh.extract_feature_edges(30), color="black", line_width=2)
        pl.add_text(title, font_size=12, color="black")
        if view == "iso":
            pl.view_isometric()
            pl.add_text(dims, position="lower_left", font_size=10, color="black")
            pl.add_axes(color="black")
        else:
            getattr(pl, f"view_{view}")()
            pl.enable_parallel_projection()
        pl.reset_camera()
    path = os.path.join(OUT_DIR, f"{name}.png")
    pl.screenshot(path)
    pl.close()
    print(f"render: {path}")
    return path


def report(obj):
    """Print validity, bounding box, volume and solid/face counts for a part."""
    part = getattr(obj, "part", obj)
    bb = part.bounding_box()
    print(
        f"report: valid={part.is_valid} solids={len(part.solids())} faces={len(part.faces())}\n"
        f"        size={bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm "
        f"min=({bb.min.X:.2f}, {bb.min.Y:.2f}, {bb.min.Z:.2f}) "
        f"max=({bb.max.X:.2f}, {bb.max.Y:.2f}, {bb.max.Z:.2f})\n"
        f"        volume={part.volume:.1f} mm^3"
    )


if __name__ == "__main__":
    src = sys.argv[1]
    render(src, sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(os.path.basename(src))[0])
