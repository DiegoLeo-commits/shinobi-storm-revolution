# Godot 2.5D fighting prototype — asset pipeline and combat plan

Date: 2026-11-29. Scope: build a new Godot fighting prototype from Naruto
Storm Revolution assets, not modify the original executable.

## Verdict

- **Do not build the pipeline on Noesis.** No maintained/public Noesis plugin
  for CyberConnect2 Storm XFBIN was found. Noesis can preview/export some
  static meshes, but it is not a reliable source of skeletons, skin weights or
  animations for this game.
- **Primary converter: Blender XFBIN Importer 2.5.2** (Blender 4.2+). It
  imports/exports XFBIN, reads NUD models, NUT textures and animation chunks,
  creates skeletons when needed, and has camera-animation fixes.
- **Fallback for dirty/encrypted CPK: XFBIN Import for 3ds Max** (MIT). It
  reads CPK archives directly (CRILAYLA, nested CPKs, encrypted Storm 4 /
  Connections files), imports skeleton, skinning, textures, the character's
  own animations and effects. Storm Revolution is detected but marked
  **untested**; validate one character before depending on it.
- **Game architecture: Node3D + orthographic Camera3D (2.5D)**, not baked
  sprites. It preserves the original rigs, 100+ animations per character and
  cinematic camera moves while still reading as a 2D fighter.

## Current workspace findings

- `work/dataRegion_extract/` contains **10,107 `.xfbin`**, but they are UI,
  messages, save data and regional data. It does not contain character meshes
  or combat animations.
- Character data is in `GAME/data/sim/data.cpk` (1.4 GB, 5,125 entries).
  Relevant paths:
  - `data/spc/1nrtbod1.xfbin` — base body/model (`NUCC` direct, 3.97 MB
    unpacked).
  - `data/spc/1nrtbod1c.xfbin` — costume/body variant.
  - `data/spc/1nrtbod1l.xfbin`, `1nrtbod1s.xfbin`, `1nrtbod1i.xfbin` — LOD /
    variant bodies.
  - `data/spc/1nrtskl1.xfbin` — skeleton (`NUCC` direct, 414 KB unpacked).
  - `data/spc/1nrtspl1.xfbin` — special/ultimate animation set.
  - `data/spc/1nrtawa.xfbin` — awakening data.
  - `data/spc/1nrtprm.bin.xfbin`, `1nrt_anmofs.xfbin` — parameters and
    animation offsets.
  - `data/skill/1nrt_x.xfbin` — move/skill logic, not the skeletal animation.
- CPK entries are not uniform:
  - Some start with `NUCC` (direct model/skeleton) and are readable.
  - Some start with `CRILAYLA` (compressed) and `hacktools_cpk.extract`
    decompresses them.
  - Several start with high-entropy bytes (encrypted or otherwise wrapped);
    `hacktools_cpk` only handles CRILAYLA, not the encryption layer.
- Test result: `xfbin_lib` (both the repo copy and the Blender addon copy)
  raises `IndexError` at `chunkMapIndex` on the direct `1nrtbod1.xfbin`.
  That file is a direct NUCC chunk stream, not a full XFBIN page container.
  Do not treat this as a corrupt asset; treat it as a different container
  entry point.
- Environment: Wine is available; Blender, Godot and Noesis are **not**
  installed in this workspace. The Godot steps below are from the official
  4.5/4.6 documentation, not executed here.

## 1. Extraction and conversion

### 1.1 Choose one extraction route

**Route A — 3ds Max plugin (fastest for encrypted CPK + animations).**
1. Install `DennisHerrm/XFBIN-Import-3ds-max` (release, not source ZIP).
2. `Ninja Storm Importer → Import Ninja Storm`.
3. Pick Storm Revolution; test Naruto `1nrt` first.
4. Export the character to FBX/glTF. Keep one armature, one mesh set and all
   actions in the same export.
5. Verify bones, weights, material count and animation count before batch
   conversion.

**Route B — Blender (open-source, needs decrypted XFBIN).**
1. Install Blender 4.2+ and `Al-Hydra/Blender-XFBIN-Importer` 2.5.2.
2. Obtain **decrypted** character XFBINs (the addon does not decrypt CPK
   payloads). Community decrypted packs exist; generate them locally rather
   than committing them.
3. Import the character set: `bod1`, `bod1c`, `bod1l`, `bod1s`, `skl1`,
   `spl1`, `awa`, `prm` as appropriate.
4. In Blender, verify:
   - armature name and bone hierarchy;
   - vertex groups / weights;
   - all actions present and named;
   - NUT textures resolve;
   - no duplicate armatures.
