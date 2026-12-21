# Thin derivative: retain the selected Bazzite Deck foundation.
ARG BASE_IMAGE=ghcr.io/ublue-os/bazzite-deck:stable
FROM ${BASE_IMAGE}

ARG FEDORA_VERSION=45
ARG BASE_DESKTOP=kde
ARG IMAGE_SOURCE=https://github.com/GloriousEggroll/tessel-desktop
ARG TESSEL_COMMIT=unknown
LABEL org.opencontainers.image.title="Bazzite Tessel (experimental)" \
      org.opencontainers.image.description="Unofficial Bazzite Deck ${BASE_DESKTOP} derivative with Tessel Desktop" \
      org.opencontainers.image.source="${IMAGE_SOURCE}" \
      io.bazzite-tessel.upstream-commit="${TESSEL_COMMIT}" \
      io.bazzite-tessel.base-desktop="${BASE_DESKTOP}"

COPY system_files/ /
RUN --mount=type=bind,source=rpms,target=/run/tessel-rpms,ro \
    --mount=type=bind,source=scripts/install-tessel.sh,target=/run/install-tessel.sh,ro \
    /bin/bash /run/install-tessel.sh "${FEDORA_VERSION}" "${BASE_DESKTOP}"

# Match upstream Bazzite: bootc-native images no longer use ostree container commit.
RUN --mount=type=tmpfs,target=/run \
    --network=none \
    bootc container lint
