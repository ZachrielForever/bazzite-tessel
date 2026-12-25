# Bazzite Tessel AMD Variant

AMD variant of the [variant matrix](VARIANTS.md): a Bazzite AMD (Deck lineage,
KDE) derivative with Tessel Desktop, **gaming track included** per project
goals. This variant evolved from the repository's original single-variant
Deck build (`Containerfile` + `scripts/install-tessel.sh` + `build.yml`,
removed in the variant-matrix change); all Deck session/gaming behavior is
preserved.

## Scope and gaming policy

`variants/amd.json` declares `gaming_policy: "included-add-gamemode-fail-loud-rest"`:

- The gamescope gaming track **is part of this variant**: the
  return-to-gamemode bridge, the default-session user unit, and the Return to
  Gaming Mode desktop entry ship from `system_files/amd/`, and the installer
  keeps the Deck session-switching logic (SDDM, SteamOS Manager
  `platform.toml`, autologin/user-setup helpers, `steamosctl` default session).
- **The declared ADD set is a deliberate policy ADDITION, not a preservation
  of base policy** (user-approved 2026-12-24/25): the chosen base does not
  ship these packages, so `variants/amd.json` declares an explicit
  `gaming_add_packages` list — `gamemode` **x86_64 and i686** (the i686
  libraries ship inside `gamemode.i686`; F45 has no separate `gamemode-libs`
  package) and `steamos-manager` **x86_64** (resolved from the **Terra** repo,
  declared in `gaming_add_repos`; Terra is present but disabled on the base
  and is enabled for that package's resolution and install transaction only) —
  and `scripts/install-tessel-amd.sh` resolves those exact package/arch specs
  via **repoquery at build time** (versions are never hardcoded), fails loud if
  resolution fails, installs exactly the declared set with weak dependencies
  disabled, and then proves the result fail-closed: post-install `rpm -q` for
  every declared package/arch spec, `command -v gamemoderun`,
  `rpm -q --whatprovides steamos-manager`, and a protected-snapshot check that
  the transaction changed the gaming/core NEVRA set by **exactly** the declared
  ADD set with **zero removals**. (The earlier `sddm`/`sddm-wayland-plasma`
  ADD specs were dropped by the user-approved 2026-12-25 plasmalogin revert —
  see the display-manager bullet below.)
- **The display manager REMAINS the base's `plasmalogin`** (user-approved
  revert 2026-12-25): the earlier sddm switch was reverted after the
  logout/greeter handoff failure on this wayland-only, no-Xorg base —
  diagnosis: `amd-sddm-handoff-diagnosis.md` (repository scratch; sddm 0.21
  defaults to `DisplayServer=wayland`, the base ships no Xorg so no x11
  greeter fallback exists, and the kwin_wayland greeter handoff after the
  wlroots Tessel session exits is unreliable under virtual graphics, while
  plasmalogin runs its greeter as systemd user services and performs the same
  logout fine on the NVIDIA proof VM). The installer now **asserts** the base
  state fail-loud — `display-manager.service` → `plasmalogin.service`,
  `plasmalogin.service` enabled and not masked — and writes no DM symlink.
  The `nvidia-open` variant also keeps plasmalogin. The Tessel-native
  greetd + `tessel-login` stack (fully installed on this base, disabled) is a
  **planned future workstream**, not a blocker.
- Every **other** gaming-stack component is still **not assumed**: the
  installer gates `steam` (RPM) and `gamescope` (command) **fail-loud** before
  any package transaction, and snapshots gaming/core package NEVRAs across
  the Tessel transaction (any change refuses the build). If the chosen base
  lacks one of those components, the build stops with guidance instead of
  silently producing an image without the gaming track.

## Greeter branding (plasmalogin revert, user-approved 2026-12-25)

- The plasmalogin greeter defaults payload **is shared to AMD**:
  `system_files/amd/usr/lib/plasmalogin/defaults.conf` is a byte-identical,
  hash-pinned copy (sha256 `0d92c8a2a20845d34503008b68301b54431e55b327a1676f1c96728c056082f3`)
  of the canonical `system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf`;
  a test locks the two copies byte-identical so they cannot silently diverge.
  `Containerfile.amd` copies it to `/usr/lib/plasmalogin/defaults.conf` and the
  installer proves the hash plus the `WallpaperPluginId=org.kde.image` keys
  (plasmalogin 6.8.3 reads `WallpaperPluginId`, not the legacy `WallpaperPlugin`
  key) fail-closed. Both bases ship **no** `defaults.conf` — the file comes
  entirely from the variant overlay on both variants.
- **Open gate — wallpaper symlinks**: the shared `defaults.conf` references
  `file:///usr/share/backgrounds/default.jxl`. On the AMD base those symlinks
  are created by package scriptlets during the main transaction pointing at
  F45 artwork (`./f45/default/f45-01-day.jxl` / `f45-01-night.jxl`), while the
  NVIDIA installer re-points them at `/usr/share/wallpapers/convergence.jxl`
  (artwork present and hash-identical on both bases). Re-pointing the AMD
  symlinks is a base-state modification, not a clean payload share, so it is
  an **explicit open gate** (`greeter-branding-wallpaper-symlinks` in
  `variants/amd.json`): until a maintainer decides, the AMD greeter shows the
  F45 day wallpaper via the shared `defaults.conf` instead of the NVIDIA
  convergence artwork. Greeter branding is not silently dropped.
