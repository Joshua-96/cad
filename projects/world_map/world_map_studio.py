"""Unsliced Bambu Studio project of all world map plates with the black inlaid (world_map.py, BLACK_MODE "inlay"):
the user slices it in Bambu Studio. One Bambu plate per print bed of the bed plan (exports/druck/beds.json,
world_map_beds.py), the map plates rotated and placed as planned, one prime tower per bed.

Per map plate one object with its volumes:
  "Platte"          normal part, the relief plate (watertight)
  "Schweissfuss"    normal part, the WELD_FOOT slab under the weld chamfer (narrow tips keep their footprint)
  "Seen blau"       modifier, blue: high lakes on blue-set plates
  "Schwarz Inlay"   modifier, black (filament 1): borders, seams, outline, graticule, names, from the top surface
                    down INLAY_DEPTH (not below Z_SPLIT)
Colour bands and layer heights as height ranges of the object (layer_config_ranges; the same global heights for
every plate of a colour set): black base up to ~5 mm (BLACK_BASE: hidden, saves blue), blue up to OCEAN_T, green
lowland, brown, white above BAND_ELEV[1] (white set);
0.2 first layer, 0.28 up to Z_SPLIT, 0.08 above, 0.12 above Z_MID. The black modifier overrides the band colour.
Filaments (AMS order): 1 black, 2 brown, 3 green, 4 blue, 5 white, all Bambu PLA Matte.

Settings (templates/project_settings_studio.config = the CLI's resolved P2S / PLA Matte project, 5 filaments):
0.12mm High Quality @BBL P2S with the layer ranges above, Textured PEI 65 / 60 deg C, z-hop 0.4 on every
retraction, prime tower per bed (wrapping detection on: the bed plan keeps its zone clear), brim ears only at
narrow tips (Metadata/brim_ear_points.txt), arachne walls, part fan off for the first 3 layers.

Outputs: exports/fertig/Weltkarte_Projekt.3mf (13 plates), exports/fertig/einzeln_projekt/Bkk.3mf.

python world_map_studio.py [--beds 6] [--no-all]
"""
import argparse
import json
import math
import os
import uuid
import zipfile
from xml.sax.saxutils import escape

import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

import world_map_print as wp

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.join(HERE, "exports")
SRC = os.path.join(EXP, "plates.npz")
FERTIG = os.path.join(EXP, "fertig")
ALL = os.path.join(FERTIG, "Weltkarte_Projekt.3mf")
SINGLE = os.path.join(FERTIG, "einzeln_projekt")
TEMPLATE = os.path.join(HERE, "templates", "project_settings_studio.config")
APP = "BambuStudio-02.08.02.61"

BED = 256.0
PLATE_GAP = 1.0 / 5.0       # Bambu Studio: plates laid out in a grid, stride = bed * (1 + 1/5)
BED_TEMP = (65, 60)         # textured PEI: first layer, other layers
FAN_OFF_LAYERS = 3
EAR_R = 4.5                 # brim ear radius (mm)
EAR_CLEAR = 0.5             # ear circle to another plate / bed edge


def load():
    d = np.load(SRC)
    meta = json.loads(str(d["meta"]))
    assert meta["black_mode"] == "inlay", f"{SRC} is {meta['black_mode']}, not inlay"
    return d, meta


def plate_parts(d, meta, k, rot):
    """Volumes of plate k in its bed frame (rotated by rot * 90 deg, bbox of the plate mesh at the origin)."""
    M = np.array(meta["plates"][str(k)]["bed_transform"])
    v = d[f"P{k}_v"].astype(np.float64)
    xy = v[:, :2] @ M[:, :2].T + M[:, 2]
    lo = xy.min(0)
    w, h = xy.max(0) - lo

    def tf(key):
        if f"P{k}_{key}v" not in d:
            return None
        vv = d[f"P{k}_{key}v"].astype(np.float64)
        q = wp.rot_xy(vv[:, :2] @ M[:, :2].T + M[:, 2] - lo, w, h, rot)
        return np.column_stack([q, vv[:, 2]]), d[f"P{k}_{key}f"]
    main = tf("")
    parts = [("Platte", "normal_part", main, None)]
    if tf("t") is not None:
        parts.append(("Schweissfuss", "normal_part", tf("t"), None))
    if tf("b") is not None:
        parts.append(("Seen blau", "modifier_part", tf("b"), wp.SLOT["blue"]))
    if tf("i") is not None:
        parts.append(("Schwarz Inlay", "modifier_part", tf("i"), wp.SLOT["black"]))
    dims = wp.rot_dims(w, h, rot)
    return parts, dims, (M, lo, w, h)


