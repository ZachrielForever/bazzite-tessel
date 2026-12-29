#!/usr/bin/env python3
"""Validate and atomically migrate Tessel's saved default session.

Initial migration requires the exact reviewed R4 file.  A root-owned provenance
marker then distinguishes later explicit state from an unmigrated packaged file,
even when an explicit Tessel choice reproduces the R4 bytes exactly.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import stat
import sys
import tempfile


ALIASES = {
    "tessel.desktop": "tessel",
    "gamescope-session-ogui-steam.desktop": "gamescope-session-ogui-steam",
    "gamescope-session-steam.desktop": "gamescope-session-steam",
}
PACKAGED_R4_SHA256 = "e6f9688924e2d3964cc4eb2c181659f607ee05aab8d25c181fef0fa840dbf324"
PACKAGED_R4_MIGRATED_SHA256 = "aa5fb354cf31eefe3cb4ca6c0e3fd16f52d791b0e4abbc1cbbd2ea9ceedfbf6e"
MARKER_PATH = Path("/usr/share/ublue-os/tessel/appearance-migration.json")
MARKER_VALUES = {
    "schema": 1,
    "packaged_sha256": PACKAGED_R4_SHA256,
    "migrated_sha256": PACKAGED_R4_MIGRATED_SHA256,
}
PHASES = {"initial", "post-cleanup"}


class AppearanceError(RuntimeError):
    pass


def strict_json_loads(text: str):
    """Match serde_json parsing before duplicate keys collapse."""
    def constant(value: str):
        raise AppearanceError(f"non-standard JSON constant: {value}")

    def integer(value: str) -> int:
        digits = value[1:] if value.startswith("-") else value
        if len(digits) > 20:
            raise AppearanceError("JSON integer is outside the supported range")
        try:
            number = int(value)
        except (ValueError, OverflowError) as error:
            raise AppearanceError("JSON integer is outside the supported range") from error
        if not -(1 << 63) <= number <= (1 << 64) - 1:
            raise AppearanceError("JSON integer is outside the supported range")
        return number

    def floating(value: str) -> float:
        try:
            number = float(value)
        except (ValueError, OverflowError) as error:
            raise AppearanceError("JSON number is outside the finite range") from error
        if not math.isfinite(number):
            raise AppearanceError("JSON number is outside the finite range")
        return number

    def validate_depth() -> None:
        depth = 0
        in_string = False
        escaped = False
        for char in text:
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char in "[{":
                depth += 1
                if depth > 127:
                    raise AppearanceError("JSON recursion limit exceeded")
            elif char in "]}":
                depth -= 1

    def encode_string(value: str) -> None:
        try:
            value.encode("utf-8", "strict")
        except UnicodeError as error:
            raise AppearanceError("JSON string contains an unpaired surrogate") from error

    def validate_unicode(item) -> None:
        pending = [item]
        while pending:
            current = pending.pop()
            if isinstance(current, str):
                encode_string(current)
            elif isinstance(current, list):
                pending.extend(current)
            elif isinstance(current, dict):
                continue

    def object_pairs(pairs):
        for key, child in pairs:
            encode_string(key)
            validate_unicode(child)
        return dict(pairs)

    validate_depth()
    value = json.loads(
        text,
        parse_constant=constant,
        parse_int=integer,
        parse_float=floating,
        object_pairs_hook=object_pairs,
    )
    validate_unicode(value)
    return value


def serialized(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def read_marker(path: Path) -> dict | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise AppearanceError(f"migration marker is not a regular non-symlink file: {path}")
    try:
        value = strict_json_loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError) as error:
        raise AppearanceError(f"cannot read migration marker {path}: {error}") from error
    if value != MARKER_VALUES:
        raise AppearanceError(f"migration marker provenance mismatch: {path}")
    return value


def atomic_write(path: Path, value: str, mode: int) -> None:
    parent_info = path.parent.lstat()
    if not stat.S_ISDIR(parent_info.st_mode):
        raise AppearanceError(f"destination parent is not a real directory: {path.parent}")
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
        directory_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        directory_fd = os.open(path.parent, directory_flags)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def transform_appearance(
    text: str,
    default: str,
    allowed: set[str],
    *,
    phase: str = "post-cleanup",
    provenance_established: bool = False,
    packaged_sha256: str = PACKAGED_R4_SHA256,
    migrated_sha256: str = PACKAGED_R4_MIGRATED_SHA256,
) -> str:
    if phase not in PHASES:
        raise AppearanceError(f"unknown appearance migration phase: {phase}")
    if default not in allowed:
        raise AppearanceError(f"default session is not allowlisted: {default}")
    try:
        value = strict_json_loads(text)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise AppearanceError(f"invalid appearance JSON: {error}") from error
    if not isinstance(value, dict):
        raise AppearanceError("appearance JSON root must be an object")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()

    if phase == "initial":
        if provenance_established:
            if digest != migrated_sha256:
                raise AppearanceError("initial retry does not match the marked migrated appearance")
            return text
        if digest != packaged_sha256:
            raise AppearanceError(
                "initial appearance provenance mismatch; expected the exact reviewed R4 file"
            )
        if default != "tessel" or value.get("default_session") != "tessel":
            raise AppearanceError("reviewed R4 appearance does not contain the expected packaged default")
        value.pop("default_session", None)
        transformed = serialized(value)
        if hashlib.sha256(transformed.encode("utf-8")).hexdigest() != migrated_sha256:
            raise AppearanceError("migrated R4 appearance hash does not match the reviewed output")
        return transformed

    if not provenance_established:
        raise AppearanceError("appearance migration provenance marker is missing")
    if "default_session" not in value:
        # Missing means no explicit saved choice; preserve that tri-state.
        return serialized(value)
    current = value["default_session"]
    if not isinstance(current, str):
        raise AppearanceError("saved default_session is not a string")
    normalized = ALIASES.get(current, current)
    if normalized not in allowed:
        raise AppearanceError(f"saved default session is not allowlisted: {current!r}")
    # Preserve the semantic choice, but persist only Tessel's canonical session
    # ID.  The helper and greeter compare this string exactly; an alias such as
    # ``tessel.desktop`` would otherwise select the wrong dropdown entry and
    # would not match the helper's installed-session identifiers.
    value["default_session"] = normalized
    return serialized(value)


def transform_file(
    path: Path,
    default: str,
    allowed: set[str],
    *,
    phase: str = "post-cleanup",
    marker_path: Path = MARKER_PATH,
) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_symlink():
        raise AppearanceError(f"appearance path is not a regular non-symlink file: {path}")
    marker = read_marker(marker_path)
    # Decode bytes directly so the provenance hash covers the exact file bytes,
    # including its original newline convention.
    text = path.read_bytes().decode("utf-8")
    transformed = transform_appearance(
        text, default, allowed, phase=phase,
        provenance_established=marker is not None,
    )
    atomic_write(path, transformed, stat.S_IMODE(info.st_mode))
    if phase == "initial" and marker is None:
        # Write provenance only after the appearance replacement succeeds.  A
        # failure here aborts the build and leaves post-cleanup fail-closed.
        atomic_write(marker_path, serialized(MARKER_VALUES), 0o644)


def main(argv: list[str]) -> int:
    try:
        if len(argv) != 5:
            raise AppearanceError(
                "usage: appearance_config.py PATH DEFAULT ALLOWED_COMMA_SEPARATED initial|post-cleanup"
            )
        phase = argv[4]
        if phase not in PHASES:
            raise AppearanceError(f"unknown appearance migration phase: {phase}")
        allowed = set(argv[3].split(","))
        if not allowed or any(not item for item in allowed):
            raise AppearanceError("allowed session set is empty or malformed")
        transform_file(Path(argv[1]), argv[2], allowed, phase=phase)
    except (AppearanceError, OSError, UnicodeError, ValueError, RecursionError) as error:
        print(f"Appearance configuration failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
