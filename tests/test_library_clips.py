"""Does library_clips carry a pack's clips over faithfully? Uses small skeletons built here.

blender -b --factory-startup --python-exit-code 1 -P tests/test_library_clips.py
"""
import json
import math
import os
import sys
import tempfile

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402
import clip_check  # noqa: E402
import library_clips  # noqa: E402

FPS, FRAMES = 30, 20
PARTS = ("root", "hips", "spine", "neck", "head", "shoulder", "upperarm", "forearm", "hand", "thigh", "shin", "foot", "toe")
UE = dict(zip(PARTS, ("root", "pelvis", "spine_01", "neck_01", "head", "clavicle", "upperarm", "lowerarm", "hand",
                      "thigh", "calf", "foot", "ball")))
BLENDER = dict(zip(PARTS, ("root", "hips", "spine", "neck", "head", "shoulder", "upper_arm", "forearm", "hand",
                           "thigh", "shin", "foot", "toe")))
LIMBS = [("upperarm", "forearm"), ("forearm", "hand"), ("thigh", "shin"), ("shin", "foot")]
folder = tempfile.mkdtemp()
failures = []


def check(label, passed):
    print("ok  " if passed else "FAIL", label)
    if not passed:
        failures.append(label)


def bone_name(names, part, side):
    if not side:
        return names[part]
    return f"{names[part]}_{side.lower()}" if names is UE else f"{names[part]}.{side}"


# --- skeletons ---------------------------------------------------------------------
def build(name, names, arms=0, splay=0, tall=1.0, raised=0.0, faces=0, pelvis=0.96, without=()):
    """A standing person. arms: degrees below level. splay: degrees the legs stand apart.
    raised: height of the soles above Z = 0. faces: degrees turned from -Y. pelvis: height of the hip bone."""
    data = bpy.data.armatures.new(name)
    rig = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")

    def add(part, side, head, tail, parent):
        if part in without:
            return
        bone = data.edit_bones.new(bone_name(names, part, side))
        bone.head, bone.tail = head, tail
        bone.parent = data.edit_bones.get(bone_name(names, *parent)) if parent else None
    leg = 0.42 / math.cos(math.radians(splay))
    add("root", "", (0, 0, 0), (0, 0.2, 0), None)
    add("hips", "", (0, 0, pelvis), (0, 0, pelvis + 0.14), ("root", ""))
    add("spine", "", (0, 0, 1.1), (0, 0, 1.4), ("hips", ""))
    add("neck", "", (0, 0, 1.45), (0, 0, 1.55), ("spine", ""))
    add("head", "", (0, 0, 1.55), (0, 0, 1.75), ("neck", ""))
    for side, sign in (("L", 1), ("R", -1)):
        out = Vector((sign * math.cos(math.radians(arms)), 0, -math.sin(math.radians(arms))))
        down = Vector((sign * math.sin(math.radians(splay)), 0, -math.cos(math.radians(splay))))
        arm, hip = Vector((sign * 0.18, 0, 1.4)), Vector((sign * 0.1, 0, 0.94))
        add("shoulder", side, (sign * 0.03, 0, 1.4), arm, ("spine", ""))
        add("upperarm", side, arm, arm + out * 0.28, ("shoulder", side))
        add("forearm", side, arm + out * 0.28, arm + out * 0.54, ("upperarm", side))
        add("hand", side, arm + out * 0.54, arm + out * 0.64, ("forearm", side))
        ankle = hip + down * leg * 2
        ball = ankle + Vector((0, -0.14, -0.07))
        add("thigh", side, hip, hip + down * leg, ("hips", ""))
        add("shin", side, hip + down * leg, ankle, ("thigh", side))
        add("foot", side, ankle, ball, ("shin", side))
        add("toe", side, ball, ball + Vector((0, -0.05, 0)), ("foot", side))
    bpy.ops.object.mode_set(mode="OBJECT")
    data.transform(Matrix.Translation((0, 0, raised)) @ Matrix.Rotation(math.radians(faces), 4, "Z") @ Matrix.Scale(tall, 4))
    add_skin(rig)
    return rig


