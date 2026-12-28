# Bazzite Tessel NVIDIA-open Variant

NVIDIA-open variant of the [variant matrix](VARIANTS.md): a strict
NVIDIA-only derivative of Bazzite dx-nvidia (KDE) with Tessel Desktop,
evolved from the approved uncommitted NVIDIA-open draft. This document covers
only the NVIDIA-open variant; the shared core and the AMD variant are
documented in `docs/VARIANTS.md` ([VARIANTS.md](VARIANTS.md)) and
[AMD.md](AMD.md).

## Scope and gaming policy

`variants/nvidia-open.json` declares
`gaming_policy: "suppressed-per-user-request-base-unchanged"` (GameMode/
gamescope suppressed per user request, NVIDIA driver issues). This variant is
**desktop-only**: no Feral GameMode additions, no gamescope/Steam package,
unit, wrapper, session-entry or default changes; base gaming packages are
snapshotted and must remain byte-unchanged. Whether base-shipped GameMode
should be *actively masked* on NVIDIA is an open maintainer question — not
implemented (see open gates). Suppressed is not disabled.

## Base Image

Digest-pinned and Cosign-verified:
`ghcr.io/ublue-os/bazzite-dx-nvidia@sha256:809a5effbc0135066f0abf05d8d289b8f69577d9cb21e7bf1455fa6f083fa418`

Do not move this pin without re-verifying the signature against
`keys/bazzite-cosign.pub`. Unlike AMD manual dispatch (explicit base input),
this pin is fixed for both manual and automatic builds — deliberate explicit
config.

Tessel source pin: `5d36a30686be00f3404bf004bde354a5a0107844` (workflow-level
`TESSEL_REF`, no dispatch override).

## Architecture

```
Containerfile.nvidia-open              # NVIDIA-only image definition
scripts/install-tessel-nvidia-open.sh  # NVIDIA-only installer (sources shared lib)
scripts/build-rpms-nvidia-open.sh      # Wrapper: selects NVIDIA patch overlay
scripts/patches/nvidia-open/           # NVIDIA patch overlay (composes shared)
  ├── apply_patches.py -> ../background-effects/apply_patches.py  (symlink)
  ├── core-graphics-override.patch -> ../background-effects/...   (symlink)
  ├── dock-background-effect-startup.patch -> ../background-effects/... (symlink)
  ├── shell-background-effect-startup.patch -> ../background-effects/... (symlink)
  ├── validated-shell.sha256 -> ../background-effects/...          (symlink)
  ├── components.json           # NVIDIA manifest (dock: 3 patches, shell: 2)
  ├── dock-system-icon-dir.patch # NVIDIA-specific dock icon patch
  ├── validated-dock.sha256     # Includes post-patch groups.rs hash
  └── SHA256SUMS                # Manifest covering all overlay files
system_files/nvidia-open/       # NVIDIA-only payloads (dock, greeter, fish)
repo_content/nvidia-open/       # NVIDIA-only metadata (logo, provenance)
variants/nvidia-open.json       # Variant declaration (explicit config)
tests/test_nvidia_open.py       # NVIDIA-only tests
.github/workflows/build-nvidia-open.yml  # NVIDIA-only CI (PR verify + gated dispatch)
docs/NVIDIA-OPEN.md             # This file
```

Shared pieces this variant composes (never duplicates):

- `scripts/build-rpms.sh` — the single shared RPM build script (wrapper execs it).
- `scripts/lib/tessel-common.sh` — shared installer library; the installer
  sources it and calls `tessel_gtk4_background_effects_fix`.
- `system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf` and
  `system_files/etc/skel/.config/gtk-4.0/colors.css` — the **shared** GTK4 fix
  payloads, copied by `Containerfile.nvidia-open` from `system_files/etc/`
  (there are no NVIDIA-only copies under `system_files/nvidia-open/etc/`).
- `scripts/patches/background-effects/` — the shared patch set, composed via
  confined symlinks.

## Changes vs Base

### Dock App Menu

The official Bazzite color mark (unmodified, SHA256 `7996f592…`) ships at
`/usr/share/tessel/dock/icons/` under both icon names. The NVIDIA overlay
patch `dock-system-icon-dir.patch` (applied as Patch902 via the shared
`apply_patches.py` framework) adds a root-owned system directory to the icon
lookup **between** the per-user override (`~/.local/share/tessel/dock/icons`,
still first) and the unchanged embedded Nobara fallback.

