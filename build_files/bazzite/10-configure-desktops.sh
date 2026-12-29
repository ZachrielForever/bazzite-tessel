#!/usr/bin/env bash
#
# Configure the temporary Kinoite build scaffold plus common packages.
#
set -xeuo pipefail

echo "::group::Configure desktop environments"
trap 'echo "::endgroup::"' EXIT

# -- Configure the temporary Kinoite build scaffold --
# GNOME/Silverblue is outside this repository's scope. The final Tessel-only
# package manifest will remove the retained Plasma scaffold explicitly.
echo "==> Configuring desktop environment..."
if [[ "${BASE_IMAGE_NAME}" != "kinoite" ]]; then
    echo "Only the Kinoite source scaffold is supported" >&2
    exit 1
fi
/ctx/bazzite/desktop_env/configure-kde.sh

# -- Install common packages --
# Install rom-properties-utils for the source build.
echo "==> Installing common packages..."
dnf5 -y install rom-properties-utils
