"""Slice all world map plates (world_map.py --black-mode overlay) into one ready-to-print multi-plate file.

Per plate:
1. project 3MF (exports/druck/3mf/Pkk.3mf): the plate mesh, no black modifiers, 5 filaments in AMS order
   1 black, 2 brown, 3 green, 4 blue, 5 white (blue plates use 1-4, white plates 1, 2, 3, 5). Colour and
   layer height per height range via layer_config_ranges: 0.28 mm in the base (up to Z_SPLIT), 0.08 mm
   in the relief, 0.12 mm above Z_MID (layer_ranges of plates_overlay.json), colours from the plate's
   colour_ranges. Prime tower on a free spot of the bed (real footprint, front-left corner and the
   wrapping detection zone kept clear); the plate is moved off centre if that makes room; no tower if
   nothing fits.
2. sliced with the Bambu Studio CLI (bambu_slice.slice_one, PLA Matte P2S preset, GFA01) ->
   exports/druck/sliced/Pkk.gcode.3mf.
3. black overlay (gcode_overlay.add_overlay, filament 1, passes during the print) from
   exports/overlay_lines_overlay/Pkk.json; seam and outline lines are moved inward by half the bead
   (+ SEAM_MARGIN) so the bead lies on this plate. validate(): later_moves_hits must be 0.
   -> exports/fertig/einzeln/Pkk.gcode.3mf, renders/druck/Pkk_validation.png
4. all plates merged -> exports/fertig/Weltkarte_alle.gcode.3mf (plate names "P01 Kanada" ...), checked:
   no <item in the model, every plate's md5, filaments per plate in slice_info.
   Summary: exports/fertig/Weltkarte_alle.json

python world_map_print.py [--plates 1,9] [--stage project,slice,overlay,merge] [--force]
                          [--nozzle-temp 210 | --nozzle-temp 9=210,10=205]
--nozzle-temp: overlay nozzle temperature, one value for all plates or per plate (default: NOZZLE_TEMP,
None = the slicer's temperature). Stages reuse existing results unless --force.
"""
import argparse
import glob
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
import uuid
import zipfile
from xml.sax.saxutils import escape

import numpy as np
from scipy import ndimage
from shapely.geometry import LineString

HERE = os.path.dirname(os.path.abspath(__file__))
CAD = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, CAD)
import bambu_slice  # noqa: E402
from gcode_overlay import (Toolhead, add_overlay, item_transforms, object_bboxes, placement_from_bbox,  # noqa: E402
                           to_bed, validate)

EXP = os.path.join(HERE, "exports")
SRC_NPZ = os.path.join(EXP, "plates_overlay.npz")
LINES = os.path.join(EXP, "overlay_lines_overlay")
WORK = os.path.join(EXP, "druck")
PROJ = os.path.join(WORK, "3mf")
SLICED = os.path.join(WORK, "sliced")
FERTIG = os.path.join(EXP, "fertig")
SINGLE = os.path.join(FERTIG, "einzeln")
MERGED = os.path.join(FERTIG, "Weltkarte_alle.gcode.3mf")
REN = os.path.join(HERE, "renders", "druck")
TEMPLATE = os.path.join(HERE, "templates", "project_settings.config")

# --- filaments: AMS order, all Bambu PLA Matte ------------------------------------------------------------
FILAMENTS = (("black", "#000000"), ("brown", "#A87A55"), ("green", "#5E7A45"), ("blue", "#0B2545"),
             ("white", "#F4F4F2"))
SLOT = {name: i + 1 for i, (name, _) in enumerate(FILAMENTS)}
COLOURS = [c for _, c in FILAMENTS]
FILAMENT = os.path.join(bambu_slice.PROFILES, "Bambu PLA Matte @BBL P2S.json")
FILAMENT_ID = "GFA01"
BED_TYPE = "Textured PEI Plate"
FLUSH, FLUSH_TO_BLACK, FLUSH_TO_WHITE = 280, 120, 400     # mm^3 per change (into white: dark residue shows)

# --- bed, prime tower ---------------------------------------------------------------------------------------
BED = 256.0
EDGE = 3.0                  # plate / tower distance from the bed edge
# Rib-wall tower (prime_tower_rib_wall): the slice of P22 printed it from wipe_tower_x/y - 0.6 / - 0.9 to
# + 30.6 / + 29.3 incl. ribs and brim. The Bambu CLI only keeps the tower on these single-object plates (colours
# from height ranges) with enable_wrapping_detection on (nozzle clumping check at layers 3 / 10 / 19 in the
# wrapping zone at the back), so tower plates also keep the plate out of wrapping_exclude_area.
TOWER_W, TOWER_D = 35.0, 35.0   # reserved footprint
TOWER_PAD = (2.0, 2.5)      # wipe_tower_x/y inside the reserved footprint
TOWER_GAP = 5.0             # tower to plate
FRONT_LEFT = (25.0, 30.0)   # front-left corner kept clear (w, d)

