"""Test of the non-planar black overlay (C:\\Users\\joshu\\cad\\gcode_overlay.py) on a synthetic relief tile.

60 x 60 mm tile, base 3 mm: gentle hill (+6 mm), steep ridge (+10 mm, ~70 deg flanks) with a narrow
valley (3 mm floor) between it and a terrace (+5 mm), flat area with lettering. Two colours by height
(filament 3 green below z 6, filament 2 brown above; filament = AMS slot, see AMS), sliced with the
Bambu Studio CLI, then the black overlay (filament 1) is added in passes during the print:

    exports/overlay_test.3mf                  project (geometry, opens in Prepare)
    exports/sliced/overlay_test.gcode.3mf     sliced, without overlay
    exports/overlay_test.gcode.3mf            + overlay, batches="auto" (passes during the print)
    exports/overlay_test_end_only.gcode.3mf   + overlay, one pass after the print (comparison)
    renders/overlay_test_validation.png, renders/overlay_test_end_only_validation.png

python overlay_test.py [--no-slice]      (--no-slice: reuse exports/sliced/overlay_test.gcode.3mf)
"""
import json
import math
import os
import sys
import uuid
import zipfile

import numpy as np
from HersheyFonts import HersheyFonts

import bambu_slice
from gcode_overlay import (Toolhead, add_overlay, item_transforms, object_bboxes, placement_from_bbox, to_bed,
                           validate)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "exports")
REN = os.path.join(HERE, "renders")
TEMPLATE = os.path.join(HERE, "templates", "project_settings.config")    # P2S round trip (copy of world_map's)
NAME = "overlay_test"

# --- parameters -------------------------------------------------------------------------------------
SIZE = 60.0            # tile edge
CELL = 0.25            # heightmap resolution of the mesh
BASE = 3.0
HILL = (18.0, 42.0, 6.0, 7.0)              # x, y, height, sigma
RIDGE_X, RIDGE_H, RIDGE_TOP, RIDGE_FLANK = 40.0, 10.0, 1.5, 3.5   # centre, height, half top width, flank run
RIDGE_Y = (8.0, 52.0)
VALLEY = (RIDGE_X + RIDGE_TOP + RIDGE_FLANK, 3.0)  # valley floor starts at the ridge foot, 3 mm wide
TERRACE_H = 5.0
SPLIT_Z = 6.0          # green below, brown above
LAYER = 0.2
PLACE = (98.0, 98.0)   # tile corner on the bed
# The user's real AMS (filament number = AMS slot). Bambu Studio maps filaments to trays by colour (and
# type); printing from the printer screen / SD card maps by order, so the numbers match the slots too.
# A1 black, A2 brown, A3 green, A4 navy (all PLA), so colour and index mapping agree.
AMS = {1: ("black", "#000000"), 2: ("brown", "#A87A55"), 3: ("green", "#5E7A45"), 4: ("navy", "#0B2545")}
OVERLAY, LOW, HIGH = 1, 3, 2                       # black lines, relief below (green) / above (brown) SPLIT_Z
COLOURS = [AMS[i][1] for i in sorted(AMS)]
FILAMENT = os.path.join(bambu_slice.PROFILES, "Bambu PLA Matte @BBL P2S.json")
FILAMENT_ID = "GFA01"
# lettering (single stroke, 0.45 wide): cap height, text, baseline y. 3.5 = the first test; 2.5 / 3.0 is the
# smallest the world map uses (country codes / names), 5 for comparison
TEXTS = ((2.5, "ISL 2.5", 3.0), (3.5, "P2S 0.45", 8.0), (5.0, "Peru 5", 13.5))
WIDTH = 0.5           # overlay line width (adhesion before thinness; 0.45 printed thin lines that peeled)
WEDGE_FILL = math.inf  # fill the air under the bead on slopes completely (the firm 2nd-test hill loop)
MAX_FLOW = 3.0        # up to 3x the nominal bead, so <= 0.1 mm air stays under the centre on the hill
NOZZLE_TEMP = None     # overlay nozzle temperature: None = the slicer's (220, default); A/B test later: 230 (+10, bond)


