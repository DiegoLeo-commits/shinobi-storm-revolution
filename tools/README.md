# Tools

All pipelines are command-line (Python 3.11+ / bash). No GUI engine is required.
The C++ runtime is only for hooks and rendering; text/assets are handled here.

## Planned

| Tool | Purpose |
| --- | --- |
| `cpk/cpk_toc.py` | Parse CpkHeader + TOC, list entries |
| `cpk/cpk_extract.py` | Extract selected entries (raw and CRILAYLA) |
| `cpk/cpk_pack.py` | Repack a CPK preserving layout |
| `xfbin/xfbin_dump.py` | List NUCC/XFBIN chunks and strings |
| `translate/extract.py` | Pull text candidates into a table |
| `translate/apply.py` | Apply translated strings and verify counts |

## Conventions

- Never write into the original game folder; work on a copy or under `work/`.
- Keep `work/`, `extracted/`, `*.cpk` and `*.xfbin` out of Git.
- Every script prints a deterministic summary and exits non-zero on mismatch.
- Record each pipeline run in `JOURNAL.md`.
