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

## Greeter branding (plasmalogin revert, user-approved 2026-12-25; wallpaper repoint fix/bazzite-ification 2026-12-25)

- The plasmalogin greeter defaults payload **is shared to AMD**:
  `system_files/amd/usr/lib/plasmalogin/defaults.conf` is a byte-identical,
  hash-pinned copy (sha256 `8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1`)
  of the canonical `system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf`;
  a test locks the two copies byte-identical so they cannot silently diverge.
  `Containerfile.amd` copies it to `/usr/lib/plasmalogin/defaults.conf` and the
  installer proves the hash plus the `WallpaperPluginId=org.kde.image` keys
  (plasmalogin 6.8.3 reads `WallpaperPluginId`, not the legacy `WallpaperPlugin`
  key) fail-closed. Both bases ship **no** `defaults.conf` — the file comes
  entirely from the variant overlay on both variants.
- **Wallpaper repoint (fix/bazzite-ification, 2026-12-25) — RESOLVED in payload**:
  the shared `defaults.conf` now points `Image=`/`PreviewImage=` directly at
  `file:///usr/share/wallpapers/convergence.jxl` (sha256
  `c30e7061f6667cffeb2266f0b7e17e92bb19453952883135861eada001f2bd83`), which
  probe evidence shows present on the 45.20261125 AMD base, the approved
  45.20261221 AMD base, and the nvidia-open image. The previous reference,
  `file:///usr/share/backgrounds/default.jxl`, exists on **neither** AMD base
  (probe: `find /usr/share -name 'default*.jxl'` returns nothing;
  `desktop-backgrounds-compat` is not installed on either base) — this corrects
  the earlier gate text claiming AMD base package scriptlets create those
  symlinks. The NVIDIA installer still restores the `default.jxl` /
  `default-dark.jxl` symlinks on its own base for base-state fidelity; the
  greeter no longer depends on them on either variant. Still open: no image
  containing the repointed defaults has been built on this branch and no
  greeter render has been visually validated (gate `greeter-branding-wallpaper`).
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

## Base image — pinned automatic proof, explicit manual input

`Containerfile.amd` deliberately has **no `BASE_IMAGE` default**. For automatic
proof builds the workflow selects the verified Bazzite DX `45.20261125` snapshot:

`ghcr.io/ublue-os/bazzite-dx@sha256:c61f3499be1fa03c2351332907cfde9500a2baaf77e714da3c168a49d33e8a08`

Manual dispatch still requires an **explicit base input**:

- `build-amd.yml` requires a `base_image` dispatch input, format-validates it
  (`ghcr.io/...@sha256:...`), and Cosign-verifies it against
  `keys/bazzite-cosign.pub` (`--new-bundle-format=false`) plus the bootc label
  before building.
- **Never invent a digest.** Automatic and manual bases are signature-checked
  before building. The publication gate remains open (below).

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
nvidia-open paths in both directions). Every push to `main` also invokes the
shared RPM workflow for AMD at that commit and builds a local proof image from
the same run's verified artifact. Successful main builds publish the signed
experimental image, after checking the reviewed gate descriptions and verifying
its digest and signature. Manual dispatch defaults to no publication.

## Open gates (full-publication / stable-release blockers)

The experimental publication policy does not close the gates below. It allows
only the exact reviewed existing gate descriptions for hardware testing, with
all build, license-label, rechunk, digest and signature checks still required.

All gates are declared in `variants/amd.json` `open_gates` and block the full
`publish=yes` path via `scripts/select-variant.py amd --require-publishable`:

1. **base-image-digest** — publication review still required; the automatic proof
   snapshot is pinned, manual input stays explicit, and both are Cosign-verified.
2. **gaming-stack-presence** — the declared ADD set (gamemode x86_64+i686,
   steamos-manager via Terra) is an explicit reviewed ADD (see above), the DM
   remains the base's plasmalogin (asserted fail-loud), but the chosen base
   must still ship steam/gamescope and the Deck session helpers; those
   installer gates remain fail-loud.
3. **gnome-desktop-option** — pre-matrix GNOME matrix not exposed; maintainer
   decision.
