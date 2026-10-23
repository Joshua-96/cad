"""Country names for the black overlay, placed against the sliced print so that every placed name prints
complete. world_map_print.py takes the names from exports/druck/labels.json (when it exists) instead of the
"text" lines of overlay_lines_overlay/Pkk.json.

Why: world_map.py places names on the raster only (free land, few steep cells). The overlay then drops what
the toolhead cannot reach (cone / housing against the relief), what hangs over an edge or a steep flank, and
the stubs left over; on the print many names came out as fragments.

Prediction (per bed, from the sliced G-code before the overlay; the same tests as gcode_overlay.plan_paths):
at an overlay pass after layer top Z the printed surface is min(final surface, Z); a max filter commutes with
that, so per stroke point
  tip      = max surface within the contact radius + bead height
  on part  = material under the centre, <= max_air under the bead, <= DROP_SAFE * max_drop down within the bead
  pass Z   = first layer top >= tip + batch_margin + Z_WINDOW (the window must reach this high); a name is
             printed in one pass (world_map_print passes its box as gcode_overlay one_pass), so for its
             points tip = the name's highest tip here
  housing  = tip + clearance - min(box max of the surface, Z) >= margin_body + MARGIN_EXTRA
  cone     = min over the cone of tip + cone_z(d) - min(surface, Z) >= margin_cone + MARGIN_EXTRA
Search: per plate a raster of printable cells (cone against the final surface: stricter), so a label fits
where its stroke cells (+1 cell) are printable and keep world_map's gap to borders, coast, lakes and rivers, and
its box lies on land clear of borders and lakes (a river may pass between the letters) at least EDGE_MM inside
its plate; the nearest positions are then checked exactly at the stroke points. After the overlay run, --check
measures what the G-code really prints of every name.

One pass per name: the overlay schedules a pass at nearly every layer top, and a point joins the first pass
after its own bead top is finished, so a name on a slope was cut into height slices printed in up to 12
passes; where the slices met, the planner dropped stubs and crossing ends (1-3.5 mm gaps in KASACHSTAN,
SAUDI-ARABIEN, ARGENTINIEN, ...). world_map_print passes every name's box as gcode_overlay's one_pass: its
strokes become printable together once the highest one is finished.

--iterate: --place, dry runs of the beds whose names changed (world_map_print's overlay without validate),
partial names excluded (search / pad: that position; world_map: dropped), until all print complete; a
country whose name came out partial at MAX_TRIES positions gets none.

Label pads (--pads, for countries >= MIN_AREA that --place left without any label): world_map.py flattens the
relief under the name towards one level, each cell by at most PAD_MAX (0.5 mm; relief beyond that stays as up
to +-PAD_RESID), fading out over PAD_FADE, not across a colour band height. Rugged countries (Spain, Turkey,
Iran, Japan, Italy, Mexico) would need 0.8-3 mm for a full name, so in practice a pad carries a code;
exports/druck/label_pads.json is curated by hand afterwards (a pad that shows as a terrace on gentle ground
is removed) and world_map.py --black-mode overlay must run again, then the padded plates' beds are sliced
again before --place.

Countries with >= MIN_AREA mm^2 land get a searched name (full name, two lines, then the ISO alpha-3 code;
caps NAME_CAPS / CODE_CAPS; rotations ROTS; largest cap first, a rotation costs ROT_COST mm of cap). Smaller
ones keep their world_map name only if it printed complete (labels_before.json), else none.

python world_map_labels.py --diagnose   what the current G-code prints of each name (table + zoom renders)
python world_map_labels.py --place      write exports/druck/labels.json
python world_map_labels.py --pads       write exports/druck/label_pads.json (read by world_map.py)
python world_map_labels.py --iterate B01,B02 [--rounds 6]   place + dry runs until every name is complete
python world_map_labels.py --check      after the overlay: printed fraction per name (labels_after.json);
                                        partial names are excluded / dropped for the next --place
"""
import argparse
import json
import math
import os
import sys
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
from scipy.signal import fftconvolve
from scipy.spatial import cKDTree
from shapely.affinity import rotate as sh_rotate, translate as sh_translate
from shapely.geometry import MultiLineString, box as sh_box

import world_map as W
import world_map_plates as WP
import world_map_print as wp
from gcode_overlay import (END_MARK, OV_END, OV_START, HeightField, Toolhead, _resample, extrusion_segments,
                           item_transforms, layer_insertions, parse_config, rasterize_segments, to_bed)

CACHE = os.path.join(wp.WORK, "labels_cache")
LABELS_JSON = os.path.join(wp.WORK, "labels.json")
BEFORE_JSON = os.path.join(wp.WORK, "labels_before.json")
AFTER_JSON = os.path.join(wp.WORK, "labels_after.json")
ZOOM = os.path.join(wp.REN, "labels")
MIN_AREA = 100.0         # mm^2 land (~110 000 km^2): medium / large countries get a searched name
NAME_CAPS = W.NAME_CAPS  # 7 .. 3.5 mm
CODE_CAPS = (5.0, 4.0, 3.5)
ROTS = (0, 15, -15, 30, -30, 45, -45, 60, -60, 90, -90)
ROT_COST = 1.0 / 15      # mm of cap per degree (a 30 deg name ranks like a 2 mm smaller one)
KEEP_OLD = 1.0           # a complete world_map name stays unless a searched one scores this much more
TWO_COST = 0.5           # mm of cap: two lines rank below one line
EDGE_MM = 2.0            # label box from the plate edge
MARGIN_EXTRA = (0.1, 0.3)   # cone / housing clearance beyond the overlay's margins
Z_WINDOW = 1.5          # clearance must hold up to the pass after tip + this (the overlay schedules a pass
                         # anywhere in a point's window, often at its top: a wide window keeps the name in one piece)
GOOD_PRINTED = 95.0      # a name counts as complete: >= this % of its stroke length printed and no gap
GOOD_GAP = 1.3           # longer than this (mm; the overlay leaves notches up to ~1 mm where strokes meet)
DROP_SAFE = 0.8          # max surface drop within the bead: this fraction of the overlay's max_drop
N_EXACT = 40             # positions checked exactly per configuration (nearest first, >= 1 mm apart)
N_OK = 8                 # ... stop after this many printable ones
SLOPE_COST = 20.0        # mm of distance per mm of tip range across the label (flatter preferred)
DS = 0.125               # exact check: stroke points this far apart
HEIGHT = wp.HEIGHT
COVER_TOL = 0.12         # a stroke point counts as printed if an overlay bead centre is this close


def log(*a):
    print(*a, flush=True)


