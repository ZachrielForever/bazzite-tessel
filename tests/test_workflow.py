"""Host-independent regression guards for the Phase 0 workflow and docs."""

from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / ".github/workflows"
WORKFLOW_PATHS = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))
WORKFLOWS = {path: path.read_text() for path in WORKFLOW_PATHS}
WORKFLOW = WORKFLOWS[WORKFLOW_DIR / "build.yml"]
ALL_WORKFLOWS = "\n".join(WORKFLOWS.values())


def job_block(name):
    match = re.search(
        rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n|\Z)",
        WORKFLOW,
    )
    if match is None:
        raise AssertionError(f"Missing workflow job: {name}")
    return match.group(1)


def permission_lines(name):
    match = re.search(
        r"(?ms)^    permissions:\n(.*?)(?=^    [A-Za-z0-9_-]+:|\Z)",
        job_block(name),
    )
    if match is None:
        raise AssertionError(f"Missing job permissions: {name}")
    return [line.strip() for line in match.group(1).splitlines() if line.strip()]


class WorkflowGuardTests(unittest.TestCase):
    def test_main_prs_run_verify_without_a_path_filter(self):
        match = re.search(
            r"(?ms)^  pull_request:\n(.*?)(?=^  [A-Za-z0-9_-]+:\n)",
            WORKFLOW,
        )
        self.assertIsNotNone(match)
        self.assertIn("branches: [main]", match.group(1))
        self.assertNotIn("paths:", match.group(1))
        self.assertIn("  verify:\n", WORKFLOW)
        self.assertIn("python3 -m unittest discover -s tests -v", WORKFLOW)
        self.assertIn("      - 'tests/**'", WORKFLOW)
        self.assertIn("      - '.containerignore'", WORKFLOW)

    def test_full_builds_skip_prs_and_keep_desktop_base_checks_independent(self):
        for name in ("rpms", "image"):
            with self.subTest(job=name):
                self.assertIn(
                    "if: github.event_name != 'pull_request'",
                    job_block(name),
                )
        self.assertIn("needs: verify", job_block("rpms"))
        self.assertIn("needs: [verify, rpms]", job_block("image"))
        self.assertNotRegex(WORKFLOW, r"(?m)^  base:\n")
        self.assertIn("Resolve and verify this desktop's Bazzite base", WORKFLOW)
        self.assertNotIn("bazzite-base-${{ matrix.desktop }}", WORKFLOW)

    def test_concurrency_is_isolated_by_event_and_ref(self):
        self.assertIn(
            "group: bazzite-tessel-${{ github.event_name }}-${{ github.ref || github.run_id }}",
            WORKFLOW,
        )
        self.assertIn(
            "cancel-in-progress: ${{ github.event_name == 'pull_request' || github.event_name == 'push' }}",
            WORKFLOW,
        )

    def test_job_permissions_are_explicit_and_read_only(self):
        self.assertEqual(permission_lines("verify"), ["contents: read"])
        self.assertEqual(permission_lines("image"), ["contents: read"])
        self.assertEqual(
            permission_lines("rpms"),
            ["contents: read", "actions: read"],
        )

    def test_publication_capabilities_and_steps_are_absent_everywhere(self):
        patterns = {
            "packages write": r"(?m)^\s*packages:\s*write\s*$",
            "id-token write": r"(?m)^\s*id-token:\s*write\s*$",
            "write-all": r"(?m)^\s*permissions:\s*write-all\s*$",
            "container push": r"\b(?:docker|podman|buildah)(?:\s+[a-z][a-z-]*)*\s+push\b",
            "push flag": r"(?<!\w)--push(?!\w)",
            "registry copy": r"\bskopeo\s+copy\b",
            "registry login": r"\b(?:docker|podman|skopeo)\s+login\b",
            "image signing": r"\bcosign\s+sign\b",
            "publication metadata": r"GHCR_TOKEN|PUBLISHED_IMAGE|PUBLISHED_DIGEST",
        }
        for label, pattern in patterns.items():
            with self.subTest(pattern=label):
                self.assertIsNone(re.search(pattern, ALL_WORKFLOWS))

    def test_remote_actions_are_pinned_to_full_commit_shas(self):
        uses_lines = [
            line.strip()
            for line in ALL_WORKFLOWS.splitlines()
            if re.match(r"^\s*(?:-\s*)?uses:", line)
        ]
        self.assertTrue(uses_lines)
        for line in uses_lines:
            with self.subTest(line=line):
                target = line.split("uses:", 1)[1].split("#", 1)[0].strip()
                if target.startswith("./"):
                    continue
                action, separator, ref = target.rpartition("@")
                self.assertTrue(separator, f"Unpinned action: {action}")
                self.assertRegex(ref, r"^[0-9a-f]{40}$")

    def test_local_proof_is_explicitly_not_published(self):
        self.assertIn("localhost/bazzite-tessel:local-proof", WORKFLOW)
        self.assertIn(
            "Publication: disabled; image was not pushed, signed, or promoted",
            WORKFLOW,
        )


class DocumentationGuardTests(unittest.TestCase):
    def test_current_docs_describe_this_fork_and_local_proof_status(self):
        readme = (ROOT / "README.md").read_text()
        guide = (ROOT / "docs/GUIDE.md").read_text()
        self.assertIn("https://github.com/ZachrielForever/bazzite-tessel", readme)
        self.assertIn("does not push, sign, or promote OCI images", readme)
        self.assertIn("no KDE/GNOME fallback", readme)
        self.assertIn("2026-12-29", readme)
        self.assertIn("Every pull request targeting `main`", readme)
        self.assertIn("matching build paths", readme)
        for name, text in (("README.md", readme), ("docs/GUIDE.md", guide)):
            with self.subTest(document=name):
                self.assertNotIn("andy10115", text)
                self.assertNotIn("ghcr.io/andy10115", text)

    def test_old_build_notes_are_labelled_as_history(self):
        notes = (ROOT / "docs/BUILD-NOTES.md").read_text()
        self.assertTrue(notes.startswith("# Historical build bring-up notes\n"))
        self.assertIn("not current", notes)
        self.assertIn("does not publish images", notes)
        self.assertNotIn("../README.md#rebase-safely", notes)

    def test_hardware_testing_has_a_prepublication_local_path(self):
        guide = (ROOT / "docs/GUIDE.md").read_text()
        testing = (ROOT / "docs/TESTING.md").read_text()
        self.assertIn("local development image", guide)
        self.assertIn("local development image", testing)

    def test_final_target_excludes_kde_and_gnome_fallbacks(self):
        readme = (ROOT / "README.md").read_text()
        testing = (ROOT / "docs/TESTING.md").read_text()
        self.assertIn("no KDE/GNOME fallback", readme)
        self.assertIn("no KDE/GNOME fallback", testing)


if __name__ == "__main__":
    unittest.main()
