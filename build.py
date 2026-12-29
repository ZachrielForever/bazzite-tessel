#!/usr/bin/env python3
"""Local-proof build orchestrator for the two Bazzite Tessel variants.

Quick start:

    ./build.py doctor
    ./build.py images
    ./build.py matrix
    ./build.py resolve --image bazzite-tessel-mesa
    ./build.py build --image bazzite-tessel-mesa \
        --tessel-rpms /path/to/flat-rpms --tessel-commit <full-sha> \
        --tag localhost/bazzite-tessel-mesa:raw

CI usage:

    ./build.py resolve --image X > resolved.json
    ./build.py build --image X --resolved-json resolved.json \
        --tessel-rpms /path/to/flat-rpms --tessel-commit <full-sha> \
        --tag localhost/X:raw
    ./build.py rechunk / sbom / packages / test

Every image tag must be under localhost/. Registry push, signing, attachment,
release-tag resolution, and moving-tag promotion commands are intentionally
not provided. Diagnostic output goes to stderr; JSON/data output goes to
stdout. Global options such as --dry-run go before the subcommand.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import ClassVar

log = logging.getLogger("build")

REPO_ROOT = Path(__file__).resolve().parent
PULL_REGISTRY = "ghcr.io/ublue-os"
IMAGE_VENDOR_DEFAULT = "ZachrielForever"
TESSEL_COMMIT_DEFAULT = "e490fd12ee56cc1178fe629facea10aee6d70ea4"
BASE_IMAGE_DIGEST = "sha256:077e709649c0dd45a6aec9063aa579b1f437ae835dbacee2a5c131b5748eea97"
AKMODS_DIGEST = "sha256:529e9b098bf9f8584e8213c61abe8287ada452de3041e1686505441278f9d156"
AKMODS_EXTRA_DIGEST = "sha256:1ccdf94618b4cd747c3bd64a86b9dff037b51f179daa1ba6c95dcd7bee79ebeb"
AKMODS_NVIDIA_OPEN_DIGEST = "sha256:ef1e6a291d52aa644c2c0183a223376553ee0a8975bcb47ff0400a2035ea2f27"
BREW_IMAGE = "ghcr.io/ublue-os/brew:latest@sha256:4f76d1863640cfadda2a9ac44a7617b44df2422f68e3c2309e6b212676307ff6"
CHUNKAH_IMAGE = "quay.io/coreos/chunkah:latest@sha256:8b56578258d1d10d3e1c7b0f71a4d05317c5fde331c4f483576a1b60e65f0cea"
FEDORA_BUILDER_IMAGE = "registry.fedoraproject.org/fedora:45@sha256:41860454cf28c8c6a5b4196c2c828efecd5dec39ece2969a295dbb700d11895c"

# ---------------------------------------------------------------------------
# Each row is written out explicitly rather than derived from substring
# matching on the image name -- e.g. nvidia_flavor is "nvidia-open" only for
# specific images, not anything matching a naming pattern -- since an
# explicit table is the only version of that logic that's reviewable at a
# glance. test_builder.py asserts these rows are correct for every image.
# ---------------------------------------------------------------------------

DEFAULTS = {
    "fedora_version": 45,
    "kernel_flavor": "ogc",
    "kernel_version": "7.3.9-ogc1.1.fc45",
    "base_image_flavor": "main",
    "arch": "x86_64",
}

# Source baseline imported from ublue-os/bazzite. Keep this exact provenance
# visible while the fork carries only local-proof build and validation commands.
UPSTREAM_BAZZITE_COMMIT = "8fc60394780ae61d5c085ed53602d577599dceb7"
FIRMWARE_COMMIT = "0c6949e2c4766de1312962972238945e6f57f87b"

IMAGES: dict[str, dict] = {
    "bazzite-tessel-mesa": {
        "base_image_name": "kinoite",
        "container_target": "bazzite-deck",
        "nvidia_base": "bazzite-deck",
        "nvidia_flavor": "nvidia-open",
        "install_nvidia": False,
        "build_tessel": True,
        "tessel_session_mode": "deck",
        "tessel_proof_mode": "bring-up",
    },
    "bazzite-tessel-nvidia-open": {
        "base_image_name": "kinoite",
        "container_target": "bazzite-nvidia",
        "nvidia_base": "bazzite",
        "nvidia_flavor": "nvidia-open",
        "install_nvidia": True,
        "build_tessel": True,
        "tessel_session_mode": "desktop",
        "tessel_proof_mode": "bring-up",
    },
}

DEFAULT_IMAGE = "bazzite-tessel-mesa"

IMAGE_LABELS = {
    "org.opencontainers.image.description": (
        "Unofficial Bazzite source variant with Tessel Desktop; local proof only."
    ),
    "org.opencontainers.image.licenses": "Apache-2.0",
    "org.opencontainers.image.source": "https://github.com/ZachrielForever/bazzite-tessel",
    "org.opencontainers.image.title": "Bazzite Tessel",
    "org.opencontainers.image.vendor": "ZachrielForever",
    "org.opencontainers.image.url": "https://github.com/ZachrielForever/bazzite-tessel",
    "io.bazzite-tessel.upstream-bazzite-commit": UPSTREAM_BAZZITE_COMMIT,
}


# ---------------------------------------------------------------------------
# Logging
#
# Logging goes to stderr, data goes to stdout. `matrix`, `images`,
# and `resolve` print JSON that CI consumes via fromJson/$GITHUB_OUTPUT and
# that contributors pipe into jq -- if a log line ever lands on stdout,
# $(./build.py matrix) breaks in a way that's annoying to track down.
# ---------------------------------------------------------------------------


class GitHubActionsFormatter(logging.Formatter):
    """Maps log levels onto GitHub Actions workflow commands.

    DEBUG becomes ::debug::, which Actions hides unless step debugging is
    enabled, so verbose (-v) logging is free in CI. Multi-line messages have
    their newlines escaped to %0A -- GitHub truncates annotation payloads at
    the first literal newline otherwise.
    """

    _COMMANDS: ClassVar[dict[int, str]] = {
        logging.DEBUG: "debug",
        logging.WARNING: "warning",
        logging.ERROR: "error",
        logging.CRITICAL: "error",
    }

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        command = self._COMMANDS.get(record.levelno)
        if command is None:
            return message
        escaped = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return f"::{command}::{escaped}"


class PlainFormatter(logging.Formatter):
    """Format log records for a terminal or a plain log file.

    INFO and DEBUG print the bare message. Warnings and errors print
    "LEVEL: message", with ANSI color only on a real terminal.
    """

    _COLORS: ClassVar[dict[int, str]] = {
        logging.WARNING: "\033[33m",
        logging.ERROR: "\033[31m",
        logging.CRITICAL: "\033[31m",
    }
    _RESET = "\033[0m"

    def __init__(self, color: bool) -> None:
        super().__init__()
        self.color = color

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        if record.levelno <= logging.INFO:
            return message
        prefix = f"{record.levelname}: "
        if self.color:
            color = self._COLORS.get(record.levelno, "")
            return f"{color}{prefix}{message}{self._RESET}"
        return f"{prefix}{message}"


def setup_logging(verbosity: int) -> None:
    level = logging.INFO
    if verbosity > 0:
        level = logging.DEBUG
    elif verbosity < 0:
        level = logging.WARNING

    handler = logging.StreamHandler(sys.stderr)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        handler.setFormatter(GitHubActionsFormatter())
    else:
        handler.setFormatter(PlainFormatter(color=sys.stderr.isatty()))

    root = logging.getLogger("build")
    root.setLevel(level)
    root.handlers.clear()
    root.addHandler(handler)


_group_depth = 0


@contextlib.contextmanager
def group(title: str):
    """::group::/::endgroup:: in Actions, a plain heading locally.

    Actions doesn't support nested groups, so only the outermost group emits
    markers -- nested calls just log a heading instead of producing a
    broken fold.
    """
    global _group_depth
    in_actions = os.environ.get("GITHUB_ACTIONS") == "true"
    is_outermost = _group_depth == 0
    _group_depth += 1
    try:
        if in_actions and is_outermost:
            print(f"::group::{title}", file=sys.stderr)
        else:
            log.info("=== %s ===", title)
        yield
    finally:
        _group_depth -= 1
        if in_actions and is_outermost:
            print("::endgroup::", file=sys.stderr)


# ---------------------------------------------------------------------------
# Subprocess runner
# ---------------------------------------------------------------------------


class CommandError(RuntimeError):
    pass


def run(
    cmd: list[str],
    *,
    dry_run: bool = False,
    capture: bool = False,
    check: bool = True,
    retries: int = 1,
    retry_wait: float = 5.0,
    env: dict | None = None,
    interactive: bool = False,
    cwd: str | Path | None = None,
) -> subprocess.CompletedProcess:
    """Run a command. Streams its output to our stderr unless capture=True.

    Output is streamed rather than captured-and-relogged so that tools like
    buildah and dnf5 render their own progress natively instead of arriving
    line-prefixed and mangled. It goes to stderr, not stdout, because stdout
    is reserved for the JSON that CI parses -- `podman pull` and `podman rmi`
    print image IDs to stdout, which would otherwise land in front of it.
    Only interactive commands (a shell in the image) keep the real stdout.

    Pass capture=True only when the caller parses the output. The command
    line is always logged at INFO; captured output is logged at DEBUG.
    """
    printable = " ".join(cmd)
    log.info("+ %s%s", f"(cd {cwd} && " if cwd else "", printable + (")" if cwd else ""))
    if dry_run:
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    # Desktop AppImage, Python, and dynamic-linker launcher variables can change
    # the identity or behavior of child tools (including Podman and RPM). Builds
    # require a clean base environment while allowing explicit caller overrides.
    run_env = dict(os.environ)
    for variable in (
        "APPIMAGE", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONHOME",
        "LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG",
    ):
        run_env.pop(variable, None)
    run_env.update(env or {})
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            result = subprocess.run(
                cmd,
                check=check,
                capture_output=capture,
                stdout=None if capture or interactive else sys.stderr,
                text=capture,
                env=run_env,
                cwd=cwd,
            )
            if capture:
                log.debug("output: %s", result.stdout)
            return result
        except subprocess.CalledProcessError as exc:
            last_exc = exc
            if attempt < retries:
                log.warning(
                    "command failed (attempt %d/%d), retrying in %ss: %s",
                    attempt, retries, retry_wait, printable,
                )
                time.sleep(retry_wait)
    assert last_exc is not None
    raise CommandError(str(last_exc)) from last_exc

@dataclasses.dataclass
class Variant:
    image: str
    base_image_name: str
    base_image_flavor: str
    container_target: str
    nvidia_base: str
    nvidia_flavor: str
    install_nvidia: bool
    fedora_version: int
    kernel_flavor: str
    kernel_version: str
    arch: str
    build_tessel: bool = False
    tessel_session_mode: str = ""
    tessel_proof_mode: str = ""

    @property
    def base_image(self) -> str:
        return f"{PULL_REGISTRY}/{self.base_image_name}-{self.base_image_flavor}:{self.fedora_version}@{BASE_IMAGE_DIGEST}"

    @property
    def akmods_tag(self) -> str:
        return f"{self.kernel_flavor}-{self.fedora_version}-{self.kernel_version}"

    @property
    def akmods_nvidia_tag(self) -> str:
        # The Containerfile mounts this stage for every variant, including Mesa.
        return self.akmods_tag

    @property
    def akmods_image(self) -> str:
        return f"{PULL_REGISTRY}/akmods:{self.akmods_tag}@{AKMODS_DIGEST}"

    @property
    def akmods_extra_image(self) -> str:
        return f"{PULL_REGISTRY}/akmods-extra:{self.akmods_tag}@{AKMODS_EXTRA_DIGEST}"

    @property
    def akmods_nvidia_image(self) -> str:
        return f"{PULL_REGISTRY}/akmods-{self.nvidia_flavor}:{self.akmods_nvidia_tag}@{AKMODS_NVIDIA_OPEN_DIGEST}"


def get_variant(image: str) -> Variant:
    if image not in IMAGES:
        valid = ", ".join(sorted(IMAGES))
        raise ValueError(f"unknown image {image!r}. Valid images: {valid}")
    fields = {**DEFAULTS, **IMAGES[image]}
    variant = Variant(image=image, **fields)
    validate_variant(variant)
    return variant


def validate_proof_mode(variant: Variant, proof_mode: str) -> None:
    """Allow the new static proof only as an explicit Mesa Deck opt-in."""
    if proof_mode == "bring-up":
        return
    if (
        proof_mode == "no-fallback-static"
        and variant.image == "bazzite-tessel-mesa"
        and variant.tessel_session_mode == "deck"
        and variant.nvidia_base == "bazzite-deck"
        and not variant.install_nvidia
    ):
        return
    raise ValueError(f"{variant.image}: proof mode {proof_mode!r} is not approved for this variant")


def validate_variant(variant: Variant) -> None:
    """Fail closed on combinations outside the two reviewed local-proof contracts."""
    if not variant.build_tessel:
        raise ValueError(f"{variant.image}: non-Tessel images are not supported")
    if variant.tessel_proof_mode != "bring-up":
        raise ValueError(f"{variant.image}: only reviewed bring-up proofs are currently supported")
    if variant.base_image_name != "kinoite":
        raise ValueError(f"{variant.image}: only the kinoite base is supported")
    if variant.nvidia_flavor != "nvidia-open" or variant.kernel_flavor != "ogc":
        raise ValueError(f"{variant.image}: only NVIDIA Open on the ogc kernel is supported")
    if variant.tessel_session_mode == "deck":
        valid = (
            variant.nvidia_base == "bazzite-deck"
            and not variant.install_nvidia
            and variant.container_target == "bazzite-deck"
        )
    elif variant.tessel_session_mode == "desktop":
        valid = (
            variant.nvidia_base == "bazzite"
            and variant.install_nvidia
            and variant.container_target == "bazzite-nvidia"
        )
    else:
        raise ValueError(f"{variant.image}: unknown Tessel session mode")
    if not valid:
        raise ValueError(f"{variant.image}: invalid Deck/NVIDIA/Tessel combination")


def build_args(
    variant: Variant,
    *,
    image_vendor: str = IMAGE_VENDOR_DEFAULT,
    image_branch: str = "stable",
    sha_head_short: str = "",
    version_tag: str = "",
    version_pretty: str = "",
    proof_mode: str | None = None,
) -> dict[str, str]:
    """The --build-arg set passed to `podman/buildah build`."""
    selected_proof_mode = proof_mode or variant.tessel_proof_mode
    validate_proof_mode(variant, selected_proof_mode)
    return {
        "BASE_IMAGE_NAME": variant.base_image_name,
        "FEDORA_VERSION": str(variant.fedora_version),
        "BASE_IMAGE": variant.base_image,
        "IMAGE_NAME": variant.image,
        "IMAGE_VENDOR": image_vendor,
        "IMAGE_BRANCH": image_branch,
        "KERNEL_FLAVOR": variant.kernel_flavor,
        "KERNEL_VERSION": variant.kernel_version,
        "NVIDIA_FLAVOR": variant.nvidia_flavor,
        "NVIDIA_BASE": variant.nvidia_base,
        "AKMODS_IMAGE": variant.akmods_image,
        "AKMODS_EXTRA_IMAGE": variant.akmods_extra_image,
        "AKMODS_NVIDIA_IMAGE": variant.akmods_nvidia_image,
        "BREW_IMAGE": BREW_IMAGE,
        "SHA_HEAD_SHORT": sha_head_short,
        "VERSION_TAG": version_tag,
        "VERSION_PRETTY": version_pretty,
        "ARCH": variant.arch,
        "BUILD_DECK": str(variant.nvidia_base == "bazzite-deck").upper(),
        "BUILD_NVIDIA": str(variant.install_nvidia).upper(),
        "BUILD_TESSEL": str(variant.build_tessel).upper(),
        "TESSEL_SESSION_MODE": variant.tessel_session_mode,
        "TESSEL_PROOF_MODE": selected_proof_mode,
    }


def labels_for(variant: Variant, *, version: str, sha: str, kernel_evr: str) -> dict[str, str]:
    labels = dict(IMAGE_LABELS)
    labels["org.opencontainers.image.revision"] = sha
    labels["org.opencontainers.image.version"] = version
    labels["org.opencontainers.image.created"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    labels["ostree.bootable"] = "true"
    labels["ostree.linux"] = kernel_evr
    return labels


RESOLVED_LABEL_KEYS = set(IMAGE_LABELS) | {
    "org.opencontainers.image.revision",
    "org.opencontainers.image.version",
    "org.opencontainers.image.created",
    "ostree.bootable",
    "ostree.linux",
}


def validate_resolved_metadata(
    variant: Variant,
    data: dict,
    args_dict: dict,
    labels: dict,
) -> None:
    """Fail closed on missing, inconsistent, or fabricated local provenance."""
    if any(not isinstance(key, str) or not isinstance(value, str) or not value for key, value in args_dict.items()):
        raise ValueError("resolved build args must contain nonempty string values")
    if not isinstance(labels, dict) or set(labels) != RESOLVED_LABEL_KEYS:
        raise ValueError("resolved JSON labels do not match the reviewed label schema")
    if any(not isinstance(key, str) or not isinstance(value, str) or not value for key, value in labels.items()):
        raise ValueError("resolved labels must contain nonempty string values")
    for key, value in IMAGE_LABELS.items():
        if labels[key] != value:
            raise ValueError(f"resolved label {key} does not match the reviewed value")

    validate_proof_mode(variant, args_dict["TESSEL_PROOF_MODE"])
    revision = labels["org.opencontainers.image.revision"]
    if re.fullmatch(r"(?:[0-9a-f]{40}|local)", revision) is None:
        raise ValueError("resolved revision must be a full lowercase commit SHA or local")
    if args_dict["SHA_HEAD_SHORT"] != revision[:7]:
        raise ValueError("resolved SHA_HEAD_SHORT does not match the image revision")
    if args_dict["IMAGE_VENDOR"] != IMAGE_VENDOR_DEFAULT or args_dict["IMAGE_BRANCH"] != "local":
        raise ValueError("resolved local-proof vendor/branch metadata is not approved")

    version = args_dict["VERSION_TAG"]
    if re.fullmatch(rf"{variant.fedora_version}\.[A-Za-z0-9._-]+", version) is None:
        raise ValueError("resolved VERSION_TAG is invalid for this Fedora variant")
    if data.get("version") != version or labels["org.opencontainers.image.version"] != version:
        raise ValueError("resolved version metadata is inconsistent")
    if args_dict["VERSION_PRETTY"] != f"Local proof ({revision[:7]})":
        raise ValueError("resolved VERSION_PRETTY does not match the local-proof revision")

    created = labels["org.opencontainers.image.created"]
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", created) is None:
        raise ValueError("resolved image creation timestamp is invalid")
    try:
        datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as error:
        raise ValueError("resolved image creation timestamp is invalid") from error
    if labels["ostree.bootable"] != "true":
        raise ValueError("resolved ostree.bootable label must be true")
    if labels["ostree.linux"] != variant.kernel_version or args_dict["KERNEL_VERSION"] != variant.kernel_version:
        raise ValueError("resolved kernel metadata does not match the reviewed variant")


# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------


def cmd_pins(args: argparse.Namespace) -> int:
    """Print the reviewed external inputs without contacting a registry."""
    variant = get_variant(DEFAULT_IMAGE)
    print(json.dumps({
        "upstream_bazzite_commit": UPSTREAM_BAZZITE_COMMIT,
        "firmware_commit": FIRMWARE_COMMIT,
        "tessel_commit": TESSEL_COMMIT_DEFAULT,
        "fedora_version": variant.fedora_version,
        "kernel_version": variant.kernel_version,
        "base_image": variant.base_image,
        "akmods_image": variant.akmods_image,
        "akmods_extra_image": variant.akmods_extra_image,
        "akmods_nvidia_image": variant.akmods_nvidia_image,
        "brew_image": BREW_IMAGE,
        "chunkah_image": CHUNKAH_IMAGE,
        "fedora_builder_image": FEDORA_BUILDER_IMAGE,
    }, indent=2 if sys.stdout.isatty() else None))
    return 0


def cmd_images(args: argparse.Namespace) -> int:
    print(json.dumps(sorted(IMAGES), indent=2 if sys.stdout.isatty() else None))
    return 0


def cmd_matrix(args: argparse.Namespace) -> int:
    """The CI job matrix: one row per image variant."""
    rows = []
    for image in sorted(IMAGES):
        v = get_variant(image)
        rows.append(
            {
                "image": v.image,
                "base_image": v.base_image,
                "fedora_version": v.fedora_version,
                "kernel_flavor": v.kernel_flavor,
                "kernel_version": v.kernel_version,
                "base_image_flavor": v.base_image_flavor,
                "arch": v.arch,
                "build_deck": v.nvidia_base == "bazzite-deck",
                "build_nvidia": v.install_nvidia,
                "build_tessel": v.build_tessel,
                "tessel_session_mode": v.tessel_session_mode,
                "tessel_proof_mode": v.tessel_proof_mode,
            }
        )
    print(json.dumps({"include": rows}))
    return 0


def parse_firmware_status(output: str) -> str:
    lines = [line for line in output.splitlines() if line.strip()]
    if len(lines) != 1:
        raise ValueError(f"expected exactly one firmware submodule status, got {len(lines)}")
    line = lines[0]
    if len(line) < 42:
        raise ValueError(f"invalid firmware submodule status: {line!r}")
    status = line[0]
    commit = line[1:41]
    remainder = line[41:].strip()
    if status != " ":
        raise ValueError(f"firmware submodule is not cleanly initialized (status {status!r})")
    if commit != FIRMWARE_COMMIT:
        raise ValueError(f"firmware submodule is {commit}, expected {FIRMWARE_COMMIT}")
    fields = remainder.split(maxsplit=1)
    if not fields or fields[0] != "firmware":
        raise ValueError(f"unexpected submodule status path: {line!r}")
    return commit


def verify_firmware() -> str:
    result = run(
        ["git", "submodule", "status", "--", "firmware"],
        capture=True,
        cwd=REPO_ROOT,
    )
    return parse_firmware_status(result.stdout)


def cmd_doctor(args: argparse.Namespace) -> int:
    """First command a new contributor should run."""
    ok = True

    with group("Required tools"):
        for tool in ("podman", "buildah", "skopeo", "jq", "just", "cosign", "git", "rpm"):
            path = shutil.which(tool)
            if path:
                log.info("%-10s OK  (%s)", tool, path)
            else:
                log.error("%-10s MISSING -- install %s before building", tool, tool)
                ok = False
        if shutil.which("podman"):
            result = run(
                ["podman", "version", "--format", "{{.Client.Version}}"],
                capture=True,
                check=False,
            )
            try:
                version = tuple(int(part) for part in result.stdout.strip().split(".")[:2])
            except ValueError:
                version = (0, 0)
            if result.returncode != 0 or version < (5, 3):
                log.error("Podman 5.3 or newer is required for rechunk image mounts")
                ok = False

    with group("Git submodules"):
        try:
            commit = verify_firmware()
            log.info("firmware submodule OK at %s", commit)
        except (CommandError, ValueError) as error:
            log.error("firmware submodule check failed: %s", error)
            log.error("run: git submodule update --init --recursive firmware")
            ok = False

    with group("Disk space"):
        usage = shutil.disk_usage(REPO_ROOT)
        free_gb = usage.free / (1024**3)
        if free_gb < 30:
            log.warning("only %.1fGiB free -- image builds can need 30GiB+", free_gb)
        else:
            log.info("%.1fGiB free", free_gb)

    if ok:
        log.info("doctor: all checks passed")
    else:
        log.error("doctor: fix the issues above before building")
    return 0 if ok else 1


def cmd_resolve(args: argparse.Namespace) -> int:
    """Resolve one variant to local-proof build args and labels, without registry access."""
    variant = get_variant(args.image)
    proof_mode = args.proof_mode or variant.tessel_proof_mode
    validate_proof_mode(variant, proof_mode)
    sha = args.sha or "local"
    if re.fullmatch(r"(?:[0-9a-f]{40}|local)", sha) is None:
        raise ValueError("--sha must be a full lowercase commit SHA or local")
    if args.image_vendor != IMAGE_VENDOR_DEFAULT or args.image_branch != "local":
        raise ValueError("local-proof resolve uses the reviewed vendor and the local branch")
    kernel_evr = args.kernel_evr or variant.kernel_version
    if kernel_evr != variant.kernel_version:
        raise ValueError("local-proof resolve uses the reviewed variant kernel EVR")
    sha_short = sha[:7]
    version = args.version or f"{variant.fedora_version}.local"
    if re.fullmatch(rf"{variant.fedora_version}\.[A-Za-z0-9._-]+", version) is None:
        raise ValueError(f"version {version} does not match Fedora {variant.fedora_version}")
    version_pretty = f"Local proof ({sha_short})"
    tag = canonical_local_tag(args.tag or f"localhost/{variant.image}:local-proof", "tag")
    repository, image_tag = tag.rsplit(":", 1)
    if repository != f"localhost/{variant.image}":
        raise ValueError("local-proof tag repository must match the image variant")
    args_out = build_args(
        variant,
        image_vendor=args.image_vendor,
        image_branch=args.image_branch,
        sha_head_short=sha_short,
        version_tag=version,
        version_pretty=version_pretty,
        proof_mode=proof_mode,
    )
    labels = labels_for(
        variant,
        version=version,
        sha=sha,
        kernel_evr=kernel_evr,
    )
    out = {
        "image": variant.image,
        "base_image": variant.base_image,
        "container_target": variant.container_target,
        "nvidia_base": variant.nvidia_base,
        "nvidia_flavor": variant.nvidia_flavor,
        "install_nvidia": variant.install_nvidia,
        "build_tessel": variant.build_tessel,
        "tessel_session_mode": variant.tessel_session_mode,
        "tessel_proof_mode": proof_mode,
        "akmods_tag": variant.akmods_tag,
        "akmods_nvidia_tag": variant.akmods_nvidia_tag,
        "akmods_image": variant.akmods_image,
        "akmods_extra_image": variant.akmods_extra_image,
        "akmods_nvidia_image": variant.akmods_nvidia_image,
        "brew_image": BREW_IMAGE,
        "local_image": tag,
        "image_ref": f"containers-storage:{tag}",
        "image_tag": image_tag,
        "build_args": args_out,
        "version": version,
        "labels": labels,
    }
    print(json.dumps(out, indent=2 if sys.stdout.isatty() else None))
    return 0


def require_digest_pin(value: str, label: str) -> str:
    prefix, separator, digest = value.rpartition("@sha256:")
    if not prefix or not separator or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError(f"{label} must be pinned to an exact SHA-256 digest")
    return value


def canonical_digest_reference(value: str, label: str) -> str:
    """Return name@sha256:digest, removing an optional tag before the pin."""
    require_digest_pin(value, label)
    name, digest = value.rsplit("@", 1)
    if name.rfind(":") > name.rfind("/"):
        name = name[:name.rfind(":")]
    if not name or any(character.isspace() for character in name):
        raise ValueError(f"{label} has an invalid image repository")
    return f"{name}@{digest}"


def canonical_local_tag(value: str, label: str) -> str:
    """Return one canonical localhost/name:tag form, including default latest."""
    if not value.startswith("localhost/") or "@" in value or any(character.isspace() for character in value):
        raise ValueError(f"{label} must be a localhost tag without a digest or whitespace")
    slash = value.rfind("/")
    colon = value.rfind(":")
    if colon > slash:
        name, tag = value[:colon], value[colon + 1:]
    else:
        name, tag = value, "latest"
    parts = name.split("/")[1:]
    if not parts or any(re.fullmatch(r"[a-z0-9]+(?:[._-]+[a-z0-9]+)*", part) is None for part in parts):
        raise ValueError(f"{label} has an invalid localhost repository: {name}")
    if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}", tag) is None:
        raise ValueError(f"{label} has an invalid tag: {tag!r}")
    return f"{name}:{tag}"


def cmd_build(args: argparse.Namespace) -> int:
    """Build one reviewed variant entirely under a localhost tag."""
    variant = get_variant(args.image)
    labels = {}
    if args.resolved_json:
        data = json.loads(Path(args.resolved_json).read_text())
        if not isinstance(data, dict) or data.get("image") != variant.image:
            raise ValueError("resolved JSON is for a different image variant")
        args_dict = data.get("build_args")
        if not isinstance(args_dict, dict):
            raise ValueError("resolved JSON build_args must be an object")
        proof_mode = data.get("tessel_proof_mode", variant.tessel_proof_mode)
        if not isinstance(proof_mode, str):
            raise ValueError("resolved JSON proof mode must be a string")
        if args.proof_mode is not None and args.proof_mode != proof_mode:
            raise ValueError("--proof-mode conflicts with the resolved JSON proof mode")
        expected_args = build_args(variant, proof_mode=proof_mode)
        metadata_args = {"IMAGE_VENDOR", "IMAGE_BRANCH", "SHA_HEAD_SHORT", "VERSION_TAG", "VERSION_PRETTY"}
        if set(args_dict) != set(expected_args):
            raise ValueError("resolved build args do not match the reviewed variant schema")
        for key in set(expected_args) - metadata_args:
            if args_dict[key] != expected_args[key]:
                raise ValueError(f"resolved build arg {key} does not match the reviewed variant")
        if "labels" not in data:
            raise ValueError("resolved JSON is missing its reviewed labels")
        labels = data["labels"]
        validate_resolved_metadata(variant, data, args_dict, labels)
    else:
        version = f"{variant.fedora_version}.local"
        proof_mode = args.proof_mode or variant.tessel_proof_mode
        args_dict = build_args(
            variant,
            image_branch="local",
            sha_head_short="local",
            version_tag=version,
            version_pretty="Local proof (local)",
            proof_mode=proof_mode,
        )
        labels = labels_for(variant, version=version, sha="local", kernel_evr=variant.kernel_version)

    for key in ("BASE_IMAGE", "AKMODS_IMAGE", "AKMODS_EXTRA_IMAGE", "AKMODS_NVIDIA_IMAGE", "BREW_IMAGE"):
        require_digest_pin(args_dict.get(key, ""), key)

    commit = args.tessel_commit or ""
    if len(commit) != 40 or any(c not in "0123456789abcdef" for c in commit):
        raise ValueError("--tessel-commit must be a full lowercase commit SHA")
    rpms = Path(args.tessel_rpms or (REPO_ROOT / "rpms")).resolve()
    if not args.dry_run:
        if not rpms.is_dir():
            raise ValueError(f"Tessel RPM directory does not exist: {rpms}")
        if not (rpms / "SHA256SUMS").is_file():
            raise ValueError(f"Tessel RPM checksum manifest is missing: {rpms / 'SHA256SUMS'}")

    tag = canonical_local_tag(args.tag or f"localhost/{args.image}:raw", "tag")
    repository, image_tag = tag.rsplit(":", 1)
    if repository != f"localhost/{args.image}":
        raise ValueError("local-proof tag repository must match the image variant")
    image_ref = f"containers-storage:{tag}"
    if args.resolved_json and (
        data.get("local_image") != tag
        or data.get("image_ref") != image_ref
        or data.get("image_tag") != image_tag
    ):
        raise ValueError("resolved JSON local image reference/tag does not match --tag")
    verify_firmware()
    cmd = [args.container_mgr, "build", "-f", "Containerfile"]
    for key, value in args_dict.items():
        cmd.append(f"--build-arg={key}={value}")
    cmd.append(f"--build-arg=TESSEL_COMMIT={commit}")
    cmd.append(f"--build-arg=IMAGE_REF={image_ref}")
    cmd.append(f"--build-arg=IMAGE_TAG={image_tag}")
    cmd.append(f"--build-context=tessel-rpms={rpms}")
    for key, value in labels.items():
        cmd.append(f"--label={key}={value}")
    if args.secret:
        cmd += ["--secret", args.secret]
    cmd += ["--tag", tag, str(REPO_ROOT)]
    run(cmd, dry_run=args.dry_run)
    if args.dry_run:
        log.info("dry run: would build local proof %s without registry publication", tag)
    else:
        log.info("built local proof %s; no registry publication was performed", tag)
    return 0


#: Labels stamped onto the raw build that shouldn't survive into the
#: rechunked image -- ostree bookkeeping from intermediate layers.
STALE_RECHUNK_LABELS = (
    "ostree.commit",
    "ostree.final-diffid",
    "rpmostree.inputhash",
)

#: Empties /run and /tmp while keeping the directories themselves, then
#: commits under the raw tag and records the exact new ID. $1 is the resolved
#: input ID, $2 is the raw tag, and $3 is Buildah's iidfile path.
SCRUB_RUN_TMP = """
container=$(buildah from --pull=never "$1")
mnt=$(buildah mount "$container")
[[ -d "$mnt/run" && ! -L "$mnt/run" && -d "$mnt/tmp" && ! -L "$mnt/tmp" ]] || {
    echo "Raw image /run and /tmp must be real directories" >&2
    exit 1
}
shopt -s nullglob dotglob
entries=("$mnt"/run/* "$mnt"/tmp/*)
if ((${#entries[@]})); then
    rm -rf -- "${entries[@]}"
fi
entries=("$mnt"/run/* "$mnt"/tmp/*)
if ((${#entries[@]})); then
    echo "Failed to empty /run and /tmp completely" >&2
    exit 1
fi
buildah umount "$container"
buildah commit --identity-label=false --iidfile "$3" --rm "$container" "$2"
"""


def rechunk_lock_path(chunked_image: str) -> Path:
    digest = hashlib.sha256(chunked_image.encode()).hexdigest()
    return Path(scratch_dir() or tempfile.gettempdir()) / f"bazzite-tessel-rechunk-{digest}.lock"


def cmd_rechunk(args: argparse.Namespace) -> int:
    """Serialize each output's check-through-tag sequence across rechunk processes."""
    chunked_image = canonical_local_tag(args.chunked_image, "chunked_image")
    args.chunked_image = chunked_image
    lock_path = rechunk_lock_path(chunked_image)
    try:
        lock = lock_path.open("a+")
    except OSError as error:
        raise ValueError(f"unable to open rechunk output lock {lock_path}: {error}") from error
    with lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError(f"another rechunk holds the output lock: {chunked_image}") from error
        except OSError as error:
            raise ValueError(f"unable to lock rechunk output {lock_path}: {error}") from error
        try:
            return _cmd_rechunk(args)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _cmd_rechunk(args: argparse.Namespace) -> int:
    """
    Re-derives the final layer set with chunkah so related files land in
    the same OCI layer (needed for efficient delta updates). chunkah's own
    image is cosign-verified before use, same as the common/brew image
    verification pattern used elsewhere in the ublue-os pipelines. Unlike
    the old rpm-ostree-based rechunk this doesn't need --privileged. /run
    and /tmp are emptied in the raw image first rather than pruned by
    chunkah, so the directories themselves stay in the image.
    """
    raw_image = args.raw_image
    if not raw_image.startswith("localhost/"):
        raw_image = f"localhost/{raw_image}"
    raw_image = canonical_local_tag(raw_image, "raw_image")
    chunked_image = canonical_local_tag(args.chunked_image, "chunked_image")
    chunkah_ref = canonical_digest_reference(args.chunkah_image, "chunkah_image")
    pinned_digest = chunkah_ref.rsplit("@", 1)[1]
    if chunked_image == raw_image:
        raise ValueError("rechunk output must differ from the raw input tag")

    labels = []
    seen_label_keys = set()
    if args.labels_file:
        labels_path = Path(args.labels_file)
        try:
            if labels_path.is_symlink() or not labels_path.is_file():
                raise ValueError(f"labels file must be a readable regular file: {labels_path}")
            label_lines = labels_path.read_text().splitlines()
        except OSError as error:
            raise ValueError(f"unable to read labels file: {labels_path}") from error
        for line in label_lines:
            if not line.strip():
                continue
            key, separator, value = line.partition("=")
            key_pattern = r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*"
            if not separator or re.fullmatch(key_pattern, key) is None or not value:
                raise ValueError(f"invalid rechunk label line: {line!r}")
            if key in seen_label_keys:
                raise ValueError(f"duplicate rechunk label key: {key}")
            seen_label_keys.add(key)
            if key in RESOLVED_LABEL_KEYS or key == "containers.bootc" or key.startswith(("ostree.", "io.bazzite-tessel.")):
                raise ValueError(f"rechunk identity label {key} is inherited and cannot be overridden")
            labels += ["--label", line]

    existing = run(
        ["podman", "image", "exists", chunked_image],
        capture=True,
        check=False,
        dry_run=args.dry_run,
    )
    if not args.dry_run:
        if existing.returncode == 0:
            raise ValueError(f"rechunk output already exists; choose a new localhost tag: {chunked_image}")
        if existing.returncode != 1:
            raise CommandError(f"unable to check rechunk output tag: {chunked_image}")

    raw_input = raw_image
    descriptor, iid_path = tempfile.mkstemp(prefix="bazzite-rechunk-iid-", dir=scratch_dir())
    os.close(descriptor)
    try:
        if not args.dry_run:
            inspected = run(
                ["podman", "image", "inspect", "--format", "{{.Id}}", raw_image],
                capture=True,
            )
            raw_input = inspected.stdout.strip()
            if re.fullmatch(r"[0-9a-f]{64}", raw_input) is None:
                raise RuntimeError(f"Unexpected raw input image ID: {raw_input!r}")
        with group("Emptying /run and /tmp"):
            run(
                [
                    "buildah", "unshare", "bash", "-euo", "pipefail", "-c", SCRUB_RUN_TMP,
                    "bash", raw_input, raw_image, iid_path,
                ],
                dry_run=args.dry_run,
            )
        raw_ref = raw_image
        if not args.dry_run:
            # Never re-read the mutable tag to learn which image was scrubbed.
            raw_ref = Path(iid_path).read_text().strip()
            if raw_ref.startswith("sha256:"):
                raw_ref = raw_ref.removeprefix("sha256:")
            if re.fullmatch(r"[0-9a-f]{64}", raw_ref) is None:
                raise RuntimeError(f"Unexpected post-scrub raw image ID: {raw_ref!r}")
    finally:
        Path(iid_path).unlink(missing_ok=True)

    run(["podman", "pull", chunkah_ref], dry_run=args.dry_run)

    if not args.dry_run:
        inspected = run(
            ["podman", "image", "inspect", "--format", "{{.Digest}}", chunkah_ref],
            capture=True,
        )
        actual_digest = inspected.stdout.strip()
        if actual_digest != pinned_digest:
            raise RuntimeError(
                f"Chunkah digest mismatch: requested {pinned_digest}, Podman reported {actual_digest}"
            )

    with group(f"Verifying {chunkah_ref}"):
        run(
            [
                "cosign", "verify",
                "--certificate-oidc-issuer", "https://token.actions.githubusercontent.com",
                "--certificate-identity-regexp", r"^https://github\.com/coreos/chunkah/",
                chunkah_ref,
            ],
            dry_run=args.dry_run,
        )

    for stale in STALE_RECHUNK_LABELS:
        labels += ["--label", f"{stale}-"]

    with tempfile.TemporaryDirectory(prefix="rechunk-", dir=scratch_dir()) as rechunk_dir:
        config_path = Path(rechunk_dir) / "chunkah-config.json"
        with group("Composing chunked OCI image"):
            # Carries Env, Cmd, and containers.bootc over to the chunked image.
            inspected = run(
                ["podman", "image", "inspect", "--format", "{{json .Config}}", raw_ref],
                capture=True,
                dry_run=args.dry_run,
            )
            if not args.dry_run:
                config_path.write_text(inspected.stdout)

            run(
                [
                    "podman", "run", "--rm", "--pull=never",
                    f"--mount=type=image,src={raw_ref},target=/chunkah",
                    "--volume", f"{config_path}:/chunkah-config.json:ro,Z",
                    "--volume", f"{rechunk_dir}:/run/out:Z",
                    chunkah_ref,
                    "build",
                    "--verbose",
                    "--max-layers", str(args.max_layers),
                    "--prune", "/sysroot/",
                    "--prune", "/run/",
                    *labels,
                    "--config", "/chunkah-config.json",
                    "--output", "oci:/run/out/chunked",
                    "--rootfs", "/chunkah",
                ],
                dry_run=args.dry_run,
            )

        if args.dry_run:
            print(json.dumps({"ref": f"containers-storage:{chunked_image}"}))
            return 0

        pulled = run(["podman", "pull", "--quiet", f"oci:{rechunk_dir}/chunked"], capture=True)
        chunked_id = pulled.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{64}", chunked_id):
            raise RuntimeError(f"Unexpected image ID from OCI import: {chunked_id!r}")
        existing = run(["podman", "image", "exists", chunked_image], capture=True, check=False)
        if existing.returncode == 0:
            raise RuntimeError(f"rechunk output appeared during the build: {chunked_image}")
        if existing.returncode != 1:
            raise CommandError(f"unable to recheck rechunk output tag: {chunked_image}")
        run(["podman", "tag", chunked_id, chunked_image])
        inspected = run(
            ["podman", "image", "inspect", "--format", "{{.Id}}", chunked_image],
            capture=True,
        )
        if inspected.stdout.strip() != chunked_id:
            raise RuntimeError("rechunk output tag does not identify the imported image")

    # The raw input is deliberately preserved. Import, tag, and inspection
    # failures therefore cannot destroy the only usable local build.
    print(json.dumps({"ref": f"containers-storage:{chunked_image}"}))
    return 0


#: Shell run under `buildah unshare` that mounts an image's rootfs in place
#: (via a throwaway working container) and runs syft over it. $1 is the
#: image, $2 the syft binary, $3 the SBOM source name, $4 the output path.
SYFT_ON_MOUNT = """
container=$(buildah from --pull=never "$1")
trap 'buildah rm "$container" >/dev/null' EXIT
mnt=$(buildah mount "$container")
"$2" --source-name "$3" "dir:$mnt" -o "syft-json=$4"
"""


def cmd_sbom(args: argparse.Namespace) -> int:
    """Run syft over the chunked image's rootfs to produce an SBOM.

    The rootfs is scanned through a buildah mount rather than a `podman
    export | tar -x` copy, which wrote the whole image back to disk first
    (minutes on CI).
    """
    sbom_path = Path(tempfile.mkdtemp(prefix="sbom-")) / "sbom.json"
    source_name = f"{args.image}-{args.version_tag}"
    env = {"SYFT_PARALLELISM": str((os.cpu_count() or 1) * 2)}
    run(
        [
            "buildah", "unshare", "bash", "-euo", "pipefail", "-c", SYFT_ON_MOUNT,
            "bash", args.chunked_image, args.syft_cmd, source_name, str(sbom_path),
        ],
        dry_run=args.dry_run,
        env=env,
    )
    print(json.dumps({"sbom": str(sbom_path)}))
    return 0


def sbom_packages(sbom: dict) -> dict[str, str]:
    """RPM name -> version from a syft-json SBOM, preferring an epoch-qualified version."""
    packages = {}
    for artifact in sbom.get("artifacts", []):
        if artifact.get("type") != "rpm":
            continue
        name = artifact.get("name")
        version = artifact.get("version")
        if name and version:
            if name not in packages or (":" in version and ":" not in packages[name]):
                packages[name] = version
    return packages


def cmd_packages(args: argparse.Namespace) -> int:
    """Write the image's RPM versions next to its SBOM, for changelog.py."""
    sbom_path = Path(args.sbom)
    packages_path = sbom_path.parent / f"packages-{args.image}.json"
    packages = sbom_packages(json.loads(sbom_path.read_bytes()))
    packages_path.write_text(
        json.dumps({"image": args.image, "version": args.version, "packages": packages}, sort_keys=True)
    )
    print(json.dumps({"packages": str(packages_path)}))
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    """Run the goss test suite against a built image. Thin passthrough so CI and
    local iteration share one entrypoint; tests/dgoss/ itself is untouched.
    """
    run(["tests/dgoss/dgoss-tests.sh", "tests/dgoss/tests.d", args.ref], dry_run=args.dry_run)
    return 0


def cmd_shell(args: argparse.Namespace) -> int:
    """Build the image if it doesn't exist locally, then drop into a shell in it."""
    tag = args.tag or f"localhost/{args.image}:build"
    check = run(
        [args.container_mgr, "images", "--filter", f"reference={tag}", "--format", "{{.ID}}"],
        capture=True,
        check=False,
        dry_run=args.dry_run,
    )
    if not args.dry_run and not check.stdout.strip():
        log.info("%s not built yet, building first", tag)
        cmd_build(args)
    run([args.container_mgr, "run", "-it", "--rm", tag, "/usr/bin/bash"], dry_run=args.dry_run, interactive=True)
    return 0


def scratch_dir() -> str | None:
    """Where to put multi-GiB scratch output (chunked OCI dirs).

    On Actions runners /tmp sits on the small root disk -- the largest images
    fail chunkah with "Disk quota exceeded" there -- so use $RUNNER_TEMP when
    it's set. Locally this is None, i.e. the system default temp dir.
    """
    return os.environ.get("RUNNER_TEMP") or None


def detect_container_mgr() -> str:
    override = os.environ.get("CONTAINER_MGR")
    if override:
        return override
    for candidate in ("podman",):
        if shutil.which(candidate):
            return candidate
    raise CommandError("full Podman is required (Docker and podman-remote are not supported)")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("-v", "--verbose", action="count", default=0)
    parser.add_argument("-q", "--quiet", action="count", default=0)
    parser.add_argument("--dry-run", action="store_true", help="print commands instead of running them")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check your machine is set up to build").set_defaults(func=cmd_doctor)
    sub.add_parser("pins", help="print reviewed external input pins as JSON").set_defaults(func=cmd_pins)
    sub.add_parser("images", help="list valid --image values").set_defaults(func=cmd_images)
    sub.add_parser("matrix", help="print the GitHub Actions build matrix as JSON").set_defaults(func=cmd_matrix)

    p_resolve = sub.add_parser("resolve", help="print local-proof build args and labels as JSON")
    p_resolve.add_argument("--image", default=DEFAULT_IMAGE, choices=sorted(IMAGES))
    p_resolve.add_argument("--proof-mode", choices=("bring-up", "no-fallback-static"), default=None)
    p_resolve.add_argument("--image-branch", default="local")
    p_resolve.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "local"))
    p_resolve.add_argument("--image-vendor", default=IMAGE_VENDOR_DEFAULT)
    p_resolve.add_argument("--kernel-evr", default=None, help="ostree.linux label value (default: the kernel_version from IMAGES)")
    p_resolve.add_argument("--version", default=None, help="local label version (default: <fedora>.local)")
    p_resolve.add_argument("--tag", default=None, help="exact localhost image tag to bind into the resolved metadata")
    p_resolve.set_defaults(func=cmd_resolve)

    # Shared because cmd_shell falls back to cmd_build.
    build_opts = argparse.ArgumentParser(add_help=False)
    build_opts.add_argument("--image", default=DEFAULT_IMAGE, choices=sorted(IMAGES))
    build_opts.add_argument("--proof-mode", choices=("bring-up", "no-fallback-static"), default=None)
    build_opts.add_argument("--container-mgr", default=None)
    build_opts.add_argument("--resolved-json", default=None, help="reuse build args from `resolve`'s output (CI)")
    build_opts.add_argument("--tag", default=None)
    build_opts.add_argument("--secret", default=None, help="passed through to --secret (e.g. id=GITHUB_TOKEN,env=GITHUB_TOKEN)")
    build_opts.add_argument("--tessel-rpms", default=None, help="directory containing reviewed RPMs and SHA256SUMS")
    build_opts.add_argument("--tessel-commit", default=None, help="full Tessel source commit used for the RPM artifact")

    p_build = sub.add_parser("build", parents=[build_opts], help="build one image locally")
    p_build.set_defaults(func=cmd_build)

    p_shell = sub.add_parser("shell", parents=[build_opts], help="build if needed, then shell into the image")
    p_shell.set_defaults(func=cmd_shell)

    p_rechunk = sub.add_parser("rechunk", help="rechunk a raw build into an OCI image via chunkah")
    p_rechunk.add_argument("--raw-image", default="raw-img")
    p_rechunk.add_argument("--chunked-image", default="localhost/chunked-img")
    p_rechunk.add_argument(
        "--chunkah-image",
        # https://github.com/coreos/chunkah
        default=CHUNKAH_IMAGE,
    )
    p_rechunk.add_argument("--labels-file", default=None)
    p_rechunk.add_argument("--max-layers", type=int, default=256)
    p_rechunk.set_defaults(func=cmd_rechunk)

    p_sbom = sub.add_parser("sbom", help="generate a syft SBOM for a rechunked image")
    p_sbom.add_argument("--image", default=DEFAULT_IMAGE, choices=sorted(IMAGES))
    p_sbom.add_argument("--chunked-image", default="localhost/chunked-img")
    p_sbom.add_argument("--version-tag", default="dev")
    p_sbom.add_argument("--syft-cmd", default="syft")
    p_sbom.set_defaults(func=cmd_sbom)

    p_packages = sub.add_parser("packages", help="write an image's RPM versions from its SBOM, for release notes")
    p_packages.add_argument("--image", required=True, choices=sorted(IMAGES))
    p_packages.add_argument("--sbom", required=True)
    p_packages.add_argument("--version", required=True)
    p_packages.set_defaults(func=cmd_packages)

    p_test = sub.add_parser("test", help="run the goss test suite against an image ref")
    p_test.add_argument("--ref", required=True)
    p_test.set_defaults(func=cmd_test)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.verbose - args.quiet)

    if hasattr(args, "container_mgr") and args.container_mgr is None:
        args.container_mgr = detect_container_mgr()

    try:
        return args.func(args)
    except (CommandError, ValueError) as exc:
        log.error(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
