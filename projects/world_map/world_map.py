"""Multicolour relief world map, McBryde-Thomas flat-polar quartic, printed as combined land+ocean plates.

Plates (world_map_plates.py): the map is cut along the graticule (5 x 2.5 deg) into ~bed-sized plates,
small country pieces follow their border, islands are printed with the ocean around them. Every seam
sits inside a black line. Per plate at most 4 AMS colours as layer ranges + black:
  blue plates  : blue (ocean, z <= OCEAN_T), green (lowland), brown (everything higher), black
  white plates : green, brown, white (> BAND_ELEV[1]), black -- high-mountain plates without any ocean
Ocean OCEAN_T thick, land at sea level BASE (a few layers above the ocean), relief on top; 0.2 mm layers
up to Z_SPLIT (below every top surface and inlay), LAYER above.

Underside: pockets for printed connector links with two square alignment pins across every seam, a
WELD_CHAMFER 45 deg groove along every seam (both plates, interrupted at the links) to weld plates from
below, and blind holes for M5 heat-set inserts on a few anchor plates (flat underside, no bosses).

Black (BLACK_MODE): "inlay" vector modifiers in the top INLAY_DEPTH (not below Z_SPLIT); "groove"
engraved GROOVE_W x GROOVE_DEPTH, no black filament; "hybrid" inlay up to BLACK_MAX_Z, grooves above;
"overlay" nothing in the mesh (black printed as a separate pass from the exported centrelines).
Lines: plate seams, country borders, lake outlines, map outline, ocean graticule, country names
(German, or ISO code) in a single-stroke font. Lakes are flat recesses to paint, big rivers grooves.
Elevation per cell (PEAK_MODE): "mean" bilinear, "max" keeps summits (max of the DEM samples in a cell,
widened to printable cones). Flat faces and gentle relief are decimated (VTK).

Outputs in exports/: plates.npz (meshes, modifiers, centrelines, rasters), plates.json, plates_mounts.csv
/ .dxf (insert positions), overlay_lines/P01.json ... (black polylines per plate in plate-local mm for the
overlay pass, see write_overlay_lines), renders/plates_overview.png. The old pieces.npz / bands.json / names.npz of the
separate land / ocean layout are left alone (world_map_3mf.py still reads them).
"""
import argparse
import json
import os
import time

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

import world_map_plates as WP

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
OUT = os.path.join(HERE, "exports")
RENDERS = os.path.join(HERE, "renders")

# --- parameters (mm) -------------------------------------------------------
WIDTH = 1200.0          # map width (equator, 180W..180E)
CELL = 0.25             # raster resolution
DEM = "etopo_3min.nc"   # ETOPO1, every 3rd sample (0.05 deg ~ 0.17 mm at the equator)
LAT_MIN = -60.0         # cut off Antarctica
OCEAN_T = 6.0           # ocean thickness: M5 heat-set insert (4 mm + 0.5) anywhere with 1.5 mm skin
BASE = 7.2              # land at sea level: 15 x 0.08 mm layers above the ocean, relief on top is linear
RELIEF = 12.0           # extra height at 8800 m
E_MAX = 8800.0
FIRST_LAYER = 0.2
COARSE_LAYER = 0.28     # flat base up to Z_SPLIT: thick layers (fast, single colour; 0.4 nozzle max ~0.3)
Z_SPLIT = round(FIRST_LAYER + 19 * COARSE_LAYER, 3)   # 5.52 = OCEAN_T - 6 fine layers: below every top
LAYER = 0.08            # surface minus its skin / inlay / groove; OCEAN_T and BASE on fine layer boundaries
MID_LAYER = 0.12        # above MID_ELEV only mountain flanks are exposed: 0.12 mm layers (None: off)
MID_ELEV = 1500.0       # m
BAND_ELEV = [300.0, 4000.0]   # m: lowland | hills+mountains | high mountains (white plates only)
PEAK_MODE = "max"       # "max": summits kept (max DEM sample per cell, widened to cones), "mean": bilinear
PEAK_TOP = 0.5          # mm: radius of the flat summit top (>= 1 mm across, printable with a 0.4 nozzle)
PEAK_SLOPE = 2.0        # mm of height per mm: flank of the summit cone (~63 deg) down into the terrain
PEAK_MIN = 100.0        # m: a cell maximum this far above the bilinear value counts as a summit
BORDER_W = 1.0          # black border line width
BORDER_CELLS = max(1, round(BORDER_W / 2 / CELL))   # cells on each side of a border
MICRO_STATE = 8.0       # mm^2: smaller countries (San Marino, Vatican, Luxembourg, Brunei...) get no border ring
GRAT_ISLAND = 4.0       # mm^2: graticule lines cross islets up to this size (no dashes); larger land stops them
GRAT_MIN_LEN = 6.0      # mm: shorter graticule pieces (between islands, along a coast) are left out
GAP_CELLS = max(1, round(0.5 / CELL))               # 0.5 mm: lake outline, river width, label clearance
FLAT_ERR = 0.002        # mesh simplification: max deviation on flat faces (bottoms, ocean)
TERRAIN_ERR = 0.02      # ... on the relief (well below one 0.08 mm layer)
GRATICULE = 30.0        # deg, black lines on the ocean (seams are black anyway)

# water and lettering
LAKE_RECESS = 0.4       # lake surface below its shore level (flat) for lakes at LAKE_HIGH or more
LAKE_HIGH = 1000.0      # m: a lake whose shore lies lower goes down to the ocean surface (OCEAN_T): its floor is
#   printed in the ocean's blue layers (no extra tool change). Higher lakes (Victoria, Titicaca, Tibet): recess
#   LAKE_RECESS below the shore, blue modifier LAKE_BLUE deep on blue-set plates, land colour on white plates
LAKE_BLUE = 0.6         # mm: depth of the blue lake modifier below a high lake's surface (blue-set plates)
LAKE_MIN_AREA = 8.0     # mm^2 after LAKE_CLOSE / LAKE_OPEN (smaller lakes would be specks / pin holes)
LAKE_CLOSE = 3          # cells: per lake closing (the arms of a lake district merge into one clean shape)
LAKE_OPEN = 2           # cells: opening (narrower than ~1 mm: left out, a pit that narrow does not print)
# real surface elevation (m) of the lakes the map keeps: the DEM cannot give it (shore rings in rift valleys
# read 300-500 m too high, ETOPO1 has bathymetry under some lakes). Unlisted lakes: median of the shore ring.
LAKE_SURFACE_M = {"Lake Ladoga": 5, "Lake Erie": 174, "Lake Malawi": 500, "Lake Victoria": 1134, "Lake Baikal": 456,
                  "Lake Winnipeg": 217, "Great Slave Lake": 156, "Lake Ontario": 75, "Great Bear Lake": 156,
                  "Lago de Nicaragua": 32, "Lago Titicaca": 3812, "Cedar Lake": 253, "Lake Onega": 33,
                  "Lake Michigan": 176, "Lake Superior": 183, "Lake Huron": 176, "Lake Balkhash": 342,
                  "Lake Tanganyika": 773, "Lake Saimaa": 76, "Päijänne": 78, "Represa de Sobradinho": 392,
                  "Lake Volta": 85, "Bratsk Reservoir": 402, "Vilyuy Reservoir": 245, "Lake Eyre North": -15,
                  "Vänern": 44, "Issyk-Kul": 1607, "Lake of the Woods": 323, "Lake Winnipegosis": 254,
                  "Rybinsk Reservoir": 102, "Smallwood Reservoir": 471}
LAKE_MIN_AREA_PLAN = 3.0   # mm^2: lakes the partition keeps its seams out of (unchanged, same plates)
RIVER_DEPTH = 0.5       # groove depth
RIVER_MAX_RANK = 4      # Natural Earth scalerank <= this
INLAY_DEPTH = 0.6       # black inlay: top 0.6 mm, but not below Z_SPLIT (ocean: 0.4 mm)
STROKE = 0.5            # lettering: single-stroke font, one extrusion line wide (inlay: >= 0.45-0.5 for a 0.4 nozzle)
BLACK_MODE = "inlay"    # "inlay" | "groove" | "hybrid" | "overlay" (see module docstring)
GROOVE_W = 0.5          # engraved line width (2 cells)
GROOVE_DEPTH = 0.4
BLACK_MAX_Z = None      # hybrid: inlay where the surface is <= this (None: top of the lowland band)
LINE_KINDS = {1: "seam", 2: "border", 3: "lake", 4: "outline", 5: "graticule", 6: "text"}
CONDENSE = 0.78         # horizontal scale of the (wide) Hershey letters
NAME_CAPS = (7.0, 6.0, 5.0, 4.0, 3.5)   # cap heights (mm), largest that fits wins; min 3.5 (overlay test:
#   below that the nozzle tip rides over neighbouring strokes), a label that does not fit is left out
CODE_CAPS = (5.0, 4.0, 3.5)                  # ISO alpha-3, then alpha-2 (codes may cross river grooves)
CODE2_CAPS = (4.0, 3.5)
STEEP = 0.5             # mm height range in a ~1.5 mm window counts as steep (text would break up)
STEEP_WIN = int(round(1.5 / CELL)) | 1
STEEP_COST = 0.5        # mm of extra distance per % steep cells under a label

# connector link across seams (underside): pocket 17 x 6.5, square pin holes 3.5 x 3.5 at 3.0..6.5 mm
# from the seam (world_map_link.py)
POCKET_Z, PIN_Z = 1.1, 2.3              # bottom of link pocket, pin hole
WELD_CHAMFER = 1.0      # mm, 45 deg V groove under every seam (both plates) for welding; 0: off
WELD_FOOT = round(FIRST_LAYER + COARSE_LAYER, 3)   # 0.48: the chamfer starts this high; below it a foot slab
#   (own volume, full footprint) keeps narrow tips on the bed. Between foot and chamfer a channel stays open
#   to the seam side; joined plates: the two feet close the V from below (melt / trim them to weld)
WELD_GAP = 1.0          # mm: the groove stops this far from a link pocket
INSERT_D = 6.2          # M5 heat-set insert (4 mm long, outer ~7 mm): hole diameter
INSERT_DEPTH = 4.5      # blind hole from the flat underside (insert + 0.5 mm for the screw tip)
INSERT_OD = 7.0         # insert outer diameter (unconfirmed): keep-out for lines / grooves above
PANEL_T = 12.0          # back panel the M5x16 ISO 7046 screws pass through (see report)
NL = 16                 # max number of bottom levels (vertex key multiplier in region_mesh)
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


Z_MID = None if MID_LAYER is None else round(Z_SPLIT + np.ceil((elev_to_z(MID_ELEV) - Z_SPLIT) / LAYER) * LAYER, 3)
# (z_from, layer height) for Bambu layer_config_ranges
LAYER_RANGES = [(0.0, FIRST_LAYER), (FIRST_LAYER, COARSE_LAYER), (Z_SPLIT, LAYER)] + \
    ([] if Z_MID is None else [(Z_MID, MID_LAYER)])


def layer_tops(zmax, ranges=None):
    """Upper z of every layer up to zmax for a layer plan [(z_from, height)]."""
    ranges = LAYER_RANGES if ranges is None else ranges
    tops, z = [], 0.0
    while z < zmax - 1e-6:
        h = [hh for z0, hh in ranges if z0 <= z + 1e-6][-1]
        z = round(z + h, 4)
        tops.append(z)
    return np.array(tops)


