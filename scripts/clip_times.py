"""Write <character>_clips.json beside an exported GLB, so a game can read lengths and hit timing.

blender -b animated.blend --python-exit-code 1 -P clip_times.py -- --sheet /abs/character.json --glb /abs/character.glb

Run it on the .blend the GLB was exported from, after every export. Times are seconds from the start of the clip.
They are compared with the GLB, because a hit time that is off by a few frames is hard to notice in the game.
"""
import argparse
import json
import os
import struct
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
import character_sheet  # noqa: E402
import clip_poses  # noqa: E402


def spans_in(path):
    """{clip: (first key, last key)} in seconds, read from the GLB itself."""
    with open(path, "rb") as handle:
        header = handle.read(20)
        if len(header) < 20 or header[:4] != b"glTF":
            raise SystemExit(f"{path} is not a GLB")
        content = json.loads(handle.read(struct.unpack("<I", header[12:16])[0]))
    spans = {}
    for clip in content.get("animations", []):
        times = [content["accessors"][sampler["input"]] for sampler in clip["samplers"]]
        spans[clip.get("name")] = min(each["min"][0] for each in times), max(each["max"][0] for each in times)
    return spans


def describe(sheet, name, frames_per_second):
    clip, frames = character_sheet.clip_settings(sheet, name), clip_poses.frames_of(clip_poses.find(name))
    problems = character_sheet.phase_problems(clip, frames[0], frames[-1])
    if problems:
        raise SystemExit(f"Clip {name!r}: " + "; ".join(problems))
    about = {"length_s": round((frames[-1] - frames[0]) / frames_per_second, 4), "loop": clip["loops"], "motion": clip["motion"]}
    if clip["phases"]:
        about["phases_s"] = {phase: round((clip["phases"][phase] - frames[0]) / frames_per_second, 4) for phase in character_sheet.PHASES}
    return about


def write(sheet, glb):
    scene = bpy.context.scene
    rate, spans, clips = scene.render.fps / scene.render.fps_base, spans_in(glb), {}
    for name in sheet.get("clips", {}):
        if name not in spans:
            print(f"TIMES {name} LOOK: not in the GLB, so left out")
            continue
        about, (first, last) = describe(sheet, name, rate), spans[name]
        if first > 0.5 / rate:
            raise SystemExit(f"{name} starts at {first:.3f} s in the GLB. Export with export_anim_slide_to_zero")
        if abs(last - about["length_s"]) > 0.5 / rate:
            raise SystemExit(f"{name} lasts {last:.3f} s in the GLB but {about['length_s']:.3f} s here. Export it again")
        clips[name] = about
        print(f"TIMES {name}: {json.dumps(about)}")
    out = os.path.splitext(glb)[0] + "_clips.json"
    with open(out, "w", encoding="utf-8") as handle:
        json.dump({"clips": clips}, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print("TIMES", out)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sheet", required=True, help="absolute path of character.json")
    parser.add_argument("--glb", required=True, help="absolute path of the exported GLB; its name gives the file name")
    options = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    write(character_sheet.load(options.sheet), options.glb)


if __name__ == "__main__":
    main()