def footprint(d, meta, k, frame, rot, step=0.25):
    """Plate k's cells on a step grid in its rotated bed frame: bool [y, x] (row 0 = y 0), and its weld chamfer
    cells (raised underside: the old first layer missed them; now the foot carries layers 1-2, layer 3 misses them)."""
    M, lo, w, h = frame
    raster = d["plate_raster"]
    x0, _, _, y0 = d["extent"]
    cell = (d["extent"][1] - x0) / raster.shape[1]
    W_, H_ = wp.rot_dims(w, h, rot)
    nx, ny = int(math.ceil(W_ / step)) + 1, int(math.ceil(H_ / step)) + 1
    gx, gy = np.meshgrid((np.arange(nx) + 0.5) * step, (np.arange(ny) + 0.5) * step)
    q = wp.unrot_xy(np.column_stack([gx.ravel(), gy.ravel()]), w, h, rot)
    g = (q + lo - M[:, 2]) @ np.linalg.inv(M[:, :2]).T
    c = np.floor((g[:, 0] - x0) / cell).astype(int)
    r = np.floor((y0 - g[:, 1]) / cell).astype(int)
    ok = (r >= 0) & (r < raster.shape[0]) & (c >= 0) & (c < raster.shape[1])
    out = np.zeros(len(g), bool)
    out[ok] = raster[r[ok], c[ok]] == k
    weld = np.zeros(len(g), bool)
    weld[ok] = d["weld"][r[ok], c[ok]]
    return out.reshape(ny, nx), (weld & out).reshape(ny, nx)


CORNER_R = 4.0       # mm: disk for the corner test and the tip footprint
CORNER_COV = 0.40    # an edge point whose disk is covered less than this is a corner (straight edge 0.5,
#                      90 deg corner 0.25, 145 deg ~0.40; narrow strip ends and acute tips far less)
CORNER_SEP = 8.0     # mm between two ears of one plate


def corners(fp, step=0.25):
    """Convex corners, acute tips and strip ends of a footprint: [(x, y, coverage)] in plate-frame mm,
    coverage = share of a CORNER_R disk on the plate (~ corner angle / 360 deg), sharpest first."""
    n = int(round(CORNER_R / step))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    disk = (xx ** 2 + yy ** 2 <= n * n).astype(np.float32)
    f = np.pad(fp, n + 1)
    cov = fftconvolve(f.astype(np.float32), disk, mode="same") / disk.sum()
    edge = f & ~ndimage.binary_erosion(f)
    rr, cc = np.nonzero(edge & (cov < CORNER_COV))
    order = np.argsort(cov[rr, cc], kind="stable")
    out = []
    sep = CORNER_SEP / step
    for j in order:
        if any((rr[j] - a) ** 2 + (cc[j] - b) ** 2 < sep * sep for a, b, _ in out):
            continue
        out.append((rr[j], cc[j], float(cov[rr[j], cc[j]])))
    return [((c - n - 1 + 0.5) * step, (r - n - 1 + 0.5) * step, v) for r, c, v in out]


def tip_footprint(fp, weld, x, y, step=0.25):
    """Footprint (mm^2) within CORNER_R of (x, y): the full plate (now layers 1-2 via the foot), and without the
    weld chamfer cells (the old first layer; now layer 3)."""
    n = int(round(CORNER_R / step))
    r0, c0 = int(y / step), int(x / step)
    ys, xs = np.mgrid[r0 - n:r0 + n + 1, c0 - n:c0 + n + 1]
    m = (ys + 0.5 - y / step) ** 2 + (xs + 0.5 - x / step) ** 2 <= n * n
    ok = m & (ys >= 0) & (ys < fp.shape[0]) & (xs >= 0) & (xs < fp.shape[1])
    full = fp[ys[ok], xs[ok]]
    return float(full.sum() * step * step), float((full & ~weld[ys[ok], xs[ok]]).sum() * step * step)


# Rib-wall tower with inlay black (a change into and out of black on almost every layer): with
# prime_volume_mode "Default" the CLI printed it from wipe_tower_x/y + 2 to + 45 (43 x 43 mm, B03: "G-code
# conflicts" against the 35 mm the bed plan reserved); with "Saving" (set below) + 2 to + 27.5 (25.5 x 25 mm).
# Reserved here: wipe_tower_x/y + 1 .. + TOWER_SIZE, the first size / gap that fits.
TOWER_SIZES = ((32.0, 5.0), (32.0, 3.0), (30.0, 3.0))     # (box end, gap to the plates)
TOWER_SIZE = 32.0
TOWER_LO = -1.0


def tower_box(t):
    return t[0] - TOWER_LO, t[1] - TOWER_LO, t[0] + TOWER_SIZE, t[1] + TOWER_SIZE


def tower_ok(t, wz):
    x0, y0, x1, y1 = tower_box(t)
    if x0 < wp.EDGE or y0 < wp.EDGE or x1 > BED - wp.EDGE or y1 > BED - wp.EDGE:
        return False
    if x0 < wp.FRONT_LEFT[0] and y0 < wp.FRONT_LEFT[1]:
        return False
    if wz and x0 < wz[2] and x1 > wz[0] and y1 > wz[1] - 65.0:
        return False
    return True


