#!/usr/bin/env python3
"""Replace one raw USM movie inside a CRI CPK, in place.

The game reads a movie entry using the CPK TOC FileSize/ExtractSize and the
CRID/USM headers. A replacement shorter than the original slot therefore needs
three coordinated edits:

  * write the new USM over the old slot and zero the remaining slot bytes;
  * set the TOC FileSize and ExtractSize to the new USM size;
  * subtract the size delta from the CPK header's EnabledPackedSize and
    EnabledDataSize totals.

The physical slot (the gap up to the next TOC entry) is left allocated, so no
other entry offset changes. The script refuses non-USM entries and entries
whose physical slot is too small for the replacement.

Usage:
  python3 tools/movie/replace_usm.py \
    --cpk "$GAME/data/disc/movie.cpk" \
    --entry data/movie/opening.usm \
    --usm work/movies/opening.usm \
    --backup work/backup/opening_before.usm

  python3 tools/movie/replace_usm.py ... --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "external"))
sys.path.insert(0, str(ROOT / "tools" / "cpk"))

from hacktools import cpk  # noqa: E402
from cpk_toc import UTF  # noqa: E402

TOC_PACKET = 0x10
USM_MAGIC = b"CRID"


def log(msg: str) -> None:
    print(f"[usm] {msg}")


def die(msg: str) -> None:
    print(f"[usm][error] {msg}", file=sys.stderr)
    raise SystemExit(1)


def find_entry(c, entry: str):
    dirname, _, filename = entry.strip("/").rpartition("/")
    hits = [
        e for e in c.filetable
        if e.filetype == "FILE"
        and (e.dirname or "").rstrip("/") == dirname
        and e.filename == filename
    ]
    if len(hits) != 1:
        die(f"entry {entry!r} found {len(hits)} times")
    return hits[0]


def read_header_utf(cpk_path: Path) -> tuple[UTF, int, int]:
    with cpk_path.open("rb") as f:
        f.seek(0x10)
        buf = f.read(0x800)
    size = struct.unpack_from(">I", buf, 4)[0] + 8
    table = UTF(buf[:size])
    row_start = 0x10 + table.rows_offset
    packed = row_start + next(
        c.row_offset for c in table.columns if c.name == "EnabledPackedSize"
    )
    data = row_start + next(
        c.row_offset for c in table.columns if c.name == "EnabledDataSize"
    )
    return table, packed, data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cpk", required=True, type=Path)
    ap.add_argument("--entry", default="data/movie/opening.usm")
    ap.add_argument("--usm", required=True, type=Path)
    ap.add_argument("--backup", type=Path, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    new_usm = args.usm.read_bytes()
    if new_usm[:4] != USM_MAGIC:
        die(f"{args.usm} does not start with {USM_MAGIC!r}")
    if not args.cpk.exists():
        die(f"CPK not found: {args.cpk}")

    c = cpk.readCPK(str(args.cpk))
    if c is None:
        die(f"cannot read CPK: {args.cpk}")
    entry = find_entry(c, args.entry)
    old_size = entry.filesize
    new_size = len(new_usm)

    # The physical slot ends at the next TOC entry, not at FileSize.
    next_offsets = [
        e.fileoffset for e in c.filetable
        if e.filetype == "FILE" and e.fileoffset > entry.fileoffset
    ]
    slot_end = min(next_offsets) if next_offsets else args.cpk.stat().st_size
    available = slot_end - entry.fileoffset
    if new_size > available:
        die(
            f"new USM {new_size} B does not fit physical slot {available} B "
            f"(entry FileSize {old_size} B)"
        )

    header, packed_pos, data_pos = read_header_utf(args.cpk)
    old_packed = struct.unpack_from(">Q", header.buf, packed_pos - 0x10)[0]
    old_data = struct.unpack_from(">Q", header.buf, data_pos - 0x10)[0]
    if old_packed != old_data:
        log(f"warning: header totals differ ({old_packed} vs {old_data})")
    toc = header.row(0)
    toc_offset = int(toc["TocOffset"])
    toc_utf = toc_offset + TOC_PACKET
    file_size_pos = toc_utf + entry.filesizepos
    extract_size_pos = toc_utf + entry.extractsizepos

    # Verify the TOC locations before touching anything.
    with args.cpk.open("rb") as f:
        f.seek(file_size_pos)
        if struct.unpack(">I", f.read(4))[0] != old_size:
            die("TOC FileSize position mismatch")
        f.seek(extract_size_pos)
        if struct.unpack(">I", f.read(4))[0] != entry.extractsize:
            die("TOC ExtractSize position mismatch")
        f.seek(entry.fileoffset)
        if f.read(4) != USM_MAGIC:
            die(f"entry {args.entry} is not a raw USM (no CRID)")

    result = {
        "cpk": str(args.cpk),
        "entry": args.entry,
        "offset": entry.fileoffset,
        "physical_slot": available,
        "old_size": old_size,
        "new_size": new_size,
        "delta": old_size - new_size,
        "file_size_pos": file_size_pos,
        "extract_size_pos": extract_size_pos,
        "packed_pos": packed_pos,
        "data_pos": data_pos,
        "old_packed": old_packed,
        "old_data": old_data,
        "new_packed": old_packed - (old_size - new_size),
        "new_data": old_data - (old_size - new_size),
    }
    log(json.dumps(result, indent=2))

    if args.dry_run:
        log("dry-run: CPK not modified")
        return 0

    if args.backup:
        args.backup.parent.mkdir(parents=True, exist_ok=True)
        with args.cpk.open("rb") as src, args.backup.open("wb") as dst:
            src.seek(entry.fileoffset)
            remaining = old_size
            while remaining:
                chunk = src.read(min(remaining, 1 << 20))
                if not chunk:
                    die("short read while backing up entry")
                dst.write(chunk)
                remaining -= len(chunk)
        args.backup.with_suffix(args.backup.suffix + ".json").write_text(
            json.dumps(result, indent=2) + "\n"
        )
        log(f"backed up current slot to {args.backup}")

    with args.cpk.open("r+b") as f:
        f.seek(entry.fileoffset)
        f.write(new_usm)
        f.write(b"\0" * (available - new_size))
        f.seek(file_size_pos)
        f.write(struct.pack(">I", new_size))
        f.seek(extract_size_pos)
        f.write(struct.pack(">I", new_size))
        f.seek(packed_pos)
        f.write(struct.pack(">Q", old_packed - (old_size - new_size)))
        f.seek(data_pos)
        f.write(struct.pack(">Q", old_data - (old_size - new_size)))
        f.flush()
        os.fsync(f.fileno())

    with args.cpk.open("rb") as f:
        f.seek(entry.fileoffset)
        if f.read(new_size) != new_usm:
            die("slot verification failed after write")
        f.seek(file_size_pos)
        if struct.unpack(">I", f.read(4))[0] != new_size:
            die("FileSize verification failed")
        f.seek(extract_size_pos)
        if struct.unpack(">I", f.read(4))[0] != new_size:
            die("ExtractSize verification failed")
    log("CPK entry, TOC sizes, and header totals patched and verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
