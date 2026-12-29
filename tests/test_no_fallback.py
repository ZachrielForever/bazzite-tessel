from __future__ import annotations

import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build as b  # noqa: E402

GUARD_PATH = ROOT / "build_files/bazzite-tessel/manifest_guard.py"
SPEC = importlib.util.spec_from_file_location("tessel_manifest_guard", GUARD_PATH)
assert SPEC is not None and SPEC.loader is not None
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
MANIFEST = ROOT / "build_files/bazzite-tessel/manifests/no-fallback-r4"


def snapshot_from_rows(rows):
    return "".join(
        f"{name} {epoch} {evr} {row['payload_sha256']} {row['header_sha256']}\n"
        for (name, epoch, evr), row in sorted(rows.items())
    )


def dnf_fixture(rows):
    output = ["Removing:\n"]
    for (name, epoch, evr), _row in sorted(rows.items()):
        version_release, architecture = evr.rsplit(".", 1)
        output.append(f" {name} {architecture} {epoch}:{version_release} <unknown> 1.0 MiB\n")
    output.extend(["\nTransaction Summary:\n", f" Removing:         {len(rows)} packages\n"])
    return "".join(output)


class ProofModeTests(unittest.TestCase):
    def test_no_fallback_is_an_explicit_mesa_only_opt_in(self):
        mesa = b.get_variant("bazzite-tessel-mesa")
        nvidia = b.get_variant("bazzite-tessel-nvidia-open")
        self.assertEqual(
            b.build_args(mesa, proof_mode="no-fallback-static")["TESSEL_PROOF_MODE"],
            "no-fallback-static",
        )
        self.assertEqual(b.build_args(mesa)["TESSEL_PROOF_MODE"], "bring-up")
        for variant in (nvidia,):
            with self.assertRaises(ValueError):
                b.build_args(variant, proof_mode="no-fallback-static")
        with self.assertRaises(ValueError):
            b.build_args(mesa, proof_mode="unknown")

    def test_resolved_no_fallback_round_trip_preserves_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            resolved = Path(temporary) / "resolved.json"
            output = io.StringIO()
            resolve_args = b.build_parser().parse_args([
                "resolve", "--image", "bazzite-tessel-mesa",
                "--proof-mode", "no-fallback-static", "--sha", "0" * 40,
                "--tag", "localhost/bazzite-tessel-mesa:no-fallback-test",
            ])
            with contextlib.redirect_stdout(output):
                self.assertEqual(b.cmd_resolve(resolve_args), 0)
            data = json.loads(output.getvalue())
            self.assertEqual(data["tessel_proof_mode"], "no-fallback-static")
            self.assertEqual(data["build_args"]["TESSEL_PROOF_MODE"], "no-fallback-static")
            resolved.write_text(output.getvalue())
            build_args = b.build_parser().parse_args([
                "--dry-run", "build", "--image", "bazzite-tessel-mesa",
                "--container-mgr", "podman", "--resolved-json", str(resolved),
                "--tessel-rpms", "/tmp/reviewed-rpms", "--tessel-commit", b.TESSEL_COMMIT_DEFAULT,
                "--tag", "localhost/bazzite-tessel-mesa:no-fallback-test",
            ])
            with mock.patch.object(b, "verify_firmware", return_value=b.FIRMWARE_COMMIT), \
                    mock.patch.object(b, "run") as run:
                self.assertEqual(b.cmd_build(build_args), 0)
            command = run.call_args.args[0]
            self.assertIn("--build-arg=TESSEL_PROOF_MODE=no-fallback-static", command)

    def test_resolved_mode_conflict_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            resolved = Path(temporary) / "resolved.json"
            output = io.StringIO()
            resolve_args = b.build_parser().parse_args([
                "resolve", "--image", "bazzite-tessel-mesa", "--sha", "0" * 40,
            ])
            with contextlib.redirect_stdout(output):
                b.cmd_resolve(resolve_args)
            resolved.write_text(output.getvalue())
            build_args = b.build_parser().parse_args([
                "--dry-run", "build", "--image", "bazzite-tessel-mesa",
                "--container-mgr", "podman", "--resolved-json", str(resolved),
                "--proof-mode", "no-fallback-static", "--tessel-rpms", "/tmp/reviewed-rpms",
                "--tessel-commit", b.TESSEL_COMMIT_DEFAULT,
            ])
            with self.assertRaises(ValueError):
                b.cmd_build(build_args)


