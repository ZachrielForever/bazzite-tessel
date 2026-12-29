#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "No-fallback static validation failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${TESSEL_PROOF_MODE}" == "no-fallback-static" ]]
metadata=/usr/share/ublue-os/tessel
manifest=/ctx/bazzite-tessel/manifests/no-fallback-r4
guard=/ctx/bazzite-tessel/manifest_guard.py
work=$(mktemp -d /tmp/tessel-no-fallback-validate.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
validation_stage=${TESSEL_VALIDATION_STAGE:-tessel-stage}
case "$validation_stage" in
    tessel-stage)
        image_info_required=false
        rpm_output="$metadata/no-fallback-post-finalize-rpm.txt"
        verify_output="$metadata/no-fallback-post-finalize-rpm-verify.json"
        policy_output="$metadata/no-fallback-static-policy.json"
        validation_output="$metadata/no-fallback-validation-tessel-stage.txt"
        ;;
    post-cleanup)
        image_info_required=true
        rpm_output="$metadata/no-fallback-post-cleanup-rpm.txt"
        verify_output="$metadata/no-fallback-post-cleanup-rpm-verify.json"
        policy_output="$metadata/no-fallback-post-cleanup-static-policy.json"
        validation_output="$metadata/no-fallback-validation-post-cleanup.txt"
        ;;
    *)
        echo "Unknown no-fallback validation stage: $validation_stage" >&2
        exit 1
        ;;
esac

# Re-check the actual RPM database after all configuration/finalization work,
# rather than trusting the earlier purge log alone.
python3 "$guard" snapshot > "$work/current-rpm.txt"
python3 "$guard" verify-post "$manifest" "$work/current-rpm.txt" | tee "$work/rpm-verify.json"
grep -Fq 'status=exact-reviewed-purge-passed' "$metadata/no-fallback-status.txt"
grep -Fq 'pre_package_count=2617' "$metadata/no-fallback-status.txt"
grep -Fq 'remove_package_count=207' "$metadata/no-fallback-status.txt"
grep -Fq 'post_package_count=2410' "$metadata/no-fallback-status.txt"
cp "$work/current-rpm.txt" "$rpm_output"
cp "$work/rpm-verify.json" "$verify_output"

python3 /ctx/bazzite-tessel/static_policy.py / "${TESSEL_SESSION_MODE}" "${validation_stage}" \
    > "$policy_output"

# The display-manager alias and generated-config dependency must be exact.
test -L /etc/systemd/system/display-manager.service
[[ "$(readlink /etc/systemd/system/display-manager.service)" == */tessel-login.service ]]
test -L /etc/systemd/system/tessel-login.service.requires/bazzite-tessel-greetd-config.service
grep -Fq 'Requires=bazzite-tessel-greetd-config.service' \
    /usr/lib/systemd/system/tessel-login.service.d/10-bazzite-no-fallback.conf
grep -Fq 'ExecStart=/usr/bin/greetd --config /run/bazzite-tessel/tessel-config.toml' \
    /usr/lib/systemd/system/tessel-login.service.d/10-bazzite-no-fallback.conf
if [[ -L /etc/systemd/system/greetd.service ]]; then
    [[ "$(readlink /etc/systemd/system/greetd.service)" == /dev/null ]]
fi

# No fallback display-manager enablement links may remain, including links
# whose unit file was removed by RPM.
for unit in \
    sddm.service plasmalogin.service gdm.service lightdm.service \
    slim.service lxdm.service kdm.service xdm.service cosmic-greeter.service \
    phrog.service mddm.service plasma-setup.service \
    fedora-kinoite-plasmalogin-workaround.service \
    bazzite-autologin.service bazzite-tessel-autologin.service; do
    for scope in system user; do
        for root in "/etc/systemd/$scope" "/usr/lib/systemd/$scope"; do
            [[ -d "$root" ]] || continue
            unwanted=$(find "$root" -type l \( \
                -path "*.wants/$unit" -o -path "*.requires/$unit" \) -print -quit)
            [[ -z "$unwanted" ]] || {
                echo "Fallback enablement link remains: $unwanted" >&2
                exit 1
            }
        done
    done
done

