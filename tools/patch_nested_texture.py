#!/usr/bin/env python3
"""Patch one or many textures inside CyberConnect2 XFBIN/CPK assets safely.

Key lesson: the game's texture loader expects the ORIGINAL NUT header. Replacing
the whole NUT (nut_tools DDS->NUT) changes that header and the screen goes black.
This tool keeps the original NUT header and splices only the DXT1/DXT5 pixel
data.

Supported targets
  * nested CPK entry (magic "CPK "): ITOC parts, CRILAYLA; rebuilds the nested
    CPK with hacktools and pads the original outer-CPK slot.
  * direct XFBIN entry (magic "NUCC"): byte-patches the texture in place, no
    repack, same outer slot size.
  * CRILAYLA-compressed outer entries: rejected with a clear error; extract or
    rebuild that CPK with hacktools.cpk.repack first.

Commands
  render   render text to a transparent PNG (default: fan-made notice)
  apply    patch one texture (nested or direct), backup + manifest + verify
  verify   compare the current slot with the backup and the supplied image
  revert   restore the backed-up original slot
  batch    apply a JSON job list, one grouped rebuild per outer entry

Examples
  python3 tools/patch_nested_texture.py render --out work/fanmade/fanmade.png

  python3 tools/patch_nested_texture.py apply \
      --image work/fanmade/fanmade.png \
      --backup work/backup/dataRegion_title_logo_NA.orig

  python3 tools/patch_nested_texture.py apply \
      --entry-dir data/ui/adv/eng \
      --entry-name adv_menuitem_text_title_r00.xfbin \
      --texture <texture-name> --image menu.png

  python3 tools/patch_nested_texture.py verify --manifest work/patch_nested/<job>.json
  python3 tools/patch_nested_texture.py revert --manifest work/patch_nested/<job>.json
  python3 tools/patch_nested_texture.py batch --jobs jobs.json --dry-run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "external"))
sys.path.insert(0, str(ROOT / "tools" / "external" / "xfbin_lib"))

from hacktools import cmp_cri, cpk  # noqa: E402
from xfbin import read_xfbin  # noqa: E402

DEFAULT_GAME_CPK = Path(
    "/home/liveuser/Naruto Ultimate Ninja Storm Revolution Android/"
    "game/data/sim/dataRegion.cpk"
)
DEFAULT_ENTRY_DIR = "data/ui/title/NA"
DEFAULT_ENTRY_NAME = "title_logo_r00.xfbin"
DEFAULT_TEXTURE = "title_logoright00"
DEFAULT_FONT = "/usr/share/fonts/TTF/DejaVuSerif-Bold.ttf"
DEFAULT_LINES = [
    ("FAN MADE - HECHO POR FANS", 30, 8),
    ("Creador detras: Leo", 26, 48),
    ("2026", 34, 82),
]
DEFAULT_MIPS = 4
NESTED_MAGIC = b"CPK "
DIRECT_MAGIC = b"NUCC"
COMPRESSED_MAGIC = b"CRILAYLA"


def log(msg: str) -> None:
    print(f"[patch] {msg}")


def die(msg: str) -> None:
    print(f"[patch][error] {msg}", file=sys.stderr)
    raise SystemExit(1)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(entry_dir: str, entry_name: str) -> str:
    return (entry_dir.strip("/").replace("/", "_") + "_" + entry_name).replace(" ", "_")


def manifest_for(workdir: Path, entry_dir: str, entry_name: str) -> Path:
    return workdir / (safe_name(entry_dir, entry_name) + ".json")


def backup_for(backup_dir: Path, entry_dir: str, entry_name: str) -> Path:
    return backup_dir / (safe_name(entry_dir, entry_name) + ".orig")


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("'", "\\'")
        .replace(":", "\\:")
        .replace(",", "\\,")
        .replace("%", "\\%")
    )


def read_dds(path: Path) -> tuple[bytes, int, int, int, bytes]:
    data = path.read_bytes()
    if len(data) < 128 or data[:4] != b"DDS ":
        die(f"{path} is not a DDS file")
    height = int.from_bytes(data[12:16], "little")
    width = int.from_bytes(data[16:20], "little")
    mips = int.from_bytes(data[28:32], "little") or 1
    fourcc = data[84:88]
    if fourcc not in (b"DXT1", b"DXT5"):
        die(f"{path} is {fourcc!r}, expected DXT1 or DXT5")
    return data, width, height, mips, data[128:]


def prepare_dds(image: Path, workdir: Path, mips: int) -> Path:
    if image.suffix.lower() == ".dds":
        return image
    if image.suffix.lower() != ".png":
        die("--image must be a .png or .dds")
    # Normalize palette/indexed PNGs (common from online editors) to RGBA
    # before texconv; texconv rejects some indexed PNGs with alpha.
    rgba = workdir / (image.stem + "_rgba.png")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(image),
         "-pix_fmt", "rgba", str(rgba)],
        check=True,
    )
    image = rgba
    texconv = ROOT / "tools" / "external" / "texconv.exe"
    if not texconv.exists():
        die(f"missing {texconv}")
    workdir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, WINEDEBUG="-all")
    # texconv parses any argument beginning with "/" as an option, so pass
    # paths relative to the workdir instead of Unix absolute paths.
    subprocess.run(
        ["wine", str(texconv), "-f", "DXT5", "-m", str(mips), "-y",
         "-o", ".", image.name],
        check=True,
        env=env,
        cwd=workdir,
    )
    dds = workdir / (image.stem + ".dds")
    if not dds.exists():
        die(f"texconv did not produce {dds}")
    return dds


def load_nested(path: Path):
    c = cpk.readCPK(str(path))
    if c is None:
        die(f"cannot read nested CPK {path}")
    parts = sorted([e for e in c.filetable if e.filetype == "FILE"], key=lambda e: e.id)
    if not parts:
        die(f"no ITOC FILE parts in {path}")
    blobs: dict[int, bytes] = {}
    with path.open("rb") as f:
        for e in parts:
            f.seek(e.fileoffset)
            d = f.read(e.filesize)
            if d[:8] == COMPRESSED_MAGIC:
                d = cmp_cri.decompressCRILAYLA(d)
            blobs[e.id] = d
    full = b"".join(blobs[e.id] for e in parts)
    return c, parts, blobs, full


def nested_parts_blobs(path: Path):
    c, parts, blobs, full = load_nested(path)
    return c, parts, blobs, full


def find_file_data(full: bytes, texture: str) -> tuple[bytes, int]:
    tmp = Path(tempfile.mkstemp(suffix=".xfbin")[1])
    try:
        tmp.write_bytes(full)
        xf = read_xfbin(str(tmp))
        chunks = [
            c for page in xf.pages for c in page.chunks
            if type(c).__name__ == "NuccChunkTexture" and c.name == texture
        ]
        if len(chunks) != 1:
            die(f"texture {texture!r} found {len(chunks)} times in the XFBIN")
        fd = bytes(chunks[0].file_data or b"")
        if not fd:
            die(f"texture {texture!r} has no file_data")
        pos = full.find(fd)
        if pos < 0 or full.find(fd, pos + 1) >= 0:
            die("texture file_data is missing or not unique in the XFBIN")
        return fd, pos
    finally:
        tmp.unlink(missing_ok=True)


def splice_texture(full: bytes, texture: str, pixel: bytes):
    fd, pos = find_file_data(full, texture)
    if len(pixel) > len(fd):
        die(f"DDS pixel data {len(pixel)} B exceeds texture file_data {len(fd)} B")
    header_len = len(fd) - len(pixel)
    if header_len <= 0 or header_len > 4096:
        die(
            f"implausible NUT header length {header_len} "
            f"(file_data {len(fd)}, pixel {len(pixel)}); wrong mips/format?"
        )
    new_fd = fd[:header_len] + pixel
    new_full = full[:pos] + new_fd + full[pos + len(fd):]
    return new_full, fd, header_len


def read_outer_entry(c, entry_dir: str, entry_name: str):
    hits = [
        e for e in c.filetable
        if (e.dirname or "").rstrip("/") == entry_dir.rstrip("/")
        and e.filename == entry_name
    ]
    if len(hits) != 1:
        die(f"outer entry {entry_dir}/{entry_name} found {len(hits)} times")
    return hits[0]


def read_slot(outer: Path, entry) -> bytes:
    with outer.open("rb") as f:
        f.seek(entry.fileoffset)
        return f.read(entry.filesize)


def decompress_source(source: bytes, workdir: Path):
    """Return (mode, full_xfbin, nested_parts, nested_blobs, nested_meta)."""
    if source[:4] == NESTED_MAGIC:
        p = workdir / "nested_orig.cpk"
        p.write_bytes(source)
        c, parts, blobs, full = nested_parts_blobs(p)
        return "nested", full, parts, blobs, p
    if source[:4] == DIRECT_MAGIC:
        return "direct", source, None, None, None
    if source[:8] == COMPRESSED_MAGIC:
        die(
            "outer entry is CRILAYLA-compressed (not nested/direct XFBIN). "
            "Extract/repack that CPK with hacktools.cpk.repack first."
        )
    die(f"unknown outer entry magic {source[:8]!r}")


def build_new_slot(
    mode: str, full: bytes, parts, blobs, nested_orig: Path, new_full: bytes, slot: int, workdir: Path
) -> bytes:
    if mode == "direct":
        if len(new_full) != slot:
            die(f"direct XFBIN size changed {len(new_full)} != slot {slot}")
        return new_full
    if mode != "nested":
        die(f"bad mode {mode}")
    orig_parts = workdir / "orig_parts"
    mod_parts = workdir / "mod_parts"
    shutil.rmtree(orig_parts, ignore_errors=True)
    shutil.rmtree(mod_parts, ignore_errors=True)
    orig_parts.mkdir(parents=True)
    mod_parts.mkdir(parents=True)
    off = 0
    for e in parts:
        folder, name = e.getFolderFile(str(orig_parts) + "/")
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / name).write_bytes(blobs[e.id])
        folder2, name2 = e.getFolderFile(str(mod_parts) + "/")
        Path(folder2).mkdir(parents=True, exist_ok=True)
        chunk = new_full[off : off + len(blobs[e.id])]
        (Path(folder2) / name2).write_bytes(chunk)
        off += len(blobs[e.id])
    if off != len(new_full):
        die(f"part split mismatch {off} != {len(new_full)}")
    nested_mod = workdir / "nested_mod.cpk"
    cpk.repack(str(nested_orig), str(nested_mod), str(orig_parts) + "/", str(mod_parts) + "/")
    new_nested = nested_mod.read_bytes()
    if len(new_nested) > slot:
        die(f"new nested CPK {len(new_nested)} B does not fit slot {slot} B")
    _c, _p, _b, check = load_nested(nested_mod)
    if check != new_full:
        die("rebuilt nested CPK does not decompress to the patched XFBIN")
    log(f"nested CPK {len(new_nested)} B (slot {slot} B), decompression verified")
    return new_nested + b"\0" * (slot - len(new_nested))


def is_already(current: bytes, new_slot: bytes, mode: str) -> bool:
    if mode == "direct":
        return current == new_slot
    if len(new_slot) != len(current):
        return False
    n = len(new_slot.rstrip(b"\0"))
    return current[:n] == new_slot[:n] and set(current[n:]) == {0}


def write_slot(outer: Path, offset: int, data: bytes, fsync: bool) -> None:
    with outer.open("r+b") as f:
        f.seek(offset)
        f.write(data)
        f.flush()
        if fsync:
            os.fsync(f.fileno())


def apply_group(
    outer: Path,
    c,
    jobs: list[dict],
    workdir: Path,
    backup_dir: Path,
    dry_run: bool,
    fsync: bool,
) -> dict:
    """Patch every texture named by jobs inside ONE outer entry in a single pass.

    Applying textures one job at a time would rebuild the slot from the original
    backup each time and silently discard earlier textures. All jobs therefore
    share one source XFBIN, one rebuild, and one slot write.
    """
    if not jobs:
        die("no patch jobs")
    entry_dir = jobs[0]["entry_dir"]
    entry_name = jobs[0]["entry_name"]
    for job in jobs:
        if (job["entry_dir"], job["entry_name"]) != (entry_dir, entry_name):
            die("apply_group jobs must target the same outer entry")
    if not outer.exists():
        die(f"outer CPK not found: {outer}")
    workdir.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)

    patches = []
    seen = set()
    for job in jobs:
        texture = job["texture"]
        if texture in seen:
            die(f"texture {texture!r} listed twice for {entry_dir}/{entry_name}")
        seen.add(texture)
        image = Path(job["image"])
        dds = prepare_dds(image, workdir, int(job.get("mips", DEFAULT_MIPS)))
        dds_bytes, dw, dh, dmips, pixel = read_dds(dds)
        log(f"{texture}: DDS {dds.name} {dw}x{dh} {dmips} mips, pixel {len(pixel)} B")
        patches.append({
            "texture": texture,
            "image": str(image),
            "dds": str(dds),
            "mips": dmips,
            "dds_sha256": sha256(dds_bytes),
            "pixel": pixel,
        })

    backups = {str(job["backup"]) for job in jobs if job.get("backup")}
    if len(backups) > 1:
        die("apply_group jobs must agree on one backup path")
    backup = Path(backups.pop()) if backups else backup_for(
        backup_dir, entry_dir, entry_name
    )
    manifests = {str(job["manifest"]) for job in jobs if job.get("manifest")}
    if len(manifests) > 1:
        die("apply_group jobs must agree on one manifest path")
    manifest_override = manifests.pop() if manifests else None

    entry = read_outer_entry(c, entry_dir, entry_name)
    slot = entry.filesize
    offset = entry.fileoffset
    current = read_slot(outer, entry)
    if backup.exists():
        source = backup.read_bytes()
        log(f"original slot from backup {backup}")
    else:
        source = current
        backup.write_bytes(current)
        log(f"backed up original slot to {backup}")

    mode, full, parts, blobs, nested_orig = decompress_source(source, workdir)
    if mode == "nested" and len(full) != entry.extractsize:
        die(f"nested XFBIN {len(full)} != outer extractsize {entry.extractsize}")
    new_full = full
    for p in patches:
        new_full, old_fd, header_len = splice_texture(
            new_full, p["texture"], p.pop("pixel")
        )
        p["nut_header_len"] = header_len
        p["file_data_len"] = len(old_fd)
        log(
            f"{mode} {entry_dir}/{entry_name}:{p['texture']} file_data "
            f"{len(old_fd)} B, NUT header {header_len} B preserved"
        )
    new_slot = build_new_slot(
        mode, full, parts, blobs, nested_orig, new_full, slot, workdir
    )

    manifest = {
        "outer_cpk": str(outer),
        "entry_dir": entry_dir,
        "entry_name": entry_name,
        "mode": mode,
        "offset": offset,
        "slot": slot,
        "extractsize": entry.extractsize,
        "backup": str(backup),
        "patches": patches,
        "new_slot_sha256": sha256(new_slot),
        "new_full_sha256": sha256(new_full),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    if len(patches) == 1:
        # Keep the legacy single-texture keys so old manifests/scripts still read.
        p = patches[0]
        manifest.update({
            "texture": p["texture"],
            "image": p["image"],
            "dds": p["dds"],
            "mips": p["mips"],
            "dds_sha256": p["dds_sha256"],
            "nut_header_len": p["nut_header_len"],
        })
    mpath = Path(manifest_override) if manifest_override else manifest_for(
        workdir, entry_dir, entry_name
    )
    mpath.parent.mkdir(parents=True, exist_ok=True)
    mpath.write_text(json.dumps(manifest, indent=2) + "\n")
    log(f"manifest {mpath} ({len(patches)} texture(s))")

    if dry_run:
        log("dry-run: outer CPK not modified")
        return manifest
    if is_already(current, new_slot, mode):
        log("outer slot already contains these patches; nothing to write")
        return manifest
    write_slot(outer, offset, new_slot, fsync)
    check = read_slot(outer, entry)
    if check != new_slot:
        die("outer slot verification failed after write")
    log("outer slot patched and verified")
    return manifest


def apply_one(
    outer: Path,
    c,
    entry_dir: str,
    entry_name: str,
    texture: str,
    image: Path,
    workdir: Path,
    backup_dir: Path,
    mips: int,
    dry_run: bool,
    fsync: bool,
    backup_override: str | None = None,
    manifest_override: str | None = None,
) -> dict:
    return apply_group(
        outer,
        c,
        [{
            "entry_dir": entry_dir,
            "entry_name": entry_name,
            "texture": texture,
            "image": str(image),
            "mips": mips,
            "backup": backup_override,
            "manifest": manifest_override,
        }],
        workdir,
        backup_dir,
        dry_run,
        fsync,
    )


def verify_one(
    outer: Path,
    c,
    entry_dir: str,
    entry_name: str,
    patches: list[dict],
    backup: Path,
    workdir: Path,
    default_mips: int,
) -> None:
    if not backup.exists():
        die(f"backup not found: {backup}")
    if not patches:
        die("no textures to verify")
    workdir.mkdir(parents=True, exist_ok=True)
    entry = read_outer_entry(c, entry_dir, entry_name)
    current = read_slot(outer, entry)
    original = backup.read_bytes()
    mode = original[:4]
    if len(current) != entry.filesize:
        die(f"current slot {len(current)} B != outer entry {entry.filesize} B")
    # A nested CPK may have been repacked since the original slot was backed up,
    # so the outer slot sizes can differ while the decompressed XFBIN is the same.
    if mode == DIRECT_MAGIC and len(original) != entry.filesize:
        die(f"direct backup {len(original)} B != outer entry {entry.filesize} B")
    if mode == NESTED_MAGIC:
        curdir = workdir / "verify_current.cpk"
        origdir = workdir / "verify_orig.cpk"
        curdir.write_bytes(current)
        origdir.write_bytes(original)
        _c1, _p1, _b1, current_full = load_nested(curdir)
        _c0, _p0, _b0, orig_full = load_nested(origdir)
    elif mode == DIRECT_MAGIC:
        current_full, orig_full = current, original
    else:
        die(f"unsupported backup magic {mode!r}")

    checks = {
        "same XFBIN size": len(current_full) == len(orig_full),
        "slot size matches outer entry": len(current) == entry.filesize,
    }
    expected = orig_full
    for p in patches:
        texture = p["texture"]
        dds = prepare_dds(Path(p["image"]), workdir, int(p.get("mips", default_mips)))
        _dds_bytes, _dw, _dh, _dm, pixel = read_dds(dds)
        try:
            expected, old_fd, header_len = splice_texture(expected, texture, pixel)
            current_fd, _ = find_file_data(current_full, texture)
            orig_fd, _ = find_file_data(orig_full, texture)
        except SystemExit as exc:
            die(f"{texture}: {exc}")
        checks[f"{texture}: NUT header preserved"] = (
            current_fd[:header_len] == orig_fd[:header_len]
        )
        checks[f"{texture}: pixel data equals DDS"] = current_fd[header_len:] == pixel
    checks["current XFBIN equals original + all patches"] = current_full == expected
    if mode == NESTED_MAGIC:
        checks["nested slot padding is zero"] = (
            set(current[len(current.rstrip(b"\0")):]) == {0}
        )
    for name, ok in checks.items():
        print(("PASS " if ok else "FAIL ") + name)
    if not all(checks.values()):
        die("verification failed")
    log(
        f"verified {mode} {entry_dir}/{entry_name}: "
        f"{len(patches)} texture(s) ({', '.join(p['texture'] for p in patches)})"
    )


def revert_one(outer: Path, c, entry_dir: str, entry_name: str, backup: Path) -> None:
    if not backup.exists():
        die(f"backup not found: {backup}")
    entry = read_outer_entry(c, entry_dir, entry_name)
    data = backup.read_bytes()
    if len(data) != entry.filesize:
        die(f"backup {len(data)} B != slot {entry.filesize} B")
    write_slot(outer, entry.fileoffset, data, False)
    if read_slot(outer, entry) != data:
        die("revert verification failed")
    log(f"reverted {entry_dir}/{entry_name}")


def cmd_render(args) -> None:
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = args.line or [f"{t}|{s}|{y}" for (t, s, y) in DEFAULT_LINES]
    filters = []
    for item in lines:
        try:
            text, size, y = item.rsplit("|", 2)
        except ValueError:
            die(f"--line must be 'text|size|y': {item!r}")
        filters.append(
            f"drawtext=fontfile={args.font}:"
            f"text='{escape_drawtext(text)}':"
            f"fontcolor=white:fontsize={size}:"
            f"x=(w-text_w)/2:y={y}:"
            f"borderw={args.stroke}:bordercolor=black"
        )
    src = f"color=c=black@0.0:s={args.width}x{args.height},format=rgba"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", src,
         "-vf", ",".join(filters), "-frames:v", "1", str(out)],
        check=True,
    )
    log(f"rendered {out} ({args.width}x{args.height})")


def cmd_apply(args) -> None:
    outer = Path(args.outer_cpk)
    c = cpk.readCPK(str(outer)) if outer.exists() else None
    if c is None:
        die(f"cannot read outer CPK: {outer}")
    workdir = Path(args.workdir or ROOT / "work" / "patch_nested")
    backup_dir = Path(args.backup_dir or ROOT / "work" / "backup")
    apply_one(
        outer, c, args.entry_dir, args.entry_name, args.texture,
        Path(args.image), workdir, backup_dir, args.mips, args.dry_run,
        args.fsync, args.backup, args.manifest,
    )


def cmd_verify(args) -> None:
    if args.manifest:
        mpath = Path(args.manifest)
        if not mpath.exists():
            die(f"manifest not found: {mpath}")
        m = json.loads(mpath.read_text())
        outer = Path(m["outer_cpk"])
        entry_dir, entry_name = m["entry_dir"], m["entry_name"]
        backup = Path(m["backup"])
        workdir = Path(args.workdir or mpath.parent)
        patches = m.get("patches")
        if not patches:
            patches = [{
                "texture": m["texture"],
                "image": m["image"],
                "mips": m.get("mips", args.mips),
            }]
        patches = [dict(p) for p in patches]
        if args.image:
            if len(patches) != 1:
                die("--image only overrides a single-texture manifest")
            patches[0]["image"] = args.image
    else:
        outer = Path(args.outer_cpk)
        entry_dir, entry_name = args.entry_dir, args.entry_name
        if not args.backup:
            die("pass --manifest or --backup")
        backup = Path(args.backup)
        if not args.image:
            die("pass --image")
        workdir = Path(args.workdir or ROOT / "work" / "patch_nested")
        patches = [{"texture": args.texture, "image": args.image, "mips": args.mips}]
    c = cpk.readCPK(str(outer))
    if c is None:
        die(f"cannot read outer CPK: {outer}")
    verify_one(outer, c, entry_dir, entry_name, patches, backup, workdir, args.mips)


def cmd_revert(args) -> None:
    if args.manifest:
        mpath = Path(args.manifest)
        if not mpath.exists():
            die(f"manifest not found: {mpath}")
        m = json.loads(mpath.read_text())
        outer = Path(m["outer_cpk"])
        entry_dir, entry_name = m["entry_dir"], m["entry_name"]
        backup = Path(m["backup"])
    else:
        outer = Path(args.outer_cpk)
        entry_dir, entry_name = args.entry_dir, args.entry_name
        if not args.backup:
            die("pass --manifest or --backup")
        backup = Path(args.backup)
    c = cpk.readCPK(str(outer))
    if c is None:
        die(f"cannot read outer CPK: {outer}")
    revert_one(outer, c, entry_dir, entry_name, backup)


def cmd_batch(args) -> None:
    spec = json.loads(Path(args.jobs).read_text())
    outer = Path(args.outer_cpk or spec.get("outer_cpk") or DEFAULT_GAME_CPK)
    c = cpk.readCPK(str(outer))
    if c is None:
        die(f"cannot read outer CPK: {outer}")
    workdir = Path(args.workdir or spec.get("workdir") or ROOT / "work" / "patch_nested")
    backup_dir = Path(args.backup_dir or spec.get("backup_dir") or ROOT / "work" / "backup")
    dry_run = args.dry_run or bool(spec.get("dry_run", False))
    mips = int(args.mips or spec.get("mips", DEFAULT_MIPS))
    jobs = spec.get("jobs") or []
    if not jobs:
        die("jobs file contains no jobs")
    # Group by outer entry: every texture of one XFBIN must be spliced into the
    # same source XFBIN before the single rebuild/write, otherwise later jobs
    # rebuild from the original backup and drop earlier translations.
    groups: dict[tuple[str, str], list[dict]] = {}
    for job in jobs:
        job.setdefault("mips", mips)
        groups.setdefault((job["entry_dir"], job["entry_name"]), []).append(job)
    results = []
    for (entry_dir, entry_name), group in groups.items():
        log(
            f"entry {entry_dir}/{entry_name}: "
            f"{len(group)} texture(s) in one pass"
        )
        results.append(
            apply_group(
                outer, c, group, workdir, backup_dir, dry_run, args.fsync,
            )
        )
    log(
        f"batch complete: {len(results)} entry/entries, "
        f"{len(jobs)} texture(s), dry_run={dry_run}"
    )


def add_common(p: argparse.ArgumentParser, image: bool = False) -> None:
    p.add_argument("--outer-cpk", default=str(DEFAULT_GAME_CPK))
    p.add_argument("--entry-dir", default=DEFAULT_ENTRY_DIR)
    p.add_argument("--entry-name", default=DEFAULT_ENTRY_NAME)
    p.add_argument("--texture", default=DEFAULT_TEXTURE)
    p.add_argument("--mips", type=int, default=DEFAULT_MIPS)
    p.add_argument("--workdir", default=None)
    p.add_argument("--manifest", default=None)
    if image:
        p.add_argument("--image", default=None)


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("render", help="render text to a transparent PNG")
    r.add_argument("--out", required=True)
    r.add_argument("--font", default=DEFAULT_FONT)
    r.add_argument("--width", type=int, default=1024)
    r.add_argument("--height", type=int, default=128)
    r.add_argument("--stroke", type=int, default=2)
    r.add_argument("--line", action="append", help="text|fontsize|y")
    r.set_defaults(func=cmd_render)

    a = sub.add_parser("apply", help="patch one texture")
    add_common(a)
    a.add_argument("--image", required=True)
    a.add_argument("--backup", default=None)
    a.add_argument("--backup-dir", default=None)
    a.add_argument("--dry-run", action="store_true")
    a.add_argument("--fsync", action="store_true")
    a.set_defaults(func=cmd_apply)

    v = sub.add_parser("verify", help="verify current slot vs backup/image")
    add_common(v, image=True)
    v.add_argument("--backup", default=None)
    v.set_defaults(func=cmd_verify)

    rv = sub.add_parser("revert", help="restore the backed-up original slot")
    add_common(rv)
    rv.add_argument("--backup", default=None)
    rv.set_defaults(func=cmd_revert)

    b = sub.add_parser("batch", help="apply a JSON list of jobs")
    b.add_argument("--jobs", required=True)
    b.add_argument("--outer-cpk", default=None)
    b.add_argument("--workdir", default=None)
    b.add_argument("--backup-dir", default=None)
    b.add_argument("--mips", type=int, default=None)
    b.add_argument("--dry-run", action="store_true")
    b.add_argument("--fsync", action="store_true")
    b.set_defaults(func=cmd_batch)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
