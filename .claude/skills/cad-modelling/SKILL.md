---
name: cad-modelling
description: Design 3D CAD parts with build123d (Python) in C:\Users\joshu\cad — write GLB previews for the three.js viewer (serve.py + viewer.html, port 8765) that the user watches live and Claude inspects itself in the browser pane, and export STEP/STL. Use whenever the user wants to model, design, modify, or export a 3D part, enclosure, bracket, mount, case, gear, or anything for 3D printing or CNC, or says "CAD", "3D model", "STL", "STEP".
---

# CAD modelling with build123d

The user describes parts; you write build123d scripts, show them in the user's live viewer, **look at the result yourself**, and iterate.

## Environment

- Root folder: `C:\Users\joshu\cad`. **One folder per project**; the root holds only shared code:
  ```
  cad\
    preview.py, bambu_slice.py, …    shared modules (importable from every project)
    serve.py, viewer.html             preview server (port 8765, /api/models) + three.js viewer for the GLB previews
    .venv\, .flake8
    .claude\skills\cad-modelling\     this skill (project skill): SKILL.md, bambu.md, template.py
    projects\
      <project>\                      e.g. world_map, aufsatzhalter, regal_fuss
        <part>.py, …                  the project's scripts (several parts / steps per project are fine)
        data\                         downloaded input data (not in git) + README.md with the download sources
        templates\                    hand-made / non-reproducible inputs (e.g. Bambu project_settings.config)
        exports\                      STEP / STL / 3MF / GLB previews / sliced files, intermediate results (not in git)
        renders\                      images for the user, e.g. assembly plans (not in git)
  ```
  New part → new project folder (or the existing project it belongs to). Never put scripts or exports into the root. Helpers that are useful beyond one project go into the root as a module and get a line under "Helpers" below.
- **Git repo** (branch `main`, no remote). `.gitignore` excludes `.venv`, `exports\`, `renders\` and `data\`. Only code and inputs that can't be rebuilt are versioned. So anything a script *reads* that isn't generated or downloaded belongs in `templates\` (or next to the script), never in `exports\`. For downloads, write the source URLs into `data\README.md`. Commit at the end of a finished piece of work. Don't push unless the user asks.
- Python: `C:\Users\joshu\cad\.venv\Scripts\python.exe` (venv on Python 3.10 — `py -3.12` is broken on this machine, don't use it)
- Packages: pinned in `C:\Users\joshu\cad\requirements.txt`, mainly `build123d`. No viewer/render packages: previews are GLB + three.js from the CDN. When you install a new package for a script, add it there with its exact version (`pip freeze`).
- Shared modules are importable from any project because `.venv\Lib\site-packages\cad_shared.pth` contains `C:\Users\joshu\cad`.
- Helpers: `C:\Users\joshu\cad\preview.py` → `preview(objs, name)` writes `exports\<name>.glb` next to the running script and prints the viewer URL; `report(part)` prints validity/size/volume. `objs` is a part, or a list of parts / `(name, part_or_(v, f), colour, alpha)` tuples; for big numpy meshes pass an N×3 array of per-face sRGB colours as colour. `smooth=True` writes smooth normals (terrain, organic shapes; walls and base stay sharp), and the viewer then starts in smooth shading. `C:\Users\joshu\cad\bambu_slice.py` slices for the Bambu printer (see below).
- Scripts build paths from their own location (`os.path.dirname(os.path.abspath(__file__))` + `exports` / `data`), never relative to the current directory. That way they run from anywhere. To use another project's output, reference it explicitly, e.g. `..\fugenduese\exports\fugenduese.step`.

If the folder or venv is missing, recreate it:
```powershell
& C:\Users\joshu\AppData\Local\Programs\Python\Python310\python.exe -m venv C:\Users\joshu\cad\.venv
C:\Users\joshu\cad\.venv\Scripts\python.exe -m pip install -r C:\Users\joshu\cad\requirements.txt
Set-Content C:\Users\joshu\cad\.venv\Lib\site-packages\cad_shared.pth 'C:\Users\joshu\cad'
```

## Workflow

1. **Ensure the preview server is running.**
   - Start it with `preview_start` and the launch config `viewer` (`C:\Users\joshu\cad\.claude\launch.json` → `serve.py`, port 8765).
   - Tell the user to open http://127.0.0.1:8765/ in their own browser. Without `?f=` the viewer **follows the newest GLB** any script writes. That is the live view; there is no separate live viewer.
   - The sidebar lists the previews of all projects. A page pinned with `?f=` still reloads when its file is rewritten.
   - To keep the server running without this session, the user can run `.\.venv\Scripts\python.exe serve.py` in their own terminal.
2. **Clarify only what you can't default.** Key dimensions, purpose (3D print vs. CNC), mating parts/hardware (e.g. M3 screws, a specific PCB). Pick sensible defaults for the rest and state them.
3. **Write the script** as `C:\Users\joshu\cad\projects\<project>\<part_name>.py` from `template.py` in this skill folder. All dimensions as named parameters at the top, in mm. Import every build123d name explicitly (no `import *`) — the user lints with flake8 (max-line-length 120, config `C:\Users\joshu\cad\.flake8`); run `.\.venv\Scripts\python.exe -m flake8 .` before reporting.
4. **Run it** from `C:\Users\joshu\cad`: `.\.venv\Scripts\python.exe projects\<project>\<part_name>.py`. The script prints `report`, writes `projects\<project>\exports\<part_name>.glb` (prints the viewer URL; the user's open viewer switches to it by itself), and exports STEP + STL there too.
5. **Verify — always, after every change:**
   - Read `report` output: `valid=True`, expected solid count (usually 1), bounding size matches intent.
   - **Look at it in the browser pane.** Navigate to `http://localhost:8765/viewer.html?f=projects/<project>/exports/<part_name>.glb&view=grid`, run `await window.viewer.ready` with javascript_tool (it returns size, min/max and part names), then take a screenshot. One screenshot shows iso, front, top and right. Batch these three steps with browser_batch. Actually check the features: holes present and through, fillets where intended, nothing missing/floating/inverted.
   - For specific features you can't confirm visually, measure in code (positions of holes, wall thickness, distances) rather than guessing.
   - Fix problems before reporting to the user. Never claim a feature exists that you haven't verified.