# --- inputs (world_map rasters, as in its main) ----------------------------------------------------------------
def inputs():
    path = os.path.join(CACHE, "inputs.npz")
    feats = W.load_features("ne_50m_admin_0_countries.geojson")
    if os.path.exists(path):
        z = np.load(path)
        if "zcell" in z.files:
            return {k: z[k] for k in z.files}, feats
    os.makedirs(CACHE, exist_ok=True)
    country, elev, _, _, _, inside, _, _, _ = W.build_rasters()
    country = WP.fix_land(country, inside, W.CELL)
    land = country > 0
    lakes, rivers, _ = W.water_rasters(land)
    zcell, _, _ = W.cell_heights(land, elev, lakes, rivers)
    del elev
    plate = np.load(wp.SRC_NPZ)["plate_raster"].astype(np.int32)
    assert plate.shape == country.shape
    borders = W.line_cells(country, land, W.BORDER_CELLS) | W.line_cells(plate, plate > 0, W.BORDER_CELLS)
    coast = land & ndimage.binary_dilation(~land)
    lake = lakes > 0
    free = land & ~ndimage.binary_dilation(borders | lake | rivers | coast, iterations=W.GAP_CELLS)
    free_code = land & ~ndimage.binary_dilation(borders | lake, iterations=W.GAP_CELLS)
    steep = (ndimage.maximum_filter(zcell, W.STEEP_WIN) - ndimage.minimum_filter(zcell, W.STEEP_WIN)) > W.STEEP
    pe = np.zeros(plate.shape, bool)                  # plate edge: plate changes, raster border
    dv, dh = plate[:-1] != plate[1:], plate[:, :-1] != plate[:, 1:]
    pe[:-1] |= dv
    pe[1:] |= dv
    pe[:, :-1] |= dh
    pe[:, 1:] |= dh
    pe[[0, -1]] = True
    pe[:, [0, -1]] = True
    edge_ok = ndimage.distance_transform_edt(~pe) * W.CELL >= EDGE_MM
    out = {"country": country.astype(np.int32), "plate": plate, "free": free, "free_code": free_code,
           "steep": steep, "edge_ok": edge_ok, "zcell": zcell.astype(np.float32),
           "padable": land & ~lake & ~rivers}
    np.savez_compressed(path, **out)
    return out, feats


def countries(inp, feats):
    cids, cnt = np.unique(inp["country"][inp["country"] > 0], return_counts=True)
    out = {}
    for cid, n in zip(cids, cnt):
        pr = feats[cid - 1]["properties"]
        lx, ly = W.mbt_forward(np.array([pr["LABEL_X"]], float), np.array([pr["LABEL_Y"]], float))
        out[int(cid)] = {"cid": int(cid), "name": (pr.get("NAME_DE") or pr["NAME"]).upper(), "a3": pr["ADM0_A3"],
                         "area": float(n * W.CELL ** 2), "label_xy": (float(lx[0] * W.SCALE), float(ly[0] * W.SCALE))}
    return out


def old_labels(inp, feats):
    """world_map.place_names as it ran (same inputs): {cid: label}."""
    _, shapes, placed, _ = W.place_names(inp["country"], feats, inp["free"], inp["free_code"], inp["steep"])
    by = {}
    for ((r, c), _, strokes), (t, cap) in zip(shapes, placed):
        cid = int(inp["country"][r, c])
        by[cid] = {"text": t, "cap": cap, "rot": 0, "plate": int(inp["plate"][r, c]), "source": "world_map",
                   "strokes": [np.asarray(s, float) for s in strokes]}
    return by


def check_old_against_lines(old, frames):
    """The reproduced names must be the "text" lines of overlay_lines_overlay (same plate, same strokes)."""
    bad = 0
    for k in sorted({o["plate"] for o in old.values()}):
        with open(os.path.join(wp.LINES, f"P{k:02d}.json"), encoding="utf-8") as fh:
            doc = json.load(fh)
        ref = np.vstack([np.asarray(p["xy"]) for p in doc["polylines"] if p["kind"] == "text"])
        mine = np.vstack([frames[k]["to_local"](s) for o in old.values() if o["plate"] == k for s in o["strokes"]])
        dd = cKDTree(ref).query(mine)[0]
        if len(ref) != len(mine) or dd.max() > 0.01:
            bad += 1
            log(f"P{k:02d}: text lines {len(ref)} pts, reproduced {len(mine)}, max dev {dd.max():.3f}")
    return bad


# --- beds: global map mm -> plate-local -> bed mm --------------------------------------------------------------
def bed_frames():
    """{plate: {"bed", "key", "to_local", "to_bed"}} from beds.json and the bed projects."""
    d, meta = wp.load()
    out = {}
    for b in wp.load_beds()["beds"]:
        key = wp.bed_key(b)
        m_all = item_transforms(os.path.join(wp.PROJ, f"{key}.3mf"))
        for p in b["plates"]:
            k = p["plate"]
            M = np.array(meta["plates"][str(k)]["bed_transform"])
            vb = d[f"P{k}_v"][:, :2].astype(np.float64) @ M[:, :2].T + M[:, 2]
            lo = vb.min(0)
            w, h = vb.max(0) - lo
            m = m_all[f"P{k:02d}"]

            def to_local(xy, M=M, lo=lo):
                return np.asarray(xy, float) @ M[:, :2].T + M[:, 2] - lo

            def to_bedf(xy, M=M, lo=lo, w=w, h=h, r=p["rot"], m=m):
                return to_bed(wp.rot_xy(np.asarray(xy, float) @ M[:, :2].T + M[:, 2] - lo, w, h, r), m)
            out[k] = {"bed": b["name"], "key": key, "to_local": to_local, "to_bed": to_bedf}
    return out


# --- printed surface per bed (before the overlay) -------------------------------------------------------------
class Surface:
    def __init__(self, key):
        path = os.path.join(CACHE, f"surf_{key}.npz")
        if os.path.exists(path):
            z = np.load(path)
            zz, tops, cdil, self.layer_h = z["z"], z["tops"], z["cdil"], float(z["layer_h"])
        else:
            with zipfile.ZipFile(os.path.join(wp.SLICED, f"{key}.gcode.3mf")) as zf:
                lines = zf.read("Metadata/plate_1.gcode").decode("utf-8").split("\n")
            end = next(i for i, ln in enumerate(lines) if ln.startswith(END_MARK))
            if lines[end - 1].startswith("; FEATURE: Custom"):
                end -= 1
            self.layer_h = float(parse_config(lines).get("layer_height", "0.2"))
            tops = np.array(sorted({round(z, 4) for z, _, _ in layer_insertions(lines, end)}), float)
            seg = extrusion_segments(lines[:end])
            del lines
            zz = rasterize_segments(seg, 0.1, (256.0, 256.0)).z
            del seg
            cdil = self._cone_dilation(zz)
            os.makedirs(CACHE, exist_ok=True)
            np.savez_compressed(path, z=zz, tops=tops, cdil=cdil, layer_h=self.layer_h)
        self.hf = HeightField(zz, 0.0, 0.0, 0.1)
        self.tops, self.cdil = tops, cdil
        self.tool = t = Toolhead()
        self.max_drop = self.layer_h + 0.15                  # add_overlay's default
        dy, dx, dd = self.hf.offsets(t.tip_radius, t.cone_radius + self.hf.cell)
        self.cone = (dy, dx, t.cone_z(np.maximum(dd - self.hf.cell, 0.0)))
        self.bodies = [(self.hf.maxfilter_box(x0, x1, y0, y1), clr) for x0, x1, y0, y1, clr in t.boxes()]

    @staticmethod
    def _cone_dilation(z):
        """max over the cone of (surface - cone_z(d - cell)) on the final surface: flat to tip_radius + cell,
        then the 50 deg flank to cone_radius + cell, as repeated small cones (0.5 mm each)."""
        t = Toolhead()
        c = 0.1
        r0 = int(round((t.tip_radius + c) / c))
        yy, xx = np.mgrid[-r0:r0 + 1, -r0:r0 + 1]
        out = ndimage.grey_dilation(z, footprint=np.hypot(xx, yy) <= r0 + 1e-9, mode="constant", cval=0.0)
        n = 5
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
        d = np.hypot(xx, yy) * c
        fp = d <= n * c + 1e-9
        st = np.where(fp, -d / math.tan(math.radians(t.cone_half_angle)), 0.0)
        for _ in range(int(math.ceil((t.cone_radius - t.tip_radius) / (n * c) - 1e-9))):
            out = ndimage.grey_dilation(out, footprint=fp, structure=st, mode="constant", cval=-100.0)
        return out.astype(np.float32)

    def tests(self, xy, exact=True, extra=0.0, one_pass=False):
        """Per point (bed mm): reason (0 ok, 1 off part, 2 edge / steep, 3 cone, 4 housing) and tip z.
        exact=False: cone against the final surface (stricter; from the dilation, no gather). extra: radii
        grown by this (a cell centre standing for its whole cell). one_pass: the points are one name, printed
        in one pass (world_map_print: gcode_overlay one_pass) once its highest point is finished, so the
        clearance must hold from there."""
        hf, t = self.hf, self.tool
        xy = np.atleast_2d(np.asarray(xy, float))
        tip = hf.max_disk(xy, t.tip_radius + 0.125 + extra) + HEIGHT
        under = hf.at(xy) if not extra else hf.min_disk(xy, extra)
        why = np.zeros(len(xy), np.int8)
        off = under <= 0.05
        edge = ~off & ((tip - HEIGHT - under > 0.45)
                       | (under - hf.min_disk(xy, 0.5 * wp.WIDTH + extra) > DROP_SAFE * self.max_drop))
        why[edge] = 2
        why[off] = 1
        i = np.searchsorted(self.tops, (np.full_like(tip, tip.max()) if one_pass and len(tip) else tip)
                            + 0.1 + Z_WINDOW - 1e-6)
        zp = np.where(i < len(self.tops) - 1, self.tops[np.minimum(i, len(self.tops) - 1)], np.inf)
        body = np.full(len(xy), np.inf)
        for grid, clr in self.bodies:
            body = np.minimum(body, tip + clr - np.minimum(hf.at(xy, grid), zp))
        why[(why == 0) & (body < t.margin_body + MARGIN_EXTRA[1])] = 4
        sel = np.flatnonzero(why == 0)
        if len(sel):
            if exact:
                dy, dx, kz = self.cone
                ts, zs = tip[sel], zp[sel]
                cone = hf.gather(xy[sel], dy, dx,
                                 lambda v, s: (ts[s, None] + kz[None, :] - np.minimum(v, zs[s, None])).min(1))
            else:
                cone = tip[sel] - hf.at(xy[sel], self.cdil)
            why[sel[cone < t.margin_cone + MARGIN_EXTRA[0]]] = 3
        return why, tip


