"""Artifact integrity and RPM-transaction guards for the Tessel build stage.

Adjacent checksums and manifests detect accidental corruption and record the
reviewed source metadata. They are not an independent signature or trust root.
"""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

IDENTITY_FORMAT = "%{NAME} %{EPOCHNUM} %{VERSION}-%{RELEASE}.%{ARCH} %{PAYLOADSHA256}\\n"
IDENTITY_LINE = re.compile(r"^(\S+) ([0-9]+) (\S+) ([0-9a-f]{64}|\(none\))$")
METADATA_FILES = {"rpm-manifest.txt", "tessel-commit.txt", "tessel-patch-status.txt"}
HEX_40 = re.compile(r"^[0-9a-f]{40}$")
CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")

CRITICAL_EXACT = {
    "kernel", "nvidia", "mesa", "libdrm", "libinput", "gamescope",
    "terra-gamescope", "steamos-manager", "powerstation", "steam", "lutris",
    "inputplumber", "pipewire", "wireplumber", "gamemode", "gamemoded",
}
CRITICAL_PREFIXES = (
    "kernel-", "nvidia-", "akmod-nvidia-", "kmod-nvidia-", "libnvidia-",
    "mesa-", "libdrm-", "libinput-", "gamescope-", "terra-gamescope-",
    "steamos-manager-", "powerstation-", "steam-", "lutris-",
    "inputplumber-", "pipewire-", "wireplumber-", "gamemode-",
)


class GuardError(RuntimeError):
    pass