def place_tower(objs, tower, wz, step=0.5):
    """Tower position nearest the bed plan's whose TOWER_SIZE box keeps PLATE_GAP_MM from every plate, or None."""
    N = int(BED / step)
    occ = np.zeros((N, N), bool)
    for o in objs:
        ys, xs = np.nonzero(o["fp"][::2, ::2])
        ox, oy = int(round(o["offset"][0] / step)), int(round(o["offset"][1] / step))
        occ[np.clip(ys + oy, 0, N - 1), np.clip(xs + ox, 0, N - 1)] = True
    g = int(round(PLATE_GAP_MM / step))
    yy, xx = np.mgrid[-g:g + 1, -g:g + 1]
    occ = ndimage.binary_dilation(occ, xx ** 2 + yy ** 2 <= g * g)
    n = int(round((TOWER_SIZE + TOWER_LO) / step))
    cs = np.pad(np.cumsum(np.cumsum(occ, 0), 1), ((1, 0), (1, 0)))
    cnt = cs[n:, n:] - cs[:-n, n:] - cs[n:, :-n] + cs[:-n, :-n]          # [y0, x0] of the box
    best = None
    ys, xs = np.nonzero(cnt == 0)
    t0 = np.array(tower if tower else (BED / 2, BED / 2))
    for y0, x0 in zip(ys, xs):
        t = (x0 * step + TOWER_LO, y0 * step + TOWER_LO)
        dd = (t[0] - t0[0]) ** 2 + (t[1] - t0[1]) ** 2
        if (best is None or dd < best[0]) and tower_ok(t, wz):
            best = (dd, t)
    return best[1] if best else None


def make_room(objs, plan_tower, wz, step=0.5, reach=80.0, max_tries=6000):
    """Move one plate (nearest moves first, 1 mm grid, up to `reach` mm) so that place_tower finds room for the
    TOWER_SIZE tower. Plates keep the bed edge, PLATE_GAP_MM to the others and 1 mm of hull to the wrapping zone.
    In place; returns (tower, (key, dx, dy)) or (None, None)."""
    from scipy.spatial import ConvexHull
    from shapely.geometry import Polygon, box
    N = int(BED / step)
    S_ = int(reach / step)
    g = int(round(PLATE_GAP_MM / step))
    yy, xx = np.mgrid[-g:g + 1, -g:g + 1]
    gdisk = xx ** 2 + yy ** 2 <= g * g
    e = int(math.ceil(wp.EDGE / step))
    cands = []
    for i, o in enumerate(objs):
        obst = np.zeros((N, N), bool)
        for j, q in enumerate(objs):
            if j != i:
                ys, xs = np.nonzero(q["fp"][::2, ::2])
                ox, oy = int(round(q["offset"][0] / step)), int(round(q["offset"][1] / step))
                obst[np.clip(ys + oy, 0, N - 1), np.clip(xs + ox, 0, N - 1)] = True
        obst = ndimage.binary_dilation(obst, gdisk) if obst.any() else obst
        obst[:e], obst[-e:], obst[:, :e], obst[:, -e:] = True, True, True, True
        fpd = o["fp"][::2, ::2]
        ys, xs = np.nonzero(fpd)
        ox, oy = int(round(o["offset"][0] / step)), int(round(o["offset"][1] / step))
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        fp = fpd[y0:y1, x0:x1].astype(np.float32)
        wy0, wx0 = oy + y0 - S_, ox + x0 - S_
        win = np.ones((y1 - y0 + 2 * S_, x1 - x0 + 2 * S_), np.float32)        # outside the bed: blocked
        sy0, sx0 = max(0, wy0), max(0, wx0)
        sy1, sx1 = min(N, wy0 + win.shape[0]), min(N, wx0 + win.shape[1])
        win[sy0 - wy0:sy1 - wy0, sx0 - wx0:sx1 - wx0] = obst[sy0:sy1, sx0:sx1]
        hit = fftconvolve(win, fp[::-1, ::-1], mode="valid") > 0.5
        pts = np.column_stack([(xs + 0.5) * step + o["offset"][0], (ys + 0.5) * step + o["offset"][1]])
        hull = Polygon(pts[ConvexHull(pts).vertices]).buffer(step)
        for a in range(0, 2 * S_ + 1, 2):
            for b in range(0, 2 * S_ + 1, 2):
                if not hit[a, b]:
                    dy, dx = (a - S_) * step, (b - S_) * step
                    cands.append((dx * dx + dy * dy, i, dx, dy, hull))
    cands.sort(key=lambda c: c[:4])
    tries = 0
    for _, i, dx, dy, hull in cands:
        if dx == 0 and dy == 0:
            continue
        if wz and hull.distance(box(wz[0] - dx, wz[1] - dy, wz[2] - dx, wz[3] - dy)) < 1.0:
            continue
        o = objs[i]
        old = o["offset"]
        o["offset"] = (old[0] + dx, old[1] + dy)
        t = place_tower(objs, plan_tower, wz)
        if t is not None:
            return t, (o["key"], dx, dy)
        o["offset"] = old
        tries += 1
        if tries >= max_tries:
            break
    return None, None