_SURF = {}


def surface(key):
    if key not in _SURF:
        _SURF[key] = Surface(key)                    # ~80 MB per bed
    return _SURF[key]


# --- per plate: printable cells on the global raster ----------------------------------------------------------
def plate_ok(k, inp, frames):
    """(row slice, col slice, ok raster, tip raster) over plate k's raster bbox: land cells of plate k whose
    whole cell passes the (stricter, non-exact) tests."""
    sl = ndimage.find_objects((inp["plate"] == k).astype(np.int8))[0]
    path = os.path.join(CACHE, f"ok_P{k:02d}.npz")
    if os.path.exists(path):
        z = np.load(path)
        return sl, z["ok"], z["tip"]
    pm = inp["plate"][sl] == k
    rr, cc = np.nonzero(pm & (inp["country"][sl] > 0))
    gx = W.X0 + (sl[1].start + cc + 0.5) * W.CELL
    gy = W.Y0 - (sl[0].start + rr + 0.5) * W.CELL
    xy = frames[k]["to_bed"](np.column_stack([gx, gy]))
    why, tip = surface(frames[k]["key"]).tests(xy, exact=False, extra=0.18)
    ok = np.zeros(pm.shape, bool)
    ok[rr, cc] = why == 0
    tipr = np.zeros(pm.shape, np.float32)
    tipr[rr, cc] = tip
    os.makedirs(CACHE, exist_ok=True)
    np.savez_compressed(path, ok=ok, tip=tipr)
    return sl, ok, tipr


# --- what the final G-code printed --------------------------------------------------------------------------------
def printed_points(final):
    """Overlay extrusion of a finished bed file, every 0.05 mm: (N, 2)."""
    with zipfile.ZipFile(final) as zf:
        lines = zf.read("Metadata/plate_1.gcode").decode("utf-8").split("\n")
    out, inside, in_tc, x, y, ext = [], False, False, 0.0, 0.0, False
    for ln in lines:
        if ln.startswith(OV_START):
            inside = True
            continue
        if ln.startswith(OV_END):
            inside = False
            continue
        if not ln.startswith(("G1 ", "G0 ", "G2 ", "G3 ", "M620 S", "M621 S")):
            continue
        if ln.startswith("M620 S"):
            in_tc = in_tc or ln.rstrip().endswith("A")
            continue
        if ln.startswith("M621 S"):
            in_tc = False
            continue
        w = {}
        for tok in ln.split(";")[0].split()[1:]:
            try:
                w[tok[0]] = float(tok[1:])
            except ValueError:
                pass
        nx, ny = w.get("X", x), w.get("Y", y)
        # extruding, or coasting (no E, no feed rate) right after extruding: the end of a short path
        e = inside and not in_tc and ln.startswith("G1 ") and (nx != x or ny != y) and             (w.get("E", 0) > 0 or (ext and "E" not in w and "F" not in w))
        if e:
            out.append(_resample(np.array([[x, y], [nx, ny]]), 0.05))
        ext = e
        x, y = nx, ny
    return np.vstack(out) if out else np.zeros((0, 2))


def coverage(strokes_bed, tree):
    """Fraction of stroke length printed, and per stroke (points every 0.1 mm, printed flags)."""
    tot, ok, flags = 0.0, 0.0, []
    for s in strokes_bed:
        p = _resample(np.asarray(s, float), 0.1)
        hit = (tree.query(p, distance_upper_bound=COVER_TOL)[0] < np.inf) if tree is not None \
            else np.zeros(len(p), bool)
        seg = np.hypot(*np.diff(p, axis=0).T)
        tot += seg.sum()
        ok += seg[hit[:-1] & hit[1:]].sum()
        flags.append((p, hit))
    return (ok / tot if tot else 1.0), flags


# --- glyphs -----------------------------------------------------------------------------------------------------
_GLYPH = {}


def glyph(text, cap, rot):
    """Strokes (mm, centred on their bbox centre, rotated rot deg CCW), the box raster (the unrotated bbox of
    the strokes + STROKE / 2, rotated) and the stroke raster (strokes + STROKE / 2 + one cell), both at CELL
    with pixel (0, 0)'s NW corner at (minx, maxy)."""
    key = (text, cap, rot)
    if key not in _GLYPH:
        _, _, strokes = W.text_shape(text, cap)
        ml = MultiLineString([s for s in strokes])
        bx0, by0, bx1, by1 = ml.bounds
        cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
        st = [np.asarray(g.coords) - [cx, cy] for g in sh_rotate(ml, rot, origin=(cx, cy)).geoms]
        rect = sh_box(bx0 - cx, by0 - cy, bx1 - cx, by1 - cy).buffer(W.STROKE / 2, join_style=2)
        rect = sh_rotate(rect, rot, origin=(0, 0))
        strk = MultiLineString(st).buffer(W.STROKE / 2 + W.CELL, quad_segs=3)
        minx, miny, maxx, maxy = rect.union(strk).bounds
        size = (int(np.ceil((maxx - minx) / W.CELL)) + 1, int(np.ceil((maxy - miny) / W.CELL)) + 1)

        def raster(g):
            img = Image.new("1", size, 0)
            dr = ImageDraw.Draw(img)
            for poly in getattr(g, "geoms", [g]):
                for j, ring in enumerate([poly.exterior, *poly.interiors]):
                    dr.polygon([((x - minx) / W.CELL, (maxy - y) / W.CELL) for x, y in np.asarray(ring.coords)],
                               fill=0 if j else 1, outline=1)
            return np.array(img, bool)
        _GLYPH[key] = (st, raster(rect), raster(strk), (minx, maxy))
    return _GLYPH[key]


