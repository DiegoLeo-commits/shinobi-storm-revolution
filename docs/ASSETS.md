# Game assets

The extracted game is 7.7 GB, 170 files. It is not part of this repository.

## Containers

| File | Size | Notes |
| --- | ---: | --- |
| `data/disc/movie.cpk` | 3.9 GB | Movies; biggest weight target |
| `data/sim/stage.cpk` | 1.5 GB | Stages |
| `data/sim/data.cpk` | 1.4 GB | Character/game data |
| `data/disc/adx2.cpk` | 555 MB | Audio (ADX2) |
| `data/sim/sound.cpk` | 360 MB | Sound |
| `data/sim/dataRegion.cpk` | 304 MB | UI, messages, regional data |
| `data/system/xftool.fnt.xfbin` | 1.1 MB | Font (NUCC) |
| `data/system/nuccMaterial_xbox360.nsh` | 480 KB | Shader library |
| `data/system/nuccPostEffect_xbox360.nsh` | 98 KB | Post-effect shaders |

## Confirmed by extraction (2026-11-29)

- CRI CPK: `CPK ` header + `@UTF` tables. Header fields are big-endian:
  `version u16`, `rows_offset u16(+8)`, `strings_offset u32(+8)`,
  `data_offset u32(+8)`, `name_offset u32`, `columns u16`, `row_width u16`,
  `rows u32`; schema at `0x20`.
- Column flags: `0x10` name, `0x20` default value in schema, `0x40` value in row.
- TOC is a `TOC ` packet; the `@UTF` table starts at `+0x10`.
- `dataRegion.cpk` holds:
  - `data/message/XENON/{eng,fre,pol,por,spa}/messageInfo.bin.xfbin`
  - `data/ui/adv/<lang>/adv_*_text_*.xfbin`
  - `data/ui/adv/adv_menu_*.xfbin`, `adv_startmenu_*`
- Large XFBINs are stored as **nested CPKs** with an ITOC and split into
  128 KiB parts. Parts can be CRILAYLA-compressed.
- Menu labels are **NTP3 textures** inside `nuccChunkTexture` chunks, not
  strings. Example: `data/ui/adv/eng/adv_menuitem_text_title_r00.xfbin` is a
  direct NUCC (35,272 B) whose NTP3 texture is **512×68 DXT5**, “Item List”.

## Working pipeline

1. Extract NTP3 from the XFBIN:
   `wine tools/external/nut_tools/nut_tools.exe <file.xfbin>` →
   `Textures/*.dds` + `*.nut`.
2. Edit the DDS/PNG.
3. Encode PNG to DXT5 with `texconv.exe`:
   `wine texconv.exe -f DXT5 -m 1 -y -o out image.png`.
4. Rebuild the NUT:
   `wine nut_tools.exe out/image.dds` → `image.nut` (same size if the texture
   dimensions/format are unchanged).
5. Replace the chunk and repack the XFBIN with `xfbin_lib`; keep the file size
   identical for an in-place CPK patch.
6. Back up the CPK, patch the absolute file offset (`FileOffset + 0x800` in the
   TOC), verify the slice hash, then launch.

First proof: “Item List” → **“LISTA DE OBJETOS”**, patched into
`dataRegion.cpk` at `296,873,984`.

## Tooling plan

- `tools/cpk/cpk_toc.py` — list CPK TOC entries.
- Next: `tools/cpk/cpk_extract.py`, `cpk_pack.py`; nested-CPK/ITOC support.
- `tools/xfbin/` — XFBIN/NTP3 helpers around `xfbin_lib`.
- `tools/translate/` — texture/string extraction, translation, rebuild.

Do not commit extracted assets, textures, or translated game data.
