#!/usr/bin/env bash
# NVIDIA-open variant wrapper: selects the NVIDIA overlay patch manifest
# and execs the unchanged shared build script.
#
# The shared scripts/build-rpms.sh is mounted at /build-rpms-shared.sh and
# is byte-identical to the version used by the AMD/Deck build. This wrapper
# only overrides TESSEL_PATCH_DIR to point at the NVIDIA overlay manifest
# (scripts/patches/nvidia-open/) instead of the shared default
# (scripts/patches/background-effects/).
#
# The NVIDIA overlay composes the shared background-effect patches via
# relative symlinks (confined within scripts/patches/) and appends only the
# NVIDIA-specific dock-system-icon-dir.patch for the dock component.
set -Eeuo pipefail

: "${TESSEL_PATCH_DIR:=/build-patches/nvidia-open}"
export TESSEL_PATCH_DIR

if [[ ! -d "$TESSEL_PATCH_DIR" ]]; then
    echo "NVIDIA patch directory is missing: $TESSEL_PATCH_DIR" >&2
    exit 1
fi

if [[ ! -f /build-rpms-shared.sh ]]; then
    echo "Shared build script is missing: /build-rpms-shared.sh" >&2
    exit 1
fi

echo "NVIDIA-open wrapper: TESSEL_PATCH_DIR=$TESSEL_PATCH_DIR"
exec /bin/bash /build-rpms-shared.sh "$@"