def height(x, y):
    hx, hy, hh, hs = HILL
    z = BASE + hh * np.exp(-((x - hx) ** 2 + (y - hy) ** 2) / (2 * hs ** 2))
    along = np.clip((np.minimum(y - RIDGE_Y[0], RIDGE_Y[1] - y) + 2.0) / 2.0, 0, 1)   # steep ends
    ridge = RIDGE_H * np.clip((RIDGE_TOP + RIDGE_FLANK - np.abs(x - RIDGE_X)) / RIDGE_FLANK, 0, 1)
    terrace = TERRACE_H * np.clip((x - (VALLEY[0] + VALLEY[1])) / 1.0, 0, 1)
    return z + np.maximum(ridge, terrace) * along


def tile_mesh():
    n = int(round(SIZE / CELL)) + 1
    xs = np.linspace(0, SIZE, n)
    gx, gy = np.meshgrid(xs, xs)
    gz = height(gx, gy)
    top = np.column_stack([gx.ravel(), gy.ravel(), gz.ravel()])
    idx = np.arange(n * n).reshape(n, n)
    a, b, c, d = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel(), idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    faces = [np.column_stack([a, b, c]), np.column_stack([a, c, d])]
    ring = np.r_[idx[0, :-1], idx[:-1, -1], idx[-1, ::-1][:-1], idx[::-1, 0][:-1]]     # CCW seen from above
    bot0 = len(top)
    bottom = np.column_stack([top[ring, 0], top[ring, 1], np.zeros(len(ring))])
    centre = bot0 + len(ring)
    v = np.vstack([top, bottom, [[SIZE / 2, SIZE / 2, 0.0]]])
    m = len(ring)
    k = np.arange(m)
    t0, t1, b0, b1 = ring[k], ring[(k + 1) % m], bot0 + k, bot0 + (k + 1) % m
    faces += [np.column_stack([t0, b0, b1]), np.column_stack([t0, b1, t1]),
              np.column_stack([np.full(m, centre), b1, b0])]
    f = np.vstack(faces)
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    assert (cnt == 2).all(), "mesh not watertight"
    vol = np.einsum("ij,ij->i", v[f[:, 0]], np.cross(v[f[:, 1]], v[f[:, 2]])).sum() / 6
    assert vol > 0, "mesh inside out"
    return v, f


# --- 3MF project (single object, colour by height) ----------------------------------------------------
NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
      'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
      'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p"')
CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                 ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                 ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
                 ' <Default Extension="png" ContentType="image/png"/>\n</Types>\n')
REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
MODEL_TYPE = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"