class ManifestGuardTests(unittest.TestCase):
    def test_reviewed_manifest_counts_and_snapshot_round_trip(self):
        _metadata, keep, remove = guard.load_sets(MANIFEST)
        self.assertEqual((len(keep), len(remove)), (2410, 207))
        self.assertEqual(len(guard.removal_specs(remove)), 207)
        expected = {**keep, **remove}
        snapshot = snapshot_from_rows(expected)
        guard.compare_inventory(snapshot, expected, "fixture-pre")
        guard.compare_inventory(snapshot_from_rows(keep), keep, "fixture-post")
        lines = snapshot.splitlines()
        parts = lines[0].split(" ")
        parts[3] = ("0" if parts[3][0] != "0" else "1") + parts[3][1:]
        tampered = "\n".join([" ".join(parts), *lines[1:]]) + "\n"
        with self.assertRaises(guard.ManifestError):
            guard.compare_inventory(tampered, expected, "tampered")

    def test_dnf_stdout_and_stderr_are_both_required(self):
        _metadata, keep, remove = guard.load_sets(MANIFEST)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "dnf.log"
            stderr = root / "dnf.stderr"
            log.write_text(dnf_fixture(remove))
            stderr.write_text("After this operation, 939 MiB will be freed.\nOperation aborted by the user.\n")
            guard.verify_dnf(MANIFEST, log, stderr)
            with self.assertRaises(guard.ManifestError):
                guard.verify_dnf(MANIFEST, log)
            log.write_text(dnf_fixture(remove) + "Removing dependent packages:\n")
            # An actually extra dependent row is rejected as a transaction difference.
            extra = next(iter(keep.items()))
            (name, epoch, evr), _row = extra
            version_release, architecture = evr.rsplit(".", 1)
            with log.open("a") as stream:
                stream.write(f" {name} {architecture} {epoch}:{version_release} <unknown> 1.0 MiB\n")
            with self.assertRaises(guard.ManifestError):
                guard.verify_dnf(MANIFEST, log, stderr)

    def test_dnf_rejects_crossed_or_missing_streams(self):
        _metadata, _keep, remove = guard.load_sets(MANIFEST)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            log = root / "dnf.log"
            stderr = root / "dnf.stderr"
            abort = "Operation aborted by the user.\n"
            log.write_text(dnf_fixture(remove) + abort)
            stderr.write_text("")
            with self.assertRaises(guard.ManifestError):
                guard.verify_dnf(MANIFEST, log, stderr)
            log.write_text(dnf_fixture(remove))
            stderr.write_text(dnf_fixture(remove) + abort)
            with self.assertRaises(guard.ManifestError):
                guard.verify_dnf(MANIFEST, log, stderr)
            stderr.write_text(abort)
            guard.verify_dnf(MANIFEST, log, stderr)

    def test_purge_precedes_payload_and_session_configuration(self):
        text = (ROOT / "build_files/bazzite-tessel/build.sh").read_text()
        purge = text.index("02-purge-no-fallback.sh")
        payload = text.index("copy_payload \"$payload\"", purge)
        configure = text.index("04-no-fallback-configure.sh", purge)
        validate = text.index("05-no-fallback-validate.sh", purge)
        self.assertEqual([purge, payload, configure, validate], sorted([purge, payload, configure, validate]))


if __name__ == "__main__":
    unittest.main()
