"""Non-planar overlay passes for Bambu Lab sliced files (*.gcode.3mf): P2S + AMS, single nozzle.

Draw lines and lettering in another AMS slot (black) on top of the printed relief, following its surface
(non-planar), in a few passes during the print (``batches="auto"``) or one after it (``batches=None``).
This replaces black inlays that need a tool change in almost every layer. Slot convention of the user's
AMS: 1 black, 2 brown, 3 green, 4 navy (all PLA), so overlay = slot 1.

API
---
    hf = heightfield_from_gcode(gcode)            # printed top surface from the sliced G-code itself
    rep = add_overlay(gcode_3mf_in, out_path, plate, polylines, surface_z=None, slot=1,
                      width=0.45, height=0.25, batches="auto", ...)   # -> OverlayReport (rep.summary())
    info = validate(out_path, plate, png="check.png", report=rep)

- ``polylines``: ``[(xy, width), ...]``, ``xy`` an (N, 2) array in mm in **bed coordinates as sliced**
  (Bambu's plate origin = front-left bed corner, X right, Y to the back). ``width`` None = ``width``.
  A polyline whose first and last point coincide is a closed loop (its start may be rotated).
- ``surface_z``: None (default) = the surface is taken from the plate's own G-code: every extrusion is
  rasterised with its print Z, so it is exactly the planar-stepped surface as sliced, including other
  objects, the prime tower and the purge line. A callable ``f(x, y)`` (arrays) or a ``HeightField`` is
  combined with it by ``max`` (never lowers the surface, so it can only make the check stricter).
- Other parameters: ``tool`` (``Toolhead``, collision model), ``speed`` (mm/s, default 20),
  ``travel_speed``, ``fan`` (0..1), ``nozzle_temp`` (None = keep the slicer's), ``accel``, ``ds``
  (resampling step, 0.25 mm), ``z_offset`` (added to the tip Z; 0 printed fine), ``min_piece`` (shorter
  kept pieces are dropped, 1 mm), ``colour`` / ``tray_id`` (filament entry added to slice_info / project
  settings when the slot was unused, e.g. "#000000", "GFA01").
- Edge clipping: ``max_air`` (0.45 mm between bead bottom and the surface under the nozzle centre; up to
  ``height`` of that is filled by extra extrusion, so <= 0.2 mm stays unfilled) and ``max_drop``
  (surface drop within the bead half-width, default layer height + 0.15). Beyond either the line would
  hang over an edge and is clipped there ("off part").
- Passes: ``batches`` (None = one pass after the print, "auto" = passes during the print, or a list of
  Z), ``batch_margin`` (0.1 mm), ``min_pass`` (a pass with less than 5 mm is not worth two changes; its
  pieces are moved or dropped).
- Flow: ``wedge_fill`` (0.15; inf = fill slopes completely), ``raised_fill`` (0.15), ``max_flow`` (2.0),
  ``fill_window`` (1 mm), see ``_fill_heights``.
- Order and path ends (see ``_pass_gcode``): ``join_tol`` (join strokes that touch), ``min_fragment``
  (4 mm), ``short_path`` (10 mm: ramp + wipe above, coast below), ``ramp`` / ``ramp_factor``, ``retract``
  (1.0 before long travels) / ``retract_short`` (0.4), ``unretract_less`` (0.07), ``wipe`` /
  ``wipe_speed``, ``coast`` (0.3), ``short_hop`` (3 mm: shorter hops stay low), ``z_hop`` (0.4).
- ``self_stack`` (None = off): True or bed boxes for paths that may come back over their own bead (a
  continuous script word, text_paths.py): they ride on it there like on another path's bead (see
  ``_stack_crossings``). ``validate(..., self_check=True)`` checks those paths against themselves.
- ``one_pass`` (None = off): bed boxes; the polylines inside one (the strokes of a name) become eligible
  together once the highest of them is finished, so they print in one pass instead of height slices.
- Coordinate helpers: ``object_bboxes(gcode_3mf, plate)`` (bed bbox per object from
  ``Metadata/plate_N.json``, present in sliced files), ``item_transforms(project_3mf)`` (build item x
  component transform per object from an unsliced project 3MF), ``placement_from_bbox(local_bbox,
  bed_bbox, rot_deg)`` and ``to_bed(xy, matrix)``.

Passes
------
A pass at height Z runs at a layer change, after the layer at Z is finished (after its wipe and
retraction, before the next layer's change G-code). It draws every piece whose surface is finished
(nothing printed above it later: tip <= Z - ``batch_margin``) and that the toolhead clears against what
is printed by then plus the beads of earlier passes. ``batches="auto"`` gives every point a window of
layer tops at which it is printable and picks the fewest heights hitting all windows (interval
stabbing). Within a pass, pieces are ordered greedily; where one crosses an earlier bead it rides on it
(+ height). A mid-print pass ends by changing back to the filament in use, travelling to where the
slicer left the nozzle (at a safe Z, then down) and restoring its retraction, fan, acceleration and feed
rate. A final pass (after the print) goes before ``; MACHINE_END_GCODE_START``.

What is written into the plate
------------------------------
Per pass (for a final pass the hotend is still hot and the bed on; fans, spaghetti detector and
power-loss recovery were already switched off by the slicer):
1. Final pass only: ``; CHANGE_LAYER`` with one extra layer (M73 L / M991 notify) for the preview.
2. Retract to ``retract_length_toolchange``, then the printer's own ``change_filament_gcode`` rendered
   from the plate's CONFIG_BLOCK with the same variables Bambu Studio's GCode.cpp sets (M620 S<n>A ...
   M620.10 flush with L = flush_volumes_matrix[cur][slot] * flush_multiplier / 2.4053 (min 100 mm^3),
   T<n>, M621 S<n>A ...). ``M73 E`` (remaining filament changes) is renumbered. The P2S flushes in
   firmware, no prime tower is used (like Bambu's own tool changes on plates without a tower).
3. The paths: polylines resampled every ``ds`` mm, nozzle Z = contact surface + ``height`` (+
   ``z_offset``), where contact surface = max of the printed surface under the nozzle tip (radius
   ``tip_radius + ds/2``, so the linear Z between two samples never dips into a layer step).
   E = width * h * length(3D) / filament area * flow ratio, h = tip - surface under the nozzle centre,
   clamped to [height, 2 height] (on slopes / layer steps the tip rides on the high side; the extra
   material fills the wedge below instead of the bead hanging in air). Travel: lift vertically, move
   at a Z that clears the toolhead model along the whole travel line, descend vertically. Path ends:
   slower ramp, wipe back over the bead while retracting, z-hop.
4. Metadata: G-code md5, header (layers, time, filament use), ``M73 P/R`` progress rescaled,
   ``slice_info.config`` (prediction, weight, used_m/used_g, filament entry added if the slot was not
   used, layer_filament_lists), ``filament_sequence.json``, ``plate_N.json`` filament ids/colours.

Note on Z: G-code Z is the nozzle tip. A bead of ``height`` fills [surface, surface + height], so the
tip runs at surface + height (not surface + height / 2, which would squash it to twice the width).
Printed 2026-10-20 with z_offset 0: clean 0.45 mm bead, adheres. Use -0.03 only if it ever does not.

Toolhead model (collision check) and sources
--------------------------------------------
Conservative, lower envelope of the toolhead relative to the nozzle tip (z up from the tip):
- Nozzle cone: flat tip radius ``tip_radius`` = 0.5 mm (0.4 mm nozzle, ~1 mm tip face), widening with
  half angle ``cone_half_angle`` = 50 deg up to radius ``cone_radius`` = 4.0 mm. Real Bambu nozzle cones
  are slimmer (~30-40 deg), so 50 deg is on the safe side; it limits printable slopes to ~40 deg.
  Source: Bambu Studio ``MAX_OUTER_NOZZLE_RADIUS = 4`` (src/libslic3r/Print.hpp) - "the bare nozzle
  cone, the only part narrow enough to sit beside an object rising less than nozzle_height"
  (src/libslic3r/Print.cpp, compacted wipe tower clearance).
- Everything else (heater block / silicone sock, part-cooling duct, toolhead cover): a flat bottom at
  ``4.2 mm`` above the tip (``body``). Measured on the user's P2S from the front: housing bottom 4-4.5 mm
  above the tip, 28 mm to the left and > 46 mm to the right of the nozzle -> box x -28..+50 mm, y +-35 mm
  (depth not measured). Source for 4.2: the P2S machine profile ``"nozzle_height": "4.2"``
  (resources/profiles/BBL/machine/Bambu Lab P2S 0.4 nozzle.json; Bambu lets the whole toolhead pass over
  objects lower than that, Arrange.cpp ``all_objects_are_short``). The profile's
  ``extruder_clearance_max_radius`` (72 mm) is the gantry envelope for sequential printing, not the
  toolhead's lower outline. ``Toolhead(body=((x0, x1, y0, y1, clearance), ...))`` takes several zones.
- Margins: 0.15 mm on the cone, 0.5 mm on the body, 1.0 mm on travel moves.
Consequence: a single pass after the print can only print where the printed surface in the box stays
below tip + 3.7 mm; passes during the print get around that (only what is printed by then counts).
Slopes steeper than ~40 deg right next to a line (the cone) cannot be printed in any pass. Dropped
pieces are reported with the reason (``rep.drop_info``: cone, body, off part, short).

Risks: mid-print passes not yet test-printed (the end-only pass was); object skipping (M624/M625) does
not cover the overlay.
"""
import hashlib
import json
import math
import re
import zipfile
from array import array
from dataclasses import dataclass, field

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

FIL_DIAMETER = 1.75
FIL_AREA = math.pi * FIL_DIAMETER ** 2 / 4
BAMBU_AREA = 2.4053                     # Bambu's templates and flush lengths divide by this
DENSITY_DEFAULT = 1.26
END_MARK = "; MACHINE_END_GCODE_START"
OV_START, OV_END = "; OVERLAY_START", "; OVERLAY_END"


# --- toolhead model ----------------------------------------------------------------------------
@dataclass
class Toolhead:
    """Lower envelope of the toolhead relative to the nozzle tip. See the module docstring."""
    tip_radius: float = 0.5
    cone_half_angle: float = 50.0
    cone_radius: float = 4.0
    # zones of the housing: (half x, half y, clearance) or (x_min, x_max, y_min, y_max, clearance), mm
    # relative to the nozzle, clearance = height of the zone's flat bottom above the tip. Default: P2S
    # measured from the front (photos 2026-10-20): housing 28 mm left (-X), > 46 mm right (+X), its
    # bottom ~4-4.5 mm above the tip (profile: 4.2); depth (Y) not measured, +-35 assumed.
    body: tuple = ((-28.0, 50.0, -35.0, 35.0, 4.2),)
    margin_cone: float = 0.15
    margin_body: float = 0.5
    margin_travel: float = 1.0

    def boxes(self):
        """Body zones as (x_min, x_max, y_min, y_max, clearance)."""
        return [b if len(b) == 5 else (-b[0], b[0], -b[1], b[1], b[2]) for b in self.body]

    def cone_z(self, d):
        """Height above the tip of the lowest toolhead point at horizontal distance d (d <= cone_radius)."""
        d = np.minimum(np.asarray(d, float), self.cone_radius)
        return np.maximum(d - self.tip_radius, 0.0) / math.tan(math.radians(self.cone_half_angle))


# --- height field --------------------------------------------------------------------------------
class HeightField:
    """Printed top surface z[iy, ix]; cell (ix, iy) covers x0 + ix*cell .. x0 + (ix+1)*cell."""

    def __init__(self, z, x0=0.0, y0=0.0, cell=0.1):
        self.z = np.asarray(z, np.float32)
        self.x0, self.y0, self.cell = float(x0), float(y0), float(cell)
        self._filters = {}

    @property
    def extent(self):
        ny, nx = self.z.shape
        return self.x0, self.x0 + nx * self.cell, self.y0, self.y0 + ny * self.cell

    def index(self, xy):
        xy = np.atleast_2d(xy)
        ny, nx = self.z.shape
        ix = np.clip(np.floor((xy[:, 0] - self.x0) / self.cell).astype(np.int64), 0, nx - 1)
        iy = np.clip(np.floor((xy[:, 1] - self.y0) / self.cell).astype(np.int64), 0, ny - 1)
        return iy, ix

    def at(self, xy, grid=None):
        iy, ix = self.index(xy)
        return (self.z if grid is None else grid)[iy, ix]

    def offsets(self, r_min, r_max):
        """Integer cell offsets with centre distance r_min < d <= r_max, and d (mm)."""
        n = int(math.ceil(r_max / self.cell))
        dy, dx = np.mgrid[-n:n + 1, -n:n + 1]
        d = np.hypot(dx, dy) * self.cell
        m = (d > r_min) & (d <= r_max)
        return dy[m], dx[m], d[m]

    def gather(self, xy, dy, dx, fn, chunk=4000):
        """fn(values (n, k), point index slice) -> (n,) for every point, values = z at point cell + offset."""
        iy, ix = self.index(xy)
        ny, nx = self.z.shape
        out = np.empty(len(iy))
        for a in range(0, len(iy), chunk):
            b = min(a + chunk, len(iy))
            yy = np.clip(iy[a:b, None] + dy[None, :], 0, ny - 1)
            xx = np.clip(ix[a:b, None] + dx[None, :], 0, nx - 1)
            out[a:b] = fn(self.z[yy, xx], slice(a, b))
        return out

    def max_disk(self, xy, r):
        """Max surface within radius r of each point (cells counted if their centre is within r + 1 cell)."""
        dy, dx, _ = self.offsets(-1.0, r + self.cell)
        return self.gather(xy, dy, dx, lambda v, s: v.max(axis=1))

    def min_disk(self, xy, r):
        """Min surface within radius r of each point (cell centres within r)."""
        dy, dx, _ = self.offsets(-1.0, r)
        return self.gather(xy, dy, dx, lambda v, s: v.min(axis=1))

    def maxfilter(self, hx, hy):
        """Max over the rectangle +-hx, +-hy (mm) around every cell, cached."""
        key = (round(hx, 3), round(hy, 3))
        if key not in self._filters:
            size = (2 * int(math.ceil(hy / self.cell)) + 1, 2 * int(math.ceil(hx / self.cell)) + 1)
            self._filters[key] = ndimage.maximum_filter(self.z, size=size, mode="constant", cval=0.0)
        return self._filters[key]

    def maxfilter_box(self, x0, x1, y0, y1):
        """Max over the rectangle [x0, x1] x [y0, y1] (mm, relative) around every cell (covers it)."""
        c = self.cell
        out = self.maxfilter((x1 - x0) / 2 + c, (y1 - y0) / 2 + c)
        sx, sy = int(round((x0 + x1) / 2 / c)), int(round((y0 + y1) / 2 / c))
        if sx == 0 and sy == 0:
            return out
        res = np.zeros_like(out)               # res[iy, ix] = out[iy + sy, ix + sx] (0 outside)
        ny, nx = out.shape
        ya, yb, xa, xb = max(0, -sy), min(ny, ny - sy), max(0, -sx), min(nx, nx - sx)
        if ya < yb and xa < xb:
            res[ya:yb, xa:xb] = out[ya + sy:yb + sy, xa + sx:xb + sx]
        return res

    def combine(self, other):
        """max with a callable f(x, y) or another HeightField (sampled at this grid's cell centres)."""
        ny, nx = self.z.shape
        xs = self.x0 + (np.arange(nx) + 0.5) * self.cell
        ys = self.y0 + (np.arange(ny) + 0.5) * self.cell
        gx, gy = np.meshgrid(xs, ys)
        if isinstance(other, HeightField):
            v = other.at(np.column_stack([gx.ravel(), gy.ravel()])).reshape(gx.shape)
            inside = ((gx >= other.extent[0]) & (gx < other.extent[1])
                      & (gy >= other.extent[2]) & (gy < other.extent[3]))
            v = np.where(inside, v, 0.0)
        else:
            v = np.nan_to_num(np.asarray(other(gx, gy), float), nan=0.0)
        return HeightField(np.maximum(self.z, v), self.x0, self.y0, self.cell)


