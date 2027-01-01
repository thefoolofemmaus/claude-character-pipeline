# Game mesh to engine

## 4. Game mesh

**Human route.** Write a second script that imports the sculpt script, builds it, and calls `lighter` on each part that bends. `sculpt_brushes` tags every deliberate vertex with its piece and place, and keeps the tags through `subdivide` and `join`, so:

- body, shirt and trousers (`copy_part`) come back with the base body's own loops and weights
- `sheet`, `loft`, `tube` and `ribbon` pieces come back as thinner grids: choose the row and column step for each piece
- `smooth` calms small folds first, or coarse vertices land on random ridges; the normal map brings the folds back
- `fewer` collapses edges, for rigid parts only (boots, hair, moustache). Hats and other smooth rigid shapes shade better through `lighter`

`fuse` loses the tags. Tags live in memory, so build the sculpt and the game mesh in one run.

**Creature route.** Quadriflow gives even quads, not planned loops. It is acceptable for torsos, tails and horns. Build these on purpose, shrinkwrapped to the sculpt:

- rings around each eye and the mouth, joined by a cheek loop
- at least three loops across each elbow, knee and finger joint, closer together on the inside of the bend
- a shoulder loop running over the deltoid into the armpit, and a hip loop along the groin
- quads of similar size across a deforming area; poles kept off joints and creases

**Outline check.** Normal maps cannot fix an outline. Render `--mode silhouette` for sculpt and low mesh in the same pose, body and face, and run `compare_sheets.py`. About 0.99 overlap per view is a good match; look at the picture for lost tips. Spend triangles on spikes, brims, noses, fingers and shoulders before flat areas.

**Bend test before UVs.**

```bash
blender -b game.blend --python-exit-code 1 -P scripts/bend_check.py -- --armature Armature \
  --layers LowSkin:LowShirt LowTrousers:LowSkirt --save /abs/bend.blend
```

Or keep the names in `character.json` and pass `--sheet` instead. It poses arms raised, elbows, knee lift, crouch, twist, standing, seated and four walking poses, and reports stretched and crushed edges, cloth poke-through and weight errors. Then render the frames with `review_sheet.py --frame`. Read both: a huge stretch on one edge is usually a scrap weighted to the wrong bone; a moderate one on tiny hidden edges is harmless; a bad shape can have fine numbers. Close in on the worst spots with `--set focus`.

**Skirts, aprons and coat tails** need bones of their own; no thigh weighting looks right both standing and seated. Give each side an upper and a lower bone, and a `follow(armature)` rule that swings them forward only as far as the leg pushes. Pass that file to `bend_check.py --follow`. Lessons:

- Measure how far the cloth hangs behind its bones and how thick each leg is, roll-ups included. Guesses put the cloth inside the lap.
- The hem may fold down from the panel but never kick out past it, or it snaps when the knee arrives.
- Spread the side edges outward as the panel swings. The widest part of the knee, or a cuff, cuts the edge first.
- Knots and tails ride rigidly on one bone.
- List every layer under the cloth, with the gap it hangs at: `LowTrousers:LowSkirt:0.12`. The default 0.03 misses loose cloth.
- Run `scripts/walk_check.py` as well: still poses hide snapping.
- The engine does not know the rule. Bake the cloth bones into every clip, or port the rule.

Weights copied from the body need these corrections, made with `hand_over`:

- waistbands, ties and shirt tails: thigh weight to the pelvis, or lifting a leg drags the belt
- cuffs and sleeve ends: forearm weight to the upper arm, or they balloon at the elbow
- collars and straps: no head weight
- loose things on the shoulder: most upper-arm weight to the clavicle
- skirts and aprons: ride the thighs below the hip. They still stand off the lap when seated; add bones or a seated shape if the character sits on camera

Fix loops and weights now. Any later change to the low mesh discards the bake.

## 5. UV and bake

