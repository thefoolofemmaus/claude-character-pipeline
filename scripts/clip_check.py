"""Measure a two-legged character's clips: planted feet, clean loops, sudden joints, cloth contact,
and for one-shot clips such as attacks: hit timing, weapon speed, and the poses they blend from and to.

blender -b animated.blend --python-exit-code 1 -P clip_check.py -- --sheet /abs/character.json [--clips Walk Idle]

Clips are in place unless the sheet says `motion: root`: the floor moves, not the character. Each
boot should slide back at the ground speed in the sheet while it carries weight. Mesh names come from `checks` in the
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
import clip_poses  # noqa: E402
from clip_poses import frames_of, show  # noqa: E402

DOWN = 0.004                                 # a sole point this near the floor counts as planted
# Places to start, from one person-sized walk at 30 frames a second. Adjust them for the character.
LIMITS = {"slide mm": 3, "sink mm": 5, "loop gap mm": 1, "joint jolt deg": 10, "crossing faces": 0, "covered points": 0}
# Also places to start, for one-shot clips only, and set by reasoning rather than from finished attacks.
# Outside the strike (windup to hit_end) a joint still answers to "joint jolt deg" above.
ONE_SHOT_LIMITS = {"plant drift mm": 10, "strike jolt deg": 90, "pose gap deg": 15, "pose gap mm": 30, "weapon m/s": 2.0}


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


def held(down):
    """Stretches of frames where a foot stays down, without the frames in which it lands or leaves:
    a quick step skims the floor there and has not planted yet."""
    found, start = [], None
    for step, now in enumerate([*down, False]):
        if now and start is None:
            start = step
        elif not now and start is not None:
            first, last = start + (start > 0), step - 1 - (step < len(down))
            if last > first:
                found.append((first, last))
            start = None
    return found


def one_shot_foot(points, travel):
    """As foot_report, with no cycle to say when the foot carries weight. A plant must also not creep."""
    points = np.array(points)
    points[:, :, 1] -= travel * np.arange(len(points))[:, None]
    low, lowest = points[:, :, 2] < DOWN, points[:, :, 2].min(1) * 1000
    slides, drifts = [0.0], [0.0]
    for first, last in held(low.any(1)):
        for step in range(first, last):
            planted = low[step] & low[step + 1]
            if planted.any():
                slides.append(float(np.linalg.norm((points[step + 1] - points[step])[planted, :2], axis=1).min()) * 1000)
        always = low[first:last + 1].all(0)
        if always.any():
            spread = np.linalg.norm((points[first:last + 1] - points[first])[:, always, :2], axis=2).max(0)
            drifts.append(float(spread.min()) * 1000)
    return {"lowest": float(lowest.min()), "highest": float(lowest.max()), "down": float(np.mean(lowest < DOWN * 1000)),
            "slide": max(slides), "drift": max(drifts), "missing": []}


def joint_jolts(turns, loops, steps_wanted=None):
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
        if steps_wanted is not None:
            changes[[step for step in range(len(changes)) if step not in steps_wanted]] = 0
        found.append((float(changes.max()), name, int(changes.argmax())))
    return sorted(found, reverse=True)


def local_pose(armature, action, frame):
    """Every bone against its parent on one frame."""
    clip_poses.show_alone(armature, action)
    bpy.context.scene.frame_set(frame)
    return {bone.name: bone.parent.matrix.inverted() @ bone.matrix if bone.parent else bone.matrix.copy()
            for bone in armature.pose.bones}


def pose_gap(armature, action, frame, other, ignored=()):
    """How far one frame is from another clip's first frame: (degrees, bone), (mm, bone)."""
    ours, theirs = local_pose(armature, action, frame), local_pose(armature, other, frames_of(other)[0])
    names = [name for name in ours if name not in ignored]
    turns = [(np.degrees(ours[name].to_quaternion().rotation_difference(theirs[name].to_quaternion()).angle), name) for name in names]
    shifts = [((ours[name].translation - theirs[name].translation).length * 1000, name) for name in names]
    return max((float(min(turn, 360 - turn)), name) for turn, name in turns), max(shifts)


def weapon_speed(armature, joints, bone, hit, frames_per_second, scale):
    """Speed of the bone's tip in game metres a second: average over the hit, and the fastest step of all."""
    if bone not in armature.pose.bones:
        raise SystemExit(f"weapon_bone {bone!r} is not a bone of {armature.name}")
    turn = np.array(armature.matrix_world.to_3x3())
    path = np.array(joints)[:, armature.pose.bones.find(bone)] @ turn.T
    speeds = np.linalg.norm(np.diff(path, axis=0), axis=1) * frames_per_second / scale
    during = speeds[hit[0]:hit[1]] if hit[1] > hit[0] else speeds[hit[0] - 1:hit[0]]
    return {"hit": float(during.mean()), "top": float(speeds.max()), "top_step": int(speeds.argmax())}


