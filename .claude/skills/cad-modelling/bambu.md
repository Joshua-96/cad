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

## Previewing multicolour parts (viewer.html)

- The slicer does the colouring, so the preview has to reproduce it: give each face the sRGB colour of its slot
  (`preview()` with an N×3 colour array). See `projects\world_map\preview_world_map.py`: colour by height band
  = face mean z against `band_z`, black / lake faces from a per-face flag.
- Show colour from slicer-only modifiers as decals: their top surface, lifted 0.1 mm or more above the part.
  Otherwise they disappear into rough surfaces.
- For terrain, call `preview(..., smooth=True)`. It stores smooth normals as bytes; without them the mountains look like shards.
- The whole map, 1.5 M triangles and 86 MB of GLB, loads in under half a second. three.js handles meshes of
  that size easily.