# --- G-code parsing ------------------------------------------------------------------------------
_MOVE = ("G0 ", "G1 ", "G2 ", "G3 ")


def _words(line):
    w = {}
    for tok in line.split(";", 1)[0].split()[1:]:
        c = tok[0]
        if c in "XYZEIJF":
            try:
                w[c] = float(tok[1:])
            except ValueError:
                pass
    return w


def _arc_points(x, y, w, cw):
    """Chord points (excluding the start) of a G2/G3 arc in the XY plane."""
    cx, cy = x + w.get("I", 0.0), y + w.get("J", 0.0)
    x1, y1 = w.get("X", x), w.get("Y", y)
    r = math.hypot(x - cx, y - cy)
    a0, a1 = math.atan2(y - cy, x - cx), math.atan2(y1 - cy, x1 - cx)
    sweep = a1 - a0
    if cw and sweep >= 0:
        sweep -= 2 * math.pi
    if not cw and sweep <= 0:
        sweep += 2 * math.pi
    n = max(1, int(math.ceil(abs(sweep) * r / 0.3)))
    t = a0 + sweep * np.arange(1, n + 1) / n
    pts = np.column_stack([cx + r * np.cos(t), cy + r * np.sin(t)])
    pts[-1] = (x1, y1)
    return pts


def extrusion_segments(lines, stop=(END_MARK, OV_START)):
    """(N, 5) array x0, y0, x1, y1, z of every extruding XY move until a line starting with `stop`."""
    x = y = z = 0.0
    rel, e_last = True, 0.0
    out = array("d")
    for line in lines:
        if not line:
            continue
        c = line[0]
        if c == ";":
            if line.startswith(stop):
                break
            continue
        if c == "M":
            if line.startswith("M83"):
                rel = True
            elif line.startswith("M82"):
                rel = False
            continue
        if c != "G":
            continue
        if line.startswith("G92"):
            e_last = _words(line).get("E", e_last)
            continue
        head = line[:3]
        if head not in _MOVE:
            continue
        w = _words(line)
        if "E" in w:
            de = w["E"] if rel else w["E"] - e_last
            e_last = w["E"] if not rel else e_last
        else:
            de = 0.0
        z = w.get("Z", z)
        if head in ("G2 ", "G3 ") and ("I" in w or "J" in w):
            if de > 0:
                pts = _arc_points(x, y, w, head == "G2 ")
                px, py = x, y
                for qx, qy in pts:
                    out.extend((px, py, qx, qy, z))
                    px, py = qx, qy
            x, y = w.get("X", x), w.get("Y", y)
            continue
        nx_, ny_ = w.get("X", x), w.get("Y", y)
        if de > 0 and (nx_ != x or ny_ != y):
            out.extend((x, y, nx_, ny_, z))
        x, y = nx_, ny_
    return np.frombuffer(out, dtype=np.float64).reshape(-1, 5) if len(out) else np.zeros((0, 5))


def rasterize_segments(seg, cell=0.1, bed=(256.0, 256.0), bead_width=0.5):
    """Max-Z height field of extrusion segments, each widened to bead_width."""
    nx, ny = int(math.ceil(bed[0] / cell)), int(math.ceil(bed[1] / cell))
    flat = np.zeros(nx * ny, np.float32)
    step = cell * 0.7
    for a in range(0, len(seg), 200000):
        s = seg[a:a + 200000]
        ln = np.hypot(s[:, 2] - s[:, 0], s[:, 3] - s[:, 1])
        n = np.maximum(np.ceil(ln / step).astype(np.int64), 1) + 1
        k = np.repeat(np.arange(len(s)), n)
        start = np.repeat(np.cumsum(n) - n, n)
        t = (np.arange(n.sum()) - start) / np.repeat(n - 1, n)
        px = s[k, 0] + (s[k, 2] - s[k, 0]) * t
        py = s[k, 1] + (s[k, 3] - s[k, 1]) * t
        ix, iy = np.floor(px / cell).astype(np.int64), np.floor(py / cell).astype(np.int64)
        ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
        np.maximum.at(flat, iy[ok] * nx + ix[ok], s[k[ok], 4].astype(np.float32))
    z = flat.reshape(ny, nx)
    r = int(math.ceil(bead_width / 2 / cell))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1]
    disk = np.hypot(xx, yy) * cell <= bead_width / 2 + 1e-9
    return HeightField(ndimage.maximum_filter(z, footprint=disk, mode="constant", cval=0.0), 0.0, 0.0, cell)


def heightfield_from_gcode(gcode, cell=0.1, bed=None, bead_width=0.5):
    """Printed surface of a sliced plate (text or list of lines), up to the end G-code / an overlay."""
    lines = gcode.splitlines() if isinstance(gcode, str) else gcode
    if bed is None:
        cfg = parse_config(lines)
        pts = [tuple(map(float, p.split("x"))) for p in cfg.get("printable_area", "0x0,256x0,256x256,0x256").split(",")]
        bed = (max(p[0] for p in pts), max(p[1] for p in pts))
    return rasterize_segments(extrusion_segments(lines), cell, bed, bead_width)


def parse_config(lines):
    """CONFIG_BLOCK of a Bambu G-code as {key: raw string}."""
    cfg, inside = {}, False
    for line in lines:
        if line.startswith("; CONFIG_BLOCK_START"):
            inside = True
        elif line.startswith("; CONFIG_BLOCK_END"):
            break
        elif inside and " = " in line:
            k, v = line[2:].split(" = ", 1)
            cfg[k.strip()] = v
    return cfg


# --- Bambu placeholder template renderer ------------------------------------------------------------
class _Vec(list):
    """Config vector: like Bambu's get_at, an index out of range returns the first value."""

    def __getitem__(self, i):
        i = int(i)
        return list.__getitem__(self, i if 0 <= i < len(self) else 0)


class _Num(float):
    def __getitem__(self, i):
        return self


class _Int(int):
    """Int placeholder: int / int is an integer division (truncating) like Bambu's PlaceholderParser."""

    def __truediv__(self, o):
        if isinstance(o, int) and not isinstance(o, bool):
            return _Int(int(int(self) / int(o)))
        return int(self) / o

    def __rtruediv__(self, o):
        if isinstance(o, int) and not isinstance(o, bool):
            return _Int(int(int(o) / int(self)))
        return o / int(self)

    def __getitem__(self, i):
        return self


class _Str(str):
    def __getitem__(self, i):
        return self


_ENUMS = {"z_hop_types": ["Auto Lift", "Normal Lift", "Slope Lift", "Spiral Lift"]}


def _conv(s):
    s = s.strip().strip('"')
    try:
        f = float(s)
        return _Num(f)
    except ValueError:
        return _Str(s)


def cfg_value(cfg, key):
    raw = cfg[key]
    if key in _ENUMS:
        vals = [_Num(_ENUMS[key].index(v.strip())) for v in raw.split(",")]
    elif ";" in raw:
        vals = [_conv(v) for v in raw.split(";")]
    elif "," in raw:
        vals = [_conv(v) for v in raw.split(",")]
    else:
        return _conv(raw)
    return _Vec(vals) if len(vals) > 1 else vals[0]


class _Namespace(dict):
    def __init__(self, cfg, extra):
        super().__init__()
        self.cfg, self.extra = cfg, extra

    def __missing__(self, key):
        if key in self.extra:
            return self.extra[key]
        if key in self.cfg:
            return cfg_value(self.cfg, key)
        if key == "true":
            return True
        if key == "false":
            return False
        raise KeyError(f"template variable {key!r} unknown")


def _fmt(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        v = v[0]
    if isinstance(v, str):
        return str(v)
    v = float(v)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return "%.6g" % v


def _fmt_var(v):
    """[var] placeholders: floats with at most 2 decimals (as in Bambu's output, e.g. L116.41)."""
    if isinstance(v, float) and not isinstance(v, bool):
        v = round(float(v), 2)
    return _fmt(v)


def _py_expr(e):
    e = " ".join(e.split()).replace("&&", " and ").replace("||", " or ")
    e = re.sub(r"!(?!=)", " not ", e)
    return e.strip()


_FUNCS = {"max": max, "min": min, "ceil": math.ceil, "floor": math.floor, "int": int, "round": round,
          "abs": abs}


def render_template(tpl, cfg, extra):
    """Render a Bambu Studio placeholder template ({if}/{elsif}/{else}/{endif}, {expr}, [var])."""
    ns = _Namespace(cfg, extra)

    def ev(expr):
        e = re.sub(r"(?<![\w.])(\d+)(?![\w.])", r"_Int(\1)", _py_expr(expr))     # int literals
        return eval(e, {"__builtins__": {}, "_Int": _Int, **_FUNCS}, ns)

    out, stack, active = [], [], True       # stack: (outer_active, branch_taken)
    for m in re.finditer(r"\{[^{}]*\}|\[[A-Za-z_][A-Za-z0-9_]*\]|[^{\[]+|[{\[]", tpl):
        t = m.group(0)
        if t.startswith("{") and t.endswith("}"):
            body = t[1:-1].strip()
            kw = body.split(None, 1)[0] if body else ""
            if kw == "if":
                cond = active and bool(ev(body[2:]))
                stack.append((active, cond))
                active = cond
                continue
            if kw == "elsif":
                outer, taken = stack[-1]
                cond = outer and not taken and bool(ev(body[5:]))
                stack[-1] = (outer, taken or cond)
                active = cond
                continue
            if kw == "else":
                outer, taken = stack[-1]
                active = outer and not taken
                stack[-1] = (outer, True)
                continue
            if kw == "endif":
                active = stack.pop()[0]
                continue
            if active:
                out.append(_fmt(ev(body)))
        elif t.startswith("[") and t.endswith("]") and len(t) > 2:
            if active:
                out.append(_fmt_var(ns[t[1:-1]]))
        elif active:
            out.append(t)
    return "".join(out)


def _unescape(s):
    return s.replace("\\n", "\n").replace('\\"', '"')


def toolchange_gcode(cfg, cur, nxt, max_layer_z, z_now, toolchange_count, layer_num):
    """Render change_filament_gcode for cur -> nxt (0-based filament ids). Returns (text, flush_mm)."""
    ftypes = cfg_value(cfg, "filament_type")
    n = len(ftypes) if isinstance(ftypes, list) else 1
    vec = (lambda k: [float(v) for v in cfg[k].split(",")])
    matrix = [float(v) for v in cfg["flush_volumes_matrix"].split(",")]
    mult = float(cfg.get("flush_multiplier", "1").split(",")[0])
    vol = matrix[cur * n + nxt] * mult if len(matrix) >= n * n else 0.0
    vol = 0.0 if vol < 1e-6 else max(vol, 100.0)
    flush_len = vol / FIL_AREA
    maxvol = vec("filament_max_volumetric_speed")
    fvs = vec("filament_flush_volumetric_speed") if "filament_flush_volumetric_speed" in cfg else [0] * n
    ftemp = vec("filament_flush_temp") if "filament_flush_temp" in cfg else [0] * n
    thigh = vec("nozzle_temperature_range_high")
    at = (lambda v, i: v[i] if i < len(v) else v[0])
    flush_speeds = _Vec([_Num(at(fvs, i) or at(maxvol, i)) for i in range(n)])
    flush_temps = _Vec([_Num(at(ftemp, i) or at(thigh, i)) for i in range(n)])
    area = math.pi / 4 * float(cfg.get("filament_diameter", "1.75").split(",")[0]) ** 2
    e_old = int(60 * at(maxvol, cur) / area) or 100
    e_new = int(60 * at(maxvol, nxt) / area) or 100
    chamber = vec("chamber_temperatures") if "chamber_temperatures" in cfg else [0]
    vitri = vec("temperature_vitrification") if "temperature_vitrification" in cfg else [45]
    addfan = vec("additional_cooling_fan_speed") if "additional_cooling_fan_speed" in cfg else [0]
    lrc = vec("long_retractions_when_cut") if "long_retractions_when_cut" in cfg else [0]
    rdc = vec("retraction_distances_when_cut") if "retraction_distances_when_cut" in cfg else [18]
    extra = {
        "current_extruder": cur, "next_extruder": nxt, "previous_extruder": cur,
        "current_filament_id": cur, "next_filament_id": nxt, "current_extruder_id": 0, "next_extruder_id": 0,
        "layer_num": layer_num, "layer_z": max_layer_z, "max_layer_z": max_layer_z, "toolchange_z": max_layer_z,
        "z_after_toolchange": z_now, "x_after_toolchange": 0.0, "y_after_toolchange": 0.0,
        "toolchange_count": toolchange_count, "flush_length": flush_len,
        "first_flush_volume": flush_len / 2, "second_flush_volume": flush_len / 2,
        "flush_volumetric_speeds": flush_speeds, "flush_temperatures": flush_temps,
        "old_filament_e_feedrate": e_old, "new_filament_e_feedrate": e_new,
        "old_filament_temp": int(at(vec("nozzle_temperature"), cur)),
        "new_filament_temp": int(at(vec("nozzle_temperature"), nxt)),
        "overall_chamber_temperature": max(chamber), "min_vitrification_temperature": min(vitri),
        "max_additional_fan": max(addfan),
        "long_retraction_when_cut": int(at(lrc, cur)), "retraction_distance_when_cut": at(rdc, cur),
        "fan_speed": 0, "relative_e_axis": True, "is_prime_tower_interface": False,
        **{f"travel_point_{i}_{a}": 0.0 for i in (1, 2, 3) for a in "xy"},
    }
    extra = {k: _Int(v) if isinstance(v, int) and not isinstance(v, bool) else v for k, v in extra.items()}
    text = render_template(_unescape(cfg["change_filament_gcode"]), cfg, extra)
    text = text.replace(";not set fan changing filament", "")       # Bambu replaces this marker (fan restore)
    return text, flush_len


# --- placement helpers ------------------------------------------------------------------------------
def object_bboxes(gcode_3mf, plate=1):
    """{object name: (xmin, ymin, xmax, ymax)} in bed coordinates, from Metadata/plate_N.json."""
    with zipfile.ZipFile(gcode_3mf) as z:
        d = json.loads(z.read(f"Metadata/plate_{plate}.json"))
    return {o["name"]: tuple(o["bbox"]) for o in d.get("bbox_objects", [])}


def item_transforms(project_3mf):
    """{object name: 3x4 matrix (rotation | translation)} = build item x component transform of an
    unsliced project 3MF. Applies to the coordinates of the object's meshes in 3D/Objects/*.model."""
    with zipfile.ZipFile(project_3mf) as z:
        model = z.read("3D/3dmodel.model").decode()
        ms = z.read("Metadata/model_settings.config").decode()
    names = dict(re.findall(r'<object id="(\d+)">\s*<metadata key="name" value="([^"]*)"', ms))

    def mat(s):
        v = [float(t) for t in s.split()]
        return np.array([[v[0], v[3], v[6], v[9]], [v[1], v[4], v[7], v[10]], [v[2], v[5], v[8], v[11]]])

    comps = {}
    for oid, body in re.findall(r'<object id="(\d+)"[^>]*>(.*?)</object>', model, re.S):
        t = re.search(r'<component [^>]*transform="([^"]+)"', body)
        comps[oid] = mat(t.group(1)) if t else np.hstack([np.eye(3), np.zeros((3, 1))])
    out = {}
    for oid, tr in re.findall(r'<item objectid="(\d+)"[^>]*transform="([^"]+)"', model):
        a, c = mat(tr), comps.get(oid, np.hstack([np.eye(3), np.zeros((3, 1))]))
        out[names.get(oid, oid)] = np.hstack([a[:, :3] @ c[:, :3], (a[:, :3] @ c[:, 3:] + a[:, 3:])])
    return out


def placement_from_bbox(local_bbox, bed_bbox, rot_deg=0.0):
    """2x3 matrix mapping part-local XY onto the bed so that the local bbox (xmin, ymin, xmax, ymax),
    rotated by rot_deg (multiple of 90) about its centre, lands on bed_bbox (e.g. from object_bboxes)."""
    a = math.radians(rot_deg)
    r = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]).round(12)
    lc = np.array([(local_bbox[0] + local_bbox[2]) / 2, (local_bbox[1] + local_bbox[3]) / 2])
    bc = np.array([(bed_bbox[0] + bed_bbox[2]) / 2, (bed_bbox[1] + bed_bbox[3]) / 2])
    return np.hstack([r, (bc - r @ lc)[:, None]])


