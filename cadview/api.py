"""show() / show_mesh(): tessellate and write projects/<project>/exports/<name>.tcv for the cadview server."""
import os
import socket
import sys
import time
from urllib.parse import quote

import numpy as np

from . import fmt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECTS = os.path.join(ROOT, "projects")
HOST, PORT = "127.0.0.1", 8765
SCRATCH = "scratch"          # project for show() calls from scripts outside projects/
_SKIP = tuple(os.path.normcase(p) for p in (os.path.dirname(os.path.abspath(__file__)),
                                            os.path.join(ROOT, "preview.py")))
# config keys of ocp_viewer_core that only steer the tessellation, not the viewer
_NOISE = {"_splash", "debug", "timeit", "default_facecolor", "default_thickedgecolor", "default_vertexcolor",
          "helper_scale", "render_joints", "render_mates", "render_normals", "show_locals", "show_parent",
          "render_edges", "states"}
_viewer = None


def viewer_url(model_id=None, host=HOST, port=PORT):
    base = os.environ.get("CADVIEW_URL", f"http://{host}:{port}").rstrip("/")
    return f"{base}/?model={quote(model_id, safe='/')}" if model_id else f"{base}/"


def _server_running(host=HOST, port=PORT):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((host, port)) == 0


def _caller_script():
    """Path of the innermost calling script outside cadview/preview.py, or None (interactive)."""
    f = sys._getframe(1)
    while f is not None:
        fn = f.f_code.co_filename
        if not fn.startswith("<") and os.path.isfile(fn):
            fn = os.path.abspath(fn)
            internal = os.path.normcase(fn).startswith(_SKIP) or "runpy" in os.path.basename(fn) or "importlib" in fn
            if not internal:
                return fn
        f = f.f_back
    return None


def _clean(name):
    bad = '<>:"/\\|?*'
    name = "".join("_" if c in bad or ord(c) < 32 else c for c in str(name)).strip(" .")
    return name or "model"


def target(name=None, exports=None, project=None):
    """-> (project, name, exports dir, script path) for a show() call."""
    script = _caller_script()
    if exports is not None:
        exports = os.path.abspath(exports)
        parent = os.path.dirname(exports)
        if project is None:
            project = os.path.basename(parent) if os.path.dirname(parent) == PROJECTS else SCRATCH
    else:
        if project is None:
            rel = os.path.relpath(script, PROJECTS) if script else ".."
            project = rel.split(os.sep)[0] if not rel.startswith("..") and os.sep in rel else SCRATCH
        exports = os.path.join(PROJECTS, project, "exports")
    if name is None:
        name = os.path.splitext(os.path.basename(script))[0] if script else "model"
    return _clean(project), _clean(name), exports, script


def _versions():
    from importlib.metadata import PackageNotFoundError, version

    out = {}
    for dist in ("build123d", "ocp-tessellate", "ocp-viewer-core"):
        try:
            out[dist] = version(dist)
        except PackageNotFoundError:
            pass
    return out


