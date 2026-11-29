# Engineering journal — Shinobi Storm: Revolution

Running log. Newest entries at the bottom. Every session must append what was done,
what was measured, what failed, and the next step. No secrets in this file.

## 2026-11-29 — Session 1: from ISO verification to 30 fps

### Game image

- ISO: `Naruto Shippuden - Ultimate Ninja Storm Revolution (USA).iso`, XGD3,
  8,738,846,720 bytes.
- Extracted with an XDVDFS parser; file inside the image is `Default.xex`
  (capital D), 11,776,000 bytes.
- SHA-1 `c9c1cf1fc4d7a535542edb1aae19751d4ed7e090` → exact match with the
  ReXGlue project requirement. MD5 `a66c3772f0b578c86b3dc7e043a05869`.
- Full game extracted to `game/`: 170 files, 7.65 GiB.

### Runtime

- First attempted ReXGlue SDK `0.12.0`; the project is written for `0.10.0`
  (`generated/rexglue.cmake` layout). Migrated CMake and sources, built, ran.
- SDK 0.12 + 128 MiB battle arena crashed at boot:
  `BaseHeap::Alloc over the title memory budget` → SIGSEGV writing guest `0x0`.
  With `REVOLUTION_BATTLE_ARENA_MB=62` it ran at ~10 fps but the 62 MiB arena
  is the known battle-loading failure.
- Decision: reproduce the author's exact SDK, **`c94f5ebd`**
  (`v0.10.0-2-gc94f5ebd`). Reverted the project to upstream HEAD, regenerated
  `generated/rexglue.cmake` with `rexglue codegen`, rebuilt.
- Result: 79 MB binary, **517 dispatch entries**, 128 MiB arena works, title and
  menus render.

### Native renderer and patches

- Built XenosRecomp at pinned `990d03b2…`, applied
  `tools/shaders/xenosrecomp-naruto.patch`, built with Clang.
- Built shader cache with `tools/build-shaders.py`: 304 shaders initially.
- Native-only mode needed the SDK setting `vulkan_skip_rendering`, which is not
  in the public SDK. Found it in
  `naruto-storm3-recomp/patches/rexglue-vulkan-skip-rendering.patch`, applied to
  the SDK and rebuilt.
- Native-only still deadlocked on Wayland: the SDK presenter presented the hidden
  game window and held the Vulkan queue; the GPU swap waited on the same queue.
  GDB showed `VulkanPresenter::PaintAndPresentImpl` vs
  `VulkanCommandProcessor::EndSubmission`.
- Added a presenter early-return when `vulkan_skip_rendering` is set
  (`REXCVAR_QUERY(bool, vulkan_skip_rendering)`), rebuilt the runtime.
- Result: stable native-only mode; **30.0 game frames/s** (game tick cap) with
  173–339 draws/frame. Baseline emulated: 9.5 fps.

### Shaders, playtest, crash

- First native run: 225/228 shaders with SPIR-V. The 3 missing sprite shaders were
  captured to `out/shaders/runtime/`; cache rebuilt (307 entries) → **228/228**.
- Playtest 1 crashed after ~1m43s with
  `[FATAL] Call to invalid or unregistered function at guest address 0x82615DD8`
  (SIGABRT, exit 134). Added `0x82615DD8 = {}` to
  `[entrypoint.functions]`, regenerated (517 entries), rebuilt.
- Playtest 2: ~6m17s, 29.3–30.0 fps, 0 FATAL, clean exit 0, no new shader
  captures. End-to-end play confirmed.

## 2026-11-29 — Session 2: project organization

- Created private GitHub repo `DiegoLeo-commits/shinobi-storm-revolution`.
- Local repo at `~/Proyectos/ShinobiStormRevolution`.
- Working public name: **Shinobi Storm: Revolution**.
- Copied runtime source (without assets/generated/out), SDK patches, and created
  docs/roadmap/journal. Token kept outside the repo with mode 600.
- Next: CPK/XFBIN asset pipeline; test translation of the main menu and copyright
  line; rename experiments; then 60 fps frame generation, Android, netplay.

## 2026-11-29 — Session 3: first translated menu texture

- Corrected the CRI `@UTF` parser: header layout is `version u16` +
  `rows_offset u16(+8)`, `strings_offset u32(+8)`, `data_offset u32(+8)`;
  column flags use `0x10` name, `0x20` default, `0x40` row; the TOC is a `TOC `
  packet with `@UTF` at `+0x10`.
- `data.cpk`: 5,125 files (spc/rpg/effect/stage). `dataRegion.cpk`: 5,039 files
  with `data/ui/...` and `data/message/XENON/<lang>/messageInfo.bin.xfbin`.
- Large text assets are **nested CPKs** with an ITOC, splitting an XFBIN into
  128 KiB parts. Compressed parts use CRILAYLA; the first part of
  `adv_startmenu` decompresses to a valid `NUCC` XFBIN (649,164 B).
- Menu labels are **textures**, not strings: the XFBIN has
  `nuccChunkTexture` chunks with NTP3/GIDX textures.
- Extracted `data/ui/adv/eng/adv_menuitem_text_title_r00.xfbin` (direct NUCC,
  35,272 B) and exported its NTP3: **512×68 DXT5**, text “Item List”.
- Pipeline: `nut_tools.exe` (wine) XFBIN→DDS; edit PNG; `texconv.exe` PNG→DXT5;
  `nut_tools.exe` DDS→NUT (same 34,912 B); `xfbin_lib` replaces the NUT chunk
  (same 35,272 B). NUT headers match except the texture data.
- Translated “Item List” → **“LISTA DE OBJETOS”** (DejaVu Sans Bold, transparent
  background). Patched `game/data/sim/dataRegion.cpk` at offset 296,873,984
  (backup `work/backup/dataRegion.cpk.orig`); the patched XFBIN slice hash
  matches; the game launches and renders.
