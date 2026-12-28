"""AMD variant fixture tests (variant matrix).

Evolved from the original single-variant tests/test_integration.py: the Deck
installer became scripts/install-tessel-amd.sh and the gaming-track payloads
moved to system_files/amd/. All original fixture coverage is preserved
(PYCONF/PYSESSION/PYACCOUNTS transforms, the return-to-gamemode bridge), plus
AMD variant-matrix checks (variant config, Containerfile.amd, gaming-track
fail-loud gates, patch overlay, workflow guards).

No RPM transactions, systemd changes, compositor signals, or rebases occur.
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
import time
import tomllib
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
INSTALL = (ROOT / "scripts/install-tessel-amd.sh").read_text()
BRIDGE = (ROOT / "system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode").read_text()
CONTAINERFILE = (ROOT / "Containerfile.amd").read_text()
WRAPPER = (ROOT / "scripts/build-rpms-amd.sh").read_text()
WORKFLOW = (ROOT / ".github/workflows/build-amd.yml").read_text()
AMD_PATCH_DIR = ROOT / "scripts/patches/amd"
SHARED_PATCH_DIR = ROOT / "scripts/patches/background-effects"

TESSEL_PIN = "5d36a30686be00f3404bf004bde354a5a0107844"


def embedded_python(marker, source=INSTALL):
    return source.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker, 1)[0]


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class AmdIntegrationFixtures(unittest.TestCase):
    """Original integration fixtures, now against the AMD variant installer."""

    def _run_pyconf(self, text, fallback="plasma.desktop"):
        """Execute the real PYCONF block against a temp platform.toml."""
        with tempfile.TemporaryDirectory() as temp:
            platform = Path(temp) / "platform.toml"
            platform.write_text(text)
            result = subprocess.run(
                [sys.executable, "-c", embedded_python("PYCONF"), str(platform), fallback],
                capture_output=True,
                text=True,
            )
            return result, platform.read_text()

    def test_platform_default_preserves_other_settings(self):
        for fallback in ("plasma.desktop", "gnome.desktop"):
            with self.subTest(fallback=fallback), tempfile.TemporaryDirectory() as temp:
                platform = Path(temp) / "platform.toml"
                platform.write_text(
                    '[session]\ndesktop = "' + fallback + '"\n'
                    '[scx]\nscx_service = "scx_loader.service"\n'
                )
                subprocess.run(
                    [sys.executable, "-c", embedded_python("PYCONF"), str(platform), fallback],
                    check=True,
                )
                result = tomllib.loads(platform.read_text())
                self.assertEqual(result["session"]["desktop"], "tessel.desktop")
                self.assertEqual(result["scx"]["scx_service"], "scx_loader.service")

    def test_pyconf_case1a_section_present_without_desktop_key(self):
        """Case 1a: [session] exists without desktop -> key inserted in-section."""
        original = '[session]\nfoo = "bar"\n[scx]\nscx_service = "scx_loader.service"\n'
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        # targeted addition only: key inserted immediately after the header line
        self.assertEqual(
            final,
            '[session]\ndesktop = "tessel.desktop"\nfoo = "bar"\n'
            '[scx]\nscx_service = "scx_loader.service"\n',
        )
        data = tomllib.loads(final)
        self.assertEqual(data["session"]["desktop"], "tessel.desktop")
        self.assertEqual(data["session"]["foo"], "bar")
        self.assertEqual(data["scx"]["scx_service"], "scx_loader.service")

    def test_pyconf_case1b_section_absent_appended_at_end(self):
        """Case 1b: no [session] section -> new section appended at end of file."""
        original = '[fan_control]\nsystemd = "jupiter-fan-control.service"\n'
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            final,
            '[fan_control]\nsystemd = "jupiter-fan-control.service"\n'
            '[session]\ndesktop = "tessel.desktop"\n',
        )
        data = tomllib.loads(final)
        self.assertEqual(data["session"]["desktop"], "tessel.desktop")
        self.assertEqual(data["fan_control"]["systemd"], "jupiter-fan-control.service")

    def test_pyconf_case1b_no_trailing_newline(self):
        """Case 1b edge: file without trailing newline still appends cleanly."""
        original = '[fan_control]\nsystemd = "jupiter-fan-control.service"'
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            final,
            '[fan_control]\nsystemd = "jupiter-fan-control.service"\n'
            '[session]\ndesktop = "tessel.desktop"\n',
        )
        self.assertEqual(tomllib.loads(final)["session"]["desktop"], "tessel.desktop")

    def test_pyconf_case1b_matches_real_package_file_shape(self):
        """Case 1b against the actual steamos-manager package file shape."""
        original = (
            '[factory_reset.all]\nscript  = "/usr/bin/steamos-reset-tool"\n'
            'script_args = ["factory-reset", "--reset-all"]\n'
            '[update_bios]\nscript = "/usr/bin/jupiter-biosupdate"\n'
            'script_args = ["--auto"]\n'
            '[fan_control]\nsystemd = "jupiter-fan-control.service"\n'
        )
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = tomllib.loads(final)
        self.assertEqual(data["session"]["desktop"], "tessel.desktop")
        # every pre-existing setting preserved
        self.assertEqual(data["factory_reset"]["all"]["script"], "/usr/bin/steamos-reset-tool")
        self.assertEqual(data["update_bios"]["script_args"], ["--auto"])
        self.assertEqual(data["fan_control"]["systemd"], "jupiter-fan-control.service")
        # byte-for-byte: the original text is an exact prefix of the result
        self.assertTrue(final.startswith(original))

    def test_pyconf_case2_present_fallback_replaces_exactly_one(self):
        """Case 2: desktop present with the fallback value -> guarded replace."""
        original = '[session]\ndesktop = "plasma.desktop"\n[scx]\nscx_service = "x"\n'
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            final, '[session]\ndesktop = "tessel.desktop"\n[scx]\nscx_service = "x"\n'
        )

    def test_pyconf_case3_already_tessel_idempotent_no_write(self):
        """Case 3: already tessel.desktop -> accepted, no write, logged."""
        original = '[session]\ndesktop = "tessel.desktop"\n[scx]\nscx_service = "x"\n'
        result, final = self._run_pyconf(original)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("idempotent", result.stdout)
        self.assertEqual(final, original)  # byte-identical: no write occurred

    def test_pyconf_case4_unexpected_value_fails_loud_no_write(self):
        """Case 4: any other value -> fail loud with the value, no write."""
        original = '[session]\ndesktop = "gamescope.desktop"\n[scx]\nscx_service = "x"\n'
        result, final = self._run_pyconf(original)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gamescope.desktop", result.stderr)
        self.assertIn("unexpected session.desktop value", result.stderr)
        self.assertEqual(final, original)  # byte-identical: no write occurred

    def test_pyconf_invalid_toml_fails_loud_no_write(self):
        """Invalid TOML must fail before any write (parse-before-write)."""
        original = '[session\ndesktop = "plasma.desktop"\n'
        result, final = self._run_pyconf(original)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(final, original)

    def test_bazzite_session_helpers_select_tessel(self):
        for fallback, other in (("plasma.desktop", "gnome.desktop"), ("gnome.desktop", "plasma.desktop")):
            with self.subTest(fallback=fallback), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                user_setup = root / "bazzite-user-setup"
                session_select = root / "os-session-select"
                user_setup.write_text(
                    '#!/bin/bash\n'
                    'if [[ "${BASE_IMAGE_NAME}" == "kinoite" ]]; then\n'
                    '  DEFAULT_DESKTOP_SESSION="plasma.desktop"\n'
                    'else\n'
                    '  DEFAULT_DESKTOP_SESSION="gnome.desktop"\n'
                    'fi\n'
                    'steamosctl set-default-desktop-session "${DEFAULT_DESKTOP_SESSION}"\n'
                )
                session_select.write_text(
                    '#!/bin/bash\n'
                    'if [[ "$BASE_IMAGE_NAME" == "kinoite" ]]; then\n'
                    '  desktop_session="plasma.desktop"\n'
                    'else\n'
                    '  desktop_session="gnome.desktop"\n'
                    'fi\n'
                    'steamosctl switch-to-desktop-mode "$desktop_session"\n'
                )
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        embedded_python("PYSESSION"),
                        str(user_setup),
                        str(session_select),
                        fallback,
                    ],
                    check=True,
                )
                for path, variable in (
                    (user_setup, "DEFAULT_DESKTOP_SESSION"),
                    (session_select, "desktop_session"),
                ):
                    text = path.read_text()
                    self.assertIn(f'{variable}="tessel.desktop"', text)
                    self.assertIn(f'{variable}="{other}"', text)
                    self.assertNotIn(f'{variable}="{fallback}"', text)
                    subprocess.run(["bash", "-n", str(path)], check=True)

    def test_session_helper_patch_rejects_changed_layout_without_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            user_setup = root / "bazzite-user-setup"
            session_select = root / "os-session-select"
            original_user_setup = (
                '#!/bin/bash\n'
                'DEFAULT_DESKTOP_SESSION="plasma.desktop"\n'
                'DEFAULT_DESKTOP_SESSION="gnome.desktop"\n'
            )
            original_session_select = '#!/bin/bash\ndesktop_session="gnome.desktop"\n'
            user_setup.write_text(original_user_setup)
            session_select.write_text(original_session_select)
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    embedded_python("PYSESSION"),
                    str(user_setup),
                    str(session_select),
                    "plasma.desktop",
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Unexpected desktop_session assignment", result.stderr)
            self.assertEqual(user_setup.read_text(), original_user_setup)
            self.assertEqual(session_select.read_text(), original_session_select)

    def test_vendor_account_relocation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            etc, vendor, before = root / "etc", root / "usr/lib", root / "before"
            for directory in (etc, vendor, before):
                directory.mkdir(parents=True)
            (before / "passwd").write_text("root:x:0:0:root:/root:/bin/bash\n")
            (before / "group").write_text("root:x:0:\nwheel:x:10:\n")
            (etc / "passwd").write_text(
                (before / "passwd").read_text() + "greeter:x:987:987::/:/sbin/nologin\n"
            )
            (etc / "group").write_text((before / "group").read_text() + "greeter:x:987:\n")
            (etc / "shadow").write_text("root:!:::::::\ngreeter:!:::::::\n")
            (etc / "gshadow").write_text("root:!::\nwheel:!::\ngreeter:!::\n")
            (vendor / "passwd").write_text("existing:x:999:999::/:/sbin/nologin\n")
            (vendor / "group").write_text("existing:x:999:\n")
            # Substitute the fixture paths in the production code. Nothing
            # in the host's actual account database is opened or modified.
            code = embedded_python("PYACCOUNTS").replace(
                'pathlib.Path("/etc")', f"pathlib.Path({str(etc)!r})"
            ).replace('pathlib.Path("/usr/lib")', f"pathlib.Path({str(vendor)!r})")
            subprocess.run([sys.executable, "-c", code, str(before)], check=True)
            for name in ("passwd", "group"):
                self.assertEqual((etc / name).read_text(), (before / name).read_text())
                self.assertIn("greeter", (vendor / name).read_text())
                self.assertIn("existing", (vendor / name).read_text())
            self.assertNotIn("greeter", (etc / "shadow").read_text())

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux /proc and prctl")
    def test_game_mode_bridge(self):
        # The production script deliberately rejects single-digit PIDs.
        # Ensure the disposable fixture process is beyond that range even
        # inside a tiny PID namespace.
        for _ in range(12):
            subprocess.run(["true"], check=True)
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
            # A harmless child mimics the compositor's process name. The
            # mocked exit command only records its arguments, never signals.
            process = subprocess.Popen(
                [sys.executable, "-c", 'import ctypes,time; ctypes.CDLL(None).prctl(15,b"tessel-wc",0,0,0); time.sleep(30)']
            )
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
                    "TEST_LOG": str(log),
                    "PATH": str(root) + ":" + os.environ["PATH"],
                    "NATIVE_STATUS": "0",
                }
                subprocess.run([str(helper)], env=env, check=True)
                self.assertIn("run:--user --collect --no-block", log.read_text())
                log.write_text("")
                subprocess.run([str(helper), "--switch"], env=env, check=True)
                self.assertEqual(log.read_text().splitlines(), ["native", f"exit:{process.pid}:--exit"])
                log.write_text("")
                failure = subprocess.run([str(helper), "--switch"], env={**env, "NATIVE_STATUS": "1"})
                self.assertNotEqual(failure.returncode, 0)
                self.assertEqual(log.read_text().splitlines(), ["native"])
                log.write_text("")
                wrong_pid = subprocess.run(
                    [str(helper), "--switch"], env={**env, "TESSEL_WC_PID": str(os.getpid())}
                )
                self.assertNotEqual(wrong_pid.returncode, 0)
                self.assertEqual(log.read_text(), "")
            finally:
                process.terminate()
                process.wait()


class AmdVariantConfigTests(unittest.TestCase):
    """variants/amd.json: explicit config, unknown base digest, open gates."""

    def setUp(self):
        self.config = json.loads((ROOT / "variants/amd.json").read_text())

    def test_variant_identity(self):
        self.assertEqual(self.config["variant"], "amd")
        self.assertEqual(self.config["containerfile"], "Containerfile.amd")
        self.assertEqual(self.config["installer"], "scripts/install-tessel-amd.sh")
        self.assertEqual(self.config["build_wrapper"], "scripts/build-rpms-amd.sh")
        self.assertEqual(self.config["patch_manifest"], "scripts/patches/amd")
        self.assertEqual(self.config["workflow"], ".github/workflows/build-amd.yml")
        self.assertEqual(self.config["tessel_ref"], TESSEL_PIN)
        self.assertEqual(self.config["base_desktop"], "kde")

    def test_base_image_unknown_never_fabricated(self):
        self.assertIsNone(self.config["base_image"])
        self.assertEqual(self.config["base_image_status"], "unknown-required-explicit-input")
        # No digest may appear anywhere in the AMD variant config.
        self.assertNotIn("sha256:", json.dumps(self.config))

    def test_gaming_policy_included(self):
        self.assertEqual(self.config["gaming_policy"], "included-add-gamemode-fail-loud-rest")
        self.assertFalse(self.config["desktop_only"])
        self.assertFalse(self.config["hardwareValidated"])

    def test_gaming_stack_add_declared_in_config(self):
        """The gaming-stack ADD is an explicit config declaration, not an assumption."""
        add = self.config.get("gaming_add_packages")
        self.assertIsInstance(add, dict)
        self.assertEqual(set(add), {"gamemode", "steamos-manager"})
        self.assertEqual(sorted(add["gamemode"]), ["i686", "x86_64"])
        self.assertEqual(add["steamos-manager"], ["x86_64"])
        # F45 has no separate gamemode-libs package: the i686 libraries ship
        # inside gamemode.i686 (user-approved correction 2026-12-25).
        self.assertNotIn("gamemode-libs", add)
        # The sddm DM specs were dropped by the user-approved 2026-12-25
        # plasmalogin revert (amd-sddm-handoff-diagnosis.md).
        self.assertNotIn("sddm", add)
        self.assertNotIn("sddm-wayland-plasma", add)
        self.assertEqual(self.config.get("gaming_add_repos"), {"steamos-manager": "terra"})

    def test_config_and_installer_add_sets_match_exactly(self):
        """The declared config set and the installer spec list must agree exactly."""
        add = self.config["gaming_add_packages"]
        expected_specs = sorted(
            f"{pkg}.{arch}" for pkg, arches in add.items() for arch in arches
        )
        match = re.search(r"^amd_add_specs=\(([^)]*)\)$", INSTALL, re.M)
        self.assertIsNotNone(match, "installer amd_add_specs declaration missing")
        self.assertEqual(sorted(match.group(1).split()), expected_specs)
        repos = self.config.get("gaming_add_repos", {})
        expected_terra = sorted(
            f"{pkg}.{arch}"
            for pkg, arches in add.items()
            for arch in arches
            if pkg in repos
        )
        match = re.search(r"^terra_add_specs=\(([^)]*)\)$", INSTALL, re.M)
        self.assertIsNotNone(match, "installer terra_add_specs declaration missing")
        self.assertEqual(sorted(match.group(1).split()), expected_terra)
        for repo in repos.values():
            self.assertIn(f"--enablerepo={repo}", INSTALL)

    def test_open_gates_declared(self):
        gates = self.config["open_gates"]
        self.assertTrue(gates)
        joined = "\n".join(gates)
        self.assertIn("base-image-digest", joined)
        self.assertIn("gaming-stack-presence", joined)
        self.assertIn("licensing", joined)

    def test_allowlist_and_shared_payloads(self):
        allowlist = self.config["system_files_allowlist"]
        self.assertIn("system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode", allowlist)
        self.assertIn("system_files/amd/usr/lib/plasmalogin/defaults.conf", allowlist)
        self.assertIn("system_files/amd/usr/lib/systemd/user/bazzite-tessel-default-session.service", allowlist)
        # The Return to Gaming Mode desktop entry is PULLED until BPM resumes
        # (user decision 2026-12-25): not in the allowlist, not on disk.
        self.assertNotIn(
            "system_files/amd/usr/share/applications/bazzite-tessel-return-to-game-mode.desktop",
            allowlist,
        )
        for rel in allowlist + self.config["shared_payloads"]:
            self.assertTrue((ROOT / rel).exists(), f"missing configured path: {rel}")

    def test_greeter_branding_payload_shared_byte_identical(self):
        """The AMD greeter branding payload is a byte-identical, hash-pinned copy
        of the canonical nvidia-open overlay file (user-approved 2026-12-25
        plasmalogin revert; divergence between the copies is test-locked)."""
        import hashlib

        amd_copy = ROOT / "system_files/amd/usr/lib/plasmalogin/defaults.conf"
        canonical = ROOT / "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf"
        self.assertTrue(amd_copy.is_file(), "AMD branding payload missing")
        self.assertTrue(canonical.is_file(), "canonical nvidia-open branding payload missing")
        self.assertEqual(amd_copy.read_bytes(), canonical.read_bytes())
        self.assertEqual(
            hashlib.sha256(amd_copy.read_bytes()).hexdigest(),
            "8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1",
        )


class AmdContainerfileTests(unittest.TestCase):
    def test_base_image_has_no_default(self):
        """The AMD base digest is an explicit required input: no default."""
        self.assertIn("ARG BASE_IMAGE\n", CONTAINERFILE)
        self.assertNotIn("ARG BASE_IMAGE=", CONTAINERFILE)
        self.assertIn("FROM ${BASE_IMAGE}", CONTAINERFILE)

    def test_gaming_track_payloads_copied(self):
        for rel in (
            "system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode",
            "system_files/amd/usr/lib/systemd/user/bazzite-tessel-default-session.service",
            "system_files/amd/usr/lib/plasmalogin/defaults.conf",
        ):
            dest = "/" + rel.removeprefix("system_files/amd/")
            self.assertIn(f"COPY {rel} {dest}", CONTAINERFILE)

    def test_return_to_gaming_mode_desktop_entry_pulled(self):
        """User decision 2026-12-25: the desktop entry is pulled until BPM
        resumes; the helper binary and default-session unit remain."""
        entry = "system_files/amd/usr/share/applications/bazzite-tessel-return-to-game-mode.desktop"
        self.assertNotIn(f"COPY {entry}", CONTAINERFILE)
        self.assertFalse((ROOT / entry).exists(), "pulled desktop entry still on disk")
        # The helper binary and unit remain in the payload for future BPM work.
        self.assertIn("COPY system_files/amd/usr/libexec/bazzite-tessel-return-to-gamemode", CONTAINERFILE)
        self.assertIn("COPY system_files/amd/usr/lib/systemd/user/bazzite-tessel-default-session.service", CONTAINERFILE)

    def test_shared_gtk4_payloads_copied_from_shared_tree(self):
        for rel in (
            "system_files/etc/environment.d/90-tessel-gtk4-background-effects.conf",
            "system_files/etc/skel/.config/gtk-4.0/colors.css",
        ):
            dest = "/" + rel.removeprefix("system_files/")
            self.assertIn(f"COPY {rel} {dest}", CONTAINERFILE)

    def test_installer_and_lib_mounted(self):
        self.assertIn("source=scripts/install-tessel-amd.sh,target=/run/install-tessel-amd.sh,ro", CONTAINERFILE)
        self.assertIn("source=scripts/lib/tessel-common.sh,target=/run/tessel-common.sh,ro", CONTAINERFILE)
        self.assertIn("/run/install-tessel-amd.sh", CONTAINERFILE)

    def test_bootc_lint_gate_and_variant_label(self):
        self.assertIn("bootc container lint", CONTAINERFILE)
        self.assertIn('io.bazzite-tessel.variant="amd"', CONTAINERFILE)

    def test_no_blanket_or_cross_variant_copies(self):
        self.assertNotIn("COPY system_files/ /", CONTAINERFILE)
        self.assertNotIn("COPY system_files/amd/ /", CONTAINERFILE)
        self.assertNotIn("system_files/nvidia-open", CONTAINERFILE)


class AmdInstallerTests(unittest.TestCase):
    """Gaming-track fail-loud gates and shared-fix inheritance."""

    def test_gaming_track_gates_fail_loud(self):
        for gate in (
            "AMD gaming-track gate",
            "rpm -q \"$p\"",
            "for p in steam; do",
            "command -v gamescope",
            "rpm -q --whatprovides steamos-manager",
        ):
            self.assertIn(gate, INSTALL)
        self.assertIn("included-add-gamemode-fail-loud-rest", INSTALL)
        # The declared ADD set (gamemode, steamos-manager) is installed by the
        # ADD block, not assumed on the base, so none of them may appear in the
        # required-package gate loop:
        self.assertNotIn("for p in steam gamemode; do", INSTALL)
        self.assertNotIn("for p in steam gamemode steamos-manager; do", INSTALL)

    def test_gaming_stack_add_installer_block(self):
        for marker in (
            "included-add-gamemode-fail-loud-rest",
            "gaming_add_packages",
            "gaming_add_repos",
            "repoquery",
            "AMD gaming-track ADD gate: repoquery cannot resolve required package",
            "dnf5 -y --setopt=install_weak_deps=False install gamemode.x86_64 gamemode.i686",
            "dnf5 -y --enablerepo=terra --setopt=install_weak_deps=False install steamos-manager.x86_64",
            "policy ADDITION, not a preservation of base policy",
            "user-approved 2026-12-24/25",
        ):
            self.assertIn(marker, INSTALL)
        # The stale gamemode-libs specs are gone from every executable line
        # (F45 has no such package; comments may document the correction).
        for line in INSTALL.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            self.assertNotIn("gamemode-libs", stripped, f"executable line references gamemode-libs: {line}")

    def test_gaming_stack_add_post_install_proofs(self):
        # post-install rpm -q proof covers every declared package/arch
        self.assertIn(
            "rpm -q gamemode.x86_64 gamemode.i686 steamos-manager.x86_64",
            INSTALL,
        )
        self.assertIn("command -v gamemoderun", INSTALL)
        self.assertIn("rpm -q --whatprovides steamos-manager", INSTALL)
        # the protected-snapshot delta must equal the declared ADD set exactly
        self.assertIn("expected_add_delta=", INSTALL)
        self.assertIn("actual_add_delta=$(comm -13", INSTALL)
        self.assertIn(
            "AMD gaming-track ADD gate: the ADD transaction changed the protected snapshot",
            INSTALL,
        )
        # build-time resolution only: the spec list carries names+arches, never versions
        self.assertIn(
            "amd_add_specs=(gamemode.x86_64 gamemode.i686 steamos-manager.x86_64)",
            INSTALL,
        )
        self.assertNotIn("1.8.2", INSTALL)
        self.assertNotIn("26.4.1", INSTALL)

    def test_display_manager_plasmalogin_asserted(self):
        """plasmalogin DM retained (2026-12-25 revert): assertion, no sddm switch."""
        self.assertIn("dm_link=/etc/systemd/system/display-manager.service", INSTALL)
        self.assertIn("*/plasmalogin.service) ;;", INSTALL)
        self.assertIn("AMD display-manager gate: unexpected display-manager target", INSTALL)
        self.assertIn('test "$(readlink "$dm_link")" = /usr/lib/systemd/system/plasmalogin.service', INSTALL)
        self.assertIn("systemctl is-enabled plasmalogin.service", INSTALL)
        # no DM symlink is written and no sddm switch remains anywhere
        self.assertNotIn("ln -sfn /usr/lib/systemd/system/sddm.service", INSTALL)
        self.assertNotIn('ln -sfn /usr/lib/systemd/system/plasmalogin.service "$dm_link"', INSTALL)
        self.assertNotIn("systemctl --no-reload enable --force sddm.service", INSTALL)
        self.assertNotIn("*/plasmalogin.service|*/sddm.service) ;;", INSTALL)

    def test_greeter_branding_payload_proofs(self):
        """Shared plasmalogin defaults.conf: hash pin + key proofs in installer."""
        self.assertIn("visual_defaults=/usr/lib/plasmalogin/defaults.conf", INSTALL)
        self.assertIn(
            "8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1  /usr/lib/plasmalogin/defaults.conf",
            INSTALL,
        )
        self.assertIn("grep -qxF 'WallpaperPluginId=org.kde.image'", INSTALL)
        # Wallpaper repoint (fix/bazzite-ification): direct convergence path.
        self.assertIn("grep -qxF 'Image=file:///usr/share/wallpapers/convergence.jxl'", INSTALL)
        self.assertIn("grep -qxF 'PreviewImage=file:///usr/share/wallpapers/convergence.jxl'", INSTALL)
        self.assertNotIn("Image=file:///usr/share/backgrounds/default.jxl", INSTALL)
        self.assertIn("Unexpected legacy plasmalogin WallpaperPlugin key", INSTALL)

    def _add_resolution_snippet(self):
        start = "# --- gaming-stack ADD: build-time repoquery resolution (fixture-tested) ---"
        end = "# --- end gaming-stack ADD resolution ---"
        return INSTALL.split(start, 1)[1].split(end, 1)[0]

    def _run_resolution_snippet(self, repoquery_body):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            mock = root / "repoquery"
            mock.write_text("#!/bin/bash\n" + repoquery_body)
            mock.chmod(0o755)
            script = root / "snippet.sh"
            script.write_text(self._add_resolution_snippet())
            env = dict(os.environ)
            env["PATH"] = str(root) + os.pathsep + env.get("PATH", "")
            return subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    def test_gaming_stack_add_repoquery_fail_loud_path(self):
        # repoquery cannot resolve -> the block must fail loud with the gate message
        result = self._run_resolution_snippet("exit 1\n")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AMD gaming-track ADD gate", result.stderr)
        self.assertIn("repoquery cannot resolve required package", result.stderr)
        # resolution succeeds when the mock repoquery provides every declared
        # spec; steamos-manager resolves ONLY when --enablerepo=terra is passed,
        # which proves the installer enables Terra for that spec alone. The
        # mock also emits two arch lines for steamos-manager (like real Terra),
        # proving the exact-line match works on multi-result output.
        ok = self._run_resolution_snippet(
            'pkg="${@: -1}"\n'
            'case "$pkg" in\n'
            '  gamemode) echo "gamemode.i686"; echo "gamemode.x86_64";;\n'
            '  steamos-manager)\n'
            '    if [[ " $* " == *" --enablerepo=terra "* ]]; then\n'
            '      echo "steamos-manager.aarch64"; echo "steamos-manager.x86_64"\n'
            '    fi;;\n'
            '  *) exit 1;;\n'
            'esac\n'
        )
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn("repoquery resolved", ok.stdout)
        # a mock that cannot resolve steamos-manager at all (no Terra) must
        # fail loud on that spec:
        no_terra = self._run_resolution_snippet(
            'pkg="${@: -1}"\n'
            'case "$pkg" in\n'
            '  gamemode) echo "gamemode.i686"; echo "gamemode.x86_64";;\n'
            '  *) exit 1;;\n'
            'esac\n'
        )
        self.assertNotEqual(no_terra.returncode, 0)
        self.assertIn("steamos-manager.x86_64", no_terra.stderr)

    def test_gaming_packages_in_protected_snapshot(self):
        self.assertIn("gamescope($|-)|gamemode($|-)|steam($|-)", INSTALL)
        # the retained base DM is protected too (2026-12-25 plasmalogin revert)
        self.assertIn("plasmalogin($|-)", INSTALL)

    def test_shared_lib_sourced_and_fix_called(self):
        self.assertIn('common_lib="${TESSEL_COMMON_LIB:-/run/tessel-common.sh}"', INSTALL)
        self.assertIn('. "$common_lib"', INSTALL)
        self.assertIn("tessel_gtk4_background_effects_fix", INSTALL)
        self.assertNotIn("PYENVIRONMENT", INSTALL)

    def test_deck_session_logic_preserved(self):
        for marker in (
            "PYCONF",
            "PYSESSION",
            "PYACCOUNTS",
            "bazzite-autologin",
            "bazzite-user-setup",
            "os-session-select",
            "platform.toml",
            "steamos-manager.service.wants",
            "rpm-ostree-base-db",
            "sha256sum -c SHA256SUMS",
            "localpkg_gpgcheck=0",
            "terra.includepkgs=mpvpaper",
        ):
            self.assertIn(marker, INSTALL)

    def test_no_nogpgcheck(self):
        # The word may appear in comments (the original installer warns against
        # it); no executable line may use it.
        for line in INSTALL.splitlines():
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            self.assertNotIn("--nogpgcheck", stripped, f"executable line uses --nogpgcheck: {line}")


class AmdWrapperTests(unittest.TestCase):
    def test_wrapper_selects_amd_overlay(self):
        self.assertIn("TESSEL_PATCH_DIR:=/build-patches/amd", WRAPPER)
        self.assertIn("export TESSEL_PATCH_DIR", WRAPPER)

    def test_wrapper_execs_shared_script(self):
        self.assertIn("/build-rpms-shared.sh", WRAPPER)
        self.assertIn("exec /bin/bash /build-rpms-shared.sh", WRAPPER)

    def test_shared_build_script_default_unchanged(self):
        shared = (ROOT / "scripts/build-rpms.sh").read_text()
        self.assertIn("TESSEL_PATCH_DIR:=/build-patches/background-effects", shared)


class AmdPatchOverlayTests(unittest.TestCase):
    """The AMD overlay composes the shared patch set via confined symlinks."""

    def test_overlay_manifest_verifies(self):
        result = subprocess.run(
            ["sha256sum", "--strict", "-c", "SHA256SUMS"],
            cwd=AMD_PATCH_DIR,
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

    def test_sha256sums_is_real_file(self):
        path = AMD_PATCH_DIR / "SHA256SUMS"
        self.assertTrue(path.is_file())
        self.assertFalse(path.is_symlink())

    def test_symlinks_confined_within_patches_root(self):
        patches_root = (ROOT / "scripts/patches").resolve()
        for item in AMD_PATCH_DIR.iterdir():
            if item.is_symlink():
                with self.subTest(symlink=item.name):
                    resolved = item.resolve()
                    self.assertTrue(
                        str(resolved).startswith(str(patches_root)),
                        f"symlink escapes patches root: {item.name} -> {resolved}",
                    )

    def test_overlay_content_byte_identical_to_shared(self):
        """AMD currently applies exactly the shared patch set."""
        for item in sorted(AMD_PATCH_DIR.iterdir()):
            # Ignore generated caches (a local run once left
            # scripts/patches/amd/__pycache__ and made this flaky).
            if item.name in ("SHA256SUMS", "__pycache__") or not item.is_file():
                continue
            with self.subTest(file=item.name):
                shared_counterpart = SHARED_PATCH_DIR / item.name
                self.assertTrue(shared_counterpart.exists(), f"no shared counterpart: {item.name}")
                self.assertEqual(sha256(item), sha256(shared_counterpart))

    def test_manifest_covers_every_overlay_entry(self):
        listed = set()
        for line in (AMD_PATCH_DIR / "SHA256SUMS").read_text().splitlines():
            listed.add(line.split("  ", 1)[1])
        actual = {
            p.name
            for p in AMD_PATCH_DIR.iterdir()
            if p.is_file() and p.name not in ("SHA256SUMS", "__pycache__")
        }
        self.assertEqual(actual, listed)


class AmdWorkflowTests(unittest.TestCase):
    def test_pull_request_trigger_with_amd_paths(self):
        self.assertIn("pull_request:", WORKFLOW)
        for path in (
            "Containerfile.amd",
            "scripts/install-tessel-amd.sh",
            "variants/amd.json",
            "system_files/amd/**",
            "scripts/patches/amd/**",
        ):
            self.assertIn(path, WORKFLOW)

    def test_scope_guard_uses_amd_scope(self):
        self.assertIn('VARIANT: "amd"', WORKFLOW)
        self.assertIn('check-scope.py "$VARIANT"', WORKFLOW)
        self.assertIn("git merge-base HEAD", WORKFLOW)

    def test_base_image_required_input_and_format_gate(self):
        self.assertIn("base_image:", WORKFLOW)
        self.assertIn("sha256:[a-f0-9]{64}", WORKFLOW)
        self.assertIn("cosign verify --new-bundle-format=false --key keys/bazzite-cosign.pub", WORKFLOW)

    def test_rpm_artifact_consumed_not_rebuilt(self):
        self.assertIn("tessel-amd-f45-rpms", WORKFLOW)
        self.assertIn("run-id:", WORKFLOW)
        self.assertIn("build-shared-rpms.yml", WORKFLOW)
        self.assertNotIn("registry.fedoraproject.org/fedora:45", WORKFLOW)

    def test_automatic_and_manual_artifact_provenance(self):
        wf = yaml.safe_load(WORKFLOW)
        steps = wf["jobs"]["image"]["steps"]
        same_run = next(step for step in steps if step.get("name", "").startswith("Download same-run RPM artifact"))
        manual = next(step for step in steps if step.get("name", "").startswith("Download RPM artifact built once"))
        self.assertEqual(same_run["if"], "github.event_name == 'push' && github.ref == 'refs/heads/main'")
        self.assertEqual(same_run["with"], {"name": "tessel-amd-f45-rpms", "path": "rpms-download"})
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
        config = json.loads((ROOT / "variants/amd.json").read_text())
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
                    (variants / "amd.json").write_text(json.dumps({"open_gates": candidate}))
                    result = subprocess.run(["bash", "-c", step["run"]], cwd=tmp,
                                            env=dict(os.environ, VARIANT="amd"),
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
        self.assertIn('publish:', WORKFLOW)

    def test_main_push_uses_verified_amd_snapshot(self):
        wf = yaml.safe_load(WORKFLOW)
        self.assertEqual((wf.get(True) or wf["on"])["push"], {"branches": ["main"]})
        digest = "ghcr.io/ublue-os/bazzite-dx@sha256:c61f3499be1fa03c2351332907cfde9500a2baaf77e714da3c168a49d33e8a08"
        self.assertEqual(wf["env"]["BASE_IMAGE_INPUT"],
                         "${{ github.event_name == 'push' && '" + digest + "' || inputs.base_image }}")
        verify = next(step for step in wf["jobs"]["verify"]["steps"]
                      if step.get("name", "").startswith("Verify AMD base image"))
        self.assertEqual(verify["if"], "github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && github.ref == 'refs/heads/main')")
        self.assertIn("cosign verify --new-bundle-format=false --key keys/bazzite-cosign.pub", verify["run"])

    def test_pinned_actions(self):
        import re
        for uses in re.findall(r"uses: (\S+)", WORKFLOW):
            if uses == "./.github/workflows/build-shared-rpms.yml":
                # Local reusable workflow is taken from the same commit.
                continue
            self.assertRegex(uses, r"@[0-9a-f]{40}$", f"unpinned action: {uses}")

    def test_tessel_ref_pinned(self):
        self.assertIn(f'TESSEL_REF: "{TESSEL_PIN}"', WORKFLOW)
        self.assertNotIn("inputs.tessel_ref", WORKFLOW)


LIB = (ROOT / "scripts/lib/tessel-common.sh").read_text()
INSTALL_NVIDIA = (ROOT / "scripts/install-tessel-nvidia-open.sh").read_text()

# Real base shapes, probe-captured 2026-12-25 on bazzite-dx:45.20261221
# (sha256:f70cbb04…): used by the PYIDENTITY behavioral fixtures below.
BASE_IMAGE_INFO = {
    "image-name": "bazzite-dx",
    "image-vendor": "ublue-os",
    "image-ref": "ostree-image-signed:docker://ghcr.io/ublue-os/bazzite-dx",
    "image-tag": "stable",
    "image-branch": "stable",
    "base-image-name": "kinoite",
    "fedora-version": "45",
    "version": "45.20261221",
    "version-pretty": "Stable (F45.20261221)",
}
BASE_OS_RELEASE = (
    'NAME="Bazzite"\n'
    'VERSION="45.20261221 (Kinoite)"\n'
    "ID=bazzite\n"
    'ID_LIKE="fedora"\n'
    'VERSION_ID=45\n'
    'VARIANT="KDE"\n'
    "VARIANT_ID=bazzite-dx\n"
    "OSTREE_VERSION='45.20261221'\n"
    'BUILD_ID="Stable (F45.20261221)"\n'
    'BOOTLOADER_NAME="Bazzite Stable (F45.20261221)"\n'
    'IMAGE_ID="bazzite-dx-45.20261221"\n'
    'PRETTY_NAME="Bazzite"\n'
)
NEW_DEFAULTS_SHA256 = "8c4309ae90fd6d4955cef916178909b1a0d11b6b77b6d06544576951b023c7b1"
FISH_GREETING_SHA256 = "0926da05c0868397f800f50a99e672a52afa22c54b1d633844e43943d694ac14"
FISH_PROMPT_SHA256 = "ea0e701c6aea83ff1fccd4b57a1df976cbab7aa4aff031815698b9df5f98536f"
COMMIT = "5d36a30686be00f3404bf004bde354a5a0107844"


def embedded_python_lib(marker):
    return LIB.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker, 1)[0]


class AmdBazziteIficationTests(unittest.TestCase):
    """fix/bazzite-ification (2026-12-25): wallpaper repoint, fish vendor
    verification, image identity regeneration, pulled gaming-mode entry."""

    def _run_pyidentity(self, image_info, os_release, variant="amd", commit=COMMIT):
        """Execute the REAL PYIDENTITY block from the shared lib against temp
        files shaped like the probe-captured 45.20261221 base."""
        with tempfile.TemporaryDirectory() as temp:
            info = Path(temp) / "image-info.json"
            release = Path(temp) / "os-release"
            info.write_text(image_info if isinstance(image_info, str) else json.dumps(image_info))
            release.write_text(os_release)
            result = subprocess.run(
                [sys.executable, "-c", embedded_python_lib("PYIDENTITY"),
                 str(info), str(release), variant, commit],
                capture_output=True,
                text=True,
            )
            return result, info.read_text(), release.read_text()

    def test_defaults_conf_repointed_exact_content(self):
        expected = (
            "[Greeter]\n"
            "WallpaperPluginId=org.kde.image\n"
            "\n"
            "[Greeter][Wallpaper][org.kde.image][General]\n"
            "Image=file:///usr/share/wallpapers/convergence.jxl\n"
            "PreviewImage=file:///usr/share/wallpapers/convergence.jxl\n"
        )
        for rel in (
            "system_files/amd/usr/lib/plasmalogin/defaults.conf",
            "system_files/nvidia-open/usr/lib/plasmalogin/defaults.conf",
        ):
            path = ROOT / rel
            with self.subTest(payload=rel):
                self.assertEqual(path.read_text(), expected)
                self.assertEqual(sha256(path), NEW_DEFAULTS_SHA256)

    def test_fish_vendor_verification_block(self):
        """AMD verifies the base-native fish greeting/prompt fail-closed."""
        self.assertIn("fish_vendor=/usr/share/fish/vendor_functions.d", INSTALL)
        self.assertIn(f"{FISH_GREETING_SHA256}  /usr/share/fish/vendor_functions.d/fish_greeting.fish", INSTALL)
        self.assertIn(f"{FISH_PROMPT_SHA256}  /usr/share/fish/vendor_functions.d/fish_prompt.fish", INSTALL)
        self.assertIn("Missing fish vendor payload on this base", INSTALL)
        self.assertIn("FISH_HASHES", INSTALL)

    def test_identity_wired_in_lib_and_both_installers(self):
        self.assertIn("tessel_image_identity() {", LIB)
        self.assertIn("<<'PYIDENTITY'", LIB)
        self.assertIn('tessel_image_identity "amd" "$built_commit"', INSTALL)
        self.assertIn('tessel_image_identity "nvidia-open" "$built_commit"', INSTALL_NVIDIA)
        self.assertIn("built_commit=$(tr -d '[:space:]' < /run/tessel-rpms/tessel-commit.txt)", INSTALL)

    def test_pyidentity_success_regenerates_identity(self):
        result, info_text, release_text = self._run_pyidentity(BASE_IMAGE_INFO, BASE_OS_RELEASE)
        self.assertEqual(result.returncode, 0, result.stderr)
        info = json.loads(info_text)
        self.assertEqual(info["image-name"], "bazzite-tessel-amd")
        self.assertEqual(info["image-vendor"], "andy10115")
        self.assertEqual(
            info["image-ref"],
            "ostree-image-signed:docker://ghcr.io/andy10115/bazzite-tessel-amd",
        )
        self.assertEqual(info["image-tag"], "stable")
        self.assertEqual(info["version"], "45.20261221")  # derived from the base date
        self.assertEqual(info["base-image-name"], "kinoite")  # base field preserved
        self.assertEqual(info["tessel-commit"], COMMIT)
        # os-release: identifying fields rewritten, quoting style preserved,
        # safety carve-outs byte-identical.
        self.assertIn("VARIANT_ID=bazzite-tessel-amd\n", release_text)
        self.assertIn('IMAGE_ID="bazzite-tessel-amd-45.20261221"\n', release_text)
        self.assertIn("OSTREE_VERSION='45.20261221'\n", release_text)
        self.assertIn('PRETTY_NAME="Bazzite Tessel amd"\n', release_text)
        for untouched in (
            "ID=bazzite\n",
            'ID_LIKE="fedora"\n',
            "VERSION_ID=45\n",
            'VERSION="45.20261221 (Kinoite)"\n',
            'NAME="Bazzite"\n',
        ):
            self.assertIn(untouched, release_text)

    def test_pyidentity_idempotent_on_regenerated_files(self):
        result, info_text, release_text = self._run_pyidentity(BASE_IMAGE_INFO, BASE_OS_RELEASE)
        self.assertEqual(result.returncode, 0, result.stderr)
        again, info2, release2 = self._run_pyidentity(info_text, release_text)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(info2, info_text)
        self.assertEqual(release2, release_text)

    def test_pyidentity_fails_loud_on_missing_os_release_key(self):
        broken = BASE_OS_RELEASE.replace("VARIANT_ID=bazzite-dx\n", "")
        result, info_text, release_text = self._run_pyidentity(BASE_IMAGE_INFO, broken)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("identity gate", result.stderr)
        # Atomic fail-closed: NEITHER file is written when validation fails.
        self.assertEqual(release_text, broken)
        self.assertEqual(json.loads(info_text), BASE_IMAGE_INFO)

    def test_pyidentity_fails_loud_on_bad_base_image_info(self):
        bad = dict(BASE_IMAGE_INFO)
        del bad["version"]
        result, _, _ = self._run_pyidentity(bad, BASE_OS_RELEASE)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("identity gate", result.stderr)

    def test_pyidentity_rejects_unsafe_variant(self):
        result, _, _ = self._run_pyidentity(BASE_IMAGE_INFO, BASE_OS_RELEASE, variant="amd; rm -rf /")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("identity gate", result.stderr)


if __name__ == "__main__":
    unittest.main()
