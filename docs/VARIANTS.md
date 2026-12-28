# Variant matrix — repository model, branch policy, and build guide

This repository builds **two variant images** from one shared core:

| Variant | Base image | Output image | Gaming policy |
| --- | --- | --- | --- |
| `amd` | maintainer-supplied, digest-pinned Bazzite AMD (Deck lineage) — **digest UNKNOWN, explicit build input** | `ghcr.io/<owner>/bazzite-tessel-amd` | **included** — gamescope track assumed fail-loud; gamemode (x86_64+i686) + steamos-manager (Terra) **explicitly ADDed** at build time, DM **remains the base's plasmalogin** (sddm switch reverted 2026-12-25 after the handoff failure — see `amd-sddm-handoff-diagnosis.md`; `included-add-gamemode-fail-loud-rest`, user-approved 2026-12-24/25) |
| `nvidia-open` | `ghcr.io/ublue-os/bazzite-dx-nvidia@sha256:809a5eff…` (pinned, Cosign-verified) | `ghcr.io/<owner>/bazzite-tessel-nvidia-open` | **suppressed** per user request (`suppressed-per-user-request-base-unchanged`) |

Both variants share one Tessel RPM build logic, one shared patch set, one
shared installer library, and the proven GTK4 background-effects fix. Variant
differences are **explicit config** (`variants/*.json`), never silent behavior
changes.

## Repository layout (scopes)

Every path belongs to exactly one of three scopes. The scope classifier
(`scripts/check-scope.py`) enforces this mechanically.

```
shared (main core)                     amd (variant)              nvidia-open (variant)
───────────────────────────────        ───────────────────────    ─────────────────────────────
scripts/build-rpms.sh                  Containerfile.amd           Containerfile.nvidia-open
scripts/lib/tessel-common.sh           scripts/install-tessel-amd.sh   scripts/install-tessel-nvidia-open.sh
scripts/check-scope.py                 scripts/build-rpms-amd.sh   scripts/build-rpms-nvidia-open.sh
scripts/select-variant.py             variants/amd.json           variants/nvidia-open.json
scripts/patches/background-effects/    scripts/patches/amd/       scripts/patches/nvidia-open/
system_files/etc/                      system_files/amd/          system_files/nvidia-open/
  (shared GTK4 fix payloads)           (gaming track payloads)     (dock/greeter/fish payloads)
tests/test_background_effect_patches.py tests/test_amd.py         tests/test_nvidia_open.py
tests/test_variants.py                 docs/AMD.md                 docs/NVIDIA-OPEN.md
tests/test_scope_classifier.py         .github/workflows/build-amd.yml
docs/VARIANTS.md (this file)           .github/workflows/         repo_content/nvidia-open/
docs/GUIDE.md, BUILD-NOTES.md,          build-amd.yml
  TESTING.md, BACKGROUND-EFFECTS.md
README.md, keys/, .gitignore,
  .containerignore
.github/workflows/build-shared-rpms.yml
```

Key shared pieces:

- **`scripts/build-rpms.sh`** — the single RPM build script. Byte-identical for
  every variant; variant wrappers (`scripts/build-rpms-<variant>.sh`) only
  select the patch overlay via `TESSEL_PATCH_DIR` and `exec` the shared script.
- **`scripts/patches/background-effects/`** — the reviewed shared patch set.
  Variant overlays (`scripts/patches/amd/`, `scripts/patches/nvidia-open/`)
  compose it via relative symlinks confined within `scripts/patches/`; the
  NVIDIA overlay adds its own `dock-system-icon-dir.patch` as a real file.
- **`scripts/lib/tessel-common.sh`** — source-only shared installer library.
  Currently carries `tessel_gtk4_background_effects_fix`: the proven session-
  wide `GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1` fix (shared
  `/etc/environment.d` payload + guarded, idempotent, fail-closed
  `/etc/environment` append + skel `colors.css` placeholder). Both variant
  installers source this library and call the function — the fix exists
  exactly once.
