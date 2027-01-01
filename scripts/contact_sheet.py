"""One picture of a one-shot clip: side and front views at windup, hit start, hit end and recovery.

blender -b animated.blend --python-exit-code 1 -P contact_sheet.py -- --sheet /abs/character.json --clip Slash --out /abs/slash.png

The weapon hand's path is drawn over every view, one dot a frame, so wide spacing is speed: grey
before the windup, yellow up to the hit, red during it, blue after. The white ring is the hand in that
picture. All views share one scale and one camera place, so root motion shows as movement across
them. The line is the floor. Characters face -Y with Z up.
"""
import argparse
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402
import clip_poses  # noqa: E402

GREY, YELLOW, RED, BLUE, WHITE = (.55, .55, .55), (1, .8, .1), (1, .1, .1), (.2, .5, 1), (1, 1, 1)


def color_at(frame, phases):
    if frame < phases["windup"]:
        return GREY
    if frame < phases["hit_start"]:
        return YELLOW
    return RED if frame <= phases["hit_end"] else BLUE


def stamp(picture, across, up, radius, color, hole=0.0):
    """A dot, or a ring if it has a hole. Rows run bottom up."""
    rows, columns = np.ogrid[:picture.shape[0], :picture.shape[1]]
    away = np.hypot(rows - up, columns - across)
    picture[(away <= radius) & (away >= hole), :3] = color


def draw_path(picture, spots, colors, here):
    for wanted in (GREY, BLUE, YELLOW, RED):             # the hit goes on top where the path crosses itself
        for step, (now, color) in enumerate(zip(spots, colors)):
            if color != wanted:
                continue
            before = spots[max(step - 1, 0)]
            for part in np.linspace(0, 1, max(2, int(np.hypot(*(now - before))))):
                stamp(picture, *(before + (now - before) * part), 1, color)
            stamp(picture, *now, 3, color)
    stamp(picture, *spots[here], 9, WHITE, hole=6)


class Studio:
    """A flat camera that sees the whole clip, from the side or the front."""

    def __init__(self, box, resolution):
        self.center, size = (box[0] + box[1]) / 2, box[1] - box[0]
        self.span, self.far, self.resolution = max(size) * 1.2, max(size) * 4, resolution
        self.center.z -= self.span * 0.04                # room for a label under the floor
        scene = bpy.context.scene
        data = bpy.data.cameras.new("contact")
        data.type, data.ortho_scale, data.clip_end = "ORTHO", self.span, self.far * 3
        self.camera = scene.camera = bpy.data.objects.new("contact", data)
        scene.collection.objects.link(self.camera)
        scene.world = bpy.data.worlds.new("contact")
        scene.world.color = (.02, .025, .03)
        scene.render.engine = "BLENDER_WORKBENCH"
        scene.display.shading.light, scene.display.shading.color_type = "STUDIO", "MATERIAL"
        scene.render.resolution_x = scene.render.resolution_y = resolution
        scene.render.resolution_percentage = 100
        scene.render.film_transparent = False
        scene.render.image_settings.file_format = "PNG"

    def aim(self, away):
        self.away, self.right = away, Vector((0, 0, 1)).cross(away)
        self.camera.location = self.center + away * self.far
        self.camera.rotation_euler = (-away).to_track_quat("-Z", "Y").to_euler()

    def spot(self, place):
        """Pixel across and up for a place in the world."""
        offset = place - self.center
        return (np.array([offset.dot(self.right), offset.z]) / self.span + 0.5) * self.resolution

    def label(self, text):
        for old in [thing for thing in bpy.data.objects if thing.name.startswith("contact label")]:
            bpy.data.objects.remove(old)
        curve = bpy.data.curves.new("contact label", "FONT")
        curve.body, curve.size = text, self.span * 0.05
        thing = bpy.data.objects.new("contact label", curve)
        bpy.context.scene.collection.objects.link(thing)
        thing.rotation_euler = self.camera.rotation_euler
        thing.location = (self.center + self.away * self.far * 0.9 - self.right * self.span * 0.48
                          + Vector((0, 0, -self.span * 0.47)))

    def shoot(self, path):
        bpy.context.scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        image = bpy.data.images.load(path)
        pixels = np.empty(len(image.pixels), dtype=np.float32)
        image.pixels.foreach_get(pixels)
        bpy.data.images.remove(image)
        os.remove(path)
        return pixels.reshape(self.resolution, self.resolution, 4)


def make(sheet, name, out, resolution=420):
    clip, action = character_sheet.clip_settings(sheet, name), clip_poses.find(name)
    armature = bpy.data.objects[character_sheet.check_settings(sheet)["armature"]]
    frames, phases, bone = clip_poses.frames_of(action), clip["phases"], clip["weapon_bone"]
    problems = character_sheet.phase_problems(clip, frames[0], frames[-1])
    if not phases or problems:
        raise SystemExit(f"Clip {name!r} needs good phases for a contact sheet. " + "; ".join(problems))
    if not bone or bone not in armature.pose.bones:
        raise SystemExit(f"Clip {name!r} needs a weapon_bone that is on {armature.name}, not {bone!r}")
    armature.animation_data_create().use_nla = False
    worn = clip_poses.worn_by(armature)
    for thing in bpy.context.scene.objects:
        thing.hide_render = thing not in worn
    path = clip_poses.path_of(armature, action, bone, "tail")
    colors = [color_at(frame, phases) for frame in frames]
    studio = Studio(clip_poses.bounds(armature, action), resolution)
    side = 1 if (armature.matrix_world @ armature.data.bones[bone].head_local).x > 0 else -1
    rows = []
    for view, away in (("side", Vector((side, 0, 0))), ("front", Vector((0, -1, 0)))):
        studio.aim(away)
        spots, row = [studio.spot(place) for place in path], []
        for phase in character_sheet.PHASES:
            bpy.context.scene.frame_set(phases[phase])
            studio.label(f"{phase.replace('_', ' ')}, {phases[phase]}, {view}")
            picture = studio.shoot(f"{out}.part.png")
            floor = int(studio.spot(Vector())[1])
            if 0 <= floor < resolution:
                picture[floor, :, :3] = GREY
            draw_path(picture, spots, colors, phases[phase] - frames[0])
            row.append(picture)
        rows.append(np.concatenate(row, axis=1))
    grid = np.concatenate(rows[::-1], axis=0)
    image = bpy.data.images.new("contact", grid.shape[1], grid.shape[0])
    image.pixels.foreach_set(grid.ravel())
    image.filepath_raw, image.file_format = out, "PNG"
    image.save()
    return grid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json")
    parser.add_argument("--clip", required=True, help="a clip with phases and a weapon_bone")
    parser.add_argument("--out", required=True, help="absolute PNG path")
    parser.add_argument("--res", type=int, default=420, help="pixels along one view")
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    make(character_sheet.load(options.sheet), options.clip, options.out, options.res)
    print("CONTACT", options.out)


if __name__ == "__main__":
    main()
