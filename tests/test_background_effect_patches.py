"""Fail-closed checks for downstream Tessel background-effect patch inputs.

Run all checks, including exact-pin source exports, with:
    TESSEL_SOURCE_REPO=/path/to/tessel-desktop python3 -m unittest discover -s tests -v

Without TESSEL_SOURCE_REPO, only the two source-export tests are skipped. The
RPM build still verifies every patched source hash before compilation.
"""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
PATCH_DIR = ROOT / "scripts/patches/background-effects"
BUILD_SCRIPT = (ROOT / "scripts/build-rpms.sh").read_text()
WORKFLOW = (ROOT / ".github/workflows/build-shared-rpms.yml").read_text()
POST_BUILD_MARKER = "python3 - \"$TESSEL_PATCH_DIR/components.json\" \"${rpms[@]}\" <<'PY'\n"
POST_BUILD = BUILD_SCRIPT.split(POST_BUILD_MARKER, 1)[1].split("\nPY\nfor package", 1)[0]
CONFIG = json.loads((PATCH_DIR / "components.json").read_text())["components"]
SPEC_REF = os.environ.get("TESSEL_SPEC_REF", "5d36a30686be00f3404bf004bde354a5a0107844")
EXPECTED_PATCH_FILES = {
    "core-graphics-override.patch": {
        "crates/core/src/lib.rs",
        "crates/core/src/startup.rs",
    },
    "shell-background-effect-startup.patch": {
        "components/shell/src/app.rs",
        "components/shell/tests/run_headless_switcher.sh",
        "components/shell/tests/switcher_ui.rs",
    },
    "dock-background-effect-startup.patch": {
        "components/dock/src/app.rs",
        "components/dock/tests/e_headless.rs",
    },
    # fix/bazzite-ification rebrand (user-approved 2026-12-25): the embedded
    # Nobara mark SVG assets are replaced with the Bazzite logo.
    "rebrand-dock-mark.patch": {
        "components/dock/src/app/tessel-dock-app-menu.svg",
        "components/dock/src/app/tessel-dock-app-menu-on-light.svg",
        "components/dock/src/ui/surface/groups.rs",
    },
    "rebrand-layout-marks.patch": {
        "components/settings/desktop/layouts/gnome.svg",
        "components/settings/desktop/layouts/gnome-ubuntu.svg",
        "components/settings/desktop/layouts/kde.svg",
        "components/settings/desktop/layouts/mac.svg",
        "components/settings/desktop/layouts/tessel.svg",
        "components/settings/desktop/layouts/win.svg",
    },
}
LAYOUT_MARK_PATHS = {
    "components/settings/desktop/layouts/gnome.svg",
    "components/settings/desktop/layouts/gnome-ubuntu.svg",
    "components/settings/desktop/layouts/kde.svg",
    "components/settings/desktop/layouts/mac.svg",
    "components/settings/desktop/layouts/tessel.svg",
    "components/settings/desktop/layouts/win.svg",
}
EXPECTED_COMPONENT_PATHS = {
    "shell": {
        "components/shell/src/app.rs",
        "components/shell/tests/run_headless_switcher.sh",
        "components/shell/tests/switcher_ui.rs",
        "crates/core/src/lib.rs",
        "crates/core/src/startup.rs",
    },
    "dock": {
        "components/dock/src/app.rs",
        "components/dock/tests/e_headless.rs",
        "crates/core/src/lib.rs",
        "crates/core/src/startup.rs",
        "components/dock/src/ui/surface/groups.rs",
        "components/dock/src/app/tessel-dock-app-menu.svg",
        "components/dock/src/app/tessel-dock-app-menu-on-light.svg",
    },
    "settings": set(LAYOUT_MARK_PATHS),
    "welcome": set(LAYOUT_MARK_PATHS),
}
FIXTURE_SPEC = """%{!?commit:%global commit __COMMIT__}
%{!?vendorlock:%global vendorlock 5bc8d264974d}
Name:           tessel-shell
Release:        25%{?dist}
Source0:        https://example.invalid/source.tar.gz
Source1:        https://example.invalid/vendor.tar.xz

%prep
%autosetup -n tessel-desktop-%{commit} -a1

%build
true
"""


