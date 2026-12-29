# Bazzite Tessel

An experimental, unofficial [Bazzite](https://github.com/ublue-os/bazzite) derivative for [Tessel Desktop](https://github.com/GloriousEggroll/tessel-desktop), currently targeting Fedora 45.

**Repository:** https://github.com/ZachrielForever/bazzite-tessel

## Current status: Phase 0 local proof

This fork **does not push, sign, or promote OCI images**. When Phase 0 was prepared on **2026-12-29**, GitHub reported zero Actions runs for this fork, and no image from it is recommended for rebase. Older build notes record earlier integration work and are historical provenance, not current build status or installation instructions.

The workflow now has two safety levels:

- **Every pull request targeting `main`:** shell checks, workflow validation, and the complete host-independent test suite. RPM and image jobs do not run.
- **Main pushes matching build paths and manual dispatches:** the same verification, followed by RPM and OCI image builds on ephemeral runners. Images are linted and inspected locally, then discarded. Registry push, image signing, and moving-tag promotion are disabled.

## Confirmed target

- Build `bazzite-tessel-mesa` from `bazzite-deck`, preserving Game Mode alongside Tessel Desktop Mode.
- Build `bazzite-tessel-nvidia-open` from non-Deck `bazzite-nvidia-open` as **desktop-only**, with no gamescope/SteamOS Manager pairing.
- Use a **soft AMD/Mesa versus NVIDIA split**, not an Intel-exclusion exercise.
- Support **NVIDIA Open only**; Pascal, the proprietary LTS driver path, and `bazzite-deck-nvidia` are out of scope.
- Finish with literally **no KDE/GNOME fallback** sessions or desktop environments in either variant. The current integration retains a fallback only as temporary bring-up scaffolding; it must be removed before wider testing or publication.

The variant manifests, exact base/Tessel pins, and GPU validation matrix are the next implementation phase. The existing KDE/GNOME build matrix is temporary integration coverage, not the final product matrix.

## Local verification

Run the host-independent suite from the repository root:

```sh
python3 -m unittest discover -s tests -v
```

The fixtures use temporary directories and mocked commands. They do not perform RPM transactions, rebase a host, change systemd state, or signal a real compositor.

Shell syntax checks:

```sh
bash -n scripts/build-rpms.sh
bash -n scripts/install-tessel.sh
bash -n system_files/usr/libexec/bazzite-tessel-return-to-gamemode
```

## Builds and publication safety

Open **Actions → Verify and build Bazzite Tessel (local proof)** to inspect verification or manually request a local-proof build. Each desktop image leg resolves and Cosign-verifies its own base digest before assembly, so one desktop's preflight failure does not suppress the other. Build summaries record the base digest and Tessel source commit.

Phase 0 intentionally grants no `packages: write` or `id-token: write` permission and contains no registry login, image push, signing, or tag-promotion step. A green local-proof build is not a published release and is not evidence of hardware compatibility. Pre-publication hardware testing uses a **local development image** or an explicitly exported OCI archive with a recorded digest; it does not require moving-tag publication.

## Documentation

- [Build and integration guide](docs/GUIDE.md) — current workflow, integration design, target contract, and limitations.
- [Historical build notes](docs/BUILD-NOTES.md) — earlier bring-up record, clearly separated from current status.
- [Testing and backups](docs/TESTING.md) — checklist for local development images and any future signed image from this fork.
