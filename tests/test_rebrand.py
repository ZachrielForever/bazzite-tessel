"""Static fail-closed checks for the fix/bazzite-ification visible rebrand.

User-approved 2026-12-25 ("Visible rebrand only"): the embedded Nobara mark
SVG assets in tessel-dock / tessel-settings / tessel-welcome are replaced with
the Bazzite logo via the reviewed scripts/patches mechanism, and the dangling
branding entry in the default-wallpaper candidate list is dropped via a shared
/etc/tessel/default-wallpapers override. Internal D-Bus names, unrelated code
comments, docs, fastfetch strings and the mimeapps.list comment are
deliberately NOT touched (allowed-internal list, see the branch report).

fix3 (user-approved 2026-12-25): both dock bar variants and the settings/
welcome layout marks default to the COLORED Bazzite logo (blue->purple
gradient), and the convergence cube PNG becomes the first default-wallpaper
entry with Tessel Slate as fallback.

Behavioral proof that the patches apply to the exact pinned sources and
produce the validated post-patch hashes lives in
tests/test_background_effect_patches.py (SourceApplicabilityTests, run with
TESSEL_SOURCE_REPO set); the built-binary string checks run post-build against
the image (see docs/TESTING.md and the build report).
"""

import json
import re
import stat
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHARED_PATCH_DIR = ROOT / "scripts/patches/background-effects"
DOCK_PATCH = SHARED_PATCH_DIR / "rebrand-dock-mark.patch"
LAYOUT_PATCH = SHARED_PATCH_DIR / "rebrand-layout-marks.patch"
WALLPAPERS = ROOT / "system_files/etc/tessel/default-wallpapers"
CONTAINERFILE_AMD = (ROOT / "Containerfile.amd").read_text()
CONTAINERFILE_NVIDIA = (ROOT / "Containerfile.nvidia-open").read_text()

# The old mark's ink colors (dark-bar pair and light-bar pair). None of them
# may survive in the rebranded assets.
OLD_MARK_COLORS = ("#6876f2", "#5cc6f2", "#2e37ad", "#128cc0")


def patch_lines(path, prefix):
    """Lines of a unified diff carrying the given marker ('+' or '-')."""
    return [
        line[1:]
        for line in path.read_text().splitlines()
        if line.startswith(prefix) and not line.startswith(prefix * 3)
    ]


def patch_section_added_lines(path, file_suffix):
    """Added ('+') lines of one file section of a multi-file unified diff."""
    lines = path.read_text().splitlines()
    start = next(
        i for i, line in enumerate(lines)
        if line.startswith("diff --git ") and line.endswith(f" b/{file_suffix}")
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("diff --git ")),
        len(lines),
    )
    return [
        line[1:]
        for line in lines[start:end]
        if line.startswith("+") and not line.startswith("+++")
    ]


