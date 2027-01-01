"""Read a character.json for the checking tools, with no Blender needed.

Names of meshes, cloth and clips live in the character's own sheet, never in a tool.
"""
import json
import os

KINDS, MOTIONS = ("loop", "one_shot"), ("in_place", "root")
PHASES = ("windup", "hit_start", "hit_end", "recovery")
CLOTH_REACH = 0.12                           # how far hanging cloth may stand off a leg and still cover it


def load(path):
    with open(path, encoding="utf-8") as handle:
        sheet = json.load(handle)
    sheet["folder"] = os.path.dirname(os.path.abspath(path))
    return sheet


def check_settings(sheet):
    """The sheet's `checks`, with every key present and file names made absolute."""
    settings = {"armature": "Armature", "layers": [], "follow": None, "cloth": None, "legs": [],
                "cloth_reach_m": CLOTH_REACH, "soles": [], "keep_apart": []}
    unknown = set(sheet.get("checks", {})) - set(settings)
    if unknown:
        raise SystemExit(f"Unknown keys in checks: {sorted(unknown)}")
    settings.update(sheet.get("checks", {}))
    if settings["follow"]:
        settings["follow"] = os.path.join(sheet["folder"], settings["follow"])
    return settings


def clip_settings(sheet, name):
    clips = sheet.get("clips", {})
    if name not in clips:
        raise SystemExit(f"No clip {name!r} in the sheet; it lists {sorted(clips)}")
    clip = {"kind": "loop", "motion": "in_place", "ground_speed_m_s": 0.0, "contact": {}, "phases": {},
            "weapon_bone": None, "start_pose": None, "end_pose": None, **clips[name]}
    clip.setdefault("loops", clip["kind"] == "loop")     # a sheet without `kind` may still say loops: false
    if clip["kind"] not in KINDS or clip["motion"] not in MOTIONS:
        raise SystemExit(f"Clip {name!r}: kind must be one of {KINDS} and motion one of {MOTIONS}")
    if clip["kind"] == "one_shot" and clip["loops"]:
        raise SystemExit(f"Clip {name!r} is a one_shot, so it cannot have loops: true")
    if clip["phases"] and set(clip["phases"]) != set(PHASES):
        raise SystemExit(f"Clip {name!r}: phases needs exactly {PHASES}, as frame numbers")
    return clip


def phase_problems(clip, first, last):
    """What is wrong with a clip's phases, given its first and last frame. Empty if they are good or not given."""
    if not clip["phases"]:
        return []
    frames = [clip["phases"][phase] for phase in PHASES]
    problems = []
    if not frames[0] < frames[1] <= frames[2] < frames[3]:
        problems.append("phases are out of order: " + ", ".join(f"{p} {f}" for p, f in zip(PHASES, frames)))
    outside = [phase for phase, frame in zip(PHASES, frames) if not first <= frame <= last]
    if outside:
        problems.append(f"{', '.join(outside)} outside the clip, which runs from {first} to {last}")
    return problems


def model_scale(sheet):
    """Metres in the model for each metre in the game."""
    return sheet["height_m"] / sheet.get("game_height_m", sheet["height_m"])


def travel_per_frame(sheet, name, frames_per_second):
    """How far the floor slides back each frame, in model metres. With root motion it stays where it is."""
    clip = clip_settings(sheet, name)
    if clip["motion"] == "root":
        return 0.0
    return clip["ground_speed_m_s"] * model_scale(sheet) / frames_per_second
