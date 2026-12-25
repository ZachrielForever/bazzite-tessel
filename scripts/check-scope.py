#!/usr/bin/env python3
"""Two-variant scope classifier for the Bazzite Tessel variant matrix.

The repository model (docs/VARIANTS.md) has three scopes:

  shared      — main's shared core: build logic, shared patches, shared
                payloads, shared tooling/tests/docs, keys, shared workflow.
  amd         — the AMD variant adapter (gaming track included).
  nvidia-open — the NVIDIA-open variant adapter (GameMode suppressed).

Branches are short-lived feature branches that PR into main; there are NO
permanent variant branches. Every PR is single-scope, and this classifier
rejects cross-scope edits in BOTH directions:

  * an amd PR touching shared or nvidia-open paths     -> exit 1 (REJECTED)
  * a nvidia-open PR touching shared or amd paths       -> exit 1 (REJECTED)
  * a shared PR touching amd or nvidia-open paths       -> exit 1 (REJECTED)
  * genuinely unknown paths                             -> exit 2 (REVIEW, fail-closed)

Usage:
    python3 scripts/check-scope.py <shared|amd|nvidia-open> [path ...]
    git diff --name-only "$base_sha" | python3 scripts/check-scope.py nvidia-open

Exit codes:
    0 — every path belongs to the requested scope
    1 — one or more paths belong to a DIFFERENT scope (REJECTED)
    2 — one or more paths are genuinely unknown (REVIEW REQUIRED, fail-closed)

Design notes:
    - Exact-file sets use exact membership (no prefix matching), so
      "Containerfile.amd-evil" is NOT accidentally allowed.
    - Directory prefixes are used ONLY for real scope directories.
    - Other scopes' paths are EXPLICITLY rejected (rc=1), not merely unknown.
    - The initial variant-matrix bootstrap PR necessarily spans all scopes;
      this classifier governs the short-lived single-scope PRs that follow
      (see docs/VARIANTS.md "Branch policy").
"""

import sys

SCOPES = ("shared", "amd", "nvidia-open")

# Exact files per scope. Exact set membership only — no prefix matching.
EXACT_FILES = {
    "shared": {
        ".containerignore",
        ".gitignore",
        ".github/workflows/build-shared-rpms.yml",
        "README.md",
        "docs/BACKGROUND-EFFECTS.md",
        "docs/BUILD-NOTES.md",
        "docs/GUIDE.md",
        "docs/TESTING.md",
        "docs/VARIANTS.md",
        "scripts/build-rpms.sh",
        "scripts/check-scope.py",
        "scripts/lib/tessel-common.sh",
        "scripts/select-variant.py",
        "tests/test_background_effect_patches.py",
        "tests/test_rebrand.py",
        "tests/test_scope_classifier.py",
        "tests/test_variants.py",
    },
    "amd": {
        ".github/workflows/build-amd.yml",
        "Containerfile.amd",
        "docs/AMD.md",
        "scripts/build-rpms-amd.sh",
        "scripts/install-tessel-amd.sh",
        "tests/test_amd.py",
        "variants/amd.json",
    },
    "nvidia-open": {
        ".github/workflows/build-nvidia-open.yml",
        "Containerfile.nvidia-open",
        "docs/NVIDIA-OPEN.md",
        "scripts/build-rpms-nvidia-open.sh",
        "scripts/install-tessel-nvidia-open.sh",
        "tests/test_nvidia_open.py",
        "variants/nvidia-open.json",
    },
}

# Directory prefixes per scope (real directories only).
DIR_PREFIXES = {
    "shared": (
        "keys/",
        "scripts/patches/background-effects/",
        "system_files/etc/",
        "system_files/usr/",
    ),
    "amd": (
        "scripts/patches/amd/",
        "system_files/amd/",
    ),
    "nvidia-open": (
        "repo_content/nvidia-open/",
        "scripts/patches/nvidia-open/",
        "system_files/nvidia-open/",
    ),
}


def classify(path, scope):
    """Return 'allow', 'reject', or 'review' for a changed path in `scope`."""
    path = path.strip()
    if not path:
        return "allow"
    if scope not in SCOPES:
        raise ValueError(f"unknown scope: {scope!r}")

    if path in EXACT_FILES[scope]:
        return "allow"
    for prefix in DIR_PREFIXES[scope]:
        if path.startswith(prefix):
            return "allow"

    # Explicit cross-scope rejection (both directions), not merely unknown.
    for other in SCOPES:
        if other == scope:
            continue
        if path in EXACT_FILES[other]:
            return "reject"
        for prefix in DIR_PREFIXES[other]:
            if path.startswith(prefix):
                return "reject"

    # Genuinely unknown path: fail closed for manual review.
    return "review"


def main(argv):
    if len(argv) < 2 or argv[1] not in SCOPES:
        print(
            f"usage: {argv[0]} <{'|'.join(SCOPES)}> [path ...]\n"
            "       paths are read from stdin when none are given",
            file=sys.stderr,
        )
        return 2
    scope = argv[1]
    paths = argv[2:] if len(argv) > 2 else sys.stdin.read().splitlines()

    rejected = []
    review = []
    allowed = []

    for path in paths:
        result = classify(path, scope)
        if result == "reject":
            rejected.append(path)
        elif result == "review":
            review.append(path)
        else:
            allowed.append(path)

    if allowed:
        print(f"Allowed ({len(allowed)}) [scope={scope}]:")
        for p in allowed:
            print(f"  {p}")

    if review:
        print(f"\nREVIEW REQUIRED ({len(review)}) — unknown paths, manual inspection needed:", file=sys.stderr)
        for p in review:
            print(f"  {p}", file=sys.stderr)

    if rejected:
        print(f"\nREJECTED ({len(rejected)}) — cross-scope paths are not allowed in a {scope} PR:", file=sys.stderr)
        for p in rejected:
            print(f"  {p}", file=sys.stderr)
        return 1

    if review:
        print("\nScope check: REVIEW REQUIRED (unknown paths present, exit 2 = fail-closed)", file=sys.stderr)
        return 2

    print(f"\nScope check: PASS — all changed files are in scope '{scope}'")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
