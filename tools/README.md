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

## Conventions

- Never write into the original game folder without a backup.
- Keep `work/`, `extracted/`, `*.cpk`, `*.dds`, `*.nut` out of Git.
- Print deterministic summaries; record runs in `JOURNAL.md`.
