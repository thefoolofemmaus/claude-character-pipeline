"""Walk a skinned character through one plain cycle and watch hanging cloth, before any clip exists.

blender -b game.blend --python-exit-code 1 -P walk_check.py -- --armature Armature \
    --follow /abs/cloth_rig.py --cloth LowSkirt --legs LowTrousers
  or, with the names kept in the character sheet:  -- --sheet /abs/character.json

Still poses miss cloth that snaps between them. Reports the fastest cloth vertex per
frame beside the fastest leg vertex, and leg vertices that came through the cloth. A jump
from nearly still to top speed in one frame is worth a look; faster than the knee is a
pop. Characters face -Y with Z up. For finished clips use clip_check.py.
"""
import argparse
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import bend_check  # noqa: E402
import stress_poses  # noqa: E402  (bend_check adds its folder to the path)

SIDES = (("L", 0.0, 73), ("R", math.pi, -73))      # name, place in the cycle, arm lowered


def pose_step(armature, turn):
    for bone in armature.pose.bones:
        bone.matrix_basis = Matrix()
    for side, offset, arm in SIDES:
        phase = turn + offset
        thigh = 6 + 26 * math.sin(phase)
        knee = 6 + 50 * max(0.0, math.cos(phase)) ** 2
        for role, axis, degrees in (("thigh", (1, 0, 0), -thigh), ("shin", (1, 0, 0), knee),
                                    ("upper_arm", (0, 1, 0), arm)):
            stress_poses._rotate(armature, stress_poses._find(armature, role, side), axis, degrees)


def fastest(frames):
    """Largest vertex movement into each frame, in mm, with the cycle closed."""
    return [float(np.linalg.norm(now - before, axis=1).max()) * 1000
            for before, now in zip([frames[-1]] + frames[:-1], frames)]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", help="character.json whose `checks` fill in whatever is not given here")
    parser.add_argument("--armature")
    parser.add_argument("--follow", help="absolute path of a file with follow(armature)")
    parser.add_argument("--cloth")
    parser.add_argument("--legs", nargs="+")
    parser.add_argument("--reach", dest="cloth_reach_m", type=float)
    parser.add_argument("--frames", type=int, default=32)
    options = bend_check.fill_from_sheet(parser.parse_args(sys.argv[sys.argv.index("--") + 1:]))
    if not options.cloth or not options.legs:
        raise SystemExit("Name the cloth and the legs under it, here or in the sheet")
    armature, cloth = bpy.data.objects[options.armature], bpy.data.objects[options.cloth]
    legs = [bpy.data.objects[name] for name in options.legs]
    follow = bend_check.load_follower(options.follow)
    bpy.context.view_layer.objects.active = armature
    at_rest = bend_check.posed(cloth)
    under = [bend_check.covered(bend_check.posed(leg), at_rest, options.cloth_reach_m) for leg in legs]
    bpy.ops.object.mode_set(mode="POSE")
    cloth_frames, leg_frames, through = [], [], []
    for frame in range(options.frames):
        pose_step(armature, 2 * math.pi * frame / options.frames)
        follow(armature)
        bpy.context.view_layer.update()
        shape, leg_shapes = bend_check.posed(cloth), [bend_check.posed(leg) for leg in legs]
        cloth_frames.append(shape[0])
        leg_frames.append(np.vstack([leg[0] for leg in leg_shapes]))
        through.append(sum(len(bend_check.poking_through(leg, shape, hidden, options.cloth_reach_m))
                           for leg, hidden in zip(leg_shapes, under)))
    print("WALK cloth mm per frame:", [round(speed) for speed in fastest(cloth_frames)])
    print(f"WALK fastest cloth {max(fastest(cloth_frames)):.0f} mm, fastest leg {max(fastest(leg_frames)):.0f} mm")
    print("WALK poking through:", through)


if __name__ == "__main__":
    main()
