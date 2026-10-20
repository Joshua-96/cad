"""Plate partition for the world map: land and ocean printed together, cut along the graticule.

Used by world_map.py. The map is the lon/lat rectangle [-180, 180] x [LAT_MIN, 90], so a guillotine
partition of that rectangle on a DLON x DLAT graticule gives regular tiles bounded by meridians and
parallels. plan() finds the one with the smallest cost by dynamic programming over all sub-rectangles:

    cost = seam length (weighted: x (1 + W_LAND on land + W_RELIEF in steep relief))
         + PLATE_COST per plate + ACUTE_COST per tile corner under CORNER_MIN
         + WHITE_COST per mm^2 of high mountains (> 3500 m) on a plate that also holds ocean

A tile must fit the bed (bbox, or its minimum rotated rectangle, <= MAX_PIECE) and be >= MIN_WIDTH wide.
Tiles without ocean become "white plates" (green / brown / white / black); all others are "blue plates"
(green / brown / blue / black) where high mountains print brown. LAND_ONLY tiles (the Andes) are forced
leaves whose plate is only the land: their seam on the ocean side follows the coast COAST_OFFSET inland
and the ocean goes to the neighbouring blue plates.

plate_raster() turns the tiles into a label raster: acute tile corners (< CORNER_MIN) are cut by a short
straight seam that meets the other seam at CORNER_FIX; small country pieces cut off by a graticule seam
are moved to the plate holding the rest of the country when that makes the seam follow the (simple)
border; finally every plate is one connected piece.
"""
import numpy as np
import shapely
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry import Point, Polygon

DLON, DLAT = 5.0, 2.5       # graticule step for seams (deg)
MAX_PIECE = 235.0           # plate bbox edge (or rotated rectangle edge) on the P2S bed (256)
MIN_WIDTH = 40.0            # no plate narrower than this (mm)
PLATE_COST = 250.0          # mm of seam one extra plate is worth (big plates preferred)
W_LAND, W_RELIEF = 0.5, 1.5  # seam cost factors: through land, through steep relief
ACUTE_COST = 80.0
SLIM_WIDTH, SLIM_COST = 120.0, 3.0   # plates narrower than SLIM_WIDTH cost SLIM_COST per mm below it
CORNER_MIN = 50.0           # tile corners sharper than this get a corner cut
CORNER_FIX = 75.0           # ... so the seam meets the other seam at this angle
CORNER_L = 18.0             # length of the cut-off along the bent seam (mm)
WHITE_ELEV = 3500.0
WHITE_COST = 1.0            # per mm^2 of high mountain printed brown
WHITE_MIN = 20.0            # mm^2: a tile without ocean but with less white is just a blue-less plate
LAND_ONLY = [(-85.0, -60.0, -35.0, -5.0)]   # Andes: land of this tile = white plate, ocean to the neighbours
COAST_OFFSET = 1.0          # mm: coast seam of a land-only plate runs this far inland
SPECK = 20.0                # mm^2: enclosed ocean specks (gaps between country polygons) become land
CLAIM_MAX = 2500.0          # mm^2: a country piece up to this size may move to its country's main plate
CLAIM_GAIN = 1.3            # ... if the border seam is at most this much longer than the graticule seam


class Grid:
    """Raster geometry: proj(lon, lat) -> mm, to_px(x, y) -> (col, row), X0, Y0, CELL, NR, NC."""

    def __init__(self, proj, to_px, x0, y0, cell, nr, nc):
        self.proj, self.to_px, self.X0, self.Y0, self.CELL, self.NR, self.NC = proj, to_px, x0, y0, cell, nr, nc


def fix_land(country, inside, cell):
    land = country > 0
    a = cell * cell
    lab, n = ndimage.label(land)
    sz = ndimage.sum(land, lab, np.arange(1, n + 1)) * a
    country = np.where(np.isin(lab, np.nonzero(sz >= 4.0)[0] + 1), country, 0)
    ocean = inside & (country == 0)
    lab, n = ndimage.label(ocean)
    sz = ndimage.sum(ocean, lab, np.arange(1, n + 1)) * a
    speck = ocean & np.isin(lab, np.nonzero(sz < SPECK)[0] + 1)
    if speck.any():
        _, (ir, ic) = ndimage.distance_transform_edt(country == 0, return_indices=True)
        country = country.copy()
        country[speck] = country[ir[speck], ic[speck]]
    return country