The framework's `%build` identity check (`sha256sum --strict -c
validated-dock.sha256`) fails the RPM build on any source drift.

### Login Wallpaper

The pinned base's OCI revision is Bazzite commit
`b42cdec64f91b8218ff710724099cce6245805e0` (tag `45.20261125`). That exact
source tag contains `usr/lib/plasmalogin/defaults.conf`, and its
`configure-kde.sh` creates `default.jxl` and `default-dark.jxl` links. The
inspected base image and earlier proof image contain neither the defaults file
nor those links. Investigation proved `configure-kde.sh` ran (its appended pins
file matches byte-for-byte) and isolated the discrepancy to package ownership
and removal during the variant stack: `kde-settings-plasmalogin` provides
`defaults.conf`, while `desktop-backgrounds-compat` provides all three default
wallpaper paths and is required by SDDM. Those owner packages are absent from

> **fix/bazzite-ification update (2026-12-25):** the shared `defaults.conf`
> (both variant copies, byte-identical, test-locked) was repointed from
> `file:///usr/share/backgrounds/default.jxl` to
> `file:///usr/share/wallpapers/convergence.jxl` (sha256 `c30e7061…`, present
> on both variant bases/images), new payload sha256
> `8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1`. The
> installer still restores the `default.jxl`/`default-dark.jxl` symlinks on
> this variant for base-state fidelity, but the greeter no longer depends on
> them. See docs/AMD.md and variants/amd.json gate `greeter-branding-wallpaper`.
the final image; Deck installs SDDM and DX later removes it. The exact DNF
transaction is not directly log-verified, so no stronger claim is made. This
draft restores the files after its RPM transaction, with no later DNF step;
post-build inspection remains mandatory.

KDE plasmalogin 6.8.3 source commit
`74977cb6d2c004e30ceff121f26f059ced39dff9` reads `WallpaperPluginId` in
`plasmaloginsettingsdefaults.cpp`. Bazzite's source file instead uses
`WallpaperPlugin`, which that version does not read. This draft makes one
intentional key correction to `WallpaperPluginId=org.kde.image`; the
`[Greeter][Wallpaper][org.kde.image][General]` group and its `Image` and
`PreviewImage` keys match the inspected KDE 6.8.3 configuration schema.
`PlasmaLoginSettings::getInstance()` opens `/etc/plasmalogin.conf` first and
adds the `/usr` defaults as a cascading source. Read-only inspection of the
pinned base on Helius found no active greeter/wallpaper keys in the `/etc` file
and no files in either plasmalogin config directory, so no existing override
suppresses these defaults.

The artwork is not replaced or modified. Both links target the existing DX
`/usr/share/wallpapers/convergence.jxl`, SHA256 `c30e7061…`, byte-identical to
the exact base tag's DX artwork. The installer verifies the defaults, fish
files, and artwork hashes, refuses to overwrite an unexpected existing link
target, and verifies both resulting symlinks. Static mechanism review is
complete; an actual greeter render remains a visual validation gate.

For provenance only, current upstream Bazzite main/tag `45.20261221` was
`7f9bea07279444adb1d084a949a4a88a8711dbc2` during this audit. It does not
replace the digest-pinned base.

### New-User Shell

Accounts created from this image default to fish. The installer performs a
guarded transformation of `/etc/default/useradd`: exactly one `SHELL=` line,
asserted to be `SHELL=/bin/bash`, replaced with `SHELL=/usr/bin/fish`. Every
other line is preserved byte-for-byte. This is one of **two intentional `/etc`
changes** (the other is the `/etc/environment` append performed by the shared
GTK4 fix helper); both are guarded and idempotent.

Existing accounts are **untouched** — their shells live in passwd entries.
Users can switch at any time with `chsh -s /bin/bash` or
`chsh -s /usr/bin/fish`. On rpm-ostree/bootc rebases, `/etc` is three-way
merged: a locally modified `/etc/default/useradd` wins over the image default.

Fish is already in the base image (`fish-4.6.0-2.fc45`); the installer
verifies presence and ensures `/etc/shells` entry idempotently.

### Fish Vendor Greeting and Prompt

Fish 4.6 searches `/usr/share/fish/vendor_functions.d`, not Bazzite's older
`/usr/share/fish/functions` location. The old files are therefore ignored by
the pinned base. This draft installs the Bazzite greeting and prompt at the
searched vendor path, byte-identical to the exact base-tag content:

- `fish_greeting.fish`: SHA256 `0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14`
- `fish_prompt.fish`: SHA256 `ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f`

> **fix/bazzite-ification note (2026-12-25):** the approved AMD base
> `45.20261221` now ships both files natively in `vendor_functions.d` with
> these exact hashes (probe-verified), so the AMD installer verifies
> presence + hash fail-closed instead of copying; the overlay copies remain
> for this variant's pinned older base. Fish also moved 4.6.0 → 4.9.3 between
> the two AMD bases.