def is_code(text):
    return len(text.replace("\n", "").replace(" ", "")) <= 3


def score(text, cap, rot):
    return cap - ROT_COST * abs(rot) - (TWO_COST if "\n" in text else 0.0) - (10.0 if is_code(text) else 0.0)


def configs(c):
    two = W._two_lines(c["name"])
    cf = [(c["name"], cap, r) for cap in NAME_CAPS for r in ROTS]
    if two:
        cf += [(two, cap, r) for cap in NAME_CAPS for r in ROTS]
    cf += [(c["a3"], cap, r) for cap in CODE_CAPS for r in (0, 15, -15, 30, -30, 45, -45, 90, -90)]
    return sorted(cf, key=lambda t: -score(*t))


def exact_ok(strokes_g, fr):
    pts = np.vstack([_resample(fr["to_bed"](s), DS) for s in strokes_g])
    return surface(fr["key"]).tests(pts, exact=True, one_pass=True)


EXCL_R = 3.0             # mm: a name that failed is not tried again this close to where it failed
MAX_TRIES = 3            # a country whose searched name came out partial this often gets none


def excluded(cand, exclude):
    """cand (text, cap, rot, plate, x, y) failed before (same text / cap / rotation / plate within EXCL_R)."""
    return any(len(e) == 6 and tuple(e[:4]) == tuple(cand[:4]) and math.hypot(e[4] - cand[4], e[5] - cand[5]) < EXCL_R
               for e in exclude)


def search(c, inp, frames, exclude=()):
    """Best printable label of country c (dict) or None. exclude: candidate keys not to use again."""
    cid = c["cid"]
    cm_all = inp["country"] == cid
    sl_c = ndimage.find_objects(cm_all.astype(np.int8))[0]
    pad = 4
    r0, c0 = max(sl_c[0].start - pad, 0), max(sl_c[1].start - pad, 0)
    r1, c1 = sl_c[0].stop + pad, sl_c[1].stop + pad
    win = (slice(r0, r1), slice(c0, c1))
    cm = cm_all[win]
    plates = [int(k) for k in np.unique(inp["plate"][win][cm]) if int(k) in frames]
    lpc, lpr = W.to_px(*c["label_xy"])
    pl = {}
    for k in plates:
        sl, ok, _ = plate_ok(k, inp, frames)
        a0, a1 = max(r0, sl[0].start), min(r1, sl[0].stop)
        b0, b1 = max(c0, sl[1].start), min(c1, sl[1].stop)
        if a0 >= a1 or b0 >= b1:
            continue
        pok = np.zeros(cm.shape, bool)
        pok[a0 - r0:a1 - r0, b0 - c0:b1 - c0] = ok[a0 - sl[0].start:a1 - sl[0].start, b0 - sl[1].start:b1 - sl[1].start]
        base = cm & (inp["plate"][win] == k) & inp["edge_ok"][win]
        pl[k] = {"code": base & inp["free_code"][win], "pok": pok & cm, "pok_name": pok & cm & inp["free"][win]}
    tried = 0
    for text, cap, rot in configs(c):
        st, rect, strk, (gminx, gmaxy) = glyph(text, cap, rot)
        h, w = rect.shape
        found = []
        for k, P in pl.items():
            fm, sm = P["code"], P["pok"] if is_code(text) else P["pok_name"]
            if fm.sum() < rect.sum() or h > fm.shape[0] or w > fm.shape[1]:
                continue
            bad = fftconvolve((~fm).astype(np.float32), rect[::-1, ::-1].astype(np.float32), mode="valid")
            bad += fftconvolve((~sm).astype(np.float32), strk[::-1, ::-1].astype(np.float32), mode="valid")
            rs, cs = np.nonzero(bad < 0.5)
            if not len(rs):
                continue
            dist = np.hypot(r0 + rs + h / 2 - lpr, c0 + cs + w / 2 - lpc) * W.CELL
            taken, n = [], 0
            for j in np.argsort(dist, kind="stable"):
                if n >= N_EXACT or len(found) >= N_OK:
                    break
                if any(abs(rs[j] - q[0]) < 4 and abs(cs[j] - q[1]) < 4 for q in taken):
                    continue
                taken.append((rs[j], cs[j]))
                gx = round(float(W.X0 + (c0 + cs[j]) * W.CELL - gminx), 3)
                gy = round(float(W.Y0 - (r0 + rs[j]) * W.CELL - gmaxy), 3)
                cand = (text, cap, rot, k, gx, gy)
                if excluded(cand, exclude):
                    continue
                n += 1
                tried += 1
                strokes = [s + [gx, gy] for s in st]
                why, tip = exact_ok(strokes, frames[k])
                if (why != 0).any():
                    continue
                rng = float(np.ptp(tip))
                found.append((float(dist[j]) + SLOPE_COST * rng, cand, strokes, float(dist[j]), rng))
        if found:
            _, cand, strokes, dist, rng = min(found, key=lambda f: f[0])
            return {"text": text.replace("\n", " "), "lines": text, "cap": cap, "rot": rot, "plate": cand[3],
                    "cand": list(cand), "dist_mm": round(dist, 1), "tip_range": round(rng, 2), "source": "search",
                    "strokes": strokes}
    return None


# --- measuring and rendering ------------------------------------------------------------------------------------
REASONS = {1: "off part", 2: "edge/steep", 3: "cone", 4: "housing", 0: "stub/crossing"}


def measure(labels, frames, tag, paths=None):
    """Per label: printed fraction in its bed's final G-code (paths: {bed: other G-code}, only those beds) and
    the predicted reasons of the unprinted part."""
    out = {}
    for b in sorted({frames[o["plate"]]["bed"] for o in labels.values()}):
        if paths is not None and b not in paths:
            continue
        pts = printed_points(paths[b] if paths is not None else os.path.join(wp.SINGLE, f"{b}.gcode.3mf"))
        tree = cKDTree(pts) if len(pts) else None
        log(f"{tag} {b}: {len(pts)} overlay points")
        for cid, o in labels.items():
            fr = frames[o["plate"]]
            if fr["bed"] != b:
                continue
            cov, flags = coverage([fr["to_bed"](s) for s in o["strokes"]], tree)
            p = np.vstack([q for q, _ in flags])
            miss = ~np.concatenate([f for _, f in flags])
            why, tip = surface(fr["key"]).tests(p, exact=True, one_pass=True)
            reasons = {}
            for r, nm in REASONS.items():
                n = int((why[miss] == r).sum())
                if n:
                    reasons[nm] = round(100.0 * n / len(p), 1)
            gap = 0.0                                 # longest unprinted run along a stroke (mm)
            for q, f in flags:
                run = 0.0
                for ln, ok in zip(np.hypot(*np.diff(q, axis=0).T), f[:-1] & f[1:]):
                    run = 0.0 if ok else run + ln
                    gap = max(gap, run)
            out[cid] = {"printed": round(100 * cov, 1), "dropped_pct": round(100 * (1 - cov), 1), "why": reasons,
                        "gap_mm": round(gap, 2),
                        "pred_bad_pct": round(100.0 * float((why != 0).mean()), 1), "bed": b,
                        "tip_range": round(float(np.ptp(tip)), 2)}
    return out