def write_project(path, v, f):
    verts = "".join(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>\n' for x, y, z in v)
    tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in f)
    obj = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
           ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n'
           f' <object id="1" p:UUID="{uuid.uuid4()}" type="model">\n  <mesh>\n   <vertices>\n{verts}   </vertices>\n'
           f'   <triangles>\n{tris}   </triangles>\n  </mesh>\n </object>\n </resources>\n <build/>\n</model>\n')
    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
             ' <metadata name="Application">BambuStudio-02.04.00.70</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f' <metadata name="Title">{NAME}</metadata>\n <resources>\n'
             f'  <object id="2" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n'
             f'    <component p:path="/3D/Objects/object_1.model" objectid="1" p:UUID="{uuid.uuid4()}" '
             'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n   </components>\n  </object>\n </resources>\n <build>\n'
             f'  <item objectid="2" p:UUID="{uuid.uuid4()}" '
             f'transform="1 0 0 0 1 0 0 0 1 {PLACE[0]:.3f} {PLACE[1]:.3f} 0" printable="1"/>\n </build>\n</model>\n')
    settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <object id="2">\n'
                f'    <metadata key="name" value="{NAME}"/>\n    <metadata key="extruder" value="{LOW}"/>\n'
                '    <part id="1" subtype="normal_part">\n      <metadata key="name" value="Relief"/>\n'
                '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                f'      <metadata key="extruder" value="{LOW}"/>\n'
                f'      <mesh_stat face_count="{len(f)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" '
                'facets_reversed="0" backwards_edges="0"/>\n    </part>\n  </object>\n'
                '  <plate>\n    <metadata key="plater_id" value="1"/>\n    <metadata key="plater_name" value=""/>\n'
                '    <metadata key="locked" value="false"/>\n    <metadata key="filament_map_mode" value="Manual"/>\n'
                '    <metadata key="filament_maps" value="1 1 1 1"/>\n    <model_instance>\n'
                '      <metadata key="object_id" value="2"/>\n      <metadata key="instance_id" value="0"/>\n'
                '      <metadata key="identify_id" value="1001"/>\n    </model_instance>\n  </plate>\n</config>\n')
    ranges = ('<?xml version="1.0" encoding="utf-8"?>\n<objects>\n <object id="1">\n'
              + "".join(f'  <range min_z="{lo:.3f}" max_z="{hi:.3f}">\n   <option opt_key="extruder">{ext}</option>\n'
                        f'   <option opt_key="layer_height">{LAYER}</option>\n  </range>\n'
                        for lo, hi, ext in ((0.0, SPLIT_Z, LOW), (SPLIT_Z, 60.0, HIGH)))
              + ' </object>\n</objects>\n')
    with open(TEMPLATE, encoding="utf-8") as fh:
        proj = json.load(fh)
    proj["filament_colour"] = COLOURS
    proj["layer_height"] = str(LAYER)
    proj["flush_volumes_matrix"] = [str(0 if a == b else 120 if b == OVERLAY else 280)
                                    for a in range(1, 5) for b in range(1, 5)]
    proj["wall_generator"] = "arachne"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{REL}">\n'
                   f' <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                   f'xmlns="{REL}">\n <Relationship Target="/3D/Objects/object_1.model" Id="rel-1" '
                   f'Type="{MODEL_TYPE}"/>\n</Relationships>\n')
        z.writestr("3D/Objects/object_1.model", obj)
        z.writestr("Metadata/model_settings.config", settings)
        z.writestr("Metadata/project_settings.config", json.dumps(proj, indent=4))
        z.writestr("Metadata/layer_config_ranges.xml", ranges)


# --- overlay lines (tile-local mm) ----------------------------------------------------------------------
def text_strokes(text, cap, x0, y0, condense=0.78):
    """Hershey Simplex single-stroke lettering, baseline at y0, as a list of (N, 2) polylines."""
    font = HersheyFonts()
    font.load_default_font("futural")
    k = cap / 21.0                          # cap height in Hershey units (cap line -12, baseline 9)
    x, out = 0.0, []
    for ch in text:
        g = next(iter(font.glyphs_for_text(ch)))
        ox = x - g.left_offset
        out += [np.array([(x0 + (ox + px) * k * condense, y0 + (9.0 - py) * k) for px, py in st])
                for st in g.strokes if len(st) > 1]
        x += g.char_width
    return out


def overlay_lines():
    lines = [np.array([[3.0, 30.0], [57.0, 30.0]]),                                   # across hill flank + ridge
             np.array([[RIDGE_X, 12.0], [RIDGE_X, 48.0]]),                            # along the ridge crest
             np.array([[VALLEY[0] + VALLEY[1] / 2, 12.0], [VALLEY[0] + VALLEY[1] / 2, 48.0]])]   # valley floor
    t = np.linspace(0, 2 * np.pi, 241)
    r = 11.0 + 1.2 * np.sin(5 * t) + 0.6 * np.sin(11 * t + 1.0)                     # coastline-like loop
    loop = np.column_stack([HILL[0] + r * np.cos(t), HILL[1] + r * np.sin(t)])
    loop[-1] = loop[0]
    lines.append(loop)
    for cap, text, y0 in TEXTS:
        lines += text_strokes(text, cap, 4.0, y0)
    return lines


