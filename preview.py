"""Browser preview: write parts / meshes as GLB and show them in viewer.html (three.js).

Usage in a part script:
    from preview import preview, report
    report(part)
    preview(part, "name")                       # -> <project>/exports/name.glb + viewer URL
    preview([("Halter", part), ("Düse", mock, "#c0c0c0", 0.5)], "name_montage")
    preview([("Land", (v, f), face_rgb)], "big")  # raw numpy mesh, per-face sRGB colours (N x 3, 0..1 or 0..255)
    preview(items, "terrain", smooth=True)      # smooth shading (terrain), toggle in the viewer with S

Server: `python serve.py` (launch config "viewer"). http://127.0.0.1:8765/ always shows the newest preview
(like a live viewer); the printed URL pins one file. viewer.html parameters: f=<glb path>,
view=iso|front|top|right|grid, edges=0|1, smooth=0|1, side=0 (hide the sidebar), theme=light|dark.
Coordinates stay in mm with Z up.
"""
import json
import os
import struct
import sys

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = 8765
DEFAULT_COLOUR = "#8fb4d9"


def _linear(c):
    """sRGB (what hex colours and colour pickers mean) -> linear, which glTF expects."""
    c = np.asarray(c, np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _rgb(c):
    if isinstance(c, str):
        c = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return _linear(list(c)[:3]).tolist()


def _mesh(obj, tol):
    """(vertices float32 N x 3, triangles uint32 M x 3) from a build123d shape/builder or a (v, f) pair."""
    if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[0], np.ndarray):
        return np.asarray(obj[0], np.float32), np.asarray(obj[1], np.uint32)
    shape = getattr(obj, "part", None) or getattr(obj, "sketch", None) or obj
    verts, tris = shape.tessellate(tol, 0.2)
    return (np.array([(p.X, p.Y, p.Z) for p in verts], np.float32).reshape(-1, 3),
            np.array(tris, np.uint32).reshape(-1, 3))


def _items(objs):
    """Normalise to [(name, obj, colour, alpha, face_rgb)]."""
    if not isinstance(objs, list):
        objs = [objs]
    out = []
    for i, it in enumerate(objs):
        if not isinstance(it, tuple) or (len(it) == 2 and isinstance(it[0], np.ndarray)):
            it = (getattr(it, "label", "") or f"Teil {i + 1}", it)
        name, obj = it[0], it[1]
        colour = it[2] if len(it) > 2 else None
        alpha = it[3] if len(it) > 3 else 1.0
        face_rgb = None
        if isinstance(colour, np.ndarray):
            face_rgb, colour = colour, None
        if colour is None:
            c = getattr(obj, "color", None)
            colour = (c.r, c.g, c.b) if c is not None and hasattr(c, "r") else DEFAULT_COLOUR
        out.append((name, obj, colour, alpha, face_rgb))
    return out


def _smooth_normals(v, f, crease=60):
    """Per-corner unit normals (3M x 3) for smooth shading of terrain-like meshes.

    Face normals (area weighted) are averaged over all faces sharing a vertex *position*, separately for faces
    pointing up, down and sideways, so walls and the base stay sharp against the relief. Corners whose
    averaged normal is more than `crease` degrees off their face stay flat."""
    tri = v[f].astype(np.float64)
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fu = fn / (np.linalg.norm(fn, axis=1, keepdims=True) + 1e-30)
    group = np.where(fu[:, 2] > 0.3, 0, np.where(fu[:, 2] < -0.3, 1, 2))
    _, vid = np.unique(v, axis=0, return_inverse=True)
    key = (vid.reshape(-1)[f] * 3 + group[:, None]).reshape(-1)
    _, key = np.unique(key, return_inverse=True)
    acc = np.stack([np.bincount(key, np.repeat(fn[:, k], 3)) for k in range(3)], 1)
    n = acc[key]
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
    fu3 = np.repeat(fu, 3, axis=0)
    sharp = (n * fu3).sum(1) < np.cos(np.radians(crease))
    n[sharp] = fu3[sharp]
    return n