def snap_layer(z):
    """Nearest layer boundary of LAYER_RANGES."""
    t = layer_tops(z + 1.0)
    return float(t[np.argmin(np.abs(t - z))])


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
    elev_mean = ndimage.map_coordinates(dem, [ri, ci], order=1, mode="nearest")
    elev = peak_elevation(dem, dlat, dlon, elev_mean) if PEAK_MODE == "max" else elev_mean

    feats = load_features("ne_50m_admin_0_countries.geojson")
    country = rasterize(list(enumerate(feats, start=1)))
    country[~inside] = 0
    names = ["ocean"] + [ft["properties"]["NAME"] for ft in feats]
    a3 = [""] + [ft["properties"]["ADM0_A3"] for ft in feats]
    return country, elev, elev_mean, names, a3, inside, lon, lat, feats


def peak_elevation(dem, dlat, dlon, elev_mean):
    """Summit-preserving elevation: the maximum of the DEM samples in each cell where it stands more than
    PEAK_MIN above the bilinear value and is the highest point within PEAK_TOP + 1 cell, widened to a
    cone (flat top PEAK_TOP radius, flanks PEAK_SLOPE) and merged with the bilinear terrain by max."""
    _, y = mbt_forward(np.zeros(len(dlat)), dlat)
    x180, _ = mbt_forward(np.full(len(dlat), 180.0), dlat)
    row = np.floor((Y0 - y * SCALE) / CELL).astype(np.int64)
    col = np.floor(((x180 * SCALE)[:, None] * (dlon / 180.0)[None, :] - X0) / CELL).astype(np.int64)
    rows = np.broadcast_to(row[:, None], col.shape)
    ok = (rows >= 0) & (rows < NR) & (col >= 0) & (col < NC)
    emax = np.full(NR * NC, -1e9, np.float32)
    np.maximum.at(emax, rows[ok] * NC + col[ok], dem[ok].astype(np.float32))
    emax = np.maximum(emax.reshape(NR, NC), elev_mean)
    rt = int(round(PEAK_TOP / CELL))
    disc = np.hypot(*np.mgrid[-rt - 1:rt + 2, -rt - 1:rt + 2]) <= rt + 1
    peak = (emax - elev_mean > PEAK_MIN) & (emax >= ndimage.maximum_filter(emax, footprint=disc))
    cone = np.where(peak, emax, -1e9).astype(np.float32)
    top = np.hypot(*np.mgrid[-rt:rt + 1, -rt:rt + 1]) <= rt + 0.01
    cone = ndimage.maximum_filter(cone, footprint=top)
    step = PEAK_SLOPE * CELL * E_MAX / RELIEF        # m per cell
    cross = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], bool)
    for i in range(int(np.ceil((emax - elev_mean).max() / step)) + 1):
        if i % 2:          # alternate 3x3 square (diagonal step sqrt 2) and cross: octagonal cone
            nxt = ndimage.maximum_filter(cone, size=3) - step * np.sqrt(2)
        else:
            nxt = ndimage.maximum_filter(cone, footprint=cross) - step
        cone = np.maximum(cone, nxt)
    return np.maximum(elev_mean, cone)


def _disk(r):
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return x * x + y * y <= r * r + 0.5


def _min_area(lakes, amin):
    lab, n = ndimage.label(lakes > 0)
    sizes = ndimage.sum(lakes > 0, lab, np.arange(1, n + 1)) * CELL * CELL
    return np.where(np.isin(lab, np.nonzero(sizes >= amin)[0] + 1), lakes, 0)


def water_rasters(land):
    """Lake id raster (only on land; per lake closed by LAKE_CLOSE and opened by LAKE_OPEN, then lakes under
    LAKE_MIN_AREA dropped), river cells (grooves), and the water mask the partition plans around (lakes of
    LAKE_MIN_AREA_PLAN as before, so the plates stay the same)."""
    raw = rasterize(list(enumerate(load_features("ne_50m_lakes.geojson"), start=1)))
    raw[~land] = 0
    plan = _min_area(raw, LAKE_MIN_AREA_PLAN)
    lakes = np.zeros_like(raw)
    pad = LAKE_CLOSE + LAKE_OPEN + 2
    for i, sl in enumerate(ndimage.find_objects(raw), start=1):
        if sl is None:
            continue
        sl = tuple(slice(max(a.start - pad, 0), a.stop + pad) for a in sl)
        m = raw[sl] == i
        if LAKE_CLOSE:
            m = ndimage.binary_closing(m, _disk(LAKE_CLOSE)) & land[sl]
        if LAKE_OPEN:
            m = ndimage.binary_opening(m, _disk(LAKE_OPEN))
        o = lakes[sl]
        o[m & (o == 0)] = i
    lakes = _min_area(lakes, LAKE_MIN_AREA)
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
    return lakes, rivers, (plan > 0) | (np.array(img, dtype=bool) & land & (plan == 0))


def cell_heights(land, elev, lakes, rivers):
    """Per-cell z plus lowered cells: lakes flat (shore below LAKE_HIGH: at the ocean surface, else
    LAKE_RECESS below the shore level), rivers as groove. Also {lake id: (shore elevation m, shore z, floor z,
    area mm^2)}."""
    z = np.where(land, elev_to_z(elev), OCEAN_T)
    low = np.full(z.shape, np.inf)
    levels = {}
    names = {i: ft["properties"].get("name") or "" for i, ft in enumerate(load_features("ne_50m_lakes.geojson"), 1)}
    for lid in np.unique(lakes[lakes > 0]):
        m = lakes == lid
        shore = ndimage.binary_dilation(m, iterations=2) & ~m & land & (lakes == 0)
        lvl = float(np.median(z[shore])) if shore.any() else BASE
        e = LAKE_SURFACE_M.get(names.get(int(lid), ""))
        if e is None:
            e = float(np.median(elev[shore])) if shore.any() else 0.0
            print(f"lake {lid} {names.get(int(lid), '')}: no surface elevation listed, shore median {e:.0f} m")
        e = float(e)
        z[m] = lvl
        low[m] = OCEAN_T if e < LAKE_HIGH else lvl - LAKE_RECESS
        levels[int(lid)] = (e, lvl, float(low[m][0]), float(m.sum() * CELL * CELL))
    low[rivers] = np.minimum(low[rivers], z[rivers] - RIVER_DEPTH)
    return z, low, levels


# --- plates ------------------------------------------------------------------
def _adjacency(lab):
    adj = {}
    for a, b in ((lab[:, :-1], lab[:, 1:]), (lab[:-1, :], lab[1:, :])):
        m = (a != b) & (a > 0) & (b > 0)
        for i, j in set(zip(a[m].tolist(), b[m].tolist())):
            adj.setdefault(i, set()).add(j)
            adj.setdefault(j, set()).add(i)
    return adj


def grid_proj(lo, la):
    x, y = mbt_forward(np.asarray(lo, float), np.asarray(la, float))
    return x * SCALE, y * SCALE


GRID = WP.Grid(grid_proj, to_px, X0, Y0, CELL, NR, NC)


