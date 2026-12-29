# Set Game Mode as the default deck login session
set-default-game-mode:
    #!/usr/bin/bash
    set -euo pipefail
    IMAGE_INFO=/usr/share/ublue-os/image-info.json
    METADATA_FILTER=/usr/share/ublue-os/tessel/image-metadata.jq
    if [[ ! -s "$IMAGE_INFO" ]] || ! METADATA=$(jq -er -s -f "$METADATA_FILTER" < "$IMAGE_INFO" 2>/dev/null); then
      echo "Valid, complete Tessel image metadata is required; refusing legacy session switching" >&2
      exit 1
    fi
    IFS=$'\t' read -r \
      IMAGE_NAME BASE_IMAGE_NAME IMAGE_BRANCH BUILD_DECK BUILD_NVIDIA BUILD_TESSEL \
      TESSEL_SESSION_MODE TESSEL_PROOF_MODE DESKTOP_ENVIRONMENT DESKTOP_SESSION \
      FEDORA_VERSION IMAGE_REF IMAGE_TAG TESSEL_COMMIT \
        METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY <<< "$METADATA"
    case "$TESSEL_PROOF_MODE" in bring-up|no-fallback-static) ;; *) exit 1 ;; esac
    if [[ "$TESSEL_PROOF_MODE" == "no-fallback-static" ]]; then
      /usr/libexec/bazzite-tessel-session-choice set gamescope-session-ogui-steam
    else
      steamosctl set-default-login-mode game
    fi

# Set Desktop Mode as the default deck login session
set-default-desktop:
    #!/usr/bin/bash
    set -euo pipefail
    IMAGE_INFO=/usr/share/ublue-os/image-info.json
    METADATA_FILTER=/usr/share/ublue-os/tessel/image-metadata.jq
    if [[ ! -s "$IMAGE_INFO" ]] || ! METADATA=$(jq -er -s -f "$METADATA_FILTER" < "$IMAGE_INFO" 2>/dev/null); then
      echo "Valid, complete Tessel image metadata is required; refusing legacy session switching" >&2
      exit 1
    fi
    IFS=$'\t' read -r \
      IMAGE_NAME BASE_IMAGE_NAME IMAGE_BRANCH BUILD_DECK BUILD_NVIDIA BUILD_TESSEL \
      TESSEL_SESSION_MODE TESSEL_PROOF_MODE DESKTOP_ENVIRONMENT DESKTOP_SESSION \
      FEDORA_VERSION IMAGE_REF IMAGE_TAG TESSEL_COMMIT \
        METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY <<< "$METADATA"
    case "$TESSEL_PROOF_MODE" in bring-up|no-fallback-static) ;; *) exit 1 ;; esac
    if [[ "$TESSEL_PROOF_MODE" == "no-fallback-static" ]]; then
      /usr/libexec/bazzite-tessel-session-choice set tessel
    else
      steamosctl set-default-login-mode desktop
    fi

# Report the saved default in the form expected by the first-run UI.
deck-session-status:
    #!/usr/bin/bash
    set -euo pipefail
    IMAGE_INFO=/usr/share/ublue-os/image-info.json
    METADATA_FILTER=/usr/share/ublue-os/tessel/image-metadata.jq
    if [[ ! -s "$IMAGE_INFO" ]] || ! METADATA=$(jq -er -s -f "$METADATA_FILTER" < "$IMAGE_INFO" 2>/dev/null); then
      echo "Valid, complete Tessel image metadata is required; refusing legacy session switching" >&2
      exit 1
    fi
    IFS=$'\t' read -r \
      IMAGE_NAME BASE_IMAGE_NAME IMAGE_BRANCH BUILD_DECK BUILD_NVIDIA BUILD_TESSEL \
      TESSEL_SESSION_MODE TESSEL_PROOF_MODE DESKTOP_ENVIRONMENT DESKTOP_SESSION \
      FEDORA_VERSION IMAGE_REF IMAGE_TAG TESSEL_COMMIT \
        METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY <<< "$METADATA"
    case "$TESSEL_PROOF_MODE" in bring-up|no-fallback-static) ;; *) exit 1 ;; esac
    if [[ "$TESSEL_PROOF_MODE" == "no-fallback-static" ]]; then
      case "$(/usr/libexec/bazzite-tessel-session-choice effective)" in
        gamescope-session-ogui-steam|gamescope-session-steam) echo game ;;
        tessel) echo desktop ;;
        greeter) echo greeter ;;
        *) echo "Invalid effective Tessel session" >&2; exit 1 ;;
      esac
    else
      steamosctl get-default-login-mode
    fi
