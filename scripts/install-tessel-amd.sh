#!/usr/bin/env bash
# AMD variant installer (variant matrix): Tessel RPMs onto a maintainer-supplied
# Bazzite AMD base (Deck lineage), WITH the gaming track included.
#
# Variant matrix context (docs/VARIANTS.md): this file is the AMD variant
# adapter. It evolved from the original single-variant scripts/install-tessel.sh
# (Bazzite Deck); all Deck session/gaming behavior is preserved. The variant
# differences are explicit config in variants/amd.json:
#   * gaming_policy "included-add-gamemode-fail-loud-rest": the gamescope
#     gaming track is part of this variant per project goals, and the declared
#     ADD set (variants/amd.json gaming_add_packages: gamemode x86_64+i686
#     (the i686 libraries ship inside gamemode.i686; F45 has no separate
#     gamemode-libs package), steamos-manager x86_64 from the Terra repo per
#     gaming_add_repos) is a deliberate, user-approved policy ADDITION
#     (2026-12-24/25): the base does not ship them, so they are resolved via
#     repoquery and installed by the dedicated ADD block below (fail-closed),
#     NOT assumed. The display manager REMAINS the base's plasmalogin
#     (user-approved revert 2026-12-25: the earlier sddm switch was reverted
#     after the logout/greeter handoff failure on this wayland-only, no-Xorg
#     base — see amd-sddm-handoff-diagnosis.md; the NVIDIA variant also keeps
#     plasmalogin). The greeter branding payload (plasmalogin defaults.conf)
#     is shared from the nvidia-open overlay as a byte-identical hash-pinned
#     copy. Because the AMD base image digest is UNKNOWN
#     (maintainer-supplied explicit build input — see docs/VARIANTS.md open
#     gates), every OTHER required gaming-stack component is still gated
#     fail-loud below.
#   * The proven GTK4 background-effects fix is INHERITED from the shared core
#     (scripts/lib/tessel-common.sh) — not duplicated here.
# Runs inside the image build only.
set -Eeuo pipefail
trap 'echo "Image integration failed at line $LINENO: $BASH_COMMAND" >&2' ERR
fedora_version="${1:-45}"
base_desktop="${2:-kde}"

# Shared variant-matrix helpers. The proven GTK4 background-effects fix lives
# in the shared library so every variant inherits it (docs/VARIANTS.md).
common_lib="${TESSEL_COMMON_LIB:-/run/tessel-common.sh}"
test -f "$common_lib" || { echo "Shared installer library missing: $common_lib" >&2; exit 1; }
# shellcheck disable=SC1090
. "$common_lib"

case "$base_desktop" in
    kde)
        fallback=plasma.desktop
        expected_base=kinoite
        desktop_pattern='^(plasma($|-)|kwin($|-)|kde($|-)|xdg-desktop-portal-kde$)'
        ;;
    gnome)
        fallback=gnome.desktop
        expected_base=silverblue
        desktop_pattern='^(gnome-shell($|-)|gnome-session($|-)|gnome-settings-daemon($|-)|mutter($|-)|xdg-desktop-portal-gnome$)'
        ;;
    *)
        echo "Unknown base desktop: $base_desktop" >&2; exit 1 ;;
esac
[[ "$(rpm -E '%fedora')" == "$fedora_version" ]] || {
    echo "Bazzite base and Tessel RPM Fedora versions do not match." >&2; exit 1;
}
# --- Gaming track gates (AMD variant: gaming INCLUDED per project goals) -----
# variants/amd.json declares gaming_policy "included-add-gamemode-fail-loud-rest":
# The declared ADD set (gaming_add_packages: gamemode x86_64+i686, steamos-manager
# x86_64 via Terra — user-approved 2026-12-24/25) is installed by the dedicated
# block further below — those
# packages are NOT assumed on the base and are therefore not in the required
# list here. Every OTHER gaming-stack component remains a fail-loud gate: the
# AMD base image digest is a maintainer-supplied explicit build input (unknown
# at draft time — docs/VARIANTS.md open gates), so the base's gaming stack is
# NOT assumed: each required component is verified fail-loud here. If the
# chosen base lacks any of them, the build stops with guidance instead of
# silently producing an image without the gaming track.
for p in steam; do
    rpm -q "$p" || {
        echo "AMD gaming-track gate: required package '$p' is missing on this base image." >&2
        echo "The AMD base digest is an explicit maintainer input; choose a base that ships" >&2
        echo "the Bazzite gaming stack, or change variants/amd.json gaming_policy via a" >&2
        echo "reviewed change (see docs/VARIANTS.md open gates)." >&2
        exit 1
    }
