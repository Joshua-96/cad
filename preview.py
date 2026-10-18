"""Part report, plus the cadview preview functions re-exported for older scripts.

Parts and assemblies go to the viewer (http://127.0.0.1:8765) with cadview's show():
    from cadview import show
    show(part, mock, names=["Halter", "Düse"], colors=[None, "#9aa5b1"], alphas=[1, 0.5])

Big numpy meshes (terrain, scans) skip the B-rep tessellation - one part per colour:
    from preview import show_mesh          # = cadview.show_mesh
    show_mesh([("Tiefland", v, f, "#5E8C4A"), ("Meer", v2, f2, "#1E4A73")], name="Weltkarte", smooth=True)

Both write projects/<project>/exports/<name>.tcv; the server (python -m cadview) shows them live.
Coordinates stay in mm with Z up.
"""
from cadview import show, show_mesh, smooth_normals  # noqa: F401  (re-exported)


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