EDGE_TARGET = 10.0   # mm: plates kept this far from the bed edge where the bed plan has room (cooler edge)
SHIFT_MAX = 20


def shift_bed(objs, tower, wz):
    """Shift of the whole bed (plates and tower together, 1 mm steps) that moves the plates furthest from the bed
    edge (up to EDGE_TARGET), keeping the tower clear of the bed edge, the front-left corner and the wrapping zone
    (+ 65 mm in front, world_map_beds), and the plates' hulls 1 mm off the wrapping zone.
    Returns (dx, dy), plate edge distance before, after."""
    from scipy.spatial import ConvexHull
    from shapely.geometry import Polygon, box
    pts, hulls = [], []
    for o in objs:
        ys, xs = np.nonzero(o["fp"])
        p = np.column_stack([(xs + 0.5) * 0.25 + o["offset"][0], (ys + 0.5) * 0.25 + o["offset"][1]])
        pts.append(p)
        hulls.append(Polygon(p[ConvexHull(p).vertices]).buffer(0.25))
    allp = np.vstack(pts)
    lo, hi = allp.min(0) - 0.25, allp.max(0) + 0.25

    def edge_dist(dx, dy):
        return float(min(lo[0] + dx, lo[1] + dy, BED - hi[0] - dx, BED - hi[1] - dy))

    def ok(dx, dy):
        if edge_dist(dx, dy) < wp.EDGE - 1e-6:
            return False
        if tower:
            if not tower_ok((tower[0] + dx, tower[1] + dy), wz):
                return False
            if wz and any(h.distance(box(wz[0] - dx, wz[1] - dy, wz[2] - dx, wz[3] - dy)) < 1.0 for h in hulls):
                return False
        return True
    base = edge_dist(0, 0)
    best = None
    for dx in range(-SHIFT_MAX, SHIFT_MAX + 1):
        for dy in range(-SHIFT_MAX, SHIFT_MAX + 1):
            e = min(edge_dist(dx, dy), EDGE_TARGET)
            key = (-e, dx * dx + dy * dy)
            if best is not None and key >= best[0]:
                continue
            if ok(dx, dy):
                best = (key, dx, dy)
    if best is None or -best[0][0] <= min(base, EDGE_TARGET) + 1e-6:
        return (0, 0), base, base
    return (best[1], best[2]), base, edge_dist(best[1], best[2])


PLATE_GAP_MM = 5.0   # plate to plate (world_map_beds.GAP), plate to tower (wp.TOWER_GAP)


def shift_plates(objs, tower, wz, step=0.25):
    """Move single plates (up to SHIFT_MAX mm) further from the bed edge, up to EDGE_TARGET, where the other plates,
    the tower (5 mm gap each) and the wrapping zone (hull 1 mm off, tower beds) leave room. In place; returns
    [(key, (dx, dy), edge before, edge after)] for the plates moved."""
    from scipy.spatial import ConvexHull
    from shapely.geometry import Polygon, box
    N = int(BED / step)
    S = int(SHIFT_MAX / step)
    g = int(round(PLATE_GAP_MM / step))
    yy, xx = np.mgrid[-g:g + 1, -g:g + 1]
    gdisk = xx ** 2 + yy ** 2 <= g * g
    moved = []
    for i, o in enumerate(objs):
        obst = np.zeros((N, N), bool)
        for j, q in enumerate(objs):
            if j == i:
                continue
            ys, xs = np.nonzero(q["fp"])
            ox, oy = int(round(q["offset"][0] / step)), int(round(q["offset"][1] / step))
            obst[np.clip(ys + oy, 0, N - 1), np.clip(xs + ox, 0, N - 1)] = True
        if tower:
            x0, y0, x1, y1 = tower_box(tower)
            obst[max(0, int(y0 / step)):int(y1 / step) + 1, max(0, int(x0 / step)):int(x1 / step) + 1] = True
        obst = ndimage.binary_dilation(obst, gdisk) if obst.any() else obst
        ys, xs = np.nonzero(o["fp"])
        ox, oy = int(round(o["offset"][0] / step)), int(round(o["offset"][1] / step))
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        fp = o["fp"][y0:y1, x0:x1].astype(np.float32)
        # window of the obstacle map the shifted plate can reach
        wy0, wx0 = oy + y0 - S, ox + x0 - S
        win = np.zeros((y1 - y0 + 2 * S, x1 - x0 + 2 * S), np.float32)
        sy0, sx0 = max(0, wy0), max(0, wx0)
        sy1, sx1 = min(N, wy0 + win.shape[0]), min(N, wx0 + win.shape[1])
        win[sy0 - wy0:sy1 - wy0, sx0 - wx0:sx1 - wx0] = obst[sy0:sy1, sx0:sx1]
        hit = fftconvolve(win, fp[::-1, ::-1], mode="valid") > 0.5          # [dy + S, dx + S]
        lo = np.array([(ox + x0) * step, (oy + y0) * step])
        hi = np.array([(ox + x1) * step, (oy + y1) * step])

        def edge(dx, dy):
            return float(min(lo[0] + dx, lo[1] + dy, BED - hi[0] - dx, BED - hi[1] - dy))
        e0 = edge(0, 0)
        if e0 >= EDGE_TARGET:
            continue
        hull = None
        if tower and wz:
            pts = np.column_stack([(xs + 0.5) * step + o["offset"][0], (ys + 0.5) * step + o["offset"][1]])
            hull = Polygon(pts[ConvexHull(pts).vertices]).buffer(step)
        cand = []
        for a in range(0, 2 * S + 1, 2):          # 0.5 mm steps
            for b in range(0, 2 * S + 1, 2):
                if hit[a, b]:
                    continue
                dy, dx = (a - S) * step, (b - S) * step
                e = edge(dx, dy)
                if e < wp.EDGE - 1e-6:
                    continue
                cand.append((-min(e, EDGE_TARGET), dx * dx + dy * dy, dx, dy))
        cand.sort()
        for ne, _, dx, dy in cand:
            if -ne <= min(e0, EDGE_TARGET) + 0.25:
                break
            if hull is not None and hull.distance(box(wz[0] - dx, wz[1] - dy, wz[2] - dx, wz[3] - dy)) < 1.0:
                continue
            o["offset"] = (o["offset"][0] + dx, o["offset"][1] + dy)
            moved.append((o["key"], (dx, dy), round(e0, 1), round(-ne, 1)))
            break
    return moved


