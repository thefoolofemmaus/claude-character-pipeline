"""Film a clip over a checked floor that moves at the character's ground speed. Sliding feet show at once.

blender -b animated.blend --python-exit-code 1 -P film_clip.py -- --sheet /abs/character.json \
    --clip Walk --loops 4 --view 40 --out /abs/walk.mp4

The clip's last frame must repeat its first. Characters face -Y with Z up.
"""
import argparse
import math
import os
import sys

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402

TILE = 0.5


def loop_clip(armature, name, loops):
    """Play the clip end to end; its last frame is its first, so each pass starts on it."""
    data, action = armature.animation_data, bpy.data.actions[name]
    data.action = None
    for track in list(data.nla_tracks):
        data.nla_tracks.remove(track)
    strip = data.nla_tracks.new().strips.new(name, 1, action)
    strip.repeat = loops
    length = round(action.frame_range[1] - action.frame_range[0])
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, length * loops


def lay_floor(speed):
    bpy.ops.mesh.primitive_plane_add(size=60)
    floor = bpy.context.object
    made = bpy.data.materials.new("Floor")
    made.use_nodes = True
    nodes, links = made.node_tree.nodes, made.node_tree.links
    checks, place = nodes.new("ShaderNodeTexChecker"), nodes.new("ShaderNodeTexCoord")
    checks.inputs["Scale"].default_value = 1 / TILE
    checks.inputs["Color1"].default_value, checks.inputs["Color2"].default_value = (.10, .11, .12, 1), (.15, .16, .17, 1)
    links.new(place.outputs["Object"], checks.inputs["Vector"])
    links.new(checks.outputs["Color"], nodes["Principled BSDF"].inputs["Base Color"])
    floor.data.materials.append(made)
    mover = floor.driver_add("location", 1).driver
    mover.expression = f"(frame - 1) * {speed}"


def light(name, place, energy, size, height):
    data = bpy.data.lights.new(name, "AREA")
    data.energy, data.size = energy * height ** 2, size * height
    lamp = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(lamp)
    lamp.location = Vector(place) * height
    lamp.rotation_euler = (Vector((0, 0, height * 0.55)) - lamp.location).to_track_quat("-Z", "Y").to_euler()


def set_camera(view, height):
    data = bpy.data.cameras.new("Film")
    data.lens = 88
    camera = bpy.data.objects.new("Film", data)
    bpy.context.scene.collection.objects.link(camera)
    around = math.radians(view)
    away = Vector((math.sin(around), -math.cos(around), 0.10)).normalized()
    camera.location = Vector((0, 0, height * 0.51)) + away * height * 3.5
    camera.rotation_euler = (-away).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = camera


def set_output(path):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 12
    scene.render.resolution_x, scene.render.resolution_y = 480, 720
    scene.render.image_settings.media_type = "VIDEO"
    scene.render.image_settings.file_format = "FFMPEG"
    scene.render.ffmpeg.format, scene.render.ffmpeg.codec = "MPEG4", "H264"
    scene.render.ffmpeg.constant_rate_factor = "HIGH"
    scene.render.filepath = path
    scene.world = bpy.data.worlds.new("Film")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (.10, .13, .15, 1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json")
    parser.add_argument("--clip", required=True)
    parser.add_argument("--loops", type=int, default=1)
    parser.add_argument("--view", type=float, default=40, help="degrees round from the front, toward the character's left")
    parser.add_argument("--out", required=True)
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sheet, scene = character_sheet.load(options.sheet), bpy.context.scene
    height = sheet["height_m"]
    loop_clip(bpy.data.objects[character_sheet.check_settings(sheet)["armature"]], options.clip, options.loops)
    lay_floor(character_sheet.travel_per_frame(sheet, options.clip, scene.render.fps / scene.render.fps_base))
    light("Key", (1.2, -1.65, 1.87), 45, 0.9, height)
    light("Fill", (-1.65, -1.1, 1.0), 12, 1.4, height)
    light("Rim", (-0.55, 1.76, 1.65), 45, 0.66, height)
    set_camera(options.view, height)
    set_output(options.out)
    bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
