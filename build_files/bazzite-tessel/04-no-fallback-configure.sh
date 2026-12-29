#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "No-fallback session configuration failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${TESSEL_PROOF_MODE}" == "no-fallback-static" ]]
metadata=/usr/share/ublue-os/tessel
appearance_phase=${1:-initial}
case "$appearance_phase" in initial|post-cleanup) ;; *)
    echo "Unknown appearance migration phase: $appearance_phase" >&2
    exit 1
    ;;
esac
mkdir -p "$metadata"
cleanup_log="$metadata/no-fallback-file-cleanup.txt"
printf 'pass=configure\n' >> "$cleanup_log"

case "${TESSEL_SESSION_MODE}" in
    deck)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]]
        allowed_sessions='tessel,gamescope-session-ogui-steam,gamescope-session-steam'
        ;;
    desktop)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]]
        allowed_sessions='tessel'
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2
        exit 1
        ;;
esac

for executable in \
    /usr/lib/tessel/tessel-start-greeter \
    /usr/lib/tessel/tessel-start-session \
    /usr/lib/tessel/tessel-session-launch \
    /usr/lib/tessel/tessel-session-transition \
    /usr/lib/tessel/tessel-login-helper \
    /usr/libexec/bazzite-tessel-greeter \
    /usr/libexec/bazzite-tessel-greetd-config \
    /usr/libexec/bazzite-tessel-initial-session \
    /usr/libexec/bazzite-tessel-session-choice \
    /usr/libexec/bazzite-tessel-start-greeter \
    /usr/bin/kde-ptyxis \
    /usr/libexec/sunshine-start-vmon \
    /usr/libexec/sunshine-stop-vmon \
    /usr/bin/steamos-add-to-steam; do
    test -x "$executable"
done
test -f /usr/share/wayland-sessions/tessel.desktop
test -f /usr/share/xdg-terminal-exec/tessel-xdg-terminals.list
test -f /usr/share/xdg-terminal-exec/wlroots-xdg-terminals.list
test -f /etc/pam.d/bazzite-tessel-login
test -f /usr/lib/systemd/system/tessel-login.service
test -f /usr/lib/systemd/system/bazzite-tessel-greetd-config.service

owner_for() {
    local file="$1"
    /usr/bin/rpm -qf --qf '%{NAME}\n' "$file" 2>/dev/null \
        | /usr/bin/sed -n '/^[A-Za-z0-9][A-Za-z0-9+_.~-]*$/p' || true
}

assert_owner() {
    local file="$1" expected="$2" owner
    owner=$(owner_for "$file")
    [[ "$owner" == "$expected" ]] || {
        echo "Intentional override owner mismatch for $file: expected $expected, got ${owner:-unowned}" >&2
        exit 1
    }
    printf 'override\t%s\t%s\n' "$file" "$owner" >> "$cleanup_log"
}

remove_file() {
    local file="$1" expected_owner="${2:-}" owner
    [[ -e "$file" || -L "$file" ]] || return 0
    if [[ -d "$file" && ! -L "$file" ]]; then
        echo "Refusing to recursively remove unexpected directory: $file" >&2
        exit 1
    fi
    owner=$(owner_for "$file")
    case "$expected_owner" in
        '*') ;;
        '') [[ -z "$owner" ]] || {
            echo "Unexpected retained RPM owner for $file: $owner" >&2
            exit 1
        } ;;
        *) [[ "$owner" == "$expected_owner" ]] || {
            echo "Owner mismatch for $file: expected $expected_owner, got ${owner:-unowned}" >&2
            exit 1
        } ;;
    esac
    printf 'remove\t%s\t%s\n' "$file" "${owner:-unowned}" >> "$cleanup_log"
    rm -f -- "$file"
}

