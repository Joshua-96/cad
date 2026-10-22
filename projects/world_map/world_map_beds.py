"""Nest the world map plates onto as few print beds as possible (world_map_print.py slices one file per bed).

Real plate outlines (the plate raster of plates_overlay.npz, sampled on a STEP grid, any touched cell
counts), rotations 0 / 90 / 180 / 270, GAP between plates, EDGE to the bed edge. Only plates of the same
colour set share a bed (their colour / layer ranges are global heights). A bed with a multi-colour plate
gets one prime tower (TOWER_W x TOWER_D, TOWER_GAP to the plates, not in the front-left corner) and then
keeps its plates out of the wrapping detection zone (the Bambu CLI only keeps the tower with
enable_wrapping_detection on).

Search: try_bed places a set of plates greedily (largest first, every rotation, bottom-left / left-bottom /
right-bottom / most-contact positions, the tower first or last, randomised restarts); try_bed_dfs backtracks
over rotations and corner positions with a fits-anywhere lookahead. nest(): first-fit decreasing over
randomised orders, then tries to empty the emptiest bed into the others; feasible sets are memoised (every
subset of a feasible set is feasible, area bound first). The area bound is far below what the plate
shapes allow (long strips and crescents), so the result is checked by extra focused searches.

python world_map_beds.py            -> exports/druck/beds.json, renders/druck/beds.png
python world_map_beds.py --render   -> renders/druck/beds.png from beds.json (as sliced)
"""
import itertools
import json
import math
import os
import random
import sys
import time

import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import world_map_print as wp  # noqa: E402

STEP = 1.0                    # nesting grid (mm)
GAP = 5.0                     # plate to plate
BEDS_JSON = os.path.join(wp.WORK, "beds.json")
BEDS_PNG = os.path.join(wp.REN, "beds.png")
N = int(round(wp.BED / STEP))


# --- rotated plate frames -------------------------------------------------------------------------------------
def rot_xy(xy, w, h, r):
    """Plate-local XY (bbox [0, w] x [0, h]) rotated by r * 90 deg CCW, shifted back to a bbox at the origin."""
    xy = np.asarray(xy, float)
    x, y = xy[..., 0], xy[..., 1]
    if r == 0:
        out = (x, y)
    elif r == 1:
        out = (h - y, x)
    elif r == 2:
        out = (w - x, h - y)
    else:
        out = (y, w - x)
    return np.stack(out, axis=-1)


def unrot_xy(xy, w, h, r):
    return rot_xy(xy, *((h, w) if r % 2 else (w, h)), (4 - r) % 4)


def rot_dims(w, h, r):
    return (h, w) if r % 2 else (w, h)


def rotated_inside(inside, w, h, r):
    return lambda xy: inside(unrot_xy(xy, w, h, r))


def footprint(inside, w, h, step=STEP):
    """Occupancy on a step grid of the bbox [0, w] x [0, h], row = y; any touched cell counts."""
    return wp.footprint_grid(inside, (0.0, 0.0, w, h), step)


# --- one bed --------------------------------------------------------------------------------------------------
def _disk(rad):
    r = int(math.ceil(rad))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    return xx * xx + yy * yy <= rad * rad


DIL = {"plate": _disk(GAP / STEP + 1.5),     # cell centres > GAP + 1.5 cells apart -> outlines >= GAP apart
       "tower": _disk(wp.TOWER_GAP / STEP + 1.5)}
