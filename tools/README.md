# Tools

All pipelines are command-line. No GUI engine is required. The C++ runtime is
only for hooks and rendering; text/assets are handled here.

## Current

| Tool | Purpose |
| --- | --- |
| `cpk/cpk_toc.py` | Parse `CPK ` + `@UTF` header/TOC; list file paths, sizes, offsets |
| `external/hacktools/` | CPK extraction/repack, ITOC, CRILAYLA (vendored) |
| `external/xfbin_lib/` | Read/write CyberConnect2 XFBIN (`NUCC`) chunks |
| `external/nut_tools/nut_tools.exe` | NTP3/NUT ↔ DDS (wine) |
| `external/texconv.exe` | PNG → DXT1/3/5 DDS (wine) |
| `patch_nested_texture.py` | Safe nested/direct XFBIN texture patcher (DXT1/DXT5; NUT header preserved; batch) |
| `movie/replace_usm.py` | Replace a raw USM movie in a CPK; updates TOC and header totals |

`tools/external/` is not committed (third-party clones/binaries).

## CPK notes

- Header big-endian: `version u16`, `rows_offset u16(+8)`, `strings_offset
  u32(+8)`, `data_offset u32(+8)`, `name_offset u32`, `columns u16`,
  `row_width u16`, `rows u32`; schema at `0x20`.
- Column flags: `0x10` name, `0x20` default, `0x40` row.
- TOC packet: `TOC ` + 0x10-byte header, `@UTF` at `+0x10`.
- File data offset for the outer TOC is `FileOffset + 0x800` in the archives
  inspected; some entries are nested CPKs with their own ITOC.
- CRILAYLA parts: `hacktools.cmp_cri` (compiled C extension).

## Texture pipeline (first proof)

```sh
# 1. XFBIN -> DDS/NUT
wine tools/external/nut_tools/nut_tools.exe file.xfbin

# 2. Edit the image (example: generate Spanish text on transparent RGBA)
ffmpeg -f lavfi -i "color=c=black@0.0:s=512x68,format=rgba" \
  -vf "drawtext=fontfile=/usr/share/fonts/TTF/DejaVuSans-Bold.ttf:\
text='LISTA DE OBJETOS':fontcolor=white:fontsize=32:x=8:y=18" \
  -frames:v 1 edited.png

# 3. PNG -> DXT5
wine tools/external/texconv.exe -f DXT5 -m 1 -y -o dds edited.png

# 4. DDS -> NUT
wine tools/external/nut_tools/nut_tools.exe dds/edited.dds

# 5. Replace chunk + write XFBIN with xfbin_lib (same size), patch CPK
```

Keep a backup of any CPK before patching. Prefer same-size replacements for
in-place patches; otherwise rebuild the TOC with `hacktools.cpk.repack`.

## Safe texture patcher (nested + direct)

`tools/patch_nested_texture.py` implements the safe pipeline learned from the
title copyright. **Do not replace the whole NUT with `nut_tools DDS→NUT`**: the
game needs the original NUT header, and changing it makes the title screen go
black. The patcher keeps the original NUT header, splices only the DXT5 pixel
data, byte-patches the XFBIN (no re-serialization), rebuilds nested CPKs with
`hacktools.cpk.repack`, and writes the result into the original outer-CPK slot
with zero padding. Direct `NUCC` entries are patched in place.

```sh
# render text (default: fan-made notice)
python3 tools/patch_nested_texture.py render --out work/fanmade/title.png

# dry-run: build + verify without touching the game data
python3 tools/patch_nested_texture.py apply --image work/fanmade/title.png \
  --backup work/backup/dataRegion_title_logo_NA.orig --dry-run

# apply (backs up the slot; manifest under work/patch_nested/)
python3 tools/patch_nested_texture.py apply --image work/fanmade/title.png \
  --backup work/backup/dataRegion_title_logo_NA.orig

# verify / revert
python3 tools/patch_nested_texture.py verify --manifest work/patch_nested/<job>.json
python3 tools/patch_nested_texture.py revert --manifest work/patch_nested/<job>.json
```

For many textures use a jobs file:

```json
{
  "outer_cpk": "/path/to/game/data/sim/dataRegion.cpk",
  "workdir": "work/patch_nested",
  "backup_dir": "work/backup",
  "dry_run": true,
  "jobs": [
    {"entry_dir": "data/ui/title/NA", "entry_name": "title_logo_r00.xfbin",
     "texture": "title_logoright00", "image": "work/fanmade/title.png",
     "backup": "work/backup/dataRegion_title_logo_NA.orig"}
  ]
}
```

```sh
python3 tools/patch_nested_texture.py batch --jobs jobs.json --dry-run
```

Jobs that target the same outer entry are spliced into one source XFBIN and
rebuilt once, so listing every texture of a menu is safe. Rebuilding per job
would start from the original backup each time and silently drop earlier
textures. `verify --manifest` accepts the grouped manifest and reconstructs the
expected XFBIN from all recorded patches.

The outer entry is resolved from its `dirname`/`filename` in the CPK TOC, so
there are no hardcoded offsets. `verify` checks that the NUT header is
preserved, the pixel data matches the DDS, and the rest of the XFBIN is
untouched. Palette/indexed PNGs (common from online editors) are normalized to
RGBA with `ffmpeg` before `texconv`, so they can be used directly.
CRILAYLA-compressed outer entries are rejected; extract/repack that
CPK with `hacktools.cpk.repack` first. Do not patch while the game is running.

## Conventions

- Never write into the original game folder without a backup.
- Keep `work/`, `extracted/`, `*.cpk`, `*.dds`, `*.nut` out of Git.
- Print deterministic summaries; record runs in `JOURNAL.md`.
