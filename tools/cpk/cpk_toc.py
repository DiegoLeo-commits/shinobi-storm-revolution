#!/usr/bin/env python3
"""List CRI CPK header and TOC entries.

Implements the @UTF table layout used by CRI (reference: vgmstream cri_utf.c):
  header: magic, table_size(+8), version u16, rows_offset u16(+8),
          strings_offset u32(+8), data_offset u32(+8), name_offset u32,
          columns u16, row_width u16, rows u32; schema at 0x20.
  column: flags u8 + name_offset u32; DEFAULT values live in the schema,
          ROW values live in the fixed-width row section.
  flags: 0x10 name, 0x20 default, 0x40 row; type = flags & 0x0F.

Usage:
  python3 tools/cpk/cpk_toc.py GAME/data/sim/data.cpk
  python3 tools/cpk/cpk_toc.py GAME/data/sim/data.cpk --grep menu,text,font
"""

from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

TYPE_SIZE = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 8, 7: 8, 8: 4, 9: 8, 10: 4, 11: 8, 12: 16}
TYPE_NAME = {0: "u8", 1: "s8", 2: "u16", 3: "s16", 4: "u32", 5: "s32",
             6: "u64", 7: "s64", 8: "f32", 9: "f64", 10: "string", 11: "vldata", 12: "u128"}
FLAG_NAME, FLAG_DEFAULT, FLAG_ROW = 0x10, 0x20, 0x40


@dataclass
class Column:
    flag: int
    type: int
    name: str
    default_offset: int | None = None
    row_offset: int | None = None


class UTF:
    def __init__(self, buf: bytes) -> None:
        if buf[0:4] != b"@UTF":
            raise ValueError(f"not @UTF: {buf[0:4]!r}")
        self.table_size = struct.unpack_from(">I", buf, 4)[0] + 8
        self.version = struct.unpack_from(">H", buf, 8)[0]
        self.rows_offset = struct.unpack_from(">H", buf, 10)[0] + 8
        self.strings_offset = struct.unpack_from(">I", buf, 12)[0] + 8
        self.data_offset = struct.unpack_from(">I", buf, 16)[0] + 8
        self.name_offset = struct.unpack_from(">I", buf, 20)[0]
        self.columns_count = struct.unpack_from(">H", buf, 24)[0]
        self.row_width = struct.unpack_from(">H", buf, 26)[0]
        self.rows_count = struct.unpack_from(">I", buf, 28)[0]
        if self.table_size > len(buf):
            raise ValueError(f"truncated table: {self.table_size} > {len(buf)}")
        self.buf = buf
        self.strings = buf[self.strings_offset:self.data_offset]

        schema_pos = 0x20
        row_col_pos = 0
        self.columns: list[Column] = []
        for _ in range(self.columns_count):
            flag = buf[schema_pos]
            name_off = struct.unpack_from(">I", buf, schema_pos + 1)[0]
            schema_pos += 5
            ctype = flag & 0x0F
            size = TYPE_SIZE.get(ctype)
            if size is None:
                raise ValueError(f"unknown column type {ctype}")
            name = self._cstr(name_off)
            default_off = None
            row_off = None
            if flag & FLAG_DEFAULT:
                default_off = schema_pos
                schema_pos += size
            if flag & FLAG_ROW:
                row_off = row_col_pos
                row_col_pos += size
            self.columns.append(Column(flag, ctype, name, default_off, row_off))

    def _cstr(self, off: int) -> str:
        end = self.strings.index(b"\x00", off)
        return self.strings[off:end].decode("utf-8", "replace")

    @property
    def table_name(self) -> str:
        return self._cstr(self.name_offset)

    def _value(self, ctype: int, pos: int) -> Any:
        if ctype == 10:
            off = struct.unpack_from(">I", self.buf, pos)[0]
            return self._cstr(off)
        if ctype == 11:
            off, size = struct.unpack_from(">II", self.buf, pos)
            return (off, size)
        if ctype == 12:
            return self.buf[pos:pos + 16]
        size = TYPE_SIZE[ctype]
        signed = ctype in (1, 3, 5, 7)
        if ctype == 8:
            return struct.unpack_from(">f", self.buf, pos)[0]
        if ctype == 9:
            return struct.unpack_from(">d", self.buf, pos)[0]
        return int.from_bytes(self.buf[pos:pos + size], "big", signed=signed)

    def row(self, index: int) -> dict[str, Any]:
        row_start = self.rows_offset + index * self.row_width
        out: dict[str, Any] = {}
        for col in self.columns:
            if col.default_offset is not None:
                out[col.name] = self._value(col.type, col.default_offset)
            elif col.row_offset is not None:
                out[col.name] = self._value(col.type, row_start + col.row_offset)
            else:
                out[col.name] = None
        return out

    def rows(self):
        for i in range(self.rows_count):
            yield self.row(i)