- **`system_files/etc/`** — shared payloads copied by BOTH variant
  Containerfiles: `environment.d/90-tessel-gtk4-background-effects.conf` and
  `skel/.config/gtk-4.0/colors.css`.
- **`scripts/check-scope.py`** — the two-variant scope classifier (below).
- **`scripts/select-variant.py`** — validates `variants/<name>.json` fail-closed
  and emits the variant's build wiring (`--shell`) or enforces the publication
  gate (`--require-publishable`).

## Branch policy

- `main` is the shared core plus both variant adapters. There are **no
  permanent `amd`/`nvidia` branches**.
- All work happens on **short-lived feature branches that PR into `main`**.
- Every PR is **single-scope**: an `amd` PR touches only `amd` paths, a
  `nvidia-open` PR only `nvidia-open` paths, a shared PR only shared paths.
  Cross-scope edits are rejected in **both directions** by
  `scripts/check-scope.py` (exit 1); unknown paths fail closed for manual
  review (exit 2).
- The **initial variant-matrix PR is the one exception**: it necessarily spans
  all scopes because it creates the model (this branch). Review it as a whole;
  the classifier governs every PR that follows.
- Shared changes (e.g. the shared GTK4 payloads, `build-rpms.sh`, the classifier)
  go through shared-scope PRs; `build-shared-rpms.yml` runs the **full** test
  suite (including both variants' fixture tests) on those PRs, so shared
  changes are verified against every variant.

### Scope classifier usage

```bash
# In CI (each workflow does this against the PR merge-base):
git diff --name-only "$base_sha" | python3 scripts/check-scope.py amd
# Local check:
python3 scripts/check-scope.py nvidia-open Containerfile.nvidia-open docs/NVIDIA-OPEN.md   # rc=0
python3 scripts/check-scope.py nvidia-open Containerfile.amd                              # rc=1 REJECTED
python3 scripts/check-scope.py shared variants/amd.json                                   # rc=1 REJECTED
python3 scripts/check-scope.py amd some/unknown/path                                      # rc=2 REVIEW
```

Each workflow's `pull_request.paths` filter must stay in sync with the
classifier allowlist for its scope; `tests/test_scope_classifier.py` enforces
this in both directions.

## Workflows

| Workflow | PR trigger | Manual dispatch |
| --- | --- | --- |
| `build-shared-rpms.yml` | shared paths → `verify` only (scope guard `shared`, static checks, all patch manifests, full test suite) | builds the RPM artifact **once** with the selected variant overlay (`variant` input: `amd`/`nvidia-open`); uploads `tessel-<variant>-f45-rpms` artifact + provenance; pushes nothing |
| `build-amd.yml` | amd paths → `verify` only (scope guard `amd`) | consumes the RPM artifact from a `build-shared-rpms.yml` run (`rpm_run_id` input, provenance- and content-verified), builds `...-amd` locally, lints, verifies the shared GTK4 fix in-image; **publish only behind gates** |
| `build-nvidia-open.yml` | nvidia-open paths → `verify` only (scope guard `nvidia-open`) | same structure with NVIDIA paths and the pinned base |

Rules common to all three:

- **Pull requests are verification only.** No RPM builds, no image builds, no
  pushes, no signing on PRs. Full builds require an explicit manual dispatch
  or a trusted push to `main` after merge.
- **Experimental publication is authorized for successful main builds** once
  enabled by the variant's scoped publication workflow change. Manual dispatch
  defaults to `publish=no`; `publish=experimental` is also available on `main`.
  Experimental publication permits only the explicitly reviewed open gate
  descriptions in that variant workflow; any new or changed gate fails closed.
  The original `publish=yes` path still requires zero open gates via
  `scripts/select-variant.py <variant> --require-publishable`. All open gates
  remain recorded. There is no automatic stable or latest tag.
- **All actions are pinned to full commit SHAs**; the Tessel source pin
  (`TESSEL_REF`) is a fixed 40-hex commit at workflow level with no dispatch
  override; base images are Cosign-verified where the pre-matrix workflow did
  it (`--new-bundle-format=false --key keys/bazzite-cosign.pub`), and published
  images are signed/verified with the repo's keyless OIDC identity.
- The variant workflows **never compile RPMs**: they consume the artifact
  built once by `build-shared-rpms.yml` and verify its provenance (same repo,
  same commit, shared workflow path, successful dispatch for manual builds;
  same-run successful shared RPM dependency for automatic builds) and content
  (strict checksums, `tessel-commit.txt == TESSEL_REF`, patch inputs/components
  and builder blobs byte-identical to this commit's reviewed files).

### Automatic experimental builds after merge

The shared RPM workflow can also be called by a variant workflow on a push to
`main`. Each variant's scoped workflow PR enables its own unfiltered `main`
push trigger: verify the pinned base and full test suite, call the existing
shared RPM workflow at the same commit with its own overlay, then build and
validate the image from that same run's RPM artifact. The PR scope checks
remain in place on PRs and manual dispatches; a main push tests the already
merged commit. Once the variant's experimental publication change is merged,
a successful build is rechunked if required, linted again, uploaded under
`build-<run-id>-<attempt>`, Cosign-signed and verified by immutable digest.
Only a signed build of the current `main` head may advance `:experimental`.
No PR builds publish. The moving tag is for hardware testing, not a stable
release. The image job serializes publication by variant to prevent tag rollback.
The AMD automatic experimental build uses the verified `bazzite-dx:45.20261125` snapshot
`ghcr.io/ublue-os/bazzite-dx@sha256:c61f3499be1fa03c2351332907cfde9500a2baaf77e714da3c168a49d33e8a08`;
NVIDIA-open retains its reviewed pinned base. Manual AMD dispatch still
requires an explicit base input; experimental publication must use the reviewed
snapshot. No stable release gates are closed by this.

The workflow sets and checks the OCI project-license label
`Apache-2.0 AND GPL-3.0-or-later`, based on [Bazzite's Apache-2.0 license](https://github.com/ublue-os/bazzite/blob/main/LICENSE)
and the pinned [Tessel Cargo manifest](https://github.com/GloriousEggroll/tessel-desktop/blob/5d36a30686be00f3404bf004bde354a5a0107844/Cargo.toml).
This describes the two upstream projects, not an exhaustive license audit of
Fedora or every included package. Existing license notices, source pins,
patches and build recipes are retained. No stable licensing gate is closed.

### Building a variant (manual dispatch)

1. **Build the RPM artifact once** — Actions → *Build shared Tessel RPM
   artifact* → Run workflow → choose `variant` (`amd` or `nvidia-open`).
   Note the run ID.
2. **Build the variant image** — Actions → *Build Bazzite Tessel AMD* (or
   *NVIDIA-open*) → Run workflow:
   - `rpm_run_id`: the run ID from step 1.
   - `base_image` (AMD only): the digest-pinned base
     (`ghcr.io/...@sha256:...`). **The AMD digest is unknown at draft time** —
     the maintainer supplies it; the workflow format-validates and
     Cosign-verifies it. Never invent a digest. (NVIDIA uses the reviewed pin
     in the workflow env.)
   - `publish`: leave `no` for a local proof build (image stays on the
     runner). `experimental` publishes a signed test image from `main` under
     the reviewed experimental policy; `yes` retains the original all-gates
     check and otherwise uses the same experimental tag.
3. The image job assembles the build context **from the variant config**
   (`system_files_allowlist` + `shared_payloads` in `variants/<variant>.json`),
   builds, runs `bootc container lint`, queries key packages, checks the
   fallback session file, and verifies the shared GTK4 fix is present in the
   image via both launch paths (`/etc/environment.d/...` and
   `/etc/environment`).

## Open gates (full-publication / stable-release blockers)

Open gates live in `variants/<variant>.json` (`open_gates`) and continue to
block the original `publish=yes` path until closed by reviewed changes.
For experimental testing only, the workflow recognizes the exact reviewed
text of existing gates; new or modified gate descriptions require review
before experimental publication, too. Current gates include:

- **AMD base image digest unknown** — explicit required input; maintainer must
  supply and Cosign-verify it (`amd`).
- **Gaming stack presence on the chosen AMD base** — the AMD installer still
  gates steam/gamescope and the Deck session helpers fail-loud (`amd`). The
  declared ADD set — gamemode (x86_64 + i686; the i686 libraries ship inside
  gamemode.i686) and steamos-manager (x86_64, Terra repo per
  `gaming_add_repos`) — is no longer assumed: it is a deliberate, user-approved
  **ADDITION** (2026-12-24/25) declared in `variants/amd.json`
  `gaming_add_packages` and installed via build-time repoquery resolution with
  fail-loud verification; the display manager **remains the base's plasmalogin**
  (asserted fail-loud; the earlier sddm switch was reverted 2026-12-25 after
  the logout/greeter handoff failure on the wayland-only no-Xorg base — see
  `amd-sddm-handoff-diagnosis.md`; the NVIDIA variant keeps plasmalogin too;
  the greetd + tessel-login native stack is a planned future workstream)
  (`amd`).
- **GNOME desktop option** — the pre-matrix workflow offered a GNOME matrix;
  the AMD variant pins `kde`. Restoring GNOME is a maintainer decision (`amd`).
- **AMD greeter wallpaper** — the shared `defaults.conf` was repointed
  (fix/bazzite-ification, 2026-12-25) from `/usr/share/backgrounds/default.jxl`
  (probe-verified present on NEITHER AMD base; this corrects the earlier gate
  text) directly at `/usr/share/wallpapers/convergence.jxl` (sha256
  `c30e7061…`, present on both AMD bases and the nvidia-open image); still
  open until a built image's greeter render is visually validated (`amd`).
- **Return to Gaming Mode entry pulled** — the AMD desktop entry is pulled
  from the image payload/allowlist until Big Picture Mode work resumes (user
  decision 2026-12-25; BPM deferred); the helper binary and default-session
  unit remain (`amd`).
- **Licensing** — mixed Apache-2.0/GPL-3.0 payload vs inherited label; explicit
  maintainer decision required (both).
- **Chunkah rechunk** — legacy OSTree label handling before publish (both).
- **NVIDIA gamemode suppression scope** — whether base-shipped GameMode should
  be actively masked on NVIDIA is an open maintainer question; not implemented
  (`nvidia-open`).
- **Plasmalogin visual validation** — greeter render not yet visually validated
  (`nvidia-open`).
- **Hardware/desktop validation** — none has occurred for either variant (both).
- **Existing-users `colors.css`** — already-deployed users must `touch
  ~/.config/gtk-4.0/colors.css` manually (both).
- **Publish path unexercised** — the variant publish flow has never run (both).

## The shared GTK4 background-effects fix

Proven root cause (live VM testing): `gtk4-4.24.1-1.fc45` auto-binds
`ext_background_effect_manager_v1` and creates an effect surface per surface;
Tessel's blur client also creates one, and the protocol allows only **one**
effect object per surface — the compositor kills every stock GTK4 app's
Wayland connection (Error 71). Verified workaround:
`GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1`.

The fix is implemented **once**, in the shared core, and inherited by both
variants:

1. `system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf` →
   `/etc/environment.d/...` (systemd user services), copied by both
   Containerfiles.
2. `tessel_gtk4_background_effects_fix` in `scripts/lib/tessel-common.sh` →
   hash-verifies both payloads, guards the base skel `gtk.css` import, and
   appends the same variable to `/etc/environment` (pam_env / plasmalogin
   sessions) **guarded, idempotent, and fail-closed**: an existing
   `GDK_WAYLAND_DISABLE` line must already be exactly ours; any other value is
   refused rather than clobbered; unrelated lines are preserved byte-for-byte.
3. `system_files/etc/skel/.config/gtk-4.0/colors.css` → skel placeholder
   satisfying the base `gtk.css` line 1 `@import 'colors.css';` for new
   accounts.

Anti-drift: `tests/test_variants.py` pins the payload protocol string to
`GTK_BACKGROUND_EFFECT_PROTOCOL` in
`scripts/patches/background-effects/core-graphics-override.patch`, and pins
both payload SHA256s into the shared library. Dock/shell blur is preserved
(their effects come from Tessel's own blur client, not GTK's binding).

## Variant config schema (`variants/<name>.json`)

Validated fail-closed by `scripts/select-variant.py`: `variant`,
`description`, `base_image` (null or digest-pinned), `base_image_status`
(`unknown-required-explicit-input` | `pinned-verified`), `base_desktop`,
`containerfile`, `installer`, `build_wrapper`, `patch_manifest`, `workflow`,
`system_files_allowlist` (variant-tree payloads), `shared_payloads` (shared
payloads the variant composes), `tessel_ref` (40-hex), `gaming_policy`,
`desktop_only`, `hardwareValidated`, `open_gates`. Referenced files must exist;
unknown variants, schema violations, and unsafe paths exit 2.

## Image identity (shared, fix/bazzite-ification 2026-12-25)

Both variant installers call the shared `tessel_image_identity` (in
`scripts/lib/tessel-common.sh`), which regenerates
`/usr/share/ublue-os/image-info.json` and the identifying `/usr/lib/os-release`
fields so the composed image stops reporting as the base — mirroring upstream
Bazzite's `build_files/image-info.sh`. **Confirmed strings (user decision
2026-12-25 — shared-project branding):** `image-name =
bazzite-tessel-<variant>`, `image-vendor = andy10115`, `image-ref =
ostree-image-signed:docker://ghcr.io/andy10115/bazzite-tessel-<variant>`
(the ref records the canonical registry namespace; it does not decide any
machine's delivery method),
`image-tag`/`image-branch = stable`, `version` = the base version (base date),
`version-pretty = "Bazzite Tessel <variant> (F<version>)"`, plus an additive
`tessel-commit` field. Safety carve-outs: os-release `ID`, `ID_LIKE`,
`VERSION_ID`, `VERSION`, `NAME`, `CPE_NAME` etc. stay byte-identical to the
base; only `VARIANT_ID`, `IMAGE_ID`, `BUILD_ID`, `BOOTLOADER_NAME`,
`OSTREE_VERSION`, `PRETTY_NAME` are rewritten (guarded exactly-one-match,
quoting preserved, atomic fail-closed). The MOTD reads image-info.json, so it
shows the project identity afterwards; uupd derives the image ref from
`bootc status`, not image-info.json. Behavioral fixtures execute the real
PYIDENTITY block against temp files (tests/test_amd.py,
tests/test_variants.py). See docs/AMD.md for the full rationale.

The same branch adds the shared `system_files/usr/` payload tree (new shared
scope prefix in scripts/check-scope.py, with the matching
`system_files/usr/**` PR glob in build-shared-rpms.yml):
`system_files/usr/share/ublue-os/just/60-custom.just` (three ujust recipes —
`tessel-about`, `tessel-verify`, `tessel-motd` — shipped through the base
master justfile's optional `import?` 60-custom.just slot, so no base-owned
file is modified) and `system_files/usr/share/tessel/tessel-verify-pins.txt`
(the hash pins `ujust tessel-verify` checks). Both are copied by both variant
Containerfiles and listed in both variants' `shared_payloads`; behavioral
fixtures execute the real recipe bodies (tests/test_variants.py,
SharedJustRecipesTests).

## Testing

```bash
python3 -m unittest discover -s tests -v     # full suite: shared + amd + nvidia-open
bash -n scripts/*.sh scripts/lib/*.sh        # syntax
```

The suite is fixture-based. Requirements beyond a bare python3: GNU `patch`
and `pyyaml` (three modules import `yaml`) plus `TESSEL_SOURCE_REPO` (a Tessel
clone at the pinned ref) for the `SourceApplicabilityTests` source-export
tests, which skip cleanly without the clone. Bare hosts may lack GNU patch /
pyyaml, so the established method is the disposable pinned `fedora:45`
container on Helius (see `helius-run-fixbranch-tests.sh` in the session
scratch): it installs `git patch python3 python3-yaml`, clones the pinned
Tessel ref, mounts the repo read-only, and runs the full suite there.
