#!/usr/bin/env bash
#
# Install new packages and configure tools for Bazzite Deck.
#
# Installs hardware support, input tools, language packs, and gamescope
# enhancements; configures gamescope-session-plus and installs the
# jupiter-dock-updater binary.
#
set -xeuo pipefail

echo "::group::Install packages (Deck)"
trap 'echo "::endgroup::"' EXIT

# -- Install noise suppression packages from Audinux --
echo "==> Installing noise suppression packages from Audinux..."
dnf5 -y install \
    --enable-repo=copr:copr.fedorainfracloud.org:ycollet:audinux \
    ladspa-noise-suppression-for-voice \
    license-noise-suppression-for-voice

# -- Install core packages from Terra repo --
# Install hardware support, input tools, language packs, and utilities.
echo "==> Installing core packages from Terra repo..."
inputplumber_package="inputplumber"
case "${IMAGE_BRANCH}" in
    unstable) inputplumber_package="inputplumber-nightly" ;;
esac

dnf5 -y install \
    jupiter-fan-control \
    jupiter-hw-support-btrfs \
    galileo-mura \
    steamdeck-dsp \
    powerbuttond \
    "${inputplumber_package}" \
    hid-replay \
    gamescope-session-ogui-steam \
    steamos-manager-powerstation \
    gamemode-news-hook \
    vpower \
    steam-notif-daemon \
    acpica-tools \
    sdgyrodsu \
    ibus-pinyin \
    ibus-table-chinese-cangjie \
    ibus-table-chinese-quick \
    socat \
    zstd \
    zenity \
    newt \
    qt6-qtvirtualkeyboard \
    xorg-x11-server-Xvfb \
    python-vdf \
    python-crcmod \
    acpid

# -- Install KDE-specific packages --
# Add the TDP control applet when building for Kinoite.
echo "==> Installing KDE-specific packages..."
if [[ "${BASE_IMAGE_NAME}" == "kinoite" ]]; then
    dnf5 -y install \
        plasma-applet-tdp-control
fi

# -- Configure gamescope-session-plus --
# Set executable permissions and update bootstrap paths and client command.
echo "==> Configuring gamescope-session-plus..."
chmod +x /usr/share/gamescope-session-plus/gamescope-session-plus
sed -i 's/LOG_LEVEL=info/LOG_LEVEL=debug/g' /usr/lib/systemd/system/inputplumber.service

# Keep HOME literal for expansion when the session starts.
# shellcheck disable=SC2016
sed -i \
    -e 's|^export GAMESCOPE_SESSION_STEAM_BOOTSTRAP_ARCHIVE=.*$|export GAMESCOPE_SESSION_STEAM_BOOTSTRAP_ARCHIVE="/usr/share/gamescope-session-plus/bootstrap_steam.tar.zst"|' \
    -e 's|^export GAMESCOPE_SESSION_STEAM_BOOTSTRAP_DIR=.*$|export GAMESCOPE_SESSION_STEAM_BOOTSTRAP_DIR="${HOME}/.local/share"|' \
    /usr/share/gamescope-session-plus/sessions.d/steam

sed -i \
    's|^CLIENTCMD="opengamepadui --overlay-mode|/usr/libexec/hwsupport/non-valve-handheld-hardware \&\& CLIENTCMD="opengamepadui --accessibility disabled --overlay-mode --steam-input --steamos-manager --skip-update-pack|' \
    /usr/share/gamescope-session-plus/sessions.d/ogui-steam

# Patch alsa-ucm-conf for Ally X20
sed -i \
    '/|tas2783|/!s/|rt1318|/|tas2783|rt1318|/' \
    /usr/share/alsa/ucm2/sof-soundwire/sof-soundwire.conf

# -- Install jupiter-dock-updater --
# Clone and deploy the jupiter-dock-updater binary with component metadata.
echo "==> Installing jupiter-dock-updater..."
repository=$(jq -er '.["jupiter-dock-updater"].repository' /ctx/download-pins.json)
commit=$(jq -er '.["jupiter-dock-updater"].commit' /ctx/download-pins.json)
checksums=$(jq -er '.["jupiter-dock-updater"].checksum_manifest' /ctx/download-pins.json)
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test -f "/ctx/$checksums"
test ! -L "/ctx/$checksums"
git clone --quiet --no-checkout "$repository" /tmp/jupiter-dock-updater-bin
git -C /tmp/jupiter-dock-updater-bin checkout --quiet --detach "$commit"
[[ "$(git -C /tmp/jupiter-dock-updater-bin rev-parse HEAD)" == "$commit" ]]
payload=packaged/usr/lib/jupiter-dock-updater
special=$(find "/tmp/jupiter-dock-updater-bin/$payload" ! -type d ! -type f -print -quit)
[[ -z "$special" ]] || {
    echo "Unexpected Jupiter updater file type: $special" >&2; exit 1;
}
(
    cd /tmp/jupiter-dock-updater-bin
    find "$payload" -type f -printf '%P\n' | sort > /tmp/jupiter-actual-files.txt
    sed -nE 's/^[0-9a-f]{64}  packaged\/usr\/lib\/jupiter-dock-updater\/(.+)$/\1/p' \
        "/ctx/$checksums" | sort > /tmp/jupiter-expected-files.txt
    diff -u /tmp/jupiter-expected-files.txt /tmp/jupiter-actual-files.txt
    sha256sum --check "/ctx/$checksums"
)

mv -v /tmp/jupiter-dock-updater-bin/packaged/usr/lib/jupiter-dock-updater /usr/libexec/jupiter-dock-updater
setfattr \
    -n user.component \
    -v "jupiter-dock-updater" \
    /usr/libexec/jupiter-dock-updater/*

# -- Create steamos-logger symlinks --
# Alias steamos-logger as steamos-info, steamos-notice, and steamos-warning.
echo "==> Creating steamos-logger symlinks..."
ln -s /usr/bin/steamos-logger /usr/bin/steamos-info
ln -s /usr/bin/steamos-logger /usr/bin/steamos-notice
ln -s /usr/bin/steamos-logger /usr/bin/steamos-warning