def render_zoom(c, o, m, frames, path, pts_cache):
    """Bed surface (grey), the name's strokes (red, bead width) and the printed overlay (black) on top."""
    fr = frames[o["plate"]]
    surf = surface(fr["key"])
    b = fr["bed"]
    if b not in pts_cache:
        pts_cache.clear()
        pts = printed_points(os.path.join(wp.SINGLE, f"{b}.gcode.3mf"))
        pts_cache[b] = pts
    pts = pts_cache[b]
    sb = [fr["to_bed"](s) for s in o["strokes"]]
    allp = np.vstack(sb)
    x0, y0 = np.maximum(allp.min(0) - 4, 0)
    x1, y1 = np.minimum(allp.max(0) + 4, 256)
    i0, i1, j0, j1 = int(x0 / 0.1), int(math.ceil(x1 / 0.1)), int(y0 / 0.1), int(math.ceil(y1 / 0.1))
    sc = int(np.clip(1400 / (i1 - i0), 2, 12))          # image px per 0.1 mm cell
    z = surf.hf.z[j0:j1, i0:i1][::-1]
    lo, hi = np.percentile(z[z > 0], [1, 99]) if (z > 0).any() else (0, 1)
    g = (120 + 120 * np.clip((z - lo) / max(hi - lo, 1e-3), 0, 1)).astype(np.uint8)
    g[z <= 0] = 255
    img = Image.fromarray(g, "L").resize((g.shape[1] * sc, g.shape[0] * sc), Image.NEAREST).convert("RGB")
    dr = ImageDraw.Draw(img)
    px = sc / 0.1
    ox, oy = i0 * 0.1, j1 * 0.1

    def P(q):
        return [((x - ox) * px, (oy - y) * px) for x, y in q]
    bw = max(1, int(round(wp.WIDTH * px)))
    for s in sb:
        dr.line(P(s), fill=(235, 40, 40), width=bw, joint="curve")
    sel = pts[(pts[:, 0] > x0) & (pts[:, 0] < x1) & (pts[:, 1] > y0) & (pts[:, 1] < y1)]
    r = wp.WIDTH / 2 * px
    for x, y in P(sel):
        dr.ellipse([x - r, y - r, x + r, y + r], fill=(15, 15, 15))
    try:
        font = ImageFont.truetype("arial.ttf", 20)
    except OSError:
        font = ImageFont.load_default()
    txt = (f"{c['a3']} {c['name']}: '{o['text']}' cap {o['cap']} rot {o['rot']}, P{o['plate']:02d} {b}, "
           f"printed {m['printed']:.0f} %  " + ", ".join(f"{k} {v}%" for k, v in m["why"].items())
           + "   (red = name, black = printed overlay)")
    dr.rectangle([0, 0, img.width, 28], fill=(255, 255, 255))
    dr.text((6, 3), txt, fill=(0, 0, 0), font=font)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path)


def table_rows(cs, labels, meas):
    rows = []
    for cid, c in sorted(cs.items(), key=lambda kv: -kv[1]["area"]):
        o, m = labels.get(cid), meas.get(cid, {})
        rows.append({"cid": cid, "a3": c["a3"], "name": c["name"], "area_mm2": round(c["area"]),
                     "km2": round(c["area"] * 1100, -3), "text": o["text"] if o else "",
                     "cap": o["cap"] if o else None, "rot": o["rot"] if o else None,
                     "plate": o["plate"] if o else None, "bed": m.get("bed"), "printed_pct": m.get("printed"),
                     "dropped_pct": m.get("dropped_pct"), "gap_mm": m.get("gap_mm"), "complete": complete(m),
                     "why": m.get("why", {}), "source": o["source"] if o else ""})
    return rows


def print_table(rows, min_area=MIN_AREA):
    log(f"{'A3':4} {'country':24} {'mm2':>6} {'label':26} {'cap':>4} {'rot':>4} {'plate':>5} {'bed':>4} "
        f"{'printed':>7} {'gap':>5}  why (% of stroke length)")
    for r in rows:
        if r["area_mm2"] < min_area and (r["printed_pct"] is None or r["complete"]):
            continue
        log(f"{r['a3']:4} {r['name'][:24]:24} {r['area_mm2']:6d} {(r['text'] or '-')[:26]:26} "
            f"{'' if r['cap'] is None else r['cap']:>4} {'' if r['rot'] is None else r['rot']:>4} "
            f"{'' if r['plate'] is None else 'P%02d' % r['plate']:>5} {r['bed'] or '':>4} "
            f"{'' if r['printed_pct'] is None else '%.0f %%' % r['printed_pct']:>7} "
            f"{'' if r['gap_mm'] is None else '%.1f' % r['gap_mm']:>5}  "
            + ", ".join(f"{k} {v}" for k, v in r["why"].items()))


def jsonable(labels):
    return {str(cid): {k: (v if k != "strokes" else [np.round(s, 3).tolist() for s in v]) for k, v in o.items()}
            for cid, o in labels.items()}


def unjson(doc):
    return {int(cid): {**o, "strokes": [np.asarray(s, float) for s in o["strokes"]]} for cid, o in doc.items()}


def renders(cs, labels, meas, frames, a3s, prefix):
    by_a3 = {c["a3"]: cid for cid, c in cs.items()}
    sel = [by_a3[a] for a in a3s if by_a3.get(a) in labels and by_a3[a] in meas]
    cache = {}
    for cid in sorted(set(sel), key=lambda q: meas[q]["bed"]):
        p = os.path.join(ZOOM, f"{prefix}_{cs[cid]['a3']}.png")
        render_zoom(cs[cid], labels[cid], meas[cid], frames, p, cache)
        log("zoom", p)


# --- inlay (world_map.py BLACK_MODE "inlay"): no toolhead, the names only need free land -----------------------------
INLAY_JSON = os.path.join(wp.WORK, "labels_inlay.json")   # read by world_map.py in inlay mode
INLAY_STEEP_COST = W.STEEP_COST   # mm of distance per % steep cells under the label (flatter ground preferred)


def search_inlay(c, inp):
    """Best inlay label of country c: the configuration with the best score (largest cap, little rotation, one
    line, name before code) whose box lies on the country's land clear of borders and lakes (a river may pass
    between the letters), EDGE_MM inside one plate, and whose strokes (+ STROKE / 2 + one cell) keep world_map's
    gap to borders, coast, lakes and rivers; the position nearest the label point (+ a steepness cost)."""
    cid = c["cid"]
    cm_all = inp["country"] == cid
    sl_c = ndimage.find_objects(cm_all.astype(np.int8))[0]
    pad = 4
    r0, c0 = max(sl_c[0].start - pad, 0), max(sl_c[1].start - pad, 0)
    r1, c1 = sl_c[0].stop + pad, sl_c[1].stop + pad
    win = (slice(r0, r1), slice(c0, c1))
    cm = cm_all[win]
    plates = [int(k) for k in np.unique(inp["plate"][win][cm]) if k > 0]
    lpc, lpr = W.to_px(*c["label_xy"])
    steep = inp["steep"][win].astype(np.float32)
    pl = {}
    for k in plates:
        base = cm & (inp["plate"][win] == k) & inp["edge_ok"][win]
        pl[k] = {"code": base & inp["free_code"][win], "name": base & inp["free"][win]}
    for text, cap, rot in configs(c):
        st, rect, strk, (gminx, gmaxy) = glyph(text, cap, rot)
        h, w = rect.shape
        best = None
        for k, P in pl.items():
            fm, sm = P["code"], P["code"] if is_code(text) else P["name"]
            if fm.sum() < rect.sum() or h > fm.shape[0] or w > fm.shape[1]:
                continue
            bad = fftconvolve((~fm).astype(np.float32), rect[::-1, ::-1].astype(np.float32), mode="valid")
            bad += fftconvolve((~sm).astype(np.float32), strk[::-1, ::-1].astype(np.float32), mode="valid")
            rs, cs = np.nonzero(bad < 0.5)
            if not len(rs):
                continue
            stp = fftconvolve(steep, rect[::-1, ::-1].astype(np.float32), mode="valid")[rs, cs] / rect.sum()
            dist = np.hypot(r0 + rs + h / 2 - lpr, c0 + cs + w / 2 - lpc) * W.CELL
            cost = dist + INLAY_STEEP_COST * stp * 100
            j = int(np.argmin(cost))
            if best is None or cost[j] < best[0]:
                best = (float(cost[j]), k, rs[j], cs[j], float(dist[j]), float(stp[j]))
        if best is not None:
            _, k, rr, cc, dist, stp = best
            gx = round(float(W.X0 + (c0 + cc) * W.CELL - gminx), 3)
            gy = round(float(W.Y0 - (r0 + rr) * W.CELL - gmaxy), 3)
            return {"text": text.replace("\n", " "), "lines": text, "cap": cap, "rot": rot, "plate": k,
                    "dist_mm": round(dist, 1), "steep_pct": round(100 * stp), "source": "inlay",
                    "strokes": [s + [gx, gy] for s in st]}
    return None


