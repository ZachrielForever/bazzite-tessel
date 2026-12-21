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
        awk '$1 ~ /^(kernel($|-)|mesa($|-)|gamescope($|-)|steam($|-)|steamos-manager($|-)|sddm($|-)|inputplumber($|-)|powerstation($|-)|bootc($|-)|rpm-ostree($|-))/ {print $2}' | sort
}
before=$(snapshot)
(cd /run/tessel-rpms; sha256sum -c SHA256SUMS)
shopt -s nullglob
packages=(/run/tessel-rpms/*.rpm)
(( ${#packages[@]} > 20 )) || exit 1
# Only unsigned local, CI-built RPMs are exempted. Repository verification
# remains unchanged; do not use --nogpgcheck or import the Nobara repositories.
dnf5 -y --setopt=localpkg_gpgcheck=0 --setopt=install_weak_deps=False \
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
# Any persistent system configuration in /etc from a rebase can override
# vendor defaults. The user service sets SteamOS Manager's actual desktop
# selection behind the DBus API on each session-manager start.
test -f /usr/share/wayland-sessions/tessel.desktop
grep -q '^Exec=/usr/lib/tessel/tessel-session-launch$' /usr/share/wayland-sessions/tessel.desktop
test -x /usr/lib/tessel/tessel-session-launch
test -x /usr/bin/steamosctl
test -x /usr/bin/return-to-gamemode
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
dnf5 clean all
