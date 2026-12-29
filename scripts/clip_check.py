"""Measure a two-legged character's clips: planted feet, clean loops, sudden joints, cloth contact.

blender -b animated.blend --python-exit-code 1 -P clip_check.py -- --sheet /abs/character.json [--clips Walk Idle]

Clips are in place: the floor moves, not the character. Each boot should slide back at the
ground speed in the sheet while it carries weight. Mesh names come from `checks` in the
sheet, clip facts from `clips`. Lines marked LOOK passed a starting limit: go and see.
Characters face -Y with Z up; the left foot is at +X in the rest pose.
"""
import argparse
import os
import sys

import bpy
import numpy as np
from mathutils.bvhtree import BVHTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import bend_check  # noqa: E402
import character_sheet  # noqa: E402

DOWN = 0.004                                 # a sole point this near the floor counts as planted
# Places to start, from one person-sized walk at 30 frames a second. Adjust them for the character.
LIMITS = {"slide mm": 3, "sink mm": 5, "loop gap mm": 1, "joint jolt deg": 10, "crossing faces": 0, "covered points": 0}


def show(armature, action):
    armature.animation_data_create().action = action
    if action.slots:
        armature.animation_data.action_slot = action.slots[0]


def frames_of(action):
    start, end = action.frame_range
    return range(round(start), round(end) + 1)


def crossings(first, second):
    """Pairs of faces that cut through each other."""
    trees = [BVHTree.FromPolygons(points.tolist(), faces) for points, faces, _ in (first, second)]
    return len(trees[0].overlap(trees[1]))


def local_turns(armature):
    """Each bone's rotation against its parent, as quaternions."""
    turns = {}
    for bone in armature.pose.bones:
        above = bone.parent.matrix.inverted() if bone.parent else armature.matrix_world.inverted()
        turns[bone.name] = (above @ bone.matrix).to_quaternion()
    return turns


class Subject:
    """The meshes to watch, and what they look like at rest."""

    def __init__(self, sheet):
        self.settings = character_sheet.check_settings(sheet)
        self.armature = bpy.data.objects[self.settings["armature"]]
        self.pairs = [tuple(text.split(":")[:2]) for text in self.settings["keep_apart"]]
        self.legs, self.cloth = self.settings["legs"], self.settings["cloth"]
        self.pairs += [(leg, self.cloth) for leg in self.legs if self.cloth]
        self.names = set(self.settings["soles"]) | {name for pair in self.pairs for name in pair}
        self.armature.data.pose_position = "REST"
        bpy.context.view_layer.update()
        rest = self.shapes()
        self.left = {name: rest[name][0][:, 0] > 0 for name in self.settings["soles"]}
        reach = self.settings["cloth_reach_m"]
        self.under = {leg: bend_check.covered(rest[leg], rest[self.cloth], reach) for leg in self.legs if self.cloth}
        self.armature.data.pose_position = "POSE"

    def shapes(self):
        return {name: bend_check.posed(bpy.data.objects[name]) for name in self.names}

    def points_through_cloth(self, shapes):
        return sum(len(bend_check.poking_through(shapes[leg], shapes[self.cloth], hidden, self.settings["cloth_reach_m"]))
                   for leg, hidden in self.under.items())


def watch(subject, action):
    """Record one clip, frame by frame."""
    show(subject.armature, action)
    seen = {"soles": {"left": [], "right": []}, "cloth": [], "joints": [], "turns": [],
            "crossing": {pair: 0 for pair in subject.pairs}, "through": 0}
    for frame in frames_of(action):
        bpy.context.scene.frame_set(frame)
        shapes = subject.shapes()
        for side, wanted in (("left", True), ("right", False)):
            parts = [shapes[name][0][left == wanted] for name, left in subject.left.items()]
            if parts:
                seen["soles"][side].append(np.vstack(parts))
        for first, second in subject.pairs:
            count = crossings(shapes[first], shapes[second])
            seen["crossing"][first, second] = max(seen["crossing"][first, second], count)
        if subject.cloth:
            seen["cloth"].append(shapes[subject.cloth][0])
            seen["through"] = max(seen["through"], subject.points_through_cloth(shapes))
        seen["joints"].append(np.array([bone.tail for bone in subject.armature.pose.bones]))
        seen["turns"].append(local_turns(subject.armature))
    return seen


def carries_weight(window, step, steps):
    """True if the foot is down from this frame to the next. A window is [contact, stance],
    both as shares of the cycle; without one, every frame near the floor counts."""
    if window is None:
        return True
    contact, stance = window
    return (step / steps - contact) % 1.0 + 1 / steps <= stance + 1e-9


