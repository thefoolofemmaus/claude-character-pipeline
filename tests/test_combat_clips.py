"""Do the tools judge one-shot clips fairly? A stand-in lunges, strikes and steps back into guard, built here.
For every check one clip should pass and one should fail.

blender -b --factory-startup --python-exit-code 1 -P tests/test_combat_clips.py
"""
import json
import math
import os
import sys
import tempfile

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402
import clip_check  # noqa: E402
import clip_poses  # noqa: E402
import clip_times  # noqa: E402
import contact_sheet  # noqa: E402
import film_clip  # noqa: E402

FPS, LAST, LUNGE = 30, 31, 0.6
PHASES = {"windup": 8, "hit_start": 10, "hit_end": 13, "recovery": 24}
BONES = {"root": ((0, 0, 0), (0, 0, .1), None), "hips": ((0, 0, 1), (0, 0, 1.4), "root"),
         "foot_l": ((.1, 0, .1), (.1, 0, .2), "root"), "foot_r": ((-.1, 0, .1), (-.1, 0, .2), "root"),
         "hand_r": ((-.3, 0, 1.4), (-.3, 0, 2.0), "hips")}       # all upright: local X = X, Y = up, Z = -Y
folder = tempfile.mkdtemp()
failures = []


def check(label, passed):
    print("ok  " if passed else "FAIL", label)
    if not passed:
        failures.append(label)


def refused(label, words, action):
    try:
        action()
        check(f"{label} is refused", False)
    except SystemExit as stop:
        check(f"{label} is refused: {str(stop)[:120]}", words in str(stop))