6. **Report briefly**: what changed, key dimensions, anything you couldn't verify. Then iterate on feedback by editing parameters/features in place.

Extra views via the page's JS API (javascript_tool), then a screenshot:
- `viewer.setClip('y', 0.4)`: section at 40 % of the Y extent. Cut surfaces show in red. `setClip('')` turns it off. In grid mode the front view (for y), right view (for x) and top view (for z) look straight at the cut.
- `viewer.focus([x, y, z], dist)`: close-up of a point in mm. `viewer.setView('iso'|'front'|'top'|'right'|'grid')`.
- `viewer.show(['Halter'])` shows only parts whose name contains the text, `viewer.show()` shows all. `viewer.edges(false)` hides the edges. Edges are off by default above 300k triangles.
- `viewer.measure([x,y,z], [x,y,z])` draws a dimension and returns the distance.
- More view controls: `viewer.explode(0..1)`, `viewer.xray()`, `viewer.smooth()`, `viewer.ortho()`.
- `viewer.load('projects/…/x.glb')` opens a file and returns its info. `viewer.camera()` returns the camera position and target.

How the user drives the viewer (`?` in the viewer shows the help):
- Mouse:
  - Left drag orbits around the point under the cursor; Z stays up.
  - Right or middle drag pans parallel to the XY plane.
  - The wheel zooms towards the cursor.
  - Double-click isolates a part.
- Tools: measure (M), section (C), x-ray, wireframe, explode, ortho/perspective, PNG screenshot, light/dark theme.
- Ground grid: its step is shown in the info line.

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
- Assemblies: show them with `preview([("Halter", a), ("Brett", b, "#c8a27a", 0.4)], f"{NAME}_montage")`, giving each part a name, colour and transparency. The viewer lists the parts, can isolate them and explodes the assembly.
- Hole sizes for 3D printing: add clearance (M3 → 3.4 mm, M4 → 4.5 mm; press fit ~0.1–0.2 mm under). Heat-set insert M3 → ~4.0–4.2 mm hole.
- Fillets fail if the radius ≥ the adjacent feature size — reduce the radius or fillet before cutting features. If an op throws `StdFail_NotDone`, change the order or radius; don't silently drop the feature.
- Unsure of an API? Inspect it: `.\.venv\Scripts\python.exe -c "import build123d, inspect; print(inspect.signature(build123d.CounterBoreHole.__init__))"` (use `.__init__` for classes — the bare class shows only `*args, **kwargs`; functions like `offset` work directly).
