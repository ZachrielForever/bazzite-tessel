"""Shared variant-matrix fixture tests (variant selection, shared GTK4 fix,
workflow guards).

Covers, host-independently:
  * scripts/select-variant.py: valid variants, unknown variant, schema
    violations, --shell exports, --require-publishable gate behavior.
  * variants/*.json cross-consistency (pins, shared payloads, gaming policies).
  * The SHARED GTK4 background-effects fix: payload hashes match the shared
    installer library, the anti-drift protocol pin against
    core-graphics-override.patch, and the guarded idempotent fail-closed
    /etc/environment append (PYENVIRONMENT) functional matrix.
  * Both variant Containerfiles compose the fix from shared (no duplicates).
  * Workflow guards: PR verify-only, dispatch-gated builds, publish steps
    gated, pinned action SHAs, pinned TESSEL_REF.

Run on Linux: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
LIB = (ROOT / "scripts/lib/tessel-common.sh").read_text()
INSTALL_AMD = (ROOT / "scripts/install-tessel-amd.sh").read_text()
INSTALL_NVIDIA = (ROOT / "scripts/install-tessel-nvidia-open.sh").read_text()
CONTAINERFILE_AMD = (ROOT / "Containerfile.amd").read_text()
CONTAINERFILE_NVIDIA = (ROOT / "Containerfile.nvidia-open").read_text()
SELECT_VARIANT = ROOT / "scripts/select-variant.py"

TESSEL_PIN = "5d36a30686be00f3404bf004bde354a5a0107844"
NVIDIA_BASE_PIN = "ghcr.io/ublue-os/bazzite-dx-nvidia@sha256:809a5effbc0135066f0abf05d8d289b8f69577d9cb21e7bf1455fa6f083fa418"
GTK4_PROTOCOL = "ext_background_effect_manager_v1"
GTK4_DISABLE_LINE = "GDK_WAYLAND_DISABLE=" + GTK4_PROTOCOL

SHARED_ENV_CONF = "system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf"
SHARED_COLORS_CSS = "system_files/etc/skel/.config/gtk-4.0/colors.css"
SHARED_PAYLOADS = (SHARED_ENV_CONF, SHARED_COLORS_CSS)

WORKFLOWS = (
    ".github/workflows/build-shared-rpms.yml",
    ".github/workflows/build-amd.yml",
    ".github/workflows/build-nvidia-open.yml",
)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def embedded_python(marker, source):
    return source.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker, 1)[0]


def run_select_variant(args, variants_dir=None):
    env = dict(os.environ)
    if variants_dir is not None:
        env["TESSEL_VARIANTS_DIR"] = str(variants_dir)
    return subprocess.run(
        [sys.executable, str(SELECT_VARIANT), *args],
        capture_output=True,
        text=True,
        env=env,
    )


def write_fixture_variant(directory, name, **overrides):
    """Write a minimal valid variant JSON fixture, then apply overrides."""
    config = {
        "variant": name,
        "description": "fixture",
        "base_image": None,
        "base_image_status": "unknown-required-explicit-input",
        "base_desktop": "kde",
        "containerfile": "Containerfile.amd",
        "installer": "scripts/install-tessel-amd.sh",
        "build_wrapper": "scripts/build-rpms-amd.sh",
        "patch_manifest": "scripts/patches/amd",
        "workflow": ".github/workflows/build-amd.yml",
        "system_files_allowlist": [
            "system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode",
        ],
        "shared_payloads": list(SHARED_PAYLOADS),
        "tessel_ref": TESSEL_PIN,
        "gaming_policy": "included-required-fail-loud",
        "desktop_only": False,
        "hardwareValidated": False,
        "open_gates": [],
    }
    config.update(overrides)
    path = Path(directory) / f"{name}.json"
    path.write_text(json.dumps(config))
    return path


class SelectVariantTests(unittest.TestCase):
    """Variant selection and fail-closed validation."""

    def test_real_variants_validate(self):
        for name in ("amd", "nvidia-open"):
            with self.subTest(variant=name):
                result = run_select_variant([name])
                self.assertEqual(result.returncode, 0, result.stderr)
                summary = json.loads(result.stdout)
                self.assertEqual(summary["variant"], name)
                self.assertEqual(summary["tessel_ref"], TESSEL_PIN)

    def test_shell_exports_match_json(self):
        for name in ("amd", "nvidia-open"):
            with self.subTest(variant=name):
                result = run_select_variant([name, "--shell"])
                self.assertEqual(result.returncode, 0, result.stderr)
                exports = dict(
                    line.split("=", 1) for line in result.stdout.strip().splitlines()
                )
                config = json.loads((ROOT / "variants" / f"{name}.json").read_text())
                self.assertEqual(exports["VARIANT"], name)
                self.assertEqual(exports["VARIANT_CONTAINERFILE"], config["containerfile"])
                self.assertEqual(exports["VARIANT_INSTALLER"], config["installer"])
                self.assertEqual(exports["VARIANT_TESSEL_REF"], config["tessel_ref"])
                self.assertEqual(exports["VARIANT_GAMING_POLICY"], config["gaming_policy"])
                self.assertEqual(exports["VARIANT_BASE_IMAGE"], config["base_image"] or "")

    def test_unknown_variant_fails_closed(self):
        result = run_select_variant(["bogus"])
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown variant", result.stderr)

    def test_unsafe_variant_name_fails_closed(self):
        for name in ("../etc", "AMD", "amd;rm", ""):
            with self.subTest(name=name):
                result = run_select_variant([name])
                self.assertEqual(result.returncode, 2)

    def test_schema_violations_fail_closed(self):
        cases = {
            "missing-key": {"description": None},  # replaced below
            "bad-tessel-ref": {"tessel_ref": "main"},
            "short-tessel-ref": {"tessel_ref": "5d36a30"},
            "bad-base-image": {"base_image": "ghcr.io/ublue-os/bazzite-deck:stable",
                               "base_image_status": "pinned-verified"},
            "null-base-wrong-status": {"base_image_status": "pinned-verified"},
            "pinned-base-wrong-status": {"base_image": NVIDIA_BASE_PIN,
                                         "base_image_status": "unknown-required-explicit-input"},
            "bad-gaming-policy": {"gaming_policy": "maybe"},
            "add-policy-missing-add-list": {"gaming_policy": "included-add-gamemode-fail-loud-rest"},
            "bad-add-list-shape": {
                "gaming_policy": "included-add-gamemode-fail-loud-rest",
                "gaming_add_packages": {"gamemode": "x86_64"},
            },
            "bad-add-list-arch": {
                "gaming_policy": "included-add-gamemode-fail-loud-rest",
                "gaming_add_packages": {"gamemode": ["x86_64", "not an arch!"]},
            },
            "bad-add-repos-shape": {
                "gaming_policy": "included-add-gamemode-fail-loud-rest",
                "gaming_add_packages": {"gamemode": ["x86_64"]},
                "gaming_add_repos": "terra",
            },
            "bad-add-repos-repo-name": {
                "gaming_policy": "included-add-gamemode-fail-loud-rest",
                "gaming_add_packages": {"gamemode": ["x86_64"]},
                "gaming_add_repos": {"gamemode": "terra; rm -rf /"},
            },
            "add-repos-orphan-package": {
                "gaming_policy": "included-add-gamemode-fail-loud-rest",
                "gaming_add_packages": {"gamemode": ["x86_64"]},
                "gaming_add_repos": {"retired-pkg": "terra"},
            },
            "missing-wiring-file": {"installer": "scripts/does-not-exist.sh"},
            "missing-allowlist-path": {"system_files_allowlist": ["system_files/amd/nope"]},
            "unsafe-path": {"containerfile": "../Containerfile.amd"},
            "open-gates-not-list": {"open_gates": "none"},
        }
        for label, overrides in cases.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as temp:
                if label == "missing-key":
                    path = write_fixture_variant(temp, "fixture")
                    config = json.loads(path.read_text())
                    del config["installer"]
                    path.write_text(json.dumps(config))
                else:
                    write_fixture_variant(temp, "fixture", **overrides)
                result = run_select_variant(["fixture"], variants_dir=temp)
                self.assertEqual(result.returncode, 2, f"{label} must fail closed: {result.stdout}")

    def test_require_publishable_blocks_on_open_gates(self):
        # Both real variants have open gates today: publish must fail loudly.
        for name in ("amd", "nvidia-open"):
            with self.subTest(variant=name):
                result = run_select_variant([name, "--require-publishable"])
                self.assertEqual(result.returncode, 1)
                self.assertIn("open gate", result.stderr)
                config = json.loads((ROOT / "variants" / f"{name}.json").read_text())
                for gate in config["open_gates"]:
                    self.assertIn(gate[:40], result.stderr)

    def test_require_publishable_passes_with_no_open_gates(self):
        with tempfile.TemporaryDirectory() as temp:
            write_fixture_variant(temp, "fixture", open_gates=[])
            result = run_select_variant(["fixture", "--require-publishable"], variants_dir=temp)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_require_publishable_lists_each_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            write_fixture_variant(temp, "fixture", open_gates=["gate-one", "gate-two"])
            result = run_select_variant(["fixture", "--require-publishable"], variants_dir=temp)
            self.assertEqual(result.returncode, 1)
            self.assertIn("gate-one", result.stderr)
            self.assertIn("gate-two", result.stderr)


class VariantConfigConsistencyTests(unittest.TestCase):
    """The two variant configs must agree on shared pins and differ only in
    explicit, declared ways."""

    def _configs(self):
        return {
            name: json.loads((ROOT / "variants" / f"{name}.json").read_text())
            for name in ("amd", "nvidia-open")
        }

    def test_tessel_pin_identical_and_pinned(self):
        configs = self._configs()
        for name, config in configs.items():
            with self.subTest(variant=name):
                self.assertEqual(config["tessel_ref"], TESSEL_PIN)
                self.assertRegex(config["tessel_ref"], r"^[0-9a-f]{40}$")

    def test_shared_payloads_identical_across_variants(self):
        configs = self._configs()
        self.assertEqual(configs["amd"]["shared_payloads"], configs["nvidia-open"]["shared_payloads"])
        self.assertEqual(sorted(configs["amd"]["shared_payloads"]), sorted(SHARED_PAYLOADS))
        for rel in SHARED_PAYLOADS:
            self.assertTrue((ROOT / rel).is_file(), f"shared payload missing: {rel}")

    def test_gaming_policies_are_explicit_and_distinct(self):
        configs = self._configs()
        self.assertEqual(configs["amd"]["gaming_policy"], "included-add-gamemode-fail-loud-rest")
        self.assertEqual(
            configs["amd"]["gaming_add_packages"],
            {
                "gamemode": ["x86_64", "i686"],
                "steamos-manager": ["x86_64"],
            },
        )
        self.assertEqual(configs["amd"]["gaming_add_repos"], {"steamos-manager": "terra"})
        self.assertEqual(
            configs["nvidia-open"]["gaming_policy"],
            "suppressed-per-user-request-base-unchanged",
        )
        self.assertNotIn("gaming_add_packages", configs["nvidia-open"])
        self.assertNotIn("gaming_add_repos", configs["nvidia-open"])
        self.assertNotEqual(configs["amd"]["gaming_policy"], configs["nvidia-open"]["gaming_policy"])

    def test_base_image_config(self):
        configs = self._configs()
        # AMD digest is UNKNOWN: null + explicit-input status, never fabricated.
        self.assertIsNone(configs["amd"]["base_image"])
        self.assertEqual(configs["amd"]["base_image_status"], "unknown-required-explicit-input")
        # NVIDIA pin stays the approved digest.
        self.assertEqual(configs["nvidia-open"]["base_image"], NVIDIA_BASE_PIN)
        self.assertEqual(configs["nvidia-open"]["base_image_status"], "pinned-verified")

    def test_hardware_validated_false_and_open_gates_present(self):
        for name, config in self._configs().items():
            with self.subTest(variant=name):
                self.assertFalse(config["hardwareValidated"])
                self.assertTrue(config["open_gates"], f"{name} must declare open gates")
                self.assertTrue(any("base-image-digest" in g or "licensing" in g for g in config["open_gates"]))

    def test_allowlist_paths_exist_and_are_variant_scoped(self):
        for name, config in self._configs().items():
            for rel in config["system_files_allowlist"]:
                with self.subTest(variant=name, path=rel):
                    self.assertTrue((ROOT / rel).exists(), f"allowlist path missing: {rel}")
                    self.assertTrue(
                        rel.startswith(f"system_files/{name}/"),
                        f"{name} allowlist path outside its variant tree: {rel}",
                    )

    def test_no_gtk4_duplicates_in_variant_trees(self):
        """The GTK4 fix must exist ONLY in the shared tree — no variant copy."""
        for variant_tree in ("system_files/amd", "system_files/nvidia-open"):
            root = ROOT / variant_tree
            if root.is_dir():
                for path in root.rglob("*"):
                    if path.is_file():
                        rel = str(path.relative_to(ROOT))
                        with self.subTest(path=rel):
                            self.assertNotIn("environment.d", rel)
                            self.assertNotIn("gtk-4.0", rel)
                            self.assertNotIn("colors.css", rel)


class SharedGtk4FixTests(unittest.TestCase):
    """The proven GTK4 background-effects fix, now shared by both variants."""

    def test_env_conf_exact_content_and_hash(self):
        path = ROOT / SHARED_ENV_CONF
        self.assertTrue(path.is_file())
        text = path.read_text()
        directives = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(directives, [GTK4_DISABLE_LINE])
        # The hash embedded in the shared library must match the payload.
        self.assertIn(sha256(path), LIB)

    def test_colors_css_placeholder_and_hash(self):
        path = ROOT / SHARED_COLORS_CSS
        self.assertTrue(path.is_file())
        text = path.read_text()
        self.assertTrue(text.lstrip().startswith("/*"))
        self.assertTrue(text.rstrip().endswith("*/"))
        self.assertIn(sha256(path), LIB)

    def test_library_embeds_both_payload_hashes(self):
        match = re.search(r"<<'GTK4_HASHES'\n(.*?)\nGTK4_HASHES", LIB, re.S)
        self.assertIsNotNone(match, "GTK4_HASHES heredoc missing from shared lib")
        block = match.group(1)
        self.assertIn(sha256(ROOT / SHARED_ENV_CONF), block)
        self.assertIn(sha256(ROOT / SHARED_COLORS_CSS), block)
        self.assertIn("/etc/environment.d/90-tessel-gtk4-background-effects.conf", block)
        self.assertIn("/etc/skel/.config/gtk-4.0/colors.css", block)

    def test_protocol_matches_graphics_override(self):
        """Anti-drift: the shared env payload's protocol string must exactly
        match GTK_BACKGROUND_EFFECT_PROTOCOL in core-graphics-override.patch."""
        patch = (ROOT / "scripts/patches/background-effects/core-graphics-override.patch").read_text()
        match = re.search(r'GTK_BACKGROUND_EFFECT_PROTOCOL:\s*&str\s*=\s*"([^"]+)"', patch)
        self.assertIsNotNone(match, "GTK_BACKGROUND_EFFECT_PROTOCOL not found in patch")
        self.assertEqual(match.group(1), GTK4_PROTOCOL)
        env_text = (ROOT / SHARED_ENV_CONF).read_text()
        self.assertIn(GTK4_DISABLE_LINE, env_text)
        self.assertIn(GTK4_DISABLE_LINE, LIB)

    def test_both_installers_source_lib_and_call_fix(self):
        for name, installer in (("amd", INSTALL_AMD), ("nvidia-open", INSTALL_NVIDIA)):
            with self.subTest(variant=name):
                self.assertIn('common_lib="${TESSEL_COMMON_LIB:-/run/tessel-common.sh}"', installer)
                self.assertIn('. "$common_lib"', installer)
                self.assertIn("tessel_gtk4_background_effects_fix", installer)
                self.assertIn("Shared installer library missing", installer)

    def test_lib_defines_fix_function_and_pyenv(self):
        self.assertIn("tessel_gtk4_background_effects_fix() {", LIB)
        self.assertIn("<<'PYENVIRONMENT'", LIB)
        self.assertIn("Missing GTK4 fix payload", LIB)
        self.assertIn(
            "grep -qxF 'GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1' /etc/environment",
            LIB,
        )

    def test_no_inline_gtk4_duplicates_in_installers(self):
        """The variant installers must NOT carry their own copy of the fix."""
        for name, installer in (("amd", INSTALL_AMD), ("nvidia-open", INSTALL_NVIDIA)):
            with self.subTest(variant=name):
                self.assertNotIn("PYENVIRONMENT", installer)
                self.assertNotIn("GTK4_HASHES", installer)

    def test_both_containerfiles_copy_shared_payloads_and_mount_lib(self):
        for name, containerfile in (("amd", CONTAINERFILE_AMD), ("nvidia-open", CONTAINERFILE_NVIDIA)):
            with self.subTest(variant=name):
                for rel in SHARED_PAYLOADS:
                    dest = "/" + rel.removeprefix("system_files/")
                    self.assertIn(f"COPY {rel} {dest}", containerfile)
                self.assertIn(
                    "--mount=type=bind,source=scripts/lib/tessel-common.sh,target=/run/tessel-common.sh,ro",
                    containerfile,
                )
                self.assertIn("bootc container lint", containerfile)

    def test_nvidia_containerfile_has_no_variant_gtk4_copies(self):
        self.assertNotIn("system_files/nvidia-open/etc", CONTAINERFILE_NVIDIA)
        self.assertNotIn("COPY system_files/nvidia-open/ /", CONTAINERFILE_NVIDIA)
        self.assertNotIn("COPY system_files/ /", CONTAINERFILE_NVIDIA)

    def _run_pyenvironment(self, content):
        """Run the shared lib's PYENVIRONMENT transform against a fixture file."""
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "environment"
            if content is not None:
                path.write_text(content)
            result = subprocess.run(
                [sys.executable, "-c", embedded_python("PYENVIRONMENT", LIB), str(path)],
                capture_output=True,
                text=True,
            )
            after = path.read_text() if path.exists() else None
            return result.returncode, after, result.stderr

    def test_environment_append_creates_when_absent(self):
        rc, after, _ = self._run_pyenvironment(None)
        self.assertEqual(rc, 0)
        self.assertEqual(after, GTK4_DISABLE_LINE + "\n")

    def test_environment_append_preserves_unrelated_lines(self):
        original = "FOO=bar\nBAZ=qux\n"
        rc, after, _ = self._run_pyenvironment(original)
        self.assertEqual(rc, 0)
        self.assertEqual(after, original + GTK4_DISABLE_LINE + "\n")

    def test_environment_append_handles_missing_trailing_newline(self):
        rc, after, _ = self._run_pyenvironment("FOO=bar")
        self.assertEqual(rc, 0)
        self.assertEqual(after, "FOO=bar\n" + GTK4_DISABLE_LINE + "\n")

    def test_environment_append_idempotent_on_rerun(self):
        once = "FOO=bar\n" + GTK4_DISABLE_LINE + "\n"
        rc, after, _ = self._run_pyenvironment(once)
        self.assertEqual(rc, 0)
        self.assertEqual(after, once, "re-run must not duplicate or alter the line")

    def test_environment_append_fail_closed_on_conflicting_value(self):
        original = "GDK_WAYLAND_DISABLE=something_else\nFOO=bar\n"
        rc, after, err = self._run_pyenvironment(original)
        self.assertNotEqual(rc, 0)
        self.assertEqual(after, original, "conflicting file must not be clobbered")
        self.assertIn("Unexpected GDK_WAYLAND_DISABLE", err)

    def test_environment_append_empty_file(self):
        rc, after, _ = self._run_pyenvironment("")
        self.assertEqual(rc, 0)
        self.assertEqual(after, GTK4_DISABLE_LINE + "\n")


