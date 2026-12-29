#!/usr/bin/env bash
#
# Install new packages, apply system configuration changes, and set up
# services for the Bazzite image.
#
set -xeuo pipefail

echo "::group::Install packages"
trap 'echo "::endgroup::"' EXIT

# -- Install Nerd Fonts --
echo "==> Installing Nerd Fonts..."
dnf5 -y install \
    --enable-repo=copr:copr.fedorainfracloud.org:che:nerd-fonts \
    nerd-fonts

# -- Install core packages --
# Install the main set of packages required for the Bazzite image.
echo "==> Installing core packages..."
dnf5 -y install \
    scx-scheds \
    scx-tools \
    bpftune \
    bpfrag \
    fuse-libs \
    uld \
    bazaar \
    greenboot \
    greenboot-default-health-checks \
    ublue-os-selinux-workarounds \
    bazzite-updater \
    ScopeBuddy \
    twitter-twemoji-fonts \
    google-noto-sans-cjk-fonts \
    lato-fonts \
    fira-code-fonts \
    python3-pip \
    python3-tkinter \
    libadwaita \
    bees \
    xwininfo \
    usbip \
    compsize \
    ryzenadj \
    input-remapper \
    libinput-utils \
    i2c-tools \
    lm_sensors \
    iio-sensor-proxy \
    fw-fanctrl \
    framework-system \
    udica \
    ladspa-caps-plugins \
    alsa-plugins-a52 \
    pipewire-module-filter-chain-sofa \
    python3-icoextract \
    tailscale \
    webapp-manager \
    btop \
    amdsmi \
    duf \
    fish \
    lshw \
    xdotool \
    wmctrl \
    libcec \
    linux-cec \
    inputattach-cec-units \
    linuxconsoletools \
    v4l-utils \
    yad \
    f3 \
    lzip \
    p7zip \
    p7zip-plugins \
    rar \
    libxcrypt-compat \
    vulkan-tools \
    vulkan-low-latency-layer \
    game-devices-udev \
    openrgb-udev-rules \
    xwiimote-ng \
    fastfetch \
    glow \
    gum \
    vim \
    msedit \
    cockpit-networkmanager \
    cockpit-podman \
    cockpit-system \
    cockpit-files \
    cockpit-storaged \
    ydotool \
    stress-ng \
    snapper \
    btrfs-assistant \
    btrfsmaintenance \
    edk2-ovmf \
    lsb_release \
    uupd \
    ds-inhibit \
    rocm-opencl \
    rocm-clinfo \
    rocm-smi \
    waydroid \
    python3-pyclip \
    cage \
    wlr-randr \
    bazzite-portal \
    kernel-tools \
    ls-iommu \
    sbsigntools \
    xdg-native-messaging-proxy \
    cicpoffs \
    openssl3-libs \
    ddcutil \
    libddcutil \
    toolbox

# -- Replace switcheroo-control with cardwire --
# Swap in cardwire (and its GUI) from the Terra repository.
echo "==> Installing cardwire from Terra repository..."
dnf5 -y swap \
    --repo terra \
    switcheroo-control cardwire

dnf5 -y install \
    cardwire-gui

# -- Disable unnecessary services --
# Mask services that are not needed on the Bazzite image.
echo "==> Disabling unnecessary services..."
ln -s /dev/null /etc/NetworkManager/dispatcher.d/04-iscsi
systemctl mask iscsi
systemctl mask systemd-remount-fs.service
systemctl mask fedora-atomic-desktop-appstream-cache-refresh

# -- Install extest libraries for both architectures --
echo "==> Installing extest libraries..."
mkdir -p /usr/lib/extest /usr/lib64/extest

/ctx/tools/verified-download \
    libextest.so /usr/lib/extest/libextest.so
/ctx/tools/verified-download \
    libextest64.so /usr/lib64/extest/libextest.so

# -- Install Sunshine postinst script --
# Download and make executable the Sunshine post-installation script.
echo "==> Installing Sunshine postinst script..."
/ctx/tools/verified-download \
    sunshine-postinst /usr/libexec/sunshine-postinst

chmod +x /usr/libexec/sunshine-postinst

# -- Create autostart directory --
echo "==> Creating autostart directory..."
mkdir -p /etc/xdg/autostart

# -- Apply system patches --
# Patch waydroid-network script and btrfs-assistant-launcher for compatibility.
echo "==> Applying system patches..."
sed -i~ -E \
    's/=.\$\(command -v (nft|ip6?tables-legacy).*/=/g' \
    /usr/lib/waydroid/data/scripts/waydroid-net.sh

# Match the literal runtime variable in the launcher.
# shellcheck disable=SC2016
sed -i \
    's/ --xdg-runtime=\\"${XDG_RUNTIME_DIR}\\"//g' \
    /usr/bin/btrfs-assistant-launcher
