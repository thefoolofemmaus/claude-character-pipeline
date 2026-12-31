"""Bring clips from an animation pack onto a character, beside its hand-built ones.

blender -b character.blend --python-exit-code 1 -P library_clips.py -- --sheet /abs/character.json \
    --library /abs/pack.glb --clips /abs/clips.json --pack "Pack name" --license "CC0 1.0" --out /abs/animated.blend

clips.json lists what to bring in; `loops` may come from the character sheet instead:
  [{"library": "Walk_Loop", "name": "Walk", "motion": "in_place", "loops": true},
   {"library": "Dodge_RM", "name": "Dodge", "motion": "root", "loops": false}]

Wraps retarget.py from the blender-animation skill and mends what that leaves: rest poses that
differ, travel left on the hips, open loops, clip names. The posed result is measured against
the library before anything is saved. Lines marked LOOK need your eyes. Z is up.
"""
import argparse
import json
import math
import os
import sys

import bpy
from bpy_extras import anim_utils
from mathutils import Matrix, Quaternion, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402

SKILLS = [os.path.join(HERE, "..", "..", "blender-animation", "scripts"),
          os.path.expanduser("~/.claude/skills/blender-animation/scripts")]
INSTALL = """library_clips.py needs retarget.py from the blender-animation skill. To install it:
  git clone https://github.com/el4cteo/blender-skills
  cp -r blender-skills/skills/blender-animation ~/.claude/skills/"""

LIMBS = {"upperarm": "forearm", "forearm": "hand", "thigh": "shin", "shin": "foot"}      # each points at the next joint
KEY_PARTS = [("hips", ""), ("head", "")] + [(part, side) for part in (*LIMBS, "hand", "foot") for side in "LR"]
MOTIONS = ("in_place", "root")
UP = Vector((0, 0, 1))
MOST_TURN = 100                              # degrees; rest poses further apart than this are not the same limb
MOST_LEAN = 25                               # degrees from hips to head
LIMB_ERROR, HIPS_ERROR = 5, 0.02             # allowed in the result: degrees, and a share of leg height


def say(*words):
    print("LIBRARY", *words, flush=True)


def load_retarget(folders):
    folder = next((path for path in folders if os.path.isfile(os.path.join(path, "retarget.py"))), None)
    if folder is None:
        raise SystemExit(INSTALL)
    sys.path.insert(0, folder)
    import retarget
    return retarget


# --- what was asked for ----------------------------------------------------------
def read_wishes(path, sheet):
    with open(path, encoding="utf-8") as handle:
        wishes = json.load(handle)
    if not isinstance(wishes, list) or not wishes:
        raise SystemExit("The clip file must be a list with at least one clip")
    for wish in wishes:
        missing, unknown = {"library", "name", "motion"} - set(wish), set(wish) - {"library", "name", "motion", "loops"}
        if missing or unknown:
            raise SystemExit(f"Clip {wish}: missing {sorted(missing)}, unknown {sorted(unknown)}")
        if wish["motion"] not in MOTIONS:
            raise SystemExit(f"Clip {wish['name']!r}: motion must be one of {MOTIONS}")
        known = sheet.get("clips", {}).get(wish["name"], {})
        wish.setdefault("loops", known.get("loops", known["kind"] == "loop" if "kind" in known else None))
        if wish["loops"] is None:
            raise SystemExit(f"Clip {wish['name']!r}: say whether it loops, in the clip file or the character sheet")
    names = [wish["name"] for wish in wishes]
    taken = sorted({name for name in names if names.count(name) > 1 or name in bpy.data.actions})
    if taken:
        raise SystemExit(f"The character would have two clips called {taken}. Choose other names or remove the old ones")
    return wishes


def check_paths(out, library, sheet):
    if not bpy.data.filepath:
        raise SystemExit("Open the character's .blend first")
    if not os.path.isabs(out) or not out.lower().endswith(".blend"):
        raise SystemExit("--out must be an absolute .blend path")
    if os.path.exists(out):
        raise SystemExit(f"{out} already exists. Give a new file name")
    for path in (library, sheet):
        if not os.path.isfile(path):
            raise SystemExit(f"No such file: {path}")


