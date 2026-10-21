"""Plate partition for the world map: land and ocean printed together, cut along the graticule.

Used by world_map.py. The map is the lon/lat rectangle [-180, 180] x [LAT_MIN, 90], so a guillotine
partition of that rectangle on a DLON x DLAT graticule gives regular tiles bounded by meridians and
parallels. plan() finds the one with the smallest cost by dynamic programming over all sub-rectangles:

    cost = seam length (weighted: x (1 + W_LAND on land + W_RELIEF in steep relief))
         + PLATE_COST per plate + ACUTE_COST per tile corner under CORNER_MIN
         + WHITE_COST per mm^2 of high mountains (white band) on a plate that also holds ocean

A tile must fit the bed (bbox, or its minimum rotated rectangle, <= MAX_PIECE) and be >= MIN_WIDTH wide.
Tiles without ocean become "white plates" (green / brown / white / black); all others are "blue plates"
(green / brown / blue / black) where high mountains print brown. LAND_ONLY tiles (the Andes) are forced
leaves whose plate is only the land: their seam on the ocean side follows the coast COAST_OFFSET inland
and the ocean goes to the neighbouring blue plates.

plate_raster() turns the tiles into a label raster: small country pieces cut off by a graticule seam are
moved to the plate holding the rest of the country when that makes the seam follow the (simple) border;
acute plate corners and thin necks are opened with a CORNER_R disc and the cut-off tip goes to the
neighbouring plate (a rounded corner instead of a sliver); finally every plate is one connected piece.

choose_anchors() picks the plates that get M5 heat-set inserts (0..2 each): every other plate must share
enough seam with anchored plates (it hangs on them via the welds).
"""
import numpy as np
import shapely
from scipy import ndimage

DLON, DLAT = 5.0, 2.5       # graticule step for seams (deg)
MAX_PIECE = 235.0           # plate bbox edge (or rotated rectangle edge) on the P2S bed (256) in the plan
BED_MAX = 245.0             # hard limit for the final plates (re-routed seams may grow a plate up to this)
MIN_WIDTH = 40.0            # no plate narrower than this (mm)
PLATE_COST = 250.0          # mm of seam one extra plate is worth (big plates preferred)
W_LAND, W_RELIEF = 0.5, 1.5  # seam cost factors: through land, through steep relief
ACUTE_COST = 80.0
SLIM_WIDTH, SLIM_COST = 120.0, 3.0   # plates narrower than SLIM_WIDTH cost SLIM_COST per mm below it
CORNER_MIN = 50.0           # tile corners sharper than this cost ACUTE_COST in the plan
CORNER_R = 5.0              # opening radius (mm): tips of corners < ~60 deg and necks < 2 R move to the neighbour
CORNER_AREA = (0.4, 40.0)   # ... only cut-offs between these multiples of R^2 (90 deg corners lose 0.21 R^2)
WHITE_COST = 1.0            # per mm^2 of high mountain printed brown
WHITE_MIN = 20.0            # mm^2: a tile without ocean but with less white is just a blue-less plate
LAND_ONLY = [(-85.0, -60.0, -35.0, -5.0)]   # Andes: land of this tile = white plate, ocean to the neighbours
COAST_OFFSET = 0.0          # mm: coast seam of a land-only plate runs this far inland (0: on the coastline)
COAST_SMOOTH = 0.0          # land-only plates: smooth the coast seam over +-this (mm), always inland (0: off)
ROUTE_MIN = 5.0             # mm of seam over land before a seam is re-routed (borders / invisible)
ROUTE_CORRIDOR = (70.0, 50.0, 35.0, 22.0, 12.0)   # mm: the re-routed seam stays this close to the graticule
#                                                   seam (tries, widest first: detours of several cm to a border)
ROUTE_COST = {"border": 0.08, "coast": 0.6, "land": 1.0, "brown": 1.5, "band": 2.0, "steep": 1.0,
              "water": 6.0, "ocean": 3.0, "seam_ocean": 0.3, "high": 30.0}    # per mm, see _route_cost
