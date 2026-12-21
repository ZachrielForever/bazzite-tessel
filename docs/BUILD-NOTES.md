# Build bring-up notes

Current integration run: [GitHub Actions build #5](https://github.com/andy10115/bazzite-tessel/actions/runs/50726931440), commit `f29660425d7ffe805e18b2c27e13d62a9ca33c00`.

## Verified so far

- The source build uses the upstream Fedora package specifications (45 component directories at the time of initial inspection), with the original source commits and lockfiles.
- An earlier (superseded) Fedora 45 RPM build resolved the full build dependency transaction and successfully wrote the initial `tessel-archive` RPM. Rust/GTK compilation started for the subsequent component. See [run #1](https://github.com/andy10115/bazzite-tessel/actions/runs/50725149818).
- Both current base-image preflight jobs completed successfully. Their resolved official Bazzite images and verified digests are:

  - KDE: `ghcr.io/ublue-os/bazzite-deck@sha256:faa4a69aaea99bf28ae8cb632db77a86e8f77a9f7cfa09e9307214d17b7e0a2e`
  - GNOME: `ghcr.io/ublue-os/bazzite-deck-gnome@sha256:6c633f0655a8fac2f74e9c523be4ebf5ec78545c2c0716dc74e9b432c8295bdc`

  These are the upstream base images, **not Tessel rebase targets**. The preflight checks used the legacy Cosign format to match Bazzite's own signing procedure and checked the bootc label. The image jobs will consume the recorded digests, not re-resolve a moving stable tag.

- Local static validation passed for workflow YAML, every embedded Bash run step, both build scripts and the Game Mode bridge. Fixture checks (not live Bazzite sessions) exercised updating both SteamOS Manager TOML defaults, relocating only new vendor accounts, and the bridge's dispatch, native-first sequencing, no exit on failure, and rejection of an unrelated process.

The fixture checks are committed in [tests/test_integration.py](../tests/test_integration.py). To reproduce them on Linux from the repository root, run `python3 -m unittest discover -s tests -v`. They use temporary directories and mock commands, not the host's RPM database or graphical session.

## Still requires verification

- Completed compile of every RPM and successful artifact upload.
- Image assembly and dependency solver against both official Bazzite bases; safe retention of the base package versions, original session files, updated rpm-ostree database and bootc lint.
- Publication, keyless signature verification, and moving-tag promotion to the exact registry digest.
- Installation/rebase and real hardware session transitions. See [TESTING.md](TESTING.md).

The most significant unknown is how the desktop behaves with Bazzite's already-configured graphical session and shared user state. No physical machine has been rebased. Do not treat this status note as a release announcement; consult the live run for later updates.