# --- the library ------------------------------------------------------------------
def everything():
    """Every datablock in the file."""
    kinds = [kind.identifier for kind in bpy.data.bl_rna.properties if kind.type == "COLLECTION"]
    return {block for kind in kinds for block in getattr(bpy.data, kind)}


def import_library(path):
    """The library's armature, and its actions by their original names."""
    before, ours = everything(), {action: action.name for action in bpy.data.actions if not action.library}
    for number, action in enumerate(ours):               # or a shared name would come in with .001 on it
        action.name = f"set aside {number}"
    bpy.ops.import_scene.gltf(filepath=path, import_scene_extras=False)
    new = everything() - before
    rigs = [block for block in new if isinstance(block, bpy.types.Object) and block.type == "ARMATURE"]
    actions = {block.name: block for block in new if isinstance(block, bpy.types.Action)}
    for name, action in actions.items():
        action.name = f"library {name}"
    for action, name in ours.items():
        action.name = name
    if len(rigs) != 1:
        raise SystemExit(f"The library must hold exactly one skinned skeleton; found {sorted(rig.name for rig in rigs)}")
    return rigs[0], actions


def bone_slot(action):
    for slot in action.slots:
        bag = anim_utils.action_get_channelbag_for_slot(action, slot)
        if bag and any(curve.data_path.startswith('pose.bones["') for curve in bag.fcurves):
            return slot
    raise SystemExit(f"{action.name!r} moves no bones")


def play(rig, action):
    """Show one action alone: no NLA, and nothing left over from the last clip."""
    data = rig.animation_data_create()
    data.use_nla = False
    data.action = action
    data.action_slot = bone_slot(action)
    for bone in rig.pose.bones:
        bone.matrix_basis = Matrix()


# --- who is who -------------------------------------------------------------------
def match_bones(retarget, character, library, own_map):
    """{our bone: library bone}, and {(part, side): (our bone, library bone)} for the parts both have."""
    bone_map = retarget.auto_map(library, character)[0]
    if own_map:
        with open(own_map, encoding="utf-8") as handle:
            bone_map.update(json.load(handle))
    bone_map = {ours: theirs for ours, theirs in bone_map.items() if theirs}
    unknown = sorted((set(bone_map) - set(character.data.bones.keys()))
                     | (set(bone_map.values()) - set(library.data.bones.keys())))
    if unknown:
        raise SystemExit(f"The bone map names bones that do not exist: {unknown}")
    ours, theirs = retarget._parts(character)[0], retarget._parts(library)[0]
    parts = {}
    for key in {**ours, **theirs}:
        # Either skeleton's names may tell us what a pair is.
        bone = ours.get(key) if ours.get(key) in bone_map else \
            next((bone for bone, source in bone_map.items() if source == theirs.get(key)), None)
        if bone:
            parts[key] = bone, bone_map[bone]
    return bone_map, parts


def show_map(character, bone_map, parts):
    for ours, theirs in bone_map.items():
        say(f"map: {ours} <- {theirs}")
    say("map: left at rest:", sorted(set(character.data.bones.keys()) - set(bone_map)) or "none")
    missing = [f"{part}.{side}".strip(".") for part, side in KEY_PARTS if (part, side) not in parts]
    if missing:
        raise SystemExit(f"Key body parts not mapped: {missing}. Pass --map with a JSON of {{our bone: library bone}}")


# --- rest poses ---------------------------------------------------------------------
def rest_place(rig, bone):
    return rig.matrix_world @ rig.data.bones[bone].head_local


def posed_place(rig, bone):
    return rig.matrix_world @ rig.pose.bones[bone].head


def limb(rig, parts, which, key, place=rest_place):
    """Joint to joint, in the world. Bone tails are no guide: glTF has none, so the importer invents them."""
    (part, side), end = key, (LIMBS[key[0]], key[1])
    return place(rig, parts[end][which]) - place(rig, parts[part, side][which])


def leg_center(rig, parts, which, place=rest_place):
    return (place(rig, parts["thigh", "L"][which]) + place(rig, parts["thigh", "R"][which])) / 2


