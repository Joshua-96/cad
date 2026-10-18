"""Browser preview of the whole world map (replaces the Blender scene): land pieces coloured by height band
(= AMS slot), ocean plates, black borders / lettering / graticule as decals on the surface.

python preview_world_map.py   ->  exports/world_map.glb, open the printed viewer URL
"""
import json
import os

import numpy as np

from preview import preview

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "exports")
FILAMENT = ["#5E8C4A", "#B08A5A", "#F4F4F2"]   # AMS slots 1-3: lowland, mountains, high mountains
BLACK = "#161616"                              # slot 4: borders, cut lines, graticule
OCEAN = "#1E4A73"
LAKE = "#3A7CC0"                               # lakes: painted by hand after printing
DECAL_LIFT = 0.12                              # mm above the surface, preview only


def rgb(h):
    return np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255


def main():
    band_z = json.load(open(os.path.join(OUT, "bands.json")))["band_z"]
    data = np.load(os.path.join(OUT, "pieces.npz"))
    labels = json.loads(str(data["labels"]))
    items, decal_v, decal_f, n = [], [], [], 0
    for key, label in labels.items():
        v, f, flag = data[f"{key}_v"], data[f"{key}_f"], data[f"{key}_black"]
        if key.startswith("L"):
            band = np.searchsorted(band_z, v[f, 2].mean(axis=1))      # face height -> slot 1..3
            col = np.array([rgb(c) for c in FILAMENT])[band]
            col[flag == 2] = rgb(LAKE)
        else:
            col = np.tile(rgb(OCEAN), (len(f), 1))
        col[flag == 1] = rgb(BLACK)
        items.append((f"{key} {label}", (v, f), col))
        if f"{key}_dv" in data:
            decal_v.append(data[f"{key}_dv"] + np.float32([0, 0, DECAL_LIFT]))
            decal_f.append(data[f"{key}_df"] + n)
            n += len(decal_v[-1])
    items.append(("Linien und Schrift", (np.vstack(decal_v), np.vstack(decal_f)), BLACK))
    preview(items, "world_map", out_dir=OUT, smooth=True)


if __name__ == "__main__":
    main()
