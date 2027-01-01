"""Checks for sculpt_brushes.py. Exits 1 if any fail.

blender -b --factory-startup --python-exit-code 1 -P test_sculpt_brushes.py [-- /other/folder/with/the/library]
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
FOLDER = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.path.join(HERE, "..", "scripts")
sys.path.insert(0, FOLDER)
sys.dont_write_bytecode = True
import sculpt_brushes as brush  # noqa: E402

MOVED = Matrix.Translation((5, -2, 1)) @ Matrix.Rotation(0.7, 4, "Z") @ Matrix.Scale(1.5, 4)
failures = []


def check(label, passed):
    print("CHECK", "ok  " if passed else "FAIL", label)
    if not passed:
        failures.append(label)


def fresh_armature(matrix=Matrix()):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    armature = bpy.data.objects.new("Rig", bpy.data.armatures.new("Rig"))
    bpy.context.scene.collection.objects.link(armature)
    brush.select_only(armature)
    bpy.ops.object.mode_set(mode="EDIT")
    bone = armature.data.edit_bones.new("bone")
    bone.head, bone.tail = (0, 0, 0), (0, 0, 1)
    bpy.ops.object.mode_set(mode="OBJECT")
    armature.matrix_world = matrix
    bpy.context.view_layer.update()
    return armature


def panel(name="Panel"):
    across, up = np.meshgrid(np.linspace(-1, 1, 5), np.linspace(0, 1, 4))
    return brush.sheet(name, np.stack([across, np.zeros_like(across), up], axis=-1))


def shown_points(thing):
    bpy.context.view_layer.update()
    evaluated = thing.evaluated_get(bpy.context.evaluated_depsgraph_get())
    points = np.array([evaluated.matrix_world @ v.co for v in evaluated.to_mesh().vertices])
    evaluated.to_mesh_clear()
    return points


def raise_bone(armature):
    """One metre along the bone, which is up."""
    armature.pose.bones["bone"].location = (0, 1, 0)
    bpy.context.view_layer.update()


def rig_modifiers(thing):
    return [m for m in thing.modifiers if m.type == "ARMATURE"]


def check_rig_survives(label, change):
    armature = fresh_armature()
    source = panel()
    brush.bind_rigid(source, armature, "bone")
    raise_bone(armature)
    thing = change(source, armature)
    check(f"{label}: pose is not baked in", abs(brush.read_points(thing)[:, 2].min()) < 0.05)
    check(f"{label}: armature stays live", len(rig_modifiers(thing)) == 1)
    if label == "fuse":                             # remeshing discards weights, so give them back
        brush.bind_rigid(thing, armature, "bone")
    brush.bind(thing, armature)
    check(f"{label}: 1 m of bone moves it 1 m after rebinding", abs(shown_points(thing)[:, 2].min() - 1) < 0.05)


def subdivided_copy(source, _armature):
    part = brush.copy_part(source, "Part", lambda center: True)
    brush.subdivide(part, 1)
    return part


def reweighted(source, armature):
    thing = panel("Follower")
    brush.bind_rigid(thing, armature, "bone")
    brush.bind_like(thing, source, armature)
    return thing


def fused(_source, armature):
    block = brush.loft("Block", [brush.ring((0, 0, z), (1, 0, 0), (0, 1, 0), .5, .5, 12) for z in (0, .5, 1)])
    brush.bind_rigid(block, armature, "bone")
    return brush.fuse("Fused", [block], 0.04, 0)


def check_binding_keeps_place():
    binders = {"bind": lambda thing, rig, _: brush.bind(thing, rig),
               "bind_rigid": lambda thing, rig, _: brush.bind_rigid(thing, rig, "bone"),
               "bind_like": lambda thing, rig, source: brush.bind_like(thing, source, rig)}
    for name, binder in binders.items():
        for place in (Matrix(), Matrix.Translation((0.3, 0, 0.2))):
            armature = fresh_armature(MOVED)
            source, thing = panel("Source"), panel()
            brush.bind_rigid(source, armature, "bone")
            thing.matrix_world = place              # deliberately no update before binding
            expected = brush.read_points(thing) + np.array(place.translation)
            binder(thing, armature, source)
            binder(thing, armature, source)         # binding twice must not drift either
            check(f"{name}: stays put, mesh at {tuple(round(v, 1) for v in place.translation)}",
                  np.abs(shown_points(thing) - expected).max() < 1e-4)


def check_light_mesh_keeps_place():
    armature = fresh_armature(MOVED)
    source = panel()
    source.matrix_world = Matrix.Translation((0, 0, 2))
    brush.bind_rigid(source, armature, "bone")
    source.data.materials.append(bpy.data.materials.new("Plain"))
    before = shown_points(source)
    low = brush.lighter(source, "Low", ((1, 1),))
    brush.bind(low, armature)
    check("lighter: low mesh lands on its sculpt", np.abs(shown_points(low) - before).max() < 1e-4)


def bad_edges(thing):
    """Edges that do not have exactly two faces, and edges whose two faces run the same way round."""
    directions = {}
    for face in thing.data.polygons:
        corners = list(face.vertices)
        for a, b in zip(corners, corners[1:] + corners[:1]):
            directions.setdefault((min(a, b), max(a, b)), []).append(a < b)
    counts = list(directions.values())
    return sum(len(d) != 2 for d in counts), sum(len(d) == 2 and d[0] == d[1] for d in counts)


def check_light_shells_are_closed():
    """A thick sheet stays one closed solid in the low mesh, whether or not it goes all the way round."""
    turn = np.linspace(0, 2 * np.pi, 16, endpoint=False)
    band = np.stack([np.stack([np.cos(turn), np.sin(turn), np.full(16, z)], 1) for z in np.linspace(0, 1, 7)])
    across, up = np.meshgrid(np.linspace(-1, 1, 9), np.linspace(0, 1, 7))
    flat = np.stack([across, 0.2 * across ** 2, up], axis=-1)
    for name, grid, closed in (("band", band, True), ("panel", flat, False)):
        for choice in ((1, 1), (2, 2), (3, 4), (6, 2)):
            bpy.ops.wm.read_factory_settings(use_empty=True)
            source = brush.sheet("Source", grid, 0.05, closed)
            source.data.materials.append(bpy.data.materials.new("Plain"))
            low = brush.lighter(source, "Low", (choice,))
            check(f"lighter, thick {name}, steps {choice}: closed and wound one way", bad_edges(low) == (0, 0))


def check_thinning_leaves_no_doubles():
    """A thin lock can collapse flat onto itself, which leaves two faces on the same corners."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    locks = [brush.tube("Lock", [(x * .05, 0, z) for z in np.linspace(0, 1, 12)], 0.02, 4) for x in range(6)]
    source = brush.join("Source", locks)
    source.data.materials.append(bpy.data.materials.new("Plain"))
    low = brush.fewer(source, "Low", 20)
    corners = [frozenset(face.vertices) for face in low.data.polygons]
    check("fewer: no face is there twice", len(corners) > 0 and len(set(corners)) == len(corners))