def facing(rig, parts, which):
    """Which way the skeleton looks, as an angle around Z. Stops if it cannot be standing upright."""
    def between(start, end):
        return rest_place(rig, parts[end][which]) - rest_place(rig, parts[start][which])
    lean = math.degrees(between(("hips", ""), ("head", "")).angle(UP))
    if lean > MOST_LEAN:
        raise SystemExit(f"{rig.name} leans {lean:.0f} degrees at rest. Stand it upright, Z up, first")
    left = between(("thigh", "R"), ("thigh", "L"))
    forward = left.cross(UP).normalized()
    if between(("upperarm", "R"), ("upperarm", "L")).dot(left) < 0:
        raise SystemExit(f"{rig.name}: left and right arms are on the wrong sides for its legs. Check the bone map")
    if ("toe", "L") in parts and between(("foot", "L"), ("toe", "L")).dot(forward) < 0:
        raise SystemExit(f"{rig.name}: its toes point backwards, so left and right are swapped. Check the bone map")
    return math.atan2(forward.y, forward.x)


def stand_alike(character, library, parts):
    """Turn the library to face our way, and stand it so retarget.py's hip-height ratio is the
    ratio of leg lengths. Only that keeps planted feet planted."""
    turn = math.remainder(facing(character, parts, 0) - facing(library, parts, 1), 2 * math.pi)
    legs = [sum(limb(rig, parts, which, (part, side)).length for part in ("thigh", "shin") for side in "LR")
            for which, rig in enumerate((character, library))]
    scale = legs[0] / legs[1]
    ours, theirs = (rest_place(rig, parts["hips", ""][which]).z for which, rig in enumerate((character, library)))
    if ours <= 0:
        raise SystemExit(f"{character.name}: the hips are not above the floor at Z = 0")
    lift = ours / scale - theirs
    say(f"rest: library turned {math.degrees(turn):.1f} degrees to face our way, "
        f"raised {lift:.3f} m, its movement scaled by {scale:.3f}")
    stand = bpy.data.objects.new("library stand", None)
    bpy.context.scene.collection.objects.link(stand)
    stand.matrix_world = Matrix.Translation((0, 0, lift)) @ Matrix.Rotation(turn, 4, "Z")
    top = library
    while top.parent:
        top = top.parent
    top.parent = stand
    bpy.context.view_layer.update()
    return scale


def parents_first(rig):
    return sorted(rig.data.bones, key=lambda bone: len(bone.parent_recursive))


def rest_corrections(character, library, parts):
    """World rotation per bone that would pose our rest like the library's.
    Hands and fingers go with the forearm. Feet stay flat, as they are at rest in both."""
    roles, found = {ours: key for key, (ours, _) in parts.items()}, {}
    for bone in parents_first(character):
        turn = found[bone.parent.name] if bone.parent else Quaternion()
        part, side = roles.get(bone.name, (None, None))
        if part in LIMBS:
            ours, theirs = limb(character, parts, 0, (part, side)), limb(library, parts, 1, (part, side))
            apart = math.degrees(ours.angle(theirs))
            say(f"rest: {part}.{side} differs by {apart:.1f} degrees")
            if apart > MOST_TURN:
                raise SystemExit(f"{part}.{side} points {apart:.0f} degrees away from the library's at rest. "
                                 "Check the bone map, or bring the rest poses closer")
            turn = (turn @ ours).rotation_difference(theirs) @ turn
        elif part == "foot":
            turn = Quaternion()
        found[bone.name] = turn
    return found