strip_lines() {
    local file="$1" expected_owner="$2" expression="$3" owner before after
    [[ -f "$file" && ! -L "$file" ]] || return 0
    owner=$(owner_for "$file")
    case "$expected_owner" in
        '*') ;;
        '') [[ -z "$owner" ]] || {
            echo "Unexpected retained RPM owner for preset $file: $owner" >&2
            exit 1
        } ;;
        *) [[ "$owner" == "$expected_owner" ]] || {
            echo "Preset owner mismatch for $file: expected $expected_owner, got ${owner:-unowned}" >&2
            exit 1
        } ;;
    esac
    before=$(sha256sum "$file" | awk '{print $1}')
    sed -i -E -e "$expression" "$file"
    after=$(sha256sum "$file" | awk '{print $1}')
    printf 'strip\t%s\t%s\t%s\t%s\n' "$file" "${owner:-unowned}" "$before" "$after" >> "$cleanup_log"
}

disable_system_unit() {
    local unit="$1"
    if [[ -e "/usr/lib/systemd/system/$unit" || -e "/etc/systemd/system/$unit" ]]; then
        systemctl --no-reload disable "$unit"
    fi
}

disable_user_unit() {
    local unit="$1"
    if [[ -e "/usr/lib/systemd/user/$unit" || -e "/etc/systemd/user/$unit" ]]; then
        systemctl --global --no-reload disable "$unit"
    fi
}

remove_enablement_links() {
    local unit="$1" scope root
    for scope in system user; do
        for root in "/etc/systemd/$scope" "/usr/lib/systemd/$scope"; do
            [[ -d "$root" ]] || continue
            find "$root" -type l \( \
                -path "*.wants/$unit" -o -path "*.requires/$unit" \) -delete
        done
    done
}

# These two RPM-owned PAM entries are intentional Bazzite overrides, not
# silent edits: record their exact retained owners before validating the
# recursive PAM closure.  The replacement payloads were copied after purge.
assert_owner /etc/pam.d/tessel-login tessel-login
assert_owner /etc/pam.d/tessel-login-auth tessel-common
assert_owner /usr/lib/pam.d/greetd greetd

# Stop the old display/autologin path before removing its files.  Missing
# units are expected after the reviewed purge; stale links are removed below.
for unit in \
    sddm.service plasmalogin.service gdm.service lightdm.service \
    slim.service lxdm.service kdm.service xdm.service cosmic-greeter.service \
    phrog.service mddm.service plasma-setup.service \
    fedora-kinoite-plasmalogin-workaround.service \
    bazzite-autologin.service bazzite-tessel-autologin.service \
    tessel-login.service greetd.service; do
    disable_system_unit "$unit"
    remove_enablement_links "$unit"
done
for unit in steamos-manager-session-cleanup.service; do
    disable_user_unit "$unit"
    remove_enablement_links "$unit"
done

if [[ -L /etc/systemd/system/display-manager.service ]]; then
    rm -f /etc/systemd/system/display-manager.service
elif [[ -e /etc/systemd/system/display-manager.service ]]; then
    echo "display-manager.service is not a symlink" >&2
    exit 1
fi

# Explicit fallback/session and autologin payloads.  New no-fallback payload
# files are intentionally not in this list; they were installed after purge.
for file in \
    /usr/lib/systemd/user/bazzite-tessel-default-session.service \
    /usr/lib/systemd/user/steamos-manager.service.wants/bazzite-tessel-default-session.service \
    /etc/xdg/autostart/bazzite-desktop-bootstrap.desktop \
    /usr/bin/bazzite-desktop-bootstrap \
    /usr/libexec/fedora-kinoite-plasmalogin-workaround \
    /usr/share/xdg-terminal-exec/kde-xdg-terminals.list \
    /usr/bin/return-to-gamemode \
    /usr/libexec/os-session-select \
    /usr/libexec/bazzite-autologin \
    /usr/lib/systemd/system/bazzite-autologin.service \
    /usr/lib/systemd/system/bazzite-tessel-autologin.service \
    /usr/lib/systemd/system/fedora-kinoite-plasmalogin-workaround.service \
    /etc/systemd/system/fedora-kinoite-plasmalogin-workaround.service \
    /usr/lib/sddm/sddm.conf.d/holo.conf \
    /usr/lib/sddm/sddm.conf.d/plasma-wayland.conf \
    /etc/sddm.conf.d/virtualkbd.conf \
    /etc/sddm.conf.d/zz-bazzite-autologin.conf \
    /etc/sddm.conf.d/zz-holo-autologin.conf \
    /etc/sddm.conf.d/zz-steamos-autologin.conf \
    /etc/sddm.conf.d/zzt-steamos-temp-login.conf \
    /etc/sddm.conf.d/zzt-holo-temp-login.conf \
    /etc/sddm.conf.d/steamos.conf \
    /etc/sddm.conf.d/99-plasma-setup.conf \
    /etc/sddm.conf.d/zz-tessel-autologin.conf \
    /usr/share/wayland-sessions/plasma.desktop \
    /usr/share/xsessions/plasma.desktop \
    /usr/share/wayland-sessions/gnome.desktop \
    /usr/share/xsessions/gnome.desktop; do
    remove_file "$file"
