"""Browser preview: write parts / meshes as GLB and show them in viewer.html (three.js).

Usage in a part script:
    from preview import preview, report
    report(part)
    preview(part, "name")                       # -> <project>/exports/name.glb + viewer URL
    preview([("Halter", part), ("Düse", mock, "#c0c0c0", 0.5)], "name_montage")
    preview([("Land", (v, f), face_rgb)], "big")  # raw numpy mesh, per-face sRGB colours (N x 3, 0..1 or 0..255)

Open the printed URL (server: `python -m http.server 8765 --bind 127.0.0.1` in C:\\Users\\joshu\\cad,
launch config "viewer"). viewer.html parameters: f=<glb path>, view=iso|front|top|right|grid, edges=0|1.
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


def write_glb(path, objs, tol=0.01):
    """Write a GLB. Meshes with per-face colours are un-indexed (each face its own vertices)."""
    blob, views, accessors, meshes, nodes, materials = bytearray(), [], [], [], [], []

    def add(arr, target, comp, typ, normalized=False, minmax=False):
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": arr.nbytes, "target": target})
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
        if face_rgb is not None:
            rgb = np.asarray(face_rgb, np.float32)
            rgb = rgb / 255 if rgb.max() > 1 else rgb
            v = v[f.reshape(-1)]
            col = np.repeat((_linear(np.clip(rgb, 0, 1)) * 255 + 0.5).astype(np.uint8), 3, axis=0)
            col = np.hstack([col, np.full((len(col), 1), 255, np.uint8)])
            attrs["POSITION"] = add(np.ascontiguousarray(v), 34962, 5126, "VEC3", minmax=True)
            attrs["COLOR_0"] = add(col, 34962, 5121, "VEC4", normalized=True)
            prim = {"attributes": attrs}
            base = [1, 1, 1, alpha]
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
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    blob.extend(b"\0" * (-len(blob) % 4))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<III", 0x46546C67, 2, 12 + 8 + len(js) + 8 + len(blob)))
        fh.write(struct.pack("<II", len(js), 0x4E4F534A) + js)
        fh.write(struct.pack("<II", len(blob), 0x004E4942) + bytes(blob))
    return tris_total


def preview(objs, name="preview", out_dir=None, tol=0.01, view="iso"):
    """Write <project>/exports/<name>.glb (project = folder of the running script) and print the viewer URL."""
    if out_dir is None:
        main = getattr(sys.modules["__main__"], "__file__", None)
        out_dir = os.path.join(os.path.dirname(os.path.abspath(main)) if main else os.getcwd(), "exports")
    path = os.path.join(out_dir, f"{name}.glb")
    tris = write_glb(path, objs, tol)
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