def check_tubes():
    paths = {"reported path": [(0, 0, 0), (0, 1, 0), (0, 1, 1), (1, 1, 1)],
             "straight x": [(0, 0, 0), (1, 0, 0), (2, 0, 0)], "straight z": [(0, 0, 0), (0, 0, 1), (0, 0, 2)],
             "turns onto x": [(0, 0, 0), (0, 0, 1), (0, 0, 2), (1, 0, 2), (2, 0, 2), (3, 0, 2)],
             "doubles back": [(0, 0, 0), (0, 0, 1), (0, 0, 0), (0, 0, -1)],
             "repeated point": [(0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 1, 0)],
             "coil": [(np.cos(a), np.sin(a), a * 0.1) for a in np.linspace(0, 12, 60)]}
    for name, path in paths.items():
        with np.errstate(all="raise"):
            try:
                points = brush.read_points(brush.tube("Tube", path, 0.1, 8)).reshape(len(path), 8, 3)
            except FloatingPointError:
                check(f"tube, {name}: finite", False)
                continue
        round_enough = np.abs(np.linalg.norm(points - np.array(path, float)[:, None], axis=2) - 0.1).max() < 1e-5
        check(f"tube, {name}: finite", bool(np.isfinite(points).all()))
        check(f"tube, {name}: every ring is round", bool(round_enough))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    coil = brush.read_points(brush.tube("Tube", paths["coil"], 0.1, 8)).reshape(60, 8, 3)
    spokes = (coil - np.array(paths["coil"])[:, None])[:, 0] / 0.1
    check("tube, coil: rings do not flip or twist", float((spokes[1:] * spokes[:-1]).sum(axis=1).min()) > 0.9)


check_rig_survives("subdivide", subdivided_copy)
check_rig_survives("bind_like", reweighted)
check_rig_survives("fuse", fused)
check_binding_keeps_place()
check_light_mesh_keeps_place()
check_light_shells_are_closed()
check_thinning_leaves_no_doubles()
check_tubes()
print("CHECKS failed:", len(failures))
sys.exit(1 if failures else 0)
