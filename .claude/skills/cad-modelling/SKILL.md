---
name: cad-modelling
description: Design 3D CAD parts with build123d (Python) in C:\Users\joshu\cad — show them in the local cadview viewer (python -m cadview, http://127.0.0.1:8765) that the user watches live and Claude checks via its JS API or headless screenshots, and export STEP/STL. Use whenever the user wants to model, design, modify, or export a 3D part, enclosure, bracket, mount, case, gear, or anything for 3D printing or CNC, or says "CAD", "3D model", "STL", "STEP".
---

# CAD modelling with build123d

The user describes parts; you write build123d scripts, show them in the user's live viewer, **look at the result yourself**, and iterate.

## Environment

- Root folder: `C:\Users\joshu\cad`. **One folder per project**; the root holds only shared code:
  ```
  cad\
    preview.py, bambu_slice.py, …    shared modules (importable from every project)
    cadview\                         the viewer: Python API + server (python -m cadview)
    viewer\                          its browser app (TypeScript, prebuilt into viewer\dist, see viewer\README.md)
    .venv\, .flake8
    .claude\skills\cad-modelling\     this skill (project skill): SKILL.md, bambu.md, template.py
    projects\
      <project>\                      e.g. world_map, aufsatzhalter, regal_fuss
        <part>.py, …                  the project's scripts (several parts / steps per project are fine)
        data\                         downloaded input data (not in git) + README.md with the download sources
        templates\                    hand-made / non-reproducible inputs (e.g. Bambu project_settings.config)
        exports\                      STEP / STL / 3MF / sliced files, .tcv viewer models, intermediate results (not in git)
        renders\                      images for the user, e.g. assembly plans (not in git)
  ```
  New part → new project folder (or the existing project it belongs to). Never put scripts or exports into the root. Helpers that are useful beyond one project go into the root as a module and get a line under "Helpers" below.
- **Git repo** (branch `main`, no remote). `.gitignore` excludes `.venv`, `exports\`, `renders\` and `data\`. Only code and inputs that can't be rebuilt are versioned. So anything a script *reads* that isn't generated or downloaded belongs in `templates\` (or next to the script), never in `exports\`. For downloads, write the source URLs into `data\README.md`. Commit at the end of a finished piece of work. Don't push unless the user asks.
- Python: `C:\Users\joshu\cad\.venv\Scripts\python.exe` (venv on Python 3.10 — `py -3.12` is broken on this machine, don't use it)
- Packages: pinned in `C:\Users\joshu\cad\requirements.txt`, mainly `build123d`, plus for cadview `ocp-viewer-core`/`ocp-tessellate` (tessellation), `starlette`/`uvicorn`/`watchfiles` (server) and `playwright` (screenshots with the installed Edge). When you install a new package for a script, add it there with its exact version (`pip freeze`).
- Shared modules are importable from any project because `.venv\Lib\site-packages\cad_shared.pth` contains `C:\Users\joshu\cad`.
- Helpers:
  - Parts go to the viewer with `from cadview import show`, `show(part)`. Same arguments as ocp_viewer's show (`names=`, `colors=`, `alphas=`, viewer options like `ortho=`, `transparent=`, `explode=`) plus `name=` (model name, default: script name). It tessellates and writes `projects\<project>\exports\<name>.tcv` for the calling script's project (scripts outside `projects\` go to `scratch`), then prints the model URL. It only writes a file, so it also works while the server is down.
  - `C:\Users\joshu\cad\preview.py` → `report(part)` prints validity/size/volume. `show_mesh([(name, v, f, "#rrggbb"[, alpha]), …], name=…, smooth=True)` (also in cadview) shows big numpy meshes (terrain, scans) directly, one tree entry per item (= per colour), no B-rep edges. `smooth=True` computes smooth normals; walls and base stay sharp. 1.5 M triangles load in about half a second.
  - `C:\Users\joshu\cad\bambu_slice.py` slices for the Bambu printer (see below).
  - `C:\Users\joshu\cad\gcode_overlay.py` → `add_overlay(sliced_3mf, out, plate, polylines, slot=1, batches="auto")` adds non-planar black line/lettering passes to a sliced plate (during the print where the toolhead needs it, ~2 AMS changes per pass; black = filament 1). `validate(out, png=…)` checks it. See "Non-planar black overlay" in `bambu.md`.
- Scripts build paths from their own location (`os.path.dirname(os.path.abspath(__file__))` + `exports` / `data`), never relative to the current directory. That way they run from anywhere. To use another project's output, reference it explicitly, e.g. `..\fugenduese\exports\fugenduese.step`.

If the folder or venv is missing, recreate it:
```powershell
& C:\Users\joshu\AppData\Local\Programs\Python\Python310\python.exe -m venv C:\Users\joshu\cad\.venv
C:\Users\joshu\cad\.venv\Scripts\python.exe -m pip install -r C:\Users\joshu\cad\requirements.txt
Set-Content C:\Users\joshu\cad\.venv\Lib\site-packages\cad_shared.pth 'C:\Users\joshu\cad'
```
The viewer app is prebuilt in `viewer\dist` (in git); Node is only needed to change it (see `viewer\README.md`).

## Workflow

1. **Ensure the viewer is running.**
   - Check `Get-NetTCPConnection -LocalPort 8765 -State Listen`. If nothing listens, start it with `preview_start` (config "viewer" in `.claude\launch.json`) or in a Terminal panel tab (`run_in_terminal`, title "cadview"): `.\.venv\Scripts\python.exe -m cadview`. To keep it running without this session, the user runs the same command in their own terminal.
   - Tell the user to open http://127.0.0.1:8765 in their own browser; any number of tabs work. A tab without `?model=` **follows the newest model** (switches to whatever script wrote last). `?model=<project>/<part>` or a click in the list pins one model, which still reloads when its file changes. The camera stays put when the same model reloads.
   - Models are files, so nothing is lost on reload or server restart; the list on the left shows every model of every project.
2. **Clarify only what you can't default.** Key dimensions, purpose (3D print vs. CNC), mating parts/hardware (e.g. M3 screws, a specific PCB). Pick sensible defaults for the rest and state them.
3. **Write the script** as `C:\Users\joshu\cad\projects\<project>\<part_name>.py` from `template.py` in this skill folder. All dimensions as named parameters at the top, in mm. Import every build123d name explicitly (no `import *`) — the user lints with flake8 (max-line-length 120, config `C:\Users\joshu\cad\.flake8`); run `.\.venv\Scripts\python.exe -m flake8 .` before reporting.
4. **Run it** from `C:\Users\joshu\cad`: `.\.venv\Scripts\python.exe projects\<project>\<part_name>.py`. The script writes the part for the viewer with `show()` (open tabs update by themselves), prints `report`, and exports STEP + STL to `projects\<project>\exports\`.
5. **Verify — always, after every change:**
   - Read `report` output: `valid=True`, expected solid count (usually 1), bounding size matches intent.
   - **Look at it yourself** (server must run), then Read the PNGs:
     - Headless: `.\.venv\Scripts\python.exe -m cadview.shot <project>/<part> --view iso --view front --out <scratchpad>\p.png` writes `p_iso.png`, `p_front.png` (without `--out`: `projects\<p>\renders\<part>_<view>.png`). `--clip "0,1,0,0"` cuts with a plane (keeps points with n·p + value ≥ 0; cut faces get caps), `--ortho 0|1`, `--explode`. It prints part count, triangles and bbox.
     - Browser pane: open `http://127.0.0.1:8765/?model=<project>/<part>&ui=0` (optional `&view=front&ortho=1`) and drive `window.cad` via JavaScript: `await cad.ready()` (waits for load + first frame; returns id, bbox, parts with triangle/face/edge counts, error), `cad.view("top")`, `cad.camera({position, target, zoom})`, `cad.ortho(true)`, `cad.clip({index: 0, normal: [0, 1, 0], value: 0, caps: true})` / `cad.clip(null)`, `cad.explode(true)`, `cad.visibility("Brett", false)`, `cad.transparent(true)`, `cad.props("/Group/Halter/faces/faces_3")` (geom type, area, …; `…/edges/edges_0`: length; `/Group/Halter`: volume), `cad.distance(id1, id2)`, `await cad.screenshot()` (PNG data URL), `cad.list()`, `cad.open(id)`. `window.tcv` is the raw three-cad-viewer. Measurements are mesh-based: exact for planes/lines, approximate for curved faces.
     - Check at least iso plus the view that shows the critical feature: holes present and through, fillets where intended, nothing missing/floating/inverted. Use a clip plane for internal features (bores, wall thickness).
   - For specific features you can't confirm visually, measure in code (positions of holes, wall thickness, distances) rather than guessing.
   - Fix problems before reporting to the user. Never claim a feature exists that you haven't verified.
6. **Report briefly**: what changed, key dimensions, anything you couldn't verify. Then iterate on feedback by editing parameters/features in place.

How the user drives the viewer:
- Sidebar: all models grouped by project with search, "Neuestem Modell folgen" toggle, model info, "PNG speichern"; ☰ collapses it.
- Left drag orbits (orbit mode, Z stays up), right drag pans in the screen plane, wheel zooms.
- Toolbar: view buttons (iso/front/top/…), ortho/perspective, transparency, black edges, explode, measure tools (distance, angle, properties), grid. The tree tab shows/hides parts, faces and edges; the Clip tab has three section planes with caps; Zebra and Studio tabs for surfaces and nicer rendering.

For a photoreal image (e.g. how a print looks on the wall), Blender 5.2 is installed. Run it headless with `blender --background --python script.py`. EEVEE renders black there, so use Cycles on the CPU, and turn denoising off for big scenes. Only reach for it when the user asks for that kind of image.

## Printing on the user's Bambu printer / multicolour

The user prints on a **Bambu Lab P2S with 4-slot AMS** (Bambu Studio 02.08, Textured PEI plate). When a part should go to the printer with settings applied, or needs more than one colour (AMS, modifiers, colour by height, lettering), **read `bambu.md` in this skill folder first**, and slice with `C:\Users\joshu\cad\bambu_slice.py` into ready-to-print `*.gcode.3mf`. A plain 3MF/STL always opens in Bambu's Prepare step and gets re-sliced with the user's GUI presets. Key points:
- Pre-sliced files contain no geometry and open straight in Preview. Several plates can go into one file (`--merge`).
- The user can only test opening a file in the GUI. If one fails, compare its zip contents with a file the user exported from Bambu that works.
- Weight: `main_used_g` is the part, `total_used_g` includes flush and the prime tower.

## build123d essentials

Prefer builder mode (`BuildPart` / `BuildSketch` / `BuildLine`); fall back to algebra mode (`Box(...) - Cylinder(...)`) when it's clearer.

```python
with BuildPart() as p:
    Box(60, 40, 8)                                        # centered at origin
    fillet(p.edges().filter_by(Axis.Z), radius=4)         # vertical edges
    with Locations(p.faces().sort_by(Axis.Z)[-1]):        # on top face
        with GridLocations(44, 24, 2, 2):
            Hole(2.5)                                     # radius! through-all by default
            # CounterBoreHole(radius, cbore_radius, cbore_depth) / CounterSinkHole(...)
    chamfer(p.edges().group_by(Axis.Z)[-1], length=0.8)   # all top edges
```

- Shapes: `Box`, `Cylinder(radius, height)`, `Sphere`, `Cone`, `Torus`, `Wedge`. 2D: `Rectangle`, `RectangleRounded`, `Circle`, `Polygon`, `SlotOverall`, `Text`, then `extrude(amount=...)`, `revolve`, `loft`, `sweep`.
- Subtract: `mode=Mode.SUBTRACT` on any object, e.g. `Box(..., mode=Mode.SUBTRACT)`.
- Shell/hollow: `offset(amount=-wall, openings=p.faces().sort_by(Axis.Z)[-1])`.
- Placement: `Locations((x, y, z))`, `GridLocations`, `PolarLocations(radius, count)`, `Pos(x,y,z) * shape`, `Rot(0,0,45) * shape`.
- Alignment: objects are centered by default; use `align=(Align.MIN, Align.MIN, Align.MIN)` to put a corner at the origin.
- Selectors: `.faces()/.edges()/.vertices()` + `.sort_by(Axis.Z)[-1]`, `.group_by(Axis.Z)[-1]`, `.filter_by(Axis.Z)` / `.filter_by(GeomType.CIRCLE)`. `edges(Select.LAST)` selects edges created by the last operation.
- Assemblies: `show(a, b, names=["Halter", "Brett"], colors=[None, "#c8a27a"], alphas=[1, 0.4])`, giving each part a name, colour and transparency. The viewer lists the parts in its tree and can explode the assembly.
- Hole sizes for 3D printing: add clearance (M3 → 3.4 mm, M4 → 4.5 mm; press fit ~0.1–0.2 mm under). Heat-set insert M3 → ~4.0–4.2 mm hole.
- **Standard parts (metric ISO/DIN only, no imperial):** use `bd_warehouse` (pinned in requirements). Screws `SocketHeadCapScrew("M4-0.7", 16, "iso4762")`, `CounterSunkScrew(…, "iso10642")`, nuts `HexNut("M4-0.7", "iso4032")`, washers `PlainWasher("M4", "iso7089")`, heat-set inserts `HeatSetNut("M3-0.5-4.0", "ruthex")` (also CNCKitchen, McMaster-Carr, Hilitchi, AE-SamZhihui), bearings `SingleRowDeepGrooveBallBearing("M8-22-7", "SKT")`. Matching holes inside `BuildPart`: `ClearanceHole(screw, fit="Normal")`, `TapHole(screw)`, `InsertHole(insert)`, `PressFitHole(bearing)`. Default `simple=True` (no thread); `simple=False` models real threads. Put them into montages with `show()` like any part. Wood/chipboard screws (Spax, DIN 7505) are not in there; model those yourself.
- **ISO explorer:** the viewer's "ISO-Teile" tab (`?tab=iso`) browses all metric standard parts, shows key dimensions (clearance/tap holes, insert hole), downloads STEP/STL and copies the build123d line. The parts are written to `projects/_iso/exports/` (hidden from the model list). Agents: `await cad.iso.show({cls: "CounterSunkScrew", type: "iso10642", size: "M4-0.7", length: 20, thread: false})` returns the dimensions and snippet; `await cad.iso.catalog()` lists classes, standards and sizes. Server side: `cadview/iso.py`, `/api/iso/catalog|make|export`.
- Fillets fail if the radius ≥ the adjacent feature size — reduce the radius or fillet before cutting features. If an op throws `StdFail_NotDone`, change the order or radius; don't silently drop the feature.
- Unsure of an API? Inspect it: `.\.venv\Scripts\python.exe -c "import build123d, inspect; print(inspect.signature(build123d.CounterBoreHole.__init__))"` (use `.__init__` for classes — the bare class shows only `*args, **kwargs`; functions like `offset` work directly).