done
# steamos-manager is NOT gated here: it is part of the declared ADD set
# (variants/amd.json gaming_add_packages, resolved from the Terra repo per
# gaming_add_repos), which the ADD block below installs and then proves with
# `rpm -q --whatprovides steamos-manager` post-install, fail-closed.
command -v gamescope || {
    echo "AMD gaming-track gate: gamescope is missing on this base image." >&2
    echo "See docs/VARIANTS.md open gates (AMD base digest is an explicit input)." >&2
    exit 1
}
# gamemoderun (Feral GameMode) is NOT gated here: GameMode is part of the
# declared ADD set (see the gaming-stack ADD block after the main package
# transaction), which installs it and then proves `command -v gamemoderun`
# post-install, fail-closed. All other gates above and below are unchanged.
# Record the gaming stack NEVRAs as build evidence (read-only).
rpm -qa --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
    grep -E '^(gamescope|gamemode|libgamemode|steam|steamos-manager|mangohud|inputplumber|powerstation)' |
    sort || true
# Capture /etc system accounts before the package transaction. New accounts
# belong in vendor nss-altfiles files, as in Bazzite finalization.
accounts_before=$(mktemp -d)
cp /etc/passwd /etc/group "$accounts_before/"
trap 'rm -rf "$accounts_before"' EXIT
test -f "/usr/share/wayland-sessions/$fallback"
base_image_name=$(jq -er '."base-image-name"' /usr/share/ublue-os/image-info.json)
[[ "$base_image_name" == *"$expected_base"* ]] || {
    echo "Unexpected base metadata: $base_image_name (expected $expected_base)" >&2; exit 1;
}
# Preserve the installed desktop stack as well as the shared gaming stack.
desktop_snapshot() {
    rpm -qa --qf '%{NAME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
        awk -v pattern="$desktop_pattern" '$1 ~ pattern {print $2}' | sort -u
}
desktop_before=$(desktop_snapshot)
[[ -n "$desktop_before" ]]
# Preserve core package NEVRAs: DNF must not replace the Bazzite gaming stack.
# plasmalogin/kcm-plasmalogin protect the retained base DM (user-approved
# 2026-12-25 revert); sddm stays in the pattern as a tripwire so any unexpected
# sddm pull-in fails the snapshot delta gates below.
snapshot() {
    rpm -qa --qf '%{NAME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
        awk '$1 ~ /^(kernel($|-)|mesa($|-)|libdrm($|-)|libinput($|-)|pipewire($|-)|wireplumber($|-)|gamescope($|-)|gamemode($|-)|steam($|-)|steamos-manager($|-)|sddm($|-)|plasmalogin($|-)|kcm-plasmalogin($|-)|inputplumber($|-)|powerstation($|-)|bootc($|-)|rpm-ostree($|-))/ {print $2}' | sort
}
before=$(snapshot)
(cd /run/tessel-rpms; sha256sum -c SHA256SUMS)
shopt -s nullglob
packages=(/run/tessel-rpms/*.rpm)
(( ${#packages[@]} > 20 )) || exit 1
# Only unsigned local, CI-built RPMs are exempted. Repository verification
# remains unchanged; do not use --nogpgcheck or import the Nobara repositories.
# Bazzite deliberately disables Terra during finalization. Tessel-shell needs
# video wallpaper provider mpvpaper, which Terra packages. Enable only that
# package from the existing repo for this one transaction, never persist it.
dnf5 -y --setopt=localpkg_gpgcheck=0 --setopt=install_weak_deps=False \
    --enable-repo=terra --setopt=terra.includepkgs=mpvpaper \
    --setopt=terra.skip_if_unavailable=0 \
    install "${packages[@]}" xdg-desktop-portal-gtk
after=$(snapshot)
if [[ "$before" != "$after" ]]; then
    diff -u <(printf '%s\n' "$before") <(printf '%s\n' "$after") || :
    echo "Core Bazzite gaming/boot packages changed; refusing to publish." >&2; exit 1
fi

# --- Gaming-stack ADD (deliberate policy ADDITION, user-approved 2026-12-24/25)
# variants/amd.json declares gaming_policy "included-add-gamemode-fail-loud-rest"
# with an explicit gaming_add_packages list: gamemode (x86_64 AND i686 — the
# i686 libraries ship inside gamemode.i686; F45 has no separate gamemode-libs
# package) and steamos-manager (x86_64, resolved from the Terra repo per
# gaming_add_repos). The chosen base does NOT ship them — this block
# ADDS them deliberately: a policy ADDITION, not a preservation of base policy.
# (The earlier sddm/sddm-wayland-plasma ADD specs were dropped by the
# user-approved 2026-12-25 plasmalogin revert — see the display-manager
# assertion below and amd-sddm-handoff-diagnosis.md.)
# Resolution happens at build time via repoquery (versions are never
# hardcoded); every step fails closed. All other gates are unchanged, and the
# main Tessel transaction above was already proven to leave the protected
# gaming/core snapshot untouched (before == after), so the delta proven here
# is exactly this ADD and nothing else.
# --- gaming-stack ADD: build-time repoquery resolution (fixture-tested) ---
amd_add_specs=(gamemode.x86_64 gamemode.i686 steamos-manager.x86_64)
# steamos-manager resolves only from the Terra repo (present but disabled on
# the base; declared in variants/amd.json gaming_add_repos). Terra is enabled
# for that package's resolution and install transaction only — never persisted,
# and never used for the other ADD specs (they resolve from the base's enabled
# Fedora repos, exactly as proven in the disposable-container dry run).
terra_add_specs=(steamos-manager.x86_64)
repoquery_cmd=(dnf5 repoquery)
if command -v repoquery >/dev/null 2>&1; then
    repoquery_cmd=(repoquery)
fi
for spec in "${amd_add_specs[@]}"; do
    pkg=${spec%.*}
    query=("${repoquery_cmd[@]}")
    if [[ " ${terra_add_specs[*]} " == *" $spec "* ]]; then
        query+=(--enablerepo=terra)
    fi
    # The \n in the query format is required: dnf5 repoquery --qf concatenates
    # multiple results without separators unless the format ends in \n, which
    # would break the exact-line match below (verified against real dnf5).
    if ! "${query[@]}" --qf '%{name}.%{arch}\n' "$pkg" 2>/dev/null | grep -qxF "$spec"; then
        echo "AMD gaming-track ADD gate: repoquery cannot resolve required package $spec on this base." >&2
        echo "The ADD list is declared in variants/amd.json (gaming_add_packages," >&2
        echo "gaming_add_repos); fix the repo layout or change the declaration via" >&2
        echo "a reviewed change." >&2
        exit 1
    fi
done
echo "AMD gaming-track ADD: repoquery resolved: ${amd_add_specs[*]}"
# --- end gaming-stack ADD resolution ---
# Install exactly the declared set with weak dependencies disabled, so the
# protected snapshot delta equals the declared set exactly (transaction flags
# proven in the disposable-container dry run on the approved base): the main
# set from the enabled Fedora repos, steamos-manager from Terra in its own
# transaction so Terra never serves the other specs.
dnf5 -y --setopt=install_weak_deps=False install gamemode.x86_64 gamemode.i686
dnf5 -y --enablerepo=terra --setopt=install_weak_deps=False install steamos-manager.x86_64
# Post-install proof, every declared package/arch, logged (fail-closed: rpm -q
# exits non-zero if any declared package/arch is missing; command -v proves
# gamemoderun; the capability query proves the steamos-manager Provides):
rpm -q gamemode.x86_64 gamemode.i686 steamos-manager.x86_64
command -v gamemoderun
rpm -q --whatprovides steamos-manager
echo "AMD gaming-track ADD: post-install rpm -q proof passed for the declared set (${amd_add_specs[*]}); gamemoderun at $(command -v gamemoderun)"
# The ADD must change the protected core/gaming snapshot by EXACTLY the
# declared set — nothing more, nothing less, zero removals (fail-closed):
snapshot_after_add=$(snapshot)
expected_add_delta=$(rpm -q --qf '%{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' "${amd_add_specs[@]}" | sort)
actual_add_delta=$(comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$snapshot_after_add"))
actual_add_removals=$(comm -23 <(printf '%s\n' "$before") <(printf '%s\n' "$snapshot_after_add"))
if [[ -n "$actual_add_removals" || "$actual_add_delta" != "$expected_add_delta" ]]; then
    echo "AMD gaming-track ADD gate: the ADD transaction changed the protected snapshot beyond the declared ADD set." >&2
    diff -u <(printf '%s\n' "$expected_add_delta") <(printf '%s\n' "$actual_add_delta") || :
    echo "unexpected removals: $actual_add_removals" >&2
    exit 1
fi
echo "AMD gaming-track ADD: protected snapshot delta == declared ADD set exactly (${amd_add_specs[*]})"

desktop_after=$(desktop_snapshot)
removed_desktop=$(comm -23 <(printf '%s\n' "$desktop_before") <(printf '%s\n' "$desktop_after"))
if [[ -n "$removed_desktop" ]]; then
    printf 'Existing %s desktop packages removed or replaced:\n%s\n' "$base_desktop" "$removed_desktop" >&2
    exit 1
fi
test -f "/usr/share/wayland-sessions/$fallback"

# Upstream tessel-login preserves other display managers; keep the Tessel-native
# greetd stack disabled so the base's plasmalogin DM wins in the composed image,
# including if greetd was enabled by a scriptlet.
systemctl --no-reload disable tessel-login.service greetd.service
# Display-manager assertion (user-approved revert 2026-12-25): the AMD variant
# KEEPS the base's plasmalogin DM. The earlier sddm switch was reverted after
# the logout/greeter handoff failure documented in amd-sddm-handoff-diagnosis.md
# (on this base sddm's only greeter path is kwin_wayland — the base ships no
# Xorg, so no x11 fallback exists). No symlink is written: assert the base
# state instead, fail loud on any deviation. The NVIDIA variant also keeps
# plasmalogin. No-clobber guard: only the known base DM target is accepted;
# anything else fails loud for maintainer review.
dm_link=/etc/systemd/system/display-manager.service
dm_current=$(readlink "$dm_link" || true)
case "$dm_current" in
    */plasmalogin.service) ;;
    *)
        echo "AMD display-manager gate: unexpected display-manager target: ${dm_current:-<none>}" >&2
        echo "Expected the base plasmalogin.service target (sddm switch reverted" >&2
        echo "2026-12-25); inspect the base image before changing this guard via" >&2
        echo "a reviewed change." >&2
        exit 1
        ;;
