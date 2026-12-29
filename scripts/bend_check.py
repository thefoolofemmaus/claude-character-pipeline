"""Pose a skinned character hard and measure what breaks.

blender -b game.blend --python-exit-code 1 -P bend_check.py -- --armature Armature \
    --layers LowSkin:LowShirt LowTrousers:LowSkirt --save /abs/bend.blend
  or, with the names kept in the character sheet:  -- --sheet /abs/character.json --save /abs/bend.blend

Uses the poses of blender-character-rigging's stress_poses and adds standing and
seated. Reports, per pose: edges stretched or crushed against the rest pose, and
inner-layer vertices that came through the layer over them. Numbers find places
to look; the pictures decide. Characters face -Y with Z up.
"""
import argparse
import importlib.util
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS = [os.path.join(HERE, "..", "..", "blender-character-rigging", "scripts"),
          os.path.expanduser("~/.claude/skills/blender-character-rigging/scripts")]
sys.path[:0] = [path for path in SKILLS if os.path.isdir(path)]
sys.dont_write_bytecode = True
sys.path.insert(0, HERE)
import character_sheet  # noqa: E402
import stress_poses  # noqa: E402

NAMES = {1: "rest", 10: "arms raised", 20: "elbows 130", 30: "knee lift", 40: "crouch",
         50: "twist and head turn", 60: "standing", 70: "seated",
         80: "stride, left leg forward", 90: "stride, right leg forward", 100: "mid-step", 110: "long stride"}
ARMS_DOWN = [("upper_arm", "L", (0, 1, 0), 73), ("upper_arm", "R", (0, 1, 0), -73)]
EXTRA = {
    60: [("upper_arm", "L", (0, 1, 0), 73), ("upper_arm", "R", (0, 1, 0), -73),
         ("forearm", "L", (1, 0, 0), -16), ("forearm", "R", (1, 0, 0), -16)],
    70: [("thigh", "L", (1, 0, 0), -88), ("thigh", "R", (1, 0, 0), -88),
         ("shin", "L", (1, 0, 0), 88), ("shin", "R", (1, 0, 0), 88),
         ("upper_arm", "L", (0, 1, 0), 73), ("upper_arm", "R", (0, 1, 0), -73),
         ("forearm", "L", (1, 0, 0), -80), ("forearm", "R", (1, 0, 0), -80)],
    80: ARMS_DOWN + [("thigh", "L", (1, 0, 0), -30), ("shin", "L", (1, 0, 0), 6),
                     ("thigh", "R", (1, 0, 0), 18), ("shin", "R", (1, 0, 0), 14)],
    90: ARMS_DOWN + [("thigh", "R", (1, 0, 0), -30), ("shin", "R", (1, 0, 0), 6),
                     ("thigh", "L", (1, 0, 0), 18), ("shin", "L", (1, 0, 0), 14)],
    100: ARMS_DOWN + [("thigh", "R", (1, 0, 0), -32), ("shin", "R", (1, 0, 0), 58)],
    110: ARMS_DOWN + [("thigh", "L", (1, 0, 0), -48), ("shin", "L", (1, 0, 0), 25),
                      ("thigh", "R", (1, 0, 0), 28), ("shin", "R", (1, 0, 0), 20)],
}


def load_follower(path):
    """A character's own file with follow(armature): settles cloth bones on the posed body."""
    if not path:
        return lambda armature: None
    details = importlib.util.spec_from_file_location("follower", path)
    module = importlib.util.module_from_spec(details)
    details.loader.exec_module(module)
    return module.follow


def key_bones(armature, frame):
    for bone in armature.pose.bones:
        for path in ("location", "rotation_quaternion", "rotation_euler", "scale"):
            bone.keyframe_insert(path, frame=frame)


def settle_first_poses(armature, follow):
    """stress_poses keyed these without knowing about cloth bones."""
    for frame in [f for f in NAMES if f not in EXTRA]:
        bpy.context.scene.frame_set(frame)
        follow(armature)
        key_bones(armature, frame)


def add_extra_poses(armature, follow):
    bpy.context.view_layer.objects.active = armature
    bpy.ops.object.mode_set(mode="POSE")
    for frame, moves in EXTRA.items():
        bpy.context.scene.frame_set(frame)
        for bone in armature.pose.bones:
            bone.matrix_basis = Matrix()
        for role, side, axis, degrees in moves:
            stress_poses._rotate(armature, stress_poses._find(armature, role, side), axis, degrees)
        follow(armature)
        key_bones(armature, frame)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.scene.frame_end = max(EXTRA)


def posed(thing):
    """World positions, faces and normals as deformed on the current frame."""
    evaluated = thing.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    points = np.empty(len(mesh.vertices) * 3)
    mesh.vertices.foreach_get("co", points)
    normals = np.empty(len(mesh.vertices) * 3)
    mesh.vertex_normals.foreach_get("vector", normals)
    faces = [tuple(p.vertices) for p in mesh.polygons]
    evaluated.to_mesh_clear()
    matrix = np.array(thing.matrix_world)
    turn = matrix[:3, :3].T
    return points.reshape(-1, 3) @ turn + matrix[:3, 3], faces, normals.reshape(-1, 3) @ turn


