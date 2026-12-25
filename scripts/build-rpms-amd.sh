#!/usr/bin/env bash
# AMD variant wrapper: selects the AMD patch overlay manifest and execs the
# unchanged shared build script.
#
# The shared scripts/build-rpms.sh is mounted at /build-rpms-shared.sh and is
# byte-identical to the version used by every variant build (RPM build logic
# stays shared — docs/VARIANTS.md). This wrapper only overrides TESSEL_PATCH_DIR
# to point at the AMD overlay manifest (scripts/patches/amd/) instead of the
# shared default (scripts/patches/background-effects/).
#
# The AMD overlay currently composes the shared background-effect patch set
# entirely via relative symlinks (confined within scripts/patches/): the AMD
# variant applies exactly the reviewed shared patches. Variant-specific AMD
# patches would be added here as real files alongside the symlinks, with
# components.json and SHA256SUMS updated in the same reviewed change.
set -Eeuo pipefail

: "${TESSEL_PATCH_DIR:=/build-patches/amd}"
export TESSEL_PATCH_DIR

if [[ ! -d "$TESSEL_PATCH_DIR" ]]; then
    echo "AMD patch directory is missing: $TESSEL_PATCH_DIR" >&2
    exit 1
fi

if [[ ! -f /build-rpms-shared.sh ]]; then
    echo "Shared build script is missing: /build-rpms-shared.sh" >&2
    exit 1
fi

echo "AMD wrapper: TESSEL_PATCH_DIR=$TESSEL_PATCH_DIR"
exec /bin/bash /build-rpms-shared.sh "$@"
