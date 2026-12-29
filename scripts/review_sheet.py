"""Render the same fixed views of a character at every pipeline stage.

blender -b character.blend --python-exit-code 1 -P review_sheet.py -- \
    --sheet character.json --out /abs/review/sculpt_clay.png --mode clay --set body

Cameras come from the character sheet, never from the mesh bounds, so two stages
can be compared picture against picture. Characters face -Y with Z up.
"""
import argparse
import json
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

# name: (degrees around the character, 0 = front, 90 = character's left; degrees up)
BODY_VIEWS = {"front": (0, 0), "three_quarter": (40, 8), "left": (90, 0),
              "back": (180, 0), "right": (-90, 0), "eye_level": (-35, 3)}
FACE_VIEWS = {"front": (0, 0), "three_quarter": (40, 0), "left": (90, 0),
              "low": (-25, -20), "high": (25, 35), "right": (-90, 0)}
MODES = ["clay", "color", "silhouette", "wire"]


def parse_arguments():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="character.json")
    parser.add_argument("--out", required=True, help="absolute PNG path")
    parser.add_argument("--mode", default="clay", choices=MODES)
    parser.add_argument("--set", default="body", choices=["body", "face", "focus"])
    parser.add_argument("--focus", nargs=4, type=float, metavar=("X", "Y", "Z", "SPAN"),
                        help="with --set focus: centre and visible height in metres")
    parser.add_argument("--objects", nargs="*", help="show only these meshes")
    parser.add_argument("--frame", type=int, help="frame to show, for posed stages")
    parser.add_argument("--res", type=int, default=560)
    arguments = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    return parser.parse_args(arguments)


def framing(options, sheet):
    if options.set == "body":
        height = sheet["height_m"]
        return BODY_VIEWS, Vector((0, 0, height * 0.5)), height * 1.12
    if options.set == "face":
        return FACE_VIEWS, Vector(sheet["head_center"]), sheet["head_height_m"] * 1.55
    if not options.focus:
        raise SystemExit("--set focus needs --focus X Y Z SPAN")
    return BODY_VIEWS, Vector(options.focus[:3]), options.focus[3]


def flat_material(name, color, emissive):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = material.node_tree.nodes["Principled BSDF"]
    shader.inputs["Base Color"].default_value = (0, 0, 0, 1) if emissive else (*color, 1)
    shader.inputs["Roughness"].default_value = 0.62
    if emissive:
        shader.inputs["Specular IOR Level"].default_value = 0
        shader.inputs["Emission Color"].default_value = (*color, 1)
        shader.inputs["Emission Strength"].default_value = 1
    return material


def visible_meshes(names):
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.hide_render]
    if names:
        missing = set(names) - {o.name for o in meshes}
        if missing:
            raise SystemExit(f"Not in the scene or hidden: {sorted(missing)}")
        for mesh in meshes:
            mesh.hide_render = mesh.name not in names
        meshes = [o for o in meshes if o.name in names]
    if not meshes:
        raise SystemExit("Nothing to show")
    return meshes


def add_wire_overlay(meshes, span):
    """Draw each mesh's own edges as thin dark tubes over the clay."""
    ink = flat_material("review_wire", (0.01, 0.02, 0.05), True)
    for source in meshes:
        overlay = source.copy()
        overlay.data = source.data.copy()
        overlay.data.materials.clear()
        overlay.data.materials.append(ink)
        bpy.context.scene.collection.objects.link(overlay)
        wire = overlay.modifiers.new("ReviewWire", "WIREFRAME")
        wire.thickness = span * 0.0011
        wire.offset = 1


def set_up_world(scene, background, strength):
    world = bpy.data.worlds.new("review_world")
    world.use_nodes = True
    shade = world.node_tree.nodes["Background"]
    shade.inputs[0].default_value = (*background, 1)
    shade.inputs[1].default_value = strength
    scene.world = world