Hide seams under clothing edges, behind ears, inside arms and legs. Give the face the highest density. Freeze the triangulation, then bake normal, AO and color. Bake one matching high/low pair at a time so a collar does not print on the neck. Test at 512 first.

Three scripts, so color can change without rebaking:

1. **Unwrap.** Skin and clothes split front from back by smoothed face direction, sheets cut at their rims, solids by smart projection. Report pixels per metre and stretch for every part; one broken unwrap is easy to miss in the picture.
2. **Bake** normal, position on the sculpt, contact shade, and cavity (how far the surface sits below its smoothed self), plus which part each pixel is.
3. **Paint** in numpy from the position map: "dust below the knee", "scuffs on the toe". It crosses UV seams unbroken and repaints in seconds.

- Thin folded cloth needs a larger ray offset than skin. A ray that starts inside the sheet bakes its far side: black holes and tears. Reject normals that point inwards and fill the pinholes before painting anything that depends on edges.
- The lip of a metal plate is often only one or two pixels wide in the atlas. Half-covered pixels then show as black and white dashes along the edge, and baking again does not cure it. If the clay sheet is clean there, it is the texture: point islands narrower than about four pixels at a small flat swatch of the same metal.
- Start from the approved sculpt's own colors. Stains need soft edges and few of them, or they read as camouflage. Thread close to the cloth's color; pale thread looks like a toy.
- Deep creases under the eyes darken twice (sculpt paint and cavity) and read as bruises.

If the painted stage adds detail the sculpt lacked, say so when comparing.

## 6. Rig

Reuse the project skeleton with its names and rest pose. Rigid things (caps, boots, metal) follow one bone. If the character ever sits, check aprons and coats seated: follow the pelvis more than the thighs, or add bones. Look for collapsed elbows, candy-wrapper wrists, clothing passing through skin, and moustaches that stretch.

## 7. Clips

Make only what the brief lists. One walk and one idle carry most background characters. Build a clip by hand when it must fit this character's gait, clothes or props; take common ones (idles, turns, gestures) from a library.

**Building**

- Place the feet first and solve the legs to reach them. A planted sole must move back at exactly the ground speed in the sheet, because the engine moves the body at that speed.
- Boots bound only to the foot dig their toe into the floor at push-off. Weight the toe to the ball bone and the top of the shaft to the shin before animating.
- A foot set down almost out of reach snaps the knee straight. Sweep landing distance and hip height together until no joint jumps.
- Hands hang closer to the clothes than they look, and thumbs catch first. Turn the hands out a little and fold the thumbs in.
- Cloth posed from the legs needs easing over the loop: take the highest push from nearby frames, then average. Otherwise it snaps when a knee arrives.
- The last frame repeats the first. Key every bone in every clip, so blending between clips has nothing to guess.

**From a library**

```bash
blender -b character.blend --python-exit-code 1 -P scripts/library_clips.py -- --sheet /abs/character.json \
  --library /abs/pack.glb --clips /abs/clips.json --pack "Pack name" --license "CC0 1.0" --out /abs/animated.blend
```

```json
[{"library": "Walk_Loop", "name": "Walk", "motion": "in_place", "loops": true},
 {"library": "Dodge_RM", "name": "Dodge", "motion": "root", "loops": false}]
```

It wraps `retarget.py` from `blender-animation`, saves a new file, and records pack, original name and license in the character sheet. Read the license first, and record what it really says.

- Read the bone map it prints. Bones left at rest (fingers, cloth, extra spine) are listed there. Correct a wrong pair with `--map`.
- It measures arms and legs at rest and corrects T-pose against A-pose, facing, leg length and the height of the hip bone. It cannot see a twisted wrist or a differently shaped foot, so look at the hands and soles.
- `in_place` takes the steady travel out of a loop and keeps the sway. `root` moves the hips' path over the floor to the root bone. A clip that travels once (a dodge, a fall) needs `root`.
- A walk made for longer legs still has its own speed. The tool writes that speed for a new clip, and says so if the sheet disagrees. Change one of them, or the feet slide.
- Cloth bones are at rest. Bake the `follow` rule into the clip, or the skirt cuts the legs.
- Clips that do not loop are entered as `kind: one_shot`. Add `phases` and `weapon_bone` yourself for an attack.

