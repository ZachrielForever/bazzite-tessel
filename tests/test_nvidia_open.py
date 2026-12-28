"""NVIDIA-open variant fixture tests (variant matrix).

Adapted from the approved uncommitted NVIDIA-open draft (nvidia-visuals
worktree): the variant keeps its approved behavior — pinned dx-nvidia base,
dock/login/shell visuals, new-user fish default, desktop-only scope with base
gaming packages preserved — while the proven GTK4 background-effects fix is
now INHERITED from the shared core (scripts/lib/tessel-common.sh + shared
system_files/etc/ payloads) instead of NVIDIA-only duplicates.

Run on Linux: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
INSTALL_NVIDIA = (ROOT / "scripts/install-tessel-nvidia-open.sh").read_text()
CONTAINERFILE_NVIDIA = (ROOT / "Containerfile.nvidia-open").read_text()
WRAPPER = (ROOT / "scripts/build-rpms-nvidia-open.sh").read_text()
LIB = (ROOT / "scripts/lib/tessel-common.sh").read_text()
WORKFLOW = (ROOT / ".github/workflows/build-nvidia-open.yml").read_text()
NVIDIA_PATCH_DIR = ROOT / "scripts/patches/nvidia-open"
SHARED_PATCH_DIR = ROOT / "scripts/patches/background-effects"

BAZZITE_MARK_SHA256 = "7996f592b8a943114314c15f92bdffacf245a2dc201d525244dcb0a4ad2238d9"
BAZZITE_LOGO_PNG_SHA256 = "985a91e2b98f0d82958eb1846ae8d22e9dfd18efc52e32ad85453d06cff8d06d"
PLASMALOGIN_DEFAULTS_SHA256 = "8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1"
FISH_GREETING_SHA256 = "0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14"
FISH_PROMPT_SHA256 = "ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f"
DX_CONVERGENCE_SHA256 = "c30e7061f6667cffeb2266f0b7e17e92bb19453952883135861eada001f2bd83"

VISUAL_PAYLOADS = {
    "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf": PLASMALOGIN_DEFAULTS_SHA256,
    "system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_greeting.fish": FISH_GREETING_SHA256,
    "system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_prompt.fish": FISH_PROMPT_SHA256,
}

# GTK4 background-effects fix: SHARED payloads (both variants inherit these
# from system_files/etc/; hashes are pinned in scripts/lib/tessel-common.sh).
GTK4_ENV_CONF_REL = "system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf"
GTK4_COLORS_CSS_REL = "system_files/etc/skel/.config/gtk-4.0/colors.css"
GTK4_PROTOCOL = "ext_background_effect_manager_v1"
GTK4_DISABLE_LINE = "GDK_WAYLAND_DISABLE=" + GTK4_PROTOCOL

NVIDIA_BASE_PIN = "ghcr.io/ublue-os/bazzite-dx-nvidia@sha256:809a5effbc0135066f0abf05d8d289b8f69577d9cb21e7bf1455fa6f083fa418"
TESSEL_PIN = "5d36a30686be00f3404bf004bde354a5a0107844"


def embedded_python(marker, source=INSTALL_NVIDIA):
    return source.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker, 1)[0]


def visual_install_block():
    """Return only the visual payload block for disposable fixture execution."""
    start = INSTALL_NVIDIA.index("visual_defaults=/usr/lib/plasmalogin/defaults.conf")
    end = INSTALL_NVIDIA.index("# --- Vendor account relocation", start)
    return INSTALL_NVIDIA[start:end]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NvidiaScopeGuard(unittest.TestCase):
    """NVIDIA variant isolation within the variant matrix."""

    def test_nvidia_files_exist(self):
        nvidia_files = [
            "Containerfile.nvidia-open",
            "scripts/install-tessel-nvidia-open.sh",
            "scripts/build-rpms-nvidia-open.sh",
            ".github/workflows/build-nvidia-open.yml",
            "variants/nvidia-open.json",
            "docs/NVIDIA-OPEN.md",
            "repo_content/nvidia-open/logo.png",
            "repo_content/nvidia-open/README.md",
            "system_files/nvidia-open/usr/share/tessel/dock/icons/tessel-dock-app-menu.svg",
            "system_files/nvidia-open/usr/share/tessel/dock/icons/tessel-dock-app-menu-on-light.svg",
            "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf",
            "system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_greeting.fish",
            "system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_prompt.fish",
            "scripts/patches/nvidia-open/components.json",
            "scripts/patches/nvidia-open/SHA256SUMS",
            "scripts/patches/nvidia-open/dock-system-icon-dir.patch",
            "scripts/patches/nvidia-open/validated-dock.sha256",
        ]
        for rel in nvidia_files:
            with self.subTest(file=rel):
                self.assertTrue((ROOT / rel).exists(), f"NVIDIA file missing: {rel}")

    def test_shared_files_exist(self):
        for rel in (
            ".github/workflows/build-shared-rpms.yml",
            "Containerfile.amd",
            "scripts/build-rpms.sh",
            "scripts/lib/tessel-common.sh",
            "scripts/install-tessel-amd.sh",
            "tests/test_background_effect_patches.py",
            "tests/test_variants.py",
            "docs/VARIANTS.md",
            "docs/GUIDE.md",
        ):
            with self.subTest(file=rel):
                self.assertTrue((ROOT / rel).is_file(), f"shared file missing: {rel}")

    def test_no_nvidia_content_in_shared_or_amd_trees(self):
        markers = (
            "tessel/dock/icons",
            "plasmalogin/defaults.conf",
            "fish/vendor_functions.d/fish_greeting.fish",
            "fish/vendor_functions.d/fish_prompt.fish",
        )
        # Sole reviewed exception (user-approved 2026-12-25 plasmalogin revert):
        # the AMD tree carries a byte-identical, hash-pinned copy of the
        # canonical NVIDIA greeter defaults payload so the retained plasmalogin
        # DM shows the same greeter branding. The copy is only allowed while it
        # stays byte-identical to the canonical file (divergence test-locked in
        # tests/test_amd.py); every other NVIDIA marker stays forbidden.
        shared_branding_copy = "system_files/amd/usr/lib/plasmalogin/defaults.conf"
        canonical = ROOT / "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf"
        for tree in ("system_files/etc", "system_files/amd", "scripts/patches/background-effects", "scripts/patches/amd"):
            root = ROOT / tree
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if path.is_file():
                    rel = str(path.relative_to(ROOT))
                    with self.subTest(path=rel):
                        if rel == shared_branding_copy:
                            self.assertTrue(canonical.is_file())
                            self.assertEqual(
                                path.read_bytes(),
                                canonical.read_bytes(),
                                "AMD branding copy diverged from the canonical NVIDIA payload",
                            )
                            continue
                        self.assertFalse(
                            any(marker in rel for marker in markers),
                            f"NVIDIA visual payload outside the NVIDIA tree: {rel}",
                        )

    def test_no_gtk4_duplicates_in_nvidia_tree(self):
        nvidia_root = ROOT / "system_files/nvidia-open"
        for path in nvidia_root.rglob("*"):
            if path.is_file():
                rel = str(path.relative_to(ROOT))
                with self.subTest(path=rel):
                    self.assertNotIn("environment.d", rel)
                    self.assertNotIn("gtk-4.0", rel)
                    self.assertNotIn("colors.css", rel)


class NvidiaOverlayTests(unittest.TestCase):
    """The NVIDIA patch overlay composes shared patches without editing them."""

    def test_overlay_manifest_verifies(self):
        result = subprocess.run(
            ["sha256sum", "--strict", "-c", "SHA256SUMS"],
            cwd=NVIDIA_PATCH_DIR,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_shared_manifest_still_verifies(self):
        result = subprocess.run(
            ["sha256sum", "--strict", "-c", "SHA256SUMS"],
            cwd=SHARED_PATCH_DIR,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_symlinks_confined_within_patches_root(self):
        patches_root = (ROOT / "scripts/patches").resolve()
        for item in NVIDIA_PATCH_DIR.iterdir():
            if item.is_symlink():
                with self.subTest(symlink=item.name):
                    resolved = item.resolve()
                    self.assertTrue(
                        str(resolved).startswith(str(patches_root)),
                        f"symlink escapes patches root: {item.name} -> {resolved}",
                    )

    def test_symlinked_files_byte_identical_to_shared(self):
        symlinked = [
            "apply_patches.py",
            "core-graphics-override.patch",
            "dock-background-effect-startup.patch",
            "shell-background-effect-startup.patch",
            "rebrand-dock-mark.patch",
            "rebrand-layout-marks.patch",
            "validated-shell.sha256",
            "validated-settings.sha256",
            "validated-welcome.sha256",
        ]
        for name in symlinked:
            with self.subTest(file=name):
                nvidia_path = NVIDIA_PATCH_DIR / name
                shared_path = SHARED_PATCH_DIR / name
                self.assertTrue(nvidia_path.is_symlink(), f"{name} is not a symlink")
                self.assertEqual(sha256(nvidia_path), sha256(shared_path), f"{name} differs from shared")

    def test_components_json_structure(self):
        config = json.loads((NVIDIA_PATCH_DIR / "components.json").read_text())
        components = config["components"]
        self.assertEqual(
            components["shell"]["patches"],
            ["core-graphics-override.patch", "shell-background-effect-startup.patch"],
        )
        self.assertEqual(components["shell"]["commit"], "ff8461d3465668b45a608650307620874cb03728")
        self.assertEqual(
            components["dock"]["patches"],
            [
                "core-graphics-override.patch",
                "dock-background-effect-startup.patch",
                "dock-system-icon-dir.patch",
                "rebrand-dock-mark.patch",
            ],
        )
        self.assertEqual(components["dock"]["commit"], "972d61e327d5835ec568eb7b93fb1836a1c5cea1")
        # fix/bazzite-ification rebrand (2026-12-25): settings + welcome join the
        # patched component set with the shared layout-mark patch.
        for component, commit in (
            ("settings", "349964dc9e1c5d4555db50162e9d4cdd33237409"),
            ("welcome", "d55392dbbc8ee684247bb1057a978ce1654c7b96"),
        ):
            with self.subTest(component=component):
                self.assertEqual(components[component]["patches"], ["rebrand-layout-marks.patch"])
                self.assertEqual(components[component]["commit"], commit)
                self.assertEqual(components[component]["spec"], f"tessel-{component}.spec")
                self.assertEqual(components[component]["validated"], f"validated-{component}.sha256")

    def test_validated_dock_includes_groups_rs(self):
        content = (NVIDIA_PATCH_DIR / "validated-dock.sha256").read_text()
        self.assertIn("components/dock/src/ui/surface/groups.rs", content)
        lines = [l for l in content.strip().splitlines() if l]
        self.assertEqual(len(lines), 7)

    def test_dock_system_icon_patch_is_real_file(self):
        patch = NVIDIA_PATCH_DIR / "dock-system-icon-dir.patch"
        self.assertTrue(patch.is_file())
        self.assertFalse(patch.is_symlink())
        content = patch.read_text()
        self.assertIn("a/components/dock/src/ui/surface/groups.rs", content)
        self.assertIn('std::path::Path::new("/usr/share/tessel")', content)

    def test_shared_background_effects_unchanged(self):
        shared_patch = SHARED_PATCH_DIR / "dock-system-icon-dir.patch"
        self.assertFalse(shared_patch.exists(), "dock-system-icon-dir.patch must NOT be in shared")
        shared_config = json.loads((SHARED_PATCH_DIR / "components.json").read_text())
        dock_patches = shared_config["components"]["dock"]["patches"]
        self.assertNotIn("dock-system-icon-dir.patch", dock_patches)
        self.assertEqual(len(dock_patches), 3)


class NvidiaWrapperTests(unittest.TestCase):
    def test_wrapper_sets_tessel_patch_dir(self):
        self.assertIn("TESSEL_PATCH_DIR:=/build-patches/nvidia-open", WRAPPER)
        self.assertIn("export TESSEL_PATCH_DIR", WRAPPER)

    def test_wrapper_execs_shared_script(self):
        self.assertIn("/build-rpms-shared.sh", WRAPPER)
        self.assertIn("exec /bin/bash /build-rpms-shared.sh", WRAPPER)

    def test_shared_build_script_default_unchanged(self):
        shared = (ROOT / "scripts/build-rpms.sh").read_text()
        self.assertIn("TESSEL_PATCH_DIR:=/build-patches/background-effects", shared)


class NvidiaContainerfileTests(unittest.TestCase):
    def test_pinned_base(self):
        self.assertIn(NVIDIA_BASE_PIN, CONTAINERFILE_NVIDIA)

    def test_selective_icon_copy(self):
        self.assertIn(
            "COPY system_files/nvidia-open/usr/share/tessel/dock/icons/ /usr/share/tessel/dock/icons/",
            CONTAINERFILE_NVIDIA,
        )
        self.assertNotIn("COPY system_files/ /", CONTAINERFILE_NVIDIA)

    def test_selective_login_and_fish_copies(self):
        for copy in (
            "COPY system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf /usr/lib/plasmalogin/defaults.conf",
            "COPY system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_greeting.fish /usr/share/fish/vendor_functions.d/fish_greeting.fish",
            "COPY system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_prompt.fish /usr/share/fish/vendor_functions.d/fish_prompt.fish",
        ):
            self.assertIn(copy, CONTAINERFILE_NVIDIA)
        self.assertNotIn("COPY system_files/nvidia-open/ /", CONTAINERFILE_NVIDIA)

    def test_gtk4_fix_copied_from_shared_tree(self):
        """The fix is composed from shared — no NVIDIA-only duplicate copies."""
        for rel in (GTK4_ENV_CONF_REL, GTK4_COLORS_CSS_REL):
            with self.subTest(payload=rel):
                dest = "/" + rel.removeprefix("system_files/")
                self.assertIn(f"COPY {rel} {dest}", CONTAINERFILE_NVIDIA)
        self.assertNotIn("system_files/nvidia-open/etc", CONTAINERFILE_NVIDIA)
        self.assertNotIn("COPY system_files/nvidia-open/etc/ /", CONTAINERFILE_NVIDIA)

    def test_shared_lib_mounted(self):
        self.assertIn(
            "--mount=type=bind,source=scripts/lib/tessel-common.sh,target=/run/tessel-common.sh,ro",
            CONTAINERFILE_NVIDIA,
        )

    def test_no_amd_gaming_payloads_copied(self):
        for line in CONTAINERFILE_NVIDIA.splitlines():
            stripped = line.strip()
            if stripped.startswith("COPY"):
                self.assertNotIn("system_files/amd", stripped, f"AMD payload copied: {line}")

    def test_metadata_labels(self):
        for label in (
            'org.opencontainers.image.vendor="${IMAGE_VENDOR}"',
            'org.opencontainers.image.url="${IMAGE_SOURCE}"',
            "io.artifacthub.package.logo-url=",
            "io.artifacthub.package.readme-url=",
            'io.bazzite-tessel.variant="nvidia-open"',
        ):
            self.assertIn(label, CONTAINERFILE_NVIDIA)

    def test_artifact_hub_urls_derived(self):
        self.assertIn(
            "ARG ARTIFACTHUB_LOGO_URL=${IMAGE_SOURCE}/raw/${IMAGE_REPO_BRANCH}/repo_content/nvidia-open/logo.png",
            CONTAINERFILE_NVIDIA,
        )
        self.assertIn(
            "ARG ARTIFACTHUB_README_URL=${IMAGE_SOURCE}/raw/${IMAGE_REPO_BRANCH}/docs/NVIDIA-OPEN.md",
            CONTAINERFILE_NVIDIA,
        )

    def test_bootc_lint_gate(self):
        self.assertIn("bootc container lint", CONTAINERFILE_NVIDIA)


class NvidiaInstallerTests(unittest.TestCase):
    def test_baseline_gates_present(self):
        for gate in (
            "sha256sum --strict -c SHA256SUMS",
            "core_snapshot",
            "desktop_snapshot",
            "dm_session_state",
            "PYACCOUNTS",
            "rpm-ostree-base-db",
            "greetd.service",
            "tessel-login.service",
            "plasmalogin",
        ):
            self.assertIn(gate, INSTALL_NVIDIA)

    def test_dock_icon_guards(self):
        self.assertIn(BAZZITE_MARK_SHA256, INSTALL_NVIDIA)
        self.assertIn("sha256sum -c - <<'DOCKHASHES'", INSTALL_NVIDIA)
        self.assertIn("grep -qaF '/usr/share/tessel' /usr/lib/tessel/tessel-dock", INSTALL_NVIDIA)

    def test_visual_inheritance_guards(self):
        for digest in (
            PLASMALOGIN_DEFAULTS_SHA256,
            FISH_GREETING_SHA256,
            FISH_PROMPT_SHA256,
            DX_CONVERGENCE_SHA256,
        ):
            self.assertIn(digest, INSTALL_NVIDIA)
        self.assertIn("sha256sum -c - <<'VISUAL_HASHES'", INSTALL_NVIDIA)
        self.assertIn("grep -qxF 'WallpaperPluginId=org.kde.image'", INSTALL_NVIDIA)
        self.assertIn("Unexpected existing wallpaper target", INSTALL_NVIDIA)
        self.assertIn('wallpaper=/usr/share/wallpapers/convergence.jxl', INSTALL_NVIDIA)

    def test_gaming_suppression_gates_preserved(self):
        """GameMode/gamescope suppressed per user request: base gaming packages
        must remain byte-unchanged (snapshot comparison), nothing added."""
        self.assertIn("gamemode($|-)", INSTALL_NVIDIA)
        self.assertIn("gamescope($|-)", INSTALL_NVIDIA)
        self.assertIn("core package snapshot: unchanged", INSTALL_NVIDIA)
        self.assertIn("suppressed-per-user-request-base-unchanged", INSTALL_NVIDIA)

    def test_shared_gtk4_fix_inherited_not_duplicated(self):
        self.assertIn('common_lib="${TESSEL_COMMON_LIB:-/run/tessel-common.sh}"', INSTALL_NVIDIA)
        self.assertIn('. "$common_lib"', INSTALL_NVIDIA)
        self.assertIn("tessel_gtk4_background_effects_fix", INSTALL_NVIDIA)
        # No inline duplicate of the fix remains in the NVIDIA installer.
        self.assertNotIn("PYENVIRONMENT", INSTALL_NVIDIA)
        self.assertNotIn("GTK4_HASHES", INSTALL_NVIDIA)
        self.assertNotIn("Missing GTK4 fix payload", INSTALL_NVIDIA)

    def test_runtime_tty_motd_files_untouched_identity_via_shared_lib(self):
        """fix/bazzite-ification (2026-12-25): image identity IS now regenerated
        (guarded, via the shared lib tessel_image_identity) — superseding the
        earlier metadata deferral for the identifying fields only — while the
        TTY/MOTD runtime files remain untouched."""
        runtime = INSTALL_NVIDIA + "\n" + CONTAINERFILE_NVIDIA
        for forbidden in (
            "/etc/issue",
            "/etc/motd",
            "/usr/lib/motd",
            "ublue-motd",
            "kmsconvt",
            "getty@",
        ):
            self.assertNotIn(forbidden, runtime)
        # Identity regeneration happens through the shared library call.
        self.assertIn('tessel_image_identity "nvidia-open" "$built_commit"', runtime)
        self.assertIn("tessel_image_identity() {", LIB)
        self.assertIn("<<'PYIDENTITY'", LIB)
        # The installer itself only READS the base metadata JSON (evidence);
        # comment lines are exempt.
        for line in INSTALL_NVIDIA.splitlines():
            if "image-info.json" in line and not line.strip().startswith("#"):
                self.assertTrue(
                    any(read in line for read in ("[[ -f ", "log ", "sha256sum ")),
                    f"unexpected image-info operation: {line}",
                )

    def test_fish_guarded_transform(self):
        self.assertIn("PYUSERADD", INSTALL_NVIDIA)
        self.assertIn("SHELL=/usr/bin/fish", INSTALL_NVIDIA)
        self.assertIn("rpm -q fish", INSTALL_NVIDIA)
        self.assertIn("grep -qxF '/usr/bin/fish' /etc/shells", INSTALL_NVIDIA)

    def test_no_live_account_commands(self):
        for line in INSTALL_NVIDIA.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for command in ("useradd", "usermod", "chsh"):
                self.assertFalse(
                    stripped.startswith(command + " ") or stripped == command,
                    f"unexpected live account command: {line}",
                )

    def test_fish_transform_byte_preservation(self):
        original = (
            "# useradd defaults file\n"
            "GROUP=100\n"
            "HOME=/var/home\n"
            "INACTIVE=-1\n"
            "EXPIRE=\n"
            "SHELL=/bin/bash\n"
            "SKEL=/etc/skel\n"
            "CREATE_MAIL_SPOOL=yes\n"
        )
        with tempfile.TemporaryDirectory() as temp:
            useradd = Path(temp) / "useradd"
            useradd.write_text(original)
            subprocess.run(
                [sys.executable, "-c", embedded_python("PYUSERADD"), str(useradd)],
                check=True,
            )
            expected = original.replace("SHELL=/bin/bash\n", "SHELL=/usr/bin/fish\n")
            self.assertEqual(useradd.read_text(), expected)

    def test_fish_transform_rejects_unexpected_layout(self):
        for name, content in (
            ("missing", "GROUP=100\nHOME=/var/home\n"),
            ("duplicate", "SHELL=/bin/bash\nSHELL=/bin/bash\n"),
            ("other-shell", "SHELL=/bin/zsh\n"),
        ):
            with self.subTest(case=name), tempfile.TemporaryDirectory() as temp:
                useradd = Path(temp) / "useradd"
                useradd.write_text(content)
                result = subprocess.run(
                    [sys.executable, "-c", embedded_python("PYUSERADD"), str(useradd)],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(useradd.read_text(), content)


class NvidiaVisualInheritanceTests(unittest.TestCase):
    """Execute the real visual block against a disposable fixture /usr tree."""

    def _fixture(self, root):
        for rel in VISUAL_PAYLOADS:
            relative = rel.removeprefix("system_files/nvidia-open/")
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((ROOT / rel).read_bytes())

        artwork = root / "usr/share/wallpapers/convergence.jxl"
        artwork.parent.mkdir(parents=True, exist_ok=True)
        artwork.write_bytes(b"host-independent artwork fixture\n")
        (root / "usr/share/backgrounds").mkdir(parents=True, exist_ok=True)

        block = visual_install_block().replace("/usr/", f"{root}/usr/")
        block = block.replace(f"file://{root}/usr/", "file:///usr/")
        block = block.replace(DX_CONVERGENCE_SHA256, sha256(artwork))
        return block, artwork

    def _run_block(self, block):
        return subprocess.run(
            ["bash", "-c", "set -Eeuo pipefail\nlog() { :; }\n" + block],
            capture_output=True,
            text=True,
        )

    def test_creates_both_links_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            block, artwork = self._fixture(root)
            result = self._run_block(block)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            for name in ("default.jxl", "default-dark.jxl"):
                target = root / "usr/share/backgrounds" / name
                self.assertTrue(target.is_symlink())
                self.assertEqual(os.readlink(target), str(artwork))
            repeated = self._run_block(block)
            self.assertEqual(repeated.returncode, 0, repeated.stdout + repeated.stderr)

    def test_missing_any_payload_fails(self):
        for rel in VISUAL_PAYLOADS:
            with self.subTest(payload=rel), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                block, _ = self._fixture(root)
                relative = rel.removeprefix("system_files/nvidia-open/")
                (root / relative).unlink()
                result = self._run_block(block)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Missing visual payload", result.stderr)

    def test_checksum_drift_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            block, _ = self._fixture(root)
            greeting = root / "usr/share/fish/vendor_functions.d/fish_greeting.fish"
            greeting.write_bytes(greeting.read_bytes() + b"# unexpected drift\n")
            result = self._run_block(block)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("fish_greeting.fish", result.stdout + result.stderr)

    def test_legacy_wallpaper_plugin_key_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            block, _ = self._fixture(root)
            defaults = root / "usr/lib/plasmalogin/defaults.conf"
            defaults.write_text(
                defaults.read_text().replace(
                    "WallpaperPluginId=org.kde.image",
                    "WallpaperPluginId=org.kde.image\nWallpaperPlugin=org.kde.image",
                )
            )
            block = block.replace(PLASMALOGIN_DEFAULTS_SHA256, sha256(defaults))
            result = self._run_block(block)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unexpected legacy plasmalogin WallpaperPlugin key", result.stderr)

    def test_unexpected_existing_wallpaper_target_is_preserved(self):
        for kind in ("file", "symlink"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                block, _ = self._fixture(root)
                target = root / "usr/share/backgrounds/default.jxl"
                target.parent.mkdir(parents=True, exist_ok=True)
                if kind == "file":
                    target.write_bytes(b"do not overwrite\n")
                else:
                    target.symlink_to("/unexpected/wallpaper.jxl")
                result = self._run_block(block)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unexpected existing wallpaper target", result.stderr)
                if kind == "file":
                    self.assertEqual(target.read_bytes(), b"do not overwrite\n")
                else:
                    self.assertEqual(os.readlink(target), "/unexpected/wallpaper.jxl")


class NvidiaAssetTests(unittest.TestCase):
    def test_dock_icon_hashes(self):
        icons = ROOT / "system_files/nvidia-open/usr/share/tessel/dock/icons"
        for name in ("tessel-dock-app-menu.svg", "tessel-dock-app-menu-on-light.svg"):
            with self.subTest(icon=name):
                path = icons / name
                self.assertTrue(path.is_file())
                self.assertEqual(sha256(path), BAZZITE_MARK_SHA256)

    def test_logo_png_hash(self):
        logo = ROOT / "repo_content/nvidia-open/logo.png"
        self.assertTrue(logo.is_file())
        self.assertEqual(sha256(logo), BAZZITE_LOGO_PNG_SHA256)
        self.assertLess(logo.stat().st_size, 2 * 1024 * 1024)

    def test_visual_payload_hashes(self):
        for rel, expected in VISUAL_PAYLOADS.items():
            with self.subTest(payload=rel):
                path = ROOT / rel
                self.assertTrue(path.is_file())
                self.assertEqual(sha256(path), expected)
                self.assertIn(expected, INSTALL_NVIDIA)

    def test_plasmalogin_defaults_exact_content(self):
        path = ROOT / "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf"
        expected = (
            "[Greeter]\n"
            "WallpaperPluginId=org.kde.image\n"
            "\n"
            "[Greeter][Wallpaper][org.kde.image][General]\n"
            "Image=file:///usr/share/wallpapers/convergence.jxl\n"
            "PreviewImage=file:///usr/share/wallpapers/convergence.jxl\n"
        )
        self.assertEqual(path.read_text(), expected)
        self.assertNotIn("\nWallpaperPlugin=", path.read_text())


class NvidiaSharedGtk4FixTests(unittest.TestCase):
    """The NVIDIA variant inherits the shared GTK4 fix (wiring checks; the
    functional PYENVIRONMENT matrix lives in tests/test_variants.py)."""

    def test_shared_payloads_exist_with_lib_pinned_hashes(self):
        for rel in (GTK4_ENV_CONF_REL, GTK4_COLORS_CSS_REL):
            with self.subTest(payload=rel):
                path = ROOT / rel
                self.assertTrue(path.is_file())
                self.assertIn(sha256(path), LIB)

    def test_env_conf_directive_exact(self):
        text = (ROOT / GTK4_ENV_CONF_REL).read_text()
        directives = [l for l in text.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(directives, [GTK4_DISABLE_LINE])

    def test_protocol_matches_graphics_override(self):
        import re
        patch = (SHARED_PATCH_DIR / "core-graphics-override.patch").read_text()
        match = re.search(r'GTK_BACKGROUND_EFFECT_PROTOCOL:\s*&str\s*=\s*"([^"]+)"', patch)
        self.assertIsNotNone(match)
        self.assertEqual(match.group(1), GTK4_PROTOCOL)
        self.assertIn(GTK4_DISABLE_LINE, (ROOT / GTK4_ENV_CONF_REL).read_text())

    def test_installer_calls_shared_fix(self):
        self.assertIn("tessel_gtk4_background_effects_fix", INSTALL_NVIDIA)
        self.assertIn("tessel_gtk4_background_effects_fix() {", LIB)


class NvidiaVariantTests(unittest.TestCase):
    def setUp(self):
        self.variant = json.loads((ROOT / "variants/nvidia-open.json").read_text())

    def test_variant_identity_and_pins(self):
        self.assertEqual(self.variant["variant"], "nvidia-open")
        self.assertEqual(self.variant["base_image"], NVIDIA_BASE_PIN)
        self.assertEqual(self.variant["base_image_status"], "pinned-verified")
        self.assertEqual(self.variant["tessel_ref"], TESSEL_PIN)
        self.assertEqual(self.variant["containerfile"], "Containerfile.nvidia-open")
        self.assertEqual(self.variant["installer"], "scripts/install-tessel-nvidia-open.sh")
        self.assertEqual(self.variant["workflow"], ".github/workflows/build-nvidia-open.yml")

    def test_gaming_policy_suppressed(self):
        self.assertEqual(
            self.variant["gaming_policy"],
            "suppressed-per-user-request-base-unchanged",
        )
        self.assertTrue(self.variant["desktop_only"])
        self.assertFalse(self.variant["hardwareValidated"])

    def test_allowlist_excludes_gtk4_and_shared_trees(self):
        allowlist = self.variant["system_files_allowlist"]
        self.assertIn("system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf", allowlist)
        self.assertIn("system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_greeting.fish", allowlist)
        self.assertIn("system_files/nvidia-open/usr/share/fish/vendor_functions.d/fish_prompt.fish", allowlist)
        for rel in allowlist:
            self.assertTrue(rel.startswith("system_files/nvidia-open/"), rel)
            self.assertNotIn("environment.d", rel)
            self.assertNotIn("colors.css", rel)
        self.assertNotIn("system_files/nvidia-open/usr/share/fish/vendor_functions.d/", allowlist)
        self.assertNotIn("system_files/usr/", allowlist)

    def test_shared_payloads_declared(self):
        self.assertEqual(
            sorted(self.variant["shared_payloads"]),
            sorted([
                GTK4_ENV_CONF_REL,
                GTK4_COLORS_CSS_REL,
                # fix/bazzite-ification rebrand (2026-12-25): shared
                # default-wallpapers override (dangling branding entry dropped).
                "system_files/etc/tessel/default-wallpapers",
                # fix/bazzite-ification (2026-12-25): shared just recipes +
                # verify pins (ujust tessel-about / tessel-verify / tessel-motd).
                "system_files/usr/share/ublue-os/just/60-custom.just",
                "system_files/usr/share/tessel/tessel-verify-pins.txt",
            ]),
        )

    def test_open_gates_declared(self):
        gates = self.variant["open_gates"]
        self.assertTrue(gates)
        joined = "\n".join(gates)
        for key in ("licensing", "chunkah", "plasmalogin", "gamemode-suppression", "desktop-hardware-validation"):
            self.assertIn(key, joined)


class NvidiaWorkflowTests(unittest.TestCase):
    def test_pull_request_trigger_with_nvidia_paths(self):
        self.assertIn("pull_request:", WORKFLOW)
        for path in (
            "Containerfile.nvidia-open",
            "scripts/install-tessel-nvidia-open.sh",
            "variants/nvidia-open.json",
            "system_files/nvidia-open/**",
            "scripts/patches/nvidia-open/**",
            "repo_content/nvidia-open/**",
        ):
            self.assertIn(path, WORKFLOW)

    def test_main_push_and_pr_verification(self):
        wf = yaml.safe_load(WORKFLOW)
        self.assertEqual((wf.get(True) or wf["on"])["push"], {"branches": ["main"]})
        verify = next(step for step in wf["jobs"]["verify"]["steps"]
                      if step.get("name", "").startswith("Verify pinned base image"))
        self.assertEqual(verify["if"], "github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && github.ref == 'refs/heads/main')")
        self.assertIn("cosign verify --new-bundle-format=false --key keys/bazzite-cosign.pub", verify["run"])

    def test_scope_guard_uses_nvidia_scope(self):
        self.assertIn('VARIANT: "nvidia-open"', WORKFLOW)
        self.assertIn('check-scope.py "$VARIANT"', WORKFLOW)
        self.assertIn("scripts/check-scope.py", WORKFLOW)
        self.assertIn("git merge-base HEAD", WORKFLOW)
        self.assertIn('git diff --name-only "$base_sha"', WORKFLOW)
        self.assertIn("fetch-depth: 0", WORKFLOW)

    def test_base_pin_and_tessel_ref_pinned(self):
        self.assertIn(NVIDIA_BASE_PIN, WORKFLOW)
        self.assertIn(f'TESSEL_REF: "{TESSEL_PIN}"', WORKFLOW)
        self.assertNotIn("inputs.tessel_ref", WORKFLOW)
        wf = yaml.safe_load(WORKFLOW)
        self.assertEqual(wf["env"]["TESSEL_REF"], TESSEL_PIN)
        self.assertEqual(wf["env"]["BASE_IMAGE"], NVIDIA_BASE_PIN)

    def test_rpm_artifact_consumed_not_rebuilt(self):
        self.assertIn("tessel-nvidia-open-f45-rpms", WORKFLOW)
        self.assertIn("run-id:", WORKFLOW)
        self.assertIn("build-shared-rpms.yml", WORKFLOW)
        self.assertNotIn("registry.fedoraproject.org/fedora:45", WORKFLOW)
        wf = yaml.safe_load(WORKFLOW)
        self.assertNotIn("rpms", wf.get("jobs", {}))

    def test_automatic_and_manual_artifact_provenance(self):
        wf = yaml.safe_load(WORKFLOW)
        steps = wf["jobs"]["image"]["steps"]
        same_run = next(step for step in steps if step.get("name", "").startswith("Download same-run RPM artifact"))
        manual = next(step for step in steps if step.get("name", "").startswith("Download RPM artifact built once"))
        self.assertEqual(same_run["if"], "github.event_name == 'push' && github.ref == 'refs/heads/main'")
        self.assertEqual(same_run["with"], {"name": "tessel-nvidia-open-f45-rpms", "path": "rpms-download"})
        self.assertEqual(manual["if"], "github.event_name == 'workflow_dispatch'")
        self.assertEqual(manual["with"]["run-id"], "${{ inputs.rpm_run_id }}")
        provenance = next(step["run"] for step in steps if step.get("name", "").startswith("Verify artifact provenance"))
        for check in ('.head_repository.full_name == $repo', '.repository.full_name == $repo',
                      '.head_sha == $sha', '.path == $path and .event == "push"',
                      '.head_branch == "main"', '.path == ".github/workflows/build-shared-rpms.yml"',
                      '.event == "workflow_dispatch"', '.status == "completed" and .conclusion == "success"',
                      'sha256sum --strict -c SHA256SUMS', 'builder-blobs.txt', 'patch-inputs.sha256'):
            self.assertIn(check, provenance)

    def test_experimental_gate_accepts_only_exact_reviewed_descriptions(self):
        wf = yaml.safe_load(WORKFLOW)
        step = next(s for s in wf["jobs"]["image"]["steps"]
                    if s.get("name", "").startswith("Experimental publication gate"))
        config = json.loads((ROOT / "variants/nvidia-open.json").read_text())
        gates = config["open_gates"]
        cases = (
            (gates, True),
            (gates[1:], True),
            ([], True),
            (gates + ["new-gate: review required"], False),
            ([gates[0] + " changed", *gates[1:]], False),
            ({"unexpected": "structure"}, False),
        )
        with tempfile.TemporaryDirectory() as tmp:
            variants = Path(tmp) / "variants"
            variants.mkdir()
            for candidate, expected in cases:
                with self.subTest(candidate=candidate):
                    (variants / "nvidia-open.json").write_text(json.dumps({"open_gates": candidate}))
                    result = subprocess.run(["bash", "-c", step["run"]], cwd=tmp,
                                            env=dict(os.environ, VARIANT="nvidia-open"),
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode == 0, expected, result.stderr)

    def test_experimental_publish_rechunks_and_checks_license(self):
        wf = yaml.safe_load(WORKFLOW)
        steps = wf["jobs"]["image"]["steps"]
        build = next(s["run"] for s in steps if s.get("name", "").startswith("Build and validate"))
        rechunk = next(s["run"] for s in steps if s.get("name", "").startswith("Rechunk"))
        self.assertIn("org.opencontainers.image.licenses=Apache-2.0 AND GPL-3.0-or-later", build)
        self.assertIn('."org.opencontainers.image.licenses" == "Apache-2.0 AND GPL-3.0-or-later"', rechunk)
        self.assertIn('(has("rpmostree.inputhash") | not)', rechunk)
        self.assertIn('container lint', rechunk)

    def test_publish_gated(self):
        self.assertIn("inputs.publish == 'yes'", WORKFLOW)
        self.assertIn("--require-publishable", WORKFLOW)
        self.assertIn("cosign verify --new-bundle-format=false --key keys/bazzite-cosign.pub", WORKFLOW)

    def test_no_ungated_push(self):
        import re
        wf = yaml.safe_load(WORKFLOW)
        for job_name, job in wf["jobs"].items():
            for step in job.get("steps", []):
                run = step.get("run", "")
                if any(m in run for m in ("podman push", "cosign sign", "skopeo copy")):
                    with self.subTest(job=job_name, step=step.get("name")):
                        self.assertEqual(step.get("if"), "github.ref == 'refs/heads/main' && (github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && (inputs.publish == 'experimental' || inputs.publish == 'yes')))")

    def test_pinned_actions(self):
        import re
        for uses in re.findall(r"uses: (\S+)", WORKFLOW):
            if uses == "./.github/workflows/build-shared-rpms.yml":
                # Local reusable workflow is taken from the same commit.
                continue
            self.assertRegex(uses, r"@[0-9a-f]{40}$", f"unpinned action: {uses}")

    def test_context_assembly_config_driven(self):
        self.assertIn(".system_files_allowlist[], .shared_payloads[]", WORKFLOW)
        self.assertIn("scripts/lib/tessel-common.sh", WORKFLOW)
        self.assertIn("expected_context_count=$((rpm_count + 9 + payload_count))", WORKFLOW)

    def test_image_job_verifies_shared_gtk4_fix_in_image(self):
        self.assertIn("GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1", WORKFLOW)
        self.assertIn("/etc/environment.d/90-tessel-gtk4-background-effects.conf", WORKFLOW)


class NvidiaDocsTests(unittest.TestCase):
    def test_provenance_and_corrections_documented(self):
        docs = (ROOT / "docs/NVIDIA-OPEN.md").read_text()
        for commit in (
            "b42cdec64f91b8218ff710724099cce6245805e0",
            "7f9bea07279444adb1d084a949a4a88a8711dbc2",
            "74977cb6d2c004e30ceff121f26f059ced39dff9",
            "b6b379c1baf203262105732b28c4eb2ce15eb7a3",
        ):
            self.assertIn(commit, docs)
        self.assertIn("WallpaperPluginId=org.kde.image", docs)
        self.assertIn(TESSEL_PIN, docs)
        self.assertIn(NVIDIA_BASE_PIN, docs)

    def test_shared_fix_and_variant_matrix_documented(self):
        docs = (ROOT / "docs/NVIDIA-OPEN.md").read_text()
        self.assertIn("scripts/lib/tessel-common.sh", docs)
        self.assertIn("system_files/etc/", docs)
        self.assertIn("docs/VARIANTS.md", docs)
        self.assertIn("suppressed-per-user-request-base-unchanged", docs)

    def test_tty_motd_deferrals_documented(self):
        docs = (ROOT / "docs/NVIDIA-OPEN.md").read_text()
        for text in (
            "/etc/issue",
            "/etc/motd",
            "ublue-motd",
            "image-info.json",
            "deferred",
        ):
            self.assertIn(text, docs)


if __name__ == "__main__":
    unittest.main()