def seam_length(lab):
    """Length (mm) of all edges between two different labels > 0, measured along the smoothed line."""
    u, v, _, _, W = raster_edges(lambda a, b: (a != b) & (a > 0) & (b > 0), lab)
    total = 0.0
    for nodes, _, closed in chain_edges(u, v):
        nodes = np.asarray(nodes)
        xy = np.column_stack([X0 + (nodes % W - 1) * CELL, Y0 - (nodes // W - 1) * CELL])
        total += shapely.LineString(smooth_chain(xy, closed)).length
    return total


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


def chain_edges(u, v, key=None):
    """Split the edge graph into polylines between nodes of degree != 2 (and nodes where the edge `key`
    changes), then the closed loops. Returns [(node ids, index of the first edge, closed)]."""
    adj = {}
    for i, (a, b) in enumerate(zip(u.tolist(), v.tolist())):
        adj.setdefault(a, []).append((b, i))
        adj.setdefault(b, []).append((a, i))
    if key is not None:                     # a key change splits the node: two dead ends
        key = np.asarray(key).tolist()
        for a, nb in list(adj.items()):
            if len(nb) == 2 and key[nb[0][1]] != key[nb[1][1]]:
                adj[a] = nb + [(-1, -1)]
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
            out.extend(walk(a, b, i) for b, i in nb if i >= 0 and not used[i])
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


def vector_lines(cond, rasters, owner, width_of, kind_of):
    """Black line network along raster cell edges as smoothed vector centrelines.
    owner: region raster, each line belongs to the regions on both sides; width_of / kind_of(cells a,
    cells b) -> line width / LINE_KINDS key per edge (constant along a chain: every label change on a
    side starts a new chain). Returns {region id: [(xy, width, kind)]}, max deviation from the raster (mm)."""
    u, v, ca, cb, W = raster_edges(cond, *rasters)
    own = np.pad(owner, 1).ravel()
    width, kind = width_of(ca, cb), kind_of(ca, cb)
    lines, dev = {}, 0.0
    oa, ob = own[ca], own[cb]
    key = (np.minimum(oa, ob).astype(np.int64) * 100000 + np.maximum(oa, ob)) * 10 + kind
    for nodes, i, closed in chain_edges(u, v, key):
        nodes = np.asarray(nodes)
        xy = np.column_stack([X0 + (nodes % W - 1) * CELL, Y0 - (nodes // W - 1) * CELL])
        p = smooth_chain(xy, closed)
        dev = max(dev, shapely.hausdorff_distance(shapely.LineString(xy), shapely.LineString(p)))
        for o in {int(own[ca[i]]), int(own[cb[i]])} - {0}:
            lines.setdefault(o, []).append((p, float(width[i]), int(kind[i])))
    return lines, dev


def buffer_lines(items):
    """Centreline items [(xy, width, kind)] -> one (multi)polygon of the black area."""
    by_w = {}
    for xy, w, _ in items:
        by_w.setdefault(w, []).append(xy)
    return shapely.union_all([MultiLineString(ls).buffer(w / 2, quad_segs=3) for w, ls in by_w.items()])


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


LABEL_PADS = os.path.join(OUT, "druck", "label_pads.json")   # world_map_labels.py --pads
PAD_TOL = 0.04          # mm: a pad is flat to +-this (half a fine layer) around its level
PAD_MAX = 0.5           # mm: max height change of a cell


def label_pads(z, ok):
    """Flatten the relief under country names that would not print on the rough surface (world_map_labels.py
    --pads writes LABEL_PADS: per pad the cells (global raster rows / cols), a weight per cell (1 under the
    name and its contact zone, fading to 0 outside) and a level). A cell moves towards [level +- PAD_TOL] by
    weight x the distance, at most PAD_MAX; lakes, rivers and ocean (not ok) stay. Returns z, pad count, max
    change."""
    if not os.path.exists(LABEL_PADS):
        return z, 0, 0.0
    with open(LABEL_PADS, encoding="utf-8") as fh:
        pads = json.load(fh)["pads"]
    z = z.copy()
    dmax = 0.0
    for p in pads:
        r, c, w = np.asarray(p["rows"]), np.asarray(p["cols"]), np.asarray(p["weights"], float)
        m = ok[r, c]
        r, c, w = r[m], c[m], w[m]
        z0 = z[r, c]
        d = np.clip(np.clip(z0, p["level"] - PAD_TOL, p["level"] + PAD_TOL) - z0, -PAD_MAX, PAD_MAX) * w
        z[r, c] = z0 + d
        dmax = max(dmax, float(np.abs(d).max()) if len(d) else 0.0)
    return z, len(pads), dmax


def corner_heights(land, z, low):
    """Corner = mean of the adjacent land cells (ocean: OCEAN_T), but never above an adjacent lowered
    (lake / river / groove) cell."""
    pz = np.pad(z, 1)
    pl = np.pad(land, 1).astype(float)
    zs = sum(pz[q] * pl[q] for q in QUAD)
    ns = sum(pl[q] for q in QUAD)
    zc = np.where(ns > 0, zs / np.maximum(ns, 1), OCEAN_T)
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


LETTER_GAP = 0.45       # mm: min clear gap between neighbouring letters / an accent and its letter (inlay: the
#   colour between two black strokes must stay one printable line, else the letters merge into a blob)


def _line_glyphs(text):
    """Per character of one text line: (letter strokes, accent strokes) in Hershey units (x from the glyph
    origin, y up from the baseline) and its advance width."""
    out = []
    for ch in text:
        base, mark = _ACCENT.get(ch, (ch, None))
        g = next(iter(_FONT.glyphs_for_text(base)))
        ox = -g.left_offset
        st = [[(ox + px, 9.0 - py) for px, py in s_] for s_ in g.strokes]
        mk = [[(ox + px, py) for px, py in s_] for s_ in _MARKS[mark]] if mark else []
        out.append((st, mk, g.char_width))
    return out


def _line_strokes(text, k=None):
    """Polylines of one text line (x right, y up, baseline 0) and its advance width; Hershey units, or mm
    for a scale k (mm per unit, CONDENSE applied): then letters are spaced and accents lifted so that the
    STROKE-wide lettering keeps LETTER_GAP between them."""
    x, out, prev = 0.0, [], []
    sx = 1.0 if k is None else k * CONDENSE
    sy = 1.0 if k is None else k
    for st, mk, adv in _line_glyphs(text):
        def place(strokes, dx, dy=0.0):
            return [[((x + dx + px) * sx if k is None else x * sx + dx + px * sx, py * sy + dy) for px, py in s_]
                    for s_ in strokes]
        if k is None:
            out += place(st, 0.0) + place(mk, 0.0)
            x += adv
            continue
        dx = 0.0
        body = place(st, dx)
        if prev and body:
            for _ in range(20):                  # push the letter right until it clears its left neighbours
                gap = MultiLineString(prev).distance(MultiLineString([s_ for s_ in body if len(s_) > 1])) - STROKE
                if gap >= LETTER_GAP - 1e-3:
                    break
                dx += LETTER_GAP - gap + 0.01
                body = place(st, dx)
        dy = 0.0
        acc = place(mk, dx)
        if acc and body:
            for _ in range(20):                  # lift the accent until it clears the letter
                gap = MultiLineString(body).distance(MultiLineString(acc)) - STROKE
                if gap >= LETTER_GAP - 1e-3:
                    break
                dy += LETTER_GAP - gap + 0.01
                acc = place(mk, dx, dy)
        out += body + acc
        prev = [s_ for s_ in body + acc if len(s_) > 1][-6:] or prev
        x += adv + dx / sx
    return out, x * sx


def text_shape(text, cap):
    """Lettering as a polygon (mm, strokes buffered to STROKE width), its occupancy raster and the stroke
    centrelines. Returns (geom, bitmap, strokes); geom / strokes are in a local frame whose bitmap pixel
    (0, 0) has its NW corner at (geom.bounds minx, maxy)."""
    k = cap / _CAP
    strokes = []
    for i, t in enumerate(text.split("\n")):
        st, w = _line_strokes(t, k)
        strokes += [[(px - w / 2, py - i * 1.75 * cap) for px, py in s_] for s_ in st if len(s_) > 1]
    geom = MultiLineString(strokes).buffer(STROKE / 2, quad_segs=3)
    minx, miny, maxx, maxy = geom.bounds
    img = Image.new("1", (int(np.ceil((maxx - minx) / CELL)) + 1, int(np.ceil((maxy - miny) / CELL)) + 1), 0)
    d = ImageDraw.Draw(img)
    for poly in getattr(geom, "geoms", [geom]):
        for j, ring in enumerate([poly.exterior, *poly.interiors]):
            xy = np.asarray(ring.coords)
            d.polygon([((x - minx) / CELL, (maxy - y) / CELL) for x, y in xy], fill=0 if j else 1, outline=1)
    return geom, np.array(img, bool), [np.asarray(s_, float) for s_ in strokes]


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
            geom, bm, strokes = cache[t, cap]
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
            off = np.array([X0 + c0 * CELL - minx, Y0 - r0 * CELL - maxy])
            shapes.append(((r0 + h // 2, c0 + w // 2), translate(geom, *off), [s_ + off for s_ in strokes]))
            placed.append((t.replace("\n", " "), cap))
            break
        else:
            skipped.append(name)
    return text, shapes, placed, skipped


INLAY_LABELS = os.path.join(OUT, "druck", "labels_inlay.json")   # world_map_labels.py --inlay


def inlay_labels(country, plate, feats):
    """The names of world_map_labels.py --inlay (rotations, two lines, codes; searched against the same free
    masks) in place_names' format: text raster, [((r, c), polygon, strokes)], placed, skipped."""
    with open(INLAY_LABELS, encoding="utf-8") as fh:
        doc = json.load(fh)
    text = np.zeros(country.shape, bool)
    shapes, placed = [], []
    for cid, o in doc["labels"].items():
        strokes = [np.asarray(s_, float) for s_ in o["strokes"]]
        geom = MultiLineString(strokes).buffer(STROKE / 2, quad_segs=3)
        img = Image.new("1", (NC, NR), 0)
        d = ImageDraw.Draw(img)
        for poly in getattr(geom, "geoms", [geom]):
            for j, ring in enumerate([poly.exterior, *poly.interiors]):
                c, r = to_px(*np.asarray(ring.coords).T)
                d.polygon(list(zip(c.tolist(), r.tolist())), fill=0 if j else 1, outline=1)
        m = np.array(img, bool)
        text |= m
        rr, cc = np.nonzero(m & (plate == o["plate"]))
        i = np.argmin(np.hypot(rr - rr.mean(), cc - cc.mean()))
        shapes.append(((int(rr[i]), int(cc[i])), geom, strokes))
        placed.append((o["text"], o["cap"]))
    named = {int(c) for c in doc["labels"]}
    skipped = [(feats[c - 1]["properties"].get("NAME_DE") or feats[c - 1]["properties"]["NAME"]).upper()
               for c in np.unique(country[country > 0]) if int(c) not in named]
    return text, shapes, placed, skipped


def _prism_one(poly, ztop, depth, floor):
    """One polygon's closed prism: (verts, faces, decal verts, decal faces) with local indices."""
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
    v = np.vstack([np.column_stack([pts, zs + 1.0]), np.column_stack([pts, np.maximum(zs - depth, floor)])])
    # walls along the outline of the triangulation itself (edges without a reverse twin)
    e = np.vstack([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]).astype(np.int64)
    k = e[:, 0] * m + e[:, 1]
    p, q = e[~np.isin(k, e[:, 1] * m + e[:, 0])].T
    f = np.vstack([t, t[:, ::-1] + m, np.column_stack([p + m, q + m, q]), np.column_stack([p + m, q, p])])
    return v, f, np.column_stack([pts, zs + 0.03]), t


def prism_mesh(geoms, ztop, depth, floor=0.0):
    """Closed prisms over the union of `geoms` (modifier): from `depth` below the surface (but not below
    `floor`) to 1 mm above. ztop: corner height raster (outlines densified so the bottom follows the
    relief) or a constant.
    Returns (verts, faces) and the covered surface lifted 0.03 mm as black preview decal.
    A polygon whose triangulation is not closed (near-coincident vertices, e.g. where letter strokes and lines
    meet) is snapped to a 1 um, then 10 um grid, then shrunk by 10 um, before giving up."""
    vs, fs, dv, df, n, nd = [], [], [], [], 0, 0
    # shrinking by 0.1 um splits rings that touch in one point (walls there would not be manifold)
    g = shapely.union_all(geoms).buffer(-1e-4, join_style="mitre", mitre_limit=2.0)
    todo = [(poly, 0) for poly in shapely.get_parts(g)]
    while todo:
        poly, tries = todo.pop()
        if shapely.get_type_id(poly) != 3 or poly.is_empty:          # polygons only
            continue
        v, f, pv, pf = _prism_one(poly, ztop, depth, floor)
        if not check_watertight(f):
            fix = [lambda q: shapely.set_precision(q, 1e-3), lambda q: shapely.set_precision(q, 1e-2),
                   lambda q: q.buffer(-0.01, join_style="mitre", mitre_limit=2.0)]
            if tries >= len(fix):
                raise AssertionError(f"inlay prism not watertight: {poly.wkt[:300]}")
            todo += [(q, tries + 1) for q in shapely.get_parts(fix[tries](poly))]
            continue
        vs.append(v)
        fs.append(f + n)
        n += len(v)
        dv.append(pv)
        df.append(pf + nd)
        nd += len(pv)
    if not vs:
        return None, None
    return ((np.vstack(vs).astype(np.float32), np.vstack(fs).astype(np.int32)),
            (np.vstack(dv).astype(np.float32), np.vstack(df).astype(np.int32)))


# --- watertight mesh of one region -------------------------------------------
NW, NE, SW, SE = 0, 1, 2, 3
WALLS = (((-1, 0), NE, NW), ((0, 1), SE, NE), ((1, 0), SW, SE), ((0, -1), NW, SW))   # outside right of P->Q


def region_mesh(mask, ztop, level, r0, c0, level_z=(0.0,), zoff=0.0):
    """Closed mesh of the cells in `mask` (sub-raster at global offset r0, c0).

    ztop: corner heights (global (NR+1, NC+1) array or scalar); level: per-cell bottom level (index into
    the ascending level_z, < NL) or None. Diagonal-only contacts get separate vertices (manifold).
    Returns verts, faces, top face -> cell index (rows, cols in the sub-raster) for colouring.
    """
    LEVEL_Z = list(level_z)
    assert len(LEVEL_Z) <= NL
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
    bkeys = np.concatenate([ck[k] * NL + lev for k in (NW, NE, SW, SE)])
    bu, binv = np.unique(bkeys, return_inverse=True)
    nt = len(tu)
    bo = dict(zip((NW, NE, SW, SE), np.split(binv + nt, 4)))

    def xy(keys):
        corner = keys // 2
        return X0 + (c0 - 1 + corner % (Cc + 1)) * CELL, Y0 - (r0 - 1 + corner // (Cc + 1)) * CELL
    tx, ty = xy(tu)
    bx, by = xy(bu // NL)
    verts = np.vstack([np.column_stack([tx, ty, zt.ravel()[tu // 2]]),
                       np.column_stack([bx, by, np.asarray(LEVEL_Z)[bu % NL]])])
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
            mid |= inside & (np.isin(kp * NL + lvl, bu) | np.isin(kq * NL + lvl, bu))
        simple = ~mid
        ks_p, ks_q, lo_s, up_s = kp[simple], kq[simple], lo[simple], up[simple]
        bp = np.searchsorted(bu, ks_p * NL + lo_s) + nt
        bq = np.searchsorted(bu, ks_q * NL + lo_s) + nt
        is_top = up_s == nlev
        up_p = np.where(is_top, np.searchsorted(tu, ks_p), 0)
        up_q = np.where(is_top, np.searchsorted(tu, ks_q), 0)
        st = ~is_top
        up_p[st] = np.searchsorted(bu, ks_p[st] * NL + up_s[st]) + nt
        up_q[st] = np.searchsorted(bu, ks_q[st] * NL + up_s[st]) + nt
        faces.append(np.column_stack([bp, bq, up_q]))
        faces.append(np.column_stack([bp, up_q, up_p]))
        extra = []
        for p_, q_, l_, u_ in zip(kp[mid].tolist(), kq[mid].tolist(), lo[mid].tolist(), up[mid].tolist()):
            colp = _column(p_, l_, u_, present, bidx, tidx, LEVEL_Z)
            colq = _column(q_, l_, u_, present, bidx, tidx, LEVEL_Z)
            extra.extend(_zipper(colp, colq))
        if extra:
            faces.append(np.array(extra))
    return verts.astype(np.float32), np.vstack(faces).astype(np.int32), top_cells


def _column(k, lo, up, present, bidx, tidx, LEVEL_Z):
    nlev = len(LEVEL_Z)
    col = [(LEVEL_Z[lo], bidx[k * NL + lo])]
    for lvl in range(lo + 1, min(up, nlev)):
        if k * NL + lvl in present:
            col.append((LEVEL_Z[lvl], bidx[k * NL + lvl]))
    col.append((1e9, tidx[k]) if up == nlev else (LEVEL_Z[up], bidx[k * NL + up]))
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


# --- black lines ------------------------------------------------------------------
def plate_lines(plate, country, lakes, lon, lat):
    """Black centrelines per plate: ocean seams, map outline, country borders (BORDER_W), lake shores (0.5 mm),
    GRATICULE lines on the ocean. Seams over land are drawn only where they follow a border.
    Returns {plate: [(xy, width, kind)]}, max deviation (mm)."""
    land = country > 0
    ids, cnt = np.unique(country[land], return_counts=True)
    micro = np.isin(country, ids[cnt * CELL ** 2 < MICRO_STATE])
    if micro.any():                                   # micro states take the nearest bigger neighbour's id
        _, (ir, ic) = ndimage.distance_transform_edt(micro | ~land, return_indices=True)
        country = np.where(micro, country[ir, ic], country)
    nlon = int(360 / GRATICULE)
    gi = np.clip(((lon + 180) // GRATICULE).astype(int), 0, nlon - 1)
    gj = np.clip(((lat - LAT_MIN) // GRATICULE).astype(int), 0, int((90 - LAT_MIN) / GRATICULE) - 1)
    grat = np.where(plate > 0, gj * nlon + gi + 1, 0)
    lab, n = ndimage.label(land)
    small = np.r_[False, ndimage.sum(land, lab, np.arange(1, n + 1)) * CELL ** 2 < GRAT_ISLAND][lab]
    wet = np.where(plate > 0, np.where(land, 1, 2), 0)
    grat_wet = np.where(plate > 0, np.where(land & ~small, 1, 2), 0)

    def cond(pa, ca, la, ga, wa, ta, pb, cb, lb, gb, wb, tb):
        # seams are black only over the ocean; on land a seam is a border line or invisible
        return (((pa == 0) != (pb == 0)) | ((pa > 0) & (pb > 0) & (wa == 2) & (wb == 2) & (pa != pb))
                | ((wa == 1) & (wb == 1) & (ca != cb))          # no lake outlines (lakes are pits / blue)
                | ((ta == 2) & (tb == 2) & (ga != gb)))
    pp, cp, lp, wp = (np.pad(r, 1).ravel() for r in (plate, country, lakes, wet))

    def kind(a, b):
        both = (wp[a] == 1) & (wp[b] == 1)
        return np.select([(pp[a] == 0) | (pp[b] == 0), both & (cp[a] != cp[b]), both & (lp[a] != lp[b]),
                          pp[a] != pp[b]], [4, 2, 3, 1], 5)

    def width(a, b):
        return np.where(kind(a, b) == 3, GAP_CELLS * CELL, BORDER_W)
    lines, dev = vector_lines(cond, (plate, country, lakes, grat, wet, grat_wet), plate, width, kind)
    for k, items in lines.items():                    # no graticule dashes between skerries / along coasts
        lines[k] = [it for it in items if it[2] != 5
                    or np.hypot(*np.diff(it[0], axis=0).T).sum() >= GRAT_MIN_LEN]
    return lines, dev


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


def _open_edges(v, f):
    """Short description of the non-manifold edges of a mesh (count, first positions in mm)."""
    e = np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]).astype(np.int64)
    und = np.sort(e, axis=1)
    u, cnt = np.unique(und, axis=0, return_counts=True)
    bad = u[cnt != 2]
    pts = [tuple(np.round(v[a], 1).tolist()) for a, _ in bad[:4]]
    return f"{len(bad)} edges not shared by 2 faces, e.g. at {pts}"


def plate_slice(plate, k, pad=1):
    sl = ndimage.find_objects((plate == k).astype(np.int8))[0]
    return tuple(slice(max(s.start - pad, 0), s.stop + pad) for s in sl)


def build_plate(plate, k, zc, level, level_z, paint, black, weld=None):
    """Watertight mesh of plate k (+ black inlay modifier and preview decal for the polygons `black`, + the
    weld foot slab "tv"/"tf" under the raised chamfer cells of `weld`).
    paint: material per cell (0 land, 1 ocean, 2 lake, 3 shore = ocean, own decimation patch)."""
    sl = plate_slice(plate, k)
    region = plate[sl] == k
    lz = np.asarray(level_z, np.float64)
    zb = fix_saddles(lz[np.where(region, level[sl], 0)], region,       # saddles seen from this plate alone
                     region & (lz[level[sl]] <= WELD_FOOT + WELD_CHAMFER + 1e-4)
                     & ((weld[sl] if weld is not None else False) | (lz[level[sl]] == 0)))
    lev = np.clip(np.searchsorted(np.round(lz, 4), np.round(zb, 4)), 0, len(lz) - 1)
    v, f, (tr, tc) = region_mesh(region, zc, np.where(region, lev, 0), sl[0].start, sl[1].start, level_z)
    assert check_watertight(f), f"plate {k} raw mesh not watertight ({_open_edges(v, f)})"
    v, f, flags = simplify(v, f, paint[sl][tr, tc].astype(np.int8), TERRAIN_ERR)
    flags[flags == 3] = 1                         # shore cells are ocean again in the output
    assert check_watertight(f), f"plate {k} not watertight after decimation ({_open_edges(v, f)})"
    obj = {"v": v, "f": f, "flags": flags}
    if weld is not None and WELD_FOOT > 0:
        raised = region & weld[sl] & (zb > 1e-4)
        if raised.any():                          # foot slab: raised chamfer cells + one cell into the solid
            fm = region & ndimage.binary_dilation(raised, np.ones((3, 3), bool))
            tv, tf, (fr, _) = region_mesh(fm, WELD_FOOT, np.zeros(fm.shape, np.int8), sl[0].start, sl[1].start)
            assert check_watertight(tf), f"plate {k} weld foot not watertight ({_open_edges(tv, tf)})"
            tv, tf, _ = simplify(tv, tf, np.zeros(len(fr), np.int8), FLAT_ERR, FLAT_ERR)
            assert check_watertight(tf), f"plate {k} weld foot not watertight after decimation"
            obj["tv"], obj["tf"] = tv, tf
    if black is not None and not black.is_empty:
        (obj["iv"], obj["if"]), (obj["dv"], obj["df"]) = prism_mesh([black], zc, INLAY_DEPTH, Z_SPLIT)
        assert check_watertight(obj["if"]), f"plate {k} line modifier not watertight"
    return obj


def lake_modifier(plate, k, lakes, high_ids, levels):
    """Blue modifier for the high lakes (>= LAKE_HIGH) of plate k: per lake a prism over its cells from
    LAKE_BLUE below its flat floor to 1 mm above it (above the floor there is only the shore, outside)."""
    vs, fs, n = [], [], 0
    sl = plate_slice(plate, k)
    for lid in high_ids:
        m = (lakes[sl] == lid) & (plate[sl] == k)
        if not m.any():
            continue
        r, c = np.nonzero(m)
        r, c = r + sl[0].start, c + sl[1].start
        x0, y1 = X0 + c * CELL, Y0 - r * CELL
        poly = shapely.union_all(shapely.box(x0, y1 - CELL, x0 + CELL, y1))
        mesh, _ = prism_mesh([poly], levels[lid][2], LAKE_BLUE)
        if mesh is None:
            continue
        v, f = mesh
        vs.append(v)
        fs.append(f + n)
        n += len(v)
    if not vs:
        return None
    v, f = np.vstack(vs).astype(np.float32), np.vstack(fs).astype(np.int32)
    assert check_watertight(f), f"plate {k} lake modifier not watertight"
    return v, f


def fix_saddles(zb, inside, free, rounds=50):
    """Remove 2x2 checkerboard bottoms (both cells of one diagonal deeper than both of the other):
    their walls would meet four to an edge. Free (chamfer) cells of the deep diagonal go up to the
    shallow pair, else free cells of the shallow pair go down. Outside cells count as infinitely deep."""
    zb = zb.astype(np.float64)
    for _ in range(rounds):
        z = np.where(inside, zb, np.inf)
        a, b, c, d = z[:-1, :-1], z[:-1, 1:], z[1:, :-1], z[1:, 1:]
        s1 = np.minimum(a, d) > np.maximum(b, c)
        s2 = np.minimum(b, c) > np.maximum(a, d)
        s = (s1 | s2) & (np.isfinite(a) | np.isfinite(d)) & (np.isfinite(b) | np.isfinite(c))
        if not s.any():
            break
        r, cc = np.nonzero(s)
        hi = np.where(s1[r, cc], 0, 1)
        lo_max = np.where(hi == 0, np.maximum(b, c)[r, cc], np.maximum(a, d)[r, cc])
        hi_min = np.where(hi == 0, np.minimum(a, d)[r, cc], np.minimum(b, c)[r, cc])
        new = np.full(zb.shape, np.inf)
        rais = np.full(zb.shape, -np.inf)
        offs = {0: ((0, 0), (1, 1)), 1: ((0, 1), (1, 0))}
        for h in (0, 1):
            m = hi == h
            hi_cells = [(r[m] + dr, cc[m] + dc) for dr, dc in offs[h]]
            lo_cells = [(r[m] + dr, cc[m] + dc) for dr, dc in offs[1 - h]]
            can = np.zeros(m.sum(), bool)
            for rr, c2 in hi_cells:
                ok = free[rr, c2] & inside[rr, c2]
                np.minimum.at(new, (rr[ok], c2[ok]), lo_max[m][ok])
                can |= ok
            for rr, c2 in lo_cells:
                ok = ~can & free[rr, c2] & inside[rr, c2]
                np.maximum.at(rais, (rr[ok], c2[ok]), hi_min[m][ok])
        dn = np.isfinite(new)
        zb[dn] = np.minimum(zb[dn], new[dn])
        up = np.isfinite(rais) & ~dn
        zb[up] = np.maximum(zb[up], np.minimum(rais[up], WELD_FOOT + WELD_CHAMFER))
    return zb.astype(np.float32)


def bottom_levels(plate, link_level, anchors):
    """Underside: weld chamfer along every seam (stepped 45 deg, stops WELD_GAP before link pockets),
    link pockets / pin holes, insert holes. Returns per-cell level index, level z list, chamfer mask."""
    zb = np.zeros(plate.shape, np.float32)
    weld = np.zeros(plate.shape, bool)
    if WELD_CHAMFER > 0:
        seam = line_cells(plate, plate > 0, 1)
        n = max(1, int(round(WELD_CHAMFER / CELL)))
        d = ndimage.distance_transform_cdt(~seam, metric="chessboard")
        weld = (d < n) & (plate > 0) & ~ndimage.binary_dilation(
            link_level > 0, iterations=int(round(WELD_GAP / CELL)) + 1)
        zb[weld] = WELD_FOOT + WELD_CHAMFER * (1 - d[weld] / n)
    zb[link_level == 1] = POCKET_Z
    zb[link_level == 2] = PIN_Z
    rr = INSERT_D / 2 / CELL
    for pts in anchors.values():
        for x, y in pts:
            c, r = to_px(x, y)
            r0, c0 = int(r - rr - 1), int(c - rr - 1)
            gr, gc = np.mgrid[r0:r0 + int(2 * rr) + 3, c0:c0 + int(2 * rr) + 3]
            m = np.hypot(gr + 0.5 - r, gc + 0.5 - c) <= rr
            zb[gr[m], gc[m]] = INSERT_DEPTH
    zb = fix_saddles(zb, plate > 0, (zb <= WELD_FOOT + WELD_CHAMFER + 1e-4) & (weld | (zb == 0)))
    level_z = sorted({round(float(z), 4) for z in np.unique(zb)})
    level = np.searchsorted(np.array(level_z, np.float32), np.round(zb, 4)).astype(np.int8)
    return level, level_z, weld


def split_items(items, zcell, zmax):
    """Centreline items -> (parts on ground <= zmax, parts above): lines split where they cross zmax,
    letter strokes go whole (by their highest point)."""
    low, high = [], []
    for xy, w, kind in items:
        c, r = to_px(xy[:, 0], xy[:, 1])
        z = zcell[np.clip(r.astype(int), 0, NR - 1), np.clip(c.astype(int), 0, NC - 1)]
        if kind == 6:
            (low if z.max() <= zmax else high).append((xy, w, kind))
            continue
        ok = z <= zmax
        cut = np.flatnonzero(np.diff(ok.astype(np.int8))) + 1
        start = 0
        for e in list(cut) + [len(xy)]:
            part = xy[max(start - 1, 0):e + 1] if start else xy[:e + 1]
            if len(part) >= 2:
                (low if ok[start] else high).append((part, w, kind))
            start = e
    return low, high


def rasterize_lines(items, px):
    img = Image.new("1", (NC, NR), 0)
    d = ImageDraw.Draw(img)
    for xy, _, _ in items:
        c, r = to_px(xy[:, 0], xy[:, 1])
        d.line(list(zip(c.tolist(), r.tolist())), fill=1, width=px)
    return np.array(img, bool)


def black_layers(items, zc, depth):
    """Layers (index into layer_tops) that hold black for inlay items: every 0.5 mm along a line the
    modifier spans max(surface - depth, Z_SPLIT) .. surface; a layer counts if its middle is inside."""
    if not items:
        return set()
    pts = np.vstack([np.asarray(shapely.segmentize(shapely.LineString(xy), 0.5).coords) for xy, _, _ in items])
    z = ndimage.map_coordinates(zc, [(Y0 - pts[:, 1]) / CELL, (pts[:, 0] - X0) / CELL], order=1)
    tops = layer_tops(float(z.max()) + 1)
    mids = (np.r_[0.0, tops[:-1]] + tops) / 2
    lo = np.searchsorted(mids, np.maximum(z - depth, Z_SPLIT))
    hi = np.searchsorted(mids, z)
    mark = np.zeros(len(mids) + 1, int)
    np.add.at(mark, lo, 1)
    np.add.at(mark, hi, -1)
    return set(np.flatnonzero(np.cumsum(mark)[:-1] > 0).tolist())


BLACK_MODES = ("inlay", "groove", "hybrid", "overlay")


def black_split(mode, items, zcell, zmax):
    """(inlay items, groove items) of one plate for a BLACK_MODE."""
    if mode == "inlay":
        return items, []
    if mode == "groove":
        return [], items
    if mode == "hybrid":
        return split_items(items, zcell, zmax)
    return [], []


AMS_SLOTS = ("black", "brown", "green", "blue")   # A1..A4; white plates: A4 = white


def colour_set(white, band_z):
    """AMS slots 1-4 (filament / extruder order) and colour layer ranges (z from, z to, colour) of a plate;
    black is the modifier. The user's AMS: A1 black, A2 brown, A3 green, A4 dark blue (white spool in A4 for
    the white-set plates)."""
    if white:
        return (list(AMS_SLOTS[:3]) + ["white"],
                [(0.0, band_z[0], "green"), (band_z[0], band_z[1], "brown"), (band_z[1], 99.0, "white")])
    return (list(AMS_SLOTS),
            [(0.0, OCEAN_T, "blue"), (OCEAN_T, band_z[0], "green"), (band_z[0], 99.0, "brown")])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--black-mode", default=BLACK_MODE, choices=BLACK_MODES)
    ap.add_argument("--plates", default="", help="only mesh these plate ids (comma list, test run)")
    ap.add_argument("--render-only", action="store_true", help="partition, lines, names, anchors, then only the "
                    "overview and top-view renders (no meshes, no exports)")
    args = ap.parse_args(argv)
    mode = args.black_mode
    only = {int(s) for s in args.plates.split(",") if s}
    tag = "" if (mode == BLACK_MODE and not only) else f"_{mode}" + ("_test" if only else "")
    t0 = time.time()

    def log(msg):
        print(f"[{time.time() - t0:6.0f} s] {msg}", flush=True)
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(RENDERS, exist_ok=True)
    country, elev, elev_mean, names, a3, inside, lon, lat, feats = build_rasters()
    country = WP.fix_land(country, inside, CELL)
    land = country > 0
    ocean = inside & ~land
    high = land & (elev > BAND_ELEV[1])
    log(f"rasters {NC}x{NR}, PEAK_MODE {PEAK_MODE}")

    # partition
    steep_m = (ndimage.maximum_filter(elev, 9) - ndimage.minimum_filter(elev, 9)) > 600
    tiles, _ = WP.plan(GRID, lon, lat, land, ocean, high, steep_m, LAT_MIN)
    lakes, rivers, plan_water = water_rasters(land)
    tile, plate = WP.plate_raster(GRID, tiles, lon, lat, country, inside, elev=elev, water=plan_water,
                                  log=log)
    ids = [int(k) for k in np.unique(plate[plate > 0])]
    white = {k: bool(tiles[k - 1]["white"]) for k in ids}
    log(f"plan: {len(ids)} plates, white plates {[k for k in ids if white[k]]}")

    # heights, lines, names
    lake = lakes > 0
    zcell, low, lake_levels = cell_heights(land, elev, lakes, rivers)
    band_z = [snap_layer(float(elev_to_z(e))) for e in BAND_ELEV]
    lines, dev = plate_lines(plate, country, lakes, lon, lat)
    wet_lines = rasterize_lines([it for v in lines.values() for it in v if it[2] in (1, 5)], 1)
    inland = ndimage.binary_erosion(land, iterations=2)
    log(f"black seam/graticule cells over land (>0.5 mm from the coast): {int((wet_lines & inland).sum())}")
    borders = line_cells(country, land, BORDER_CELLS) | line_cells(plate, plate > 0, BORDER_CELLS)
    coast = land & ndimage.binary_dilation(~land)
    free = land & ~ndimage.binary_dilation(borders | lake | rivers | coast, iterations=GAP_CELLS)
    free_code = land & ~ndimage.binary_dilation(borders | lake, iterations=GAP_CELLS)
    steep = (ndimage.maximum_filter(zcell, STEEP_WIN) - ndimage.minimum_filter(zcell, STEEP_WIN)) > STEEP
    text, shapes, placed, skipped = place_names(country, feats, free, free_code, steep)
    if mode == "inlay" and os.path.exists(INLAY_LABELS):
        text, shapes, placed, skipped = inlay_labels(country, plate, feats)
    for (r, c), _, strokes in shapes:
        lines.setdefault(int(plate[r, c]), []).extend((s_, STROKE, 6) for s_ in strokes)
    log(f"lines: {sum(len(v) for v in lines.values())} centrelines, max deviation {dev:.2f} mm; "
        f"names {len(placed)}, skipped {len(skipped)}: {', '.join(skipped)}")
    # label pads (after the names and the steep mask, so world_map's own lines and anchors stay as they were)
    n_pad = 0
    if mode == "overlay":                        # the inlay follows the relief: no pads needed
        zcell, n_pad, d_pad = label_pads(zcell, land & ~lake & ~rivers)
    if n_pad:
        log(f"label pads: {n_pad} ({LABEL_PADS}), max height change {d_pad:.2f} mm")
    # black: grooves go into the heights, inlays become modifiers
    zmax_black = BLACK_MAX_Z if BLACK_MAX_Z is not None else band_z[0]
    inlay, groove = {}, []
    for k, items in lines.items():
        inlay[k], g_ = black_split(mode, items, zcell, zmax_black)
        groove += g_
    if groove:
        gm = rasterize_lines(groove, max(1, int(round(GROOVE_W / CELL)) - 1)) & (plate > 0)
        low = np.where(gm, np.minimum(low, zcell - GROOVE_DEPTH), low)
    zc = corner_heights(land, zcell, low)

    # underside: links, anchors, weld groove
    link_level, links = place_links(plate, np.zeros(plate.shape, bool))
    seams = WP.seam_edges(plate, tile, country, land)
    seam_len = {p: sum(v.values()) * CELL for p, v in seams.items()}
    keep = rasterize_lines([it for v in lines.values() for it in v], 1) | lake | rivers
    keep = ndimage.binary_dilation(keep, iterations=int(np.ceil((INSERT_OD / 2 + 1.0) / CELL)))
    allowed = np.zeros(plate.shape, bool)
    for k in ids:
        sl = plate_slice(plate, k)
        m = plate[sl] == k
        allowed[sl] |= m & (ndimage.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1] * CELL >= WP.ANCHOR_EDGE)
    anchors, area, anchored = WP.choose_anchors(GRID, plate, seam_len, allowed & ~keep)
    level, level_z, weld = bottom_levels(plate, link_level, anchors)
    log(f"links {len(links)}, anchors {sum(len(v) for v in anchors.values())} on {len(anchors)} plates, "
        f"bottom levels {level_z}")
    if args.render_only:
        info = plate_info(ids, plate, tile, tiles, white, country, land, ocean, high, names, feats, zcell, zc,
                          lines, seams, links, anchors, area, band_z, zmax_black, {})
        render_overview(plate, land, ocean, seams, tile, country, info, anchors, ids)
        render_top(plate, np.minimum(zcell, low), lakes, lake_levels, lines, info, band_z, mode)
        log("overview and top-view renders written")
        return

    # meshes
    # 3 = ocean cells touching land: their corners sit at land height (sloped coast cell). A patch of
    # their own keeps the decimation from fanning coast vertices out over the flat ocean (long ramps).
    shore = ocean & ndimage.binary_dilation(land, np.ones((3, 3), bool))
    paint = np.where(lake, 2, np.where(shore, 3, np.where(ocean, 1, 0))).astype(np.int8)
    objs = {}
    high_ids = [i for i, v in lake_levels.items() if v[0] >= LAKE_HIGH]
    for k in ids:
        if only and k not in only:
            continue
        black = buffer_lines(inlay[k]) if inlay.get(k) else None
        objs[k] = build_plate(plate, k, zc, level, level_z, paint, black, weld)
        mod = f", modifier {len(objs[k]['if'])}" if "if" in objs[k] else ""
        if not white[k]:                         # high lakes: blue modifier (same slot as the ocean)
            bl = lake_modifier(plate, k, lakes, high_ids, lake_levels)
            if bl is not None:
                objs[k]["bv"], objs[k]["bf"] = bl
                mod += f", blue lake modifier {len(bl[1])}"
        log(f"plate {k}: {len(objs[k]['f'])} triangles{mod}")

    info = plate_info(ids, plate, tile, tiles, white, country, land, ocean, high, names, feats, zcell, zc, lines,
                      seams, links, anchors, area, band_z, zmax_black, objs)
    checks = plate_checks(ids, info, objs, plate, zcell, level, level_z, anchors, lines, band_z)
    for k, c in checks.items():
        info[k]["checks"] = c
    names_l = {i: (ft["properties"].get("name") or ft["properties"].get("name_de") or "")
               for i, ft in enumerate(load_features("ne_50m_lakes.geojson"), start=1)}
    for k in ids:                                # lakes per plate: id, name, shore m, shore z, floor z, mm^2, high
        lk = np.unique(lakes[(plate == k) & (lakes > 0)])
        info[k]["lakes"] = [[int(i), names_l.get(int(i), ""), *[round(v, 3) for v in lake_levels[int(i)]],
                             lake_levels[int(i)][0] >= LAKE_HIGH] for i in lk]
    hi = [(k, l[1] or l[0], round(l[2])) for k in ids for l in info[k]["lakes"] if l[-1]]
    pit = max((l[3] - l[4], k, l[1] or l[0]) for k in ids for l in info[k]["lakes"]) if lake_levels else None
    log(f"lakes: {len(lake_levels)} (>= {LAKE_MIN_AREA} mm^2), high (>= {LAKE_HIGH:.0f} m, blue modifier / recess): "
        f"{hi}; deepest pit {pit}")
    write_outputs(tag, mode, ids, plate, tile, text, lake, rivers, lines, links, anchors, info, objs, band_z,
                  level_z, weld, lakes)
    n_ov = write_overlay_lines(tag, ids, lines, info, objs)
    log(f"overlay lines: {n_ov} plate files in exports/overlay_lines{tag}/")
    print_checks(checks, info)
    report(info, ids, plate, seams, seam_len, links, anchors, anchored, area, elev, elev_mean, land, high,
           white, country, names, feats, band_z, mode, zc, objs, log)
    if mode == BLACK_MODE:                       # the partition is the same in test runs
        render_overview(plate, land, ocean, seams, tile, country, info, anchors, ids)
    if not only:
        render_top(plate, np.minimum(zcell, low), lakes, lake_levels, lines, info, band_z, mode)
    log("done")


# --- per-plate data, estimates -------------------------------------------------------
OLD_RANGES = [(0.0, 0.2), (0.2, 0.2), (5.6, LAYER)]            # 0.2 base, 0.08 everywhere above
THIN_SHIFT = 3.0                                               # comparison: ocean 3 mm, everything 3 mm lower
THIN_RANGES = [(0.0, FIRST_LAYER), (FIRST_LAYER, COARSE_LAYER), (round(Z_SPLIT - 3.08, 3), LAYER)] + \
    ([] if Z_MID is None else [(Z_MID - THIN_SHIFT, MID_LAYER)])
TIME_OVERHEAD = 3.0     # s per layer (travel, z move, retracts)
TIME_FILL = 0.3         # printed fraction of a layer's area (15 % sparse infill + walls + skins, rough)
TIME_FLOW = 12.0        # mm^3/s effective
TIME_CHANGE = 80.0      # s per filament change (AMS swap + flush)
DENSITY = 1.24          # g/cm^3 PLA


def print_time(ztop_sorted, cell_area, ranges, changes=0):
    """Rough print time (h) of one plate: per layer overhead + printed volume of its cross-section."""
    tops = layer_tops(float(ztop_sorted[-1]), ranges)
    bot = np.r_[0.0, tops[:-1]]
    n_above = len(ztop_sorted) - np.searchsorted(ztop_sorted, (bot + tops) / 2)
    vol = (n_above * cell_area * (tops - bot)).sum() * TIME_FILL
    return (len(tops) * TIME_OVERHEAD + vol / TIME_FLOW + changes * TIME_CHANGE) / 3600, len(tops)


def plate_info(ids, plate, tile, tiles, white, country, land, ocean, high, names, feats, zcell, zc, lines,
               seams, links, anchors, area, band_z, zmax_black, objs):
    info = {}
    a = CELL * CELL
    for k in ids:
        sl = plate_slice(plate, k, 0)
        m = plate[sl] == k
        fits, rot, wh, cen = WP.plate_fit(GRID, m, sl[0].start, sl[1].start)
        neck, ins = WP.neck_width(m, CELL)
        cid, cnt = np.unique(country[sl][m & land[sl]], return_counts=True)
        land_a = float((m & land[sl]).sum() * a)
        top = feats[cid[np.argmax(cnt)] - 1]["properties"] if len(cid) else None
        label = (top.get("NAME_DE") or top["NAME"]) if top is not None and land_a > 0.1 * area[k] else "Meer"
        slots, ranges = colour_set(white[k], band_z)
        types = {}
        nbs = {}
        for (p, q), d in seams.items():
            if k in (p, q):
                o = q if p == k else p
                nbs[o] = round(sum(d.values()) * CELL, 1)
                for t, n in d.items():
                    types[t] = types.get(t, 0) + n * CELL
        tot = sum(types.values())
        main_t = max(types, key=types.get) if types else "-"
        stype = main_t if tot and types[main_t] >= 0.75 * tot else "mixed"
        zs = np.sort(zcell[sl][m].astype(np.float64))
        zmax = float(zs[-1])
        trans = sum(1 for z0, _, _ in ranges if z0 < zmax) - 1
        layers = {"inlay": len(black_layers(lines.get(k, []), zc, INLAY_DEPTH)), "groove": 0,
                  "hybrid": len(black_layers(black_split("hybrid", lines.get(k, []), zcell, zmax_black)[0],
                                             zc, INLAY_DEPTH)), "overlay": 0}
        changes = {md: trans + n for md, n in layers.items()}
        t_new, n_new = print_time(zs, a, LAYER_RANGES, changes["inlay"])
        t_old, n_old = print_time(zs, a, OLD_RANGES, changes["inlay"])
        t_thin, n_thin = print_time(zs - THIN_SHIFT, a, THIN_RANGES, changes["inlay"])
        lk = [lnk for lnk in links if k in lnk[0]]
        info[k] = {
            "id": k, "name": f"P{k:02d} {label}", "set": "white" if white[k] else "blue", "slots": slots,
            "colour_ranges": ranges, "tile_lonlat": tiles[k - 1]["ll"], "land_only": tiles[k - 1]["land_only"],
            "fits": bool(fits), "rotation_deg": round(float(rot), 2), "size_mm": [round(float(wh[0]), 1),
                                                                                  round(float(wh[1]), 1)],
            "bed_transform": WP.bed_transform(rot, cen).round(4).tolist(),
            "area_mm2": round(float(area[k])), "land_mm2": round(land_a), "ocean_mm2": round(float(
                (m & ocean[sl]).sum() * a)), "high_mm2": round(float((m & high[sl]).sum() * a), 1),
            "neck_mm": round(float(neck), 1), "inscribed_mm": round(float(ins), 1),
            "neighbours": {str(o): v for o, v in sorted(nbs.items())},
            "seam_types_mm": {t: round(v, 1) for t, v in types.items()}, "seam_type": stype,
            "links": len(lk), "inserts": [[round(x, 2), round(y, 2)] for x, y in anchors.get(k, [])],
            "max_z": round(zmax, 2), "black_layers": layers, "tool_changes": changes,
            "layers": {"now": n_new, "old_plan": n_old, "thin_ocean": n_thin},
            "print_h": {"now": round(t_new, 2), "old_plan": round(t_old, 2), "thin_ocean": round(t_thin, 2)},
        }
        if k in objs:
            info[k]["volume_cm3"] = round(volume(objs[k]["v"], objs[k]["f"]) / 1000, 1)
            info[k]["triangles"] = int(len(objs[k]["f"]))
    return info


# --- outputs -----------------------------------------------------------------------
def write_outputs(tag, mode, ids, plate, tile, text, lake, rivers, lines, links, anchors, info, objs, band_z,
                  level_z, weld, lake_id):
    arrays = {}
    for k in ids:
        M = np.array(info[k]["bed_transform"])
        items = lines.get(k, [])
        if items:
            xy = np.vstack([it[0] for it in items])
            arrays[f"P{k}_lxy"] = xy.astype(np.float32)
            arrays[f"P{k}_lbed"] = (xy @ M[:, :2].T + M[:, 2]).astype(np.float32)
            arrays[f"P{k}_lstart"] = np.cumsum([0] + [len(it[0]) for it in items]).astype(np.int64)
            arrays[f"P{k}_lw"] = np.array([it[1] for it in items], np.float32)
            arrays[f"P{k}_lkind"] = np.array([it[2] for it in items], np.int8)
        for key in ("v", "f", "flags", "iv", "if", "dv", "df", "bv", "bf", "tv", "tf"):
            if k in objs and key in objs[k]:
                arrays[f"P{k}_{key}"] = objs[k][key]
    meta = {"black_mode": mode, "peak_mode": PEAK_MODE, "band_elev_m": BAND_ELEV, "band_z": band_z,
            "ocean_t": OCEAN_T, "base": BASE, "z_split": Z_SPLIT, "layer_ranges": LAYER_RANGES,
            "inlay_depth": INLAY_DEPTH, "groove": [GROOVE_W, GROOVE_DEPTH], "weld_chamfer": WELD_CHAMFER, "weld_foot": WELD_FOOT,
            "lake": {"high_m": LAKE_HIGH, "recess": LAKE_RECESS, "blue_depth": LAKE_BLUE, "min_area": LAKE_MIN_AREA,
                     "plate_lakes": "[id, name, shore m, shore z, floor z, mm^2, high] (lake_id raster)"},
            "level_z": level_z, "insert": {"d": INSERT_D, "depth": INSERT_DEPTH, "od": INSERT_OD},
            "line_kinds": LINE_KINDS, "plates": {str(k): info[k] for k in ids},
            "frames": "meshes / lxy: global map mm (x right, y up, origin at 0 deg / equator); lbed: bed mm via "
                      "bed_transform (2x3, rotate then shift so the plate is centred on the 256 mm bed); "
                      "polyline i = l*[lstart[i]:lstart[i+1]], width lw[i], kind lkind[i] (line_kinds)"}
    np.savez_compressed(os.path.join(OUT, f"plates{tag}.npz"), **arrays, meta=json.dumps(meta),
                        plate_raster=plate.astype(np.int16), tile_raster=tile.astype(np.int16), text=text,
                        lake=lake, lake_id=lake_id.astype(np.int16), rivers=rivers, weld=weld,
                        links=np.array([(x, y, 0 if ax == "x" else 1) for _, x, y, ax in links]),
                        anchors=np.array([(k, x, y) for k, pts in anchors.items() for x, y in pts]),
                        outline=outline_mm(), extent=np.array([X0, X0 + NC * CELL, Y0 - NR * CELL, Y0]))
    with open(os.path.join(OUT, f"plates{tag}.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1, ensure_ascii=False)
    write_mounts(tag, anchors, info)


def plate_checks(ids, info, objs, plate, zcell, level, level_z, anchors, lines, band_z):
    """Per meshed plate: watertight, bed fit (WP.BED_MAX), colours used (incl. black), inserts on a flat
    underside with >= 1.4 mm above the hole, nothing of the weld chamfer / pockets on the top (no up-facing
    face below the ocean surface), black line length."""
    zb = np.asarray(level_z, np.float32)[level]
    out = {}
    for k in ids:
        if k not in objs:
            continue
        v, f = objs[k]["v"], objs[k]["f"]
        sl = plate_slice(plate, k)
        m = plate[sl] == k
        zs = zcell[sl][m]
        used = [name for z0, z1, name in info[k]["colour_ranges"]
                if (((zs > z0 + 1e-4) | (z0 <= 0)) & (zs <= z1 + 1e-4)).any()]
        items = lines.get(k, [])
        black = sum(float(np.hypot(*np.diff(xy, axis=0).T).sum()) for xy, _, _ in items)
        if items:
            used.append("black")
        n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        up = n[:, 2] > 0.3 * np.linalg.norm(n, axis=1)
        top_min = float(v[f[up]][:, :, 2].min())
        ins = []
        for x, y in anchors.get(k, []):
            c, r = to_px(x, y)
            gr, gc = np.mgrid[int(r) - 8:int(r) + 9, int(c) - 8:int(c) + 9]
            d = np.hypot(gr + 0.5 - r, gc + 0.5 - c) * CELL
            ring = (d > INSERT_D / 2 + 0.3) & (d <= INSERT_OD / 2 + 1.0)
            disk = d <= INSERT_OD / 2 + 1.0
            flat = bool((zb[gr[ring], gc[ring]] == 0).all() and (plate[gr[disk], gc[disk]] == k).all())
            skin = float(zcell[gr[disk], gc[disk]].min() - INSERT_DEPTH)
            ins.append({"xy": [round(x, 2), round(y, 2)], "flat": flat, "skin_mm": round(skin, 2),
                        "ok": flat and skin >= 1.4})
        out[k] = {"watertight": bool(check_watertight(f)), "fits": bool(info[k]["fits"]),
                  "size_mm": info[k]["size_mm"], "colours": used, "n_colours": len(used),
                  "top_min_z": round(top_min, 2), "back_only": top_min >= OCEAN_T - 0.05,
                  "inserts": ins, "black_mm": round(black)}
    return out


def print_checks(checks, info):
    print("\n=== plate checks ===")
    print(" id  set    size mm      fits wt  col  colours                       ins (skin mm)   back  black mm")
    bad = []
    for k, c in checks.items():
        ins = " ".join(f"{i['skin_mm']:.1f}{'' if i['ok'] else '!'}" for i in c["inserts"]) or "-"
        print(f"{k:3d}  {info[k]['set']:5s}  {c['size_mm'][0]:5.0f}x{c['size_mm'][1]:<5.0f}  "
              f"{'y' if c['fits'] else 'N'}    {'y' if c['watertight'] else 'N'}   {c['n_colours']}    "
              f"{'/'.join(c['colours']):28s}  {ins:14s}  {'y' if c['back_only'] else 'N'}     {c['black_mm']:6d}")
        if not (c["fits"] and c["watertight"] and c["n_colours"] <= 4 and c["back_only"]
                and all(i["ok"] for i in c["inserts"])):
            bad.append(k)
    print(f"checks: {'all plates ok' if not bad else 'PROBLEMS on ' + str(bad)} (bed limit {WP.BED_MAX:.0f} mm)")


def write_overlay_lines(tag, ids, lines, info, objs):
    """Black lines per plate for the non-planar overlay pass (gcode_overlay.add_overlay), one JSON file per
    plate: exports/overlay_lines{tag}/P01.json ...
    {"plate": k, "name", "frame": ..., "local_bbox": [0, 0, w, h], "bed_transform": 2x3,
     "polylines": [{"kind": seam|border|lake|outline|graticule|text, "width": mm, "closed": bool,
                    "xy": [[x, y], ...]}, ...]}
    Frame "plate-local": the plate as it lies on the bed (bed_transform rotation applied), origin at the
    lower left corner of the plate mesh's XY bbox, mm. So the bed coordinates of a slice are
    to_bed(xy, placement_from_bbox(local_bbox, object_bboxes(gcode_3mf, plate)[name])). Seam and outline
    lines are centred on the plate edge (half their width lies outside the plate)."""
    d = os.path.join(OUT, f"overlay_lines{tag}")
    os.makedirs(d, exist_ok=True)
    n = 0
    for k in ids:
        if k not in objs:
            continue
        M = np.array(info[k]["bed_transform"])
        vb = objs[k]["v"][:, :2] @ M[:, :2].T + M[:, 2]
        lo, hi = vb.min(0), vb.max(0)
        polys = []
        for xy, w, kind in lines.get(k, []):
            p = xy @ M[:, :2].T + M[:, 2] - lo
            polys.append({"kind": LINE_KINDS[kind], "width": round(float(w), 3),
                          "closed": bool(len(xy) > 2 and np.allclose(xy[0], xy[-1])),
                          "xy": np.round(p, 3).tolist()})
        doc = {"plate": k, "name": info[k]["name"], "frame": "plate-local mm, see world_map.write_overlay_lines",
               "local_bbox": [0.0, 0.0, round(float(hi[0] - lo[0]), 3), round(float(hi[1] - lo[1]), 3)],
               "bed_transform": info[k]["bed_transform"], "slots": info[k]["slots"], "polylines": polys}
        with open(os.path.join(d, f"P{k:02d}.json"), "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False)
        n += 1
    return n


def write_mounts(tag, anchors, info):
    """Insert positions for a drilling template: CSV (global mm, and from the outline's lower left) + DXF
    (map outline, plate outlines not included, Ø5.5 holes + Ø10 countersink circles, labels)."""
    import ezdxf
    ol = outline_mm()
    x_left, y_bot = ol[:, 0].min(), ol[:, 1].min()
    flat = [(k, x, y) for k in sorted(anchors) for x, y in anchors[k]]
    rows = [(i, k, x, y) for i, (k, x, y) in enumerate(flat, 1)]
    with open(os.path.join(OUT, f"plates_mounts{tag}.csv"), "w", encoding="utf-8") as fh:
        fh.write("insert;plate;x_mm;y_mm;x_from_left_mm;y_from_bottom_mm\n")
        for i, k, x, y in rows:
            fh.write(f"{i};{info[k]['name']};{x:.2f};{y:.2f};{x - x_left:.2f};{y - y_bot:.2f}\n")
    doc = ezdxf.new(units=4)                        # mm
    msp = doc.modelspace()
    msp.add_lwpolyline((ol - [x_left, y_bot]).tolist(), close=True)
    for i, k, x, y in rows:
        p = (x - x_left, y - y_bot)
        msp.add_circle(p, 2.75)
        msp.add_circle(p, 5.0)
        msp.add_text(f"{i} P{k:02d}", height=4).set_placement((p[0] + 6, p[1] + 2))
    doc.saveas(os.path.join(OUT, f"plates_mounts{tag}.dxf"))


def report(info, ids, plate, seams, seam_len, links, anchors, anchored, area, elev, elev_mean, land, high,
           white, country, names, feats, band_z, mode, zc, objs, log):
    a = CELL * CELL
    p = print
    p("\n=== plates ===")
    p(" id  name                     set    size mm (rot)        area   neck  seams        links ins  "
      "white_lost  maxz")
    for k in ids:
        i = info[k]
        p(f"{k:3d}  {i['name'][:24]:24s} {i['set']:5s}  {i['size_mm'][0]:5.0f} x {i['size_mm'][1]:5.0f} "
          f"({i['rotation_deg']:5.1f})  {i['area_mm2']:6d}  {i['neck_mm']:5.1f}  {i['seam_type']:11s}  "
          f"{i['links']:3d}  {len(i['inserts'])}  {0 if white[k] else i['high_mm2']:9.1f}  {i['max_z']:5.2f}")
    bad = [k for k in ids if not info[k]["fits"]]
    wet_white = [k for k in ids if white[k] and info[k]["ocean_mm2"] > 0]
    p(f"bed fit: {'all' if not bad else 'NOT ' + str(bad)}; white plates with ocean: {wet_white or 'none'}")
    p(f"min neck {min(info[k]['neck_mm'] for k in ids):.1f} mm (plate "
      f"{min(ids, key=lambda k: info[k]['neck_mm'])}), largest {max(ids, key=lambda k: area[k])} "
      f"({max(area.values()):.0f} mm^2), smallest {min(ids, key=lambda k: area[k])} ({min(area.values()):.0f} mm^2)")
    # seams
    new_len = seam_length(plate)
    old = os.path.join(OUT, "pieces.npz")
    if os.path.exists(old):
        d = np.load(old)
        pr, tr = d["piece_raster"].astype(np.int32), d["tile_raster"].astype(np.int32)
        comb = np.where(pr > 0, pr, np.where(tr > 0, tr + 10000, 0))
        old_all, old_nocoast = seam_length(comb), seam_length(np.where(pr > 0, pr, 0)) + seam_length(tr)
        p(f"seam length (smoothed lines): now {new_len:.0f} mm; old layout {old_all:.0f} mm incl. coastlines "
          f"(land/ocean were separate prints), {old_nocoast:.0f} mm without")
    else:
        p(f"seam length (smoothed lines): now {new_len:.0f} mm")
    types = {}
    for d_ in seams.values():
        for t, n in d_.items():
            types[t] = types.get(t, 0) + n * CELL
    p("seam types (raster edges, mm):", {t: round(v) for t, v in types.items()})
    linked = {tuple(sorted(lnk[0])) for lnk in links}
    nolink = [s for s in seams if s not in linked]
    p(f"links {len(links)}; seams without link: {nolink or 'none'}")
    per = {}
    for lnk in links:
        per[tuple(sorted(lnk[0]))] = per.get(tuple(sorted(lnk[0])), 0) + 1
    p("links per seam (pair: links / seam mm):",
      ", ".join(f"{a_}-{b_}: {per.get((a_, b_), 0)}/{seam_len[(a_, b_)]:.0f}" for a_, b_ in sorted(seams)))
    # white
    lost = {}
    for k in ids:
        if not white[k]:
            m = (plate == k) & high
            for cid, n in zip(*np.unique(country[m], return_counts=True)):
                pr_ = feats[cid - 1]["properties"]
                nm = pr_.get("NAME_DE") or pr_["NAME"]
                lost[nm] = lost.get(nm, 0) + n * a
    tot_high = high.sum() * a
    p(f"white (> {BAND_ELEV[1]:.0f} m) area {tot_high:.0f} mm^2, on white plates "
      f"{sum(info[k]['high_mm2'] for k in ids if white[k]):.0f}, printed brown on blue plates "
      f"{sum(lost.values()):.0f}:",
      ", ".join(f"{n} {v:.0f}" for n, v in sorted(lost.items(), key=lambda t: -t[1]) if v >= 1))
    hm = land & (elev_mean > BAND_ELEV[1])
    p(f"PEAK_MODE {PEAK_MODE}: white area {tot_high:.0f} mm^2 vs mean {hm.sum() * a:.0f}; "
      f"max elevation {elev[land].max():.0f} m (mean {elev_mean[land].max():.0f}), max z {zc.max():.2f} mm")
    for nm, (lo, la) in {"Everest": (86.925, 27.988), "Kilimanjaro": (37.353, -3.076),
                         "Mont Blanc": (6.865, 45.833), "Aconcagua": (-70.011, -32.653)}.items():
        x, y = mbt_forward(np.array([lo]), np.array([la]))
        c, r = to_px(x[0] * SCALE, y[0] * SCALE)
        w = np.s_[int(r) - 4:int(r) + 5, int(c) - 4:int(c) + 5]          # +- 1 mm
        p(f"  {nm}: printed {elev[w].max():.0f} m (z {elev_to_z(elev[w].max()):.2f}), mean mode "
          f"{elev_mean[w].max():.0f} m")
    # anchors
    n_ins = sum(len(v) for v in anchors.values())
    p(f"anchors: {n_ins} inserts on {len(anchors)} plates:",
      "; ".join(f"P{k:02d}: " + ", ".join(f"({x:.0f}, {y:.0f})" for x, y in v) for k, v in sorted(anchors.items())))
    held = {k: sum(v for (a_, b_), v in seam_len.items()
                   if (a_ == k and b_ in anchored) or (b_ == k and a_ in anchored)) for k in ids if k not in anchored}
    p("unanchored plates, seam to anchored plates (mm):", ", ".join(f"P{k:02d} {v:.0f}" for k, v in held.items()))
    # thickness, layers, time
    p(f"thickness: ocean {OCEAN_T}, land at sea level {BASE}, max {zc.max():.2f}; Z_SPLIT {Z_SPLIT}; "
      f"layer ranges {LAYER_RANGES}; weld chamfer {WELD_CHAMFER} -> {OCEAN_T - WELD_CHAMFER:.1f} mm left on "
      f"the ocean ({OCEAN_T - WELD_CHAMFER - GROOVE_DEPTH:.1f} under a groove line); link pin hole leaves "
      f"{OCEAN_T - PIN_Z:.1f}; insert hole leaves {OCEAN_T - INSERT_DEPTH:.1f} (ocean)")
    tot = {key: sum(info[k]["print_h"][key] for k in ids) for key in ("now", "old_plan", "thin_ocean")}
    lay = {key: sum(info[k]["layers"][key] for k in ids) for key in ("now", "old_plan", "thin_ocean")}
    p(f"layers (sum over plates) now {lay['now']}, old plan (0.2 base, 0.08 above) {lay['old_plan']}, "
      f"thin ocean {lay['thin_ocean']}; rough print time h: now {tot['now']:.0f}, old plan {tot['old_plan']:.0f}, "
      f"3 mm thinner {tot['thin_ocean']:.0f}")
    vol_extra = sum(area.values()) * THIN_SHIFT / 1000
    p(f"extra solid volume vs 3 mm thinner: {vol_extra:.0f} cm^3, as printed (x{TIME_FILL}) "
      f"~{vol_extra * TIME_FILL * DENSITY:.0f} g")
    if objs:
        vol = sum(volume(o["v"], o["f"]) for o in objs.values()) / 1000
        ntri = sum(len(o["f"]) for o in objs.values())
        p(f"meshes: {len(objs)} plates, solid volume {vol:.0f} cm^3, triangles {ntri}")
    # black modes
    p("BLACK_MODE  black layers (sum, max per plate)  tool changes (sum, max per plate)")
    for md in BLACK_MODES:
        bl = [info[k]["black_layers"][md] for k in ids]
        tc = [info[k]["tool_changes"][md] for k in ids]
        p(f"  {md:8s}  {sum(bl):5d} {max(bl):4d}          {sum(tc):5d} {max(tc):4d}")
    p(f"screws: M5x16 ISO 7046 (16 incl. head) through a {PANEL_T:.0f} mm back panel -> "
      f"{16 - PANEL_T:.1f} mm in the 4 mm insert (hole depth {INSERT_DEPTH})")


def render_overview(plate, land, ocean, seams, tile, country, info, anchors, ids):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    rgb = np.ones(plate.shape + (3,))
    for k in ids:
        m = plate == k
        base = np.array([0.93, 0.93, 0.93]) if info[k]["set"] == "white" else np.array([0.80, 0.88, 0.97])
        rgb[m] = base
        rgb[m & land] = base * 0.75 + np.array([0.1, 0.15, 0.0])
    st = np.zeros(plate.shape, np.int8)
    for sa, sb in ((np.s_[:, :-1], np.s_[:, 1:]), (np.s_[:-1, :], np.s_[1:, :])):
        pa, pb = plate[sa], plate[sb]
        mm = (pa != pb) & (pa > 0) & (pb > 0)
        typ = np.where(land[sa] & land[sb], np.where(country[sa] != country[sb], 1, 3),
                       np.where(land[sa] | land[sb], 5, np.where(tile[sa] != tile[sb], 2, 4)))
        st[sa][mm] = typ[mm]
        st[sb][mm] = typ[mm]
    st = ndimage.grey_dilation(st, size=5)
    cols = {1: (0.85, 0.1, 0.1), 2: (0.0, 0.0, 0.0), 3: (0.95, 0.55, 0.0), 4: (0.5, 0.0, 0.7),
            5: (0.0, 0.65, 0.75)}
    for t, c in cols.items():
        rgb[(st == t) & (plate > 0)] = c
    rgb[plate == 0] = 1.0
    ext = [X0, X0 + NC * CELL, Y0 - NR * CELL, Y0]
    fig, ax = plt.subplots(figsize=(26, 11.5), dpi=80)
    ax.imshow(rgb, extent=ext, interpolation="nearest")
    for k in ids:
        i = info[k]
        r, c = np.nonzero(plate[::4, ::4] == k)
        x, y = X0 + (c.mean() * 4 + 2) * CELL, Y0 - (r.mean() * 4 + 2) * CELL
        for ax_, ay_ in anchors.get(k, []):       # keep the label off the insert marker
            if abs(ax_ - x) < 25 and abs(ay_ - y) < 14:
                y = ay_ + 16 if ay_ + 16 + 10 < r.min() * -4 * CELL + Y0 else ay_ - 16
        txt = f"P{k:02d} {'WEISS' if i['set'] == 'white' else 'blau'}\n{i['size_mm'][0]:.0f}x{i['size_mm'][1]:.0f}"
        txt += f" ({i['rotation_deg']:.0f}°)" if abs(i["rotation_deg"]) > 0.5 else ""
        txt += f"\n{i['seam_type']}"
        ax.text(x, y, txt, ha="center", va="center", fontsize=9, weight="bold",
                bbox=dict(fc="white" if i["set"] == "blue" else "#ffe9a8", ec="0.3", alpha=0.85))
    for k, pts in anchors.items():
        for x, y in pts:
            ax.plot(x, y, "o", ms=11, mfc="#e8002d", mec="black", mew=1.5, zorder=10)   # above the labels
    ax.plot(*outline_mm().T, "k-", lw=1)
    handles = [Line2D([], [], color=c, lw=4) for c in cols.values()] + \
        [Line2D([], [], ls="", marker="o", ms=10, mfc="#e8002d", mec="black")]
    ax.legend(handles, ["Naht: Landesgrenze (schwarze Grenzlinie)", "Naht: Gradnetz (Meer, schwarz)",
                        "Naht: unsichtbar (Land, keine Linie)",
                        "Naht: Ecke (gerade abgeschnitten) / Meer", "Naht: Küste (unsichtbar)", "M5-Einschmelzmutter"],
              loc="upper left", fontsize=11)
    n_ins = sum(len(v) for v in anchors.values())
    ax.set_title(f"Weltkarte: {len(ids)} Platten (gelb beschriftet = weißer Satz grün/braun/weiß/schwarz, "
                 f"sonst blau/grün/braun/schwarz), {n_ins} Einschmelzmuttern", fontsize=14)
    ax.set_axis_off()
    fig.tight_layout()
    fig.savefig(os.path.join(RENDERS, "plates_overview.png"))
    plt.close(fig)


TOP_COLOURS = {"green": "#5E8C4A", "brown": "#B08A5A", "white": "#F4F4F2", "blue": "#1E4A73", "black": "#161616",
               "lake": "#3A7CC0"}
TOP_CROPS = {"europa": (-12.0, 42.0, 34.0, 62.0), "suedostasien": (92.0, 132.0, -12.0, 24.0),
             "anden": (-84.0, -56.0, -40.0, 0.0), "skandinavien": (4.0, 40.0, 54.0, 71.0),
             "grosse_seen": (-95.0, -72.0, 40.0, 52.0), "ostafrika": (27.0, 38.0, -10.0, 4.0),
             "baikal": (98.0, 114.0, 48.0, 58.0)}


def render_top(plate, zcell, lakes, lake_levels, lines, info, band_z, mode, px_full=8, px_crop=24):
    """Top view as printed: per plate its AMS colours by the printed surface height `zcell` (blue set /
    white set; lake floors and river grooves at their own height), high lakes blue on blue-set plates, a light
    hillshade (pits show their walls), all black lines and lettering at their real widths (inlay/groove/overlay
    all look the same from above). Full map + TOP_CROPS close-ups -> renders/world_map_plates_top*.png."""
    def hexrgb(h):
        return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float)
    rgb = np.ones(plate.shape + (3,)) * 255
    for k, i in info.items():
        m = plate == k
        for z0, _, name in i["colour_ranges"]:
            rgb[m & ((zcell > z0 + 1e-4) | (z0 == 0))] = hexrgb(TOP_COLOURS[name])
    high = [i for i, v in lake_levels.items() if v[0] >= LAKE_HIGH]
    blue_set = [k for k, i in info.items() if any(c[2] == "blue" for c in i["colour_ranges"])]
    rgb[np.isin(lakes, high) & np.isin(plate, blue_set)] = hexrgb(TOP_COLOURS["blue"])
    gy, gx = np.gradient(zcell.astype(float), CELL)
    shade = np.clip(1 + 0.35 * (-gx + gy) / np.sqrt(1 + gx ** 2 + gy ** 2), 0.6, 1.25)
    rgb = np.clip(rgb * np.where(plate > 0, shade, 1)[..., None], 0, 255).astype(np.uint8)
    base = Image.fromarray(rgb)
    items = [it for v in lines.values() for it in v]
    black = tuple(int(c) for c in hexrgb(TOP_COLOURS["black"]))
    tag = "" if mode == BLACK_MODE else f"_{mode}"

    def draw(box, s):                             # box: (c0, r0, c1, r1) in cells; s: px per mm
        c0, r0, c1, r1 = box
        f = s * CELL
        img = base.crop(box).resize((int((c1 - c0) * f), int((r1 - r0) * f)), Image.BILINEAR)
        d = ImageDraw.Draw(img)
        for xy, w, _ in items:
            c, r = to_px(xy[:, 0], xy[:, 1])
            if c.max() < c0 or c.min() > c1 or r.max() < r0 or r.min() > r1:
                continue
            pts = list(zip(((c - c0) * f).tolist(), ((r - r0) * f).tolist()))
            wp = max(1, int(round(w * s)))
            d.line(pts, fill=black, width=wp)         # PIL's joint="curve" leaves ragged notches on the
            h = (wp - 1) / 2                          # dense smoothed points: round caps at every point instead
            for x, y in pts:
                d.ellipse((x - h, y - h, x + h, y + h), fill=black)
        return img
    draw((0, 0, NC, NR), px_full).save(os.path.join(RENDERS, f"world_map_plates_top{tag}.png"), optimize=True)
    for name, (lo0, lo1, la0, la1) in TOP_CROPS.items():
        lo, la = np.meshgrid(np.linspace(lo0, lo1, 60), np.linspace(la0, la1, 60))
        c, r = to_px(*grid_proj(lo.ravel(), la.ravel()))
        box = (max(int(c.min()), 0), max(int(r.min()), 0), min(int(c.max()) + 1, NC), min(int(r.max()) + 1, NR))
        draw(box, px_crop).save(os.path.join(RENDERS, f"world_map_plates_top_{name}{tag}.png"), optimize=True)


if __name__ == "__main__":
    main()
