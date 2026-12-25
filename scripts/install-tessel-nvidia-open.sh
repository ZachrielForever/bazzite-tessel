#!/usr/bin/env bash
# NVIDIA-open variant installer (variant matrix): Tessel RPMs onto the
# digest-pinned bazzite-dx-nvidia (KDE) base, plus dock/login/shell visuals,
# new-user fish default, and image metadata. Runs inside the image build only.
#
# Variant matrix context (docs/VARIANTS.md): this file is the nvidia-open
# variant adapter, evolved from the approved uncommitted NVIDIA-open draft.
# Variant differences are explicit config in variants/nvidia-open.json:
#   * gaming_policy "suppressed-per-user-request-base-unchanged": no GameMode/
#     gamescope integration is added and base gaming packages must remain
#     byte-unchanged (enforced by the snapshots below).
#   * The proven GTK4 background-effects fix is INHERITED from the shared core
#     (scripts/lib/tessel-common.sh) — the payloads are copied by
#     Containerfile.nvidia-open from the SHARED system_files/etc/ tree and the
#     guarded /etc/environment append runs via the shared helper below. This
#     installer carries NO NVIDIA-only duplicate of the fix.
#
# Desktop-only scope (enforced, not just documented):
#   * no Feral GameMode packages or configuration;
#   * no gamescope/Steam package, unit, wrapper, session-entry or default
#     changes (base gaming packages are snapshotted and must be unchanged);
#   * no autologin, default-session, display-manager service, or /etc login
#     configuration changes;
#   * KDE fallback and the current login manager are preserved. Intentional
#     greeter wallpaper and fish vendor payloads under /usr are documented below.
# If RPM scriptlets alter display-manager/default-session state, the change
# is detected, reported to the evidence log, and the base state is restored.
#
# Cosmetics additions (intentional, documented):
#   * dock system icon directory lookup (patched tessel-dock) + official
#     Bazzite color mark shipped at /usr/share/tessel/dock/icons (hash-verified);
#   * Bazzite greeter wallpaper defaults/symlinks and fish vendor greeting/prompt
#     (hash-verified; no artwork modification);
#   * fish set as the /etc/default/useradd SHELL default for NEW accounts only
#     (existing accounts untouched; /etc three-way merge documented);
#   * OCI/Artifact Hub metadata labels (set in Containerfile.nvidia-open).
set -Eeuo pipefail
trap 'echo "Image integration failed at line $LINENO: $BASH_COMMAND" >&2' ERR

fedora_version="${1:-45}"
tessel_commit="${2:-unknown}"
rpms_dir="${TESSEL_RPMS_DIR:-/run/tessel-rpms}"

# Shared variant-matrix helpers. The proven GTK4 background-effects fix lives
# in the shared library so every variant inherits it (docs/VARIANTS.md).
common_lib="${TESSEL_COMMON_LIB:-/run/tessel-common.sh}"
test -f "$common_lib" || { echo "Shared installer library missing: $common_lib" >&2; exit 1; }
# shellcheck disable=SC1090
. "$common_lib"

evidence_dir=/usr/share/bazzite-tessel-nvidia-open-proof
evidence="$evidence_dir/install-evidence.txt"
mkdir -p "$evidence_dir"
: > "$evidence"
exec > >(tee -a "$evidence") 2>&1

log() { printf '%s\n' "$*"; }
log "=== bazzite-tessel nvidia-open install $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
log "fedora_version_arg=$fedora_version tessel_commit_arg=$tessel_commit rpms_dir=$rpms_dir"

[[ "$(rpm -E '%fedora')" == "$fedora_version" ]] || {
    echo "Bazzite base and Tessel RPM Fedora versions do not match." >&2; exit 1; }

# --- Base identity: record and fail on mismatch -----------------------------
# shellcheck disable=SC1091
. /usr/lib/os-release
log "os-release: ID=$ID VARIANT_ID=${VARIANT_ID:-unset} VERSION_ID=${VERSION_ID:-unset}"
[[ "$ID" == bazzite ]] || { echo "Unexpected base ID: $ID" >&2; exit 1; }
[[ "${VARIANT_ID:-}" == *nvidia* ]] || {
    echo "Unexpected variant (expected an NVIDIA base): ${VARIANT_ID:-unset}" >&2; exit 1; }