DIL_R = {k: v.shape[0] // 2 for k, v in DIL.items()}
_DIL_CACHE = {}


def _dilated(fp, kind):
    key = (kind, fp.shape, fp.tobytes())
    if key not in _DIL_CACHE:
        r = DIL_R[kind]
        _DIL_CACHE[key] = ndimage.binary_dilation(np.pad(fp, r), DIL[kind])
    return _DIL_CACHE[key]


def _or_at(dst, src, ox, oy, r):
    """dst |= src placed with src[r, r] at (ox, oy), clipped to dst."""
    y0, x0 = oy - r, ox - r
    ys, xs = max(y0, 0), max(x0, 0)
    ye, xe = min(y0 + src.shape[0], dst.shape[0]), min(x0 + src.shape[1], dst.shape[1])
    dst[ys:ye, xs:xe] |= src[ys - y0:ye - y0, xs - x0:xe - x0]


def _base(wz, tower):
    """Cells a plate may not cover: bed edge, and with a tower the wrapping zone (+ 2 mm)."""
    b = np.zeros((N, N), bool)
    e = int(math.ceil(wp.EDGE / STEP))
    b[:e], b[-e:], b[:, :e], b[:, -e:] = True, True, True, True
    if tower and wz:
        m = int(2 / STEP)
        b[max(int(wz[1] / STEP) - m, 0):int(math.ceil(wz[3] / STEP)),
          int(wz[0] / STEP):int(math.ceil(wz[2] / STEP))] = True
    return b


# tower in front of the wrapping zone (mm, y only): the CLI reports "object conflicts" for a tower in the zone's x
# range up to ~60 mm (prime_tower_width) in front of it, although the printed tower is ~26 x 25 mm (B04: towers at
# y 197.5 and 202.5 failed, also alone with either plate; B03's tower 200 mm in front and towers beside the zone are fine)
TOWER_WZ_MARGIN = 65.0


def _tower_block(wz):
    b = np.zeros((N, N), bool)
    e = int(math.ceil(wp.EDGE / STEP))
    b[:e], b[-e:], b[:, :e], b[:, -e:] = True, True, True, True
    b[:int(wp.FRONT_LEFT[1] / STEP), :int(wp.FRONT_LEFT[0] / STEP)] = True
    if wz:
        m = int(math.ceil(TOWER_WZ_MARGIN / STEP))
        b[max(int(wz[1] / STEP) - m, 0):int(math.ceil(wz[3] / STEP)),
          int(wz[0] / STEP):int(math.ceil(wz[2] / STEP))] = True
    return b


def _free(blocked, fp):
    """free[oy, ox]: fp placed with its lower-left cell at (ox, oy) covers no blocked cell."""
    ny, nx = fp.shape
    if ny > N or nx > N:
        return np.zeros((0, 0), bool)
    c = fftconvolve(blocked.astype(np.float32), fp[::-1, ::-1].astype(np.float32), mode="valid")
    return c < 0.5


CONTACT = 3                   # cells beyond the minimum gap that count as contact


def _contact(blocked, fp):
    """contact[oy, ox]: blocked cells (others' gap zones, bed edge) within CONTACT cells of fp placed at (ox, oy)."""
    r = CONTACT
    key = ("contact", fp.shape, fp.tobytes())
    if key not in _DIL_CACHE:
        _DIL_CACHE[key] = ndimage.binary_dilation(np.pad(fp, r), _disk(r + 0.5))
    g = _DIL_CACHE[key]
    b = np.pad(blocked, r, constant_values=True).astype(np.float32)
    return fftconvolve(b, g[::-1, ::-1].astype(np.float32), mode="valid")


def _pick(free, rule, contact=None):
    yy, xx = np.nonzero(free)
    if not len(yy):
        return None
    if rule == "contact":                               # most contact, then bottom-left
        c = contact[yy, xx]
        i = np.lexsort((xx, yy, -np.round(c)))[0]
        return int(xx[i]), int(yy[i]), float(c[i])
    if rule == "bl":
        i = np.lexsort((xx, yy))[0]
    elif rule == "lb":
        i = np.lexsort((yy, xx))[0]
    elif rule == "tr":                                  # top-right (the tower: out of the plates' way)
        i = np.lexsort((-yy, -xx))[0]
    elif rule == "rb":
        i = np.lexsort((yy, -xx))[0]
    else:                                               # "corner": nearest to a bed corner
        d = np.minimum.reduce([xx + yy, (N - xx) + yy, xx + (N - yy), (N - xx) + (N - yy)])
        i = np.argmin(d)
    return int(xx[i]), int(yy[i])


WZ_HULL_MARGIN = 1.0          # plate convex hull to the wrapping zone (mm)


def _hull(fp):
    """Filled convex hull of a footprint (cells whose square touches the hull of the occupied cells)."""
    key = ("hull", fp.shape, fp.tobytes())
    if key not in _DIL_CACHE:
        from matplotlib.path import Path
        from scipy.spatial import ConvexHull
        yy, xx = np.nonzero(fp)
        corners = np.concatenate([np.column_stack([xx + dx, yy + dy]) for dx in (0, 1) for dy in (0, 1)])
        hull = corners[ConvexHull(corners).vertices]
        gy, gx = np.mgrid[0:fp.shape[0], 0:fp.shape[1]]
        inside = Path(hull).contains_points(np.column_stack([gx.ravel() + 0.5, gy.ravel() + 0.5]),
                                            radius=1e-6).reshape(fp.shape)
        _DIL_CACHE[key] = ndimage.binary_dilation(inside | fp, np.ones((3, 3), bool))
    return _DIL_CACHE[key]


class Bed:
    def __init__(self, wz, tower):
        self.wz, self.tower_needed = wz, tower
        self.occ = np.zeros((N, N), bool)             # placed plates (raw cells)
        self.block = _base(wz, tower)                 # where a plate may not go
        self.tblock = _tower_block(wz)                # where the tower may not go
        self.items, self.tower = [], None
        # with the tower the CLI enables wrapping detection and reports "object conflicts" when a plate's convex
        # hull (not only its outline) reaches into wrapping_exclude_area
        self.wzmask = None
        if tower and wz:
            m = WZ_HULL_MARGIN / STEP
            self.wzmask = np.zeros((N, N), bool)
            self.wzmask[max(int((wz[1]) / STEP - m), 0):int(math.ceil(wz[3] / STEP + m)),
                        max(int(wz[0] / STEP - m), 0):int(math.ceil(wz[2] / STEP + m))] = True

    def free_for(self, fp):
        free = _free(self.block, fp)
        if self.wzmask is not None and free.size and free.any():
            free &= _free(self.wzmask, _hull(fp))
        return free

    def add_plate(self, k, r, fp, rule):
        free = self.free_for(fp)
        pos = _pick(free, rule) if free.size else None
        if pos is None:
            return False
        self.put(k, r, fp, *pos)
        return True

    def put(self, k, r, fp, ox, oy):
        ny, nx = fp.shape
        self.occ[oy:oy + ny, ox:ox + nx] |= fp
        _or_at(self.block, _dilated(fp, "plate"), ox, oy, DIL_R["plate"])
        _or_at(self.tblock, _dilated(fp, "tower"), ox, oy, DIL_R["tower"])
        self.items.append((k, r, ox * STEP, oy * STEP))

    def add_tower(self, rule):
        tw, td = int(math.ceil(wp.TOWER_W / STEP)), int(math.ceil(wp.TOWER_D / STEP))
        free = _free(self.tblock, np.ones((td, tw), bool))
        pos = _pick(free, rule)
        if pos is None:
            return False
        ox, oy = pos
        self.tower = (ox * STEP + wp.TOWER_PAD[0], oy * STEP + wp.TOWER_PAD[1])
        _or_at(self.block, _dilated(np.ones((td, tw), bool), "tower"), ox, oy, DIL_R["tower"])
        self.tblock[oy:oy + td, ox:ox + tw] = True
        return True


def try_bed(keys, shapes, needs_tower, wz, tries=60, seed=0):
    """Placement of all plates in `keys` (and a tower if needed) on one bed, or None."""
    rng = random.Random(seed)
    tower = any(needs_tower[k] for k in keys)
    area = {k: shapes[k][0][0].sum() for k in keys}
    base_order = sorted(keys, key=lambda k: -area[k])
    rules = ("contact", "bl", "lb", "rb", "corner")
    attempts = []
    for tpos in ((0, len(keys)) if tower else (None,)):
        for rule in rules:
            for r0 in (None, 0, 1, 2, 3):                 # first (largest) plate: best or forced rotation
                attempts.append((list(base_order), tpos, rule, [r0] + [None] * (len(keys) - 1)))
    for _ in range(tries):
        order = list(base_order)
        if rng.random() < 0.7:
            rng.shuffle(order)
        tpos = rng.randint(0, len(keys)) if tower else None
        attempts.append((order, tpos, rng.choice(rules), [rng.randrange(4) for _ in keys]))
    for order, tpos, rule, rots in attempts:
        bed = Bed(wz, tower)
        ok = True
        for i, k in enumerate(order + [None]):
            if tower and i == tpos:
                if not bed.add_tower("tr" if rule in ("bl", "lb", "contact") else "corner"):
                    ok = False
                    break
            if k is None:
                break
            forced = rots[i]
            cand = range(4) if forced is None else [forced] + [r for r in range(4) if r != forced]
            best = None
            for r in cand:
                fp = shapes[k][r][0]
                free = bed.free_for(fp)
                if not free.size or not free.any():
                    continue
                pos = _pick(free, rule, _contact(bed.block, fp) if rule == "contact" else None)
                score = {"bl": (pos[1], pos[0]), "lb": (pos[0], pos[1]), "rb": (-pos[0], pos[1]),
                         "contact": (-pos[2] / fp.sum() if len(pos) > 2 else 0, pos[1], pos[0])}.get(rule, (0,))
                pos = pos[:2]
                if best is None or score < best[0]:
                    best = (score, r, pos)
                if forced is not None:
                    break
            if best is None:
                ok = False
                break
            bed.put(k, best[1], shapes[k][best[1]][0], *best[2])
        if ok and (not tower or bed.tower is not None):
            return {"plates": [{"plate": it[0], "rot": it[1], "x": it[2], "y": it[3]} for it in bed.items],
                    "tower": bed.tower}
    return None


# --- all beds -------------------------------------------------------------------------------------------------
def load_shapes(ids=None):
    d, meta = wp.load()
    ids = ids or sorted(int(k) for k in meta["plates"])
    shapes, needs_tower, sets = {}, {}, {}
    for k in ids:
        info, v, f, bbox, inside = wp.plate_frame(d, meta, k)
        w, h = bbox[2], bbox[3]
        shapes[k] = []
        for r in range(4):
            rw, rh = rot_dims(w, h, r)
            shapes[k].append((footprint(rotated_inside(inside, w, h, r), rw, rh), rw, rh))
        needs_tower[k] = sum(c[0] < info["max_z"] - 1e-6 for c in info["colour_ranges"]) > 1
        sets[k] = info["set"]
    return shapes, needs_tower, sets


def _corner_picks(free):
    """Distinct free positions nearest the four corners (bottom-left, bottom-right, top-left, top-right, each
    along y first and along x first)."""
    yy, xx = np.nonzero(free)
    if not len(yy):
        return []
    out = []
    for keys in ((xx, yy), (yy, xx), (-xx, yy), (yy, -xx), (xx, -yy), (-yy, xx), (-xx, -yy), (-yy, -xx)):
        i = np.lexsort(keys)[0]
        pos = (int(xx[i]), int(yy[i]))
        if pos not in out:
            out.append(pos)
    return out


def _copy(bed):
    b = Bed.__new__(Bed)
    b.wz, b.tower_needed, b.tower = bed.wz, bed.tower_needed, bed.tower
    b.occ, b.block, b.tblock = bed.occ.copy(), bed.block.copy(), bed.tblock.copy()
    b.wzmask = bed.wzmask
    b.items = list(bed.items)
    return b


def _contact_at(block, fp, ox, oy):
    """Blocked cells (others' gap zones, bed edge) within CONTACT cells of fp placed at (ox, oy)."""
    r = CONTACT
    key = ("contact", fp.shape, fp.tobytes())
    if key not in _DIL_CACHE:
        _DIL_CACHE[key] = ndimage.binary_dilation(np.pad(fp, r), _disk(r + 0.5))
    g = _DIL_CACHE[key]
    pad = np.pad(block, r, constant_values=True)
    return int((pad[oy:oy + g.shape[0], ox:ox + g.shape[1]] & g).sum())


def try_bed_dfs(keys, shapes, needs_tower, wz, budget=300):
    """Depth-first placement (largest plate first; every rotation at the free positions nearest the bed corners,
    most contact first), pruned when a remaining plate no longer fits anywhere; at most `budget` nodes.
    The tower goes first, at one of its corner positions. Returns a placement like try_bed, or None."""
    tower = any(needs_tower[k] for k in keys)
    order = sorted(keys, key=lambda k: -shapes[k][0][0].sum())
    nodes, lim = [0], [budget]
    tw, td = int(math.ceil(wp.TOWER_W / STEP)), int(math.ceil(wp.TOWER_D / STEP))

    def fits_somewhere(bed, rest):
        for k in rest:
            if not any(bed.free_for(shapes[k][r][0]).any() for r in range(4)):
                return False
        return True

    def dfs(bed, i):
        if i == len(order):
            return bed
        nodes[0] += 1
        if nodes[0] > lim[0]:
            return None
        k = order[i]
        kids = []
        for r in range(4):
            fp = shapes[k][r][0]
            free = bed.free_for(fp)
            for ox, oy in _corner_picks(free):
                kids.append((-_contact_at(bed.block, fp, ox, oy) / fp.sum(), r, ox, oy))
        kids.sort()
        for _, r, ox, oy in kids:
            b = _copy(bed)
            b.put(k, r, shapes[k][r][0], ox, oy)
            if not fits_somewhere(b, order[i + 1:]):
                continue
            res = dfs(b, i + 1)
            if res is not None:
                return res
            if nodes[0] > lim[0]:
                return None
        return None

    starts = []
    base = Bed(wz, tower)
    if tower:
        free = _free(base.tblock, np.ones((td, tw), bool))
        for ox, oy in _corner_picks(free)[::2]:                 # one position per corner
            b = _copy(base)
            b.tower = (ox * STEP + wp.TOWER_PAD[0], oy * STEP + wp.TOWER_PAD[1])
            _or_at(b.block, _dilated(np.ones((td, tw), bool), "tower"), ox, oy, DIL_R["tower"])
            b.tblock[oy:oy + td, ox:ox + tw] = True
            starts.append(b)
    else:
        starts.append(base)
    per = max(budget // max(len(starts), 1), 20)
    for b in starts:
        nodes[0] = 0
        lim[0] = per
        res = dfs(b, 0) if fits_somewhere(b, order) else None
        if res is not None:
            return {"plates": [{"plate": it[0], "rot": it[1], "x": it[2], "y": it[3]} for it in res.items],
                    "tower": res.tower}
    return None


TOWER_AREA = (wp.TOWER_W + wp.TOWER_GAP) * (wp.TOWER_D + wp.TOWER_GAP)


def nest(shapes, needs_tower, sets, wz, rounds=12, log=print, seed=1):
    """Minimum beds per colour set: first-fit decreasing over randomised orders, then emptying the fullest-
    looking beds into the others; every candidate bed is checked with try_bed (memoised). Stops early when
    the bed count reaches the area lower bound."""
    # necessary: the plates grown by GAP / 2 (and the tower by TOWER_GAP / 2) are disjoint and lie inside
    # the bed less EDGE, grown by GAP / 2
    usable = (wp.BED - 2 * wp.EDGE + GAP) ** 2
    half = _disk(GAP / 2 / STEP)
    area = {k: ndimage.binary_dilation(np.pad(shapes[k][0][0], half.shape[0]), half).sum() * STEP ** 2
            for k in sets}
    memo, stats = {}, {"calls": 0, "t": 0.0}

    def fits(group):
        g = tuple(sorted(group))
        if g in memo:
            return memo[g]
        tower = any(needs_tower[k] for k in g)
        if len(g) > 1 and sum(area[k] for k in g) + (TOWER_AREA if tower else 0.0) > usable:
            memo[g] = None
            return None
        for sub in itertools.combinations(g, len(g) - 1):     # every subset of a feasible bed is feasible
            if len(g) > 1 and sub in memo and memo[sub] is None:
                memo[g] = None
                return None
        t0 = time.time()
        memo[g] = try_bed(g, shapes, needs_tower, wz, tries={1: 0, 2: 10, 3: 25}.get(len(g), 40))
        stats["calls"] += 1
        stats["t"] += time.time() - t0
        return memo[g]

    rng = random.Random(seed)
    out = []
    for cs in sorted(set(sets.values())):
        keys = sorted((k for k in sets if sets[k] == cs), key=lambda k: -area[k])
        bad = [k for k in keys if fits((k,)) is None]
        if bad:
            raise RuntimeError(f"plates do not fit a bed: {bad}")
        lower = math.ceil(sum(area[k] for k in keys) / (usable - TOWER_AREA))
        best = None
        for rnd in range(rounds):
            order = list(keys)
            if rnd:
                # keep the large plates first, shuffle within area classes
                order.sort(key=lambda k: -area[k] * rng.uniform(0.6, 1.4))
            beds = []
            for k in order:                                   # first fit
                for b in beds:
                    if fits(b + [k]):
                        b.append(k)
                        break
                else:
                    beds.append([k])
            improved = True
            while improved and len(beds) > lower:             # try to empty a bed into the others
                improved = False
                for i in sorted(range(len(beds)), key=lambda i: sum(area[k] for k in beds[i])):
                    rest = [list(b) for j, b in enumerate(beds) if j != i]
                    ok = True
                    for k in sorted(beds[i], key=lambda k: -area[k]):
                        for b in sorted(rest, key=lambda b: -sum(area[x] for x in b)):
                            if fits(b + [k]):
                                b.append(k)
                                break
                        else:
                            ok = False
                            break
                    if ok:
                        beds, improved = rest, True
                        break
            log(f"{cs} round {rnd}: {len(beds)} beds (lower bound {lower}), {stats['calls']} checks "
                f"{stats['t']:.0f} s: {[sorted(b) for b in beds]}")
            if best is None or len(beds) < len(best):
                best = beds
            if len(best) <= lower:
                break
        out += [fits(b) | {"set": cs} for b in best]
    return out


def render(beds, shapes, path=BEDS_PNG):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    cols = min(len(beds), 5)
    rows = int(math.ceil(len(beds) / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(3.6 * cols, 3.8 * rows), dpi=90, squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    cmap = plt.get_cmap("tab10")
    for b, (ax, bed) in enumerate(zip(axs.ravel(), beds)):
        ax.axis("on")
        ax.add_patch(plt.Rectangle((0, 0), wp.BED, wp.BED, fc="#f4f4f2", ec="k", lw=0.8, zorder=-1))
        for i, p in enumerate(bed["plates"]):
            fp, rw, rh = shapes[p["plate"]][p["rot"]]
            img = np.zeros(fp.shape + (4,))
            img[fp] = matplotlib.colors.to_rgba(cmap(i % 10), 0.85)
            ax.imshow(img, origin="lower", extent=(p["x"], p["x"] + fp.shape[1] * STEP, p["y"],
                                                     p["y"] + fp.shape[0] * STEP), interpolation="nearest")
            ax.text(p["x"] + rw / 2, p["y"] + rh / 2, f"P{p['plate']:02d}" + (f"\n{p['rot'] * 90}°" if p["rot"] else ""),
                    ha="center", va="center", fontsize=8, weight="bold")
        if bed["tower"]:
            ax.add_patch(plt.Rectangle((bed["tower"][0] - wp.TOWER_PAD[0], bed["tower"][1] - wp.TOWER_PAD[1]),
                                       wp.TOWER_W, wp.TOWER_D, fc="tab:orange", alpha=0.7))
        ax.set_xlim(-2, wp.BED + 2)
        ax.set_ylim(-2, wp.BED + 2)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        ax.set_title(f"B{b + 1:02d}: " + " + ".join(f"P{p['plate']:02d}" for p in bed["plates"])
                     + ("" if bed["tower"] else " (no tower)"), fontsize=9)
    fig.tight_layout()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path)
    plt.close(fig)


def main():
    t0 = time.time()
    shapes, needs_tower, sets = load_shapes()
    if "--render" in sys.argv:                       # bed plan as sliced (beds.json after world_map_print.py)
        with open(BEDS_JSON, encoding="utf-8") as fh:
            render(json.load(fh)["beds"], shapes)
        print(BEDS_PNG)
        return
    with open(wp.TEMPLATE, encoding="utf-8") as fh:
        wz = wp.wrap_zone(json.load(fh))
    beds = nest(shapes, needs_tower, sets, wz)
    beds.sort(key=lambda b: (b["set"] != "blue", min(p["plate"] for p in b["plates"])))
    for i, b in enumerate(beds):
        b["name"] = f"B{i + 1:02d}"
        print(b["name"], b["set"], [(p["plate"], p["rot"] * 90) for p in b["plates"]], "tower", b["tower"])
    os.makedirs(os.path.dirname(BEDS_JSON), exist_ok=True)
    with open(BEDS_JSON, "w", encoding="utf-8") as fh:
        json.dump({"step": STEP, "gap": GAP, "beds": beds}, fh, indent=1)
    render(beds, shapes)
    print(f"{len(beds)} beds for {len(sets)} plates, {time.time() - t0:.0f} s -> {BEDS_JSON}, {BEDS_PNG}")


if __name__ == "__main__":
    main()
