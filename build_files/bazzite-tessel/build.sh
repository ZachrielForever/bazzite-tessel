#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "Tessel build stage failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${BUILD_TESSEL}" == "TRUE" ]]
[[ "${TESSEL_PROOF_MODE}" == "bring-up" ]]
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

copy_payload "$payload"

/bin/bash /ctx/bazzite-tessel/01-install-rpms.sh
/bin/bash /ctx/bazzite-tessel/02-configure-session.sh
/bin/bash /ctx/bazzite-tessel/03-validate.sh
