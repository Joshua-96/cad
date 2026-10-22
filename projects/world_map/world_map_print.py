"""Slice all world map plates (world_map.py --black-mode overlay) into one ready-to-print multi-plate file,
several plates per print bed (bed plan: world_map_beds.py -> exports/druck/beds.json).

Per bed (Bkk; a bed with one plate keeps the per-plate files Pkk and is copied to Bkk at the end):
1. project 3MF (exports/druck/3mf/Bkk.3mf): one object per plate (mesh rotated as planned, no black
   modifiers), 5 filaments in AMS order 1 black, 2 brown, 3 green, 4 blue, 5 white (blue plates use 1-4,
   white plates 1, 2, 3, 5). Colour and layer height per height range via layer_config_ranges, the same
   ranges for every object (global heights): 0.28 mm in the base (up to Z_SPLIT), 0.08 mm in the relief,
   0.12 mm above Z_MID (layer_ranges of plates_overlay.json), colours from the colour set's colour_ranges.
   One prime tower per bed (as planned; a one-plate bed: place(), or the planner's rotation when only that
   leaves room); a tower bed keeps the wrapping detection zone clear (the CLI only keeps the tower with
   enable_wrapping_detection on). High lakes on blue-set plates: blue modifier part per object.
2. sliced with the Bambu Studio CLI (bambu_slice.slice_one, PLA Matte P2S preset, GFA01) ->
   exports/druck/sliced/Bkk.gcode.3mf.
3. black overlay of all plates on the bed in one go (gcode_overlay.add_overlay, filament 1, shared passes
   during the print) from exports/overlay_lines_overlay/Pkk.json, each plate's lines rotated and placed with
   its object's build transform; seam and outline lines are moved inward by half the bead (+ SEAM_MARGIN) so
   the bead lies on the plate. validate() over the whole bed: later_moves_hits must be 0.
   -> exports/fertig/einzeln/Bkk.gcode.3mf, renders/druck/Bkk_validation.png
4. all beds merged -> exports/fertig/Weltkarte_alle.gcode.3mf (plate names "B01 P02 Groenland + ..."),
   checked: no <item in the model, every plate's md5, filaments per plate in slice_info.
   Summary: exports/druck/summary.json; table per bed.

python world_map_print.py [--beds 1,9] [--stage project,slice,overlay,merge] [--force]
                          [--nozzle-temp 210 | --nozzle-temp 9=210,10=205]
--nozzle-temp: overlay nozzle temperature, one value for all plates or per plate (a bed uses the first
plate's value; default: NOZZLE_TEMP, None = the slicer's temperature). Stages reuse existing results unless
--force.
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
PLATE_FINAL = os.path.join(WORK, "final")      # single-plate beds: per-plate result, copied to fertig/einzeln/Bkk
BEDS_JSON = os.path.join(WORK, "beds.json")    # world_map_beds.py
LABELS_JSON = os.path.join(WORK, "labels.json")  # world_map_labels.py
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


def rot_xy(xy, w, h, r):
    """Plate-local XY (bbox [0, w] x [0, h]) rotated by r * 90 deg CCW and shifted back to a bbox at the origin."""
    xy = np.asarray(xy, float)
    x, y = xy[..., 0], xy[..., 1]
    out = ((x, y), (h - y, x), (w - x, h - y), (y, w - x))[r % 4]
    return np.stack(out, axis=-1)


def rot_dims(w, h, r):
    return (h, w) if r % 2 else (w, h)


def unrot_xy(xy, w, h, r):
    return rot_xy(xy, *rot_dims(w, h, r), (4 - r) % 4)


def plate_obj(d, meta, k, rot=0):
    """One plate as a bed object: mesh and lake modifier rotated by rot * 90 deg (bbox at the origin), the
    unrotated footprint test (overlay lines are in the unrotated plate-local frame) and the rotated dims."""
    info, v, f, bbox, inside = plate_frame(d, meta, k)
    w, h = bbox[2], bbox[3]
    lake = lake_modifier(d, meta, k)
    if rot:
        v = np.column_stack([rot_xy(v[:, :2], w, h, rot), v[:, 2]])
        if lake is not None:
            lake = (np.column_stack([rot_xy(lake[0][:, :2], w, h, rot), lake[0][:, 2]]), lake[1])
    n_col = sum(c[0] < info["max_z"] - 1e-6 for c in info["colour_ranges"])
    return {"k": k, "key": f"P{k:02d}", "info": info, "v": v, "f": f, "bbox": bbox, "inside": inside, "rot": rot,
            "dims": rot_dims(w, h, rot), "lake": lake, "n_col": n_col}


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
def ranges(info, meta, max_z=None):
    """[(z0, z1, extruder, layer height)] from the layer plan and the plate's colour ranges (global heights:
    the same for every plate of a colour set; max_z: the tallest plate on the bed)."""
    lr = [(z0, hh) for z0, hh in meta["layer_ranges"] if z0 > 0.0]          # first layer: initial height
    col = info["colour_ranges"]
    top = max(60.0, (info["max_z"] if max_z is None else max_z) + 5.0)
    edges = sorted({0.0, top} | {round(z0, 3) for z0, _ in lr[1:]} | {round(c[0], 3) for c in col if 0 < c[0] < top})
    out = []
    for a, b in zip(edges[:-1], edges[1:]):
        ext = SLOT[[c for c in col if c[0] <= a + 1e-6][-1][2]]
        lh = ([lr[0][1]] + [hh for z0, hh in lr if z0 <= a + 1e-6])[-1]
        out.append((a, b, ext, lh))
    return out


def project_settings(tower, layer_fine):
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
    cfg["layer_height"] = str(layer_fine)                           # fine layer (ranges cover everything)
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


def write_project(path, title, objs, rng, tower, layer_fine):
    """Project 3MF with one object per plate. objs: [(object name, part name, verts, faces, offset, lake)], verts in
    the object's frame (bbox at the origin), offset = bed position of that origin; lake: (verts, faces) of the
    blue lake modifier (same frame, extruder = blue slot) or None. rng: shared height ranges [(z0, z1, ext, lh)].
    Ids: plate meshes 1..n (= the object's index, used by layer_config_ranges), lake meshes n+1..2n, objects
    2n+1..3n, each object's meshes in 3D/Objects/object_<i>.model."""
    n = len(objs)
    base_ext = rng[0][2]
    files, comps, items, conf, inst = {}, [], [], [], []
    for j, (obj_name, part_name, v, f, offset, lake) in enumerate(objs):
        mid, lid, tid = j + 1, n + j + 1, 2 * n + j + 1
        assert _watertight(f), f"{obj_name}: mesh not watertight"
        assert abs(v[:, 2].min()) < 1e-4, f"{obj_name}: mesh does not start at z 0"
        fname = f"/3D/Objects/object_{j + 1}.model"
        meshes = _mesh_obj(mid, v, f)
        lake_comp = lake_part = ""
        if lake is not None:
            assert _watertight(lake[1]), f"{obj_name}: lake modifier not watertight"
            meshes += _mesh_obj(lid, *lake)
            lake_comp = (f'    <component p:path="{fname}" objectid="{lid}" p:UUID="{uuid.uuid4()}" '
                         'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n')
            lake_part = (f'    <part id="{lid}" subtype="modifier_part">\n      <metadata key="name" value="Seen blau"/>\n'
                         '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                         f'      <metadata key="extruder" value="{SLOT["blue"]}"/>\n'
                         f'      <mesh_stat face_count="{len(lake[1])}" edges_fixed="0" degenerate_facets="0" '
                         'facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n    </part>\n')
        files[fname] = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
                        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n' + meshes
                        + ' </resources>\n <build/>\n</model>\n')
        comps.append(f'  <object id="{tid}" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n'
                     f'    <component p:path="{fname}" objectid="{mid}" p:UUID="{uuid.uuid4()}" '
                     'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n' + lake_comp + '   </components>\n  </object>\n')
        items.append(f'  <item objectid="{tid}" p:UUID="{uuid.uuid4()}" '
                     f'transform="1 0 0 0 1 0 0 0 1 {offset[0]:.3f} {offset[1]:.3f} 0" printable="1"/>\n')
        conf.append(f'  <object id="{tid}">\n    <metadata key="name" value="{obj_name}"/>\n'
                    f'    <metadata key="extruder" value="{base_ext}"/>\n'
                    f'    <part id="{mid}" subtype="normal_part">\n'
                    f'      <metadata key="name" value="{escape(part_name)}"/>\n'
                    '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                    f'      <metadata key="extruder" value="{base_ext}"/>\n'
                    f'      <mesh_stat face_count="{len(f)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
                    'facets_reversed="0" backwards_edges="0"/>\n    </part>\n' + lake_part + '  </object>\n')
        inst.append('    <model_instance>\n'
                    f'      <metadata key="object_id" value="{tid}"/>\n      <metadata key="instance_id" value="0"/>\n'
                    f'      <metadata key="identify_id" value="{1001 + j}"/>\n    </model_instance>\n')
    title = escape(title)
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
             f' <metadata name="Application">{bambu_slice_app()}</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f' <metadata name="Title">{title}</metadata>\n <resources>\n' + "".join(comps)
             + ' </resources>\n <build>\n' + "".join(items) + ' </build>\n</model>\n')
    settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(conf)
                + '  <plate>\n    <metadata key="plater_id" value="1"/>\n'
                f'    <metadata key="plater_name" value="{title}"/>\n'
                '    <metadata key="locked" value="false"/>\n    <metadata key="filament_map_mode" value="Manual"/>\n'
                f'    <metadata key="filament_maps" value="{" ".join(["1"] * len(FILAMENTS))}"/>\n'
                + "".join(inst) + '  </plate>\n</config>\n')
    one = "".join(f'  <range min_z="{a:.3f}" max_z="{b:.3f}">\n   <option opt_key="extruder">{ext}</option>\n'
                  f'   <option opt_key="layer_height">{lh}</option>\n  </range>\n' for a, b, ext, lh in rng)
    rxml = ('<?xml version="1.0" encoding="utf-8"?>\n<objects>\n'
            + "".join(f' <object id="{j + 1}">\n{one} </object>\n' for j in range(n)) + '</objects>\n')
    cfg = project_settings(tower, layer_fine)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{REL}">\n'
                   f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                   f'xmlns="{REL}">\n' + "".join(f' <Relationship Target="{fn}" Id="rel-{i + 1}" Type="{MODEL_TYPE}"/>\n'
                                              for i, fn in enumerate(files)) + '</Relationships>\n')
        for fn, body in files.items():
            z.writestr(fn[1:], body)
        z.writestr("Metadata/model_settings.config", settings)
        z.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=4))
        z.writestr("Metadata/layer_config_ranges.xml", rxml)
    return rng