4. **greeter-branding-wallpaper** — the shared `defaults.conf` was repointed
   (fix/bazzite-ification) from `/usr/share/backgrounds/default.jxl` (exists on
   neither AMD base — probe-corrected) directly at
   `/usr/share/wallpapers/convergence.jxl`; still open because no image
   containing the repointed defaults has been built on this branch and no
   greeter render has been visually validated.
5. **licensing** — mixed Apache-2.0/GPL-3.0 payload vs inherited label.
6. **return-to-gamemode-entry-pulled** — the "Return to Gaming Mode" desktop
   entry is pulled from the AMD image until Big Picture Mode work resumes
   (user decision 2026-12-25; BPM deferred). The helper binary and
   default-session unit remain; the steamos-manager root-daemon startup
   failure (amd-gamemode-failure-chain.md) is unfixed and out of scope while
   BPM is deferred.
7. **chunkah-rechunk** — legacy OSTree label handling before publish.
8. **hardware-validation** — no desktop/hardware/gaming validation has occurred.
9. **publish-path-unexercised** — the variant publish flow has never run.

## Fish vendor greeting/prompt (AMD branding share, fix/bazzite-ification 2026-12-25)

The approved AMD base **45.20261221 ships Bazzite's `fish_greeting.fish` and
`fish_prompt.fish` natively** in `/usr/share/fish/vendor_functions.d/`
(probe-verified: unowned base files, sha256
`0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14` and
`ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f` — byte-identical
to the nvidia-open overlay copies). The AMD installer therefore **verifies
presence + exact hash fail-closed** instead of copying: on any base that does
not ship them the build stops loudly. (The older 45.20261125 base did not ship
them; fish also moved 4.6.0 → 4.9.3 between the two bases.) The greeting calls
`/usr/libexec/ublue-motd` when present (it exists on both bases), so the MOTD
shows on fish startup.

## Image identity (fix/bazzite-ification 2026-12-25) — CONFIRMED STRINGS (user decision 2026-12-25)

Both variant installers now call the shared `tessel_image_identity` (in
`scripts/lib/tessel-common.sh`), which regenerates
`/usr/share/ublue-os/image-info.json` and the identifying `/usr/lib/os-release`
fields, mirroring upstream Bazzite's `build_files/image-info.sh`. **Confirmed
strings (user decision 2026-12-25 — shared-project branding chosen over the
personal namespace):**

- `image-name` = `bazzite-tessel-<variant>` (`amd` / `nvidia-open`)
- `image-vendor` = `andy10115` (shared-project branding; the user chose it
  over the personal `zachrielforever` namespace)
- `image-ref` = `ostree-image-signed:docker://ghcr.io/andy10115/bazzite-tessel-<variant>`
  (records the project's canonical registry namespace; it does NOT decide the
  delivery method for any given machine — local containers-storage /
  oci-archive transfer remains a separate decision)
