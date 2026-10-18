"""Write Bambu Studio project 3MFs for the world map (run world_map.py first).

Job 1, land: exports/3mf/land_XX.3mf
    AMS 1 green (lowland), 2 brown (hills + mountains), 3 white (high mountains) via height ranges,
    AMS 4 black via a modifier part on every country border / cut line.
Job 2, ocean: exports/3mf/meer_XX.3mf
    AMS 1 blue (swap the green spool), AMS 4 black for graticule + outline (top 0.4 mm only).
Links: exports/3mf/verbinder.3mf (from world_map_link.py).

Pieces are nested by their real footprint (0.5 mm raster, first fit decreasing) to get few plates;
they are only turned by 180 deg, so top-surface lines run the same way on every piece. The connector
links fill the gaps on the land plates.
Also writes renders/world_map_legeplan_land.png / _meer.png and exports/rueckwand.dxf.
"""
import io
import json
import os
import uuid
import zipfile

import ezdxf
import matplotlib
import numpy as np
from scipy import ndimage
from scipy.signal import fftconvolve

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "exports")
OUT = os.path.join(SRC, "3mf")
TEMPLATE = os.path.join(HERE, "templates", "project_settings.config")   # from a Bambu Studio round trip

BED = 256.0
MARGIN = 5.0
GAP = 3.0
CELL = 0.5                  # packing raster (piece rasters are downsampled to this)
TOWER = (8.0, 8.0)          # prime tower lower-left on the bed
KEEP_OUT = (78.0, 66.0)     # free area for the tower in the front-left corner (w, d)
LAND_COLOURS = ["#5E8C4A", "#B08A5A", "#F4F4F2", "#161616"]
OCEAN_COLOURS = ["#1E4A73", "#B08A5A", "#F4F4F2", "#161616"]
BLACK_SLOT = 4
FLUSH = 280                 # mm^3 per filament change (Bambu default)
FLUSH_TO_BLACK = 120        # into black: residue of the lighter colour does not show
APP = "BambuStudio-02.04.00.70"


def load():
    d = np.load(os.path.join(SRC, "pieces.npz"))
    labels = json.loads(str(d["labels"]))
    objs = []
    for k, lab in labels.items():
        o = {"key": k, "label": lab, "v": d[f"{k}_v"], "f": d[f"{k}_f"]}
        for m in ("m", "i"):            # m: full-height lines, i: top inlay (names, lake outlines)
            if f"{k}_{m}v" in d:
                o[f"{m}v"], o[f"{m}f"] = d[f"{k}_{m}v"], d[f"{k}_{m}f"]
        objs.append(o)
    return objs, d