def bambu_slice_app():
    return "BambuStudio-02.04.00.70"


# --- overlay lines -------------------------------------------------------------------------------------------
def plate_labels(k, per_name=False):
    """Country names of plate k from labels.json (world_map_labels.py: placed against the sliced print), as
    plate-local strokes (per_name: one list of strokes per name); None without labels.json (then the "text"
    lines of LINES/Pkk.json are used)."""
    if not os.path.exists(LABELS_JSON):
        return None
    with open(LABELS_JSON, encoding="utf-8") as fh:
        doc = json.load(fh)
    names = [[np.asarray(s, float) for s in o["local"]] for o in doc["labels"].values() if o["plate"] == k]
    return names if per_name else [s for n in names for s in n]


def overlay_polylines(k, inside):
    """Plate-local polylines; lines centred on the plate edge (seam / outline, and borders that follow a seam:
    one side outside the plate over most of their length) are moved inward so the bead lies on the plate.
    Names: labels.json when it exists (plate_labels), else the "text" lines."""
    with open(os.path.join(LINES, f"P{k:02d}.json"), encoding="utf-8") as fh:
        doc = json.load(fh)
    off = WIDTH / 2 + SEAM_MARGIN
    out, moved, lost = [], {}, 0.0
    labels = plate_labels(k)
    if labels is not None:
        out += [(xy, "text") for xy in labels if len(xy) >= 2]
    for p in doc["polylines"]:
        xy = np.asarray(p["xy"], float)
        if len(xy) < 2:
            continue
        if p["kind"] == "lake":                      # no lake outlines (lakes are pits / blue)
            continue
        if p["kind"] == "text":
            if labels is None:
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


