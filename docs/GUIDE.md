# Bazzite Tessel — build and integration guide

Community experiment, not an official Bazzite, Tessel, or Nobara image.

## Current state and confirmed target

The current integration is a thin derivative of the official Bazzite images. It makes Tessel the intended Desktop Mode session while temporarily retaining the original KDE or GNOME desktop for bring-up. That fallback is scaffolding, not the product goal.

The confirmed final target is:

- `bazzite-tessel-mesa` from `bazzite-deck`, preserving Game Mode alongside Tessel Desktop Mode.
- `bazzite-tessel-nvidia-open` from non-Deck `bazzite-nvidia-open`, desktop-only with no gamescope/SteamOS Manager pairing.
- A soft AMD/Mesa versus NVIDIA split; shared Mesa components used by Intel are acceptable, so this is not a vendor-exclusion project.
- NVIDIA Open only; no Pascal, proprietary LTS driver path, or `bazzite-deck-nvidia` variant.
- No KDE/GNOME fallback sessions or desktop environments in either final image. Any shared library that remains must be explicitly justified.

The existing KDE/GNOME matrix is temporary integration coverage. Exact variant manifests, base/Tessel pins, and the GPU validation matrix are Phase 1 work.

## Workflow safety

| Event | Verification | RPM/OCI local proof | Registry publication |
| --- | --- | --- | --- |
| Every pull request targeting `main` | Required | Skipped | None |
| Main push matching build paths | Required | Runs after verification | None |
| Manual dispatch | Required | Runs after verification | None |

Phase 0 removes registry login, `packages: write`, `id-token: write`, image push, signing, and moving-tag promotion. Full builds run on ephemeral GitHub runners and their images are discarded after inspection. Each desktop image leg verifies its own base so one desktop's failure cannot suppress the other. Reintroducing publication requires a later reviewed workflow with exact input pins, digest equality checks, protected approval, and hardware evidence.

Pre-publication hardware testing uses a **local development image** or an explicitly exported OCI archive with a recorded digest. General publication does not need to precede hardware testing; only the controlled local development path is used until evidence exists.

All remote GitHub Actions are pinned to full commit SHAs. Pull requests targeting `main` run the complete host-independent suite, including workflow regression guards; test-only changes are included in main-push build triggers. Concurrency is isolated by event and ref so long builds cannot delay or cancel unrelated PR verification.

## Current integration

- Uses upstream Tessel RPM specs and their component-specific source commits and lockfiles. RPMs target Fedora 45 rather than copying another distribution's binaries.
- The private wlroots compositor has a conditional Fedora 45/libinput compatibility patch. Unexpected patch drift must be reviewed rather than silently accepted as a reproducible fix.
- The metapackage avoids the Nobara-branded wallpaper requirement and turns selected optional helpers into weak dependencies. Weak dependencies are disabled during image installation, so required runtime functionality needs explicit validation.
- Tessel's native Wayland session launches `/usr/lib/tessel/tessel-session-launch`.
- The current bring-up explicitly retains SDDM; greetd and `tessel-login` are not enabled. Display-manager policy for the final image remains a separate tested decision.
- Bazzite's SteamOS Manager defaults and autologin helper select `tessel.desktop` in the current bring-up. The derivative's user service continuously reasserts that selection; it will not be carried into the target variants because it overrides a user's saved session choice. Mesa alone retains the Game Mode ↔ Desktop Mode path; NVIDIA Open selects Tessel directly with no Game Mode pairing.
- The installer checks selected core package NEVRAs before and after the DNF transaction. These checks are narrower than a complete package-preservation proof; Phase 2 expands them to the full RPM database with epoch and package identity.
- Current OCI bases are resolved to exact digests and Cosign-verified before assembly. Legacy OSTree labels trigger a verified Chunkah conversion; final images must pass `bootc container lint` and package/session checks.

## Local verification

```sh
python3 -m unittest discover -s tests -v
bash -n scripts/build-rpms.sh
bash -n scripts/install-tessel.sh
bash -n system_files/usr/libexec/bazzite-tessel-return-to-gamemode
```

Fixtures use temporary directories and mocked commands. They do not perform real RPM transactions, systemd changes, compositor signals, or rebases.

For a manual local-proof build, open **Actions → Verify and build Bazzite Tessel (local proof) → Run workflow**. Each image leg's base step records its exact verified base digest, the RPM job records the Tessel source commit, and the image job writes those values to its summary. RPM build logs and manifests are uploaded as temporary Actions artifacts.

An optional `rpm_reuse_run_id` reuses a prior successful RPM artifact only after same-repository, branch, workflow, builder-blob, Fedora-version, and checksum checks. It does not grant any publication capability.

## Historical artifacts

[BUILD-NOTES.md](BUILD-NOTES.md) preserves earlier bring-up history. Those notes and any digests or signatures they mention are historical provenance, not current artifacts from `ZachrielForever/bazzite-tessel`.

The current workflow publishes no image and provides no rebase command; GitHub reported zero Actions runs for this fork on 2026-12-29, when Phase 0 was prepared. Do not treat an old registry digest, a green fixture suite, or a local-proof image as evidence that a host rebase is safe.

## Diagnostic checkpoints

- **Verification:** inspect the fixture and workflow-guard results before debugging a full build.
- **Base check:** if signature verification fails, inspect the upstream key and base reference; never bypass verification to obtain a green build.
- **RPM build:** use `tessel-rpm-logs` for dependency, source, compiler, and upstream `%check` failures.
- **Image assembly:** do not use `--allowerasing` or force a graphics-stack replacement to hide a dependency problem.
- **Local proof:** confirm bootc lint, package/session checks, the exact base digest, and the Tessel commit in the job summary.
- **Runtime:** build success does not establish boot, session-switching, driver, suspend, or rebase compatibility.

## Scope and limitations

No physical hardware validation has occurred. NVIDIA Open desktop-only runtime behavior and Mesa Game Mode transitions remain unverified, as do hybrid graphics, VRR, suspend/resume, and Secure Boot on the applicable variants. Builds also use live Fedora repositories and a moving Fedora builder tag, so current runs record provenance but are not bit-for-bit reproducible.

The final no-fallback transition must inventory desktop sessions, packages, portals, authentication, keyring/Polkit behavior, and shared dependencies. It must not begin with a broad pattern-based package removal.

References:

- [Tessel upstream packaging](https://github.com/GloriousEggroll/tessel-desktop/tree/main/distribution/fedora)
- [Bazzite image finalization](https://github.com/ublue-os/bazzite/blob/main/build_files/bazzite-deck/04-finalize.sh)
- [Bazzite RPM database cleanup](https://github.com/ublue-os/bazzite/blob/main/build_files/cleanup.sh)
- [Bazzite rebase guide](https://docs.bazzite.gg/Installing_and_Managing_Software/Updates_Rollbacks_and_Rebasing/rebase_guide/)
- [Chunkah bootc image conversion](https://github.com/coreos/chunkah)
