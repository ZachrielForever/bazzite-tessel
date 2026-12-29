#!/usr/bin/env python3
"""Small, testable session-configuration transforms for the Tessel build."""

from __future__ import annotations

import copy
from pathlib import Path
import re
import sys
import tomllib


class SessionConfigError(RuntimeError):
    pass


def transform_platform(text: str, expected_old: str, new: str = "tessel.desktop") -> str:
    """Change only [session].desktop while preserving all other TOML data."""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise SessionConfigError(f"invalid platform TOML: {error}") from error
    session = before.get("session")
    if not isinstance(session, dict) or "desktop" not in session:
        raise SessionConfigError("platform TOML has no [session].desktop")
    current = session["desktop"]
    if current not in {expected_old, new}:
        raise SessionConfigError(f"unexpected current desktop session: {current!r}")

    output: list[str] = []
    table = ""
    replacements = 0
    for line in text.splitlines(keepends=True):
        table_match = re.match(r"^\s*\[([^]]+)\]\s*(?:#.*)?(?:\r?\n)?$", line)
        if table_match:
            table = table_match.group(1).strip()
        if table == "session":
            assignment = re.match(
                r"^(\s*desktop\s*=\s*)\"([^\"]+)\"(\s*(?:#.*)?)(\r?\n)?$",
                line,
            )
            if assignment:
                prefix, _, suffix, newline = assignment.groups()
                line = f'{prefix}"{new}"{suffix}{newline or ""}'
                replacements += 1
        output.append(line)
    if replacements != 1:
        raise SessionConfigError(f"expected one [session].desktop assignment, found {replacements}")

    transformed = "".join(output)
    try:
        after = tomllib.loads(transformed)
    except tomllib.TOMLDecodeError as error:
        raise SessionConfigError(f"transformed platform TOML is invalid: {error}") from error
    expected = copy.deepcopy(before)
    expected["session"]["desktop"] = new
    if after != expected:
        raise SessionConfigError("transform changed data outside [session].desktop")
    return transformed


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: session_config.py platform PATH EXPECTED_OLD", file=sys.stderr)
        return 1
    path = Path(argv[1])
    try:
        transformed = transform_platform(path.read_text(), argv[2])
        path.write_text(transformed)
    except (OSError, SessionConfigError) as error:
        print(f"Session configuration failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