def to_bed(xy, matrix):
    """Apply a 2x3 (placement_from_bbox) or 3x4 (item_transforms) matrix to (N, 2) XY points."""
    xy = np.asarray(xy, float)
    m = np.asarray(matrix, float)
    if m.shape == (3, 4):
        m = np.hstack([m[:2, :2], m[:2, 3:]])
    return xy @ m[:, :2].T + m[:, 2]


# --- planning ------------------------------------------------------------------------------------------
@dataclass
class OverlayReport:
    paths: list = field(default_factory=list)       # kept: (N x 4 [x, y, tip z, bead h], width, closed)
    dropped: list = field(default_factory=list)     # (xy (N, 2), "collision" | "off_part" | "short")
    drop_info: list = field(default_factory=list)   # per dropped piece: why (cone / body / ...), mm, ends, slope
    air: list = field(default_factory=list)         # per kept path: air left under the bead per point (mm)
    length_in: float = 0.0
    length_kept: float = 0.0
    dropped_collision: float = 0.0                  # toolhead model would hit the print
    dropped_off_part: float = 0.0                   # off the part or hanging over an edge (max_air)
    dropped_short: float = 0.0                      # remaining piece shorter than min_piece
    min_clear_cone: float = float("inf")
    min_clear_body: float = float("inf")
    travel_mm: float = 0.0
    e_mm: float = 0.0
    flush_mm: float = 0.0
    time_s: float = 0.0
    toolchanges_before: int = 0
    toolchanges_after: int = 0
    slot: int = 4
    height: float = 0.25

    @property
    def length_dropped(self):
        return self.dropped_collision + self.dropped_off_part + self.dropped_short

    def summary(self):
        return (f"overlay slot {self.slot}: {len(self.paths)} paths, {self.length_kept:.0f} of "
                f"{self.length_in:.0f} mm printed, dropped {self.length_dropped:.0f} mm "
                f"(collision {self.dropped_collision:.0f}, off part/edge {self.dropped_off_part:.0f}, "
                f"too short {self.dropped_short:.1f}), "
                f"min clearance cone {self.min_clear_cone:.2f} / body {self.min_clear_body:.2f} mm, "
                f"travel {self.travel_mm:.0f} mm, E {self.e_mm:.0f} mm + flush {self.flush_mm:.0f} mm, "
                f"+{self.time_s / 60:.1f} min, tool changes {self.toolchanges_before} -> {self.toolchanges_after}")


