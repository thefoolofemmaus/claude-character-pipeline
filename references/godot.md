# Godot notes

For stages 7 and 8 in a Godot 4 project. Learned on 4.8; check anything that looks different in your version. The general steps are in [game mesh to engine](game-mesh-to-engine.md).

- **Facing.** Blender's -Y becomes +Z in glTF, and Godot's forward is -Z. Turn the model half a circle inside its scene, not in code.
- **Looping.** Clips import without a loop. Set it in the `.import` file, then import again:

  ```
  _subresources={
  "animations": {
  "Walk": {
  "settings/loop_mode": 1
  }
  }
  }
  ```

  Keep the `.import` file when replacing the GLB. Have a test read `loop_mode` back from the loaded scene.
- **Keep source art out of the import.** Put a `.gdignore` in the art source folder, and copy only the finished GLB into the assets.
- **Extracted textures.** By default Godot writes a GLB's embedded images beside it, so give the character a folder of its own and expect those files in version control.
- **Choosing a model.** Do not `preload` a character's scene from the base class its script extends: the script needs the class, the class needs the scene, and loading fails with "Could not resolve class". Put the lookup in a small separate class.
- **Overriding.** A child script's `_ready` or `_process` replaces the parent's. Call `super()` if the parent's is needed.
- **Walk and idle.** `AnimationPlayer.play(name, blend_seconds)` can be called every frame; it carries on if that clip is already playing. Set `speed_scale` from measured speed, and back to 1 for the idle.
- **Light layers.** If rooms use their own light layers, give every mesh of the new model the same `layers` as the old one, or it stays dark indoors.
- **Checking from the command line.** `--headless --editor --import --quit` imports new files and registers new classes. Run it before a script test, and read the output for `ERROR` even when the exit code is 0. Headless runs cannot take pictures; use a window with `--fixed-fps 60`.
- Bare metal shows only what it reflects. In a scene with a flat background color and no sky or `ReflectionProbe`, steel turns black however it is painted. Look for `reflected_light_source`, a sky or probes before blaming the textures, and tell the user if the game has none.
