---
name: cad-modelling
description: Design 3D CAD parts with build123d (Python) in C:\Users\joshu\cad — push them live to the user's browser viewer (ocp_viewer, port 3939), render PNG previews Claude inspects itself, and export STEP/STL. Use whenever the user wants to model, design, modify, or export a 3D part, enclosure, bracket, mount, case, gear, or anything for 3D printing or CNC, or says "CAD", "3D model", "STL", "STEP".
---

# CAD modelling with build123d

The user describes parts; you write build123d scripts, show them in the user's live viewer, **look at the result yourself**, and iterate.

## Environment

- Root folder: `C:\Users\joshu\cad`. **One folder per project**; the root holds only shared code:
  ```
  cad\
    render.py, bambu_slice.py, …     shared modules (importable from every project)
    .venv\, .flake8
    .claude\skills\cad-modelling\     this skill (project skill): SKILL.md, bambu.md, template.py
    projects\
      <project>\                      e.g. world_map, aufsatzhalter, regal_fuss
        <part>.py, …                  the project's scripts (several parts / steps per project are fine)
        data\                         downloaded input data (not in git) + README.md with the download sources
        templates\                    hand-made / non-reproducible inputs (e.g. Bambu project_settings.config)
        exports\                      STEP / STL / 3MF / sliced files, intermediate results (not in git)
        renders\                      PNG previews (not in git)
  ```
  New part → new project folder (or the existing project it belongs to). Never put scripts, exports or renders into the root. Helpers that are useful beyond one project go into the root as a module and get a line under "Helpers" below.
- **Git repo** (branch `main`, no remote). `.gitignore` excludes `.venv`, `exports\`, `renders\` and `data\`. Only code and inputs that can't be rebuilt are versioned. So anything a script *reads* that isn't generated or downloaded belongs in `templates\` (or next to the script), never in `exports\`. For downloads, write the source URLs into `data\README.md`. Commit at the end of a finished piece of work. Don't push unless the user asks.
- Python: `C:\Users\joshu\cad\.venv\Scripts\python.exe` (venv on Python 3.10 — `py -3.12` is broken on this machine, don't use it)
- Packages: pinned in `C:\Users\joshu\cad\requirements.txt`, mainly `build123d`, `ocp_viewer` (standalone viewer) and `pyvista` (offscreen renders). When you install a new package for a script, add it there with its exact version (`pip freeze`).
- Shared modules are importable from any project because `.venv\Lib\site-packages\cad_shared.pth` contains `C:\Users\joshu\cad`.
- Helpers: `C:\Users\joshu\cad\render.py` → `render(part, name)` writes to the `renders\` folder next to the running script, and `report(part)`. `C:\Users\joshu\cad\bambu_slice.py` slices for the Bambu printer (see below).
- Scripts build paths from their own location (`os.path.dirname(os.path.abspath(__file__))` + `exports` / `data`), never relative to the current directory. That way they run from anywhere. To use another project's output, reference it explicitly, e.g. `..\fugenduese\exports\fugenduese.step`.

If the folder or venv is missing, recreate it:
```powershell
& C:\Users\joshu\AppData\Local\Programs\Python\Python310\python.exe -m venv C:\Users\joshu\cad\.venv
C:\Users\joshu\cad\.venv\Scripts\python.exe -m pip install -r C:\Users\joshu\cad\requirements.txt
Set-Content C:\Users\joshu\cad\.venv\Lib\site-packages\cad_shared.pth 'C:\Users\joshu\cad'
```

## Workflow

1. **Ensure the viewer is running.** Check `Get-NetTCPConnection -LocalPort 3939 -State Listen`. If nothing is listening, start it with the PowerShell tool, `run_in_background: true`, `timeout: 7200000`:
   `C:\Users\joshu\cad\.venv\Scripts\python.exe -m ocp_viewer --port 3939`
   and tell the user to open/refresh http://127.0.0.1:3939/viewer. Background tasks die after their timeout (max 2 h) — if it gets killed, restart it and mention that the user can run it in their own terminal to keep it up indefinitely.
2. **Clarify only what you can't default.** Key dimensions, purpose (3D print vs. CNC), mating parts/hardware (e.g. M3 screws, a specific PCB). Pick sensible defaults for the rest and state them.
3. **Write the script** as `C:\Users\joshu\cad\projects\<project>\<part_name>.py` from `template.py` in this skill folder. All dimensions as named parameters at the top, in mm. Import every build123d name explicitly (no `import *`) — the user lints with flake8 (max-line-length 120, config `C:\Users\joshu\cad\.flake8`); run `.\.venv\Scripts\python.exe -m flake8 .` before reporting.
4. **Run it** from `C:\Users\joshu\cad`: `.\.venv\Scripts\python.exe projects\<project>\<part_name>.py`. The script pushes to the viewer, prints `report`, writes `projects\<project>\renders\<part_name>.png`, and exports STEP + STL to `projects\<project>\exports\`.
5. **Verify — always, after every change:**
   - Read `report` output: `valid=True`, expected solid count (usually 1), bounding size matches intent.
   - **Read the PNG** `C:\Users\joshu\cad\projects\<project>\renders\<part_name>.png` with the Read tool and actually check the features: holes present and through, fillets where intended, nothing missing/floating/inverted.
   - For specific features you can't confirm visually, measure in code (positions of holes, wall thickness, distances) rather than guessing.
   - Fix problems before reporting to the user. Never claim a feature exists that you haven't verified.
6. **Report briefly**: what changed, key dimensions, anything you couldn't verify. Then iterate on feedback by editing parameters/features in place.

For extra views (close-up, section, other angle), render ad hoc in a one-off script: e.g. `part.split(Plane.XZ)` for a cross-section, then `render(section, "<name>_section")`.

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
- Assemblies: give parts `.label` and `.color`, combine with `Compound(children=[a, b])` and `show(a, b)`.
- Hole sizes for 3D printing: add clearance (M3 → 3.4 mm, M4 → 4.5 mm; press fit ~0.1–0.2 mm under). Heat-set insert M3 → ~4.0–4.2 mm hole.
- Fillets fail if the radius ≥ the adjacent feature size — reduce the radius or fillet before cutting features. If an op throws `StdFail_NotDone`, change the order or radius; don't silently drop the feature.
- Unsure of an API? Inspect it: `.\.venv\Scripts\python.exe -c "import build123d, inspect; print(inspect.signature(build123d.CounterBoreHole.__init__))"` (use `.__init__` for classes — the bare class shows only `*args, **kwargs`; functions like `offset` work directly).