def _resample(xy, ds):
    """Points every <= ds mm (in XY) along the polyline, keeping its vertices; extra columns (z) are
    interpolated linearly."""
    out = [xy[:1]]
    for p, q in zip(xy[:-1], xy[1:]):
        n = max(1, int(math.ceil(np.hypot(*(q - p)[:2]) / ds)))
        out.append(p + (q - p) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(out)


def _seg_len(p):
    return np.hypot(*np.diff(p[:, :2], axis=0).T) if len(p) > 1 else np.zeros(0)


class _Checker:
    """Per-point clearance of the toolhead model against the height field."""

    def __init__(self, hf, tool, ds, travel=True):
        self.hf, self.tool, self.ds = hf, tool, ds
        self.r_contact = tool.tip_radius + 0.5 * ds    # linear Z between samples ds apart stays above
        dy, dx, d = hf.offsets(tool.tip_radius, tool.cone_radius + hf.cell)
        self.cone = (dy, dx, tool.cone_z(np.maximum(d - hf.cell, 0.0)))
        self.bodies = [(hf.maxfilter_box(x0, x1, y0, y1), clr) for x0, x1, y0, y1, clr in tool.boxes()]
        if not travel:
            return
        cr = tool.cone_radius + 1.0
        tz = hf.maxfilter(cr, cr) + tool.margin_travel
        for x0, x1, y0, y1, clr in tool.boxes():
            tz = np.maximum(tz, hf.maxfilter_box(x0 - 1, x1 + 1, y0 - 1, y1 + 1) - clr + tool.margin_travel)
        # one more cell: G-code rounds X/Y to 0.001 mm, which can land in the neighbouring cell
        self.travel_z_exact = tz
        self.travel_z = ndimage.maximum_filter(tz, size=3, mode="nearest")

    def contact(self, xy):
        return self.hf.max_disk(xy, self.r_contact)

    def clearance(self, xy, tip):
        """(cone clearance, body clearance) in mm for nozzle tips at (xy, tip)."""
        dy, dx, kz = self.cone
        cone = self.hf.gather(xy, dy, dx, lambda v, s: (tip[s, None] + kz[None, :] - v).min(axis=1))
        body = np.full(len(xy), np.inf)
        for grid, clr in self.bodies:
            body = np.minimum(body, tip + clr - self.hf.at(xy, grid))
        return cone, body

    def travel_height(self, a, b):
        n = max(2, int(math.ceil(np.hypot(*(b - a)) / (0.5 * self.hf.cell))) + 1)   # every grid cell
        pts = a + (b - a) * np.linspace(0, 1, n)[:, None]
        return float(self.hf.at(pts, self.travel_z).max())


def schedule_batches(lo, hi, top):
    """Fewest pass heights so that every point gets one inside its window [lo, hi] (the layer tops at
    which it is printable: its bead top is finished and the toolhead clears what is printed by then).
    Classic interval stabbing: take the smallest open hi, cover every window containing it, repeat.
    NaN windows (never printable) are skipped. A height >= top (the last layer) is returned as None."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    done = np.isnan(hi)
    out = []
    for i in np.argsort(np.where(done, np.inf, hi)):
        if done[i]:
            continue
        z = hi[i]
        out.append(z)
        done |= (lo <= z + 1e-9) & (hi >= z - 1e-9)
    return [None if z >= top - 1e-9 else float(z) for z in sorted(set(out))]


def join_polylines(polylines, tol=0.05):
    """Join polylines [(xy, width)] of the same width whose end points meet (within tol) into one, e.g. the
    strokes of a glyph that touch: one start and one end instead of several. A chain whose ends meet
    becomes a closed loop (last point = first)."""
    items = [[np.asarray(xy, float), w] for xy, w in polylines if len(xy) >= 2]
    while True:
        open_ = [i for i, (xy, _) in enumerate(items) if np.hypot(*(xy[-1] - xy[0])) > tol]
        if len(open_) < 2:
            break
        ends = np.vstack([items[i][0][[0, -1]] for i in open_])
        used, changed = set(), False
        for a, b in sorted(map(tuple, cKDTree(ends).query_pairs(tol, output_type="ndarray"))):
            ia, ib = open_[a // 2], open_[b // 2]
            if ia == ib or ia in used or ib in used or items[ia][1] != items[ib][1]:
                continue
            pa, pb = items[ia][0], items[ib][0]
            pa = pa[::-1] if a % 2 == 0 else pa              # pa ends at the joint
            pb = pb[::-1] if b % 2 == 1 else pb              # pb starts at it
            items[ia][0], items[ib][0] = np.vstack([pa, pb[1:]]), None
            used |= {ia, ib}
            changed = True
        items = [it for it in items if it[0] is not None]
        if not changed:
            break
    for it in items:
        if len(it[0]) > 2 and np.hypot(*(it[0][-1] - it[0][0])) <= tol:
            it[0] = it[0].copy()
            it[0][-1] = it[0][0]
    return [(xy, w) for xy, w in items]


def _fill_heights(tip, sup, height, closed, ds, wedge_fill=0.15, max_flow=2.0, window=1.0, raised=None,
                  raised_fill=0.15):
    """Bead height to extrude per point (-> E) and the air left under it. ``gap`` = nozzle tip - nominal
    bead - support (printed surface or a bead crossed): where the tip rides on a step corner or the uphill
    side of a slope. The part of the gap that persists over +-``window`` mm (a slope across the path, the
    wedge) is filled only up to ``wedge_fill`` x height; the local rest (a layer step the tip is still
    above, a short dip) is filled completely, up to ``max_flow`` x height in total. Not where the tip is
    ``raised`` to ride over a bead beside the path (strokes closer than the tip face): filling down to the
    surface there makes the blobs that merge small lettering; those get ``raised_fill`` x height only.
    ``wedge_fill`` = inf fills the wedge completely (firmest hold, wider line)."""
    gap = np.maximum(tip - height - sup, 0.0)
    k = max(1, int(round(window / ds)))
    env = ndimage.minimum_filter1d(gap, 2 * k + 1, mode="wrap" if closed else "nearest")
    fill = np.minimum(env, wedge_fill * height) + (gap - env)
    if raised is not None:
        fill = np.where(raised, np.minimum(gap, raised_fill * height), fill)
    h_eff = np.minimum(height + fill, max_flow * height)
    return h_eff, gap - (h_eff - height)


def plan_paths(polylines, seg, tool, width, height, batches=(None,), ds=0.25, z_offset=0.0, min_piece=1.0,
               material_min=0.05, max_air=0.45, max_drop=0.35, batch_margin=0.1, cell=0.1,
               bed=(256.0, 256.0), surface_z=None, min_pass=0.0, layer_tops=None, min_fragment=4.0,
               wedge_fill=0.15, max_flow=2.0, fill_window=1.0, raised_fill=0.15, slope_z_offset=0.0,
               self_stack=None, one_pass=None):
    """Resample, lift onto the surface, check collisions, assign every piece to a pass. Returns an
    OverlayReport; ``rep.paths`` = (xyz [x, y, tip z, bead h], width, closed, batch index).

    ``seg``: extrusion segments of the print (``extrusion_segments``). ``batches``: ascending layer tops
    Z_k; pass k runs when everything up to Z_k is printed, so the toolhead can only meet material <= Z_k
    (and the beads of earlier passes). ``None`` = after the whole print. A point joins the first pass
    where its bead top (from the *finished* surface) is <= Z_k - ``batch_margin`` (nothing is printed
    above it later) and the toolhead model clears the material printed so far. Pieces of the last
    pass shorter than ``min_pass`` mm in total are dropped again (not worth two tool changes); they can
    still go into a later pass.
    ``batches="auto"`` picks the heights from ``layer_tops``: every on-part point's window of layer tops
    at which it is printable (finished below it, toolhead clears the print so far) is found by checking
    each layer top, then ``schedule_batches`` picks the fewest heights hitting every window.
    Points hang over an edge and count as off the part (the line is clipped there) where the surface
    falls off by more than ``max_drop`` mm within the bead (surface under the centre minus the lowest
    surface within width / 2; default one 0.2 layer step + 0.15), or where there is more than ``max_air``
    mm between the bead bottom and the surface under the nozzle centre. On a smooth slope neither grows
    much (the tip rides on the high side, the extra extrusion fills the wedge), past an edge both do.
    Within a pass the pieces are put in drawing order (longest first, then nearest neighbour) and a piece
    that crosses or touches an earlier one rides over its bead (``_stack_crossings``). A piece cut out of
    a longer line (clipped, collision) shorter than ``min_fragment`` mm is dropped as too short: a stub
    of a line is no use and prints as a blob; whole short lines (strokes) only need ``min_piece``.
    Flow: ``_fill_heights`` (``wedge_fill``, ``max_flow``, ``fill_window``); ``rep.air`` holds the air
    left under each kept path.
    ``self_stack`` (None = off, the default): True, or a bed box (x0, y0, x1, y1) or a list of boxes for
    the polylines lying inside one: a path that comes back over its own bead (loops of a continuous script word, a connector
    beside a stroke) rides on it like on an earlier path's bead (``_stack_crossings``), and that bead
    counts as support for the air check.
    ``one_pass`` (None = off, the default): a bed box (x0, y0, x1, y1) or a list of boxes; the polylines
    lying inside one box (e.g. the strokes of a name) become eligible together, once the highest bead top
    among them is finished, so they go into one pass instead of being cut into height slices that meet
    in notches."""
    def field(zk, beads):
        s = seg if zk is None else seg[seg[:, 4] <= zk + 1e-6]
        h = rasterize_segments(s, cell, bed)
        for w, arr in beads:
            h.z = np.maximum(h.z, rasterize_segments(arr, cell, bed, bead_width=w).z)
        if zk is None and surface_z is not None:
            h = h.combine(surface_z)
        return h

    rep = OverlayReport(height=height)
    hf_final = field(None, [])
    chk_final = _Checker(hf_final, tool, ds)
    polys = []
    for xy, w in polylines:
        xy = np.asarray(xy, float)
        if len(xy) < 2:
            continue
        p = {"w": width if w is None else float(w), "closed": bool(np.allclose(xy[0], xy[-1]))}
        pts = p["pts"] = np.round(_resample(xy, ds), 3)       # G-code precision: check what is written
        p["seg"] = _seg_len(pts)
        rep.length_in += p["seg"].sum()
        p["tip"] = chk_final.contact(pts) + height + z_offset
        p["under"] = under = hf_final.at(pts)
        # bead height actually filled under the nozzle centre: on slopes / layer steps the tip rides on the
        # high side, so extrude more (up to 2x) to fill the wedge below instead of printing into air
        # on the part, and not hanging over an edge (contact is the max over the tip disk, so on slopes
        # the bead bottom is a little above the surface under the centre; over an edge it is far above)
        bottom = p["tip"] - z_offset - height
        p["on"] = ((under > material_min) & (bottom - under <= max_air)
                   & (under - hf_final.min_disk(pts, 0.5 * p["w"]) <= max_drop))
        p["batch"] = np.full(len(p["seg"]), -1)
        p["hit"] = np.zeros(len(p["seg"]), bool)
        p["hit_cone"] = np.zeros(len(p["seg"]), bool)
        p["hit_body"] = np.zeros(len(p["seg"]), bool)
        p["air"] = np.zeros(len(p["seg"]), bool)
        if self_stack is None or self_stack is False:
            p["self"] = False
        elif self_stack is True:
            p["self"] = True
        else:
            boxes = [self_stack] if np.isscalar(self_stack[0]) else self_stack
            p["self"] = any(bool(((pts[:, 0] >= x0) & (pts[:, 0] <= x1) & (pts[:, 1] >= y0)
                                  & (pts[:, 1] <= y1)).all()) for x0, y0, x1, y1 in boxes)
        polys.append(p)
    for p in polys:
        p["etip"] = p["tip"]                         # bead top that decides when a point is eligible
    if one_pass is not None:
        boxes = [one_pass] if np.isscalar(one_pass[0]) else one_pass
        for x0, y0, x1, y1 in boxes:
            grp = [p for p in polys if ((p["pts"][:, 0] >= x0) & (p["pts"][:, 0] <= x1) & (p["pts"][:, 1] >= y0)
                                        & (p["pts"][:, 1] <= y1)).all()]
            on = [p["tip"][p["on"]] for p in grp if p["on"].any()]
            if on:
                top = float(max(t.max() for t in on))
                for p in grp:
                    p["etip"] = np.maximum(p["tip"], top)
    if isinstance(batches, str) and batches == "auto":
        xy = np.vstack([p["pts"][p["on"]] for p in polys] or [np.zeros((0, 2))])
        tipf = np.concatenate([p["tip"][p["on"]] for p in polys] or [np.zeros(0)])
        etipf = np.concatenate([p["etip"][p["on"]] for p in polys] or [np.zeros(0)])
        tops = sorted(set(layer_tops))
        lo, hi, dead = np.full(len(xy), np.nan), np.full(len(xy), np.nan), np.zeros(len(xy), bool)
        for z in tops:
            last = z >= tops[-1] - 1e-9
            elig = np.ones(len(xy), bool) if last else etipf <= z - batch_margin
            if not (elig & ~dead).any():
                continue
            chk = _Checker(field(None if last else z, []), tool, ds, travel=False)
            tip = np.maximum(tipf, chk.contact(xy) + height + z_offset)
            cone, body = chk.clearance(xy, tip)
            ok = elig & ~dead & (cone >= tool.margin_cone) & (body >= tool.margin_body)
            lo[ok & np.isnan(lo)] = z
            hi[ok] = z
            dead |= ~ok & ~np.isnan(lo)          # clearance only shrinks as the print grows
        batches = schedule_batches(lo, hi, tops[-1]) or [None]
    rep.checkers, rep.batch_z, beads, start = [], [], [], (0.0, 0.0)
    for k, zk in enumerate(batches):
        hf = field(zk, beads)
        chk = _Checker(hf, tool, ds)
        pieces = []
        for pi, p in enumerate(polys):
            free = p["batch"] < 0
            if not free.any():
                continue
            pts = p["pts"]
            tip = np.maximum(p["tip"], chk.contact(pts) + height + z_offset)     # earlier beads raise it
            elig = np.ones(len(pts), bool) if zk is None else np.maximum(tip, p["etip"]) <= zk - batch_margin
            cone, body = chk.clearance(pts, tip)
            mid, tip_m = 0.5 * (pts[:-1] + pts[1:]), 0.5 * (tip[:-1] + tip[1:])
            cone_m, body_m = chk.clearance(mid, tip_m)
            clear = (cone >= tool.margin_cone) & (body >= tool.margin_body)
            clear_m = (cone_m >= tool.margin_cone) & (body_m >= tool.margin_body)
            cand = free & elig[:-1] & elig[1:] & p["on"][:-1] & p["on"][1:]
            p["hit"] |= cand & ~(clear[:-1] & clear[1:] & clear_m)
            cok, bok = cone >= tool.margin_cone, body >= tool.margin_body
            p["hit_cone"] |= cand & ~(cok[:-1] & cok[1:] & (cone_m >= tool.margin_cone))
            p["hit_body"] |= cand & ~(bok[:-1] & bok[1:] & (body_m >= tool.margin_body))
            seg_ok = cand & clear[:-1] & clear[1:] & clear_m
            # bridge gaps <= 1 mm that only miss the margins (half the margins still clear): splitting a line
            # there leaves two ends next to each other, worse than a few tenths of margin
            soft = (cone >= 0.5 * tool.margin_cone) & (body >= 0.5 * tool.margin_body)
            soft_m = (cone_m >= 0.5 * tool.margin_cone) & (body_m >= 0.5 * tool.margin_body)
            soft_ok = cand & soft[:-1] & soft[1:] & soft_m
            gaps = np.flatnonzero(np.diff(np.r_[0, (~seg_ok).astype(np.int8), 0]))
            for a, b in zip(gaps[::2], gaps[1::2]):
                if 0 < a and b < len(seg_ok) and soft_ok[a:b].all() and p["seg"][a:b].sum() <= 1.0:
                    seg_ok[a:b] = True
            edges = np.flatnonzero(np.diff(np.r_[0, seg_ok.astype(np.int8), 0]))
            for a, b in zip(edges[::2], edges[1::2]):            # segments a..b-1, points a..b
                # whole line, or the rest of a line printed in an earlier pass: no stub of it is left alone
                whole = (a == 0 or p["batch"][a - 1] >= 0) and (b == len(p["seg"]) or p["batch"][b] >= 0)
                if p["seg"][a:b].sum() >= (min_piece if whole else max(min_piece, min_fragment)):
                    pieces.append((pi, a, b, tip[a:b + 1], min(cone[a:b + 1].min(), cone_m[a:b].min()),
                                   min(body[a:b + 1].min(), body_m[a:b].min())))
        mm = sum(polys[pi]["seg"][a:b].sum() for pi, a, b, *_ in pieces)
        if (zk is not None or k > 0) and mm < min_pass:
            pieces = []
        tipk = {}
        cand = []
        for pi, a, b, tip, cmin, bmin in pieces:
            p = polys[pi]
            tipk.setdefault(pi, np.full(len(p["pts"]), np.nan))[a:b + 1] = tip
            cand.append((np.column_stack([p["pts"][a:b + 1], tip, np.arange(a, b + 1)]), p["w"],
                         p["closed"] and a == 0 and b == len(p["seg"]), pi))
        # drawing order; crossings ride on the earlier bead. Where that leaves more than max_air under the new
        # bead (its nozzle face must clear a bead that is beside it, not under it), drop those points and
        # stack again without them
        final = []
        for _ in range(5):
            if not cand:
                break
            ordered = order_paths(cand, start=start, longest_first=True)
            stacked = _stack_crossings(ordered, height, tool.tip_radius + 0.5 * ds,
                                       {pi: len(polys[pi]["pts"]) for pi in tipk}, ds,
                                       self_src={pi for pi in tipk if polys[pi]["self"]})
            final, nxt, bad_any, earlier = [], [], False, []
            for xyz, w, closed, pi in stacked:
                p = polys[pi]
                sup = hf.at(xyz[:, :2]).astype(float)
                if p["self"]:
                    sup = np.maximum(sup, _self_support(xyz[:, :3], w, closed,
                                                        2 * (tool.tip_radius + 0.5 * ds + 0.5 * w) + ds))
                if earlier:
                    e = np.vstack(earlier)
                    nb = cKDTree(e[:, :2]).query_ball_point(xyz[:, :2], 0.5 * w)
                    sup = np.maximum(sup, [e[ix, 2].max() if ix else -np.inf for ix in nb])
                earlier.append(_resample(xyz[:, :3], 0.1))
                good = xyz[:, 2] - z_offset - height - sup <= max_air
                final.append((xyz, w, closed, pi, sup))
                if good.all():
                    nxt.append((np.column_stack([xyz[:, :2], tipk[pi][xyz[:, 4].astype(int)], xyz[:, 4]]), w,
                                closed, pi))
                    continue
                bad_any = True
                idx = xyz[:, 4].astype(int)
                sl = _seg_len(xyz)
                okseg = good[:-1] & good[1:]
                for i, j in zip(idx[:-1][~okseg], idx[1:][~okseg]):
                    p["air"][min(i, j) if abs(i - j) == 1 else max(i, j)] = True
                ed = np.flatnonzero(np.diff(np.r_[0, okseg.astype(np.int8), 0]))
                for a, b in zip(ed[::2], ed[1::2]):
                    if sl[a:b].sum() >= min_piece:
                        nxt.append((np.column_stack([xyz[a:b + 1, :2], tipk[pi][idx[a:b + 1]], idx[a:b + 1]]),
                                    w, False, pi))
            if not bad_any:
                break
            cand = nxt
        new = {}
        drawn = []
        for xyz, w, closed, pi, sup in final:
            p = polys[pi]
            idx = xyz[:, 4].astype(int)
            for i, j in zip(idx[:-1], idx[1:]):
                p["batch"][min(i, j) if abs(i - j) == 1 else max(i, j)] = k
            if slope_z_offset < 0:
                # on a slope across the path (air under the bead centre over +-fill_window) press the bead
                # a little harder: the tip face stays height + slope_z_offset above the highest point under it
                gap = xyz[:, 2] - height - sup
                kk = max(1, int(round(fill_window / ds)))
                env = ndimage.minimum_filter1d(gap, 2 * kk + 1, mode="wrap" if closed else "nearest")
                on_slope = (env > 0.05) & ~(xyz[:, 3] > 0)
                xyz = xyz.copy()
                tip0 = xyz[on_slope, 2].copy()
                xyz[on_slope, 2] += max(slope_z_offset, -0.5 * height)
                if drawn and on_slope.any():
                    # but never below the top of an earlier bead of this pass within the later-move radius
                    # (+ ds: the moves between samples), e.g. a continuation piece that is not lifted
                    e = np.vstack(drawn)
                    nb = cKDTree(e[:, :2]).query_ball_point(xyz[on_slope, :2], 0.5 * w + tool.tip_radius + ds)
                    top = np.array([e[ix, 2].max() if ix else -np.inf for ix in nb])
                    xyz[on_slope, 2] = np.maximum(xyz[on_slope, 2], np.minimum(top, tip0))
            drawn.append(_resample(xyz[:, :3], 0.1))
            tip = xyz[:, 2]
            # bead height to extrude: nominal, plus the air under the nozzle at step corners (local, fully)
            # and on slopes across the path (wedge, only a little)
            h_eff, air = _fill_heights(tip, sup, height, closed, ds, wedge_fill, max_flow, fill_window,
                                       raised=xyz[:, 3] > 0, raised_fill=raised_fill)
            cone, body = chk.clearance(xyz[:, :2], tip)
            rep.min_clear_cone = min(rep.min_clear_cone, float(cone.min()))
            rep.min_clear_body = min(rep.min_clear_body, float(body.min()))
            rep.paths.append((np.column_stack([xyz[:, :3], h_eff]), w, closed, k))
            rep.air.append(air)
            new.setdefault(w, []).append(np.column_stack([xyz[:-1, :2], xyz[1:, :2],
                                                          np.maximum(xyz[:-1, 2], xyz[1:, 2])]))
        if final:
            start = final[-1][0][-1, :2]
        beads += [(w, np.vstack(v)) for w, v in new.items()]
        rep.checkers.append(chk)
        rep.batch_z.append(zk)
    for p in polys:
        keep = p["batch"] >= 0
        rep.length_kept += p["seg"][keep].sum()
        edges = np.flatnonzero(np.diff(np.r_[0, (~keep).astype(np.int8), 0]))
        under, on = p["under"], p["on"]
        for a, b in zip(edges[::2], edges[1::2]):
            if (under[a:b + 1] <= material_min).mean() > 0.5:
                why = "off_part"                     # mostly beside the part
            elif p["air"][a:b].any():
                why = "off_part"                     # would hang in the air beside a crossing bead
            elif p["hit"][a:b].any():
                why = "collision"
            elif not on[a:b + 1].all():
                why = "off_part"                     # hanging over an edge
            else:
                why = "short"
            rep.dropped.append((p["pts"][a:b + 1], why))
            if why == "collision":
                why_c = "+".join(n for n in ("cone", "body") if p[f"hit_{n}"][a:b].any())
            else:
                why_c = why
            rep.drop_info.append({"why": why_c, "mm": float(p["seg"][a:b].sum()), "xy0": p["pts"][a],
                                  "xy1": p["pts"][b], "slope_deg": None})
            setattr(rep, f"dropped_{why}", getattr(rep, f"dropped_{why}") + p["seg"][a:b].sum())
    if rep.drop_info:
        # steepest printed slope within the cone radius of each dropped piece (surface smoothed over the
        # 0.2 mm layer steps)
        zs = ndimage.gaussian_filter(hf_final.z.astype(float), 3.0)
        gy, gx = np.gradient(zs, hf_final.cell)
        sl = ndimage.maximum_filter(np.degrees(np.arctan(np.hypot(gx, gy))),
                                    size=2 * int(tool.cone_radius / hf_final.cell) + 1)
        for d, (pts, _) in zip(rep.drop_info, rep.dropped):
            d["slope_deg"] = float(hf_final.at(pts, sl).max())
    rep.hf_final = hf_final
    return rep


def _self_pairs(xy, closed, r, skip):
    """Point pairs (i < j) of one path within r of each other but more than `skip` mm apart along it (the
    path comes back to itself; closed loops measured both ways round)."""
    arc = np.r_[0.0, np.cumsum(_seg_len(xy))]
    pr = cKDTree(xy[:, :2]).query_pairs(r, output_type="ndarray")
    if not len(pr):
        return pr.reshape(0, 2)
    d = np.abs(arc[pr[:, 1]] - arc[pr[:, 0]])
    if closed:
        d = np.minimum(d, arc[-1] - d)
    return pr[d > skip]


def _self_support(xyz, w, closed, skip):
    """Per point: the highest tip of the same path's earlier points within w / 2 (more than `skip` mm
    back along it), -inf where none: its own bead under it where the path comes back over itself."""
    out = np.full(len(xyz), -np.inf)
    pr = _self_pairs(xyz, closed, 0.5 * w, skip)
    if len(pr):
        np.maximum.at(out, pr[:, 1], xyz[pr[:, 0], 2])
    return out


def _stack_crossings(paths, height, r_contact, src_len=None, ds=0.25, self_src=()):
    """Paths [(xyz [x, y, tip], width, closed)] in drawing order. Where a path comes within its contact
    radius + the half width of an earlier path's bead (a crossing, or two strokes touching), its tip is
    raised to ride on that bead: tip >= earlier tip + height. Returns [(xyz [x, y, tip, raised 0/1, extra
    columns of the input...], width, closed, extra tuple items...)].
    ``self_src``: source ids whose paths also stack on themselves (in drawing order), against earlier
    points of the same path more than 2 r + ds back along it: within half the bead width (on that bead)
    the tip rides on it (+ height), within r (the bead beside the path, under the tip face) the tip only
    stays at least at its top (the later-move criterion of ``validate``), so a tight loop keeps its
    contact with the surface instead of hanging a bead height up.
    ``src_len``: {source id: point count} when each path carries its source polyline id as 4th tuple item
    and the point index along it as 4th xyz column: pieces of the same line that continue each other
    (indices within the stacking radius, closed loops wrapping) are not stacked on each other."""
    n = [len(p[0]) for p in paths]
    tips = np.concatenate([p[0][:, 2] for p in paths]).astype(float)
    raised = np.zeros(len(tips))
    selfp = {}
    if self_src:
        r = r_contact + 0.5 * max(p[1] for p in paths)
        a = 0
        for m, (p, k) in enumerate(zip(paths, n)):
            if len(p) > 3 and p[3] in self_src:
                pr = _self_pairs(p[0][:, :2], bool(p[2]), r, 2 * r + ds)
                if len(pr):
                    pr = pr[np.argsort(pr[:, 1], kind="stable")]
                    on = np.linalg.norm(p[0][pr[:, 0], :2] - p[0][pr[:, 1], :2], axis=1) <= 0.5 * p[1] + 1e-9
                    selfp[m] = np.column_stack([pr + a, on])
            a += k
    if len(paths) > 1 or selfp:
        pts = np.vstack([p[0][:, :2] for p in paths])
        own = np.repeat(np.arange(len(paths)), n)
        r = r_contact + 0.5 * max(p[1] for p in paths)
        # pairs out to r + ds/2: a continuation piece is lifted to the top of the piece before it (no stacking)
        # where a point of its polyline (linear between samples ds apart) comes within r - ds/2 of that bead
        pr = cKDTree(pts).query_pairs(r + 0.5 * ds, output_type="ndarray")
        pr = pr[own[pr[:, 0]] != own[pr[:, 1]]]
        add = np.full(len(pr), height)
        if src_len is not None:
            src = np.array([p[3] for p in paths])[own]
            idx = np.concatenate([p[0][:, 3] for p in paths])
            n_src = np.array([src_len[v] for v in src])
            d = np.abs(idx[pr[:, 0]] - idx[pr[:, 1]])
            d = np.minimum(d, n_src[pr[:, 0]] - 1 - d)                  # closed loops: last point = first
            cont = (src[pr[:, 0]] == src[pr[:, 1]]) & (d * ds <= 2.0 * r)
            add[cont] = 0.0
        else:
            cont = np.zeros(len(pr), bool)
        near = np.linalg.norm(pts[pr[:, 0]] - pts[pr[:, 1]], axis=1) <= r
        keep = cont | near
        pr, add = pr[keep], add[keep]
        early = np.where(own[pr[:, 0]] < own[pr[:, 1]], pr[:, 0], pr[:, 1])
        late = np.where(own[pr[:, 0]] < own[pr[:, 1]], pr[:, 1], pr[:, 0])
        o = np.argsort(own[late], kind="stable")
        early, late, add = early[o], late[o], add[o]
        bounds = np.searchsorted(own[late], np.arange(len(paths) + 1))
        for m in range(len(paths)):                          # earlier paths are final when m is processed
            sl = slice(bounds[m], bounds[m + 1])
            e, la = early[sl], late[sl]
            if len(la):
                before = tips[la].copy()
                np.maximum.at(tips, la, tips[e] + add[sl])
                raised[la] = np.maximum(raised[la], (tips[la] > before + 1e-9).astype(float))
            for i, j, on in selfp.get(m, ()):                # own earlier points, in drawing order
                t = tips[i] + (height if on else 0.0)
                if t > tips[j] + 1e-9:
                    tips[j] = t
                    raised[j] = 1.0
    out, a = [], 0
    for (xyz, w, closed, *rest), k in zip(paths, n):
        out.append((np.column_stack([xyz[:, :2], tips[a:a + k], raised[a:a + k], xyz[:, 3:]]), w, closed, *rest))
        a += k
    return out


def _simplify(xyz, tol=0.005):
    """Drop interior points that lie on the straight 3D line between their neighbours (within tol)."""
    if len(xyz) < 3:
        return xyz
    keep = [0]
    for i in range(1, len(xyz) - 1):
        a, b, c = xyz[keep[-1]], xyz[i], xyz[i + 1]
        ac = c - a
        t = np.dot(b - a, ac) / max(np.dot(ac, ac), 1e-12)
        if np.linalg.norm(a + t * ac - b) > tol or not 0 <= t <= 1:
            keep.append(i)
    keep.append(len(xyz) - 1)
    return xyz[keep]


def order_paths(paths, start=(0.0, 0.0), longest_first=False):
    """Greedy nearest neighbour over [(xyz, width, closed, ...)] -> [(xyz, width, closed)] in drawing
    order; open paths may be reversed, closed loops start at their nearest vertex. ``longest_first``:
    begin with the longest path (the first one after a tool change carries the prime; better on a long
    line than on a short stroke)."""
    n = len(paths)
    if longest_first and n > 1:
        i = int(np.argmax([_seg_len(p[0]).sum() for p in paths]))
        p0 = paths[i][0]
        near0 = np.hypot(*(p0[0, :2] - start)) <= np.hypot(*(p0[-1, :2] - start))
        start = p0[0, :2] if bool(paths[i][2]) or near0 else p0[-1, :2]
    first = np.array([p[0][0, :2] for p in paths]).reshape(n, 2)
    last = np.array([p[0][-1, :2] for p in paths]).reshape(n, 2)
    closed = np.array([bool(p[2]) for p in paths], bool)
    bmin = np.array([p[0][:, :2].min(axis=0) for p in paths]).reshape(n, 2)
    bmax = np.array([p[0][:, :2].max(axis=0) for p in paths]).reshape(n, 2)
    alive = np.ones(n, bool)
    pos = np.asarray(start, float)
    out = []
    while alive.any():
        d0 = np.where(alive, np.hypot(*(first - pos).T), np.inf)
        d1 = np.where(alive & ~closed, np.hypot(*(last - pos).T), np.inf)
        bi, mode = (int(np.argmin(d0)), 0) if d0.min() <= d1.min() else (int(np.argmin(d1)), 1)
        best = min(d0.min(), d1.min())
        if closed.any():                    # a closed loop may start at any vertex
            bd = np.hypot(*np.maximum(np.maximum(bmin - pos, pos - bmax), 0).T)
            for i in np.flatnonzero(closed & alive & (bd < best)):
                d = np.hypot(*(paths[i][0][:-1, :2] - pos).T)
                k = int(np.argmin(d))
                if d[k] < best:
                    best, bi, mode = d[k], int(i), k + 2
        xyz, w = paths[bi][0], paths[bi][1]
        if mode == 1:
            xyz = xyz[::-1]
        elif mode >= 2:
            k = mode - 2
            xyz = np.vstack([xyz[k:-1], xyz[:k + 1]])
        out.append((xyz, w, bool(closed[bi]), *paths[bi][3:4]))
        pos = xyz[-1, :2]
        alive[bi] = False
    return out


# --- G-code assembly ---------------------------------------------------------------------------------
def _f(v):
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _last(pattern, lines, end, group=1, cast=float):
    rx = re.compile(pattern)
    for i in range(end - 1, -1, -1):
        m = rx.match(lines[i])
        if m:
            return cast(m.group(group))
    return None


_TC = re.compile(r"^M620 S(\d+)A\s*$")         # a real filament change (the start G-code's load is indented)


def layer_insertions(lines, end_idx):
    """Where an overlay pass can run: [(z of the finished layer, line index, 0-based layer index of the
    block it lands in)]. One after every finished layer - after the wipe / retraction that ends it,
    before the next layer's change G-code - and the end of the print (a new layer after the last)."""
    out, z_prev, n, i = [], None, 0, 0
    while i < end_idx:
        if not lines[i].startswith("; CHANGE_LAYER"):
            i += 1
            continue
        z_new, j = None, i + 1
        while j < end_idx and lines[j].startswith(("; Z_HEIGHT", "; LAYER_HEIGHT")):
            if lines[j].startswith("; Z_HEIGHT"):
                z_new = float(lines[j].split(":")[1])
            j += 1
        if j < end_idx and lines[j].startswith("; WIPE_START"):
            while j < end_idx and not lines[j].startswith("; WIPE_END"):
                j += 1
            j += 1
        while j < end_idx and re.match(r"^G1 E-[\d.]+ F\d+\s*$", lines[j]):
            j += 1
        if z_prev is not None:
            out.append((z_prev, j, n))
        z_prev, n, i = z_new, n + 1, j
    out.append((z_prev, end_idx, n))
    return out


