#!/usr/bin/bash

IMAGE_INFO="/usr/share/ublue-os/image-info.json"
METADATA_FILTER="/usr/share/ublue-os/tessel/image-metadata.jq"
# This file is sourced by login shells. Missing/damaged/multi-document metadata
# must not abort the shell or select the removed KDE askpass helper.
SUDO_ASKPASS='/usr/libexec/openssh/gnome-ssh-askpass'
if [[ -s "$IMAGE_INFO" ]] && \
    METADATA=$(jq -er -s -f "$METADATA_FILTER" < "$IMAGE_INFO" 2>/dev/null); then
  IFS=$'\t' read -r \
    IMAGE_NAME BASE_IMAGE_NAME IMAGE_BRANCH BUILD_DECK BUILD_NVIDIA BUILD_TESSEL \
    TESSEL_SESSION_MODE TESSEL_PROOF_MODE DESKTOP_ENVIRONMENT DESKTOP_SESSION \
    FEDORA_VERSION IMAGE_REF IMAGE_TAG TESSEL_COMMIT \
      METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY <<< "$METADATA"
  case "$TESSEL_PROOF_MODE" in
    no-fallback-static)
      # openssh-askpass retains its upstream gnome-ssh-askpass filename; this
      # is not a GNOME desktop dependency or fallback session.
      SUDO_ASKPASS='/usr/libexec/openssh/gnome-ssh-askpass'
      ;;
    bring-up)
      if [[ ${BASE_IMAGE_NAME} == 'kinoite' ]]; then
        SUDO_ASKPASS='/usr/bin/ksshaskpass'
      else
        SUDO_ASKPASS='/usr/libexec/openssh/gnome-ssh-askpass'
      fi
      ;;
  esac
fi
export SUDO_ASKPASS