# --- tile geometry -------------------------------------------------------------------
def tile_outline(g, lo0, lo1, la0, la1, step=1.0):
    """Closed outline of a lon/lat tile in mm (counter-clockwise), meridians densified."""
    nlo = max(2, int(np.ceil((lo1 - lo0) / step)) + 1)
    nla = max(2, int(np.ceil((la1 - la0) / step)) + 1)
    lo = np.r_[np.linspace(lo0, lo1, nlo), np.full(nla - 2, lo1), np.linspace(lo1, lo0, nlo), np.full(nla - 2, lo0)]
    la = np.r_[np.full(nlo, la0), np.linspace(la0, la1, nla)[1:-1], np.full(nlo, la1), np.linspace(la1, la0, nla)[1:-1]]
    x, y = g.proj(lo, la)
    return np.column_stack([x, y])


def fit_on_bed(pts):
    """(fits, rotation in deg that makes it fit, (w, h)) for a point set in mm: axis-aligned first."""
    w, h = np.ptp(pts[:, 0]), np.ptp(pts[:, 1])
    if max(w, h) <= MAX_PIECE:
        return True, 0.0, (w, h)
    hull = shapely.MultiPoint(pts).convex_hull
    rr = np.asarray(shapely.minimum_rotated_rectangle(hull).exterior.coords)
    e = rr[1] - rr[0]
    ang = np.degrees(np.arctan2(e[1], e[0]))
    s = sorted([np.hypot(*(rr[1] - rr[0])), np.hypot(*(rr[2] - rr[1]))])
    return s[1] <= MAX_PIECE, -ang, (s[0], s[1])


