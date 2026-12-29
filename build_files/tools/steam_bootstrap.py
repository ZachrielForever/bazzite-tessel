#!/usr/bin/env python3
"""Build the verified Steam client root used by steam-bootstrap."""

from __future__ import annotations

import calendar
from collections import deque
import hashlib
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import zipfile

CDN = "https://client-update.steamstatic.com"
CHANNELS = ("", "steamdeck_stable_")
OSVER = -183
OPEN = ("open",)
CLOSE = ("close",)
PACKAGE_FIELDS = frozenset({"file", "size", "sha2"})


class BootstrapError(ValueError):
    pass


def tokenize(text: str) -> list:
    tokens = []
    decoder = json.JSONDecoder()
    position = 0
    while position < len(text):
        if text[position].isspace():
            position += 1
            continue
        if text.startswith("//", position):
            end = text.find("\n", position)
            position = len(text) if end < 0 else end + 1
            continue
        if text[position] == "{":
            tokens.append(OPEN)
            position += 1
            continue
        if text[position] == "}":
            tokens.append(CLOSE)
            position += 1
            continue
        if text[position] != '"':
            line = text.count("\n", 0, position) + 1
            raise BootstrapError(f"unsupported manifest syntax on line {line}")
        try:
            value, end = decoder.raw_decode(text, position)
        except json.JSONDecodeError as error:
            raise BootstrapError(f"invalid quoted manifest string: {error}") from error
        if not isinstance(value, str):
            raise BootstrapError("manifest keys and values must be strings")
        tokens.append(value)
        position = end
    return tokens


def parse_block(tokens: list, position: int) -> tuple[dict, int]:
    if position >= len(tokens) or tokens[position] != OPEN:
        raise BootstrapError("expected an opening manifest brace")
    position += 1
    result = {}
    while position < len(tokens):
        token = tokens[position]
        if token == CLOSE:
            return result, position + 1
        if not isinstance(token, str):
            raise BootstrapError("expected a manifest key")
        key = token
        position += 1
        if position >= len(tokens):
            raise BootstrapError(f"missing value for manifest key {key!r}")
        if tokens[position] == OPEN:
            value, position = parse_block(tokens, position)
        elif isinstance(tokens[position], str):
            value = tokens[position]
            position += 1
        else:
            raise BootstrapError(f"unexpected brace after manifest key {key!r}")
        if key in result:
            raise BootstrapError(f"duplicate manifest key: {key!r}")
        result[key] = value
    raise BootstrapError("unterminated manifest block")


def parse_manifest(text: str) -> tuple[str, int, list[tuple[str, int, str]]]:
    tokens = tokenize(text)
    if len(tokens) < 2 or not isinstance(tokens[0], str) or tokens[1] != OPEN:
        raise BootstrapError("manifest must start with a platform and root block")
    platform = tokens[0]
    if re.fullmatch(r"[A-Za-z0-9._-]+", platform) is None or platform in {".", ".."}:
        raise BootstrapError(f"unsafe platform name: {platform!r}")
    root, position = parse_block(tokens, 1)
    document = dict(root)
    while position < len(tokens):
        key = tokens[position]
        if not isinstance(key, str):
            raise BootstrapError("expected a top-level manifest key")
        position += 1
        value, position = parse_block(tokens, position)
        if key in document:
            raise BootstrapError(f"duplicate top-level manifest key: {key!r}")
        document[key] = value
    version_value = root.get("version")
    if not isinstance(version_value, str) or not version_value.isdigit():
        raise BootstrapError("manifest version must be a decimal string")
    version = int(version_value)

    packages = []

    def visit(node: dict, path: tuple[str, ...]) -> None:
        if PACKAGE_FIELDS.intersection(node):
            if not PACKAGE_FIELDS.issubset(node):
                raise BootstrapError(f"incomplete package at {'/'.join(path)}")
            name, size_value, digest = (node[field] for field in ("file", "size", "sha2"))
            if not all(isinstance(value, str) for value in (name, size_value, digest)):
                raise BootstrapError(f"non-string package field at {'/'.join(path)}")
            if re.fullmatch(r"[A-Za-z0-9._-]+", name) is None or name in {".", ".."}:
                raise BootstrapError(f"unsafe package name in manifest: {name!r}")
            if not size_value.isdigit() or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise BootstrapError(f"invalid size or SHA-256 for package {name!r}")
            packages.append((name, int(size_value), digest))
        for key, value in node.items():
            if isinstance(value, dict):
                visit(value, (*path, key))

    visit(document, ())
    if not packages:
        raise BootstrapError("no packages found in manifest")
    names = [name for name, _, _ in packages]
    if len(names) != len(set(names)):
        raise BootstrapError("duplicate package file in manifest")
    return platform, version, packages


