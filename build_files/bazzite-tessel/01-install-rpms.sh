#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Tessel RPM installation failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "$(rpm -E '%fedora')" == "${FEDORA_VERSION}" ]] || {
    echo "Base and Tessel artifact Fedora versions do not match" >&2; exit 1;
}
work=$(mktemp -d /tmp/tessel-rpm-guard.XXXXXX)
trap 'rm -rf "$work"' EXIT

guard=/ctx/bazzite-tessel/rpm_guard.py
python3 "$guard" artifact /run/tessel-rpms "${TESSEL_COMMIT}" "${FEDORA_VERSION}" | tee "$work/artifact.json"
python3 "$guard" snapshot > "$work/rpm-before.txt"

shopt -s nullglob
packages=(/run/tessel-rpms/*.rpm)
(( ${#packages[@]} > 20 )) || {
    echo "Unexpectedly few Tessel RPMs" >&2; exit 1;
}

# Only the local, CI-built RPMs are exempt from package signature checks.
# Repository GPG checks remain enabled. Terra is used only for mpvpaper during
# this transaction; global finalization disables it again afterward.
dnf5 -y \
    --setopt=localpkg_gpgcheck=0 \
    --setopt=install_weak_deps=False \
    --enable-repo=terra \
    --setopt=terra.includepkgs=mpvpaper \
    --setopt=terra.skip_if_unavailable=0 \
    install "${packages[@]}" sddm xdg-desktop-portal-gtk

python3 "$guard" snapshot > "$work/rpm-after.txt"
if python3 "$guard" compare \
    "$work/rpm-before.txt" "$work/rpm-after.txt" \
    "$work/rpm-added.txt" "$work/rpm-removed.txt"; then
    transaction_status=0
else
    transaction_status=$?
fi
if python3 "$guard" require-installed \
    "$work/artifact.json" "$work/rpm-after.txt" > "$work/rpm-missing.txt"; then
    installed_status=0
else
    installed_status=$?
fi
if python3 "$guard" critical "$work/rpm-added.txt" > "$work/rpm-critical.txt"; then
    critical_status=0
else
    critical_status=$?
fi

mkdir -p /usr/share/ublue-os/tessel
cp "$work/artifact.json" "$work/rpm-before.txt" "$work/rpm-after.txt" \
    "$work/rpm-added.txt" "$work/rpm-removed.txt" "$work/rpm-missing.txt" \
    "$work/rpm-critical.txt" /usr/share/ublue-os/tessel/
printf '%s\n' "${TESSEL_COMMIT}" > /usr/share/ublue-os/tessel/tessel-commit.txt
printf '%s\n' "${TESSEL_SESSION_MODE}" > /usr/share/ublue-os/tessel/session-mode.txt
printf '%s\n' "${TESSEL_PROOF_MODE}" > /usr/share/ublue-os/tessel/proof-mode.txt

if (( transaction_status != 0 )); then
    echo "Tessel installation removed or replaced existing RPM identities:" >&2
    cat "$work/rpm-removed.txt" >&2
    exit 1
fi

if (( installed_status != 0 )); then
    echo "Installed RPMs do not exactly match the verified artifact identities/payloads:" >&2
    cat "$work/rpm-missing.txt" >&2
    exit 1
fi

# Additions are recorded for review, but no graphics/driver/kernel/gaming
# component may appear as a new package during the Tessel transaction.
if (( critical_status != 0 )); then
    echo "Unexpected graphics, driver, kernel, or gaming-stack addition" >&2
    cat "$work/rpm-critical.txt" >&2
    exit 1
fi

# Do not clean DNF, relocate accounts, or relink the RPM database here.
# Bazzite's global finalize.sh and cleanup.sh run after every Tessel transaction.