done
# This drop-in is owned by a retained package and is an intentional, recorded
# exception to the usual unowned-file rule.
remove_file /usr/lib/systemd/system/sddm.service.d/reset-oneshot-boot.conf steamos-manager-powerstation
# This retained hardware package ships an SDDM-only restart helper.  It is not
# a hardware interface and must not be able to restart a removed display manager.
remove_file /usr/bin/steamos-polkit-helpers/steamos-restart-sddm jupiter-hw-support-btrfs

# Remove the unowned Kinoite workaround preset line.  The two shared preset
# files have a known retained owner; strip only the named fallback entries and
# also ship the later Tessel preset as defense in depth.
strip_lines /usr/lib/systemd/system-preset/82-kinoite.preset '' \
    '/^[[:space:]]*(enable|disable)[[:space:]]+fedora-kinoite-plasmalogin-workaround\.service[[:space:]]*$/d'
strip_lines /usr/lib/systemd/system-preset/85-display-manager.preset redhat-systemd-presets-common \
    '/^[[:space:]]*(enable|disable)[[:space:]]+(gdm|lightdm|slim|lxdm|sddm|kdm|xdm|plasmalogin|cosmic-greeter|phrog|mddm)\.service[[:space:]]*$/d'
strip_lines /usr/lib/systemd/system-preset/90-default.preset redhat-systemd-presets-common \
    '/^[[:space:]]*(enable|disable)[[:space:]]+plasma-setup\.service[[:space:]]*$/d'

# Generic F45 links must not dangle or masquerade as Tessel PNG/JXL content.
for file in \
    /usr/share/backgrounds/default.jxl \
    /usr/share/backgrounds/default-dark.jxl \
    /usr/share/backgrounds/default.xml \
    /usr/share/backgrounds/images/default.jxl \
    /usr/share/backgrounds/images/default-dark.jxl \
    /usr/share/backgrounds/images/default-16_9.jxl \
    /usr/share/backgrounds/images/default-16_10.jxl \
    /usr/share/backgrounds/images/default-5_4.jxl \
    /usr/share/backgrounds/images/default-dark-16_9.jxl \
    /usr/share/backgrounds/images/default-dark-16_10.jxl \
    /usr/share/backgrounds/images/default-dark-5_4.jxl \
    /usr/share/wallpapers/Default \
    /usr/share/wallpapers/Fedora; do
    remove_file "$file"
done

# Initial mode omits only the exact reviewed R4 packaged file.  Post-cleanup
# preserves every valid existing key and an absent key, while canonicalizing
# approved desktop-file aliases to the exact session IDs used by Tessel.
# Invalid, unapproved, or unmigrated state fails the build.
appearance_before=$(sha256sum /etc/tessel/login/appearance.json | awk '{print $1}')
python3 /ctx/bazzite-tessel/appearance_config.py \
    /etc/tessel/login/appearance.json tessel "$allowed_sessions" \
    "$appearance_phase"
appearance_after=$(sha256sum /etc/tessel/login/appearance.json | awk '{print $1}')
printf 'appearance\t%s\t%s\t%s\n' \
    "$appearance_phase" "$appearance_before" "$appearance_after" >> "$cleanup_log"