def main():
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(REN, exist_ok=True)
    proj = os.path.join(OUT, f"{NAME}.3mf")
    sliced = os.path.join(OUT, "sliced", f"{NAME}.gcode.3mf")
    if "--no-slice" not in sys.argv:
        v, f = tile_mesh()
        write_project(proj, v, f)
        print(f"{proj}: {len(f)} triangles")
        os.makedirs(os.path.dirname(sliced), exist_ok=True)
        work = os.path.join(OUT, "work")
        os.makedirs(work, exist_ok=True)
        out, res = bambu_slice.slice_one(proj, work, [FILAMENT] * 4, "Textured PEI Plate")
        bambu_slice.to_sliced_plate(out, sliced, FILAMENT_ID)
        print("sliced:", ", ".join(f"slot {fl['id']} {fl['total_used_g']:.1f} g"
                                   for fl in res["sliced_plates"][0]["filaments"]))

    # part-local -> bed: bbox of the sliced object (plate_1.json) vs. the local tile bbox, cross-checked
    # against the build item transform of the project 3MF
    bb = object_bboxes(sliced, 1)[NAME]
    m = placement_from_bbox((0.0, 0.0, SIZE, SIZE), bb)
    m_item = item_transforms(proj)[NAME]
    assert np.allclose(to_bed([[0, 0], [SIZE, SIZE]], m), to_bed([[0, 0], [SIZE, SIZE]], m_item), atol=0.01), \
        (bb, m_item)
    polylines = [(to_bed(p, m), None) for p in overlay_lines()]

    # main output: passes during the print (measured P2S toolhead); comparison: one pass at the end
    tool = Toolhead()
    for tag, batches in (("", "auto"), ("_end_only", None)):
        dst = os.path.join(OUT, f"{NAME}{tag}.gcode.3mf")
        rep = add_overlay(sliced, dst, 1, polylines, slot=OVERLAY, width=WIDTH, height=0.25, tool=tool,
                          wedge_fill=WEDGE_FILL, max_flow=MAX_FLOW,
                          colour=COLOURS[OVERLAY - 1], tray_id=FILAMENT_ID, batches=batches, nozzle_temp=NOZZLE_TEMP)
        print(f"{os.path.basename(dst)}: {rep.summary()}")
        for p in rep.passes:
            print(f"  pass after z={p['z']:.2f} (layer {p['layer']}{', final' if p['final'] else ''}): "
                  f"{p['paths']} paths, {p['mm']:.1f} mm (mean {p['mean_mm']:.1f} mm), {p['changes']} tool changes, "
                  f"extruded {p['e_mm']:.2f} mm filament vs nominal {p['e_nominal_mm']:.2f} (x{p['flow']:.2f}), "
                  f"air max {p['air_max']:.2f}, > 0.1 mm over {p['air_over_0.1_mm']:.1f} mm")
        short = [0.0, 0.0, 0.0, 0]
        for (xyz, w, closed, k), air in zip(rep.paths, rep.air):
            sl = np.hypot(*np.diff(xyz[:, :2], axis=0).T)
            hm = 0.5 * (xyz[1:, 3] + xyz[:-1, 3])
            over = float((sl * (np.maximum(air[:-1], air[1:]) > 0.1)).sum())
            flow = float((sl * hm).sum() / max(sl.sum(), 1e-9) / 0.25)
            if sl.sum() < 10.0:
                short = [short[0] + sl.sum(), short[1] + flow * sl.sum(), short[2] + over, short[3] + 1]
                continue
            print(f"    path from {np.round(xyz[0, :2], 1)} to {np.round(xyz[-1, :2], 1)} (pass {k + 1}): "
                  f"{sl.sum():.1f} mm, flow x{flow:.2f}, air max {air.max():.2f}, > 0.1 mm over {over:.1f} mm")
        if short[3]:
            print(f"    {short[3]} short paths (< 10 mm, lettering): {short[0]:.1f} mm, flow x{short[1] / short[0]:.2f}, "
                  f"air > 0.1 mm over {short[2]:.1f} mm")
        for d in rep.drop_info:
            print(f"  dropped {d['mm']:.1f} mm ({d['why']}) from {np.round(d['xy0'], 1)} to {np.round(d['xy1'], 1)}, "
                  f"steepest slope within the cone radius {d['slope_deg']:.0f} deg")
        png = os.path.join(REN, f"{NAME}{tag}_validation.png")
        info = validate(dst, 1, png=png, tool=tool, report=rep)
        print("  validate:", ", ".join(f"{k}={v:.2f}" if isinstance(v, float) else f"{k}={v}"
                                       for k, v in info.items()))


if __name__ == "__main__":
    main()