def measure_one_shot(subject, sheet, name):
    clip, action = character_sheet.clip_settings(sheet, name), clip_poses.find(name)
    armature, scene, frames = subject.armature, bpy.context.scene, frames_of(action)
    rate = scene.render.fps / scene.render.fps_base
    problems = character_sheet.phase_problems(clip, frames[0], frames[-1])
    strike = hit = range(0)
    if clip["phases"] and not problems:
        windup, start, end = (clip["phases"][phase] - frames[0] for phase in character_sheet.PHASES[:3])
        strike, hit = range(windup, end + 1), (start, end)
    clip_poses.show_alone(armature, action)
    seen = watch(subject, action)
    travel = character_sheet.travel_per_frame(sheet, name, rate)
    calm = [step for step in range(len(frames)) if step not in strike]
    poses = {}
    for which, frame in (("start", frames[0]), ("end", frames[-1])):
        if clip[f"{which}_pose"]:
            # Root motion ends somewhere else on purpose; the engine keeps the body there.
            ignored = [clip_poses.root_bone(armature)] if which == "end" and clip["motion"] == "root" else ()
            other = clip_poses.find(clip[f"{which}_pose"])
            poses[which] = (other.name, *pose_gap(armature, action, frame, other, ignored))
    cloth = [float(np.linalg.norm(now - before, axis=1).max()) * 1000 for before, now in zip(seen["cloth"], seen["cloth"][1:])]
    return {"one_shot": True, "first": frames[0], "feet": {side: one_shot_foot(points, travel) for side, points in seen["soles"].items() if points},
            "loop_gap": None, "jolts": joint_jolts(seen["turns"], False, calm),
            "strike_jolts": joint_jolts(seen["turns"], False, strike) if strike else [],
            "phase_problems": problems, "phases": clip["phases"], "poses": poses,
            "weapon": weapon_speed(armature, seen["joints"], clip["weapon_bone"], hit, rate, character_sheet.model_scale(sheet))
            if clip["weapon_bone"] and hit else None,
            "cloth_speed": max(cloth, default=None), "crossing": seen["crossing"], "through": seen["through"], "timed": True, "moves": False}


def measure(subject, sheet, name):
    if character_sheet.clip_settings(sheet, name)["kind"] == "one_shot":
        return measure_one_shot(subject, sheet, name)
    clip, action = character_sheet.clip_settings(sheet, name), bpy.data.actions[name]
    scene = bpy.context.scene
    travel = character_sheet.travel_per_frame(sheet, name, scene.render.fps / scene.render.fps_base)
    seen = watch(subject, action)
    if clip["motion"] == "root":                         # the travel itself is not a gap in the loop
        root = subject.armature.pose.bones.find(clip_poses.root_bone(subject.armature))
        seen["joints"][-1] -= (seen["joints"][-1][root] - seen["joints"][0][root]) * [1, 1, 0]
    feet = {side: foot_report(points, travel, clip["contact"].get(side))
            for side, points in seen["soles"].items() if points}
    cloth = [float(np.linalg.norm(now - before, axis=1).max()) * 1000 for before, now in zip(seen["cloth"], seen["cloth"][1:])]
    return {"feet": feet, "loop_gap": float(np.abs(seen["joints"][0] - seen["joints"][-1]).max()) * 1000 if clip["loops"] else None,
            "jolts": joint_jolts(seen["turns"], clip["loops"]), "cloth_speed": max(cloth, default=None),
            "crossing": seen["crossing"], "through": seen["through"], "timed": bool(clip["contact"]), "moves": travel > 0}


def at(result, step):
    """Phases are given in frames, so one-shot clips are reported in them."""
    return f"frame {result['first'] + step}" if result.get("one_shot") else f"step {step}"


def beyond_one_shot_limits(result):
    limits = ONE_SHOT_LIMITS
    notes = list(result["phase_problems"])
    notes += [f"{side} foot creeps {foot['drift']:.0f} mm while planted"
              for side, foot in result["feet"].items() if foot["drift"] > limits["plant drift mm"]]
    notes += [f"{bone} changes speed by {degrees:.0f} degrees at {at(result, step)}, too much even for a strike"
              for degrees, bone, step in result["strike_jolts"] if degrees > limits["strike jolt deg"]]
    for which, (other, (degrees, turned), (shift, moved)) in result["poses"].items():
        if degrees > limits["pose gap deg"]:
            notes.append(f"{which} pose: {turned} is {degrees:.0f} degrees from the start of {other}")
        if shift > limits["pose gap mm"]:
            notes.append(f"{which} pose: {moved} is {shift:.0f} mm from the start of {other}")
    if result["weapon"] and result["weapon"]["hit"] < limits["weapon m/s"]:
        notes.append(f"weapon hand moves at only {result['weapon']['hit']:.1f} m/s during the hit; "
                     f"it is fastest at {at(result, result['weapon']['top_step'])}")
    return notes