def _states(lines, idxs):
    """Printer state just before each line index: x, y, z, f (mm/min), tool (0-based), r (retracted mm),
    fan (M106 S), acc (M204 S). Assumes relative extrusion (M83), as Bambu writes."""
    want = sorted(set(idxs))
    res, wi = {}, 0
    st = {"x": 0.0, "y": 0.0, "z": 0.0, "f": 3000.0, "tool": 0, "r": 0.0, "fan": 0, "acc": 10000}
    rel_xyz = False
    for i, ln in enumerate(lines):
        while wi < len(want) and want[wi] == i:
            res[i] = dict(st)
            wi += 1
        if wi >= len(want):
            break
        s = ln.lstrip()
        if not s or s[0] == ";":
            continue
        if s.startswith(_MOVE):
            w = _words(s)
            for a, k in (("X", "x"), ("Y", "y"), ("Z", "z")):
                if a in w:
                    st[k] = st[k] + w[a] if rel_xyz else w[a]
            if "F" in w:
                st["f"] = w["F"]
            if "E" in w:
                if w["E"] > 0 and ("X" in w or "Y" in w):
                    st["r"] = 0.0
                else:
                    st["r"] = max(0.0, st["r"] - w["E"])
        elif s.startswith("G91"):
            rel_xyz = True
        elif s.startswith("G90"):
            rel_xyz = False
        elif (m := re.match(r"^T(\d+)\s*$", s)) and int(m.group(1)) < 255:
            st["tool"] = int(m.group(1))
        elif m := re.match(r"^M106 S(\d+)", s):
            st["fan"] = int(m.group(1))
        elif m := re.match(r"^M204 S(\d+)", s):
            st["acc"] = int(m.group(1))
    while wi < len(want):
        res[want[wi]] = dict(st)
        wi += 1
    return res


def _retract_len(cfg, i):
    try:
        return float(cfg_value(cfg, "filament_retraction_length")[i])
    except (KeyError, ValueError, TypeError):
        return float(cfg.get("retraction_length", "0.8").split(",")[0])


def _burn(hf, xyz, w):
    """Raise height field `hf` (in place) to the top of a bead drawn along xyz [x, y, tip] with width w."""
    q = _resample(np.asarray(xyz, float)[:, :3], 0.5 * hf.cell)
    dy, dx, _ = hf.offsets(-1.0, 0.5 * w + 0.5 * hf.cell)
    iy, ix = hf.index(q[:, :2])
    ny, nx = hf.z.shape
    yy = np.clip(iy[:, None] + dy[None, :], 0, ny - 1)
    xx = np.clip(ix[:, None] + dx[None, :], 0, nx - 1)
    np.maximum.at(hf.z, (yy, xx), np.repeat(q[:, 2:3], len(dy), axis=1).astype(np.float32))


def _hop_z(hf, chk, a, b, margin, extra_body):
    """Lowest nozzle tip z for a straight travel a -> b (xy) that keeps the tip face and cone `margin` above
    `hf` (print + beads drawn so far) and the housing its margin above the print (+ `extra_body` for beads
    of this pass, which its grids do not hold)."""
    tool = chk.tool
    n = max(2, int(math.ceil(np.hypot(*(b - a)) / (0.5 * hf.cell))) + 1)
    pts = a + (b - a) * np.linspace(0, 1, n)[:, None]
    dy, dx, d = hf.offsets(-1.0, tool.cone_radius + hf.cell)
    kz = tool.cone_z(np.maximum(d - hf.cell, 0.0))
    req = hf.gather(pts, dy, dx, lambda v, s: (v - kz[None, :]).max(axis=1)) + margin
    for grid, clr in chk.bodies:
        req = np.maximum(req, chk.hf.at(pts, grid) + extra_body - clr + tool.margin_body)
    return float(req.max())


