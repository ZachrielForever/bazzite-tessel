#
#     %%%%%%====%%%%%%%%%%
#   %%%%%%%%    %%%%%%%%%%%%%%
#  %%%%%%%%%    %%%%%%%%%%%%%%%%
#  %%%%%%%%%    %%%%%%%%%%%%%%%###
#  %%%%%%%%%    %%%%%%%%%%%%%######
#  ==                  =======######
#  ==                  =========#####
#  %%%%%%%%%    %%%%%%%####======#####
#  %%%%%%%%%    %%%%%#######=====#####
#  %%%%%%%%%    %%%#########=====#####
#  %%%%%%%%%    %%##########=====#####
#  %%%%%%%%%====###########=====######
#   %%%%%%%%====#########======######
#    %%%%%%%=====#####========######
#     %%%%###===============#######
#      %#######==========#########
#        #######################
#          ###################
#              ###########
#
# Welcome to Bazzite! If you're looking to
# build your own, we highly recommend you
# use our custom image template. Forking
# the main repo provides more control, but
# is often unnecessary.
#
# https://github.com/ublue-os/image-template
#
# If you choose to fork this repo, see the
# build_files folder for relevant build
# scripts.
#

ARG BASE_IMAGE_NAME="${BASE_IMAGE_NAME:-kinoite}"
ARG FEDORA_VERSION="${FEDORA_VERSION:-45}"
ARG ARCH="${ARCH:-x86_64}"

ARG BASE_IMAGE="${BASE_IMAGE:-ghcr.io/ublue-os/${BASE_IMAGE_NAME}-main:${FEDORA_VERSION}@sha256:077e709649c0dd45a6aec9063aa579b1f437ae835dbacee2a5c131b5748eea97}"
ARG NVIDIA_BASE="${NVIDIA_BASE:-bazzite}"
ARG KERNEL_FLAVOR="${KERNEL_FLAVOR:-ogc}"
ARG KERNEL_VERSION="${KERNEL_VERSION:-7.3.9-ogc1.1.fc${FEDORA_VERSION}}"
ARG NVIDIA_FLAVOR="${NVIDIA_FLAVOR:-nvidia-open}"
ARG BUILD_DECK="FALSE"
ARG BUILD_NVIDIA="FALSE"
ARG BUILD_TESSEL="TRUE"
ARG TESSEL_SESSION_MODE="deck"
ARG TESSEL_PROOF_MODE="bring-up"
ARG TESSEL_COMMIT=""
ARG AKMODS_IMAGE="ghcr.io/ublue-os/akmods:${KERNEL_FLAVOR}-${FEDORA_VERSION}-${KERNEL_VERSION}@sha256:529e9b098bf9f8584e8213c61abe8287ada452de3041e1686505441278f9d156"
ARG AKMODS_EXTRA_IMAGE="ghcr.io/ublue-os/akmods-extra:${KERNEL_FLAVOR}-${FEDORA_VERSION}-${KERNEL_VERSION}@sha256:1ccdf94618b4cd747c3bd64a86b9dff037b51f179daa1ba6c95dcd7bee79ebeb"
ARG AKMODS_NVIDIA_IMAGE="ghcr.io/ublue-os/akmods-${NVIDIA_FLAVOR}:${KERNEL_FLAVOR}-${FEDORA_VERSION}-${KERNEL_VERSION}@sha256:ef1e6a291d52aa644c2c0183a223376553ee0a8975bcb47ff0400a2035ea2f27"
ARG BREW_IMAGE="ghcr.io/ublue-os/brew:latest@sha256:4f76d1863640cfadda2a9ac44a7617b44df2422f68e3c2309e6b212676307ff6"

FROM ${BASE_IMAGE} AS base-image
FROM ${AKMODS_IMAGE} AS akmods
FROM ${AKMODS_EXTRA_IMAGE} AS akmods-extra
FROM ${AKMODS_NVIDIA_IMAGE} AS akmods-nvidia
FROM ${BREW_IMAGE} AS brew

FROM scratch AS ctx
COPY build_files /
COPY firmware /firmware

FROM scratch AS system_files
COPY system_files /

FROM base-image AS bazzite

ARG IMAGE_NAME="${IMAGE_NAME:-bazzite-tessel-mesa}"
ARG IMAGE_VENDOR="${IMAGE_VENDOR:-ZachrielForever}"
ARG IMAGE_BRANCH="${IMAGE_BRANCH:-local}"
ARG IMAGE_REF=""
ARG IMAGE_TAG=""
ARG BASE_IMAGE_NAME="${BASE_IMAGE_NAME:-kinoite}"
ARG FEDORA_VERSION="${FEDORA_VERSION:-45}"
ARG ARCH
ARG BASE_IMAGE
ARG AKMODS_IMAGE
ARG AKMODS_EXTRA_IMAGE
ARG AKMODS_NVIDIA_IMAGE
ARG BREW_IMAGE
ARG SHA_HEAD_SHORT="${SHA_HEAD_SHORT}"
ARG VERSION_TAG="${VERSION_TAG}"
ARG VERSION_PRETTY="${VERSION_PRETTY}"
ARG KERNEL_FLAVOR
ARG NVIDIA_FLAVOR
ARG BUILD_DECK
ARG BUILD_NVIDIA
ARG BUILD_TESSEL
ARG TESSEL_SESSION_MODE
ARG TESSEL_PROOF_MODE
ARG TESSEL_COMMIT

LABEL io.bazzite-tessel.commit="${TESSEL_COMMIT}" \
      io.bazzite-tessel.session-mode="${TESSEL_SESSION_MODE}" \
      io.bazzite-tessel.proof-mode="${TESSEL_PROOF_MODE}"

RUN --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/cache/libdnf5 \
    --mount=type=cache,dst=/var/log \
    --mount=type=bind,from=akmods,src=/kernel-rpms,dst=/tmp/kernel-rpms \
    --mount=type=bind,from=akmods,src=/rpms/common,dst=/tmp/rpms/common \
    --mount=type=bind,from=akmods,src=/rpms/kmods,dst=/tmp/rpms/kmods \
    --mount=type=bind,from=akmods-extra,src=/rpms/extra,dst=/tmp/rpms/extra \
    --mount=type=bind,from=akmods-extra,src=/rpms/kmods,dst=/tmp/rpms/kmods-extra \
    --mount=type=bind,from=akmods-nvidia,src=/rpms,dst=/tmp/rpms/nvidia \
    --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=bind,from=brew,source=/system_files,target=/tmp/brew_files \
    --mount=type=bind,src=steam_bootstrap,dst=/tmp/steam-bootstrap \
    --mount=type=bind,from=system_files,source=/,target=/tmp/system_files \
    --mount=type=bind,from=tessel-rpms,source=/,target=/run/tessel-rpms,ro \
    --mount=type=tmpfs,dst=/tmp \
    --mount=type=secret,id=GITHUB_TOKEN \
    /ctx/build.sh

RUN --mount=type=cache,dst=/var/cache \
    --mount=type=cache,dst=/var/log \
    --mount=type=bind,from=ctx,source=/,target=/ctx \
    --mount=type=tmpfs,dst=/tmp \
    /ctx/image-info.sh \
    && /ctx/build-initramfs.sh \
    && /ctx/finalize.sh \
    && /ctx/cleanup.sh \
    && /ctx/bazzite-tessel/06-post-cleanup.sh

RUN --mount=type=tmpfs,target=/run \
    --network=none \
    bootc container lint