# --- one clip, as plain numbers -------------------------------------------------------
class Motion:
    """What each bone does on each frame. `turns` holds pose rotations for the mapped bones,
    `hips_at` the hips in the world, `root_at` how far the root has carried everything."""

    def __init__(self, character, action, bone_map, hips, first, last):
        self.character, self.hips, self.first = character, hips, first
        bag = anim_utils.action_get_channelbag_for_slot(action, action.slots[0])

        def read(bone, channel, size, frame):
            path = f'pose.bones["{bone}"].{channel}'
            return [bag.fcurves.find(path, index=index).evaluate(frame) for index in range(size)]
        frames = range(first, last + 1)
        self.turns = {bone: [Quaternion(read(bone, "rotation_quaternion", 4, frame)) for frame in frames] for bone in bone_map}
        self.hips_at = [character.matrix_world @ self.hips_rest(step) @ Vector(read(hips, "location", 3, frame))
                        for step, frame in enumerate(frames)]
        self.root_at = [Vector() for _ in frames]

    def between_rests(self, bone):
        return bone.parent.matrix_local.inverted() @ bone.matrix_local if bone.parent else bone.matrix_local.copy()

    def hips_rest(self, step):
        """Where the hips would be on this frame if they were not posed and the root had not moved."""
        place = Matrix()
        for bone in reversed(self.character.data.bones[self.hips].parent_recursive):
            place = place @ self.between_rests(bone)
            if bone.name in self.turns:
                place = place @ self.turns[bone.name][step].to_matrix().to_4x4()
        return place @ self.between_rests(self.character.data.bones[self.hips])


def match_rest(motion, corrections):
    """retarget.py copies each bone's change from rest, so an A-pose arm given a T-pose arm's
    change ends up too low. Put the difference between the rests in between."""
    world = motion.character.matrix_world.to_quaternion()
    order = parents_first(motion.character)
    own = {bone.name: bone.matrix_local.to_quaternion() for bone in order}
    added = {name: own[name].inverted() @ world.inverted() @ turn @ world @ own[name] for name, turn in corrections.items()}
    for step in range(len(motion.hips_at)):
        before, after = {}, {}
        for bone in order:
            link = motion.between_rests(bone).to_quaternion()
            old, new = ((before[bone.parent.name] @ link, after[bone.parent.name] @ link) if bone.parent else (link, link))
            if bone.name in motion.turns:
                old = old @ motion.turns[bone.name][step]
                motion.turns[bone.name][step] = new.inverted() @ old @ added[bone.name]
                new = old @ added[bone.name]
            before[bone.name], after[bone.name] = old, new


def seat_legs(motion, library, parts, scale):
    """Skeletons put the hip bone at different heights above the legs. Copying its path would swing
    our legs off the library's whenever the hips tilt, so make the tops of the legs match instead."""
    hips, world = parts["hips", ""], motion.character.matrix_world
    extra = ((leg_center(library, parts, 1) - rest_place(library, hips[1])) * scale
             - (leg_center(motion.character, parts, 0) - rest_place(motion.character, hips[0])))
    rest = world.to_quaternion() @ motion.character.data.bones[hips[0]].matrix_local.to_quaternion()
    for step, turn in enumerate(motion.turns[hips[0]]):
        tilt = world.to_quaternion() @ motion.hips_rest(step).to_quaternion() @ turn @ rest.inverted()
        motion.hips_at[step] += tilt @ extra - extra


def degrees_between(first, second):
    return math.degrees(2 * math.acos(min(1.0, abs(first.dot(second)))))


def level(vector):
    return Vector((vector.x, vector.y, 0))


def close_loop(name, motion):
    """Make the last frame repeat the first. Packs that stop one frame short get that frame added."""
    def largest(first, second):
        return max(degrees_between(turns[first], turns[second]) for turns in motion.turns.values())
    steps = len(motion.hips_at) - 1
    if steps < 2:
        raise SystemExit(f"{name}: too short to loop")
    gap, stride = largest(-1, 0), max(largest(0, 1), largest(-2, -1))
    travel = level(motion.hips_at[-1] - motion.hips_at[0])
    if max(0.5, 0.6 * stride) < gap <= 2 * stride:
        say(f"{name}: the pack stops a frame short of closing, so one was added")
        for turns in motion.turns.values():
            turns.append(turns[0].copy())
        motion.hips_at.append(motion.hips_at[0] + travel * (steps + 1) / steps)
        motion.root_at.append(Vector())
        return
    if gap > max(0.5, 0.6 * stride):
        say(f"{name} LOOK: last pose was {gap:.0f} degrees from the first, so the closed loop will jump")
    for turns in motion.turns.values():
        turns[-1] = turns[0].copy()
    motion.hips_at[-1] = motion.hips_at[0] + travel


