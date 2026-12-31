---
name: character-pipeline
description: Take a person or creature from an idea to a rigged, game-ready model in Blender by staged gates - brief, blockout, sculpt, game mesh, UV and bake, rig, looping clips, engine test. Use when asked to design, sculpt, model, animate, replace or improve a game character, NPC, creature or hero, or to resume one that has a character.json. Directs the blender-* skills; for a single step on an existing character use that skill alone.
---

# Character pipeline

Get the shape right while changes are cheap. Each stage ends in a saved file, a review sheet from the same cameras, and a gate. A character that fails a gate goes back to the stage that caused it; do not hide a sculpt problem with a normal map or a topology problem with weights.

## Start or resume

Look for the character's `character.json`. If there is one, read it and continue from `stage`. Otherwise read what the project says about the character (story, dialogue, current model in the game) and write one from [the template](references/character-sheet.md). Settle facts from the project before asking the user.

**Scout the game before designing.** Read the code, schedules and tests that touch the character, and record in `game`:

- where they go and what they do there: stand, sit, climb, carry, talk. Build and test for those, and do not spend rounds on a pose they never take
- how fast they really move. If their own pace should differ, settle that now, because the walk is made for one speed
- how close and in what light the player sees them
- which code, bone names, attached parts and tests depend on the old model, and whether it has any animation to match

Then choose a route:

| Route | For | Sculpt on | Game mesh comes from |
|---|---|---|---|
| **human** | People and near-people who share a skeleton | Subdivided copy of the project's base body | The base body's own vertices, read back out of the sculpt |
| **creature** | Anything with its own anatomy | Fused masses (voxel remesh) | Retopology with planned loops |

Prefer **human** whenever a decent base body exists. It keeps eye and mouth loops, the skeleton, its bone names and most weights, so existing animation and code still work. Check the base first: weld it and count quads, holes and loops with a wire sheet.

## Stages and gates

| # | Stage | Leave with | Gate |
|---|---|---|---|
| 1 | Brief | `character.json` | One sentence describing the character at 10 m; budgets, closest view, activities and speed stated |
| 2 | Blockout | Big masses only | Silhouette sheet reads as this character and nobody else |
| 3 | Sculpt | High mesh, simple colors | Clay and color sheets, body and face. **User approves** |
| 4 | Game mesh | Low mesh, wire sheet | Silhouette matches the sculpt; loops at joints, eyes and mouth; **quick bend test passes before any UV work** |
| 5 | UV and bake | Texture set | Low mesh beside sculpt in the same views; no seams or skewed detail at the closest view. **User approves** |
| 6 | Rig | Bound mesh, stress poses | Arms raised, elbows 120°, crouch, head turned, and every pose the brief lists; weights sum to 1, at most 4 per vertex. **User approves** |
| 7 | Clips | Looping and one-shot clips, a film of each, a contact sheet of each attack | `clip_check.py` clean or each LOOK line explained; films watched. **User approves** |
| 8 | Engine | Imported character | Seen in the game's own light and camera, standing, moving and close up; project tests pass |

Stop at each approval and show the sheets. Update `stage` and `approvals` in the character sheet. Stages 4 to 8 are detailed in [game mesh to engine](references/game-mesh-to-engine.md); read it on reaching stage 4. Clips may be built by hand or brought in from an animation pack with `library_clips.py`; both pass the same gate. For a Godot project also read [Godot notes](references/godot.md) at stage 7. Putting the character into the game changes the project, so get the user's go-ahead for stage 8 itself.

## Review sheets

```bash
blender -b character.blend --python-exit-code 1 -P scripts/review_sheet.py -- \
  --sheet /abs/character.json --out /abs/face_clay.png --mode clay --set face
```

`--mode clay|color|silhouette|wire`, `--set body|face|focus` (`--focus X Y Z SPAN` for a hand or a joint), `--frame N` for a pose, `--objects` to isolate. Cameras come from the character sheet, so stages compare picture against picture. Each sheet is its own process and a million-triangle sculpt needs over a gigabyte of graphics memory, so check what is free (`nvidia-smi`), run at most two at once and give each a time limit. A starved render hangs without an error. Check the file time before trusting a sheet.