esac
test "$(readlink "$dm_link")" = /usr/lib/systemd/system/plasmalogin.service
test -f /usr/lib/systemd/system/plasmalogin.service
# plasmalogin must be enabled (base default) and not masked or overridden:
[[ "$(systemctl is-enabled plasmalogin.service 2>/dev/null)" == enabled ]] || {
    echo "AMD display-manager gate: plasmalogin.service is not enabled on this base." >&2
    exit 1
}
[[ ! -e /etc/systemd/system/plasmalogin.service ]] || {
    echo "AMD display-manager gate: unexpected /etc/systemd/system/plasmalogin.service override or mask." >&2
    exit 1
}
echo "AMD display-manager: base plasmalogin retained ($(readlink "$dm_link")), enabled, not masked (sddm switch reverted 2026-12-25)"

# Greeter branding payload (shared from the nvidia-open overlay, user-approved
# 2026-12-25 revert): Containerfile.amd copies
# system_files/amd/usr/lib/plasmalogin/defaults.conf — a byte-identical,
# hash-pinned copy of the canonical system_files/nvidia-open overlay file
# (divergence between the two copies is test-locked) — to
# /usr/lib/plasmalogin/defaults.conf. plasmalogin 6.8.3 reads WallpaperPluginId,
# not Bazzite's legacy WallpaperPlugin key.
# Wallpaper repoint (fix/bazzite-ification, 2026-12-25): Image/PreviewImage now
# point DIRECTLY at file:///usr/share/wallpapers/convergence.jxl — probe-verified
# present with identical hash c30e7061f6667cffeb2266f0b7e17e92bb19453952883135861eada001f2bd83
# on the 45.20261125 AMD base, the 45.20261221 AMD base, and the nvidia-open
# image — instead of /usr/share/backgrounds/default.jxl, which exists on NEITHER
# AMD base (the nvidia-open installer restores that symlink on its own base;
# see variants/amd.json open gate greeter-branding-wallpaper-symlinks and
# docs/AMD.md). No base-state symlink modification is needed on AMD anymore.
visual_defaults=/usr/lib/plasmalogin/defaults.conf
test -f "$visual_defaults" || {
    echo "Missing greeter branding payload: $visual_defaults" >&2
    exit 1
}
sha256sum -c - <<'BRANDING_HASHES'
8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1  /usr/lib/plasmalogin/defaults.conf
BRANDING_HASHES
grep -qxF 'WallpaperPluginId=org.kde.image' "$visual_defaults"
grep -qxF 'Image=file:///usr/share/wallpapers/convergence.jxl' "$visual_defaults"
grep -qxF 'PreviewImage=file:///usr/share/wallpapers/convergence.jxl' "$visual_defaults"
if grep -qxF 'WallpaperPlugin=org.kde.image' "$visual_defaults"; then
    echo "Unexpected legacy plasmalogin WallpaperPlugin key" >&2
    exit 1
