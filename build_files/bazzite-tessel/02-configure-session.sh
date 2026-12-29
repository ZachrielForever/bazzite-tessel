#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Tessel session configuration failed at line $LINENO: $BASH_COMMAND" >&2' ERR

session=/usr/share/wayland-sessions/tessel.desktop
test -f "$session"
test ! -L "$session"
python3 - "$session" <<'PY'
from pathlib import Path
import sys

lines = Path(sys.argv[1]).read_text().splitlines()
exec_lines = [line for line in lines if line.startswith("Exec=")]
if exec_lines != ["Exec=/usr/lib/tessel/tessel-session-launch"]:
    raise SystemExit(f"Unexpected Tessel session Exec entries: {exec_lines!r}")
PY
test -x /usr/lib/tessel/tessel-session-launch
rpm -q xdg-desktop-portal-gtk xdg-desktop-portal-tessel tessel-auth tessel-keyring

# Remove the retired session-resetting service and the KDE/GNOME display
# bootstrap; neither may override Tessel's saved session or display setup.
rm -f \
    /usr/lib/systemd/user/bazzite-tessel-default-session.service \
    /usr/lib/systemd/user/steamos-manager.service.wants/bazzite-tessel-default-session.service \
    /etc/xdg/autostart/bazzite-desktop-bootstrap.desktop \
    /etc/sddm.conf.d/zzt-steamos-temp-login.conf

# Tessel's packages can enable greetd through scriptlets. SDDM is the explicit
# bring-up display manager for both variants; normalize it after the last DNF
# transaction and fail closed if the alias did not change.
systemctl --no-reload disable tessel-login.service greetd.service
systemctl --no-reload enable --force sddm.service
test "$(basename "$(readlink /etc/systemd/system/display-manager.service)")" = sddm.service

case "${TESSEL_SESSION_MODE}" in
    deck)
        for command in gamescope steamosctl return-to-gamemode; do
            command -v "$command"
        done
        rpm -q --whatprovides steamos-manager
        test -x /usr/libexec/bazzite-tessel-return-to-gamemode
        test -f /usr/share/applications/bazzite-tessel-return-to-game-mode.desktop
        test -x /usr/libexec/bazzite-autologin
        test -x /usr/libexec/os-session-select
        bash -n /usr/libexec/bazzite-autologin
        bash -n /usr/libexec/os-session-select
        bash -n /usr/libexec/bazzite-tessel-return-to-gamemode

        python3 /ctx/bazzite-tessel/session_config.py \
            platform /usr/share/steamos-manager/platform.toml plasma.desktop
        grep -Fq 'desktop = "tessel.desktop"' /usr/share/steamos-manager/platform.toml
        grep -Fq 'bazzite-tessel-mesa' /usr/libexec/bazzite-autologin
        grep -Fq 'bazzite-tessel-mesa' /usr/libexec/os-session-select
        rm -f /etc/sddm.conf.d/zz-tessel-autologin.conf
        systemctl --no-reload enable --force bazzite-autologin.service
        test -L /etc/systemd/system/display-manager.service.requires/bazzite-autologin.service
        ;;
    desktop)
        test -x /usr/libexec/bazzite-tessel-autologin
        test -f /usr/lib/systemd/system/bazzite-tessel-autologin.service
        bash -n /usr/libexec/bazzite-tessel-autologin

        # Remove explicit Game Mode pairing files without wildcard package
        # removal. Whether unused gaming binaries remain is a separate manifest
        # decision; no Game Mode session or SteamOS Manager hook may remain.
        rm -f \
            /usr/share/wayland-sessions/gamescope-session-steam.desktop \
            /usr/share/wayland-sessions/gamescope-session-ogui-steam.desktop \
            /usr/share/steamos-manager/platform.toml \
            /usr/libexec/os-session-select \
            /usr/libexec/bazzite-autologin \
            /usr/bin/return-to-gamemode \
            /etc/skel/Desktop/Return.desktop \
            /usr/share/applications/bazzite-tessel-return-to-game-mode.desktop \
            /usr/libexec/bazzite-tessel-return-to-gamemode \
            /etc/skel/.config/autostart/steam.desktop \
            /etc/xdg/autostart/steam.desktop \
            /usr/lib/sddm/sddm.conf.d/holo.conf \
            /usr/share/polkit-1/rules.d/bazzite-autologin.rules
        if [[ -f /usr/lib/systemd/system/bazzite-autologin.service || -f /etc/systemd/system/bazzite-autologin.service ]]; then
            systemctl --no-reload disable bazzite-autologin.service
        fi
        for unit in \
            steamos-manager.service \
            steamos-manager-session-cleanup.service \
            steamos-manager-configure-cecd.service \
            gamemode-news-hook.service \
            gamescope-session-plus@.service \
            gamescope-session-plus@steam.service \
            gamescope-session-plus@ogui-steam.service; do
            if [[ -f "/usr/lib/systemd/system/$unit" || -f "/etc/systemd/system/$unit" ]]; then
                systemctl --no-reload disable "$unit"
                systemctl --no-reload mask "$unit"
            fi
            if [[ -f "/usr/lib/systemd/user/$unit" || -f "/etc/systemd/user/$unit" ]]; then
                systemctl --global --no-reload disable "$unit"
                systemctl --global --no-reload mask "$unit"
            fi
        done
        # Instance want links can exist without a concrete instance unit file.
        for scope in system user; do
            for root in "/etc/systemd/$scope" "/usr/lib/systemd/$scope"; do
                [[ -d "$root" ]] || continue
                find "$root" -type l -path '*.wants/gamescope-session-plus@ogui-steam.service' -delete
                find "$root" -type l -path '*.wants/gamescope-session-plus@steam.service' -delete
            done
        done
        rm -f \
            /etc/sddm.conf.d/zz-bazzite-autologin.conf \
            /etc/sddm.conf.d/zz-holo-autologin.conf
        systemctl --no-reload enable --force bazzite-tessel-autologin.service
        test -L /etc/systemd/system/display-manager.service.requires/bazzite-tessel-autologin.service
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2
        exit 1
        ;;
esac

test "$(basename "$(readlink /etc/systemd/system/display-manager.service)")" = sddm.service
