#!/usr/bin/env bash
set -Eeuo pipefail
trap 'echo "No-fallback purge failed at line $LINENO: $BASH_COMMAND" >&2' ERR

[[ "${TESSEL_PROOF_MODE}" == "no-fallback-static" ]]
[[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]]
[[ "${TESSEL_SESSION_MODE}" == "deck" ]]
[[ "${BUILD_DECK}" == "TRUE" && "${BUILD_NVIDIA}" == "FALSE" ]]

manifest=/ctx/bazzite-tessel/manifests/no-fallback-r4
guard=/ctx/bazzite-tessel/manifest_guard.py
metadata=/usr/share/ublue-os/tessel
work=$(mktemp -d /tmp/tessel-no-fallback-purge.XXXXXX)
trap 'rm -rf -- "$work"' EXIT

python3 "$guard" summary "$manifest" | tee "$work/summary.json"
python3 "$guard" snapshot > "$work/pre.txt"
python3 "$guard" verify-pre "$manifest" "$work/pre.txt" | tee "$work/pre-verify.json"
python3 "$guard" specs "$manifest" > "$work/specs.txt"
mapfile -t specs < "$work/specs.txt"
(( ${#specs[@]} == 207 )) || {
    echo "Expected exactly 207 reviewed removal specs, got ${#specs[@]}" >&2
    exit 1
}

# DNF5 writes its package table to stdout and the confirmation/abort to
# stderr.  Keep both streams for independent verification and evidence.
export LC_ALL=C
# Status 1 is the expected confirmation abort, not an ERR-trap failure.
trap - ERR
set +e
dnf5 --assumeno --cacheonly remove --no-autoremove "${specs[@]}" \
    > "$work/preflight.log" 2> "$work/preflight.stderr"
preflight_status=$?
set -e
trap 'echo "No-fallback purge failed at line $LINENO: $BASH_COMMAND" >&2' ERR
if (( preflight_status != 1 )); then
    echo "DNF preflight returned $preflight_status instead of the expected abort status 1" >&2
    cat "$work/preflight.log" "$work/preflight.stderr" >&2
    exit 1
fi
python3 "$guard" verify-dnf "$manifest" "$work/preflight.log" "$work/preflight.stderr" \
    | tee "$work/preflight-verify.json"

# The dry-run must not change even one RPM identity or hash.
python3 "$guard" snapshot > "$work/preflight-post.txt"
cmp "$work/pre.txt" "$work/preflight-post.txt"

# Only the exact reviewed transaction is allowed to proceed.  The post
# inventory guard below is deliberately independent of DNF's own summary.
trap - ERR
set +e
dnf5 -y --cacheonly remove --no-autoremove "${specs[@]}" \
    > "$work/remove.log" 2> "$work/remove.stderr"
remove_status=$?
set -e
trap 'echo "No-fallback purge failed at line $LINENO: $BASH_COMMAND" >&2' ERR
if (( remove_status != 0 )); then
    echo "Reviewed DNF removal failed with status $remove_status" >&2
    cat "$work/remove.log" "$work/remove.stderr" >&2
    exit "$remove_status"
fi
python3 "$guard" snapshot > "$work/post.txt"
python3 "$guard" verify-post "$manifest" "$work/post.txt" | tee "$work/post-verify.json"

mkdir -p "$metadata"
cp "$manifest/manifest.json" "$metadata/no-fallback-manifest.json"
cp "$work/summary.json" "$work/pre.txt" "$work/post.txt" "$work/specs.txt" \
    "$work/pre-verify.json" "$work/preflight-verify.json" "$work/post-verify.json" \
    "$work/preflight.log" "$work/preflight.stderr" \
    "$work/remove.log" "$work/remove.stderr" "$metadata/"
cat > "$metadata/no-fallback-status.txt" <<EOF
status=exact-reviewed-purge-passed
scenario=hard-weak
pre_package_count=2617
remove_package_count=207
post_package_count=2410
preflight_exit_status=${preflight_status}
remove_exit_status=${remove_status}
autoremove=disabled
cacheonly=yes
pre_inventory_sha256=$(sha256sum "$work/pre.txt" | awk '{print $1}')
post_inventory_sha256=$(sha256sum "$work/post.txt" | awk '{print $1}')
keep_manifest_sha256=ae027535feaeac79e3a34525cd93c5c1850fe8551d2b7c52f3e8f0f05ebb6bd0
remove_manifest_sha256=d54b23afaf559fb39cceec1b20f7934c9eb928d712985a623973d27335043cbb
runtime_validation=pending
publication=disabled
EOF
cat "$metadata/no-fallback-status.txt"
