# Bazzite Tessel — source build and integration guide

Community experiment, not an official Bazzite, Tessel, or Nobara image. Nothing here is a host-rebase instruction.

## Current state

The repository now follows Bazzite's source-build model instead of installing Tessel onto a prebuilt Bazzite Deck OCI image. The imported source baseline is `8fc60394780ae61d5c085ed53602d577599dceb7`; the firmware submodule is pinned separately to `0c6949e2c4766de1312962972238945e6f57f87b`.

Current output is **`bring-up` proof only**. Static build checks can show that the requested stages and files are present, but they do not prove boot, session switching, driver behavior, or final package removal. The final target is literally **no KDE/GNOME fallback** sessions or desktop environments; the exact package manifest is **pending**, and publication is disabled.

## Authoritative variant contract

`build.py` is the authoritative variant table. `build.py matrix` and `build.py resolve` consume the same rows as the image build; the root build script independently rejects invalid combinations.

| Variant | Base | Deck | NVIDIA | Tessel mode | Session policy |
| --- | --- | --- | --- | --- | --- |
| `bazzite-tessel-mesa` | `kinoite-main:45` at the pin in `build.py pins` | `TRUE` | `FALSE` | `deck` | Game Mode plus Tessel Desktop Mode |
| `bazzite-tessel-nvidia-open` | Same pinned Kinoite base | `FALSE` | `TRUE`, `nvidia-open` | `desktop` | Direct Tessel desktop only |

Both use the OGC kernel. GNOME/Silverblue, DX, Pascal, proprietary LTS, and NVIDIA Deck are not registered variants. A direct Containerfile build must also supply full commit and digest-pinned inputs; it cannot bypass the variant guard with a hand-written tag.

## External input pins

Run:

```sh
python3 build.py pins
```

The JSON records:

- Audited Bazzite source, firmware submodule, and default Tessel commit.
- Kinoite base, akmods, akmods-extra, and akmods-nvidia-open image digests.
- Brew and Chunkah image digests.
- The Fedora 45 RPM-builder image digest.
- Fedora and kernel versions.

The GHCR base/akmods/Brew references were Cosign-verified with `keys/bazzite-cosign.pub` on 2026-12-29. Every CI image leg repeats verification independently. The Fedora builder is digest-pinned; the Tessel ref and every component source ref must be full lowercase commit SHAs, never `main` or another movable ref.

`build_files/download-pins.json` separately records tagged or full-commit asset URLs and SHA-256 digests for extest, ujust-picker, Sunshine, Winetricks, DXVK, Waydroid, Distrobox, bash-preexec, Flathub, and Game Mode news. `build_files/tools/verified-download` requires those pins and rejects non-HTTPS redirects and hash mismatches. The Jupiter updater has a full commit plus an exact file-set/checksum manifest. The Steam bootstrap uses the tracked manifest and per-package hashes described in [steam-bootstrap.md](../build_files/bazzite-deck/steam-bootstrap.md); there is no moving-manifest fallback.

Live Fedora, Terra, COPR, and other DNF repository contents can still change. Record the limitation: exact OCI and downloaded-asset pins do not make the resulting package transaction bit-for-bit reproducible.

## Build order and ownership

```text
core → Deck (Mesa) or NVIDIA Open (desktop) → Tessel → reset-mtimes
     → image-info → initramfs → finalize → cleanup → bootc container lint
```

The Tessel stage runs after all other package mutations and before global finalization. This lets Bazzite retain ownership of:

- Kernel, akmods, Mesa, and NVIDIA driver installation.
- Account relocation and nss-altfiles handling.
- Repository disabling and DNF cleanup.
- Initramfs generation and final metadata.
- RPM-database relinking and final OCI cleanup/rechunk behavior.

The old thin derivative's custom account migration and early RPM-database relinking are intentionally not ported.

## RPM artifact contract

`scripts/build-rpms.sh` builds upstream Tessel specs in the pinned Fedora builder and requires a new or empty `OUT` directory so artifacts from different commits cannot be mixed. Its flat artifact contains:

- Binary RPMs, excluding debug artifacts, with releases ending in the exact `.fc45` dist suffix.
- `SHA256SUMS` covering every RPM and metadata file.
- `tessel-commit.txt` with the exact source commit.
- `rpm-manifest.txt` with epoch-, NEVRA-, and payload-SHA-256-aware package identities.
- `tessel-patch-status.txt` recording the compositor commit and whether the reviewed libinput compatibility patch was applied or was already upstream.