fi
# The referenced wallpaper must exist in the composed image (fail-closed):
wallpaper=/usr/share/wallpapers/convergence.jxl
test -f "$wallpaper"
grep -qxF 'c30e7061f6667cffeb2266f0b7e17e92bb19453952883135861eada001f2bd83  '"$wallpaper" <(sha256sum "$wallpaper")
echo "AMD greeter branding: plasmalogin defaults.conf present, SHA256 verified, wallpaper path exists (shared with the nvidia-open overlay)"

# Fish vendor greeting/prompt (AMD branding share, fix/bazzite-ification
# 2026-12-25): the approved AMD base 45.20261221 ships Bazzite's
# fish_greeting.fish / fish_prompt.fish natively in
# /usr/share/fish/vendor_functions.d/ (probe-verified, unowned base files,
# hashes identical to the nvidia-open overlay copies). Verify presence and
# exact hash fail-closed instead of copying: on any base that does not ship
# them the build stops loudly instead of silently losing the greeting/prompt.
fish_vendor=/usr/share/fish/vendor_functions.d
for payload in "$fish_vendor/fish_greeting.fish" "$fish_vendor/fish_prompt.fish"; do
    if [[ ! -f "$payload" ]]; then
        echo "Missing fish vendor payload on this base: $payload" >&2
        echo "The approved AMD base ships Bazzite's fish greeting/prompt natively;" >&2
        echo "choose a base that ships them or add a reviewed shared payload copy." >&2
        exit 1
    fi