def add_skin(rig):
    """glTF only keeps a skeleton that carries a mesh."""
    mesh = bpy.data.meshes.new(rig.name + " skin")
    points = [bone.head_local + Vector(offset) for bone in rig.data.bones for offset in ((0, 0, 0), (.02, 0, 0), (0, .02, 0))]
    mesh.from_pydata(points, [], [(i, i + 1, i + 2) for i in range(0, len(points), 3)])
    skin = bpy.data.objects.new(rig.name + " skin", mesh)
    bpy.context.scene.collection.objects.link(skin)
    for index, bone in enumerate(rig.data.bones):
        skin.vertex_groups.new(name=bone.name).add([index * 3, index * 3 + 1, index * 3 + 2], 1.0, "REPLACE")
    skin.modifiers.new("Armature", "ARMATURE").object = rig
    skin.parent = rig


def turn_bone(rig, name, axis, degrees):
    """Turn a bone from rest around an axis of the rig, before its parents move it."""
    bone = rig.pose.bones[name]
    own = bone.bone.matrix_local.to_3x3()
    bone.rotation_mode = "QUATERNION"
    bone.rotation_quaternion = (own.inverted() @ Matrix.Rotation(math.radians(degrees), 3, axis) @ own).to_quaternion()


def shift_bone(rig, name, move):
    rig.pose.bones[name].location = rig.data.bones[name].matrix_local.to_3x3().inverted() @ Vector(move)


# --- clips on the library --------------------------------------------------------------
def animate(rig, names, name, pose, frames=FRAMES):
    action = bpy.data.actions.new(name)
    action.use_fake_user = True
    rig.animation_data_create().action = action
    for frame in range(frames + 1):
        for bone in rig.pose.bones:
            bone.matrix_basis = Matrix()
        pose(rig, names, frame / FRAMES)
        for bone in rig.pose.bones:
            for path in ("location", "rotation_quaternion"):
                bone.keyframe_insert(path, frame=frame)


def walk(rig, names, at, travel=0.0, carrier="hips"):
    """Left and right differ, so a swap shows."""
    wave = math.sin(2 * math.pi * at)
    turn_bone(rig, bone_name(names, "thigh", "L"), "X", -25 * wave)
    turn_bone(rig, bone_name(names, "thigh", "R"), "X", 15 * wave)
    turn_bone(rig, bone_name(names, "shin", "R"), "X", 20 + 10 * wave)
    turn_bone(rig, bone_name(names, "upperarm", "L"), "X", 20 * wave)
    turn_bone(rig, bone_name(names, "upperarm", "R"), "Y", 30 + 10 * wave)
    turn_bone(rig, bone_name(names, "forearm", "R"), "Z", 40 + 20 * wave)
    shift_bone(rig, bone_name(names, "hips", ""), (0.02 * wave, 0, -0.03 * wave ** 2))
    if travel:
        before = Vector((0.02 * wave, 0, -0.03 * wave ** 2)) if carrier == "hips" else Vector()
        shift_bone(rig, bone_name(names, carrier, ""), before + Vector((0, -travel * at, 0)))


def crouch(rig, names, at):
    """Knees bend by the same angle above and below, so the ankles stay exactly where they are."""
    bend = 50 * math.sin(math.pi * at)
    tall = rig.data.bones[bone_name(names, "head", "")].head_local.z - rig.data.bones[bone_name(names, "hips", "")].head_local.z
    drop = 0.84 * tall / 0.59 * (1 - math.cos(math.radians(bend)))
    shift_bone(rig, bone_name(names, "hips", ""), (0, 0, -drop))
    for side in "LR":
        turn_bone(rig, bone_name(names, "thigh", side), "X", -bend)
        turn_bone(rig, bone_name(names, "shin", side), "X", 2 * bend)
        turn_bone(rig, bone_name(names, "foot", side), "X", -bend)


def bow(rig, names, at):
    turn_bone(rig, bone_name(names, "hips", ""), "X", 70 * math.sin(math.pi * at))


# --- running the tool --------------------------------------------------------------------
def place(rig, names, part, side=""):
    return rig.matrix_world @ rig.pose.bones[bone_name(names, part, side)].head


def film(rig, names, frames):
    """Joint positions per frame, by body part."""
    seen = []
    for frame in frames:
        bpy.context.scene.frame_set(frame)
        seen.append({(part, side): place(rig, names, part, side) for part in PARTS
                     for side in (("",) if part in PARTS[:5] else "LR") if bone_name(names, part, side) in rig.pose.bones})
    return seen


