"""Non-planar overlay pass for Bambu Lab sliced files (*.gcode.3mf): P2S + AMS, single nozzle.

After the last layer of a sliced plate, switch **once** to another AMS slot (black) and draw lines and
lettering on top of the printed relief, following its surface (non-planar). This replaces black inlays
that need a tool change in almost every layer.

API
---
    hf = heightfield_from_gcode(gcode)            # printed top surface from the sliced G-code itself
    rep = add_overlay(gcode_3mf_in, out_path, plate, polylines, surface_z=None, slot=4,
                      width=0.45, height=0.25, ...)   # -> OverlayReport (rep.summary())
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
  (resampling step, 0.25 mm), ``z_offset`` (added to the tip Z), ``min_piece`` (shorter kept pieces
  are dropped, 1 mm), ``max_air`` (more air than this under the nozzle centre = hanging over an edge,
  dropped as "off part", 0.6 mm), ``colour`` / ``tray_id`` (filament entry added to slice_info /
  project settings when the slot was unused, e.g. "#000000", "GFA01").
- Coordinate helpers: ``object_bboxes(gcode_3mf, plate)`` (bed bbox per object from
  ``Metadata/plate_N.json``, present in sliced files), ``item_transforms(project_3mf)`` (build item x
  component transform per object from an unsliced project 3MF), ``placement_from_bbox(local_bbox,
  bed_bbox, rot_deg)`` and ``to_bed(xy, matrix)``.

What is written into the plate
------------------------------
Inserted after the last layer, before ``; MACHINE_END_GCODE_START`` (the hotend is still hot, the bed
still on; fans, spaghetti detector and power-loss recovery were already switched off by the slicer):
1. ``; CHANGE_LAYER`` with one extra layer (M73 L / M991 notify), so Bambu Studio's preview shows it.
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
   material fills the wedge below instead of the bead hanging in air). Greedy nearest-neighbour order. Travel:
   lift vertically, move at a Z that clears the toolhead model along the whole travel line, descend
   vertically. Retract between paths.
4. Metadata: G-code md5, header (layers, time, filament use), ``M73 P/R`` progress rescaled,
   ``slice_info.config`` (prediction, weight, used_m/used_g, filament entry added if the slot was not
   used, layer_filament_lists), ``filament_sequence.json``, ``plate_N.json`` filament ids/colours.

Note on Z: G-code Z is the nozzle tip. A bead of ``height`` fills [surface, surface + height], so the
tip runs at surface + height (not surface + height / 2, which would squash it to twice the width).
Use ``z_offset`` (e.g. -0.05) for more squish / adhesion.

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
  ``4.2 mm`` above the tip over a rectangle of +-35 mm around the nozzle (``body``). Source: the P2S
  machine profile ``"nozzle_height": "4.2"`` (resources/profiles/BBL/machine/Bambu Lab P2S 0.4
  nozzle.json; "The height of nozzle tip", src/libslic3r/PrintConfig.cpp). Bambu uses it to let the
  whole toolhead pass over objects lower than 4.2 mm (Arrange.cpp ``all_objects_are_short``,
  Print.cpp). The real duct/cover is likely higher away from the nozzle, but no measured P2S geometry
  was found (web search, Bambu wiki, MakerWorld, forum: none publish it), so the whole footprint is
  assumed at 4.2 mm. The +-35 mm footprint is an estimate of the P2S toolhead outline (not
  published); the profile's ``extruder_clearance_max_radius`` (72 mm) is the gantry envelope for
  sequential printing, not the toolhead's lower outline. **Measure your printer and pass a
  ``Toolhead(body=((hx, hy, clearance), ...))`` with several zones to relax this.**
- Margins: 0.15 mm on the cone, 0.5 mm on the body, 1.0 mm on travel moves.
Consequence: with the default model a line is only printable where the printed surface within
+-35 mm stays below tip + 3.7 mm, i.e. the local relief is < ~3.9 mm. Dropped pieces are reported.

Risks: adhesion of a 0.25 mm bead on cooled PLA (part fan is reduced, ``nozzle_temp`` can raise the
temperature); the firmware may still check things we cannot test (we cannot print); object skipping
(M624/M625) does not cover the overlay.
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
        if c in "XYZEIJ":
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

    def __init__(self, hf, tool, ds):
        self.hf, self.tool, self.ds = hf, tool, ds
        self.r_contact = tool.tip_radius + 0.5 * ds    # linear Z between samples ds apart stays above
        dy, dx, d = hf.offsets(tool.tip_radius, tool.cone_radius + hf.cell)
        self.cone = (dy, dx, tool.cone_z(np.maximum(d - hf.cell, 0.0)))
        self.bodies = [(hf.maxfilter_box(x0, x1, y0, y1), clr) for x0, x1, y0, y1, clr in tool.boxes()]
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


def plan_paths(polylines, hf, tool, width, height, ds=0.25, z_offset=0.0, min_piece=1.0, material_min=0.05,
               max_air=0.6):
    """Resample, lift onto the surface, check collisions. Returns OverlayReport with kept paths.
    Points with more than ``max_air`` mm between the bead bottom and the surface under the nozzle centre
    (i.e. hanging over a terrace edge or cliff) count as off the part."""
    chk = _Checker(hf, tool, ds)
    rep = OverlayReport(height=height)
    for xy, w in polylines:
        xy = np.asarray(xy, float)
        w = width if w is None else float(w)
        if len(xy) < 2:
            continue
        closed = bool(np.allclose(xy[0], xy[-1]))
        pts = np.round(_resample(xy, ds), 3)            # G-code precision: check what is written
        seg = _seg_len(pts)
        rep.length_in += seg.sum()
        tip = chk.contact(pts) + height + z_offset
        under = hf.at(pts)
        # bead height actually filled under the nozzle centre: on slopes / layer steps the tip rides on the
        # high side, so extrude more (up to 2x) to fill the wedge below instead of printing into air
        h_eff = np.clip(tip - under, height, 2.0 * height)
        # on the part, and not hanging over an edge (contact is the max over the tip disk, so on slopes
        # the bead bottom is a little above the surface under the centre; over a cliff it is far above)
        on = (under > material_min) & (tip - z_offset - height - under <= max_air)
        cone, body = chk.clearance(pts, tip)
        ok = on & (cone >= tool.margin_cone) & (body >= tool.margin_body)
        # also check the segment midpoints (the tip moves linearly between samples)
        cone_m, body_m = chk.clearance(0.5 * (pts[:-1] + pts[1:]), 0.5 * (tip[:-1] + tip[1:]))
        seg_ok = ok[:-1] & ok[1:] & (cone_m >= tool.margin_cone) & (body_m >= tool.margin_body)
        # runs of good segments -> pieces; shorter than min_piece -> dropped
        edges = np.flatnonzero(np.diff(np.r_[0, seg_ok.astype(np.int8), 0]))
        keep = np.zeros_like(seg_ok)
        for a, b in zip(edges[::2], edges[1::2]):            # segments a..b-1, points a..b
            if seg[a:b].sum() >= min_piece:
                keep[a:b] = True
                xyz = np.column_stack([pts[a:b + 1], tip[a:b + 1], h_eff[a:b + 1]])
                rep.paths.append((xyz, w, closed and a == 0 and b == len(seg)))
                rep.min_clear_cone = min(rep.min_clear_cone, float(cone[a:b + 1].min()), float(cone_m[a:b].min()))
                rep.min_clear_body = min(rep.min_clear_body, float(body[a:b + 1].min()), float(body_m[a:b].min()))
        rep.length_kept += seg[keep].sum()
        edges = np.flatnonzero(np.diff(np.r_[0, (~keep).astype(np.int8), 0]))
        hit = (cone < tool.margin_cone) | (body < tool.margin_body)
        hit_m = (cone_m < tool.margin_cone) | (body_m < tool.margin_body)
        for a, b in zip(edges[::2], edges[1::2]):
            if (under[a:b + 1] <= material_min).mean() > 0.5:
                why = "off_part"                     # mostly beside the part
            elif hit[a:b + 1].any() or hit_m[a:b].any():
                why = "collision"
            elif not on[a:b + 1].all():
                why = "off_part"                     # hanging over an edge
            else:
                why = "short"
            rep.dropped.append((pts[a:b + 1], why))
            setattr(rep, f"dropped_{why}", getattr(rep, f"dropped_{why}") + seg[a:b].sum())
    rep._checker = chk
    return rep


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


def order_paths(paths, start=(0.0, 0.0)):
    """Greedy nearest neighbour; open paths may be reversed, closed loops start at their nearest vertex."""
    n = len(paths)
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
        xyz, w, _ = paths[bi]
        if mode == 1:
            xyz = xyz[::-1]
        elif mode >= 2:
            k = mode - 2
            xyz = np.vstack([xyz[k:-1], xyz[:k + 1]])
        out.append((xyz, w))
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


def build_overlay_gcode(lines, end_idx, cfg, rep, slot, speed, travel_speed, fan, nozzle_temp, accel):
    """G-code text of the overlay block; fills rep timings/E. lines[:end_idx] is the original print."""
    cur = _last(r"^T(\d+)\s*$", lines, end_idx, cast=int)
    cur = 0 if cur is None or cur >= 255 else cur
    nxt = slot - 1
    z_now = _last(r"^G[0-3] .*Z([-\d.]+)", lines, end_idx) or 0.0
    max_layer_z = _last(r"^; Z_HEIGHT: ([\d.]+)", lines, end_idx) or z_now
    n_layers = sum(1 for ln in lines[:end_idx] if ln.startswith("; CHANGE_LAYER"))
    tc_before = sum(1 for ln in lines[:end_idx] if re.match(r"^M620 S(\d+)A\s*$", ln))
    rep.toolchanges_before = tc_before
    fz = 1200.0                                                         # Z feed mm/min
    ret = float(cfg.get("retraction_length", "0.8").split(",")[0])
    ret_tc = float(cfg.get("retract_length_toolchange", "2").split(",")[0])
    flow = float(cfg_value(cfg, "filament_flow_ratio")[nxt]) if "filament_flow_ratio" in cfg else 1.0
    chk = rep._checker
    out = [f"{OV_START} gcode_overlay.py: slot {slot}, {len(rep.paths)} paths, {rep.length_kept:.1f} mm",
           "; CHANGE_LAYER", f"; Z_HEIGHT: {_f(max(p[0][:, 2].max() for p in rep.paths))}",
           f"; LAYER_HEIGHT: {_f(rep.height)}", f"M73 L{n_layers + 1}",
           f"M991 S0 P{n_layers} ;notify layer change"]
    t = 0.0
    if cur != nxt:
        tc, flush = toolchange_gcode(cfg, cur, nxt, max_layer_z, z_now, tc_before + 1, n_layers)
        tc = re.sub(rf"^(T{nxt})\s*$", r"\1\nM73 E0", tc, count=1, flags=re.M)
        out += [f"G1 E-{_f(max(ret_tc - ret, 0))} F1800", "; filament end gcode ", tc]
        rep.flush_mm = flush
        rep.toolchanges_after = tc_before + 1
        t += 60.0 + flush / (float(cfg_value(cfg, "filament_max_volumetric_speed")[nxt]) / BAMBU_AREA)
        z_cur = max_layer_z + 3.0
        unret = ret_tc
    else:
        rep.toolchanges_after = tc_before
        z_cur = z_now
        unret = ret
    if nozzle_temp:
        out.append(f"M109 S{int(nozzle_temp)} ; overlay nozzle temperature")
    out += [f"M106 S{int(round(fan * 255))} ; part fan for the overlay", "; filament start gcode",
            f"M204 S{int(accel)}", "; FEATURE: Top surface"]
    ordered = order_paths(rep.paths, start=(0.0, 0.0))
    pos = None
    for xyz, w in ordered:
        xyz = _simplify(xyz)
        a = xyz[0]
        if pos is None:                                   # coming from the AMS cutter: clear everything
            zt = float(chk.travel_z.max())
            dist = 0.0
        else:
            zt = chk.travel_height(pos, a[:2])
            dist = float(np.hypot(*(a[:2] - pos)))
        zt = max(zt, z_cur + 0.4, a[2] + 0.4)
        out.append(f"; LINE_WIDTH: {_f(w)}")
        out.append(f"G1 Z{_f(zt)} F{int(fz)}")
        out.append(f"G1 X{_f(a[0])} Y{_f(a[1])} F{int(travel_speed * 60)}")
        out.append(f"G1 Z{_f(a[2])} F{int(fz)}")
        out.append(f"G1 E{_f(unret)} F1800")
        unret = ret
        t += (zt - z_cur + zt - a[2]) / (fz / 60) + dist / travel_speed + 1.0
        rep.travel_mm += dist
        seg3 = np.linalg.norm(np.diff(xyz[:, :3], axis=0), axis=1)
        h = 0.5 * (xyz[1:, 3] + xyz[:-1, 3]) if xyz.shape[1] > 3 else np.full(len(seg3), rep.height)
        e = w * h * seg3 / FIL_AREA * flow
        out.append(f"G1 F{int(speed * 60)}")
        for (x, y, z), de in zip(xyz[1:, :3], e):
            out.append(f"G1 X{_f(x)} Y{_f(y)} Z{_f(z)} E{de:.5f}")
        rep.e_mm += float(e.sum())
        t += seg3.sum() / speed
        out.append(f"G1 E-{_f(ret)} F1800")
        z_cur = float(xyz[-1, 2])
        pos = xyz[-1, :2]
    out.append(f"G1 Z{_f(max(z_cur + 1.0, max_layer_z + 1.0))} F{int(fz)}")
    out += ["M106 S0", OV_END]
    rep.time_s = t
    return "\n".join(out) + "\n", n_layers, cur


def _patch_header(lines, end_idx, rep, slot, extra_g, n_layers, t_add):
    """Header lines and M73 progress / filament-change counters of the original part."""
    out = []
    t0 = None
    for ln in lines[:300]:
        m = re.match(r"; model printing time: .*; total estimated time: (?:(\d+)h )?(?:(\d+)m )?(\d+)s", ln)
        if m:
            t0 = int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3))
    e_total = rep.e_mm + rep.flush_mm
    for i, ln in enumerate(lines[:end_idx]):
        if ln.startswith("; ") and i < 300:
            if ln.startswith("; total layer number:"):
                ln = f"; total layer number: {n_layers + 1}"
            elif ln.startswith("; total filament length [mm] :"):
                ln = _add_at(ln, slot, e_total, "%.2f")
            elif ln.startswith("; total filament volume [cm^3] :"):
                ln = _add_at(ln, slot, e_total * FIL_AREA, "%.2f")
            elif ln.startswith("; total filament weight [g] :"):
                ln = _add_at(ln, slot, extra_g, "%.2f")
            elif ln.startswith("; filament: "):
                ids = sorted({int(v) for v in ln[12:].split(",") if v.strip()} | {slot})
                ln = "; filament: " + ",".join(map(str, ids))
            elif ln.startswith("; max_z_height:"):
                top = max(p[0][:, 2].max() for p in rep.paths)
                ln = f"; max_z_height: {max(float(ln.split(':')[1]), top):.2f}"
            elif ln.startswith("; model printing time:") and t0 is not None:
                ln = re.sub(r"total estimated time: .*", "total estimated time: " + _hms(t0 + t_add), ln)
        elif ln.startswith("M73 P"):
            m = re.match(r"M73 P(\d+) R(\d+)\s*$", ln)
            if m and t0:
                r = int(m.group(2)) + int(round(t_add / 60))
                p = int(100 * (t0 + t_add - r * 60) / (t0 + t_add))
                ln = f"M73 P{max(0, min(99, p))} R{r}"
        elif ln.startswith("M73 E"):
            m = re.match(r"M73 E(\d+)\s*$", ln)
            if m:
                ln = f"M73 E{int(m.group(1)) + 1}"
        out.append(ln)
    return out, t0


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


def _patch_slice_info(xml, plate, slot, cfg, add_m, add_g, t_add, n_layers, tray_id):
    m = re.search(rf'  <plate>\s*<metadata key="index" value="{plate}"/>.*?</plate>', xml, re.S)
    blk = m.group(0)
    blk = re.sub(r'(key="prediction" value=")(\d+)', lambda q: f"{q.group(1)}{int(q.group(2)) + int(t_add)}", blk)
    blk = re.sub(r'(key="weight" value=")([\d.]+)', lambda q: f"{q.group(1)}{float(q.group(2)) + add_g:.2f}", blk)
    fm = re.search(rf'<filament id="{slot}" [^>]*/>', blk)
    if fm:
        f = fm.group(0)
        f = re.sub(r'used_m="([\d.]+)"', lambda q: f'used_m="{float(q.group(1)) + add_m:.2f}"', f)
        f = re.sub(r'used_g="([\d.]+)"', lambda q: f'used_g="{float(q.group(1)) + add_g:.2f}"', f)
        blk = blk.replace(fm.group(0), f)
    else:
        colours = cfg_value(cfg, "filament_colour")
        ftype = cfg_value(cfg, "filament_type")[slot - 1]
        if tray_id is None:
            t = re.search(r'tray_info_idx="([^"]*)"', blk)
            tray_id = t.group(1) if t else ""
        nd = float(cfg_value(cfg, "nozzle_diameter")[0])
        new = (f'<filament id="{slot}" tray_info_idx="{tray_id}" type="{ftype}" color="{colours[slot - 1]}" '
               f'used_m="{add_m:.2f}" used_g="{add_g:.2f}" group_id="0" nozzle_diameter="{nd:.2f}" '
               f'volume_type="Standard" used_for_object="true" used_for_support="false" '
               f'total_load_time="30.00" total_unload_time="30.00"/>')
        fils = list(re.finditer(r'    <filament id="(\d+)" [^>]*/>\n', blk))
        before = [f for f in fils if int(f.group(1)) > slot]
        if before:
            pos = before[0].start()
        elif fils:
            pos = fils[-1].end()
        else:
            pos = blk.index("  </plate>")
        blk = blk[:pos] + "    " + new + "\n" + blk[pos:]
    if "</layer_filament_lists>" in blk:
        blk = blk.replace("    </layer_filament_lists>",
                          f'      <layer_filament_list filament_list="{slot - 1}" '
                          f'layer_ranges="{n_layers} {n_layers}" />\n'
                          "    </layer_filament_lists>")
    return xml.replace(m.group(0), blk)


def add_overlay(gcode_3mf_in, out_path, plate, polylines, surface_z=None, slot=4, width=0.45, height=0.25,
                tool=None, speed=20.0, travel_speed=200.0, fan=0.3, nozzle_temp=None, accel=1000, ds=0.25,
                z_offset=0.0, min_piece=1.0, colour=None, tray_id=None, cell=0.1, max_air=0.6):
    """Append a non-planar overlay pass in AMS slot `slot` (1-based) to plate `plate` of a sliced
    *.gcode.3mf and write the result to out_path. Returns an OverlayReport. See the module docstring."""
    tool = tool or Toolhead()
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
    bed = [tuple(map(float, p.split("x"))) for p in cfg.get("printable_area", "0x0,256x256").split(",")]
    hf = rasterize_segments(extrusion_segments(lines[:end_idx]), cell, (max(p[0] for p in bed),
                                                                        max(p[1] for p in bed)))
    if surface_z is not None:
        hf = hf.combine(surface_z)
    rep = plan_paths(polylines, hf, tool, width, height, ds, z_offset, min_piece, max_air=max_air)
    rep.slot = slot
    if not rep.paths:
        raise ValueError("no overlay path survived the collision check: " + rep.summary())
    block, n_layers, _ = build_overlay_gcode(lines, end_idx, cfg, rep, slot, speed, travel_speed, fan,
                                             nozzle_temp, accel)
    e_total = rep.e_mm + rep.flush_mm
    density = float(cfg_value(cfg, "filament_density")[slot - 1]) if "filament_density" in cfg else DENSITY_DEFAULT
    grams = e_total * FIL_AREA * density / 1000
    head, t0 = _patch_header(lines, end_idx, rep, slot, grams, n_layers, rep.time_s)
    block = block.rstrip("\n").split("\n")
    if t0:
        t1 = t0 + rep.time_s
        block.insert(1, f"M73 P{min(99, int(100 * t0 / t1))} R{int(round(rep.time_s / 60))}")
    tail = lines[end_idx:]
    # the end G-code first lifts to max_layer_z + 0.8 (rendered for the original top) and then moves
    # sideways to the cutter / parking position: keep that lift above the overlay beads as well
    top = max(p[0][:, 2].max() for p in rep.paths)
    for i, ln in enumerate(tail[:40]):
        m = re.match(r"^(G[01] Z)([\d.]+)(.*)$", ln)
        if m:
            if float(m.group(2)) < top + 0.8:
                tail[i] = f"{m.group(1)}{_f(top + 0.8)}{m.group(3)} ; raised above the overlay"
            break
    new_lines = head + block + tail
    gcode = "\n".join(new_lines).encode("utf-8")
    md5 = hashlib.md5(gcode).hexdigest().upper()
    with zipfile.ZipFile(gcode_3mf_in) as zin, zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            data = zin.read(name)
            if name == gname:
                data = gcode
            elif name == gname + ".md5":
                data = md5.encode()
            elif name == "Metadata/slice_info.config":
                data = _patch_slice_info(data.decode(), plate, slot, cfg, e_total / 1000, grams, rep.time_s,
                                         n_layers, tray_id).encode()
            elif name == "Metadata/filament_sequence.json":
                d = json.loads(data)
                key = f"plate_{plate}"
                if key in d:
                    d[key].setdefault("sequence", []).append(slot)
                    if "nozzle_sequence" in d[key]:
                        d[key]["nozzle_sequence"].append(0)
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
    rep.grams = grams
    return rep


# --- validation --------------------------------------------------------------------------------------
def validate(gcode_3mf, plate=1, png=None, tool=None, report=None, height=None, cell=0.1):
    """Parse a plate with an overlay: md5, tool changes, overlay length, clearances. Optional PNG plot
    (heightmap with overlay paths, path profile, XZ side view). Returns a dict."""
    tool = tool or Toolhead()
    with zipfile.ZipFile(gcode_3mf) as z:
        raw = z.read(f"Metadata/plate_{plate}.gcode")
        md5 = z.read(f"Metadata/plate_{plate}.gcode.md5").decode().strip().upper()
        md5_ok = hashlib.md5(raw).hexdigest().upper() == md5
        si = z.read("Metadata/slice_info.config").decode()
    lines = raw.decode("utf-8").split("\n")
    cfg = parse_config(lines)
    tcs = [int(m.group(1)) for ln in lines if (m := re.match(r"^M620 S(\d+)A\s*$", ln))]
    m73e = [int(m.group(1)) for ln in lines if (m := re.match(r"^M73 E(\d+)\s*$", ln))]
    try:
        a = next(i for i, ln in enumerate(lines) if ln.startswith(OV_START))
        b = next(i for i, ln in enumerate(lines) if ln.startswith(OV_END))
    except StopIteration:
        raise ValueError("no overlay block in this plate")
    if height is None:
        height = float(next(ln.split(":")[1] for ln in lines[a:b] if ln.startswith("; LAYER_HEIGHT:")))
    bed = [tuple(map(float, p.split("x"))) for p in cfg.get("printable_area", "0x0,256x256").split(",")]
    hf = rasterize_segments(extrusion_segments(lines[:a]), cell, (max(p[0] for p in bed), max(p[1] for p in bed)))
    chk = _Checker(hf, tool, 0.0)
    # overlay moves
    x = y = zc = 0.0
    paths, cur, travel_pts, travel_z = [], None, [], []
    for ln in lines[a:b]:
        if not ln.startswith("G1 "):
            continue
        w = _words(ln)
        nx_, ny_, nz = w.get("X", x), w.get("Y", y), w.get("Z", zc)
        if w.get("E", 0) > 0 and ("X" in w or "Y" in w):
            if cur is None:
                cur = [(x, y, zc)]
            cur.append((nx_, ny_, nz))
        else:
            if cur is not None and ("X" in w or "Y" in w or "Z" in w):
                paths.append(np.array(cur))
                cur = None
            if "X" in w or "Y" in w:
                n = max(2, int(np.hypot(nx_ - x, ny_ - y) / (0.5 * cell)) + 2)
                travel_pts.append(np.column_stack([np.linspace(x, nx_, n), np.linspace(y, ny_, n)]))
                travel_z.append(np.full(n, nz))
        x, y, zc = nx_, ny_, nz
    if cur is not None:
        paths.append(np.array(cur))
    pts = np.vstack([_resample(p, 0.25) for p in paths])
    # air between the bead bottom (tip - height) and the printed surface under the nozzle centre
    gap = pts[:, 2] - height - hf.at(pts[:, :2])
    cone, body = chk.clearance(pts[:, :2], pts[:, 2])
    on = hf.at(pts[:, :2]) > 0.05
    if travel_pts:
        tp, tz = np.vstack(travel_pts), np.concatenate(travel_z)
        travel_clear = float((tz - (hf.at(tp, chk.travel_z_exact) - tool.margin_travel)).min())
    else:
        travel_clear = float("nan")
    length = float(sum(_seg_len(p).sum() for p in paths))
    info = {
        "md5_ok": md5_ok, "toolchanges": len(tcs), "toolchange_slots": tcs[-3:],
        "m73_e_ok": m73e == list(range(len(tcs) - 1, -1, -1)),
        "overlay_paths": len(paths), "overlay_mm": length,
        "dropped_mm": report.length_dropped if report else None,
        "min_clear_cone": float(cone.min()), "min_clear_body": float(body.min()),
        "min_clear_travel": travel_clear,
        "gap_min": float(gap.min()), "gap_max": float(gap.max()), "points_off_part": int((~on).sum()),
        "slice_info_has_slot": bool(re.search(rf'<filament id="{tcs[-1] + 1 if tcs else 0}" ', si)),
    }
    if png:
        _plot(png, hf, paths, report, info, pts, height)
    return info


def _plot(png, hf, paths, report, info, pts, height):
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
    fig = plt.figure(figsize=(15, 10), dpi=110)
    gs = fig.add_gridspec(2, 2, width_ratios=(1.15, 1), height_ratios=(1, 1))
    ax = fig.add_subplot(gs[:, 0])
    im = ax.imshow(sub, origin="lower", extent=ext, cmap="Greens", vmin=0)
    fig.colorbar(im, ax=ax, shrink=0.6, label="printed surface z (mm, from G-code)")
    for i, p in enumerate(paths):
        ax.plot(p[:, 0], p[:, 1], color="#111111", lw=1.6, label="overlay (printed)" if i == 0 else None)
    if report:
        style = {"collision": ("#d62728", "dropped (toolhead collision)"),
                 "off_part": ("#ff7f0e", "dropped (off part / over an edge)"),
                 "short": ("#9467bd", "dropped (piece too short)")}
        seen = set()
        for d, why in report.dropped:
            col, lab = style[why]
            ax.plot(d[:, 0], d[:, 1], color=col, lw=1.6, ls="--", label=None if why in seen else lab)
            seen.add(why)
    ax.set_aspect("equal")
    ax.set_xlabel("bed X (mm)")
    ax.set_ylabel("bed Y (mm)")
    ax.legend(loc="upper left", fontsize=8)
    ax.set_title("Top view: overlay paths on the sliced surface")
    # profile along the longest path
    ax2 = fig.add_subplot(gs[0, 1])
    k = int(np.argmax([_seg_len(p).sum() for p in paths]))
    p = _resample(paths[k], 0.1)
    s = np.r_[0, np.cumsum(_seg_len(p))]
    surf = hf.at(p[:, :2])
    ax2.fill_between(s, 0, surf, color="#a6d8a0", step="mid", label="printed surface under the path")
    ax2.plot(s, p[:, 2] - height, color="#111111", lw=1.2, label="overlay bead bottom (tip - height)")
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
    ax3.scatter(pts[:, 0], pts[:, 2], s=1, color="#111111", label="overlay nozzle tip")
    ax3.set_xlabel("bed X (mm)")
    ax3.set_ylabel("z (mm)")
    ax3.legend(fontsize=8, loc="upper left")
    ax3.set_title("Side view (XZ)")
    txt = (f"tool changes {info['toolchanges']} (M73 E ok: {info['m73_e_ok']}), md5 ok: {info['md5_ok']}\n"
           f"overlay {info['overlay_paths']} paths, {info['overlay_mm']:.0f} mm"
           + (f", dropped {info['dropped_mm']:.0f} mm" if info["dropped_mm"] is not None else "")
           + f"\nmin clearance: cone {info['min_clear_cone']:.2f}, body {info['min_clear_body']:.2f}, "
           f"travel {info['min_clear_travel']:.2f} mm; "
           f"air under bead centre {info['gap_min']:.2f}..{info['gap_max']:.2f} mm")
    fig.suptitle(txt, fontsize=10, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    fig.savefig(png)
    plt.close(fig)
