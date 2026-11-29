# Movies and boot logos

The game stores its cutscenes as raw **CRI USM** entries inside
`data/disc/movie.cpk`. `opening.usm` is the boot opening; the `Scenario*.usm`
entries are story cutscenes. The boot publisher logos are separate textures in
`data/ui/boot_logo/boot_logo.xfbin` (`bandai`, `bng`, `cautions`, `cc2`,
`cesa`, `criware`, `dolby_digital`), all **1280×720 DXT1**.

## Opening movie target format

Extracted from the original `opening.usm`:

| Field | Value |
| --- | --- |
| Container | CRI USM (`CRID`, `CRIUSF_DIR_STREAM`) |
| Video | MPEG-1, 1280×720, 30 fps |
| Original length | 43.0 s, 1290 frames |
| Audio | ADX, 48 kHz, stereo, two `@SFA` streams, `codec_version 4` |
| Original slot | 89,856,704 B at `movie.cpk` offset 4096 |

The two audio streams are identical in the shipping file; the builder below
writes the same ADX twice to match the stream table.

**Match the original timeline.** The opening scene advances on the original
43.0 s / 1290-frame boundary. A shorter replacement leaves the scene waiting on
a black screen until a button press; a longer replacement (70 s / 2100 frames
was tested) made the game exit instead of playing it. Loop or trim the source
to exactly 43.0 s and 1290 frames at 30 fps.

**Keep 1280×720 MPEG-1.** A 1920×1080 MPEG-1 replacement was decoded as
garbage by the game's player. Also use a healthy bitrate: 14–16 Mbps CBR gave
clean frames; ~2 Mbps output looked blocky and the small stream buffer stuttered.

## Build a replacement USM

`cricodecs` is the external CLI used for ADX encoding and USM muxing (download
the Linux x86_64 release; it is not committed):

```sh
# video: 1280x720, 30 fps, MPEG-1, 16 Mbps target
ffmpeg -i input.mkv -vf "scale=1280:720:flags=lanczos,fps=30" \
  -c:v mpeg1video -b:v 16M -maxrate 20M -bufsize 4M -g 15 -bf 2 \
  -pix_fmt yuv420p -an video.m1v

# audio: 48 kHz stereo PCM -> ADX mode 3
ffmpeg -i input.mkv -vn -ac 2 -ar 48000 -c:a pcm_s16le audio.wav
cricodecs --encode -f adx audio.wav -o audio.adx --mode 3

# USM: one video plus two identical audio streams
cricodecs --build -f usm video.m1v \
  --audio audio.adx --audio audio.adx -o opening.usm
```

Check the result before touching the game:

```sh
cricodecs -m opening.usm
# VIDEO_HDRINFO: 1280x720, 30/1 fps, mpeg_codec 1
# two AUDIO_HDRINFO: 48000 Hz, 2 ch
```

## Patch `movie.cpk`

`replace_usm.py` edits the movie entry in place. It refuses non-USM entries and
sizes that do not fit the physical slot, backs up the current slot, writes the
new bytes, zeros the rest, and updates:

- TOC `FileSize` and `ExtractSize` to the new USM size;
- CPK header `EnabledPackedSize` and `EnabledDataSize` by the size delta.

```sh
python3 tools/movie/replace_usm.py \
  --cpk "$GAME/data/disc/movie.cpk" \
  --entry data/movie/opening.usm \
  --usm opening.usm \
  --backup work/backup/opening_before.usm

# safe first pass
python3 tools/movie/replace_usm.py ... --dry-run
```

The physical slot is the gap to the next TOC entry, so other movie offsets stay
unchanged. The original 89,856,704-byte opening slot has ample room; the
replacement does not need to be padded to the old size.

## Boot logos

Use the texture patcher; it accepts DXT1 and DXT5 and preserves the original NUT
header:

```sh
# replace the CyberConnect2 logo (cc2) with a 1280x720 DXT1 image
python3 tools/patch_nested_texture.py apply \
  --entry-dir data/ui/boot_logo --entry-name boot_logo.xfbin \
  --texture cc2 --image logo.dds \
  --workdir work/patch_nested/boot_logo \
  --backup work/backup/boot_logo.xfbin.orig
```

To remove every boot logo, apply the same black 1280×720 DXT1 texture to all
seven names through a grouped `jobs.json`. The black textures compress well and
the nested CPK still fits the original 158,400-byte slot. The game keeps the
boot-logo timeline, so the result is a black screen for that interval, then the
opening movie. The autosave notice is a separate system screen, not a logo.

`verify` cannot distinguish several identical file_data blobs; for an all-black
batch, verify by parsing the XFBIN and checking each texture's pixel payload is
zero (the patcher's apply already verifies the nested CPK decompresses).
