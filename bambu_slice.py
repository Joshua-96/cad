"""Slice Bambu Studio project 3MFs with the CLI into ready-to-print sliced files (*.gcode.3mf).

Each input 3MF (one plate, full project_settings.config inside) becomes a "sliced plate" file like
Bambu Studio's "Export plate sliced file": no geometry, only G-code + thumbnails, so Bambu Studio opens
it directly in the preview (a file with geometry always opens in Prepare and gets re-sliced).
Optionally all results are combined into one multi-plate sliced file ("Export all sliced file").

python bambu_slice.py "exports/x/3mf/*.3mf" --out exports/x/fertig [--filament PRESET.json] [--slots 4]
       [--filament-id GFA01] [--bed "Textured PEI Plate"] [--merge Projekt.gcode.3mf]
python bambu_slice.py "exports/x/fertig/*.gcode.3mf" --merge-only Projekt.gcode.3mf --out exports/x/fertig
"""
import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
import zipfile

EXE = r"C:\Program Files\Bambu Studio\bambu-studio.exe"
PROFILES = r"C:\Program Files\Bambu Studio\resources\profiles\BBL\filament"
TIMEOUT = 1800
PER_PLATE = ("Metadata/plate_{}.gcode", "Metadata/plate_{}.gcode.md5", "Metadata/plate_{}.png",
             "Metadata/plate_{}_small.png", "Metadata/plate_no_light_{}.png", "Metadata/top_{}.png",
             "Metadata/pick_{}.png", "Metadata/plate_{}.json")


def complete(path):
    """The 3MF is fully written and its G-code matches the stored md5."""
    try:
        with zipfile.ZipFile(path) as z:
            md5 = z.read("Metadata/plate_1.gcode.md5").decode().strip().upper()
            return hashlib.md5(z.read("Metadata/plate_1.gcode")).hexdigest().upper() == md5
    except (zipfile.BadZipFile, KeyError, OSError):
        return False


def slice_one(src, work, filaments, bed):
    """Run the CLI. It sometimes hangs on exit after writing everything, so stop waiting once the
    output is complete (md5 OK) and has stopped growing."""
    for f in glob.glob(os.path.join(work, "*")):
        os.remove(f)
    name = os.path.basename(src)
    out = os.path.join(work, name)
    with open(os.path.join(work, "slice.log"), "w") as log:
        p = subprocess.Popen([EXE, "--load-filaments", ";".join(filaments), "--curr-bed-type", bed,
                              "--slice", "0", "--outputdir", work, "--export-3mf", name, src],
                             stdout=log, stderr=subprocess.STDOUT)
        t0, last = time.time(), -1
        while p.poll() is None and time.time() - t0 < TIMEOUT:
            time.sleep(3)
            if os.path.exists(out) and os.path.exists(os.path.join(work, "result.json")):
                size = os.path.getsize(out)
                if size == last and complete(out):
                    break
                last = size
        if p.poll() is None:
            time.sleep(3)
            p.kill()
    if not os.path.exists(out) or not complete(out):
        raise RuntimeError(f"{name}: kein vollstaendiges Ergebnis, siehe {work}\\slice.log")
    return out, json.load(open(os.path.join(work, "result.json")))