5. Join meshes by material only after skinning is confirmed. Keep the
   armature as the single root for export.
6. Export `File → Export → glTF 2.0 (GLB)`:
   - `Include: Selected` (armature + meshes);
   - `Animation → Animation Mode: Actions` or `NLA Tracks`;
   - `Group by NLA Track` when using NLA;
   - sampling 30 FPS to match Storm;
   - `Optimize Animation Size` on, unless a curve breaks.

**Route C — Noesis (fallback only).**
- Use only to inspect a mesh or export a static prop.
- Do not expect bones, weights or animation to survive. If a Noesis mesh is
  needed, import it into Blender and re-bind it to the armature from Route B;
  never trust automatic parenting for a fighting rig.

### 1.2 Naming and data contract

Create `res://data/characters/naruto.json` (or `.tres`) with:

```json
{
  "id": "naruto_part2",
  "source_prefix": "2nrt",
  "model": "res://characters/naruto/naruto.glb",
  "skeleton": "Skeleton3D",
  "animations": {
    "idle": "2nrt_idle",
    "walk_f": "2nrt_walk_f",
    "run_f": "2nrt_run_f",
    "attack_1": "2nrt_atk_1",
    "attack_2": "2nrt_atk_2",
    "attack_3": "2nrt_atk_3",
    "ultimate_1": "2nrt_ult_1",
    "hit_light": "2nrt_hit_l",
    "guard": "2nrt_guard"
  },
  "hitboxes": ["res://characters/naruto/hitboxes.json"]
}
```

The mapping is mandatory: game animation names are abbreviated and
inconsistent. Do not hard-code source names in combat scripts.

### 1.3 Textures and audio

- Textures: NUT → DDS/PNG. Blender addon imports NUT directly; alternatively
  `tools/external/nut_tools/nut_tools.exe`. Convert to PNG/WebP for Godot,
  then enable VRAM compression per platform (ASTC for Android).
- Audio: `adx2.cpk` / `sound.cpk` are ADX2/ACB/AWB. Use `vgmstream-cli` to
  decode to WAV; import music as OGG, SFX as WAV. Do not ship raw game audio
  in a public build.
- Effects: prefer extracted effect textures and recreated Godot particles.
  Exporting the original particle graph is not required for the prototype.

## 2. Godot import

### 2.1 Model

- Use **glTF 2.0 (`.glb`)** as the interchange format. It preserves skinning
  and multiple animations; Godot's native FBX (ufbx) is a fallback.
- Import the `.glb` as a **Scene**. The imported scene contains the
  `Skeleton3D`, `MeshInstance3D` nodes and an `AnimationPlayer`.
- Open **Advanced Import Settings**:
  - `Animation → Import` on;
  - `FPS` 30 (match source); `Trimming` on; `Remove Immutable Tracks` on;
  - for each animation, enable **Save to File** if you need custom tracks or
    to keep edits across reimports;
  - alternatively set the import mode to **Animation Library** to import only
    animations and attach the library to a shared `AnimationPlayer`.
- Recommended for the prototype: one `.glb` per character, animations saved
  to file. For costumes sharing a skeleton, use a separate animation-only
  `.glb` and an `AnimationLibrary`.

### 2.2 Node structure

```text
Fighter (CharacterBody3D)
├── Visual (Node3D)                  # instance of the imported .glb
│   ├── Skeleton3D
│   └── MeshInstance3D...
├── AnimationPlayer
├── AnimationTree                    # root: AnimationNodeStateMachine
├── Hurtbox (Area3D)
├── HitboxPivot (Node3D)
│   └── Hitbox (Area3D)
└── FighterController (script)
```

`AnimationTree.anim_player` points at `AnimationPlayer`; set
`advance_expression_base_node` to `FighterController`.

## 3. Animation system (combos and movement)

### 3.1 State machine

Root `AnimationNodeStateMachine`:

- `locomotion` → `AnimationNodeBlendTree` containing
  `AnimationNodeBlendSpace2D` (idle / walk_f / walk_b / strafe_l / strafe_r,
  optionally run variants).
- `attack_1`, `attack_2`, `attack_3`, `launcher`, `air_combo`.
- `ultimate`.
- `hit_light`, `hit_heavy`, `guard`, `down`, `getup`.
- `Start` → `locomotion`; `End` unused.

Use `AnimationNodeStateMachinePlayback.travel("attack_1")` from the
controller. Use transitions with `Advance Expression` for automatic branches:

```gdscript
# FighterController fields used by the state machine expressions.
var combo_buffered := false
var can_cancel := false
var attack_pressed := false
var grounded := true
```

Example expressions:
- `locomotion → attack_1`: `attack_pressed && grounded`
- `attack_1 → attack_2`: `combo_buffered && can_cancel`
- `attack_1 → locomotion`: `!combo_buffered` (or use `At End`)
- `locomotion → hit_light`: `hitstun > 0`

For the prototype, script-driven `travel()` is easier to debug than many
auto-transitions. Use auto-transitions only for branches that must work even
if the script is interrupted.

### 3.2 Combo feel

- Input buffer: 6–8 frames at 60 FPS. Set `attack_pressed` for the buffer
  window instead of reading `is_action_just_pressed` only on the frame.
- Buffer cancel windows with animation method tracks:
  `open_cancel_window()` / `close_cancel_window()` set `can_cancel`.
- Attack data in a resource: startup, active, recovery, damage, hitstun,
  knockback, hitbox offset/size, cancel window.
- Hitstop: briefly scale the attacker/defender `AnimationTree` speed and
  physics; avoid `Engine.time_scale` for the whole game unless UI/audio are
  explicitly excluded.
- Movement: `CharacterBody3D` on X (and Y for jump), lock Z to 0; camera
  follows on X with damping. `BlendSpace2D.blend_position` = local planar
  velocity normalized to the arena.
- Facing: rotate the `Visual` node 180° on X axis when crossing the opponent;
  do not rotate the `CharacterBody3D` collision shape.

## 4. Ultimate Jutsu cinematics

### 4.1 Scene tree

```text
UltimateSequence (Node3D)
├── Character (imported model + AnimationTree)
├── Opponent
├── CameraRig (Node3D)
│   └── Camera3D
├── CameraAnim (AnimationPlayer)     # transform, rotation, fov
├── CharAnim (AnimationTree)         # ultimate action
├── FX (GPUParticles3D, MeshInstance3D quads)
├── Audio (AudioStreamPlayer3D)
└── UI (CanvasLayer: letterbox, name card, skip prompt)
```

Load the sequence additively or instantiate it in the arena. Pause gameplay
input and AI; keep the sequence processing.

### 4.2 Timeline

Use `AnimationPlayer` on `CameraRig`/`Camera3D` for the camera and a separate
`AnimationTree` state for the character. Sync with:
- `AnimationPlayer` method tracks at impact frames;
- `AnimationPlayer.animation_finished` for the end;
- one `UltimateDirector` script owning both players and the hitstop.

Impact frame method track calls:

```gdscript
func ultimate_impact() -> void:
    hitstop(0.08)
    apply_damage(opponent, 35)
    spawn_impact_fx()
    camera_shake(0.6)
```

### 4.3 Camera

- Camera rig: `Node3D` pivot at chest height; `Camera3D` child at local
  `(0, 0, 6)`, looking down -Z. Animate pivot position/rotation and camera
  `fov`; avoid animating a `look_at` call.
- Camera cuts: use two `Camera3D` nodes and a method track that calls
  `make_current()`, or keyframe one camera’s transform with stepped
  interpolation.
- Shake: trauma value 0..1, noise × trauma²; decay over time; do not bake
  shake into the camera animation.
- Letterbox: `CanvasLayer` with top/bottom `ColorRect`s tweened in/out.
- Skip: input action jumps to the post-sequence state; do not leave the
  camera or time scale altered.

### 4.4 Hand-drawn look

The original look is a composite, not one filter. Recreate it in layers:
1. **Cel shading:** `ShaderMaterial` quantizing `dot(NORMAL, LIGHT)` into
   2–3 bands, with a rim term; keep albedo textures.
2. **Ink outline:** inverted-hull pass (`NextPass`, `cull_front`, vertex
   offset along normal) for characters; screen-space Sobel only if the hull
   is too expensive on Android.
3. **Manga cut-ins:** unshaded `MeshInstance3D` quads / `Sprite3D` with
   extracted ink textures, speed lines and impact frames; animate at 12–15 FPS
   while gameplay stays at 60.
4. **Paper/ink grain:** low-opacity screen overlay; radial blur and
   chromatic aberration only during impact.
5. **Particles:** `GPUParticles3D` with atlas animation for smoke, sparks and
   ink splashes; align to the original effect timing from the animation
   method tracks.

Treat the above as a design target; the original shaders are not portable
as-is. Do not spend prototype time reverse-engineering `nuccMaterial` beyond
what is needed for color/outline.

