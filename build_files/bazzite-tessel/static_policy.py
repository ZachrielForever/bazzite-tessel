#!/usr/bin/env python3
"""Independent static no-fallback policy checks for an assembled image root."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import sys


class PolicyError(RuntimeError):
    pass


FORBIDDEN_PRESET_UNITS = {
    "sddm.service", "plasmalogin.service", "gdm.service", "lightdm.service",
    "slim.service", "lxdm.service", "kdm.service", "xdm.service",
    "cosmic-greeter.service", "phrog.service", "mddm.service",
    "fedora-kinoite-plasmalogin-workaround.service", "plasma-setup.service",
}
ACCESSIBILITY_AUTOSTARTS = {
    "at-spi-dbus-bus.desktop", "orca-autostart.desktop", "xapp-sn-watcher.desktop",
}
FORBIDDEN_EXEC = re.compile(
    r"\b(?:kdialog|kmimetypefinder|kwriteconfig6|startplasma-wayland|kwin_wayland|"
    r"konsole|kscreen-doctor|krfb-virtualmonitor|plasmashell|gnome-randr|"
    r"gnome-shell|gnome-session-quit|steamos-restart-sddm|"
    r"steamosctl\s+(?:switch|set-default|clean-temporary))",
    re.IGNORECASE,
)
PAM_SIMPLE_CONTROLS = {"required", "requisite", "sufficient", "optional", "include", "substack"}
PAM_CONTROL_VALUES = {
    "success", "open_err", "symbol_err", "service_err", "system_err", "buf_err",
    "perm_denied", "auth_err", "cred_insufficient", "authinfo_unavail", "user_unknown",
    "maxtries", "new_authtok_reqd", "acct_expired", "session_err", "cred_unavail",
    "cred_expired", "cred_err", "no_module_data", "conv_err", "authtok_err",
    "authtok_recover_err", "authtok_lock_busy", "authtok_disable_aging", "try_again",
    "ignore", "abort", "authtok_expired", "module_unknown", "bad_item", "conv_again",
    "incomplete", "default",
}
PAM_CONTROL_ACTIONS = {"ignore", "bad", "die", "ok", "done", "reset"}


def at(root: Path, relative: str) -> Path:
    return root / relative.lstrip("/")


def regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode) and not path.is_symlink()
    except FileNotFoundError:
        return False


def text(path: Path) -> str:
    if not regular(path):
        raise PolicyError(f"expected a regular non-symlink file: {path}")
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise PolicyError(f"cannot read {path}: {error}") from error


def resolve_within_root(root: Path, path: Path) -> Path:
    """Resolve symlinks without allowing an image path to escape its root."""
    try:
        root_real = root.resolve(strict=True)
        resolved = path.resolve(strict=False)
        resolved.relative_to(root_real)
    except (OSError, RuntimeError, ValueError) as error:
        raise PolicyError(f"path escapes or cannot resolve beneath image root: {path}") from error
    return resolved


def validate_resolved_directory(
    root: Path,
    resolved: Path,
    *,
    owner_uid: int,
    owner_gid: int,
) -> None:
    """Check existing ancestors of a resolved optional directory.

    Missing final components are allowed, but every existing component up to
    the nearest missing ancestor must be a real, owned, non-writable directory.
    """
    resolved = resolve_within_root(root, resolved)
    root_real = root.resolve(strict=True)
    relative = resolved.relative_to(root_real)
    current = root_real
    for part in (None, *relative.parts):
        if part is not None:
            current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        if not stat.S_ISDIR(info.st_mode):
            raise PolicyError(f"resolved local boundary is not a real directory: {current}")
        if info.st_uid != owner_uid or info.st_gid != owner_gid:
            raise PolicyError(f"resolved local boundary has unexpected ownership: {current}")
        if stat.S_IMODE(info.st_mode) & 0o022:
            raise PolicyError(f"resolved local boundary is group/world-writable: {current}")


def active_lines(value: str):
    for line in value.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            yield stripped


def desktop_exec_lines(path: Path) -> list[str]:
    """Return Exec lines only from a strict, unambiguous desktop file.

    Tessel lowercases keys and keeps the last duplicate.  Rather than letting a
    validator and the helper disagree about those semantics, reject duplicate
    sections/keys, noncanonical Exec casing/section placement, continuations,
    and non-'=' syntax in image session files.
    """
    section: str | None = None
    sections: set[str] = set()
    keys: dict[str, set[str]] = {}
    exec_lines: list[str] = []
    desktop_entry_seen = False
    for line_number, raw in enumerate(text(path).splitlines(), 1):
        stripped = raw.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        # Upstream treats an indented active line as a continuation of the
        # previous key, even when it looks like a section header.  Reject it
        # before header parsing so ``  [X]`` cannot alter Exec unseen here.
        if raw[:1].isspace():
            raise PolicyError(f"noncanonical indented desktop line in {path}:{line_number}")
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            folded = section.casefold()
            if folded in sections:
                raise PolicyError(f"duplicate desktop section in {path}:{line_number}: {section}")
            sections.add(folded)
            keys.setdefault(folded, set())
            if section == "Desktop Entry":
                desktop_entry_seen = True
            elif folded == "desktop entry":
                raise PolicyError(f"noncanonical Desktop Entry casing in {path}:{line_number}")
            continue
        if section is None:
            raise PolicyError(f"desktop entry outside a section in {path}:{line_number}")
        equals_at = stripped.find("=")
        colon_at = stripped.find(":")
        # Tessel/configparser uses the earliest '=' or ':' and lets later
        # duplicates replace earlier keys.  Reject a colon delimiter before
        # '=' so a line such as ``Exec:/bin/sh ... FOO=bar`` cannot hide a
        # replacement Exec from this validator.
        if equals_at < 0 or (0 <= colon_at < equals_at):
            raise PolicyError(f"noncanonical desktop syntax in {path}:{line_number}")
        key, value = stripped.split("=", 1)
        key = key.strip()
        folded_key = key.casefold()
        section_keys = keys[section.casefold()]
        if folded_key in section_keys:
            raise PolicyError(f"duplicate desktop key in {path}:{line_number}: {key}")
        section_keys.add(folded_key)
        if folded_key == "exec":
            if section != "Desktop Entry":
                raise PolicyError(f"Exec outside Desktop Entry in {path}:{line_number}")
            if key != "Exec":
                raise PolicyError(f"noncanonical Exec casing in {path}:{line_number}")
            exec_lines.append(f"Exec={value.strip()}")
    if not desktop_entry_seen:
        raise PolicyError(f"Desktop Entry section is missing: {path}")
    return exec_lines


def validate_sessions(root: Path, mode: str) -> list[str]:
    allowed = {
        "deck": {"tessel.desktop", "gamescope-session-ogui-steam.desktop", "gamescope-session-steam.desktop"},
        "desktop": {"tessel.desktop"},
    }.get(mode)
    if allowed is None:
        raise PolicyError(f"unknown session mode: {mode}")
    # Tessel's privileged helper searches /usr/local/share before /usr/share.
    # Do not allow a local desktop entry to shadow or extend the reviewed set.
    for directory in ("usr/local/share/wayland-sessions", "usr/local/share/xsessions"):
        parent = at(root, directory)
        if parent.is_symlink():
            raise PolicyError(f"local session root is a symlink: {directory}")
        resolved_parent = resolve_within_root(root, parent)
        validate_resolved_directory(
            root, resolved_parent, owner_uid=os.geteuid(), owner_gid=os.getegid(),
        )
        if not resolved_parent.exists():
            continue
        if not resolved_parent.is_dir():
            raise PolicyError(f"local session root is not a directory: {directory}")
        for file in sorted(resolved_parent.iterdir()):
            if file.name.endswith(".desktop"):
                relative = file.relative_to(root.resolve(strict=True)).as_posix()
                raise PolicyError(f"unapproved local session override: {relative}")
    found: list[str] = []
    for directory in ("usr/share/wayland-sessions", "usr/share/xsessions"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        for file in sorted(parent.glob("*.desktop")):
            relative = file.relative_to(root).as_posix()
            found.append(relative)
            if directory == "usr/share/xsessions":
                raise PolicyError(f"X11 fallback session is present: {relative}")
            if file.name not in allowed:
                raise PolicyError(f"unapproved Wayland session: {relative}")
            exec_lines = desktop_exec_lines(file)
            expected = {
                "tessel.desktop": "Exec=/usr/lib/tessel/tessel-session-launch",
                "gamescope-session-ogui-steam.desktop": "Exec=gamescope-session-plus ogui-steam",
                "gamescope-session-steam.desktop": "Exec=gamescope-session-plus steam",
            }[file.name]
            if exec_lines != [expected]:
                raise PolicyError(f"unexpected Exec entries in {relative}: {exec_lines!r}")
    if "usr/share/wayland-sessions/tessel.desktop" not in found:
        raise PolicyError("Tessel Wayland session is missing")
    if mode == "deck":
        for name in ("gamescope-session-ogui-steam.desktop", "gamescope-session-steam.desktop"):
            if f"usr/share/wayland-sessions/{name}" not in found:
                raise PolicyError(f"required Mesa Game Mode session is missing: {name}")
    return sorted(found)


def validate_portals(root: Path) -> list[str]:
    parent = at(root, "usr/share/xdg-desktop-portal/portals")
    allowed = {"gtk.portal", "tessel.portal", "tessel-keyring.portal"}
    found: list[str] = []
    if parent.exists():
        for file in sorted(parent.glob("*.portal")):
            relative = file.relative_to(root).as_posix()
            found.append(relative)
            if file.name not in allowed:
                raise PolicyError(f"unapproved portal backend: {relative}")
            text(file)
    for name in ("tessel.portal", "tessel-keyring.portal", "gtk.portal"):
        if f"usr/share/xdg-desktop-portal/portals/{name}" not in found:
            raise PolicyError(f"required portal backend is missing: {name}")
    config = at(root, "usr/share/xdg-desktop-portal/tessel-portals.conf")
    value = text(config)
    active = list(active_lines(value))
    if "default=tessel;*" not in active or "org.freedesktop.impl.portal.Secret=tessel-keyring" not in active:
        raise PolicyError("Tessel portal preferences are incomplete")
    for file in sorted(at(root, "usr/share/xdg-desktop-portal").glob("*.conf")):
        for line in active_lines(text(file)):
            if re.search(r"(?:=|:)\s*[^#]*(?:kde|kwallet|plasmanotify|gnome)", line, re.IGNORECASE):
                raise PolicyError(f"fallback portal assignment in {file}: {line}")
    return sorted(found + ["usr/share/xdg-desktop-portal/tessel-portals.conf"])


def validate_presets(root: Path) -> list[str]:
    found: list[str] = []
    for directory in ("usr/lib/systemd/system-preset", "etc/systemd/system-preset",
                      "usr/lib/systemd/user-preset", "etc/systemd/user-preset"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        for file in sorted(parent.glob("*.preset")):
            relative = file.relative_to(root).as_posix()
            found.append(relative)
            for line in active_lines(text(file)):
                match = re.match(r"(enable|disable)\s+(\S+)", line)
                if match and match.group(1) == "enable" and match.group(2) in FORBIDDEN_PRESET_UNITS:
                    raise PolicyError(f"fallback preset enablement in {relative}: {line}")
    system_policy = at(root, "usr/lib/systemd/system-preset/99-bazzite-tessel-no-fallback.preset")
    user_policy = at(root, "usr/lib/systemd/user-preset/99-bazzite-tessel-no-fallback.preset")
    system_text = text(system_policy)
    user_text = text(user_policy)
    if "enable tessel-login.service" not in system_text or "disable sddm.service" not in system_text:
        raise PolicyError("Tessel system preset policy is incomplete")
    if "enable tessel-clipboard.service" not in user_text:
        raise PolicyError("Tessel user preset policy is incomplete")
    return sorted(found)


def validate_autostarts(root: Path, mode: str) -> list[str]:
    found: list[str] = []
    for directory in ("etc/xdg/autostart", "etc/skel/.config/autostart", "usr/share/autostart"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        for file in sorted(parent.glob("*.desktop")):
            relative = file.relative_to(root).as_posix()
            found.append(relative)
            content = text(file)
            lower_name = file.name.lower()
            if any(token in lower_name for token in ("kde", "plasma", "kwallet", "polkit-kde")) \
                    and file.name not in ACCESSIBILITY_AUTOSTARTS:
                raise PolicyError(f"KDE/Plasma autostart remains: {relative}")
            hidden = any(line.strip().lower() == "hidden=true" for line in content.splitlines())
            for line in active_lines(content):
                if line.startswith("Exec=") and FORBIDDEN_EXEC.search(line) and not hidden:
                    raise PolicyError(f"fallback command in autostart {relative}: {line}")
                if line.startswith("OnlyShowIn=") and re.search(r"(?:^|;)KDE(?:;|$)", line.split("=", 1)[1], re.IGNORECASE) \
                        and file.name not in ACCESSIBILITY_AUTOSTARTS:
                    raise PolicyError(f"KDE-only autostart remains: {relative}")
            if mode == "desktop" and file.name == "steam.desktop":
                raise PolicyError(f"NVIDIA desktop-only Steam autostart remains: {relative}")
    return sorted(found)


def resolve_pam_path(root: Path, relative: str) -> tuple[Path, str]:
    """Resolve a PAM path beneath root, including authselect symlink chains."""
    components: list[str] = []
    pending = relative.split("/")
    links = 0
    while pending:
        part = pending.pop(0)
        if part in {"", "."}:
            continue
        if part == "..":
            if not components:
                raise PolicyError(f"PAM path escapes image root: {relative}")
            components.pop()
            continue
        candidate = root.joinpath(*components, part)
        try:
            info = candidate.lstat()
        except OSError as error:
            raise PolicyError(f"cannot inspect PAM path {candidate}: {error}") from error
        if stat.S_ISLNK(info.st_mode):
            links += 1
            if links > 40:
                raise PolicyError(f"too many PAM symlinks while resolving {relative}")
            target = os.readlink(candidate)
            if target.startswith("/"):
                components = []
                pending = target.split("/") + pending
            else:
                pending = target.split("/") + pending
            continue
        components.append(part)
    path = root.joinpath(*components)
    if not regular(path):
        raise PolicyError(f"PAM path is not a regular resolved file: {path}")
    return path, path.relative_to(root).as_posix()


def pam_service_path(root: Path, service: str) -> str:
    """Return the active top-level PAM service using /etc then /usr/lib."""
    for candidate in (f"etc/pam.d/{service}", f"usr/lib/pam.d/{service}"):
        try:
            at(root, candidate).lstat()
        except FileNotFoundError:
            continue
        return candidate
    raise PolicyError(f"top-level PAM service is missing: {service}")


def validate_pam_control(control: str, line: str) -> None:
    """Reject unknown simple flags, return values, and bracket actions."""
    if not control.startswith("["):
        if control not in PAM_SIMPLE_CONTROLS:
            raise PolicyError(f"unknown PAM control flag in active directive: {line}")
        return
    match = re.fullmatch(r"\[(.*)\]", control)
    if match is None or not match.group(1).strip():
        raise PolicyError(f"malformed PAM control expression: {line}")
    for assignment in match.group(1).split():
        fields = assignment.split("=")
        if len(fields) != 2:
            raise PolicyError(f"malformed PAM control assignment: {line}")
        value, action = fields
        if value not in PAM_CONTROL_VALUES:
            raise PolicyError(f"unknown PAM return value {value!r}: {line}")
        if action not in PAM_CONTROL_ACTIONS and re.fullmatch(r"[1-9][0-9]*", action) is None:
            raise PolicyError(f"unknown PAM control action {action!r}: {line}")


def pam_entry(line: str) -> tuple[str, str, str] | None:
    """Parse one active PAM directive, rejecting every unrecognized form.

    PAM control expressions can contain spaces inside brackets, so the module
    path is not always the third whitespace-separated field. Deprecated
    ``@include`` syntax and malformed active lines fail closed rather than
    disappearing from the validated closure.
    """
    # PAM comments are not configuration, including for keyring presence
    # checks.  Module paths in the image do not contain '#'.
    line = line.split("#", 1)[0].strip()
    if not line:
        return None
    fields = line.split()
    if fields[0].startswith("@"):
        raise PolicyError(f"deprecated or unknown PAM directive: {line}")
    if len(fields) < 3:
        raise PolicyError(f"malformed active PAM directive: {line}")
    module_type = fields[0].lstrip("-")
    if module_type not in {"auth", "account", "password", "session"}:
        raise PolicyError(f"unknown PAM module type in active directive: {line}")
    if fields[1].startswith("["):
        module_index = None
        for index in range(1, len(fields)):
            if fields[index].endswith("]"):
                module_index = index + 1
                break
        if module_index is None:
            raise PolicyError(f"unterminated PAM control expression: {line}")
        control = " ".join(fields[1:module_index])
    else:
        module_index = 2
        control = fields[1]
    if module_index >= len(fields):
        raise PolicyError(f"PAM module path is missing: {line}")
    validate_pam_control(control, line)
    return module_type, control, fields[module_index]


def validate_pam(root: Path) -> list[str]:
    """Validate active PAM entries by file and module-type reachability."""
    contents: dict[str, str] = {}
    closures: dict[str, set[tuple[str, str | None]]] = {}
    all_visited: set[tuple[str, str | None]] = set()

    def visit(
        relative: str,
        context: str | None,
        visited: set[tuple[str, str | None]],
        visiting: set[tuple[str, str | None]],
        *,
        top_level: bool = False,
    ) -> None:
        original = at(root, relative)
        if top_level and original.is_symlink():
            raise PolicyError(f"top-level Bazzite PAM file is a symlink: {relative}")
        path, canonical = resolve_pam_path(root, relative)
        key = (canonical, context)
        if key in visiting:
            raise PolicyError(f"PAM include cycle at {canonical} context {context}")
        if key in visited:
            return
        value = text(path)
        contents[canonical] = value
        visiting.add(key)
        for raw_line in value.splitlines():
            entry = pam_entry(raw_line)
            if entry is None:
                continue
            module_type, control, module = entry
            # An include edge activates only its own module type.  Opposite
            # type lines in that file must not satisfy this edge's policy.
            if context is not None and module_type != context:
                continue
            module_name = module.rsplit("/", 1)[-1].lower()
            if module_name in {"pam_kwallet.so", "pam_kwallet5.so", "pam_gnome_keyring.so"}:
                raise PolicyError(f"GNOME/KWallet compatibility remains in PAM {canonical}: {raw_line.strip()}")
            if control not in {"include", "substack"}:
                continue
            included = module
            if not re.fullmatch(r"[A-Za-z0-9_.@-]+", included):
                raise PolicyError(f"unsafe PAM include {included!r} in {canonical}")
            # PAM searches /etc before /usr/lib for includes as well as for
            # top-level services.  Never validate a lower-priority override.
            included_path = pam_service_path(root, included)
            visit(included_path, module_type, visited, visiting)
        visiting.remove(key)
        visited.add(key)

    for service in (
        "bazzite-tessel-login",
        "tessel-login",
        "tessel-login-auth",
        "greetd",
        "greetd-greeter",
    ):
        visited: set[tuple[str, str | None]] = set()
        visit(pam_service_path(root, service), None, visited, set(), top_level=True)
        closures[service] = visited
        all_visited.update(visited)

    # Count only actual keyring module entries, not include directives or
    # opposite-module-type lines reached through an include edge.
    keyring_types: set[str] = set()
    for canonical, context in closures["bazzite-tessel-login"]:
        for raw_line in contents[canonical].splitlines():
            entry = pam_entry(raw_line)
            if entry is None:
                continue
            module_type, control, module = entry
            if context is not None and module_type != context:
                continue
            if control in {"include", "substack"} or module_type not in {"auth", "session"}:
                continue
            if module.rsplit("/", 1)[-1] == "pam_tessel_keyring.so":
                keyring_types.add(module_type)
    if not {"auth", "session"}.issubset(keyring_types):
        raise PolicyError(
            "Tessel keyring auth and session entries are missing from the "
            "bazzite-tessel-login PAM closure"
        )
    return sorted({canonical for canonical, _context in all_visited})


def validate_helpers(root: Path, mode: str) -> list[str]:
    paths = [
        "usr/libexec/bazzite-tessel-greeter",
        "usr/libexec/bazzite-tessel-greetd-config",
        "usr/libexec/bazzite-tessel-initial-session",
        "usr/libexec/bazzite-tessel-session-choice",
        "usr/libexec/bazzite-tessel-start-greeter",
        "usr/bin/kde-ptyxis",
        "usr/libexec/sunshine-start-vmon",
        "usr/libexec/sunshine-stop-vmon",
        "usr/bin/steamos-add-to-steam",
    ]
    sourced: list[str] = []
    if mode == "deck":
        paths += [
            "usr/libexec/bazzite-tessel-return-to-gamemode",
            "usr/bin/steamos-nested-desktop",
        ]
        sourced.append("etc/gamescope-session-plus/sessions.d/steam")
    for relative in paths:
        file = at(root, relative)
        if not regular(file) or not os.access(file, os.X_OK):
            raise PolicyError(f"required executable helper is missing: {relative}")
        value = text(file)
        if any(FORBIDDEN_EXEC.search(line) for line in active_lines(value)):
            raise PolicyError(f"fallback command remains in helper {relative}")
    for relative in sourced:
        file = at(root, relative)
        if not regular(file):
            raise PolicyError(f"required sourced session override is missing: {relative}")
        if any(FORBIDDEN_EXEC.search(line) for line in active_lines(text(file))):
            raise PolicyError(f"fallback command remains in session override {relative}")
    if mode == "desktop":
        for relative in ("usr/libexec/bazzite-tessel-return-to-gamemode", "usr/bin/steamos-nested-desktop"):
            if at(root, relative).exists() or at(root, relative).is_symlink():
                raise PolicyError(f"NVIDIA Game Mode helper remains: {relative}")
    return paths + sourced


def validate_staged_guards(root: Path, mode: str) -> list[str]:
    """Check compatibility paths whose old bring-up branches remain in source."""
    required_text = {
        "usr/bin/bazzite-rollback-helper": (
            "TESSEL_PROOF_MODE", "bazzite-tessel-mesa|bazzite-tessel-nvidia-open",
            "refusing $img_name",
        ),
        "usr/libexec/bazzite-hardware-setup": (
            "TESSEL_PROOF_MODE", '!= "no-fallback-static"', "image-metadata.jq",
        ),
        "usr/libexec/bazzite-user-setup": (
            "image-metadata.jq", "no-fallback-static", "set-cas", "cas_expected",
        ),
        "usr/share/ublue-os/just/82-bazzite-sunshine.just": (
            "no-fallback-static", "return 64", "Sunshine portal capture",
        ),
        "usr/libexec/bazzite-tessel-greeter": (
            "--config /run/bazzite-tessel/appearance.json",
        ),
        "usr/libexec/bazzite-tessel-start-greeter": (
            "--session /usr/libexec/bazzite-tessel-greeter",
        ),
        "usr/libexec/bazzite-tessel-greetd-config": (
            "RUNTIME_APPEARANCE", "recover_invalid_appearance", "DISABLE_AUTOLOGIN",
        ),
        "usr/libexec/bazzite-tessel-initial-session": (
            "Tessel:wlroots",
        ),
    }
    checked: list[str] = []
    for relative, needles in required_text.items():
        value = text(at(root, relative))
        for needle in needles:
            if needle not in value:
                raise PolicyError(f"missing no-fallback guard {needle!r} in {relative}")
        checked.append(relative)

    metadata_consumers = [
        "etc/profile.d/askpass.sh",
        "usr/bin/bazzite-rollback-helper",
        "usr/bin/bazzite-steam",
        "usr/bin/bazzite-steam-firstrun",
        "usr/bin/custom-resolution-helper",
        "usr/libexec/bazzite-fetch-image",
        "usr/libexec/bazzite-flatpak-manager",
        "usr/libexec/bazzite-hardware-setup",
        "usr/libexec/bazzite-user-setup",
        "usr/share/ublue-os/just/80-bazzite.just",
        "usr/share/ublue-os/just/82-bazzite-sunshine.just",
        "usr/share/ublue-os/just/82-bazzite-waydroid.just",
        "usr/share/ublue-os/just/83-bazzite-audio.just",
        "usr/share/ublue-os/motd/env.sh",
    ]
    if mode == "deck":
        metadata_consumers += [
            "usr/share/ublue-os/just/85-bazzite-image.just",
            "usr/share/ublue-os/just/95-bazzite-deck-session.just",
        ]
    for relative in metadata_consumers:
        value = text(at(root, relative))
        if "METADATA_FILTER" not in value or "jq -er -s -f" not in value:
            raise PolicyError(f"shared single-document metadata parser is missing: {relative}")
        fields = (
            "MOTD_PARSED_IMAGE_VENDOR MOTD_PARSED_VERSION MOTD_PARSED_VERSION_PRETTY"
            if relative == "usr/share/ublue-os/motd/env.sh"
            else "METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY"
        )
        if fields not in value:
            raise PolicyError(f"incomplete 17-field metadata reader: {relative}")
        for line in active_lines(value):
            if "IMAGE_INFO" in line and "jq" in line and "jq -er -s -f" not in line:
                raise PolicyError(f"independent image-metadata query remains in {relative}: {line}")
        checked.append(relative)
    for relative in (
        "usr/libexec/bazzite-tessel-greetd-config",
        "usr/libexec/bazzite-tessel-session-choice",
    ):
        value = text(at(root, relative))
        for needle in ("METADATA_MODULE", "validated_metadata", "image_metadata.py"):
            if needle not in value:
                raise PolicyError(f"complete Python metadata validation is missing {needle!r} in {relative}")
        checked.append(relative)
    session_choice = text(at(root, "usr/libexec/bazzite-tessel-session-choice"))
    for needle in ("CAS_SCHEMA", "cas_expected_from_status", "set-cas", "cas_expected"):
        if needle not in session_choice:
            raise PolicyError(f"status-bound CAS guard is missing {needle!r}")
    metadata_module = text(at(root, "usr/share/ublue-os/tessel/image_metadata.py"))
    for needle in (
        "FIELDS", "VARIANTS", "validate_no_fallback", "tessel-commit",
        "image-vendor", "version-pretty", "IMAGE_TAG", "expected_ref",
    ):
        if needle not in metadata_module:
            raise PolicyError(f"Python metadata module is missing {needle!r}")
    checked.append("usr/share/ublue-os/tessel/image_metadata.py")

    metadata_filter = text(at(root, "usr/share/ublue-os/tessel/image-metadata.jq"))
    for needle in (
        "length != 1", "string_field", "nonempty", "no-fallback-static",
        "fedora_version", "image_ref", "tessel_commit", "image_vendor",
        "version_pretty", "containers-storage:localhost/",
    ):
        if needle not in metadata_filter:
            raise PolicyError(f"shared metadata filter is missing {needle!r}")
    checked.append("usr/share/ublue-os/tessel/image-metadata.jq")
    initial = text(at(root, "usr/libexec/bazzite-tessel-initial-session"))
    if "Tessel;wlroots" in initial:
        raise PolicyError("Tessel session environment uses a semicolon instead of XDG's colon separator")
    for relative in ("usr/share/xdg-terminal-exec/tessel-xdg-terminals.list",
                     "usr/share/xdg-terminal-exec/wlroots-xdg-terminals.list"):
        value = text(at(root, relative))
        if list(active_lines(value)) != ["org.gnome.Ptyxis.desktop"]:
            raise PolicyError(f"unexpected terminal selection in {relative}")
        checked.append(relative)
    for relative in (
        "usr/bin/bazzite-desktop-bootstrap",
        "usr/libexec/fedora-kinoite-plasmalogin-workaround",
        "usr/share/xdg-terminal-exec/kde-xdg-terminals.list",
        "usr/bin/steamos-polkit-helpers/steamos-restart-sddm",
    ):
        path = at(root, relative)
        if path.exists() or path.is_symlink():
            raise PolicyError(f"removed fallback helper remains: {relative}")
        checked.append(relative)
    cleanup = at(root, "etc/systemd/user/steamos-manager-session-cleanup.service")
    unit = at(root, "usr/lib/systemd/user/steamos-manager-session-cleanup.service")
    if unit.exists() and not (cleanup.is_symlink() and os.readlink(cleanup) == "/dev/null"):
        raise PolicyError("SDDM temporary-session cleanup unit is not masked")
    checked.append("usr/lib/systemd/user/steamos-manager-session-cleanup.service")
    return checked


def validate_wallpapers(root: Path) -> list[str]:
    links: list[str] = []
    for directory in ("usr/share/backgrounds", "usr/share/wallpapers"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        for current, dirnames, filenames in os.walk(parent, followlinks=False):
            for name in [*dirnames, *filenames]:
                file = Path(current) / name
                if not file.is_symlink():
                    continue
                relative = file.relative_to(root).as_posix()
                links.append(relative)
                if not file.exists():
                    raise PolicyError(f"dangling wallpaper link: {relative}")
                target = os.readlink(file)
                if "f45" in target.lower() or "f45" in str(file.resolve()).lower():
                    raise PolicyError(f"F45 wallpaper link remains: {relative} -> {target}")
    if not regular(at(root, "usr/share/wallpapers/tessel/slate-3840x2160.png")):
        raise PolicyError("Tessel Slate wallpaper fallback is missing")
    return sorted(links)


def validate_write_safety(
    root: Path,
    *,
    owner_uid: int = 0,
    owner_gid: int = 0,
    validation_stage: str = "post-cleanup",
) -> list[str]:
    """Check the root-owned, non-writable boundaries used by login helpers.

    The ownership arguments exist for disposable non-root fixtures; production
    validation uses the default root UID/GID.  No caller-controlled path or
    environment value is accepted here.  Producer image-info.json is created
    after the Tessel stage, so only post-cleanup requires that one file.
    """
    if validation_stage not in {"tessel-stage", "post-cleanup"}:
        raise PolicyError(f"unknown no-fallback validation stage: {validation_stage}")
    checked: set[str] = set()

    def check_directory(relative: str, *, required: bool) -> bool:
        path = at(root, relative)
        try:
            info = path.lstat()
        except FileNotFoundError as error:
            if required:
                raise PolicyError(f"required login directory is missing: {relative}") from error
            return False
        if not stat.S_ISDIR(info.st_mode):
            raise PolicyError(f"login boundary is not a real directory: {relative}")
        if info.st_uid != owner_uid or info.st_gid != owner_gid:
            raise PolicyError(f"login directory has unexpected ownership: {relative}")
        if stat.S_IMODE(info.st_mode) & 0o022:
            raise PolicyError(f"login directory is group/world-writable: {relative}")
        checked.add(relative)
        return True

    def check_ancestors(relative: str, *, required: bool) -> bool:
        parts = Path(relative).parts
        for index in range(1, len(parts)):
            ancestor = Path(*parts[:index]).as_posix()
            if not check_directory(ancestor, required=required):
                return False
        return True

    def check_file(relative: str, *, required: bool) -> bool:
        path = at(root, relative)
        try:
            info = path.lstat()
        except FileNotFoundError as error:
            if required:
                raise PolicyError(f"required login file is missing: {relative}") from error
            return False
        if not stat.S_ISREG(info.st_mode):
            raise PolicyError(f"login boundary is not a regular non-symlink file: {relative}")
        if info.st_uid != owner_uid or info.st_gid != owner_gid:
            raise PolicyError(f"login file has unexpected ownership: {relative}")
        mode = stat.S_IMODE(info.st_mode)
        if mode & 0o022:
            raise PolicyError(f"login file is group/world-writable: {relative}")
        if relative.endswith("tessel-login-helper"):
            if mode & 0o6000 or not mode & 0o111:
                raise PolicyError(f"Tessel helper must be executable and non-setuid: {relative}")
        checked.add(relative)
        return True

    required_directories = {
        "etc/tessel", "etc/tessel/login", "usr/share/wayland-sessions",
        "usr/lib/tessel", "usr/share/ublue-os/tessel",
    }
    directories = (
        "etc/tessel", "etc/tessel/login",
        "usr/share/wayland-sessions", "usr/share/xsessions",
        "usr/local/share/wayland-sessions", "usr/local/share/xsessions",
        "usr/lib/tessel", "usr/share/ublue-os/tessel",
    )
    for relative in directories:
        required = relative in required_directories
        if required:
            check_ancestors(relative, required=True)
            check_directory(relative, required=True)
        else:
            # OSTree commonly provides /usr/local as a (sometimes dangling)
            # symlink into /var.  Resolve within the image and check every
            # existing ancestor, even when the final session directory is absent.
            resolved = resolve_within_root(root, at(root, relative))
            validate_resolved_directory(
                root, resolved, owner_uid=owner_uid, owner_gid=owner_gid,
            )

    for relative in (
        "etc/tessel/login/appearance.json",
        "usr/share/ublue-os/tessel/appearance-migration.json",
        "usr/share/ublue-os/tessel/image-metadata.jq",
        "usr/share/ublue-os/tessel/image_metadata.py",
        "usr/lib/tessel/tessel-login-helper",
    ):
        check_ancestors(relative, required=True)
        check_file(relative, required=True)
    if validation_stage == "post-cleanup":
        relative = "usr/share/ublue-os/image-info.json"
        check_ancestors(relative, required=True)
        check_file(relative, required=True)

    # The helper may create this later at runtime.  If it already exists in the
    # image, validate its final component and all in-image ancestors as well.
    relative = "etc/tessel/login/displays.json"
    if check_ancestors(relative, required=False):
        check_file(relative, required=False)

    # Session entry points and every active/inactive PAM file are security
    # boundaries too. Check final-file ownership and modes, and resolve PAM
    # symlinks beneath the image so their targets receive the same checks.
    for relative in ("usr/share/wayland-sessions/tessel.desktop",):
        check_ancestors(relative, required=True)
        check_file(relative, required=True)
    for directory in ("usr/share/wayland-sessions", "usr/share/xsessions"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        if not parent.is_dir() or parent.is_symlink():
            raise PolicyError(f"session boundary is not a real directory: {directory}")
        for file in sorted(parent.glob("*.desktop")):
            relative = file.relative_to(root).as_posix()
            check_ancestors(relative, required=True)
            check_file(relative, required=True)

    pam_files: set[str] = set()
    for directory in ("etc/pam.d", "usr/lib/pam.d"):
        parent = at(root, directory)
        if not parent.exists():
            continue
        if not parent.is_dir() or parent.is_symlink():
            raise PolicyError(f"PAM boundary is not a real directory: {directory}")
        for file in sorted(parent.iterdir()):
            relative = file.relative_to(root).as_posix()
            if file.is_symlink():
                _resolved, canonical = resolve_pam_path(root, relative)
                pam_files.add(canonical)
            else:
                pam_files.add(relative)
    for service in (
        "bazzite-tessel-login", "tessel-login", "tessel-login-auth",
        "greetd", "greetd-greeter",
    ):
        relative = pam_service_path(root, service)
        # Top-level service overrides must themselves be regular files; an
        # include symlink is checked through its resolved target below.
        check_ancestors(relative, required=True)
        check_file(relative, required=True)
        pam_files.add(relative)
    for relative in sorted(pam_files):
        check_ancestors(relative, required=True)
        check_file(relative, required=True)
    return sorted(checked)


def validate_all(
    root: Path,
    mode: str,
    *,
    validation_stage: str = "post-cleanup",
) -> dict:
    if validation_stage not in {"tessel-stage", "post-cleanup"}:
        raise PolicyError(f"unknown no-fallback validation stage: {validation_stage}")
    return {
        "validation_stage": validation_stage,
        "image_info_required": validation_stage == "post-cleanup",
        "sessions": validate_sessions(root, mode),
        "portals": validate_portals(root),
        "presets": validate_presets(root),
        "autostarts": validate_autostarts(root, mode),
        "pam": validate_pam(root),
        "helpers": validate_helpers(root, mode),
        "staged_guards": validate_staged_guards(root, mode),
        "wallpaper_links": validate_wallpapers(root),
        "write_safety": validate_write_safety(root, validation_stage=validation_stage),
    }


def main(argv: list[str]) -> int:
    try:
        if len(argv) not in {3, 4}:
            raise PolicyError("usage: static_policy.py ROOT deck|desktop [tessel-stage|post-cleanup]")
        validation_stage = argv[3] if len(argv) == 4 else "post-cleanup"
        result = validate_all(Path(argv[1]), argv[2], validation_stage=validation_stage)
    except (PolicyError, OSError) as error:
        print(f"Static no-fallback policy failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
