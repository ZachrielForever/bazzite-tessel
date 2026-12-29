#!/usr/bin/env bash
#
# Root orchestration script for the two local-proof Bazzite Tessel variants.
#

set -xeuo pipefail

dnf5 config-manager setopt skip_if_unavailable=False

for flag in BUILD_DECK BUILD_NVIDIA BUILD_TESSEL; do
    case "${!flag}" in
        TRUE|FALSE) ;;
        *) echo "${flag} must be TRUE or FALSE" >&2; exit 1 ;;
    esac
done
[[ "${BUILD_TESSEL}" == "TRUE" ]] || {
    echo "Non-Tessel images are outside this repository's scope" >&2; exit 1;
}
case "${TESSEL_PROOF_MODE}" in
    bring-up)
        ;;
    no-fallback-static)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" && "${TESSEL_SESSION_MODE}" == "deck" ]] || {
            echo "The reviewed no-fallback manifest is currently Mesa-only" >&2; exit 1;
        }
        ;;
    *)
        echo "Unknown Tessel proof mode: ${TESSEL_PROOF_MODE}" >&2; exit 1
        ;;
esac
[[ "${BASE_IMAGE_NAME}" == "kinoite" ]] || {
    echo "Only the kinoite base is supported" >&2; exit 1;
}
[[ "${FEDORA_VERSION}" == "45" && "${ARCH}" == "x86_64" ]] || {
    echo "Only Fedora 45 x86_64 is supported" >&2; exit 1;
}
[[ "${NVIDIA_FLAVOR}" == "nvidia-open" && "${KERNEL_FLAVOR}" == "ogc" ]] || {
    echo "Only NVIDIA Open on the ogc kernel is supported" >&2; exit 1;
}
for image in BASE_IMAGE AKMODS_IMAGE AKMODS_EXTRA_IMAGE AKMODS_NVIDIA_IMAGE BREW_IMAGE; do
    reference="${!image}"
    [[ "$reference" =~ @sha256:[0-9a-f]{64}$ ]] || {
        echo "${image} must be pinned to an exact SHA-256 digest" >&2; exit 1;
    }
done
[[ "${TESSEL_COMMIT}" =~ ^[0-9a-f]{40}$ ]] || {
    echo "TESSEL_COMMIT must be a full lowercase commit SHA" >&2; exit 1;
}
[[ "${BUILD_DECK}" != "TRUE" || "${BUILD_NVIDIA}" != "TRUE" ]] || {
    echo "NVIDIA Deck variants are forbidden" >&2; exit 1;
}

case "${TESSEL_SESSION_MODE}" in
    deck)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]] || {
            echo "Deck session mode requires the bazzite-tessel-mesa identity" >&2; exit 1;
        }
        [[ "${BUILD_DECK}" == "TRUE" && "${BUILD_NVIDIA}" == "FALSE" ]] || {
            echo "Deck session mode requires Deck without NVIDIA" >&2; exit 1;
        }
        ;;
    desktop)
        [[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]] || {
            echo "Desktop session mode requires the bazzite-tessel-nvidia-open identity" >&2; exit 1;
        }
        [[ "${BUILD_DECK}" == "FALSE" && "${BUILD_NVIDIA}" == "TRUE" ]] || {
            echo "Desktop session mode requires non-Deck NVIDIA Open" >&2; exit 1;
        }
        ;;
    *)
        echo "Unknown Tessel session mode: ${TESSEL_SESSION_MODE}" >&2; exit 1 ;;
esac

echo "Build deck    = ${BUILD_DECK}"
echo "Build nvidia  = ${BUILD_NVIDIA}"
echo "Build tessel  = ${BUILD_TESSEL}"
echo "Tessel mode   = ${TESSEL_SESSION_MODE}"
echo "Proof mode    = ${TESSEL_PROOF_MODE}"
echo "Tessel commit = ${TESSEL_COMMIT}"
echo ""

# Desktop/Core builds
/ctx/bazzite/build.sh

# Deck builds (Mesa only)
if [[ "${BUILD_DECK}" == "TRUE" ]]; then
    /ctx/bazzite-deck/build.sh
fi

# NVIDIA Open builds (desktop-only variant)
if [[ "${BUILD_NVIDIA}" == "TRUE" ]]; then
    /ctx/bazzite-nvidia/build.sh
fi

# Tessel is the last mutation stage before timestamps and global finalization.
/ctx/bazzite-tessel/build.sh

# Finalize
/ctx/reset-mtimes.sh
