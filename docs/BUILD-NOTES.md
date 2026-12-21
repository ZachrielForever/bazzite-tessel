# Build bring-up notes

Last completed integration run: [GitHub Actions build #5](https://github.com/andy10115/bazzite-tessel/actions/runs/50726931440). The RPM job reached the compositor before failing; a targeted fix is now in the build script. See the [live Actions page](https://github.com/andy10115/bazzite-tessel/actions) for the retry.

## Verified so far

- The source build uses the upstream Fedora package specifications (45 component directories at the time of initial inspection), with the original source commits and lockfiles.
- Run #5 resolved the full Fedora 45 build dependency transaction and successfully produced **40 binary RPMs** (including the session, shell, settings, dock and wallpapers). The private compositor `tessel-wc` was the first failed build; the remaining specifications and image assembly were not reached.
- Both run #5 base-image preflight jobs completed successfully. Their resolved official Bazzite images and verified digests are:

  - KDE: `ghcr.io/ublue-os/bazzite-deck@sha256:faa4a69aaea99bf28ae8cb632db77a86e8f77a9f7cfa09e9307214d17b7e0a2e`
  - GNOME: `ghcr.io/ublue-os/bazzite-deck-gnome@sha256:6c633f0655a8fac2f74e9c523be4ebf5ec78545c2c0716dc74e9b432c8295bdc`

  These are the upstream base images, **not Tessel rebase targets**. The preflight checks used the legacy Cosign format to match Bazzite's own signing procedure and checked the bootc label. The image jobs will consume the recorded digests, not re-resolve a moving stable tag.

- Local static validation passed for workflow YAML, every embedded Bash run step, both build scripts and the Game Mode bridge. Fixture checks (not live Bazzite sessions) exercised updating both SteamOS Manager TOML defaults, relocating only new vendor accounts, and the bridge's dispatch, native-first sequencing, no exit on failure, and rejection of an unrelated process.

The fixture checks are committed in [tests/test_integration.py](../tests/test_integration.py). To reproduce them on Linux from the repository root, run `python3 -m unittest discover -s tests -v`. They use temporary directories and mock commands, not the host's RPM database or graphical session.

## Fedora 45 compositor compatibility

[Run #5, RPM job](https://github.com/andy10115/bazzite-tessel/actions/runs/50726931440/job/156531899260) failed compiling the private wlroots subproject of `tessel-wc` (source commit `7ecba050246f1b003aa2cfaf1f27ddbbfabeb5e3`). Fedora 45 resolved libinput-devel 1.33.1. Its new `LIBINPUT_SWITCH_CAMERA_LENS_COVER` enum was absent from wlroots' `switch_type_from_libinput` switch, causing GCC's `-Werror=switch`.

The small RPM patch adds a default branch that falls through to the **existing** false return; the caller already ignores/logs unsupported switch events. Existing lid, tablet and keypad-slide handling is unchanged. No system graphics packages, libinput versions, or warning settings are changed. The patch is applied only if its context matches the source commit, with a `.bazzite1` release suffix when applied. If upstream changes the relevant code, the build attempts the upstream source as-is and retains its compiler checks. Delete the patch once upstream handles the newer switch. The compositor now builds first to catch incompatibilities earlier.

Local validation applied the patch to the exact failed source and compiled its switch function with a synthetic libinput 1.33 enum under `-Wall -Wextra -Werror`; recognized and unrecognized switch cases passed. The spec rewrite and shell syntax were checked. Full compilation and the upstream compositor test suite must still pass on the runner.

## Still requires verification

- Completed compile of every RPM and successful artifact upload.
- Image assembly and dependency solver against both official Bazzite bases; safe retention of the base package versions, original session files, updated rpm-ostree database and bootc lint.
- Publication, keyless signature verification, and moving-tag promotion to the exact registry digest.
- Installation/rebase and real hardware session transitions. See [TESTING.md](TESTING.md).

The most significant unknown is how the desktop behaves with Bazzite's already-configured graphical session and shared user state. No physical machine has been rebased. Do not treat this status note as a release announcement; consult the live run for later updates.