done
sha256sum -c - <<'FISH_HASHES'
0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14  /usr/share/fish/vendor_functions.d/fish_greeting.fish
ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f  /usr/share/fish/vendor_functions.d/fish_prompt.fish
FISH_HASHES
echo "AMD fish branding: vendor greeting/prompt present on base, SHA256 verified (native on 45.20261221)"

# Change only the selected base's first-boot desktop target. Keep the other
# branch, the gamescope session, and original desktop session files intact.
autologin=/usr/libexec/bazzite-autologin
test -f "$autologin"
old="SESSION=\"$fallback\""
if [[ "$(grep -Fc "$old" "$autologin")" != 1 ]]; then
    echo "Bazzite autologin helper changed; inspect before publishing." >&2; exit 1
fi
sed -i "s/SESSION=\"${fallback%.desktop}\\.desktop\"/SESSION=\"tessel.desktop\"/" "$autologin"
grep -Fq 'SESSION="tessel.desktop"' "$autologin"
if grep -Fq "$old" "$autologin"; then
    echo "Original default session was not replaced." >&2; exit 1
fi
bash -n "$autologin"

# Bazzite's first-user setup and legacy Steam compatibility helper also
# hardcode the base desktop. They can override Tessel after the vendor default
# is applied, during first boot or when Steam switches to Desktop Mode. Change
# only the selected base's assignment and validate both files before writing
# either one, so an upstream layout change fails the image build safely.
user_setup=/usr/libexec/bazzite-user-setup
session_select=/usr/libexec/os-session-select
test -f "$user_setup"
test -f "$session_select"
python3 - "$user_setup" "$session_select" "$fallback" <<'PYSESSION'
import pathlib
import sys

