#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Tessel build stage failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${BUILD_TESSEL}" == "TRUE" ]]
[[ "${TESSEL_COMMIT}" =~ ^[0-9a-f]{40}$ ]]
[[ "${BUILD_DECK}" != "TRUE" || "${BUILD_NVIDIA}" != "TRUE" ]]

case "${TESSEL_SESSION_MODE}" in
    deck)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]]
        [[ "${BUILD_DECK}" == "TRUE" && "${BUILD_NVIDIA}" == "FALSE" ]]
        payload=mesa
        ;;
    desktop)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]]
        [[ "${BUILD_DECK}" == "FALSE" && "${BUILD_NVIDIA}" == "TRUE" ]]
        payload=nvidia-open
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2
        exit 1
        ;;
esac

case "${TESSEL_PROOF_MODE}" in
    bring-up)
        # Preserve the reviewed R4 bring-up path and its payload ordering.
        ;;
    no-fallback-static)
        # The exact reviewed R4 manifest is Mesa-only.  NVIDIA needs a newly
        # collected and approved graph before this mode can be enabled there.
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" && "${TESSEL_SESSION_MODE}" == "deck" ]]
        payload="no-fallback/${payload}"
        ;;
    *)
        echo "Unknown Tessel proof mode: ${TESSEL_PROOF_MODE}" >&2
        exit 1
        ;;
esac

copy_payload() {
    local name="$1"
    local source="/tmp/system_files/tessel/${name}"
    local manifest="/ctx/bazzite-tessel/manifests/${name}/payloads.txt"
    local listing relative destination
    local -a files

    # Command substitution preserves the guard's exit status. The guard uses
    # lstat and rejects symlinks, special files, unsafe paths, and drift.
    listing=$(python3 /ctx/bazzite-tessel/payload_guard.py "$source" "$manifest")
    mapfile -t files <<< "$listing"
    for relative in "${files[@]}"; do
        destination="/${relative}"
        mkdir -p "$(dirname "$destination")"
        cp -a --remove-destination -- "$source/$relative" "$destination"
    done
}

if [[ "${TESSEL_PROOF_MODE}" == "bring-up" ]]; then
    copy_payload "$payload"
fi

/bin/bash /ctx/bazzite-tessel/01-install-rpms.sh

if [[ "${TESSEL_PROOF_MODE}" == "no-fallback-static" ]]; then
    /bin/bash /ctx/bazzite-tessel/02-purge-no-fallback.sh
    # Replacements are installed after RPM removal so the purge cannot delete
    # them with steamdeck-kde-presets or another removed package.
    copy_payload "no-fallback/shared"
    copy_payload "$payload"
    /bin/bash /ctx/bazzite-tessel/04-no-fallback-configure.sh
    /bin/bash /ctx/bazzite-tessel/05-no-fallback-validate.sh
else
    /bin/bash /ctx/bazzite-tessel/02-configure-session.sh
    /bin/bash /ctx/bazzite-tessel/03-validate.sh
fi
