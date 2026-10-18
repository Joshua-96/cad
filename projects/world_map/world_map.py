"""Multicolour relief world map, McBryde-Thomas flat-polar quartic, printed in two jobs.

Land pieces (job 1): 3 height bands as layer ranges (AMS 1-3). Countries that do not fit the bed are
cut along admin-1 borders (states / oblasts); every seam between pieces sits inside a black line.
Underside: pockets for printed connector links with two square alignment pins across every seam.

Top inlay (AMS 4, only the upper 0.6 mm, so the base below Z_SPLIT prints in one colour with 0.2 mm
layers): country borders and cut lines, lake outlines and country names (German, or ISO code if the
name does not fit) in a single-stroke font, one extrusion line wide, as vector modifiers. Lakes are
flat, recessed areas at lake level to paint blue; big rivers are grooves. Flat faces and gentle relief
are decimated (VTK) so the 0.25 mm raster stays printable.

Ocean plates (job 2): flat blue plates in the projection outline, cut along the 30 deg graticule;
graticule and outline as black top inlay (only the last layers change colour).

Outputs in exports/: pieces.npz (meshes, modifiers, preview face flags), bands.json.
"""
import json
import os

import numpy as np
import shapely
import vtk
from HersheyFonts import HersheyFonts
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.io import netcdf_file
from shapely.affinity import translate
from shapely.geometry import MultiLineString
from vtk.util.numpy_support import numpy_to_vtk, numpy_to_vtkIdTypeArray, vtk_to_numpy

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(HERE, "exports")

# --- parameters (mm) -------------------------------------------------------
WIDTH = 1200.0          # map width (equator, 180W..180E)
CELL = 0.25             # raster resolution
DEM = "etopo_3min.nc"   # ETOPO1, every 3rd sample (0.05 deg ~ 0.17 mm at the equator)
LAT_MIN = -60.0         # cut off Antarctica
BASE = 3.0              # land thickness at sea level (offset for stiffness), relief on top is linear
RELIEF = 12.0           # extra height at 8800 m
E_MAX = 8800.0
FIRST_LAYER = 0.2
COARSE_LAYER = 0.2      # flat base up to Z_SPLIT: thick layers (fast, single colour)
Z_SPLIT = 2.2           # = FIRST_LAYER + 10 * COARSE_LAYER, below every top surface minus inlay
LAYER = 0.08            # relief above Z_SPLIT
BAND_ELEV = [300.0, 3500.0]   # m: lowland | hills+mountains | high mountains
BORDER_W = 1.0          # black border line width
BORDER_CELLS = max(1, round(BORDER_W / 2 / CELL))   # cells on each side of a border
GAP_CELLS = max(1, round(0.5 / CELL))               # 0.5 mm: lake outline, river width, label clearance
FLAT_ERR = 0.002        # mesh simplification: max deviation on flat faces (bottoms, ocean)
TERRAIN_ERR = 0.02      # ... on the relief (well below one 0.08 mm layer)
MAX_PIECE = 235.0       # max piece bbox edge (P2S bed 256)
MIN_ISLAND = 4.0        # mm^2, drop specks smaller than this
MERGE_AREA = 60.0 ** 2  # land pieces smaller than this (mm^2) get merged into a neighbour if it fits

OCEAN_T = 1.6           # ocean plate thickness
LINE_DEPTH = 0.4        # black graticule inlay depth on ocean plates
GRATICULE = 30.0        # deg

# water and lettering
LAKE_RECESS = 0.4       # lake surface below its shore level (flat, to paint)
LAKE_MIN_AREA = 3.0     # mm^2
RIVER_DEPTH = 0.5       # groove depth
RIVER_MAX_RANK = 4      # Natural Earth scalerank <= this
INLAY_DEPTH = 0.6       # black names / lake outlines: top 0.6 mm only
STROKE = 0.45           # lettering: single-stroke font, one extrusion line wide
CONDENSE = 0.78         # horizontal scale of the (wide) Hershey letters
NAME_CAPS = (7.0, 6.0, 5.0, 4.0, 3.5, 3.0)   # cap heights (mm), largest that fits wins
CODE_CAPS = (5.0, 4.0, 3.5, 3.0)             # ISO alpha-3, then alpha-2 (codes may cross river grooves)
CODE2_CAPS = (4.0, 3.5, 3.0, 2.5)
STEEP = 0.5             # mm height range in a ~1.5 mm window counts as steep (text would break up)
STEEP_WIN = int(round(1.5 / CELL)) | 1
STEEP_COST = 0.5        # mm of extra distance per % steep cells under a label

# connector link across seams (underside): pocket 17 x 6.5, square pin holes 3.5 x 3.5 at 3.0..6.5 mm
# from the seam (world_map_link.py)
LEVEL_Z = [0.0, 1.1, 2.3]     # bottom of: solid, link pocket, pin hole
POCKET_HALF_L = round(8.5 / CELL)       # cells each side of the seam edge
POCKET_ROWS = round(6.5 / CELL)         # rows across the seam
HOLE = (round(3.0 / CELL), round(6.5 / CELL))   # hole spans cells e+HOLE[0] .. e+HOLE[1]-1 (and mirrored)
HOLE_ROWS = round(3.5 / CELL)
LINK_SPACING = 70.0     # min distance between links on the same seam
LINKS_PER_MM = 1 / 90.0

# --- McBryde-Thomas flat-polar quartic (PROJ mbtfpq) -------------------------
C = 1.70710678118654752440
RC = 0.58578643762690495119
FYC, RYC = 1.87475828462269495505, 0.53340209679417701685
FXC, RXC = 0.31245971410378249250, 3.20041258076506210122


def mbt_forward(lon, lat):
    lam, phi = np.radians(lon), np.radians(lat)
    c = C * np.sin(phi)
    th = np.array(phi, dtype=float)
    for _ in range(30):
        d = (np.sin(0.5 * th) + np.sin(th) - c) / (0.5 * np.cos(0.5 * th) + np.cos(th))
        th -= d
    return FXC * lam * (1 + 2 * np.cos(th) / np.cos(0.5 * th)), FYC * np.sin(0.5 * th)


def mbt_inverse(x, y):
    t = np.clip(y * RYC, -1, 1)
    th = 2 * np.arcsin(t)
    lam = RXC * x / (1 + 2 * np.cos(th) / np.cos(0.5 * th))
    phi = np.arcsin(np.clip((np.sin(0.5 * th) + np.sin(th)) * RC, -1, 1))
    return np.degrees(lam), np.degrees(phi)


def elev_to_z(e):
    return BASE + RELIEF * np.clip(e, 0, None) / E_MAX


def snap_layer(z):
    """Nearest layer boundary: 0.2 mm layers up to Z_SPLIT, LAYER above."""
    if z <= Z_SPLIT:
        return round(FIRST_LAYER + round((z - FIRST_LAYER) / COARSE_LAYER) * COARSE_LAYER, 3)
    return round(Z_SPLIT + round((z - Z_SPLIT) / LAYER) * LAYER, 3)


# --- raster grid -------------------------------------------------------------
SCALE = WIDTH / (2 * FXC * np.pi * 3)          # mm per projection unit
Y_TOP = FYC * np.sin(np.pi / 4) * SCALE
Y_BOT = mbt_forward(np.array([0.0]), np.array([LAT_MIN]))[1][0] * SCALE
NC = int(np.ceil(WIDTH / CELL))
NR = int(np.ceil((Y_TOP - Y_BOT) / CELL))
X0, Y0 = -WIDTH / 2, Y_TOP                      # NW corner of the raster (mm)


