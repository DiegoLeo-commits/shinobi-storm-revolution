# Shinobi Storm: Revolution

Fan recompilation-mod project for **Naruto Shippuden: Ultimate Ninja Storm Revolution**
(Xbox 360), built on [ReXGlue](https://github.com/rexglue/rexglue-sdk) and the
open-source runtime by [wizydeka-lang](https://github.com/wizydeka-lang/NarutoRevXbox).

> **Bring your own game.** This repository contains no game assets and no generated
> recompiled code. You need your own legally obtained copy of the game.

## Status (2026-11-29)

- `Default.xex` verified: **11,776,000 bytes**, SHA-1
  `c9c1cf1fc4d7a535542edb1aae19751d4ed7e090`.
- Runtime: **ReXGlue SDK 0.10.0.2-dev.gc94f5ebd** (exact revision `c94f5ebd`).
- Native Vulkan renderer: **30 fps sustained** at 720p internal + FSR to 1080p.
- Shaders: **228/228** with SPIR-V (307-entry local cache).
- Patches: `vulkan_skip_rendering` + Wayland presenter skip.
- Playtest: 6 min 17 s, **0 crashes**, clean exit.
- Gameplay baseline (Xenos emulated): 9.5 fps → native renderer: 30 fps.

## Layout

| Path | Purpose |
| --- | --- |
| `runtime/` | Runtime source, hooks, native Vulkan renderer, manifest |
| `patches/` | Local ReXGlue SDK patches (skip-rendering, presenter, Android, netplay) |
| `tools/` | Asset/modding pipelines (CPK, XFBIN, translation) |
| `docs/` | Roadmap, assets, naming, legal notes |
| `JOURNAL.md` | Chronological engineering diary — always update it |
| `config/` | Local machine paths (examples only, never secrets) |

## Quick start

1. Build and install ReXGlue SDK at `c94f5ebd` and apply `patches/` (see
   `patches/README.md`).
2. Put your extracted game next to the runtime as `runtime/assets` (`Default.xex`
   plus `data/`).
3. Configure and build:

   ```sh
   cd runtime
   cmake --preset linux-amd64-release -DCMAKE_CXX_COMPILER=clang++
   /path/to/rexglue-sdk/out/install/linux-amd64/bin/rexglue codegen \
     naruto_revolution_manifest.toml
   cmake --build --preset linux-amd64-release
   ```

4. Run the native renderer:

   ```sh
   REVOLUTION_NATIVE_VIEW=1 REVOLUTION_NATIVE_VIEW_ONLY=1 \
   REVOLUTION_NATIVE_VIEW_SCALE=1 REVOLUTION_NATIVE_VIEW_FULLSCREEN=1 \
   REVOLUTION_NATIVE_VIEW_SHARPNESS=0.5 REVOLUTION_OUT_DIR="$PWD/out" \
   VK_DRIVER_FILES=/usr/share/vulkan/icd.d/intel_icd.json \
   SDL_VIDEO_DRIVER=wayland SDL_AUDIO_DRIVER=pipewire \
   ./out/build/linux-amd64-release/naruto_revolution \
     --game_data_root=assets --gpu_plugin=xenos --vulkan_device=0 \
     --async_shader_compilation=true --vulkan_skip_rendering=true
   ```

## Working name

**Shinobi Storm: Revolution** — public/working name that avoids using the trademark
in the repository name. The game itself is still Naruto Shippuden: Ultimate Ninja
Storm Revolution; see `docs/NAMING.md`.

## Credits

- [ReXGlue SDK](https://github.com/rexglue/rexglue-sdk) — static recompilation runtime.
- [wizydeka-lang/NarutoRevXbox](https://github.com/wizydeka-lang/NarutoRevXbox) — the
  original Revolution runtime and native renderer this work is based on.
- [wizydeka-lang/naruto-storm3-recomp](https://github.com/wizydeka-lang/naruto-storm3-recomp)
  — SDK patches (skip-rendering, Android, netplay) and reference renderer.
- XenonRecomp, XenosRecomp, Xenia, SDL3 and the other projects credited upstream.

## Legal

This is a non-profit fan project with no affiliation to Bandai Namco, CyberConnect2,
VIZ Media, Masashi Kishimoto or Microsoft. Do not commit or distribute game assets,
generated recompiled code, or derived translations. See `docs/LEGAL.md`.
