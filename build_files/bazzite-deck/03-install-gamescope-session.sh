#!/usr/bin/env bash
#
# Install Gamescope Session supporting files for Bazzite.
#
# Installs the Steam bootstrap archive used by gamescope-session-plus
# and sets component metadata attributes for tracking.
#
set -xeuo pipefail

echo "::group::Install gamescope session"
trap 'echo "::endgroup::"' EXIT

# -- Create gamescope-session-plus directory --
# Ensure the target directory exists before writing files.
echo "==> Creating gamescope-session-plus directory..."
mkdir -p /usr/share/gamescope-session-plus/

# -- Build the Steam bootstrap from the reviewed, tracked manifest --
# Package downloads are accepted only when their size and SHA-256 match the
# manifest. No moving "current" manifest or unverified prebuilt archive is used.
STEAM_BOOTSTRAP=/usr/share/gamescope-session-plus/bootstrap_steam.tar.zst
manifest=/tmp/steam-bootstrap/steam_client_steamdeck_stable_steamrt64.manifest
test -f "$manifest"
test ! -L "$manifest"
expected=$(jq -er '.["steam-bootstrap-manifest"].sha256' /ctx/download-pins.json)
actual=$(sha256sum "$manifest" | cut -d' ' -f1)
[[ "$actual" == "$expected" ]] || {
    echo "Steam bootstrap manifest SHA-256 mismatch" >&2; exit 1;
}
echo "==> Building Steam bootstrap archive from the pinned manifest..."
/ctx/tools/steam-bootstrap "$manifest" "${STEAM_BOOTSTRAP}"

# -- Set component metadata attributes --
# Tag the bootstrap archive with component and update-interval for tracking.
echo "==> Setting component metadata attributes..."
setfattr \
    -n user.component \
    -v "steam-bootstrap" \
    "${STEAM_BOOTSTRAP}"

setfattr \
    -n user.update-interval \
    -v "yearly" \
    "${STEAM_BOOTSTRAP}"