def footprint(raster, pid, k):
    """Bool footprint of a piece in bed orientation (row 0 = back of the bed), raster cells merged k x k."""
    sl = ndimage.find_objects(raster == pid)[0]
    m = raster[sl] == pid
    m = np.pad(m, ((0, -m.shape[0] % k), (0, -m.shape[1] % k)))
    return m.reshape(m.shape[0] // k, k, m.shape[1] // k, k).any(axis=(1, 3))


def rotate180(o):
    r = dict(o)
    for k in ("v", "mv", "iv"):
        if k in o:
            r[k] = o[k] * np.array([-1, -1, 1], dtype=o[k].dtype)
    r["src"] = o
    return r


def pack(objs, fps, keep_out=True, fillers=()):
    """Nest footprints onto as few plates as possible (first fit decreasing, bottom-left fill).
    objs/fps: pieces and their footprints, fillers: (obj, footprint) small parts that only go into gaps
    (a new plate is opened for them only if nothing fits). Returns [[(obj, x, y)], ...] with x, y = bbox
    min corner in bed coordinates; rotated objects carry the original in obj["src"]."""
    n = int(BED / CELL)
    m, g = int(MARGIN / CELL), int(GAP / CELL)
    plates = []

    def new_plate():
        occ = np.zeros((n, n), bool)
        occ[:m], occ[-m:], occ[:, :m], occ[:, -m:] = True, True, True, True
        if keep_out:
            occ[n - int(KEEP_OUT[1] / CELL):, :int(KEEP_OUT[0] / CELL)] = True
        plates.append({"occ": occ, "items": []})
        return plates[-1]

    def try_place(pl, o, fp):
        best = None
        for rot in (0, 1):
            f = fp if rot == 0 else fp[::-1, ::-1]
            h, w = f.shape
            if h > n or w > n:
                continue
            hit = fftconvolve(pl["occ"].astype(np.float32), f[::-1, ::-1].astype(np.float32), mode="valid")
            rr, cc = np.nonzero(hit < 0.5)
            if not len(rr):
                continue
            k = np.lexsort((cc, rr + h))[0]        # lowest bottom edge from the back, then leftmost
            cand = (rr[k] + h, cc[k], rot, rr[k], f)
            if best is None or cand[:2] < best[:2]:
                best = cand
        if best is None:
            return False
        _, c, rot, r, f = best
        h, w = f.shape
        pl["occ"][max(r - g, 0):r + h + g, max(c - g, 0):c + w + g] |= ndimage.binary_dilation(
            np.pad(f, g), iterations=g)[max(g - r, 0):, max(g - c, 0):][:min(h + 2 * g, n - max(r - g, 0)),
                                                                        :min(w + 2 * g, n - max(c - g, 0))]
        po = rotate180(o) if rot else o
        pl["items"].append((po, c * CELL, BED - (r + h) * CELL))
        return True

    for o, fp in sorted(zip(objs, fps), key=lambda t: -t[1].sum()):
        if not any(try_place(pl, o, fp) for pl in plates):
            if not try_place(new_plate(), o, fp):
                raise RuntimeError(f"{o['key']} passt nicht aufs Bett")
    for o, fp in fillers:
        if not any(try_place(pl, o, fp) for pl in plates):
            try_place(new_plate(), o, fp)
    return [pl["items"] for pl in plates]


# --- 3MF writing ---------------------------------------------------------------
NS = ('xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
      'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
      'xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p"')


def mesh_xml(oid, v, f):
    buf = io.StringIO()
    np.savetxt(buf, v, fmt='<vertex x="%.3f" y="%.3f" z="%.3f"/>')
    np.savetxt(buf, f, fmt='<triangle v1="%d" v2="%d" v3="%d"/>')
    body = buf.getvalue()
    split = body.index("<triangle")
    return (f' <object id="{oid}" p:UUID="{uuid.uuid4()}" type="model">\n  <mesh>\n   <vertices>\n'
            f'{body[:split]}   </vertices>\n   <triangles>\n{body[split:]}   </triangles>\n  </mesh>\n </object>\n')


def tower_spot(items):
    """Free spot for the prime tower (KEEP_OUT incl. clearance) from the real footprints, 1 mm grid."""
    occ = np.zeros((int(BED), int(BED)), bool)
    for o, x, y in items:
        v = o["v"]
        xi = np.clip((v[:, 0] - v[:, 0].min() + x).astype(int), 0, int(BED) - 1)
        yi = np.clip((v[:, 1] - v[:, 1].min() + y).astype(int), 0, int(BED) - 1)
        occ[yi, xi] = True
    occ = ndimage.binary_dilation(occ, iterations=4)
    occ[:, :3] = occ[:, -3:] = occ[:3, :] = occ[-3:, :] = True
    w, d = int(KEEP_OUT[0] - TOWER[0]), int(KEEP_OUT[1] - TOWER[1])
    free = ndimage.minimum_filter(~occ, size=(d, w), origin=(-(d // 2), -(w // 2)), mode="constant", cval=0)
    ys, xs = np.nonzero(free[:-d, :-w])
    if not len(ys):
        return None
    i = np.argmin(ys + xs)                      # closest to the front-left corner
    return float(xs[i]), float(ys[i])


def write_project(path, items, colours, ranges, mod_extruder, base_extruder=1, tower=True):
    nid = 0
    obj_files, main_objs, build, settings, plate_inst = {}, [], [], [], []
    for idx, (o, x, y) in enumerate(items, start=1):
        lo = o["v"].min(axis=0)
        off = np.array([lo[0], lo[1], 0.0])
        parts = [("normal_part", o["v"] - off, o["f"], base_extruder, o["label"])]
        if "mv" in o:
            parts.append(("modifier_part", o["mv"] - off, o["mf"], mod_extruder, "Linien schwarz"))
        if "iv" in o:
            parts.append(("modifier_part", o["iv"] - off, o["if"], mod_extruder, "Linien und Schrift schwarz"))
        fname = f"3D/Objects/object_{idx}.model"
        xml, comps, part_cfg = [], [], []
        for sub, v, f, ext, name in parts:
            nid += 1
            xml.append(mesh_xml(nid, v, f))
            comps.append(f'    <component p:path="/{fname}" objectid="{nid}" p:UUID="{uuid.uuid4()}" '
                         'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n')
            part_cfg.append(f'    <part id="{nid}" subtype="{sub}">\n'
                            f'      <metadata key="name" value="{name}"/>\n'
                            '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                            f'      <metadata key="extruder" value="{ext}"/>\n'
                            f'      <mesh_stat face_count="{len(f)}" edges_fixed="0" degenerate_facets="0" '
                            'facets_removed="0" facets_reversed="0" backwards_edges="0"/>\n    </part>\n')
        obj_files[fname] = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
                            ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n <resources>\n'
                            + "".join(xml) + ' </resources>\n <build/>\n</model>\n')
        nid += 1
        main_objs.append(f'  <object id="{nid}" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n'
                         + "".join(comps) + '   </components>\n  </object>\n')
        tx, ty = x, y
        build.append(f'  <item objectid="{nid}" p:UUID="{uuid.uuid4()}" '
                     f'transform="1 0 0 0 1 0 0 0 1 {tx:.3f} {ty:.3f} 0" printable="1"/>\n')
        settings.append(f'  <object id="{nid}">\n    <metadata key="name" value="{o["key"]} {o["label"]}"/>\n'
                        f'    <metadata key="extruder" value="{base_extruder}"/>\n'
                        + "".join(part_cfg) + '  </object>\n')
        plate_inst.append(f'    <model_instance>\n      <metadata key="object_id" value="{nid}"/>\n'
                          f'      <metadata key="instance_id" value="0"/>\n'
                          f'      <metadata key="identify_id" value="{1000 + idx}"/>\n    </model_instance>\n')

    model = (f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" {NS}>\n'
             f' <metadata name="Application">{APP}</metadata>\n'
             ' <metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f' <metadata name="Title">{os.path.basename(path)[:-4]}</metadata>\n'
             ' <resources>\n' + "".join(main_objs) + ' </resources>\n'
             ' <build>\n' + "".join(build) + ' </build>\n</model>\n')
    model_settings = ('<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(settings)
                      + '  <plate>\n    <metadata key="plater_id" value="1"/>\n'
                      '    <metadata key="plater_name" value=""/>\n'
                      '    <metadata key="locked" value="false"/>\n'
                      '    <metadata key="filament_map_mode" value="Manual"/>\n'
                      '    <metadata key="filament_maps" value="1 1 1 1"/>\n'
                      + "".join(plate_inst) + '  </plate>\n</config>\n')
    rels_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    model_type = "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"
    rels = (f'<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="{rels_ns}">\n'
            + "".join(f' <Relationship Target="/{fn}" Id="rel-{i}" Type="{model_type}"/>\n'
                      for i, fn in enumerate(obj_files, start=1)) + '</Relationships>\n')
    with open(TEMPLATE, encoding="utf-8") as fh:
        proj = json.load(fh)
    proj["filament_colour"] = colours
    proj["flush_into_infill"] = "1"
    # flush volume (mm^3) per change: into black little (covers any tint), black -> light colours full
    proj["flush_volumes_matrix"] = [str(0 if a == b else FLUSH_TO_BLACK if b == mod_extruder else FLUSH)
                                    for a in range(1, 5) for b in range(1, 5)]
    spot = tower_spot(items) if tower else TOWER
    proj["enable_prime_tower"] = "1" if tower else "0"
    proj["wall_generator"] = "arachne"          # 0.45 mm lettering strokes -> exactly one line
    if spot is None:
        print(f"  WARNUNG {os.path.basename(path)}: kein freier Platz fuer den Prime-Tower")
        spot = TOWER
    proj["wipe_tower_x"], proj["wipe_tower_y"] = [f"{spot[0]:.1f}"], [f"{spot[1]:.1f}"]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("_rels/.rels", ROOT_RELS)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", rels)
        for fn, txt in obj_files.items():
            z.writestr(fn, txt)
        z.writestr("Metadata/model_settings.config", model_settings)
        z.writestr("Metadata/project_settings.config", json.dumps(proj, indent=4))
        if ranges:
            z.writestr("Metadata/layer_config_ranges.xml", ranges_xml(len(items), ranges))


def ranges_xml(n_obj, bands):
    """Height ranges: base up to z_split in coarse layers (slot 1), then the colour bands (slots 1-3)."""
    edges = [0.0, bands["z_split"]] + bands["band_z"] + [60.0]
    ext = [1, 1, 2, 3]
    lh = [bands["coarse_layer"]] + [bands["layer"]] * 3
    rng = "".join(f'  <range min_z="{edges[i]:.3f}" max_z="{edges[i + 1]:.3f}">\n'
                  f'   <option opt_key="extruder">{ext[i]}</option>\n'
                  f'   <option opt_key="layer_height">{lh[i]}</option>\n  </range>\n'
                  for i in range(len(edges) - 1))
    body = "".join(f' <object id="{i}">\n{rng} </object>\n' for i in range(1, n_obj + 1))
    return f'<?xml version="1.0" encoding="utf-8"?>\n<objects>\n{body}</objects>\n'


CONTENT_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                 '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
                 ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
                 ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
                 ' <Default Extension="png" ContentType="image/png"/>\n</Types>\n')
ROOT_RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
             ' <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
             'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n</Relationships>\n')


# --- plans ------------------------------------------------------------------------
def legeplan(d, raster_key, plates, prefix, fname, links=None):
    raster = d[raster_key]
    ext = d["extent"]
    rng = np.random.default_rng(3)
    lut = rng.uniform(0.45, 0.95, (raster.max() + 1, 3))
    lut[0] = (0.15, 0.15, 0.17)
    fig, ax = plt.subplots(figsize=(24, 10), dpi=100)
    ax.imshow(lut[raster], extent=ext, interpolation="nearest")
    ol = d["outline"]
    ax.plot(ol[:, 0], ol[:, 1], color="black", lw=1)
    for pi, items in enumerate(plates, start=1):
        for n, (o, _, _) in enumerate(items, start=1):
            cx, cy = o["v"][:, :2].mean(axis=0)
            ax.text(cx, cy, f"{prefix}{pi}.{n}", ha="center", va="center", fontsize=8, weight="bold",
                    bbox=dict(boxstyle="round,pad=0.15", fc="white", alpha=0.8, lw=0))
    if links is not None and len(links):
        ax.plot(links[:, 0], links[:, 1], "s", ms=4, color="red", label="Verbinder")
        ax.legend(loc="lower left")
    ax.set_title(f"Legeplan {prefix.strip()}: Platte.Teil  (Datei {fname}_XX.3mf)")
    ax.set_xlabel("mm")
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "renders", f"world_map_legeplan_{fname}.png"))
    plt.close(fig)


