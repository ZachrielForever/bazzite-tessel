"""Fixture tests for the two-variant scope classifier (scripts/check-scope.py).

Proves the variant-matrix scope rules (docs/VARIANTS.md):
  * an amd PR touching shared or nvidia-open paths     -> rc=1 (REJECTED)
  * a nvidia-open PR touching shared or amd paths      -> rc=1 (REJECTED)
  * a shared PR touching amd or nvidia-open paths      -> rc=1 (REJECTED)
  * unknown paths                                       -> rc=2 (REVIEW, fail-closed)
  * each workflow's pull_request paths filter stays in sync with the
    classifier allowlist for its scope (both directions).

Run on Linux: python3 -m unittest discover -s tests -v
"""

import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

import yaml

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
CLASSIFIER = ROOT / "scripts/check-scope.py"

spec = importlib.util.spec_from_file_location("check_scope", CLASSIFIER)
check_scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check_scope)

SCOPES = ("shared", "amd", "nvidia-open")
WORKFLOW_FOR_SCOPE = {
    "shared": ".github/workflows/build-shared-rpms.yml",
    "amd": ".github/workflows/build-amd.yml",
    "nvidia-open": ".github/workflows/build-nvidia-open.yml",
}

# Representative paths per scope (exact files + directory contents).
SCOPE_PATHS = {
    "shared": [
        "scripts/build-rpms.sh",
        "scripts/lib/tessel-common.sh",
        "scripts/check-scope.py",
        "scripts/select-variant.py",
        ".github/workflows/build-shared-rpms.yml",
        "tests/test_background_effect_patches.py",
        "tests/test_rebrand.py",
        "tests/test_variants.py",
        "tests/test_scope_classifier.py",
        "docs/VARIANTS.md",
        "docs/GUIDE.md",
        "README.md",
        ".containerignore",
        ".gitignore",
        "keys/bazzite-cosign.pub",
        "scripts/patches/background-effects/components.json",
        "scripts/patches/background-effects/core-graphics-override.patch",
        "scripts/patches/background-effects/rebrand-dock-mark.patch",
        "scripts/patches/background-effects/rebrand-layout-marks.patch",
        "scripts/patches/background-effects/validated-settings.sha256",
        "system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf",
        "system_files/etc/skel/.config/gtk-4.0/colors.css",
        "system_files/etc/tessel/default-wallpapers",
        "system_files/usr/share/ublue-os/just/60-custom.just",
        "system_files/usr/share/tessel/tessel-verify-pins.txt",
    ],
    "amd": [
        "Containerfile.amd",
        "scripts/install-tessel-amd.sh",
        "scripts/build-rpms-amd.sh",
        "variants/amd.json",
        ".github/workflows/build-amd.yml",
        "tests/test_amd.py",
        "docs/AMD.md",
        "system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode",
        "system_files/amd/usr/lib/systemd/user/bazzite-tessel-default-session.service",
        "scripts/patches/amd/components.json",
        "scripts/patches/amd/SHA256SUMS",
        "scripts/patches/amd/rebrand-dock-mark.patch",
    ],
    "nvidia-open": [
        "Containerfile.nvidia-open",
        "scripts/install-tessel-nvidia-open.sh",
        "scripts/build-rpms-nvidia-open.sh",
        "variants/nvidia-open.json",
        ".github/workflows/build-nvidia-open.yml",
        "tests/test_nvidia_open.py",
        "docs/NVIDIA-OPEN.md",
        "system_files/nvidia-open/usr/share/tessel/dock/icons/tessel-dock-app-menu.svg",
        "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf",
        "system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_prompt.fish",
        "scripts/patches/nvidia-open/components.json",
        "scripts/patches/nvidia-open/dock-system-icon-dir.patch",
        "scripts/patches/nvidia-open/rebrand-layout-marks.patch",
        "scripts/patches/nvidia-open/validated-dock.sha256",
        "repo_content/nvidia-open/logo.png",
        "repo_content/nvidia-open/README.md",
    ],
}


