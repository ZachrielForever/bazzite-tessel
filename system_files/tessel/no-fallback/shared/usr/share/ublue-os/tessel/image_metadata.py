#!/usr/bin/python3
"""Complete typed image-metadata validation for Tessel security helpers.

This module is loaded from a fixed path relative to the installed helper.  It
mirrors image-metadata.jq for the no-fallback policy: one JSON object, nonempty
string fields, explicit build flags, and the exact variant tuple are required.
"""

from __future__ import annotations

import re


FIELDS = (
    "image-name",
    "base-image-name",
    "image-branch",
    "build-deck",
    "build-nvidia",
    "build-tessel",
    "tessel-session-mode",
    "tessel-proof-mode",
    "desktop-environment",
    "desktop-session",
    "fedora-version",
    "image-ref",
    "image-tag",
    "tessel-commit",
    "image-vendor",
    "version",
    "version-pretty",
)
COMMIT = re.compile(r"[0-9a-f]{40}")
VERSION = re.compile(r"45\.[A-Za-z0-9._-]+")
IMAGE_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}")
VARIANTS = {
    "bazzite-tessel-mesa": {
        "base-image-name": "kinoite",
        "build-deck": "TRUE",
        "build-nvidia": "FALSE",
        "build-tessel": "TRUE",
        "tessel-session-mode": "deck",
        "desktop-environment": "tessel",
        "desktop-session": "tessel.desktop",
        "fedora-version": "45",
    },
    "bazzite-tessel-nvidia-open": {
        "base-image-name": "kinoite",
        "build-deck": "FALSE",
        "build-nvidia": "TRUE",
        "build-tessel": "TRUE",
        "tessel-session-mode": "desktop",
        "desktop-environment": "tessel",
        "desktop-session": "tessel.desktop",
        "fedora-version": "45",
    },
}


class MetadataError(ValueError):
    pass


def validate_no_fallback(info: dict) -> dict[str, str]:
    """Return the validated tuple or raise MetadataError without guessing."""
    if not isinstance(info, dict):
        raise MetadataError("image metadata root must be an object")
    values: dict[str, str] = {}
    for field in FIELDS:
        value = info.get(field)
        if not isinstance(value, str) or not value:
            raise MetadataError(f"invalid nonempty string metadata field: {field}")
        values[field] = value
    for field in ("build-deck", "build-nvidia", "build-tessel"):
        if values[field] not in {"TRUE", "FALSE"}:
            raise MetadataError(f"invalid build flag metadata field: {field}")
    if values["tessel-proof-mode"] != "no-fallback-static":
        raise MetadataError("security helpers require no-fallback-static metadata")
    image = values["image-name"]
    expected = VARIANTS.get(image)
    if expected is None:
        raise MetadataError(f"unsupported no-fallback image identity: {image}")
    for field, expected_value in expected.items():
        if values[field] != expected_value:
            raise MetadataError(f"inconsistent no-fallback metadata field: {field}")
    if COMMIT.fullmatch(values["tessel-commit"]) is None:
        raise MetadataError("invalid no-fallback Tessel commit metadata")
    if (
        values["image-vendor"] != "ZachrielForever"
        or VERSION.fullmatch(values["version"]) is None
        or not values["version-pretty"].startswith("Local proof")
    ):
        raise MetadataError("invalid no-fallback producer identity metadata")
    expected_ref = f"containers-storage:localhost/{image}:{values['image-tag']}"
    if values["image-ref"] != expected_ref or IMAGE_TAG.fullmatch(values["image-tag"]) is None:
        raise MetadataError("invalid no-fallback local image reference metadata")
    return values