# --- the stand-in -------------------------------------------------------------------
def add_box(name, center, size, bone, armature):
    points = [tuple(c + s * d for c, s, d in zip(center, size, (x, y, z))) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    thing = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(thing)
    thing.vertex_groups.new(name=bone).add(range(8), 1.0, "REPLACE")
    thing.modifiers.new("Armature", "ARMATURE").object = armature
    thing.parent = armature


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    data = bpy.data.armatures.new("Armature")
    armature = bpy.data.objects.new("Armature", data)
    bpy.context.scene.collection.objects.link(armature)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    for name, (head, tail, parent) in BONES.items():
        bone = data.edit_bones.new(name)
        bone.head, bone.tail, bone.parent = head, tail, data.edit_bones.get(parent) if parent else None
    bpy.ops.object.mode_set(mode="OBJECT")
    add_box("BootLeft", (.1, 0, .05), (.04, .12, .05), "foot_l", armature)
    add_box("BootRight", (-.1, 0, .05), (.04, .12, .05), "foot_r", armature)
    add_box("Body", (0, 0, 1.2), (.15, .1, .25), "hips", armature)
    add_box("Arm", (-.3, 0, 1.7), (.04, .04, .3), "hand_r", armature)
    return armature


def ease(frame, start, end):
    part = min(1, max(0, (frame - start) / (end - start)))
    return part * part * (3 - 2 * part)


def step_forward(frame, start, end):
    """A quick step that skims the floor as it leaves and lands: (forward, up)."""
    heights = {start + 1: .003, end - 1: .003}
    return LUNGE * min(1, max(0, (frame - start) / (end - start))), heights.get(frame, .06 if start < frame < end else 0)


def swing(frame):
    """Arm angle: drawn back, thrown forward in five frames, brought home."""
    return math.radians(-60 * ease(frame, 1, 8) + 140 * ease(frame, 8, 13) - 80 * ease(frame, 13, LAST))


def key_clip(armature, name, pose, last=LAST):
    """pose(frame) gives root and foot places in the world as (forward, up), and the arm's angle."""
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    armature.animation_data_create().action = action
    for frame in range(1, last + 1):
        now = pose(frame)
        root = now["root"]
        for bone, (forward, up) in (("root", root), ("foot_l", now["left"]), ("foot_r", now["right"])):
            armature.pose.bones[bone].location = (0, up, forward - (root[0] if bone != "root" else 0))
        hand = armature.pose.bones["hand_r"]
        hand.rotation_mode, hand.rotation_euler = "XYZ", (now["arm"], now.get("twist", 0), 0)
        for bone in armature.pose.bones:
            bone.rotation_mode = "XYZ"
            bone.keyframe_insert("location", frame=frame)
            bone.keyframe_insert("rotation_euler", frame=frame)


def attack(frame, **changes):
    """A sound lunge. changes replace parts of it: name=function(frame, usual value)."""
    now = {"root": (LUNGE * ease(frame, 7, 14), 0), "left": step_forward(frame, 8, 13),
           "right": step_forward(frame, 20, 26), "arm": swing(frame)}
    for part, change in changes.items():
        now[part] = change(frame, now.get(part, 0))
    return now


def sheet_for(**clip):
    usual = {"kind": "one_shot", "motion": "root", "phases": PHASES, "weapon_bone": "hand_r", "start_pose": "Guard", "end_pose": "Guard"}
    return {"folder": folder, "height_m": 2.0, "checks": {"soles": ["BootLeft", "BootRight"]},
            "clips": {"Slash": {key: value for key, value in {**usual, **clip}.items() if value is not None}}}


def still(frame, arm=0.0):
    return {"root": (0, 0), "left": (0, 0), "right": (0, 0), "arm": arm}


def make_attack(**changes):
    armature = build()
    key_clip(armature, "Guard", still, 10)
    key_clip(armature, "Slash", lambda frame: attack(frame, **changes))
    return armature


def notes(sheet, **changes):
    make_attack(**changes)
    return " | ".join(clip_check.beyond_limits(clip_check.measure(clip_check.Subject(sheet), sheet, "Slash")))


def flagged(label, words, sheet=None, **changes):
    found = notes(sheet or sheet_for(), **changes)
    check(f"{label}: {found[:150]}", words in found)


# --- clip_check -----------------------------------------------------------------------
good = notes(sheet_for())
check("a good lunge attack raises nothing: " + repr(good), not good)
as_loop = notes(sheet_for(kind="loop", loops=False, motion=None, phases=None))
check("the same clip judged as before is flagged for feet and joint", "slides" in as_loop and "hand_r changes speed" in as_loop)
plain = notes(sheet_for(phases=None, weapon_bone=None, start_pose=None, end_pose=None))
check("without phases no joint may be sudden: " + plain, "hand_r changes speed" in plain and "slides" not in plain)

flagged("feet: a planted foot that jumps", "right foot slides", right=lambda f, usual: (usual[0] + (.05 if 5 <= f < 20 else 0), usual[1]))
flagged("feet: a planted foot that creeps 2 mm a frame", "right foot creeps", right=lambda f, usual: (usual[0] + .002 * min(f, 18), usual[1]))
make_attack()
unmoved = sheet_for()
key_clip(bpy.data.objects["Armature"], "Dragged", lambda f: {**attack(f), "left": (LUNGE * ease(f, 7, 14), 0), "right": (LUNGE * ease(f, 7, 14), 0)})
unmoved["clips"]["Dragged"] = unmoved["clips"]["Slash"]
dragged = " | ".join(clip_check.beyond_limits(clip_check.measure(clip_check.Subject(unmoved), unmoved, "Dragged")))
check("feet: root motion that drags still feet along: " + dragged[:90], "left foot slides" in dragged and "right foot slides" in dragged)
flagged("feet: a foot in the floor", "left foot sinks", left=lambda f, usual: (usual[0], usual[1] - (.02 if 14 <= f <= 18 else 0)))
flagged("joints: a snap during recovery", "hand_r changes speed", arm=lambda f, usual: usual + (.5 if f == 26 else 0))
flagged("joints: a flip too sudden even for a strike", "too much even for a strike", twist=lambda f, usual: 2.6 if f == 12 else 0)
flagged("poses: a start far from the named clip", "start pose: hand_r", arm=lambda f, usual: usual + .5 * (1 - ease(f, 1, 8)))
flagged("poses: an end far from the named clip", "end pose: hand_r", arm=lambda f, usual: usual + .5 * ease(f, 16, LAST))
flagged("poses: feet that end in the wrong place", "end pose: foot_r", right=lambda f, usual: (usual[0] * .8, usual[1]))
flagged("weapon: hit frames where the hand is slow", "only", sheet_for(phases={"windup": 8, "hit_start": 28, "hit_end": 30, "recovery": 31}))
flagged("phases: out of order", "out of order", sheet_for(phases={**PHASES, "hit_end": 9}))
flagged("phases: past the end of the clip", "recovery outside", sheet_for(phases={**PHASES, "recovery": 40}))
refused("phases: a missing one", "phases needs exactly", lambda: notes(sheet_for(phases={"windup": 8})))
refused("a one-shot that loops", "cannot have loops", lambda: notes(sheet_for(loops=True)))
refused("a pose from a clip that is not there", "No clip 'Gaurd'", lambda: notes(sheet_for(start_pose="Gaurd")))
make_attack()
watched = sheet_for()
check("weapon: one that no pair watches is named", clip_check.unwatched_weapons(watched) == ["Arm"])
watched["checks"]["keep_apart"] = ["Arm:Body"]
check("weapon: one that is in a pair is not", clip_check.unwatched_weapons(watched) == [])
check("weapon: nothing is asked of a sheet without one", clip_check.unwatched_weapons(sheet_for(weapon_bone=None)) == [])
refused("a weapon_bone that is not there", "not a bone", lambda: notes(sheet_for(weapon_bone="hand_x")))

# --- walks with root motion, and older sheets -------------------------------------------
def stride(frame, close=True):
    """One foot stands while the other travels; both are down as they change over."""
    at = (frame - 1) / 20
    return {"root": (at, 0), "left": (min(1, 2 * at), .05 if 1 < frame < 11 else 0),
            "right": (max(0, 2 * at - 1), .05 if 11 < frame < 21 else 0), "arm": 0 if close else .3 * at}


walk = {"folder": folder, "height_m": 2.0, "checks": {"soles": ["BootLeft", "BootRight"]}, "clips": {"Go": {"motion": "root"}, "Open": {"motion": "root"}}}
armature = build()
key_clip(armature, "Go", stride, 21)
key_clip(armature, "Open", lambda f: stride(f, close=False), 21)
gaps = [clip_check.measure(clip_check.Subject(walk), walk, name)["loop_gap"] for name in ("Go", "Open")]
check(f"root motion loop: its travel is not a gap ({gaps[0]:.2f} mm), an open pose is ({gaps[1]:.0f} mm)", gaps[0] < 0.1 and gaps[1] > 50)
old = {"clips": {"Walk": {"loops": True, "ground_speed_m_s": 1.2, "contact": {}}, "Wave": {"loops": False}, "Idle": {}}, "height_m": 2.0}
read = {name: character_sheet.clip_settings(old, name) for name in old["clips"]}
check("older sheets read as before", [clip["loops"] for clip in read.values()] == [True, False, True]
      and all(clip["kind"] == "loop" and clip["motion"] == "in_place" for clip in read.values())
      and abs(character_sheet.travel_per_frame(old, "Walk", 30) - 0.04) < 1e-9)

# --- film -----------------------------------------------------------------------------
def on_screen(camera, places):
    from bpy_extras.object_utils import world_to_camera_view
    seen = [world_to_camera_view(bpy.context.scene, camera, Vector(place)) for place in places]
    return all(0 < spot.x < 1 and 0 < spot.y < 1 and spot.z > 0 for spot in seen)


def corners(box):
    return [(x.x, y.y, z.z) for x in box for y in box for z in box]


armature = make_attack()
box = clip_poses.bounds(armature, bpy.data.actions["Slash"])
floor, camera = film_clip.stage(sheet_for(), "Slash", 2, 40)
film_clip.set_output(os.path.join(folder, "film.mp4"), True)
bpy.context.view_layer.update()
check("film: the whole lunge is in the picture", on_screen(camera, corners(box)))
usual = film_clip.set_camera(40, 1.0)
bpy.context.view_layer.update()
check("film: a camera set too close would show it", not on_screen(usual, corners(box)))
check("film: a one-shot plays through and pauses", bpy.context.scene.frame_end == 2 * (LAST + film_clip.PAUSE))
places = []
for frame in (1, LAST, LAST + film_clip.PAUSE, LAST + film_clip.PAUSE + 1):
    bpy.context.scene.frame_set(frame)
    places.append(round(-(armature.matrix_world @ armature.pose.bones["root"].head).y, 3))
check(f"film: it lunges, holds, and starts again {places}", places == [0, LUNGE, LUNGE, 0])
check("film: the floor stays still under root motion", floor.location.length == 0)

armature = build()
key_clip(armature, "Go", stride, 21)
floor, camera = film_clip.stage(walk, "Go", 3, 40)
across, ahead = [], []
for frame in range(1, bpy.context.scene.frame_end + 1):
    bpy.context.scene.frame_set(frame)
    root = armature.matrix_world @ armature.pose.bones["root"].head
    across.append(root.y - floor.location.y)
    ahead.append(root.y - camera.location.y)
steps = np.diff(across)
check(f"film: root motion walks on over the floor through every pass ({steps.min():.3f} to {steps.max():.3f} m a frame)",
      np.allclose(steps, -.05, atol=1e-3) and len(across) == 60)
check("film: the camera keeps up", np.ptp(ahead) < 1e-3)

# --- contact sheet ----------------------------------------------------------------------
def count(grid, color):
    return [int((np.abs(row[..., :3] - color).max(-1) < .02).sum()) for row in np.split(grid, 2)]


make_attack()
picture = contact_sheet.make(sheet_for(), "Slash", os.path.join(folder, "slash.png"), 200)
check(f"contact sheet: two rows of four, saved {picture.shape}", picture.shape == (400, 800, 4) and os.path.getsize(os.path.join(folder, "slash.png")) > 5000)
# This arm swings straight ahead, so from the front its path folds onto itself and only the hit must show.
front, side = zip(*(count(picture, color) for color in (contact_sheet.YELLOW, contact_sheet.RED, contact_sheet.BLUE)))
check(f"contact sheet: every phase of the path shows from the side {side}", min(side) > 20)
check(f"contact sheet: the hit is on top where the path crosses itself {front}", front[1] > 100)
tiles = np.split(picture[200:], 4, axis=1)
check("contact sheet: the four pictures differ", all(np.abs(a - b).mean() > .002 for a, b in zip(tiles, tiles[1:])))
make_attack()
refused("contact sheet: a clip without phases", "needs good phases", lambda: contact_sheet.make(sheet_for(phases=None), "Slash", folder + "/no.png"))
refused("contact sheet: a clip without a weapon_bone", "needs a weapon_bone", lambda: contact_sheet.make(sheet_for(weapon_bone=None), "Slash", folder + "/no.png"))

# --- times for the engine ----------------------------------------------------------------
make_attack()
times_sheet, glb = sheet_for(), os.path.join(folder, "fighter.glb")
times_sheet["clips"]["Guard"] = {"loops": True}
times_sheet["clips"]["Later"] = {}
bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", export_animation_mode="ACTIONS", export_anim_slide_to_zero=True)
with open(clip_times.write(times_sheet, glb), encoding="utf-8") as handle:
    told = json.load(handle)["clips"]
check("times: named after the GLB", os.path.exists(os.path.join(folder, "fighter_clips.json")))
check(f"times: seconds from the start of the clip {told['Slash']}", told["Slash"] == {
    "length_s": 1.0, "loop": False, "motion": "root",
    "phases_s": {"windup": .2333, "hit_start": .3, "hit_end": .4, "recovery": .7667}})
check("times: a loop, and a clip not exported yet", told["Guard"] == {"length_s": .3, "loop": True, "motion": "in_place"} and "Later" not in told)
refused("times: phases out of order", "out of order", lambda: clip_times.write(sheet_for(phases={**PHASES, "hit_end": 9}), glb))
bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", export_animation_mode="ACTIONS", export_anim_slide_to_zero=False)
refused("times: a GLB whose clips start late", "slide_to_zero", lambda: clip_times.write(times_sheet, glb))
bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", export_animation_mode="ACTIONS", export_anim_slide_to_zero=True)
bpy.data.actions.remove(bpy.data.actions["Slash"])
key_clip(bpy.data.objects["Armature"], "Slash", attack, LAST + 4)
refused("times: a clip changed since the export", "Export it again", lambda: clip_times.write(sheet_for(), glb))
print("CHECKS failed:", len(failures))
sys.exit(1 if failures else 0)
