"""Host-independent fixture checks for the small Bazzite/Tessel integration.

No RPM transactions, systemd changes, compositor signals, or rebases occur.
Run on Linux: python3 -m unittest discover -s tests -v
"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[1]
INSTALL = (ROOT / "scripts/install-tessel.sh").read_text()
BRIDGE = (ROOT / "system_files/usr/libexec/bazzite-tessel-return-to-gamemode").read_text()


def embedded_python(marker):
    return INSTALL.split("<<'" + marker + "'\n", 1)[1].split("\n" + marker, 1)[0]


class IntegrationFixtures(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