ROUTE_HIGH = 3500.0         # m: seams keep off the white mountains (and their foot) even along borders
ROUTE_LOW, ROUTE_STEEP = 300.0, 300.0   # m: lowland top (green band), elevation range in 3x3 cells = steep
ROUTE_DEV = 0.004           # per mm of seam and mm away from the graticule seam
SPECK = 20.0               # mm^2: enclosed ocean specks (gaps between country polygons) become land
CLAIM_MAX = 2500.0          # mm^2: a country piece up to this size may move to its country's main plate
CLAIM_GAIN = 1.3            # ... if the border seam is at most this much longer than the graticule seam
ANCHOR_N = (7, 12)          # heat-set inserts for the whole map
ANCHOR_SEAM = 120.0         # mm of seam an unanchored plate shares with anchored ones (or half its seams)
ANCHOR_TWO = 30000.0        # mm^2: anchored plates from this size get two inserts (while within ANCHOR_N)
ANCHOR_EDGE = 15.0          # mm from the plate edge (links, weld groove)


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


def fit_on_bed(pts, limit=MAX_PIECE):
    """(fits, rotation in deg that makes it fit, (w, h)) for a point set in mm: axis-aligned first."""
    w, h = np.ptp(pts[:, 0]), np.ptp(pts[:, 1])
    if max(w, h) <= limit:
        return True, 0.0, (w, h)
    hull = shapely.MultiPoint(pts).convex_hull
    rr = np.asarray(shapely.minimum_rotated_rectangle(hull).exterior.coords)
    e = rr[1] - rr[0]
    ang = np.degrees(np.arctan2(e[1], e[0]))
    s = sorted([np.hypot(*(rr[1] - rr[0])), np.hypot(*(rr[2] - rr[1]))])
    return s[1] <= limit, -ang, (s[0], s[1])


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
        gx, gy = g.proj(*[a.ravel() for a in np.meshgrid(lons, lats, indexing="ij")])
        node = np.column_stack([gx, gy]).reshape(ni, nj, 2)       # graticule nodes (meridians between
        for c0 in range(0, len(keys), 20000):                      # nodes are almost straight); in chunks:
            ck = keys[c0:c0 + 20000]                               # millions of GEOS hulls at once took ~13 GB
            kk = np.array(ck)
            n = kk[:, 3] - kk[:, 2] + 1
            idx = np.repeat(np.arange(len(kk)), n)
            jj = np.concatenate([np.arange(a, b + 1) for a, b in kk[:, 2:]])
            coords = np.vstack([node[kk[idx, 0], jj], node[kk[idx, 1], jj]])
            order = np.argsort(np.r_[idx, idx], kind="stable")
            hull = shapely.convex_hull(shapely.multipoints(coords[order], indices=np.r_[idx, idx][order]))
            rr = shapely.get_coordinates(shapely.minimum_rotated_rectangle(hull)).reshape(len(ck), 5, 2)
            del hull
            s1 = np.hypot(*(rr[:, 1] - rr[:, 0]).T)
            s2 = np.hypot(*(rr[:, 2] - rr[:, 1]).T)
            good = (np.maximum(s1, s2) <= MAX_PIECE) & (np.minimum(s1, s2) >= MIN_WIDTH)
            out.update({k: float(w_) for k, o, w_ in zip(ck, good, np.minimum(s1, s2)) if o})
    return out


# --- label raster --------------------------------------------------------------------
def _fill(lab, target, source):
    """Cells in `target` get the label of the nearest `source` cell (in place)."""
    if target.any() and source.any():
        _, (ir, ic) = ndimage.distance_transform_edt(~source, return_indices=True)
        lab[target] = lab[ir[target], ic[target]]


def _largest(mask):
    lab, n = ndimage.label(mask)
    if n <= 1:
        return mask
    return lab == np.argmax(ndimage.sum(mask, lab, np.arange(1, n + 1))) + 1


def _edges(a, b):
    """Number of 4-neighbour cell pairs with one cell in a and the other in b."""
    return int((a[:, :-1] & b[:, 1:]).sum() + (b[:, :-1] & a[:, 1:]).sum()
               + (a[:-1, :] & b[1:, :]).sum() + (b[:-1, :] & a[1:, :]).sum())


