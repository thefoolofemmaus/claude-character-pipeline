"""Does clip_check notice what it should? Uses a stand-in with two box feet, built here.

blender -b --factory-startup --python-exit-code 1 -P tests/test_clip_check.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402
import clip_check  # noqa: E402

FRAMES, FPS, SPEED = 20, 20, 1.0
STANCE = 0.6
failures = []


def check(label, passed):
    print("ok  " if passed else "FAIL", label)
    if not passed:
        failures.append(label)


def sheet_for(speed=SPEED, contact=None, game_height=1.8):
    return {"folder": "", "height_m": 1.8, "game_height_m": game_height,
            "checks": {"soles": ["Feet"], "keep_apart": ["Feet:Wall"]},
            "clips": {"Walk": {"ground_speed_m_s": speed,
                               "contact": contact or {"left": [0.0, STANCE], "right": [0.5, STANCE]}}}}


def add_box(name, centers, size, bones, armature):
    points, faces = [], []
    for center in centers:
        start = len(points)
        points += [tuple(c + s * d for c, s, d in zip(center, size, (x, y, z)))
                   for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        faces += [tuple(start + i for i in face) for face in
                  ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    thing = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(thing)
    for index, bone in enumerate(bones):
        thing.vertex_groups.new(name=bone).add(list(range(index * 8, index * 8 + 8)), 1.0, "REPLACE")
    if bones:
        thing.modifiers.new("Armature", "ARMATURE").object = armature


def build_stand_in():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.render.fps = FPS
    data = bpy.data.armatures.new("Armature")
    armature = bpy.data.objects.new("Armature", data)
    bpy.context.scene.collection.objects.link(armature)
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="EDIT")
    for name, x in (("foot_l", 0.1), ("foot_r", -0.1)):
        bone = data.edit_bones.new(name)
        bone.head, bone.tail = (x, 0, 0.1), (x, 0, 0.2)        # local axes: X = X, Y = up, Z = -Y
    bpy.ops.object.mode_set(mode="OBJECT")
    add_box("Feet", [(0.1, 0, 0.05), (-0.1, 0, 0.05)], (0.04, 0.12, 0.05), ("foot_l", "foot_r"), armature)
    add_box("Wall", [(0, 3, 0)], (0.1, 0.1, 0.1), (), armature)
    return armature


def animate(armature, lift=0.1, twist_at=None):
    """Each foot is carried back at SPEED while down, then lifted forward again."""
    action = bpy.data.actions.new("Walk")
    armature.animation_data_create().action = action
    stride = SPEED / FPS * FRAMES * STANCE
    for frame in range(FRAMES + 1):
        for name, contact in (("foot_l", 0.0), ("foot_r", 0.5)):
            phase = round((frame / FRAMES - contact) % 1.0, 6)
            down = phase <= STANCE
            swing = (phase - STANCE) / (1 - STANCE)
            back = stride * (phase / STANCE - 0.5) if down else stride * (0.5 - swing)
            bone = armature.pose.bones[name]
            bone.location = (0, 0 if down else lift * min(1, 4 * min(swing, 1 - swing)), -back)
            bone.rotation_mode = "XYZ"
            bone.rotation_euler = (0, 1.0 if frame == twist_at and name == "foot_l" else 0, 0)
            bone.keyframe_insert("location", frame=frame + 1)
            bone.keyframe_insert("rotation_euler", frame=frame + 1)


def result_of(sheet, **walk):
    armature = build_stand_in()
    animate(armature, **walk)
    return clip_check.measure(clip_check.Subject(sheet), sheet, "Walk")


def notes_of(sheet, **walk):
    return " | ".join(clip_check.beyond_limits(result_of(sheet, **walk)))


good = result_of(sheet_for())
check("a good walk raises nothing: " + str(clip_check.beyond_limits(good)), not clip_check.beyond_limits(good))
check("planted feet do not slide", max(foot["slide"] for foot in good["feet"].values()) < 0.01)
check("the wrong ground speed shows as sliding", "slides" in notes_of(sheet_for(speed=1.25)))
check("game scale counts toward ground speed", "slides" in notes_of(sheet_for(game_height=1.5)))
check("a foot in the air when it should carry weight is named",
      "off the floor" in notes_of(sheet_for(contact={"left": [0.0, 0.9], "right": [0.5, STANCE]})))
check("a joint that snaps is named", "foot_l changes speed" in notes_of(sheet_for(), twist_at=6))

touching = sheet_for()
armature = build_stand_in()
animate(armature)
bpy.data.objects["Wall"].location = (0.1, -3, 0.05)
check("meshes that cut into each other are named",
      "cuts into" in " ".join(clip_check.beyond_limits(clip_check.measure(clip_check.Subject(touching), touching, "Walk"))))
try:
    character_sheet.check_settings({"checks": {"sole": []}})
    check("a misspelt key is refused", False)
except SystemExit:
    check("a misspelt key is refused", True)
print("CHECKS failed:", len(failures))
sys.exit(1 if failures else 0)