def foot_report(points, travel, window):
    """Floor contact in mm, the worst slide of the stillest planted point, and frames that miss the floor."""
    points = np.array(points)
    steps = len(points) - 1
    lowest = points[:, :, 2].min(1) * 1000
    slides, missing = [0.0], []
    for step, (before, now) in enumerate(zip(points[:-1], points[1:])):
        if not carries_weight(window, step, steps):
            continue
        planted = (before[:, 2] < DOWN) & (now[:, 2] < DOWN)
        if planted.any():
            moved = now[planted] - before[planted] - [0, travel, 0]
            slides.append(float(np.linalg.norm(moved[:, :2], axis=1).min()) * 1000)
        elif window is not None:
            missing.append(step + 1)
    return {"lowest": float(lowest.min()), "highest": float(lowest.max()),
            "down": float(np.mean(lowest < DOWN * 1000)), "slide": max(slides), "missing": missing}


def joint_jolts(turns, loops):
    """Largest change in turning speed per bone, in degrees per frame: (degrees, bone, frame index).
    A knee that snaps straight shows here even where the foot looks steady."""
    found = []
    for name in turns[0]:
        steps = []
        for before, now in zip(turns[:-1], turns[1:]):
            change = before[name].inverted() @ now[name]
            if change.w < 0:
                change.negate()
            steps.append(np.array(change.to_exponential_map()))
        steps = np.degrees(np.array(steps))
        changes = np.linalg.norm(steps - np.roll(steps, 1, 0), axis=1)
        if not loops:
            changes[0] = 0
        found.append((float(changes.max()), name, int(changes.argmax())))
    return sorted(found, reverse=True)


def measure(subject, sheet, name):
    clip, action = character_sheet.clip_settings(sheet, name), bpy.data.actions[name]
    scene = bpy.context.scene
    travel = character_sheet.travel_per_frame(sheet, name, scene.render.fps / scene.render.fps_base)
    seen = watch(subject, action)
    feet = {side: foot_report(points, travel, clip["contact"].get(side))
            for side, points in seen["soles"].items() if points}
    cloth = [float(np.linalg.norm(now - before, axis=1).max()) * 1000 for before, now in zip(seen["cloth"], seen["cloth"][1:])]
    return {"feet": feet, "loop_gap": float(np.abs(seen["joints"][0] - seen["joints"][-1]).max()) * 1000 if clip["loops"] else None,
            "jolts": joint_jolts(seen["turns"], clip["loops"]), "cloth_speed": max(cloth, default=None),
            "crossing": seen["crossing"], "through": seen["through"], "timed": bool(clip["contact"]), "moves": travel > 0}


def beyond_limits(result):
    """Plain sentences for whatever passed a starting limit."""
    notes = []
    for side, foot in result["feet"].items():
        if foot["slide"] > LIMITS["slide mm"]:
            notes.append(f"{side} foot slides {foot['slide']:.1f} mm in a frame")
        if -foot["lowest"] > LIMITS["sink mm"]:
            notes.append(f"{side} foot sinks {-foot['lowest']:.1f} mm")
        if foot["missing"]:
            notes.append(f"{side} foot is off the floor at steps {foot['missing']} when it should carry weight")
    if result["loop_gap"] is not None and result["loop_gap"] > LIMITS["loop gap mm"]:
        notes.append(f"first and last pose differ by {result['loop_gap']:.1f} mm")
    notes += [f"{bone} changes speed by {degrees:.0f} degrees at step {step}"
              for degrees, bone, step in result["jolts"] if degrees > LIMITS["joint jolt deg"]]
    notes += [f"{first} cuts into {second} ({count} face pairs)"
              for (first, second), count in result["crossing"].items() if count > LIMITS["crossing faces"]]
    if result["through"] > LIMITS["covered points"]:
        notes.append(f"{result['through']} leg points come through the cloth")
    return notes


def report(name, result):
    for side, foot in result["feet"].items():
        print(f"CLIP {name} {side} foot: lowest point {foot['lowest']:.1f} to {foot['highest']:.1f} mm, "
              f"on the floor {foot['down']:.0%}, worst slide {foot['slide']:.2f} mm a frame")
    if result["feet"] and result["moves"] and not result["timed"]:
        print(f"CLIP {name}: no contact times in the sheet, so slides may include a passing foot")
    if result["loop_gap"] is not None:
        print(f"CLIP {name}: loop closes within {result['loop_gap']:.3f} mm")
    print(f"CLIP {name}: sharpest joints", ", ".join(f"{bone} {degrees:.1f} deg at step {step}"
                                                     for degrees, bone, step in result["jolts"][:3]))
    if result["cloth_speed"] is not None:
        print(f"CLIP {name}: cloth fastest {result['cloth_speed']:.0f} mm a frame, leg points through it {result['through']}")
    for (first, second), count in result["crossing"].items():
        print(f"CLIP {name}: {first} and {second} cross in at most {count} face pairs")
    for note in beyond_limits(result):
        print(f"CLIP {name} LOOK: {note}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json")
    parser.add_argument("--clips", nargs="*", help="default: every clip in the sheet")
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sheet = character_sheet.load(options.sheet)
    subject = Subject(sheet)
    for name in options.clips or sheet.get("clips", {}):
        report(name, measure(subject, sheet, name))


if __name__ == "__main__":
    main()
