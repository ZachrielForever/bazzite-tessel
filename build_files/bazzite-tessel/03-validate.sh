#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Tessel validation failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${TESSEL_PROOF_MODE}" == "bring-up" ]] || {
    echo "No-fallback proof mode requires a reviewed package manifest" >&2; exit 1;
}
metadata=/usr/share/ublue-os/tessel
test "$(cat "$metadata/tessel-commit.txt")" = "${TESSEL_COMMIT}"
test "$(cat "$metadata/session-mode.txt")" = "${TESSEL_SESSION_MODE}"
test "$(cat "$metadata/proof-mode.txt")" = "${TESSEL_PROOF_MODE}"
test -s "$metadata/artifact.json"
test -s "$metadata/rpm-before.txt"
test -s "$metadata/rpm-after.txt"
test ! -e /usr/lib/systemd/user/bazzite-tessel-default-session.service
test ! -e /usr/lib/systemd/user/steamos-manager.service.wants/bazzite-tessel-default-session.service
test ! -e /etc/xdg/autostart/bazzite-desktop-bootstrap.desktop
test ! -e /etc/sddm.conf.d/zzt-steamos-temp-login.conf
test "$(basename "$(readlink /etc/systemd/system/display-manager.service)")" = sddm.service

inventory_dir() {
    local label="$1" directory="$2"
    echo "[$label]"
    if [[ -d "$directory" ]]; then
        find "$directory" -mindepth 1 -maxdepth 1 -printf '%y %f\n' | sort
    fi
}

validate_session_allowlist() {
    local directory file name
    for directory in /usr/share/wayland-sessions /usr/share/xsessions; do
        [[ -d "$directory" ]] || continue
        while IFS= read -r -d '' file; do
            name=${file##*/}
            [[ -f "$file" && ! -L "$file" ]] || {
                echo "Session entry is not a regular file: $file" >&2; exit 1;
            }
            # plasma.desktop is temporary bring-up scaffolding from the pinned
            # Kinoite base. The final no-fallback manifest must remove it.
            case "${TESSEL_SESSION_MODE}:${name}" in
                deck:tessel.desktop|deck:gamescope-session-ogui-steam.desktop|deck:gamescope-session-steam.desktop|deck:plasma.desktop|desktop:tessel.desktop|desktop:plasma.desktop) ;;
                *)
                    echo "Unapproved ${TESSEL_SESSION_MODE} session entry: $file" >&2
                    exit 1
                    ;;
            esac
        done < <(find "$directory" -mindepth 1 -maxdepth 1 -name '*.desktop' -print0)
    done
}

validate_nvidia_game_mode_units() {
    local scope unit root target unwanted
    for scope in system user; do
        for unit in \
            steamos-manager.service \
            steamos-manager-session-cleanup.service \
            steamos-manager-configure-cecd.service \
            gamemode-news-hook.service \
            gamescope-session-plus@.service \
            gamescope-session-plus@steam.service \
            gamescope-session-plus@ogui-steam.service; do
            if [[ -f "/usr/lib/systemd/$scope/$unit" ]]; then
                target=$(readlink "/etc/systemd/$scope/$unit" 2>/dev/null || true)
                [[ "$target" == /dev/null ]] || {
                    echo "NVIDIA Game Mode unit is not masked: $scope/$unit" >&2
                    exit 1
                }
            fi
            for root in "/etc/systemd/$scope" "/usr/lib/systemd/$scope"; do
                [[ -d "$root" ]] || continue
                unwanted=$(find "$root" -type l \( \
                    -path "*.wants/$unit" -o -path "*.requires/$unit" \
                    \) -print -quit)
                [[ -z "$unwanted" ]] || {
                    echo "NVIDIA Game Mode enablement remains: $unwanted" >&2
                    exit 1
                }
            done
        done
    done
}

{
    inventory_dir wayland-sessions /usr/share/wayland-sessions
    inventory_dir xsessions /usr/share/xsessions
    inventory_dir portals /usr/share/xdg-desktop-portal/portals
    inventory_dir portal-config /usr/share/xdg-desktop-portal
    echo "[display-manager]"
    readlink /etc/systemd/system/display-manager.service
} > "$metadata/session-inventory.txt"

validate_session_allowlist

case "${TESSEL_SESSION_MODE}" in
    deck)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]] || {
            echo "Deck validation requires the bazzite-tessel-mesa identity" >&2; exit 1;
        }
        test -f /usr/share/wayland-sessions/tessel.desktop
        test -f /usr/share/wayland-sessions/gamescope-session-ogui-steam.desktop
        test -f /usr/share/wayland-sessions/gamescope-session-steam.desktop
        test -f /usr/share/gamescope-session-plus/sessions.d/steam
        test -L /etc/systemd/system/display-manager.service.requires/bazzite-autologin.service
        test ! -e /etc/sddm.conf.d/zz-tessel-autologin.conf
        test -x /usr/libexec/bazzite-tessel-return-to-gamemode
        test -x /usr/bin/return-to-gamemode
        python3 - /usr/share/steamos-manager/platform.toml <<'PY'
import sys
import tomllib

with open(sys.argv[1], "rb") as stream:
    config = tomllib.load(stream)
if config.get("session", {}).get("desktop") != "tessel.desktop":
    raise SystemExit("Mesa SteamOS Manager default is not Tessel")
PY
        ;;
    desktop)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]] || {
            echo "Desktop validation requires the bazzite-tessel-nvidia-open identity" >&2; exit 1;
        }
        test -f /usr/share/wayland-sessions/tessel.desktop
        test -x /usr/libexec/bazzite-tessel-autologin
        test -L /etc/systemd/system/display-manager.service.requires/bazzite-tessel-autologin.service
        test ! -e /etc/sddm.conf.d/zz-bazzite-autologin.conf
        test ! -e /etc/sddm.conf.d/zz-holo-autologin.conf
        for forbidden in \
            /usr/share/wayland-sessions/gamescope-session-steam.desktop \
            /usr/share/wayland-sessions/gamescope-session-ogui-steam.desktop \
            /usr/share/steamos-manager/platform.toml \
            /usr/libexec/os-session-select \
            /usr/libexec/bazzite-autologin \
            /usr/bin/return-to-gamemode \
            /usr/libexec/bazzite-tessel-return-to-gamemode \
            /etc/skel/Desktop/Return.desktop \
            /etc/skel/.config/autostart/steam.desktop \
            /etc/xdg/autostart/steam.desktop; do
            test ! -e "$forbidden" || {
                echo "NVIDIA desktop-only image contains Game Mode pairing: $forbidden" >&2
                exit 1
            }
        done
        validate_nvidia_game_mode_units
        nvidia_module=$(find /usr/lib/modules -type f -name 'nvidia.ko*' -print -quit)
        nvidia_uvm_module=$(find /usr/lib/modules -type f -name 'nvidia-uvm.ko*' -print -quit)
        [[ -n "$nvidia_module" && -n "$nvidia_uvm_module" ]] || {
            echo "NVIDIA Open kernel modules were not found" >&2; exit 1;
        }
        printf '%s\n%s\n' "$nvidia_module" "$nvidia_uvm_module" > "$metadata/nvidia-modules.txt"
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2
        exit 1
        ;;
esac

cat > "$metadata/validation.txt" <<EOF
status=static-bring-up-checks-passed
image=${IMAGE_NAME}
mode=${TESSEL_SESSION_MODE}
proof=${TESSEL_PROOF_MODE}
tessel_commit=${TESSEL_COMMIT}
runtime_validation=pending
no_fallback_package_manifest=pending
publication=disabled
EOF
cat "$metadata/validation.txt"