def beyond_limits(result):
    """Plain sentences for whatever passed a starting limit."""
    notes = beyond_one_shot_limits(result) if result.get("one_shot") else []
    for side, foot in result["feet"].items():
        if foot["slide"] > LIMITS["slide mm"]:
            notes.append(f"{side} foot slides {foot['slide']:.1f} mm in a frame")
        if -foot["lowest"] > LIMITS["sink mm"]:
            notes.append(f"{side} foot sinks {-foot['lowest']:.1f} mm")
        if foot["missing"]:
            notes.append(f"{side} foot is off the floor at steps {foot['missing']} when it should carry weight")
    if result["loop_gap"] is not None and result["loop_gap"] > LIMITS["loop gap mm"]:
        notes.append(f"first and last pose differ by {result['loop_gap']:.1f} mm")
    notes += [f"{bone} changes speed by {degrees:.0f} degrees at {at(result, step)}"
              for degrees, bone, step in result["jolts"] if degrees > LIMITS["joint jolt deg"]]
    notes += [f"{first} cuts into {second} ({count} face pairs)"
              for (first, second), count in result["crossing"].items() if count > LIMITS["crossing faces"]]
    if result["through"] > LIMITS["covered points"]:
        notes.append(f"{result['through']} leg points come through the cloth")
    return notes


def report_one_shot(name, result):
    print(f"CLIP {name}: planted feet creep at most {max((foot['drift'] for foot in result['feet'].values()), default=0):.1f} mm")
    if not result["phases"]:
        print(f"CLIP {name}: no phases in the sheet, so no joint may be sudden and the hit is not checked")
    elif not result["weapon"]:
        print(f"CLIP {name}: weapon speed not checked; it needs a weapon_bone and good phases")
    else:
        weapon = result["weapon"]
        print(f"CLIP {name}: weapon hand {weapon['hit']:.1f} m/s during the hit, "
              f"fastest {weapon['top']:.1f} m/s at {at(result, weapon['top_step'])}")
    if result["strike_jolts"]:
        print(f"CLIP {name}: sharpest in the strike", ", ".join(f"{bone} {degrees:.1f} deg at {at(result, step)}"
                                                               for degrees, bone, step in result["strike_jolts"][:3]))
    for which, (other, (degrees, turned), (shift, moved)) in result["poses"].items():
        print(f"CLIP {name}: {which} pose against {other}: {turned} {degrees:.1f} deg, {moved} {shift:.1f} mm")


def report(name, result):
    for side, foot in result["feet"].items():
        print(f"CLIP {name} {side} foot: lowest point {foot['lowest']:.1f} to {foot['highest']:.1f} mm, "
              f"on the floor {foot['down']:.0%}, worst slide {foot['slide']:.2f} mm a frame")
    if result["feet"] and result["moves"] and not result["timed"]:
        print(f"CLIP {name}: no contact times in the sheet, so slides may include a passing foot")
    if result["loop_gap"] is not None:
        print(f"CLIP {name}: loop closes within {result['loop_gap']:.3f} mm")
    if result.get("one_shot"):
        report_one_shot(name, result)
    print(f"CLIP {name}: sharpest joints", ", ".join(f"{bone} {degrees:.1f} deg at {at(result, step)}"
                                                     for degrees, bone, step in result["jolts"][:3]))
    if result["cloth_speed"] is not None:
        print(f"CLIP {name}: cloth fastest {result['cloth_speed']:.0f} mm a frame, leg points through it {result['through']}")
    for (first, second), count in result["crossing"].items():
        print(f"CLIP {name}: {first} and {second} cross in at most {count} face pairs")
    for note in beyond_limits(result):
        print(f"CLIP {name} LOOK: {note}")


def follows_only(thing, bone):
    names = [group.name for group in thing.vertex_groups]
    return {names[g.group] for vertex in thing.data.vertices for g in vertex.groups if g.weight > 0} == {bone}


def unwatched_weapons(sheet):
    """Meshes held by a weapon bone, if not one of them is in a keep_apart pair. A blade through the wearer's own head
    raises nothing else."""
    bones = {clip["weapon_bone"] for clip in sheet.get("clips", {}).values() if clip.get("weapon_bone")}
    held = sorted(thing.name for thing in bpy.data.objects if thing.type == "MESH" for bone in bones if follows_only(thing, bone))
    watched = {name for pair in character_sheet.check_settings(sheet)["keep_apart"] for name in pair.split(":")}
    return [] if watched & set(held) else held


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json")
    parser.add_argument("--clips", nargs="*", help="default: every clip in the sheet")
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    sheet = character_sheet.load(options.sheet)
    subject = Subject(sheet)
    weapons = unwatched_weapons(sheet)
    if weapons:
        print(f"CLIP LOOK: {', '.join(weapons)} in no keep_apart pair, so a weapon through the head or legs is not seen")
    for name in options.clips or sheet.get("clips", {}):
        report(name, measure(subject, sheet, name))


if __name__ == "__main__":
    main()