def _corners(g, mask, r0=0, c0=0):
    """Cell corner points (mm) of the boundary cells of a mask (sub-raster at r0, c0)."""
    edge = mask & ~ndimage.binary_erosion(mask)
    r, c = np.nonzero(edge)
    r, c = r + r0, c + c0
    pts = [(g.X0 + (c + dc) * g.CELL, g.Y0 - (r + dr) * g.CELL) for dr in (0, 1) for dc in (0, 1)]
    return np.column_stack([np.concatenate([p[0] for p in pts]), np.concatenate([p[1] for p in pts])])


def _hull(pts):
    return np.asarray(shapely.MultiPoint(pts).convex_hull.exterior.coords)


def plate_raster(g, tiles, lon, lat, country, inside, elev=None, water=None, log=print):
    """Tiles -> (tile raster, plate raster); 0 outside the map, plates 1..n in tile order.
    With elev (m per cell) the seams over land are re-routed onto country borders or through lowland."""
    land = country > 0
    tile = np.zeros(country.shape, np.int32)
    for k, t in enumerate(tiles, 1):
        lo0, lo1, la0, la1 = t["ll"]
        m = inside & (lon >= lo0) & ((lon < lo1) | (lo1 >= 180)) & (lat >= la0) & ((lat < la1) | (la1 >= 90))
        tile[m] = k
    _fill(tile, inside & (tile == 0), tile > 0)
    plate = tile.copy()
    for k, t in enumerate(tiles, 1):
        if t["land_only"]:
            # ocean (and a COAST_OFFSET strip, islands) goes to the tile beyond the nearer meridian
            lo0, lo1 = t["ll"][:2]
            m = plate == k
            keep = _smooth_west(g, _largest(m & (ndimage.distance_transform_edt(land) * g.CELL > COAST_OFFSET)))
            rest = m & ~keep
            lo2 = np.where(lon[rest] < (lo0 + lo1) / 2, lo0 - 1e-3, lo1 + 1e-3)
            la2 = lat[rest]
            new = np.zeros(len(lo2), np.int32)
            for j, u in enumerate(tiles, 1):
                a0, a1, b0, b1 = u["ll"]
                new[(lo2 >= a0) & (lo2 < a1) & (la2 >= b0) & ((la2 < b1) | (b1 >= 90)) & (j != k)] = j
            plate[rest] = new
            _fill(plate, inside & (plate == 0), (plate > 0) & (plate != k))
    no_ocean = {k for k, t in enumerate(tiles, 1) if t["white"]}
    hulls = {k: _hull(_corners(g, plate == k)) for k in range(1, len(tiles) + 1)}
    n = _claims(g, plate, country, land, tiles, hulls)
    log(f"plates: {n} country pieces moved to their country's plate (seam on the border)")
    if elev is not None:
        n, tried = reroute_seams(g, plate, country, inside, elev, water, no_ocean, hulls, log=log)
        log(f"plates: {n} of {tried} land seams re-routed (country borders, else invisible through lowland)")
    n, kept = _open_corners(g, plate, land, no_ocean, hulls)
    log(f"plates: {n} acute corners / necks opened (R {CORNER_R} mm), {kept} tips kept (no neighbour fits)")
    _one_piece(g, plate, inside, land, no_ocean)
    return tile, plate


def _smooth_west(g, keep):
    """Land-only plate: its west edge (the coast + COAST_OFFSET) as a smooth line that never leaves the land:
    per row the west edge column, running max over +-COAST_SMOOTH, then two box means of half that width
    (every averaged value still covers the row itself, so the line stays inland of the coast)."""
    if COAST_SMOOTH <= 0:
        return keep
    sl = ndimage.find_objects(keep.astype(np.int8))[0]
    ks = keep[sl]
    rows = np.flatnonzero(ks.any(1))
    west = np.argmax(ks[rows], axis=1).astype(float)
    w = max(1, int(round(COAST_SMOOTH / g.CELL)))
    s = ndimage.maximum_filter1d(west, 2 * w + 1, mode="nearest")
    for _ in range(2):
        s = ndimage.uniform_filter1d(s, w + 1, mode="nearest")
    out = np.zeros_like(keep)
    cols = np.arange(ks.shape[1])
    sub = np.zeros_like(ks)
    sub[rows] = ks[rows] & (cols[None, :] >= np.ceil(s - 1e-6)[:, None])
    out[sl] = sub
    return _largest(out)