def _stats(data):
    tri = [0]
    parts = []

    def walk(node):
        if node.get("parts") is not None:
            for p in node["parts"]:
                walk(p)
            return
        parts.append(node.get("id"))
        shape = node.get("shape")
        if isinstance(shape, dict) and isinstance(shape.get("triangles"), np.ndarray):
            tri[0] += shape["triangles"].size // 3

    walk(data["shapes"])
    refs = [p for p in data.get("instances", [])]
    tri[0] += sum(inst["triangles"].size // 3 for inst in refs)
    return parts, tri[0]


def _write(data, config, kind, name, exports, project, quiet):
    project, name, exports, script = target(name, exports, project)
    model_id = f"{project}/{name}"
    parts, triangles = _stats(data)
    now = time.time()
    header = {
        "meta": {
            "id": model_id, "project": project, "name": name, "kind": kind,
            "script": script, "created": now, "created_iso": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
            "bbox": data["shapes"].get("bb"), "parts": parts, "triangles": triangles,
            "data_version": data["shapes"].get("version"), "generator": {"cadview": 1, **_versions()},
        },
        "config": config,
    }
    path = os.path.join(exports, f"{name}.tcv")
    size = fmt.write(path, header, data)
    if not quiet:
        hint = "" if _server_running() else "  (Viewer nicht gestartet: python -m cadview)"
        print(f"cadview: {model_id}: {len(parts)} Teile, {triangles} Dreiecke, {size / 1e6:.1f} MB "
              f"-> {viewer_url(model_id)}{hint}")
    return path


def _js_config(config, opts=None):
    from ocp_viewer_core.keys import to_javascript

    conf = {k: v for k, v in dict(config).items() if k not in _NOISE and not k.startswith("_")}
    conf.update({k: v for k, v in (opts or {}).items() if v is not None})
    conf = {k: (v.value if hasattr(type(v), "__members__") else v) for k, v in conf.items()}
    if "orbit_control" in conf:
        conf["control"] = "orbit" if conf.pop("orbit_control") else "trackball"
    return to_javascript(conf)


def _get_viewer():
    global _viewer
    if _viewer is None:
        from ocp_viewer_core.comms import Session
        from ocp_viewer_core.config import Config
        from ocp_viewer_core.offline import _OfflineComms
        from ocp_viewer_core.show import Viewer

        _viewer = Viewer(Config(Session(_OfflineComms()), ()))
    return _viewer


def show(*objs, name=None, names=None, colors=None, alphas=None, exports=None, project=None, quiet=False, **opts):
    """Tessellate build123d/OCP objects (like ocp_viewer's show) and write them as a .tcv preview.

    The file goes to projects/<project>/exports/<name>.tcv of the calling script (name defaults to the script
    name; exports= / project= override). Viewer options such as ortho=True, transparent=True, explode=True,
    black_edges=True, reset_camera=Camera.TOP, position/target/zoom, clip_* are stored and applied on load.
    Works without the server; returns the file path."""
    from ocp_viewer_core.config import Camera

    opts.setdefault("reset_camera", Camera.RESET)
    opts.setdefault("progress", "")
    old = os.environ.get("OCP_VIEWER_PYTEST")
    os.environ["OCP_VIEWER_PYTEST"] = "1"            # ocp_viewer_core returns the raw arrays instead of sending
    try:
        res = _get_viewer().show(*objs, names=names, colors=colors, alphas=alphas, **opts)
    finally:
        if old is None:
            del os.environ["OCP_VIEWER_PYTEST"]
        else:
            os.environ["OCP_VIEWER_PYTEST"] = old
    if res is None:
        return None
    (instances, shapes, config, _count), _mapping = res
    opts.pop("progress")
    return _write({"instances": instances, "shapes": shapes}, _js_config(config, opts), "brep",
                  name, exports, project, quiet)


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


def show_mesh(items, name=None, smooth=False, exports=None, project=None, quiet=False, **opts):
    """Write raw triangle meshes as a .tcv preview, one tree entry per item (= per colour), no B-rep edges.

    items: [(label, vertices N x 3, triangles M x 3, colour "#rrggbb"[, alpha])]. smooth=True: smooth shading
    (terrain); walls and base stay sharp. name: model name (default: script name), also the tree root."""
    project, name, exports, _ = target(name, exports, project)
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
            "edges": np.zeros(0, np.float32), "obj_vertices": np.zeros(0, np.float32),
            "face_types": np.array([10], np.int32), "edge_types": np.zeros(0, np.int32),   # 10 = OtherSurface
            "triangles_per_face": np.array([len(ff)], np.int32), "segments_per_edge": np.zeros(0, np.int32),
        })
        parts.append({
            "id": f"/{name}/{label}", "type": "shapes", "subtype": "solid", "name": label,
            "shape": {"ref": len(instances) - 1}, "state": [1, 3], "color": colour, "alpha": float(alpha),
            "material": None, "normalize_uvs": True, "texture": None, "loc": [[0, 0, 0], [0, 0, 0, 1]],
            "renderback": False, "accuracy": None, "bb": None,
        })
    if not parts:
        print("show_mesh: keine Dreiecke")
        return None
    bb = {f"{a}{m}": float(x[i]) for i, a in enumerate("xyz") for m, x in (("min", lo), ("max", hi))}
    shapes = {"version": 3, "parts": parts, "loc": [[0, 0, 0], [0, 0, 0, 1]], "name": name, "id": f"/{name}",
              "normal_len": 0, "bb": bb}
    return _write({"instances": instances, "shapes": shapes}, _js_config({}, opts), "mesh",
                  name, exports, project, quiet)