class WorkflowGuardTests(unittest.TestCase):
    """Structural guards over all three variant-matrix workflows."""

    def _workflow(self, rel):
        return yaml.safe_load((ROOT / rel).read_text())

    def _steps(self, wf):
        for job_name, job in (wf.get("jobs") or {}).items():
            for step in job.get("steps", []):
                yield job_name, step

    def test_pull_request_trigger_present(self):
        for rel in WORKFLOWS:
            with self.subTest(workflow=rel):
                wf = self._workflow(rel)
                on_block = wf.get(True) or wf.get("on")
                self.assertIn("pull_request", on_block)

    def test_build_jobs_gated_to_workflow_dispatch(self):
        """No RPM or image build may run on pull_request events."""
        gated = {
            ".github/workflows/build-shared-rpms.yml": ["rpms"],
            ".github/workflows/build-amd.yml": ["image"],
            ".github/workflows/build-nvidia-open.yml": ["image"],
        }
        for rel, jobs in gated.items():
            wf = self._workflow(rel)
            for job_name in jobs:
                with self.subTest(workflow=rel, job=job_name):
                    self.assertEqual(
                        wf["jobs"][job_name].get("if"),
                        "github.event_name == 'workflow_dispatch'",
                    )

    def test_publish_steps_gated_behind_publish_input(self):
        """Every push/sign/promote step must be gated on inputs.publish."""
        markers = ("podman push", "cosign sign", "skopeo copy", "skopeo login")
        for rel in WORKFLOWS:
            wf = self._workflow(rel)
            for job_name, step in self._steps(wf):
                run = step.get("run", "")
                if any(marker in run for marker in markers):
                    with self.subTest(workflow=rel, job=job_name, step=step.get("name")):
                        self.assertEqual(step.get("if"), "inputs.publish == 'yes'",
                                         f"ungated publish step in {rel}: {step.get('name')}")

    def test_publication_gate_step_present(self):
        for rel in (".github/workflows/build-amd.yml", ".github/workflows/build-nvidia-open.yml"):
            text = (ROOT / rel).read_text()
            with self.subTest(workflow=rel):
                self.assertIn("--require-publishable", text)
                self.assertIn("Publication gate", text)

    def test_all_actions_pinned_to_full_shas(self):
        for rel in WORKFLOWS:
            wf = self._workflow(rel)
            for job_name, step in self._steps(wf):
                uses = step.get("uses")
                if uses:
                    with self.subTest(workflow=rel, job=job_name, uses=uses):
                        self.assertRegex(uses, r"@[0-9a-f]{40}$",
                                         f"action not pinned to a full SHA in {rel}: {uses}")

    def test_tessel_ref_pinned_in_all_workflows(self):
        for rel in WORKFLOWS:
            with self.subTest(workflow=rel):
                wf = self._workflow(rel)
                self.assertEqual(wf.get("env", {}).get("TESSEL_REF"), TESSEL_PIN)
                text = (ROOT / rel).read_text()
                self.assertNotIn("inputs.tessel_ref", text)

    def test_no_push_trigger(self):
        """Nothing may publish from a push event: no workflow has a push trigger."""
        for rel in WORKFLOWS:
            with self.subTest(workflow=rel):
                wf = self._workflow(rel)
                on_block = wf.get(True) or wf.get("on")
                self.assertNotIn("push", on_block)

    def test_nvidia_base_pin_in_workflow(self):
        text = (ROOT / ".github/workflows/build-nvidia-open.yml").read_text()
        self.assertIn(NVIDIA_BASE_PIN, text)

    def test_amd_base_image_required_input(self):
        wf = self._workflow(".github/workflows/build-amd.yml")
        on_block = wf.get(True) or wf.get("on")
        inputs = on_block["workflow_dispatch"]["inputs"]
        self.assertIn("base_image", inputs)
        self.assertTrue(inputs["base_image"].get("required"))
        self.assertIn("rpm_run_id", inputs)
        self.assertTrue(inputs["rpm_run_id"].get("required"))
        self.assertIn("publish", inputs)
        # The AMD workflow must validate the digest-pinned format fail-loud.
        text = (ROOT / ".github/workflows/build-amd.yml").read_text()
        self.assertIn("sha256:[a-f0-9]{64}", text)

    def test_shared_rpms_workflow_builds_once_with_variant_input(self):
        wf = self._workflow(".github/workflows/build-shared-rpms.yml")
        on_block = wf.get(True) or wf.get("on")
        inputs = on_block["workflow_dispatch"]["inputs"]
        self.assertIn("variant", inputs)
        self.assertEqual(inputs["variant"]["options"], ["amd", "nvidia-open"])
        text = (ROOT / ".github/workflows/build-shared-rpms.yml").read_text()
        # The single shared build script is mounted for every variant build.
        self.assertIn("scripts/build-rpms.sh:/build-rpms-shared.sh:ro", text)
        self.assertIn("scripts/build-rpms-$VARIANT.sh:/build-rpms.sh:ro", text)

    def test_variant_workflows_consume_shared_artifact(self):
        for rel, artifact in (
            (".github/workflows/build-amd.yml", "tessel-amd-f45-rpms"),
            (".github/workflows/build-nvidia-open.yml", "tessel-nvidia-open-f45-rpms"),
        ):
            text = (ROOT / rel).read_text()
            with self.subTest(workflow=rel):
                self.assertIn(artifact, text)
                self.assertIn("build-shared-rpms.yml", text)
                self.assertIn("run-id:", text)
                # No RPM compile job may exist in the variant workflows.
                wf = self._workflow(rel)
                self.assertNotIn("rpms", wf.get("jobs", {}))


if __name__ == "__main__":
    unittest.main()
