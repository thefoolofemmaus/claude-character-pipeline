# Character sheet

One `character.json` per character, beside its sculpt script. `review_sheet.py` reads `height_m`, `head_center` and `head_height_m`; the measuring tools read `checks`, `clips` and the two heights. The rest is for whoever continues the work.

```json
{
  "name": "",
  "route": "human",
  "stage": "brief",
  "who": "Age, work, history, manner. Two or three sentences from the project's own writing.",
  "one_look": "What a player says after one glance.",
  "must_keep": ["features the game or story already relies on"],
  "avoid": ["the cliche this could slide into"],
  "height_m": 1.75,
  "game_height_m": 1.75,
  "head_center": [0, -0.015, 1.63],
  "head_height_m": 0.25,
  "closest_view_m": 1.2,
  "triangle_budget": 25000,
  "texture_budget": "2048 body, 1024 head",
  "base_mesh": "path, or null for the creature route",
  "skeleton": "which one, its rest pose, and what code depends on it",
  "game": {
    "activities": ["what the character is seen doing, and where"],
    "moves_at_m_s": 1.2,
    "depends_on_old_model": ["code, bone names and tests that will notice a change"]
  },
  "checks": {
    "armature": "Armature",
    "layers": ["LowSkin:LowShirt", "LowTrousers:LowSkirt:0.12"],
    "follow": "cloth_rig.py",
    "cloth": "LowSkirt",
    "legs": ["LowTrousers"],
    "cloth_reach_m": 0.12,
    "soles": ["LowBoots"],
    "keep_apart": ["LowSkin:LowSkirt", "LowSkin:LowTrousers"]
  },
  "clips": {
    "Walk": {"loops": true, "ground_speed_m_s": 1.2, "contact": {"left": [0.5, 0.6], "right": [0.0, 0.6]}},
    "Idle": {"loops": true, "ground_speed_m_s": 0.0},
    "Slash": {"kind": "one_shot", "motion": "root", "weapon_bone": "hand_r", "start_pose": "Idle", "end_pose": "Idle",
              "phases": {"windup": 8, "hit_start": 10, "hit_end": 13, "recovery": 24}}
  },
  "approvals": {"sculpt": null, "textures": null, "posed_rig": null, "clips": null}
}
```

**`checks`** (leave out what does not apply):

- `layers`: `INNER:OUTER` pairs for the bend test, with an optional gap in metres for cloth that hangs clear
- `follow`: a file beside the sheet with `follow(armature)`, which settles cloth bones on the posed legs
- `cloth`, `legs`, `cloth_reach_m`: the hanging piece, what is under it, and how far it may stand off
- `soles`: meshes that touch the floor; the character's left is +X
- `keep_apart`: pairs whose faces must never cut into each other during a clip. List a held weapon against the head, hair, chest and legs, and a sheath against the hands and legs: library clips were made for empty hands

**`clips`** are named as in the Blender file, and the last frame of a loop repeats the first. `ground_speed_m_s` is measured in the game; the tools convert it by `height_m / game_height_m`. `contact` gives each foot's landing moment and time on the floor, both as shares of the cycle. A limp is simply a shorter share on one side. `library_clips.py` adds `motion` (`in_place` or `root`) and `source` (`pack`, `clip`, `license`) to the clips it brings in; keep them, for credits and for bringing the clip in again.

Optional in a clip:

- `kind`: `loop` (default) or `one_shot`, for attacks, dodges and falls
- `motion`: `in_place` (default) or `root`, if the root bone carries the character. The floor then stays still and `ground_speed_m_s` is not used
- `phases`: all four, as frame numbers in the Blender file. `windup` is the weapon fully drawn back, `hit_start` and `hit_end` are the first and last frame that can hurt, `recovery` is when the character may act again
- `weapon_bone`: the hand, or a weapon bone; its tip is measured
- `start_pose`, `end_pose`: the clip whose first frame this one should match, so they blend

Stages: `brief`, `blockout`, `sculpt`, `game_mesh`, `bake`, `rig`, `clips`, `engine`, `done`. Record approvals as dates. Budgets follow from the closest view: someone the player talks to at arm's length earns several times the triangles of a passer-by, mostly in the head and hands.

Include hats and tall hair in `head_height_m`, tails and horns in the framing height. Set them once, at the blockout; changing them breaks comparison between stages.
