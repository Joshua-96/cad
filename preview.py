"""Helpers around ocp_viewer (http://127.0.0.1:3939/viewer): part report and raw-mesh display.

Parts and assemblies go to the viewer with ocp_viewer's own show():
    from ocp_viewer import show, set_port
    set_port(3939)
    show(part, mock, names=["Halter", "Düse"], colors=[None, "#9aa5b1"], alphas=[1, 0.5])

Big numpy meshes (terrain, scans) bypass ocp_viewer's B-rep tessellation - one part per colour:
    from preview import show_mesh
    show_mesh([("Tiefland", v, f, "#5E8C4A"), ("Meer", v2, f2, "#1E4A73")], name="Weltkarte", smooth=True)

Viewer server: python -m ocp_viewer --port 3939 --control orbit --up Z --grid_xy --axes0 (in a terminal).
Coordinates stay in mm with Z up.
"""
import numpy as np

PORT = 3939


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


def smooth_normals(v, f):
    """Indexed mesh with smooth per-vertex normals -> (vertices, triangles, normals).

    Face normals (area weighted) are averaged over all faces sharing a vertex *position*, separately for faces
    pointing up, down and sideways, so walls and the base stay sharp against a relief."""
    tri = v[f].astype(np.float64)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nz = fn[:, 2] / (np.linalg.norm(fn, axis=1) + 1e-30)
    group = np.where(nz > 0.3, 0, np.where(nz < -0.3, 1, 2))
    _, vid = np.unique(v, axis=0, return_inverse=True)
    key = (vid.reshape(-1)[f] * 3 + group[:, None]).reshape(-1)
    uk, inv = np.unique(key, return_inverse=True)
    acc = np.stack([np.bincount(inv, np.repeat(fn[:, k], 3), minlength=len(uk)) for k in range(3)], 1)
    first = np.empty(len(uk), np.int64)
    first[inv] = f.reshape(-1)                                  # one original vertex per new vertex
    n = acc / (np.linalg.norm(acc, axis=1, keepdims=True) + 1e-30)
    return v[first].astype(np.float32), inv.reshape(-1, 3).astype(np.int32), n.astype(np.float32)


def _flat_normals(v, f):
    """Un-indexed mesh with face normals (flat shading)."""
    vv = v[f.reshape(-1)].astype(np.float32)
    tri = vv.reshape(-1, 3, 3)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn /= np.linalg.norm(fn, axis=1, keepdims=True) + 1e-30
    return vv, np.arange(len(vv), dtype=np.int32).reshape(-1, 3), np.repeat(fn, 3, axis=0).astype(np.float32)


def show_mesh(items, name="Mesh", smooth=False, port=PORT, **show_kwargs):
    """Show raw triangle meshes in ocp_viewer, one tree entry per item.

    items: [(name, vertices N x 3, triangles M x 3, colour "#rrggbb"[, alpha])]. smooth=True: smooth shading
    (terrain). show_kwargs go to ocp_viewer's show() (e.g. reset_camera=Camera.RESET).

    ocp_viewer has no mesh input, so this uses its wire format (ocp_tessellate 3.5 / three-cad-viewer, data
    version 3): show's conversion runs on a placeholder box for the config, then the data is replaced."""
    from build123d import Box
    from ocp_tessellate.utils import numpy_to_buffer_json
    from ocp_viewer import set_port
    from ocp_viewer.show import viewer

    set_port(port)
    instances, parts = [], []
    lo, hi = np.full(3, np.inf), np.full(3, -np.inf)
    for it in items:
        label, v, f, colour = it[:4]
        alpha = it[4] if len(it) > 4 else 1.0
        v, f = np.asarray(v, np.float32), np.asarray(f, np.int64)
        if not len(f):
            continue
        vv, ff, nn = smooth_normals(v, f) if smooth else _flat_normals(v, f)
        lo, hi = np.minimum(lo, vv.min(0)), np.maximum(hi, vv.max(0))
        instances.append({
            "vertices": vv.ravel(), "triangles": ff.ravel(), "normals": nn.ravel(),
            "edges": np.zeros((0, 3), np.float32), "obj_vertices": np.zeros(0, np.float32),
            "face_types": np.zeros(1, np.int32), "edge_types": np.zeros(0, np.int32),
            "triangles_per_face": np.array([len(ff)], np.int32), "segments_per_edge": np.zeros(0, np.int32),
        })
        parts.append({
            "id": f"/{name}/{label}", "type": "shapes", "subtype": "solid", "name": label,
            "shape": {"ref": len(instances) - 1}, "state": [1, 3], "color": colour, "alpha": float(alpha),
            "material": None, "normalize_uvs": True, "texture": None, "loc": [[0, 0, 0], [0, 0, 0, 1]],
            "renderback": False, "accuracy": None, "bb": None,
        })
    bb = {f"{a}{m}": float(x[i]) for i, a in enumerate("xyz") for m, x in (("min", lo), ("max", hi))}
    shapes = {"version": 3, "parts": parts, "loc": [[0, 0, 0], [0, 0, 0, 1]], "name": name, "id": f"/{name}",
              "normal_len": 0, "bb": bb}
    size = np.maximum(hi - lo, 1e-3)
    placeholder = Box(*size).translate(tuple((lo + hi) / 2))     # same bounding box -> camera logic matches
    msg, _ = viewer._convert(placeholder, names=[name], progress=None, **show_kwargs)
    msg["data"] = numpy_to_buffer_json({"instances": instances, "shapes": shapes})
    msg["count"] = len(parts)
    viewer.config.session.send_data(msg)
    print(f"show_mesh: {sum(len(x['triangles']) for x in instances) // 3} Dreiecke in {len(parts)} Teilen "
          f"-> http://127.0.0.1:{port}/viewer")