def _route_cost(g, plate, country, elev, water):
    """Cost per mm for a seam through each cell: cheap on country borders (seam = border line) and on the
    original seam over the ocean (graticule stays), dearer as an invisible seam through green lowland,
    dearer still through brown relief, colour-band edges, steep slopes and lakes / rivers."""
    land = country > 0
    border = np.zeros(land.shape, bool)
    for sa, sb in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        m = land[sa] & land[sb] & (country[sa] != country[sb])
        border[sa] |= m
        border[sb] |= m
    brown = elev > ROUTE_LOW
    band = ndimage.maximum_filter(brown, 3) != ndimage.minimum_filter(brown, 3)
    steep = (ndimage.maximum_filter(elev, 3) - ndimage.minimum_filter(elev, 3)) > ROUTE_STEEP
    rc = ROUTE_COST
    cost = rc["land"] + rc["brown"] * brown + rc["band"] * band + rc["steep"] * steep
    cost = np.where(border, rc["border"], cost)
    coast = land & ndimage.binary_dilation(~land)
    cost = np.where(coast & ~border, np.minimum(cost, rc["coast"]), cost)
    cost = cost + rc["high"] * ndimage.maximum_filter(elev > ROUTE_HIGH, 5)
    if water is not None:
        cost = cost + rc["water"] * water
    seam0 = np.zeros(land.shape, bool)
    for sa, sb in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        m = (plate[sa] != plate[sb]) & (plate[sa] > 0) & (plate[sb] > 0)
        seam0[sa] |= m
        seam0[sb] |= m
    cost = np.where(land, cost, np.where(seam0, rc["seam_ocean"], rc["ocean"]))
    return cost.astype(np.float32)


