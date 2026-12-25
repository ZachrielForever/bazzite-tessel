# Build bring-up notes

> **Variant matrix note:** these are historical bring-up notes for the
> original single-variant Deck build (now the **`amd` variant** — see
> [VARIANTS.md](VARIANTS.md) and [AMD.md](AMD.md)). The workflow references
> below (`build.yml`, push-to-main publish, `rpm_reuse_run_id`) describe the
> pre-matrix flow; the current flows are `build-shared-rpms.yml` (RPM artifact
> built once per dispatch) + `build-amd.yml` / `build-nvidia-open.yml`
> (PR verify only, manual-dispatch builds, gated publish).

First fully successful integration run: [GitHub Actions build #8](https://github.com/andy10115/bazzite-tessel/actions/runs/50798015403), integration commit `e9da05ad4f0c0fc7a647e2fbcc8891f071172b50`. Both images passed build, bootc/package/session checks, registry upload, Cosign signing and verification, and digest-preserving promotion to `:experimental`. Physical hardware testing has not started.

## Verified so far

- The source build uses the upstream Fedora package specifications (45 component directories at the time of initial inspection), with the original source commits and lockfiles.
- Run #5 resolved the full Fedora 45 build dependency transaction and successfully produced **40 binary RPMs** (including the session, shell, settings, dock and wallpapers). The private compositor `tessel-wc` was the first failed build; the remaining specifications and image assembly were not reached.
- Run #6, #7 and #8 base-image preflight jobs completed successfully. Their resolved official Bazzite images and verified digests are:

  - KDE: `ghcr.io/ublue-os/bazzite-deck@sha256:b746ee32f3af052e095e1af2c8146e254fdacbd4dae38d26987e014ee4a03993`
  - GNOME: `ghcr.io/ublue-os/bazzite-deck-gnome@sha256:c3717ec4fa01ed26befbe25a993548342c38bd7dd1013a8e752527a7bbbd0f3d`

  These are the upstream base images, **not Tessel rebase targets**. The preflight checks used the legacy Cosign format to match Bazzite's own signing procedure and checked the bootc label. The image jobs will consume the recorded digests, not re-resolve a moving stable tag.

- Run #6 successfully produced 45 Fedora 45 binary RPMs from Tessel source commit `aabba864fe2fb2b5238e7deca9080957ff192050`. The compositor's upstream test suite reported 13 passed, 3 skipped, 0 failed; the portal suite reported 3 passed, 0 failed. The RPM artifact was uploaded and downloaded by both image jobs.
- The runtime package transactions completed without removing or upgrading existing packages. KDE installed 82 packages (~358 MiB additional installed size); GNOME installed 66 packages (~350 MiB). These counts include the 45 Tessel RPMs. The post-transaction package preservation checks, vendor session edits, and RPM database relinking all completed in both images before the finalization failure.

- Local static validation passed for workflow YAML, every embedded Bash run step, both build scripts and the Game Mode bridge. Fixture checks (not live Bazzite sessions) exercised updating both SteamOS Manager TOML defaults, relocating only new vendor accounts, and the bridge's dispatch, native-first sequencing, no exit on failure, and rejection of an unrelated process.

The fixture checks are committed in [tests/test_amd.py](../tests/test_amd.py) (evolved from the pre-matrix `tests/test_integration.py`). To reproduce them on Linux from the repository root, run `python3 -m unittest discover -s tests -v`. They use temporary directories and mock commands, not the host's RPM database or graphical session.

## Interim background-effect fixes

The reviewed shell/core and dock downstream patch split, exact source pins, fail-closed identity checks, and CI reuse rules are documented in [BACKGROUND-EFFECTS.md](BACKGROUND-EFFECTS.md). These patches are interim and must be removed after the integration source pins contain the upstream fixes.

## Fedora 45 compositor compatibility

[Run #5, RPM job](https://github.com/andy10115/bazzite-tessel/actions/runs/50726931440/job/156531899260) failed compiling the private wlroots subproject of `tessel-wc` (source commit `7ecba050246f1b003aa2cfaf1f27ddbbfabeb5e3`). Fedora 45 resolved libinput-devel 1.33.1. Its new `LIBINPUT_SWITCH_CAMERA_LENS_COVER` enum was absent from wlroots' `switch_type_from_libinput` switch, causing GCC's `-Werror=switch`.

The small RPM patch adds a default branch that falls through to the **existing** false return; the caller already ignores/logs unsupported switch events. Existing lid, tablet and keypad-slide handling is unchanged. No system graphics packages, libinput versions, or warning settings are changed. The patch is applied only if its context matches the source commit, with a `.bazzite1` release suffix when applied. If upstream changes the relevant code, the build attempts the upstream source as-is and retains its compiler checks. Delete the patch once upstream handles the newer switch. The compositor now builds first to catch incompatibilities earlier.

Local validation applied the patch to the exact failed source and compiled its switch function with a synthetic libinput 1.33 enum under `-Wall -Wextra -Werror`; recognized and unrecognized switch cases passed. The spec rewrite and shell syntax were checked. Run #6 subsequently compiled the patched compositor successfully and passed the enabled upstream checks (three skips).

## Bootc-native finalization and image-only retries

Both image failures in run #6 were caused by `ostree container commit` returning "Not in an ostree-based container environment" **after** successful installation and integration checks. The current [Bazzite Containerfile](https://github.com/ublue-os/bazzite/blob/main/Containerfile) uses `RUN --mount=type=tmpfs,target=/run --network=none bootc container lint` instead. The derivative now follows that same pattern and retains final image lint and registry signing checks.

An optional manual `rpm_reuse_run_id` input (or explicit `RPM-Reuse-Run: <run ID>` commit trailer on a main-branch integration push) reuses the earlier successful RPM and source-commit artifacts. It checks same-repository main-branch workflow provenance, successful compilation, matching Fedora version, exact builder-script blob and downstream patch manifest, then checks the RPM SHA256 manifest. An expired artifact or changed builder fails the retry; leave the input/trailer absent to build fresh. Run #7 successfully reused run #6's artifacts, verified all checksums, and re-uploaded the exact RPM set without recompiling. Other normal builds fetch and compile the requested upstream ref as before. The retry validation was also exercised locally with a mocked GitHub API and a deliberately corrupted RPM fixture.

## Image validation passed; registry login fix

Both run #7 image jobs successfully assembled the derivative, removed the inherited OSTree metadata via Chunkah, validated final OCI labels, passed bootc lint (13 checks passed, 1 skipped, 1 warning), queried the installed Tessel/SDDM/Steam packages, and checked their matching fallback session. The nonfatal lint warning concerns build-generated `/var` content, including DNF/ldconfig caches and the disabled greetd greeter's home configuration; live `/var` remains persistent on a rebase. These files are not required by the enabled Tessel/SDDM stack. No failure was ignored or lint disabled.

Both jobs' first rootful registry login succeeded, but the second, non-root Podman login failed opening the runner's rootless image storage (`/run/user/1001/containers/overlay: permission denied`). Nothing had been pushed yet. The workflow now uses Skopeo for a storage-independent login **before** the container build, writes a private temporary auth file, passes it explicitly to rootful Podman and Skopeo, and sets `DOCKER_CONFIG` for Cosign. The authenticated push and the sign/verify/tag promotion are separate steps; credentials are removed at job completion. Local mocked tests cover the shared auth file, rootful push, and mandatory successful verification before promotion. Run #8 confirmed the fixed login, authenticated upload, signature verification and tag promotion for both images using the same proven RPMs from run #6.

## First signed experimental images (run #8)

These are the **derived** image digests that passed the full workflow, not the upstream base digests.

- KDE: `ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842`
- GNOME: `ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af`

Both have the immutable registry tag `build-50798015403-1` and moving tag `experimental`. CI verified the signature with the exact workflow identity `https://github.com/andy10115/bazzite-tessel/.github/workflows/build.yml@refs/heads/main` and GitHub's OIDC issuer, then verified that each promoted tag resolves to its signed digest. The bootc lint warning about generated `/var` content remains nonfatal. The package visibility for unauthenticated pulls has not been independently checked; the owner should make the selected package public before following [the rebase guide](../README.md#rebase-safely).

## Still requires verification
- Installation/rebase and real hardware session transitions. See [TESTING.md](TESTING.md).

The most significant unknown is how the desktop behaves with Bazzite's already-configured graphical session and shared user state. No physical machine has been rebased. Do not treat this status note as a release announcement; consult the live run for later updates.
