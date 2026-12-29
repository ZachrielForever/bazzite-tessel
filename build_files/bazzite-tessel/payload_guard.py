"""Verify and enumerate regular files in an allowlisted image payload."""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys


class PayloadError(RuntimeError):
    pass


def read_text_no_follow(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise PayloadError(f"not a regular file: {path}")
        with os.fdopen(descriptor, "r", encoding="utf-8", closefd=False) as stream:
            return stream.read()
    finally:
        os.close(descriptor)


def validate_relative(value: str) -> str:
    if not value or value.startswith("/") or "\\" in value or "\0" in value or "\n" in value or "\r" in value:
        raise PayloadError(f"unsafe payload path: {value!r}")
    if any(part in {"", ".", ".."} for part in value.split("/")):
        raise PayloadError(f"unsafe payload path: {value!r}")
    return value


def read_manifest(path: Path) -> list[str]:
    entries: list[str] = []
    seen: set[str] = set()
    for raw in read_text_no_follow(path).splitlines():
        value = raw.split("#", 1)[0].strip()
        if not value:
            continue
        relative = validate_relative(value)
        if relative in seen:
            raise PayloadError(f"duplicate payload path: {relative}")
        seen.add(relative)
        entries.append(relative)
    if not entries:
        raise PayloadError(f"payload allowlist is empty: {path}")
    return sorted(entries)


def verify_payload(source: Path, manifest: Path) -> list[str]:
    expected = read_manifest(manifest)
    try:
        root_info = source.lstat()
    except OSError as error:
        raise PayloadError(f"payload directory is unavailable: {source}: {error}") from error
    if not stat.S_ISDIR(root_info.st_mode):
        raise PayloadError(f"payload source is not a real directory: {source}")

    actual: list[str] = []
    for directory, dirnames, filenames in os.walk(source, followlinks=False):
        parent = Path(directory)
        for name in [*dirnames, *filenames]:
            path = parent / name
            relative = validate_relative(path.relative_to(source).as_posix())
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise PayloadError(f"payload symlink is not allowed: {relative}")
            if not stat.S_ISDIR(info.st_mode) and not stat.S_ISREG(info.st_mode):
                raise PayloadError(f"payload special file is not allowed: {relative}")
        for name in filenames:
            path = parent / name
            if not stat.S_ISREG(path.lstat().st_mode):
                raise PayloadError(f"payload entry is not a regular file: {path}")
            actual.append(path.relative_to(source).as_posix())

    actual.sort()
    if actual != expected:
        missing = sorted(set(expected) - set(actual))
        unlisted = sorted(set(actual) - set(expected))
        raise PayloadError(f"payload allowlist mismatch; missing={missing}, unlisted={unlisted}")
    return expected


def main(argv: list[str]) -> int:
    try:
        if len(argv) != 2:
            raise PayloadError("usage: payload_guard.py SOURCE_DIR MANIFEST")
        for relative in verify_payload(Path(argv[0]), Path(argv[1])):
            print(relative)
        return 0
    except (PayloadError, OSError, UnicodeError) as error:
        print(f"Payload guard failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