def to_px(xmm, ymm):
    return (xmm - X0) / CELL, (Y0 - ymm) / CELL


def outline_mm(n=400):
    """Exact map outline (closed polygon, mm): east meridian up, flat pole line, west meridian down, flat 60S."""
    lat = np.linspace(LAT_MIN, 90, n)
    xe, ye = mbt_forward(np.full(n, 180.0), lat)
    xw, yw = mbt_forward(np.full(n, -180.0), lat[::-1])
    return np.column_stack([np.r_[xe, xw], np.r_[ye, yw]]) * SCALE


def load_features(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as fh:
        return json.load(fh)["features"]


def polys_of(ft):
    geom = ft["geometry"]
    if geom is None:
        return []
    return geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]


def ring_area(ring):
    r = np.asarray(ring)
    return abs(np.dot(r[:-1, 0], r[1:, 1]) - np.dot(r[1:, 0], r[:-1, 1])) / 2


def rasterize(items):
    """items: [(id, feature)], drawn largest first so enclaves (Lesotho, ...) end up on top."""
    items = sorted(items, key=lambda it: -sum(ring_area(p[0]) for p in polys_of(it[1])))
    img = Image.new("I", (NC, NR), 0)
    draw = ImageDraw.Draw(img)
    for k, ft in items:
        for poly in polys_of(ft):
            for ring_i, ring in enumerate(poly):
                pts = _project_ring(np.asarray(ring, dtype=float))
                if len(pts) >= 3:
                    draw.polygon(pts, fill=0 if ring_i else k)
    return np.array(img, dtype=np.int32)


def _project_ring(ring, step=0.25):
    """Densify (meridian segments curve in this projection) and project to pixel coords."""
    seg = np.diff(ring, axis=0)
    n = np.maximum(1, np.ceil(np.abs(seg).max(axis=1) / step).astype(int))
    t = np.concatenate([np.arange(k) / k for k in n])
    idx = np.repeat(np.arange(len(seg)), n)
    pts = ring[idx] + seg[idx] * t[:, None]
    lat = np.clip(pts[:, 1], LAT_MIN - 1, 90)
    x, y = mbt_forward(pts[:, 0], lat)
    px, py = to_px(x * SCALE, y * SCALE)
    return list(zip(px.tolist(), py.tolist()))


def build_rasters():
    xs = X0 + (np.arange(NC) + 0.5) * CELL
    ys = Y0 - (np.arange(NR) + 0.5) * CELL
    gx, gy = np.meshgrid(xs, ys)
    lon, lat = mbt_inverse(gx / SCALE, gy / SCALE)
    inside = (np.abs(lon) <= 180) & (lat >= LAT_MIN)

    f = netcdf_file(os.path.join(DATA, DEM), "r", mmap=False)
    dem = f.variables["altitude"][:].astype(np.float32)
    dlat, dlon = f.variables["latitude"][:].copy(), f.variables["longitude"][:].copy()
    f.close()
    ri = (lat - dlat[0]) / (dlat[1] - dlat[0])
    ci = (np.clip(lon, -180, 180) - dlon[0]) / (dlon[1] - dlon[0])
    elev = ndimage.map_coordinates(dem, [ri, ci], order=1, mode="nearest")

    feats = load_features("ne_50m_admin_0_countries.geojson")
    country = rasterize(list(enumerate(feats, start=1)))
    country[~inside] = 0
    names = ["ocean"] + [ft["properties"]["NAME"] for ft in feats]
    a3 = [""] + [ft["properties"]["ADM0_A3"] for ft in feats]
    return country, elev, names, a3, inside, lon, lat, feats


def water_rasters(land):
    """Lake id raster (only on land, small lakes dropped) and river cells (grooves)."""
    lakes = rasterize(list(enumerate(load_features("ne_50m_lakes.geojson"), start=1)))
    lakes[~land] = 0
    lab, n = ndimage.label(lakes > 0)
    sizes = ndimage.sum(lakes > 0, lab, np.arange(1, n + 1)) * CELL * CELL
    lakes[~np.isin(lab, np.nonzero(sizes >= LAKE_MIN_AREA)[0] + 1)] = 0
    img = Image.new("1", (NC, NR), 0)
    draw = ImageDraw.Draw(img)
    for ft in load_features("ne_50m_rivers_lake_centerlines.geojson"):
        pr = ft["properties"]
        if pr["featurecla"] != "River" or pr["scalerank"] > RIVER_MAX_RANK or ft["geometry"] is None:
            continue
        g = ft["geometry"]
        for line in (g["coordinates"] if g["type"] == "MultiLineString" else [g["coordinates"]]):
            line = np.asarray(line, dtype=float)
            pts = _project_ring(np.vstack([line, line[-1:]]))    # keep the last vertex
            if len(pts) > 1:
                draw.line(pts, fill=1, width=GAP_CELLS, joint="curve")
    rivers = np.array(img, dtype=bool) & land & (lakes == 0)
    return lakes, rivers


def cell_heights(land, elev, lakes, rivers):
    """Per-cell z plus lowered cells: lakes flat at shore level - recess, rivers as groove."""
    z = np.where(land, elev_to_z(elev), 0.0)
    low = np.full(z.shape, np.inf)
    for lid in np.unique(lakes[lakes > 0]):
        m = lakes == lid
        shore = ndimage.binary_dilation(m, iterations=2) & ~m & land & (lakes == 0)
        lvl = float(np.median(z[shore])) if shore.any() else BASE
        z[m] = lvl
        low[m] = lvl - LAKE_RECESS
    low[rivers] = np.minimum(low[rivers], z[rivers] - RIVER_DEPTH)
    return z, low


# --- pieces ------------------------------------------------------------------
def bbox_fits(rows, cols):
    return ((cols.max() - cols.min() + 1) * CELL <= MAX_PIECE
            and (rows.max() - rows.min() + 1) * CELL <= MAX_PIECE)


def _adjacency(lab):
    adj = {}
    for a, b in ((lab[:, :-1], lab[:, 1:]), (lab[:-1, :], lab[1:, :])):
        m = (a != b) & (a > 0) & (b > 0)
        for i, j in set(zip(a[m].tolist(), b[m].tolist())):
            adj.setdefault(i, set()).add(j)
            adj.setdefault(j, set()).add(i)
    return adj


def merge_regions(lab, max_area=np.inf):
    """Greedy: merge the smallest region (< max_area) into the neighbour giving the smallest
    union bbox that still fits the bed. Works in place on a label raster (0 = background)."""
    while True:
        ids = np.unique(lab[lab > 0])
        objs = ndimage.find_objects(lab)
        bb = {i: objs[i - 1] for i in ids}
        area = dict(zip(ids, ndimage.sum(lab > 0, lab, ids)))
        adj = _adjacency(lab)
        merged = False
        for i in sorted(ids, key=lambda k: area[k]):
            if area[i] * CELL * CELL >= max_area:
                break
            best = None
            for j in adj.get(i, ()):
                s1, s2 = bb[i], bb[j]
                w = (max(s1[1].stop, s2[1].stop) - min(s1[1].start, s2[1].start)) * CELL
                h = (max(s1[0].stop, s2[0].stop) - min(s1[0].start, s2[0].start)) * CELL
                if w <= MAX_PIECE and h <= MAX_PIECE and (best is None or w * h < best[0]):
                    best = (w * h, j)
            if best:
                sl = tuple(slice(min(a.start, b.start), max(a.stop, b.stop)) for a, b in zip(bb[i], bb[best[1]]))
                sub = lab[sl]
                sub[sub == i] = best[1]
                merged = True
                break
        if not merged:
            return lab