def _pass_gcode(cfg, st, k, zk, final, paths, chk, slot, tc_count, layer_num, height, speed, travel_speed, fan,
                nozzle_temp, accel, retract=1.0, wipe=2.5, wipe_speed=30.0, z_hop=0.4, ramp=1.0, ramp_factor=0.5,
                retract_short=0.4, unretract_less=0.07, short_path=10.0, coast=0.3, short_hop=3.0, hop_margin=0.05,
                retract_hop=1.0, wipe_short=1.0, ramp_start=False, unretract_less_tc=0.4, travel_margin=0.2,
                travel_accel=10000, slope_speed=15.0, slope_flow=1.2):
    """G-code lines of one overlay pass at the insertion point with printer state `st` (``_states``),
    after the layer at ``zk``. A mid-print pass changes to `slot`, draws, changes back to the tool in use
    and restores position, retraction, fan, acceleration and feed rate; the final pass is a new layer
    after the last one. Returns (lines, info): e (overlay mm), e_nominal (mm for the nominal bead), flush
    {slot: mm}, t (s), changes, travel.

    Path ends: a path of ``short_path`` mm or more ends at ``ramp_factor`` x speed for ``ramp`` mm (and
    starts so if ``ramp_start``: a slow start after the prime laid a blob) and ends with a wipe of ``wipe``
    mm back over its bead while retracting; a shorter one (lettering strokes) runs at full speed, stops
    extruding ``coast`` mm before its end and wipes ``wipe_short`` mm (at most half its length) back while
    retracting. A path whose mean bead is over ``slope_flow`` x nominal (slope fill) runs at
    ``slope_speed``. Retraction: ``retract`` before every travel of ``retract_hop`` mm or more,
    ``retract_short`` before a shorter one; the last path of a pass that changes back retracts the whole
    tool-change length while wiping. No fixed z-hop: every travel goes only as high as the toolhead needs to
    clear print and beads drawn so far (``hop_margin`` for hops under ``short_hop`` mm, else
    ``travel_margin``; z-hop drags the strings up), at ``travel_speed`` and ``travel_accel``. Every
    de-retraction is ``unretract_less`` mm shorter than the retraction, the first one after the tool change
    ``unretract_less_tc`` (the firmware has primed)."""
    cur, nxt = st["tool"], slot - 1
    ret_tc = float(cfg.get("retract_length_toolchange", "2").split(",")[0])
    flow = float(cfg_value(cfg, "filament_flow_ratio")[nxt]) if "filament_flow_ratio" in cfg else 1.0
    maxvol = cfg_value(cfg, "filament_max_volumetric_speed")
    temps = cfg_value(cfg, "nozzle_temperature")
    fz = 1200
    fe = 1800
    info = {"e": 0.0, "e_nominal": 0.0, "flush": {}, "t": 0.0, "changes": 0, "travel": 0.0}
    top = max(p[0][:, 2].max() for p in paths)
    mm = sum(_seg_len(p[0]).sum() for p in paths)
    out = [f"{OV_START} gcode_overlay.py pass {k + 1} after z={_f(zk)}: slot {slot}, {len(paths)} paths, "
           f"{mm:.1f} mm"]
    if final:
        out += ["; CHANGE_LAYER", f"; Z_HEIGHT: {_f(top)}", f"; LAYER_HEIGHT: {_f(height)}",
                f"M73 L{layer_num + 1}", f"M991 S0 P{layer_num} ;notify layer change"]

    def change(a, b, z_now, count):
        tc, flush = toolchange_gcode(cfg, a, b, zk, z_now, count, layer_num)
        tc = re.sub(rf"^(T{b})\s*$", r"\1\nM73 E0", tc, count=1, flags=re.M)
        info["flush"][b + 1] = info["flush"].get(b + 1, 0.0) + flush
        info["changes"] += 1
        info["t"] += 60.0 + flush / (float(maxvol[b]) / BAMBU_AREA)
        return ["; filament end gcode ", *tc.split("\n"), f"M104 S{int(float(temps[b]))} ; set nozzle temperature"]

    z_cur, r_state = st["z"], st["r"]
    swap = cur != nxt
    if swap:
        if ret_tc - r_state > 1e-6:
            out.append(f"G1 E-{_f(ret_tc - r_state)} F{fe}")
        out += change(cur, nxt, z_cur, tc_count + 1)
        z_cur, r_state, pos = zk + 3.0, ret_tc, None
    else:
        pos = np.array([st["x"], st["y"]])
    if nozzle_temp:
        out.append(f"M109 S{int(nozzle_temp)} ; overlay nozzle temperature")
    out += [f"M106 S{int(round(fan * 255))} ; part fan for the overlay", "; filament start gcode",
            f"M204 S{int(accel)}", "; FEATURE: Top surface"]
    t = 0.0
    items = [(_simplify(xyz), w, closed) for xyz, w, closed, _ in paths]     # in drawing order (plan_paths)
    hf = chk.hf
    beads = HeightField(hf.z.copy(), hf.x0, hf.y0, hf.cell)           # print + earlier passes + this pass
    for i, (xyz, w, closed) in enumerate(items):
        a = xyz[0]
        # travel to the start: long -> z-hop and the travel height of the whole line; short -> stay low
        first = pos is None
        if first:                                         # coming from the AMS cutter: clear everything
            zt, dist = max(float(chk.travel_z.max()), z_cur, a[2] + z_hop), 0.0
        else:
            dist = float(np.hypot(*(a[:2] - pos)))
            mg = hop_margin if dist < short_hop else travel_margin
            zt = max(z_cur, a[2], _hop_z(beads, chk, pos, a[:2], mg, 2.0 * height))
        out.append(f"; LINE_WIDTH: {_f(w)}")
        if zt > z_cur + 1e-4:
            out.append(f"G1 Z{_f(zt)} F{fz}")
        out.append(f"M204 S{int(travel_accel)}")
        out.append(f"G1 X{_f(a[0])} Y{_f(a[1])} F{int(travel_speed * 60)}")
        out.append(f"M204 S{int(accel)}")
        if zt > a[2] + 1e-4:
            out.append(f"G1 Z{_f(a[2])} F{fz}")
        less = unretract_less_tc if first and swap else unretract_less
        if r_state > less:
            out.append(f"G1 E{_f(r_state - less)} F{fe}")
        t += (max(zt - z_cur, 0.0) + zt - a[2]) / (fz / 60) + dist / travel_speed + 0.5
        info["travel"] += dist
        # the path: long -> slower first / last `ramp` mm; short -> full speed, no E over the last `coast` mm
        s0 = np.r_[0.0, np.cumsum(_seg_len(xyz))]
        length = s0[-1]
        short = length < short_path
        c = min(coast, 0.25 * length) if short else 0.0
        marks = [length - c] if short else [ramp, length - ramp]
        # a mark on (within 1e-3 of) a vertex would give a zero-length "E0.00000" segment that splits the run
        marks = [m for m in marks if 1e-3 < m < length - 1e-3 and np.abs(s0 - m).min() > 1e-3]
        s1 = np.unique(np.r_[s0, marks])
        xyz = np.column_stack([np.interp(s1, s0, xyz[:, j]) for j in range(xyz.shape[1])])
        seg3 = np.linalg.norm(np.diff(xyz[:, :3], axis=0), axis=1)
        sm = 0.5 * (s1[:-1] + s1[1:])
        hs = 0.5 * (xyz[1:, 3] + xyz[:-1, 3])
        v = slope_speed if (seg3 * hs).sum() > slope_flow * height * seg3.sum() else speed
        slow = (sm > length - ramp) | ((sm < ramp) if ramp_start else False)
        feed = np.full(len(sm), v) if short else np.where(slow, v * ramp_factor, v)
        h = 0.5 * (xyz[1:, 3] + xyz[:-1, 3])
        e = w * h * seg3 / FIL_AREA * flow
        info["e_nominal"] += float((w * height * seg3 / FIL_AREA * flow).sum())
        if c > 0:
            e[sm > length - c] = 0.0
            # coasting end: stay on top of the own bead within reach of the tip face (a path coming down
            # from a crossing would otherwise stand below the raised bead it just left)
            co = s1 > length - c + 1e-9
            q = _resample(xyz[:, :3], 0.05)
            d = np.hypot(xyz[co, None, 0] - q[None, :, 0], xyz[co, None, 1] - q[None, :, 1])
            reach = 0.5 * w + chk.tool.tip_radius + 0.25
            xyz[co, 2] = np.maximum(xyz[co, 2], np.where(d <= reach, q[None, :, 2], -np.inf).max(axis=1))
        f_now = None
        for (x, y, z), de, fv in zip(xyz[1:, :3], e, feed):
            fs = "" if fv == f_now else f" F{int(fv * 60)}"
            out.append(f"G1 X{_f(x)} Y{_f(y)} Z{_f(z)}" + (f" E{de:.5f}" if de > 0 else "") + fs)
            f_now = fv
        info["e"] += float(e.sum())
        t += float((seg3 / feed).sum())
        # end: retract (wiping back over the bead on a long path); z-hop only before a long travel
        wlen = wipe if not short else min(wipe_short, 0.5 * length)
        if wlen > 0.05:
            wp = _wipe_path(xyz[:, :3], closed, wlen, 0.5 * w + chk.tool.tip_radius)
            wp = wp[np.r_[True, np.linalg.norm(np.diff(wp, axis=0), axis=1) > 1e-4]]
        else:
            wp = xyz[-1:, :3]
        nd = float(np.hypot(*(items[i + 1][0][0, :2] - wp[-1, :2]))) if i + 1 < len(items) else math.inf
        rl = retract_short if nd < retract_hop else retract
        if i + 1 == len(items) and swap and not final:
            rl = max(rl, ret_tc)                         # all of the change retraction while wiping
        wl = _seg_len(wp)
        if wl.sum() > 0.05:
            de = rl * wl / wl.sum()
            out += [f"G1 X{_f(x)} Y{_f(y)} Z{_f(z)} E-{d:.5f} F{int(wipe_speed * 60)}"
                    for (x, y, z), d in zip(wp[1:], de)]
            t += wl.sum() / wipe_speed
        else:
            out.append(f"G1 E-{_f(rl)} F{fe}")
            t += rl / (fe / 60)
        end = wp[-1]
        r_state, z_cur, pos = rl, float(end[2]), np.asarray(end[:2], float)
        _burn(beads, xyz, w)
    z_safe = max(float(chk.travel_z.max()), z_cur + 1.0)
    out.append(f"G1 Z{_f(z_safe)} F{fz}")
    if final:
        out += ["M106 S0", OV_END]
    else:
        if swap:
            if ret_tc - r_state > 1e-6:
                out.append(f"G1 E-{_f(ret_tc - r_state)} F{fe}")
            out += change(nxt, cur, z_safe, tc_count + 2)
            r_state, z_safe = ret_tc, max(z_safe, zk + 3.0)
        if nozzle_temp:
            out.append(f"M109 S{int(float(temps[cur]))} ; back to the print temperature")
        # back to where the slicer left the nozzle, in the state it expects
        out += [f"G1 Z{_f(z_safe)} F{fz}", f"G1 X{_f(st['x'])} Y{_f(st['y'])} F{int(travel_speed * 60)}",
                f"G1 Z{_f(st['z'])} F{fz}"]
        dr = r_state - st["r"]
        if abs(dr) > 1e-6:
            out.append(f"G1 E{_f(dr)} F{fe}")
        out += [f"M106 S{st['fan']}", f"M204 S{st['acc']}", f"G1 F{int(st['f'])}", OV_END]
        t += 2 * (z_safe - st["z"]) / (fz / 60) + 300.0 / travel_speed
    info["t"] += t
    return out, info


def _wipe_path(xyz, closed, length, r):
    """Wipe from the end of a drawn path back over its bead (closed loop: on along its start), `length`
    mm. The nozzle stays at least as high as every point of the path within `r` (it rides on the bead top
    it just drew, never below it on slopes)."""
    seq = np.vstack([xyz[-1:], xyz[1:]]) if closed else xyz[::-1]
    s = np.r_[0.0, np.cumsum(_seg_len(seq))]
    if s[-1] <= 0:
        return seq[:1]
    s1 = np.r_[s[s < length], min(length, s[-1])]
    s1 = np.unique(np.r_[s1, np.arange(0.0, s1[-1], 0.5)])
    wp = np.column_stack([np.interp(s1, s, seq[:, c]) for c in range(3)])
    q = _resample(xyz, 0.05)
    d = np.hypot(wp[:, None, 0] - q[None, :, 0], wp[:, None, 1] - q[None, :, 1])
    wp[:, 2] = np.maximum(wp[:, 2], np.where(d <= r + 0.25, q[None, :, 2], -np.inf).max(axis=1))   # + half step
    # every point of a wipe segment is within half a step of one of its ends: both ends at the higher of the
    # two lifts, so the straight move between them never dips below a bead top
    wp[1:, 2] = np.maximum(wp[1:, 2], wp[:-1, 2])
    wp[:-1, 2] = np.maximum(wp[:-1, 2], wp[1:, 2].copy())
    return wp


def _hms(s):
    s = int(round(s))
    return f"{s // 3600}h {s % 3600 // 60}m {s % 60}s"


def _add_at(line, slot, add, fmt):
    head, vals = line.split(":", 1)
    v = [x.strip() for x in vals.split(",")]
    while len(v) < slot:
        v.append("0.00")
    v[slot - 1] = fmt % (float(v[slot - 1]) + add)
    return head + ": " + ",".join(v)


def _patch_gcode(lines, add_mm, add_g, blocks, t_total, final, top, slot):
    """Header (filament totals per slot, layers, time, max z), M73 P/R progress and M73 E (remaining
    filament changes) of the assembled G-code. blocks = [(start line, time s)]."""
    t0 = None
    for ln in lines[:300]:
        m = re.match(r"; model printing time: .*; total estimated time: (?:(\d+)h )?(?:(\d+)m )?(\d+)s", ln)
        if m:
            t0 = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3))
    n_tc = sum(1 for ln in lines if _TC.match(ln))
    e_left = n_tc
    starts = sorted(blocks)
    bi, added = 0, 0.0
    out = []
    for i, ln in enumerate(lines):
        while bi < len(starts) and starts[bi][0] <= i:
            added += starts[bi][1]
            bi += 1
        if i < 300 and ln.startswith("; "):
            if ln.startswith("; total layer number:") and final:
                ln = f"; total layer number: {int(ln.split(':')[1]) + 1}"
            elif ln.startswith("; total filament length [mm] :"):
                for s, v in add_mm.items():
                    ln = _add_at(ln, s, v, "%.2f")
            elif ln.startswith("; total filament volume [cm^3] :"):
                for s, v in add_mm.items():
                    ln = _add_at(ln, s, v * FIL_AREA, "%.2f")
            elif ln.startswith("; total filament weight [g] :"):
                for s, v in add_g.items():
                    ln = _add_at(ln, s, v, "%.2f")
            elif ln.startswith("; filament: "):
                ids = sorted({int(v) for v in ln[12:].split(",") if v.strip()} | {slot})
                ln = "; filament: " + ",".join(map(str, ids))
            elif ln.startswith("; max_z_height:") and final:
                ln = f"; max_z_height: {max(float(ln.split(':')[1]), top):.2f}"
            elif ln.startswith("; model printing time:") and t0 is not None:
                ln = re.sub(r"total estimated time: .*", "total estimated time: " + _hms(t0 + t_total), ln)
        elif ln.startswith("M73 P") and t0:
            m = re.match(r"M73 P(\d+) R(\d+)\s*$", ln)
            if m:
                r = int(m.group(2)) + int(round((t_total - added) / 60))
                p = int(100 * (t0 + t_total - r * 60) / (t0 + t_total))
                ln = f"M73 P{max(0, min(99, p))} R{r}"
        elif ln.startswith("M73 E") and re.match(r"M73 E(\d+)\s*$", ln):
            e_left -= 1
            ln = f"M73 E{max(e_left, 0)}"
        out.append(ln)
    return out


def _patch_slice_info(xml, plate, slot, cfg, add_m, add_g, t_add, layers, tray_id):
    """prediction, weight, per-filament use (add_m / add_g: {slot: m / g}), the overlay filament entry and
    the per-layer filament lists (``layers``: 0-based layers that get `slot`)."""
    m = re.search(rf'  <plate>\s*<metadata key="index" value="{plate}"/>.*?</plate>', xml, re.S)
    blk = m.group(0)
    blk = re.sub(r'(key="prediction" value=")(\d+)', lambda q: f"{q.group(1)}{int(q.group(2)) + int(t_add)}", blk)
    g_all = sum(add_g.values())
    blk = re.sub(r'(key="weight" value=")([\d.]+)', lambda q: f"{q.group(1)}{float(q.group(2)) + g_all:.2f}", blk)
    for s in sorted(add_m):
        fm = re.search(rf'<filament id="{s}" [^>]*/>', blk)
        if fm:
            f = fm.group(0)
            f = re.sub(r'used_m="([\d.]+)"', lambda q: f'used_m="{float(q.group(1)) + add_m[s]:.2f}"', f)
            f = re.sub(r'used_g="([\d.]+)"', lambda q: f'used_g="{float(q.group(1)) + add_g[s]:.2f}"', f)
            blk = blk.replace(fm.group(0), f)
            continue
        colours = cfg_value(cfg, "filament_colour")
        ftype = cfg_value(cfg, "filament_type")[s - 1]
        tid = tray_id
        if tid is None:
            tm = re.search(r'tray_info_idx="([^"]*)"', blk)
            tid = tm.group(1) if tm else ""
        nd = float(cfg_value(cfg, "nozzle_diameter")[0])
        new = (f'<filament id="{s}" tray_info_idx="{tid}" type="{ftype}" color="{colours[s - 1]}" '
               f'used_m="{add_m[s]:.2f}" used_g="{add_g[s]:.2f}" group_id="0" nozzle_diameter="{nd:.2f}" '
               f'volume_type="Standard" used_for_object="true" used_for_support="false" '
               f'total_load_time="30.00" total_unload_time="30.00"/>')
        fils = list(re.finditer(r'    <filament id="(\d+)" [^>]*/>\n', blk))
        after = [f for f in fils if int(f.group(1)) > s]
        pos = after[0].start() if after else (fils[-1].end() if fils else blk.index("  </plate>"))
        blk = blk[:pos] + "    " + new + "\n" + blk[pos:]
    lm = re.search(r"( *)<layer_filament_lists>\n(.*?)\n( *)</layer_filament_lists>", blk, re.S)
    if lm:
        per = {}
        for fl, a, b in re.findall(r'filament_list="([^"]*)" layer_ranges="(\d+) (\d+)"', lm.group(2)):
            for n in range(int(a), int(b) + 1):
                per[n] = {int(v) for v in fl.split()}
        for n in layers:
            per.setdefault(n, set()).add(slot - 1)
        rows, ind = [], lm.group(1) + "  "
        for n in sorted(per):
            key = " ".join(map(str, sorted(per[n])))
            if rows and rows[-1][2] == n - 1 and rows[-1][0] == key:
                rows[-1][2] = n
            else:
                rows.append([key, n, n])
        body = "\n".join(f'{ind}<layer_filament_list filament_list="{k}" layer_ranges="{a} {b}" />'
                         for k, a, b in rows)
        blk = blk.replace(lm.group(0), f"{lm.group(1)}<layer_filament_lists>\n{body}\n{lm.group(3)}"
                                       "</layer_filament_lists>")
    return xml.replace(m.group(0), blk)