Unexpected compositor-patch drift stops the build. Component archive/raw refs must be full commits, vendor caches are keyed by the full source URL, and unrecognized HTTPS sources fail instead of using a generic download fallback.

`build_files/bazzite-tessel/rpm_guard.py` rejects symlinks and special files, verifies the complete regular-file set, hashes, commit and patch metadata, exact release suffix, and RPM manifest before installation. It snapshots the full installed RPM database before and after DNF, requires every expected artifact identity and payload to be installed, and fails on removed/replaced identities or critical graphics/driver/kernel/gaming additions. Reports are stored under `/usr/share/ublue-os/tessel/` in the image.

**Trust boundary:** adjacent checksums and manifests provide corruption detection and recorded provenance, not an independent signature. Local RPM GPG checks are disabled only for these locally produced RPMs; repository GPG checks remain enabled. A reviewer must trust the artifact producer and transfer channel. CI uses the same run's Actions artifact, but that is not a cryptographic signing system.

## Payload and session policy

`system_files/tessel/` is copied through exact allowlists in `build_files/bazzite-tessel/manifests/`. `payload_guard.py` uses `lstat`, rejects symlinks/special files and unsafe paths, and the build copies only manifested regular files.

### Mesa / `deck`

- Retains Bazzite Deck, gamescope, SteamOS Manager, and inputplumber integration.
- Retains both upstream Steam Big Picture session entries. The `ogui-steam` RPM requires `gamescope-session-steam` and sources its `sessions.d/steam` script, so removing only the companion desktop entry would not remove the dependency. Saved-choice automation still targets only `gamescope-session-ogui-steam.desktop` and Tessel; the companion remains a separate manual session choice.
- Changes only `[session].desktop` in `platform.toml` to `tessel.desktop`; a TOML-aware transform verifies that all other parsed settings remain unchanged.
- Autologin permits only the approved Game Mode session and `tessel.desktop`. It rebuilds SDDM fragments from one validated `Session=` value, removes temporary/opposite-variant files, and discards other saved settings rather than restoring them as fallbacks.
- `os-session-select` keeps legacy Steam argument compatibility but maps desktop mode to metadata's Tessel session.
- The Return to Game Mode bridge tries the native Bazzite switch first and requests compositor exit only after success, for the exact user-owned `tessel-wc` process. Valid single-digit PIDs are accepted.
- The KDE/GNOME display bootstrap and the old continuously session-resetting user service are removed. Versioned first-boot setup uses strict metadata reads and atomically written state; it preserves `tessel.desktop`, migrates other persisted desktop-session values once, and never resets the separate Game Mode/Desktop Mode login choice.

### NVIDIA Open / `desktop`

- Uses non-Deck NVIDIA Open stages and checks for the NVIDIA and NVIDIA-UVM kernel modules.
- Installs a distinct direct-Tessel autologin helper and service.
- Removes Game Mode sessions, SteamOS Manager state, Return shortcuts, Steam autostart, and opposite-variant SDDM hooks. Existing system and global-user SteamOS/Game Mode units are disabled and masked, and enablement links are checked. It does not read or transform SteamOS Manager state.
- Does not receive Mesa's return bridge or menu entry.
- Whether otherwise-unused gaming binaries are removed remains a separate package-manifest decision; “desktop-only” definitely excludes Game Mode sessions and SteamOS Manager pairing.

### Both variants

- SDDM is the explicit bring-up display manager. `greetd` and `tessel-login` are disabled after Tessel's RPM scriptlets, and the display-manager alias is verified after the last DNF transaction. Both autologin helpers are `RequiredBy=display-manager.service`, so helper failure blocks login instead of being ignored. An `ExecStartPre` file check makes a missing `tessel.desktop` fail the required unit; it is not a skippable unit condition.
- Session validation uses an explicit bring-up allowlist. Mesa allows Tessel, both upstream Steam Big Picture entries (`ogui-steam` and its `steam` companion), and the temporary `plasma.desktop` Kinoite scaffold; NVIDIA allows only Tessel and that same temporary scaffold, with both Game Mode entries explicitly removed and rejected. Any other session fails for review. Removing Plasma is part of the pending final no-fallback manifest, not something the current status claims to have done.
- Tessel's own RPM owns `/usr/share/wayland-sessions/tessel.desktop` and `/usr/lib/tessel/tessel-session-launch`; the repo does not maintain a duplicate session file, and validation requires exactly one approved `Exec=` line.
- `image-info.json` records local image identity, build flags, Tessel commit, session mode, proof mode, and desktop metadata for runtime helpers.
- Static validation writes session/portal inventories and `validation.txt`. Its success status is explicitly `static-bring-up-checks-passed`, with runtime validation and the no-fallback package manifest marked pending.