def blob_check(o):
    """Stroke width and gaps of a placed name (the lettering's own spacing keeps LETTER_GAP between letters and
    accents): the background inside the label box narrower than one line (LETTER_GAP), i.e. what prints black
    as well; left are letter-internal acute angles (A / V / W / K apexes), in % of the stroke area."""
    g = MultiLineString([np.asarray(s) for s in o["strokes"]]).buffer(W.STROKE / 2, quad_segs=3)
    bb = sh_box(*g.bounds)
    bg = bb.difference(g)
    r = W.LETTER_GAP / 2 * 0.98
    narrow = bg.area - bg.buffer(-r).buffer(r).area
    return {"stroke_mm": W.STROKE, "narrow_bg_mm2": round(narrow, 2), "ink_mm2": round(g.area, 1),
            "narrow_pct_of_ink": round(100 * narrow / max(g.area, 1e-9), 1)}


def place_inlay():
    inp, feats = inputs()
    cs = countries(inp, feats)
    old = {}
    if os.path.exists(LABELS_JSON):                   # the overlay names, for the table
        with open(LABELS_JSON, encoding="utf-8") as fh:
            old = {int(k): v for k, v in json.load(fh)["labels"].items()}
    labels, rows = {}, []
    for cid, c in sorted(cs.items(), key=lambda kv: -kv[1]["area"]):
        o = search_inlay(c, inp)
        if o is not None:
            o["check"] = blob_check(o)
            labels[cid] = o
        prev = old.get(cid) or {}
        rows.append({"cid": cid, "a3": c["a3"], "name": c["name"], "area_mm2": round(c["area"]),
                     "text": o["text"] if o else "", "cap": o["cap"] if o else None, "rot": o["rot"] if o else None,
                     "plate": o["plate"] if o else None, "overlay_text": prev.get("text", ""),
                     "overlay_cap": prev.get("cap"), "narrow_pct": o["check"]["narrow_pct_of_ink"] if o else None})
    with open(INLAY_JSON, "w", encoding="utf-8") as fh:
        json.dump({"stroke": W.STROKE, "letter_gap": W.LETTER_GAP, "labels": jsonable(labels), "rows": rows}, fh,
                  ensure_ascii=False)
    log(f"{'A3':4} {'country':24} {'mm2':>6} {'inlay label':26} {'cap':>4} {'rot':>4} {'plate':>5} "
        f"{'overlay label':22} {'cap':>4} narrow%")
    for r in rows:
        if r["area_mm2"] < MIN_AREA and not r["text"]:
            continue
        log(f"{r['a3']:4} {r['name'][:24]:24} {r['area_mm2']:6d} {(r['text'] or '-')[:26]:26} "
            f"{'' if r['cap'] is None else r['cap']:>4} {'' if r['rot'] is None else r['rot']:>4} "
            f"{'' if r['plate'] is None else 'P%02d' % r['plate']:>5} {(r['overlay_text'] or '-')[:22]:22} "
            f"{'' if r['overlay_cap'] is None else r['overlay_cap']:>4} "
            f"{'' if r['narrow_pct'] is None else r['narrow_pct']}")
    big = [r for r in rows if r["area_mm2"] >= MIN_AREA]
    log(f"inlay labels: {len(labels)} of {len(rows)} countries; >= {MIN_AREA:.0f} mm^2 ({len(big)}): "
        f"{sum(1 for r in big if r['text'] and not is_code(r['text']))} names, "
        f"{sum(1 for r in big if r['text'] and is_code(r['text']))} codes, "
        f"{sum(1 for r in big if not r['text'])} without; -> {INLAY_JSON}")


# --- steps --------------------------------------------------------------------------------------------------------
def diagnose(zoom):
    inp, feats = inputs()
    frames = bed_frames()
    cs = countries(inp, feats)
    old = old_labels(inp, feats)
    log(f"world_map names: {len(old)}; plates whose text lines differ from the reproduction: "
        f"{check_old_against_lines(old, frames)}")
    meas = measure(old, frames, "before")
    rows = table_rows(cs, old, meas)
    with open(BEFORE_JSON, "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "labels": jsonable(old), "measure": {str(k): v for k, v in meas.items()}}, fh,
                  ensure_ascii=False)
    print_table(rows)
    renders(cs, old, meas, frames, zoom, "before")