def read_regular_bytes(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise GuardError(f"not a regular file: {path}")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
    finally:
        os.close(descriptor)


def read_text(path: Path) -> str:
    try:
        return read_regular_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise GuardError(f"not valid UTF-8: {path}") from error


def hash_regular(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise GuardError(f"not a regular file: {path}")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def require_commit(value: str) -> str:
    if not HEX_40.fullmatch(value):
        raise GuardError("expected a full lowercase commit SHA")
    return value


def nonempty_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line]


def parse_identities(text: str) -> list[str]:
    lines = nonempty_lines(text)
    for line in lines:
        if IDENTITY_LINE.fullmatch(line) is None:
            raise GuardError(f"invalid payload-aware RPM identity: {line!r}")
    return lines


def require_artifact_disttag(line: str, fedora_version: str) -> None:
    match = IDENTITY_LINE.fullmatch(line)
    if match is None:
        raise GuardError(f"invalid payload-aware RPM identity: {line!r}")
    if match.group(4) == "(none)":
        raise GuardError(f"Artifact RPM has no payload SHA-256: {line}")
    try:
        version_release, architecture = match.group(3).rsplit(".", 1)
        version, release = version_release.rsplit("-", 1)
    except ValueError as error:
        raise GuardError(f"cannot parse RPM version/release/architecture: {line}") from error
    suffix = f".fc{fedora_version}"
    if not version or not architecture or len(release) <= len(suffix) or not release.endswith(suffix):
        raise GuardError(f"RPM release does not end with exact disttag {suffix}: {line}")


def compare_identities(before: str, after: str) -> tuple[list[str], list[str]]:
    """Return multiset additions/removals; updates appear as remove + add."""
    before_counts = Counter(parse_identities(before))
    after_counts = Counter(parse_identities(after))
    removed = sorted((before_counts - after_counts).elements())
    added = sorted((after_counts - before_counts).elements())
    return added, removed


def critical_additions(identities: list[str]) -> list[str]:
    matches: list[str] = []
    for line in parse_identities("\n".join(identities)):
        name = IDENTITY_LINE.fullmatch(line).group(1)
        if name in CRITICAL_EXACT or name.startswith(CRITICAL_PREFIXES):
            matches.append(line)
    return matches


def missing_installed_identities(report: dict, after: str) -> list[str]:
    identities = report.get("identities")
    if not isinstance(identities, list) or not identities or not all(isinstance(line, str) for line in identities):
        raise GuardError("artifact report has no payload-aware identity list")
    fedora_version = str(report.get("fedora_version", ""))
    if not fedora_version.isdigit():
        raise GuardError("artifact report has no valid Fedora version")
    for line in parse_identities("\n".join(identities)):
        try:
            require_artifact_disttag(line, fedora_version)
        except GuardError as error:
            raise GuardError(f"artifact report contains an invalid expected identity: {error}") from error
    expected = Counter(parse_identities("\n".join(identities)))
    installed = Counter(parse_identities(after))
    return sorted((expected - installed).elements())


def parse_checksums(text: str) -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in nonempty_lines(text):
        match = CHECKSUM_LINE.fullmatch(line)
        if match is None:
            raise GuardError(f"invalid SHA256SUMS line: {line!r}")
        digest, name = match.groups()
        if name in entries:
            raise GuardError(f"duplicate checksum entry: {name}")
        if name in {".", ".."} or Path(name).name != name or "/" in name or "\\" in name:
            raise GuardError(f"unsafe checksum path: {name!r}")
        entries[name] = digest
    if not entries:
        raise GuardError("SHA256SUMS is empty")
    return entries


def read_commit(path: Path) -> str:
    lines = nonempty_lines(read_text(path))
    if len(lines) != 1:
        raise GuardError(f"{path.name} must contain exactly one commit")
    return require_commit(lines[0])


def verify_patch_status(path: Path, tessel_commit: str) -> str:
    fields: dict[str, str] = {}
    for line in nonempty_lines(read_text(path)):
        key, separator, value = line.partition("=")
        if not separator or key in fields:
            raise GuardError(f"invalid patch-status line: {line!r}")
        fields[key] = value
    if set(fields) != {"status", "wc_commit", "tessel_commit"}:
        raise GuardError("patch status must contain status, wc_commit, and tessel_commit")
    if fields["status"] not in {"applied", "already-upstream-default"}:
        raise GuardError(f"unknown patch status: {fields['status']}")
    require_commit(fields["wc_commit"])
    if fields["tessel_commit"] != tessel_commit:
        raise GuardError("patch status is for a different Tessel commit")
    return fields["status"]


def verify_artifact(root: Path, tessel_commit: str, fedora_version: str) -> dict[str, object]:
    require_commit(tessel_commit)
    if not fedora_version.isdigit():
        raise GuardError("Fedora version must be numeric")
    if not root.is_dir() or root.is_symlink():
        raise GuardError(f"RPM artifact directory does not exist or is not real: {root}")
    entries = list(root.iterdir())
    for item in entries:
        if not stat.S_ISREG(item.lstat().st_mode):
            raise GuardError(f"artifact entry is not a regular file: {item.name}")
    if read_commit(root / "tessel-commit.txt") != tessel_commit:
        raise GuardError("RPM artifact is for a different Tessel commit")
    patch_status = verify_patch_status(root / "tessel-patch-status.txt", tessel_commit)
    checksums = parse_checksums(read_text(root / "SHA256SUMS"))

    actual_files = {item.name for item in entries if item.name != "SHA256SUMS"}
    if actual_files != set(checksums):
        missing = sorted(set(checksums) - actual_files)
        unlisted = sorted(actual_files - set(checksums))
        raise GuardError(f"artifact file set mismatch; missing={missing}, unlisted={unlisted}")
    if not METADATA_FILES.issubset(actual_files):
        raise GuardError("artifact metadata is incomplete")
    rpm_names = sorted(name for name in actual_files if name.endswith(".rpm"))
    if not rpm_names:
        raise GuardError("artifact contains no RPMs")

    for name, expected in checksums.items():
        digest = hash_regular(root / name)
        if digest != expected:
            raise GuardError(f"checksum mismatch: {name}")

    command = ["rpm", "-qp", "--qf", IDENTITY_FORMAT, *(str(root / name) for name in rpm_names)]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    actual_identities = sorted(parse_identities(result.stdout))
    for line in actual_identities:
        require_artifact_disttag(line, fedora_version)
    expected_identities = sorted(parse_identities(read_text(root / "rpm-manifest.txt")))
    if actual_identities != expected_identities:
        raise GuardError("RPM manifest does not match the artifact's payload-aware NEVRAs")

    return {
        "tessel_commit": tessel_commit,
        "fedora_version": fedora_version,
        "patch_status": patch_status,
        "rpm_count": len(rpm_names),
        "files_verified": len(checksums),
        "identities": actual_identities,
    }


def snapshot() -> str:
    result = subprocess.run(
        ["rpm", "-qa", "--qf", IDENTITY_FORMAT],
        check=True,
        capture_output=True,
        text=True,
    )
    return "\n".join(sorted(parse_identities(result.stdout))) + "\n"


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 4 and argv[0] == "artifact":
            report = verify_artifact(Path(argv[1]), argv[2], argv[3])
            print(json.dumps(report, sort_keys=True))
            return 0
        if len(argv) == 1 and argv[0] == "snapshot":
            sys.stdout.write(snapshot())
            return 0
        if len(argv) == 5 and argv[0] == "compare":
            before_path, after_path, added_path, removed_path = map(Path, argv[1:])
            added, removed = compare_identities(read_text(before_path), read_text(after_path))
            added_path.write_text("".join(f"{line}\n" for line in added))
            removed_path.write_text("".join(f"{line}\n" for line in removed))
            print(json.dumps({"added": len(added), "removed": len(removed)}, sort_keys=True))
            return 2 if removed else 0
        if len(argv) == 2 and argv[0] == "critical":
            matches = critical_additions(nonempty_lines(read_text(Path(argv[1]))))
            for line in matches:
                print(line)
            return 2 if matches else 0
        if len(argv) == 3 and argv[0] == "require-installed":
            report = json.loads(read_text(Path(argv[1])))
            missing = missing_installed_identities(report, read_text(Path(argv[2])))
            for line in missing:
                print(line)
            return 2 if missing else 0
        raise GuardError(
            "usage: rpm_guard.py artifact DIR COMMIT FEDORA_VERSION | snapshot | "
            "compare BEFORE AFTER ADDED REMOVED | critical ADDED | "
            "require-installed REPORT AFTER"
        )
    except (GuardError, OSError, subprocess.CalledProcessError, json.JSONDecodeError) as error:
        print(f"RPM guard failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