def move_travel(name, motion, wish):
    """Root motion: the root takes the hips' whole path over the floor. In place: a loop loses its
    steady travel and keeps its sway. Returns that travel in metres."""
    start, steps = motion.hips_at[0].copy(), len(motion.hips_at) - 1
    travel = level(motion.hips_at[-1] - start)
    if wish["motion"] == "root":
        if not motion.character.data.bones[motion.hips].parent:
            raise SystemExit(f"{name}: root motion needs a root bone above the hips")
        motion.root_at = [level(place - start) for place in motion.hips_at]
        say(f"{name}: root carries {travel.length:.3f} m")
    elif wish["loops"]:
        motion.hips_at = [place - travel * step / steps for step, place in enumerate(motion.hips_at)]
        say(f"{name}: {travel.length:.3f} m of travel taken out")
    elif travel.length > 0.05:
        say(f"{name} LOOK: the hips end {travel.length:.2f} m from where they start while the root stays; "
            "use root motion if the character really goes there")
    return travel.length


# --- writing it down ------------------------------------------------------------------
def as_keys(bone, turns):
    """Rotation in the bone's own mode, so hand-built clips that use it still work."""
    if bone.rotation_mode == "QUATERNION":
        return "rotation_quaternion", turns
    if bone.rotation_mode == "AXIS_ANGLE":
        return "rotation_axis_angle", [(angle, *axis) for axis, angle in (turn.to_axis_angle() for turn in turns)]
    eulers = []
    for turn in turns:
        eulers.append(turn.to_euler(bone.rotation_mode, eulers[-1]) if eulers else turn.to_euler(bone.rotation_mode))
    return "rotation_euler", eulers


def write_motion(motion, action):
    """Key every bone, moved or not, so blending has nothing to guess."""
    character, count = motion.character, len(motion.hips_at)
    bag = anim_utils.action_get_channelbag_for_slot(action, action.slots[0])
    bag.fcurves.clear()
    into_rig = character.matrix_world.inverted()
    places = {bone.name: [Vector()] * count for bone in character.pose.bones}
    places[motion.hips] = [motion.hips_rest(step).inverted() @ (into_rig @ (at - moved))
                           for step, (at, moved) in enumerate(zip(motion.hips_at, motion.root_at))]
    if any(moved.length for moved in motion.root_at):
        root = character.data.bones[motion.hips].parent_recursive[-1]
        turn = (into_rig.to_3x3().inverted() @ root.matrix_local.to_3x3()).inverted()
        places[root.name] = [turn @ moved for moved in motion.root_at]
    for bone in character.pose.bones:
        turns = [turn.copy() for turn in motion.turns.get(bone.name, [Quaternion()] * count)]
        for before, now in zip(turns, turns[1:]):
            if before.dot(now) < 0:
                now.negate()
        channel, values = as_keys(bone, turns)
        for path, rows in (("location", places[bone.name]), (channel, values), ("scale", [(1, 1, 1)] * count)):
            for index in range(len(rows[0])):
                add_curve(bag, bone, path, index, [row[index] for row in rows], motion.first)


def add_curve(bag, bone, path, index, values, first):
    keys = list(enumerate(values, first))
    if max(values) - min(values) < 1e-7:
        keys = [keys[0], keys[-1]]
    curve = bag.fcurves.new(bone.path_from_id(path), index=index, group_name=bone.name)
    curve.keyframe_points.add(len(keys))
    for point, key in zip(curve.keyframe_points, keys):
        point.co, point.interpolation = key, "LINEAR"
    curve.update()


