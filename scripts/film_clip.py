"""Film a clip over a checked floor that moves at the character's ground speed. Sliding feet show at once.
With root motion the floor stays still and the character crosses it. A one-shot clip is framed whole,
and holds its last pose for a moment; --loops plays it again.

blender -b animated.blend --python-exit-code 1 -P film_clip.py -- --sheet /abs/character.json \
    --clip Walk --loops 4 --view 40 --out /abs/walk.mp4

The last frame of a looping clip must repeat its first. Characters face -Y with Z up.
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
import clip_poses  # noqa: E402

TILE = 0.5
PAUSE = 10                                   # frames a one-shot clip holds its last pose


def clear_player(armature):
    data = armature.animation_data_create()
    data.action, data.use_nla = None, True
    for track in list(data.nla_tracks):
        data.nla_tracks.remove(track)
    return data


def play_once_each(armature, name, times):
    """A one-shot clip from first frame to last, a pause, and again."""
    data, action = clear_player(armature), bpy.data.actions[name]
    track, length = data.nla_tracks.new(), len(clip_poses.frames_of(action)) + PAUSE
    for number in range(times):
        track.strips.new(name, 1 + number * length, action).extrapolation = "HOLD_FORWARD"
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, length * times


def follow_travel(floor, camera, travel, loops):
    """The clip jumps back to its start on every pass. Move the floor and camera back with it, so the
    character seems to walk on, and let the camera keep up in between."""
    scene, start = bpy.context.scene, camera.location.copy()
    length = scene.frame_end // loops
    for frame in range(1, scene.frame_end + 1):
        passes, step = divmod(frame - 1, length)
        floor.location, camera.location = -travel * passes, start + travel * step / length
        floor.keyframe_insert("location", frame=frame)
        camera.keyframe_insert("location", frame=frame)


def loop_clip(armature, name, loops):
    """Play the clip end to end; its last frame is its first, so each pass starts on it."""
    data, action = clear_player(armature), bpy.data.actions[name]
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
    if speed:
        mover = floor.driver_add("location", 1).driver
        mover.expression = f"(frame - 1) * {speed}"
    return floor


def light(name, place, energy, size, height):
    data = bpy.data.lights.new(name, "AREA")
    data.energy, data.size = energy * height ** 2, size * height
    lamp = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(lamp)
    lamp.location = Vector(place) * height
    lamp.rotation_euler = (Vector((0, 0, height * 0.55)) - lamp.location).to_track_quat("-Z", "Y").to_euler()


def set_camera(view, height, box=None):
    """box, two corners, frames a whole clip. Without it the character stands in the middle."""
    data = bpy.data.cameras.new("Film")
    data.lens = 88
    camera = bpy.data.objects.new("Film", data)
    bpy.context.scene.collection.objects.link(camera)
    around = math.radians(view)
    away = Vector((math.sin(around), -math.cos(around), 0.10)).normalized()
    camera.location = Vector((0, 0, height * 0.51)) + away * height * 3.5
    if box:
        size = box[1] - box[0]
        distance = max(size.xy.length, size.z) * 1.1 * data.lens / data.sensor_width + size.length / 2     # near side fits too
        camera.location = (box[0] + box[1]) / 2 + away * distance
        data.clip_end = 1000
    camera.rotation_euler = (-away).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = camera
    return camera


def set_output(path, square=False):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 12
    scene.render.resolution_x, scene.render.resolution_y = 720 if square else 480, 720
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
    sheet = character_sheet.load(options.sheet)
    stage(sheet, options.clip, options.loops, options.view)
    set_output(options.out, character_sheet.clip_settings(sheet, options.clip)["kind"] == "one_shot")
    bpy.ops.render.render(animation=True)


def stage(sheet, name, loops, view):
    """Everything but the rendering. Returns the floor and the camera."""
    scene, height, clip = bpy.context.scene, sheet["height_m"], character_sheet.clip_settings(sheet, name)
    armature, action = bpy.data.objects[character_sheet.check_settings(sheet)["armature"]], clip_poses.find(name)
    one_shot, box, path = clip["kind"] == "one_shot", None, None
    if one_shot:
        box = clip_poses.bounds(armature, action)
    elif clip["motion"] == "root":
        path = clip_poses.path_of(armature, action, clip_poses.root_bone(armature))
    (play_once_each if one_shot else loop_clip)(armature, name, loops)
    floor = lay_floor(character_sheet.travel_per_frame(sheet, name, scene.render.fps / scene.render.fps_base))
    light("Key", (1.2, -1.65, 1.87), 45, 0.9, height)
    light("Fill", (-1.65, -1.1, 1.0), 12, 1.4, height)
    light("Rim", (-0.55, 1.76, 1.65), 45, 0.66, height)
    camera = set_camera(view, height, box)
    if path:
        travel = path[-1] - path[0]
        follow_travel(floor, camera, Vector((travel.x, travel.y, 0)), loops)
    return floor, camera


if __name__ == "__main__":
    main()