class RebrandPatchContentTests(unittest.TestCase):
    """The rebrand patches remove the old mark and add the Bazzite logo."""

    def test_dock_patch_replaces_both_mark_assets_and_comment(self):
        text = DOCK_PATCH.read_text()
        touched = set(re.findall(r"^diff --git a/(.*?) b/", text, re.M))
        self.assertEqual(
            touched,
            {
                "components/dock/src/app/tessel-dock-app-menu.svg",
                "components/dock/src/app/tessel-dock-app-menu-on-light.svg",
                "components/dock/src/ui/surface/groups.rs",
            },
        )

    def test_layout_patch_touches_exactly_the_six_layout_mockups(self):
        text = LAYOUT_PATCH.read_text()
        touched = set(re.findall(r"^diff --git a/(.*?) b/", text, re.M))
        self.assertEqual(
            touched,
            {
                f"components/settings/desktop/layouts/{name}.svg"
                for name in ("gnome", "gnome-ubuntu", "kde", "mac", "tessel", "win")
            },
        )

    def test_removed_lines_carry_the_old_mark(self):
        """Proof the patch actually removes the Nobara mark assets."""
        for patch in (DOCK_PATCH, LAYOUT_PATCH):
            with self.subTest(patch=patch.name):
                removed = "\n".join(patch_lines(patch, "-")).lower()
                self.assertIn("nobara", removed)

    def test_added_lines_carry_no_nobara_reference(self):
        """The rebranded assets must not reintroduce the old branding."""
        for patch in (DOCK_PATCH, LAYOUT_PATCH):
            with self.subTest(patch=patch.name):
                added = "\n".join(patch_lines(patch, "+")).lower()
                self.assertNotIn("nobara", added)
                self.assertNotIn("penguin", added)
                self.assertNotIn("tanzanite", added)
                self.assertNotIn("zircon", added)

    def test_added_lines_carry_no_old_mark_colors(self):
        for patch in (DOCK_PATCH, LAYOUT_PATCH):
            with self.subTest(patch=patch.name):
                added = "\n".join(patch_lines(patch, "+")).lower()
                for color in OLD_MARK_COLORS:
                    self.assertNotIn(color, added)

    def test_added_lines_reference_the_bazzite_logo(self):
        dock_added = "\n".join(patch_lines(DOCK_PATCH, "+"))
        # fix3 (user-approved 2026-12-25): BOTH bar variants default to the
        # colored logo (blue->purple gradient with white cube marks), sourced
        # from the base image's bazzite-logo.svg; the white variant is no
        # longer referenced by the dock patch.
        self.assertIn("bazzite-logo.svg", dock_added)
        self.assertNotIn("bazzite-logo-white.svg", dock_added)
        self.assertIn("#0047AB", dock_added)
        self.assertIn("#8A2BE2", dock_added)
        self.assertIn("paint0_linear_1016_105", dock_added)
        self.assertIn('fill="url(#paint0_linear_1016_105)"', dock_added)
        self.assertIn('fill="white"', dock_added)  # the cube marks stay white
        layout_added = "\n".join(patch_lines(LAYOUT_PATCH, "+"))
        # fix3: the layout mockup marks carry the same colored default.
        self.assertIn("#0047AB", layout_added)
        self.assertIn("paint0_linear_1016_105", layout_added)
        self.assertIn('fill="white"', layout_added)
        # The layout mockups keep their outer transforms; the logo is scaled
        # into the old mark box by an inner transform.
        self.assertIn("scale(0.4128)", layout_added)

    def test_dark_bar_asset_carries_the_colored_gradient(self):
        """fix3: the DARK-bar dock asset (what the default dark dock shows)
        must contain the colored gradient, not the white variant."""
        dark = patch_section_added_lines(DOCK_PATCH, "components/dock/src/app/tessel-dock-app-menu.svg")
        light = patch_section_added_lines(
            DOCK_PATCH, "components/dock/src/app/tessel-dock-app-menu-on-light.svg"
        )
        dark_text = "\n".join(dark)
        self.assertIn("#0047AB", dark_text)
        self.assertIn("#8A2BE2", dark_text)
        self.assertIn('fill="url(#paint0_linear_1016_105)"', dark_text)
        self.assertIn("<linearGradient", dark_text)
        self.assertNotIn("bazzite-logo-white.svg", dark_text)
        # Both bar variants now carry the same colored artwork: every added
        # non-comment line is identical between the two sections.
        def artwork(lines):
            return [l for l in lines if not l.lstrip().startswith("<!--") and "-->" not in l and not l.strip().startswith("image's") and not l.strip().startswith("tenth of")]
        self.assertEqual(artwork(dark), artwork(light))

    def test_groups_rs_comment_updated(self):
        added = "\n".join(patch_lines(DOCK_PATCH, "+"))
        self.assertIn("the Bazzite logo", added)
        removed = "\n".join(patch_lines(DOCK_PATCH, "-"))
        self.assertIn("the Nobara mark", removed)