**Open every sheet and look.** Write down what is wrong in all six views, group it by cause, then fix the group in one pass. Expect three to five rounds on a sculpt. Clay shows form, color shows character; a face can pass one and fail the other.

`scripts/compare_sheets.py` compares two silhouette sheets view by view and paints what was lost or gained.

Use absolute paths. A Flatpak Blender ignores the working directory and has a private `/tmp`, so keep its files elsewhere.

## Measuring tools

| Script | When | Answers |
|---|---|---|
| `bend_check.py` | Before UVs, and after any weight change | Do joints, clothes and weights survive hard poses? |
| `walk_check.py` | As soon as cloth has bones | Does hanging cloth snap or let a leg through between poses? |
| `clip_check.py` | On every finished clip | Do feet slide or sink, does it loop, does a joint snap, do hands or legs cut the clothes? |
| `film_clip.py` | On every finished clip | Does it look right over a floor moving at the real speed? |
| `contact_sheet.py` | On every attack | Do windup, hit and recovery read, and where does the weapon hand go? |

Two scripts are not checks. `library_clips.py` puts an animation pack's clips on the character and saves a new file. `clip_times.py` writes `<character>_clips.json` beside the exported GLB, with lengths, looping, motion and hit times in seconds. See stage 7.

Each takes `--sheet /abs/character.json` and reads mesh names, layers and clip facts from it, so a check can be repeated months later. Put names there, not in the scripts. The clip tools assume two legs, facing -Y. A creature with more needs its own version.

Limits in the tools are starting points taken from one character, not rules. Numbers say where to look; pictures decide. When a limit is changed, prove it still catches the fault it was made for. After changing a tool, run the matching file in `tests/`.

## Sculpting in code

An agent has no hand on a brush, so describe the person in a rebuildable script. Copy `scripts/sculpt_brushes.py` beside it, import that, and guard `main()` so a second script can import the sculpt and read the game mesh out of it: soft `grab`, `inflate`, `crease`, `relax`; `loft`, `sheet`, `tube`, `ribbon`, `fuse` for made things; `copy_part` for clothes cut from the body; `bind*` for weights.

After changing the brush library, run `tests/test_sculpt_brushes.py` in Blender, then copy the library to every character folder that uses it.

Measure landmarks (eyes, nose tip, mouth, chin, ears, joints) before moving anything. Then work large to small:

1. **Masses at the base level**, where one vertex moves a cheek: jaw, belly, shoulders, nose.
2. **Subdivide** two or three levels.
3. **Placed forms**: every fold and crease has a reason (gravity, a bend, a tie, an expression). Name it in a comment.
4. **Surface noise last** and barely visible. If you can see it across the room it is too strong.

Lessons paid for:

- Clothes start as a copy of the body, reshaped to a garment profile, then folded. Offsetting the body gives shrink-wrapped muscles. Delete hidden skin early.
- Cut hems with planes and fade hair with a distance function. Selecting faces leaves stair-steps.
- Root hair, brows and moustaches in the measured skin surface; check them in profile, where floating shows.
- Brows carry the mood. Inner ends low and level read as stern or dry; arched reads as worried.
- Crossing creases and mesh poles pinch. Relax the spot rather than stacking more creases.
- Give nearby tufts, straps and panels real contact and overlap; a gap reads as a mistake.
- Keep the skeleton's rest pose, and add a relaxed pose on a second frame. Judge the character relaxed, but check both.
- Break symmetry late: a crooked nose, an off-center knot, one worn sleeve.

## Handing off to other skills

`blender-sculpting` for proportions and multires, `blender-retopology-uv` for loops and unwrapping, `blender-texture-baking` for maps, `blender-clothing` for garment clipping, `blender-character-rigging` for stress poses, `blender-animation` for actions and root motion, `blender-export-pipelines` for delivery, `blender-asset-qa` for defects. Load one when its stage arrives. They come from [el4cteo/blender-skills](https://github.com/el4cteo/blender-skills). `bend_check.py` and `walk_check.py` import `stress_poses.py` from `blender-character-rigging`, and `clip_check.py` imports `bend_check.py`, so that skill must be installed beside this one or in `~/.claude/skills`. `library_clips.py` needs `blender-animation` in the same way.

## Reporting

Show the sheets, say what was checked and what is still unproven, and name the weakest part yourself. Never call a sheet good that you have not opened.