def run_classifier(scope, paths, use_stdin=False):
    if use_stdin:
        return subprocess.run(
            [sys.executable, str(CLASSIFIER), scope],
            input="\n".join(paths) + "\n",
            capture_output=True,
            text=True,
        )
    return subprocess.run(
        [sys.executable, str(CLASSIFIER), scope, *paths],
        capture_output=True,
        text=True,
    )


class ClassifierDirectionTests(unittest.TestCase):
    """Both rejection directions plus shared-only acceptance, per scope."""

    def test_each_scope_accepts_its_own_paths(self):
        for scope in SCOPES:
            with self.subTest(scope=scope):
                result = run_classifier(scope, SCOPE_PATHS[scope])
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("PASS", result.stdout)

    def test_each_scope_rejects_both_other_scopes(self):
        """Cross-scope edits are rejected in BOTH directions (rc=1)."""
        for scope in SCOPES:
            others = [s for s in SCOPES if s != scope]
            for other in others:
                with self.subTest(scope=scope, other=other):
                    result = run_classifier(scope, SCOPE_PATHS[other])
                    self.assertEqual(
                        result.returncode, 1,
                        f"{scope} PR touching {other} paths must be rc=1: {result.stdout}{result.stderr}",
                    )
                    self.assertIn("REJECTED", result.stderr)

    def test_mixed_own_and_foreign_paths_reject(self):
        for scope in SCOPES:
            other = next(s for s in SCOPES if s != scope)
            with self.subTest(scope=scope):
                mixed = [SCOPE_PATHS[scope][0], SCOPE_PATHS[other][0]]
                result = run_classifier(scope, mixed)
                self.assertEqual(result.returncode, 1)
                self.assertIn(SCOPE_PATHS[other][0], result.stderr)

    def test_unknown_paths_fail_closed_with_review(self):
        for scope in SCOPES:
            with self.subTest(scope=scope):
                result = run_classifier(scope, ["some/random/unknown/file.txt"])
                self.assertEqual(result.returncode, 2)
                self.assertIn("REVIEW", result.stderr)

    def test_lookalike_filenames_are_not_allowed(self):
        """Exact-set membership must not be bypassable by prefix lookalikes."""
        cases = [
            ("amd", "Containerfile.amd-evil"),
            ("amd", "variants/amd.json.bak"),
            ("nvidia-open", "Containerfile.nvidia-open-evil"),
            ("nvidia-open", "variants/nvidia-open.json.orig"),
            ("shared", "scripts/build-rpms.sh.evil"),
            ("shared", "scripts/check-scope.py.bak"),
        ]
        for scope, path in cases:
            with self.subTest(scope=scope, path=path):
                result = run_classifier(scope, [path])
                self.assertEqual(result.returncode, 2, f"{path} must be rc=2 (unknown-review)")

    def test_stdin_input(self):
        result = run_classifier("nvidia-open", ["Containerfile.nvidia-open", "docs/NVIDIA-OPEN.md"], use_stdin=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_usage_errors(self):
        for argv in ([], ["bogus-scope"], ["amd", "--unknown-flag-style-path"]):
            with self.subTest(argv=argv):
                result = subprocess.run(
                    [sys.executable, str(CLASSIFIER), *argv],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 2)

    def test_classify_function_matches_cli(self):
        """The importable classify() agrees with the CLI exit codes."""
        for scope in SCOPES:
            for path in SCOPE_PATHS[scope]:
                self.assertEqual(check_scope.classify(path, scope), "allow", f"{scope} {path}")
            for other in SCOPES:
                if other == scope:
                    continue
                for path in SCOPE_PATHS[other]:
                    self.assertEqual(check_scope.classify(path, scope), "reject", f"{scope} {path}")
        self.assertEqual(check_scope.classify("unknown/thing", "amd"), "review")


class WorkflowPathsSyncTests(unittest.TestCase):
    """Each workflow's pull_request paths filter must match its scope's
    classifier allowlist — in BOTH directions (no missing, no orphan entries)."""

    def _pr_paths(self, scope):
        workflow = ROOT / WORKFLOW_FOR_SCOPE[scope]
        self.assertTrue(workflow.is_file(), f"missing workflow: {workflow}")
        wf = yaml.safe_load(workflow.read_text())
        on_block = wf.get(True) or wf.get("on")
        self.assertIn("pull_request", on_block, f"{workflow} must trigger on pull_request")
        return on_block["pull_request"].get("paths", [])

    def test_every_allowed_exact_file_is_in_pr_paths(self):
        for scope in SCOPES:
            pr_paths = self._pr_paths(scope)
            for f in sorted(check_scope.EXACT_FILES[scope]):
                with self.subTest(scope=scope, file=f):
                    self.assertIn(f, pr_paths, f"classifier-allowed '{f}' missing from {WORKFLOW_FOR_SCOPE[scope]} PR paths")

    def test_every_allowed_dir_prefix_has_glob_in_pr_paths(self):
        for scope in SCOPES:
            pr_paths = self._pr_paths(scope)
            for prefix in check_scope.DIR_PREFIXES[scope]:
                with self.subTest(scope=scope, prefix=prefix):
                    self.assertIn(prefix + "**", pr_paths, f"classifier-allowed dir '{prefix}' missing glob in {WORKFLOW_FOR_SCOPE[scope]} PR paths")

    def test_no_orphan_pr_paths_entries(self):
        """Reverse direction: every PR paths entry must be classifier-allowed."""
        for scope in SCOPES:
            pr_paths = self._pr_paths(scope)
            for entry in pr_paths:
                with self.subTest(scope=scope, entry=entry):
                    if entry.endswith("/**"):
                        self.assertIn(entry[:-3] + "/", check_scope.DIR_PREFIXES[scope],
                                      f"orphan glob '{entry}' in {WORKFLOW_FOR_SCOPE[scope]}")
                    else:
                        self.assertIn(entry, check_scope.EXACT_FILES[scope],
                                      f"orphan exact path '{entry}' in {WORKFLOW_FOR_SCOPE[scope]}")

    def test_workflow_scope_guard_uses_matching_scope(self):
        """Each workflow's scope-guard step must invoke the classifier with
        its own scope (a copied workflow must not guard the wrong scope)."""
        for scope in SCOPES:
            text = (ROOT / WORKFLOW_FOR_SCOPE[scope]).read_text()
            with self.subTest(scope=scope):
                self.assertIn("scripts/check-scope.py", text)
                if scope == "shared":
                    self.assertIn("check-scope.py shared", text)
                else:
                    self.assertIn('check-scope.py "$VARIANT"', text)
                    self.assertIn(f'VARIANT: "{scope}"', text)

    def test_mixed_pr_triggers_workflow_and_is_rejected(self):
        """A mixed PR (own-scope + foreign path) triggers the workflow via the
        paths filter, and the classifier then rejects it — the paths filter
        cannot be used to bypass the guard."""
        for scope in SCOPES:
            other = next(s for s in SCOPES if s != scope)
            pr_paths = self._pr_paths(scope)

            def matches_filter(path):
                for pattern in pr_paths:
                    if pattern.endswith("/**"):
                        if path.startswith(pattern[:-3]):
                            return True
                    elif path == pattern:
                        return True
                return False

            own = SCOPE_PATHS[scope][0]
            foreign = SCOPE_PATHS[other][0]
            with self.subTest(scope=scope):
                self.assertTrue(matches_filter(own), "own path must trigger the workflow")
                triggered = matches_filter(own) or matches_filter(foreign)
                self.assertTrue(triggered)
                results = [check_scope.classify(p, scope) for p in (own, foreign)]
                self.assertIn("reject", results, "classifier must reject the foreign path")


if __name__ == "__main__":
    unittest.main()