def bed_layout(d, meta, bed, wz):
    """Objects of one bed: [{k, name, parts, offset, dims, ears, tips}], tower corner, colour set, shift info."""
    objs = []
    for p in bed["plates"]:
        k, rot = p["plate"], p.get("rot", 0)
        parts, dims, frame = plate_parts(d, meta, k, rot)
        info = meta["plates"][str(k)]
        fp, weld = footprint(d, meta, k, frame, rot)
        objs.append({"k": k, "key": f"P{k:02d}", "name": info["name"], "info": info, "parts": parts,
                     "offset": (p["x"], p["y"]), "dims": dims, "rot": rot, "fp": fp, "weld": weld})
    plan_tower = tuple(bed["tower"]) if bed.get("tower") else None
    global TOWER_SIZE, PLATE_GAP_MM
    room = None
    for TOWER_SIZE, PLATE_GAP_MM in TOWER_SIZES:
        tower = place_tower(objs, plan_tower, wz)
        if tower is None and PLATE_GAP_MM == TOWER_SIZES[1][1] and TOWER_SIZE == TOWER_SIZES[1][0]:
            tower, room = make_room(objs, plan_tower, wz)      # large tower: move a plate rather than shrink
        if tower is not None:
            break
    assert tower is not None, f"{bed['name']}: no room for a prime tower"
    tower_size = (TOWER_SIZE, PLATE_GAP_MM)
    (dx, dy), e0, e1 = shift_bed(objs, tower, wz)
    for o in objs:
        o["offset"] = (o["offset"][0] + dx, o["offset"][1] + dy)
    if tower:
        tower = (tower[0] + dx, tower[1] + dy)
    moved = shift_plates(objs, tower, wz) + shift_plates(objs, tower, wz)
    # ears at every corner / tip / strip end, clear of the other plates and the bed edge
    step = 0.25
    lab = np.zeros((int(BED / step), int(BED / step)), np.int16)
    for i, o in enumerate(objs, start=1):
        ys, xs = np.nonzero(o["fp"])
        ox, oy = int(round(o["offset"][0] / step)), int(round(o["offset"][1] / step))
        lab[np.clip(ys + oy, 0, lab.shape[0] - 1), np.clip(xs + ox, 0, lab.shape[1] - 1)] = i
    if tower:
        x0, y0, x1, y1 = tower_box(tower)
        lab[int(y0 / step):int(y1 / step) + 1, int(x0 / step):int(x1 / step) + 1] = -1
    for i, o in enumerate(objs, start=1):
        others = (lab != 0) & (lab != i)
        dist = ndimage.distance_transform_edt(~others) * step if others.any() else None
        ears, tips = [], []
        for ex, ey, cov in corners(o["fp"], step):
            bx, by = ex + o["offset"][0], ey + o["offset"][1]
            r = min(EAR_R, bx - EAR_CLEAR, by - EAR_CLEAR, BED - bx - EAR_CLEAR, BED - by - EAR_CLEAR)
            if dist is not None:
                r = min(r, float(dist[min(int(by / step), lab.shape[0] - 1), min(int(bx / step), lab.shape[1] - 1)])
                        - EAR_CLEAR)
            full, old = tip_footprint(o["fp"], o["weld"], ex, ey, step)
            tips.append({"plate": o["key"], "x": round(bx, 1), "y": round(by, 1), "angle": round(360 * cov),
                         "fp_mm2": round(full, 1), "old_first_layer_mm2": round(old, 1),
                         "edge_mm": round(min(bx, by, BED - bx, BED - by), 1), "ear_r": round(r, 2) if r >= 1.5 else 0.0})
            if r >= 1.5:
                ears.append((ex, ey, round(r, 2)))
        o["ears"], o["tips"] = ears, tips
    return objs, tower, meta["plates"][str(objs[0]["k"])]["set"], {"shift": (dx, dy), "edge_before": round(e0, 1),
                                                                     "edge_after": round(e1, 1), "moved": moved,
                                                                     "tower_plan": plan_tower, "tower": tower,
                                                                     "tower_box": tower_size, "room": room}