# --- overlay (settings from the printer tests, projects/overlay_test) -----------------------------------------
WIDTH = 0.5
HEIGHT = 0.25
WEDGE_FILL = math.inf
MAX_FLOW = 3.0
RAISED_FILL = 0.15
Z_OFFSET = 0.0
NOZZLE_TEMP = {}            # {plate: deg C}; missing / None = the slicer's temperature
SEAM_MARGIN = 0.05          # seam / outline bead centre WIDTH / 2 + this inside the plate edge
EDGE_KINDS = ("seam", "outline")
FIL_AREA = math.pi * 0.875 ** 2


def load():
    d = np.load(SRC_NPZ)
    meta = json.loads(str(d["meta"]))
    return d, meta


def plate_frame(d, meta, k):
    """Mesh in the plate-local frame (bed_transform applied, origin at the XY bbox min), local bbox,
    and a footprint test inside(xy_local) from the plate raster."""
    info = meta["plates"][str(k)]
    M = np.array(info["bed_transform"])
    v = d[f"P{k}_v"].astype(np.float64)
    f = d[f"P{k}_f"]
    vb = v[:, :2] @ M[:, :2].T + M[:, 2]
    lo = vb.min(0)
    loc = np.column_stack([vb - lo, v[:, 2]])
    raster = d["plate_raster"]
    x0, _, _, y0 = d["extent"]
    cell = (d["extent"][1] - x0) / raster.shape[1]
    R, t = M[:, :2], M[:, 2]

    def inside(xy):
        g = (np.asarray(xy, float) + lo - t) @ np.linalg.inv(R).T
        c = np.floor((g[:, 0] - x0) / cell).astype(int)
        r = np.floor((y0 - g[:, 1]) / cell).astype(int)
        ok = (r >= 0) & (r < raster.shape[0]) & (c >= 0) & (c < raster.shape[1])
        out = np.zeros(len(g), bool)
        out[ok] = raster[r[ok], c[ok]] == k
        return out

    return info, loc, f, (0.0, 0.0, float(loc[:, 0].max()), float(loc[:, 1].max())), inside


# --- placement ------------------------------------------------------------------------------------------------
def footprint_grid(inside, bbox, step=1.0):
    """Occupancy of the plate on a 1 mm grid of its local bbox (any cell touched)."""
    nx, ny = int(math.ceil(bbox[2] / step)) + 1, int(math.ceil(bbox[3] / step)) + 1
    sub = 4
    xs = (np.arange(nx * sub) + 0.5) * step / sub
    ys = (np.arange(ny * sub) + 0.5) * step / sub
    gx, gy = np.meshgrid(xs, ys)
    m = inside(np.column_stack([gx.ravel(), gy.ravel()])).reshape(ny * sub, nx * sub)
    return m.reshape(ny, sub, nx, sub).any(axis=(1, 3))          # row = y