class DefaultWallpapersOverrideTests(unittest.TestCase):
    """The shared /etc/tessel/default-wallpapers override payload."""

    def test_payload_exists_world_readable(self):
        self.assertTrue(WALLPAPERS.is_file())
        mode = stat.S_IMODE(WALLPAPERS.stat().st_mode)
        self.assertEqual(mode, 0o644, "the login screen reads this file")

    def test_zero_nobara_references(self):
        text = WALLPAPERS.read_text().lower()
        self.assertNotIn("nobara", text)

    def test_convergence_first_slate_fallback(self):
        """fix3 (user-approved 2026-12-25): the Bazzite convergence cube is the
        default wallpaper; Tessel Slate stays as the fallback entry."""
        candidates = [
            line.strip()
            for line in WALLPAPERS.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        ]
        self.assertEqual(
            candidates,
            [
                "/usr/share/wallpapers/convergence.png",
                "/usr/share/wallpapers/tessel/slate-3840x2160.png",
            ],
        )

    def test_drop_is_documented(self):
        text = WALLPAPERS.read_text()
        self.assertIn("override", text.lower())
        self.assertIn("dangling", text.lower())

    def test_new_default_is_documented(self):
        """fix3: the comment block documents the user-approved cube default
        and the base-pin evidence, without naming the dropped entry."""
        text = WALLPAPERS.read_text()
        self.assertIn("convergence", text.lower())
        self.assertIn("user-approved", text.lower())
        self.assertIn("f70cbb04cdf69389063ef492c1cacfc8cfab58e01b7c4b0658bdf1a10c203284", text)

    def test_declared_and_copied_in_both_variants(self):
        rel = "system_files/etc/tessel/default-wallpapers"
        dest = "/etc/tessel/default-wallpapers"
        for name, containerfile in (("amd", CONTAINERFILE_AMD), ("nvidia-open", CONTAINERFILE_NVIDIA)):
            with self.subTest(variant=name):
                self.assertIn(f"COPY {rel} {dest}", containerfile)
                config = json.loads((ROOT / "variants" / f"{name}.json").read_text())
                self.assertIn(rel, config["shared_payloads"])

    def test_pinned_in_verify_pins(self):
        import hashlib

        digest = hashlib.sha256(WALLPAPERS.read_bytes()).hexdigest()
        pins = (ROOT / "system_files/usr/share/tessel/tessel-verify-pins.txt").read_text()
        self.assertIn(f"{digest}  etc/tessel/default-wallpapers", pins)
        # fix3: the new default wallpaper artwork is pinned too (base-file pin,
        # probe-verified against the pinned base image).
        self.assertIn("usr/share/wallpapers/convergence.png", pins)


class RebrandComponentConfigTests(unittest.TestCase):
    """The shared components.json wires the rebrand into the patch mechanism."""

    def setUp(self):
        self.config = json.loads((SHARED_PATCH_DIR / "components.json").read_text())["components"]

    def test_dock_gains_the_mark_patch(self):
        self.assertEqual(
            self.config["dock"]["patches"],
            [
                "core-graphics-override.patch",
                "dock-background-effect-startup.patch",
                "rebrand-dock-mark.patch",
            ],
        )

    def test_settings_and_welcome_components(self):
        for component, commit in (
            ("settings", "349964dc9e1c5d4555db50162e9d4cdd33237409"),
            ("welcome", "d55392dbbc8ee684247bb1057a978ce1654c7b96"),
        ):
            with self.subTest(component=component):
                entry = self.config[component]
                self.assertEqual(entry["spec"], f"tessel-{component}.spec")
                self.assertEqual(entry["commit"], commit)
                self.assertEqual(entry["patches"], ["rebrand-layout-marks.patch"])
                self.assertEqual(entry["validated"], f"validated-{component}.sha256")
                self.assertEqual(entry["release_suffix"], ".bazzite1")

    def test_validated_manifests_cover_the_rebrand_files(self):
        dock_validated = (SHARED_PATCH_DIR / "validated-dock.sha256").read_text()
        for rel in (
            "components/dock/src/app/tessel-dock-app-menu.svg",
            "components/dock/src/app/tessel-dock-app-menu-on-light.svg",
            "components/dock/src/ui/surface/groups.rs",
        ):
            self.assertIn(rel, dock_validated)
        for component in ("settings", "welcome"):
            content = (SHARED_PATCH_DIR / f"validated-{component}.sha256").read_text()
            for name in ("gnome", "gnome-ubuntu", "kde", "mac", "tessel", "win"):
                self.assertIn(f"components/settings/desktop/layouts/{name}.svg", content)


if __name__ == "__main__":
    unittest.main()
