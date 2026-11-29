# ReXGlue SDK patches

Target SDK revision: `c94f5ebdcb3c9d1a460ca48e04f9758448f8d518`
(`v0.10.0-2-gc94f5ebd`). Apply from the SDK checkout root with `git apply --check`
first.

| Patch | Purpose |
| --- | --- |
| `rexglue-vulkan-skip-rendering.patch` | Adds `vulkan_skip_rendering`: command stream, fences and interrupts keep working; draws/resolves/presents do nothing |
| `rexglue-vulkan-presenter-skip.patch` | Wayland fix: the UI presenter returns early when `vulkan_skip_rendering` is set, so it cannot hold the Vulkan queue while presenting a hidden window |
| `rexglue-android.patch` | Android/NDK support (for the Android phase) |
| `rexglue-netplay.patch` | Fake-Xbox-Live netplay setting (for the online phase) |

## Apply and rebuild

```sh
SDK=~/rexglue-sdk
P=$HOME/Proyectos/ShinobiStormRevolution/patches
git -C "$SDK" apply --check "$P/rexglue-vulkan-skip-rendering.patch"
git -C "$SDK" apply "$P/rexglue-vulkan-skip-rendering.patch"
git -C "$SDK" apply --check "$P/rexglue-vulkan-presenter-skip.patch"
git -C "$SDK" apply "$P/rexglue-vulkan-presenter-skip.patch"
(cd "$SDK" && cmake --build out/build/linux-amd64 --config Release \
  --target install --parallel 8)
```

Copy the rebuilt `librexruntime.so` and `librexgpu-xenos.so` next to the game
executable, or relink the game so its post-build step stages them.

Android and netplay patches are kept for their phases; do not apply them to the
desktop runtime unless that phase is active.