def read_utf(path: Path, offset: int) -> UTF:
    with path.open("rb") as f:
        f.seek(offset)
        magic = f.read(4)
        if magic in (b"TOC ", b"ITOC", b"ETOC", b"GTOC"):
            offset += 0x10
            f.seek(offset)
            magic = f.read(4)
        if magic != b"@UTF":
            raise ValueError(f"expected @UTF at 0x{offset:X}, got {magic!r}")
        size = struct.unpack_from(">I", f.read(4), 0)[0] + 8
        f.seek(offset)
        buf = f.read(size)
    return UTF(buf)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cpk", type=Path)
    ap.add_argument("--grep", default="", help="comma-separated case-insensitive terms")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()

    with args.cpk.open("rb") as f:
        if f.read(4) != b"CPK ":
            raise SystemExit("not a CRI CPK")
        f.seek(0x10)
        size = struct.unpack(">I", f.read(4))[0] + 8
    header = read_utf(args.cpk, 0x10)
    print(f"file: {args.cpk} ({args.cpk.stat().st_size} bytes)")
    print(f"header: '{header.table_name}' v{header.version} cols={header.columns_count} "
          f"rows={header.rows_count} row_width={header.row_width}")
    hdr = header.row(0)
    for k, v in hdr.items():
        print(f"  {k} = {v}")

    toc_offset = int(hdr["TocOffset"])
    content_offset = int(hdr.get("ContentOffset", 0))
    if toc_offset >= args.cpk.stat().st_size:
        toc_offset = content_offset + toc_offset
        print(f"TocOffset out of range, using content-relative 0x{toc_offset:X}")
    toc = read_utf(args.cpk, toc_offset)
    print(f"TOC @0x{toc_offset:X}: '{toc.table_name}' cols={toc.columns_count} "
          f"rows={toc.rows_count} row_width={toc.row_width}")
    print("columns: " + ", ".join(f"{c.name}:{TYPE_NAME.get(c.type)}"
                                  f"{'/D' if c.default_offset is not None else ''}"
                                  f"{'/R' if c.row_offset is not None else ''}"
                                  for c in toc.columns))

    terms = [t.strip().lower() for t in args.grep.split(",") if t.strip()]
    name_col = next((c.name for c in toc.columns
                     if c.name.lower() in ("filename", "file_name", "name")), None)
    if not name_col:
        raise SystemExit("no filename column")
    shown = matches = 0
    for i, row in enumerate(toc.rows()):
        filename = str(row.get(name_col, ""))
        dirname = str(row.get("DirName", "") or "")
        name = f"{dirname}/{filename}" if dirname and dirname != "<NULL>" else filename
        hit = not terms or any(t in name.lower() for t in terms)
        matches += int(hit and bool(terms))
        if hit and shown < args.limit:
            print(f"  [{i}] {name}  off={row.get('FileOffset')} "
                  f"size={row.get('FileSize')} extract={row.get('ExtractSize')}")
            shown += 1
    if terms:
        print(f"matches: {matches} (shown {shown})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