def load_helper():
    spec = importlib.util.spec_from_file_location(
        "background_effect_apply_patches", PATCH_DIR / "apply_patches.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HELPER = load_helper()


def run(command, **kwargs):
    return subprocess.run(command, text=True, capture_output=True, check=False, **kwargs)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_entries(path):
    entries = {}
    for line in path.read_text().splitlines():
        digest, name = line.split("  ", 1)
        if name in entries:
            raise AssertionError(f"duplicate manifest entry: {name}")
        entries[name] = digest
    return entries


def patch_paths(path):
    return {
        match.group(1)
        for match in re.finditer(r"^diff --git a/(.*?) b/", path.read_text(), re.M)
    }


def export_source(source_repo, revision, destination):
    destination.mkdir()
    archive = subprocess.Popen(
        ["git", "-C", str(source_repo), "archive", revision],
        stdout=subprocess.PIPE,
    )
    extract = subprocess.run(["tar", "-x", "-C", str(destination)], stdin=archive.stdout)
    archive.stdout.close()
    archive_rc = archive.wait()
    if archive_rc != 0 or extract.returncode != 0:
        raise AssertionError(f"source export failed for {revision}")


def code_differences(before, after):
    differences = set()
    for directory in ("components", "crates"):
        before_root = before / directory
        after_root = after / directory
        before_files = {
            str(path.relative_to(before)): path
            for path in before_root.rglob("*") if path.is_file()
        }
        after_files = {
            str(path.relative_to(after)): path
            for path in after_root.rglob("*") if path.is_file()
        }
        for name in sorted(before_files.keys() | after_files.keys()):
            if name not in before_files or name not in after_files:
                differences.add(name)
            elif sha256(before_files[name]) != sha256(after_files[name]):
                differences.add(name)
    return differences


class PatchInputTests(unittest.TestCase):
    def test_manifest_is_complete_and_valid(self):
        result = run(["sha256sum", "--strict", "-c", "SHA256SUMS"], cwd=PATCH_DIR)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        listed = set(manifest_entries(PATCH_DIR / "SHA256SUMS"))
        actual = {
            str(path.relative_to(PATCH_DIR))
            for path in PATCH_DIR.rglob("*")
            # Ignore generated caches (a local run once left
            # scripts/patches/background-effects/__pycache__ behind and
            # made this test flaky); only real payload files count.
            if path.is_file()
            and path.name != "SHA256SUMS"
            and "__pycache__" not in path.parts
        }
        self.assertEqual(actual, listed)

    def test_patch_scope_is_exact(self):
        self.assertEqual(
            {path.name for path in PATCH_DIR.glob("*.patch")},
            set(EXPECTED_PATCH_FILES),
        )
        for name, expected in EXPECTED_PATCH_FILES.items():
            with self.subTest(patch=name):
                self.assertEqual(patch_paths(PATCH_DIR / name), expected)
        for path in PATCH_DIR.glob("*.patch"):
            paths = patch_paths(path)
            self.assertNotIn("Cargo.lock", paths)
            self.assertNotIn("Cargo.toml", paths)
            self.assertNotIn("crates/README.md", paths)

    def test_validated_identities_cover_every_changed_source_file(self):
        for component, entry in CONFIG.items():
            with self.subTest(component=component):
                validated = manifest_entries(PATCH_DIR / entry["validated"])
                self.assertEqual(set(validated), EXPECTED_COMPONENT_PATHS[component])
                changed = set()
                for name in entry["patches"]:
                    changed |= patch_paths(PATCH_DIR / name)
                self.assertEqual(set(validated), changed)
                for name in validated:
                    self.assertFalse(Path(name).is_absolute())
                    self.assertNotIn("..", Path(name).parts)

    def test_builder_and_workflow_guards_are_present(self):
        self.assertIn('TESSEL_PATCH_DIR:=/build-patches/background-effects', BUILD_SCRIPT)
        self.assertIn('sha256sum --strict -c SHA256SUMS', BUILD_SCRIPT)
        self.assertIn('apply_patches.py', BUILD_SCRIPT)
        self.assertIn('patch_component_output=$(', BUILD_SCRIPT)
        self.assertIn('mapfile -t patch_components', BUILD_SCRIPT)
        self.assertIn('Configured downstream components missing from RPM output', BUILD_SCRIPT)
        self.assertIn('-v "$PWD/scripts/patches:/build-patches:ro"', WORKFLOW)
        self.assertIn('-v "$PWD/scripts/build-rpms.sh:/build-rpms-shared.sh:ro"', WORKFLOW)
        self.assertIn('scripts/build-rpms-$VARIANT.sh:/build-rpms.sh:ro', WORKFLOW)
        self.assertIn('(cd scripts/patches/background-effects && sha256sum --strict -c SHA256SUMS)', WORKFLOW)
        self.assertIn('git hash-object "$f"', WORKFLOW)
        self.assertIn('output/builder-blobs.txt', WORKFLOW)
        self.assertIn('python3 -m unittest discover -s tests -v', WORKFLOW)
        self.assertIn('sudo apt-get install -y jq patch', WORKFLOW)
        self.assertIn('git clone --quiet https://github.com/GloriousEggroll/tessel-desktop.git', WORKFLOW)
        self.assertIn('TESSEL_SOURCE_REPO="$RUNNER_TEMP/tessel-desktop"', WORKFLOW)
        self.assertIn("TESSEL_SPEC_REF: ${{ env.TESSEL_REF }}", WORKFLOW)
        self.assertIn('python3 scripts/check-scope.py shared', WORKFLOW)


class PostBuildTests(unittest.TestCase):
    def test_component_suffix_and_presence_are_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "components.json"
            config.write_text(json.dumps({"components": CONFIG}))
            binary = root / "bin"
            binary.mkdir()
            fake_rpm = binary / "rpm"
            lines = [
                "#!/bin/bash",
                "set -euo pipefail",
                "mode=${FAKE_MODE:-good}",
                "package=${@: -1}",
                "case \"$package\" in",
            ]
            for component, entry in CONFIG.items():
                name = f"tessel-{component}"
                lines.extend([
                    f"  *{name}.rpm)",
                    "    if [[ \"$mode\" == wrong ]]; then",
                    f"      printf '%s' '{name} 1.fc45'",
                    "    else",
                    f"      printf '%s' '{name} 1.fc45{entry['release_suffix']}'",
                    "    fi",
                    "    ;;",
                ])
            lines.extend([
                "  *other.rpm) printf '%s' 'tessel-other 1.fc45' ;;",
                "  *) exit 1 ;;",
                "esac",
            ])
            fake_rpm.write_text("\n".join(lines) + "\n")
            fake_rpm.chmod(0o755)
            packages = [root / f"tessel-{component}.rpm" for component in CONFIG]
            packages.append(root / "other.rpm")
            for package in packages:
                package.write_bytes(b"fixture")
            environment = {
                **os.environ,
                "PATH": str(binary) + os.pathsep + os.environ["PATH"],
            }

            def invoke(selected, mode="good"):
                return run(
                    [sys.executable, "-c", POST_BUILD, str(config), *map(str, selected)],
                    env={**environment, "FAKE_MODE": mode},
                )

            good = invoke(packages)
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            wrong = invoke(packages, "wrong")
            self.assertNotEqual(wrong.returncode, 0)
            self.assertIn("release mismatch", wrong.stderr)
            missing_component = sorted(CONFIG)[0]
            missing = invoke([path for path in packages if missing_component not in path.name])
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn(missing_component, missing.stderr)


class SpecRewriteTests(unittest.TestCase):
    def fixture(self, root, commit=None):
        entry = CONFIG["shell"]
        commit = commit or entry["commit"]
        spec = root / entry["spec"]
        spec.write_text(FIXTURE_SPEC.replace("__COMMIT__", commit))
        return spec

    def test_spec_rewrite_is_ordered_and_guarded(self):
        with tempfile.TemporaryDirectory() as temporary:
            spec = self.fixture(Path(temporary))
            HELPER.rewrite_spec(spec, "shell", PATCH_DIR)
            text = spec.read_text()
            entry = CONFIG["shell"]
            self.assertIn("%autosetup -p1 -n tessel-desktop-%{commit} -a1", text)
            self.assertIn(f"Release:        25%{{?dist}}{entry['release_suffix']}", text)
            tags = re.findall(r"^Patch([0-9]+):\s+(\S+)", text, re.M)
            self.assertEqual(
                tags,
                [(str(900 + index), name) for index, name in enumerate(entry["patches"])],
            )
            self.assertIn(f"sha256sum --strict -c {PATCH_DIR / entry['validated']}", text)
            for name in entry["patches"]:
                self.assertTrue((spec.parent / name).is_file())
            with self.assertRaises(HELPER.PatchInputError):
                HELPER.rewrite_spec(spec, "shell", PATCH_DIR)

    def test_pin_mismatch_is_rejected_before_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec = self.fixture(root, "0" * 40)
            before = spec.read_text()
            with self.assertRaises(HELPER.PatchInputError):
                HELPER.rewrite_spec(spec, "shell", PATCH_DIR)
            self.assertEqual(spec.read_text(), before)
            self.assertEqual(list(root.glob("*.patch")), [])

    def test_duplicate_spec_layouts_are_rejected_before_writes(self):
        duplicates = (
            "Release:        26%{?dist}\n",
            "%autosetup -n tessel-desktop-%{commit} -a1\n",
        )
        for duplicate in duplicates:
            with self.subTest(duplicate=duplicate), tempfile.TemporaryDirectory() as temporary:
                spec = self.fixture(Path(temporary))
                spec.write_text(spec.read_text() + duplicate)
                before = spec.read_text()
                with self.assertRaises(HELPER.PatchInputError):
                    HELPER.rewrite_spec(spec, "shell", PATCH_DIR)
                self.assertEqual(spec.read_text(), before)

    def test_corrupted_patch_fails_manifest_before_writes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            patches = root / "patches"
            shutil.copytree(PATCH_DIR, patches)
            with (patches / "core-graphics-override.patch").open("a") as handle:
                handle.write("corruption\n")
            spec = self.fixture(root)
            before = spec.read_text()
            with self.assertRaises(HELPER.PatchInputError):
                HELPER.rewrite_spec(spec, "shell", patches)
            self.assertEqual(spec.read_text(), before)


@unittest.skipUnless(
    os.environ.get("TESSEL_SOURCE_REPO"),
    "set TESSEL_SOURCE_REPO to run exact-pin source export tests",
)
class SourceApplicabilityTests(unittest.TestCase):
    def setUp(self):
        self.source_repo = Path(os.environ["TESSEL_SOURCE_REPO"]).resolve()
        result = run(["git", "-C", str(self.source_repo), "rev-parse", "--git-dir"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNotNone(shutil.which("patch"), "GNU patch is required for RPM-semantics dry runs")

    def test_exact_pin_application_scope_and_byte_identity(self):
        for component, entry in CONFIG.items():
            with self.subTest(component=component), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                spec_root = root / "spec"
                before = root / "before"
                after = root / "after"
                # RPM specs come from TESSEL_REF; component source archives
                # come from the older exact pins in those specs.
                export_source(self.source_repo, SPEC_REF, spec_root)
                export_source(self.source_repo, entry["commit"], before)
                shutil.copytree(before, after)
                spec = spec_root / "distribution/fedora" / f"tessel-{component}" / entry["spec"]
                HELPER.rewrite_spec(spec, component, PATCH_DIR)
                tags = sorted(
                    re.findall(r"^Patch([0-9]+):\s+(\S+)", spec.read_text(), re.M),
                    key=lambda tag: int(tag[0]),
                )
                self.assertEqual([name for _, name in tags], entry["patches"])
                for _, name in tags:
                    result = run(
                        ["patch", "--batch", "--forward", "--fuzz=0", "--dry-run", "-p1", "-i", str(spec.parent / name)],
                        cwd=after,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    result = run(
                        ["git", "apply", "--whitespace=nowarn", str(spec.parent / name)],
                        cwd=after,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                validated_path = PATCH_DIR / entry["validated"]
                validated_entries = manifest_entries(validated_path)
                result = run(["sha256sum", "--strict", "-c", str(validated_path)], cwd=after)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(
                    code_differences(before, after),
                    EXPECTED_COMPONENT_PATHS[component],
                )
                # Compare with committed, manifest-covered identities rather
                # than requiring PR or local-only objects in a plain clone.
                for relative, expected_hash in validated_entries.items():
                    self.assertEqual(sha256(after / relative), expected_hash, relative)

    def test_incomplete_identity_fails_for_each_component(self):
        for component, entry in CONFIG.items():
            with self.subTest(component=component), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary) / "source"
                export_source(self.source_repo, entry["commit"], root)
                core = PATCH_DIR / "core-graphics-override.patch"
                result = run(["git", "apply", str(core)], cwd=root)
                self.assertEqual(result.returncode, 0, result.stderr)
                result = run(
                    ["sha256sum", "--strict", "-c", str(PATCH_DIR / entry["validated"])],
                    cwd=root,
                )
                self.assertNotEqual(result.returncode, 0)

    def test_component_context_mismatch_fails_closed(self):
        cases = [
            (
                "shell",
                "components/shell/src/app.rs",
                "pub fn run(argv: Vec<String>) -> i32 {",
                "pub fn run_changed(argv: Vec<String>) -> i32 {",
                "shell-background-effect-startup.patch",
            ),
            (
                "dock",
                "components/dock/src/app.rs",
                "pub fn main() -> i32 {",
                "pub fn main_changed() -> i32 {",
                "dock-background-effect-startup.patch",
            ),
            # Rebrand patches (fix/bazzite-ification 2026-12-25): a changed
            # mark asset or layout mockup must fail the patch, not silently
            # apply against unexpected source.
            (
                "dock",
                "components/dock/src/app/tessel-dock-app-menu.svg",
                'viewBox="-20.6 -20.6 247.7 247.7"',
                'viewBox="-20.6 -20.6 300.0 300.0"',
                "rebrand-dock-mark.patch",
            ),
            (
                "settings",
                "components/settings/desktop/layouts/gnome.svg",
                '<g transform="translate(104.8 85.4) scale(0.02715)">',
                '<g transform="translate(104.8 85.4) scale(0.09999)">',
                "rebrand-layout-marks.patch",
            ),
            (
                "welcome",
                "components/settings/desktop/layouts/win.svg",
                '<g transform="translate(47.5 87.5) scale(0.03152)">',
                '<g transform="translate(47.5 87.5) scale(0.09999)">',
                "rebrand-layout-marks.patch",
            ),
        ]
        for component, relative, needle, replacement, patch in cases:
            with self.subTest(component=component), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary) / "source"
                export_source(self.source_repo, CONFIG[component]["commit"], root)
                app = root / relative
                original = app.read_text()
                self.assertIn(needle, original)
                app.write_text(original.replace(needle, replacement, 1))
                result = run(["git", "apply", "--check", str(PATCH_DIR / patch)], cwd=root)
                self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