if [[ -f /usr/share/ublue-os/image-info.json ]]; then
    if command -v jq >/dev/null; then
        log "image-info base-image-name=$(jq -r '."base-image-name" // "unset"' /usr/share/ublue-os/image-info.json)"
        log "image-info version=$(jq -r '."version" // "unset"' /usr/share/ublue-os/image-info.json)"
    fi
    sha256sum /usr/share/ublue-os/image-info.json
fi
# KDE must be the base desktop; the login manager is whatever the base
# display-manager symlink points at (plasmalogin on current Bazzite Kinoite,
# sddm on older ones). It is recorded and must be preserved exactly.
test -f /usr/share/wayland-sessions/plasma.desktop
rpm -q plasma-workspace kwin >/dev/null
rpm -q plasma-login-manager >/dev/null 2>&1 || rpm -q sddm >/dev/null
dm_link_before=$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || echo ABSENT)
log "display-manager.service before: $dm_link_before"
case "$dm_link_before" in
    */plasmalogin.service|*/sddm.service) dm_link_expected=$(basename "$dm_link_before") ;;
    *) echo "Unrecognized base display-manager: $dm_link_before" >&2; exit 1 ;;
esac
log "login manager to preserve: $dm_link_expected"

# --- NVIDIA stack: record NEVRAs and open-module evidence -------------------
# File inspection only: nothing here loads a kernel module, and the kernel
# running during the build is the build host's, not the image's.
log "--- NVIDIA packages in base ---"
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' | grep -i nvidia | sort || true
log "kernel-core: $(rpm -q kernel-core 2>/dev/null || echo absent)"
if rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}\n' | grep -E '(^|-)(470xx|470\.)' >/dev/null; then
    echo "Legacy 470xx NVIDIA packages present; refusing this proof." >&2; exit 1
fi
log "legacy-470xx-packages: none"
ko_path=$(rpm -ql kmod-nvidia 2>/dev/null | grep -E '/nvidia\.ko(\.xz|\.zst)?$' | head -n1 || true)
if [[ -n "$ko_path" && -f "$ko_path" ]] && command -v modinfo >/dev/null; then
    log "--- modinfo $ko_path (file inspection; module NOT loaded) ---"
    modinfo "$ko_path" | grep -E '^(filename|license|version|description):' || true
else
    log "modinfo evidence: NOT RUN (ko_path='${ko_path:-none}' modinfo=$(command -v modinfo || echo absent))"
fi

# --- Gaming stack: record base state (must remain unchanged) ----------------
log "--- base gaming packages (gamescope/steam/gamemode/mangohud/steamos-manager) ---"
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
    grep -E '^(gamescope|steam|steamdeck|steamos-manager|gamemode|mangohud|libgamemode|inputplumber|powerstation)' | sort || true