def add_overlay(gcode_3mf_in, out_path, plate, polylines, surface_z=None, slot=1, width=0.45, height=0.25,
                tool=None, speed=20.0, travel_speed=600.0, fan=0.0, nozzle_temp=None, accel=1000, ds=0.25,
                z_offset=0.0, min_piece=1.0, colour=None, tray_id=None, cell=0.1, max_air=0.45, max_drop=None,
                batches=None, batch_margin=0.1, min_pass=5.0, retract=1.0, wipe=2.5, wipe_speed=30.0, z_hop=0.4,
                ramp=1.0, ramp_factor=0.5, retract_short=0.4, unretract_less=0.07, short_path=10.0, coast=0.3,
                short_hop=3.0, join_tol=0.05, min_fragment=4.0, wedge_fill=0.15, max_flow=2.0, fill_window=1.0,
                raised_fill=0.15, retract_hop=1.0, wipe_short=1.0, ramp_start=False, unretract_less_tc=0.4,
                travel_margin=0.2, travel_accel=10000, slope_speed=15.0, slope_flow=1.2, slope_z_offset=-0.03,
                self_stack=None, one_pass=None):
    """Add non-planar overlay passes in AMS slot `slot` (1-based) to plate `plate` of a sliced *.gcode.3mf
    and write the result to out_path. ``batches``: None = one pass after the print; "auto" = passes during
    the print at heights chosen so every line fits the toolhead window; or a list of Z (each rounded up to
    a layer top). Returns an OverlayReport. See the module docstring."""
    tool = tool or Toolhead()
    air_limit = 0.1
    with zipfile.ZipFile(gcode_3mf_in) as z:
        gname = f"Metadata/plate_{plate}.gcode"
        lines = z.read(gname).decode("utf-8").split("\n")
    end_idx = next(i for i, ln in enumerate(lines) if ln.startswith(END_MARK))
    if lines[end_idx - 1].startswith("; FEATURE: Custom"):
        end_idx -= 1
    if any(ln.startswith(OV_START) for ln in lines[:end_idx]):
        raise ValueError("plate already has an overlay")
    cfg = parse_config(lines)
    if colour:
        cols = cfg["filament_colour"].split(";")
        cols[slot - 1] = colour
        cfg["filament_colour"] = ";".join(cols)
    bedp = [tuple(map(float, p.split("x"))) for p in cfg.get("printable_area", "0x0,256x256").split(",")]
    bed = (max(p[0] for p in bedp), max(p[1] for p in bedp))
    seg = extrusion_segments(lines[:end_idx])
    ins = layer_insertions(lines, end_idx)
    where = {round(z, 4): (i, n) for z, i, n in ins[:-1]}
    tops = [z for z, _, _ in ins]
    if batches is None:
        zs = [None]
    elif isinstance(batches, str):
        zs = "auto"
    else:
        zs = []
        for zq in sorted(batches):
            above = [t for t in tops if t >= zq - 1e-6]
            z = None if not above or above[0] >= tops[-1] - 1e-6 else above[0]
            if z not in zs:
                zs.append(z)
        zs = sorted(zs, key=lambda v: math.inf if v is None else v)
    if max_drop is None:
        max_drop = float(cfg.get("layer_height", "0.2")) + 0.15
    if join_tol:
        polylines = join_polylines([(xy, width if w is None else w) for xy, w in polylines], join_tol)
    rep = plan_paths(polylines, seg, tool, width, height, zs, ds, z_offset, min_piece, max_air=max_air,
                     max_drop=max_drop, batch_margin=batch_margin, cell=cell, bed=bed, surface_z=surface_z,
                     min_pass=min_pass, layer_tops=tops, min_fragment=min_fragment, wedge_fill=wedge_fill,
                     max_flow=max_flow, fill_window=fill_window, raised_fill=raised_fill,
                     slope_z_offset=slope_z_offset, self_stack=self_stack, one_pass=one_pass)
    rep.slot = slot
    if not rep.paths:
        raise ValueError("no overlay path survived the collision check: " + rep.summary())
    # one G-code block per pass that has paths
    passes = []
    for k, zk in enumerate(rep.batch_z):
        paths = [p for p in rep.paths if p[3] == k]
        if paths:
            idx, n = (end_idx, ins[-1][2]) if zk is None else where[round(zk, 4)]
            passes.append((idx, n, k, zk))
    states = _states(lines, [p[0] for p in passes])
    tc_orig = np.cumsum([0] + [1 if _TC.match(ln) else 0 for ln in lines])
    rep.toolchanges_before = int(tc_orig[-1])
    pieces, prev, inserted, t_total = [], 0, 0, 0.0
    add_mm, blocks_t, layers, rep.passes = {}, [], [], []
    for idx, n, k, zk in passes:
        final = zk is None
        paths = [p for p in rep.paths if p[3] == k]
        st = states[idx]
        z_layer = ins[-1][0] if final else zk
        blk, info = _pass_gcode(cfg, st, k, z_layer, final, paths, rep.checkers[k], slot,
                                int(tc_orig[idx]) + inserted, n, height, speed, travel_speed, fan, nozzle_temp,
                                accel, retract, wipe, wipe_speed, z_hop, ramp, ramp_factor, retract_short,
                                unretract_less, short_path, coast, short_hop, retract_hop=retract_hop,
                                wipe_short=wipe_short, ramp_start=ramp_start, unretract_less_tc=unretract_less_tc,
                                travel_margin=travel_margin, travel_accel=travel_accel, slope_speed=slope_speed,
                                slope_flow=slope_flow)
        pieces += lines[prev:idx]
        blocks_t.append((len(pieces), info["t"]))
        pieces += blk
        prev = idx
        inserted += info["changes"]
        t_total += info["t"]
        add_mm[slot] = add_mm.get(slot, 0.0) + info["e"]
        for s, v in info["flush"].items():
            add_mm[s] = add_mm.get(s, 0.0) + v
        layers.append(n)
        rep.e_mm += info["e"]
        rep.flush_mm += sum(info["flush"].values())
        rep.travel_mm += info["travel"]
        lens = [float(_seg_len(p[0]).sum()) for p in paths]
        airs = [a for p, a in zip(rep.paths, rep.air) if p[3] == k]
        over = sum(float((_seg_len(p[0]) * (np.maximum(a[:-1], a[1:]) > air_limit)).sum())
                   for p, a in zip(paths, airs))
        rep.passes.append({"z": z_layer, "final": final, "layer": n, "paths": len(paths), "mm": sum(lens),
                           "mean_mm": sum(lens) / len(lens), "changes": info["changes"],
                           "e_mm": info["e"], "e_nominal_mm": info["e_nominal"],
                           "flow": info["e"] / max(info["e_nominal"], 1e-9),
                           "air_max": max(float(a.max()) for a in airs), f"air_over_{air_limit}_mm": over})
    tail = lines[prev:]
    final = any(p["final"] for p in rep.passes)
    top = max(p[0][:, 2].max() for p in rep.paths)
    if final:
        # the end G-code first lifts to max_layer_z + 0.8 (rendered for the original top) and then moves
        # sideways to the cutter / parking position: keep that lift above the overlay beads as well
        for i, ln in enumerate(tail[:40]):
            m = re.match(r"^(G[01] Z)([\d.]+)(.*)$", ln)
            if m:
                if float(m.group(2)) < top + 0.8:
                    tail[i] = f"{m.group(1)}{_f(top + 0.8)}{m.group(3)} ; raised above the overlay"
                break
    rep.time_s = t_total
    rep.toolchanges_after = rep.toolchanges_before + inserted
    dens = cfg_value(cfg, "filament_density") if "filament_density" in cfg else None
    add_g = {s: v * FIL_AREA * (float(dens[s - 1]) if dens else DENSITY_DEFAULT) / 1000 for s, v in add_mm.items()}
    new_lines = _patch_gcode(pieces + tail, add_mm, add_g, blocks_t, t_total, final, top, slot)
    gcode = "\n".join(new_lines).encode("utf-8")
    md5 = hashlib.md5(gcode).hexdigest().upper()
    seq_tc = [int(m.group(1)) + 1 for ln in new_lines if (m := _TC.match(ln))]
    with zipfile.ZipFile(gcode_3mf_in) as zin, zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            data = zin.read(name)
            if name == gname:
                data = gcode
            elif name == gname + ".md5":
                data = md5.encode()
            elif name == "Metadata/slice_info.config":
                data = _patch_slice_info(data.decode(), plate, slot, cfg, {s: v / 1000 for s, v in add_mm.items()},
                                         add_g, t_total, layers, tray_id).encode()
            elif name == "Metadata/filament_sequence.json":
                d = json.loads(data)
                key = f"plate_{plate}"
                if key in d:
                    seq = d[key].get("sequence", [])
                    if len(seq) == rep.toolchanges_before + 1:
                        seq = seq[:1] + seq_tc          # first filament + one entry per change
                    else:
                        seq = seq + [slot]
                    d[key]["sequence"] = seq
                    if "nozzle_sequence" in d[key]:
                        d[key]["nozzle_sequence"] = [0] * len(seq)
                data = json.dumps(d, separators=(",", ":")).encode()
            elif name == f"Metadata/plate_{plate}.json":
                d = json.loads(data)
                ids = d.get("filament_ids", [])
                if slot - 1 not in ids:
                    cols = d.get("filament_colors", [])
                    pairs = sorted(zip(ids, cols) if len(cols) == len(ids) else [(i, None) for i in ids])
                    pairs.append((slot - 1, cfg["filament_colour"].split(";")[slot - 1]))
                    pairs.sort()
                    d["filament_ids"] = [p[0] for p in pairs]
                    if len(cols) == len(ids):
                        d["filament_colors"] = [p[1] for p in pairs]
                data = json.dumps(d).encode()
            elif name == "Metadata/project_settings.config" and colour:
                d = json.loads(data)
                d["filament_colour"][slot - 1] = colour
                data = json.dumps(d, indent=4).encode()
            zout.writestr(item, data)
    rep.grams = sum(add_g.values())
    return rep


# --- validation --------------------------------------------------------------------------------------
def move_samples(lines, start=0, step=0.1):
    """Nozzle tip positions every <= step mm along every move (G0-G3, arcs linearised, G90/G91) at or
    after line `start` (state tracked from the top): (N, 3) xyz and (N,) line index."""
    x = y = z = 0.0
    rel = False
    sg = array("d")
    for i, ln in enumerate(lines):
        s = ln.lstrip()
        if not s or s[0] == ";":
            continue
        if s.startswith("G91"):
            rel = True
            continue
        if s.startswith("G90"):
            rel = False
            continue
        if not s.startswith(_MOVE):
            continue
        w = _words(s)
        nx_ = x + w.get("X", 0.0) if rel else w.get("X", x)
        ny_ = y + w.get("Y", 0.0) if rel else w.get("Y", y)
        nz = z + w.get("Z", 0.0) if rel else w.get("Z", z)
        if i >= start:
            if s[:3] in ("G2 ", "G3 ") and ("I" in w or "J" in w):
                ww = dict(w, X=nx_, Y=ny_)
                pts = _arc_points(x, y, ww, s[:3] == "G2 ")
                zs = np.linspace(z, nz, len(pts) + 1)
                px, py, pz = x, y, z
                for (qx, qy), qz in zip(pts, zs[1:]):
                    sg.extend((px, py, pz, qx, qy, qz, i))
                    px, py, pz = qx, qy, qz
            else:
                sg.extend((x, y, z, nx_, ny_, nz, i))
        x, y, z = nx_, ny_, nz
    if not len(sg):
        return np.zeros((0, 3)), np.zeros(0, int)
    s = np.frombuffer(sg, dtype=np.float64).reshape(-1, 7)
    ln = np.hypot(s[:, 3] - s[:, 0], s[:, 4] - s[:, 1])
    n = np.maximum(np.ceil(ln / step).astype(np.int64), 1) + 1
    k = np.repeat(np.arange(len(s)), n)
    t = (np.arange(n.sum()) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n - 1, n)
    xyz = s[k, 0:3] + (s[k, 3:6] - s[k, 0:3]) * t[:, None]
    return xyz, s[k, 6].astype(np.int64)


