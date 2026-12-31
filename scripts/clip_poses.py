"""Small helpers for playing a character's clips. Needs Blender, but no other skill."""
import bpy
import numpy as np
from mathutils import Matrix, Vector


def find(name):
    if name not in bpy.data.actions:
        raise SystemExit(f"No clip {name!r} in this file; it has {sorted(bpy.data.actions.keys())}")
    return bpy.data.actions[name]


def show(armature, action):
    armature.animation_data_create().action = action
    if action.slots:
        armature.animation_data.action_slot = action.slots[0]


def show_alone(armature, action):
    """As show, with nothing left over from another clip on bones this one does not key."""
    for bone in armature.pose.bones:
        bone.matrix_basis = Matrix()
    show(armature, action)


def frames_of(action):
    start, end = action.frame_range
    return range(round(start), round(end) + 1)


def root_bone(armature):
    """The bone at the top of the body, which carries root motion."""
    return max((bone for bone in armature.data.bones if not bone.parent), key=lambda bone: len(bone.children_recursive)).name


def path_of(armature, action, bone, end="head"):
    """Where one end of a bone is on each frame, in the world."""
    show_alone(armature, action)
    places = []
    for frame in frames_of(action):
        bpy.context.scene.frame_set(frame)
        places.append(armature.matrix_world @ getattr(armature.pose.bones[bone], end))
    return places


def worn_by(armature):
    """Visible meshes that move with the armature: skins, and things parented to its bones."""
    def follows(thing):
        return any(m.type == "ARMATURE" and m.object == armature for m in thing.modifiers) or armature in ancestors(thing)

    def ancestors(thing):
        while thing.parent:
            thing = thing.parent
            yield thing
    return [thing for thing in bpy.context.scene.objects if thing.type == "MESH" and not thing.hide_render and follows(thing)]


def bounds(armature, action):
    """Lowest and highest corner of everything the character fills during a clip."""
    show_alone(armature, action)
    corners = []
    for frame in frames_of(action):
        bpy.context.scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        for thing in worn_by(armature):
            seen = thing.evaluated_get(graph)
            corners += [seen.matrix_world @ Vector(corner) for corner in seen.bound_box]
        corners += [armature.matrix_world @ bone.tail for bone in armature.pose.bones]
    corners = np.array(corners)
    return Vector(corners.min(0)), Vector(corners.max(0))
