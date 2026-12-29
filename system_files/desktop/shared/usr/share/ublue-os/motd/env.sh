#!/usr/bin/env sh
# KEEP THIS SMALL
# This will run on every shell that a user starts up.

MOTD_IMAGE_INFO_FILE="${MOTD_IMAGE_INFO_FILE:-/usr/share/ublue-os/image-info.json}"
MOTD_METADATA_FILTER="/usr/share/ublue-os/tessel/image-metadata.jq"
MOTD_IMAGE_NAME=""
MOTD_IMAGE_BRANCH=""
MOTD_IMAGE_TAG=""
if MOTD_METADATA=$(jq -er -s -f "$MOTD_METADATA_FILTER" < "$MOTD_IMAGE_INFO_FILE" 2>/dev/null); then
	MOTD_OLD_IFS=$IFS
	IFS=$(printf '\t')
	read -r MOTD_PARSED_IMAGE_NAME MOTD_PARSED_BASE_IMAGE_NAME MOTD_PARSED_IMAGE_BRANCH \
		MOTD_PARSED_BUILD_DECK MOTD_PARSED_BUILD_NVIDIA MOTD_PARSED_BUILD_TESSEL \
		MOTD_PARSED_SESSION_MODE MOTD_PARSED_PROOF_MODE MOTD_PARSED_DESKTOP_ENVIRONMENT \
		MOTD_PARSED_DESKTOP_SESSION MOTD_PARSED_FEDORA_VERSION MOTD_PARSED_IMAGE_REF \
		MOTD_PARSED_IMAGE_TAG MOTD_PARSED_TESSEL_COMMIT \
		MOTD_PARSED_IMAGE_VENDOR MOTD_PARSED_VERSION MOTD_PARSED_VERSION_PRETTY <<EOF
$MOTD_METADATA
EOF
	IFS=$MOTD_OLD_IFS
	MOTD_IMAGE_NAME=$(printf '%s' "$MOTD_PARSED_IMAGE_REF" | sed 's@ostree-image-signed:docker://@@')
	MOTD_IMAGE_BRANCH=$MOTD_PARSED_IMAGE_BRANCH
	MOTD_IMAGE_TAG=$MOTD_PARSED_IMAGE_TAG
fi
export MOTD_IMAGE_NAME MOTD_IMAGE_BRANCH MOTD_IMAGE_TAG
case "${LC_MESSAGES:-${LANG:-C}}" in
  sv*)
    export MOTD_TEMPLATE_FILE="${MOTD_TEMPLATE_FILE:-/usr/share/ublue-os/motd/template.sv.md}"
    export MOTD_TIP_DIRECTORY="${MOTD_TIP_DIRECTORY:-/usr/share/ublue-os/motd/tips/sv}"
    ;;
esac
export MOTD_TIP="${MOTD_TIP:-"$(/usr/bin/cat "${MOTD_TIP_DIRECTORY:-/usr/share/ublue-os/motd/tips}"/*.md 2>/dev/null | shuf -n 1)"}"
GREENBOOT=""
if [ -f /etc/motd.d/boot-status ]; then
	if grep -q "status is GREEN" /etc/motd.d/boot-status; then
		GREENBOOT='Boot Status: Healthy 󰄳'
	else
		GREENBOOT=$(cat /etc/motd.d/boot-status)
	fi
fi
export MOTD_GREENBOOT="$GREENBOOT"