def _path(cost, corr, s, t):
    """Cheapest 8-connected cell path s -> t inside corr (Dijkstra), as (rows, cols) or None."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    idx = -np.ones(corr.shape, np.int64)
    n = int(corr.sum())
    idx[corr] = np.arange(n)
    rows, cols, w = [], [], []
    R, C = corr.shape
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        a = np.s_[0:R - dr, max(0, -dc):C - max(0, dc)]
        b = np.s_[dr:R, max(0, dc):C - max(0, -dc)]
        m = corr[a] & corr[b]
        rows.append(idx[a][m])
        cols.append(idx[b][m])
        w.append((cost[a][m] + cost[b][m]) / 2 * np.hypot(dr, dc))
    G = coo_matrix((np.concatenate(w), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsr()
    _, pred = dijkstra(G, directed=False, indices=int(idx[s]), return_predecessors=True)
    node, out = int(idx[t]), []
    while node >= 0:
        out.append(node)
        if node == idx[s]:
            break
        node = pred[node]
    if out[-1] != idx[s]:
        return None
    rr, cc = np.nonzero(corr)
    out = np.array(out)
    return rr[out], cc[out]


def _split(ps, corr, path, a, b, country_s):
    """New labels of the corridor after the barrier path: 4-connected pieces on each side go to the plate
    whose outside part they touch; path cells join the side with the same country (seam = border)."""
    barrier = np.zeros(ps.shape, bool)
    barrier[path] = True
    free = corr & ~barrier
    lab, n = ndimage.label(free)
    side = np.zeros(n + 1, np.int32)
    ta = np.unique(lab[ndimage.binary_dilation((ps == a) & ~corr) & free])
    tb = np.unique(lab[ndimage.binary_dilation((ps == b) & ~corr) & free])
    if np.intersect1d(ta[ta > 0], tb[tb > 0]).size:
        return None
    side[ta] = a
    side[tb] = b
    for i in np.flatnonzero(side[1:] == 0) + 1:
        side[i] = a if ((lab == i) & (ps == a)).sum() >= ((lab == i) & (ps == b)).sum() else b
    new = ps.copy()
    new[free] = side[lab[free]]
    todo = list(zip(*path))
    for _ in range(8):
        rest = []
        for r, c in todo:
            votes = {}
            for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0)):
                r2, c2 = r + dr, c + dc
                if 0 <= r2 < ps.shape[0] and 0 <= c2 < ps.shape[1] and not barrier[r2, c2] \
                        and new[r2, c2] in (a, b):
                    v = 1 + 10 * (country_s[r2, c2] == country_s[r, c])
                    votes[new[r2, c2]] = votes.get(new[r2, c2], 0) + v
            if votes:
                new[r, c] = max(votes, key=votes.get)
                barrier[r, c] = False
            else:
                rest.append((r, c))
        todo = rest
        if not todo:
            break
    return new


def reroute_seams(g, plate, country, inside, elev, water, no_ocean, hulls, high_elev=4000.0, log=None):
    """Land seams off the graticule: every stretch of seam between two plates that runs over land is
    re-routed (cheapest path inside a corridor around it, see _route_cost) between its two end points,
    so it follows country borders where they are near and otherwise runs invisibly through lowland.
    Accepted only if both plates still fit the bed, stay one piece, keep their neck, white plates take
    no ocean and lose no high mountains. Returns (re-routed, tried)."""
    land = country > 0
    cost = _route_cost(g, plate, country, elev, water)
    pairs = set()
    for sa, sb in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        m = (plate[sa] != plate[sb]) & (plate[sa] > 0) & (plate[sb] > 0) & (land[sa] | land[sb])
        pairs |= {(min(x, y), max(x, y)) for x, y in zip(plate[sa][m].tolist(), plate[sb][m].tolist())}
    done = tried = 0
    eight = np.ones((3, 3), bool)
    for a, b in sorted(pairs):
        sl = ndimage.find_objects(((plate == a) | (plate == b)).astype(np.int8))[0]
        sl = tuple(slice(max(s.start - 2, 0), s.stop + 2) for s in sl)
        ps, ls, cs = plate[sl].copy(), land[sl], country[sl]
        ab = (ps == a) | (ps == b)
        band = ((ps == a) & ndimage.binary_dilation(ps == b)) | ((ps == b) & ndimage.binary_dilation(ps == a))
        lab, n = ndimage.label(band, eight)
        for i in range(1, n + 1):
            comp = lab == i
            if (comp & ls).sum() * g.CELL / 2 < ROUTE_MIN:
                continue
            ends = comp & ndimage.binary_dilation(~ab, eight)
            el, ne = ndimage.label(ends, eight)
            if ne != 2:
                continue
            tried += 1
            s = tuple(np.argwhere(el == 1)[0])
            t = tuple(np.argwhere(el == 2)[0])
            dist = ndimage.distance_transform_edt(~comp) * g.CELL
            before = {k: neck_width(ps == k, g.CELL)[0] for k in (a, b)}
            why = []
            for D in ROUTE_CORRIDOR:
                best = None
                for side, corr in (("", ab & (dist <= D)), (f" in P{a}", (comp | (ps == a)) & (dist <= D)),
                                   (f" in P{b}", (comp | (ps == b)) & (dist <= D))):
                    path = _path(cost[sl] + ROUTE_DEV * dist, corr, s, t)
                    new = None if path is None else _split(ps, corr, path, a, b, cs)
                    bad = "no path / split" if new is None else \
                        _route_ok(g, new, ps, a, b, ls, elev[sl] > high_elev, no_ocean, before, sl)
                    if bad:
                        why.append(f"{D:.0f}{side}: {bad}")
                        continue
                    on_b = float((cost[sl][path] <= ROUTE_COST["border"] + 1e-6).mean())
                    if best is None or on_b > best[0] + 0.02:
                        best = (on_b, new, f"{D:.0f}{side}: ok, {on_b * 100:.0f} % on borders")
                if best is None:
                    continue
                ps = best[1]
                plate[sl] = ps
                for k in (a, b):
                    hulls[k] = _hull(_corners(g, ps == k, sl[0].start, sl[1].start))
                done += 1
                why.append(best[2])
                break
            if log is not None:
                log(f"  seam P{a}/P{b} ({(comp & ls).sum() * g.CELL / 2:.0f} mm land): {'; '.join(why)}")
    return done, tried


def _main_share(m):
    lab, n = ndimage.label(m)
    return 1.0 if n <= 1 else float(ndimage.sum(m, lab, np.arange(1, n + 1)).max() / m.sum())


def _route_ok(g, new, old, a, b, land_s, high_s, no_ocean, before, sl):
    """'' if the re-routed pair is fine, else the reason."""
    for k in (a, b):
        m = new == k
        if not m.any():
            return f"P{k} empty"
        if _main_share(m) < min(0.995, _main_share(old == k)):
            return f"P{k} in pieces"
        fits, _, wh, _ = plate_fit(g, m, sl[0].start, sl[1].start)
        if not fits:
            return f"P{k} {wh[0]:.0f}x{wh[1]:.0f} too big"
        if k in no_ocean and (m & ~land_s).any():
            return f"white P{k} takes ocean"
        if k in no_ocean and ((old == k) & ~m & high_s).sum() * g.CELL ** 2 > 2.0:
            return f"white P{k} loses high mountains"
        if neck_width(m, g.CELL)[0] < min(MIN_WIDTH, before[k]) - 1.0:
            return f"P{k} neck {neck_width(m, g.CELL)[0]:.0f} mm"
    return ""


def _receiver(g, ps, part, k, land_s, no_ocean, hulls, r0, c0):
    """Neighbour plate that takes `part` (cells of plate k, sub-raster at r0, c0): most shared edge, must
    still fit the bed, white plates take no ocean. Updates its hull. None if there is none."""
    ring = ndimage.binary_dilation(part) & ~part & (ps > 0) & (ps != k)
    if not ring.any():
        return None
    nb, cnt = np.unique(ps[ring], return_counts=True)
    wet = (part & ~land_s).any()
    pts = _corners(g, part, r0, c0)
    for j in nb[np.argsort(-cnt)]:
        if wet and j in no_ocean:
            continue
        if hulls is not None:
            hp = np.vstack([hulls[j], pts])
            if not fit_on_bed(hp)[0]:
                continue
            hulls[j] = _hull(hp)
        return int(j)
    return None


def _claims(g, plate, country, land, tiles, hulls):
    a = g.CELL ** 2
    moved = 0
    pairs = np.unique(np.column_stack([country[land], plate[land]]), axis=0)
    multi = [c for c in np.unique(pairs[:, 0]) if (pairs[:, 0] == c).sum() > 1]
    for cid in multi:
        cm = country == cid
        sl = ndimage.find_objects(cm.astype(np.int8))[0]
        sl = tuple(slice(max(s.start - 2, 0), s.stop + 2) for s in sl)
        cms, ps = cm[sl], plate[sl]
        ids, cnt = np.unique(ps[cms], return_counts=True)
        main = ids[np.argmax(cnt)]
        if tiles[main - 1]["land_only"]:
            continue
        for p in ids:
            if p == main or tiles[p - 1]["land_only"]:
                continue
            lab, nc = ndimage.label(cms & (ps == p))
            for i in range(1, nc + 1):
                piece = lab == i
                if piece.sum() * a > CLAIM_MAX:
                    continue
                old = _edges(piece, ps == main)
                new = _edges(piece, (ps == p) & ~piece)
                if old == 0 or new > CLAIM_GAIN * old:
                    continue
                pts = np.vstack([hulls[main], _corners(g, piece, sl[0].start, sl[1].start)])
                if not fit_on_bed(pts)[0]:
                    continue
                ps[piece] = main
                hulls[main] = _hull(pts)
                moved += 1
    return moved


def _open_corners(g, plate, land, no_ocean, hulls):
    r = CORNER_R / g.CELL
    lo, hi = CORNER_AREA[0] * CORNER_R ** 2, CORNER_AREA[1] * CORNER_R ** 2
    moved = kept = 0
    for k in np.unique(plate[plate > 0]):
        sl = ndimage.find_objects((plate == k).astype(np.int8))[0]
        sl = tuple(slice(max(s.start - 3, 0), s.stop + 3) for s in sl)
        ps = plate[sl]
        m = ps == k
        core = ndimage.distance_transform_edt(m) > r
        cut = m & ~(ndimage.distance_transform_edt(~core) <= r)
        lab, nc = ndimage.label(cut)
        for i in range(1, nc + 1):
            tip = lab == i
            area = tip.sum() * g.CELL ** 2
            if not lo <= area <= hi:
                continue
            tip = _chord(m, tip)
            j = _receiver(g, ps, tip, k, land[sl], no_ocean, hulls, sl[0].start, sl[1].start)
            if j is None:
                kept += 1 if (ndimage.binary_dilation(tip) & (ps > 0) & (ps != k)).any() else 0
                continue
            ps[tip] = j
            moved += 1
    return moved, kept


def _chord(m, tip):
    """A corner tip (the part of mask m outside its R-opening, touching the rest on one side) as a straight
    cut instead of the arc: everything nearer the apex than the arc's middle, measured along the bisector.
    Necks (rest on two sides) stay as they are."""
    rest = m & ~tip
    contact = ndimage.binary_dilation(tip) & rest
    if ndimage.label(contact, np.ones((3, 3)))[1] != 1:
        return tip
    d, (ir, ic) = ndimage.distance_transform_edt(~contact, return_indices=True)
    d = np.where(tip, d, -1)
    ar, ac = np.unravel_index(np.argmax(d), d.shape)
    u = np.array([ir[ar, ac] - ar, ic[ar, ac] - ac], float)
    depth = np.hypot(*u)
    if depth < 1:
        return tip
    u /= depth
    gr, gc = np.indices(m.shape)
    cut = m & ((gr - ar) * u[0] + (gc - ac) * u[1] < depth - 0.5)
    lab = ndimage.label(cut)[0]
    return lab == lab[ar, ac]


def _one_piece(g, plate, inside, land, no_ocean):
    """Every plate one 4-connected piece: stray parts go to the neighbour they share most edge with."""
    for _ in range(4):
        changed = False
        for k in np.unique(plate[plate > 0]):
            sl = ndimage.find_objects((plate == k).astype(np.int8))[0]
            sl = tuple(slice(max(s.start - 1, 0), s.stop + 1) for s in sl)
            ps = plate[sl]
            lab, nc = ndimage.label(ps == k)
            if nc <= 1:
                continue
            big = np.argmax(ndimage.sum(ps == k, lab, np.arange(1, nc + 1))) + 1
            for i in range(1, nc + 1):
                if i == big:
                    continue
                part = lab == i
                j = _receiver(g, ps, part, k, land[sl], no_ocean, None, 0, 0)
                if j is not None:
                    ps[part] = j
                    changed = True
        _fill(plate, inside & (plate == 0), plate > 0)
        if not changed:
            return


def plate_fit(g, mask, r0=0, c0=0, limit=BED_MAX):
    """fit_on_bed for a plate mask: (fits, rotation deg, (w, h)) and the rotation centre (mm)."""
    pts = _corners(g, mask, r0, c0)
    fits, rot, wh = fit_on_bed(pts, limit)
    t = np.radians(rot)
    rp = pts @ np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])
    cen = (rp.min(0) + rp.max(0)) / 2
    return fits, rot, wh, cen


def bed_transform(rot, cen, bed=256.0):
    """2x3 matrix global mm -> bed mm: rotate by `rot`, rotated bbox centre to the bed centre."""
    t = np.radians(rot)
    rm = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
    return np.column_stack([rm, np.array([bed / 2, bed / 2]) - cen])


def neck_width(mask, cell):
    """Narrowest neck (mm): 2 r at the smallest r where the erosion by r splits into two parts of
    >= 4 mm^2; for plates that never split, the inscribed circle diameter. Returns (neck, inscribed)."""
    d = ndimage.distance_transform_edt(np.pad(mask, 1)) * cell
    top = d.max()
    for r in np.arange(1.0, top, 1.0):
        lab, n = ndimage.label(d > r)
        if n > 1 and (ndimage.sum(np.ones_like(lab), lab, np.arange(1, n + 1)) * cell ** 2 >= 4.0).sum() > 1:
            return 2 * r, 2 * top
    return 2 * top, 2 * top


def seam_edges(plate, tile, country, land):
    """{(a, b): {type: edges}} for every plate pair: 'border' (both land, different country: drawn as the
    border line), 'invisible' (land, same country: no black line, welded from the back), 'coast' (land /
    ocean: invisible too), 'graticule' (ocean, between plan tiles), 'corner' (ocean, rest)."""
    out = {}
    for sa, sb in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        pa, pb = plate[sa], plate[sb]
        m = (pa != pb) & (pa > 0) & (pb > 0)
        ca, cb, la, lb = country[sa][m], country[sb][m], land[sa][m], land[sb][m]
        typ = np.where(la & lb, np.where(ca != cb, 0, 2), np.where(la | lb, 4,
                       np.where(tile[sa][m] != tile[sb][m], 1, 3)))
        key = np.minimum(pa[m], pb[m]).astype(np.int64) * 100000 + np.maximum(pa[m], pb[m]) * 10 + typ
        for kk, n in zip(*np.unique(key, return_counts=True)):
            pair = (int(kk // 100000), int(kk // 10 % 10000))
            out.setdefault(pair, {})[("border", "graticule", "invisible", "corner", "coast")[kk % 10]] = int(n)
    return out


def choose_anchors(g, plate, seams, allowed):
    """seams: {(a, b): length mm}; allowed: cells where an insert may sit. Returns {plate: [(x, y)]}."""
    ids = [int(k) for k in np.unique(plate[plate > 0])]
    area = dict(zip(ids, ndimage.sum(plate > 0, plate, ids) * g.CELL ** 2))
    total = {k: sum(v for p, v in seams.items() if k in p) for k in ids}
    can = {k for k in ids if (allowed & (plate == k)).any()}

    def held(k, A):
        return sum(v for (a, b), v in seams.items() if (a == k and b in A) or (b == k and a in A))

    def ok(k, A):
        return k in A or held(k, A) >= min(ANCHOR_SEAM, 0.5 * total[k])
    A = set()
    while not all(ok(k, A) for k in ids):
        free = [k for k in can if k not in A]
        if not free:
            break
        A.add(max(free, key=lambda k: (sum(1 for j in ids if not ok(j, A) and ok(j, A | {k})), area[k])))
    count = {k: 1 for k in A}
    for k in sorted(A, key=lambda k: -area[k]):
        if area[k] >= ANCHOR_TWO and sum(count.values()) < ANCHOR_N[1] - 2:
            count[k] = 2
    for k in sorted(A, key=lambda k: -area[k]):
        if sum(count.values()) >= ANCHOR_N[0]:
            break
        count[k] = 2
    pos = {}
    for k, n in count.items():
        sl = ndimage.find_objects((plate == k).astype(np.int8))[0]
        m = plate[sl] == k
        ok_ = allowed[sl] & m
        r, c = np.nonzero(m)
        cen = np.array([r.mean(), c.mean()])
        if n == 1:
            parts = [(ok_, cen)]
        else:
            rc = np.column_stack([r, c]) - cen
            ax = np.linalg.eigh(np.cov(rc.T))[1][:, -1]
            rr, cc = np.mgrid[:m.shape[0], :m.shape[1]]
            side = ((rr - cen[0]) * ax[0] + (cc - cen[1]) * ax[1]) > 0
            parts = []
            for s in (side, ~side):
                hr, hc = np.nonzero(m & s)
                parts.append((ok_ & s, np.array([hr.mean(), hc.mean()])))
        pos[k] = []
        for msk, ce in parts:
            ar, ac = np.nonzero(msk)
            if not len(ar):
                continue
            i = np.argmin(np.hypot(ar - ce[0], ac - ce[1]))
            pos[k].append((g.X0 + (ac[i] + sl[1].start + 0.5) * g.CELL, g.Y0 - (ar[i] + sl[0].start + 0.5) * g.CELL))
    return pos, area, A
