#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "No-fallback post-cleanup validation failed at line $LINENO: $BASH_COMMAND" >&2' ERR

# Bring-up images retain their reviewed R4 finalization path.  The new proof
# mode needs a second pass because cleanup.sh removes temporary state and
# relinks rpm-ostree's base RPMDB after the Tessel-stage transaction.
if [[ "${TESSEL_PROOF_MODE}" != "no-fallback-static" ]]; then
    exit 0
fi
[[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" && "${TESSEL_SESSION_MODE}" == "deck" ]]
metadata=/usr/share/ublue-os/tessel
test -f "$metadata/no-fallback-status.txt"

# image-info.json is generated after the Tessel stage. Validate the actual
# producer document and bind every field to this build before any post-cleanup
# mutation; a valid tuple for the other variant is still rejected here.
if ! GENERATED_METADATA=$(jq -er -s -f "$metadata/image-metadata.jq" \
    < /usr/share/ublue-os/image-info.json); then
    echo "Generated image metadata failed complete typed validation" >&2
    exit 1
fi
printf '%s\n' "$GENERATED_METADATA" > "$metadata/no-fallback-image-metadata.tsv"
IFS=$'\t' read -r \
    METADATA_IMAGE_NAME METADATA_BASE_IMAGE_NAME METADATA_IMAGE_BRANCH \
    METADATA_BUILD_DECK METADATA_BUILD_NVIDIA METADATA_BUILD_TESSEL \
    METADATA_SESSION_MODE METADATA_PROOF_MODE METADATA_DESKTOP_ENVIRONMENT \
    METADATA_DESKTOP_SESSION METADATA_FEDORA_VERSION METADATA_IMAGE_REF \
    METADATA_IMAGE_TAG METADATA_TESSEL_COMMIT METADATA_IMAGE_VENDOR \
    METADATA_VERSION METADATA_VERSION_PRETTY <<< "$GENERATED_METADATA"
[[ "$IMAGE_REF" == "containers-storage:localhost/${IMAGE_NAME}:${IMAGE_TAG}" ]] || {
    echo "Build reference/tag arguments contradict the active image identity" >&2
    exit 1
}
[[ "$METADATA_IMAGE_NAME" == "$IMAGE_NAME" &&
   "$METADATA_BASE_IMAGE_NAME" == "$BASE_IMAGE_NAME" &&
   "$METADATA_IMAGE_BRANCH" == "$IMAGE_BRANCH" &&
   "$METADATA_BUILD_DECK" == "$BUILD_DECK" &&
   "$METADATA_BUILD_NVIDIA" == "$BUILD_NVIDIA" &&
   "$METADATA_BUILD_TESSEL" == "$BUILD_TESSEL" &&
   "$METADATA_SESSION_MODE" == "$TESSEL_SESSION_MODE" &&
   "$METADATA_PROOF_MODE" == "$TESSEL_PROOF_MODE" &&
   "$METADATA_DESKTOP_ENVIRONMENT" == "tessel" &&
   "$METADATA_DESKTOP_SESSION" == "tessel.desktop" &&
   "$METADATA_FEDORA_VERSION" == "$FEDORA_VERSION" &&
   "$METADATA_IMAGE_REF" == "$IMAGE_REF" &&
   "$METADATA_IMAGE_TAG" == "$IMAGE_TAG" &&
   "$METADATA_TESSEL_COMMIT" == "$TESSEL_COMMIT" &&
   "$METADATA_IMAGE_VENDOR" == "$IMAGE_VENDOR" &&
   "$METADATA_VERSION" == "$VERSION_TAG" &&
   "$METADATA_VERSION_PRETTY" == "$VERSION_PRETTY" ]] || {
    echo "Generated image metadata contradicts the active build tuple" >&2
    exit 1
}

export TESSEL_VALIDATION_STAGE=post-cleanup
/bin/bash /ctx/bazzite-tessel/04-no-fallback-configure.sh post-cleanup
/bin/bash /ctx/bazzite-tessel/05-no-fallback-validate.sh

# The validator uses stage-specific filenames; require both independent
# evidence sets instead of copying the second pass over the first.
test -s "$metadata/no-fallback-post-finalize-rpm.txt"
test -s "$metadata/no-fallback-post-finalize-rpm-verify.json"
test -s "$metadata/no-fallback-static-policy.json"
test -s "$metadata/no-fallback-validation-tessel-stage.txt"
test -s "$metadata/no-fallback-post-cleanup-rpm.txt"
test -s "$metadata/no-fallback-post-cleanup-rpm-verify.json"
test -s "$metadata/no-fallback-post-cleanup-static-policy.json"
test -s "$metadata/no-fallback-validation-post-cleanup.txt"
cat > "$metadata/no-fallback-post-cleanup-status.txt" <<EOF
status=post-cleanup-static-no-fallback-checks-passed
validation_stage=post-cleanup
package_manifest=verified-r4-hard-weak-207
post_package_count=2410
display_manager=tessel-login.service
runtime_validation=pending
publication=disabled
validation_sha256=$(sha256sum "$metadata/no-fallback-validation-post-cleanup.txt" | awk '{print $1}')
policy_sha256=$(sha256sum "$metadata/no-fallback-post-cleanup-static-policy.json" | awk '{print $1}')
EOF
cat "$metadata/no-fallback-post-cleanup-status.txt"

# Validation writes evidence into the image; normalize its timestamps last.
/ctx/reset-mtimes.sh
