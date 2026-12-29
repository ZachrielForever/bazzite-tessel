"""Host-independent fixtures for the Bazzite-style Tessel integration."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TESSEL_STAGE = ROOT / "build_files/bazzite-tessel"
BRIDGE_PATH = ROOT / "system_files/tessel/mesa/usr/libexec/bazzite-tessel-return-to-gamemode"
BRIDGE = BRIDGE_PATH.read_text()
COMMIT = "e490fd12ee56cc1178fe629facea10aee6d70ea4"
WC_COMMIT = "725ace956a41243144b7228f7753961a1f44fe75"
DOWNLOAD_PINS = json.loads((ROOT / "build_files/download-pins.json").read_text())


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rpm_guard = load_module("tessel_rpm_guard", TESSEL_STAGE / "rpm_guard.py")
session_config = load_module("tessel_session_config", TESSEL_STAGE / "session_config.py")
payload_guard = load_module("tessel_payload_guard", TESSEL_STAGE / "payload_guard.py")
steam_bootstrap = load_module("steam_bootstrap_tool", ROOT / "build_files/tools/steam_bootstrap.py")


class RpmGuardTests(unittest.TestCase):
    def test_identity_comparison_detects_add_remove_and_update(self):
        kernel = f"kernel 0 1-1.x86_64 {'a' * 64}"
        mesa_old = f"mesa 1 2-1.x86_64 {'b' * 64}"
        mesa_new = f"mesa 1 3-1.x86_64 {'c' * 64}"
        tessel = f"tessel-wc 0 1-1.x86_64 {'d' * 64}"
        before = f"{kernel}\n{mesa_old}\n"
        after = f"{kernel}\n{mesa_new}\n{tessel}\n"
        added, removed = rpm_guard.compare_identities(before, after)
        self.assertEqual(added, sorted([mesa_new, tessel]))
        self.assertEqual(removed, [mesa_old])
        self.assertEqual(rpm_guard.compare_identities(before, before), ([], []))

    def test_identity_comparison_preserves_multiplicity(self):
        package = f"pkg 0 1-1.x86_64 {'e' * 64}"
        added, removed = rpm_guard.compare_identities(f"{package}\n", f"{package}\n{package}\n")
        self.assertEqual(added, [package])
        self.assertEqual(removed, [])

    def test_identity_comparison_rejects_malformed_snapshots(self):
        valid = f"pkg 0 1-1.x86_64 {'e' * 64}\n"
        for before, after in (("malformed\n", "malformed\n"), (valid, "malformed\n")):
            with self.subTest(before=before, after=after), self.assertRaises(rpm_guard.GuardError):
                rpm_guard.compare_identities(before, after)

    def test_checksum_parser_rejects_unsafe_and_duplicate_paths(self):
        digest = "a" * 64
        self.assertEqual(rpm_guard.parse_checksums(f"{digest}  package.rpm\n"), {"package.rpm": digest})
        for text in (
            f"{digest}  ../package.rpm\n",
            f"{digest}  /package.rpm\n",
            f"{digest}  package.rpm\n{digest}  package.rpm\n",
            "not-a-checksum\n",
        ):
            with self.subTest(text=text), self.assertRaises(rpm_guard.GuardError):
                rpm_guard.parse_checksums(text)

    def make_artifact(self, root):
        identities = [
            f"tessel-meta 0 1.0-1.fc45.noarch {'a' * 64}",
            f"tessel-wc 0 1.0-1.bazzite1.fc45.x86_64 {'b' * 64}",
        ]
        files = {
            "tessel-meta.rpm": b"meta fixture",
            "tessel-wc.rpm": b"wc fixture",
            "rpm-manifest.txt": ("\n".join(sorted(identities)) + "\n").encode(),
            "tessel-commit.txt": (COMMIT + "\n").encode(),
            "tessel-patch-status.txt": (
                f"status=applied\nwc_commit={WC_COMMIT}\ntessel_commit={COMMIT}\n"
            ).encode(),
        }
        for name, content in files.items():
            (root / name).write_bytes(content)
        checksums = "".join(
            f"{hashlib.sha256(content).hexdigest()}  {name}\n"
            for name, content in sorted(files.items())
        )
        (root / "SHA256SUMS").write_text(checksums)
        return identities

    def test_artifact_verification_checks_hashes_manifest_and_recorded_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            identities = self.make_artifact(root)
            completed = subprocess.CompletedProcess(
                args=["rpm"], returncode=0,
                stdout="\n".join(reversed(identities)) + "\n", stderr="",
            )
            with mock.patch.object(rpm_guard.subprocess, "run", return_value=completed):
                report = rpm_guard.verify_artifact(root, COMMIT, "45")
            self.assertEqual(report["rpm_count"], 2)
            self.assertEqual(report["patch_status"], "applied")
            self.assertEqual(report["files_verified"], 5)

    def test_artifact_verification_rejects_tampering_and_unlisted_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_artifact(root)
            (root / "tessel-wc.rpm").write_bytes(b"tampered")
            with self.assertRaises(rpm_guard.GuardError):
                rpm_guard.verify_artifact(root, COMMIT, "45")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_artifact(root)
            (root / "unlisted.rpm").write_bytes(b"unlisted")
            with self.assertRaises(rpm_guard.GuardError):
                rpm_guard.verify_artifact(root, COMMIT, "45")

    def test_artifact_verification_rejects_wrong_commit_and_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_artifact(root)
            with self.assertRaises(rpm_guard.GuardError):
                rpm_guard.verify_artifact(root, "0" * 40, "45")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            identities = self.make_artifact(root)
            completed = subprocess.CompletedProcess(
                args=["rpm"], returncode=0, stdout=identities[0] + "\n", stderr="",
            )
            with mock.patch.object(rpm_guard.subprocess, "run", return_value=completed):
                with self.assertRaises(rpm_guard.GuardError):
                    rpm_guard.verify_artifact(root, COMMIT, "45")

    def test_commit_validation_rejects_mutable_refs(self):
        for value in ("main", "E490FD12EE56CC1178FE629FACEA10AEE6D70EA4", "abc123"):
            with self.subTest(value=value), self.assertRaises(rpm_guard.GuardError):
                rpm_guard.require_commit(value)

    def test_critical_additions_match_exact_names_and_reviewed_prefixes(self):
        def identity(name):
            return f"{name} 0 1-1.fc45.x86_64 {'c' * 64}"

        critical = (
            "kernel", "nvidia", "mesa", "gamescope", "steam", "pipewire",
            "gamemode", "terra-gamescope", "kmod-nvidia-open",
            "libnvidia-compute", "mesa-git", "terra-gamescope-libs",
        )
        allowed = ("tessel-meta", "plasma-workspace", "xdg-desktop-portal-tessel")
        matches = rpm_guard.critical_additions([identity(name) for name in (*critical, *allowed)])
        self.assertEqual(matches, [identity(name) for name in critical])

    def test_require_installed_checks_exact_payload_and_disttag(self):
        identity = f"tessel-wc 0 1.0-1.bazzite1.fc45.x86_64 {'d' * 64}"
        report = {"identities": [identity], "fedora_version": "45"}
        self.assertEqual(rpm_guard.missing_installed_identities(report, identity + "\n"), [])
        wrong_payload = identity.replace("d" * 64, "e" * 64)
        self.assertEqual(rpm_guard.missing_installed_identities(report, wrong_payload), [identity])
        wrong_disttag = identity.replace(".fc45", ".fc44")
        self.assertEqual(rpm_guard.missing_installed_identities(report, wrong_disttag), [identity])

    def test_snapshot_allows_gpg_pubkey_but_expected_artifact_identities_do_not(self):
        line = "gpg-pubkey 0 ab4670779555943799be7ed916bc8535a444a78a-67ba9c6e.(none) (none)"
        self.assertEqual(rpm_guard.parse_identities(line), [line])
        with self.assertRaises(rpm_guard.GuardError):
            rpm_guard.missing_installed_identities(
                {"identities": [line], "fedora_version": "45"}, line,
            )

    def test_artifact_verification_rejects_symlinks_and_special_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_artifact(root)
            (root / "linked.rpm").symlink_to("tessel-meta.rpm")
            with self.assertRaises(rpm_guard.GuardError):
                rpm_guard.verify_artifact(root, COMMIT, "45")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.make_artifact(root)
            os.mkfifo(root / "fifo")
            with self.assertRaises(rpm_guard.GuardError):
                rpm_guard.verify_artifact(root, COMMIT, "45")

    def test_artifact_verification_rejects_wrong_disttag(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            identities = self.make_artifact(root)
            wrong = identities[0].replace(".fc45", ".fc44")
            completed = subprocess.CompletedProcess(
                args=["rpm"], returncode=0, stdout=wrong + "\n" + identities[1] + "\n", stderr="",
            )
            with mock.patch.object(rpm_guard.subprocess, "run", return_value=completed):
                with self.assertRaises(rpm_guard.GuardError):
                    rpm_guard.verify_artifact(root, COMMIT, "45")


class SessionConfigTests(unittest.TestCase):
    def sample(self):
        return (
            '[session]\ndesktop = "plasma.desktop"\n'
            '[scx]\nscx_service = "scx_loader.service"\n'
            '[other]\ndesktop = "leave-this.desktop"\n'
        )

    def test_platform_transform_changes_only_session_desktop(self):
        before = tomllib.loads(self.sample())
        transformed = session_config.transform_platform(self.sample(), "plasma.desktop")
        after = tomllib.loads(transformed)
        self.assertEqual(after["session"]["desktop"], "tessel.desktop")
        self.assertEqual(after["scx"], before["scx"])
        self.assertEqual(after["other"], before["other"])
        self.assertIn('desktop = "leave-this.desktop"', transformed)

    def test_platform_transform_is_idempotent_for_tessel(self):
        once = session_config.transform_platform(self.sample(), "plasma.desktop")
        twice = session_config.transform_platform(once, "plasma.desktop")
        self.assertEqual(once, twice)

    def test_platform_transform_rejects_unexpected_or_invalid_input(self):
        with self.assertRaises(session_config.SessionConfigError):
            session_config.transform_platform(self.sample(), "another.desktop")
        with self.assertRaises(session_config.SessionConfigError):
            session_config.transform_platform("not valid = [toml", "plasma.desktop")
        with self.assertRaises(session_config.SessionConfigError):
            session_config.transform_platform("[scx]\nscx_service='x'\n", "plasma.desktop")


class RpmProducerGuardTests(unittest.TestCase):
    def test_out_is_canonicalized_and_checked_before_build(self):
        script = ROOT / "scripts/build-rpms.sh"
        text = script.read_text()
        self.assertIn('OUT="${OUT-/out}"', text)
        self.assertIn('OUT="$(realpath -m -- "$OUT")"', text)
        self.assertLess(text.index('OUT="$(realpath -m -- "$OUT")"'), text.index("cd /work/tessel"))
        self.assertIn('if ! first_entry="$(find "$OUT" -mindepth 1 -print -quit)"', text)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            result = subprocess.run(
                ["bash", str(script)], cwd=root, env={**os.environ, "OUT": ""},
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("OUT must name a dedicated artifact directory", result.stderr)

            occupied = root / "occupied"
            occupied.mkdir()
            (occupied / "existing.rpm").write_text("keep")
            result = subprocess.run(
                ["bash", str(script)], cwd=root, env={**os.environ, "OUT": "occupied"},
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("refusing to mix RPM artifacts", result.stderr)
            self.assertEqual((occupied / "existing.rpm").read_text(), "keep")

            linked = root / "linked"
            linked.symlink_to(occupied, target_is_directory=True)
            result = subprocess.run(
                ["bash", str(script)], cwd=root, env={**os.environ, "OUT": "linked"},
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("must not be a symlink", result.stderr)

            empty = root / "empty"
            empty.mkdir()
            binary = root / "bin"
            binary.mkdir()
            find = binary / "find"
            find.write_text("#!/usr/bin/bash\nexit 1\n")
            find.chmod(0o755)
            result = subprocess.run(
                ["bash", str(script)], cwd=root,
                env={**os.environ, "OUT": "empty", "PATH": f"{binary}:/usr/bin:/bin"},
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unable to inspect OUT", result.stderr)

    def test_vendor_cache_validates_commit_and_lock_before_hit(self):
        text = (ROOT / "scripts/build-rpms.sh").read_text()
        lock_check = 'lock_sha256=$(git show "$commit:Cargo.lock" | sha256sum'
        cache_hit = 'if [[ ! -s "$cached" ]]'
        self.assertIn('git cat-file -e "$commit^{commit}"', text)
        self.assertIn(lock_check, text)
        self.assertLess(text.index(lock_check), text.index(cache_hit))
        self.assertIn('[[ "${lock_sha256:0:12}" == "$lock" ]]', text)
        self.assertIn('"$url" "$commit" "$lock_sha256" | sha256sum', text)


class DownloadGuardTests(unittest.TestCase):
    def test_download_pins_are_immutable_and_complete(self):
        for name, pin in DOWNLOAD_PINS.items():
            with self.subTest(pin=name):
                if "url" in pin:
                    url = pin["url"]
                    self.assertTrue(url.startswith("https://"))
                    self.assertNotIn("releases/latest", url)
                    self.assertNotIn("refs/heads/", url)
                    self.assertNotRegex(url, r"/(?:main|master)/")
                    self.assertRegex(pin["sha256"], r"^[0-9a-f]{64}$")
                    if "raw.githubusercontent.com" in url:
                        self.assertRegex(url.split("/")[5], r"^[0-9a-f]{40}$")
        self.assertRegex(DOWNLOAD_PINS["jupiter-dock-updater"]["commit"], r"^[0-9a-f]{40}$")
        manifest = ROOT / DOWNLOAD_PINS["steam-bootstrap-manifest"]["path"]
        self.assertTrue(manifest.is_file())
        self.assertEqual(
            hashlib.sha256(manifest.read_bytes()).hexdigest(),
            DOWNLOAD_PINS["steam-bootstrap-manifest"]["sha256"],
        )

    def test_executed_downloads_use_named_pins_and_no_mutable_release_branches(self):
        scripts = [
            *ROOT.glob("build_files/bazzite/*.sh"),
            *ROOT.glob("build_files/bazzite-deck/*.sh"),
            *ROOT.glob("build_files/bazzite-nvidia/*.sh"),
            *ROOT.glob("build_files/bazzite-tessel/*.sh"),
        ]
        text = "\n".join(path.read_text() for path in scripts)
        for mutable in ("releases/latest", "refs/heads/main", "refs/heads/master", "/raw/main/", "/raw/master/"):
            self.assertNotIn(mutable, text)
        used = set()
        for path in scripts:
            for match in re.finditer(r"/ctx/tools/verified-download[\s\\]*([A-Za-z0-9._-]+)", path.read_text()):
                used.add(match.group(1))
        expected = {name for name, pin in DOWNLOAD_PINS.items() if "url" in pin} - {"gamemode-news"}
        self.assertEqual(used, expected)

    def test_verified_download_success_mismatch_and_non_https(self):
        tool = ROOT / "build_files/tools/verified-download"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "bin"
            binary.mkdir()
            log = root / "curl-args.txt"
            curl = binary / "curl"
            curl.write_text(
                "#!/usr/bin/bash\n"
                "set -euo pipefail\n"
                "printf '%s\\n' \"$@\" > \"$CURL_LOG\"\n"
                "output=''\n"
                "while (( $# )); do\n"
                "  if [[ \"$1\" == --output ]]; then output=$2; shift 2; else shift; fi\n"
                "done\n"
                "printf 'verified content' > \"$output\"\n"
            )
            curl.chmod(0o755)
            content = b"verified content"
            digest = hashlib.sha256(content).hexdigest()
            pins = root / "pins.json"
            destination = root / "output/asset.bin"
            environment = {
                **os.environ,
                "PATH": f"{binary}:/usr/bin:/bin",
                "CURL_LOG": str(log),
            }
            pins.write_text(json.dumps({"asset": {"url": "https://example.invalid/asset", "sha256": digest}}))
            result = subprocess.run(
                [tool, "asset", destination, pins], env=environment, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(destination.read_bytes(), content)
            arguments = log.read_text()
            self.assertIn("--proto\n=https\n", arguments)
            self.assertIn("--proto-redir\n=https\n", arguments)

            destination.unlink()
            pins.write_text(json.dumps({"asset": {"url": "https://example.invalid/asset", "sha256": "0" * 64}}))
            result = subprocess.run(
                [tool, "asset", destination, pins], env=environment, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())

            pins.write_text(json.dumps({"asset": {"url": "http://example.invalid/asset", "sha256": digest}}))
            result = subprocess.run(
                [tool, "asset", destination, pins], env=environment, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(destination.exists())


class SteamBootstrapTests(unittest.TestCase):
    def archive(self, members):
        output = io.BytesIO()
        with zipfile.ZipFile(output, "w") as archive:
            for name, content, mode in members:
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = mode << 16
                archive.writestr(info, content)
        return output.getvalue()

    def manifest(self, root, payload):
        digest = hashlib.sha256(payload).hexdigest()
        manifest = root / "client.manifest"
        manifest.write_text(
            '"steamrt64"\n{\n'
            '"version" "1"\n'
            '"package" {\n'
            '"file" "client.zip"\n'
            f'"size" "{len(payload)}"\n'
            f'"sha2" "{digest}"\n'
            '}\n}\n'
        )
        return manifest

    def extract(self, root, payload):
        manifest = self.manifest(root, payload)
        work = root / "work"
        work.mkdir()

        def fake_run(command, **kwargs):
            destination = Path(command[command.index("--output") + 1])
            destination.write_bytes(payload)
            return subprocess.CompletedProcess(command, 0)

        with mock.patch.object(steam_bootstrap.subprocess, "run", side_effect=fake_run):
            steam_bootstrap.bootstrap(str(manifest), str(work))
        return work

    def test_manifest_parser_is_structural_and_fail_closed(self):
        platform, version, packages = steam_bootstrap.parse_manifest(
            (ROOT / "steam_bootstrap/steam_client_steamdeck_stable_steamrt64.manifest").read_text()
        )
        self.assertEqual((platform, len(packages)), ("steamrt64", 27))
        self.assertGreater(version, 0)
        reordered = (
            '"steamrt64"\n{\n"version" "123"\n"package" {\n'
            f'"sha2" "{"a" * 64}"\n"extra" "allowed"\n'
            '"file" "client.zip"\n"size" "1"\n}\n}\n'
            '"kvsignatures"\n{\n"steamrt64" "signature"\n}\n'
        )
        self.assertEqual(
            steam_bootstrap.parse_manifest(reordered)[2],
            [("client.zip", 1, "a" * 64)],
        )
        incomplete = reordered.replace(f'"sha2" "{"a" * 64}"\n', "")
        duplicate = reordered.replace(
            '"kvsignatures"',
            '"duplicate" {\n"file" "client.zip"\n"size" "1"\n'
            f'"sha2" "{"a" * 64}"\n'
            '}\n"kvsignatures"',
        )
        for text in (incomplete, duplicate, reordered.replace('"version" "123"', "version 123")):
            with self.subTest(text=text[:60]), self.assertRaises(steam_bootstrap.BootstrapError):
                steam_bootstrap.parse_manifest(text)

    def test_zip_paths_links_and_pivots_are_validated(self):
        self.assertEqual(steam_bootstrap.normalize_member("folder/file"), "folder/file")
        self.assertEqual(steam_bootstrap.normalize_member("folder/"), "folder/")
        for name in ("../outside", "/absolute", "nested/../outside", "nested//file", "./file", "C:/outside", "..\\outside"):
            with self.subTest(name=name), self.assertRaises(steam_bootstrap.BootstrapError):
                steam_bootstrap.normalize_member(name)
        self.assertEqual(steam_bootstrap.safe_link_target("dir/link", "../target"), "../target")
        for target in ("/etc/passwd", "../../outside", ""):
            with self.subTest(target=target), self.assertRaises(steam_bootstrap.BootstrapError):
                steam_bootstrap.safe_link_target("dir/link", target)
        with self.assertRaisesRegex(steam_bootstrap.BootstrapError, "symlink pivot"):
            steam_bootstrap.validate_member_graph(
                {"link": "symlink", "link/file": "file"}, {"link": "actual"}
            )
        with self.assertRaisesRegex(steam_bootstrap.BootstrapError, "metadata path"):
            steam_bootstrap.validate_member_graph({"package": "symlink"}, {"package": "target"})
        steam_bootstrap.validate_member_graph(
            {"link": "symlink", "other/file": "file"}, {"link": "other/file"}
        )
        steam_bootstrap.validate_member_graph({"package": "dir", "package/manifest": "file"}, {})
        with self.assertRaisesRegex(steam_bootstrap.BootstrapError, "escapes"):
            steam_bootstrap.validate_member_graph(
                {"d/s": "symlink", "p": "symlink", "a": "dir"},
                {"d/s": "../a", "p": "d/s/../../outside"},
            )
        with self.assertRaisesRegex(steam_bootstrap.BootstrapError, "cycle"):
            steam_bootstrap.validate_member_graph(
                {"a": "symlink", "b": "symlink"}, {"a": "b", "b": "a"}
            )
        steam_bootstrap.validate_member_graph(
            {"d/s": "symlink", "p": "symlink", "a": "dir", "a/file": "file"},
            {"d/s": "../a", "p": "d/s/file"},
        )

    def test_extraction_rejects_traversal_and_symlink_pivot(self):
        regular = stat.S_IFREG | 0o644
        symlink = stat.S_IFLNK | 0o777
        payloads = {
            "traversal": self.archive([("../escaped", b"bad", regular)]),
            "pivot": self.archive([
                ("link", b"actual", symlink),
                ("link/escaped", b"bad", regular),
            ]),
        }
        with tempfile.TemporaryDirectory() as temp:
            for name, payload in payloads.items():
                with self.subTest(name=name):
                    root = Path(temp) / name
                    root.mkdir()
                    with self.assertRaises(steam_bootstrap.BootstrapError):
                        self.extract(root, payload)
                    self.assertFalse((root / "work" / "escaped").exists())
                    self.assertFalse((root / "work" / "root" / "escaped").exists())

    def test_extraction_preserves_a_safe_symlink_without_a_pivot(self):
        payload = self.archive([
            ("actual/file.txt", b"ok", stat.S_IFREG | 0o644),
            ("link", b"actual/file.txt", stat.S_IFLNK | 0o777),
        ])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            work = self.extract(root, payload)
            steam = work / "root" / "Steam"
            self.assertEqual((steam / "actual" / "file.txt").read_bytes(), b"ok")
            self.assertTrue((steam / "link").is_symlink())
            self.assertEqual(os.readlink(steam / "link"), "actual/file.txt")
            self.assertEqual((steam / "link").read_bytes(), b"ok")


class PayloadContractTests(unittest.TestCase):
    def test_payload_directories_match_their_allowlists(self):
        for name in ("mesa", "nvidia-open", "no-fallback/shared", "no-fallback/mesa", "no-fallback/nvidia-open"):
            with self.subTest(payload=name):
                source = ROOT / "system_files/tessel" / name
                manifest = TESSEL_STAGE / "manifests" / name / "payloads.txt"
                self.assertTrue(source.is_dir())
                files = payload_guard.verify_payload(source, manifest)
                self.assertEqual(files, payload_guard.read_manifest(manifest))

    def test_payload_guard_rejects_symlinks_special_files_and_unsafe_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "payload"
            source.mkdir()
            (source / "approved").write_text("content")
            manifest = root / "payloads.txt"
            manifest.write_text("approved\n")
            self.assertEqual(payload_guard.verify_payload(source, manifest), ["approved"])

            (source / "link").symlink_to("approved")
            with self.assertRaises(payload_guard.PayloadError):
                payload_guard.verify_payload(source, manifest)
            (source / "link").unlink()

            os.mkfifo(source / "fifo")
            with self.assertRaises(payload_guard.PayloadError):
                payload_guard.verify_payload(source, manifest)
            (source / "fifo").unlink()

            for unsafe in ("../outside", "/absolute", "nested/../outside", "nested//file"):
                with self.subTest(path=unsafe), self.assertRaises(payload_guard.PayloadError):
                    payload_guard.validate_relative(unsafe)

    def test_nvidia_payload_has_no_game_mode_integration(self):
        source = ROOT / "system_files/tessel/nvidia-open"
        text = "\n".join(path.read_text() for path in source.rglob("*") if path.is_file())
        for forbidden in ("steamosctl", "gamescope", "return-to-gamemode", "steamos-manager"):
            self.assertNotIn(forbidden, text)
        self.assertIn("bazzite-tessel-nvidia-open", text)
        self.assertIn("tessel.desktop", text)

    def test_autologin_units_have_valid_section_headers_and_ordering(self):
        units = (
            "system_files/deck/shared/usr/lib/systemd/system/bazzite-autologin.service",
            "system_files/tessel/nvidia-open/usr/lib/systemd/system/bazzite-tessel-autologin.service",
        )
        for relative in units:
            with self.subTest(unit=relative):
                text = (ROOT / relative).read_text()
                self.assertTrue(text.startswith("[Unit]\n"))
                self.assertEqual(text.count("[Unit]"), 1)
                unit_section = text.split("[Service]", 1)[0]
                self.assertIn("Before=display-manager.service", unit_section)
                self.assertIn("After=systemd-user-sessions.service accounts-daemon.service", unit_section)
                self.assertNotIn("ConditionPathExists=", unit_section)
                self.assertIn("[Service]\nType=oneshot\n", text)
                self.assertIn(
                    "ExecStartPre=/usr/bin/test -f /usr/share/wayland-sessions/tessel.desktop",
                    text.split("[Service]", 1)[1],
                )
                self.assertIn("[Install]\nRequiredBy=display-manager.service\n", text)
                self.assertNotIn("WantedBy=", text)

    def test_retired_session_resetting_service_is_absent(self):
        self.assertFalse((ROOT / "system_files/usr/lib/systemd/user/bazzite-tessel-default-session.service").exists())
        self.assertEqual(list((ROOT / "system_files").rglob("bazzite-tessel-default-session.service")), [])

    def test_bridge_pid_regex_accepts_valid_single_digit_pids(self):
        match = re.search(r'\[\[ "\$pid" =~ (\^[^\s]+)\s+\]\]', BRIDGE)
        self.assertIsNotNone(match)
        expression = match.group(1)
        for pid, valid in (("7", True), ("10", True), ("0", False), ("01", False), ("abc", False)):
            with self.subTest(pid=pid):
                result = subprocess.run(
                    ["bash", "-c", f'pid="$1"; [[ "$pid" =~ {expression} ]]', "_", pid],
                    check=False,
                )
                self.assertEqual(result.returncode == 0, valid)

    def test_runtime_metadata_and_first_boot_guards(self):
        image_info = (ROOT / "build_files/image-info.sh").read_text()
        for field in (
            "build-deck", "build-nvidia", "build-tessel", "tessel-session-mode",
            "tessel-proof-mode", "tessel-commit", "desktop-session", "desktop-environment",
            "image-vendor", "version", "version-pretty", "image-ref", "image-tag",
        ):
            self.assertIn(f'"{field}"', image_info)
        self.assertIn(': "${IMAGE_REF:?', image_info)
        self.assertIn(': "${IMAGE_TAG:?', image_info)
        self.assertIn('"image-ref": "${IMAGE_REF}"', image_info)
        self.assertIn('"image-tag": "${IMAGE_TAG}"', image_info)
        self.assertNotIn("ostree-image-signed", image_info)

        autologin = (ROOT / "system_files/deck/shared/usr/libexec/bazzite-autologin").read_text()
        self.assertNotIn("plasma.desktop", autologin)
        self.assertNotIn("gnome.desktop", autologin)
        self.assertIn("gamescope-session-ogui-steam.desktop", autologin)
        self.assertIn("bazzite-tessel-mesa", autologin)

        user_setup = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-user-setup").read_text()
        self.assertIn("set -Eeuo pipefail", user_setup)
        self.assertIn("USER_SETUP_VER=60", user_setup)
        self.assertIn("steamosctl get-default-desktop-session", user_setup)
        self.assertIn("steamosctl set-default-desktop-session tessel.desktop", user_setup)
        self.assertIn('case "$current_session" in', user_setup)
        self.assertNotIn("DEFAULT_DESKTOP_SESSION", user_setup)
        self.assertNotIn('IMAGE_NAME =~ "deck"', user_setup)
        self.assertIn("DESKTOP_ENVIRONMENT", user_setup)
        self.assertIn("write_state \"$USER_SETUP_VER_FILE\"", user_setup)

        hardware = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-hardware-setup").read_text()
        self.assertIn("set -Eeuo pipefail", hardware)
        self.assertIn("HWS_VER=95", hardware)
        self.assertNotIn('IMAGE_NAME =~ "deck"', hardware)
        self.assertIn("BUILD_DECK", hardware)
        self.assertIn('HWS_VER_RAN=$(cat "$HWS_VER_FILE" 2>/dev/null || true)', hardware)
        self.assertIn("write_state \"$HWS_VER_FILE\"", hardware)
        nvidia = (ROOT / "build_files/bazzite-nvidia/01-remove-nvidia-conflicts.sh").read_text()
        self.assertIn('[[ "${BUILD_DECK}" != "TRUE" ]]', nvidia)
        self.assertNotIn('grep -q "deck"', nvidia)


class RuntimeSetupTests(unittest.TestCase):
    def test_variant_state_optional_dmi_and_retry_guards(self):
        user = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-user-setup").read_text()
        hardware = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-hardware-setup").read_text()
        privileged = (ROOT / "system_files/desktop/shared/usr/libexec/bazzite-privileged-user-setup").read_text()
        optional_dmi = 'VEN_ID="$(cat /sys/devices/virtual/dmi/id/chassis_vendor 2>/dev/null || true)"'
        self.assertIn(optional_dmi, user)
        self.assertIn(optional_dmi, hardware)
        self.assertIn('$IMAGE_NAME = "$USER_SETUP_IMAGE_VER_RAN"', user)
        self.assertNotIn('$BASE_IMAGE_NAME = "$USER_SETUP_IMAGE_VER_RAN"', user)
        self.assertIn('write_state "$USER_SETUP_IMAGE_VER_FILE" "$IMAGE_NAME"', user)
        self.assertLess(
            user.index('mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/applications"'),
            user.index("cp /usr/share/applications/opengamepadui.desktop"),
        )
        self.assertGreater(
            user.index('touch "$BAZZITE_CONFIG_DIR/fcitx5-fix"'),
            user.index("cp -r ~/.local/share/fcitx5"),
        )
        self.assertIn("Cannot read the fcitx5 migration source", user)
        self.assertIn("set -Eeuo pipefail", privileged)

        validate = (ROOT / "build_files/bazzite-tessel/03-validate.sh").read_text()
        self.assertIn("inventory_dir portals /usr/share/xdg-desktop-portal/portals", validate)
        self.assertIn("inventory_dir portal-config /usr/share/xdg-desktop-portal", validate)
        self.assertNotIn("inventory_dir portals /usr/share/portals", validate)
        goss = (ROOT / "tests/dgoss/tests.d/00-smoke/goss.yaml").read_text()
        self.assertIn(DOWNLOAD_PINS["gamemode-news"]["url"], goss)
        self.assertNotIn("refs/heads/", goss)

    def test_privileged_setup_propagates_failure(self):
        script = ROOT / "system_files/desktop/shared/usr/libexec/bazzite-privileged-user-setup"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            binary = root / "bin"
            binary.mkdir()
            log = root / "calls"
            commands = {
                "timedatectl": '#!/usr/bin/bash\nprintf "timedatectl\\n" >> "$CALL_LOG"\nexit "${TIMEDATECTL_RC:-0}"\n',
                "systemd-escape": '#!/usr/bin/bash\nprintf "systemd-escape\\n" >> "$CALL_LOG"\nif [[ "${SYSTEMD_ESCAPE_RC:-0}" -ne 0 ]]; then exit "$SYSTEMD_ESCAPE_RC"; fi\nprintf "%s\\n" "$1"\n',
                "tailscale": '#!/usr/bin/bash\nprintf "tailscale\\n" >> "$CALL_LOG"\n',
            }
            for name, content in commands.items():
                path = binary / name
                path.write_text(content)
                path.chmod(0o755)
            environment = {
                **os.environ,
                "PATH": f"{binary}:/usr/bin:/bin",
                "CALL_LOG": str(log),
                "TIMEDATECTL_RC": "1",
            }
            result = subprocess.run([script, "testuser"], env=environment, capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(log.read_text(), "timedatectl\n")

            log.write_text("")
            environment["TIMEDATECTL_RC"] = "0"
            environment["SYSTEMD_ESCAPE_RC"] = "1"
            result = subprocess.run([script, "testuser"], env=environment, capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(log.read_text(), "timedatectl\nsystemd-escape\n")

            log.write_text("")
            environment["SYSTEMD_ESCAPE_RC"] = "0"
            result = subprocess.run([script, "testuser"], env=environment, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(log.read_text(), "timedatectl\nsystemd-escape\ntailscale\n")


class AutologinTests(unittest.TestCase):
    def metadata(self, image_name: str) -> dict:
        nvidia = image_name == "bazzite-tessel-nvidia-open"
        return {
            "image-name": image_name,
            "base-image-name": "kinoite",
            "image-branch": "local",
            "build-deck": "FALSE" if nvidia else "TRUE",
            "build-nvidia": "TRUE" if nvidia else "FALSE",
            "build-tessel": "TRUE",
            "tessel-session-mode": "desktop" if nvidia else "deck",
            "tessel-proof-mode": "bring-up",
            "desktop-environment": "tessel",
            "desktop-session": "tessel.desktop",
            "fedora-version": "45",
            "image-ref": f"containers-storage:localhost/{image_name}:local-proof",
            "image-tag": "local-proof",
            "tessel-commit": COMMIT,
            "image-vendor": "ZachrielForever",
            "version": "45.local",
            "version-pretty": "Local proof (local)",
        }

    def executable(self, root: Path, script: Path) -> Path:
        executable = root / "autologin-under-test"
        filter_path = ROOT / "system_files/desktop/shared/usr/share/ublue-os/tessel/image-metadata.jq"
        executable.write_text(script.read_text().replace(
            "/usr/share/ublue-os/tessel/image-metadata.jq", str(filter_path),
        ))
        executable.chmod(0o755)
        return executable

    def environment(self, root, metadata):
        sessions = root / "sessions"
        sessions.mkdir()
        (sessions / "tessel.desktop").write_text("[Desktop Entry]\n")
        (sessions / "gamescope-session-ogui-steam.desktop").write_text("[Desktop Entry]\n")
        conf = root / "conf"
        conf.mkdir()
        image_info = root / "image-info.json"
        image_info.write_text(json.dumps(metadata))
        binary = root / "bin"
        binary.mkdir()
        id_tool = binary / "id"
        id_tool.write_text(
            "#!/usr/bin/bash\n"
            "if [[ \"${1:-}\" == -nu && \"${2:-}\" == 1000 ]]; then\n"
            "  printf 'testuser\\n'\n"
            "else\n"
            "  exec /usr/bin/id \"$@\"\n"
            "fi\n"
        )
        id_tool.chmod(0o755)
        environment = {
            **os.environ,
            "IMAGE_INFO": str(image_info),
            "SDDM_CONF_DIR": str(conf),
            "SDDM_MAIN_CONF": str(root / "sddm.conf"),
            "SESSION_DIR": str(sessions),
            "DESKTOP_AUTOLOGIN": str(root / "desktop-autologin"),
            "PATH": f"{binary}:{os.environ['PATH']}",
        }
        return environment, conf

    def test_mesa_rebuilds_configuration_and_preserves_only_approved_choice(self):
        script = ROOT / "system_files/deck/shared/usr/libexec/bazzite-autologin"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            environment, conf = self.environment(root, self.metadata("bazzite-tessel-mesa"))
            script = self.executable(root, script)
            (conf / "zzt-steamos-temp-login.conf").write_text("stale")
            (conf / "zz-tessel-autologin.conf").write_text("opposite variant")
            holo = conf / "zz-holo-autologin.conf"
            holo.write_text(
                "[Autologin]\nUser=root\nSession=plasma.desktop\n"
                "Session=gamescope-session-ogui-steam.desktop\n"
            )
            result = subprocess.run([script], env=environment, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((conf / "zzt-steamos-temp-login.conf").exists())
            self.assertFalse((conf / "zz-tessel-autologin.conf").exists())
            self.assertEqual((conf / "zz-bazzite-autologin.conf").read_text(), "[Autologin]\nUser=testuser\n")
            self.assertEqual(
                holo.read_text(),
                "[Autologin]\nSession=gamescope-session-ogui-steam.desktop\n",
            )

            holo.write_text("[Autologin]\nUser=root\nSession=tessel.desktop\n")
            result = subprocess.run([script], env=environment, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(holo.read_text(), "[Autologin]\nSession=tessel.desktop\n")

    def test_nvidia_removes_mesa_and_temporary_fragments(self):
        script = ROOT / "system_files/tessel/nvidia-open/usr/libexec/bazzite-tessel-autologin"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            environment, conf = self.environment(root, self.metadata("bazzite-tessel-nvidia-open"))
            script = self.executable(root, script)
            for name in ("zz-bazzite-autologin.conf", "zz-holo-autologin.conf", "zzt-steamos-temp-login.conf"):
                (conf / name).write_text("stale")
            result = subprocess.run([script], env=environment, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("zz-bazzite-autologin.conf", "zz-holo-autologin.conf", "zzt-steamos-temp-login.conf"):
                self.assertFalse((conf / name).exists())
            self.assertEqual(
                (conf / "zz-tessel-autologin.conf").read_text(),
                "[Autologin]\nUser=testuser\nSession=tessel.desktop\n",
            )


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux /proc and prctl")
class GameModeBridgeTests(unittest.TestCase):
    def test_native_first_sequencing_and_process_ownership(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            native, native_exit = root / "native", root / "native-exit"
            runner, helper, log = root / "systemd-run", root / "helper", root / "log"
            for path, body in (
                (native, '#!/bin/bash\necho native >> "$TEST_LOG"\nexit "${NATIVE_STATUS:-0}"\n'),
                (native_exit, '#!/bin/bash\necho "exit:$TESSEL_WC_PID:$*" >> "$TEST_LOG"\n'),
                (runner, '#!/bin/bash\necho "run:$*" >> "$TEST_LOG"\n'),
            ):
                path.write_text(body)
                path.chmod(0o755)
            helper.write_text(
                BRIDGE.replace("/usr/bin/return-to-gamemode", str(native)).replace(
                    "/usr/bin/tessel-wc --exit", str(native_exit) + " --exit"
                )
            )
            helper.chmod(0o755)
            process = subprocess.Popen([
                sys.executable, "-c",
                'import ctypes,time; ctypes.CDLL(None).prctl(15,b"tessel-wc",0,0,0); time.sleep(30)',
            ])
            try:
                for _ in range(40):
                    if Path(f"/proc/{process.pid}/comm").read_text().strip() == "tessel-wc":
                        break
                    time.sleep(0.05)
                else:
                    self.fail("Could not establish disposable Tessel process fixture")
                env = {
                    **os.environ,
                    "TESSEL_WC_PID": str(process.pid),
                    "WAYLAND_DISPLAY": "wayland-test",
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/tmp/tessel-test-bus",
                    "TEST_LOG": str(log),
                    "PATH": str(root) + ":" + os.environ["PATH"],
                    "NATIVE_STATUS": "0",
                }
                subprocess.run([str(helper)], env=env, check=True)
                self.assertIn("run:--user --collect --no-block", log.read_text())
                self.assertIn("--setenv=WAYLAND_DISPLAY=wayland-test", log.read_text())
                self.assertIn("--setenv=DBUS_SESSION_BUS_ADDRESS=unix:path=/tmp/tessel-test-bus", log.read_text())
                log.write_text("")
                subprocess.run([str(helper), "--switch"], env=env, check=True)
                self.assertEqual(log.read_text().splitlines(), ["native", f"exit:{process.pid}:--exit"])
                log.write_text("")
                failure = subprocess.run(
                    [str(helper), "--switch"], env={**env, "NATIVE_STATUS": "1"}, check=False,
                )
                self.assertNotEqual(failure.returncode, 0)
                self.assertEqual(log.read_text().splitlines(), ["native"])
                log.write_text("")
                wrong_pid = subprocess.run(
                    [str(helper), "--switch"],
                    env={**env, "TESSEL_WC_PID": str(os.getpid())}, check=False,
                )
                self.assertNotEqual(wrong_pid.returncode, 0)
                self.assertEqual(log.read_text(), "")
            finally:
                process.terminate()
                process.wait()


if __name__ == "__main__":
    unittest.main()
