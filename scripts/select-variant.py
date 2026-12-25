#!/usr/bin/env python3
"""Variant selection and validation for the Bazzite Tessel variant matrix.

Reads variants/<name>.json (the explicit variant config — see
docs/VARIANTS.md), validates it fail-closed, and emits the selected variant's
build wiring. Workflows use this instead of hardcoding variant paths, so
variant differences are explicit config, not silent behavior changes.

Usage:
    python3 scripts/select-variant.py <variant>                 # JSON summary
    python3 scripts/select-variant.py <variant> --shell        # KEY=VALUE exports
    python3 scripts/select-variant.py <variant> --require-publishable

Exit codes:
    0 — variant valid (and, with --require-publishable, no open gates)
    1 — --require-publishable and open gates remain (each listed on stderr)
    2 — usage error, unknown variant, or schema/validation failure (fail-closed)

The variants directory defaults to <repo>/variants and can be overridden with
TESSEL_VARIANTS_DIR for host-independent fixture tests.
"""

import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
VARIANTS_DIR = Path(os.environ.get("TESSEL_VARIANTS_DIR", ROOT / "variants"))

VARIANT_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
COMMIT = re.compile(r"[0-9a-f]{40}")
DIGEST_PINNED_IMAGE = re.compile(r"ghcr\.io/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+@sha256:[a-f0-9]{64}")
SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]+")


def safe_path(value):
    """Reject absolute paths, '..' segments, and empty/odd values."""
    if not isinstance(value, str) or not SAFE_PATH.fullmatch(value):
        return False
    if value.startswith("/") or value.endswith("/") or ".." in value.split("/"):
        return False
    return True
GAMING_POLICIES = {
    "included-required-fail-loud",
    "included-add-gamemode-fail-loud-rest",
    "suppressed-per-user-request-base-unchanged",
}

# gaming_policy value that declares an explicit, reviewed package ADD list
# (variants/<name>.json gaming_add_packages) instead of assuming the base
# ships those packages. The ADD list is validated fail-closed below.
ADD_LIST_POLICY = "included-add-gamemode-fail-loud-rest"

REQUIRED_KEYS = (
    "variant",
    "description",
    "base_image",
    "base_image_status",
    "base_desktop",
    "containerfile",
    "installer",
    "build_wrapper",
    "patch_manifest",
    "workflow",
    "system_files_allowlist",
    "shared_payloads",
    "tessel_ref",
    "gaming_policy",
    "desktop_only",
    "hardwareValidated",
    "open_gates",
)


class VariantError(RuntimeError):
    """A variant config is missing, unknown, or fails validation."""


def fail(message):
    raise VariantError(message)


def load_variant(name):
    if not VARIANT_NAME.fullmatch(name or ""):
        fail(f"unsafe variant name: {name!r}")
    path = VARIANTS_DIR / f"{name}.json"
    if not path.is_file():
        fail(f"unknown variant {name!r}: {path} does not exist")
    try:
        config = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        fail(f"variants/{name}.json is not valid JSON: {exc}")
    if not isinstance(config, dict):
        fail(f"variants/{name}.json must contain a JSON object")
    return config