# Empty directories are harmless; any remaining SDDM payload is not.
for directory in /etc/sddm.conf.d /etc/sddm /usr/lib/sddm /usr/lib/systemd/system/sddm.service.d; do
    if [[ -d "$directory" && ! -L "$directory" ]]; then
        unwanted=$(find "$directory" -mindepth 1 -print -quit)
        [[ -z "$unwanted" ]] || {
            echo "SDDM payload remains: $unwanted" >&2
            exit 1
        }
    fi
done

# Check the new askpass branch, not the retained bring-up compatibility branch.
python3 - <<'PY'
from pathlib import Path
value = Path('/etc/profile.d/askpass.sh').read_text()
marker = 'no-fallback-static)'
assert marker in value
branch = value.split(marker, 1)[1].split(';;', 1)[0]
assert '/usr/libexec/openssh/gnome-ssh-askpass' in branch
assert 'ksshaskpass' not in branch
assert "SUDO_ASKPASS='/usr/libexec/openssh/gnome-ssh-askpass'" in value
profile = Path('/etc/profile.d/bazzite-tessel-no-fallback.sh').read_text()
assert '/usr/bin/pinentry-qt' in profile
assert '/usr/bin/pinentry-curses' in profile
assert '/usr/libexec/openssh/gnome-ssh-askpass' in profile
PY

# Runtime recipes must have an explicit staged branch; their old bring-up
# branches are not executed in this image and remain for source compatibility.
for file in \
    /usr/libexec/bazzite-user-setup \
    /usr/share/ublue-os/just/95-bazzite-deck-session.just \
    /usr/share/ublue-os/just/85-bazzite-image.just \
    /usr/bin/bazzite-steam-firstrun; do
    grep -Fq 'no-fallback-static' "$file"
done

# The active PAM file and all new helpers are checked independently by
# static_policy.py.  Record the external shared-library evidence boundary.
printf '%s\n' \
    'e154987eada34fb47d4050885a23cafaf68a9f719aeda0b5954b71a8f86e8cb0  shared-library-manifest.tsv' \
    'rows=13541' \
    'runtime_review=pending-elf-dt-needed-symbol-version-plugin-dlopen' \
    > "$metadata/no-fallback-shared-library-status.txt"
cp /ctx/bazzite-tessel/manifests/no-fallback-r4/path-review.tsv \
    "$metadata/no-fallback-path-review.tsv"

case "${TESSEL_SESSION_MODE}" in
    deck)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]]
        test -x /usr/bin/gamescope
        test -x /usr/bin/gamescope-session-plus
        test -f /usr/share/gamescope-session-plus/sessions.d/steam
        test -f /etc/gamescope-session-plus/sessions.d/steam
        test -x /usr/libexec/bazzite-tessel-return-to-gamemode
        test -x /usr/bin/steamos-nested-desktop
        ;;
    desktop)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]]
        nvidia_module=$(find /usr/lib/modules -type f -name 'nvidia.ko*' -print -quit)
        nvidia_uvm_module=$(find /usr/lib/modules -type f -name 'nvidia-uvm.ko*' -print -quit)
        [[ -n "$nvidia_module" && -n "$nvidia_uvm_module" ]]
        printf '%s\n%s\n' "$nvidia_module" "$nvidia_uvm_module" > "$metadata/nvidia-modules.txt"
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2
        exit 1
        ;;
esac

{
    echo '[display-manager]'
    readlink /etc/systemd/system/display-manager.service
    echo '[session-policy]'
    cat "$policy_output"
} > "$metadata/session-inventory.txt"

cat > "$metadata/validation.txt" <<EOF
status=static-no-fallback-checks-passed
validation_stage=${validation_stage}
image_info_required=${image_info_required}
image=${IMAGE_NAME}
mode=${TESSEL_SESSION_MODE}
proof=${TESSEL_PROOF_MODE}
tessel_commit=${TESSEL_COMMIT}
package_manifest=verified-r4-hard-weak-207
pre_package_count=2617
remove_package_count=207
post_package_count=2410
automatic_steamos_session_switching=pending-upstream-greetd-backend
runtime_validation=pending
shared_library_runtime_review=pending
publication=disabled
EOF
cp "$metadata/validation.txt" "$validation_output"
cat "$metadata/validation.txt"
