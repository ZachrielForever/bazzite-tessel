"""Regression guards for local-proof CI, source pins, and target docs."""

from pathlib import Path
import re
import subprocess
import sys
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build as b  # noqa: E402

WORKFLOW_DIR = ROOT / ".github/workflows"
WORKFLOW_PATHS = sorted(WORKFLOW_DIR.glob("*.yml")) + sorted(WORKFLOW_DIR.glob("*.yaml"))
WORKFLOWS = {path: path.read_text() for path in WORKFLOW_PATHS}
WORKFLOW = WORKFLOWS[WORKFLOW_DIR / "build.yml"]
ALL_WORKFLOWS = "\n".join(WORKFLOWS.values())
automation_texts = [
    ALL_WORKFLOWS,
    (ROOT / "build.py").read_text(),
    (ROOT / "Justfile").read_text(),
    *(path.read_text() for path in (ROOT / "just_scripts").glob("*") if path.is_file()),
]
for folder in ("build_files", "scripts", "system_files/tessel"):
    for path in (ROOT / folder).rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            automation_texts.append(path.read_text())
        except UnicodeDecodeError:
            continue
AUTOMATION = "\n".join(automation_texts)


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


def embedded_run_blocks(text):
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if line.strip() != "run: |":
            index += 1
            continue
        indent = len(line) - len(line.lstrip())
        index += 1
        block = []
        while index < len(lines):
            candidate = lines[index]
            candidate_indent = len(candidate) - len(candidate.lstrip())
            if candidate.strip() and candidate_indent <= indent:
                break
            block.append(candidate)
            index += 1
        content = "\n".join(
            candidate[indent + 2:] if candidate.strip() else ""
            for candidate in block
        )
        yield re.sub(r"\$\{\{.*?\}\}", "expr", content)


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
        self.assertIn("python3 -m unittest -v test_builder.py", WORKFLOW)
        for trigger in ("'build_files/**'", "'build.py'", "'test_builder.py'", "'firmware'", "'tests/**'", "'.containerignore'"):
            self.assertIn(trigger, WORKFLOW)

    def test_full_builds_skip_prs_and_use_independent_source_variants(self):
        for name in ("rpms", "image"):
            with self.subTest(job=name):
                self.assertIn("if: github.event_name != 'pull_request'", job_block(name))
        self.assertIn("needs: verify", job_block("rpms"))
        self.assertIn("needs: [verify, rpms]", job_block("image"))
        self.assertNotRegex(WORKFLOW, r"(?m)^  base:\n")
        self.assertIn("variant: ${{ fromJSON(needs.verify.outputs.matrix) }}", WORKFLOW)
        self.assertIn("Resolve and verify this variant's external inputs", WORKFLOW)
        self.assertIn("python3 build.py build", WORKFLOW)
        self.assertIn("python3 build.py rechunk", WORKFLOW)
        for stale in ("matrix.desktop", "base_desktop", "base_tag", "bazzite-deck-nvidia"):
            self.assertNotIn(stale, WORKFLOW)

    def test_dispatch_has_no_arbitrary_base_or_mutable_tessel_ref(self):
        self.assertIn(f"default: {b.TESSEL_COMMIT_DEFAULT}", WORKFLOW)
        self.assertIn("Full Tessel commit used for the RPM artifact (never a branch name)", WORKFLOW)
        self.assertIn("- bazzite-tessel-mesa", WORKFLOW)
        self.assertIn("- bazzite-tessel-nvidia-open", WORKFLOW)
        self.assertNotIn("default: main", WORKFLOW)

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
        self.assertEqual(permission_lines("rpms"), ["contents: read", "actions: read"])

    def test_parsed_permissions_and_action_allowlist(self):
        allowed_actions = {
            "actions/checkout",
            "actions/download-artifact",
            "actions/upload-artifact",
            "sigstore/cosign-installer",
        }
        for path, text in WORKFLOWS.items():
            with self.subTest(workflow=path.name):
                document = yaml.safe_load(text)
                self.assertIsInstance(document, dict)
                self.assertEqual(document.get("permissions"), {"contents": "read"})
                jobs = document.get("jobs")
                self.assertIsInstance(jobs, dict)
                for name, job in jobs.items():
                    permissions = job.get("permissions")
                    self.assertIsInstance(permissions, dict, name)
                    self.assertTrue(permissions, name)
                    for capability, level in permissions.items():
                        self.assertIn(level, {"read", "none"}, f"{name}: {capability}={level}")
                    for step in job.get("steps", []):
                        if "uses" not in step:
                            continue
                        target = step["uses"].split("@", 1)[0]
                        self.assertIn(target, allowed_actions)
                        inputs = step.get("with", {})
                        for forbidden in ("push", "sign", "attach", "login"):
                            self.assertNotIn(forbidden, inputs)

    def test_publication_capabilities_and_steps_are_absent_everywhere(self):
        patterns = {
            "packages write": r"(?m)^\s*packages:\s*write\s*$",
            "id-token write": r"(?m)^\s*id-token:\s*write\s*$",
            "write-all": r"(?m)^\s*permissions:\s*write-all\s*$",
            "container push": r"\b(?:docker|podman|buildah)(?:\s+[a-z][a-z-]*)*\s+push\b",
            "push flag": r"(?<!\w)--push(?!\w)",
            "registry copy": r"\bskopeo\s+(?:copy|sync)\b",
            "registry login": r"\b(?:docker|podman|buildah|skopeo)\s+login\b",
            "image signing": r"\bcosign\s+(?:sign|sign-blob|attest|attest-blob)\b",
            "artifact publication": r"\boras\s+(?:push|attach|copy)\b",
            "registry http write": r"\b(?:curl|wget)\b[^\n]*(?:--request|-X)\s*(?:PUT|POST|PATCH|DELETE)\b",
            "publication metadata": r"GHCR_TOKEN|PUBLISHED_IMAGE|PUBLISHED_DIGEST",
        }
        for label, pattern in patterns.items():
            with self.subTest(pattern=label):
                self.assertIsNone(re.search(pattern, AUTOMATION))

    def test_remote_actions_are_pinned_to_full_commit_shas(self):
        uses_lines = [
            line.strip() for line in ALL_WORKFLOWS.splitlines()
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

    def test_runner_and_privileged_path_are_explicit(self):
        self.assertIn("runs-on: ubuntu-26.04", WORKFLOW)
        self.assertNotIn("ubuntu-24.04", WORKFLOW)
        self.assertIn("minimum=5.3", WORKFLOW)
        self.assertNotIn('sudo env "PATH=$PATH"', WORKFLOW)
        self.assertIn(
            "sudo env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            WORKFLOW,
        )
        self.assertIn("/usr/bin/python3 build.py build", WORKFLOW)
        self.assertIn("/usr/bin/python3 build.py rechunk", WORKFLOW)
        self.assertNotRegex(WORKFLOW, r"(?m)sudo\s+podman\b")

    def test_local_proof_is_explicitly_not_published(self):
        self.assertIn("localhost/$IMAGE:local-proof", WORKFLOW)
        self.assertIn("localhost/{variant.image}:local-proof", (ROOT / "build.py").read_text())
        self.assertIn(
            "Publication: disabled; image was not pushed, signed, or promoted",
            WORKFLOW,
        )

    def test_artifact_is_self_describing_and_verified(self):
        self.assertIn("rpm_guard.py artifact output/flat", WORKFLOW)
        self.assertIn("rpm_guard.py artifact rpms", WORKFLOW)
        self.assertIn("output/tessel-patch-status.txt", WORKFLOW)
        self.assertIn("path: output/flat/", WORKFLOW)
        self.assertNotIn("tessel-source-commit", WORKFLOW)

    def test_mesa_gamescope_uses_provider_and_executable_checks(self):
        match = re.search(
            r"(?ms)^            bazzite-tessel-mesa\)\n(.*?)^              ;;",
            WORKFLOW,
        )
        self.assertIsNotNone(match)
        mesa = match.group(1)
        self.assertIn("-q tessel-meta tessel-wc sddm steam terra-gamescope", mesa)
        self.assertIn("-q --whatprovides gamescope", mesa)
        self.assertIn("test -x /usr/bin/gamescope\n", mesa)
        self.assertIn("test -x /usr/bin/gamescope-session-plus", mesa)

        exact_package_queries = [
            line for line in WORKFLOW.splitlines()
            if "entrypoint /usr/bin/rpm" in line
            and " -q " in line
            and "--whatprovides" not in line
        ]
        for query in exact_package_queries:
            with self.subTest(query=query):
                packages = query.split(" -q ", 1)[1].split()
                self.assertNotIn("gamescope", packages)

    def test_embedded_bash_syntax(self):
        blocks = list(embedded_run_blocks(WORKFLOW))
        self.assertGreaterEqual(len(blocks), 15)
        for index, block in enumerate(blocks, start=1):
            with self.subTest(block=index):
                result = subprocess.run(
                    ["bash", "-n"], input=block, text=True, capture_output=True, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr + "\n" + block)


class DocumentationGuardTests(unittest.TestCase):
    def test_current_docs_describe_source_build_and_local_proof_status(self):
        readme = (ROOT / "README.md").read_text()
        guide = (ROOT / "docs/GUIDE.md").read_text()
        self.assertIn("https://github.com/ZachrielForever/bazzite-tessel", readme)
        self.assertIn("does not push, sign, or promote OCI images", readme)
        self.assertIn("no KDE/GNOME fallback", readme)
        self.assertIn("2026-12-29", readme)
        self.assertIn("Every pull request targeting `main`", readme)
        self.assertIn("matching build paths", readme)
        for text in (readme, guide):
            self.assertIn("bazzite-tessel-mesa", text)
            self.assertIn("bazzite-tessel-nvidia-open", text)
            self.assertIn("desktop-only", text)
            self.assertIn("bring-up", text)
            self.assertNotIn("andy10115", text)
            self.assertNotIn("ghcr.io/andy10115", text)

    def test_old_build_notes_are_labelled_as_history(self):
        notes = (ROOT / "docs/BUILD-NOTES.md").read_text()
        self.assertTrue(notes.startswith("# Historical build bring-up notes\n"))
        self.assertIn("not current", notes)
        self.assertIn("does not publish images", notes)
        self.assertNotIn("../README.md#rebase-safely", notes)

    def test_hardware_testing_is_virtual_and_has_a_local_path(self):
        guide = (ROOT / "docs/GUIDE.md").read_text()
        testing = (ROOT / "docs/TESTING.md").read_text()
        for text in (guide, testing):
            self.assertIn("local development image", text)
            self.assertIn("virtual hardware", text)
            self.assertIn("no KDE/GNOME fallback", text)
        self.assertIn("physical", testing)
        self.assertIn("deferred", testing)

    def test_bringup_is_not_presented_as_final_no_fallback_proof(self):
        guide = (ROOT / "docs/GUIDE.md").read_text()
        testing = (ROOT / "docs/TESTING.md").read_text()
        self.assertIn("package manifest", guide)
        self.assertIn("pending", guide)
        self.assertIn("package manifest", testing)
        self.assertIn("pending", testing)


if __name__ == "__main__":
    unittest.main()