case "${TESSEL_SESSION_MODE}" in
    deck)
        test -f /usr/share/steamos-manager/platform.toml
        python3 /ctx/bazzite-tessel/session_config.py \
            platform /usr/share/steamos-manager/platform.toml plasma.desktop
        grep -Fq 'desktop = "tessel.desktop"' /usr/share/steamos-manager/platform.toml
        test -x /usr/libexec/bazzite-tessel-return-to-gamemode
        test -x /usr/bin/steamos-nested-desktop
        test -f /etc/gamescope-session-plus/sessions.d/steam
        bash -n /usr/libexec/bazzite-tessel-return-to-gamemode
        bash -n /usr/bin/steamos-nested-desktop
        # The user cleanup unit calls the SDDM-specific temporary-session
        # cleaner.  Hardware CEC and the root/user hardware managers remain.
        if [[ -f /usr/lib/systemd/user/steamos-manager-session-cleanup.service ]]; then
            systemctl --global --no-reload mask steamos-manager-session-cleanup.service
        fi
        ;;
    desktop)
        for file in \
            /usr/share/wayland-sessions/gamescope-session-steam.desktop \
            /usr/share/wayland-sessions/gamescope-session-ogui-steam.desktop \
            /usr/share/steamos-manager/platform.toml \
            /usr/libexec/os-session-select \
            /usr/libexec/bazzite-autologin \
            /usr/bin/return-to-gamemode \
            /etc/skel/Desktop/Return.desktop \
            /usr/share/applications/bazzite-tessel-return-to-game-mode.desktop \
            /usr/libexec/bazzite-tessel-return-to-gamemode \
            /usr/bin/steamos-nested-desktop \
            /etc/skel/.config/autostart/steam.desktop \
            /etc/xdg/autostart/steam.desktop \
            /usr/share/polkit-1/rules.d/bazzite-autologin.rules; do
            remove_file "$file"
        done
        for unit in \
            steamos-manager.service \
            steamos-manager-session-cleanup.service \
            steamos-manager-configure-cecd.service \
            gamemode-news-hook.service \
            gamescope-session-plus@.service \
            gamescope-session-plus@steam.service \
            gamescope-session-plus@ogui-steam.service; do
            disable_system_unit "$unit"
            disable_user_unit "$unit"
            if [[ -f "/usr/lib/systemd/system/$unit" || -f "/etc/systemd/system/$unit" ]]; then
                systemctl --no-reload mask "$unit"
            fi
            if [[ -f "/usr/lib/systemd/user/$unit" || -f "/etc/systemd/user/$unit" ]]; then
                systemctl --global --no-reload mask "$unit"
            fi
            remove_enablement_links "$unit"
        done
        ;;
esac

# Remove only empty directories left by the explicit file cleanup.  Any
# remaining file is rejected by the independent validator.
for directory in /etc/sddm.conf.d /etc/sddm /usr/lib/sddm /usr/lib/systemd/system/sddm.service.d; do
    if [[ -d "$directory" && ! -L "$directory" ]]; then
        find "$directory" -depth -type d -empty -delete
    fi
done

# Enable the generated config and Tessel login after every other display
# manager has been disabled.  The drop-in changes ExecStart to the /run file.
systemctl --no-reload enable --force bazzite-tessel-greetd-config.service
systemctl --no-reload enable --force tessel-login.service
systemctl --no-reload mask greetd.service

test "$(basename "$(readlink /etc/systemd/system/display-manager.service)")" = tessel-login.service
test -L /etc/systemd/system/tessel-login.service.requires/bazzite-tessel-greetd-config.service
test -x /usr/libexec/bazzite-tessel-greetd-config
bash -n /usr/libexec/bazzite-tessel-initial-session
bash -n /etc/profile.d/bazzite-tessel-no-fallback.sh

cat > "$metadata/no-fallback-configure-status.txt" <<EOF
status=tessel-greetd-configured
image=${IMAGE_NAME}
mode=${TESSEL_SESSION_MODE}
display_manager=tessel-login.service
pam_overrides=tessel-login,tessel-login-auth,greetd
saved_default=/etc/tessel/login/appearance.json
appearance_phase=${appearance_phase}
appearance_sha256=${appearance_after}
appearance_migration_marker=/usr/share/ublue-os/tessel/appearance-migration.json
first_boot=packaged-default-omitted-marker-policy
automatic_steamos_session_switching=pending-upstream-greetd-backend
runtime_validation=pending
publication=disabled
EOF
cat "$metadata/no-fallback-configure-status.txt"