Then check and film it like any other clip.

**Checking**

```bash
blender -b animated.blend --python-exit-code 1 -P scripts/clip_check.py -- --sheet /abs/character.json
blender -b animated.blend --python-exit-code 1 -P scripts/film_clip.py -- --sheet /abs/character.json --clip Walk --loops 4 --out /abs/walk.mp4
```

`clip_check.py` counts crossing faces as well as covered points, because a cuff that nicks the edge of a skirt barely shows in the points. Then look closely at the hem, hands and feet through the cycle. Changing one part of a walk moves the rest, so rerun everything after each fix. If the cloth rule changed, rerun the bend test too.

**Attacks and other one-shot clips**

Set `kind: one_shot` in the [character sheet](character-sheet.md), with `phases` and `weapon_bone` for an attack. `clip_check.py` then drops the rules of a cycle and asks instead:

- Does a planted foot stay put in the world, root motion included, without creeping? Frames where a foot lands or leaves are not counted, because a quick step skims the floor.
- Do joints move calmly outside the strike? From `windup` to `hit_end` they may be sudden, short of a flip.
- Is the weapon hand fast during the hit? If not, the message names its fastest frame: usually the phases are off, not the swing.
- Do the first and last pose match `start_pose` and `end_pose`?

The limits for these (`ONE_SHOT_LIMITS`) were set by reasoning and a stand-in, not from finished attacks. Expect to adjust them, and prove each still catches its fault. Walks and idles keep their own.

```bash
blender -b animated.blend --python-exit-code 1 -P scripts/contact_sheet.py -- --sheet /abs/character.json --clip Slash --out /abs/slash.png
```

One dot of the path is one frame, so wide gaps are speed. The hit is red and should hold the widest gaps. `film_clip.py` frames the whole move, and with root motion the floor stays still.

**Exporting glTF**

- Start clips at time zero (`export_anim_slide_to_zero`), or every loop holds one frame.
- Remove leftover vertex paint, which an engine may multiply over the textures.
- Connect shade (AO) through the exporter's `glTF Material Output` group.
- Import the file again and compare posed vertices with the original in several frames.
- Then write the times for the engine: `blender -b animated.blend --python-exit-code 1 -P scripts/clip_times.py -- --sheet /abs/character.json --glb /abs/character.glb`. It stops if the GLB and the clips no longer agree, so run it after every export. Have the game read hit times from that file, not from numbers in code.

## 8. Engine

Take this step only when the user says so.

1. **Find what touches the old model:** bone names, node names, scale, attached parts, seated poses, tests. Run the project's tests before changing anything.
2. **Keep the old look** one line away until the new one is accepted.
3. **Make the character its own reusable scene or prefab,** chosen by the key the project already uses for appearance.
4. **Check that clips loop** after import. Looping is often an import setting and is lost when the file is replaced.
5. **Drive the walk from how fast the body really moves,** not from what it was told to do. Play rate is measured speed divided by the clip's speed. Then a blocked, slowed or sidestepping character cannot skate. Ignore jumps too fast to be walking, wait a moment before returning to idle, and measure within the moving platform or level if there is one.
6. **Match the project's speed to the clip,** or agree with the user which one gives way.
7. **Add a test:** right model, clips loop, planted feet stay put at the clip's speed, walk and idle change over calmly.
8. **Look at it in the real game,** from cameras inside the space: at talking distance, across the room, and through a whole walk on open floor. Check normal map direction, skin and cloth roughness, and color under the game's lamps.

Test runs that take pictures may overwrite images the project tracks. Save to a scratch folder, and compare version control status before and after.