def write_glb(path, objs, tol=0.01, smooth=False):
    """Write a GLB. Meshes with per-face colours or smooth normals are un-indexed (each face its own vertices).

    smooth: False, True (= 60 deg crease) or a crease angle in degrees; normals are stored as bytes
    (KHR_mesh_quantization)."""
    blob, views, accessors, meshes, nodes, materials = bytearray(), [], [], [], [], []

    def add(arr, target, comp, typ, normalized=False, minmax=False, stride=None):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": arr.nbytes, "target": target})
        if stride:
            views[-1]["byteStride"] = stride
        blob.extend(arr.tobytes())
        acc = {"bufferView": len(views) - 1, "componentType": comp, "count": len(arr), "type": typ}
        if normalized:
            acc["normalized"] = True
        if minmax:
            acc["min"], acc["max"] = arr.min(0).tolist(), arr.max(0).tolist()
        accessors.append(acc)
        return len(accessors) - 1

    tris_total = 0
    for name, obj, colour, alpha, face_rgb in _items(objs):
        v, f = _mesh(obj, tol)
        if not len(f):
            continue
        tris_total += len(f)
        attrs = {}
        if face_rgb is not None or smooth:
            if smooth:
                n = _smooth_normals(v, f, 60 if smooth is True else smooth)
                n = np.hstack([np.round(n * 127), np.zeros((len(n), 1))]).astype(np.int8)   # 4-byte stride
            v = v[f.reshape(-1)]
            attrs["POSITION"] = add(np.ascontiguousarray(v), 34962, 5126, "VEC3", minmax=True)
            if smooth:
                attrs["NORMAL"] = add(n, 34962, 5120, "VEC3", normalized=True, stride=4)
            base = _rgb(colour) + [alpha]
            if face_rgb is not None:
                rgb = np.asarray(face_rgb, np.float32)
                rgb = rgb / 255 if rgb.max() > 1 else rgb
                col = np.repeat((_linear(np.clip(rgb, 0, 1)) * 255 + 0.5).astype(np.uint8), 3, axis=0)
                col = np.hstack([col, np.full((len(col), 1), 255, np.uint8)])
                attrs["COLOR_0"] = add(col, 34962, 5121, "VEC4", normalized=True)
                base = [1, 1, 1, alpha]
            prim = {"attributes": attrs}
        else:
            attrs["POSITION"] = add(np.ascontiguousarray(v), 34962, 5126, "VEC3", minmax=True)
            prim = {"attributes": attrs, "indices": add(f.reshape(-1), 34963, 5125, "SCALAR")}
            base = _rgb(colour) + [alpha]
        pbr = {"baseColorFactor": base, "metallicFactor": 0.0, "roughnessFactor": 0.75}
        mat = {"name": name, "pbrMetallicRoughness": pbr, "doubleSided": True}
        if alpha < 1:
            mat["alphaMode"] = "BLEND"
        materials.append(mat)
        prim["material"] = len(materials) - 1
        meshes.append({"name": name, "primitives": [prim]})
        nodes.append({"name": name, "mesh": len(meshes) - 1})
    doc = {"asset": {"version": "2.0", "generator": "cad/preview.py", "extras": {"up": "Z", "unit": "mm"}},
           "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": meshes,
           "materials": materials, "accessors": accessors, "bufferViews": views,
           "buffers": [{"byteLength": len(blob)}]}
    if smooth:
        doc["extensionsUsed"] = doc["extensionsRequired"] = ["KHR_mesh_quantization"]
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"                      # atomic: the viewer polls and must never read a half-written file
    with open(tmp, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(blob)))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    os.replace(tmp, path)
    return tris_total


def preview(objs, name="preview", out_dir=None, tol=0.01, view="iso", smooth=False):
    """Write <project>/exports/<name>.glb (project = folder of the running script) and print the viewer URL.

    Replaces a live viewer: http://127.0.0.1:8765/ follows the newest GLB, so re-running a script updates it."""
    if out_dir is None:
        main = getattr(sys.modules["__main__"], "__file__", None)
        out_dir = os.path.join(os.path.dirname(os.path.abspath(main)) if main else os.getcwd(), "exports")
    path = os.path.join(out_dir, f"{name}.glb")
    tris = write_glb(path, objs, tol, smooth)
    rel = os.path.relpath(path, ROOT).replace(os.sep, "/")
    url = f"http://127.0.0.1:{PORT}/viewer.html?f={rel}&view={view}"
    print(f"preview: {url}  ({tris} Dreiecke, {os.path.getsize(path) / 1e6:.1f} MB)")
    return url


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
