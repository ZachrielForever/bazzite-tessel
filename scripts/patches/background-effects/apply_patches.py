#!/usr/bin/env python3
"""Fail-closed RPM spec rewrites for reviewed downstream Tessel patches.

The patch directory is read-only in CI. This helper verifies its manifest,
checks the exact upstream component pin, adds ordered RPM Patch tags, and
inserts a mandatory post-patch identity check at the start of %build.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import subprocess
import tempfile


SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
COMMIT_LINE = re.compile(r"^%\{!\?commit:%global commit ([0-9a-f]{40})\}[ \t]*$", re.M)
AUTOSETUP_LINE = r"^%autosetup -n (tessel-desktop-%\{commit\} -a1)[ \t]*$"


class PatchInputError(RuntimeError):
    """A patch input or spec layout is not exactly the reviewed input."""


def safe_name(value, label):
    if not isinstance(value, str) or not SAFE_NAME.fullmatch(value):
        raise PatchInputError(f"unsafe {label}: {value!r}")
    return value


def verify_manifest(patch_dir):
    result = subprocess.run(
        ["sha256sum", "--strict", "-c", "SHA256SUMS"],
        cwd=patch_dir,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stdout + result.stderr).strip()
        raise PatchInputError(f"patch manifest verification failed:\n{detail}")
    entries = {}
    for line in (patch_dir / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        entries[name] = digest
    return entries


def load_component(patch_dir, component):
    config_path = patch_dir / "components.json"
    try:
        config = json.loads(config_path.read_text())
        entry = config["components"][component]
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise PatchInputError(f"cannot load component {component!r}: {exc}") from exc
    if not isinstance(entry, dict):
        raise PatchInputError(f"component {component!r} is not an object")
    return entry


def replace_once(text, pattern, replacement, label):
    matches = sum(1 for _ in re.finditer(pattern, text, flags=re.M))
    if matches != 1:
        raise PatchInputError(f"unknown or duplicate {label} layout")
    updated, _ = re.subn(pattern, replacement, text, count=1, flags=re.M)
    return updated


def atomic_write(path, text):
    mode = stat.S_IMODE(path.stat().st_mode)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def rewrite_spec(spec_path, component, patch_dir):
    patch_dir = patch_dir.resolve()
    if not patch_dir.is_dir():
        raise PatchInputError(f"patch directory is missing: {patch_dir}")
    manifest = verify_manifest(patch_dir)
    for required in ("apply_patches.py", "components.json"):
        if required not in manifest:
            raise PatchInputError(f"required build input is not manifest-covered: {required}")
    entry = load_component(patch_dir, component)

    if not spec_path.is_file():
        raise PatchInputError(f"spec is missing: {spec_path}")
    expected_spec = safe_name(entry.get("spec"), "spec name")
    if spec_path.name != expected_spec:
        raise PatchInputError(
            f"component {component!r} expects {expected_spec}, not {spec_path.name}"
        )

    commit = entry.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise PatchInputError(f"invalid commit pin for {component}")
    suffix = entry.get("release_suffix")
    if not isinstance(suffix, str) or not re.fullmatch(r"\.[A-Za-z0-9.]+", suffix):
        raise PatchInputError(f"invalid release suffix for {component}")
    validated = safe_name(entry.get("validated"), "validated manifest name")
    validated_path = patch_dir / validated
    if not validated_path.is_file():
        raise PatchInputError(f"validated manifest is missing: {validated_path}")

    patches = entry.get("patches")
    if not isinstance(patches, list) or not patches:
        raise PatchInputError(f"no patches configured for {component}")
    patches = [safe_name(name, "patch name") for name in patches]
    if len(patches) != len(set(patches)):
        raise PatchInputError(f"duplicate patch names for {component}")
    if not all(name.endswith(".patch") for name in patches):
        raise PatchInputError(f"non-patch input configured for {component}")
    for name in patches:
        if not (patch_dir / name).is_file():
            raise PatchInputError(f"configured patch is missing: {name}")
    for name in (validated, *patches):
        if name not in manifest:
            raise PatchInputError(f"configured input is not manifest-covered: {name}")

    text = spec_path.read_text()
    match = COMMIT_LINE.search(text)
    if match is None:
        raise PatchInputError(f"unknown commit pin layout in {spec_path}")
    if match.group(1) != commit:
        raise PatchInputError(
            f"{component} pin changed: expected {commit}, found {match.group(1)}"
        )

    for index, name in enumerate(patches):
        number = 900 + index
        if re.search(rf"^Patch{number}:", text, re.M) or name in text:
            raise PatchInputError(f"patch tag or name already exists: {number} {name}")

    release = re.search(r"^Release:[^\n]*$", text, re.M)
    if release is None:
        raise PatchInputError(f"Release line is missing in {spec_path}")
    if suffix in release.group(0):
        raise PatchInputError(f"release suffix is already present in {spec_path}")

    lines = text.splitlines(keepends=True)
    source_tags = [
        index
        for index, line in enumerate(lines)
        if re.match(r"^(?:Source|Patch)[0-9]*:", line)
    ]
    if not source_tags:
        raise PatchInputError(f"no Source/Patch tags found in {spec_path}")
    insert_at = max(source_tags) + 1
    lines[insert_at:insert_at] = [
        f"Patch{900 + index}:       {name}\n" for index, name in enumerate(patches)
    ]
    text = "".join(lines)

    text = replace_once(
        text,
        AUTOSETUP_LINE,
        lambda match: f"%autosetup -p1 -n {match.group(1)}",
        "%autosetup",
    )
    text = replace_once(
        text,
        r"^Release:[^\n]*$",
        lambda match: match.group(0) + suffix,
        "Release",
    )
    if text.count("%build\n") != 1:
        raise PatchInputError(f"unknown %build layout in {spec_path}")
    identity_command = (
        "%build\n"
        f"# Fail closed unless the {component} sources match the reviewed downstream patches.\n"
        f"sha256sum --strict -c {shlex.quote(str(validated_path))}\n"
    )
    text = text.replace("%build\n", identity_command, 1)

    for name in patches:
        destination = spec_path.parent / name
        shutil.copyfile(patch_dir / name, destination)
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        if digest != manifest.get(name):
            raise PatchInputError(f"patch copy differs from the verified manifest: {destination}")
    atomic_write(spec_path, text)

    print(
        f"Configured {component} at {commit} with {len(patches)} verified patches "
        f"and release suffix {suffix}"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patch-dir", type=Path, required=True)
    parser.add_argument("--component", required=True)
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    try:
        rewrite_spec(args.spec, args.component, args.patch_dir)
    except PatchInputError as exc:
        parser.exit(1, f"patch input error: {exc}\n")


if __name__ == "__main__":
    main()
