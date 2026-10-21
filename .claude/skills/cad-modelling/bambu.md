# Bambu Studio: multicolour 3MF, CLI slicing, ready-to-print files

Learned on the multicolour world map (`C:\Users\joshu\cad\projects\world_map\`: `world_map_3mf.py`, `world_map_slice.py`), Bambu Studio
02.08 on Windows, printer P2S + 4-slot AMS. Read this when a part should go to the user's Bambu printer
with settings already applied, or needs more than one colour.

## Deliver pre-sliced files, not just project 3MFs

- A 3MF **with geometry always opens in Prepare** in Bambu Studio, and Preview slices it again with whatever
  presets the GUI has selected, e.g. the user's "0.08mm High Quality". Those presets quietly overrode
  `wall_generator` and `flush_into_infill`. The project settings inside a 3MF are not reliably kept.
- A **sliced file (`*.gcode.3mf`) without geometry opens directly in Preview**, ready to print. This is what
  "Export plate sliced file" writes. Build these with the shared module `C:\Users\joshu\cad\bambu_slice.py`
  run from `C:\Users\joshu\cad`:
  ```
  .\.venv\Scripts\python.exe bambu_slice.py "projects\<p>\exports\3mf\*.3mf" --out projects\<p>\exports\fertig ^
      --filament "C:\Program Files\Bambu Studio\resources\profiles\BBL\filament\Bambu PLA Matte @BBL P2S.json" ^
      --filament-id GFA01 --merge <Name>.gcode.3mf
  ```
  One sliced file is written per input plate. `--merge` also combines them into one multi-plate file, the
  equivalent of "Export all sliced file". The user picks a plate in the list and prints only that one.
  Give each colour set its own merged file: if slot 1 is green for one job and blue for another, the two
  jobs can't share a project.
- Format of a sliced file:
  - `3D/3dmodel.model` has an empty `<resources>` and `<build/>`. There is no `3D/Objects/` folder and no
    `3D/_rels`.
  - `model_settings.config` holds only `<plate>` blocks. Each has `gcode_file`, `thumbnail_file`,
    `thumbnail_no_light_file`, `top_file`, `pick_file` and `pattern_bbox_file`.
  - The per-plate files are `Metadata/plate_N.gcode`, `.gcode.md5`, `plate_N.png`, `_small.png`,
    `plate_no_light_N.png`, `top_N.png`, `pick_N.png` and `plate_N.json`.
  - There is one `Metadata/_rels/model_settings.config.rels` entry per G-code. `slice_info.config` has one
    `<plate>` per plate with `index` N.
  - **Pitfall:** the tag is `<build p:UUID="...">`, so a regex on `<build>` misses it. Leftover `<item>`
    entries then make Bambu fail with "The file does not contain any geometry data" / "Loading of a model file
    failed". Check that `<item` does not appear in the output.
- The user can only test opening the file in the GUI. Say plainly that you could not open it yourself. When
  the user has a file exported from the GUI that works, compare its zip contents with yours file by file.
  That found the bug above in one step.

## CLI (`C:\Program Files\Bambu Studio\bambu-studio.exe`)

- Working command: `--load-filaments "f.json;f.json;f.json;f.json" --curr-bed-type "Textured PEI Plate"
  --slice 0 --outputdir DIR --export-3mf NAME.3mf input.3mf`.
  - Machine and process settings come from the `project_settings.config` inside the input 3MF.
  - `--load-settings` with the system machine/process presets crashed, even on a plain STL, because of the
    `inherits` chain. Don't use it. Put a complete config in the 3MF instead.
- Template for `project_settings.config`: run the CLI on your 3MF *without* `--slice`. That gives a round trip,
  and Bambu writes a complete native project. Extract `Metadata/project_settings.config` from it once into
  `projects\<p>\templates\` (versioned) and use it as the template. A ready one for the P2S is in
  `projects\world_map\templates\`. Patch only the keys you need, such as `filament_colour`, `wipe_tower_x/y`,
  `flush_volumes_matrix` and `wall_generator`.
- Several filaments on one nozzle need `filament_map_mode` = Manual and `filament_maps` "1 1 1 1" (in the
  plate block). Without them the CLI fails when assigning filaments to nozzles.
- The CLI sometimes hangs after it has written everything. Poll the output instead of waiting for the process
  to exit: the output is done once the zip has `Metadata/plate_1.gcode` whose md5 matches `plate_1.gcode.md5`
  and its size has stopped changing. Then kill the process. Without the md5 check, an early kill once left a
  0.3 MB file with no G-code.
- The CLI leaves `filament_ids` / `tray_info_idx` empty, but AMS matching uses them. Set them yourself, for
  example GFA00 PLA Basic or GFA01 PLA Matte. The ids are in the preset json `filament_id`.
- `DIR/result.json` → `sliced_plates[0].filaments[]`:
  - `main_used_g` is the material in the part.
  - `total_used_g` also includes flush and prime tower. Report both when the user asks about weight.
  - Print time: `slice_info.config` key `prediction`, in seconds.
- To check after a round trip: `model_settings.config` `<mesh_stat edges_fixed="0" ...>`. Anything other
  than 0 means Bambu had to repair your mesh.

## Multicolour in the project 3MF (single nozzle + AMS)

- Write the 3MF yourself. Copy `write_project` from `C:\Users\joshu\cad\projects\world_map\world_map_3mf.py`:
  - one object per part, each with sub-meshes in `3D/Objects/object_N.model`
  - components in `3D/3dmodel.model` and `model_settings.config` with `<part subtype="normal_part"|"modifier_part">`
  - an `extruder` per part
- **Colour by height:** `Metadata/layer_config_ranges.xml` has `<range min_z max_z>` with the options
  `extruder` and `layer_height` per object. Good for elevation bands, or a base in one colour with a top
  in another.
- **Colour by area** (lines, lettering, inlays): a `modifier_part` prism with `extruder` = the black slot,
  sitting in the top 0.4–1 mm.
  - Build the prism watertight from a shapely polygon: `constrained_delaunay_triangles` for the caps, walls
    from the boundary edges.
  - First `union_all(...).buffer(-1e-4, join_style="mitre", mitre_limit=2.0)`. Holes that touch the shell at
    a single point otherwise duplicate wall edges and the mesh is no longer watertight.
  - Assert every mesh is watertight before writing.
- Thin features in another colour: `wall_generator = "arachne"`, so a stroke of about 0.45 mm becomes exactly
  one line. Single-line lettering (Hershey fonts, `HersheyFonts` package) buffered to the line width prints
  much more cleanly than outline fonts.
- **Reducing flush waste:**
  - `flush_volumes_matrix` is a flat list indexed `[from*N + to]` in mm³. Bambu default ≈ 280.
  - A change *into* black needs little (≈ 120). Black → a light colour needs the full amount.
  - Asymmetric values saved ~25 % flush on the map. `flush_into_infill` = 1 helps only where there is infill
    in the colour-change layers.
  - The P2S flushes in firmware (`M620.10 ... L<len>` in the G-code). That is where to check the real flush
    lengths.
- Prime tower: put it on a free spot with `wipe_tower_x/y`, which are lists with one entry per plate. Compute
  the spot from the real footprints (P2S bed 256 mm, keep clear of the front-left exclusion zone).

## Non-planar black overlay (`gcode_overlay.py`)

Instead of a black inlay that needs a tool change in almost every top layer, print the base colours and
draw lines and lettering in black on top of the printed relief, following its surface (non-planar).
- **Slot convention (the user's AMS):** A1 black, A2 brown, A3 green, A4 navy, all PLA. Order project
  filaments 1:1 like this (filament_colour `#000000`, `#A87A55`, `#5E7A45`, `#0B2545`), so the mapping is
  right whether Bambu maps by colour (Studio) or by index (printer screen / SD card). Black overlay =
  filament 1. (The first test print had black as filament 4 with colour `#161616` everywhere in the
  metadata and came out blue: most likely mapped by index to A4.)
- **Use:** slice normally (without black modifiers), then
  `rep = add_overlay(sliced, out, plate, polylines, slot=1, batches="auto", colour="#000000", tray_id="GFA01")`
  and `validate(out, plate, png=..., report=rep)`. `rep.summary()`, `rep.passes` and `rep.drop_info`
  report kept / dropped mm (with the reason: cone, body, off part, short), passes and clearances.
  Test case: `projects\overlay_test\overlay_test.py`.
- **Passes (`batches`):** `None` = one pass after the print. `"auto"` = passes during the print, inserted at
  layer changes: every point gets a window of layer tops at which it is printable (its surface is
  finished, the toolhead clears what is printed by then), and the fewest heights hitting every window are
  chosen. Each pass changes to black, draws, changes back and restores position, retraction, fan, accel.
  About 2 changes per pass; passes under `min_pass` (5 mm) are dropped again. A list of Z is also accepted.
- **Polylines** are `[(xy (N, 2), width or None), …]` in **bed coordinates as sliced**. Map part-local
  coordinates with `placement_from_bbox(local_bbox, object_bboxes(sliced, plate)[name], rot_deg)` and
  `to_bed`. The bed bbox comes from `Metadata/plate_N.json`. `item_transforms(project_3mf)` is a cross-check.
  `write_project` shifts each mesh by its own xy minimum, so local bbox = the mesh bbox before that shift.
- **Surface:** read from the plate's own G-code (all extrusions rasterised at 0.1 mm with their Z), plus the
  beads of earlier passes. Nozzle tip = max surface under the tip disk + `height` (the face rides on step
  corners and on the uphill side of a slope). Lines are clipped where they would hang over an edge: surface
  drop within the bead > `max_drop` (one layer + 0.15 mm) or more than `max_air` (0.45 mm) under the bead
  centre. Crossings in one pass ride on the earlier bead.
- **Flow:** nominal bead (0.45 x 0.25), plus the air under the nozzle filled where it is local (a step the
  tip is still above, a dip), up to 2x; air that persists over +-1 mm (a slope across the path) only up to
  +15 % (`wedge_fill`), and none where the tip rides over a stroke beside the path. Whole-wedge filling
  (up to 2x) made the hill loop of the 2nd test 2x wide and lumpy, but it held best; the straight line
  crossing the terraces peeled a little. Adhesion before thinness (user, 2026-10-21): the overlay test now uses
  width 0.5, `wedge_fill=inf` (fill slopes completely), `max_flow=3`; lettering keeps `raised_fill` 0.15.
  3rd print (2026-10-21): cross line on the hill solid and even; loop held but could be peeled by hand
  (moderate); lettering 5 mm clean, 3.5 readable, 2.5 illegible -> map minimum cap 3.5; hair strings on
  most travels; ridge and valley lines beaded with end blobs (same tip height and E/mm as the smooth 1st
  test apart from +11 % width) -> fan off, no slow start, smaller prime, retract/wipe on every travel. `rep.air` / `validate` report the air left (> 0.1 mm per mm of line).
- **Order and path ends:** strokes that touch are joined (`join_tol`), the longest path goes first (it
  carries the prime after the tool change), then nearest neighbour. Pieces cut out of a longer line shorter
  than 4 mm are dropped (`min_fragment`: a stub prints as a blob and got dragged along the ridge). Paths
  >= 10 mm: last 1 mm at 50 % (no slow start: after the prime it laid a blob), wipe 2.5 mm back over
  the bead while retracting. Shorter ones (lettering): full speed, no extrusion over the last 0.3 mm
  (`coast`), wipe 1 mm (at most half the stroke) back while retracting. Retract 1.0 mm before every travel
  >= 1 mm, 0.4 below; the last path before the change back retracts all 2 mm while wiping. No fixed
  z-hop (it drags strings up): every travel only as high as print and beads need (+0.05 for hops < 3 mm,
  +0.2 otherwise), 600 mm/s at 10000 mm/s2. De-retract 0.07 mm less than retracted, 0.4 less after the
  tool change (the firmware primes). Part fan off (`fan=0`: the bead stays hot while it bonds); slope
  paths (mean bead > 1.2x) at 15 mm/s and 0.03 mm lower (`slope_z_offset`).
- **Lettering:** 0.45 lines need letters spaced wider than the 1 mm tip face (plus bead), otherwise the
  nozzle rides over the neighbouring stroke. At 2.5 mm cap 18 % of the strokes do, at 3.5 mm < 1 %; dots
  (< 1 mm) are dropped. The map uses caps 7 down to 2.5 (codes) / 3.0 (names).
- **Print results:** 2026-10-20, end-only pass, speed 20, fan 0.3, z_offset 0, slicer temperature: clean,
  even 0.45 mm bead, adheres (fingernail test passed). 2026-10-21, batched passes: black correct (filament
  1 -> A1), no scuffs; the long line on flat ground excellent; lettering blobby (prime / ramp / wipe on short
  strokes), strings, hill loop 2x wide (wedge fill), the ridge line faded after crossing a 2.75 mm stub
  (dragged along as a blob). Fixed in the rules above. Keep `z_offset=0`; `nozzle_temp` (e.g. 210)
  against strings.
- **Tool change:** the plate's own `change_filament_gcode` (M620/M620.10 flush/T/M621), rendered from the
  CONFIG_BLOCK with the same variables as Bambu's GCode.cpp. It reproduces real slicer blocks byte for byte
  (checked against 02.04 and 02.08 files). `M73 E`, `M73 P/R`, header, `slice_info` (filament use,
  `layer_filament_lists`), `plate_N.json`, `filament_sequence.json` and the md5 are updated. After a final
  pass the end G-code's first lift is raised above the overlay.
- **Collision model** (`Toolhead`): nozzle cone 0.5 mm tip radius, 50° half-angle, out to 4 mm radius;
  housing measured on the P2S: flat bottom 4.2 mm above the tip, 28 mm to the left and > 46 mm to the right
  (box -28..+50 mm in X, ±35 mm in Y assumed, depth not measured). Slopes steeper than ~40° next to a line
  (the cone) cannot be printed in any pass; the body limit (relief < ~3.7 mm within the box) is what the
  passes during the print get around.
- **Validation** (`validate`): md5, tool changes, `M73 E`, clearances of every pass against what is printed
  before it, air under the beads, and every later move (later paths, wipes, travels, tool changes, later
  layers) against the beads already drawn (`later_moves_hits` must be 0).
- Not covered: object skipping (the overlay is not inside M624/M625).

## Previewing multicolour parts (cadview)

- The slicer does the colouring, so the preview has to reproduce it: split the faces into one mesh per slot
  colour and pass them to `preview.show_mesh([(name, v, f, colour), …])`. See
  `projects\world_map\preview_world_map.py`: colour by height band = face mean z against `band_z`, black / lake
  faces from a per-face flag.
- Show colour from slicer-only modifiers as decals: their top surface, lifted 0.1 mm or more above the part.
  Otherwise they disappear into rough surfaces.
- For terrain, call `show_mesh(..., smooth=True)`. Without smooth normals the mountains look like shards.
- The whole map, 1.5 M triangles in 6 parts, takes about 3 s from script start to display (0.5 s of that in the viewer).