def overlay_bed(key, src, dst, proj, objs, nozzle_temp):
    """Black overlay of every plate on the bed in one go (shared passes): each plate's lines rotated like its
    mesh and placed with its object's build item transform. validate() checks the whole bed."""
    m_all = item_transforms(proj)
    bbs = object_bboxes(src, 1)
    polylines, one_pass = [], []
    extra = {"edge_lines_moved": {}, "edge_lines_lost_mm": 0.0, "placement_dev_mm": 0.0, "polylines": 0}
    for o in objs:
        doc, polys, moved, lost = overlay_polylines(o["k"], o["inside"])
        assert np.allclose(doc["local_bbox"], o["bbox"], atol=0.02), (doc["local_bbox"], o["bbox"])
        # the project's build item transform places the mesh (the CLI keeps it); the sliced bbox in plate_1.json
        # is that of the first layer, which is inset by WELD_CHAMFER along seams (more where a narrow tip is all
        # chamfer): only a cross-check
        m = m_all[o["key"]]
        bb = bbs[o["key"]]
        ib = np.r_[to_bed([[0, 0]], m)[0], to_bed([list(o["dims"])], m)[0]]
        dev = float(np.max(np.abs(np.array(bb) - ib)))
        inside_bb = bool(bb[0] >= ib[0] - 0.05 and bb[1] >= ib[1] - 0.05 and bb[2] <= ib[2] + 0.05
                         and bb[3] <= ib[3] + 0.05)
        assert inside_bb and dev < 5.0, f"{key} {o['key']}: sliced bbox {bb} vs item {ib}"
        w, h = o["bbox"][2], o["bbox"][3]
        polylines += [(to_bed(rot_xy(xy, w, h, o["rot"]), m), None) for xy, _ in polys]
        # each name in one pass (gcode_overlay one_pass): not cut into height slices that meet in notches
        for strokes in plate_labels(o["k"], per_name=True) or []:
            q = np.vstack([to_bed(rot_xy(xy, w, h, o["rot"]), m) for xy in strokes])
            one_pass.append(tuple(np.r_[q.min(0) - 0.05, q.max(0) + 0.05].tolist()))
        for kk, n in moved.items():
            extra["edge_lines_moved"][kk] = extra["edge_lines_moved"].get(kk, 0) + n
        extra["edge_lines_lost_mm"] += lost
        extra["placement_dev_mm"] = max(extra["placement_dev_mm"], dev)
    extra["polylines"] = len(polylines)
    extra["one_pass_names"] = len(one_pass)
    tool = Toolhead()
    rep = add_overlay(src, dst, 1, polylines, slot=SLOT["black"], width=WIDTH, height=HEIGHT, tool=tool,
                      wedge_fill=WEDGE_FILL, max_flow=MAX_FLOW, raised_fill=RAISED_FILL, z_offset=Z_OFFSET,
                      colour=COLOURS[0], tray_id=FILAMENT_ID, batches="auto", nozzle_temp=nozzle_temp,
                      one_pass=one_pass or None)
    os.makedirs(REN, exist_ok=True)
    info = validate(dst, 1, png=os.path.join(REN, f"{key}_validation.png"), tool=tool, report=rep)
    return rep, info, extra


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