def grid_split(mask, rows, cols):
    """Fallback for single regions larger than the bed: straight cuts (they get a black line too)."""
    out = np.zeros(len(rows), dtype=int)
    kx = int(np.ceil((cols.max() - cols.min() + 1) * CELL / MAX_PIECE))
    ky = int(np.ceil((rows.max() - rows.min() + 1) * CELL / MAX_PIECE))
    ce = np.linspace(cols.min(), cols.max() + 1, kx + 1)
    re = np.linspace(rows.min(), rows.max() + 1, ky + 1)
    out = (np.searchsorted(re, rows, side="right") - 1) * kx + np.searchsorted(ce, cols, side="right") - 1
    return out


def split_by_admin1(comp, adm1):
    """comp: bool mask of one landmass too big for the bed. Returns label raster of chunks."""
    lab = np.where(comp, adm1, 0)
    # cells the admin-1 polygons missed (coastline mismatch) -> nearest province
    miss = comp & (lab == 0)
    if miss.any():
        _, (ir, ic) = ndimage.distance_transform_edt(lab == 0, return_indices=True)
        lab[miss] = lab[ir[miss], ic[miss]]
    # relabel compactly, split provinces into connected parts, split oversized provinces by grid
    out = np.zeros_like(lab)
    nxt = 1
    for pid in np.unique(lab[comp]):
        parts, n = ndimage.label(lab == pid, structure=np.ones((3, 3)))
        for k in range(1, n + 1):
            rows, cols = np.nonzero(parts == k)
            if bbox_fits(rows, cols):
                out[rows, cols] = nxt
                nxt += 1
            else:
                g = grid_split(None, rows, cols)
                for gi in np.unique(g):
                    out[rows[g == gi], cols[g == gi]] = nxt
                    nxt += 1
    return merge_regions(out)


def make_pieces(country, a3):
    land = country > 0
    lab, n = ndimage.label(land)
    sizes = ndimage.sum(land, lab, np.arange(1, n + 1)) * CELL * CELL
    land &= np.isin(lab, np.nonzero(sizes >= MIN_ISLAND)[0] + 1)
    country = np.where(land, country, 0)

    piece = np.zeros_like(country)
    nxt = 1
    adm1 = None
    cut_countries = []
    for cid in np.unique(country[land]):
        mask = country == cid
        rows, cols = np.nonzero(mask)
        if bbox_fits(rows, cols):
            piece[mask] = nxt
            nxt += 1
            continue
        # landmasses: small ones are grouped, big ones cut along admin-1 borders
        comps, ncomp = ndimage.label(mask, structure=np.ones((3, 3)))
        units = []                              # (rows, cols)
        for k in range(1, ncomp + 1):
            r, c = np.nonzero(comps == k)
            if bbox_fits(r, c):
                units.append((r, c))
                continue
            if adm1 is None:
                adm1 = _admin1_raster(a3, country, land)
            cut_countries.append(a3[cid])
            sl = ndimage.find_objects((comps == k).astype(int))[0]
            chunks = split_by_admin1(comps[sl] == k, adm1[sl])
            for ch in np.unique(chunks[chunks > 0]):
                cr, cc = np.nonzero(chunks == ch)
                units.append((cr + sl[0].start, cc + sl[1].start))
        groups = []                             # [rmin, rmax, cmin, cmax, [units]]
        for r, c in sorted(units, key=lambda u: -len(u[0])):
            for g in groups:
                nb = [min(g[0], r.min()), max(g[1], r.max()), min(g[2], c.min()), max(g[3], c.max())]
                if (nb[1] - nb[0] + 1) * CELL <= MAX_PIECE and (nb[3] - nb[2] + 1) * CELL <= MAX_PIECE:
                    g[:4] = nb
                    g[4].append((r, c))
                    break
            else:
                groups.append([r.min(), r.max(), c.min(), c.max(), [(r, c)]])
        for g in groups:
            for r, c in g[4]:
                piece[r, c] = nxt
            nxt += 1
    merge_regions(piece, MERGE_AREA)
    # compact ids
    ids = np.unique(piece[piece > 0])
    lut = np.zeros(piece.max() + 1, dtype=np.int32)
    lut[ids] = np.arange(1, len(ids) + 1)
    return country, lut[piece], sorted(set(cut_countries))


def _admin1_raster(a3, country, land):
    feats = load_features("ne_10m_admin_1_states_provinces.geojson")
    big = set()
    for cid in np.unique(country[land]):
        rows, cols = np.nonzero(country == cid)
        if not bbox_fits(rows, cols):
            big.add(a3[cid])
    sel = [ft for ft in feats if ft["properties"].get("adm0_a3") in big]
    return rasterize(list(enumerate(sel, start=1)))


# --- borders, connectors ------------------------------------------------------
def line_cells(lab, valid, width):
    """Cells of `valid` that have a 4-neighbour in `valid` with a different label, widened to `width`."""
    edge = np.zeros_like(valid)
    for a, b, sa, sb in ((lab[:, :-1], lab[:, 1:], np.s_[:, :-1], np.s_[:, 1:]),
                         (lab[:-1, :], lab[1:, :], np.s_[:-1, :], np.s_[1:, :])):
        m = (a != b) & valid[sa] & valid[sb]
        edge[sa] |= m
        edge[sb] |= m
    if width > 1:
        edge = ndimage.binary_dilation(edge, iterations=width - 1) & valid
    return edge


def raster_edges(cond, *rasters):
    """Cell edges where cond(cells on one side..., cells on the other side...) holds. Rasters are padded
    by one cell (the frame counts too). Returns corner node ids u, v (padded corner grid, W columns),
    the flat padded indices of the cells on both sides, and W."""
    P = [np.pad(r, 1) for r in rasters]
    R, Cc = P[0].shape
    W = Cc + 1
    r, c = np.nonzero(cond(*[p[:, :-1] for p in P], *[p[:, 1:] for p in P]))       # vertical edges
    r2, c2 = np.nonzero(cond(*[p[:-1, :] for p in P], *[p[1:, :] for p in P]))     # horizontal edges
    u = np.r_[r * W + c + 1, (r2 + 1) * W + c2]
    v = np.r_[(r + 1) * W + c + 1, (r2 + 1) * W + c2 + 1]
    return u, v, np.r_[r * Cc + c, r2 * Cc + c2], np.r_[r * Cc + c + 1, (r2 + 1) * Cc + c2], W


def chain_edges(u, v):
    """Split the edge graph into polylines between nodes of degree != 2, then the closed loops.
    Returns [(node ids, index of the first edge, closed)]."""
    adj = {}
    for i, (a, b) in enumerate(zip(u.tolist(), v.tolist())):
        adj.setdefault(a, []).append((b, i))
        adj.setdefault(b, []).append((a, i))
    used = [False] * len(u)

    def walk(a, b, i):
        nodes, first = [a], i
        while True:
            used[i] = True
            nodes.append(b)
            nb = adj[b]
            if len(nb) != 2:
                break
            b2, i2 = nb[1] if nb[0][1] == i else nb[0]
            if used[i2]:
                break
            b, i = b2, i2
        return nodes, first, len(adj[a]) == 2 and nodes[0] == nodes[-1]

    out = []
    for a, nb in adj.items():
        if len(nb) != 2:
            out.extend(walk(a, b, i) for b, i in nb if not used[i])
    for i in range(len(u)):
        if not used[i]:
            out.append(walk(int(u[i]), int(v[i]), i))
    return out