Current upstream moved these files to `vendor_functions.d` in commit
`b6b379c1baf203262105732b28c4eb2ce15eb7a3`. A disposable fixture mount
confirmed that fish 4.6 loads the vendor greeting and renders the Bazzite MOTD;
this was not a built-image or interactive desktop validation. User-specific
fish configuration remains able to override vendor functions, and existing
accounts are not switched to fish. `bazzite-verify-image.fish` is deliberately
not inherited because it is security behavior, not a visual requirement.

### GTK4 Background-Effects Disable (Session-Wide) — inherited from shared

Proven root cause (live VM testing): `gtk4-4.24.1-1.fc45` automatically binds
the Wayland protocol `ext_background_effect_manager_v1` and creates an
`ext_background_effect_surface_v1` for every new surface. Tessel's blur client
also creates an effect per surface, and the protocol allows only **one** effect
object per surface. The compositor raises "Protocol error 0 on object
`ext_background_effect_manager_v1`" and the GTK app's Wayland connection is
killed (Error 71 / Lost connection), taking down every stock GTK4 app
(`tessel-files`, PowerManager, notifications). The verified workaround is
`GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1`.

In the variant matrix this fix lives **once, in the shared core**, and this
variant inherits it (see [VARIANTS.md](VARIANTS.md#the-shared-gtk4-background-effects-fix)):

- `system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf` →
  `/etc/environment.d/...` (systemd user services), copied by
  `Containerfile.nvidia-open` from the shared tree.
- `tessel_gtk4_background_effects_fix` in `scripts/lib/tessel-common.sh`
  (sourced by this variant's installer) hash-verifies both shared payloads and
  appends the same variable to `/etc/environment` (pam_env / plasmalogin
  sessions) — guarded, idempotent, fail-closed: an existing
  `GDK_WAYLAND_DISABLE` line must already be exactly ours; any other value is
  refused rather than clobbered; unrelated lines are preserved byte-for-byte.
- `system_files/etc/skel/.config/gtk-4.0/colors.css` → skel placeholder
  satisfying the base `gtk.css` line 1 `@import 'colors.css';` for new accounts.

Both launch paths are covered because they read different files; neither alone
reaches GTK apps launched the other way. Dock/shell blur is **preserved**:
their effects come from Tessel's own blur client, not GTK's binding. The
protocol string is anti-drift-tested against `GTK_BACKGROUND_EFFECT_PROTOCOL`
in `core-graphics-override.patch` (tests/test_variants.py).

The `/etc/environment` append is the second intentional `/etc` change (after
`/etc/default/useradd`); on rpm-ostree/bootc rebases `/etc` is three-way
merged. **Already-deployed users keep their old skel copy** of `colors.css`
and must run `touch ~/.config/gtk-4.0/colors.css` manually; new accounts get
it via `/etc/skel`.

### TTY, MOTD, and Image Metadata — Unchanged / Deferred

Three different mechanisms are intentionally kept distinct:

- pre-login TTY text: `/etc/issue` and `/etc/issue.net`;
- login-time MOTD: `/etc/motd` and `/usr/lib/motd`;
- interactive-shell MOTD: Bazzite's `ublue-motd` generator/template.

The existing interactive Bash login was confirmed to render the Bazzite MOTD.
Its generator, template, environment, and logo files already match upstream,
so they are unchanged. `/etc/issue`, `/etc/motd`, TTY units, and the MOTD
implementation are also unchanged; no custom static TTY banner is added.

The inherited `/usr/share/ublue-os/image-info.json` still identifies
`ghcr.io/ublue-os/bazzite-dx-nvidia:stable` on the pinned base, so the current
MOTD can display that base name. **fix/bazzite-ification (2026-12-25)
supersedes the metadata half of this deferral:** both variant installers now
call the shared `tessel_image_identity`, which regenerates image-info.json and
the identifying os-release fields with the confirmed strings (user
decision 2026-12-25; see docs/VARIANTS.md); the MOTD then shows the project
identity.
The TTY/MOTD runtime files themselves remain **deferred**/unchanged:
`/etc/issue`, `/etc/motd`, TTY units, the `ublue-motd` implementation and the
MOTD template are not modified, and no custom static TTY banner is added.
Rollback, hardware-setup, Flatpak, session, and fetch helpers that consume the
base fields were probed (display-only consumers: fastfetch & similar); the
guarded rewrite keeps `ID`/`ID_LIKE`/`VERSION_ID`/`VERSION`/`NAME`/`CPE_NAME`
byte-identical to the base for exactly that reason.

### Image Metadata

OCI labels follow Bazzite conventions, plus `io.bazzite-tessel.variant="nvidia-open"`.
Artifact Hub `logo-url`/`readme-url` are derived from `IMAGE_SOURCE`/
`IMAGE_REPO_BRANCH` build args. The logo is the official Bazzite PNG
(unmodified, SHA256 `985a91e2…`) at `repo_content/nvidia-open/logo.png`.
`org.opencontainers.image.licenses` is omitted by the Containerfile; the
workflow sets `Apache-2.0 AND GPL-3.0-or-later` for the upstream projects.
Full license review remains an open
gate).

### Accepted Base-Package Change

`vte291 0.84.1 → 0.84.3` plus new `vte291-gtk4 0.84.3` — a Ptyxis-driven
dependency consequence, outside the protected core set. Accepted and
documented; not pinned or held.

## Preservation Gates

The installer enforces all baseline NVIDIA-open gates:

- Strict RPM checksums (`sha256sum --strict -c SHA256SUMS`)
- Full source commit match (`TESSEL_COMMIT` == `tessel-commit.txt`)
- Core/NVIDIA/KDE/plasmalogin/gaming package snapshots (must be identical)
- Display-manager/config/session preservation (scriptlet alterations detected,
  reported, and restored)
- New `greetd`/`tessel-login` units disabled (payload, not enabled)
- Vendor account relocation (nss-altfiles)
- Greeter/fish payload and existing DX artwork SHA256 verification
- Shared GTK4 fix payload SHA256 verification and guarded, idempotent
  `/etc/environment` append — via `scripts/lib/tessel-common.sh`
- Corrected plasmalogin key checks and fail-closed wallpaper symlink handling
- rpmdb finalization (hardlink to rpm-ostree base DB)
- `bootc container lint` (final in-build gate)

## Building

See [VARIANTS.md](VARIANTS.md#workflows). In short:

- **PRs touching NVIDIA paths** run the `verify` job only (scope guard
  `nvidia-open` rejects shared and amd paths in both directions, static
  checks, patch manifests, full test suite). No RPM or image builds run on PRs.
- **RPM artifacts** are built once by `build-shared-rpms.yml` (dispatch,
  `variant=nvidia-open`); the variant workflow does not duplicate RPM logic.
- **Image builds** run automatically on every push to `main`, calling the shared
  RPM workflow at the same commit and consuming its same-run artifact. Manual
  `workflow_dispatch` still takes a successful `rpm_run_id` input. Both paths
  verify provenance and content before building.
  The workflow builds `...-nvidia-open` locally, lints, and verifies the shared
  GTK4 fix in-image. Successful main builds publish a signed experimental image.
- **Publication** for testing recognizes only the reviewed open gate descriptions.
  Manual `publish=experimental` is allowed on `main`; the original
  `publish=yes` still requires zero open gates. See [VARIANTS.md](VARIANTS.md).

## Open gates (full-publication / stable-release blockers)

The experimental publication policy does not close the gates below. It allows
only the exact reviewed existing gate descriptions for hardware testing, with
all build, license-label, rechunk, digest and signature checks still required.

Declared in `variants/nvidia-open.json` `open_gates`:

1. **licensing** — inherited `Apache-2.0` label vs mixed Apache-2.0/GPL-3.0
   payload; explicit maintainer decision and label correction required.
2. **chunkah-rechunk** — inherited stale `rpmostree.inputhash` label requires
   rechunk before any publish.
3. **plasmalogin-visual-validation** — corrected greeter defaults/symlinks
   statically confirmed against KDE 6.8.3 and the exact base tag, but no image
   containing them has been built and no greeter render visually validated;
   the exact DNF transaction remains unlogged.
4. **gamemode-suppression-scope** — whether base-shipped GameMode should be
   actively masked on NVIDIA is an open maintainer question; not implemented.
5. **desktop-hardware-validation** — no desktop session, hardware, GPU,
   display, input, audio, gaming, or visual validation has occurred.
6. **existing-users-colors-css** — already-deployed users must `touch
   ~/.config/gtk-4.0/colors.css` manually.
7. **publish-path-unexercised** — the variant publish flow has never run.

## Verification

```bash
python3 -m unittest tests.test_nvidia_open -v  # NVIDIA variant fixtures
python3 -m unittest discover -s tests -v       # full suite (shared + both variants)
```

Scope classification for NVIDIA PRs:

```bash
git diff --name-only "$base_sha" | python3 scripts/check-scope.py nvidia-open
```