def normalize_member(name: str) -> str:
    if not name or any(ord(character) < 32 or ord(character) == 127 for character in name) or "," in name:
        raise BootstrapError(f"unsafe ZIP member name: {name!r}")
    relative = name.replace("\\", "/")
    if relative.startswith("/") or re.match(r"^[A-Za-z]:", relative):
        raise BootstrapError(f"absolute ZIP member path: {name!r}")
    directory = relative.endswith("/")
    parts = relative.split("/")
    if directory:
        parts.pop()
    if not parts or any(part in {"", ".", ".."} for part in parts):
        raise BootstrapError(f"non-normalized ZIP member path: {name!r}")
    return "/".join(parts) + ("/" if directory else "")


def member_kind(info: zipfile.ZipInfo, relative: str) -> str:
    mode = info.external_attr >> 16
    file_type = stat.S_IFMT(mode)
    if relative.endswith("/") or file_type == stat.S_IFDIR:
        return "dir"
    if file_type == stat.S_IFLNK:
        return "symlink"
    if file_type not in (0, stat.S_IFREG):
        raise BootstrapError(f"special ZIP member is not allowed: {info.filename!r}")
    return "file"


def safe_link_target(member: str, target: str) -> str:
    if not target or "\\" in target or any(ord(character) < 32 or ord(character) == 127 for character in target):
        raise BootstrapError(f"unsafe symlink target for {member!r}")
    if target.startswith("/") or re.match(r"^[A-Za-z]:", target):
        raise BootstrapError(f"absolute symlink target for {member!r}: {target!r}")
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(member), target))
    if resolved in {"", ".", ".."} or resolved.startswith("../") or resolved.startswith("/"):
        raise BootstrapError(f"escaping symlink target for {member!r}: {target!r}")
    return target


def resolve_link_target(member: str, target: str, kinds: dict[str, str], links: dict[str, str]) -> str:
    """Resolve a target as the kernel would, including intermediate links."""
    parent = posixpath.dirname(member)
    resolved = deque(parent.split("/") if parent else [])
    pending = deque(target.split("/"))
    follows = 0
    while pending:
        component = pending.popleft()
        if component in {"", "."}:
            continue
        if component == "..":
            if not resolved:
                raise BootstrapError(f"symlink target for {member!r} escapes the extraction root")
            resolved.pop()
            continue
        resolved.append(component)
        candidate = "/".join(resolved)
        if candidate in links:
            follows += 1
            if follows > len(links):
                raise BootstrapError(f"symlink cycle while resolving {member!r}")
            resolved.pop()
            pending.extendleft(reversed(links[candidate].split("/")))
            continue
        if kinds.get(candidate) == "file" and pending:
            raise BootstrapError(f"symlink target for {member!r} traverses a regular file")
    if not resolved:
        raise BootstrapError(f"symlink target for {member!r} resolves to the extraction root")
    return "/".join(resolved)


def validate_member_graph(kinds: dict[str, str], link_targets: dict[str, str]) -> None:
    if kinds.get("package") == "symlink":
        raise BootstrapError("the generated package/ metadata path may not be a symlink")
    links = {path for path, kind in kinds.items() if kind == "symlink"}
    if set(link_targets) != links:
        raise BootstrapError("symlink target metadata does not match the member graph")
    for path in kinds:
        parts = path.split("/")
        for index in range(1, len(parts)):
            ancestor = "/".join(parts[:index])
            if ancestor in links:
                raise BootstrapError(f"symlink pivot through {ancestor!r} at {path!r}")
    for member, target in link_targets.items():
        resolve_link_target(member, target, kinds, link_targets)


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def mtime(info: zipfile.ZipInfo) -> int:
    # The client reads zip DOS timestamps as fixed UTC-8.
    return calendar.timegm(info.date_time + (0, 0, -1)) + 8 * 3600


def destination(root: str, member: str) -> str:
    return os.path.join(root, *member.split("/"))