def smooth_chain(xy, closed):
    """Raster staircase -> smooth line: edge midpoints (end / junction corners kept), Douglas-Peucker
    below the stair height, then Chaikin corner cutting on <= 1 mm segments."""
    mid = (xy[:-1] + xy[1:]) / 2
    pts = np.vstack([mid, mid[:1]]) if closed else np.vstack([xy[:1], mid, xy[-1:]])
    line = shapely.LineString(pts)
    simple = line.simplify(0.6 * CELL)
    if len(simple.coords) >= (4 if closed else 2):
        line = simple
    p = np.asarray(shapely.segmentize(line, 1.0).coords)
    for _ in range(2):
        inner = np.column_stack([0.75 * p[:-1] + 0.25 * p[1:], 0.25 * p[:-1] + 0.75 * p[1:]]).reshape(-1, 2)
        p = np.vstack([inner, inner[:1]]) if closed else np.vstack([p[:1], inner, p[-1:]])
    return p


def vector_lines(cond, rasters, owner, width_of):
    """Black line network along raster cell edges as smoothed vector lines, buffered to their width.
    owner: region raster, each line belongs to the regions on both sides; width_of(cells a, cells b)
    -> line width per edge (constant along a chain: every label change on a side starts a new chain).
    Returns {region id: polygons}, max deviation of a line from its raster edges (mm)."""
    u, v, ca, cb, W = raster_edges(cond, *rasters)
    own = np.pad(owner, 1).ravel()
    width = width_of(ca, cb)
    lines, dev = {}, 0.0
    for nodes, i, closed in chain_edges(u, v):
        nodes = np.asarray(nodes)
        xy = np.column_stack([X0 + (nodes % W - 1) * CELL, Y0 - (nodes // W - 1) * CELL])
        p = smooth_chain(xy, closed)
        dev = max(dev, shapely.hausdorff_distance(shapely.LineString(xy), shapely.LineString(p)))
        for o in {int(own[ca[i]]), int(own[cb[i]])} - {0}:
            lines.setdefault(o, {}).setdefault(float(width[i]), []).append(p)
    return {o: shapely.union_all([MultiLineString(ls).buffer(w / 2, quad_segs=3) for w, ls in by_w.items()])
            for o, by_w in lines.items()}, dev


def _rows(r, n):
    """First and last row of an n-row band centred on spot row r (centre of row r for odd n, its top edge
    for even n)."""
    return r - n // 2, r - n // 2 + n - 1


def place_links(piece, blocked):
    """Find seam spots where a link pocket + two pin holes fit. Returns level raster and link list."""
    level = np.zeros(piece.shape, dtype=np.int8)
    links = []
    used = blocked.copy()
    m = round(1.0 / CELL)                       # 1 mm between pockets
    for axis in (1, 0):                         # 1: link along x (vertical seam edges), 0: along y
        P = piece if axis == 1 else piece.T
        U = used if axis == 1 else used.T
        L = level if axis == 1 else level.T
        a, b = P[:, :-1], P[:, 1:]
        rr, cc = np.nonzero((a != b) & (a > 0) & (b > 0))
        cand = {}
        for r, c in zip(rr, cc):
            cand.setdefault((min(a[r, c], b[r, c]), max(a[r, c], b[r, c])), []).append((r, c + 1))
        for pair, spots in cand.items():
            want = max(1, int(len(spots) * CELL * LINKS_PER_MM))
            spots.sort()
            chosen = [lk for lk in links if lk[0] == pair]
            for r, e in spots[::2]:
                if sum(1 for lk in links if lk[0] == pair) >= want:
                    break
                if any(np.hypot(*(np.array(_mm(r, e, axis)) - lk[1:3])) < LINK_SPACING for lk in chosen):
                    continue
                if not _link_fits(P, U, r, e):
                    continue
                r0, r1 = _rows(r, POCKET_ROWS)
                L[r0:r1 + 1, e - POCKET_HALF_L:e + POCKET_HALF_L] = 1
                U[r0 - m:r1 + 1 + m, e - POCKET_HALF_L - m:e + POCKET_HALF_L + m] = True
                h0, h1 = _rows(r, HOLE_ROWS)
                for c0, c1 in ((e + HOLE[0], e + HOLE[1]), (e - HOLE[1], e - HOLE[0])):
                    L[h0:h1 + 1, c0:c1] = 2
                x, y = _mm(r, e, axis)
                links.append((pair, x, y, "x" if axis == 1 else "y"))
                chosen.append(links[-1])
    return level, links


def _mm(r, e, axis):
    """Link centre in mm; (r, e) are row / seam edge in the (possibly transposed) raster."""
    rc = r - POCKET_ROWS // 2 + POCKET_ROWS / 2
    if axis == 1:
        return X0 + e * CELL, Y0 - rc * CELL
    return X0 + rc * CELL, Y0 - e * CELL


def _link_fits(P, U, r, e):
    R, Cn = P.shape
    r0, r1 = _rows(r, POCKET_ROWS)
    c0, c1 = e - POCKET_HALF_L, e + POCKET_HALF_L - 1
    if r0 - 3 < 0 or r1 + 3 >= R or c0 - 3 < 0 or c1 + 3 >= Cn:
        return False
    A, B = P[r, e - 1], P[r, e]
    ring = P[r0 - 1:r1 + 2, c0 - 1:c1 + 2]       # pocket + one ring: no coast next to it
    if not np.isin(ring, (A, B)).all() or U[r0:r1 + 1, c0:c1 + 1].any():
        return False
    # a pocket corner touching the other piece only diagonally would give a non-manifold edge
    for rc, cc_, rd, cd in ((r0, c0, r0 - 1, c0 - 1), (r0, c1, r0 - 1, c1 + 1),
                            (r1, c0, r1 + 1, c0 - 1), (r1, c1, r1 + 1, c1 + 1)):
        if P[rc, cc_] != P[rd, cd]:
            return False
    h0, h1 = _rows(r, HOLE_ROWS)
    hb = P[h0 - 1:h1 + 2, e + HOLE[0] - 1:e + HOLE[1] + 1]
    ha = P[h0 - 1:h1 + 2, e - HOLE[1] - 1:e - HOLE[0] + 1]
    return (hb == B).all() and (ha == A).all()


# --- heights at cell corners --------------------------------------------------
QUAD = [(slice(0, -1), slice(0, -1)), (slice(0, -1), slice(1, None)),
        (slice(1, None), slice(0, -1)), (slice(1, None), slice(1, None))]


def corner_heights(land, z, low):
    """Corner = mean of the adjacent land cells, but never above an adjacent lowered (lake/river) cell."""
    pz = np.pad(z, 1)
    pl = np.pad(land, 1).astype(float)
    zs = sum(pz[q] for q in QUAD)
    ns = sum(pl[q] for q in QUAD)
    zc = np.where(ns > 0, zs / np.maximum(ns, 1), BASE)
    pw = np.pad(low, 1, constant_values=np.inf)
    lowc = np.min([pw[q] for q in QUAD], axis=0)
    return np.minimum(zc, lowc).astype(np.float32)   # (NR+1, NC+1)


# --- country names ----------------------------------------------------------------
_FONT = HersheyFonts()
_FONT.load_default_font("futural")               # Hershey Simplex Roman: classic single-stroke font
_CAP = 21.0                                       # cap height in Hershey units (cap line -12, baseline 9)
_DIA = [[(-4.5, 26.0), (-3.5, 26.0)], [(3.5, 26.0), (4.5, 26.0)]]
_MARKS = {"uml": _DIA,                            # accents in Hershey units, y up from the baseline
          "ring": [[(2.5 * np.cos(t), 27.0 + 2.5 * np.sin(t)) for t in np.linspace(0, 2 * np.pi, 13)]],
          "acute": [[(-1.0, 24.0), (3.0, 28.0)]],
          "tilde": [[(-5.0, 25.0), (-3.0, 27.0), (0.0, 25.5), (3.0, 24.0), (5.0, 26.0)]],
          "cedilla": [[(0.0, 0.0), (0.0, -2.0), (2.0, -3.0), (0.0, -5.0)]]}
_ACCENT = {"Ä": ("A", "uml"), "Ö": ("O", "uml"), "Ü": ("U", "uml"), "Å": ("A", "ring"),
           "É": ("E", "acute"), "Í": ("I", "acute"), "Ã": ("A", "tilde"), "Ç": ("C", "cedilla")}


def _line_strokes(text):
    """Polylines of one text line in Hershey units (x right, y up, baseline 0) and its advance width."""
    x, out = 0.0, []
    for ch in text:
        base, mark = _ACCENT.get(ch, (ch, None))
        g = next(iter(_FONT.glyphs_for_text(base)))
        ox = x - g.left_offset
        out += [[(ox + px, 9.0 - py) for px, py in st] for st in g.strokes]
        if mark:
            out += [[(ox + px, py) for px, py in st] for st in _MARKS[mark]]
        x += g.char_width
    return out, x


def text_shape(text, cap):
    """Lettering as a polygon (mm, strokes buffered to STROKE width) and its occupancy raster.
    Returns (geom, bitmap); geom is in a local frame whose bitmap pixel (0, 0) has its NW corner at
    (geom.bounds minx, maxy)."""
    k = cap / _CAP
    strokes = []
    for i, t in enumerate(text.split("\n")):
        st, w = _line_strokes(t)
        strokes += [[((px - w / 2) * k * CONDENSE, py * k - i * 1.75 * cap) for px, py in s_]
                    for s_ in st if len(s_) > 1]
    geom = MultiLineString(strokes).buffer(STROKE / 2, quad_segs=3)
    minx, miny, maxx, maxy = geom.bounds
    img = Image.new("1", (int(np.ceil((maxx - minx) / CELL)) + 1, int(np.ceil((maxy - miny) / CELL)) + 1), 0)
    d = ImageDraw.Draw(img)
    for poly in getattr(geom, "geoms", [geom]):
        for j, ring in enumerate([poly.exterior, *poly.interiors]):
            xy = np.asarray(ring.coords)
            d.polygon([((x - minx) / CELL, (maxy - y) / CELL) for x, y in xy], fill=0 if j else 1, outline=1)
    return geom, np.array(img, bool)


def _two_lines(name):
    words = name.replace("-", "- ").split()
    if len(words) < 2:
        return None
    k = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
    return (" ".join(words[:k]) + "\n" + " ".join(words[k:])).replace("- ", "-")


def place_names(country, feats, free, free_code, steep):
    """Per country the largest name (1 or 2 lines) that fits a free rectangle, else the ISO code,
    close to Natural Earth's label point but preferring flat ground (each % of `steep` cells under the
    label costs STEEP_COST mm of distance). Returns text raster, label polygons (mm), placed, skipped."""
    text = np.zeros(country.shape, bool)
    shapes, placed, skipped = [], [], []
    cache = {}
    for cid in np.unique(country[country > 0]):
        pr = feats[cid - 1]["properties"]
        name = (pr.get("NAME_DE") or pr["NAME"]).upper()
        two = _two_lines(name)
        a2 = pr.get("ISO_A2_EH") or ""
        cands = [(t, c, free) for c in NAME_CAPS for t in (name, two) if t]
        cands += [(pr["ADM0_A3"], c, free_code) for c in CODE_CAPS]
        cands += [(a2, c, free_code) for c in CODE2_CAPS if a2.isalpha()]
        lx, ly = mbt_forward(np.array([pr["LABEL_X"]], float), np.array([pr["LABEL_Y"]], float))
        pc0, prow0 = to_px(lx[0] * SCALE, ly[0] * SCALE)
        grid = None
        for t, cap, fr in cands:
            if grid is None or grid[0] is not fr:
                ok = fr & (country == cid)
                if not ok.any():
                    continue
                sl = ndimage.find_objects(ok.astype(int))[0]
                sub = ok[sl]
                bad = np.pad(np.cumsum(np.cumsum(~sub, 0), 1), ((1, 0), (1, 0)))
                stp = np.pad(np.cumsum(np.cumsum(steep[sl], 0), 1), ((1, 0), (1, 0)))
                grid = (fr, sl, sub, bad, stp)
            _, sl, sub, bad, stp = grid
            prow, pc = prow0 - sl[0].start, pc0 - sl[1].start
            if (t, cap) not in cache:
                cache[t, cap] = text_shape(t, cap)
            geom, bm = cache[t, cap]
            h, w = bm.shape                    # the free masks already keep a gap to lines and coast
            if h > sub.shape[0] or w > sub.shape[1]:
                continue
            cnt = bad[h:, w:] - bad[:-h, w:] - bad[h:, :-w] + bad[:-h, :-w]
            rr, cc = np.nonzero(cnt == 0)
            if not len(rr):
                continue
            ns = (stp[h:, w:] - stp[:-h, w:] - stp[h:, :-w] + stp[:-h, :-w])[rr, cc]
            k = np.argmin(np.hypot(rr + h / 2 - prow, cc + w / 2 - pc) * CELL + STEEP_COST * ns / (h * w) * 100)
            r0, c0 = rr[k] + sl[0].start, cc[k] + sl[1].start
            text[r0:r0 + h, c0:c0 + w] |= bm
            minx, _, _, maxy = geom.bounds
            shapes.append(((r0 + h // 2, c0 + w // 2), translate(geom, X0 + c0 * CELL - minx, Y0 - r0 * CELL - maxy)))
            placed.append((t.replace("\n", " "), cap))
            break
        else:
            skipped.append(name)
    return text, shapes, placed, skipped


def prism_mesh(geoms, ztop, depth):
    """Closed prisms over the union of `geoms` (modifier): from `depth` below the surface to 1 mm above.
    ztop: corner height raster (outlines densified so the bottom follows the relief) or a constant.
    Returns (verts, faces) and the covered surface lifted 0.03 mm as black preview decal."""
    vs, fs, dv, df, n, nd = [], [], [], [], 0, 0
    # shrinking by 0.1 um splits rings that touch in one point (walls there would not be manifold)
    g = shapely.union_all(geoms).buffer(-1e-4, join_style="mitre", mitre_limit=2.0)
    for poly in shapely.get_parts(g):
        if shapely.get_type_id(poly) != 3:          # polygons only
            continue
        if not np.isscalar(ztop):
            poly = shapely.segmentize(poly, 0.3)
        tri = shapely.get_coordinates(shapely.get_parts(shapely.constrained_delaunay_triangles(poly)))
        pts, inv = np.unique(np.round(tri.reshape(-1, 4, 2)[:, :3].reshape(-1, 2), 6), axis=0, return_inverse=True)
        t = inv.ravel().reshape(-1, 3)
        t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
        a, b, c = pts[t[:, 0]], pts[t[:, 1]], pts[t[:, 2]]
        cw = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]) < 0
        t[cw] = t[cw][:, ::-1]
        m = len(pts)
        if np.isscalar(ztop):
            zs = np.full(m, float(ztop))
        else:
            zs = ndimage.map_coordinates(ztop, [(Y0 - pts[:, 1]) / CELL, (pts[:, 0] - X0) / CELL], order=1)
        vs.append(np.vstack([np.column_stack([pts, zs + 1.0]), np.column_stack([pts, zs - depth])]))
        # walls along the outline of the triangulation itself (edges without a reverse twin)
        e = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]).astype(np.int64)
        k = e[:, 0] * m + e[:, 1]
        p, q = e[~np.isin(k, e[:, 1] * m + e[:, 0])].T
        f = [t, t[:, ::-1] + m, np.column_stack([p + m, q + m, q]), np.column_stack([p + m, q, p])]
        fs.append(np.vstack(f) + n)
        n += 2 * m
        dv.append(np.column_stack([pts, zs + 0.03]))
        df.append(t + nd)
        nd += m
    if not vs:
        return None, None
    return ((np.vstack(vs).astype(np.float32), np.vstack(fs).astype(np.int32)),
            (np.vstack(dv).astype(np.float32), np.vstack(df).astype(np.int32)))


# --- watertight mesh of one region -------------------------------------------
NW, NE, SW, SE = 0, 1, 2, 3
WALLS = (((-1, 0), NE, NW), ((0, 1), SE, NE), ((1, 0), SW, SE), ((0, -1), NW, SW))   # outside right of P->Q


def region_mesh(mask, ztop, level, r0, c0, zoff=0.0):
    """Closed mesh of the cells in `mask` (sub-raster at global offset r0, c0).

    ztop: corner heights (global (NR+1, NC+1) array or scalar); level: per-cell bottom level (LEVEL_Z
    index) or None. Diagonal-only contacts get separate vertices (manifold). Returns verts, faces, top
    face -> cell index (rows, cols in the sub-raster) for colouring.
    """
    m = np.pad(mask, 1)
    R, Cc = m.shape
    lv = np.zeros(m.shape, np.int64) if level is None else np.pad(level.astype(np.int64), 1)
    if np.isscalar(ztop):
        zt = np.full((R + 1, Cc + 1), float(ztop))
    else:
        zt = np.pad(ztop, 1, mode="edge")[r0:r0 + R + 1, c0:c0 + Cc + 1]
    q = np.pad(m, 1)
    a, b, c, d = q[:-1, :-1], q[:-1, 1:], q[1:, :-1], q[1:, 1:]
    pinch = ((a & d & ~b & ~c) | (b & c & ~a & ~d)).astype(np.int64)
    cid = np.arange((R + 1) * (Cc + 1), dtype=np.int64).reshape(R + 1, Cc + 1)
    rr, cc = np.nonzero(m)
    lev = lv[rr, cc]

    corner_rc = {NW: (rr, cc, 1), NE: (rr, cc + 1, 1), SW: (rr + 1, cc, 0), SE: (rr + 1, cc + 1, 0)}
    ck = {k: cid[r_, c_] * 2 + f * pinch[r_, c_] for k, (r_, c_, f) in corner_rc.items()}

    tkeys = np.concatenate([ck[k] for k in (NW, NE, SW, SE)])
    tu, tinv = np.unique(tkeys, return_inverse=True)
    t = dict(zip((NW, NE, SW, SE), np.split(tinv, 4)))
    bkeys = np.concatenate([ck[k] * 4 + lev for k in (NW, NE, SW, SE)])
    bu, binv = np.unique(bkeys, return_inverse=True)
    nt = len(tu)
    bo = dict(zip((NW, NE, SW, SE), np.split(binv + nt, 4)))

    def xy(keys):
        corner = keys // 2
        return X0 + (c0 - 1 + corner % (Cc + 1)) * CELL, Y0 - (r0 - 1 + corner // (Cc + 1)) * CELL
    tx, ty = xy(tu)
    bx, by = xy(bu // 4)
    verts = np.vstack([np.column_stack([tx, ty, zt.ravel()[tu // 2]]),
                       np.column_stack([bx, by, np.asarray(LEVEL_Z)[bu % 4]])])
    verts[:, 2] += zoff

    faces = [np.column_stack([t[SW], t[SE], t[NE]]), np.column_stack([t[SW], t[NE], t[NW]]),
             np.column_stack([bo[SW], bo[NE], bo[SE]]), np.column_stack([bo[SW], bo[NW], bo[NE]])]
    top_cells = (np.tile(rr - 1, 2), np.tile(cc - 1, 2))

    present = set(bu.tolist())
    bidx = dict(zip(bu.tolist(), (np.arange(len(bu)) + nt).tolist()))
    tidx = dict(zip(tu.tolist(), range(nt)))
    nlev = len(LEVEL_Z)
    for (dr, dc), Pk, Qk in WALLS:
        nb_in = m[rr + dr, cc + dc]
        nb_lev = lv[rr + dr, cc + dc]
        outer = ~nb_in
        step = nb_in & (nb_lev > lev)
        sel = outer | step
        upper = np.where(outer, nlev, nb_lev)         # nlev == top
        kp, kq = ck[Pk][sel], ck[Qk][sel]
        lo, up = lev[sel], upper[sel]
        # intermediate level vertices on the wall's vertical edges?
        mid = np.zeros(len(kp), bool)
        for lvl in range(1, nlev):
            inside = (lo < lvl) & (up > lvl)
            mid |= inside & (np.isin(kp * 4 + lvl, bu) | np.isin(kq * 4 + lvl, bu))
        simple = ~mid
        ks_p, ks_q, lo_s, up_s = kp[simple], kq[simple], lo[simple], up[simple]
        bp = np.searchsorted(bu, ks_p * 4 + lo_s) + nt
        bq = np.searchsorted(bu, ks_q * 4 + lo_s) + nt
        is_top = up_s == nlev
        up_p = np.where(is_top, np.searchsorted(tu, ks_p), 0)
        up_q = np.where(is_top, np.searchsorted(tu, ks_q), 0)
        st = ~is_top
        up_p[st] = np.searchsorted(bu, ks_p[st] * 4 + up_s[st]) + nt
        up_q[st] = np.searchsorted(bu, ks_q[st] * 4 + up_s[st]) + nt
        faces.append(np.column_stack([bp, bq, up_q]))
        faces.append(np.column_stack([bp, up_q, up_p]))
        extra = []
        for p_, q_, l_, u_ in zip(kp[mid].tolist(), kq[mid].tolist(), lo[mid].tolist(), up[mid].tolist()):
            colp = _column(p_, l_, u_, present, bidx, tidx, nlev)
            colq = _column(q_, l_, u_, present, bidx, tidx, nlev)
            extra.extend(_zipper(colp, colq))
        if extra:
            faces.append(np.array(extra))
    return verts.astype(np.float32), np.vstack(faces).astype(np.int32), top_cells


def _column(k, lo, up, present, bidx, tidx, nlev):
    col = [(LEVEL_Z[lo], bidx[k * 4 + lo])]
    for lvl in range(lo + 1, min(up, nlev)):
        if k * 4 + lvl in present:
            col.append((LEVEL_Z[lvl], bidx[k * 4 + lvl]))
    col.append((1e9, tidx[k]) if up == nlev else (LEVEL_Z[up], bidx[k * 4 + up]))
    return col


def _zipper(P, Q):
    i = j = 0
    tris = []
    while i < len(P) - 1 or j < len(Q) - 1:
        if j < len(Q) - 1 and (i == len(P) - 1 or Q[j + 1][0] <= P[i + 1][0]):
            tris.append((P[i][1], Q[j][1], Q[j + 1][1]))
            j += 1
        else:
            tris.append((P[i][1], Q[j][1], P[i + 1][1]))
            i += 1
    return tris


def check_watertight(faces):
    e = np.vstack([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]).astype(np.int64)
    ek = e[:, 0] * (1 << 32) + e[:, 1]
    und = np.minimum(e[:, 0], e[:, 1]) * (1 << 32) + np.maximum(e[:, 0], e[:, 1])
    _, cnt = np.unique(und, return_counts=True)
    return len(np.unique(ek)) == len(ek) and (cnt == 2).all()


def volume(v, f):
    a, b, c = v[f[:, 0]].astype(float), v[f[:, 1]].astype(float), v[f[:, 2]].astype(float)
    return np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6


# --- ocean ---------------------------------------------------------------------
def ocean_tiles(inside, land, lon, lat):
    ocean = inside & ~land
    lab, n = ndimage.label(ocean)
    sizes = ndimage.sum(ocean, lab, np.arange(1, n + 1)) * CELL * CELL
    ocean &= np.isin(lab, np.nonzero(sizes >= MIN_ISLAND)[0] + 1)
    nlon = int(360 / GRATICULE)
    gi = np.clip(((lon + 180) // GRATICULE).astype(int), 0, nlon - 1)
    gj = np.clip(((lat - LAT_MIN) // GRATICULE).astype(int), 0, int((90 - LAT_MIN) / GRATICULE) - 1)
    grat = np.where(inside, gj * nlon + gi + 1, 0)
    tile = np.where(ocean, grat, 0)
    merge_regions(tile)
    ids = np.unique(tile[tile > 0])
    lut = np.zeros(tile.max() + 1, dtype=np.int32)
    lut[ids] = np.arange(1, len(ids) + 1)
    tile = lut[tile]
    return tile, grat


def ocean_lines(tile, grat, inside):
    """Black graticule lines between ocean cells and the map outline along the ocean, per plate."""
    def cond(ta, ga, ia, tb, gb, ib):
        return ((ta > 0) & (tb > 0) & (ga != gb)) | ((ia != ib) & ((ta > 0) | (tb > 0)))
    return vector_lines(cond, (tile, grat, inside), tile, lambda a, b: np.full(len(a), BORDER_W))


def land_lines(country, piece, lake):
    """Black lines on land per piece: country borders and piece seams (BORDER_W), lake shores (GAP)."""
    def cond(ca, pa, la, cb, pb, lb):
        return (pa > 0) & (pb > 0) & ((ca != cb) | (pa != pb) | (la != lb))
    cp, pp = np.pad(country, 1).ravel(), np.pad(piece, 1).ravel()

    def width(a, b):
        return np.where((cp[a] != cp[b]) | (pp[a] != pp[b]), BORDER_W, GAP_CELLS * CELL)
    return vector_lines(cond, (country, piece, lake), piece, width)


# --- main ------------------------------------------------------------------------

def _decimate(v, f, err, zs=0.02):
    """vtkDecimatePro on an open surface patch: boundary vertices kept, points never moved.
    z is squeezed by `zs` so the patch is nearly flat: DecimatePro's loop splitting then cannot fold
    triangles over in plan view (it would on steep 0.25 mm terrain); the error is scaled along.
    Returns the faces in indices of v."""
    pd = vtk.vtkPolyData()
    pts = vtk.vtkPoints()
    pts.SetData(numpy_to_vtk(v.astype(np.float64) * [1.0, 1.0, zs], deep=True))
    pd.SetPoints(pts)
    cells = vtk.vtkCellArray()
    cells.SetData(numpy_to_vtkIdTypeArray(np.arange(0, 3 * len(f) + 1, 3, dtype=np.int64), deep=True),
                  numpy_to_vtkIdTypeArray(f.ravel().astype(np.int64), deep=True))
    pd.SetPolys(cells)
    vid = numpy_to_vtk(np.arange(len(v), dtype=np.int64), deep=True)
    vid.SetName("vid")
    pd.GetPointData().AddArray(vid)
    dec = vtk.vtkDecimatePro()
    dec.SetInputData(pd)
    dec.SetTargetReduction(0.995)
    dec.PreserveTopologyOn()
    dec.SplittingOff()
    dec.BoundaryVertexDeletionOff()
    dec.SetErrorIsAbsolute(1)
    dec.SetAbsoluteError(err * zs)
    dec.AccumulateErrorOn()
    dec.SetFeatureAngle(60)
    dec.Update()
    out = dec.GetOutput()
    ids = vtk_to_numpy(out.GetPointData().GetArray("vid"))
    return ids[vtk_to_numpy(out.GetPolys().GetConnectivityArray()).reshape(-1, 3)]


def _xy_area(v, f):
    a, b, c = v[f[:, 0], :2], v[f[:, 1], :2], v[f[:, 2], :2]
    return (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])


def _boundary(f):
    """Directed boundary edges of a patch (edges without their reverse) and whether directed edges repeat."""
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]).astype(np.int64)
    k = e[:, 0] << 32 | e[:, 1]
    rev = e[:, 1] << 32 | e[:, 0]
    return set(k[~np.isin(k, rev)].tolist()), len(np.unique(k)) < len(k)


def _patch_ok(v, sub, out):
    """Decimated patch is still a height field facing the same way with an unchanged outline."""
    sign = np.sign(_xy_area(v, sub[:1]))[0]
    if not len(out) or (_xy_area(v, out) * sign < -1e-9).any():     # zero area: vertical sliver, harmless
        return False
    b0, _ = _boundary(sub)
    b1, dup = _boundary(out)
    return not dup and b0 == b1


def simplify(v, f, top_flags, top_err, bot_err=FLAT_ERR):
    """Thin out the per-cell triangles of a region_mesh: top faces (first len(top_flags), decimated per
    flag so colour boundaries stay exact) and bottom faces (next as many); walls are kept as they are.
    Returns verts, faces, face flags (0 for everything but the top)."""
    nt = len(top_flags)
    patches = [(f[:nt][top_flags == k], k, top_err) for k in np.unique(top_flags)] + [(f[nt:2 * nt], 0, bot_err)]
    groups, flags = [], []
    for sub, fl, err in patches:
        if not len(sub):
            continue
        used, loc = np.unique(sub, return_inverse=True)
        out = used[_decimate(v[used], loc.reshape(-1, 3), err)]
        # DecimatePro occasionally leaves a folded pair (same 3 vertices, both orientations): drop both
        _, inv, cnt = np.unique(np.sort(out, 1), axis=0, return_inverse=True, return_counts=True)
        out = out[cnt[inv.ravel()] == 1]
        groups.append(out if _patch_ok(v, sub, out) else sub)
        flags.append(np.full(len(groups[-1]), fl, np.int8))
    f2 = np.vstack(groups + [f[2 * nt:]])
    flags.append(np.zeros(len(f) - 2 * nt, np.int8))
    used, f2 = np.unique(f2, return_inverse=True)
    return v[used], f2.reshape(-1, 3).astype(np.int32), np.concatenate(flags)


def build_objects(lab, sl_of, ztop_fn, level, kind, names_fn, top_err, black, depth, paint=None):
    """Watertight piece per region id. black: {id: polygons} -> vector modifier from `depth` below the
    surface (black filament) + preview decal; paint: cells shown as painted (lakes) in the preview."""
    objs = {}
    for pid, sl in enumerate(sl_of, start=1):
        if sl is None:
            continue
        sl = tuple(slice(max(s.start - 1, 0), s.stop + 1) for s in sl)
        region = lab[sl] == pid
        lev = None if level is None else np.where(region, level[sl], 0)
        v, f, (tr, tc) = region_mesh(region, ztop_fn(), lev, sl[0].start, sl[1].start)
        flags = np.zeros(len(tr), np.int8)           # preview material: 0 relief, 2 paint (lake)
        if paint is not None:
            flags[:] = 2 * paint[sl][tr, tc]
        v, f, flags = simplify(v, f, flags, top_err)
        assert check_watertight(f), f"{kind} {pid} not watertight"
        obj = {"v": v, "f": f, "black": flags, "label": names_fn(pid, sl, region)}
        if black.get(pid):
            (obj["iv"], obj["if"]), (obj["dv"], obj["df"]) = prism_mesh(black[pid], ztop_fn(), depth)
            assert check_watertight(obj["if"]), f"{kind} {pid} line modifier not watertight"
        objs[f"{kind}{pid}"] = obj
    return objs


def main():
    os.makedirs(OUT, exist_ok=True)
    country, elev, names, a3, inside, lon, lat, feats = build_rasters()
    country, piece, cut = make_pieces(country, a3)
    land = piece > 0
    lakes, rivers = water_rasters(land)
    zcell, low = cell_heights(land, elev, lakes, rivers)
    zc = corner_heights(land, zcell, low)
    borders = line_cells(country, land, BORDER_CELLS) | line_cells(piece, land, BORDER_CELLS)
    lake = lakes > 0
    coast = land & ndimage.binary_dilation(~land)
    free = land & ~ndimage.binary_dilation(borders | lake | rivers | coast, iterations=GAP_CELLS)
    free_code = land & ~ndimage.binary_dilation(borders | lake, iterations=GAP_CELLS)
    steep = (ndimage.maximum_filter(zcell, STEEP_WIN) - ndimage.minimum_filter(zcell, STEEP_WIN)) > STEEP
    text, shapes, placed, skipped = place_names(country, feats, free, free_code, steep)
    land_black, land_dev = land_lines(country, piece, lake)
    land_black = {pid: [g] for pid, g in land_black.items()}
    for (r, c), g in shapes:
        land_black.setdefault(int(piece[r, c]), []).append(g)
    # no link pocket directly under a lake or river groove (pin holes would get too close to the top)
    level, links = place_links(piece, ndimage.binary_dilation(lake | rivers, iterations=GAP_CELLS))
    tile, grat = ocean_tiles(inside, land, lon, lat)
    ocean_black, ocean_dev = ocean_lines(tile, grat, inside)
    ocean_black = {pid: [g] for pid, g in ocean_black.items()}

    bands = [snap_layer(float(elev_to_z(e))) for e in BAND_ELEV]

    def land_name(pid, sl, region):
        cids, cnt = np.unique(country[sl][region], return_counts=True)
        return names[cids[np.argmax(cnt)]]

    zmax = float(zc.max())
    pieces = build_objects(piece, ndimage.find_objects(piece), lambda: zc, level, "L", land_name, TERRAIN_ERR,
                           land_black, INLAY_DEPTH, paint=lake)
    oceans = build_objects(tile, ndimage.find_objects(tile), lambda: OCEAN_T, None, "M",
                           lambda pid, sl, region: f"Meer {pid}", FLAT_ERR, ocean_black, LINE_DEPTH)

    with open(os.path.join(OUT, "bands.json"), "w") as fh:
        json.dump({"band_z": bands, "band_elev_m": BAND_ELEV, "max_z": zmax, "ocean_t": OCEAN_T,
                   "line_depth": LINE_DEPTH, "level_z": LEVEL_Z, "links": len(links),
                   "z_split": Z_SPLIT, "coarse_layer": COARSE_LAYER, "layer": LAYER}, fh, indent=1)
    arrays = {}
    labels = {}
    for key, o in {**pieces, **oceans}.items():
        labels[key] = o["label"]
        for k in ("v", "f", "black", "iv", "if", "dv", "df"):
            if k in o:
                arrays[f"{key}_{k}"] = o[k]
    np.savez_compressed(os.path.join(OUT, "pieces.npz"), **arrays, labels=json.dumps(labels),
                        piece_raster=piece.astype(np.int16), tile_raster=tile.astype(np.int16),
                        links=np.array([(x, y, 0 if ax == "x" else 1) for _, x, y, ax in links]),
                        outline=outline_mm(), extent=np.array([X0, X0 + NC * CELL, Y0 - NR * CELL, Y0]))

    # report
    pairs = {tuple(sorted(p)) for p in _adjacency(piece).items() for p in [(p[0], q) for q in p[1]]}
    linked = {lk[0] for lk in links}
    print(f"raster {NC}x{NR}, land {land.sum() * CELL ** 2 / 100:.0f} cm^2, cut along admin-1: {', '.join(cut)}")
    print(f"land pieces {len(pieces)}, ocean plates {len(oceans)}, links {len(links)} "
          f"({len(pairs - linked)} of {len(pairs)} seams without link)")
    print(f"max z {zmax:.2f} mm, bands z {bands}")
    print(f"lakes {len(np.unique(lakes[lake]))} ({lake.sum() * CELL ** 2:.0f} mm^2), river cells {rivers.sum()}")
    codes = [t for t, _ in placed if len(t) == 3 and t.isupper() and t.isalpha()]
    print(f"names placed {len(placed)} (ISO codes {len(codes)}), skipped {len(skipped)}: {', '.join(skipped)}")
    caps = np.array([c for _, c in placed])
    print("cap heights mm:", {float(c): int((caps == c).sum()) for c in np.unique(caps)})
    ntri = sum(len(o["f"]) for o in pieces.values()), sum(len(o["f"]) for o in oceans.values())
    nlin = sum(len(o.get("if", [])) for o in {**pieces, **oceans}.values())
    print(f"triangles: land {ntri[0]}, ocean {ntri[1]}, line/text modifiers {nlin}")
    print(f"vector lines: max deviation from the raster seam land {land_dev:.2f} mm, ocean {ocean_dev:.2f} mm "
          f"(half line width {BORDER_W / 2} mm)")
    np.savez_compressed(os.path.join(OUT, "names.npz"), text=text, lake=lake, rivers=rivers,
                        country=country.astype(np.int16), piece=piece.astype(np.int16))
    report_material(pieces, oceans, zc, land, borders, bands, piece)


def report_material(pieces, oceans, zc, land, borders, bands, piece):
    # column heights per cell (corner average) -> split by band / black
    h = (zc[:-1, :-1] + zc[:-1, 1:] + zc[1:, :-1] + zc[1:, 1:]) / 4
    a = CELL * CELL / 1000.0                      # cm^3 per mm of height per cell
    edges = [0.0] + bands + [1e9]
    green_brown_white = [float((np.clip(h, lo, hi) - lo)[land & ~borders].sum() * a)
                         for lo, hi in zip(edges, edges[1:])]
    black = float(h[borders].sum() * a)
    vol_land = sum(volume(o["v"], o["f"]) for o in pieces.values()) / 1000
    vol_ocean = sum(volume(o["v"], o["f"]) for o in oceans.values()) / 1000
    print("solid volume cm^3: green %.0f, brown %.0f, white %.0f, black (borders) %.0f -> land mesh %.0f" %
          (*green_brown_white, black, vol_land))
    print(f"ocean plates {vol_ocean:.0f} cm^3 (blue + black top lines)")
    print(f"PLA if printed solid: land {vol_land * 1.24:.0f} g, ocean {vol_ocean * 1.24:.0f} g")


if __name__ == "__main__":
    main()