def compare(name, motion, library, parts, scale, wish, last):
    """Pose both skeletons and measure. retarget.py's max_error_deg only checks its own sums."""
    character, scene = motion.character, bpy.context.scene
    worst, furthest = (0, "", 0), 0
    taken_out = Vector()                                 # per frame
    if wish["motion"] == "in_place" and wish["loops"]:
        taken_out = level(change_between(library, parts, motion.first, last)) * scale / (last - motion.first)
    for step, frame in enumerate(range(motion.first, last + 1)):
        if wish["loops"] and step == len(motion.hips_at) - 1:
            break                                        # this frame now repeats the first
        scene.frame_set(frame)
        for key in [key for key in KEY_PARTS if key[0] in LIMBS]:
            apart = limb(character, parts, 0, key, posed_place).angle(limb(library, parts, 1, key, posed_place))
            worst = max(worst, (math.degrees(apart), ".".join(key), frame), key=lambda each: each[0])
        wanted = (leg_center(library, parts, 1, posed_place) - leg_center(library, parts, 1)) * scale - taken_out * step
        went = leg_center(character, parts, 0, posed_place) - leg_center(character, parts, 0)
        furthest = max(furthest, (went - wanted).length)
    say(f"{name}: against the library, limbs within {worst[0]:.2f} degrees, tops of the legs within {furthest * 1000:.1f} mm")
    if worst[0] > LIMB_ERROR or furthest > HIPS_ERROR * leg_center(character, parts, 0).z:
        raise SystemExit(f"{name}: the result does not match the library; worst is {worst[1]} at frame {worst[2]}. "
                         "Look for constraints or drivers on the character, or stretching bones in the library")


def change_between(library, parts, first, last):
    places = []
    for frame in (first, last):
        bpy.context.scene.frame_set(frame)
        places.append(leg_center(library, parts, 1, posed_place))
    return places[1] - places[0]


def bring_in(retarget, character, library, action, wish, bone_map, parts, corrections, scale):
    """One clip. Returns our action, still under a passing name, and its travel and length in frames."""
    name, hips = wish["name"], parts["hips", ""][0]
    first, last = (round(frame) for frame in action.frame_range)
    if last <= first:
        raise SystemExit(f"{name}: the library clip has only one frame")
    play(library, action)
    modes = {bone.name: bone.rotation_mode for bone in character.pose.bones}
    guess, retarget.auto_map = retarget.auto_map, lambda *_: (bone_map, hips)      # it knows the hips only by name
    try:
        done = retarget.run(source=library.name, target=character.name, frames=(first, last), name=f"library clip {name}")
    finally:
        retarget.auto_map = guess
        for bone in character.pose.bones:
            bone.rotation_mode = modes[bone.name]
    made = bpy.data.actions[done["action"]]
    motion = Motion(character, made, bone_map, hips, first, last)
    match_rest(motion, corrections)
    seat_legs(motion, library, parts, scale)
    if wish["loops"]:
        close_loop(name, motion)
    travel = move_travel(name, motion, wish)
    write_motion(motion, made)
    play(character, made)
    compare(name, motion, library, parts, scale, wish, last)
    return made, travel, len(motion.hips_at) - 1


def name_clips(made, before):
    """Take the library out of the file, then give our clips their plain names."""
    bpy.data.batch_remove(everything() - before - set(made.values()))
    for name, action in made.items():
        action.name = name
        if "_bas_created_by" in action:
            del action["_bas_created_by"]                # retarget.py's mark, for the name it gave
        if action.name != name:
            raise SystemExit(f"Could not name a clip {name!r}; something else holds that name")


# --- the character sheet ----------------------------------------------------------------
def tidy(value, indent=0):
    """JSON that keeps short things on one line, as the sheets are written."""
    flat = json.dumps(value, ensure_ascii=False)
    if not isinstance(value, (dict, list)) or not value or indent and len(flat) + indent <= 130:
        return flat
    pad, inner = " " * indent, " " * (indent + 2)
    if isinstance(value, dict):
        rows = [f"{inner}{json.dumps(key, ensure_ascii=False)}: {tidy(each, indent + 2)}" for key, each in value.items()]
        return "{\n" + ",\n".join(rows) + f"\n{pad}}}"
    return "[\n" + ",\n".join(inner + tidy(each, indent + 2) for each in value) + f"\n{pad}]"


