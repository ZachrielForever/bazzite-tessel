# Bazzite Tessel

An experimental, unofficial Tessel desktop image based on Bazzite (Fedora 45).

> **Variant matrix (current layout):** this repository now builds two variant
> images from one shared core — **`amd`** (Bazzite AMD/Deck lineage, gaming
> track included; evolved from the original Deck build described below) and
> **`nvidia-open`** (pinned Bazzite dx-nvidia, desktop-only, GameMode
> suppressed per user request). See **[docs/VARIANTS.md](docs/VARIANTS.md)**
> for the repository model, branch policy, scope classifier, build
> instructions, and open gates; [docs/AMD.md](docs/AMD.md) and
> [docs/NVIDIA-OPEN.md](docs/NVIDIA-OPEN.md) for the per-variant details.
> New variant builds are experimental; desktop/hardware validation is still
> pending. The previous Deck KDE/GNOME instructions below are historical.

## Current experimental images

After the first successful signed publication for each variant, the moving
tags are:

- AMD: `ghcr.io/andy10115/bazzite-tessel-amd:experimental`
- NVIDIA-open: `ghcr.io/andy10115/bazzite-tessel-nvidia-open:experimental`

Use the AMD variant for the Bazzite AMD/Deck KDE gaming-track tests. The
NVIDIA-open variant is desktop-only for testing; do not assume gaming
integration or hardware compatibility. Check the corresponding
[Actions run](https://github.com/andy10115/bazzite-tessel/actions) for the
published immutable digest. A build-only success does not prove that a
registry image is accessible.

Follow the backup/pin instructions below before rebasing. The example uses
AMD; replace `amd` with `nvidia-open` only for the NVIDIA-open variant.
Use Skopeo and Cosign 3.1.3 or newer; verify the exact digest before rebasing.

```sh
variant=amd
image="ghcr.io/andy10115/bazzite-tessel-$variant"
digest=$(skopeo inspect --format '{{.Digest}}' "docker://$image:experimental") &&
cosign verify \
  --certificate-identity "https://github.com/andy10115/bazzite-tessel/.github/workflows/build-$variant.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "$image@$digest" &&
sudo rpm-ostree rebase "ostree-unverified-registry:$image@$digest"
```

Do not proceed if verification fails. This pins the exact verified image;
repeat for a newer experimental build. No system-wide signature policy is
changed. These are signed by this repository's GitHub Actions identity, not
Bazzite's signing key. Do not treat these builds as stable releases.

The source for each build is linked in its Actions summary. Upstream project
sources: [Bazzite](https://github.com/ublue-os/bazzite) and
[Tessel Desktop](https://github.com/GloriousEggroll/tessel-desktop).
The derivative's patches and build recipes are in this repository.

An experimental, unofficial Tessel desktop image based on Bazzite Deck (Fedora 45). SDDM and Bazzite's gaming stack are retained. The original KDE or GNOME desktop remains available as a fallback.

[Build #8](https://github.com/andy10115/bazzite-tessel/actions/runs/50798015403) successfully built, signed and verified both images. The [KDE](https://github.com/andy10115/bazzite-tessel/pkgs/container/bazzite-tessel-kde) and [GNOME](https://github.com/andy10115/bazzite-tessel/pkgs/container/bazzite-tessel-gnome) packages are public. **Booting and session switching on real hardware are not yet tested.**

## Rebase safely — backups and historical Deck builds

Back up and pin before using either the current experimental images above or the historical Deck images below. The two historical commands are alternatives, not required steps.

### 1. Back up and pin

Back up important files, including `/var/home` and `/etc`, to separate storage. If you want a Btrfs home snapshot, follow the [snapshot and testing guide](docs/TESTING.md). An OS rollback does not restore home or persistent configuration.

Check your working deployment:

```sh
rpm-ostree status
sudo ostree admin status
```

If the booted deployment is index 0, pin it:

```sh
sudo ostree admin pin 0
```

Otherwise pin its actual index. Confirm the original deployment is pinned and you can access the boot menu.

### 2. Rebase from Bazzite Deck KDE

Use Cosign 3.1.3 or newer. The command below verifies the exact signed digest from build #8 before starting the rebase. Do not proceed if verification fails.

```sh
cosign verify \
  --certificate-identity "https://github.com/andy10115/bazzite-tessel/.github/workflows/build.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842" && \
sudo rpm-ostree rebase "ostree-unverified-registry:ghcr.io/andy10115/bazzite-tessel-kde@sha256:634ca17533bb853de2c4e5dc9ccc73a8af250e2369ad2fb02c822d5eab23f842"
```

### Rebase from Bazzite Deck GNOME (alternative)

If your current Bazzite Deck installation is GNOME, use this command instead.

```sh
cosign verify \
  --certificate-identity "https://github.com/andy10115/bazzite-tessel/.github/workflows/build.yml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com" \
  "ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af" && \
sudo rpm-ostree rebase "ostree-unverified-registry:ghcr.io/andy10115/bazzite-tessel-gnome@sha256:8073cf6de80dfcace16443ad25591d51a6577bfba99a4739d690c00f4480a0af"
```

These images are signed by this repository's GitHub Actions identity, not Bazzite's own key. The rebase transport does not enforce Bazzite's image policy for this exact digest; the preceding Cosign verification provides independent verification. No global signature policy is changed. The digest is pinned for the first test and will not follow newer builds automatically. The Bazzite-signed kernel is inherited.

### 3. Confirm and reboot

```sh
rpm-ostree status
```

If the rebase succeeded and the old deployment is still pinned, reboot:

```sh
systemctl reboot
```

### 4. Test Desktop Mode

Game Mode should start normally if previously configured. Switch to Desktop in Steam and check that Tessel launches. If needed, from a logged-in user shell:

```sh
steamosctl get-valid-desktop-sessions
steamosctl set-default-desktop-session tessel.desktop
```

Test returning to Game Mode, then follow the [hardware test checklist](docs/TESTING.md).

## Rollback

Select the pinned original deployment in the boot menu, or use `sudo rpm-ostree rollback` if the desired previous deployment is available, then reboot.

If the previous desktop selection is still Tessel, restore the appropriate session in a normal user shell:

- KDE: `steamosctl set-default-desktop-session plasma.desktop`
- GNOME: `steamosctl set-default-desktop-session gnome.desktop`

## Documentation

- [Build and integration guide](docs/GUIDE.md) - workflow, design, dependency changes, limitations and troubleshooting.
- [Build notes](docs/BUILD-NOTES.md) - verified build results and fixes.
- [Testing and backups](docs/TESTING.md) - home snapshot, physical hardware tests and diagnostics.
