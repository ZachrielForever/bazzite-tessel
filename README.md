# Bazzite Tessel — experimental image

Community experiment, not an official Bazzite or Nobara image.

This is deliberately a thin derivative of the official Bazzite Deck images (Fedora 45). Match the desktop already installed on the target machine. KDE is the default for this experiment; there is also a GNOME option. No Bazzite fork, kernel rebuild, replacement Mesa, separate updater, or persistent Nobara repository.

| Workflow choice | Upstream base (default tag) | Published image (moving tag) |
| --- | --- | --- |
| `kde` (default) | `ghcr.io/ublue-os/bazzite-deck:stable` | `ghcr.io/andy10115/bazzite-tessel-kde:experimental` |
| `gnome` | `ghcr.io/ublue-os/bazzite-deck-gnome:stable` | `ghcr.io/andy10115/bazzite-tessel-gnome:experimental` |
| `both` | Both of the above | Both distinct packages, sharing one RPM build |

The initial test keeps Plasma or GNOME available as a fallback, including its existing desktop session, settings tools and portal packages. Tessel becomes the intended Desktop Mode session. After verifying Game Mode ↔ Tessel, we can consider trimming the original desktop; that is deliberately outside the first experiment. The KDE variant does not install GNOME as a desktop environment.

For the verified checkpoints and current bring-up status, see [BUILD-NOTES.md](docs/BUILD-NOTES.md). For physical-hardware validation and backups, see [TESTING.md](docs/TESTING.md).

## First successful build (experimental)

