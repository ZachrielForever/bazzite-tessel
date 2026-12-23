#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Image integration failed at line $LINENO: $BASH_COMMAND" >&2' ERR
fedora_version="${1:-45}"
base_desktop="${2:-kde}"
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
# Confirm that we're modifying the expected Deck image, rather than creating a new OS.
for p in sddm steam; do rpm -q "$p"; done
# Bazzite F45 currently ships steamos-manager-powerstation, which Provides
# steamos-manager. Query the capability, not the old RPM name.
rpm -q --whatprovides steamos-manager
command -v gamescope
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
snapshot() {
    rpm -qa --qf '%{NAME} %{NAME}-%{VERSION}-%{RELEASE}.%{ARCH}\n' |
        awk '$1 ~ /^(kernel($|-)|mesa($|-)|libdrm($|-)|libinput($|-)|pipewire($|-)|wireplumber($|-)|gamescope($|-)|steam($|-)|steamos-manager($|-)|sddm($|-)|inputplumber($|-)|powerstation($|-)|bootc($|-)|rpm-ostree($|-))/ {print $2}' | sort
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

desktop_after=$(desktop_snapshot)
removed_desktop=$(comm -23 <(printf '%s\n' "$desktop_before") <(printf '%s\n' "$desktop_after"))
if [[ -n "$removed_desktop" ]]; then
    printf 'Existing %s desktop packages removed or replaced:\n%s\n' "$base_desktop" "$removed_desktop" >&2
    exit 1
fi
test -f "/usr/share/wayland-sessions/$fallback"

# Upstream tessel-login preserves other display managers; explicitly ensure
# SDDM wins in the composed image, including if greetd was enabled by a scriptlet.
systemctl --no-reload disable tessel-login.service greetd.service
systemctl --no-reload enable --force sddm.service
test "$(basename "$(readlink /etc/systemd/system/display-manager.service)")" = sddm.service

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
# Bazzite's vendor platform.toml. Preserve all other manager settings.
platform=/usr/share/steamos-manager/platform.toml
python3 - "$platform" "$fallback" <<'PYCONF'
import pathlib, re, sys, tomllib
p = pathlib.Path(sys.argv[1])
old = sys.argv[2]
s = p.read_text()
assert tomllib.loads(s)["session"]["desktop"] == old, "Unexpected SteamOS Manager desktop default"
pat = r'^desktop\s*=\s*"' + re.escape(old) + r'"\s*$'
s, count = re.subn(pat, 'desktop = "tessel.desktop"\n', s, flags=re.M)
assert count == 1 and tomllib.loads(s)["session"]["desktop"] == "tessel.desktop"
p.write_text(s)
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