BLACK_BASE = 5.0            # hidden base below this height in black (filament 1) instead of the band colour
BLACK_COVER = 0.8           # at least this much band colour between the black base and any visible top surface


def visible_min_z(o):
    """Lowest upward-facing surface of the plate ("Platte"; the weld foot's top sits under the back chamfer)."""
    if "vis_min_z" not in o:
        v, f = o["parts"][0][2]
        t = v[f]
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        a = np.linalg.norm(n, axis=1)
        up = (n[:, 2] > 0.3 * a) & (t[:, :, 2].mean(1) > 0.01)
        o["vis_min_z"] = float(t[up][:, :, 2].min())
    return o["vis_min_z"]


def black_top(meta, objs):
    """Top of the black base: the highest coarse layer boundary (first layer + n x coarse height, below Z_SPLIT)
    at or below BLACK_BASE and at least BLACK_COVER under the lowest visible top surface of the bed's plates."""
    (_, h0), (z1, hc) = meta["layer_ranges"][:2]
    lim = min(BLACK_BASE, min(visible_min_z(o) for o in objs) - BLACK_COVER, meta["z_split"])
    return round(h0 + math.floor((lim - h0) / hc + 1e-6) * hc, 3)


def ranges(meta, objs):
    """wp.ranges with the black base: 0 .. black_top on filament 1, the colour bands above it."""
    rng = wp.ranges(objs[0]["info"], meta, max_z=max(o["info"]["max_z"] for o in objs))
    zb = black_top(meta, objs)
    out = []
    for a, b, ext, lh in rng:
        if b <= zb + 1e-6:
            out.append((a, b, wp.SLOT["black"], lh))
        elif a < zb - 1e-6:
            out += [(a, zb, wp.SLOT["black"], lh), (zb, b, ext, lh)]
        else:
            out.append((a, b, ext, lh))
    return out


FLUSH_FROM_BLACK = 180      # mm^3 black -> navy / green / brown (0.65 x wp.FLUSH: a faint tint in hidden infill)


def flush(a, b):
    """Flush volume (mm^3) from filament slot a to b: into white the full wp.FLUSH_TO_WHITE, into black
    wp.FLUSH_TO_BLACK, out of black into the dark colours FLUSH_FROM_BLACK, between the colours wp.FLUSH."""
    if a == b:
        return 0
    if b == wp.SLOT["white"]:
        return wp.FLUSH_TO_WHITE
    if b == wp.SLOT["black"]:
        return wp.FLUSH_TO_BLACK
    if a == wp.SLOT["black"]:
        return FLUSH_FROM_BLACK
    return wp.FLUSH


def settings(towers):
    with open(TEMPLATE, encoding="utf-8") as fh:
        cfg = json.load(fh)
    n = len(wp.FILAMENTS)
    assert len(cfg["filament_settings_id"]) == n
    cfg["filament_colour"] = list(wp.COLOURS)
    cfg["filament_ids"] = [wp.FILAMENT_ID] * n
    cfg["flush_volumes_matrix"] = [str(flush(a, b)) for a in range(1, n + 1) for b in range(1, n + 1)]
    cfg["flush_into_infill"] = "1"           # purge into the sparse gyroid of base and land (never seen)
    cfg["flush_into_objects"] = "0"
    cfg["flush_into_support"] = "0"
    cfg["prime_tower_width"] = "35"
    cfg["prime_volume_mode"] = "Saving"      # smaller prime per change: rib tower 25 x 25 mm instead of 43 x 43
    cfg["curr_bed_type"] = wp.BED_TYPE
    cfg["textured_plate_temp_initial_layer"] = [str(BED_TEMP[0])] * n
    cfg["textured_plate_temp"] = [str(BED_TEMP[1])] * n
    cfg["close_fan_the_first_x_layers"] = [str(FAN_OFF_LAYERS)] * n
    cfg["layer_height"] = "0.08"
    cfg["wall_generator"] = "arachne"
    cfg["z_hop"] = ["0.4"] * len(cfg["z_hop"])
    cfg["z_hop_types"] = ["Auto Lift"] * len(cfg["z_hop_types"])
    cfg["retract_lift_above"] = ["0"] * len(cfg["retract_lift_above"])
    cfg["retract_lift_below"] = ["249"] * len(cfg["retract_lift_below"])
    cfg["brim_type"] = "brim_ears"
    cfg["brim_width"] = str(EAR_R)
    cfg["brim_object_gap"] = "0.1"
    cfg["enable_prime_tower"] = "1"
    cfg["enable_wrapping_detection"] = "1"
    cfg["wipe_tower_x"] = [f"{t[0]:.1f}" if t else "15" for t in towers]
    cfg["wipe_tower_y"] = [f"{t[1]:.1f}" if t else "220" for t in towers]
    pr = ["layer_height", "wall_generator", "brim_type", "brim_width", "brim_object_gap", "enable_prime_tower",
          "enable_wrapping_detection", "wipe_tower_x", "wipe_tower_y", "flush_into_infill", "flush_into_objects",
          "flush_into_support", "prime_tower_width", "prime_volume_mode"]
    fi = ["textured_plate_temp", "textured_plate_temp_initial_layer", "close_fan_the_first_x_layers"]
    cfg["different_settings_to_system"] = [";".join(pr)] + [";".join(fi)] * n + [""]
    return cfg


