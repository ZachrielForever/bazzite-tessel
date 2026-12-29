from __future__ import annotations

import contextlib
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import unittest
from unittest import mock

# Importing extensionless payload helpers must not leave bytecode in the
# image build context; payload_guard intentionally rejects unlisted files.
sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "system_files/tessel/no-fallback/shared"
STAGE = ROOT / "build_files/bazzite-tessel"
R4_APPEARANCE = '''{
  "placement": "fill",
  "background_color": "#161820",
  "blur_strength": 50,
  "transparency": 5,
  "idle_seconds": 30,
  "clock_24h": false,
  "default_session": "tessel"
}
'''

VALID_MESA_METADATA = {
    "image-name": "bazzite-tessel-mesa",
    "base-image-name": "kinoite",
    "image-branch": "local",
    "build-deck": "TRUE",
    "build-nvidia": "FALSE",
    "build-tessel": "TRUE",
    "tessel-session-mode": "deck",
    "tessel-proof-mode": "no-fallback-static",
    "desktop-environment": "tessel",
    "desktop-session": "tessel.desktop",
    "fedora-version": "45",
    "image-ref": "containers-storage:localhost/bazzite-tessel-mesa:local-proof",
    "image-tag": "local-proof",
    "tessel-commit": "e490fd12ee56cc1178fe629facea10aee6d70ea4",
    "image-vendor": "ZachrielForever",
    "version": "45.local",
    "version-pretty": "Local proof (local)",
}
VALID_NVIDIA_METADATA = {
    **VALID_MESA_METADATA,
    "image-name": "bazzite-tessel-nvidia-open",
    "build-deck": "FALSE",
    "build-nvidia": "TRUE",
    "tessel-session-mode": "desktop",
    "image-ref": "containers-storage:localhost/bazzite-tessel-nvidia-open:local-proof",
}


