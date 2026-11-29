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
| `data/sim/dataRegion.cpk` | 304 MB | Regional data/text candidates |
| `data/system/xftool.fnt.xfbin` | 1.1 MB | Font (NUCC) |
| `data/system/nuccMaterial_xbox360.nsh` | 480 KB | Shader library |
| `data/system/nuccPostEffect_xbox360.nsh` | 98 KB | Post-effect shaders |

Header inspection:

- CPK files start with `CPK ` and a `@UTF` table at `0x10`. Standard CRI CPK,
  unencrypted. TOC columns include `CpkHeader`, `TocOffset`, `ContentOffset`,
  `FileName`, `FileOffset`, `FileSize`, `ExtractSize`.
- XFBIN files start with `NUCC`. Text may live inside XFBIN chunks or CPK entries.

## Tooling plan

1. `tools/cpk/cpk_toc.py` — parse `CpkHeader` and TOC, list names/sizes/offsets.
2. `tools/cpk/cpk_extract.py` — extract selected entries; CRILAYLA if compressed.
3. `tools/cpk/cpk_pack.py` — rebuild TOC and container; keep sizes/alignment valid.
4. `tools/xfbin/` — minimal NUCC/XFBIN reader for text chunks and font.
5. `tools/translate/` — extract strings, apply translation, verify counts/encoding.

## First target

Find the main-menu strings and the copyright line. Candidates: `dataRegion.cpk`,
`data.cpk`, `xftool.fnt.xfbin`. If the text is baked into textures, the pipeline
must edit images (PNG/DDS) instead of strings.

Do not commit extracted assets or translated game text to the public repo.