- Next: main menu textures (`adv_startmenu`, nested CPK), copyright 2026,
  `messageInfo` string tables, and style parity with the original brush font.

## 2026-11-29 — Fan-made copyright (title logo)

- The title copyright is the **`title_logoright00`** texture (1024×128 DXT5)
  inside the nested CPK `data/ui/title/NA/title_logo_r00.xfbin` (outer
  `dataRegion.cpk` id 157; slot 167,680 B; extracts 871,088 B).
- First attempt replaced the NUT via `nut_tools DDS→NUT`; the game went black.
  The loader expects the original 112-byte NUT header. Fix: keep the original
  header and splice only the DDS pixel data; byte-patch the XFBIN; rebuild the
  nested CPK with `hacktools.cpk.repack`; write it into the original slot with
  zero padding (new nested 149,220 B ≤ 167,680 B).
- Text: `FAN MADE - HECHO POR FANS` / `Creador detras: Leo` / `2026`
  (DejaVu Serif Bold, white with black border).
- Tool: `tools/patch_nested_texture.py` (`render`, `apply`, `verify`,
  `revert`, `batch`); nested `CPK ` and direct `NUCC` entries; backup +
  manifest + dry-run.
- Verified: `verify` PASS (header preserved, pixel data matches, rest of XFBIN
  unchanged, slot padding zero); the game's title screen shows the fan-made
  text on the normal village scene. Capture:
  `NarutoRevXbox/out/fanmade_splice.png`.
- Next: batch the remaining UI textures; always keep the original NUT header.
- 2026-11-29: Diego Leo's first `Copyright.png` (1024×128, black text with
  alpha) applied to `title_logoright00`; the tool now normalizes palette/indexed
  PNGs to RGBA with `ffmpeg` before `texconv`; game title verified. A new color
  version is pending.

## 2026-11-29 — Session 4: mode selector translated and verified in game

### Tooling fixes

- `patch_nested_texture.py` `batch` now groups jobs by outer entry and splices
  every texture into one source XFBIN before the single rebuild/write. The old
  per-job path rebuilt from the original backup each time and silently kept only
  the last texture. `verify --manifest` now accepts grouped manifests and
  reconstructs the expected XFBIN from all patches.
- `prepare_dds` runs `texconv` with relative paths and `cwd=workdir`; texconv
  parses any argument beginning with `/` as an option, so absolute Unix paths
  failed with `Unknown option`.

### Mode selector textures

- Entry: `data/ui/modesel/eng/modesel_ui_text_r00.xfbin` (nested CPK, outer
  `dataRegion.cpk` offset from the TOC).
- Patched all nine textures: `modesel_text_gamemode`, the four mode titles, and
  their four shadows. Backgrounds are transparent RGBA; original NUT headers
  are preserved.
- Free Battle needed a smaller one-line `BATALLA LIBRE` (font 44) to stay inside
  the title region; Escapadas needed `ESCAPADAS` / `NINJA` in the right half of
  the texture to avoid the game's horizontal wrap seam. Both shadows are fully
  transparent for these two modes; the white shadow silhouette caused the
  duplicate/edge artifacts.
- `final.json` verify: 9/9 header preserved, pixel data equals DDS, current
  XFBIN equals original + all patches, nested slot padding zero. In-game:
  `out/small_free.png` (BATALLA LIBRE, no clip) and
  `out/cycle_3.png` (ESCAPADAS NINJA, no split).

### Next

- Shared footer controls (`Save`, `Options`, `Confirm`, `Return to the Title
  screen`) and the mode description string tables are still English.

## 2026-11-29 — Session 5: movies, boot logos, and the opening timeline

### Facts

- `data/movie/opening.usm` is CRID/USM: MPEG-1 1280×720, 30 fps, **1290 frames
  / 43.0 s**, two ADX 48 kHz stereo tracks. The opening scene advances on that
  43.0 s boundary.
- The boot publisher logos are seven 1280×720 **DXT1** textures in
  `data/ui/boot_logo/boot_logo.xfbin`: `bandai`, `bng`, `cautions`, `cc2`,
  `cesa`, `criware`, `dolby_digital`.
- The player rejects 1920×1080 MPEG-1 (garbled diamonds/“P” frames). A 70 s /
  2100-frame USM made the game exit. A shorter USM leaves a black wait until a
  button press.

### Final state

- Replaced all seven boot-logo textures with black DXT1 1280×720; the boot
  timeline remains but shows no publisher logos. `patch_nested_texture.py` now
  accepts DXT1 as well as DXT5 and preserves the NUT headers.
- Built the opening from the user's Leo clip and Xbox Dump clip, looped/trimmed
  to exactly 43.0 s / 1290 frames at 1280×720 30 fps MPEG-1, 14 Mbps CBR with a
  small dither, plus two ADX mode-3 tracks. USM 77 MB, within the original
  89.8 MB slot.
- Leo plays first, Xbox Dump second; the loop fills the original timeline. The
  title screen appears automatically after 43 s, with no black button-wait.
  Captures: `out/s43_5.png` (LEO), `out/s43_6.png` (Xbox Dump),
  `out/s43_late_4.png` (title).
- Tool: `tools/movie/replace_usm.py` patches a raw USM in a CPK, backs up the
  current slot, writes the new USM, zeros the physical slot remainder, and
  updates TOC `FileSize`/`ExtractSize` plus header `EnabledPackedSize`/
  `EnabledDataSize`. Docs: `tools/movie/README.md`.

### Next

- If the 43 s loop is not the desired edit, change the clip order/loop in
  `tools/movie/README.md` and rebuild; keep 1290 frames at 30 fps.