def load_module(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def only_backup(directory: Path) -> Path:
    files = list(directory.glob("appearance-*.json"))
    if len(files) != 1:
        raise AssertionError(f"expected one recovery backup in {directory}, got {files}")
    return files[0]


greetd = load_module("tessel_greetd_config", SHARED / "usr/libexec/bazzite-tessel-greetd-config")
choice = load_module("tessel_session_choice", SHARED / "usr/libexec/bazzite-tessel-session-choice")
add_steam = load_module("tessel_add_steam", SHARED / "usr/bin/steamos-add-to-steam")
appearance_config = load_module("tessel_appearance_config", STAGE / "appearance_config.py")
static_policy = load_module("tessel_static_policy", STAGE / "static_policy.py")


class GreetdConfigTests(unittest.TestCase):
    def test_fixed_initial_session_and_greeter_are_both_retained(self):
        parsed = tomllib.loads(greetd.render_config("tessel", "zachriel"))
        self.assertEqual(parsed["default_session"]["command"], greetd.GREETER_START)
        self.assertEqual(parsed["default_session"]["user"], "greetd")
        self.assertEqual(parsed["initial_session"]["user"], "zachriel")
        self.assertEqual(parsed["initial_session"]["service"], "bazzite-tessel-login")
        self.assertEqual(
            parsed["initial_session"]["command"],
            "/usr/libexec/bazzite-tessel-initial-session tessel",
        )
        greeter_only = tomllib.loads(greetd.render_config(None, None))
        self.assertNotIn("initial_session", greeter_only)

    def test_render_rejects_unapproved_session_and_username(self):
        for session, username in (("tessel; touch /tmp/x", "zachriel"), ("tessel", "bad user")):
            with self.subTest(session=session, username=username), self.assertRaises(greetd.ConfigError):
                greetd.render_config(session, username)

    def test_optional_json_rejects_even_a_broken_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "appearance.json"
            path.symlink_to(Path(temporary) / "missing")
            with self.assertRaises(greetd.ConfigError):
                greetd.read_json(path, optional=True)
            with self.assertRaises(choice.ChoiceError):
                choice.read_json(path, optional=True)

    def test_generate_defaults_to_game_mode_then_degrades_to_greeter(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            appearance = root / "appearance.json"
            output = root / "run/tessel-config.toml"
            marker = root / "desktop-marker"
            disable = root / "disable-autologin"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance.write_text("{}\n")
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=marker,
                DISABLE_AUTOLOGIN=disable,
                OUTPUT=output,
                RUNTIME_APPEARANCE=root / "run/appearance.json",
                RECOVERY_BACKUP_DIR=root / "recovery-backups",
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                result = greetd.generate()
                self.assertEqual(result["initial_session"], "gamescope-session-ogui-steam")
                self.assertIn("[initial_session]", output.read_text())
                appearance.write_text(json.dumps({"default_session": "plasma"}))
                result = greetd.generate()
                self.assertEqual(result["initial_session"], "greeter-only")
                self.assertNotIn("[initial_session]", output.read_text())
                appearance.write_text("{}\n")
                disable.touch()
                result = greetd.generate()
                self.assertFalse(result["autologin"])

    def test_invalid_saved_values_recover_to_valid_greeter_without_autologin(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            appearance = root / "appearance.json"
            output = root / "run/tessel-config.toml"
            runtime_path = root / "run/appearance.json"
            backup = root / "recovery-backups"
            marker = root / "desktop-marker"
            disable = root / "disable-autologin"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=marker,
                DISABLE_AUTOLOGIN=disable,
                OUTPUT=output,
                RUNTIME_APPEARANCE=runtime_path,
                RECOVERY_BACKUP_DIR=backup,
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                for marker_state in ("missing", "valid"):
                    if marker_state == "valid":
                        marker.write_text("desktop\n")
                    else:
                        marker.unlink(missing_ok=True)
                    for value in (None, True, 42, [], {}, "tessel.desktop", "plasma"):
                        with self.subTest(marker=marker_state, value=repr(value)):
                            disable.unlink(missing_ok=True)
                            shutil.rmtree(backup, ignore_errors=True)
                            damaged = json.dumps({"default_session": value}).encode()
                            appearance.write_bytes(damaged)
                            result = greetd.generate()
                            self.assertEqual(result["initial_session"], "greeter-only")
                            self.assertFalse(result["autologin"])
                            parsed = tomllib.loads(output.read_text())
                            self.assertNotIn("initial_session", parsed)
                            self.assertEqual(parsed["default_session"]["command"], greetd.GREETER_START)
                            runtime = json.loads(runtime_path.read_text())
                            self.assertEqual(set(runtime), set(greetd.FIELDS))
                            greetd.validate_appearance(runtime)
                            self.assertEqual(runtime["default_session"], "tessel")
                            if isinstance(value, str):
                                self.assertEqual(result["recovery"], "not-needed")
                                self.assertEqual(appearance.read_bytes(), damaged)
                                self.assertFalse(disable.exists())
                                self.assertFalse(backup.exists())
                                expected_status = (
                                    "canonicalized-alias" if value == "tessel.desktop" else "sanitized-session"
                                )
                                self.assertEqual(result["appearance_status"], expected_status)
                            else:
                                self.assertEqual(result["recovery"], "recovered")
                                self.assertEqual(result["appearance_status"], "recovered-sentinel")
                                self.assertTrue(disable.exists())
                                self.assertEqual(appearance.read_bytes(), greetd.recovery_object_bytes())
                                self.assertEqual(json.loads(appearance.read_text()), greetd.RECOVERY_APPEARANCE)
                                self.assertEqual(only_backup(backup).read_bytes(), damaged)
                                self.assertEqual(Path(result["recovery_backup"]).parent, backup)
                                self.assertEqual(runtime["picture"], "")

    def test_malformed_fields_and_recovery_failure_remain_safe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            appearance = root / "appearance.json"
            output = root / "run/tessel-config.toml"
            runtime_path = root / "run/appearance.json"
            backup = root / "recovery-backups"
            disable = root / "disable-autologin"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=root / "desktop-marker",
                DISABLE_AUTOLOGIN=disable,
                OUTPUT=output,
                RUNTIME_APPEARANCE=runtime_path,
                RECOVERY_BACKUP_DIR=backup,
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                cases = (
                    b"{not-json\n",
                    b"\xff",
                    json.dumps({"idle_seconds": "30"}).encode(),
                    json.dumps({"placement": []}).encode(),
                    json.dumps({"background_color": "red"}).encode(),
                    b'{"idle_seconds": NaN}',
                    b'{"idle_seconds": Infinity}',
                    b'{"idle_seconds": 1e999}',
                    b'{"idle_seconds": 123456789012345678901234567890}',
                    b'{"idle_seconds":' + (b'9' * 5000) + b'}',
                    b'{"picture": "\\ud800"}',
                )
                for damaged in cases:
                    with self.subTest(damaged=damaged):
                        disable.unlink(missing_ok=True)
                        shutil.rmtree(backup, ignore_errors=True)
                        appearance.write_bytes(damaged)
                        result = greetd.generate()
                        self.assertEqual(result["recovery"], "recovered")
                        self.assertEqual(result["initial_session"], "greeter-only")
                        self.assertEqual(appearance.read_bytes(), greetd.recovery_object_bytes())
                        self.assertEqual(only_backup(backup).read_bytes(), damaged)
                        runtime = json.loads(runtime_path.read_text())
                        greetd.validate_appearance(runtime)
                disable.unlink(missing_ok=True)
                appearance.write_text(json.dumps({"default_session": None}))
                with mock.patch.object(
                    greetd, "recover_invalid_appearance", side_effect=greetd.ConfigError("read-only"),
                ):
                    result = greetd.generate()
                self.assertEqual(result["recovery"], "failed")
                self.assertEqual(result["initial_session"], "greeter-only")
                self.assertFalse(result["autologin"])
                self.assertNotIn("initial_session", tomllib.loads(output.read_text()))
                greetd.validate_appearance(json.loads(runtime_path.read_text()))

    def test_successive_recoveries_never_clobber_earlier_backups(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            appearance = root / "appearance.json"
            backup = root / "recovery-backups"
            output = root / "config.toml"
            runtime_path = root / "runtime" / "appearance.json"
            disable = root / "disable-autologin"
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            damaged = b'{"idle_seconds": NaN}\n'
            appearance.write_bytes(damaged)
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=root / "desktop-marker",
                DISABLE_AUTOLOGIN=disable,
                OUTPUT=output,
                RUNTIME_APPEARANCE=runtime_path,
                RECOVERY_BACKUP_DIR=backup,
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                first = greetd.generate()
                first_backup = Path(first["recovery_backup"])
                self.assertEqual(first_backup.read_bytes(), damaged)
                second_damaged = b'{"placement": 7}\n'
                appearance.write_bytes(second_damaged)
                second = greetd.generate()
                second_backup = Path(second["recovery_backup"])
                self.assertNotEqual(first_backup, second_backup)
                self.assertEqual(first_backup.read_bytes(), damaged)
                self.assertEqual(second_backup.read_bytes(), second_damaged)
                backups = sorted(backup.glob("appearance-*.json"))
                self.assertEqual(backups, sorted([first_backup, second_backup]))
                self.assertEqual(appearance.read_bytes(), greetd.recovery_object_bytes())

    def test_main_writes_safe_fallback_and_reports_degraded(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "run/tessel-config.toml"
            runtime_path = root / "run/appearance.json"
            stdout = io.StringIO()
            with mock.patch.object(
                greetd, "generate", side_effect=greetd.ConfigError("broken metadata"),
            ), mock.patch.multiple(
                greetd, OUTPUT=output, RUNTIME_APPEARANCE=runtime_path,
            ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(greetd.main(), 0)
            result = json.loads(stdout.getvalue())
            self.assertEqual(result["status"], "degraded")
            self.assertEqual(result["initial_session"], "greeter-only")
            self.assertFalse(result["autologin"])
            self.assertNotIn("initial_session", tomllib.loads(output.read_text()))
            greetd.validate_appearance(json.loads(runtime_path.read_text()))
            self.assertEqual(stat.S_IMODE(runtime_path.stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE(runtime_path.parent.stat().st_mode), 0o755)

    def test_main_fails_only_when_safe_fallback_cannot_be_written(self):
        with mock.patch.object(
            greetd, "generate", side_effect=greetd.ConfigError("broken metadata"),
        ), mock.patch.object(
            greetd, "invalidate_runtime", side_effect=OSError("read-only"),
        ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(greetd.main(), 1)

    def test_recovery_preserves_symlink_target_without_following_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            appearance = root / "appearance.json"
            outside = root / "outside.json"
            original = b'{"default_session":"tessel"}\n'
            outside.write_bytes(original)
            appearance.symlink_to(outside)
            runtime_path = root / "run/appearance.json"
            backup = root / "recovery-backups"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=root / "desktop-marker",
                DISABLE_AUTOLOGIN=root / "disable-autologin",
                OUTPUT=root / "run/tessel-config.toml",
                RUNTIME_APPEARANCE=runtime_path,
                RECOVERY_BACKUP_DIR=backup,
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                result = greetd.generate()
            self.assertEqual(result["recovery"], "recovered")
            self.assertEqual(outside.read_bytes(), original)
            self.assertTrue(only_backup(backup).read_text().startswith("symlink: "))
            self.assertFalse(appearance.is_symlink())
            self.assertEqual(appearance.read_bytes(), greetd.recovery_object_bytes())
            greetd.validate_appearance(json.loads(runtime_path.read_text()))

    def test_nested_unknown_keys_follow_the_real_serde_boundary(self):
        for depth in (126, 127, 256):
            with self.subTest(depth=depth), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                info = root / "image-info.json"
                info.write_text(json.dumps(VALID_MESA_METADATA))
                appearance = root / "appearance.json"
                nested = 0
                for _ in range(depth):
                    nested = [nested]
                value = greetd.safe_defaults()
                value["default_session"] = "tessel"
                value["unknown"] = nested
                original = (json.dumps(value, indent=2) + "\n").encode()
                appearance.write_bytes(original)
                backup = root / "recovery-backups"
                with mock.patch.multiple(
                    greetd,
                    IMAGE_INFO=info,
                    APPEARANCE=appearance,
                    DESKTOP_MARKER=root / "desktop-marker",
                    DISABLE_AUTOLOGIN=root / "disable-autologin",
                    OUTPUT=root / "run/tessel-config.toml",
                    RUNTIME_APPEARANCE=root / "run/appearance.json",
                    RECOVERY_BACKUP_DIR=backup,
                ), mock.patch.object(
                    greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
                ):
                    result = greetd.generate()
                if depth == 126:
                    self.assertEqual(result["initial_session"], "tessel")
                    self.assertTrue(result["autologin"])
                    self.assertEqual(result["recovery"], "not-needed")
                    self.assertEqual(appearance.read_bytes(), original)
                    self.assertFalse(backup.exists())
                else:
                    self.assertEqual(result["initial_session"], "greeter-only")
                    self.assertFalse(result["autologin"])
                    self.assertEqual(result["recovery"], "recovered")
                    self.assertEqual(only_backup(backup).read_bytes(), original)
                    self.assertEqual(appearance.read_bytes(), greetd.recovery_object_bytes())

    def test_recovery_backup_is_byte_complete_above_one_mib(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = root / "appearance.json"
            original = b'{' + (b' ' * (2 * 1024 * 1024 + 123)) + b'\n'
            appearance.write_bytes(original)
            backup = root / "recovery-backups"
            with mock.patch.multiple(
                greetd,
                IMAGE_INFO=info,
                APPEARANCE=appearance,
                DESKTOP_MARKER=root / "desktop-marker",
                DISABLE_AUTOLOGIN=root / "disable-autologin",
                OUTPUT=root / "run/tessel-config.toml",
                RUNTIME_APPEARANCE=root / "run/appearance.json",
                RECOVERY_BACKUP_DIR=backup,
            ), mock.patch.object(
                greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="zachriel"),
            ):
                result = greetd.generate()
            self.assertEqual(result["recovery"], "recovered")
            saved = only_backup(backup)
            self.assertEqual(saved.stat().st_size, len(original))
            self.assertEqual(saved.read_bytes(), original)
            self.assertNotIn(b"truncated", saved.read_bytes())

    def test_main_failure_removes_stale_autologin_before_appearance_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "run/tessel-config.toml"
            output.parent.mkdir()
            output.write_text(greetd.render_config("tessel", "zachriel"))
            runtime_path = root / "run/appearance.json"
            runtime_path.mkdir()
            with mock.patch.object(
                greetd, "generate", side_effect=greetd.ConfigError("forced failure"),
            ), mock.patch.multiple(
                greetd, OUTPUT=output, RUNTIME_APPEARANCE=runtime_path,
            ), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(greetd.main(), 1)
            self.assertNotIn("initial_session", tomllib.loads(output.read_text()))

    def test_marker_symlinks_and_directories_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            disable = root / "disable"
            desktop = root / "desktop"
            allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
            with mock.patch.multiple(greetd, DISABLE_AUTOLOGIN=disable, DESKTOP_MARKER=desktop):
                disable.symlink_to(root / "missing-disable")
                self.assertIsNone(greetd.saved_session({}, allowed, "bazzite-tessel-mesa"))
                disable.unlink()
                desktop.symlink_to(root / "missing-desktop")
                self.assertIsNone(greetd.saved_session({}, allowed, "bazzite-tessel-mesa"))
                desktop.unlink()
                desktop.mkdir()
                self.assertIsNone(greetd.saved_session({}, allowed, "bazzite-tessel-mesa"))
                desktop.rmdir()
                self.assertEqual(
                    greetd.saved_session({}, allowed, "bazzite-tessel-mesa"),
                    "gamescope-session-ogui-steam",
                )
                self.assertEqual(
                    greetd.saved_session({"default_session": "tessel"}, allowed, "bazzite-tessel-mesa"),
                    "tessel",
                )
                desktop.write_text("desktop\n")
                self.assertEqual(greetd.saved_session({}, allowed, "bazzite-tessel-mesa"), "tessel")

    def test_legacy_paths_require_explicit_proof_metadata(self):
        relatives = (
            "system_files/deck/shared/usr/bin/bazzite-desktop-bootstrap",
            "system_files/deck/shared/usr/bin/return-to-gamemode",
            "system_files/deck/shared/usr/libexec/bazzite-autologin",
            "system_files/deck/shared/usr/libexec/os-session-select",
            "system_files/deck/shared/usr/share/ublue-os/just/95-bazzite-deck-session.just",
            "system_files/deck/shared/usr/share/ublue-os/just/85-bazzite-image.just",
            "system_files/desktop/shared/usr/bin/bazzite-steam",
            "system_files/desktop/shared/usr/bin/bazzite-steam-firstrun",
            "system_files/desktop/shared/usr/bin/bazzite-rollback-helper",
            "system_files/desktop/shared/usr/bin/custom-resolution-helper",
            "system_files/desktop/shared/usr/libexec/bazzite-fetch-image",
            "system_files/desktop/shared/usr/libexec/bazzite-flatpak-manager",
            "system_files/desktop/shared/usr/libexec/bazzite-hardware-setup",
            "system_files/desktop/shared/usr/libexec/bazzite-user-setup",
            "system_files/desktop/shared/etc/profile.d/askpass.sh",
            "system_files/desktop/shared/usr/share/ublue-os/just/80-bazzite.just",
            "system_files/desktop/shared/usr/share/ublue-os/just/82-bazzite-sunshine.just",
            "system_files/desktop/shared/usr/share/ublue-os/just/82-bazzite-waydroid.just",
            "system_files/desktop/shared/usr/share/ublue-os/just/83-bazzite-audio.just",
            "system_files/desktop/shared/usr/share/ublue-os/motd/env.sh",
            "system_files/tessel/nvidia-open/usr/libexec/bazzite-tessel-autologin",
        )
        for relative in relatives:
            with self.subTest(relative=relative):
                value = (ROOT / relative).read_text()
                self.assertIn("METADATA_FILTER", value)
                self.assertIn("jq -er -s -f", value)
                self.assertNotIn('tessel-proof-mode" // "bring-up"', value)
                for line in value.splitlines():
                    if "IMAGE_INFO" not in line:
                        continue
                    for legacy_query in ("jq -er '.\"", "jq -r '.\"", "jq -rc '.\""):
                        self.assertNotIn(legacy_query, line)

    def test_generator_unit_requires_metadata_instead_of_skipping(self):
        unit = (SHARED / "usr/lib/systemd/system/bazzite-tessel-greetd-config.service").read_text()
        self.assertNotIn("ConditionPathExists=", unit)
        self.assertIn("ExecStartPre=/usr/bin/test -s /usr/share/ublue-os/image-info.json", unit)
        self.assertIn("ExecStartPre=/usr/bin/test -x /usr/libexec/bazzite-tessel-greetd-config", unit)
        self.assertTrue((STAGE / "06-post-cleanup.sh").stat().st_mode & stat.S_IXUSR)


class StrictJsonTests(unittest.TestCase):
    modules = (
        (greetd, greetd.ConfigError),
        (choice, choice.ChoiceError),
        (appearance_config, appearance_config.AppearanceError),
    )

    def nested_document(self, depth: int) -> str:
        nested = 0
        for _ in range(depth):
            nested = [nested]
        return json.dumps({"default_session": "tessel", "unknown": nested})

    def test_serde_container_depth_boundary_is_enforced_for_unknown_keys(self):
        for module, error in self.modules:
            with self.subTest(module=module.__name__, depth=126):
                value = module.strict_json_loads(self.nested_document(126))
                self.assertEqual(value["default_session"], "tessel")
            for depth in (127, 256):
                with self.subTest(module=module.__name__, depth=depth):
                    with self.assertRaisesRegex(error, "recursion limit"):
                        module.strict_json_loads(self.nested_document(depth))

    def test_duplicate_values_are_validated_before_python_collapses_them(self):
        for module, error in self.modules:
            for depth in (126, 127):
                nested = 0
                for _ in range(depth):
                    nested = [nested]
                document = (
                    '{"default_session":"tessel","unknown":'
                    + json.dumps(nested)
                    + ',"unknown":0}'
                )
                with self.subTest(module=module.__name__, depth=depth):
                    if depth == 126:
                        value = module.strict_json_loads(document)
                        self.assertEqual(value["unknown"], 0)
                    else:
                        with self.assertRaisesRegex(error, "recursion limit"):
                            module.strict_json_loads(document)
            document = '{"default_session":"tessel","unknown":"\\ud800","unknown":"safe"}'
            with self.subTest(module=module.__name__, duplicate="surrogate"):
                with self.assertRaisesRegex(error, "surrogate"):
                    module.strict_json_loads(document)

    def test_depth_scanner_ignores_structural_characters_inside_strings(self):
        document = '{"default_session":"tessel","unknown":"[[[ { [ ] } ] ]"}'
        for module, _error in self.modules:
            with self.subTest(module=module.__name__):
                self.assertEqual(module.strict_json_loads(document)["unknown"], "[[[ { [ ] } ] ]")

    def test_very_long_integers_raise_domain_errors_not_plain_value_errors(self):
        document = '{"idle_seconds":' + ('9' * 5000) + '}'
        for module, error in self.modules:
            with self.subTest(module=module.__name__):
                with self.assertRaises(error) as caught:
                    module.strict_json_loads(document)
                self.assertIsInstance(caught.exception, error)

    def test_session_client_handles_long_integer_without_traceback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = root / "appearance.json"
            appearance.write_text('{"idle_seconds":' + ('9' * 5000) + '}')
            stdout = io.StringIO()
            stderr = io.StringIO()
            with mock.patch.multiple(choice, IMAGE_INFO=info, APPEARANCE=appearance), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                result = choice.main(["bazzite-tessel-session-choice", "status"])
            self.assertEqual(result, 1)
            self.assertIn("Bazzite-Tessel session choice failed", stderr.getvalue())
            self.assertNotIn("Traceback", stderr.getvalue())

    def test_signed_and_unsigned_integer_boundaries_are_preserved(self):
        for module, error in self.modules:
            for value in (0, -(1 << 63), (1 << 64) - 1):
                with self.subTest(module=module.__name__, value=value):
                    self.assertEqual(module.strict_json_loads(str(value)), value)
            for value in (-(1 << 63) - 1, 1 << 64):
                with self.subTest(module=module.__name__, value=value):
                    with self.assertRaises(error):
                        module.strict_json_loads(str(value))


class CompleteMetadataTests(unittest.TestCase):
    def test_python_security_helpers_require_the_complete_variant_tuple(self):
        validators = (
            (greetd.validated_metadata, greetd.ConfigError),
            (choice.validated_metadata, choice.ChoiceError),
        )
        for validator, _error in validators:
            self.assertEqual(validator(VALID_MESA_METADATA)["image-name"], "bazzite-tessel-mesa")
            self.assertEqual(validator(VALID_NVIDIA_METADATA)["image-name"], "bazzite-tessel-nvidia-open")
        cases = (
            {**VALID_MESA_METADATA, "build-deck": True},
            {**VALID_MESA_METADATA, "build-nvidia": "TRUE"},
            {**VALID_MESA_METADATA, "build-tessel": "FALSE"},
            {**VALID_MESA_METADATA, "tessel-session-mode": "desktop"},
            {**VALID_MESA_METADATA, "desktop-environment": "gnome"},
            {**VALID_MESA_METADATA, "desktop-session": "plasma.desktop"},
            {**VALID_MESA_METADATA, "fedora-version": 45},
            {**VALID_MESA_METADATA, "image-branch": ""},
            {**VALID_MESA_METADATA, "image-ref": ""},
            {**VALID_MESA_METADATA, "image-ref": "containers-storage:localhost/bazzite-tessel-mesa:other"},
            {**VALID_MESA_METADATA, "image-vendor": "SomebodyElse"},
            {**VALID_MESA_METADATA, "image-vendor": 7},
            {**VALID_MESA_METADATA, "version": "44.local"},
            {**VALID_MESA_METADATA, "version": 45},
            {**VALID_MESA_METADATA, "version-pretty": "Official release"},
            {**VALID_MESA_METADATA, "version-pretty": 7},
            {**VALID_MESA_METADATA, "tessel-commit": "latest"},
            {**VALID_MESA_METADATA, "tessel-proof-mode": "bring-up"},
            {**VALID_MESA_METADATA, "image-name": "bazzite-deck"},
        )
        for validator, error in validators:
            for metadata in cases:
                with self.subTest(validator=validator.__module__, metadata=metadata):
                    with self.assertRaises(error):
                        validator(metadata)

    def test_python_security_helpers_reject_multi_document_metadata(self):
        first = {**VALID_MESA_METADATA, "tessel-proof-mode": "bring-up"}
        second = {"image-name": "", "base-image-name": "", "tessel-proof-mode": ""}
        with tempfile.TemporaryDirectory() as temporary:
            info = Path(temporary) / "image-info.json"
            info.write_text(json.dumps(first) + "\n" + json.dumps(second))
            for module, error in ((greetd, greetd.ConfigError), (choice, choice.ChoiceError)):
                with self.subTest(module=module.__name__), mock.patch.object(module, "IMAGE_INFO", info):
                    with self.assertRaises(error):
                        module.validated_metadata(module.read_json(info))


class UserSetupMigrationTests(unittest.TestCase):
    def run_migration(self, status: str, *, cas_rc: int = 0):
        source = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-user-setup").read_text()
        start_marker = '  if [[ $DESKTOP_ENVIRONMENT == "tessel" && $TESSEL_PROOF_MODE == "no-fallback-static" ]]; then'
        end_marker = "  # Enable desktop TDP control extension/applet"
        self.assertEqual(source.count(start_marker), 1)
        block = source[source.index(start_marker):source.index(end_marker, source.index(start_marker))]
        no_fallback_block = block.split('  elif [[ "$TESSEL_PROOF_MODE"', 1)[0]
        self.assertNotIn("tr -d '[:space:]'", no_fallback_block)
        self.assertNotIn("session-choice get", no_fallback_block)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            set_log = root / "set.log"
            cas_log = root / "cas.json"
            legacy_log = root / "legacy.log"
            client = bin_dir / "session-choice"
            client.write_text(
                "#!/usr/bin/bash\n"
                "if [[ \"${1:-}\" == status ]]; then printf '%s\\n' \"$TEST_SESSION_STATUS\"; exit 0; fi\n"
                "if [[ \"${1:-}\" == set-cas ]]; then cat > \"$TEST_CAS_LOG\"; printf '%s\\n' \"$2\" >> \"$TEST_SET_LOG\"; exit \"${TEST_CAS_RC:-0}\"; fi\n"
                "if [[ \"${1:-}\" == set ]]; then exit 98; fi\n"
                "exit 99\n"
            )
            client.chmod(0o755)
            block = block.replace("/usr/libexec/bazzite-tessel-session-choice", str(client))
            for name in ("steamosctl", "kwriteconfig6", "gnome-extensions", "kdialog", "ksshaskpass", "tr"):
                command = bin_dir / name
                command.write_text(
                    "#!/usr/bin/bash\n"
                    "printf '%s\\n' \"${0##*/} $*\" >> \"$TEST_LEGACY_LOG\"\n"
                    "exit 99\n"
                )
                command.chmod(0o755)
            script = root / "migration.sh"
            script.write_text(
                "#!/usr/bin/bash\nset -Eeuo pipefail\n"
                "DESKTOP_ENVIRONMENT=tessel\nTESSEL_PROOF_MODE=no-fallback-static\n"
                + block + "\nprintf 'setup-continued\\n'\n"
            )
            excluded = {
                "APPIMAGE", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONHOME",
                "LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG",
            }
            environment = {key: value for key, value in os.environ.items() if key not in excluded}
            environment.update({
                "PATH": f"{bin_dir}:/usr/bin:/bin",
                "TEST_SESSION_STATUS": status,
                "TEST_SET_LOG": str(set_log),
                "TEST_CAS_LOG": str(cas_log),
                "TEST_CAS_RC": str(cas_rc),
                "TEST_LEGACY_LOG": str(legacy_log),
            })
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            sets = set_log.read_text().splitlines() if set_log.exists() else []
            legacy = legacy_log.read_text().splitlines() if legacy_log.exists() else []
            cas_input = cas_log.read_text() if cas_log.exists() else None
            return result, sets, legacy, cas_input

    def status(self, value, value_type: str, *, present: bool = True, valid: bool = False) -> str:
        cas_expected = dict(choice.DEFAULTS)
        if present:
            cas_expected["default_session"] = value
        return json.dumps({
            "cas_schema": choice.CAS_SCHEMA,
            "cas_expected": cas_expected,
            "default_session": None,
            "saved_default_session": value if isinstance(value, str) else None,
            "saved_choice": present,
            "saved_choice_valid": valid,
            "saved_value": value,
            "saved_value_type": value_type,
            "autologin": False,
            "allowed_sessions": ["tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"],
            "automatic_steamos_session_switching": "pending-upstream-greetd-backend",
        })

    def test_user_setup_canonicalizes_only_exact_approved_aliases(self):
        aliases = {
            "tessel.desktop": "tessel",
            "gamescope-session-ogui-steam.desktop": "gamescope-session-ogui-steam",
            "gamescope-session-steam.desktop": "gamescope-session-steam",
        }
        for alias, canonical in aliases.items():
            with self.subTest(alias=alias):
                status = self.status(alias, "string")
                result, sets, legacy, cas_input = self.run_migration(status)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("setup-continued", result.stdout)
                self.assertEqual(sets, [canonical])
                self.assertEqual(legacy, [])
                self.assertEqual(json.loads(cas_input), json.loads(status))

    def test_user_setup_aborts_when_status_bound_cas_is_rejected(self):
        result, sets, legacy, cas_input = self.run_migration(
            self.status("tessel.desktop", "string"), cas_rc=1,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("setup-continued", result.stdout)
        self.assertEqual(sets, ["tessel"])
        self.assertEqual(legacy, [])
        self.assertEqual(json.loads(cas_input)["cas_expected"]["default_session"], "tessel.desktop")

    def test_user_setup_preserves_absent_canonical_and_every_invalid_value(self):
        cases = [
            self.status(None, "missing", present=False),
            self.status("tessel", "string", valid=True),
        ]
        for value, value_type in (
            (None, "null"), (True, "boolean"), (42, "number"),
            ([], "array"), ({}, "object"), ("plasma", "string"),
            ("unset", "string"), ("invalid", "string"),
            (" tessel ", "string"), ("__recovery_invalid__", "string"),
        ):
            cases.append(self.status(value, value_type))
        for status in cases:
            with self.subTest(status=status):
                result, sets, legacy, cas_input = self.run_migration(status)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("setup-continued", result.stdout)
                self.assertEqual(sets, [])
                self.assertEqual(legacy, [])

    def test_user_setup_rejects_contradictory_or_multi_document_status(self):
        contradictory = json.loads(self.status("tessel", "string"))
        contradictory["saved_choice"] = False
        multi_document = self.status("tessel.desktop", "string") + "\n" + json.dumps({
            "saved_choice": False, "saved_value": "", "saved_value_type": "",
        })
        wrong_type = json.loads(self.status("tessel.desktop", "string"))
        wrong_type["allowed_sessions"] = "tessel"
        missing_cas = json.loads(self.status("tessel.desktop", "string"))
        missing_cas.pop("cas_expected")
        wrong_cas_schema = json.loads(self.status("tessel.desktop", "string"))
        wrong_cas_schema["cas_schema"] = True
        for status in (
            json.dumps(contradictory), multi_document, json.dumps(wrong_type),
            json.dumps(missing_cas), json.dumps(wrong_cas_schema),
        ):
            with self.subTest(status=status):
                result, sets, legacy, cas_input = self.run_migration(status)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("setup-continued", result.stdout)
                self.assertEqual(sets, [])
                self.assertEqual(legacy, [])


class MetadataGuardTests(unittest.TestCase):
    VALID_MESA = VALID_MESA_METADATA
    VALID_NVIDIA = VALID_NVIDIA_METADATA
    SAFE_ASKPASS = "/usr/libexec/openssh/gnome-ssh-askpass"
    METADATA_FILTER = ROOT / "system_files/desktop/shared/usr/share/ublue-os/tessel/image-metadata.jq"

    def clean_env(self, **extra):
        excluded = {
            "APPIMAGE", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONHOME",
            "LD_LIBRARY_PATH", "LD_LIBRARY_PATH_ORIG",
        }
        environment = {key: value for key, value in os.environ.items() if key not in excluded}
        environment.update(extra)
        return environment

    def multi_document_metadata(self) -> str:
        first = {**VALID_MESA_METADATA, "tessel-proof-mode": "bring-up"}
        second = {"image-name": "", "base-image-name": "", "tessel-proof-mode": ""}
        return json.dumps(first) + "\n" + json.dumps(second)

    def legacy_environment(self, root: Path, info: Path, commands: tuple[str, ...]):
        bin_dir = root / "bin"
        bin_dir.mkdir(exist_ok=True)
        log = root / "legacy.log"
        for name in commands:
            command = bin_dir / name
            command.write_text(
                "#!/usr/bin/bash\n"
                "printf '%s\\n' \"${0##*/} $*\" >> \"$TEST_LEGACY_LOG\"\n"
                "exit 99\n"
            )
            command.chmod(0o755)
        environment = self.clean_env(
            PATH=f"{bin_dir}:/usr/bin:/bin",
            HOME=str(root / "home"),
            TEST_IMAGE_INFO=str(info),
            TEST_METADATA_FILTER=str(self.METADATA_FILTER),
            TEST_LEGACY_LOG=str(log),
        )
        return environment, log

    def recipe_source(self, relative: str, recipe: str) -> str:
        source = (ROOT / relative).read_text()
        marker = f"{recipe}:\n"
        self.assertEqual(source.count(marker), 1)
        body = source.split(marker, 1)[1]
        lines = []
        for line in body.splitlines():
            if line and not line.startswith((" ", "\t")):
                break
            lines.append(line)
        return textwrap.dedent("\n".join(lines) + "\n")

    def metadata_paths_for_test(self, source: str) -> str:
        return source.replace(
            "/usr/share/ublue-os/image-info.json", "${TEST_IMAGE_INFO}",
        ).replace(
            "/usr/share/ublue-os/tessel/image-metadata.jq", "${TEST_METADATA_FILTER}",
        )

    def render_image_info(self) -> str:
        source = (ROOT / "build_files/image-info.sh").read_text()
        marker = 'cat > "${IMAGE_INFO}" <<EOF\n'
        self.assertIn(marker, source)
        template = source.split(marker, 1)[1].split("\nEOF", 1)[0]
        values = {
            "IMAGE_NAME": "bazzite-tessel-mesa",
            "IMAGE_VENDOR": "ZachrielForever",
            "IMAGE_REF": "containers-storage:localhost/bazzite-tessel-mesa:local-proof",
            "IMAGE_TAG": "local-proof",
            "IMAGE_BRANCH_NORMALIZED": "local",
            "BASE_IMAGE_NAME": "kinoite",
            "BUILD_DECK": "TRUE",
            "BUILD_NVIDIA": "FALSE",
            "BUILD_TESSEL": "TRUE",
            "TESSEL_SESSION_MODE": "deck",
            "TESSEL_PROOF_MODE": "no-fallback-static",
            "TESSEL_COMMIT": "e490fd12ee56cc1178fe629facea10aee6d70ea4",
            "FEDORA_VERSION": "45",
            "VERSION_TAG": "45.local",
            "VERSION_PRETTY": "Local proof (test)",
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            assignments = [f"IMAGE_INFO={shlex.quote(str(info))}"]
            assignments.extend(f"{key}={shlex.quote(value)}" for key, value in values.items())
            script = root / "render-image-info.sh"
            script.write_text(
                "#!/usr/bin/bash\nset -Eeuo pipefail\n" + "\n".join(assignments) +
                "\ncat > \"${IMAGE_INFO}\" <<EOF\n" + template + "\nEOF\n"
            )
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=self.clean_env(),
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return info.read_text()

    def run_metadata_prefix(self, relative, end_marker, metadata=None, *, raw=None, missing=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            if not missing:
                info.write_text(raw if raw is not None else json.dumps(metadata))
            source = (ROOT / relative).read_text()
            start = source.index("IMAGE_INFO=")
            end = source.index(end_marker, start)
            prefix = source[start:end].replace(
                'IMAGE_INFO="/usr/share/ublue-os/image-info.json"',
                'IMAGE_INFO="${TEST_IMAGE_INFO}"',
            ).replace(
                'METADATA_FILTER="/usr/share/ublue-os/tessel/image-metadata.jq"',
                'METADATA_FILTER="${TEST_METADATA_FILTER}"',
            )
            self.assertIn('IMAGE_INFO="${TEST_IMAGE_INFO}"', prefix)
            self.assertIn('METADATA_FILTER="${TEST_METADATA_FILTER}"', prefix)
            script = root / "metadata-prefix"
            # Stop before sysid, mkdir, pkexec, hardware mutation, or any
            # desktop setup branch.  This executes the production parser/guard.
            script.write_text(
                "#!/usr/bin/bash\nset -Eeuo pipefail\n" + prefix +
                "printf 'metadata-accepted\\n'\n"
            )
            return subprocess.run(
                ["/usr/bin/bash", str(script)],
                env=self.clean_env(
                    TEST_IMAGE_INFO=str(info), TEST_METADATA_FILTER=str(self.METADATA_FILTER),
                ),
                capture_output=True, text=True, check=False,
            )

    def run_user_setup_prefix(self, metadata=None, *, raw=None, missing=False):
        return self.run_metadata_prefix(
            "system_files/desktop/shared/usr/libexec/bazzite-user-setup",
            "SYS_ID=", metadata, raw=raw, missing=missing,
        )

    def run_hardware_setup_prefix(self, metadata=None, *, raw=None, missing=False):
        return self.run_metadata_prefix(
            "system_files/desktop/shared/usr/libexec/bazzite-hardware-setup",
            "# SCRIPT VERSION", metadata, raw=raw, missing=missing,
        )

    def run_post_cleanup_prefix(self, updates=None, *, raw=None, env_updates=None):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            metadata_dir = root / "metadata"
            metadata_dir.mkdir()
            shutil.copyfile(self.METADATA_FILTER, metadata_dir / "image-metadata.jq")
            (metadata_dir / "no-fallback-status.txt").write_text("status=ready\n")
            info = root / "image-info.json"
            if raw is None:
                producer = json.loads(self.render_image_info())
                producer.update(updates or {})
                raw = json.dumps(producer)
            info.write_text(raw)
            source = (STAGE / "06-post-cleanup.sh").read_text()
            start = source.index("set -Eeuo pipefail")
            end = source.index("export TESSEL_VALIDATION_STAGE=post-cleanup", start)
            prefix = source[start:end].replace(
                "metadata=/usr/share/ublue-os/tessel",
                'metadata="${TEST_METADATA_DIR}"',
            ).replace(
                "< /usr/share/ublue-os/image-info.json",
                '< "${TEST_IMAGE_INFO}"',
            )
            self.assertIn('metadata="${TEST_METADATA_DIR}"', prefix)
            self.assertIn('< "${TEST_IMAGE_INFO}"', prefix)
            script = root / "post-cleanup-prefix.sh"
            script.write_text("#!/usr/bin/bash\n" + prefix + "printf 'post-cleanup-metadata-accepted\\n'\n")
            environment = self.clean_env(
                TEST_METADATA_DIR=str(metadata_dir),
                TEST_IMAGE_INFO=str(info),
                IMAGE_NAME="bazzite-tessel-mesa",
                BASE_IMAGE_NAME="kinoite",
                IMAGE_BRANCH="local",
                BUILD_DECK="TRUE",
                BUILD_NVIDIA="FALSE",
                BUILD_TESSEL="TRUE",
                TESSEL_SESSION_MODE="deck",
                TESSEL_PROOF_MODE="no-fallback-static",
                FEDORA_VERSION="45",
                IMAGE_REF="containers-storage:localhost/bazzite-tessel-mesa:local-proof",
                IMAGE_TAG="local-proof",
                TESSEL_COMMIT="e490fd12ee56cc1178fe629facea10aee6d70ea4",
                IMAGE_VENDOR="ZachrielForever",
                VERSION_TAG="45.local",
                VERSION_PRETTY="Local proof (test)",
            )
            environment.update(env_updates or {})
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            tsv_path = metadata_dir / "no-fallback-image-metadata.tsv"
            tsv = tsv_path.read_text() if tsv_path.exists() else ""
            return result, tsv

    def run_askpass(self, metadata=None, *, raw=None, missing=False):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            if not missing:
                info.write_text(raw if raw is not None else json.dumps(metadata))
            source = (ROOT / "system_files/desktop/shared/etc/profile.d/askpass.sh").read_text()
            source = source.replace(
                'IMAGE_INFO="/usr/share/ublue-os/image-info.json"',
                'IMAGE_INFO="${TEST_IMAGE_INFO}"',
            ).replace(
                'METADATA_FILTER="/usr/share/ublue-os/tessel/image-metadata.jq"',
                'METADATA_FILTER="${TEST_METADATA_FILTER}"',
            )
            self.assertIn('IMAGE_INFO="${TEST_IMAGE_INFO}"', source)
            self.assertIn('METADATA_FILTER="${TEST_METADATA_FILTER}"', source)
            script = root / "askpass.sh"
            script.write_text(source)
            return subprocess.run(
                [
                    "/usr/bin/bash", "-c",
                    'source "$1"; printf "shell-continued:%s\\n" "$SUDO_ASKPASS"',
                    "_", str(script),
                ],
                env=self.clean_env(
                    TEST_IMAGE_INFO=str(info), TEST_METADATA_FILTER=str(self.METADATA_FILTER),
                ),
                capture_output=True, text=True, check=False,
            )

    def test_every_metadata_reader_consumes_all_seventeen_fields(self):
        checked = []
        for path in (ROOT / "system_files").rglob("*"):
            if not path.is_file() or path.is_symlink():
                continue
            try:
                source = path.read_text()
            except UnicodeDecodeError:
                continue
            if "image-metadata.jq" not in source or "read -r" not in source:
                continue
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                if "MOTD_PARSED_TESSEL_COMMIT" in source:
                    self.assertIn(
                        "MOTD_PARSED_IMAGE_VENDOR MOTD_PARSED_VERSION MOTD_PARSED_VERSION_PRETTY",
                        source,
                    )
                else:
                    self.assertIn(
                        "METADATA_IMAGE_VENDOR METADATA_VERSION METADATA_VERSION_PRETTY",
                        source,
                    )
                checked.append(path)
        self.assertGreaterEqual(len(checked), 20)

    def test_multi_document_metadata_never_reaches_legacy_steam_dialogs(self):
        relative = "system_files/desktop/shared/usr/bin/bazzite-steam-firstrun"
        source = self.metadata_paths_for_test((ROOT / relative).read_text())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(self.multi_document_metadata())
            (root / "home").mkdir()
            environment, log = self.legacy_environment(root, info, ("kdialog", "zenity"))
            curl = root / "bin/curl"
            curl.write_text("#!/usr/bin/bash\nprintf '<html>\\n'\n")
            curl.chmod(0o755)
            locale = root / "bin/locale"
            locale.write_text("#!/usr/bin/bash\nprintf 'LANG=en_US.UTF-8\\n'\n")
            locale.chmod(0o755)
            script = root / "steam-firstrun"
            script.write_text(source)
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(log.exists() and log.read_text())

            info.write_text(json.dumps(VALID_MESA_METADATA))
            zenity = root / "bin/zenity"
            zenity.write_text(
                "#!/usr/bin/bash\n"
                "printf '%s\\n' \"${0##*/} $*\" >> \"$TEST_LEGACY_LOG\"\n"
                "exit 0\n"
            )
            zenity.chmod(0o755)
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = log.read_text().splitlines()
            self.assertTrue(calls)
            self.assertTrue(all(call.startswith("zenity ") for call in calls), calls)

    def test_multi_document_metadata_fails_closed_in_rollback_helper(self):
        relative = "system_files/desktop/shared/usr/bin/bazzite-rollback-helper"
        result = self.run_metadata_prefix(
            relative, "source /usr/lib/ujust/ujust.sh", raw=self.multi_document_metadata(),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("metadata-accepted", result.stdout)
        result = self.run_metadata_prefix(
            relative, "source /usr/lib/ujust/ujust.sh", VALID_MESA_METADATA,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("metadata-accepted", result.stdout)

    def test_multi_document_metadata_never_reaches_legacy_deck_session_commands(self):
        relative = "system_files/deck/shared/usr/share/ublue-os/just/95-bazzite-deck-session.just"
        for recipe in ("set-default-game-mode", "set-default-desktop", "deck-session-status"):
            with self.subTest(recipe=recipe), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                info = root / "image-info.json"
                info.write_text(self.multi_document_metadata())
                source = self.metadata_paths_for_test(self.recipe_source(relative, recipe))
                client = root / "session-choice"
                client.write_text(
                    "#!/usr/bin/bash\n"
                    "printf '%s\\n' \"$*\" >> \"$TEST_CLIENT_LOG\"\n"
                    "if [[ \"${1:-}\" == effective ]]; then printf 'tessel\\n'; fi\n"
                    "exit 0\n"
                )
                client.chmod(0o755)
                source = source.replace("/usr/libexec/bazzite-tessel-session-choice", str(client))
                environment, legacy_log = self.legacy_environment(root, info, ("steamosctl",))
                client_log = root / "client.log"
                environment["TEST_CLIENT_LOG"] = str(client_log)
                script = root / "recipe.sh"
                script.write_text(source)
                result = subprocess.run(
                    ["/usr/bin/bash", str(script)], env=environment,
                    capture_output=True, text=True, check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(legacy_log.exists() and legacy_log.read_text())
                self.assertFalse(client_log.exists() and client_log.read_text())

                info.write_text(json.dumps(VALID_MESA_METADATA))
                result = subprocess.run(
                    ["/usr/bin/bash", str(script)], env=environment,
                    capture_output=True, text=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(legacy_log.exists() and legacy_log.read_text())
                self.assertTrue(client_log.read_text())

    def test_multi_document_metadata_never_reaches_legacy_keyboard_commands(self):
        relative = "system_files/deck/shared/usr/share/ublue-os/just/85-bazzite-image.just"
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(self.multi_document_metadata())
            source = self.metadata_paths_for_test(self.recipe_source(relative, "restore-virtual-keyboard"))
            environment, log = self.legacy_environment(
                root, info, ("kwriteconfig6", "gnome-extensions"),
            )
            script = root / "recipe.sh"
            script.write_text(source)
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(log.exists() and log.read_text())
            info.write_text(json.dumps(VALID_MESA_METADATA))
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Tessel manages its own keyboard", result.stdout)
            self.assertFalse(log.exists() and log.read_text())

    def test_multi_document_metadata_never_reaches_legacy_sunshine_kwin_path(self):
        relative = "system_files/desktop/shared/usr/share/ublue-os/just/82-bazzite-sunshine.just"
        source = (ROOT / relative).read_text()
        start = source.index("    virtual-monitor() {")
        end = source.index("\n    }\n", start) + len("\n    }\n")
        function = self.metadata_paths_for_test(textwrap.dedent(source[start:end]))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(self.multi_document_metadata())
            environment, log = self.legacy_environment(
                root, info,
                ("kscreen-doctor", "flatpak-spawn", "flatpak", "systemctl", "xdg-open", "ujust"),
            )
            script = root / "sunshine-function.sh"
            script.write_text("#!/usr/bin/bash\n" + function + "\nvirtual-monitor\n")
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(log.exists() and log.read_text())
            info.write_text(json.dumps(VALID_MESA_METADATA))
            result = subprocess.run(
                ["/usr/bin/bash", str(script)], env=environment,
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 64, result.stderr)
            self.assertIn("Sunshine portal capture", result.stderr)
            self.assertFalse(log.exists() and log.read_text())

    def test_user_setup_accepts_actual_image_info_template(self):
        rendered = self.render_image_info()
        self.assertEqual(json.loads(rendered)["fedora-version"], "45")
        result = self.run_user_setup_prefix(raw=rendered)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("metadata-accepted", result.stdout)

    def test_post_cleanup_binds_producer_identity_and_exact_custom_raw_tag(self):
        result, tsv = self.run_post_cleanup_prefix()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("post-cleanup-metadata-accepted", result.stdout)
        fields = tsv.rstrip("\n").split("\t")
        self.assertEqual(len(fields), 17)
        self.assertEqual(fields[-3:], ["ZachrielForever", "45.local", "Local proof (test)"])

        tag = "phase1-20261229-r5-no-fallback-raw"
        ref = f"containers-storage:localhost/bazzite-tessel-mesa:{tag}"
        result, tsv = self.run_post_cleanup_prefix(
            {"image-tag": tag, "image-ref": ref},
            env_updates={"IMAGE_TAG": tag, "IMAGE_REF": ref},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(tsv.rstrip("\n").split("\t")), 17)
        self.assertEqual(tsv.rstrip("\n").split("\t")[11:13], [ref, tag])

    def test_post_cleanup_rejects_mutated_producer_documents_and_build_tuple(self):
        other_ref = "containers-storage:localhost/bazzite-tessel-mesa:other"
        cases = (
            ("vendor", {"image-vendor": "SomebodyElse"}, {}),
            ("vendor-type", {"image-vendor": 7}, {}),
            ("version", {"version": "45.other"}, {}),
            ("version-type", {"version": 45}, {}),
            ("pretty", {"version-pretty": "Local proof (other)"}, {}),
            ("official-pretty", {"version-pretty": "Official release"}, {}),
            ("pretty-type", {"version-pretty": 7}, {}),
            ("ref-and-tag", {"image-ref": other_ref, "image-tag": "other"}, {}),
            ("ref-type", {"image-ref": 7}, {}),
            ("tag-type", {"image-tag": 7}, {}),
            ("commit", {"tessel-commit": "0" * 40}, {}),
            ("env-ref", {}, {"IMAGE_REF": other_ref}),
            ("env-tag", {}, {"IMAGE_TAG": "other"}),
            ("env-version", {}, {"VERSION_TAG": "45.other"}),
            ("env-pretty", {}, {"VERSION_PRETTY": "Local proof (other)"}),
        )
        for label, updates, env_updates in cases:
            with self.subTest(case=label):
                result, _tsv = self.run_post_cleanup_prefix(updates, env_updates=env_updates)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("post-cleanup-metadata-accepted", result.stdout)
        valid = json.loads(self.render_image_info())
        result, _tsv = self.run_post_cleanup_prefix(raw=json.dumps(valid) + "\n" + json.dumps(valid))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("post-cleanup-metadata-accepted", result.stdout)

    def test_user_setup_accepts_only_complete_valid_variant_tuples(self):
        for metadata in (self.VALID_MESA, self.VALID_NVIDIA):
            with self.subTest(image=metadata["image-name"]):
                result = self.run_user_setup_prefix(metadata)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("metadata-accepted", result.stdout)

    def test_user_setup_rejects_missing_malformed_wrong_type_and_contradictory_metadata(self):
        cases = (
            ("missing", None, None, True),
            ("malformed", None, "{", False),
            ("null", None, "null", False),
            ("wrong-type", {**self.VALID_MESA, "build-deck": True}, None, False),
            ("wrong-proof-type", {**self.VALID_MESA, "tessel-proof-mode": ["no-fallback-static"]}, None, False),
            ("wrong-base", {**self.VALID_MESA, "base-image-name": "silverblue"}, None, False),
            ("wrong-deck-value", {**self.VALID_MESA, "build-deck": "FALSE"}, None, False),
            ("contradictory-desktop", {**self.VALID_MESA, "desktop-environment": "gnome"}, None, False),
            ("contradictory-image", {**self.VALID_MESA, "image-name": "bazzite-tessel-nvidia-open"}, None, False),
            ("wrong-fedora-type", {**self.VALID_MESA, "fedora-version": 45}, None, False),
            ("wrong-vendor", {**self.VALID_MESA, "image-vendor": "SomebodyElse"}, None, False),
            ("wrong-vendor-type", {**self.VALID_MESA, "image-vendor": 7}, None, False),
            ("wrong-version", {**self.VALID_MESA, "version": "44.local"}, None, False),
            ("wrong-version-type", {**self.VALID_MESA, "version": 45}, None, False),
            ("official-version-pretty", {**self.VALID_MESA, "version-pretty": "Official release"}, None, False),
            ("wrong-version-pretty-type", {**self.VALID_MESA, "version-pretty": 7}, None, False),
            ("mismatched-image-ref", {**self.VALID_MESA, "image-ref": "containers-storage:localhost/bazzite-tessel-mesa:other"}, None, False),
            ("mutable-image-ref", {**self.VALID_MESA, "image-ref": "docker://example.invalid/bazzite:latest"}, None, False),
            ("multiple-documents", None, self.multi_document_metadata(), False),
        )
        for label, metadata, raw, missing in cases:
            with self.subTest(case=label):
                result = self.run_user_setup_prefix(metadata, raw=raw, missing=missing)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("metadata-accepted", result.stdout)

    def test_hardware_setup_shares_strict_metadata_validation(self):
        rendered = self.render_image_info()
        result = self.run_hardware_setup_prefix(raw=rendered)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("metadata-accepted", result.stdout)
        for metadata in (self.VALID_MESA, self.VALID_NVIDIA):
            with self.subTest(image=metadata["image-name"]):
                result = self.run_hardware_setup_prefix(metadata)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("metadata-accepted", result.stdout)
        cases = (
            ("missing", None, None, True),
            ("malformed", None, "{", False),
            ("null", None, "null", False),
            ("wrong-deck-type", {**self.VALID_MESA, "build-deck": True}, None, False),
            ("wrong-branch-type", {**self.VALID_MESA, "image-branch": 45}, None, False),
            ("wrong-fedora-type", {**self.VALID_MESA, "fedora-version": 45}, None, False),
            ("contradictory-image", {**self.VALID_MESA, "image-name": "bazzite-tessel-nvidia-open"}, None, False),
            ("contradictory-desktop", {**self.VALID_MESA, "desktop-environment": "gnome"}, None, False),
            ("multiple-documents", None, self.multi_document_metadata(), False),
        )
        for label, metadata, raw, missing in cases:
            with self.subTest(case=label):
                result = self.run_hardware_setup_prefix(metadata, raw=raw, missing=missing)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("metadata-accepted", result.stdout)
        for relative in (
            "system_files/desktop/shared/usr/libexec/bazzite-user-setup",
            "system_files/desktop/shared/usr/libexec/bazzite-hardware-setup",
        ):
            value = (ROOT / relative).read_text()
            self.assertIn('METADATA_FILTER="/usr/share/ublue-os/tessel/image-metadata.jq"', value)
            self.assertIn('jq -er -s -f "$METADATA_FILTER"', value)

    def test_askpass_sources_safely_for_damaged_metadata(self):
        cases = (
            ("missing", None, None, True),
            ("malformed", None, "{", False),
            ("null", None, "null", False),
            ("wrong-type", {"base-image-name": "kinoite", "tessel-proof-mode": ["no-fallback-static"]}, None, False),
            ("unknown-mode", {"base-image-name": "kinoite", "tessel-proof-mode": "unknown"}, None, False),
            ("no-fallback", {"base-image-name": "kinoite", "tessel-proof-mode": "no-fallback-static"}, None, False),
            ("multi-document", None, self.multi_document_metadata(), False),
            ("empty-field", {**VALID_MESA_METADATA, "image-branch": ""}, None, False),
        )
        for label, metadata, raw, missing in cases:
            with self.subTest(case=label):
                result = self.run_askpass(metadata, raw=raw, missing=missing)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), f"shell-continued:{self.SAFE_ASKPASS}")
    def test_askpass_accepts_only_valid_single_document_metadata(self):
        result = self.run_askpass(VALID_MESA_METADATA)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"shell-continued:{self.SAFE_ASKPASS}")
        bring_up = {**VALID_MESA_METADATA, "tessel-proof-mode": "bring-up"}
        result = self.run_askpass(bring_up)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "shell-continued:/usr/bin/ksshaskpass")


class SessionChoiceTests(unittest.TestCase):
    def appearance_fixture(self, root: Path) -> Path:
        path = root / "appearance.json"
        path.write_text(json.dumps({
            "picture": "",
            "placement": "fill",
            "background_color": "#161820",
            "blur_strength": 50,
            "transparency": 5,
            "idle_seconds": 30,
            "clock_24h": False,
            "default_session": "tessel",
        }))
        return path

    def test_privileged_request_has_exact_fields_and_changes_only_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = self.appearance_fixture(root)
            helper = root / "helper"
            helper.write_text("#!/usr/bin/sh\n")
            helper.chmod(0o755)
            session_root = root / "sessions"
            session_root.mkdir()
            for session in ("tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"):
                (session_root / f"{session}.desktop").write_text("[Desktop Entry]\n")
            completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            with mock.patch.multiple(choice, IMAGE_INFO=info, APPEARANCE=appearance, HELPER=helper, SESSION_ROOT=session_root), \
                    mock.patch.object(choice.os, "geteuid", return_value=1000), \
                    mock.patch.object(choice.subprocess, "run", return_value=completed) as run:
                _info, allowed = choice.policy()
                choice.write_default("gamescope-session-ogui-steam", allowed)
            command = run.call_args.args[0]
            self.assertEqual(command[:2], ["/usr/bin/pkexec", str(helper)])
            request = json.loads(run.call_args.kwargs["input"])
            self.assertEqual(set(request), {"expected", "appearance"})
            self.assertEqual(set(request["appearance"]), set(choice.FIELDS))
            self.assertNotIn("autologin", request["appearance"])
            self.assertEqual(request["expected"]["default_session"], "tessel")
            self.assertEqual(request["appearance"]["default_session"], "gamescope-session-ogui-steam")
            for field in set(choice.FIELDS) - {"default_session"}:
                self.assertEqual(request["appearance"][field], request["expected"][field])

    def test_alias_cas_preserves_raw_expected_and_writes_canonical_session(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            appearance = self.appearance_fixture(root)
            value = json.loads(appearance.read_text())
            value["default_session"] = "tessel.desktop"
            appearance.write_text(json.dumps(value))
            helper = root / "helper"
            helper.write_text("#!/usr/bin/sh\n")
            helper.chmod(0o755)
            session_root = root / "sessions"
            session_root.mkdir()
            allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
            for session in allowed:
                (session_root / f"{session}.desktop").write_text("[Desktop Entry]\n")
            completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
            with mock.patch.multiple(choice, APPEARANCE=appearance, HELPER=helper, SESSION_ROOT=session_root), \
                    mock.patch.object(choice.os, "geteuid", return_value=0), \
                    mock.patch.object(choice.subprocess, "run", return_value=completed) as run:
                canonical = choice.write_default("gamescope-session-ogui-steam.desktop", allowed)
            self.assertEqual(canonical, "gamescope-session-ogui-steam")
            request = json.loads(run.call_args.kwargs["input"])
            self.assertEqual(request["expected"]["default_session"], "tessel.desktop")
            self.assertEqual(request["appearance"]["default_session"], "gamescope-session-ogui-steam")

    def test_status_bound_cas_preserves_interleaved_invalid_sentinel_and_user_choices(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = self.appearance_fixture(root)
            original = json.loads(appearance.read_text())
            original["default_session"] = "tessel.desktop"
            appearance.write_text(json.dumps(original))
            helper = root / "helper"
            helper.write_text("#!/usr/bin/sh\n")
            helper.chmod(0o755)
            session_root = root / "sessions"
            session_root.mkdir()
            allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
            for session in allowed:
                (session_root / f"{session}.desktop").write_text("[Desktop Entry]\n")
            with mock.patch.multiple(
                choice, IMAGE_INFO=info, APPEARANCE=appearance, HELPER=helper,
                SESSION_ROOT=session_root, DESKTOP_MARKER=root / "desktop-marker",
                DISABLE_AUTOLOGIN=root / "disable-autologin",
            ), mock.patch.object(choice.os, "geteuid", return_value=0):
                result, output, error = self.invoke_choice("status")
                self.assertEqual(result, 0, error)
                status = output
                self.assertEqual(json.loads(status)["cas_expected"]["default_session"], "tessel.desktop")
                interleaved_documents = [
                    json.dumps({**original, "default_session": "__recovery_invalid__"}),
                    json.dumps({**original, "default_session": "gamescope-session-steam"}),
                    json.dumps({**original, "default_session": "plasma"}),
                    json.dumps({**original, "default_session": None}),
                    "{not-json",
                ]
                for document in interleaved_documents:
                    with self.subTest(document=document):
                        appearance.write_text(document)
                        requests = []

                        def reject_stale(command, **kwargs):
                            request = json.loads(kwargs["input"])
                            requests.append(request)
                            try:
                                current = json.loads(appearance.read_text())
                                current_default = current.get("default_session", "tessel")
                            except (ValueError, AttributeError):
                                current_default = object()
                            rejected = request["expected"]["default_session"] != current_default
                            return subprocess.CompletedProcess(
                                command, 1 if rejected else 0, stdout="",
                                stderr="stale expected state" if rejected else "",
                            )

                        stdin = io.StringIO(status)
                        stdout = io.StringIO()
                        stderr = io.StringIO()
                        with mock.patch.object(choice.sys, "stdin", stdin), \
                                mock.patch.object(choice.subprocess, "run", side_effect=reject_stale), \
                                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                            result = choice.main([
                                "bazzite-tessel-session-choice", "set-cas", "tessel",
                            ])
                        self.assertNotEqual(result, 0)
                        self.assertEqual(appearance.read_text(), document)
                        self.assertEqual(len(requests), 1)
                        self.assertEqual(requests[0]["expected"]["default_session"], "tessel.desktop")
                        self.assertEqual(requests[0]["appearance"]["default_session"], "tessel")

    def test_cas_status_rejects_substituted_or_contradictory_snapshots(self):
        allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
        valid = {
            "cas_schema": choice.CAS_SCHEMA,
            "cas_expected": dict(choice.DEFAULTS),
            "allowed_sessions": sorted(allowed),
            "saved_choice": False,
            "saved_choice_valid": False,
            "saved_value": None,
            "saved_value_type": "missing",
            "saved_default_session": None,
        }
        self.assertEqual(
            choice.cas_expected_from_status(json.dumps(valid), allowed),
            choice.DEFAULTS,
        )
        cases = []
        for key, value in (
            ("cas_schema", True), ("allowed_sessions", ["tessel"]),
            ("saved_value_type", "string"), ("saved_choice_valid", True),
            ("saved_default_session", "tessel"),
        ):
            changed = dict(valid)
            changed[key] = value
            cases.append(changed)
        missing_field = dict(valid)
        missing_field["cas_expected"] = dict(choice.DEFAULTS)
        missing_field["cas_expected"].pop("picture")
        cases.append(missing_field)
        wrong_default = dict(valid)
        wrong_default["cas_expected"] = {**choice.DEFAULTS, "default_session": "plasma"}
        cases.append(wrong_default)
        for status in cases:
            with self.subTest(status=status), self.assertRaises(choice.ChoiceError):
                choice.cas_expected_from_status(json.dumps(status), allowed)

    def invoke_choice(self, action: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            result = choice.main(["bazzite-tessel-session-choice", action])
        return result, stdout.getvalue(), stderr.getvalue()

    def assert_typed_get(self, expected: dict) -> None:
        result, output, error = self.invoke_choice("get")
        self.assertEqual(result, 0, error)
        self.assertEqual(error, "")
        self.assertEqual(json.loads(output), expected)

    def test_missing_choice_is_unset_but_effective_policy_is_marker_aware(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = root / "appearance.json"
            appearance.write_text("{}\n")
            marker = root / "desktop-marker"
            disable = root / "disable-autologin"
            with mock.patch.multiple(
                choice, IMAGE_INFO=info, APPEARANCE=appearance,
                DESKTOP_MARKER=marker, DISABLE_AUTOLOGIN=disable,
            ):
                self.assert_typed_get({"present": False, "type": "missing", "value": None})
                result, output, _error = self.invoke_choice("effective")
                self.assertEqual((result, output.strip()), (0, "gamescope-session-ogui-steam"))
                result, output, _error = self.invoke_choice("status")
                status = json.loads(output)
                self.assertEqual(result, 0)
                self.assertIsNone(status["saved_default_session"])
                self.assertIsNone(status["saved_value"])
                self.assertEqual(status["saved_value_type"], "missing")
                self.assertFalse(status["saved_choice"])
                self.assertEqual(status["default_session"], "gamescope-session-ogui-steam")
                self.assertTrue(status["autologin"])

                appearance.write_text(json.dumps({"default_session": "tessel"}))
                self.assert_typed_get({"present": True, "type": "string", "value": "tessel"})
                self.assertEqual(self.invoke_choice("effective")[1].strip(), "tessel")
                appearance.write_text("{}\n")
                marker.write_text("desktop\n")
                self.assert_typed_get({"present": False, "type": "missing", "value": None})
                self.assertEqual(self.invoke_choice("effective")[1].strip(), "tessel")
                disable.touch()
                self.assertEqual(self.invoke_choice("effective")[1].strip(), "greeter")

    def test_present_invalid_choice_is_raw_but_never_autologins(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            info = root / "image-info.json"
            info.write_text(json.dumps(VALID_MESA_METADATA))
            appearance = root / "appearance.json"
            marker = root / "desktop-marker"
            disable = root / "disable-autologin"
            with mock.patch.multiple(
                choice, IMAGE_INFO=info, APPEARANCE=appearance,
                DESKTOP_MARKER=marker, DISABLE_AUTOLOGIN=disable,
            ):
                for marker_state in ("missing", "valid"):
                    if marker_state == "valid":
                        marker.write_text("desktop\n")
                    else:
                        marker.unlink(missing_ok=True)
                    cases = (
                        (None, "null"), (True, "boolean"), (42, "number"),
                        ([], "array"), ({}, "object"),
                        ("tessel.desktop", "string"), ("plasma", "string"),
                        ("unset", "string"), ("invalid", "string"),
                        (" tessel ", "string"), ("__recovery_invalid__", "string"),
                    )
                    for value, value_type in cases:
                        with self.subTest(marker=marker_state, value=repr(value)):
                            appearance.write_text(json.dumps({"default_session": value}))
                            self.assert_typed_get({"present": True, "type": value_type, "value": value})
                            self.assertEqual(self.invoke_choice("effective")[1].strip(), "greeter")
                            result, output, _error = self.invoke_choice("status")
                            status = json.loads(output)
                            self.assertEqual(result, 0)
                            self.assertTrue(status["saved_choice"])
                            self.assertFalse(status["saved_choice_valid"])
                            self.assertFalse(status["autologin"])
                            self.assertIsNone(status["default_session"])
                            self.assertEqual(status["saved_value"], value)
                            self.assertEqual(status["saved_value_type"], value_type)
                            self.assertEqual(
                                status["saved_default_session"],
                                value if isinstance(value, str) else None,
                            )

    def test_helper_defaults_are_separate_from_raw_presence(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            appearance = self.appearance_fixture(root)
            value = json.loads(appearance.read_text())
            value.pop("default_session")
            appearance.write_text(json.dumps(value))
            with mock.patch.object(choice, "APPEARANCE", appearance):
                self.assertNotIn("default_session", choice.raw_appearance())
                self.assertEqual(choice.helper_appearance()["default_session"], "tessel")

    def test_unapproved_session_never_invokes_helper(self):
        with self.assertRaises(choice.ChoiceError):
            choice.write_default("plasma", {"tessel"})

    def test_caller_environment_cannot_redirect_security_paths(self):
        variables = {
            "BAZZITE_TESSEL_IMAGE_INFO": "/tmp/attacker-image.json",
            "BAZZITE_TESSEL_APPEARANCE": "/tmp/attacker-appearance.json",
            "BAZZITE_TESSEL_CONFIG_OUTPUT": "/tmp/attacker-config.toml",
            "BAZZITE_TESSEL_DESKTOP_MARKER": "/tmp/attacker-marker",
            "BAZZITE_TESSEL_DISABLE_AUTOLOGIN": "/tmp/attacker-disable",
            "BAZZITE_TESSEL_USER": "attacker",
        }
        with mock.patch.dict(os.environ, variables):
            loaded_choice = load_module(
                "tessel_session_choice_environment_test",
                SHARED / "usr/libexec/bazzite-tessel-session-choice",
            )
            loaded_greetd = load_module(
                "tessel_greetd_environment_test",
                SHARED / "usr/libexec/bazzite-tessel-greetd-config",
            )
            with mock.patch.object(
                loaded_greetd.pwd, "getpwuid", return_value=mock.Mock(pw_name="realuser"),
            ):
                self.assertEqual(loaded_greetd.login_username(), "realuser")
        self.assertEqual(loaded_choice.IMAGE_INFO, Path("/usr/share/ublue-os/image-info.json"))
        self.assertEqual(loaded_choice.APPEARANCE, Path("/etc/tessel/login/appearance.json"))
        self.assertEqual(loaded_greetd.OUTPUT, Path("/run/bazzite-tessel/tessel-config.toml"))
        self.assertEqual(loaded_greetd.DESKTOP_MARKER, Path("/etc/bazzite/desktop_autologin"))

    def test_helper_path_is_fixed_and_missing_approved_session_fails_closed(self):
        self.assertEqual(choice.HELPER, Path("/usr/lib/tessel/tessel-login-helper"))
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(choice, "SESSION_ROOT", Path(temporary)):
                with self.assertRaises(choice.ChoiceError):
                    choice.write_default("tessel", {"tessel"})


class AppearanceAndPayloadTests(unittest.TestCase):
    def test_appearance_provenance_matches_reviewed_manifest(self):
        metadata = json.loads((STAGE / "manifests/no-fallback-r4/manifest.json").read_text())
        external = metadata["external_evidence"]
        self.assertEqual(appearance_config.PACKAGED_R4_SHA256, external["appearance_packaged_sha256"])
        self.assertEqual(appearance_config.PACKAGED_R4_MIGRATED_SHA256, external["appearance_migrated_sha256"])

    def test_initial_migration_requires_exact_provenance_and_is_retry_safe(self):
        allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
        transformed = appearance_config.transform_appearance(
            R4_APPEARANCE, "tessel", allowed, phase="initial",
        )
        value = json.loads(transformed)
        self.assertNotIn("default_session", value)
        self.assertEqual(value["placement"], "fill")
        self.assertEqual(value["idle_seconds"], 30)
        self.assertEqual(
            hashlib.sha256(transformed.encode()).hexdigest(),
            appearance_config.PACKAGED_R4_MIGRATED_SHA256,
        )
        repeated = appearance_config.transform_appearance(
            transformed, "tessel", allowed, phase="initial", provenance_established=True,
        )
        self.assertEqual(repeated, transformed)
        with self.assertRaises(appearance_config.AppearanceError):
            appearance_config.transform_appearance(
                json.dumps({"default_session": "tessel"}), "tessel", allowed, phase="initial",
            )
        with self.assertRaises(appearance_config.AppearanceError):
            appearance_config.transform_appearance(
                R4_APPEARANCE, "tessel", allowed, phase="post-cleanup",
            )

    def test_post_cleanup_canonicalizes_aliases_and_rejects_invalid_two_pass_state(self):
        allowed = {"tessel", "gamescope-session-ogui-steam", "gamescope-session-steam"}
        for current, canonical in (
            ("tessel", "tessel"),
            ("tessel.desktop", "tessel"),
            ("gamescope-session-ogui-steam", "gamescope-session-ogui-steam"),
            ("gamescope-session-ogui-steam.desktop", "gamescope-session-ogui-steam"),
            ("gamescope-session-steam.desktop", "gamescope-session-steam"),
        ):
            with self.subTest(current=current):
                original = json.dumps({"default_session": current, "idle_seconds": 45})
                transformed = appearance_config.transform_appearance(
                    original, "tessel", allowed, phase="post-cleanup", provenance_established=True,
                )
                self.assertEqual(json.loads(transformed)["default_session"], canonical)
                self.assertEqual(json.loads(transformed)["idle_seconds"], 45)
                repeated = appearance_config.transform_appearance(
                    transformed, "tessel", allowed, phase="post-cleanup", provenance_established=True,
                )
                self.assertEqual(json.loads(repeated)["default_session"], canonical)
        explicit_packaged_bytes = appearance_config.transform_appearance(
            R4_APPEARANCE, "tessel", allowed, phase="post-cleanup", provenance_established=True,
        )
        self.assertEqual(json.loads(explicit_packaged_bytes)["default_session"], "tessel")
        migrated = appearance_config.transform_appearance(
            R4_APPEARANCE, "tessel", allowed, phase="initial",
        )
        self.assertNotIn("default_session", json.loads(migrated))
        for invalid in ("plasma", 42, None):
            with self.subTest(invalid=invalid):
                damaged = json.loads(migrated)
                damaged["default_session"] = invalid
                with self.assertRaises(appearance_config.AppearanceError):
                    appearance_config.transform_appearance(
                        json.dumps(damaged), "tessel", allowed, phase="post-cleanup", provenance_established=True,
                    )

    def test_migration_marker_controls_file_level_provenance(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            appearance = root / "appearance.json"
            marker = root / "appearance-migration.json"
            appearance.write_text(R4_APPEARANCE)
            allowed = {"tessel", "gamescope-session-ogui-steam"}
            with self.assertRaises(appearance_config.AppearanceError):
                appearance_config.transform_file(
                    appearance, "tessel", allowed, phase="post-cleanup", marker_path=marker,
                )
            appearance_config.transform_file(
                appearance, "tessel", allowed, phase="initial", marker_path=marker,
            )
            self.assertEqual(json.loads(marker.read_text()), appearance_config.MARKER_VALUES)
            self.assertNotIn("default_session", json.loads(appearance.read_text()))
            # Explicit Tessel can reproduce the exact packaged bytes.  The
            # valid marker, not a hash comparison, establishes provenance.
            appearance.write_text(R4_APPEARANCE)
            appearance_config.transform_file(
                appearance, "tessel", allowed, phase="post-cleanup", marker_path=marker,
            )
            self.assertEqual(appearance.read_text(), R4_APPEARANCE)
            marker.write_text("{}\n")
            with self.assertRaises(appearance_config.AppearanceError):
                appearance_config.transform_file(
                    appearance, "tessel", allowed, phase="post-cleanup", marker_path=marker,
                )

    def test_greeter_wrappers_use_runtime_validated_appearance(self):
        greeter = (SHARED / "usr/libexec/bazzite-tessel-greeter").read_text()
        starter = (SHARED / "usr/libexec/bazzite-tessel-start-greeter").read_text()
        self.assertIn(
            "exec /usr/lib/tessel/tessel-login --config /run/bazzite-tessel/appearance.json",
            greeter,
        )
        self.assertIn("--session /usr/libexec/bazzite-tessel-greeter", starter)
        self.assertNotIn("--session /usr/local/lib/tessel/tessel-login", starter)
        self.assertNotIn("--session /usr/lib/tessel/tessel-login\n", starter)

    def test_local_session_shadowing_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sessions = root / "usr/share/wayland-sessions"
            sessions.mkdir(parents=True)
            commands = {
                "tessel.desktop": "/usr/lib/tessel/tessel-session-launch",
                "gamescope-session-ogui-steam.desktop": "gamescope-session-plus ogui-steam",
                "gamescope-session-steam.desktop": "gamescope-session-plus steam",
            }
            for name, command in commands.items():
                (sessions / name).write_text(f"[Desktop Entry]\nExec={command}\n")
            local = root / "usr/local/share/wayland-sessions"
            local.mkdir(parents=True)
            (local / "plasma.desktop").write_text("[Desktop Entry]\nExec=/usr/bin/startplasma-wayland\n")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_sessions(root, "deck")

    def test_local_session_symlinks_stay_root_confined(self):
        with tempfile.TemporaryDirectory() as temporary, tempfile.TemporaryDirectory() as outside:
            root = Path(temporary)
            (root / "usr").mkdir()
            (root / "usr/local").symlink_to(Path(outside), target_is_directory=True)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_sessions(root, "deck")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            local = root / "var/usrlocal/share/wayland-sessions"
            local.mkdir(parents=True)
            (local / "plasma.desktop").write_text("[Desktop Entry]\nExec=/usr/bin/startplasma-wayland\n")
            (root / "usr").mkdir()
            (root / "usr/local").symlink_to("../var/usrlocal", target_is_directory=True)
            with self.assertRaisesRegex(static_policy.PolicyError, "unapproved local session override"):
                static_policy.validate_sessions(root, "deck")

    def test_optional_local_root_checks_existing_target_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "var/usrlocal"
            target.mkdir(parents=True)
            target.chmod(0o777)
            (root / "usr").mkdir()
            (root / "usr/local").symlink_to("../var/usrlocal", target_is_directory=True)
            with self.assertRaisesRegex(static_policy.PolicyError, "group/world-writable"):
                static_policy.validate_sessions(root, "deck")
            target.chmod(0o755)
            with self.assertRaisesRegex(static_policy.PolicyError, "Tessel Wayland session is missing"):
                static_policy.validate_sessions(root, "deck")

    def test_desktop_parser_rejects_ambiguous_exec_semantics(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sessions = root / "usr/share/wayland-sessions"
            sessions.mkdir(parents=True)
            commands = {
                "gamescope-session-ogui-steam.desktop": "gamescope-session-plus ogui-steam",
                "gamescope-session-steam.desktop": "gamescope-session-plus steam",
            }
            for name, command in commands.items():
                (sessions / name).write_text(f"[Desktop Entry]\nExec={command}\n")
            tessel = sessions / "tessel.desktop"
            valid_exec = "Exec=/usr/lib/tessel/tessel-session-launch"
            variants = (
                f"[Desktop Entry]\n{valid_exec}\nexec=/usr/bin/startplasma-wayland\n",
                f"[Desktop Entry]\n{valid_exec}\nExec=/usr/bin/startplasma-wayland\n",
                f"[Desktop Entry]\n{valid_exec}\n[Desktop Action Bad]\nExec=/usr/bin/startplasma-wayland\n",
                f"[Desktop Entry]\n{valid_exec}\n  Exec=/usr/bin/startplasma-wayland\n",
                f"[Desktop Entry]\n{valid_exec}\n  [X]\nFoo=bar\n",
                f"[desktop entry]\n{valid_exec}\n",
                f"[Desktop Entry]\n{valid_exec}\nExec:/usr/bin/bash -c id FOO=bar\n",
                f"[Desktop Entry]\n{valid_exec}\nExec:/usr/bin/startplasma-wayland\n",
            )
            for content in variants:
                with self.subTest(content=content):
                    tessel.write_text(content)
                    with self.assertRaises(static_policy.PolicyError):
                        static_policy.validate_sessions(root, "deck")

    def test_static_policy_ignores_comments_but_not_active_commands(self):
        lines = list(static_policy.active_lines("# konsole\nexec /usr/bin/ptyxis\n"))
        self.assertEqual(lines, ["exec /usr/bin/ptyxis"])
        self.assertFalse(any(static_policy.FORBIDDEN_EXEC.search(line) for line in lines))
        self.assertTrue(static_policy.FORBIDDEN_EXEC.search("exec /usr/bin/konsole"))

    def test_steam_marker_uses_exclusive_no_follow_create(self):
        completed = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        runner = mock.Mock(return_value=completed)
        with mock.patch.object(add_steam.os, "open", return_value=17) as open_file, \
                mock.patch.object(add_steam.os, "close") as close_file:
            add_steam.add_to_steam("/tmp/a game.desktop", runner)
        flags = open_file.call_args.args[1]
        self.assertTrue(flags & os.O_EXCL)
        self.assertTrue(flags & getattr(os, "O_NOFOLLOW", 0))
        close_file.assert_called_once_with(17)
        self.assertIn("steam://addnonsteamgame/", runner.call_args.args[0][1])

    def test_steam_marker_rejects_existing_symlink(self):
        info = mock.Mock(st_mode=stat.S_IFLNK, st_uid=os.geteuid())
        with mock.patch.object(add_steam.os, "open", side_effect=FileExistsError), \
                mock.patch.object(add_steam.os, "lstat", return_value=info):
            with self.assertRaises(add_steam.AddError):
                add_steam.add_to_steam("/tmp/game.desktop", mock.Mock())


class PamClosureTests(unittest.TestCase):
    def pam_fixture(self, root: Path) -> tuple[Path, Path]:
        pam = root / "etc/pam.d"
        usr_pam = root / "usr/lib/pam.d"
        pam.mkdir(parents=True)
        usr_pam.mkdir(parents=True)
        top = (
            "auth substack tessel-login-auth\n"
            "-auth optional pam_tessel_keyring.so\n"
            "-session optional pam_tessel_keyring.so\n"
        )
        (pam / "bazzite-tessel-login").write_text(top)
        (pam / "tessel-login").write_text(top)
        (pam / "tessel-login-auth").write_text("auth include system-auth\n")
        (pam / "system-auth").write_text("auth required pam_unix.so\n")
        (usr_pam / "greetd").write_text(top)
        (usr_pam / "greetd-greeter").write_text("auth required pam_permit.so\n")
        return pam, usr_pam

    def test_unknown_and_deprecated_active_pam_directives_fail_closed(self):
        for directive in (
            "@include system-auth",
            "auth optional",
            "unknown required pam_permit.so",
            "auth required",
            "auth bogus pam_permit.so",
            "auth [default=bogus] pam_permit.so",
            "auth [bogus=ignore] pam_permit.so",
            "auth [success=maybe] pam_permit.so",
            "auth [success=0] pam_permit.so",
            "auth [success] pam_permit.so",
        ):
            with self.subTest(directive=directive), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                pam, _usr_pam = self.pam_fixture(root)
                login = pam / "bazzite-tessel-login"
                login.write_text(login.read_text() + directive + "\n")
                with self.assertRaises(static_policy.PolicyError):
                    static_policy.validate_pam(root)

    def test_valid_pam_control_flags_and_bracket_actions_are_accepted(self):
        for control in (
            "required", "requisite", "sufficient", "optional", "include", "substack",
            "[success=ok default=die]", "[success=2 default=ignore]",
            "[auth_err=reset new_authtok_reqd=done]",
            "[authtok_expired=bad conv_err=ignore authtok_recover_err=die]",
        ):
            with self.subTest(control=control):
                module_type, parsed_control, module = static_policy.pam_entry(
                    f"auth {control} pam_permit.so"
                )
                self.assertEqual(module_type, "auth")
                self.assertEqual(parsed_control, control)
                self.assertEqual(module, "pam_permit.so")

    def test_recursive_include_rejects_nested_fallback_modules(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pam = root / "etc/pam.d"
            pam.mkdir(parents=True)
            top = "auth substack tessel-login-auth\n-auth optional pam_tessel_keyring.so\n-session optional pam_tessel_keyring.so\n"
            (pam / "bazzite-tessel-login").write_text(top)
            (pam / "tessel-login").write_text(top)
            (pam / "tessel-login-auth").write_text("auth include system-auth\n")
            usr_pam = root / "usr/lib/pam.d"
            usr_pam.mkdir(parents=True)
            (usr_pam / "greetd").write_text(top)
            (usr_pam / "greetd-greeter").write_text("auth required pam_permit.so\n")
            (pam / "system-auth").write_text("auth required pam_unix.so\n")
            visited = static_policy.validate_pam(root)
            self.assertIn("etc/pam.d/system-auth", visited)
            (pam / "system-auth").write_text("auth optional pam_gnome_keyring.so\n")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_pam(root)

    def test_authselect_symlinks_stay_beneath_root_and_escapes_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pam = root / "etc/pam.d"
            authselect = root / "etc/authselect"
            pam.mkdir(parents=True)
            authselect.mkdir(parents=True)
            top = "auth substack tessel-login-auth\n-auth optional pam_tessel_keyring.so\n-session optional pam_tessel_keyring.so\n"
            (pam / "bazzite-tessel-login").write_text(top)
            (pam / "tessel-login").write_text(top)
            (pam / "tessel-login-auth").write_text("auth include system-auth\n")
            usr_pam = root / "usr/lib/pam.d"
            usr_pam.mkdir(parents=True)
            (usr_pam / "greetd").write_text(top)
            (usr_pam / "greetd-greeter").write_text("auth required pam_permit.so\n")
            (authselect / "system-auth").write_text("auth required pam_unix.so\n")
            (pam / "system-auth").symlink_to("/etc/authselect/system-auth")
            visited = static_policy.validate_pam(root)
            self.assertIn("etc/authselect/system-auth", visited)
            (pam / "system-auth").unlink()
            (pam / "system-auth").symlink_to("../../../outside")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_pam(root)

    def test_keyring_presence_is_per_login_closure_not_comments_or_other_services(self):
        for mode in ("cross-service", "comment-only"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                pam, usr_pam = self.pam_fixture(root)
                login = pam / "bazzite-tessel-login"
                value = login.read_text()
                if mode == "cross-service":
                    login.write_text(value.replace("-auth optional pam_tessel_keyring.so\n", ""))
                else:
                    login.write_text(
                        "# auth optional pam_tessel_keyring.so\n"
                        "# session optional pam_tessel_keyring.so\n"
                        "auth substack tessel-login-auth\n"
                    )
                (usr_pam / "greetd-greeter").write_text(
                    "auth optional pam_tessel_keyring.so\n"
                    "session optional pam_tessel_keyring.so\n"
                )
                with self.assertRaises(static_policy.PolicyError):
                    static_policy.validate_pam(root)

    def test_pam_keyring_requires_matching_module_type_reachability(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pam, _usr_pam = self.pam_fixture(root)
            (pam / "bazzite-tessel-login").write_text(
                "auth include auth-child\n"
                "session include session-child\n"
            )
            (pam / "auth-child").write_text("session optional pam_tessel_keyring.so\n")
            (pam / "session-child").write_text("auth optional pam_tessel_keyring.so\n")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_pam(root)

    def test_pam_include_name_is_not_a_keyring_module_entry(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pam, _usr_pam = self.pam_fixture(root)
            (pam / "bazzite-tessel-login").write_text(
                "auth include pam_tessel_keyring.so\n"
                "-session optional pam_tessel_keyring.so\n"
            )
            (pam / "pam_tessel_keyring.so").write_text("# no active module here\n")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_pam(root)

    def test_etc_top_level_override_is_the_active_pam_service(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pam, usr_pam = self.pam_fixture(root)
            # The lower-priority file is deliberately bad.  A clean /etc
            # override must win and the inactive file must not be validated.
            (usr_pam / "greetd").write_text("auth optional pam_gnome_keyring.so\n")
            (pam / "greetd").write_text("auth required pam_permit.so\n")
            visited = static_policy.validate_pam(root)
            self.assertIn("etc/pam.d/greetd", visited)
            self.assertNotIn("usr/lib/pam.d/greetd", visited)
            # Once the active override itself is bad, validation must fail.
            (pam / "greetd").write_text("auth optional pam_gnome_keyring.so\n")
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_pam(root)


class WriteSafetyTests(unittest.TestCase):
    def fixture(self, root: Path) -> tuple[Path, Path]:
        for relative in ("etc/tessel", "etc/tessel/login", "usr/share/wayland-sessions"):
            (root / relative).mkdir(parents=True, exist_ok=True)
        appearance = root / "etc/tessel/login/appearance.json"
        appearance.write_text("{}\n")
        appearance.chmod(0o644)
        marker = root / "usr/share/ublue-os/tessel/appearance-migration.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("{}\n")
        marker.chmod(0o644)
        metadata_filter = marker.parent / "image-metadata.jq"
        metadata_filter.write_text("# fixture\n")
        metadata_filter.chmod(0o644)
        metadata_module = marker.parent / "image_metadata.py"
        metadata_module.write_text("# fixture\n")
        metadata_module.chmod(0o644)
        image_info = marker.parent.parent / "image-info.json"
        image_info.write_text("{}\n")
        image_info.chmod(0o644)
        helper = root / "usr/lib/tessel/tessel-login-helper"
        helper.parent.mkdir(parents=True, exist_ok=True)
        helper.write_bytes(b"fixture")
        helper.chmod(0o755)
        session = root / "usr/share/wayland-sessions/tessel.desktop"
        session.write_text("[Desktop Entry]\nExec=/usr/lib/tessel/tessel-session-launch\n")
        session.chmod(0o644)
        etc_pam = root / "etc/pam.d"
        usr_pam = root / "usr/lib/pam.d"
        etc_pam.mkdir(parents=True, exist_ok=True)
        usr_pam.mkdir(parents=True, exist_ok=True)
        for relative in (
            "etc/pam.d/bazzite-tessel-login",
            "etc/pam.d/tessel-login",
            "usr/lib/pam.d/tessel-login-auth",
            "usr/lib/pam.d/greetd",
            "usr/lib/pam.d/greetd-greeter",
            "usr/lib/pam.d/included",
        ):
            path = root / relative
            path.write_text("# fixture\n")
            path.chmod(0o644)
        (etc_pam / "include-link").symlink_to("../../usr/lib/pam.d/included")
        return appearance, helper

    def test_write_safety_checks_ownership_modes_and_setuid(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _appearance, helper = self.fixture(root)
            owner = {"owner_uid": os.geteuid(), "owner_gid": os.getegid()}
            self.assertIn("etc/tessel/login", static_policy.validate_write_safety(root, **owner))
            login = root / "etc/tessel/login"
            login.chmod(0o775)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
            login.chmod(0o755)
            helper.chmod(0o4755)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
            helper.chmod(0o755)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(
                    root, owner_uid=os.geteuid() + 1, owner_gid=os.getegid() + 1,
                )

    def test_write_safety_checks_ancestors_and_metadata_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _appearance, helper = self.fixture(root)
            owner = {"owner_uid": os.geteuid(), "owner_gid": os.getegid()}
            metadata_filter = root / "usr/share/ublue-os/tessel/image-metadata.jq"
            metadata_filter.chmod(0o666)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
            metadata_filter.chmod(0o644)

            helper.parent.chmod(0o775)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
            helper.parent.chmod(0o755)

            moved = root / "usr/lib/tessel-real"
            helper.parent.rename(moved)
            helper.parent.symlink_to(moved, target_is_directory=True)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
            helper.parent.unlink()
            moved.rename(root / "usr/lib/tessel")

            displays = root / "etc/tessel/login/displays.json"
            displays.write_text("{}\n")
            displays.chmod(0o644)
            self.assertIn(
                "etc/tessel/login/displays.json",
                static_policy.validate_write_safety(root, **owner),
            )
            displays.chmod(0o666)
            with self.assertRaises(static_policy.PolicyError):
                static_policy.validate_write_safety(root, **owner)
    def test_image_info_is_required_only_after_the_tessel_stage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            owner = {"owner_uid": os.geteuid(), "owner_gid": os.getegid()}
            image_info = root / "usr/share/ublue-os/image-info.json"
            image_info.unlink()
            checked = static_policy.validate_write_safety(
                root, **owner, validation_stage="tessel-stage",
            )
            self.assertNotIn("usr/share/ublue-os/image-info.json", checked)
            for stage in ("post-cleanup", None):
                with self.subTest(stage=stage):
                    kwargs = dict(owner)
                    if stage is not None:
                        kwargs["validation_stage"] = stage
                    with self.assertRaisesRegex(static_policy.PolicyError, "image-info.json"):
                        static_policy.validate_write_safety(root, **kwargs)
            with self.assertRaisesRegex(static_policy.PolicyError, "unknown no-fallback validation stage"):
                static_policy.validate_write_safety(
                    root, **owner, validation_stage="unknown",
                )
            image_info.write_text("{}\n")
            image_info.chmod(0o644)
            checked = static_policy.validate_write_safety(
                root, **owner, validation_stage="post-cleanup",
            )
            self.assertIn("usr/share/ublue-os/image-info.json", checked)

    def test_write_safety_checks_session_and_pam_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.fixture(root)
            owner = {"owner_uid": os.geteuid(), "owner_gid": os.getegid()}
            checked = static_policy.validate_write_safety(root, **owner)
            self.assertIn("usr/share/wayland-sessions/tessel.desktop", checked)
            self.assertIn("usr/lib/pam.d/included", checked)
            for relative in (
                "usr/share/wayland-sessions/tessel.desktop",
                "etc/pam.d/bazzite-tessel-login",
                "usr/lib/pam.d/included",
            ):
                with self.subTest(relative=relative):
                    path = root / relative
                    path.chmod(0o666)
                    with self.assertRaises(static_policy.PolicyError):
                        static_policy.validate_write_safety(root, **owner)
                    path.chmod(0o644)


class PostCleanupTests(unittest.TestCase):
    def test_containerfile_runs_post_cleanup_before_bootc_lint(self):
        containerfile = (ROOT / "Containerfile").read_text()
        cleanup = containerfile.index("/ctx/cleanup.sh")
        post = containerfile.index("/ctx/bazzite-tessel/06-post-cleanup.sh", cleanup)
        lint = containerfile.index("bootc container lint", post)
        self.assertEqual([cleanup, post, lint], sorted([cleanup, post, lint]))
        script = (STAGE / "06-post-cleanup.sh").read_text()
        self.assertLess(script.index("GENERATED_METADATA=$(jq -er -s -f"), script.index("04-no-fallback-configure.sh"))
        self.assertIn("METADATA_TESSEL_COMMIT", script)
        self.assertIn("no-fallback-image-metadata.tsv", script)
        self.assertLess(script.index("04-no-fallback-configure.sh"), script.index("05-no-fallback-validate.sh"))
        self.assertLess(script.index("05-no-fallback-validate.sh"), script.index("/ctx/reset-mtimes.sh"))

    def test_validation_stages_have_distinct_evidence_paths(self):
        script = (STAGE / "05-no-fallback-validate.sh").read_text()
        self.assertIn(
            'static_policy.py / "${TESSEL_SESSION_MODE}" "${validation_stage}"',
            script,
        )
        self.assertIn("image_info_required=false", script)
        self.assertIn("image_info_required=true", script)
        self.assertIn("image_info_required=${image_info_required}", script)
        for name in (
            "no-fallback-post-finalize-rpm.txt",
            "no-fallback-post-cleanup-rpm.txt",
            "no-fallback-static-policy.json",
            "no-fallback-post-cleanup-static-policy.json",
            "no-fallback-validation-tessel-stage.txt",
            "no-fallback-validation-post-cleanup.txt",
        ):
            self.assertIn(name, script)
        post = (STAGE / "06-post-cleanup.sh").read_text()
        self.assertIn("no-fallback-validation-tessel-stage.txt", post)
        self.assertIn("no-fallback-validation-post-cleanup.txt", post)


if __name__ == "__main__":
    unittest.main()
