"""Show the whole world map in ocp_viewer (http://127.0.0.1:3939/viewer): land coloured by height band
(= AMS slot), lakes, ocean plates, black borders / lettering / graticule as decals on the surface.

python preview_world_map.py   (needs exports/pieces.npz + bands.json from world_map.py)
"""
import json
import os

import numpy as np

from preview import show_mesh

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "exports")
FILAMENT = ["#5E8C4A", "#B08A5A", "#F4F4F2"]   # AMS slots 1-3: lowland, mountains, high mountains
BLACK = "#161616"                              # slot 4: borders, cut lines, graticule
OCEAN = "#1E4A73"
LAKE = "#3A7CC0"                               # lakes: painted by hand after printing
DECAL_LIFT = 0.12                              # mm above the surface, preview only
GROUPS = [("Tiefland", FILAMENT[0]), ("Gebirge", FILAMENT[1]), ("Hochgebirge", FILAMENT[2]), ("Seen", LAKE),
          ("Meer", OCEAN), ("Schwarz", BLACK)]


def main():
    band_z = json.load(open(os.path.join(OUT, "bands.json")))["band_z"]
    data = np.load(os.path.join(OUT, "pieces.npz"))
    labels = json.loads(str(data["labels"]))
    meshes = [([], []) for _ in GROUPS]           # per colour group: vertex blocks, face blocks
    decal_v, decal_f = [], []
    for key in labels:
        v, f, flag = data[f"{key}_v"], data[f"{key}_f"], data[f"{key}_black"]
        if key.startswith("L"):
            group = np.searchsorted(band_z, v[f, 2].mean(axis=1))      # face height -> slot 1..3
            group[flag == 2] = 3
        else:
            group = np.full(len(f), 4)
        group[flag == 1] = 5
        for g in np.unique(group):
            vs, fs = meshes[g]
            fs.append(f[group == g] + sum(len(x) for x in vs))
            vs.append(v)
        if f"{key}_dv" in data:
            decal_f.append(data[f"{key}_df"] + sum(len(x) for x in decal_v))
            decal_v.append(data[f"{key}_dv"] + np.float32([0, 0, DECAL_LIFT]))
    items = [(name, np.vstack(vs), np.vstack(fs), colour) for (name, colour), (vs, fs) in zip(GROUPS, meshes) if fs]
    items.append(("Linien und Schrift", np.vstack(decal_v), np.vstack(decal_f), BLACK))
    show_mesh(items, name="Weltkarte", smooth=True)


if __name__ == "__main__":
    main()