# --- Snapshots before the transaction ---------------------------------------
# Core package NEVRAs: kernel, graphics/input, NVIDIA, KDE, login manager,
# gaming and boot packages must not be added, removed or replaced.
core_snapshot() {
    rpm -qa --qf '%{NAME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
        awk '$1 ~ /^(kernel($|-)|mesa($|-)|libdrm($|-)|libinput($|-)|pipewire($|-)|wireplumber($|-)|gamescope($|-)|gamemode($|-)|mangohud($|-)|steam($|-)|steamdeck($|-)|steamos-manager($|-)|sddm($|-)|plasmalogin($|-)|kcm-plasmalogin($|-)|inputplumber($|-)|powerstation($|-)|bootc($|-)|rpm-ostree($|-)|nvidia($|-)|kmod-nvidia($|-)|libnvidia($|-)|xorg-x11-drv-nvidia($|-)|plasma($|-)|kwin($|-)|kde($|-)|xdg-desktop-portal-kde$)/ {print $2}' | sort
}
desktop_snapshot() {
    rpm -qa --qf '%{NAME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
        awk '$1 ~ /^(plasma($|-)|kwin($|-)|kde($|-)|xdg-desktop-portal-kde$)/ {print $2}' | sort -u
}
# Files and directories whose base state is snapshotted, compared after the
# transaction, backed up, and restored if RPM scriptlets alter them.
state_files=(/etc/sddm.conf /etc/plasmalogin.conf /usr/libexec/bazzite-autologin)
config_dirs=(/etc/sddm.conf.d /usr/lib/sddm/sddm.conf.d /etc/plasmalogin.conf.d /usr/lib/plasmalogin/plasmalogin.conf.d)
session_dirs=(/usr/share/wayland-sessions /usr/share/xsessions)
login_units=(plasmalogin.service sddm.service greetd.service tessel-login.service)
# `systemctl is-enabled` prints the state word on stdout but exits 1 for any
# non-enabled state (disabled/masked/static/...), so the exit code must not be
# treated as a query failure here; only empty stdout means the query failed.
unit_state() {
    local out
    out=$(systemctl is-enabled "$1" 2>/dev/null || true)
    [[ -n "$out" ]] || out=query-failed
    printf '%s' "$out"
}
# Display-manager / session state: symlink targets, session entry files,
# login-manager configuration, autologin helper. Login-manager unit states
# are handled explicitly (unit_state) because newly installed package units
# are expected payload; only their ENABLED state would alter base policy.
dm_session_state() {
    local unit f dir
    for f in /etc/systemd/system/display-manager.service /etc/systemd/system/default.target; do
        if [[ -L "$f" ]]; then printf '%s -> %s\n' "$f" "$(readlink "$f")"
        elif [[ -e "$f" ]]; then printf '%s EXISTS-not-symlink\n' "$f"
        else printf '%s ABSENT\n' "$f"; fi
    done
    for dir in "${session_dirs[@]}"; do
        [[ -d "$dir" ]] || continue
        (cd "$dir" && find . -maxdepth 1 -type f -name '*.desktop' -print0 |
            sort -z | xargs -0 -r sha256sum | sed "s|  \./|  $dir/|")
    done
    for f in "${state_files[@]}"; do
        [[ -f "$f" ]] && sha256sum "$f"
    done
    for dir in "${config_dirs[@]}"; do
        [[ -d "$dir" ]] || continue
        for f in "$dir"/*; do
            [[ -f "$f" ]] && sha256sum "$f"
        done
    done
    return 0
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
core_snapshot > "$work/core.before"
desktop_snapshot > "$work/desktop.before"
[[ -s "$work/core.before" && -s "$work/desktop.before" ]]
dm_session_state > "$work/dm.before"
# Back up every pre-existing file whose state is compared, so scriptlet
# alterations can be reverted to the exact base content.
mkdir -p "$work/backup"
for f in "${state_files[@]}"; do
    [[ -f "$f" ]] && cp -a "$f" "$work/backup/"
done
for dir in "${config_dirs[@]}" "${session_dirs[@]}"; do
    if [[ -d "$dir" ]]; then
        mkdir -p "$work/backup$dir"
        cp -a "$dir/." "$work/backup$dir/"
    fi
done
for f in /etc/systemd/system/display-manager.service /etc/systemd/system/default.target; do
    [[ -L "$f" ]] && cp -a "$f" "$work/backup/system-$(basename "$f")"
done
declare -A unit_state_before=()
declare -A unit_existed_before=()
for unit in "${login_units[@]}"; do
    if [[ -e "/usr/lib/systemd/system/$unit" || -e "/etc/systemd/system/$unit" ]]; then
        unit_existed_before[$unit]=1
        unit_state_before[$unit]=$(unit_state "$unit")
    else
        unit_existed_before[$unit]=0
        unit_state_before[$unit]=absent
    fi
done
# System accounts before the transaction (vendor relocation below).
mkdir -p "$work/accounts"
cp /etc/passwd /etc/group "$work/accounts/"

# --- Verify the local RPM set before installing anything --------------------
test -f "$rpms_dir/SHA256SUMS"
test -f "$rpms_dir/rpm-manifest.txt"
test -f "$rpms_dir/tessel-commit.txt"
built_commit=$(tr -d '[:space:]' < "$rpms_dir/tessel-commit.txt")
log "rpm-set tessel-commit.txt=$built_commit"
[[ "$built_commit" =~ ^[0-9a-f]{40}$ ]]
if [[ "$tessel_commit" != unknown && "$tessel_commit" != "$built_commit" ]]; then
    echo "TESSEL_COMMIT build arg ($tessel_commit) != RPM set commit ($built_commit)" >&2; exit 1
fi
(cd "$rpms_dir" && sha256sum --strict -c SHA256SUMS)
log "sha256sum --strict -c SHA256SUMS: OK"
shopt -s nullglob
packages=("$rpms_dir"/*.rpm)
(( ${#packages[@]} > 20 )) || { echo "Unexpectedly few RPMs" >&2; exit 1; }
log "local RPM count: ${#packages[@]}"

# --- Install ----------------------------------------------------------------
# Only the local, CI-built RPMs are exempted from GPG checks
# (localpkg_gpgcheck applies to local packages only); repository verification
# is unchanged and --nogpgcheck is never used. tessel-shell hard-Requires
# mpvpaper, which Fedora does not ship; Bazzite carries the Terra repo
# disabled, so enable it for this one transaction restricted to mpvpaper
# only (dependency resolution for the Tessel payload, not session policy).
# fish is already in the Bazzite package set; install it explicitly so the
# new-account default shell below always resolves.
dnf5 -y --setopt=localpkg_gpgcheck=0 --setopt=install_weak_deps=False \
    --enable-repo=terra --setopt=terra.includepkgs=mpvpaper \
    --setopt=terra.skip_if_unavailable=0 \
    install "${packages[@]}" fish

# --- Post-transaction preservation gates ------------------------------------
core_snapshot > "$work/core.after"
if ! diff -u "$work/core.before" "$work/core.after"; then
    echo "Core base packages (kernel/graphics/NVIDIA/KDE/SDDM/gaming/boot) changed; refusing." >&2
    exit 1
fi
log "core package snapshot: unchanged"
desktop_snapshot > "$work/desktop.after"
removed_desktop=$(comm -23 "$work/desktop.before" "$work/desktop.after")
if [[ -n "$removed_desktop" ]]; then
    printf 'Existing KDE desktop packages removed or replaced:\n%s\n' "$removed_desktop" >&2
    exit 1
fi
log "KDE desktop snapshot: no removals"
test -f /usr/share/wayland-sessions/plasma.desktop

# Display-manager / session state: detect scriptlet alterations, restore the
# base state, and report. Only new tessel*-named session entries are allowed.
dm_link_after=$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || echo ABSENT)
if [[ "$dm_link_after" != "$dm_link_before" ]]; then
    log "ALTERED by scriptlets: display-manager.service '$dm_link_before' -> '$dm_link_after'; restoring base value"
    if [[ "$dm_link_before" == ABSENT ]]; then
        rm -f /etc/systemd/system/display-manager.service
    else
        ln -sfn "$dm_link_before" /etc/systemd/system/display-manager.service
    fi
fi
default_before=$(grep -F '/etc/systemd/system/default.target' "$work/dm.before" || true)
default_after=$(dm_session_state | grep -F '/etc/systemd/system/default.target' || true)
if [[ "$default_after" != "$default_before" ]]; then
    log "ALTERED by scriptlets: default.target '$default_before' -> '$default_after'; restoring"
    if [[ -L "$work/backup/system-default.target" ]]; then
        ln -sfn "$(readlink "$work/backup/system-default.target")" /etc/systemd/system/default.target
    elif [[ "$default_before" == *ABSENT* ]]; then
        rm -f /etc/systemd/system/default.target
    fi
fi
for unit in "${login_units[@]}"; do
    if [[ -e "/usr/lib/systemd/system/$unit" || -e "/etc/systemd/system/$unit" ]]; then
        now=$(unit_state "$unit")
        existed_now=1
    else
        now=absent
        existed_now=0
    fi
    if [[ "${unit_existed_before[$unit]}" == 1 ]]; then
        # Pre-existing unit: its state must be preserved exactly.
        if [[ "$now" != "${unit_state_before[$unit]}" ]]; then
            log "ALTERED by scriptlets: $unit '${unit_state_before[$unit]}' -> '$now'; restoring"
            case "${unit_state_before[$unit]}" in
                enabled) systemctl --no-reload enable "$unit" ;;
                *)       systemctl --no-reload disable "$unit" ;;
            esac
            [[ "$(unit_state "$unit")" == "${unit_state_before[$unit]}" ]] || {
                echo "FATAL: could not restore $unit to '${unit_state_before[$unit]}'" >&2; exit 1; }
            log "RESTORED: $unit back to '${unit_state_before[$unit]}'"
        fi
    elif [[ "$existed_now" == 1 ]]; then
        # The base had no such unit. A newly installed unit file is expected
        # package payload, but it must not be ENABLED: that would alter
        # login-manager/default-session state.
        if [[ "$now" == enabled ]]; then
            log "ALTERED by scriptlets: new unit $unit was ENABLED; disabling to preserve base state"
            systemctl --no-reload disable "$unit"
            [[ "$(unit_state "$unit")" != enabled ]] || {
                echo "FATAL: could not disable newly enabled $unit" >&2; exit 1; }
            log "RESTORED: $unit disabled (base had no such unit)"
        else
            log "new unit $unit present in state '$now' (not enabled; expected package payload, base state preserved)"
        fi
    fi
done
# Pre-existing files must stay byte-identical; only new tessel*-named session
# entries are allowed additions. Anything else is restored from backup and
# reported; if the base state cannot be re-established, the build fails.
dm_session_state > "$work/dm.after"
unexpected=$(diff "$work/dm.before" "$work/dm.after" | grep -E '^[<>]' | grep -vE 'tessel[^ ]*\.desktop' || true)
if [[ -n "$unexpected" ]]; then
    log "ALTERED by scriptlets (diff vs base state):"
    log "$unexpected"
    for dir in "${config_dirs[@]}" "${session_dirs[@]}"; do
        if [[ -d "$work/backup$dir" ]]; then
            (cd "$work/backup$dir" && find . -type f -print0 | while IFS= read -r -d '' rel; do
                if [[ ! -f "$dir/$rel" ]] || ! cmp -s "$work/backup$dir/$rel" "$dir/$rel"; then
                    log "restoring $dir/$rel"
                    cp -fp "$work/backup$dir/$rel" "$dir/$rel"
                fi
            done)
        fi
    done
    for f in "${state_files[@]}"; do
        base_copy="$work/backup/$(basename "$f")"
        if [[ -f "$base_copy" ]] && { [[ ! -f "$f" ]] || ! cmp -s "$base_copy" "$f"; }; then
            log "restoring $f"
            cp -fp "$base_copy" "$f"
        fi
    done
    dm_session_state > "$work/dm.restored"
    restored_unexpected=$(diff "$work/dm.before" "$work/dm.restored" | grep -E '^[<>]' | grep -vE 'tessel[^ ]*\.desktop' || true)
    if [[ -n "$restored_unexpected" ]]; then
        log "FATAL: base session/display-manager state could not be fully restored:"
        log "$restored_unexpected"
        exit 1
    fi
    log "RESTORED: display-manager/session state matches the base again (alterations reported above)"
else
    log "display-manager/session state: unchanged (only allowed tessel session additions, if any)"
fi
[[ "$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || echo ABSENT)" == */"$dm_link_expected" ]] || {
    echo "display-manager.service is not $dm_link_expected after restore" >&2; exit 1; }