def to_sliced_plate(src, dst, filament_id=None):
    """Project 3MF from the CLI -> sliced plate file. Idempotent (can repair an existing one)."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            if name.startswith("3D/Objects/") or name == "3D/_rels/3dmodel.model.rels":
                continue
            data = zin.read(name)
            if name == "3D/3dmodel.model":
                # <build p:UUID="..."> has attributes: match with \b, or the items stay and Bambu
                # reports "The file does not contain any geometry data"
                data = re.sub(rb"<resources\b.*</resources>", b"<resources>\n </resources>", data, flags=re.S)
                data = re.sub(rb"<build\b.*</build>", b"<build/>", data, flags=re.S)
                if b"Thumbnail_Middle" not in data:
                    data = data.replace(b' <metadata name="Title">',
                                        b' <metadata name="Thumbnail_Middle">/Metadata/plate_1.png</metadata>\n'
                                        b' <metadata name="Thumbnail_Small">/Metadata/plate_1_small.png</metadata>\n'
                                        b' <metadata name="Title">')
            elif name == "Metadata/model_settings.config":
                data = re.sub(rb"\s*<object id=.*?</object>", b"", data, flags=re.S)
                data = re.sub(rb"\s*<model_instance>.*?</model_instance>", b"", data, flags=re.S)
                data = re.sub(rb"\s*<assemble>.*?</assemble>", b"", data, flags=re.S)
                if b"pattern_bbox_file" not in data:
                    data = data.replace(b"\n  </plate>",
                                        b'\n    <metadata key="pattern_bbox_file" value="Metadata/plate_1.json"/>'
                                        b"\n  </plate>")
            elif filament_id and name == "Metadata/project_settings.config":
                cfg = json.loads(data)          # the CLI leaves filament ids empty; AMS matching uses them
                cfg["filament_ids"] = [filament_id] * len(cfg["filament_settings_id"])
                data = json.dumps(cfg, indent=4).encode()
            elif filament_id and name == "Metadata/slice_info.config":
                data = data.replace(b'tray_info_idx=""', f'tray_info_idx="{filament_id}"'.encode())
            zout.writestr(item, data)


def merge(files, dst):
    """Combine single-plate sliced files into one multi-plate sliced file (plate i = files[i - 1])."""
    zs = [zipfile.ZipFile(f) for f in files]
    first = zs[0]
    plates_ms, plates_si, rels, seq, tower_x, tower_y = [], [], [], {}, [], []
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for i, z in enumerate(zs, start=1):
            for pat in PER_PLATE:
                if pat.format(1) in z.namelist():
                    zout.writestr(pat.format(i), z.read(pat.format(1)))
            ms = z.read("Metadata/model_settings.config").decode()
            plate = re.search(r"  <plate>.*?</plate>\n", ms, re.S).group(0)
            plate = plate.replace('key="plater_id" value="1"', f'key="plater_id" value="{i}"')
            plates_ms.append(re.sub(r"(Metadata/(?:plate|plate_no_light|top|pick)_)1([._])", rf"\g<1>{i}\2", plate))
            si = z.read("Metadata/slice_info.config").decode()
            plates_si.append(re.search(r"  <plate>.*?</plate>\n", si, re.S).group(0)
                             .replace('key="index" value="1"', f'key="index" value="{i}"'))
            rels.append(f' <Relationship Target="/Metadata/plate_{i}.gcode" Id="rel-{i}" '
                        'Type="http://schemas.bambulab.com/package/2021/gcode"/>\n')
            if "Metadata/filament_sequence.json" in z.namelist():
                seq[f"plate_{i}"] = json.loads(z.read("Metadata/filament_sequence.json"))["plate_1"]
            cfg = json.loads(z.read("Metadata/project_settings.config"))
            tower_x.append(cfg["wipe_tower_x"][0])
            tower_y.append(cfg["wipe_tower_y"][0])
        ms = first.read("Metadata/model_settings.config").decode()
        zout.writestr("Metadata/model_settings.config",
                      re.sub(r"  <plate>.*</plate>\n", lambda m: "".join(plates_ms), ms, flags=re.S))
        si = first.read("Metadata/slice_info.config").decode()
        zout.writestr("Metadata/slice_info.config",
                      re.sub(r"  <plate>.*</plate>\n", lambda m: "".join(plates_si), si, flags=re.S))
        zout.writestr("Metadata/_rels/model_settings.config.rels",
                      '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                      'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                      + "".join(rels) + "</Relationships>")
        if seq:
            zout.writestr("Metadata/filament_sequence.json", json.dumps(seq))
        cfg = json.loads(first.read("Metadata/project_settings.config"))
        cfg["wipe_tower_x"], cfg["wipe_tower_y"] = tower_x, tower_y
        zout.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=4))
        title = os.path.basename(dst).split(".")[0]
        model = first.read("3D/3dmodel.model").decode()
        zout.writestr("3D/3dmodel.model", re.sub(r'(<metadata name="Title">)[^<]*', rf"\g<1>{title}", model))
        done = {"Metadata/model_settings.config", "Metadata/slice_info.config", "Metadata/filament_sequence.json",
                "Metadata/_rels/model_settings.config.rels", "Metadata/project_settings.config", "3D/3dmodel.model"}
        done |= {pat.format(1) for pat in PER_PLATE}
        for item in first.infolist():
            if item.filename not in done:
                zout.writestr(item, first.read(item.filename))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pattern", help="glob of input project 3MFs (or of *.gcode.3mf with --merge-only)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--filament", default=os.path.join(PROFILES, "Bambu PLA Basic @BBL P2S.json"))
    ap.add_argument("--slots", type=int, default=4, help="number of filament slots in the project")
    ap.add_argument("--filament-id", default=None, help="e.g. GFA00 PLA Basic, GFA01 PLA Matte")
    ap.add_argument("--bed", default="Textured PEI Plate")
    ap.add_argument("--merge", default=None, help="also combine all results into this multi-plate file")
    ap.add_argument("--merge-only", default=None, help="only combine existing sliced files")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    files = sorted(glob.glob(a.pattern))
    if a.merge_only:
        merge(files, os.path.join(a.out, a.merge_only))
        print(f"{a.merge_only}: {len(files)} Platten")
        return
    work = tempfile.mkdtemp(prefix="bambu_slice_")
    done = []
    for src in files:
        out, res = slice_one(src, work, [a.filament] * a.slots, a.bed)
        dst = os.path.join(a.out, os.path.basename(src)[:-4] + ".gcode.3mf")
        to_sliced_plate(out, dst, a.filament_id)
        done.append(dst)
        plate = res["sliced_plates"][0]
        info = zipfile.ZipFile(dst).read("Metadata/slice_info.config").decode()
        secs = int(re.search(r'key="prediction" value="(\d+)"', info).group(1))
        # main_used_g = material in the part; total_used_g also includes flush + prime tower
        print(f"{os.path.basename(dst)}: {secs // 3600}h {secs % 3600 // 60:02d}m, "
              + ", ".join(f"Slot {f['id']} {f['total_used_g']:.0f} g (Teil {f['main_used_g']:.0f} g)"
                          for f in plate["filaments"]), flush=True)
    if a.merge and done:
        merge(done, os.path.join(a.out, a.merge))
        print(f"{a.merge}: {len(done)} Platten")


if __name__ == "__main__":
    main()