# --- optimisation ----------------------------------------------------------------------
def plan(g, lon, lat, land, ocean, high, steep, lat_min):
    """Guillotine partition of the lon/lat rectangle with minimum cost. Returns [(lo0, lo1, la0, la1)]."""
    lons = np.arange(-180.0, 180.0 + 1e-9, DLON)
    lats = np.arange(lat_min, 90.0 + 1e-9, DLAT)
    ni, nj = len(lons), len(lats)
    a = g.CELL ** 2
    bi = np.clip(((lon + 180) // DLON).astype(int), 0, ni - 2)
    bj = np.clip(((lat - lat_min) // DLAT).astype(int), 0, nj - 2)

    def prefix(m):
        h = np.zeros((ni - 1, nj - 1))
        np.add.at(h, (bi[m], bj[m]), a)
        c = np.zeros((ni, nj))
        c[1:, 1:] = h.cumsum(0).cumsum(1)
        return c
    c_white, c_ocean = prefix(high), prefix(ocean)

    def rsum(c, i0, i1, j0, j1):
        return c[i1, j1] - c[i0, j1] - c[i1, j0] + c[i0, j0]

    def seg_cost(lo, la):
        x, y = g.proj(lo, la)
        seg = np.hypot(np.diff(x), np.diff(y))
        px, py = g.to_px(x, y)
        r = np.clip(py.astype(int), 0, g.NR - 1)
        c = np.clip(px.astype(int), 0, g.NC - 1)
        f = 1 + W_LAND * land[r, c] + W_RELIEF * (steep[r, c] & land[r, c])
        return seg.sum(), (seg * (f[:-1] + f[1:]) / 2).sum()

    mer = np.array([[seg_cost(np.full(40, lo), np.linspace(lats[j], lats[j + 1], 40)) for j in range(nj - 1)]
                    for lo in lons])                                   # (ni, nj-1, 2): length, cost
    par = np.array([[seg_cost(np.linspace(lons[i], lons[i + 1], 20), np.full(20, la)) for la in lats]
                    for i in range(ni - 1)])                           # (ni-1, nj, 2)
    cum_m = np.zeros((ni, nj))
    cum_m[:, 1:] = mer[:, :, 1].cumsum(1)
    cum_p = np.zeros((ni, nj))
    cum_p[1:, :] = par[:, :, 1].cumsum(0)

    angle, lean = corner_angles(g, lons, lats)
    forced = []
    for t in LAND_ONLY:
        ii = [int(np.argmin(np.abs(lons - v))) for v in t[:2]]
        jj = [int(np.argmin(np.abs(lats - v))) for v in t[2:]]
        forced.append((ii[0], ii[1], jj[0], jj[1]))

    inf = 1e12
    cost = np.full((ni, ni, nj, nj), inf)
    for r, width in leaf_candidates(g, lons, lats).items():
        hit = [f for f in forced if not (r[1] <= f[0] or r[0] >= f[1] or r[3] <= f[2] or r[2] >= f[3])]
        if hit and r not in forced:
            continue
        loss = 0.0 if r in forced or rsum(c_ocean, *r) <= 0 else rsum(c_white, *r)
        cost[r] = (PLATE_COST + WHITE_COST * loss + ACUTE_COST * len(acute_corners(r, angle, lean))
                   + SLIM_COST * max(0.0, SLIM_WIDTH - width))
    for f in forced:
        if cost[f] >= inf:
            raise RuntimeError(f"land-only tile {f} does not fit the bed")

    # DP over sub-rectangles in order of size, vectorised over the position
    choice = np.zeros((ni, ni, nj, nj), np.int16)          # 0 leaf, +k meridian cut at k, -k parallel cut at k
    for di in range(1, ni):
        for dj in range(1, nj):
            i0 = np.arange(ni - di)[:, None]
            j0 = np.arange(nj - dj)[None, :]
            i1, j1 = i0 + di, j0 + dj
            best = cost[i0, i1, j0, j1].copy()
            ch = np.zeros(best.shape, np.int16)
            for k in range(1, di):
                v = cost[i0, i0 + k, j0, j1] + cost[i0 + k, i1, j0, j1] + cum_m[i0 + k, j1] - cum_m[i0 + k, j0]
                m = v < best
                best[m], ch[m] = v[m], (i0 + k + np.zeros_like(j0))[m]
            for k in range(1, dj):
                v = cost[i0, i1, j0, j0 + k] + cost[i0, i1, j0 + k, j1] + cum_p[i1, j0 + k] - cum_p[i0, j0 + k]
                m = v < best
                best[m], ch[m] = v[m], -(j0 + k + np.zeros_like(i0))[m]
            cost[i0, i1, j0, j1] = best
            choice[i0, i1, j0, j1] = ch

    leaves = []
    stack = [(0, ni - 1, 0, nj - 1)]
    while stack:
        r = stack.pop()
        k = int(choice[r])
        if k > 0:
            stack += [(r[0], k, r[2], r[3]), (k, r[1], r[2], r[3])]
        elif k < 0:
            stack += [(r[0], r[1], r[2], -k), (r[0], r[1], -k, r[3])]
        else:
            leaves.append(r)
    leaves.sort(key=lambda r: (-r[3], r[0]))
    tiles = [dict(ll=(float(lons[r[0]]), float(lons[r[1]]), float(lats[r[2]]), float(lats[r[3]])),
                  land_only=r in forced,
                  white=bool(r in forced or (rsum(c_ocean, *r) <= 0 and rsum(c_white, *r) >= WHITE_MIN)))
             for r in leaves]
    return tiles, float(cost[0, ni - 1, 0, nj - 1])


def corner_angles(g, lons, lats):
    """Acute angle between meridian and parallel at every graticule node, and the meridian's lean
    (sign of dx going north)."""
    angle = np.zeros((len(lons), len(lats)))
    lean = np.zeros_like(angle)
    for j, la in enumerate(lats):
        la0, la1 = max(la - 0.5, lats[0]), min(la + 0.5, lats[-1])
        x0, y0 = g.proj(lons, np.full(len(lons), la0))
        x1, y1 = g.proj(lons, np.full(len(lons), la1))
        angle[:, j] = np.degrees(np.arctan2(np.abs(y1 - y0), np.abs(x1 - x0) + 1e-12))
        lean[:, j] = np.sign(np.round(x1 - x0, 9))
    return angle, lean


def acute_corners(r, angle, lean):
    out = []
    for i, j, kind in ((r[0], r[2], "SW"), (r[1], r[2], "SE"), (r[0], r[3], "NW"), (r[1], r[3], "NE")):
        s = lean[i, j]
        if ((s > 0 and kind in ("SW", "NE")) or (s < 0 and kind in ("SE", "NW"))) and angle[i, j] < CORNER_MIN:
            out.append(kind)
    return out


def leaf_candidates(g, lons, lats):
    """All tiles that fit the bed (axis-aligned or rotated) and are at least MIN_WIDTH wide."""
    ni, nj = len(lons), len(lats)
    _, ys = g.proj(np.zeros(nj), lats)
    hw, _ = g.proj(np.full(nj, 180.0), lats)
    i0, i1, j0, j1 = np.meshgrid(np.arange(ni), np.arange(ni), np.arange(nj), np.arange(nj), indexing="ij")
    ok = (i1 > i0) & (j1 > j0)
    i0, i1, j0, j1 = i0[ok], i1[ok], j0[ok], j1[ok]
    lo0, lo1 = lons[i0], lons[i1]
    hmin = np.minimum(hw[j0], hw[j1])
    hmax = np.where((lats[j0] < 0) & (lats[j1] > 0), g.proj(np.array([180.0]), np.array([0.0]))[0][0],
                    np.maximum(hw[j0], hw[j1]))
    xmax = np.where(lo1 >= 0, lo1 * hmax, lo1 * hmin) / 180
    xmin = np.where(lo0 >= 0, lo0 * hmin, lo0 * hmax) / 180
    w, h = xmax - xmin, ys[j1] - ys[j0]
    # width across the meridians: horizontal width times sin(meridian slant), the slant is strongest at
    # the tile corner nearest the pole
    angle, _ = corner_angles(g, lons, lats)
    slant = np.minimum.reduce([angle[i0, j0], angle[i0, j1], angle[i1, j0], angle[i1, j1]])
    slant = np.where(i0 == 0, np.minimum(angle[i1, j0], angle[i1, j1]), slant)   # outline edge: only the
    slant = np.where(i1 == ni - 1, np.minimum(angle[i0, j0], angle[i0, j1]), slant)   # inner meridian
    slant = np.where((i0 == 0) & (i1 == ni - 1), 90.0, slant)
    narrow = np.minimum(h, (lo1 - lo0) / 180 * hmin * np.sin(np.radians(slant)))
    axis = (np.maximum(w, h) <= MAX_PIECE) & (narrow >= MIN_WIDTH)
    out = dict(zip(zip(i0[axis].tolist(), i1[axis].tolist(), j0[axis].tolist(), j1[axis].tolist()),
                   narrow[axis].tolist()))
    rot = ~axis & (np.maximum(w, h) <= MAX_PIECE * 1.42) & (narrow >= MIN_WIDTH * 0.7)
    keys = list(zip(i0[rot].tolist(), i1[rot].tolist(), j0[rot].tolist(), j1[rot].tolist()))
    if keys:
        kk = np.array(keys)
        gx, gy = g.proj(*[a.ravel() for a in np.meshgrid(lons, lats, indexing="ij")])
        node = np.column_stack([gx, gy]).reshape(ni, nj, 2)       # graticule nodes (meridians between
        n = kk[:, 3] - kk[:, 2] + 1                                 # nodes are almost straight)
        idx = np.repeat(np.arange(len(kk)), n)
        jj = np.concatenate([np.arange(a, b + 1) for a, b in kk[:, 2:]])
        coords = np.vstack([node[kk[idx, 0], jj], node[kk[idx, 1], jj]])
        order = np.argsort(np.r_[idx, idx], kind="stable")
        hull = shapely.convex_hull(shapely.multipoints(coords[order], indices=np.r_[idx, idx][order]))
        rr = shapely.get_coordinates(shapely.minimum_rotated_rectangle(hull)).reshape(len(keys), 5, 2)
        s1 = np.hypot(*(rr[:, 1] - rr[:, 0]).T)
        s2 = np.hypot(*(rr[:, 2] - rr[:, 1]).T)
        good = (np.maximum(s1, s2) <= MAX_PIECE) & (np.minimum(s1, s2) >= MIN_WIDTH)
        out.update({k: float(w_) for k, o, w_ in zip(keys, good, np.minimum(s1, s2)) if o})
    return out
