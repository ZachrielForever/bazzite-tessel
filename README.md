# Bazzite Tessel

An experimental, unofficial, source-built [Bazzite](https://github.com/ublue-os/bazzite) variant for [Tessel Desktop](https://github.com/GloriousEggroll/tessel-desktop), currently targeting Fedora 45.

**Repository:** https://github.com/ZachrielForever/bazzite-tessel

## Current status: source bring-up, local proof only

This fork **does not push, sign, or promote OCI images**. Phase 0 safety work began on **2026-12-29**; the current branch replaces the old thin OCI derivative with Bazzite's own source-build structure at audited upstream commit `8fc60394780ae61d5c085ed53602d577599dceb7`.

Current images are explicitly marked `bring-up`. They are not final no-fallback images, are not recommended for rebase, and have not established hardware parity. The exact KDE/GNOME package keep/remove manifest is still pending. Older build notes are historical provenance, not installation instructions.

The workflow has two safety levels:

- **Every pull request targeting `main`:** shell/Python/workflow checks and the complete host-independent test suite. RPM and image jobs do not run.
- **Main pushes matching build paths and manual dispatches:** verification, a pinned RPM build, then independent source-image builds on ephemeral Ubuntu 26.04 runners. Images are rechunked, linted, inspected under `localhost/` tags, and the runners are discarded. Local rechunk preserves the raw input. Registry publication remains disabled.

## Confirmed target

| Variant | Bazzite source stages | Session contract |
| --- | --- | --- |
| `bazzite-tessel-mesa` | Kinoite core + Deck + Tessel | Game Mode and Tessel Desktop Mode, with saved-choice switching |
| `bazzite-tessel-nvidia-open` | Kinoite core + NVIDIA Open + Tessel | **desktop-only**; no gamescope/SteamOS Manager pairing |

- Both variants start from the same pinned Kinoite base; Deck or NVIDIA behavior comes from explicit build stages, not image-name substring checks.
- The GPU split is soft: Mesa components shared with Intel are acceptable.
- NVIDIA Open on the OGC kernel only. Pascal, proprietary LTS, DX, GNOME/Silverblue, and `bazzite-deck-nvidia` are out of scope.
- The final images must have **no KDE/GNOME fallback** sessions or desktop environments. Any retained base-desktop material in a bring-up image is temporary scaffolding and must be removed with an explicit, reviewed package manifest before wider testing or publication.

## Source layout

- `build.py` — authoritative variant table, exact external input pins, local resolver/builder/rechunk commands. Publication commands are intentionally absent.
- `Containerfile` — Bazzite's multi-stage build with a read-only, reviewed Tessel RPM context.
- `build_files/` — upstream core/Deck/NVIDIA stages plus `bazzite-tessel/` for artifact guards, installation, session configuration, and validation.
- `system_files/tessel/` — explicit Mesa/NVIDIA payload allowlists with regular-file and symlink guards. Mesa alone receives the Game Mode return bridge.
- `build_files/download-pins.json` — tagged/full-commit download URLs, SHA-256 digests, the Jupiter checksum manifest, and the tracked Steam bootstrap manifest pin.
- `scripts/build-rpms.sh` — pinned Tessel RPM producer with fresh-output enforcement and payload-aware, self-describing artifacts.

Build order is `core → Deck/NVIDIA → Tessel → reset-mtimes → image-info → initramfs → finalize → cleanup → bootc lint`. Bazzite retains ownership of account relocation, repository finalization, initramfs generation, and RPM-database cleanup.

## Local verification

```sh
unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
python3 -m unittest -v test_builder.py
python3 -m unittest discover -s tests -v
python3 build.py pins
python3 build.py matrix
```

Fixtures use temporary directories and mocked commands. They do not perform RPM transactions, rebase a host, change systemd state, or signal a real compositor. The workflow tests also syntax-check every embedded Bash block.

## Builds and publication safety

`python3 build.py pins` reports the reviewed Tessel/firmware commits, Kinoite base, akmods/NVIDIA images, Brew, Chunkah, and Fedora builder digests. Each CI image leg independently Cosign-verifies its GHCR inputs before assembly. Other downloaded assets use the named pins and SHA-256 checks in `build_files/download-pins.json`; mutable `releases/latest` and branch URLs are not used. Live DNF repository content can still change, so these pins do not claim bit-for-bit reproducibility. Adjacent RPM checksums provide integrity and recorded provenance, not an independent signing trust root.

See [the build guide](docs/GUIDE.md) for manual local-proof commands and artifact-reuse rules. A **local development image** or explicitly exported OCI archive with a recorded digest is the only pre-publication testing path. Testing uses disposable VMs with **virtual hardware**; physical GPU passthrough is deferred. Never rebase the host for this experiment.

## Documentation

- [Build and integration guide](docs/GUIDE.md) — source layout, pins, build commands, session policy, and limitations.
- [Testing and backups](docs/TESTING.md) — disposable-VM checklist and evidence requirements.
- [Historical build notes](docs/BUILD-NOTES.md) — earlier thin-derivative bring-up history.