def write_dxf(outline):
    doc = ezdxf.new()
    doc.units = ezdxf.units.MM
    doc.modelspace().add_lwpolyline((outline - outline.min(axis=0)).tolist(), close=True)
    doc.saveas(os.path.join(SRC, "rueckwand.dxf"))


def main():
    os.makedirs(OUT, exist_ok=True)
    for old in os.listdir(OUT):
        os.remove(os.path.join(OUT, old))
    with open(os.path.join(SRC, "bands.json")) as fh:
        bands = json.load(fh)
    objs, d = load()
    land = [o for o in objs if o["key"].startswith("L")]
    ocean = [o for o in objs if o["key"].startswith("M")]

    links = []
    link_npz = os.path.join(SRC, "verbinder.npz")
    if os.path.exists(link_npz):
        lk = np.load(link_npz)
        w, h = np.ptp(lk["v"][:, 0]), np.ptp(lk["v"][:, 1])
        fp = np.ones((int(np.ceil(h / CELL)), int(np.ceil(w / CELL))), bool)
        links = [({"key": f"V{k + 1}", "label": "Verbinder", "v": lk["v"], "f": lk["f"]}, fp)
                 for k in range(len(d["links"]) + 8)]          # 8 spares

    k = round(CELL / ((d["extent"][1] - d["extent"][0]) / d["piece_raster"].shape[1]))
    land_plates = pack(land, [footprint(d["piece_raster"], int(o["key"][1:]), k) for o in land],
                       fillers=links)
    for i, items in enumerate(land_plates, start=1):
        p = os.path.join(OUT, f"land_{i:02d}.3mf")
        write_project(p, items, LAND_COLOURS, bands, BLACK_SLOT)
        nl = sum(o["label"] == "Verbinder" for o, _, _ in items)
        print(f"land_{i:02d}.3mf {len(items) - nl:2d} Teile + {nl:2d} Verbinder {os.path.getsize(p) / 1e6:5.1f} MB: "
              + ", ".join(o["label"] for o, _, _ in items if o["label"] != "Verbinder"))
    ocean_plates = pack(ocean, [footprint(d["tile_raster"], int(o["key"][1:]), k) for o in ocean],
                        keep_out=False)
    for i, items in enumerate(ocean_plates, start=1):
        p = os.path.join(OUT, f"meer_{i:02d}.3mf")
        write_project(p, items, OCEAN_COLOURS, None, BLACK_SLOT, tower=False)
        print(f"meer_{i:02d}.3mf {len(items):2d} Teile {os.path.getsize(p) / 1e6:5.1f} MB")
    plan = [[(o.get("src", o), x, y) for o, x, y in items if o["label"] != "Verbinder"] for items in land_plates]
    legeplan(d, "piece_raster", plan, "L", "land", d["links"])
    legeplan(d, "tile_raster", [[(o.get("src", o), x, y) for o, x, y in it] for it in ocean_plates], "M", "meer")
    bedplan(land_plates, "land")
    bedplan(ocean_plates, "meer")
    write_dxf(d["outline"])


def bedplan(plates, fname):
    """Top view of every plate as packed (check for overlaps / tower area)."""
    cols = 4
    rows = int(np.ceil(len(plates) / cols))
    fig, axs = plt.subplots(rows, cols, figsize=(4 * cols, 4 * rows), dpi=80, squeeze=False)
    for ax in axs.ravel():
        ax.axis("off")
    for i, items in enumerate(plates):
        ax = axs.ravel()[i]
        ax.axis("on")
        ax.set_xlim(0, BED)
        ax.set_ylim(0, BED)
        ax.set_aspect("equal")
        ax.set_title(f"{fname}_{i + 1:02d}", fontsize=9)
        for o, x, y in items:
            v = o["v"]
            ax.plot(v[:, 0] - v[:, 0].min() + x, v[:, 1] - v[:, 1].min() + y, ",",
                    color="tab:red" if o["label"] == "Verbinder" else "tab:green")
        if fname == "land":
            ax.add_patch(plt.Rectangle((0, 0), KEEP_OUT[0], KEEP_OUT[1], fc="none", ec="k", ls="--"))
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "renders", f"world_map_platten_{fname}.png"))
    plt.close(fig)


if __name__ == "__main__":
    main()