def add_lights(camera, span):
    """Key, fill and rim travel with the camera so every view is lit alike."""
    for name, offset, energy, size in (("key", (-0.9, 0.9, 0.2), 34, 0.7),
                                       ("fill", (1.3, 0.1, 0.0), 8, 1.6),
                                       ("rim", (0.9, 0.9, -3.4), 48, 0.6)):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = energy * span * span
        data.size = size * span
        light = bpy.data.objects.new(name, data)
        bpy.context.scene.collection.objects.link(light)
        light.parent = camera
        light.location = Vector(offset) * span
        aim = Vector((0, 0, -camera.data["distance"])) - light.location
        light.rotation_euler = aim.to_track_quat("-Z", "Y").to_euler()


def add_camera(scene, span):
    data = bpy.data.cameras.new("review_camera")
    data.lens = 85
    data.sensor_fit = "VERTICAL"
    data.sensor_height = 24
    data["distance"] = span * data.lens / 24
    data.clip_start = 0.01
    camera = bpy.data.objects.new("review_camera", data)
    scene.collection.objects.link(camera)
    scene.camera = camera
    return camera


def aim_camera(camera, center, azimuth, elevation):
    around, up = math.radians(azimuth), math.radians(elevation)
    direction = Vector((math.sin(around) * math.cos(up), -math.cos(around) * math.cos(up), math.sin(up)))
    camera.location = center + direction * camera.data["distance"]
    camera.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()


def render_view(scene, path):
    scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(path)
    pixels = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(pixels)
    width, height = image.size
    bpy.data.images.remove(image)
    os.remove(path)
    return pixels.reshape(height, width, 4)


def save_grid(tiles, path):
    """Three tiles to a row, first view at the top left. Pixel rows run bottom up."""
    rows = [np.concatenate(tiles[i:i + 3], axis=1) for i in range(0, len(tiles), 3)]
    grid = np.concatenate(rows[::-1], axis=0)
    image = bpy.data.images.new("sheet", grid.shape[1], grid.shape[0])
    image.pixels.foreach_set(grid.ravel())
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()


def main():
    options = parse_arguments()
    with open(options.sheet, encoding="utf-8") as handle:
        sheet = json.load(handle)
    os.makedirs(os.path.dirname(options.out), exist_ok=True)
    scene = bpy.context.scene
    if options.frame is not None:
        scene.frame_set(options.frame)
    for thing in scene.objects:
        if thing.type == "LIGHT":
            thing.hide_render = True
    meshes = visible_meshes(options.objects)
    views, center, span = framing(options, sheet)

    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = scene.render.resolution_y = options.res
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "Standard" if options.mode == "silhouette" else "AgX"
    scene.eevee.taa_render_samples = 64
    camera = add_camera(scene, span)
    if options.mode == "silhouette":
        set_up_world(scene, (1, 1, 1), 1)
        bpy.context.view_layer.material_override = flat_material("review_black", (0, 0, 0), True)
    else:
        set_up_world(scene, (0.055, 0.075, 0.09), 1.2)
        add_lights(camera, span)
    if options.mode == "wire":
        clay = flat_material("review_clay", (0.62, 0.60, 0.56), False)
        for mesh in meshes:
            mesh.data = mesh.data.copy()
            mesh.data.materials.clear()
            mesh.data.materials.append(clay)
        add_wire_overlay(meshes, span)
    elif options.mode == "clay":
        bpy.context.view_layer.material_override = flat_material("review_clay", (0.50, 0.42, 0.36), False)

    tiles = []
    for name, (azimuth, elevation) in views.items():
        aim_camera(camera, center, azimuth, elevation)
        tiles.append(render_view(scene, f"{options.out}.{name}.png"))
    save_grid(tiles, options.out)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    triangles = 0
    for mesh in meshes:
        evaluated = mesh.evaluated_get(depsgraph).to_mesh()
        evaluated.calc_loop_triangles()
        triangles += len(evaluated.loop_triangles)
    print(json.dumps({"ok": True, "out": options.out, "views": list(views), "triangles": triangles}))


main()
