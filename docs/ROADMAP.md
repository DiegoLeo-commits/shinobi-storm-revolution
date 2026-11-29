# Roadmap

Order chosen to unblock the most work with the least risk. Dates are targets, not
promises.

## Phase 1 — Asset pipeline (current)

- [x] Identify container formats: CRI CPK (`CPK` + `@UTF` TOC, unencrypted),
      NUCC XFBIN font.
- [ ] Implement `tools/cpk/cpk_toc.py`: parse header + TOC, list files.
- [ ] Implement extraction/repack (raw entries first; CRILAYLA if needed).
- [ ] Locate main-menu text and the copyright string (string table vs texture).
- [ ] Translate one menu entry + change copyright to 2026; repack; verify in game.

## Phase 2 — Content editing

- [ ] Translation pipeline (extract → edit → apply → repack), glossary, QA.
- [ ] Weight reduction: remove/replace `movie.cpk` (3.9 GB), `adx2.cpk` (555 MB),
      `sound.cpk` (360 MB); test story/menu references.
- [ ] Rename experiment: title screen/menu strings to the working name.

## Phase 3 — 60 fps

- [ ] Decide route: frame generation/interpolation in the native renderer (preferred)
      vs engine timestep patch (risky).
- [ ] Prototype interpolation with the 30 Hz game tick; measure latency/artifacts.
- [ ] Settings: internal scale, upscaler, sharpness, fullscreen.

## Phase 4 — Android

- [ ] Apply `patches/rexglue-android.patch` (NDK r30, C++ shared, ANativeWindow).
- [ ] Build `libmain.so` + app shell; touch controls; filesystem picker.
- [ ] Validate Vulkan 1.1 + buffer device address; performance on target phone.

## Phase 5 — Netplay / online

- [ ] Apply `patches/rexglue-netplay.patch`; verify two PC instances on LAN.
- [ ] Map the game's session/protocol behavior from logs and hooks.
- [ ] Android parity.
- [ ] Relay/matchmaking service for PC + Android; NAT traversal; version checks.

## Cross-cutting

- Journal every session.
- Never commit game assets, generated code, or secrets.
- Keep the SDK patch set reproducible (`patches/README.md`).