fallback = sys.argv[3]
updates = []
for filename, variable in (
    (sys.argv[1], "DEFAULT_DESKTOP_SESSION"),
    (sys.argv[2], "desktop_session"),
):
    path = pathlib.Path(filename)
    text = path.read_text()
    old = f'{variable}="{fallback}"'
    new = f'{variable}="tessel.desktop"'
    assert text.count(old) == 1, f"Unexpected {variable} assignment in {path}"
    updates.append((path, text.replace(old, new, 1)))
for path, text in updates:
    path.write_text(text)
PYSESSION
for helper in "$user_setup" "$session_select"; do
    bash -n "$helper"
done
grep -Fq 'DEFAULT_DESKTOP_SESSION="tessel.desktop"' "$user_setup"
grep -Fq 'desktop_session="tessel.desktop"' "$session_select"
if grep -Fq "DEFAULT_DESKTOP_SESSION=\"$fallback\"" "$user_setup" ||
    grep -Fq "desktop_session=\"$fallback\"" "$session_select"; then
    echo "Original desktop session is still selected in a Bazzite helper." >&2
    exit 1
fi

# The actual factory default used by SteamOS Manager is also configured in
# platform.toml. On this base the file arrives freshly installed from the
# steamos-manager package (the base ships no vendor platform.toml), so no
# pre-existing configuration is overwritten; the installer already sets Tessel
# as the default desktop in the Bazzite helpers above. Policy (user-approved
# 2026-12-25, option a): guarded, idempotent, fail-closed — parse with tomllib
# before and after writing; post-write assertion session.desktop ==
# "tessel.desktop". Four cases:
#   1. no [session] section, or a section without a desktop key -> ADD
#      desktop = "tessel.desktop" (append a new [session] section at end of
#      file if the section is absent; insert the key within the existing
#      section otherwise), preserving every other setting byte-for-byte;
#   2. desktop present with the fallback value -> replace exactly that one
#      assignment (existing guarded path, count must be exactly 1);
#   3. desktop already "tessel.desktop" -> idempotent, no write, logged;
#   4. any other value -> FAIL LOUD with the unexpected value, no write.
platform=/usr/share/steamos-manager/platform.toml
python3 - "$platform" "$fallback" <<'PYCONF'
import pathlib, re, sys, tomllib

p = pathlib.Path(sys.argv[1])
old = sys.argv[2]
s = p.read_text()
data = tomllib.loads(s)  # parse before: invalid TOML fails loud here
session = data.get("session")
desktop = session.get("desktop") if isinstance(session, dict) else None

if desktop == "tessel.desktop":
    # case 3 — idempotent: already Tessel, no write needed
    print("platform.toml: session.desktop already tessel.desktop (idempotent; no write)")
    sys.exit(0)
if desktop is not None and desktop != old:
    # case 4 — unexpected value: fail loud, do not write
    print(f"platform.toml gate: unexpected session.desktop value {desktop!r} "
          f"(expected {old!r} or 'tessel.desktop'); refusing to write", file=sys.stderr)
    sys.exit(1)

if desktop == old:
    # case 2 — guarded replace of exactly that one assignment (the match
    # excludes the line's trailing newline, so the replacement must too:
    # byte-for-byte preservation apart from the targeted value change)
    pat = r'^desktop\s*=\s*"' + re.escape(old) + r'"\s*$'
    s2, count = re.subn(pat, 'desktop = "tessel.desktop"', s, flags=re.M)
    if count != 1:
        print(f"platform.toml gate: expected exactly one {old!r} assignment, "
              f"found {count}; refusing to write", file=sys.stderr)
        sys.exit(1)