def record(path, wishes, results, pack, license_name, frames_per_second):
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    sheet = json.loads(text)
    plain = text.strip() == json.dumps(sheet, indent=2, ensure_ascii=False)          # keep the file's own style
    for wish in wishes:
        _, travel, steps = results[wish["name"]]
        clip = sheet.setdefault("clips", {}).setdefault(wish["name"], {})
        speed = round(travel * frames_per_second / steps / character_sheet.model_scale(sheet), 3) if wish["loops"] else 0
        clip["loops"] = wish["loops"]
        if "kind" in clip or not wish["loops"]:
            clip["kind"] = "loop" if wish["loops"] else "one_shot"
        if wish["motion"] == "root":
            clip.setdefault("ground_speed_m_s", 0.0)     # the character moves, not the floor
        elif speed > 0.05:
            if abs(clip.setdefault("ground_speed_m_s", speed) - speed) > 0.05 * speed:
                say(f"{wish['name']} LOOK: made for {speed} m/s in the game, the sheet says {clip['ground_speed_m_s']}")
        elif wish["loops"] and "ground_speed_m_s" not in clip:
            say(f"{wish['name']}: has no travel of its own; if it is a walk or run, set its ground_speed_m_s in the sheet")
        clip["motion"] = wish["motion"]
        clip["source"] = {"pack": pack, "clip": wish["library"], "license": license_name}
    with open(path + ".new", "w", encoding="utf-8") as handle:
        handle.write((json.dumps(sheet, indent=2, ensure_ascii=False) if plain else tidy(sheet)) + "\n")
    os.replace(path + ".new", path)


def run(sheet, library, clips, pack, license, out, map=None):  # noqa: A002
    retarget = load_retarget(SKILLS)
    check_paths(out, library, sheet)
    details, scene = character_sheet.load(sheet), bpy.context.scene
    if not pack.strip() or not license.strip():
        raise SystemExit("Name the pack and its license")
    wishes = read_wishes(clips, details)
    settings = character_sheet.check_settings(details)
    character = bpy.data.objects.get(settings["armature"])
    if character is None or character.type != "ARMATURE":
        raise SystemExit(f"No armature called {settings['armature']!r} in this file")
    before, frames = everything(), (scene.frame_start, scene.frame_end, scene.frame_current)
    data = character.animation_data_create()
    shown = data.action, data.action_slot, data.use_nla
    pose = {bone.name: bone.matrix_basis.copy() for bone in character.pose.bones}

    rig, actions = import_library(library)
    absent = sorted({wish["library"] for wish in wishes} - set(actions))
    if absent:
        raise SystemExit(f"Not in the library: {absent}. It has {sorted(actions)}")
    bone_map, parts = match_bones(retarget, character, rig, map)
    show_map(character, bone_map, parts)
    scale = stand_alike(character, rig, parts)
    corrections = rest_corrections(character, rig, parts)
    results = {wish["name"]: bring_in(retarget, character, rig, actions[wish["library"]], wish,
                                      bone_map, parts, corrections, scale) for wish in wishes}
    data.action, data.use_nla = shown[0], shown[2]
    if shown[0]:
        data.action_slot = shown[1]
    for bone in character.pose.bones:
        bone.matrix_basis = pose[bone.name]
    name_clips({name: result[0] for name, result in results.items()}, before)
    scene.frame_start, scene.frame_end = frames[:2]
    scene.frame_set(frames[2])
    if settings["follow"]:
        say("LOOK: cloth bones are at rest in these clips. Bake the follow rule into them")

    bpy.ops.wm.save_as_mainfile(filepath=out, copy=True, compress=True)
    record(sheet, wishes, results, pack, license, scene.render.fps / scene.render.fps_base)
    say(f"saved {out} with {sorted(results)}; sources recorded in {sheet}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json; the clips' sources are added to it")
    parser.add_argument("--library", required=True, help="absolute path of the pack's GLB")
    parser.add_argument("--clips", required=True, help="absolute path of the JSON list of clips")
    parser.add_argument("--pack", required=True, help="the pack's name, for the record")
    parser.add_argument("--license", required=True, help="the pack's license, for the record")
    parser.add_argument("--map", help="JSON of {our bone: library bone} that overrides the guessed map; null leaves a bone at rest")
    parser.add_argument("--out", required=True, help="absolute path of a new .blend")
    run(**vars(parser.parse_args(sys.argv[sys.argv.index("--") + 1:])))


if __name__ == "__main__":
    main()
