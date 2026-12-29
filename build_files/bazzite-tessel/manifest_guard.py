#!/usr/bin/env python3
"""Fail-closed guards for the reviewed R4 hard+weak no-fallback transaction.

The TSV files are build inputs, not a license to solve a new graph.  Every
inventory comparison includes RPM payload and header hashes.  DNF preflight is
parsed independently before the real removal is allowed to run.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


EXPECTED = {
    "schema": 1,
    "scenario": "hard-weak",
    "source_image": "localhost/bazzite-tessel-mesa:phase1-20261229-r4-raw",
    "source_image_id": "388d11dd0da61cd62021761c830b7740d1bece2e65b0c71f25f63c7d4c4956bd",
    "source_image_digest": "sha256:b64be539ad70b01642b17700f156b1a5022606817985a742872937c54e85b17d",
    "source_revision": "adea1e4401c85e0f019779602eacf5b0dc168430",
    "tessel_commit": "e490fd12ee56cc1178fe629facea10aee6d70ea4",
    "pre_count": 2617,
    "remove_count": 207,
    "post_count": 2410,
}
EXPECTED_FILES = {
    "keep.tsv": "ae027535feaeac79e3a34525cd93c5c1850fe8551d2b7c52f3e8f0f05ebb6bd0",
    "remove.tsv": "d54b23afaf559fb39cceec1b20f7934c9eb928d712985a623973d27335043cbb",
    "path-review.tsv": "7bd74bbeac0eac3e16e69e835e97f55c43de2724a416c4ee1b684bbad6dddd00",
}
EXPECTED_EXTERNAL = {
    "shared_library_manifest_sha256": "e154987eada34fb47d4050885a23cafaf68a9f719aeda0b5954b71a8f86e8cb0",
    "shared_library_rows": 13541,
    "verification_json_sha256": "7d794f2b94d1631fa6ade76939d4d2707476fba14bbda34046e847da05b153ba",
    "independent_check_sha256": "a72726ed97bb270a3a705100eed0d3157bc905d30234cc6c0c5151b016a2c481",
    "independent_review": "completed-read-only-no-package-set-discrepancy-runtime-still-pending",
    "appearance_packaged_sha256": "e6f9688924e2d3964cc4eb2c181659f607ee05aab8d25c181fef0fa840dbf324",
    "appearance_migrated_sha256": "aa5fb354cf31eefe3cb4ca6c0e3fd16f52d791b0e4abbc1cbbd2ea9ceedfbf6e",
}
COLUMNS = [
    "name", "epoch", "evr", "identity", "payload_sha256", "header_sha256",
    "disposition", "reason", "broad_section", "root_categories", "closure_distance",
]
HEX_64 = re.compile(r"[0-9a-f]{64}")
SUMMARY = re.compile(r"(?m)^ Removing:\s+(\d+) packages\s*$")
SNAPSHOT_FORMAT = (
    "%{NAME} %{EPOCHNUM} %{VERSION}-%{RELEASE}.%{ARCH} "
    "%{PAYLOADSHA256} %{SHA256HEADER}\\n"
)


class ManifestError(RuntimeError):
    pass


def read_bytes(path: Path) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise ManifestError(f"not a regular file: {path}")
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
        return read_bytes(path).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ManifestError(f"not valid UTF-8: {path}") from error


def digest(path: Path) -> str:
    return hashlib.sha256(read_bytes(path)).hexdigest()


def require_hash(value: object, label: str, allow_none: bool = False) -> str:
    if allow_none and value == "(none)":
        return "(none)"
    if not isinstance(value, str) or HEX_64.fullmatch(value) is None:
        raise ManifestError(f"invalid {label}: {value!r}")
    return value


def load_metadata(root: Path) -> dict:
    metadata = json.loads(read_text(root / "manifest.json"))
    if not isinstance(metadata, dict):
        raise ManifestError("manifest.json must contain an object")
    for key, expected in EXPECTED.items():
        if metadata.get(key) != expected:
            raise ManifestError(f"manifest provenance mismatch for {key}: {metadata.get(key)!r}")
    files = metadata.get("files")
    if not isinstance(files, dict) or set(files) != set(EXPECTED_FILES):
        raise ManifestError("manifest file hash set does not match the reviewed schema")
    for name, expected in EXPECTED_FILES.items():
        if files.get(name) != expected:
            raise ManifestError(f"manifest hash pin mismatch for {name}")
        if digest(root / name) != expected:
            raise ManifestError(f"manifest content hash mismatch for {name}")
    external = metadata.get("external_evidence")
    if not isinstance(external, dict):
        raise ManifestError("external evidence metadata is missing")
    for key, expected in EXPECTED_EXTERNAL.items():
        if external.get(key) != expected:
            raise ManifestError(f"external evidence mismatch for {key}")
    if metadata.get("proof_boundary") != "static package transaction only; runtime and plugin validation pending":
        raise ManifestError("manifest proof boundary changed")
    return metadata


def read_rows(root: Path, filename: str, disposition: str) -> dict[tuple[str, str, str], dict[str, str]]:
    text = read_text(root / filename)
    reader = csv.DictReader(text.splitlines(), delimiter="\t")
    if reader.fieldnames != COLUMNS:
        raise ManifestError(f"unexpected columns in {filename}: {reader.fieldnames!r}")
    rows: dict[tuple[str, str, str], dict[str, str]] = {}
    for line_number, row in enumerate(reader, 2):
        if None in row or any(row.get(column) is None for column in COLUMNS):
            raise ManifestError(f"malformed TSV row in {filename}:{line_number}")
        name = row["name"]
        epoch = row["epoch"]
        evr = row["evr"]
        if not name or not re.fullmatch(r"[0-9]+", epoch) or not evr or any(c.isspace() for c in evr):
            raise ManifestError(f"invalid package identity in {filename}:{line_number}")
        key = (name, epoch, evr)
        if key in rows:
            raise ManifestError(f"duplicate package identity in {filename}: {key}")
        expected_identity = f"{name}-{epoch}:{evr}"
        if row["identity"] != expected_identity:
            raise ManifestError(f"identity column mismatch in {filename}:{line_number}")
        require_hash(row["payload_sha256"], "payload hash", allow_none=True)
        require_hash(row["header_sha256"], "header hash")
        if row["disposition"] != disposition:
            raise ManifestError(f"unexpected disposition in {filename}:{line_number}")
        rows[key] = row
    if not rows:
        raise ManifestError(f"empty manifest: {filename}")
    return rows


def load_sets(root: Path) -> tuple[dict, dict[tuple[str, str, str], dict[str, str]], dict[tuple[str, str, str], dict[str, str]]]:
    metadata = load_metadata(root)
    keep = read_rows(root, "keep.tsv", "keep")
    remove = read_rows(root, "remove.tsv", "remove")
    if len(keep) != EXPECTED["post_count"] or len(remove) != EXPECTED["remove_count"]:
        raise ManifestError(f"manifest counts changed: keep={len(keep)} remove={len(remove)}")
    overlap = set(keep) & set(remove)
    if overlap:
        raise ManifestError(f"keep/remove overlap: {sorted(overlap)[:3]}")
    if len(keep) + len(remove) != EXPECTED["pre_count"]:
        raise ManifestError("keep/remove union does not equal the R4 pre-inventory")
    return metadata, keep, remove


def parse_snapshot(text: str) -> dict[tuple[str, str, str], tuple[str, str]]:
    rows: dict[tuple[str, str, str], tuple[str, str]] = {}
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        parts = line.split(" ")
        if len(parts) != 5:
            raise ManifestError(f"invalid RPM snapshot row {line_number}: {line!r}")
        name, epoch, evr, payload, header = parts
        if not name or not re.fullmatch(r"[0-9]+", epoch) or not evr:
            raise ManifestError(f"invalid RPM snapshot identity at row {line_number}")
        key = (name, epoch, evr)
        if key in rows:
            raise ManifestError(f"duplicate RPM snapshot identity: {key}")
        rows[key] = (
            require_hash(payload, "snapshot payload hash", allow_none=True),
            require_hash(header, "snapshot header hash"),
        )
    if not rows:
        raise ManifestError("RPM snapshot is empty")
    return rows


def canonical_snapshot(rows: dict[tuple[str, str, str], tuple[str, str]]) -> str:
    return "".join(
        f"{name} {epoch} {evr} {rows[(name, epoch, evr)][0]} {rows[(name, epoch, evr)][1]}\n"
        for name, epoch, evr in sorted(rows)
    )


def snapshot() -> str:
    result = subprocess.run(
        ["/usr/bin/rpm", "-qa", "--qf", SNAPSHOT_FORMAT],
        check=True,
        capture_output=True,
        text=True,
    )
    if result.stderr:
        raise ManifestError(f"RPM snapshot stderr was not empty: {result.stderr}")
    return canonical_snapshot(parse_snapshot(result.stdout))


def compare_inventory(
    actual_text: str,
    expected: dict[tuple[str, str, str], dict[str, str]],
    label: str,
) -> None:
    actual = parse_snapshot(actual_text)
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    if missing or unexpected:
        raise ManifestError(
            f"{label} inventory set mismatch; missing={missing[:5]} unexpected={unexpected[:5]} "
            f"counts actual={len(actual)} expected={len(expected)}"
        )
    mismatches = []
    for key, row in expected.items():
        wanted = (row["payload_sha256"], row["header_sha256"])
        if actual[key] != wanted:
            mismatches.append((key, wanted, actual[key]))
    if mismatches:
        raise ManifestError(f"{label} payload/header hash mismatch: {mismatches[:3]}")


def removal_specs(remove: dict[tuple[str, str, str], dict[str, str]]) -> list[str]:
    specs = [row["identity"] for _, row in sorted(remove.items())]
    if len(specs) != EXPECTED["remove_count"] or len(set(specs)) != len(specs):
        raise ManifestError("removal spec count/uniqueness check failed")
    for spec in specs:
        if not spec or any(character.isspace() for character in spec) or spec.startswith("-"):
            raise ManifestError(f"unsafe removal spec: {spec!r}")
    return specs


def parse_dnf_log(text: str, known: set[tuple[str, str, str]]) -> list[tuple[tuple[str, str, str], str]]:
    allowed_sections = {
        "Removing:": "requested",
        "Removing dependent packages:": "dependent",
        "Removing unused dependencies:": "unused",
    }
    section: str | None = None
    rows: list[tuple[tuple[str, str, str], str]] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if line in allowed_sections:
            section = allowed_sections[line]
            continue
        if line == "Transaction Summary:":
            section = None
            continue
        if line.endswith(":") and not line.startswith(" "):
            section = f"unexpected:{line}"
            continue
        if section is None or not line.startswith(" "):
            continue
        parts = line.strip().split(None, 4)
        if len(parts) != 5:
            if section in allowed_sections.values():
                raise ManifestError(f"unexpected DNF package row at {line_number}: {line!r}")
            continue
        if section not in allowed_sections.values():
            raise ManifestError(f"unexpected DNF transaction section at {line_number}: {section}")
        name, architecture, version, _repository, _size = parts
        if ":" in version:
            epoch, version_release = version.split(":", 1)
        else:
            epoch, version_release = "0", version
        key = (name, epoch, f"{version_release}.{architecture}")
        if key not in known:
            raise ManifestError(f"DNF row is outside the reviewed R4 graph at {line_number}: {key}")
        rows.append((key, section))
    summary = SUMMARY.search(text)
    if summary is None:
        raise ManifestError("DNF removal summary is missing")
    if int(summary.group(1)) != len(rows):
        raise ManifestError(f"DNF summary {summary.group(1)} != parsed rows {len(rows)}")
    keys = [key for key, _ in rows]
    if len(set(keys)) != len(keys):
        raise ManifestError("duplicate package in DNF transaction")
    return rows


def verify_dnf(root: Path, log_path: Path, stderr_path: Path | None = None) -> None:
    _metadata, keep, remove = load_sets(root)
    known = set(keep) | set(remove)
    if stderr_path is None:
        raise ManifestError("DNF preflight stderr is required")
    log_text = read_text(log_path)
    stderr_text = read_text(stderr_path)
    abort = "Operation aborted by the user."
    if abort not in stderr_text:
        raise ManifestError("DNF preflight did not abort at confirmation on stderr")
    if abort in log_text:
        raise ManifestError("DNF confirmation/abort appeared on stdout instead of stderr")
    if any(marker in stderr_text for marker in ("Removing:", "Transaction Summary:")):
        raise ManifestError("DNF package table/summary appeared on stderr instead of stdout")
    rows = parse_dnf_log(log_text, known)
    actual = {key for key, _section in rows}
    expected = set(remove)
    if actual != expected:
        raise ManifestError(
            f"DNF transaction differs from reviewed removals; "
            f"dnf_not_expected={sorted(actual - expected)[:5]} "
            f"expected_not_dnf={sorted(expected - actual)[:5]}"
        )
    non_requested = [(key, section) for key, section in rows if section != "requested"]
    if non_requested:
        raise ManifestError(f"DNF proposed dependent/unused removals: {non_requested[:5]}")


def main(argv: list[str]) -> int:
    try:
        if len(argv) == 2 and argv[1] == "snapshot":
            sys.stdout.write(snapshot())
            return 0
        if len(argv) == 4 and argv[1] in {"verify-pre", "verify-post"}:
            root = Path(argv[2])
            _metadata, keep, remove = load_sets(root)
            expected = {**keep, **remove} if argv[1] == "verify-pre" else keep
            compare_inventory(read_text(Path(argv[3])), expected, argv[1])
            print(json.dumps({"status": argv[1] + "-passed", "packages": len(expected)}, sort_keys=True))
            return 0
        if len(argv) == 3 and argv[1] == "specs":
            _metadata, _keep, remove = load_sets(Path(argv[2]))
            sys.stdout.write("".join(f"{spec}\n" for spec in removal_specs(remove)))
            return 0
        if len(argv) == 5 and argv[1] == "verify-dnf":
            verify_dnf(Path(argv[2]), Path(argv[3]), Path(argv[4]))
            print(json.dumps({"status": "dnf-preflight-passed", "removals": EXPECTED["remove_count"]}, sort_keys=True))
            return 0
        if len(argv) == 3 and argv[1] == "summary":
            metadata, keep, remove = load_sets(Path(argv[2]))
            print(json.dumps({
                "status": "manifest-verified",
                "scenario": metadata["scenario"],
                "pre": len(keep) + len(remove),
                "keep": len(keep),
                "remove": len(remove),
            }, sort_keys=True))
            return 0
        raise ManifestError(
            "usage: manifest_guard.py snapshot | summary DIR | specs DIR | "
            "verify-pre DIR SNAPSHOT | verify-post DIR SNAPSHOT | verify-dnf DIR LOG STDERR"
        )
    except (ManifestError, OSError, subprocess.CalledProcessError, json.JSONDecodeError, csv.Error) as error:
        print(f"Manifest guard failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
