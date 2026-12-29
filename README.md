# Character Pipeline

A [Claude Code](https://claude.com/claude-code) skill for making game characters in Blender, from a first idea to a rigged, animated model running in your game.

Asked to "make a character", an AI agent tends to rush to a finished-looking model and hide the problems along the way. This skill makes it work in stages instead. Each stage ends with a saved file, pictures from the same fixed cameras, and a check that has to pass. At the important ones, Claude stops and asks for your approval.

## The stages

| # | Stage | What you get | You approve |
|---|---|---|---|
| 1 | Brief | A character sheet: who they are, what they do in the game, budgets | |
| 2 | Blockout | Big shapes with a recognizable outline | |
| 3 | Sculpt | A detailed model with simple colors | ✓ |
| 4 | Game mesh | A light mesh that bends cleanly | |
| 5 | UV and bake | Textures | ✓ |
| 6 | Rig | A skinned model, tested in hard poses | ✓ |
| 7 | Clips | Looping animations, with a film of each | ✓ |
| 8 | Engine | The character in your game | Before it starts |

A character that fails a check goes back to the stage that caused the problem.

## Requirements

- Claude Code
- Blender 5.x (developed on 5.3). Blender's own Python has everything the scripts need.
- [el4cteo/blender-skills](https://github.com/el4cteo/blender-skills). The pipeline hands work to these skills, and the bend, walk and clip checks import a script from `blender-character-rigging`.

## Install

Install the Blender skills above by following their instructions, so that `blender-character-rigging` is in `~/.claude/skills`. Then:

```bash
git clone https://github.com/thefoolofemmaus/claude-character-pipeline.git ~/.claude/skills/character-pipeline
```

Start a new Claude Code session so it finds the skill.

## Use

Ask in your own words:

> Design a dock worker for my game. She's in her fifties, broad-shouldered and never without her raincoat.

> Replace the placeholder shopkeeper with a proper model.

> Pick up the blacksmith where we left off.

Claude keeps each character's facts, progress and approvals in a `character.json`, so work can stop and resume in another session. The format is described in [references/character-sheet.md](references/character-sheet.md).

## What's inside

| File | Purpose |
|---|---|
| `SKILL.md` | The instructions Claude follows |
| `references/character-sheet.md` | The `character.json` format |
| `references/game-mesh-to-engine.md` | Stages 4 to 8 in detail |
| `references/godot.md` | Notes for Godot 4 projects |
| `scripts/sculpt_brushes.py` | Brushes for sculpting from code |
| `scripts/review_sheet.py` | Six fixed views in clay, color, outline or wireframe |
| `scripts/compare_sheets.py` | How closely two outlines match |
| `scripts/bend_check.py` | Stretching, clipping and weights in hard poses |
| `scripts/walk_check.py` | Hanging cloth through a plain walk |
| `scripts/clip_check.py` | Sliding feet, bad loops, snapping joints and clipping in finished animations |
| `scripts/film_clip.py` | A film of a clip over a floor moving at walking speed |
| `scripts/character_sheet.py` | Reads `character.json` for the checks |

The checks also work on their own:

```bash
blender -b animated.blend --python-exit-code 1 -P scripts/clip_check.py -- --sheet /absolute/path/character.json
```

Use absolute paths, especially with the Flatpak version of Blender, which also has its own private `/tmp`.

## Tests

From the repository folder:

```bash
blender -b --factory-startup --python-exit-code 1 -P "$PWD/tests/test_clip_check.py"
blender -b --factory-startup --python-exit-code 1 -P "$PWD/tests/test_sculpt_brushes.py"
```

Both build what they need, so no model is required. The first needs `blender-character-rigging` installed.

## Status and limits

- It has taken one human character all the way into a Godot game. The creature route is written but hasn't been through a full run.
- The animation checks assume two legs. Characters face -Y in Blender, with Z up.
- The limits in the checks came from that one character. Treat them as starting points.
- The general steps suit any engine, but only Godot has its own notes.
- Expect several rounds on a sculpt. The checks find faults; whether a character looks right is still your call.

## License

[MIT](LICENSE)