def wrap_zone(cfg):
    pts = [tuple(map(float, p.split("x"))) for p in cfg.get("wrapping_exclude_area", [])]
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def place(fp, bbox, cfg, tower=True):
    """Plate offset (bed position of the local origin) and prime tower corner (wipe_tower_x/y) or None.
    Tries the centred plate first, then plates pushed towards the edges."""
    n = int(BED)
    w, h = bbox[2], bbox[3]
    cands = []
    for fx in (0.5, 0.0, 1.0):
        for fy in (0.5, 0.0, 1.0):
            ox = EDGE + fx * (BED - 2 * EDGE - w)
            oy = EDGE + fy * (BED - 2 * EDGE - h)
            cands.append((round(ox, 2), round(oy, 2)))
    if w > BED - 2 * EDGE or h > BED - 2 * EDGE:
        raise RuntimeError(f"plate {w:.1f} x {h:.1f} does not fit the bed")
    if not tower:
        return cands[0], None
    tw, td = int(math.ceil(TOWER_W)), int(math.ceil(TOWER_D))
    wz = wrap_zone(cfg)
    for ox, oy in cands:
        occ = np.zeros((n, n), bool)                                  # [y, x], 1 mm
        ys, xs = np.nonzero(fp)
        occ[np.clip(ys + int(oy), 0, n - 1), np.clip(xs + int(ox), 0, n - 1)] = True
        occ[np.clip(ys + int(oy) + 1, 0, n - 1), np.clip(xs + int(ox) + 1, 0, n - 1)] = True
        if wz and occ[max(int(wz[1]) - 2, 0):int(math.ceil(wz[3])) + 2,
                      max(int(wz[0]) - 2, 0):int(math.ceil(wz[2])) + 2].any():
            continue                                                  # plate in the clumping check zone
        occ = ndimage.binary_dilation(occ, iterations=int(TOWER_GAP))
        e = int(EDGE)
        occ[:e], occ[-e:], occ[:, :e], occ[:, -e:] = True, True, True, True
        occ[:int(FRONT_LEFT[1]), :int(FRONT_LEFT[0])] = True
        if wz:
            occ[int(wz[1]):int(math.ceil(wz[3])), int(wz[0]):int(math.ceil(wz[2]))] = True
        # free[y, x]: the tower footprint with lower-left corner (x, y) is free
        cs = np.pad(np.cumsum(np.cumsum(occ, 0), 1), ((1, 0), (1, 0)))
        cnt = cs[td:, tw:] - cs[:-td, tw:] - cs[td:, :-tw] + cs[:-td, :-tw]
        yy, xx = np.nonzero(cnt == 0)
        if len(yy):
            cx, cy = ox + w / 2, oy + h / 2
            i = np.argmin(np.hypot(xx + tw / 2 - cx, yy + td / 2 - cy))
            return (ox, oy), (float(xx[i] + TOWER_PAD[0]), float(yy[i] + TOWER_PAD[1]))
    return cands[0], None


# --- project 3MF ------------------------------------------------------------------------------------------------
def ranges(info, meta):
    """[(z0, z1, extruder, layer height)] from the layer plan and the plate's colour ranges."""
    lr = [(z0, hh) for z0, hh in meta["layer_ranges"] if z0 > 0.0]          # first layer: initial height
    col = info["colour_ranges"]
    top = max(60.0, info["max_z"] + 5.0)
    edges = sorted({0.0, top} | {round(z0, 3) for z0, _ in lr[1:]} | {round(c[0], 3) for c in col if 0 < c[0] < top})
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        ext = SLOT[[c for c in col if c[0] <= a + 1e-6][-1][2]]
        lh = ([lr[0][1]] + [hh for z0, hh in lr if z0 <= a + 1e-6])[-1]
        out.append((a, b, ext, lh))
    return out


def project_settings(info, meta, tower):
    with open(TEMPLATE, encoding="utf-8") as fh:
        cfg = json.load(fh)
    n = len(FILAMENTS)
    for key, val in list(cfg.items()):              # 4 filament entries in the template -> 5
        if not isinstance(val, list):
            continue
        if len(val) == 4 and not key.startswith("machine_") and key not in ("printable_area",
                                                                             "wrapping_exclude_area"):
            cfg[key] = val + [val[-1]] * (n - 4)
    for key in ("different_settings_to_system", "inherits_group"):          # print, filaments..., printer
        v = cfg[key]
        cfg[key] = v[:1] + [v[1]] * n + v[-1:]
    cfg["flush_volumes_vector"] = [cfg["flush_volumes_vector"][0]] * (2 * n)
    cfg["filament_colour"] = COLOURS
    cfg["filament_self_index"] = [str(i + 1) for i in range(n)]
    cfg["filament_ids"] = [FILAMENT_ID] * n
    cfg["filament_map"] = ["1"] * n
    cfg["flush_volumes_matrix"] = [str(0 if a == b else FLUSH_TO_BLACK if b == SLOT["black"]
                                       else FLUSH_TO_WHITE if b == SLOT["white"] else FLUSH)
                                   for a in range(1, n + 1) for b in range(1, n + 1)]
    cfg["wall_generator"] = "arachne"
    cfg["layer_height"] = str(meta["layer_ranges"][-2][1])           # fine layer (ranges cover everything)
    cfg["enable_prime_tower"] = "1" if tower else "0"
    cfg["enable_wrapping_detection"] = "1" if tower else "0"      # else the CLI drops the tower
    if tower:
        cfg["wipe_tower_x"], cfg["wipe_tower_y"] = [f"{tower[0]:.1f}"], [f"{tower[1]:.1f}"]
    return cfg


NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
      'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
      'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p"')
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
MODEL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                 ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                 ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
                 ' <Default Extension="png" ContentType="image/png"/>\n</Types>\n')