def place():
    inp, feats = inputs()
    frames = bed_frames()
    cs = countries(inp, feats)
    with open(BEFORE_JSON, encoding="utf-8") as fh:
        before = json.load(fh)
    old = unjson(before["labels"])
    meas_old = {int(k): v for k, v in before["measure"].items()}
    prev = {}
    if os.path.exists(LABELS_JSON):
        with open(LABELS_JSON, encoding="utf-8") as fh:
            prev = json.load(fh)
    exclude = {int(k): {tuple(x) for x in v} for k, v in prev.get("exclude", {}).items()}
    pads = {}
    if os.path.exists(W.LABEL_PADS):
        with open(W.LABEL_PADS, encoding="utf-8") as fh:
            pads = {p["cid"]: {**p, "xy": np.array(p["xy"])} for p in json.load(fh)["pads"]}
    drop = set(prev.get("drop", []))
    labels, skipped = {}, []
    main_plate = {cid: int(np.bincount(inp["plate"][inp["country"] == cid]).argmax()) for cid in cs}
    for c in sorted(cs.values(), key=lambda c: (frames[main_plate[c["cid"]]]["bed"], -c["area"])):
        cid = c["cid"]
        o = old.get(cid)
        old_ok = o is not None and complete(meas_old.get(cid)) and cid not in drop
        if c["area"] < MIN_AREA:
            if old_ok:
                labels[cid] = o
            continue
        if len(exclude.get(cid, ())) >= MAX_TRIES:
            skipped.append(c["a3"])
            log(f"{c['a3']:4} {c['name'][:24]:24} {c['area']:7.0f} mm2: none ({MAX_TRIES} positions came out partial)")
            continue
        best = search(c, inp, frames, exclude=exclude.get(cid, set()))
        pad = pads.get(cid)
        if pad is not None and ("pad", cid) not in exclude.get(cid, set()):   # the name its pad was made for
            st = glyph(pad["lines"], pad["cap"], pad["rot"])[0]
            strokes = [q + pad["xy"] for q in st]
            why, tip = exact_ok(strokes, frames[pad["plate"]])
            if not (why != 0).any():
                pb = {"text": pad["lines"].replace("\n", " "), "lines": pad["lines"], "cap": pad["cap"],
                      "rot": pad["rot"], "plate": pad["plate"], "cand": ["pad", cid], "dist_mm": pad["dist_mm"],
                      "tip_range": round(float(np.ptp(tip)), 2), "source": "pad", "strokes": strokes}
                if best is None or score(pb["lines"], pb["cap"], pb["rot"]) >= score(best["lines"], best["cap"],
                                                                                    best["rot"]):
                    best = pb
            else:
                log(f"{c['a3']}: the name on its pad fails the check at {100 * (why != 0).mean():.1f} % of points")
        if old_ok and (best is None or score(o["text"], o["cap"], 0) + KEEP_OLD
                       >= score(best["lines"], best["cap"], best["rot"])):
            labels[cid] = o
        elif best is not None:
            labels[cid] = best
        else:
            skipped.append(c["a3"])
        o = labels.get(cid)
        log(f"{c['a3']:4} {c['name'][:24]:24} {c['area']:7.0f} mm2: "
            + (f"'{o['text']}' {o['cap']} mm rot {o['rot']} P{o['plate']:02d} ({o['source']}"
               + (f", {o['dist_mm']} mm from the label point, tip range {o['tip_range']}" if o["source"] == "search"
                  else "") + ")" if o else "none"))
    for cid, o in labels.items():
        o["local"] = [np.round(frames[o["plate"]]["to_local"](s), 3).tolist() for s in o["strokes"]]
        o["a3"] = cs[cid]["a3"]
    doc = {"labels": jsonable(labels), "skipped_no_space": skipped,
           "exclude": {str(k): [list(x) for x in v] for k, v in exclude.items()}, "drop": sorted(drop)}
    with open(LABELS_JSON, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    changed = sorted({frames[k]["bed"] for k in plates_changed(old, labels)})
    log(f"labels {len(labels)}; >= {MIN_AREA:.0f} mm2 without a name (no printable space): {', '.join(skipped) or '-'}")
    log(f"beds with changed names: {','.join(changed)}")


def complete(m):
    return bool(m) and bool(m["printed"] >= GOOD_PRINTED and m["gap_mm"] <= GOOD_GAP)


PAD_MARGIN = 0.75        # mm beyond the name's box at full weight (contact zone of the nozzle)
PAD_FADE = 1.0           # mm over which the flattening fades out
PAD_CONE = 2.5           # mm: the relief within 4 mm of the box stays below level + this (nozzle cone)
PAD_COST = 40.0          # mm of distance per mm of height change (less change preferred)
PAD_BAND = 0.05          # mm: a pad keeps this far from a colour band height (no colour patch)
PAD_RESID = 0.2          # mm: relief left under the name when the flattening needs more than PAD_MAX (+-)


def pad_configs(c):
    two = W._two_lines(c["name"])
    caps = (7.0, 6.0, 5.0, 4.0) if c["area"] >= 1000 else (5.0, 4.0)
    cf = [(c["name"], cap, r) for cap in caps for r in (0, 15, -15)]
    if two:
        cf += [(two, cap, r) for cap in caps for r in (0, 15, -15)]
    cf += [(c["a3"], cap, r) for cap in (5.0, 4.0, 3.5) for r in (0, 15, -15)]
    return sorted(cf, key=lambda t: -score(*t))


def band_heights():
    band_z = [W.snap_layer(float(W.elev_to_z(e))) for e in W.BAND_ELEV]
    zs = set()
    for white in (False, True):
        zs |= {float(z0) for z0, _, _ in W.colour_set(white, band_z)[1] if z0 > 0}
    return sorted(zs)


def pad_for(c, inp, bands):
    """Nearest / least-change pad for the best name (pad_configs order) on the unpadded relief, or None."""
    cid = c["cid"]
    cm_all = inp["country"] == cid
    sl_c = ndimage.find_objects(cm_all.astype(np.int8))[0]
    pad = 40
    r0, c0 = max(sl_c[0].start - pad, 0), max(sl_c[1].start - pad, 0)
    r1, c1 = sl_c[0].stop + pad, sl_c[1].stop + pad
    win = (slice(r0, r1), slice(c0, c1))
    cm, pw, z = cm_all[win], inp["plate"][win], inp["zcell"][win]
    okp = inp["padable"][win]
    lpc, lpr = W.to_px(*c["label_xy"])
    nring = int(math.ceil((PAD_MARGIN + PAD_FADE) / W.CELL))
    ncone = int(round(4.0 / W.CELL))
    for text, cap, rot in pad_configs(c):
        st, rect, strk, (gminx, gmaxy) = glyph(text, cap, rot)
        h, w = rect.shape
        rp = np.pad(rect, nring)
        dist = ndimage.distance_transform_edt(~rp) * W.CELL
        wgt = np.clip(1.0 - (dist - PAD_MARGIN) / PAD_FADE, 0.0, 1.0)
        inner, foot = dist <= PAD_MARGIN, wgt > 0
        found = []
        for k in [int(q) for q in np.unique(pw[cm]) if q > 0]:
            fm = inp["free_code"][win] & cm & (pw == k) & inp["edge_ok"][win]
            if fm.sum() < rect.sum() or h > fm.shape[0] or w > fm.shape[1]:
                continue
            bad = fftconvolve((~fm).astype(np.float32), rect[::-1, ::-1].astype(np.float32), mode="valid")
            if not is_code(text):                       # as search(): the strokes keep the gap to rivers / coast
                bad += fftconvolve((~(inp["free"][win] & cm)).astype(np.float32), strk[::-1, ::-1].astype(np.float32),
                                   mode="valid")
            rs, cs = np.nonzero(bad < 0.5)
            if not len(rs):
                continue
            d = np.hypot(r0 + rs + h / 2 - lpr, c0 + cs + w / 2 - lpc) * W.CELL
            taken = []
            for j in np.argsort(d, kind="stable"):
                if len(taken) >= 600:
                    break
                if any(abs(rs[j] - q[0]) < 4 and abs(cs[j] - q[1]) < 4 for q in taken[-300:]):
                    continue
                taken.append((rs[j], cs[j]))
                a, b = rs[j] - nring, cs[j] - nring
                if a < 0 or b < 0 or a + rp.shape[0] > z.shape[0] or b + rp.shape[1] > z.shape[1]:
                    continue
                win2 = (slice(a, a + rp.shape[0]), slice(b, b + rp.shape[1]))
                zz = z[win2]
                mm = okp[win2] & (pw[win2] == k)
                if (inner & ~mm).sum() > 0.02 * inner.sum():
                    continue
                zi = zz[inner & mm]
                need = max((float(zi.max()) - float(zi.min())) / 2 - W.PAD_TOL, 0.0)
                if need > W.PAD_MAX + PAD_RESID:
                    continue
                level = (float(zi.max()) + float(zi.min())) / 2
                zf = zz[foot & mm]
                if any(float(zf.min()) - PAD_BAND <= bz <= float(zf.max()) + PAD_BAND for bz in bands):
                    continue
                ca, cb = max(rs[j] - ncone, 0), max(cs[j] - ncone, 0)
                if float(z[ca:rs[j] + h + ncone, cb:cs[j] + w + ncone].max()) > level + PAD_CONE:
                    continue
                found.append((float(d[j]) + PAD_COST * need + 100.0 * max(need - W.PAD_MAX, 0.0), k, a, b, level, need, float(d[j]), mm, rs[j], cs[j]))
        if found:
            _, k, a, b, level, need, dd, mm, rr0, cc0 = min(found, key=lambda f: f[0])
            sel = foot & mm
            rr, cc = np.nonzero(sel)
            return {"cid": cid, "a3": c["a3"], "plate": k, "lines": text, "cap": cap, "rot": rot,
                    "level": round(level, 3), "max_change": round(min(need, W.PAD_MAX), 3),
                    "residual": round(max(need - W.PAD_MAX, 0.0), 3), "dist_mm": round(dd, 1),
                    "rows": (rr + r0 + a).tolist(), "cols": (cc + c0 + b).tolist(),
                    "weights": np.round(wgt[sel], 3).tolist(),
                    "xy": [round(float(W.X0 + (c0 + cc0) * W.CELL - gminx), 3),
                           round(float(W.Y0 - (r0 + rr0) * W.CELL - gmaxy), 3)]}
    return None


def make_pads():
    """Pads for medium / large countries for which --place found no label at all."""
    inp, feats = inputs()
    cs = countries(inp, feats)
    bands = band_heights()
    log(f"colour band heights {bands}")
    with open(LABELS_JSON, encoding="utf-8") as fh:
        labels = json.load(fh)["labels"]
    out = []
    for cid, c in sorted(cs.items(), key=lambda kv: -kv[1]["area"]):
        if c["area"] < MIN_AREA:
            continue
        o = labels.get(str(cid))
        if o is not None:
            continue
        p = pad_for(c, inp, bands)
        now = f"'{o['text']}' {o['cap']}" if o else "none"
        log(f"{c['a3']:4} {c['name'][:24]:24} {c['area']:7.0f} mm2, now {now}: "
            + (f"pad '{p['lines']}' {p['cap']} mm rot {p['rot']} P{p['plate']:02d}, {len(p['rows'])} cells, "
               f"level {p['level']}, max change {p['max_change']} mm, residual +-{p['residual']}, {p['dist_mm']} mm from the label point"
               if p else "no pad position"))
        if p:
            out.append(p)
    with open(W.LABEL_PADS, "w", encoding="utf-8") as fh:
        json.dump({"pad_tol": W.PAD_TOL, "pad_max": W.PAD_MAX, "pads": out}, fh, ensure_ascii=False)
    log(f"{len(out)} pads -> {W.LABEL_PADS}; plates {sorted({p['plate'] for p in out})}")


def plates_changed(a, b):
    out = set()
    for cid in set(a) | set(b):
        oa, ob = a.get(cid), b.get(cid)
        if oa is None or ob is None:
            out.add((oa or ob)["plate"])
        elif oa["plate"] != ob["plate"] or len(oa["strokes"]) != len(ob["strokes"]) or any(
                sa.shape != sb.shape or not np.allclose(sa, sb, atol=1e-3)
                for sa, sb in zip(oa["strokes"], ob["strokes"])):
            out |= {oa["plate"], ob["plate"]}
    return out


DRY = os.path.join(CACHE, "dry")


def dry_run(bname):
    """world_map_print's overlay stage for one bed (overlay_bed, without validate) into CACHE/dry: what the
    overlay would print of the current labels.json."""
    d, meta = wp.load()
    bed = next(b for b in wp.load_beds()["beds"] if b["name"] == bname)
    objs = [wp.plate_obj(d, meta, p["plate"], p.get("rot", 0)) for p in bed["plates"]]
    key = objs[0]["key"] if len(objs) == 1 else bname
    os.makedirs(DRY, exist_ok=True)
    dst = os.path.join(DRY, f"{bname}.gcode.3mf")
    val = wp.validate
    wp.validate = lambda *a, **k: {}
    try:
        rep_ = wp.overlay_bed(key, os.path.join(wp.SLICED, f"{key}.gcode.3mf"), dst,
                              os.path.join(wp.PROJ, f"{key}.3mf"), objs, None)[0]
    finally:
        wp.validate = val
    log(f"dry run {bname}: {rep_.summary()}")
    return dst


def mark_partial(doc, labels, meas, cs):
    """Partial names: searched / pad ones get their candidate excluded, world_map ones are dropped."""
    partial = sorted(cid for cid, m in meas.items() if not complete(m))
    for cid in partial:
        o = labels[cid]
        if o["source"] in ("search", "pad"):
            doc.setdefault("exclude", {}).setdefault(str(cid), []).append(o["cand"])
        else:
            doc.setdefault("drop", []).append(cid)
        log(f"partial: {cs[cid]['a3']} '{o['text']}' {meas[cid]['printed']:.1f} % printed on {meas[cid]['bed']}, "
            f"gap {meas[cid]['gap_mm']} mm")
    return partial


def iterate(beds, rounds):
    """--place, then dry runs of the beds whose names changed (first round: `beds`), partial names excluded,
    until every name on the dry-run beds prints complete."""
    inp, feats = inputs()
    frames = bed_frames()
    cs = countries(inp, feats)
    todo = set(beds)
    for it in range(rounds):
        prev = {}
        if os.path.exists(LABELS_JSON):
            with open(LABELS_JSON, encoding="utf-8") as fh:
                prev = unjson(json.load(fh)["labels"])
        place()
        with open(LABELS_JSON, encoding="utf-8") as fh:
            doc = json.load(fh)
        labels = unjson(doc["labels"])
        todo |= {frames[k]["bed"] for k in plates_changed(prev, labels)}
        if not todo:
            log(f"round {it + 1}: no bed to check")
            return
        log(f"round {it + 1}: dry runs {sorted(todo)}")
        paths = {b: dry_run(b) for b in sorted(todo)}
        meas = measure({c: o for c, o in labels.items() if frames[o["plate"]]["bed"] in todo}, frames, "dry", paths)
        partial = mark_partial(doc, labels, meas, cs)
        with open(LABELS_JSON, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        if not partial:
            log(f"round {it + 1}: every name on {sorted(todo)} prints complete")
            return
        todo = set()
    log("rounds used up: names still partial -> --iterate again")


def check(zoom):
    """After the overlay: printed fraction per name; partial names get their candidate excluded (searched)
    or are dropped (world_map's) for the next --place."""
    inp, feats = inputs()
    frames = bed_frames()
    cs = countries(inp, feats)
    with open(LABELS_JSON, encoding="utf-8") as fh:
        doc = json.load(fh)
    labels = unjson(doc["labels"])
    meas = measure(labels, frames, "after")
    rows = table_rows(cs, labels, meas)
    partial = sorted(cid for cid, m in meas.items() if not complete(m))
    with open(AFTER_JSON, "w", encoding="utf-8") as fh:
        json.dump({"rows": rows, "measure": {str(k): v for k, v in meas.items()}, "partial": partial}, fh,
                  ensure_ascii=False)
    print_table(rows)
    mark_partial(doc, labels, meas, cs)
    with open(LABELS_JSON, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    renders(cs, labels, meas, frames, zoom + [cs[cid]["a3"] for cid in partial], "after")
    log(f"partial names: {len(partial)}" + (" -> --place again, re-overlay those beds" if partial else ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--diagnose", action="store_true")
    ap.add_argument("--place", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--iterate", default="", help="beds to dry-run in the first round (comma list, e.g. B03,B04)")
    ap.add_argument("--rounds", type=int, default=6)
    ap.add_argument("--pads", action="store_true")
    ap.add_argument("--inlay", action="store_true", help="names for BLACK_MODE inlay -> labels_inlay.json")
    ap.add_argument("--zoom", default="ESP,GBR,CHN,DEU,FRA,ITA,JPN,TUR,IND,EGY,ARG,MEX,USA,RUS,BRA,AUS")
    a = ap.parse_args()
    zoom = [s for s in a.zoom.split(",") if s]
    if a.inlay:
        place_inlay()
    if a.diagnose:
        diagnose(zoom)
    if a.pads:
        make_pads()
    if a.place:
        place()
    if a.iterate:
        iterate([b for b in a.iterate.split(",") if b], a.rounds)
    if a.check:
        check(zoom)


if __name__ == "__main__":
    sys.exit(main())