[Build #8](https://github.com/andy10115/bazzite-tessel/actions/runs/50798015403) built, signed and verified both variants. **Runtime compatibility remains untested.** The exact images for the initial test are:

- KDE: `ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842`
- GNOME: `ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af`

Both the [KDE package](https://github.com/andy10115/bazzite-tessel/pkgs/container/bazzite-tessel-kde) and the [GNOME package](https://github.com/andy10115/bazzite-tessel/pkgs/container/bazzite-tessel-gnome) are public. No GHCR login is required. Follow [Rebase safely](#rebase-safely) below for the actual copy-paste commands. Do not skip the backups or use the moving tag for the first physical test.

## Rebase safely

**This is not an officially supported Bazzite rebase.** Check `rpm-ostree status` and select the matching source image. The KDE-to-KDE-based test avoids changing the underlying GNOME/KDE image family, but launching Tessel can still create or change shared settings, MIME associations, portals, and keyrings. KDE and GNOME settings are not deliberately deleted. Test on a spare install, back up important data and user configuration; rollback does not restore `/var/home` or persistent `/etc`. Use the boot menu to roll back if the desktop doesn't start.

### Back up before testing

A pinned deployment protects the OS, not mutable data. At a minimum, back up your important files and `/var/home` (including dotfiles), plus `/etc`. Check your layout with `findmnt -T /var/home`, `findmnt -T /etc` and `sudo btrfs subvolume show /var/home`. If `/var/home` is a separate Btrfs subvolume, make a read-only snapshot outside that subvolume on the same filesystem before testing; otherwise make a normal backup to a different drive. A snapshot is not a substitute for an independent backup. See [the detailed test checklist](docs/TESTING.md) for an example snapshot procedure. Do not restore an entire home snapshot over a live login session; restore files from it after stopping the affected session.

Check the current image, deployment index and any layered packages:

```sh
rpm-ostree status
sudo ostree admin status
```

If the currently booted, working deployment is index 0, pin it with:

```sh
sudo ostree admin pin 0
```

If it is not index 0, pin its actual index instead. Confirm the original deployment is pinned before proceeding.

### Rebase from Bazzite Deck KDE (recommended for the KDE test machine)

These commands use the exact signed KDE image published by build #8. Run them after completing the backups and checking the pin above. You need Cosign 3.1.3 or newer available in your shell. The rebase runs only if the signature verification succeeds.

```sh
cosign verify \
  --certificate-identity "https://github.com/andy10115/bazzite-tessel/.github/workflows/build.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842" && \
sudo rpm-ostree rebase "ostree-unverified-registry:ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842"
```

### Rebase from Bazzite Deck GNOME (alternative)

Only use this variant if your existing installation is Bazzite Deck GNOME. **Run one variant, not both.**

```sh
cosign verify \
  --certificate-identity "https://github.com/andy10115/bazzite-tessel/.github/workflows/build.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af" && \
sudo rpm-ostree rebase "ostree-unverified-registry:ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af"
```

### Confirm and reboot

After the selected rebase succeeds, review the staged deployment:

```sh
rpm-ostree status
```

If the new deployment is present and the working original deployment is still pinned, reboot:

```sh
systemctl reboot
```

If Cosign verification or the rebase fails, stop and investigate the error; do not bypass the signature check.

The image is signed via keyless Sigstore, but the Bazzite host's existing image signature policy does not inherently trust this new GitHub workflow. The experimental rebase uses the registry transport without enforcing the Bazzite image-signing policy for that reference; it does not disable verification globally. Verify the exact digest independently first. A digest-pinned deployment does not automatically follow new experimental builds. For eventual recurring updates, configure a dedicated trust policy for this repo or verify each new digest before rebasing; do not use `ujust verify-image` expecting Bazzite's own signing key to sign this derivative.

The original Bazzite-signed kernel and modules are inherited; no new kernel signing key is required by this recipe. OCI signature verification and Secure Boot are separate mechanisms.

If there are RPM overlays on the host, rpm-ostree may fail to resolve them against the new image. Review the status and transaction error rather than force-resetting layers. A rollback is preferable to modifying the host to accommodate the experiment. If Secure Boot, the boot loader, or import fails, stop and use the known-good deployment.

### First boot / session test

1. Game Mode should start as before (assuming that was the current login mode).
2. From a **logged-in user shell** (e.g. SSH as the desktop user), or from Plasma/GNOME if fallback is selected:

```sh
steamosctl get-valid-desktop-sessions
steamosctl set-default-desktop-session tessel.desktop
systemctl --user status bazzite-tessel-default-session.service
```

3. Select **Switch to Desktop** in Steam. Tessel should launch. Test audio, Wi-Fi, multi-monitor, VRR, Flatpak file chooser/screen share, suspend, keyboard, and a Return to Gaming Mode launch.
4. Bazzite's existing Return to Gaming Mode helper remains installed, and a Tessel-only menu entry invokes it from a transient user unit. SteamOS Manager stops the graphical-session target, while Tessel’s compositor is launched directly by SDDM. The Tessel menu helper therefore also requests the compositor’s native exit after the Game Mode switch succeeds, if it is still running. This bridge is not yet hardware-tested. If the entry is not visible, the command to test from a Tessel terminal is:

```sh
/usr/libexec/bazzite-tessel-return-to-gamemode
```

5. Repeat a few round trips; verify booting back to Game Mode after reboot.

You can temporarily select the original desktop session in SDDM, or run `steamosctl set-default-desktop-session plasma.desktop` (KDE) or `steamosctl set-default-desktop-session gnome.desktop` (GNOME) to select the original target. The Tessel image's user service reasserts Tessel when SteamOS Manager starts, so for a lasting return use the pinned original deployment.

If the user service did not get pulled in, inspect `systemctl --user status steamos-manager.service` and `journalctl --user -b -u bazzite-tessel-default-session.service`. The explicit `steamosctl` command is the clean diagnostic; don't replace SDDM or edit Polkit until evidence points there. If Game Mode works but Tessel returns to Steam, also inspect `journalctl -b -u sddm` and `journalctl -b -t tessel-session`.

### Return to the known-good deployment

From a working shell:

```sh
sudo rpm-ostree rollback
systemctl reboot
```

Or pick the pinned original deployment from the boot menu. If the previous SteamOS Manager desktop target persisted as Tessel, after booting the original system use the right command for that system as a normal user:

```sh
# KDE Deck image:
steamosctl set-default-desktop-session plasma.desktop
# GNOME Deck image (use only if returning to GNOME):
steamosctl set-default-desktop-session gnome.desktop
```

Do not run both. The previous deployment is only a system rollback, not a backup of personal data.

## First build: GitHub

1. Open the [Actions tab](https://github.com/andy10115/bazzite-tessel/actions). The initial push and subsequent integration-code changes on `main` automatically build both variants. No scheduled rebuilds are enabled.
2. Open **Actions → Build Bazzite Tessel (experimental) → Run workflow**. Choose `kde` if already using Bazzite Deck KDE (the default), or `gnome` if already using Bazzite Deck GNOME. Choose `both` to build both with a single RPM build and two independent image jobs. Leave Tessel ref at `main` and base tag at `stable` for the first run. Use a full Tessel commit instead to reproduce a previous build. Manual dispatch defaults to KDE.
3. The parallel base-check jobs resolve and verify the Bazzite base images before image assembly. The RPM job compiles all Tessel components in a disposable Fedora 45 container. If it fails, download **tessel-rpm-logs** and send the failed step / relevant log.
   For an image-only retry after RPM compilation succeeds, enter the prior successful RPM run **ID** (the number in the Actions run URL) in `rpm_reuse_run_id`. This reuses its exact Tessel commit and verified RPM artifacts; leave it blank for a fresh compile. The original artifacts must still be available (7 days) and the RPM builder must be unchanged. On a main-branch integration push, the equivalent explicit commit trailer is `RPM-Reuse-Run: <run ID>`.
4. The image job authenticates to GHCR using a temporary registry credential file shared by the rootful Podman and Cosign/Skopeo tools, then assembles and lints the bootc image, keeps upstream OCI layers when possible (rechunks only if legacy inherited OSTree metadata requires it), publishes an immutable build tag and signs the digest with GitHub's keyless Cosign identity in a separate verification/promotion step. After signing it promotes the `experimental` tag within the corresponding suffixed package. A KDE build cannot overwrite the GNOME package or the original unsuffixed v0.1 package.
5. Make the selected GHCR package(s) **public** from its package settings so the handheld can pull it without a registry login. GitHub often creates packages private, even from public repos. No personal access token or signing secret is required for this workflow; the repository's Actions package publishing and OIDC permissions must be allowed.

Build times may be substantial on a free runner (44+ RPMs, GTK Rust compilation, large Bazzite base pull; legacy bases may require rechunking). Each build verifies the exact Bazzite base against its public signing key; if upstream rotates its key, review and update `keys/bazzite-cosign.pub` from the official repository before rebuilding. The Actions summary contains the exact base digest, Tessel commit and published image digest. The two jobs use different runners so the Fedora build toolchain does not compete with the large image on disk. Builds run on integration-code changes to main or by explicit manual dispatch; ordinary runs pull upstream cleanly (an explicitly requested image-only retry instead reuses its exact previous RPMs). README-only changes do not rebuild. There are no scheduled rebuilds. A newer integration push supersedes an obsolete in-progress build; manual runs queue.

## What changes

- Uses upstream Tessel RPM specs and their component-specific source commits and Cargo.lock dependencies; the RPMs target F45, not Nobara's F44 binaries.
- The private wlroots compositor has one conditional Fedora 45 source patch for the libinput 1.33 enum; it retains the existing behavior of ignoring unimplemented switch types. See [BUILD-NOTES.md](docs/BUILD-NOTES.md) for the precise failure and patch.
- The metapackage stops requiring the Nobara-branded wallpaper collection; Tessel's own Slate wallpaper remains. Papirus folder recoloring and PDF4QT are weak dependencies rather than hard requirements. Weak deps are disabled for the image install, so neither is guaranteed; the existing desktop PDF viewer can be used if installed (e.g. Okular on KDE). Tessel may still need its MIME defaults adjusted. No replacement Nobara updater is installed.
- Tessel's native `/usr/share/wayland-sessions/tessel.desktop` launches `/usr/lib/tessel/tessel-session-launch`.
- SDDM is explicitly retained; the Tessel greetd greeter can be installed as a dependency but neither greetd nor tessel-login is enabled.
- Bazzite's existing SteamOS Manager vendor `platform.toml` default and autologin helper use `tessel.desktop` only in the matching Kinoite (KDE) or Silverblue (GNOME) branch. A user systemd oneshot sets the desktop target through `steamosctl set-default-desktop-session tessel.desktop` when the existing SteamOS Manager user service starts.
- The SteamOS Manager capability is checked even when it is provided by the current `steamos-manager-powerstation` RPM. No Bazzite Game Mode packages are removed or replaced. The install checks the before/after package NEVRAs of core graphics, gaming and boot components and refuses changes that remove or replace the existing matched desktop stack. It verifies the original Wayland session is still present after the install and final image validation.
- Final image preserves the bootc label and reusable upstream layers on current Bazzite OCI bases. Legacy inherited OSTree commit/final-diffid metadata triggers a Chunkah conversion using the tool digest adopted by Bazzite. Bazzite’s exact upstream digest is verified using its legacy signature format against the vendored [public signing key](https://github.com/ublue-os/bazzite/blob/main/cosign.pub) before building; the child digest is separately signed and verified with GitHub OIDC.

## Diagnostic checkpoints

- **Base check:** verify the official base digest before the image build. If this fails because a tag is missing, select a valid Fedora 45 base; if signature verification fails, inspect the upstream signing key rather than bypassing it.
- **RPM build:** Fedora dependency solver and Cargo vendor failures are reported in the RPM job; if it fails after a spec begins compiling, see that component's log in `tessel-rpm-logs`.
- **Image assembly:** failed dependency resolution is different from a package preservation check. Do not use `--allowerasing` or force a graphics-stack replacement to get a green build.
- **Publication:** check that the intended variant passed both `bootc container lint` and package/session checks, and that Cosign signed the exact digest before the experimental tag was promoted.
- **Runtime:** a built image can still fail to boot or switch sessions. Do not rebase solely because a package exists in GHCR.

The upstream DE currently comprises 45 packaged components, including its own labwc-based compositor with private static wlroots, a portal backend, and Rust/GTK applications. The matching Bazzite base already integrates SteamOS Manager and SDDM; Fedora supplies the core development libraries. The runtime package solver must still confirm any extra programs from Bazzite's existing enabled repos (including the Terra and RPM Fusion stack where applicable). Bazzite disables Terra at finalization; the image install temporarily enables its existing Terra repo with an include filter for `mpvpaper` only. No extra permanent repo is added or enabled. The post-transaction cleanup restores Bazzite’s vendor-account layout and hardlinks the new RPM database to the rpm-ostree base database.

## Scope and limitations

The initial test doesn't remove Plasma or GNOME. That is intentional: prove Tessel starts under SDDM and SteamOS Manager can switch to it independently, then decide how much of the old desktop can be safely removed. Only the matching desktop-session default is patched. There is no separate source-maintenance branch. No runtime mutability hacks, no changes to SELinux, no disabled system signature checks, no kernel or Mesa substitutions. The new login settings GUI is not supported for SDDM.

This is an experimental project: a green image build does not establish live desktop or rebase compatibility. Local static checks do not prove that upstream RPMs compile, that all BuildRequires exist on Fedora 45, or that Tessel's desktop settings are atomic-safe. A missing Fedora library or Nobara-only dependency should fail the RPM or image job with a useful error. If that requires sustained source patches, the project no longer meets its intended minimal-maintenance goal.

References:
- [Tessel upstream packaging](https://github.com/GloriousEggroll/tessel-desktop/tree/main/distribution/fedora)
- [Bazzite image finalization](https://github.com/ublue-os/bazzite/blob/main/build_files/bazzite-deck/04-finalize.sh)
- [Bazzite RPM database cleanup](https://github.com/ublue-os/bazzite/blob/main/build_files/cleanup.sh)
- [Bazzite autologin helper](https://github.com/ublue-os/bazzite/blob/main/system_files/deck/shared/usr/libexec/bazzite-autologin)
- [Bazzite rebase guide](https://docs.bazzite.gg/Installing_and_Managing_Software/Updates_Rollbacks_and_Rebasing/rebase_guide/)
- [Chunkah bootc image conversion](https://github.com/coreos/chunkah)