- `image-tag`/`image-branch` = `stable` (matches the user's `lorica:stable` pattern)
- `version` = the **base** version (base date, e.g. `45.20261221`), read from
  the base image-info.json
- `version-pretty` = `Bazzite Tessel <variant> (F<version>)`
- `tessel-commit` = the built RPM set commit (additive traceability field)

Safety carve-outs: os-release `ID`, `ID_LIKE`, `VERSION_ID`, `VERSION`, `NAME`,
`CPE_NAME`, `ANSI_COLOR`, `LOGO`, `HOME_URL` and all other fields stay
byte-identical to the base; only `VARIANT_ID`, `IMAGE_ID`, `BUILD_ID`,
`BOOTLOADER_NAME`, `OSTREE_VERSION`, `PRETTY_NAME` are rewritten (guarded
exactly-one-match, quoting style preserved, fail-closed, atomic — no writes
before all validation passes). Rationale: `ID`/`VERSION_ID` feed dnf repo
variables, grub EFIDIR and vendor tooling; the MOTD reads image-info.json
(`/etc/profile.d/user-motd.sh` + `/usr/share/ublue-os/motd/env.sh`) so it shows
this project's identity afterwards; uupd derives the image ref from
`bootc status`, not image-info.json. Behavioral fixtures execute the real
PYIDENTITY block against temp files (tests/test_amd.py).

## Tessel just recipes (ujust) — user-approved 2026-12-25

Three minimal recipes ship as `/usr/share/ublue-os/just/60-custom.just` — the
**optional import slot already declared in the base master justfile**
(`import? "/usr/share/ublue-os/just/60-custom.just"`), so no base-owned file
is modified and the recipes appear in `ujust --list` automatically:

- `ujust tessel-about` — print the image identity (image-info.json + the
  identifying os-release fields + the built Tessel commit)
- `ujust tessel-verify` — re-verify the shared payload hash pins on the
  booted system (pins ship in `/usr/share/tessel/tessel-verify-pins.txt`;
  any mismatch or missing file fails loudly)
- `ujust tessel-motd` — render the login MOTD on demand (same renderer
  `/etc/profile.d/user-motd.sh` uses at login)

Both files are shared payloads (`system_files/usr/...`, copied by both
variant Containerfiles and listed in both variants' `shared_payloads`).
Each recipe honors a `TESSEL_*` environment override defaulting to the
standard path (following the base MOTD `MOTD_IMAGE_INFO_FILE` convention) so
the behavioral fixtures in tests/test_variants.py execute the real recipe
bodies against temp trees. Plymouth stays on the base Bazzite `bgrt` theme
(user decision 2026-12-25: no custom theme).

## SELinux verification (fix/bazzite-ification 2026-12-25)

Container probes (`matchpathcon` against the image policy, old target image)
show every new `/etc` payload file maps to **`etc_t`** — identical to base
`/etc` files (`/etc/fish/config.fish`, `/etc/distrobox/distrobox.ini`,
`/etc/motd`, `/etc/plasmalogin.conf`): `environment.d/90-tessel-…conf`,
`skel/.config/gtk-4.0/colors.css`, `tessel/displays/cfg.yaml`,
`xdg/xdg-desktop-portal-tessel/config`, `environment`, `pam.d/passwd`,
`security/limits.d/10-gamemode.conf`. `/etc/greetd/config.toml` maps to
**`xdm_etc_t`** per the greetd-selinux module's file_contexts — correct for
greetd config. **No wrong labels found; no policy fix shipped.** Booted-system
confirmation remains a user-run check (see docs/TESTING.md): `ls -Z` on the
booted system must show the same labels, because OCI layers carry no xattrs
and labels are applied at deployment checkout.

## Polkit take-ownership rule — investigated, NO change required (fix/bazzite-ification 2026-12-25)

The earlier audit claim that `50-tessel-take-ownership.rules` grants
take-ownership "without inspecting the helper's exit status" was **incorrect**
and is corrected here. Authoritative in-image evidence (`man polkit`,
polkit-127-5.fc45): `polkit.spawn()` **throws an exception when the helper
does not exit with code 0** ("If an error occurs or the helper doesn't exit
normally with exit code 0, an exception is thrown"), and the man page's own
example uses exactly this try/spawn→YES/catch pattern to enforce an exit-code
verdict. The rule's `catch (error) { return polkit.Result.NOT_HANDLED; }`
therefore already enforces `/usr/lib/tessel/tessel-take-ownership-check`'s
verdict (exit 0 only for removable-media mounts under `/run/media/<user>/` or
`/media/<user>/`; exit 1 for `/`, `/home`, `/boot`, unmounted, unknown).
NOT_HANDLED falls back to the udisks2 policy defaults
(`org.freedesktop.UDisks2.policy`: `allow_any=auth_admin`,
`allow_inactive=auth_admin`, `allow_active=auth_admin_keep`) — i.e. the normal
admin prompt. The mount-point restrictions **are** enforced; the rule is
wheel-gated (local + active + `wheel`) and fail-closed (spawn timeout →
exception → NOT_HANDLED). **No patch and no shadow rule shipped.** (Mechanism
note: the file is `tessel-files` RPM payload from upstream
`packaging/defaults/`; any future change would go through the
`scripts/patches/<variant>/` manifest-verified patch framework, not an
`/etc/polkit-1/rules.d` shadow rule — `man polkit` documents that rules are
evaluated in filename sort order across `/etc`, `/run`, `/usr/local/share`,
`/usr/share` rules.d, first returned value wins.)

## Verification

```bash
python3 -m unittest tests.test_amd -v          # AMD variant fixtures
python3 -m unittest discover -s tests -v       # full suite (shared + both variants)
```