## 5. 2D vs 2.5D

| Option | Pros | Cons | Verdict |
| --- | --- | --- | --- |
| Node2D sprites | Cheapest draw; true 2D pipeline | Must bake 100+ animations × frames per character; loses 3D camera, lighting, rotation; huge memory | Only for a low-end 2D-only prototype |
| Node3D + orthographic camera | Reuses rigs/animations; camera moves; toon shader; 2D read | Needs 3D asset pipeline and 3D collision | **Recommended** |
| Node3D + perspective camera | Most cinematic depth | Reads as 3D, not the requested 2D fighter | Use only for ultimate cutaways |

Concrete setup:
- `Camera3D.projection = PROJECTION_ORTHOGONAL`, `size ≈ 8–10`.
- Camera at `(0, 1.2, 10)`, looking along -Z; characters at `z = 0`.
- Stage background at `z = -3…-10`; foreground props at `z = 1…2`.
- UI in `CanvasLayer`; no 3D UI.
- For a pixel/2D finish, render the 3D view through a low-resolution
  `SubViewport` and upscale with nearest filtering; keep UI at native
  resolution.

## 6. Vertical slice plan

**M0 — Toolchain proof (1–2 days).**
- Install Blender 4.2+ + XFBIN Importer; obtain one decrypted Naruto set.
- Import `bod1` + `skl1` + `spl1`; verify armature/actions.
- Export `naruto.glb`; import into a blank Godot 4.5+ project; play `idle`
  and one attack.
- Definition of done: 30 FPS animation list, visible mesh, correct skinning.

**M1 — Combat core (4–6 days).**
- `CharacterBody3D`, camera follow, input buffer, hitbox/hurtbox.
- `AnimationTree` state machine: locomotion, 3-hit combo, hit, guard.
- Health bar and round reset.
- Definition of done: Naruto vs dummy lands a 3-hit combo with hitstop and
  hit reactions.

**M2 — Ultimate (4–6 days).**
- One ultimate sequence with camera animation, letterbox, particles, damage
  at the impact frame, skip.
- Definition of done: full ultimate from input to gameplay restore, no stuck
  camera/input/time scale.

**M3 — Art pass (4–6 days).**
- Toon shader, outline, one stage, manga cut-ins, SFX/music.
- Definition of done: 60 FPS on desktop; Android build at stable 30/60 with
  ASTC textures and reduced particles.

**M4 — Second character (3–5 days).**
- Import Sasuke; map animations; verify shared state machine via data
  resources; fix rig/scale issues.
- Definition of done: both characters selectable, same combat contract.

## 7. Risks and early warnings

- **Encryption/container risk:** the current workspace has only UI XFBINs;
  character CPK entries are partly encrypted/direct-NUCC. Validate Route A/B
  on one character before scheduling content work.
- **Rig risk:** Noesis or naive FBX export can lose bones/weights. Always
  check the armature and a deform test in Blender before exporting.
- **Animation-name risk:** source names are abbreviated; build the JSON map
  before writing combat code.
- **Material risk:** original `nuccMaterial` shaders do not map 1:1 to
  Godot; rebuild cel/outline materials and accept visual differences.
- **Performance risk:** Storm characters are high-poly with many bones and
  effects. Use LODs, decimation for background meshes, particle budgets and
  ASTC textures for Android.
- **Legal risk:** assets are copyrighted. Keep the prototype local; do not
  redistribute extracted models, audio or converted packs.

## 8. Immediate next actions

1. Install Blender 4.2+ and the XFBIN Importer 2.5.2.
2. Get one decrypted Naruto set (`1nrt`/`2nrt` body, skeleton, special).
3. Import, inspect bone count/action names, export `naruto.glb`.
4. Create the Godot project and import `naruto.glb`; confirm the animation
   list and skinning.
5. Build the `AnimationTree` locomotion + 3-hit combo before adding the
   ultimate.

## References

- Blender XFBIN Importer: https://github.com/Al-Hydra/Blender-XFBIN-Importer
- 3ds Max XFBIN importer: https://github.com/DennisHerrm/XFBIN-Import-3ds-max
- NUCC format notes: https://jojomodding.miraheze.org/wiki/NUCC
- Godot import configuration:
  https://docs.godotengine.org/en/4.5/tutorials/assets_pipeline/importing_3d_scenes/import_configuration.html
- Godot advanced import settings:
  https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/importing_3d_scenes/advanced_import_settings.html
- Godot AnimationTree:
  https://docs.godotengine.org/en/4.6/tutorials/animation/animation_tree.html