## Local verification

```sh
unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
python3 -m unittest -v test_builder.py
python3 -m unittest discover -s tests -v
python3 build.py pins
python3 build.py matrix
```

The fixtures use temporary files, fake RPM artifacts and ZIPs, mocked download/system commands, and a disposable process for bridge testing. Steam tests cover structural manifest parsing, traversal and symlink-pivot rejection, and safe-link preservation; the privileged-setup test executes the real helper with every system command mocked. They do not perform real RPM transactions, systemd changes, compositor signals, VM configuration changes, network downloads, or rebases. Workflow tests cover permissions, action pins, publication absence, variant matrices, and every embedded Bash block.

## Manual local-proof build

These commands assume rootless Podman 5.3 or newer/Buildah with the required subordinate-ID and SELinux setup; rechunk uses `podman run --mount=type=image`. CI uses Ubuntu 26.04 and explicitly checks the Podman capability. The initial `unset` prevents desktop AppImage/Python/dynamic-linker launcher variables from changing child-tool behavior; `build.py` also sanitizes them for its own child processes. If running through `sudo`, use absolute tools and a fixed root-owned `PATH`, not the caller's path, and correct artifact ownership afterward. Use unique tags for iterative work; do not overwrite or prune unrelated local images. Rechunk refuses an existing output tag before mutation, preserves the raw input, and inspects the tagged output before reporting success. It canonicalizes the pinned Chunkah reference, checks Podman's reported digest against that pin, and Cosign-verifies the exact digest rather than selecting an arbitrary repository digest. It resolves the input ID before scrubbing and reads Buildah's iidfile at commit time, then uses that exact post-scrub identity for both the inspected `.Config` object and the Chunkah rootfs mount rather than re-reading a mutable tag. `/run` and `/tmp` must be real directories and are verified empty before commit. Chunkah receives `--rootfs /chunkah`; the OCI import must return one valid image ID before it is tagged. Local references are canonicalized, including the default `:latest` tag, before a per-output lock covers the existence checks, tag, and final inspection. A supplied labels file must be a non-symlink regular file with unique, valid custom keys; namespaced keys are accepted, while reviewed boot/OCI/kernel/ostree/Tessel identity labels are inherited and cannot be overridden.

### 1. Initialize the pinned firmware and read the pins

```sh
unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
git submodule update --init --recursive firmware
python3 build.py pins | tee pins.json
builder=$(jq -r '.fedora_builder_image' pins.json)
commit=$(jq -r '.tessel_commit' pins.json)
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
```

A different reviewed Tessel commit can be supplied explicitly as a full SHA, but it must be recorded and the resulting artifact verified against that same SHA.

### 2. Build and verify the RPM artifact

The producer requires a new or empty output directory and refuses to mix artifacts from different runs.

```sh
out="$PWD/output-$commit"
mkdir -p "$out"
[[ -z "$(find "$out" -mindepth 1 -print -quit)" ]]
podman run --rm \
  -e FEDORA_VERSION=45 -e TESSEL_REF="$commit" -e CARGO_BUILD_JOBS=4 \
  -v "$PWD/scripts/build-rpms.sh:/build-rpms.sh:ro,z" \
  -v "$out:/out:rw,z" \
  "$builder" /bin/bash /build-rpms.sh

python3 build_files/bazzite-tessel/rpm_guard.py artifact "$out/flat" "$commit" 45
```

### 3. Resolve, build, and rechunk one variant

