"""Slice every plate project with the Bambu Studio CLI into a ready-to-print sliced plate file.

Input: exports/3mf/*.3mf (world_map_3mf.py). Output: exports/3mf_fertig/*.gcode.3mf,
sliced with the Bambu PLA Matte P2S preset in all four slots and the Textured PEI plate, in the format of
Bambu Studio's "Export plate sliced file": opens directly in the preview, ready to print.

One file per plate goes to 3mf_fertig/einzeln/, and all land / all ocean plates are combined into one
multi-plate file each (Weltkarte_Land / Weltkarte_Meer, like "Export all sliced file").

python world_map_slice.py [glob pattern, default *.3mf]     (--merge: only combine existing plates)
"""
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile

EXE = r"C:\Program Files\Bambu Studio\bambu-studio.exe"
FILAMENT = r"C:\Program Files\Bambu Studio\resources\profiles\BBL\filament\Bambu PLA Matte @BBL P2S.json"
FILAMENT_ID = "GFA01"           # Bambu PLA Matte (AMS matching)
BED = "Textured PEI Plate"
HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "exports", "3mf")
OUT = os.path.join(HERE, "exports", "3mf_fertig")
SINGLE = os.path.join(OUT, "einzeln")
JOBS = {"land": "Weltkarte_Land.gcode.3mf", "meer": "Weltkarte_Meer.gcode.3mf"}
TIMEOUT = 1800


def slice_one(src, dst, work):
    """Run the CLI; it sometimes hangs on exit after writing everything, so stop waiting once the
    project file exists and has stopped growing."""
    for f in glob.glob(os.path.join(work, "*")):
        os.remove(f)
    with open(os.path.join(work, "slice.log"), "w") as log:
        p = subprocess.Popen([EXE, "--load-filaments", ";".join([FILAMENT] * 4), "--curr-bed-type", BED,
                              "--slice", "0", "--outputdir", work, "--export-3mf", os.path.basename(dst), src],
                             stdout=log, stderr=subprocess.STDOUT)
        out = os.path.join(work, os.path.basename(dst))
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
        raise RuntimeError(f"{os.path.basename(src)}: kein vollstaendiges Ergebnis, siehe {work}\\slice.log")
    return out, json.load(open(os.path.join(work, "result.json")))


def complete(path):
    """The 3MF is fully written and its G-code matches the stored md5."""
    try:
        with zipfile.ZipFile(path) as z:
            md5 = z.read("Metadata/plate_1.gcode.md5").decode().strip().upper()
            return hashlib.md5(z.read("Metadata/plate_1.gcode")).hexdigest().upper() == md5
    except (zipfile.BadZipFile, KeyError, OSError):
        return False


def to_sliced_plate(src, dst):
    """Project 3MF from the CLI -> "sliced plate" file like Bambu Studio's export (*.gcode.3mf): no
    geometry, only the plate with its G-code, so Bambu Studio opens it in the preview, ready to print.
    Also fills in the filament ids the CLI leaves empty (Bambu Studio / AMS match filaments by them)."""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            name = item.filename
            if name.startswith("3D/Objects/") or name == "3D/_rels/3dmodel.model.rels":
                continue
            data = zin.read(name)
            if name == "3D/3dmodel.model":
                # <build p:UUID="..."> has attributes; its items must go too, or Bambu finds no geometry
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
            elif name == "Metadata/project_settings.config":
                cfg = json.loads(data)
                cfg["filament_ids"] = [FILAMENT_ID] * len(cfg["filament_settings_id"])
                data = json.dumps(cfg, indent=4).encode()
            elif name == "Metadata/slice_info.config":
                data = re.sub(rb'tray_info_idx=""', f'tray_info_idx="{FILAMENT_ID}"'.encode(), data)
            zout.writestr(item, data)