def _mesh_obj(oid, v, f):
    import io
    buf = io.StringIO()
    np.savetxt(buf, v, fmt='<vertex x="%.4f" y="%.4f" z="%.4f"/>')
    np.savetxt(buf, f, fmt='<triangle v1="%d" v2="%d" v3="%d"/>')
    body = buf.getvalue()
    split = body.index("<triangle")
    return (f' <object id="{oid}" p:UUID="{uuid.uuid4()}" type="model">\n  <mesh>\n   <vertices>\n{body[:split]}'
            f'   </vertices>\n   <triangles>\n{body[split:]}   </triangles>\n  </mesh>\n </object>\n')


def _watertight(f):
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    return bool((cnt == 2).all())


def lake_modifier(d, meta, k):
    """Blue lake modifier (high lakes on blue-set plates, world_map.lake_modifier) in the plate-local frame of
    plate_frame, or None."""
    if f"P{k}_bv" not in d:
        return None
    M = np.array(meta["plates"][str(k)]["bed_transform"])
    lo = (d[f"P{k}_v"][:, :2].astype(np.float64) @ M[:, :2].T + M[:, 2]).min(0)
    bv = d[f"P{k}_bv"].astype(np.float64)
    return np.column_stack([bv[:, :2] @ M[:, :2].T + M[:, 2] - lo, bv[:, 2]]), d[f"P{k}_bf"]


def write_project(path, k, info, meta, v, f, offset, tower, lake=None):
    """lake: (verts, faces) of the blue lake modifier (plate-local, extruder = blue slot) or None."""
    obj_name, plate_name = f"P{k:02d}", escape(info["name"])
    assert _watertight(f), f"{obj_name}: mesh not watertight"
    assert abs(v[:, 2].min()) < 1e-4, f"{obj_name}: mesh does not start at z 0"
    meshes = _mesh_obj(1, v, f)
    lake_comp = lake_part = ""
    if lake is not None:
        assert _watertight(lake[1]), f"{obj_name}: lake modifier not watertight"
        meshes += _mesh_obj(3, *lake)
        lake_comp = (f'    <component p:path="/3D/Objects/object_1.model" objectid="3" p:UUID="{uuid.uuid4()}" '
                     'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n')
        lake_part = ('    <part id="3" subtype="modifier_part">\n      <metadata key="name" value="Seen blau"/>\n'
                     '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                     f'      <metadata key="extruder" value="{SLOT["blue"]}"/>\n'
                     f'      <mesh_stat face_count="{len(lake[1])}" edges_fixed="0" degenerate_facets="0" '
                     'facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n    </part>\n')
    obj = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
           ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n' + meshes
           + ' </resources>\n <build/>\n</model>\n')
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
             f' <metadata name="Application">{bambu_slice_app()}</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f' <metadata name="Title">{plate_name}</metadata>\n <resources>\n'
             f'  <object id="2" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n'
             f'    <component p:path="/3D/Objects/object_1.model" objectid="1" p:UUID="{uuid.uuid4()}" '
             'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n' + lake_comp
             + '   </components>\n  </object>\n </resources>\n <build>\n'
             f'  <item objectid="2" p:UUID="{uuid.uuid4()}" '
             f'transform="1 0 0 0 1 0 0 0 1 {offset[0]:.3f} {offset[1]:.3f} 0" printable="1"/>\n'
             ' </build>\n</model>\n')
    rng = ranges(info, meta)
    base_ext = rng[0][2]
    settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <object id="2">\n'
                f'    <metadata key="name" value="{obj_name}"/>\n    <metadata key="extruder" value="{base_ext}"/>\n'
                '    <part id="1" subtype="normal_part">\n'
                f'      <metadata key="name" value="{plate_name}"/>\n'
                '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                f'      <metadata key="extruder" value="{base_ext}"/>\n'
                f'      <mesh_stat face_count="{len(f)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
                'facets_reversed="0" backwards_edges="0"/>\n    </part>\n' + lake_part + '  </object>\n'
                '  <plate>\n    <metadata key="plater_id" value="1"/>\n'
                f'    <metadata key="plater_name" value="{plate_name}"/>\n'
                '    <metadata key="locked" value="false"/>\n    <metadata key="filament_map_mode" value="Manual"/>\n'
                f'    <metadata key="filament_maps" value="{" ".join(["1"] * len(FILAMENTS))}"/>\n'
                '    <model_instance>\n'
                '      <metadata key="object_id" value="2"/>\n      <metadata key="instance_id" value="0"/>\n'
                '      <metadata key="identify_id" value="1001"/>\n    </model_instance>\n  </plate>\n</config>\n')
    rxml = ('<?xml version="1.0" encoding="utf-8"?>\n<objects>\n <object id="1">\n'
            + "".join(f'  <range min_z="{a:.3f}" max_z="{b:.3f}">\n   <option opt_key="extruder">{ext}</option>\n'
                      f'   <option opt_key="layer_height">{lh}</option>\n  </range>\n' for a, b, ext, lh in rng)
            + ' </object>\n</objects>\n')
    cfg = project_settings(info, meta, tower)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{REL}">\n'
                   f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                   f'xmlns="{REL}">\n <Relationship Target="/3D/Objects/object_1.model" Id="rel-1" '
                   f'Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/Objects/object_1.model", obj)
        z.writestr("Metadata/model_settings.config", settings)
        z.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=4))
        z.writestr("Metadata/layer_config_ranges.xml", rxml)
    return rng