def validate(gcode_3mf, plate=1, png=None, tool=None, report=None, height=None, cell=0.1, self_check=False):
    """Parse a plate with overlay passes: md5, tool changes, overlay length, clearances of every pass
    against what was printed before it, and every later move (extrusion, travel, tool change) against the
    beads already drawn. Optional PNG plot. Returns a dict.
    ``self_check``: also check each extrusion run against its own earlier bead where it comes back over
    itself (``add_overlay(self_stack=...)``): keys self_min_clear / self_hits, and that bead counts as
    support in the air figures."""
    tool = tool or Toolhead()
    with zipfile.ZipFile(gcode_3mf) as z:
        raw = z.read(f"Metadata/plate_{plate}.gcode")
        md5 = z.read(f"Metadata/plate_{plate}.gcode.md5").decode().strip().upper()
        md5_ok = hashlib.md5(raw).hexdigest().upper() == md5
        si = z.read("Metadata/slice_info.config").decode()
    lines = raw.decode("utf-8").split("\n")
    cfg = parse_config(lines)
    tcs = [int(m.group(1)) for ln in lines if (m := _TC.match(ln))]
    m73e = [int(m.group(1)) for ln in lines if (m := re.match(r"^M73 E(\d+)\s*$", ln))]
    starts = [i for i, ln in enumerate(lines) if ln.startswith(OV_START)]
    ends = [i for i, ln in enumerate(lines) if ln.startswith(OV_END)]
    if not starts or len(starts) != len(ends):
        raise ValueError("no / unbalanced overlay blocks in this plate")
    if height is None:
        lh = [float(ln.split(":")[1]) for a in starts for ln in lines[a:a + 4] if ln.startswith("; LAYER_HEIGHT:")]
        height = lh[0] if lh else (report.height if report else 0.25)
    bedp = [tuple(map(float, p.split("x"))) for p in cfg.get("printable_area", "0x0,256x256").split(",")]
    bed = (max(p[0] for p in bedp), max(p[1] for p in bedp))
    paths, batch_of, pts_all, gaps, cones, bodies, tclear, gap_pts = [], [], [], [], [], [], [], []
    gap_w, tclear_body, self_cl = [], [], []
    # bead_pts: x, y, top, line the bead exists from, end line of its pass
    bead_pts, last_hf, pass_z, wmax = [], None, [], 0.0
    for k, (a, b) in enumerate(zip(starts, ends)):
        m = re.search(r"after z=([\d.]+)", lines[a])
        pass_z.append(float(m.group(1)) if m else float("nan"))
        hf = rasterize_segments(extrusion_segments(lines[:a], stop=(END_MARK,)), cell, bed)
        last_hf = hf
        chk = _Checker(hf, tool, 0.0)
        st = _states(lines, [a])[a]
        x, y, zc = st["x"], st["y"], st["z"]
        cur, mine, w_now, in_tc = None, [], 0.45, False
        travel_line = np.zeros(b, bool)
        for i in range(a, b):
            ln = lines[i]
            if _TC.match(ln):
                in_tc = True                              # the printer's change block: not ours to parse
            elif ln.startswith("M621 S"):
                in_tc = False
            if in_tc:
                continue
            if ln.startswith("; LINE_WIDTH:"):
                w_now = float(ln.split(":")[1])
            if not ln.startswith("G1 "):
                continue
            w = _words(ln)
            nx_, ny_, nz = w.get("X", x), w.get("Y", y), w.get("Z", zc)
            if w.get("E", 0) > 0 and ("X" in w or "Y" in w):
                if cur is None:
                    cur = [(x, y, zc, 0.0)]
                cur.append((nx_, ny_, nz, w["E"]))
            else:
                if cur is not None and ("X" in w or "Y" in w or "Z" in w):
                    p = np.array(cur)
                    mine.append((p, w_now))
                    wmax = max(wmax, w_now)
                    q = _resample(p[:, :3], 0.1)
                    bead_pts.append(np.column_stack([q, np.full(len(q), i), np.full(len(q), b)]))
                    cur = None
                travel_line[i] = ("X" in w or "Y" in w) and "E" not in w      # wipes are checked below
            x, y, zc = nx_, ny_, nz
        if cur is not None:
            raise ValueError(f"overlay pass {k + 1} ends while extruding")
        if not mine:
            continue
        # air under the bead: nozzle tip - bead height extruded (from E) - support (printed surface, or a bead
        # drawn earlier in this pass: crossings ride on it)
        ms = re.search(r"slot (\d+)", lines[a])
        fl = cfg_value(cfg, "filament_flow_ratio") if "filament_flow_ratio" in cfg else None
        flow = float(fl[int(ms.group(1)) - 1]) if fl and ms else 1.0
        earlier = []
        for p, wd in mine:
            xyz3 = p[:, :3]
            ln3 = np.linalg.norm(np.diff(xyz3, axis=0), axis=1)
            hseg = p[1:, 3] * FIL_AREA / flow / (wd * np.maximum(ln3, 1e-9))
            q = [xyz3[j] + (xyz3[j + 1] - xyz3[j]) * t[:, None]
                 for j in range(len(ln3)) for t in [np.linspace(0, 1, max(2, int(ln3[j] / 0.25) + 2))]]
            nq = [max(2, int(ln3[j] / 0.25) + 2) for j in range(len(ln3))]
            hq = np.concatenate([np.full(nq[j], hseg[j]) for j in range(len(ln3))])
            gap_w.append(np.concatenate([np.full(nq[j], ln3[j] / nq[j]) for j in range(len(ln3))]))
            q = np.vstack(q)
            sup = hf.at(q[:, :2]).astype(float)
            if self_check:
                skip = 2 * (tool.tip_radius + 0.125 + 0.5 * wd) + 0.25
                sup = np.maximum(sup, _self_support(q, wd, False, skip))
                pr = _self_pairs(q, False, 0.5 * wd + tool.tip_radius, skip)
                if len(pr):
                    self_cl.append(q[pr[:, 1], 2] - q[pr[:, 0], 2])
            if earlier:
                e = np.vstack(earlier)
                nb = cKDTree(e[:, :2]).query_ball_point(q[:, :2], 0.5 * wd)
                sup = np.maximum(sup, [e[ix, 2].max() if ix else -np.inf for ix in nb])
            gaps.append(q[:, 2] - hq - sup)
            gap_pts.append(q)
            earlier.append(_resample(xyz3, 0.1))
        pts = np.vstack([_resample(p[:, :3], 0.25) for p, _ in mine])
        c, bd = chk.clearance(pts[:, :2], pts[:, 2])
        cones.append(c)
        bodies.append(bd)
        txyz, tli = move_samples(lines[:b], a, step=0.5 * cell)
        sel = travel_line[tli]
        if sel.any():
            # real toolhead clearance of travels (and coasting ends) over the print: tip face, cone, housing
            tp, tz = txyz[sel], txyz[sel, 2]
            c_t, b_t = chk.clearance(tp[:, :2], tz)
            tclear.append(float(np.minimum(c_t, tz - hf.max_disk(tp[:, :2], tool.tip_radius)).min()))
            tclear_body.append(float(b_t.min()))
        pts_all.append(pts)
        paths += [p[:, :3] for p, _ in mine]
        batch_of += [k] * len(mine)
    # every move after a bead was drawn (later paths of the same pass, travel, tool changes, later layers)
    # against that bead: nozzle tip within half a bead + tip radius of its centre line must be above its top
    bp = np.vstack(bead_pts)
    xyz, li = move_samples(lines, int(bp[:, 3].min()) + 1, step=0.1)
    near = xyz[:, 2] < bp[:, 2].max() + 2.0
    xyz, li = xyz[near], li[near]
    r = wmax / 2 + tool.tip_radius
    pairs = cKDTree(bp[:, :2]).sparse_distance_matrix(cKDTree(xyz[:, :2]), r, output_type="ndarray")
    pb, ps = pairs["i"], pairs["j"]
    later = li[ps] > bp[pb, 3]
    pb, ps = pb[later], ps[later]
    cl = xyz[ps, 2] - bp[pb, 2]
    same = li[ps] < bp[pb, 4]
    later_min = float(cl.min()) if len(cl) else float("inf")
    later_hits = int((cl < -1e-6).sum())
    own_hits = int((cl[same] < -1e-6).sum())
    # what the hits are: line kind and layer
    kinds = {}
    if later_hits:
        layer_at = np.zeros(len(lines), int)
        ov = np.zeros(len(lines), bool)
        for a, b in zip(starts, ends):
            ov[a:b + 1] = True
        n = 0
        for i, ln in enumerate(lines):
            if ln.startswith("; CHANGE_LAYER"):
                n += 1
            layer_at[i] = n
        for j in np.unique(li[ps][cl < -1e-6]):
            w = _words(lines[j])
            kind = ("overlay " if ov[j] else "print ") + (
                "extrusion" if w.get("E", 0) > 0 else "wipe" if "E" in w else "travel")
            d = kinds.setdefault(kind, {"lines": 0, "layers": set(), "min": 0.0})
            d["lines"] += 1
            d["layers"].add(int(layer_at[j]))
            d["min"] = min(d["min"], float(cl[(li[ps] == j)].min()))
        kinds = {k: f"{v['lines']} lines, layers {sorted(v['layers'])}, min {v['min']:.2f}" for k, v in kinds.items()}
    pts = np.vstack(pts_all)
    gap, cone, body = np.concatenate(gaps), np.concatenate(cones), np.concatenate(bodies)
    length = float(sum(_seg_len(p).sum() for p in paths))
    info = {
        "md5_ok": md5_ok, "toolchanges": len(tcs), "toolchange_slots": tcs,
        "m73_e_ok": m73e == list(range(len(tcs) - 1, -1, -1)),
        "passes": len(set(batch_of)), "pass_z": pass_z,
        "pass_mm": [float(sum(_seg_len(p).sum() for p, kk in zip(paths, batch_of) if kk == k))
                    for k in range(len(starts))],
        "overlay_paths": len(paths), "overlay_mm": length,
        "dropped_mm": report.length_dropped if report else None,
        "min_clear_cone": float(cone.min()), "min_clear_body": float(body.min()),
        "min_clear_travel": min(tclear) if tclear else float("nan"),
        "min_clear_travel_body": min(tclear_body) if tclear_body else float("nan"),
        "gap_min": float(gap.min()), "gap_max": float(gap.max()),
        "air_over_0.1_mm": float(np.concatenate(gap_w)[gap > 0.1].sum()),
        "air_over_0.2_mm": float(np.concatenate(gap_w)[gap > 0.2].sum()),
        "gap_max_at": np.round(np.vstack(gap_pts)[int(np.argmax(gap))], 2).tolist(),
        "later_moves_min_clear": later_min, "later_moves_hits": later_hits,
        "same_pass_hits": own_hits, "hit_kinds": kinds,
        "slice_info_has_slot": bool(re.search(rf'<filament id="{tcs[-1] + 1 if tcs else 0}" ', si)),
    }
    if self_check:
        sc = np.concatenate(self_cl) if self_cl else np.zeros(0)
        info["self_min_clear"] = float(sc.min()) if len(sc) else float("inf")
        info["self_hits"] = int((sc < -1e-6).sum())
    if png:
        # the print without the overlay beads (they would hide the air under them in the profile)
        plain = list(lines)
        for a, b in zip(starts, ends):
            plain[a:b + 1] = [";"] * (b + 1 - a)
        last_hf = rasterize_segments(extrusion_segments(plain), cell, bed)
        _plot(png, last_hf, paths, batch_of, pass_z, report, info, pts, height)
    return info


def _plot(png, hf, paths, batch_of, pass_z, report, info, pts, height):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    allxy = np.vstack([p[:, :2] for p in paths] + ([d for d, _ in report.dropped] if report else []))
    lo, hi = allxy.min(axis=0) - 8, allxy.max(axis=0) + 8
    x0, x1, y0, y1 = hf.extent
    ny, nx = hf.z.shape
    sl = (slice(max(0, int((lo[1] - y0) / hf.cell)), min(ny, int((hi[1] - y0) / hf.cell))),
          slice(max(0, int((lo[0] - x0) / hf.cell)), min(nx, int((hi[0] - x0) / hf.cell))))
    sub = hf.z[sl]
    ext = (x0 + sl[1].start * hf.cell, x0 + sl[1].stop * hf.cell, y0 + sl[0].start * hf.cell,
           y0 + sl[0].stop * hf.cell)
    cmap = plt.get_cmap("tab10")
    colours = [cmap(i % 10) for i in range(len(pass_z))] if len(pass_z) > 1 else ["#111111"]
    fig = plt.figure(figsize=(15, 10), dpi=110)
    gs = fig.add_gridspec(2, 2, width_ratios=(1.15, 1), height_ratios=(1, 1))
    ax = fig.add_subplot(gs[:, 0])
    im = ax.imshow(sub, origin="lower", extent=ext, cmap="Greens", vmin=0)
    fig.colorbar(im, ax=ax, shrink=0.6, label="printed surface z (mm, from G-code)")
    seen = set()
    for p, k in zip(paths, batch_of):
        lab = None
        if k not in seen:
            lab = f"pass {k + 1}: after z = {pass_z[k]:.2f} mm" if len(pass_z) > 1 else "overlay (printed)"
            seen.add(k)
        ax.plot(p[:, 0], p[:, 1], color=colours[k], lw=1.8, label=lab)
    if report:
        style = {"collision": ("#d62728", "dropped (toolhead collision)"),
                 "off_part": ("#ff7f0e", "dropped (off part / over an edge)"),
                 "short": ("#9467bd", "dropped (piece too short)")}
        seen = set()
        for d, why in report.dropped:
            col, lab = style[why]
            ax.plot(d[:, 0], d[:, 1], color=col, lw=1.4, ls=":", label=None if why in seen else lab)
            seen.add(why)
    ax.set_aspect("equal")
    ax.set_xlabel("bed X (mm)")
    ax.set_ylabel("bed Y (mm)")
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title("Top view: overlay paths on the sliced surface, coloured by pass")
    # profile along the longest path
    ax2 = fig.add_subplot(gs[0, 1])
    k = int(np.argmax([_seg_len(p).sum() for p in paths]))
    p = _resample(paths[k], 0.1)
    s = np.r_[0, np.cumsum(_seg_len(p))]
    surf = hf.at(p[:, :2])
    ax2.fill_between(s, 0, surf, color="#a6d8a0", step="mid", label="printed surface under the path")
    ax2.plot(s, p[:, 2] - height, color=colours[batch_of[k]], lw=1.2, label="overlay bead bottom (tip - height)")
    ax2.plot(s, p[:, 2], color="#555555", lw=0.8, ls=":", label="nozzle tip")
    ax2.set_xlabel("distance along the longest path (mm)")
    ax2.set_ylabel("z (mm)")
    ax2.set_ylim(min(surf.min(), p[:, 2].min()) - 0.5, p[:, 2].max() + 0.6)
    ax2.legend(fontsize=8, loc="lower right")
    ax2.set_title(f"Profile of the longest path ({s[-1]:.0f} mm)")
    # side view XZ
    ax3 = fig.add_subplot(gs[1, 1])
    sil = sub.max(axis=0)
    xs = ext[0] + (np.arange(sub.shape[1]) + 0.5) * hf.cell
    ax3.fill_between(xs, 0, sil, color="#a6d8a0", label="printed part, max over Y (silhouette)")
    for p, kk in zip(paths, batch_of):
        q = _resample(p, 0.25)
        ax3.scatter(q[:, 0], q[:, 2], s=1, color=colours[kk])
    for kk, zk in enumerate(pass_z):
        if len(pass_z) > 1:
            ax3.axhline(zk, color=colours[kk], lw=0.8, ls="--")
    ax3.set_xlabel("bed X (mm)")
    ax3.set_ylabel("z (mm)")
    ax3.legend(fontsize=8, loc="upper left")
    ax3.set_title("Side view (XZ): nozzle tip per pass, dashed = height the pass runs at")
    txt = (f"tool changes {info['toolchanges']} (M73 E ok: {info['m73_e_ok']}), md5 ok: {info['md5_ok']}, "
           f"{info['passes']} pass(es) after z = " + ", ".join(f"{z:.2f}" for z in pass_z) + "\n"
           f"overlay {info['overlay_paths']} paths, {info['overlay_mm']:.0f} mm"
           + (f", dropped {info['dropped_mm']:.0f} mm" if info["dropped_mm"] is not None else "")
           + f"\nmin clearance: cone {info['min_clear_cone']:.2f}, body {info['min_clear_body']:.2f}, "
           f"travel {info['min_clear_travel']:.2f} mm; later moves above beads: min "
           f"{info['later_moves_min_clear']:.2f} mm, hits {info['later_moves_hits']}; "
           f"air under bead centre {info['gap_min']:.2f}..{info['gap_max']:.2f} mm "
           f"(> 0.1 mm over {info['air_over_0.1_mm']:.1f} mm of line)")
    fig.suptitle(txt, fontsize=10, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(png)
    plt.close(fig)
