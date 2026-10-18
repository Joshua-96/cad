"""Blender scene for the world map: land pieces (colour from Z = print layer bands) on blue ocean
plates; black borders, lettering, lake outlines and graticule as decals on the surface (the slicer
gets them as modifier volumes).

blender --background --python blender_world_map.py -- [--render]
Saves exports/world_map.blend and (with --render) renders/world_map_blender.png.
"""
import json
import os
import sys

import bpy
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "exports")
FILAMENT = ["#5E8C4A", "#B08A5A", "#F4F4F2"]   # AMS slots 1-3: lowland, mountains, high mountains
BLACK = "#161616"                              # slot 4: borders, cut lines, graticule
OCEAN = "#1E4A73"
WALL = "#D9D6CF"
LAKE = "#3A7CC0"                               # lakes: painted by hand after printing
DECAL_LIFT = 0.12                              # mm above the (decimated) surface, preview only


def srgb(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(((x + 0.055) / 1.055) ** 2.4 if x > 0.04045 else x / 12.92 for x in c) + (1.0,)


def band_material(band_z):
    mat = bpy.data.materials.new("Hoehenschichten")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.85
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "CONSTANT"
    zmax = 14.0
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, srgb(FILAMENT[0])
    els[1].position, els[1].color = band_z[0] / zmax, srgb(FILAMENT[1])
    els.new(band_z[1] / zmax).color = srgb(FILAMENT[2])
    div = nt.nodes.new("ShaderNodeMath")
    div.operation, div.inputs[1].default_value = "DIVIDE", zmax
    nt.links.new(geo.outputs["Position"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], div.inputs[0])
    nt.links.new(div.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def flat_material(name, colour, rough):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = srgb(colour)
    bsdf.inputs["Roughness"].default_value = rough
    return mat


def add_mesh(col, name, v, f, black, mats):
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(v))
    me.vertices.foreach_set("co", v.ravel())
    me.loops.add(f.size)
    me.loops.foreach_set("vertex_index", f.ravel())
    me.polygons.add(len(f))
    me.polygons.foreach_set("loop_start", np.arange(0, f.size, 3))
    me.polygons.foreach_set("material_index", black.astype(np.int32))
    me.polygons.foreach_set("use_smooth", np.zeros(len(f), bool))     # flat: decimated mesh, thin triangles
    me.update()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    col.objects.link(ob)
    return ob


def main():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob)
    band_z = json.load(open(os.path.join(OUT, "bands.json")))["band_z"]
    data = np.load(os.path.join(OUT, "pieces.npz"))
    labels = json.loads(str(data["labels"]))
    s = 0.001   # mm -> m so Blender's viewport clipping/units behave
    mat = band_material(band_z)
    # world positions are in m; the shader ramp works in mm -> scale object Z input
    mat.node_tree.nodes["Math"].inputs[1].default_value = 14.0 * s
    black = flat_material("Schwarz", BLACK, 0.7)
    ocean = flat_material("Ozean", OCEAN, 0.6)
    lake = flat_material("See (bemalt)", LAKE, 0.4)
    land_col = bpy.data.collections.new("Land")
    sea_col = bpy.data.collections.new("Meer")
    for c in (land_col, sea_col):
        bpy.context.scene.collection.children.link(c)
    line_col = bpy.data.collections.new("Linien")
    bpy.context.scene.collection.children.link(line_col)
    for key, label in labels.items():   # modifier meshes (_iv) are slicer-only; _dv is their top as decal
        v, f = data[f"{key}_v"].astype(np.float64) * s, data[f"{key}_f"]
        if key.startswith("L"):
            add_mesh(land_col, f"{key} {label}", v, f, data[f"{key}_black"], (mat, black, lake))
        else:
            add_mesh(sea_col, f"{key} {label}", v, f, data[f"{key}_black"], (ocean, black))
        if f"{key}_dv" in data:
            df = data[f"{key}_df"]
            dv = data[f"{key}_dv"].astype(np.float64) + (0, 0, DECAL_LIFT)
            add_mesh(line_col, f"{key} Linien", dv * s, df,
                     np.zeros(len(df), np.int8), (black,))

    # wall behind the map
    bpy.ops.mesh.primitive_plane_add(size=1, location=(0, 0.029, -0.0005))
    board = bpy.context.object
    board.name = "Wand"
    board.scale = (1.8, 1.4, 1)
    board.data.materials.append(flat_material("Wand", WALL, 0.9))

    bpy.ops.object.light_add(type="SUN", rotation=(np.radians(55), 0, np.radians(-35)))
    bpy.context.object.data.energy = 3.5
    bpy.context.object.data.angle = np.radians(2)
    world = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    world.color = (0.05, 0.05, 0.06)
    bpy.ops.object.camera_add(location=(0, -0.62, 1.25), rotation=(np.radians(27.5), 0, 0))
    cam = bpy.context.object
    cam.data.lens = 38
    bpy.context.scene.camera = cam
    sc = bpy.context.scene
    sc.render.resolution_x, sc.render.resolution_y = 2400, 1300
    sc.view_settings.view_transform = "Standard"
    sc.unit_settings.length_unit = "MILLIMETERS"

    # viewport: material preview, look through camera
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                sp = area.spaces[0]
                sp.shading.type = "MATERIAL"
                sp.clip_start, sp.clip_end = 0.001, 100
                sp.region_3d.view_perspective = "CAMERA"

    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "world_map.blend"))
    if "--render" in sys.argv:
        sc.render.engine = "CYCLES"             # EEVEE crashes / renders black in background mode here
        sc.cycles.device = "CPU"
        sc.cycles.samples = 48
        sc.cycles.use_denoising = False         # OIDN runs out of memory on this scene
        sc.render.filepath = os.path.join(HERE, "renders", "world_map_blender.png")
        bpy.ops.render.render(write_still=True)


main()