def validate(config, name):
    """Fail-closed schema + wiring validation. Returns the config."""
    for key in REQUIRED_KEYS:
        if key not in config:
            fail(f"variants/{name}.json missing required key: {key}")
    if config["variant"] != name:
        fail(f"variants/{name}.json variant field {config['variant']!r} != {name!r}")

    for key in ("description", "base_image_status", "base_desktop", "containerfile",
                "installer", "build_wrapper", "patch_manifest", "workflow",
                "tessel_ref", "gaming_policy"):
        if not isinstance(config[key], str) or not config[key]:
            fail(f"variants/{name}.json key {key} must be a non-empty string")

    if not COMMIT.fullmatch(config["tessel_ref"]):
        fail(f"variants/{name}.json tessel_ref must be a full 40-hex commit")

    base_image = config["base_image"]
    if base_image is not None:
        if not isinstance(base_image, str) or not DIGEST_PINNED_IMAGE.fullmatch(base_image):
            fail(f"variants/{name}.json base_image must be null or a digest-pinned ghcr.io image")
    if config["base_image_status"] not in (
        "unknown-required-explicit-input",
        "pinned-verified",
    ):
        fail(f"variants/{name}.json base_image_status is not a known status")
    if base_image is None and config["base_image_status"] != "unknown-required-explicit-input":
        fail(f"variants/{name}.json: null base_image requires base_image_status "
             "'unknown-required-explicit-input'")
    if base_image is not None and config["base_image_status"] != "pinned-verified":
        fail(f"variants/{name}.json: pinned base_image requires base_image_status "
             "'pinned-verified'")

    if config["gaming_policy"] not in GAMING_POLICIES:
        fail(f"variants/{name}.json gaming_policy must be one of {sorted(GAMING_POLICIES)}")

    add_packages = config.get("gaming_add_packages")
    if config["gaming_policy"] == ADD_LIST_POLICY and not isinstance(add_packages, dict):
        fail(f"variants/{name}.json gaming_policy {ADD_LIST_POLICY!r} requires a "
             "gaming_add_packages object declaring the explicit ADD list")
    if add_packages is not None:
        if not isinstance(add_packages, dict) or not add_packages:
            fail(f"variants/{name}.json gaming_add_packages must be a non-empty object")
        for pkg, arches in add_packages.items():
            if not isinstance(pkg, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pkg):
                fail(f"variants/{name}.json gaming_add_packages has an unsafe package name: {pkg!r}")
            if (
                not isinstance(arches, list)
                or not arches
                or not all(isinstance(a, str) and re.fullmatch(r"[a-z0-9_]+", a) for a in arches)
            ):
                fail(f"variants/{name}.json gaming_add_packages[{pkg!r}] must be a non-empty list of arch strings")

    add_repos = config.get("gaming_add_repos")
    if add_repos is not None:
        if not isinstance(add_repos, dict):
            fail(f"variants/{name}.json gaming_add_repos must be an object mapping "
                 "package names to repo names")
        for pkg, repo in add_repos.items():
            if not isinstance(pkg, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", pkg):
                fail(f"variants/{name}.json gaming_add_repos has an unsafe package name: {pkg!r}")
            if not isinstance(repo, str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", repo):
                fail(f"variants/{name}.json gaming_add_repos[{pkg!r}] must be a safe repo name string")
            if not isinstance(add_packages, dict) or pkg not in add_packages:
                fail(f"variants/{name}.json gaming_add_repos[{pkg!r}] has no matching "
                     "gaming_add_packages entry")

    for key in ("desktop_only", "hardwareValidated"):
        if not isinstance(config[key], bool):
            fail(f"variants/{name}.json key {key} must be a boolean")

    for key in ("system_files_allowlist", "shared_payloads", "open_gates"):
        if not isinstance(config[key], list) or not all(isinstance(v, str) for v in config[key]):
            fail(f"variants/{name}.json key {key} must be a list of strings")

    # Referenced wiring must exist in the repository (fail-closed on drift).
    for key in ("containerfile", "installer", "build_wrapper", "workflow"):
        rel = config[key]
        if not safe_path(rel):
            fail(f"variants/{name}.json key {key} has an unsafe path: {rel!r}")
        if not (ROOT / rel).is_file():
            fail(f"variants/{name}.json key {key} points at missing file: {rel}")
    manifest = config["patch_manifest"]
    if not safe_path(manifest) or not (ROOT / manifest).is_dir():
        fail(f"variants/{name}.json patch_manifest points at missing directory: {manifest}")
    for rel in config["system_files_allowlist"] + config["shared_payloads"]:
        if not safe_path(rel):
            fail(f"variants/{name}.json allowlist has an unsafe path: {rel!r}")
        if not (ROOT / rel).exists():
            fail(f"variants/{name}.json allowlist path does not exist: {rel}")
    return config


def shell_exports(config):
    """Emit validated KEY=VALUE exports for workflow use."""
    pairs = {
        "VARIANT": config["variant"],
        "VARIANT_CONTAINERFILE": config["containerfile"],
        "VARIANT_INSTALLER": config["installer"],
        "VARIANT_BUILD_WRAPPER": config["build_wrapper"],
        "VARIANT_PATCH_MANIFEST": config["patch_manifest"],
        "VARIANT_WORKFLOW": config["workflow"],
        "VARIANT_BASE_IMAGE": config["base_image"] or "",
        "VARIANT_BASE_DESKTOP": config["base_desktop"],
        "VARIANT_TESSEL_REF": config["tessel_ref"],
        "VARIANT_GAMING_POLICY": config["gaming_policy"],
    }
    lines = []
    for key, value in pairs.items():
        if not re.fullmatch(r"[A-Za-z0-9._@/:~-]*", value):
            fail(f"refusing to export unsafe value for {key}: {value!r}")
        lines.append(f"{key}={value}")
    return "\n".join(lines)


def main(argv):
    args = argv[1:]
    require_publishable = "--require-publishable" in args
    want_shell = "--shell" in args
    args = [a for a in args if a not in ("--require-publishable", "--shell")]
    if len(args) != 1:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print(f"usage: {argv[0]} <variant> [--shell] [--require-publishable]", file=sys.stderr)
        return 2
    name = args[0]
    try:
        config = validate(load_variant(name), name)
    except VariantError as exc:
        print(f"select-variant: {exc}", file=sys.stderr)
        return 2

    if require_publishable:
        open_gates = config["open_gates"]
        if open_gates:
            print(f"select-variant: variant '{name}' has {len(open_gates)} open gate(s); "
                  "publication is blocked:", file=sys.stderr)
            for gate in open_gates:
                print(f"  - {gate}", file=sys.stderr)
            return 1

    if want_shell:
        try:
            print(shell_exports(config))
        except VariantError as exc:
            print(f"select-variant: {exc}", file=sys.stderr)
            return 2
    else:
        summary = {
            "variant": config["variant"],
            "containerfile": config["containerfile"],
            "installer": config["installer"],
            "build_wrapper": config["build_wrapper"],
            "patch_manifest": config["patch_manifest"],
            "workflow": config["workflow"],
            "base_image": config["base_image"],
            "base_image_status": config["base_image_status"],
            "base_desktop": config["base_desktop"],
            "tessel_ref": config["tessel_ref"],
            "gaming_policy": config["gaming_policy"],
            "gaming_add_packages": config.get("gaming_add_packages"),
            "gaming_add_repos": config.get("gaming_add_repos"),
            "desktop_only": config["desktop_only"],
            "hardwareValidated": config["hardwareValidated"],
            "open_gates": config["open_gates"],
        }
        print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