NS = wp.NS
REL, MODEL_TYPE, CONTENT_TYPES = wp.REL, wp.MODEL_TYPE, wp.CONTENT_TYPES


def write(path, title, beds_objs, meta):
    """Project 3MF: beds_objs = [(plate name, objs, tower)], one Bambu plate per entry."""
    flat = [(bi, o) for bi, (_, objs, _) in enumerate(beds_objs) for o in objs]
    n = len(flat)
    s = math.sqrt(len(beds_objs))                    # Bambu's column count (13 plates: 4)
    cols = int(round(s)) + (1 if s > round(s) else 0)
    stride = BED * (1 + PLATE_GAP)
    nparts = sum(len(o["parts"]) for _, o in flat)
    next_id = n + 1                                  # mesh ids: main part of object j = j + 1 (= layer range id)
    files, comps, items, conf, ears_txt = {}, [], [], [], []
    plate_inst = [[] for _ in beds_objs]
    rng_xml = []
    for j, (bi, o) in enumerate(flat):
        tid = n + nparts + j + 1
        fname = f"/3D/Objects/object_{j + 1}.model"
        meshes, comp, partconf = "", "", ""
        rng = ranges(meta, beds_objs[bi][1])
        base_ext = rng[0][2]
        v0 = o["parts"][0][2][0]
        assert abs(v0[:, 2].min()) < 1e-4, f"{o['key']}: mesh does not start at z 0"
        # Bambu centres every object on its bounding box (all volumes) when loading: store it centred already,
        # so the ear points (object frame) stay where they are
        allv = np.vstack([pp[2][0] for pp in o["parts"]])
        ctr = (allv.min(0) + allv.max(0)) / 2
        for pi, (pname, sub, (v, f), ext) in enumerate(o["parts"]):
            v = v - ctr
            if pi == 0:
                mid = j + 1
            else:
                mid = next_id
                next_id += 1
            assert wp._watertight(f), f"{o['key']} {pname}: not watertight"
            meshes += wp._mesh_obj(mid, v, f)
            comp += (f'    <component p:path="{fname}" objectid="{mid}" p:UUID="{uuid.uuid4()}" '
                     'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n')
            partconf += (f'    <part id="{mid}" subtype="{sub}">\n      <metadata key="name" value="{escape(pname)}"/>\n'
                         '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                         f'      <metadata key="extruder" value="{ext or base_ext}"/>\n'
                         f'      <mesh_stat face_count="{len(f)}" edges_fixed="0" degenerate_facets="0" '
                         'facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n    </part>\n')
        files[fname] = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
                        ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n' + meshes
                        + ' </resources>\n <build/>\n</model>\n')
        comps.append(f'  <object id="{tid}" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n' + comp
                     + '   </components>\n  </object>\n')
        px, py = (bi % cols) * stride, -(bi // cols) * stride
        ox, oy = o["offset"][0] + px + ctr[0], o["offset"][1] + py + ctr[1]
        items.append(f'  <item objectid="{tid}" p:UUID="{uuid.uuid4()}" '
                     f'transform="1 0 0 0 1 0 0 0 1 {ox:.4f} {oy:.4f} {ctr[2]:.4f}" printable="1"/>\n')
        conf.append(f'  <object id="{tid}">\n    <metadata key="name" value="{escape(o["name"])}"/>\n'
                    f'    <metadata key="extruder" value="{base_ext}"/>\n'
                    '    <metadata key="flush_into_infill" value="1"/>\n' + partconf + '  </object>\n')
        plate_inst[bi].append('    <model_instance>\n'
                              f'      <metadata key="object_id" value="{tid}"/>\n'
                              '      <metadata key="instance_id" value="0"/>\n'
                              f'      <metadata key="identify_id" value="{1001 + j}"/>\n    </model_instance>\n')
        if o["ears"]:
            # Exactly Bambu's own format: "x y z r volume_idx" joined by single spaces, NO trailing space. The
            # importer splits on " " (token_compress_off) and reads 5 tokens per step while i < size: a trailing
            # space adds an empty token, the last step then reads 4 strings past the vector's end -> random
            # access violation on opening (B02, B03, B05 crashed Bambu Studio 02.08.02.61 in ucrtbase atof).
            ears_txt.append(f"object_id={j + 1}|" + " ".join(
                f"{x - ctr[0]:.6f} {y - ctr[1]:.6f} {-ctr[2]:.6f} {r:.6f} 0" for x, y, r in o["ears"]))
        rng_xml.append(f' <object id="{j + 1}">\n' + "".join(
            f'  <range min_z="{a:.3f}" max_z="{b:.3f}">\n   <option opt_key="extruder">{ext}</option>\n'
            f'   <option opt_key="layer_height">{lh}</option>\n  </range>\n' for a, b, ext, lh in rng) + ' </object>\n')
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
             f' <metadata name="Application">{APP}</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f' <metadata name="Title">{escape(title)}</metadata>\n <resources>\n' + "".join(comps)
             + ' </resources>\n <build>\n' + "".join(items) + ' </build>\n</model>\n')
    plates = "".join(
        f'  <plate>\n    <metadata key="plater_id" value="{bi + 1}"/>\n'
        f'    <metadata key="plater_name" value="{escape(name)}"/>\n'
        '    <metadata key="locked" value="false"/>\n    <metadata key="filament_map_mode" value="Manual"/>\n'
        f'    <metadata key="filament_maps" value="{" ".join(["1"] * len(wp.FILAMENTS))}"/>\n'
        + "".join(plate_inst[bi]) + '  </plate>\n' for bi, (name, _, _) in enumerate(beds_objs))
    settings_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(conf) + plates + '</config>\n'
    rxml = '<?xml version="1.0" encoding="utf-8"?>\n<objects>\n' + "".join(rng_xml) + '</objects>\n'
    cfg = settings([t for _, _, t in beds_objs])
    tmp = path + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{REL}">\n'
                   f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                   f'xmlns="{REL}">\n' + "".join(f' <Relationship Target="{fn}" Id="rel-{i + 1}" Type="{MODEL_TYPE}"/>\n'
                                              for i, fn in enumerate(files)) + '</Relationships>\n')
        for fn, body in files.items():
            z.writestr(fn[1:], body)
        z.writestr("Metadata/model_settings.config", settings_xml)
        z.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=4))
        z.writestr("Metadata/layer_config_ranges.xml", rxml)
        if ears_txt and WRITE_EARS:
            z.writestr("Metadata/brim_ear_points.txt", "brim_points_format_version=1\n" + "\n".join(ears_txt) + "\n")
    os.replace(tmp, path)