PER_PLATE = ("Metadata/plate_{}.gcode", "Metadata/plate_{}.gcode.md5", "Metadata/plate_{}.png",
             "Metadata/plate_{}_small.png", "Metadata/plate_no_light_{}.png", "Metadata/top_{}.png",
             "Metadata/pick_{}.png", "Metadata/plate_{}.json")


def merge(files, dst, title):
    """Combine single-plate sliced files into one multi-plate sliced file (plate i = files[i - 1])."""
    zs = [zipfile.ZipFile(f) for f in files]
    first = zs[0]
    plates_ms, plates_si, rels, seq, tower_x, tower_y = [], [], [], {}, [], []
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for i, z in enumerate(zs, start=1):
            for pat in PER_PLATE:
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
        zout.writestr("Metadata/filament_sequence.json", json.dumps(seq))
        cfg = json.loads(first.read("Metadata/project_settings.config"))
        cfg["wipe_tower_x"], cfg["wipe_tower_y"] = tower_x, tower_y
        zout.writestr("Metadata/project_settings.config", json.dumps(cfg, indent=4))
        model = first.read("3D/3dmodel.model").decode()
        zout.writestr("3D/3dmodel.model", re.sub(r'(<metadata name="Title">)[^<]*', rf"\g<1>{title}", model))
        done = {"Metadata/model_settings.config", "Metadata/slice_info.config", "Metadata/filament_sequence.json",
                "Metadata/_rels/model_settings.config.rels", "Metadata/project_settings.config", "3D/3dmodel.model"}
        done |= {pat.format(1) for pat in PER_PLATE}
        for item in first.infolist():
            if item.filename not in done:
                zout.writestr(item, first.read(item.filename))


def merge_all():
    for job, fname in JOBS.items():
        files = sorted(glob.glob(os.path.join(SINGLE, f"{job}_*.gcode.3mf")))
        if files:
            merge(files, os.path.join(OUT, fname), fname.split(".")[0])
            print(f"{fname}: {len(files)} Platten, {os.path.getsize(os.path.join(OUT, fname)) / 1e6:.0f} MB")


def main():
    os.makedirs(SINGLE, exist_ok=True)
    if "--merge" in sys.argv:
        merge_all()
        return
    pattern = sys.argv[1] if len(sys.argv) > 1 else "*.3mf"
    work = tempfile.mkdtemp(prefix="bambu_slice_")
    total_s, grams = {"land": 0, "meer": 0}, {}
    for src in sorted(glob.glob(os.path.join(SRC, pattern))):
        name = os.path.basename(src)
        out, res = slice_one(src, os.path.join(work, name), work)
        name = name[:-4] + ".gcode.3mf"
        to_sliced_plate(out, os.path.join(SINGLE, name))
        plate = res["sliced_plates"][0]
        info = zipfile.ZipFile(os.path.join(SINGLE, name)).read("Metadata/slice_info.config").decode()
        secs = int(re.search(r'key="prediction" value="(\d+)"', info).group(1))
        job = "land" if name.startswith("land") else "meer"
        total_s[job] += secs
        used = {f["id"]: (f["main_used_g"], f["total_used_g"]) for f in plate["filaments"]}
        for k, v in used.items():
            g = grams.setdefault((job, k), [0.0, 0.0])
            g[0] += v[0]
            g[1] += v[1]
        print(f"{name}: {secs // 3600}h {secs % 3600 // 60:02d}m, "
              + ", ".join(f"Slot {k} {t:.0f} g" for k, (_, t) in sorted(used.items())), flush=True)
    for job in ("land", "meer"):
        model = sum(v[0] for k, v in grams.items() if k[0] == job)
        tot = sum(v[1] for k, v in grams.items() if k[0] == job)
        print(f"{job}: {total_s[job] / 3600:.1f} h, {tot:.0f} g "
              f"(im Modell {model:.0f} g, Spuelung/Turm {tot - model:.0f} g)")
    merge_all()


if __name__ == "__main__":
    main()