# --- Tessel payload verification ---------------------------------------------
test -f /usr/share/wayland-sessions/tessel.desktop
grep -q '^Name=' /usr/share/wayland-sessions/tessel.desktop
session_exec=$(grep -E '^Exec=' /usr/share/wayland-sessions/tessel.desktop | head -n1 | cut -d= -f2- | awk '{print $1}')
[[ "$session_exec" == /* ]]
test -x "$session_exec"
log "tessel session: /usr/share/wayland-sessions/tessel.desktop Exec=$session_exec (executable)"
# Every NEVRA in the builder manifest must be installed.
while read -r name verrel; do
    [[ -n "$name" && -n "$verrel" ]] || continue
    rpm -q "$name-$verrel" >/dev/null || { echo "Manifest NEVRA not installed: $name-$verrel" >&2; exit 1; }
done < "$rpms_dir/rpm-manifest.txt"
log "rpm-manifest.txt: all NEVRAs installed"
rpm -q tessel-meta tessel-wc tessel-shell xdg-desktop-portal-tessel >/dev/null
log "key Tessel packages present: tessel-meta tessel-wc tessel-shell xdg-desktop-portal-tessel"
log "--- gaming packages after transaction (must equal base) ---"
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
    grep -E '^(gamescope|steam|steamdeck|steamos-manager|gamemode|mangohud|libgamemode|inputplumber|powerstation)' | sort || true

# --- Dock branding: official Bazzite color mark, hash + binary guards --------
# The official Bazzite color mark, unmodified (the press kit forbids distorting
# or modifying artwork), shipped image-wide under both dock icon names because
# it reads correctly on dark and light bars. The patched tessel-dock looks in
# ~/.local/share/tessel/dock/icons first (user override), then this root-owned
# directory, then its embedded Nobara assets. Verify the payload's provenance
# and that the installed binary has the patch.
dock_icons=/usr/share/tessel/dock/icons
for icon in tessel-dock-app-menu.svg tessel-dock-app-menu-on-light.svg; do
    test -f "$dock_icons/$icon"
done
sha256sum -c - <<'DOCKHASHES'
7996f592b8a943114314c15f92bdffacf245a2dc201d525244dcb0a4ad2238d9  /usr/share/tessel/dock/icons/tessel-dock-app-menu.svg
7996f592b8a943114314c15f92bdffacf245a2dc201d525244dcb0a4ad2238d9  /usr/share/tessel/dock/icons/tessel-dock-app-menu-on-light.svg
DOCKHASHES
log "dock icons: both present, SHA256 verified against official Bazzite mark"
grep -qaF '/usr/share/tessel' /usr/lib/tessel/tessel-dock || {
    echo "tessel-dock was built without the system icon directory patch." >&2; exit 1;
}
log "dock binary: /usr/share/tessel lookup path present"

# --- Bazzite visual inheritance: greeter wallpaper + fish vendor files ------
# plasmalogin 6.8.3 reads WallpaperPluginId, not Bazzite's WallpaperPlugin key.
# The corrected defaults file otherwise retains Bazzite's image wallpaper group
# and keys. The artwork is the unmodified DX convergence.jxl already in the
# pinned base; this block only restores Bazzite's two default symlinks. Fish
# 4.6 searches vendor_functions.d, where these byte-identical Bazzite files belong.
visual_defaults=/usr/lib/plasmalogin/defaults.conf
fish_vendor=/usr/share/fish/vendor_functions.d
wallpaper=/usr/share/wallpapers/convergence.jxl

for payload in \
    "$visual_defaults" \
    "$fish_vendor/fish_greeting.fish" \
    "$fish_vendor/fish_prompt.fish" \
    "$wallpaper"
do
    if [[ ! -f "$payload" ]]; then
        echo "Missing visual payload: $payload" >&2
        exit 1
    fi
done

sha256sum -c - <<'VISUAL_HASHES'
8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1  /usr/lib/plasmalogin/defaults.conf
0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14  /usr/share/fish/vendor_functions.d/fish_greeting.fish
ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f  /usr/share/fish/vendor_functions.d/fish_prompt.fish
c30e7061f6667cffeb2266f0b7e17e92bb19453952883135861eada001f2bd83  /usr/share/wallpapers/convergence.jxl
VISUAL_HASHES

# Wallpaper repoint (fix/bazzite-ification, 2026-12-25): the shared
# defaults.conf now points Image/PreviewImage directly at
# file:///usr/share/wallpapers/convergence.jxl (probe-verified present with
# hash c30e7061… on both variant bases and images) instead of
# /usr/share/backgrounds/default.jxl. The default.jxl symlinks restored below
# remain for base-state fidelity on this variant; the greeter no longer
# depends on them.
grep -qxF 'WallpaperPluginId=org.kde.image' "$visual_defaults"
grep -qxF 'Image=file:///usr/share/wallpapers/convergence.jxl' "$visual_defaults"
grep -qxF 'PreviewImage=file:///usr/share/wallpapers/convergence.jxl' "$visual_defaults"
if grep -qxF 'WallpaperPlugin=org.kde.image' "$visual_defaults"; then
    echo "Unexpected legacy plasmalogin WallpaperPlugin key" >&2
    exit 1
fi

# Refuse to replace an unexpected existing file or symlink. Re-running this
# installer is safe only when the target already has the intended value.
for target in /usr/share/backgrounds/default.jxl /usr/share/backgrounds/default-dark.jxl; do
    if [[ -e "$target" || -L "$target" ]]; then
        if [[ ! -L "$target" || "$(readlink "$target")" != "$wallpaper" ]]; then
            echo "Unexpected existing wallpaper target: $target" >&2
            exit 1
        fi
    fi
    ln -sfn "$wallpaper" "$target"
    if [[ "$(readlink "$target")" != "$wallpaper" ]]; then
        echo "Wallpaper symlink verification failed: $target" >&2
        exit 1
    fi
done

log "visual inheritance: greeter defaults, wallpaper links, and fish vendor files verified"

# --- Vendor account relocation (byte-identical to the Deck installer) -------
# Packages may create system accounts in /etc during their RPM scriptlets.
# Carry only new accounts into /usr/lib/{passwd,group}, preserving every
# pre-existing /etc entry. This follows Bazzite's nss-altfiles arrangement.
python3 - "$work/accounts" <<'PYACCOUNTS'
import pathlib, sys
before_dir = pathlib.Path(sys.argv[1])
for file, shadow in (("passwd", "shadow"), ("group", "gshadow")):
    before = (before_dir / file).read_text().splitlines()
    etc = pathlib.Path("/etc") / file
    lib = pathlib.Path("/usr/lib") / file
    after = etc.read_text().splitlines()
    prior_names = {line.split(":", 1)[0] for line in before}
    assert all(line in after for line in before), f"Existing /etc/{file} entries changed"
    new = [line for line in after if line.split(":", 1)[0] not in prior_names]
    if not new:
        continue
    original = lib.read_text().splitlines() if lib.exists() else []
    vendor = {line.split(":", 1)[0]: line for line in original}
    for line in new:
        name = line.split(":", 1)[0]
        assert name not in vendor or vendor[name] == line, f"Conflicting vendor account: {name}"
        if name not in vendor:
            original.append(line)
    lib.write_text("\n".join(original) + "\n")
    etc.write_text("\n".join(before) + "\n")
    shadow_path = pathlib.Path("/etc") / shadow
    if shadow_path.exists():
        names = {line.split(":", 1)[0] for line in new}
        lines = [line for line in shadow_path.read_text().splitlines() if line.split(":", 1)[0] not in names]
        shadow_path.write_text("\n".join(lines) + "\n")
PYACCOUNTS
log "vendor account relocation: done"

# --- New-user default shell: fish (existing accounts untouched) -------------
# New accounts default to fish; every existing account keeps its current
# shell. useradd reads /etc/default/useradd only when creating an account, and
# existing shells live in passwd entries, which nothing here touches. On
# rpm-ostree/bootc rebases /etc is merged three-way: this image default applies
# to accounts created after the rebase unless the local /etc/default/useradd
# was modified, in which case the local file wins. Existing users can switch
# at any time with chsh -s /bin/bash or chsh -s /usr/bin/fish. Change only the
# SHELL default line and fail loudly on any unexpected layout.
#
# INTENTIONAL /etc CHANGE (preservation evidence): one of two deliberate /etc
# modifications in this image (the other is the /etc/environment append in the
# GTK4 background-effects section below). It is guarded (exactly one SHELL=
# line, asserted to be SHELL=/bin/bash before replacement), idempotent-safe
# (the build always starts from the pristine base), and documented here and in
# docs/GUIDE.md. No useradd/usermod/chsh is run against any live account.
rpm -q fish
grep -qxF '/usr/bin/fish' /etc/shells || echo '/usr/bin/fish' >> /etc/shells
test -f /etc/default/useradd
python3 - /etc/default/useradd <<'PYUSERADD'
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
lines = path.read_text().splitlines(keepends=True)
shell_rows = [i for i, line in enumerate(lines) if line.startswith("SHELL=")]
assert len(shell_rows) == 1, f"Unexpected SHELL defaults in {path}: {shell_rows}"
row = shell_rows[0]
ending = "\n" if lines[row].endswith("\n") else ""
assert lines[row] == "SHELL=/bin/bash" + ending, f"Unexpected SHELL default: {lines[row]!r}"
lines[row] = "SHELL=/usr/bin/fish" + ending
path.write_text("".join(lines))
PYUSERADD
grep -qxF 'SHELL=/usr/bin/fish' /etc/default/useradd
log "new-user default shell: /etc/default/useradd SHELL=/usr/bin/fish (guarded, existing accounts untouched)"

# --- Shared GTK4 background-effects fix (inherited from the shared core) ------
# Session-wide GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1 via the
# SHARED /etc/environment.d payload (copied by Containerfile.nvidia-open from
# system_files/etc/) plus the guarded, idempotent, fail-closed /etc/environment
# append and the skel colors.css placeholder — all implemented once in
# scripts/lib/tessel-common.sh (tessel_gtk4_background_effects_fix) so both
# variants inherit the proven fix. Root cause (proven in live VM): gtk4-4.24.1
# auto-binds ext_background_effect_manager_v1 and creates an effect surface per
# surface; Tessel's blur client also creates one, and the protocol allows only
# ONE effect object per surface, so the compositor kills the GTK app's Wayland
# connection. Dock/shell blur is preserved (Tessel's own blur client). This is
# the second intentional /etc change in this image (the first is the
# /etc/default/useradd SHELL default above); both are guarded and idempotent.
tessel_gtk4_background_effects_fix
log "GTK4 background-effects fix: applied via shared scripts/lib/tessel-common.sh"

# --- Image identity regeneration (fix/bazzite-ification, 2026-12-25) ---------
# Stop reporting as the base: regenerate the image metadata JSON + the
# identifying os-release fields via the shared library (mirrors upstream
# build_files/image-info.sh). Proposed strings are flagged for user
# confirmation in docs/VARIANTS.md and the fix-branch report. This supersedes
# the earlier metadata deferral for the identifying fields only; the TTY and
# MOTD runtime files remain untouched (see tests/test_nvidia_open.py).
tessel_image_identity "nvidia-open" "$built_commit"
log "image identity: regenerated via shared scripts/lib/tessel-common.sh"

# --- rpm-ostree database finalization (same as the Deck installer) ----------
dnf5 clean all
rm -f /var/log/dnf5.log
# Match Bazzite's cleanup.sh: the rpm-ostree base database must represent
# the newly composed image, not the upstream base before installing Tessel.
# Link the RPM database only after the last package transaction.
base_db=/usr/lib/sysimage/rpm-ostree-base-db
test -d "$base_db"
test -f /usr/share/rpm/rpmdb.sqlite
for file in rpmdb.sqlite rpmdb.sqlite-shm rpmdb.sqlite-wal; do
    target="/usr/share/rpm/$file"
    link="$base_db/$file"
    if [[ -f "$target" ]]; then
        [[ "$target" -ef "$link" ]] || ln -f "$target" "$link"
    elif [[ -e "$link" || -L "$link" ]]; then
        rm -f "$link"
    fi
done
test /usr/share/rpm/rpmdb.sqlite -ef "$base_db/rpmdb.sqlite"
rm -rf /usr/lib/sysimage/libdnf5/*
log "rpm-ostree base database finalized"
log "=== install completed; evidence at $evidence ==="