WRITE_EARS = True


def bed_title(bed, objs):
    return f"{bed['name']} " + " + ".join(o["name"] for o in objs)


def main():
    global WRITE_EARS
    ap = argparse.ArgumentParser()
    ap.add_argument("--beds", default="", help="bed numbers (default all)")
    ap.add_argument("--no-all", action="store_true", help="only the per-bed files")
    ap.add_argument("--no-ears", action="store_true")
    a = ap.parse_args()
    WRITE_EARS = not a.no_ears
    d, meta = load()
    beds = wp.load_beds()["beds"]
    sel = [int(x) for x in a.beds.split(",")] if a.beds else list(range(1, len(beds) + 1))
    os.makedirs(SINGLE, exist_ok=True)
    with open(TEMPLATE, encoding="utf-8") as fh:
        wz = wp.wrap_zone(json.load(fh))
    allb, tips, shifts = [], [], {}
    for bi, bed in enumerate(beds, start=1):
        if bi not in sel and (a.no_all or a.beds):
            continue
        objs, tower, cset, sh = bed_layout(d, meta, bed, wz)
        shifts[bed["name"]] = sh
        tips += [dict(t, bed=bed["name"]) for o in objs for t in o["tips"]]
        title = bed_title(bed, objs)
        entry = (title, objs, tower)
        allb.append(entry)
        if bi in sel:
            p = os.path.join(SINGLE, f"{bed['name']}.3mf")
            write(p, title, [entry], meta)
            print(f"{p}: {os.path.getsize(p) / 1e6:.1f} MB, {title}, tower {tower}, "
                  f"ears {[(o['key'], len(o['ears'])) for o in objs]}", flush=True)
    with open(os.path.join(SINGLE, "ohren.json"), "w", encoding="utf-8") as fh:
        json.dump({"shifts": shifts, "tips": tips}, fh, indent=1)
    for b, sh in shifts.items():
        print(f"{b}: shift {sh['shift']}, plate edge distance {sh['edge_before']} -> {sh['edge_after']} mm, "
              f"moved {sh['moved']}, tower {sh['tower_plan']} -> {sh['tower']} {sh['tower_box']} room {sh['room']}")
    print(f"{len(tips)} corners/tips, {sum(t['ear_r'] > 0 for t in tips)} with ears; sharpest:")
    for t in sorted(tips, key=lambda t: t["angle"])[:15]:
        print("  ", t)
    if not a.no_all and not a.beds:
        write(ALL, "Weltkarte", allb, meta)
        print(f"{ALL}: {os.path.getsize(ALL) / 1e6:.1f} MB, {len(allb)} plates", flush=True)


if __name__ == "__main__":
    main()
