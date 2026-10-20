"""Show the plated world map in cadview (http://127.0.0.1:8765): every plate coloured by its own AMS colour
layer ranges (blue set: blue / green / brown, white set: green / brown / white), lakes, black lines and
lettering as decals. Plates are pulled apart a little (explode gap) so the seams show; tree entries are
"Pkk <name> - <colour>".

python preview_world_map.py [--tag _groove] [--explode 0.015] [--plates 9,10]
(needs exports/plates<tag>.npz from world_map.py)
"""
import argparse
import json
import os

import numpy as np

from preview import show_mesh

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "exports")
COLOURS = {"green": "#5E8C4A", "brown": "#B08A5A", "white": "#F4F4F2", "blue": "#1E4A73", "black": "#161616"}
LAKE = "#3A7CC0"                               # lakes: painted by hand after printing
DECAL_LIFT = 0.12                              # mm above the surface, preview only


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tag", default="", help="output tag of world_map.py (e.g. _groove)")
    ap.add_argument("--explode", type=float, default=0.015,
                    help="shift each plate by this fraction of its centre's distance from the map centre")
    ap.add_argument("--plates", default="", help="only these plate ids (comma list); shown as Weltkarte_P9_10")
    args = ap.parse_args(argv)
    only = {s for s in args.plates.split(",") if s}
    data = np.load(os.path.join(OUT, f"plates{args.tag}.npz"))
    meta = json.loads(str(data["meta"]))
    items, decal_v, decal_f = [], [], []
    for key, info in sorted(meta["plates"].items(), key=lambda kv: int(kv[0])):
        if f"P{key}_v" not in data or (only and key not in only):
            continue
        v, f, flags = data[f"P{key}_v"], data[f"P{key}_f"], data[f"P{key}_flags"]
        shift = np.float32([*(v[:, :2].min(0) + v[:, :2].max(0)) / 2 * args.explode, 0])
        v = v + shift
        zf = v[f, 2].mean(axis=1)
        names = [c for _, _, c in info["colour_ranges"]]
        group = np.zeros(len(f), int)
        for i, (z0, _, _) in enumerate(info["colour_ranges"]):
            group[zf > z0 + 1e-3] = i
        group[flags == 2] = len(names)
        for g in np.unique(group):
            colour = names[g] if g < len(names) else "lake"
            items.append((f"{info['name']} - {colour}", v, f[group == g],
                          COLOURS.get(colour, LAKE)))
        if f"P{key}_dv" in data:
            decal_f.append(data[f"P{key}_df"] + sum(len(x) for x in decal_v))
            decal_v.append(data[f"P{key}_dv"] + shift + np.float32([0, 0, DECAL_LIFT]))
    if decal_v:
        items.append(("Linien und Schrift", np.vstack(decal_v), np.vstack(decal_f), COLOURS["black"]))
    suffix = "_P" + "_".join(sorted(only, key=int)) if only else ""
    show_mesh(items, name=f"Weltkarte{args.tag}{suffix}", smooth=True)


if __name__ == "__main__":
    main()