- **Known inert base leftover (not deleted)**: both bases ship an unowned
  `/usr/lib/sddm/sddm.conf.d/holo.conf` (`[Autologin] Relogin=true
  Session=gamescope-session-ogui-steam.desktop`). With plasmalogin as the DM
  and no sddm installed it is inert; sddm config precedence
  (`/usr/lib/sddm/sddm.conf.d` < `/etc/sddm.conf.d` < `/etc/sddm.conf`) would
  also let a local drop-in override it. It is documented here and deliberately
  left in place — base files are not deleted.

## platform.toml policy on this base (user-approved 2026-12-25, option a)

The installer also sets SteamOS Manager's factory default desktop in
`/usr/share/steamos-manager/platform.toml`. On the approved AMD base this file
**arrives freshly installed from the `steamos-manager` package** (the base
ships no vendor `platform.toml`), so no pre-existing configuration is
overwritten; the installer already sets Tessel as the default desktop in the
Bazzite helpers (`bazzite-autologin`, `bazzite-user-setup`, `os-session-select`).
The PYCONF block is guarded, idempotent, and fail-closed — it parses with
`tomllib` before and after writing and asserts
`data["session"]["desktop"] == "tessel.desktop"` post-write:

1. **no `[session]` section, or a section without a `desktop` key** → ADD
   `desktop = "tessel.desktop"` (append a new `[session]` section at end of
   file if the section is absent; insert the key within the existing section
   otherwise), preserving every other setting byte-for-byte;
2. **`desktop` present with the fallback value** → replace exactly that one
   assignment (guarded; the match count must be exactly 1);
3. **`desktop` already `"tessel.desktop"`** → idempotent: accepted, no write,
   logged;
4. **any other value** → FAIL LOUD with the unexpected value in the message;
   no write.

This mattered in practice: the Terra `steamos-manager` package ships a
`platform.toml` **without** a `[session]` section, which the original
Deck-derived assert-only block rejected (`KeyError: 'session'`) — the build
gate that option (a) resolves. All four cases are fixture-tested against the
real extracted block (`tests/test_amd.py`, `test_pyconf_case*`).

## Base image — explicit required input, digest unknown

`Containerfile.amd` deliberately has **no `BASE_IMAGE` default**. The digest is
unknown at draft time and is a **required explicit build input**:

- `build-amd.yml` requires a `base_image` dispatch input, format-validates it
  (`ghcr.io/...@sha256:...`), and Cosign-verifies it against
  `keys/bazzite-cosign.pub` (`--new-bundle-format=false`) plus the bootc label
  before building.
- **Never invent a digest.** Choosing and verifying the AMD base is an open
  maintainer gate (below).

`base_desktop` is pinned to `kde` in the variant config. The installer retains
its GNOME code paths (preserved pre-matrix work), but exposing a GNOME option
is an explicit maintainer decision — see open gates.

## Inherited from the shared core

- RPM build: `scripts/build-rpms-amd.sh` selects `TESSEL_PATCH_DIR=/build-patches/amd`
  and execs the unchanged shared `scripts/build-rpms.sh`. The AMD overlay
  (`scripts/patches/amd/`) currently composes the shared
  `background-effects` patch set entirely via confined symlinks — the AMD
  variant applies exactly the reviewed shared patches.
- The proven **GTK4 background-effects fix** (session-wide
  `GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1` + skel `colors.css`
  placeholder) is inherited from `scripts/lib/tessel-common.sh` and the shared
  `system_files/etc/` payloads — see [VARIANTS.md](VARIANTS.md#the-shared-gtk4-background-effects-fix).
  This installer carries no duplicate of the fix.
- Tessel source pin: `5d36a30686be00f3404bf004bde354a5a0107844` (workflow-level
  `TESSEL_REF`, no dispatch override).

## Building

See [VARIANTS.md](VARIANTS.md#building-a-variant-manual-dispatch): build the
RPM artifact once via `build-shared-rpms.yml` (`variant=amd`), then dispatch
`build-amd.yml` with `rpm_run_id` and the explicit `base_image`. PRs touching
AMD paths run verification only (scope guard `amd` rejects shared and
nvidia-open paths in both directions).

## Open gates (publish blockers)

All gates are declared in `variants/amd.json` `open_gates` and block publish
fail-loud via `scripts/select-variant.py amd --require-publishable`:

1. **base-image-digest** — unknown; explicit required input, Cosign-verified.
2. **gaming-stack-presence** — the declared ADD set (gamemode x86_64+i686,
   steamos-manager via Terra) is an explicit reviewed ADD (see above), the DM
   remains the base's plasmalogin (asserted fail-loud), but the chosen base
   must still ship steam/gamescope and the Deck session helpers; those
   installer gates remain fail-loud.
2b. **greeter-branding-wallpaper-symlinks** — the shared plasmalogin
   `defaults.conf` references `/usr/share/backgrounds/default.jxl`, which on
   the AMD base points at F45 artwork while NVIDIA re-points it at
   `convergence.jxl`; re-pointing is a base-state modification requiring a
   separate maintainer decision (see the branding section above).
3. **gnome-desktop-option** — pre-matrix GNOME matrix not exposed; maintainer
   decision.
4. **licensing** — mixed Apache-2.0/GPL-3.0 payload vs inherited label.
5. **chunkah-rechunk** — legacy OSTree label handling before publish.
6. **hardware-validation** — no desktop/hardware/gaming validation has occurred.
7. **publish-path-unexercised** — the variant publish flow has never run.

## Verification

```bash
python3 -m unittest tests.test_amd -v          # AMD variant fixtures
python3 -m unittest discover -s tests -v       # full suite (shared + both variants)
```