elif isinstance(session, dict):
    # case 1a — [session] section exists without a desktop key: insert the key
    # within the existing section, immediately after its header line
    m = re.search(r'^\s*\[\s*session\s*\][^\n]*\n', s, flags=re.M)
    if not m:
        print("platform.toml gate: [session] section parsed but its header line "
              "was not found; refusing to write", file=sys.stderr)
        sys.exit(1)
    s2 = s[:m.end()] + 'desktop = "tessel.desktop"\n' + s[m.end():]
else:
    # case 1b — no [session] section: append a new one at end of file
    s2 = s if s.endswith("\n") else s + "\n"
    s2 += '[session]\ndesktop = "tessel.desktop"\n'

# parse the new text before writing, then write and re-parse the on-disk file:
# post-write assertion data["session"]["desktop"] == "tessel.desktop"
data2 = tomllib.loads(s2)
assert data2["session"]["desktop"] == "tessel.desktop", "post-edit parse check failed"
p.write_text(s2)
data3 = tomllib.loads(p.read_text())
assert data3["session"]["desktop"] == "tessel.desktop", "post-write verification failed"
print("platform.toml: session.desktop set to tessel.desktop (all other settings preserved)")
PYCONF
# Any persistent system configuration in /etc from a rebase can override
# vendor defaults. The user service sets SteamOS Manager's actual desktop
# selection behind the DBus API on each session-manager start.
test -f /usr/share/wayland-sessions/tessel.desktop
grep -q '^Exec=/usr/lib/tessel/tessel-session-launch$' /usr/share/wayland-sessions/tessel.desktop
test -x /usr/lib/tessel/tessel-session-launch
test -x /usr/bin/steamosctl
test -x /usr/bin/return-to-gamemode
test -x /usr/libexec/bazzite-tessel-return-to-gamemode
bash -n /usr/libexec/bazzite-tessel-return-to-gamemode
grep -Fq set-default-desktop-session <<<"$(/usr/bin/steamosctl --help)"
test -f /usr/lib/systemd/user/steamos-manager.service || {
    echo "SteamOS Manager user service not found; inspect its unit name." >&2; exit 1;
}
mkdir -p /usr/lib/systemd/user/steamos-manager.service.wants
ln -sfn ../bazzite-tessel-default-session.service /usr/lib/systemd/user/steamos-manager.service.wants/bazzite-tessel-default-session.service
test -L /usr/lib/systemd/user/steamos-manager.service.wants/bazzite-tessel-default-session.service
# First experiment retains KDE or GNOME as fallback. Do not remove shared GTK,
# portal, authentication or desktop components until switching has been tested.
rpm -q tessel-meta tessel-session-startup tessel-wc xdg-desktop-portal-tessel
# Packages may create system accounts in /etc during their RPM scriptlets.
# Carry only new accounts into /usr/lib/{passwd,group}, preserving every
# pre-existing /etc entry. This follows Bazzite's nss-altfiles arrangement.
python3 - "$accounts_before" <<'PYACCOUNTS'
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

# --- Shared GTK4 background-effects fix (inherited from the shared core) ------
# Session-wide GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1 via the
# shared /etc/environment.d payload (copied by Containerfile.amd from
# system_files/etc/) plus the guarded, idempotent, fail-closed /etc/environment
# append and the skel colors.css placeholder — all implemented once in
# scripts/lib/tessel-common.sh so both variants inherit the proven fix.
# Root cause and evidence: docs/VARIANTS.md and docs/BACKGROUND-EFFECTS.md.
tessel_gtk4_background_effects_fix

# --- Image identity regeneration (fix/bazzite-ification, 2026-12-25) ---------
# Stop reporting as the base: regenerate image-info.json + the identifying
# os-release fields via the shared library (mirrors upstream
# build_files/image-info.sh). Proposed strings are flagged for user
# confirmation in docs/VARIANTS.md and the fix-branch report. The commit comes
# from the consumed RPM artifact (same file the NVIDIA installer reads).
built_commit=$(tr -d '[:space:]' < /run/tessel-rpms/tessel-commit.txt)
[[ "$built_commit" =~ ^[0-9a-f]{40}$ ]] || {
    echo "AMD identity gate: tessel-commit.txt is not 40-hex: $built_commit" >&2
    exit 1
}
tessel_image_identity "amd" "$built_commit"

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