def make_library(clips, **shape):
    """Export a pack. clips: {name: (pose, frames)}. Returns its path and each clip on film."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    rig, films = build("Armature", UE, **shape), {}
    for name, (pose, frames) in clips.items():
        animate(rig, UE, name, pose, frames)
        films[name] = film(rig, UE, range(frames + 1))
    path = os.path.join(folder, "pack.glb")
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_animation_mode="ACTIONS")
    return path, films


def make_character(names=BLENDER, **shape):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    rig = build("Armature", names, **shape)
    wave = bpy.data.actions.new("Wave")                  # built by hand, with Euler keys
    wave.use_fake_user = True
    rig.animation_data_create().action = wave
    bone = rig.pose.bones[bone_name(names, "upperarm", "L")]
    bone.rotation_mode = "XYZ"
    for frame, turn in ((1, 0), (10, 1), (20, 0)):
        bone.rotation_euler = (turn, 0, 0)
        bone.keyframe_insert("rotation_euler", frame=frame)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(folder, "character.blend"))


def write_json(name, value):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle)
    return path


def bring(library, wishes, sheet=None, out="animated.blend"):
    """Run the tool on the open character, then open what it saved."""
    path = os.path.join(folder, out)
    if out == "animated.blend" and os.path.exists(path):
        os.remove(path)
    sheet_path = write_json("character.json", sheet or {"height_m": 1.75, "checks": {"armature": "Armature"}, "clips": {}})
    library_clips.run(sheet_path, library, write_json("clips.json", wishes), "Test pack", "CC0 1.0", path)
    bpy.ops.wm.open_mainfile(filepath=path)
    return bpy.data.objects["Armature"], character_sheet.load(sheet_path)


def wish(library="Pack_Walk", name="Walk", motion="in_place", loops=True):
    return {"library": library, "name": name, "motion": motion, "loops": loops}


def played(rig, name, frames=FRAMES, names=BLENDER):
    clip_check.show(rig, bpy.data.actions[name])
    return film(rig, names, range(frames + 1))


def limbs_apart(ours, theirs, turned=0):
    """Largest angle between matching limbs on any frame."""
    turn = Matrix.Rotation(math.radians(turned), 3, "Z")
    return max(math.degrees((mine[end, side] - mine[start, side]).angle(turn @ (their[end, side] - their[start, side])))
               for mine, their in zip(ours, theirs) for start, end in LIMBS for side in "LR")


def refused(label, words, action):
    try:
        action()
        check(f"{label} is refused", False)
    except SystemExit as stop:
        check(f"{label} is refused: {str(stop).splitlines()[0][:110]}", words in str(stop))
    except Exception as error:
        check(f"{label} is refused, not {error!r}", False)


def section(cases):
    """A stop or crash in one group of checks must not hide the rest."""
    try:
        cases()
    except (Exception, SystemExit) as stop:
        check(f"{cases.__name__}: stopped, {stop!r}", False)


# --- the checks ---------------------------------------------------------------------------
def names_onto_names():
    library, films = make_library({"Pack_Walk": (walk, FRAMES)})
    make_character()
    rig, _ = bring(library, [wish()])
    check(f"names: UE-style clips move the matching Blender-style limbs ({limbs_apart(played(rig, 'Walk'), films['Pack_Walk']):.2f} deg)",
          limbs_apart(played(rig, "Walk"), films["Pack_Walk"]) < 0.1)
    make_character({**BLENDER, "forearm": "gizmo"})
    refused("names: a key part of ours with a strange name", "forearm.L", lambda: bring(library, [wish()]))
    make_character({**BLENDER, "hips": "gizmo"})
    refused("names: hips with a strange name", "hips", lambda: bring(library, [wish()]))
    library, films = make_library({"Pack_Walk": (walk, FRAMES)}, without=("toe",))
    make_character(without=("toe",))
    rig, _ = bring(library, [wish()])
    check("names: toes are not essential", limbs_apart(played(rig, "Walk"), films["Pack_Walk"]) < 0.1)


def rest_poses():
    library, films = make_library({"Pack_Walk": (walk, FRAMES)}, arms=0)
    make_character(arms=50, splay=6)
    rig, _ = bring(library, [wish()])
    apart = limbs_apart(played(rig, "Walk"), films["Pack_Walk"])
    check(f"rest: a T-pose clip lands on an A-pose character ({apart:.2f} deg)", apart < 0.1)
    bpy.context.scene.frame_set(0)                       # the library stands at rest here, soles flat
    foot = rig.pose.bones["foot.L"]
    tilt = math.degrees(foot.matrix.to_quaternion().rotation_difference(foot.bone.matrix_local.to_quaternion()).angle)
    check(f"rest: soles stay flat though the legs stood wider ({tilt:.2f} deg)", min(tilt, 360 - tilt) < 0.1)
    library, films = make_library({"Pack_Walk": (walk, FRAMES)}, faces=90)
    make_character()
    rig, _ = bring(library, [wish()])
    apart = limbs_apart(played(rig, "Walk"), films["Pack_Walk"], turned=-90)
    check(f"rest: a library that faces another way is turned to ours ({apart:.2f} deg)", apart < 0.1)
    library, _ = make_library({"Pack_Walk": (walk, FRAMES)}, arms=-60)
    make_character(arms=60)
    refused("rest: arms up against arms down", "upperarm", lambda: bring(library, [wish()]))


def heights():
    library, _ = make_library({"Pack_Crouch": (crouch, FRAMES)}, tall=1.5, raised=0.4)
    make_character()
    rig, _ = bring(library, [wish("Pack_Crouch", "Crouch", loops=False)])
    seen = played(rig, "Crouch")
    slip = max((frame["foot", side] - seen[0]["foot", side]).length for frame in seen for side in "LR") * 1000
    drop = seen[0]["hips", ""].z - seen[FRAMES // 2]["hips", ""].z
    check(f"height: feet stay put under a taller library's crouch ({slip:.1f} mm)", slip < 1)
    check(f"height: the hips drop as far as our legs allow ({drop:.3f} m)", abs(drop - 0.84 * (1 - math.cos(math.radians(50)))) < 0.002)
    library, films = make_library({"Pack_Bow": (bow, FRAMES)}, pelvis=1.16)
    make_character()
    rig, _ = bring(library, [wish("Pack_Bow", "Bow", loops=False)])
    off = max((mine["foot", side] - their["foot", side]).length * 1000
              for mine, their in zip(played(rig, "Bow"), films["Pack_Bow"]) for side in "LR")
    check(f"height: a hip bone set higher does not swing the legs away ({off:.1f} mm)", off < 1)


def travel():
    for carrier in ("hips", "root"):
        def pose(rig, names, at, carrier=carrier):
            walk(rig, names, at, travel=0.9, carrier=carrier)
        library, films = make_library({"Pack_Walk": (pose, FRAMES)})
        make_character()
        rig, sheet = bring(library, [wish("Pack_Walk", "Go", "root"), wish()])
        seen, theirs = played(rig, "Go"), films["Pack_Walk"]
        moved = seen[-1]["root", ""] - seen[0]["root", ""]
        check(f"root motion, library's {carrier} travels: our root covers the ground ({-moved.y:.3f} m)",
              abs(moved.y + 0.9) < 0.002 and abs(moved.z) < 1e-4)
        sway = max((frame["hips", ""] - frame["root", ""] - seen[0]["hips", ""] + seen[0]["root", ""]).xy.length for frame in seen)
        check(f"root motion, library's {carrier} travels: none is left on the hips", sway < 1e-3)
        check(f"root motion, library's {carrier} travels: the body goes where the library went",
              max((mine["hips", ""] - their["hips", ""]).length for mine, their in zip(seen, theirs)) < 0.002)
        seen = played(rig, "Walk")
        check(f"in place, library's {carrier} travels: root still, hips back where they began",
              max(frame["root", ""].length for frame in seen) < 1e-5 and (seen[-1]["hips", ""] - seen[0]["hips", ""]).length < 1e-4)
        check("in place: sway and bob are kept", abs(seen[5]["hips", ""].x - 0.02) < 1e-3 and abs(seen[5]["hips", ""].z - 0.93) < 1e-3)
        check("in place: the speed it was made for goes in the sheet",
              abs(sheet["clips"]["Walk"]["ground_speed_m_s"] - 0.9 * FPS / FRAMES) < 0.01
              and sheet["clips"]["Go"]["ground_speed_m_s"] == 0)


def shared_names():
    library, films = make_library({"Walk": (walk, FRAMES), "Wave": (crouch, FRAMES)}, arms=0)
    make_character(arms=50)
    rig, sheet = bring(library, [wish("Walk", "Walk"), wish("Wave", "Crouch", loops=False)])
    check(f"name clash: only our clips are in the file {sorted(bpy.data.actions.keys())}",
          sorted(bpy.data.actions.keys()) == ["Crouch", "Walk", "Wave"])
    check("name clash: 'Walk' is the retargeted one", limbs_apart(played(rig, "Walk"), films["Walk"]) < 0.1)
    check("name clash: the library's skeleton and meshes are gone",
          len(bpy.data.armatures) == 1 and sorted(bpy.data.objects.keys()) == ["Armature", "Armature skin"])
    found = clip_check.measure(clip_check.Subject(sheet), sheet, "Walk")
    check("name clash: clip_check finds the clip by its plain name, and it closes", found["loop_gap"] < 0.01)
    clip_check.show(rig, bpy.data.actions["Wave"])
    bpy.context.scene.frame_set(10)
    bone = rig.pose.bones["upper_arm.L"]
    check("name clash: a clip built by hand still plays", abs(bone.matrix_basis.to_euler().x - 1) < 1e-4)
    make_character()
    refused("name clash: a name the character already uses", "two clips called", lambda: bring(library, [wish("Wave", "Wave")]))


def loops():
    def drifting(rig, names, at):
        walk(rig, names, at)
        turn_bone(rig, bone_name(names, "forearm", "L"), "X", 0.4 * at)
    library, _ = make_library({"Pack_Drift": (drifting, FRAMES), "Pack_Short": (walk, FRAMES - 1), "Pack_Idle": (walk, FRAMES)})
    make_character()
    rig, _ = bring(library, [wish("Pack_Drift", "Drift"), wish("Pack_Short", "Short"), wish("Pack_Idle", "Once", loops=False)])
    keys = {bone.name for bone in rig.pose.bones}
    for name in ("Drift", "Short"):
        action = bpy.data.actions[name]
        seen = []
        clip_check.show(rig, action)
        for frame in (clip_check.frames_of(action)[0], clip_check.frames_of(action)[-1]):
            bpy.context.scene.frame_set(frame)
            seen.append([bone.matrix.copy() for bone in rig.pose.bones])
        gap = max(abs(a - b) for first, last in zip(*seen) for x, y in zip(first, last) for a, b in zip(x, y))
        check(f"loop: the last frame of {name} repeats the first ({gap:.6f})", gap < 1e-5)
        check(f"loop: {name} lasts {FRAMES} frames", len(clip_check.frames_of(action)) == FRAMES + 1)
        bag = library_clips.anim_utils.action_get_channelbag_for_slot(action, action.slots[0])
        turns = {curve.data_path.split('"')[1] for curve in bag.fcurves if "rotation" in curve.data_path}
        check(f"loop: {name} keys every bone", turns == keys)


def recorded_style(library):
    make_character()
    path = os.path.join(folder, "plain.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"height_m": 1.75, "avoid": ["a", "b"]}, handle, indent=2)
    out = os.path.join(folder, "plain.blend")
    library_clips.run(path, library, write_json("clips.json", [wish()]), "Test pack", "CC0 1.0", out)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    return "same" if text.strip() == json.dumps(json.loads(text), indent=2) else "changed"


def files_and_records():
    library, _ = make_library({"Pack_Walk": (walk, FRAMES)})
    make_character()
    sheet = {"name": "Zoë", "height_m": 1.75, "checks": {"armature": "Armature"}, "approvals": {"clips": None},
             "clips": {"Walk": {"loops": True, "ground_speed_m_s": 1.2, "contact": {"left": [0.5, 0.6]}}}}
    refused("files: writing over the input", "already exists", lambda: bring(library, [wish()], sheet, out="character.blend"))
    refused("files: a clip the library lacks", "Pack_Walk", lambda: bring(library, [wish("Pack_Wlak")], sheet))
    make_character()
    original = open(os.path.join(folder, "character.blend"), "rb").read()
    unsaid = {key: value for key, value in wish().items() if key != "loops"}
    _, after = bring(library, [unsaid], sheet)
    check("files: the input is untouched", open(os.path.join(folder, "character.blend"), "rb").read() == original)
    check("record: pack, original name and license", after["clips"]["Walk"]["source"]
          == {"pack": "Test pack", "clip": "Pack_Walk", "license": "CC0 1.0"})
    check("record: the rest of the sheet is kept", after["name"] == "Zoë" and after["approvals"] == {"clips": None}
          and after["clips"]["Walk"]["contact"] == {"left": [0.5, 0.6]} and after["clips"]["Walk"]["ground_speed_m_s"] == 1.2)
    check("record: a plainly indented sheet stays that way", recorded_style(library) == "same")
    refused("a missing blender-animation skill", "git clone", lambda: library_clips.load_retarget([folder]))


for cases in (names_onto_names, rest_poses, heights, travel, shared_names, loops, files_and_records):
    section(cases)
print("CHECKS failed:", len(failures))
sys.exit(1 if failures else 0)