def edge_pairs(thing):
    pairs = np.empty(len(thing.data.edges) * 2, dtype=int)
    thing.data.edges.foreach_get("vertices", pairs)
    return pairs.reshape(-1, 2)


def edge_lengths(points, pairs):
    return np.linalg.norm(points[pairs[:, 0]] - points[pairs[:, 1]], axis=1)


def hits(tree, point, direction, reach):
    return tree.ray_cast(point + direction * 1e-5, direction, reach)[0] is not None


def covered(inner, outer, reach):
    """Inner vertices with the outer layer just in front of them."""
    tree = BVHTree.FromPolygons(outer[0].tolist(), outer[1])
    return {i for i, (point, normal) in enumerate(zip(inner[0], inner[2]))
            if hits(tree, Vector(point), Vector(normal), reach)}


def poking_through(inner, outer, was_covered, reach):
    """Vertices covered at rest that now have the outer layer just behind them, not in front."""
    tree = BVHTree.FromPolygons(outer[0].tolist(), outer[1])
    found = []
    for index in was_covered:
        point, normal = Vector(inner[0][index]), Vector(inner[2][index])
        if not hits(tree, point, normal, reach * 4) and hits(tree, point, -normal, reach):
            found.append(index)
    return found


def weight_problems(things):
    problems = {}
    for thing in things:
        sums = [sum(g.weight for g in v.groups) for v in thing.data.vertices]
        most = max(len(v.groups) for v in thing.data.vertices)
        wrong = sum(abs(total - 1) > 0.01 for total in sums)
        if wrong or most > 4:
            problems[thing.name] = {"not_summing_to_one": wrong, "most_bones": most}
    return problems


def read_layers(texts, usual_reach):
    """Pairs of layer names, and how far apart each pair may hang and still count as covered."""
    fields = [text.split(":") for text in texts]
    reach = {(inner, outer): float(rest[0]) if rest else usual_reach for inner, outer, *rest in fields}
    return list(reach), reach


def fill_from_sheet(options):
    """Arguments win; the sheet supplies the rest."""
    settings = character_sheet.check_settings(character_sheet.load(options.sheet) if options.sheet else {})
    for name in vars(options):
        if getattr(options, name) is None and name in settings:
            setattr(options, name, settings[name])
    return options


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", help="character.json whose `checks` fill in whatever is not given here")
    parser.add_argument("--armature")
    parser.add_argument("--layers", nargs="*", help="INNER:OUTER pairs; INNER:OUTER:0.12 for cloth that hangs up to 0.12 m clear")
    parser.add_argument("--reach", type=float, default=0.03)
    parser.add_argument("--follow", help="absolute path of a file with follow(armature), for cloth bones")
    parser.add_argument("--save", help="absolute path for the posed copy")
    options = fill_from_sheet(parser.parse_args(sys.argv[sys.argv.index("--") + 1:]))
    armature = bpy.data.objects[options.armature]
    found = stress_poses.run(armature=options.armature)
    follow = load_follower(options.follow)
    settle_first_poses(armature, follow)
    add_extra_poses(armature, follow)
    skins = [o for o in bpy.context.scene.objects if o.type == "MESH"
             and any(m.type == "ARMATURE" for m in o.modifiers)]
    pairs = {thing.name: edge_pairs(thing) for thing in skins}
    layers, reach = read_layers(options.layers, options.reach)
    rest, under = {}, {}
    report = {"missing_roles": found["missing_roles"], "weights": weight_problems(skins), "poses": {}}
    for frame, label in NAMES.items():
        bpy.context.scene.frame_set(frame)
        shapes = {thing.name: posed(thing) for thing in skins}
        if frame == 1:
            rest = {name: edge_lengths(shape[0], pairs[name]) for name, shape in shapes.items()}
            under = {pair: covered(shapes[pair[0]], shapes[pair[1]], reach[pair]) for pair in layers}
            report["covered_at_rest"] = {f"{a}:{b}": len(v) for (a, b), v in under.items()}
            continue
        edges = {}
        for name, (points, _, _) in shapes.items():
            ratio = edge_lengths(points, pairs[name]) / np.maximum(rest[name], 1e-6)
            stretched, crushed = int((ratio > 1.8).sum()), int((ratio < 0.35).sum())
            if stretched or crushed:
                worst = points[pairs[name][int(ratio.argmax())][0]]
                edges[name] = {"stretched": stretched, "crushed": crushed, "of": len(ratio),
                               "worst": round(float(ratio.max()), 2), "at": [round(float(v), 2) for v in worst]}
        poke = {f"{a}:{b}": len(poking_through(shapes[a], shapes[b], under[a, b], reach[a, b])) for a, b in layers}
        through = {pair: count for pair, count in poke.items() if count}
        report["poses"][f"{frame} {label}"] = {"edges": edges, "poking_through": through}
    for label, pose in report["poses"].items():
        print("BEND", label)
        for name, edge in pose["edges"].items():
            print("BEND   ", name, json.dumps(edge))
        print("BEND    poking through:", json.dumps(pose["poking_through"]))
    print("BEND", json.dumps({key: value for key, value in report.items() if key != "poses"}))
    if options.save:
        bpy.ops.wm.save_as_mainfile(filepath=options.save, copy=True, compress=True)


if __name__ == "__main__":
    main()