```sh
image=bazzite-tessel-mesa   # or bazzite-tessel-nvidia-open
python3 build.py resolve --image "$image" \
  --sha "$(git rev-parse HEAD)" --image-branch local > resolved.json

python3 build.py build --container-mgr podman \
  --image "$image" --resolved-json resolved.json \
  --tessel-rpms "$out/flat" --tessel-commit "$commit" \
  --tag "localhost/$image:raw"

python3 build.py rechunk \
  --raw-image "$image:raw" \
  --chunked-image "localhost/$image:local-proof"
```

Resolved JSON must contain the complete reviewed label set and consistent local vendor, branch, revision, version, creation-time, and kernel metadata. Missing, extra, non-string, or contradictory provenance is rejected rather than applied to the image.

`just build image="$image" rpms="$out/flat" commit="$commit"` and `just rechunk image="$image"` wrap the same commands. Rechunk keeps both the raw and local-proof tags. `just run-container` opens a disposable container shell; it is not a VM or hardware test.

### 4. Export a local development image for a disposable VM

```sh
mkdir -p "$HOME/bazzite-tessel-vm"
podman image inspect "localhost/$image:local-proof" > image-inspect.json
podman save --format oci-archive \
  --output "$HOME/bazzite-tessel-vm/$image.oci" \
  "localhost/$image:local-proof"
```

Record the image digest, resolved input pins, Tessel commit, kernel/driver NEVRAs, and VM configuration. Use a new qcow2 overlay or other snapshotable disposable disk. Do not alter the existing `bazzite-tessel` or `bazzite-tessel-visual-proof-14` VMs/disks.

## CI and artifact reuse

| Event | Verification | RPM/OCI local proof | Registry publication |
| --- | --- | --- | --- |
| Every pull request targeting `main` | Required | Skipped | None |
| Main push matching build paths | Required | Runs after verification | None |
| Manual dispatch | Required | Runs after verification | None |

All remote Actions are full-SHA pinned. Job permissions are read-only; there is no registry login, image push, signing, attachment, or moving-tag promotion in the workflows or `build.py`.

Optional RPM reuse requires the same repository and main-branch workflow, a successful prior RPM job, identical `build.py` and `scripts/build-rpms.sh` blobs, the selected full Tessel commit, and successful self-describing artifact verification. It grants no publication capability.

## Virtual-hardware testing and current limits

Use only snapshotable VMs. Mesa testing should configure virtio-gpu with virgl, and Venus where available, then verify the actual renderer with tools such as `eglinfo` and `vulkaninfo`. NVIDIA virtual hardware can exercise installation, boot, session, portal, and userspace behavior, but it cannot prove the physical NVIDIA Open driver, hybrid displays, VRR, or suspend/resume.

Physical RTX 3060 passthrough is **deferred**. A fresh `ssh helius` login from Lorica was reported successful, but the 3060 remains the host's only active display GPU; no driver or VFIO changes are authorized for the current test pass.

The following remain unverified and must not be inferred from a green build:

- Boot/autologin and saved session choice in a real Tessel session.
- Mesa Game Mode ↔ Desktop Mode round trips and return behavior.
- NVIDIA Open desktop-only behavior on physical hardware.
- Controllers, audio, Wi-Fi, printing, keyring, Polkit, Flatpak dialogs, and screen sharing.
- bootc/uupd update and rollback, including remaining name-based rollback helper logic.
- Final KDE/GNOME package and shared-library manifests.

The final no-fallback transition must derive exact keep/remove lists from the pinned base's RPM dependency graph, then audit Wayland/X11 sessions, display-manager links, autostart, portals, authentication, and shared dependencies. Broad `plasma*`/`gnome*` deletion is not acceptable.

## Historical artifacts and diagnostics

[BUILD-NOTES.md](BUILD-NOTES.md) preserves earlier thin-derivative history. Old digests, signatures, and registry links are not current artifacts from this fork.

If verification fails, inspect the fixture and workflow guards first. If signature verification fails, do not bypass it. If the RPM build fails, use `tessel-rpm-logs`. If image assembly fails, do not add `--allowerasing` or force a graphics-stack replacement to hide the problem. A local-proof success is not evidence that a host rebase is safe.

References:

- [Audited Bazzite source](https://github.com/ublue-os/bazzite/tree/8fc60394780ae61d5c085ed53602d577599dceb7)
- [Pinned Tessel source](https://github.com/GloriousEggroll/tessel-desktop/tree/e490fd12ee56cc1178fe629facea10aee6d70ea4)
- [Chunkah](https://github.com/coreos/chunkah)