def bambu_slice_app():
    return "BambuStudio-02.04.00.70"


# --- overlay lines -------------------------------------------------------------------------------------------
def overlay_polylines(k, inside):
    """Plate-local polylines; lines centred on the plate edge (seam / outline, and borders that follow a seam:
    one side outside the plate over most of their length) are moved inward so the bead lies on the plate."""
    with open(os.path.join(LINES, f"P{k:02d}.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    off = WIDTH / 2 + SEAM_MARGIN
    out, moved, lost = [], {}, 0.0
    for p in doc["polylines"]:
        xy = np.asarray(p["xy"], float)
        if len(xy) < 2:
            continue
        if p["kind"] == "lake":                      # no lake outlines (lakes are pits / blue)
            continue
        if p["kind"] == "text":
            out.append((xy, p["kind"]))
            continue
        seg = np.diff(xy, axis=0)
        ln = np.hypot(*seg.T)
        ok = ln > 1e-6
        if not ok.any():
            continue
        mid = 0.5 * (xy[1:] + xy[:-1])[ok]
        nrm = np.column_stack([-seg[ok, 1], seg[ok, 0]]) / ln[ok, None]     # left normal
        left, right = inside(mid + 1.0 * nrm), inside(mid - 1.0 * nrm)
        w = ln[ok]
        edge = float((w * (left != right)).sum() / w.sum())
        if p["kind"] not in EDGE_KINDS and edge < 0.5:
            out.append((xy, p["kind"]))
            continue
        ls = LineString(xy)
        sgn = 1.0 if (w * left).sum() >= (w * right).sum() else -1.0       # shapely: + = left
        c = ls.offset_curve(sgn * off, join_style="mitre", mitre_limit=2.0)
        parts = [] if c.is_empty else [np.asarray(g.coords) for g in getattr(c, "geoms", [c]) if len(g.coords) >= 2]
        if not parts:
            lost += ls.length
            continue
        moved[p["kind"]] = moved.get(p["kind"], 0) + 1
        out += [(q, p["kind"]) for q in parts]
    return doc, out, moved, lost


def overlay_plate(k, src, dst, proj, name, local_bbox, inside, nozzle_temp):
    doc, polys, moved, lost = overlay_polylines(k, inside)
    assert np.allclose(doc["local_bbox"], local_bbox, atol=0.02), (doc["local_bbox"], local_bbox)
    # the project's build item transform places the mesh (the CLI keeps it); the sliced bbox in plate_1.json
    # is that of the first layer, which is inset by WELD_CHAMFER along seams (more where a narrow tip is all chamfer): only a cross-check
    m = item_transforms(proj)[name]
    bb = object_bboxes(src, 1)[name]
    ib = np.r_[to_bed([[0, 0]], m)[0], to_bed([[local_bbox[2], local_bbox[3]]], m)[0]]
    dev = float(np.max(np.abs(np.array(bb) - ib)))
    inside_bb = bool(bb[0] >= ib[0] - 0.05 and bb[1] >= ib[1] - 0.05 and bb[2] <= ib[2] + 0.05
                     and bb[3] <= ib[3] + 0.05)
    assert inside_bb and dev < 5.0, f"P{k:02d}: sliced bbox {bb} vs item {ib}"
    polylines = [(to_bed(xy, m), None) for xy, _ in polys]
    tool = Toolhead()
    rep = add_overlay(src, dst, 1, polylines, slot=SLOT["black"], width=WIDTH, height=HEIGHT, tool=tool,
                      wedge_fill=WEDGE_FILL, max_flow=MAX_FLOW, raised_fill=RAISED_FILL, z_offset=Z_OFFSET,
                      colour=COLOURS[0], tray_id=FILAMENT_ID, batches="auto", nozzle_temp=nozzle_temp)
    os.makedirs(REN, exist_ok=True)
    info = validate(dst, 1, png=os.path.join(REN, f"P{k:02d}_validation.png"), tool=tool, report=rep)
    return rep, info, {"edge_lines_moved": moved, "edge_lines_lost_mm": lost, "placement_dev_mm": dev,
                       "polylines": len(polylines)}


# --- sliced file helpers -----------------------------------------------------------------------------------------
def slice_info(path, plate=1):
    with zipfile.ZipFile(path) as z:
        si = z.read("Metadata/slice_info.config").decode()
    blk = re.findall(r"<plate>.*?</plate>", si, re.S)[plate - 1]
    secs = int(re.search(r'key="prediction" value="(\d+)"', blk).group(1))
    fil = {int(m.group(1)): (float(m.group(2)), float(m.group(3)))
           for m in re.finditer(r'<filament id="(\d+)"[^>]*used_m="([\d.]+)" used_g="([\d.]+)"', blk)}
    return secs, fil


def lake_changes(path, ocean_t, plate=1):
    """Tool changes in the slicer's G-code (before the overlay) and how many of them change into or out of
    the blue slot above the ocean surface: those come from the blue lake modifier."""
    with zipfile.ZipFile(path) as z:
        g = z.read(f"Metadata/plate_{plate}.gcode").decode()
    z_now, cur, n, lake = 0.0, None, 0, 0
    blue = SLOT["blue"] - 1
    for ln in g.splitlines():
        if ln.startswith("; Z_HEIGHT:"):
            z_now = float(ln.split(":")[1])
        elif re.fullmatch(r"T([0-9]{1,2}) *", ln):
            t = int(ln[1:])
            if cur is not None and t != cur:
                n += 1
                if z_now > ocean_t + 1e-3 and blue in (t, cur):
                    lake += 1
            cur = t
    return n, lake


def set_plate_name(path, name):
    """plater_name in the sliced file's plate block (the CLI may drop it)."""
    tmp = path + ".tmp"
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "Metadata/model_settings.config":
                s = data.decode()
                val = escape(name, {'"': "&quot;"})
                if 'key="plater_name"' in s:
                    s = re.sub(r'(key="plater_name" value=")[^"]*', lambda mm: mm.group(1) + val, s)
                else:
                    s = s.replace('<metadata key="plater_id" value="1"/>',
                                  f'<metadata key="plater_id" value="1"/>\n    <metadata key="plater_name" '
                                  f'value="{val}"/>', 1)
                data = s.encode()
            zout.writestr(item, data)
    os.replace(tmp, path)


def check_merged(path, n, expect):
    """No <item, md5 of every plate, filaments per plate (slice_info) == expected."""
    out = {"item_tags": 0, "md5_bad": [], "filaments": {}, "filament_mismatch": []}
    with zipfile.ZipFile(path) as z:
        out["item_tags"] = z.read("3D/3dmodel.model").decode().count("<item")
        for i in range(1, n + 1):
            md5 = z.read(f"Metadata/plate_{i}.gcode.md5").decode().strip().upper()
            if hashlib.md5(z.read(f"Metadata/plate_{i}.gcode")).hexdigest().upper() != md5:
                out["md5_bad"].append(i)
        si = z.read("Metadata/slice_info.config").decode()
    for blk in re.findall(r"<plate>.*?</plate>", si, re.S):
        i = int(re.search(r'key="index" value="(\d+)"', blk).group(1))
        ids = sorted(int(x) for x in re.findall(r'<filament id="(\d+)"', blk))
        out["filaments"][i] = ids
        if ids != expect[i - 1]:
            out["filament_mismatch"].append((i, ids, expect[i - 1]))
    return out


def save_summary(path, entries):
    """Merge `entries` into summary.json (re-read under a lock file: several runs for different plates may
    write it at the same time). Returns the merged summary."""
    lock = path + ".lock"
    for _ in range(600):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            time.sleep(0.1)
    else:
        fd = None                                    # stale lock: write anyway
    try:
        cur = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        cur.update(json.loads(json.dumps(entries, default=float)))
        with open(path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(cur, fh, indent=1, ensure_ascii=False, default=float)
        os.replace(path + ".tmp", path)
        return cur
    finally:
        if fd is not None:
            os.close(fd)
            os.remove(lock)


# --- main ----------------------------------------------------------------------------------------------------------
def parse_temps(s, ids):
    temps = {k: NOZZLE_TEMP.get(k) for k in ids}
    if s:
        if "=" in s:
            for part in s.split(","):
                a, b = part.split("=")
                temps[int(a)] = float(b)
        else:
            temps = {k: float(s) for k in ids}
    return temps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plates", default="")
    ap.add_argument("--stage", default="project,slice,overlay,merge")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--nozzle-temp", default="", help="overlay nozzle temperature: 210 or 9=210,10=205")
    a = ap.parse_args()
    stages = set(a.stage.split(","))
    d, meta = load()
    all_ids = sorted(int(k) for k in meta["plates"])
    ids = [int(x) for x in a.plates.split(",")] if a.plates else all_ids
    temps = parse_temps(a.nozzle_temp, ids)
    for p in (PROJ, SLICED, SINGLE, REN):
        os.makedirs(p, exist_ok=True)
    summary_path = os.path.join(WORK, "summary.json")
    summary = json.load(open(summary_path, encoding="utf-8")) if os.path.exists(summary_path) else {}
    with open(TEMPLATE, encoding="utf-8") as fh:
        tcfg = json.load(fh)
    work = tempfile.mkdtemp(prefix="wm_slice_")
    plans = []
    for k in ids:
        t0 = time.time()
        key = f"P{k:02d}"
        info, v, f, bbox, inside = plate_frame(d, meta, k)
        s = summary.setdefault(key, {"name": info["name"], "set": info["set"]})
        s["lakes"] = info.get("lakes", [])
        proj = os.path.join(PROJ, f"{key}.3mf")
        sliced = os.path.join(SLICED, f"{key}.gcode.3mf")
        final = os.path.join(SINGLE, f"{key}.gcode.3mf")
        if "project" in stages and (a.force or not os.path.exists(proj)):
            fp = footprint_grid(inside, bbox)
            n_col = sum(c[0] < info["max_z"] - 1e-6 for c in info["colour_ranges"])
            offset, tower = place(fp, bbox, tcfg, tower=n_col > 1)          # one colour: no tower needed
            rng = write_project(proj, k, info, meta, v, f, offset, tower, lake_modifier(d, meta, k))
            plans.append((key, fp, offset, tower))
            s.update({"offset": offset, "tower": tower, "size": [bbox[2], bbox[3]], "colours": n_col,
                      "tower_note": "" if tower else "one colour" if n_col < 2 else "no room",
                      "ranges": [list(r) for r in rng]})
            print(f"{key} {info['name']}: {bbox[2]:.1f} x {bbox[3]:.1f} at {offset}, tower {tower}, "
                  f"ranges {[(r[0], r[2], r[3]) for r in rng]}", flush=True)
        if "slice" in stages and (a.force or not os.path.exists(sliced)):
            out, res = bambu_slice.slice_one(proj, work, [FILAMENT] * len(FILAMENTS), BED_TYPE)
            bambu_slice.to_sliced_plate(out, sliced, FILAMENT_ID)
            set_plate_name(sliced, info["name"])
            fl = res["sliced_plates"][0]["filaments"]
            s["slice"] = {"filaments": {int(x["id"]): [x["main_used_g"], x["total_used_g"]] for x in fl}}
            secs, _ = slice_info(sliced)
            s["slice"]["time_s"] = secs
            s["slice"]["toolchanges"], s["slice"]["lake_changes"] = lake_changes(sliced, meta["ocean_t"])
            print(f"{key}: sliced {secs / 3600:.2f} h, "
                  + ", ".join(f"F{x['id']} {x['main_used_g']:.0f}/{x['total_used_g']:.0f} g" for x in fl), flush=True)
        if "overlay" in stages and (a.force or not os.path.exists(final)):
            rep, vinfo, extra = overlay_plate(k, sliced, final, proj, key, bbox, inside, temps.get(k))
            secs, fil = slice_info(final)
            dens = float(tcfg["filament_density"][0])
            g_e = rep.e_mm * FIL_AREA * dens / 1000
            g_fl = rep.flush_mm * FIL_AREA * dens / 1000
            s["overlay"] = {"summary": rep.summary(), "kept_mm": rep.length_kept, "dropped_mm": rep.length_dropped,
                            "dropped": {"collision": rep.dropped_collision, "off_part": rep.dropped_off_part,
                                        "short": rep.dropped_short},
                            "passes": [{kk: p[kk] for kk in ("z", "paths", "mm", "changes")} for p in rep.passes],
                            "black_g": g_e, "black_flush_g": g_fl, "nozzle_temp": temps.get(k), **extra,
                            "validate": {kk: vv for kk, vv in vinfo.items() if kk not in ("pass_z",)}}
            s["final"] = {"time_s": secs, "slice_info_g": {i: g for i, (_, g) in fil.items()},
                          "toolchanges": vinfo["toolchanges"]}
            print(f"{key}: {rep.summary()}", flush=True)
            print(f"   validate: md5 {vinfo['md5_ok']}, later hits {vinfo['later_moves_hits']}, same pass "
                  f"{vinfo['same_pass_hits']}, passes {vinfo['passes']}, tool changes {vinfo['toolchanges']}, "
                  f"min clear cone {vinfo['min_clear_cone']:.2f} body {vinfo['min_clear_body']:.2f} travel "
                  f"{vinfo['min_clear_travel']:.2f}, {time.time() - t0:.0f} s", flush=True)
        save_summary(summary_path, {key: s})
    if len(plans) > 1:                           # a one-plate run keeps the full bed plan
        bedplan(plans)
    if "merge" in stages:
        files = [os.path.join(SINGLE, f"P{k:02d}.gcode.3mf") for k in all_ids]
        missing = [f for f in files if not os.path.exists(f)]
        if missing:
            print("merge skipped, missing:", ", ".join(os.path.basename(f) for f in missing))
            return
        bambu_slice.merge(files, MERGED)
        expect = []                         # black + every colour band the plate reaches
        for k in all_ids:
            info = plate_frame(d, meta, k)[0]
            expect.append(sorted({1} | {SLOT[c[2]] for c in info["colour_ranges"] if c[0] < info["max_z"] - 1e-6}))
        chk = check_merged(MERGED, len(files), expect)
        print(f"{os.path.basename(MERGED)}: {len(files)} plates, {os.path.getsize(MERGED) / 1e6:.0f} MB, "
              f"<item {chk['item_tags']}, md5 bad {chk['md5_bad']}, filament mismatch {chk['filament_mismatch']}")
        summary["_merged"] = chk
        summary = save_summary(summary_path, {"_merged": chk})
        table(summary, all_ids)


def bedplan(plans):
    """Top view of every plate on the bed with its prime tower (renders/druck/bedplan.png)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cols = 6
    rows = int(math.ceil(len(plans) / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(3 * cols, 3 * rows), dpi=80, squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    for ax, (key, fp, (ox, oy), tower) in zip(axs.ravel(), plans):
        ax.axis("on")
        ax.imshow(fp, origin="lower", extent=(ox, ox + fp.shape[1], oy, oy + fp.shape[0]), cmap="Greens",
                  vmin=0, vmax=1.5)
        ax.add_patch(plt.Rectangle((0, 0), FRONT_LEFT[0], FRONT_LEFT[1], fc="none", ec="r", ls="--"))
        if tower:
            ax.add_patch(plt.Rectangle((tower[0] - TOWER_PAD[0], tower[1] - TOWER_PAD[1]), TOWER_W, TOWER_D,
                                       fc="tab:orange", alpha=0.6))
        ax.set_xlim(0, BED)
        ax.set_ylim(0, BED)
        ax.set_aspect("equal")
        ax.set_title(key + ("" if tower else " (no tower)"), fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(REN, "bedplan.png"))
    plt.close(fig)


def table(summary, ids):
    rows, tot = [], np.zeros(7)
    print("\nplate                         time   part g  total g  changes  lake  black kept/dropped mm  passes  hits"
          "  high lakes")
    for k in ids:
        s = summary[f"P{k:02d}"]
        sl, ov, fi = s["slice"], s["overlay"], s["final"]
        part = sum(x[0] for x in sl["filaments"].values()) + ov["black_g"]
        total = sum(x[1] for x in sl["filaments"].values()) + ov["black_g"] + ov["black_flush_g"]
        t = fi["time_s"]
        hits = ov["validate"]["later_moves_hits"]
        lk = sl.get("lake_changes", 0)
        high = ", ".join(f"{x[1] or x[0]} {x[2]:.0f} m" for x in s.get("lakes", []) if x[-1]) or "-"
        print(f"{s['name'][:28]:28s} {t // 3600:2d}:{t % 3600 // 60:02d}  {part:7.0f}  {total:7.0f}  {fi['toolchanges']:7d}"
              f"  {lk:4d}  {ov['kept_mm']:8.0f} / {ov['dropped_mm']:6.0f}       {ov['validate']['passes']:3d}  {hits:4d}"
              f"  {high}" + ("" if s.get("tower") else f"  no tower ({s.get('tower_note', '')})"))
        tot += [t, part, total, fi["toolchanges"], ov["kept_mm"], ov["dropped_mm"], lk]
        rows.append(k)
    print(f"{'total':28s} {int(tot[0]) // 3600:3d}:{int(tot[0]) % 3600 // 60:02d} {tot[1]:7.0f}  {tot[2]:7.0f}  "
          f"{int(tot[3]):7d}  {int(tot[6]):4d}  {tot[4]:8.0f} / {tot[5]:6.0f}")


if __name__ == "__main__":
    main()
