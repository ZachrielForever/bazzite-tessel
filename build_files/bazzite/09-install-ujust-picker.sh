#!/usr/bin/env bash
#
# Install ujust-picker from the reviewed GitHub release for the Bazzite image.
#
set -xeuo pipefail

echo "::group::Install ujust picker"
trap 'echo "::endgroup::"' EXIT

# -- Download the pinned x86_64 binary and verify its recorded SHA-256 --
echo "==> Downloading ujust-picker..."
/ctx/tools/verified-download ujust-picker /usr/bin/ujust-picker

# -- Set permissions and component attribute --
echo "==> Configuring ujust-picker..."
chmod +x /usr/bin/ujust-picker
setfattr \
    -n user.component \
    -v "ujust-picker" \
    /usr/bin/ujust-picker