def bootstrap(manifest: str, workdir: str) -> None:
    with open(manifest, encoding="utf-8") as source:
        platform, version, packages = parse_manifest(source.read())
    downloads = os.path.join(workdir, "downloads")
    root = os.path.join(workdir, "root", "Steam")
    os.umask(0o022)
    os.makedirs(downloads)
    os.makedirs(root)

    entries = {}
    kinds = {}
    symlinks = {}
    for name, size, expected_digest in packages:
        path = os.path.join(downloads, name)
        subprocess.run(
            ["curl", "--fail", "--location", "--silent", "--show-error",
             "--retry", "5", "--retry-all-errors", "--continue-at", "-",
             "--proto", "=https", "--proto-redir", "=https",
             "--output", path, f"{CDN}/{name}"],
            check=True,
        )
        if os.path.getsize(path) != size or sha256(path) != expected_digest:
            raise BootstrapError(f"checksum mismatch for {name}")

        with zipfile.ZipFile(path) as archive:
            prepared = []
            for info in archive.infolist():
                relative = normalize_member(info.filename)
                key = relative.rstrip("/")
                kind = member_kind(info, relative)
                previous = kinds.get(key)
                if previous is not None and previous != kind:
                    raise BootstrapError(f"conflicting ZIP member types at {key!r}")
                if kind == "symlink" and previous == "symlink":
                    raise BootstrapError(f"duplicate ZIP symlink at {key!r}")
                target = None
                if kind == "symlink":
                    try:
                        target = archive.read(info).decode("utf-8")
                    except UnicodeDecodeError as error:
                        raise BootstrapError(f"non-UTF-8 symlink target at {key!r}") from error
                    target = safe_link_target(key, target)
                kinds[key] = kind
                if target is not None:
                    symlinks[key] = target
                prepared.append((info, relative, key, kind, target))
            validate_member_graph(kinds, symlinks)

            for info, relative, key, kind, target in prepared:
                dest = destination(root, key)
                timestamp = mtime(info)
                if kind == "dir":
                    os.makedirs(dest, exist_ok=True)
                    entries[key + "/"] = (-1, timestamp, 0)
                    continue
                if kind == "symlink":
                    entries[key] = (-2, timestamp, info.CRC)
                    continue
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                if os.path.lexists(dest):
                    if os.path.islink(dest) or not os.path.isfile(dest):
                        raise BootstrapError(f"unsafe existing extraction path: {key!r}")
                    os.unlink(dest)
                flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
                descriptor = os.open(dest, flags, 0o755)
                with archive.open(info) as source, os.fdopen(descriptor, "wb") as output:
                    shutil.copyfileobj(source, output, 1 << 20)
                mode = info.external_attr >> 16
                if info.create_system == 3 and stat.S_IMODE(mode):
                    os.chmod(dest, stat.S_IMODE(mode))
                else:
                    os.chmod(dest, 0o755)
                entries[key] = (info.file_size, timestamp, info.CRC)
        os.unlink(path)

    # No link is created until every regular file is in place. The graph check
    # rejects any member below a link, including links from earlier packages.
    validate_member_graph(kinds, symlinks)
    for key, target in symlinks.items():
        dest = destination(root, key)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.lexists(dest):
            raise BootstrapError(f"symlink destination already exists: {key!r}")
        os.symlink(target, dest)

    body = "".join(f"{relative},{values[0]};{values[1]};{values[2]}\n" for relative, values in entries.items())
    body += f"OSVER={OSVER}\nVERSION=3\n"
    installed = body + f"SHA1={hashlib.sha1(body.encode()).hexdigest().upper()}\n"

    package_dir = os.path.join(root, "package")
    if os.path.lexists(package_dir) and (os.path.islink(package_dir) or not os.path.isdir(package_dir)):
        raise BootstrapError("the generated package/ metadata path is not a real directory")
    os.makedirs(package_dir, exist_ok=True)
    for channel in CHANNELS:
        base = os.path.join(package_dir, f"steam_client_{channel}{platform}")
        manifest_output = base + ".manifest"
        installed_output = base + ".installed"
        if os.path.islink(manifest_output) or os.path.islink(installed_output):
            raise BootstrapError("generated Steam metadata may not overwrite a symlink")
        shutil.copyfile(manifest, manifest_output)
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(installed_output, flags, 0o644)
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(installed)

    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for path in [os.path.join(dirpath, name) for name in filenames + dirnames] + [dirpath]:
            relative = os.path.relpath(path, root) + ("/" if os.path.isdir(path) and not os.path.islink(path) else "")
            timestamp = entries[relative][1] if relative in entries else version
            os.utime(path, (timestamp, timestamp), follow_symlinks=False)


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        raise BootstrapError("usage: steam_bootstrap.py MANIFEST WORKDIR")
    bootstrap(argv[1], argv[2])
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except (BootstrapError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        sys.exit(f"steam-bootstrap: {error}")