def load_beds():
    with open(BEDS_JSON, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--beds", default="", help="bed numbers, e.g. 1,4 (default: all of beds.json)")
    ap.add_argument("--stage", default="project,slice,overlay,merge")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--nozzle-temp", default="", help="overlay nozzle temperature: 210 or per plate 9=210,10=205")
    a = ap.parse_args()
    stages = set(a.stage.split(","))
    d, meta = load()
    all_ids = sorted(int(k) for k in meta["plates"])
    bdoc = load_beds()
    beds = bdoc["beds"]
    sel = [int(x) for x in a.beds.split(",")] if a.beds else list(range(1, len(beds) + 1))
    temps = parse_temps(a.nozzle_temp, all_ids)
    for p in (PROJ, SLICED, PLATE_FINAL, SINGLE, REN):
        os.makedirs(p, exist_ok=True)
    for f in glob.glob(os.path.join(SINGLE, "P[0-9][0-9].gcode.3mf")):      # per-plate results of earlier runs
        dst = os.path.join(PLATE_FINAL, os.path.basename(f))
        if not os.path.exists(dst):
            try:
                os.replace(f, dst)
            except OSError as e:
                print(f"could not move {f}: {e}")
    summary_path = os.path.join(WORK, "summary.json")
    summary = json.load(open(summary_path, encoding="utf-8")) if os.path.exists(summary_path) else {}
    with open(TEMPLATE, encoding="utf-8") as fh:
        tcfg = json.load(fh)
    work = tempfile.mkdtemp(prefix="wm_slice_")
    layer_fine = meta["layer_ranges"][-2][1]
    for bi in sel:
        bed = beds[bi - 1]
        t0 = time.time()
        bname = bed["name"]
        single = len(bed["plates"]) == 1
        # beds.json holds the rotation the bed was built with (single-plate beds: written by the project stage)
        objs = [plate_obj(d, meta, p["plate"], p.get("rot", 0)) for p in bed["plates"]]
        key = objs[0]["key"] if single else bname      # single-plate beds keep their per-plate files
        title = f"{bname} " + " + ".join(o["info"]["name"] for o in objs)
        s = summary.setdefault(key, {})
        s.update({"name": title, "bed": bname, "plates": [o["k"] for o in objs], "set": objs[0]["info"]["set"],
                  "lakes": sum((o["info"].get("lakes", []) for o in objs), [])})
        proj = os.path.join(PROJ, f"{key}.3mf")
        sliced = os.path.join(SLICED, f"{key}.gcode.3mf")
        final = os.path.join(PLATE_FINAL if single else SINGLE, f"{key}.gcode.3mf")
        out = os.path.join(SINGLE, f"{bname}.gcode.3mf")
        if "project" in stages and (a.force or not os.path.exists(proj)):
            need_tower = max(o["n_col"] for o in objs) > 1                   # one colour: no tower needed
            if single:
                objs[0] = o = plate_obj(d, meta, objs[0]["k"], 0)     # placed afresh: unrotated first
                fp = footprint_grid(o["inside"], o["bbox"])
                offset, tower = place(fp, o["bbox"], tcfg, tower=need_tower)
                rot = 0
                if need_tower and tower is None:             # no room unrotated: the nester's rotations
                    import world_map_beds as wb
                    shp, nt, _ = wb.load_shapes([o["k"]])
                    nb = wb.try_bed((o["k"],), shp, nt, wrap_zone(tcfg), tries=40)
                    if nb and nb["tower"]:
                        rot, offset, tower = nb["plates"][0]["rot"], (nb["plates"][0]["x"], nb["plates"][0]["y"]), \
                            tuple(nb["tower"])
                        objs[0] = o = plate_obj(d, meta, o["k"], rot)
                offsets = [offset]
                bed["plates"][0].update({"rot": rot, "x": offset[0], "y": offset[1]})
                bed["tower"] = tower
            else:
                offsets = [(p["x"], p["y"]) for p in bed["plates"]]
                tower = tuple(bed["tower"]) if need_tower and bed["tower"] else None
            rng = ranges(objs[0]["info"], meta, max_z=max(o["info"]["max_z"] for o in objs))
            write_project(proj, title, [(o["key"], o["info"]["name"], o["v"], o["f"], off, o["lake"])
                                        for o, off in zip(objs, offsets)], rng, tower, layer_fine)
            s.update({"offsets": offsets, "rots": [o["rot"] for o in objs], "tower": tower,
                      "colours": max(o["n_col"] for o in objs),
                      "tower_note": "" if tower else "one colour" if not need_tower else "no room",
                      "ranges": [list(r) for r in rng]})
            print(f"{key} {title}: at {offsets}, rot {[o['rot'] * 90 for o in objs]}, tower {tower}, "
                  f"ranges {[(r[0], r[2], r[3]) for r in rng]}", flush=True)
        if "slice" in stages and (a.force or not os.path.exists(sliced)):
            res_out, res = bambu_slice.slice_one(proj, work, [FILAMENT] * len(FILAMENTS), BED_TYPE)
            bambu_slice.to_sliced_plate(res_out, sliced, FILAMENT_ID)
            set_plate_name(sliced, title)
            fl = res["sliced_plates"][0]["filaments"]
            s["slice"] = {"filaments": {int(x["id"]): [x["main_used_g"], x["total_used_g"]] for x in fl}}
            secs, _ = slice_info(sliced)
            s["slice"]["time_s"] = secs
            s["slice"]["toolchanges"], s["slice"]["lake_changes"] = lake_changes(sliced, meta["ocean_t"])
            print(f"{key}: sliced {secs / 3600:.2f} h, "
                  + ", ".join(f"F{x['id']} {x['main_used_g']:.0f}/{x['total_used_g']:.0f} g" for x in fl), flush=True)
        if "overlay" in stages and (a.force or not os.path.exists(final)):
            temp = next((temps.get(o["k"]) for o in objs if temps.get(o["k"]) is not None), None)
            rep, vinfo, extra = overlay_bed(key, sliced, final, proj, objs, temp)
            secs, fil = slice_info(final)
            dens = float(tcfg["filament_density"][0])
            g_e = rep.e_mm * FIL_AREA * dens / 1000
            g_fl = rep.flush_mm * FIL_AREA * dens / 1000
            s["overlay"] = {"summary": rep.summary(), "kept_mm": rep.length_kept, "dropped_mm": rep.length_dropped,
                            "dropped": {"collision": rep.dropped_collision, "off_part": rep.dropped_off_part,
                                        "short": rep.dropped_short},
                            "passes": [{kk: p[kk] for kk in ("z", "paths", "mm", "changes")} for p in rep.passes],
                            "black_g": g_e, "black_flush_g": g_fl, "nozzle_temp": temp, **extra,
                            "validate": {kk: vv for kk, vv in vinfo.items() if kk not in ("pass_z",)}}
            s["final"] = {"time_s": secs, "slice_info_g": {i: g for i, (_, g) in fil.items()},
                          "toolchanges": vinfo["toolchanges"]}
            print(f"{key}: {rep.summary()}", flush=True)
            print(f"   validate: md5 {vinfo['md5_ok']}, later hits {vinfo['later_moves_hits']}, same pass "
                  f"{vinfo['same_pass_hits']}, passes {vinfo['passes']}, tool changes {vinfo['toolchanges']}, "
                  f"min clear cone {vinfo['min_clear_cone']:.2f} body {vinfo['min_clear_body']:.2f} travel "
                  f"{vinfo['min_clear_travel']:.2f}, {time.time() - t0:.0f} s", flush=True)
        if single and os.path.exists(final) and (a.force or not os.path.exists(out)
                                                 or os.path.getmtime(out) < os.path.getmtime(final)):
            import shutil
            shutil.copyfile(final, out)
            set_plate_name(out, title)
        save_summary(summary_path, {key: s})
        with open(BEDS_JSON + ".tmp", "w", encoding="utf-8") as fh:              # actual single-plate placement
            json.dump(bdoc, fh, indent=1)
        os.replace(BEDS_JSON + ".tmp", BEDS_JSON)
    if "merge" in stages:
        files = [os.path.join(SINGLE, f"{b['name']}.gcode.3mf") for b in beds]
        missing = [f for f in files if not os.path.exists(f)]
        if missing:
            print("merge skipped, missing:", ", ".join(os.path.basename(f) for f in missing))
            return
        bambu_slice.merge(files, MERGED)
        expect = []                         # black + every colour band a plate on the bed reaches
        for b in beds:
            ex = {1}
            for p in b["plates"]:
                info = meta["plates"][str(p["plate"])]
                ex |= {SLOT[c[2]] for c in info["colour_ranges"] if c[0] < info["max_z"] - 1e-6}
            expect.append(sorted(ex))
        chk = check_merged(MERGED, len(files), expect)
        print(f"{os.path.basename(MERGED)}: {len(files)} beds, {os.path.getsize(MERGED) / 1e6:.0f} MB, "
              f"<item {chk['item_tags']}, md5 bad {chk['md5_bad']}, filament mismatch {chk['filament_mismatch']}")
        summary = save_summary(summary_path, {"_merged": chk})
        table(summary, beds)


def bed_key(b):
    return f"P{b['plates'][0]['plate']:02d}" if len(b["plates"]) == 1 else b["name"]


def bed_row(s):
    """time s, part g, total g, tool changes, flush / tower waste g, lake changes, black kept / dropped mm, passes, hits."""
    sl, ov, fi = s["slice"], s["overlay"], s["final"]
    part = sum(x[0] for x in sl["filaments"].values()) + ov["black_g"]
    total = sum(x[1] for x in sl["filaments"].values()) + ov["black_g"] + ov["black_flush_g"]
    return {"time_s": fi["time_s"], "part_g": part, "total_g": total, "waste_g": total - part,
            "toolchanges": fi["toolchanges"], "lake_changes": sl.get("lake_changes", 0), "kept_mm": ov["kept_mm"],
            "dropped_mm": ov["dropped_mm"], "passes": ov["validate"]["passes"],
            "hits": ov["validate"]["later_moves_hits"]}


def table(summary, beds):
    tot = np.zeros(8)
    print("\nbed  plates                     time   part g  total g  waste g  changes  lake  black kept/dropped mm"
          "  passes  hits  high lakes")
    for b in beds:
        s = summary[bed_key(b)]
        r = bed_row(s)
        t = int(r["time_s"])
        plates = " ".join(f"P{p['plate']:02d}" for p in b["plates"])
        high = ", ".join(f"{x[1] or x[0]} {x[2]:.0f} m" for x in s.get("lakes", []) if x[-1]) or "-"
        print(f"{b['name']}  {plates:24s} {t // 3600:3d}:{t % 3600 // 60:02d}  {r['part_g']:7.0f}  {r['total_g']:7.0f}"
              f"  {r['waste_g']:7.0f}  {r['toolchanges']:7d}  {r['lake_changes']:4d}  {r['kept_mm']:8.0f} / "
              f"{r['dropped_mm']:6.0f}       {r['passes']:3d}  {r['hits']:4d}  {high}"
              + ("" if s.get("tower") else f"  no tower ({s.get('tower_note', '')})"))
        tot += [t, r["part_g"], r["total_g"], r["waste_g"], r["toolchanges"], r["lake_changes"], r["kept_mm"],
                r["dropped_mm"]]
    print(f"total {len(beds)} beds {'':18s} {int(tot[0]) // 3600:3d}:{int(tot[0]) % 3600 // 60:02d}  {tot[1]:7.0f}  "
          f"{tot[2]:7.0f}  {tot[3]:7.0f}  {int(tot[4]):7d}  {int(tot[5]):4d}  {tot[6]:8.0f} / {tot[7]:6.0f}")


if __name__ == "__main__":
    main()
