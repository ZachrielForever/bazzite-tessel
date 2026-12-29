"""Host-independent contract tests for the local-proof build orchestrator."""

from __future__ import annotations

import contextlib
import dataclasses
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import build as b

SHA = "24740d09bd02145087fd13cabf4eabb71021e624"
TESSEL_SHA = "e490fd12ee56cc1178fe629facea10aee6d70ea4"


class VariantContractTests(unittest.TestCase):
    def test_exact_variant_set_and_default(self):
        self.assertEqual(
            set(b.IMAGES),
            {"bazzite-tessel-mesa", "bazzite-tessel-nvidia-open"},
        )
        self.assertEqual(b.DEFAULT_IMAGE, "bazzite-tessel-mesa")

    def test_mesa_contract(self):
        variant = b.get_variant("bazzite-tessel-mesa")
        self.assertEqual(variant.base_image_name, "kinoite")
        self.assertEqual(variant.nvidia_base, "bazzite-deck")
        self.assertFalse(variant.install_nvidia)
        self.assertEqual(variant.tessel_session_mode, "deck")
        self.assertEqual(variant.tessel_proof_mode, "bring-up")
        args = b.build_args(variant)
        self.assertEqual(args["BUILD_DECK"], "TRUE")
        self.assertEqual(args["BUILD_NVIDIA"], "FALSE")
        self.assertEqual(args["BUILD_TESSEL"], "TRUE")
        self.assertEqual(args["TESSEL_SESSION_MODE"], "deck")

    def test_nvidia_open_contract(self):
        variant = b.get_variant("bazzite-tessel-nvidia-open")
        self.assertEqual(variant.base_image_name, "kinoite")
        self.assertEqual(variant.nvidia_base, "bazzite")
        self.assertTrue(variant.install_nvidia)
        self.assertEqual(variant.nvidia_flavor, "nvidia-open")
        self.assertEqual(variant.kernel_flavor, "ogc")
        self.assertEqual(variant.tessel_session_mode, "desktop")
        args = b.build_args(variant)
        self.assertEqual(args["BUILD_DECK"], "FALSE")
        self.assertEqual(args["BUILD_NVIDIA"], "TRUE")
        self.assertEqual(args["TESSEL_SESSION_MODE"], "desktop")
        self.assertIn("akmods-nvidia-open:", args["AKMODS_NVIDIA_IMAGE"])

    def test_invalid_combinations_fail_closed(self):
        mesa = b.get_variant("bazzite-tessel-mesa")
        invalid = (
            dataclasses.replace(mesa, install_nvidia=True),
            dataclasses.replace(mesa, base_image_name="silverblue"),
            dataclasses.replace(mesa, nvidia_flavor="nvidia-lts"),
            dataclasses.replace(mesa, kernel_flavor="ogc-lts"),
            dataclasses.replace(mesa, tessel_session_mode="unknown"),
            dataclasses.replace(mesa, tessel_proof_mode="no-fallback"),
            dataclasses.replace(mesa, build_tessel=False),
        )
        for variant in invalid:
            with self.subTest(variant=variant), self.assertRaises(ValueError):
                b.validate_variant(variant)
        with self.assertRaises(ValueError):
            b.get_variant("bazzite-deck-nvidia")

    def test_matrix_carries_authoritative_flags(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(b.cmd_matrix(b.build_parser().parse_args(["matrix"])), 0)
        rows = {row["image"]: row for row in json.loads(output.getvalue())["include"]}
        self.assertEqual(set(rows), set(b.IMAGES))
        self.assertTrue(rows["bazzite-tessel-mesa"]["build_deck"])
        self.assertFalse(rows["bazzite-tessel-mesa"]["build_nvidia"])
        self.assertFalse(rows["bazzite-tessel-nvidia-open"]["build_deck"])
        self.assertTrue(rows["bazzite-tessel-nvidia-open"]["build_nvidia"])
        for row in rows.values():
            self.assertTrue(row["build_tessel"])
            self.assertEqual(row["tessel_proof_mode"], "bring-up")


class ContainerContractTests(unittest.TestCase):
    def test_build_args_are_declared_in_their_required_scopes(self):
        text = (b.REPO_ROOT / "Containerfile").read_text()
        before_stage, stage = text.split("FROM base-image AS bazzite", 1)

        def declared(source):
            return set(re.findall(r"^ARG ([A-Z_]+)", source, flags=re.MULTILINE))

        stage_args = {
            "IMAGE_NAME", "IMAGE_VENDOR", "IMAGE_BRANCH", "IMAGE_REF", "IMAGE_TAG", "BASE_IMAGE_NAME",
            "FEDORA_VERSION", "ARCH", "BASE_IMAGE", "AKMODS_IMAGE", "AKMODS_EXTRA_IMAGE",
            "AKMODS_NVIDIA_IMAGE", "BREW_IMAGE", "SHA_HEAD_SHORT", "VERSION_TAG", "VERSION_PRETTY",
            "KERNEL_FLAVOR", "NVIDIA_FLAVOR", "BUILD_DECK", "BUILD_NVIDIA",
            "BUILD_TESSEL", "TESSEL_SESSION_MODE", "TESSEL_PROOF_MODE", "TESSEL_COMMIT",
        }
        self.assertEqual(declared(stage), stage_args)
        for image in b.IMAGES:
            with self.subTest(image=image):
                args = b.build_args(b.get_variant(image))
                self.assertTrue(set(args).issubset(declared(before_stage) | declared(stage)))
                self.assertNotIn("BUILD_DX", args)
        self.assertNotIn("BUILD_DX", text)
        self.assertIn("from=tessel-rpms,source=/,target=/run/tessel-rpms,ro", text)

    def test_firmware_is_copied_into_ctx_without_a_nested_readonly_mount(self):
        text = (b.REPO_ROOT / "Containerfile").read_text()
        ctx_stage = text.split("FROM scratch AS ctx\n", 1)[1].split(
            "FROM scratch AS system_files", 1,
        )[0]
        self.assertIn("COPY build_files /\nCOPY firmware /firmware\n", ctx_stage)
        self.assertNotIn("src=firmware,dst=/ctx/firmware", text)
        installer = (b.REPO_ROOT / "build_files/bazzite/02-install-nonfree-firmware-blobs.sh").read_text()
        self.assertIn("cp -a /ctx/firmware/. /tmp/firmware", installer)

    def test_mutation_and_finalization_order(self):
        build = (b.REPO_ROOT / "build_files/build.sh").read_text()
        ordered = (
            "/ctx/bazzite/build.sh",
            "/ctx/bazzite-deck/build.sh",
            "/ctx/bazzite-nvidia/build.sh",
            "/ctx/bazzite-tessel/build.sh",
            "/ctx/reset-mtimes.sh",
        )
        positions = [build.index(item) for item in ordered]
        self.assertEqual(positions, sorted(positions))
        containerfile = (b.REPO_ROOT / "Containerfile").read_text()
        final_order = (
            "/ctx/image-info.sh",
            "/ctx/build-initramfs.sh",
            "/ctx/finalize.sh",
            "/ctx/cleanup.sh",
            "bootc container lint",
        )
        positions = [containerfile.index(item) for item in final_order]
        self.assertEqual(positions, sorted(positions))

    def test_direct_build_binds_identity_platform_and_session_allowlist(self):
        for relative in (
            "build_files/build.sh",
            "build_files/bazzite-tessel/build.sh",
            "build_files/bazzite-tessel/03-validate.sh",
        ):
            text = (b.REPO_ROOT / relative).read_text()
            with self.subTest(file=relative):
                self.assertIn('[[ "${IMAGE_NAME}" == "bazzite-tessel-mesa" ]]', text)
                self.assertIn('[[ "${IMAGE_NAME}" == "bazzite-tessel-nvidia-open" ]]', text)
        root_build = (b.REPO_ROOT / "build_files/build.sh").read_text()
        self.assertIn('[[ "${FEDORA_VERSION}" == "45" && "${ARCH}" == "x86_64" ]]', root_build)
        validation = (b.REPO_ROOT / "build_files/bazzite-tessel/03-validate.sh").read_text()
        self.assertIn("deck:tessel.desktop|deck:gamescope-session-ogui-steam.desktop|deck:gamescope-session-steam.desktop|deck:plasma.desktop", validation)
        self.assertIn("desktop:tessel.desktop|desktop:plasma.desktop", validation)
        self.assertIn("validate_nvidia_game_mode_units", validation)

    def test_steam_big_picture_companion_is_explicit_in_variant_policies(self):
        validation = (b.REPO_ROOT / "build_files/bazzite-tessel/03-validate.sh").read_text()
        configure = (b.REPO_ROOT / "build_files/bazzite-tessel/02-configure-session.sh").read_text()
        self.assertIn("test -f /usr/share/wayland-sessions/gamescope-session-steam.desktop", validation)
        self.assertIn("test -f /usr/share/gamescope-session-plus/sessions.d/steam", validation)
        desktop_configure = configure.split("    desktop)", 1)[1]
        desktop_validate = validation.split("    desktop)", 1)[1]
        for session in ("gamescope-session-steam.desktop", "gamescope-session-ogui-steam.desktop"):
            with self.subTest(session=session):
                path = f"/usr/share/wayland-sessions/{session}"
                self.assertIn(path, desktop_configure)
                self.assertIn(path, desktop_validate)
        for unit in ("gamescope-session-plus@steam.service", "gamescope-session-plus@ogui-steam.service"):
            with self.subTest(unit=unit):
                self.assertIn(unit, desktop_configure)
                self.assertIn(unit, validation)

    def test_gnome_silverblue_and_dx_payloads_are_absent(self):
        for relative in (
            "build_files/bazzite-dx",
            "build_files/bazzite/desktop_env/configure-gnome.sh",
            "build_files/bazzite/desktop_env/build-gnome-extensions.sh",
            "system_files/dx",
            "system_files/desktop/silverblue",
            "system_files/deck/silverblue",
            "system_files/nvidia/silverblue",
        ):
            self.assertFalse((b.REPO_ROOT / relative).exists(), relative)
        modules = (b.REPO_ROOT / ".gitmodules").read_text()
        self.assertIn("path = firmware", modules)
        self.assertNotIn("silverblue", modules)
        self.assertNotIn("gnome-shell", modules)


class PinContractTests(unittest.TestCase):
    def test_pins_are_exact_and_offline(self):
        output = io.StringIO()
        with mock.patch.object(b, "run", side_effect=AssertionError("registry access")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(b.cmd_pins(b.build_parser().parse_args(["pins"])), 0)
        pins = json.loads(output.getvalue())
        self.assertEqual(pins["tessel_commit"], b.TESSEL_COMMIT_DEFAULT)
        self.assertEqual(pins["upstream_bazzite_commit"], b.UPSTREAM_BAZZITE_COMMIT)
        self.assertEqual(pins["firmware_commit"], b.FIRMWARE_COMMIT)
        for key in (
            "base_image", "akmods_image", "akmods_extra_image", "akmods_nvidia_image",
            "brew_image", "chunkah_image", "fedora_builder_image",
        ):
            with self.subTest(pin=key):
                self.assertRegex(pins[key], r"@sha256:[0-9a-f]{64}$")

    def test_firmware_status_rejects_uninitialized_mismatched_and_invalid_states(self):
        valid = f" {b.FIRMWARE_COMMIT} firmware (refs/heads/main)\n"
        self.assertEqual(b.parse_firmware_status(valid), b.FIRMWARE_COMMIT)
        for status in ("-", "+", "U"):
            with self.subTest(status=status), self.assertRaises(ValueError):
                b.parse_firmware_status(f"{status}{b.FIRMWARE_COMMIT} firmware\n")
        with self.assertRaises(ValueError):
            b.parse_firmware_status(f" {'0' * 40} firmware\n")
        with self.assertRaises(ValueError):
            b.parse_firmware_status(valid + valid)
        with mock.patch.object(b, "run", side_effect=b.CommandError("git failed")):
            with self.assertRaises(b.CommandError):
                b.verify_firmware()

    def test_rpm_builder_and_containerfile_share_the_reviewed_pins(self):
        builder = (b.REPO_ROOT / "scripts/build-rpms.sh").read_text()
        self.assertIn(f': "${{TESSEL_REF:={b.TESSEL_COMMIT_DEFAULT}}}"', builder)
        containerfile = (b.REPO_ROOT / "Containerfile").read_text()
        for digest in (
            b.BASE_IMAGE_DIGEST, b.AKMODS_DIGEST, b.AKMODS_EXTRA_DIGEST,
            b.AKMODS_NVIDIA_OPEN_DIGEST, b.BREW_IMAGE.split("@", 1)[1],
        ):
            self.assertIn(digest, containerfile)
        build_script = (b.REPO_ROOT / "build_files/build.sh").read_text()
        self.assertIn("for image in BASE_IMAGE AKMODS_IMAGE AKMODS_EXTRA_IMAGE AKMODS_NVIDIA_IMAGE BREW_IMAGE", build_script)
        self.assertIn("@sha256:[0-9a-f]{64}$", build_script)


class LocalOnlyCommandTests(unittest.TestCase):
    def test_resolve_is_local_and_does_not_call_registry_tools(self):
        args = b.build_parser().parse_args([
            "resolve", "--image", "bazzite-tessel-nvidia-open", "--sha", SHA,
        ])
        output = io.StringIO()
        with mock.patch.object(b, "run", side_effect=AssertionError("registry access")), \
                contextlib.redirect_stdout(output):
            self.assertEqual(b.cmd_resolve(args), 0)
        resolved = json.loads(output.getvalue())
        self.assertEqual(resolved["local_image"], "localhost/bazzite-tessel-nvidia-open:local-proof")
        self.assertNotIn("output_image", resolved)
        self.assertNotIn("alias_tags", resolved)
        self.assertEqual(resolved["build_args"]["VERSION_TAG"], "45.local")
        self.assertEqual(resolved["labels"]["org.opencontainers.image.revision"], SHA)
        self.assertEqual(
            resolved["labels"]["io.bazzite-tessel.upstream-bazzite-commit"],
            b.UPSTREAM_BAZZITE_COMMIT,
        )

    def test_child_environment_is_sanitized(self):
        completed = b.subprocess.CompletedProcess(["true"], 0, stdout="", stderr="")
        with mock.patch.dict(b.os.environ, {
            "APPIMAGE": "/tmp/vibe.appimage",
            "PYTHONPATH": "/tmp/pythonpath",
            "PYTHONEXECUTABLE": "/tmp/python",
            "PYTHONHOME": "/tmp/pythonhome",
            "LD_LIBRARY_PATH": "/tmp/vibe-libs",
            "LD_LIBRARY_PATH_ORIG": "/tmp/vibe-libs-orig",
        }), mock.patch.object(b.subprocess, "run", return_value=completed) as child:
            b.run(["true"], env={
                "KEEP_THIS": "yes",
                "PYTHONPATH": "/explicit/pythonpath",
                "LD_LIBRARY_PATH": "/explicit/libs",
            })
        environment = child.call_args.kwargs["env"]
        self.assertEqual(environment["KEEP_THIS"], "yes")
        self.assertEqual(environment["PYTHONPATH"], "/explicit/pythonpath")
        self.assertEqual(environment["LD_LIBRARY_PATH"], "/explicit/libs")
        for variable in ("APPIMAGE", "PYTHONEXECUTABLE", "PYTHONHOME", "LD_LIBRARY_PATH_ORIG"):
            self.assertNotIn(variable, environment)

    def test_just_recipes_quote_parameters_and_fail_strictly(self):
        justfile = (b.REPO_ROOT / "Justfile").read_text()
        for parameter in ("image", "rpms", "commit"):
            self.assertIn(f"{parameter}={{{{ quote({parameter}) }}}}", justfile)
        self.assertNotIn('image="{{ image }}"', justfile)
        self.assertIn("just-check:\n    #!/usr/bin/bash\n    set -euo pipefail", justfile)
        self.assertIn("done < <(find {{ quote(project_root) }}", justfile)

    def test_local_image_listing_sanitizes_launcher_environment(self):
        script = (b.REPO_ROOT / "just_scripts/list-images.sh").read_text()
        self.assertIn(
            "env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG",
            script,
        )
        self.assertIn("podman images --filter", script)
        self.assertNotIn("podman rmi", script)
        self.assertNotIn("podman image prune", script)

    def test_publication_commands_are_not_registered(self):
        parser = b.build_parser()
        for command in ("push", "sign", "sbom-attach", "version"):
            with self.subTest(command=command), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                parser.parse_args([command])
        source = (b.REPO_ROOT / "build.py").read_text()
        for name in ("cmd_push", "cmd_sign", "cmd_sbom_attach", "cmd_version", "alias_tags", "release_version"):
            self.assertNotIn(f"def {name}", source)
        self.assertNotIn('"podman", "push"', source)
        self.assertNotIn('"cosign", "sign"', source)
        self.assertNotIn('"skopeo", "copy"', source)

    def build_args(self, *extra):
        return b.build_parser().parse_args([
            "--dry-run", "build",
            "--image", "bazzite-tessel-mesa",
            "--container-mgr", "podman",
            "--tessel-rpms", "/tmp/reviewed-rpms",
            "--tessel-commit", TESSEL_SHA,
            *extra,
        ])

    def test_dry_run_build_uses_localhost_and_reviewed_context(self):
        args = self.build_args("--tag", "localhost/bazzite-tessel-mesa:raw")
        with mock.patch.object(b, "verify_firmware", return_value=b.FIRMWARE_COMMIT), \
                mock.patch.object(b, "run") as run:
            self.assertEqual(b.cmd_build(args), 0)
        command = run.call_args.args[0]
        self.assertEqual(command[:2], ["podman", "build"])
        self.assertIn("--build-context=tessel-rpms=/tmp/reviewed-rpms", command)
        self.assertIn(f"--build-arg=TESSEL_COMMIT={TESSEL_SHA}", command)
        self.assertIn("--build-arg=IMAGE_REF=containers-storage:localhost/bazzite-tessel-mesa:raw", command)
        self.assertIn("--build-arg=IMAGE_TAG=raw", command)
        self.assertIn("--build-arg=BUILD_DECK=TRUE", command)
        self.assertIn("--build-arg=BUILD_NVIDIA=FALSE", command)
        self.assertIn("--tag", command)
        self.assertEqual(command[command.index("--tag") + 1], "localhost/bazzite-tessel-mesa:raw")

    def test_resolved_output_is_accepted_without_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / "resolved.json"
            output = io.StringIO()
            resolve_args = b.build_parser().parse_args([
                "resolve", "--image", "bazzite-tessel-mesa", "--sha", SHA,
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            ])
            with contextlib.redirect_stdout(output):
                self.assertEqual(b.cmd_resolve(resolve_args), 0)
            resolved.write_text(output.getvalue())
            args = self.build_args(
                "--resolved-json", str(resolved),
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            )
            with mock.patch.object(b, "verify_firmware", return_value=b.FIRMWARE_COMMIT), \
                    mock.patch.object(b, "run") as run:
                self.assertEqual(b.cmd_build(args), 0)
            bound = json.loads(resolved.read_text())
            self.assertEqual(bound["local_image"], "localhost/bazzite-tessel-mesa:raw")
            self.assertEqual(bound["image_ref"], "containers-storage:localhost/bazzite-tessel-mesa:raw")
            self.assertEqual(bound["image_tag"], "raw")
            command = run.call_args.args[0]
            self.assertIn("--build-arg=IMAGE_REF=containers-storage:localhost/bazzite-tessel-mesa:raw", command)
            self.assertIn("--build-arg=IMAGE_TAG=raw", command)
            self.assertIn("--build-arg=BUILD_DECK=TRUE", command)
            self.assertIn("--build-arg=BUILD_NVIDIA=FALSE", command)
            self.assertIn(f"--build-arg=SHA_HEAD_SHORT={SHA[:7]}", command)

    def test_build_rejects_tampered_resolved_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / "resolved.json"
            output = io.StringIO()
            resolve_args = b.build_parser().parse_args([
                "resolve", "--image", "bazzite-tessel-mesa", "--sha", SHA,
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            ])
            with contextlib.redirect_stdout(output):
                self.assertEqual(b.cmd_resolve(resolve_args), 0)
            original = json.loads(output.getvalue())
            mutations = (
                "missing-labels", "empty-labels", "extra-label", "false-source",
                "branch", "revision", "short-sha", "version", "pretty",
                "created", "kernel", "nonstring", "missing-version",
                "local-image", "image-ref", "image-tag",
            )
            for mutation in mutations:
                with self.subTest(mutation=mutation):
                    data = json.loads(json.dumps(original))
                    if mutation == "missing-labels":
                        del data["labels"]
                    elif mutation == "empty-labels":
                        data["labels"] = {}
                    elif mutation == "extra-label":
                        data["labels"]["example.invalid/unreviewed"] = "value"
                    elif mutation == "false-source":
                        data["labels"]["org.opencontainers.image.source"] = "https://example.invalid/false"
                    elif mutation == "branch":
                        data["build_args"]["IMAGE_BRANCH"] = "stable"
                    elif mutation == "revision":
                        data["labels"]["org.opencontainers.image.revision"] = "0" * 40
                    elif mutation == "short-sha":
                        data["build_args"]["SHA_HEAD_SHORT"] = "deadbeef"
                    elif mutation == "version":
                        data["build_args"]["VERSION_TAG"] = "44.local"
                    elif mutation == "pretty":
                        data["build_args"]["VERSION_PRETTY"] = "Official release"
                    elif mutation == "created":
                        data["labels"]["org.opencontainers.image.created"] = "yesterday"
                    elif mutation == "kernel":
                        data["labels"]["ostree.linux"] = "fake-kernel"
                    elif mutation == "nonstring":
                        data["build_args"]["IMAGE_VENDOR"] = 7
                    elif mutation == "missing-version":
                        del data["version"]
                    elif mutation == "local-image":
                        data["local_image"] = "localhost/bazzite-tessel-mesa:other"
                    elif mutation == "image-ref":
                        data["image_ref"] = "containers-storage:localhost/bazzite-tessel-mesa:other"
                    elif mutation == "image-tag":
                        data["image_tag"] = "other"
                    resolved.write_text(json.dumps(data))
                    args = self.build_args(
                        "--resolved-json", str(resolved),
                        "--tag", "localhost/bazzite-tessel-mesa:raw",
                    )
                    with mock.patch.object(b, "verify_firmware", return_value=b.FIRMWARE_COMMIT), \
                            mock.patch.object(b, "run"), self.assertRaises(ValueError):
                        b.cmd_build(args)

    def test_resolve_rejects_unapproved_metadata(self):
        for extra in (
            ("--image-branch", "stable"),
            ("--image-vendor", "SomebodyElse"),
            ("--sha", "main"),
            ("--kernel-evr", "fake-kernel"),
            ("--version", "44.local"),
            ("--tag", "localhost/bazzite-tessel-nvidia-open:raw"),
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                args = b.build_parser().parse_args(["resolve", *extra])
                b.cmd_resolve(args)

    def test_build_rejects_non_localhost_tag_and_mutable_tessel_ref(self):
        with self.assertRaises(ValueError):
            b.cmd_build(self.build_args("--tag", "ghcr.io/example/forbidden:raw"))
        with self.assertRaises(ValueError):
            b.cmd_build(self.build_args("--tag", "localhost/bazzite-tessel-nvidia-open:raw"))
        args = self.build_args("--tag", "localhost/bazzite-tessel-mesa:raw")
        args.tessel_commit = "main"
        with self.assertRaises(ValueError):
            b.cmd_build(args)

    def test_build_rejects_mismatched_resolved_variant(self):
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / "resolved.json"
            resolved.write_text(json.dumps({
                "image": "bazzite-tessel-nvidia-open",
                "build_args": {"IMAGE_NAME": "bazzite-tessel-nvidia-open"},
            }))
            args = self.build_args(
                "--resolved-json", str(resolved),
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            )
            with self.assertRaises(ValueError):
                b.cmd_build(args)

    def test_build_rejects_tampered_resolved_variant_flags(self):
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / "resolved.json"
            args_dict = b.build_args(b.get_variant("bazzite-tessel-mesa"))
            args_dict["BUILD_NVIDIA"] = "TRUE"
            resolved.write_text(json.dumps({
                "image": "bazzite-tessel-mesa",
                "build_args": args_dict,
            }))
            args = self.build_args(
                "--resolved-json", str(resolved),
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            )
            with self.assertRaisesRegex(ValueError, "BUILD_NVIDIA"):
                b.cmd_build(args)

    def test_build_rejects_unpinned_external_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / "resolved.json"
            args_dict = b.build_args(b.get_variant("bazzite-tessel-mesa"))
            args_dict["BASE_IMAGE"] = "ghcr.io/ublue-os/kinoite-main:45"
            resolved.write_text(json.dumps({
                "image": "bazzite-tessel-mesa",
                "build_args": args_dict,
            }))
            args = self.build_args(
                "--resolved-json", str(resolved),
                "--tag", "localhost/bazzite-tessel-mesa:raw",
            )
            with self.assertRaises(ValueError):
                b.cmd_build(args)

    def test_rechunk_rejects_mutable_chunkah_input(self):
        args = b.build_parser().parse_args([
            "--dry-run", "rechunk",
            "--raw-image", "bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
            "--chunkah-image", "quay.io/coreos/chunkah:latest",
        ])
        with self.assertRaises(ValueError):
            b.cmd_rechunk(args)

    def test_rechunk_normalizes_raw_ref_and_preserves_localhost_output(self):
        args = b.build_parser().parse_args([
            "--dry-run", "rechunk",
            "--raw-image", "bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
        ])
        output = io.StringIO()
        with mock.patch.object(b, "run") as run, contextlib.redirect_stdout(output):
            self.assertEqual(b.cmd_rechunk(args), 0)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(
            commands[0],
            ["podman", "image", "exists", "localhost/bazzite-tessel-mesa:local-proof"],
        )
        self.assertEqual(commands[1][-3], "localhost/bazzite-tessel-mesa:raw")
        self.assertEqual(commands[1][-2], "localhost/bazzite-tessel-mesa:raw")
        self.assertTrue(Path(commands[1][-1]).name.startswith("bazzite-rechunk-iid-"))
        self.assertIn("buildah from --pull=never", b.SCRUB_RUN_TMP)
        self.assertIn('--iidfile "$3"', b.SCRUB_RUN_TMP)
        self.assertIn("nullglob dotglob", b.SCRUB_RUN_TMP)
        self.assertIn("Raw image /run and /tmp must be real directories", b.SCRUB_RUN_TMP)
        self.assertNotIn("|| true", b.SCRUB_RUN_TMP)
        self.assertTrue(all("localhost/localhost/" not in part for command in commands for part in command))
        chunkah = next(command for command in commands if command[:2] == ["podman", "run"])
        self.assertEqual(chunkah[-4:], ["--output", "oci:/run/out/chunked", "--rootfs", "/chunkah"])
        chunkah_ref = b.canonical_digest_reference(b.CHUNKAH_IMAGE, "chunkah_image")
        self.assertIn(chunkah_ref, chunkah)
        cosign = next(command for command in commands if command[:2] == ["cosign", "verify"])
        self.assertEqual(cosign[-1], chunkah_ref)
        self.assertFalse(any("RepoDigests" in part for command in commands for part in command))
        self.assertFalse(any("rmi" in command for command in commands))
        self.assertEqual(
            json.loads(output.getvalue())["ref"],
            "containers-storage:localhost/bazzite-tessel-mesa:local-proof",
        )

    def test_rechunk_imports_validated_oci_output(self):
        args = b.build_parser().parse_args([
            "rechunk",
            "--raw-image", "localhost/bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
        ])
        chunkah_ref = b.canonical_digest_reference(b.CHUNKAH_IMAGE, "chunkah_image")
        pinned_digest = chunkah_ref.rsplit("@", 1)[1]
        image_id = "a" * 64
        raw_id = "b" * 64
        input_id = "c" * 64

        def fake_run(command, **kwargs):
            if command[:3] == ["podman", "image", "exists"]:
                return mock.Mock(returncode=1, stdout="")
            if command[0] == "buildah":
                self.assertEqual(command[-3], input_id)
                self.assertEqual(command[-2], "localhost/bazzite-tessel-mesa:raw")
                Path(command[-1]).write_text(f"sha256:{raw_id}\n")
            if command[:3] == ["podman", "image", "inspect"] and "{{.Digest}}" in command:
                return mock.Mock(returncode=0, stdout=pinned_digest + "\n")
            if command[:3] == ["podman", "image", "inspect"] and "{{.Id}}" in command:
                identity = input_id if command[-1].endswith(":raw") else image_id
                return mock.Mock(returncode=0, stdout=identity + "\n")
            if command[:3] == ["podman", "image", "inspect"] and "{{json .Config}}" in command:
                self.assertEqual(command[-1], raw_id)
                return mock.Mock(returncode=0, stdout='{"Cmd":["/bin/true"]}\n')
            if command[:2] == ["podman", "run"]:
                self.assertIn(f"--mount=type=image,src={raw_id},target=/chunkah", command)
                volume = next(part for part in command if part.endswith(":/chunkah-config.json:ro,Z"))
                config = json.loads(Path(volume.split(":", 1)[0]).read_text())
                self.assertEqual(config, {"Cmd": ["/bin/true"]})
            if command[:3] == ["podman", "pull", "--quiet"]:
                return mock.Mock(returncode=0, stdout=image_id + "\n")
            return mock.Mock(returncode=0, stdout="")

        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(b, "scratch_dir", return_value=temp), \
                mock.patch.object(b, "run", side_effect=fake_run) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(b.cmd_rechunk(args), 0)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertIn(["podman", "tag", image_id, "localhost/bazzite-tessel-mesa:local-proof"], commands)
        self.assertIn(
            ["podman", "image", "inspect", "--format", "{{.Id}}", "localhost/bazzite-tessel-mesa:local-proof"],
            commands,
        )

    def test_rechunk_rejects_podman_digest_mismatch(self):
        args = b.build_parser().parse_args([
            "rechunk",
            "--raw-image", "localhost/bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
        ])
        wrong_digest = "sha256:" + "0" * 64
        raw_id = "b" * 64
        input_id = "c" * 64

        def fake_run(command, **kwargs):
            if command[:3] == ["podman", "image", "exists"]:
                return mock.Mock(returncode=1, stdout="")
            if command[0] == "buildah":
                self.assertEqual(command[-3], input_id)
                Path(command[-1]).write_text(raw_id + "\n")
            if command[:3] == ["podman", "image", "inspect"] and "{{.Id}}" in command:
                return mock.Mock(returncode=0, stdout=input_id + "\n")
            if command[:3] == ["podman", "image", "inspect"] and "{{.Digest}}" in command:
                return mock.Mock(returncode=0, stdout=wrong_digest + "\n")
            return mock.Mock(returncode=0, stdout="")

        with mock.patch.object(b, "run", side_effect=fake_run) as run:
            with self.assertRaisesRegex(RuntimeError, "digest mismatch"):
                b.cmd_rechunk(args)
        inspect = next(
            call.args[0] for call in run.call_args_list
            if "{{.Digest}}" in call.args[0]
        )
        self.assertIn("{{.Digest}}", inspect)

    def test_rechunk_rejects_existing_output_before_mutation(self):
        args = b.build_parser().parse_args([
            "rechunk",
            "--raw-image", "localhost/bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
        ])
        with mock.patch.object(b, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="")
            with self.assertRaisesRegex(ValueError, "already exists"):
                b.cmd_rechunk(args)
        self.assertEqual(run.call_count, 1)

    def test_rechunk_rejects_identical_raw_and_output(self):
        args = b.build_parser().parse_args([
            "--dry-run", "rechunk",
            "--raw-image", "localhost/bazzite-tessel-mesa:raw",
            "--chunked-image", "localhost/bazzite-tessel-mesa:raw",
        ])
        with mock.patch.object(b, "run") as run, self.assertRaises(ValueError):
            b.cmd_rechunk(args)
        run.assert_not_called()

    def test_rechunk_requires_safe_readable_labels_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target"
            target.write_text("example.invalid/label=value\n")
            link = root / "link"
            link.symlink_to(target)
            invalid = root / "invalid"
            invalid.write_text("not-a-label\n")
            protected_files = []
            for name, content in {
                "boot": "containers.bootc=1\n",
                "revision": f"org.opencontainers.image.revision={'0' * 40}\n",
                "kernel": "ostree.linux=false\n",
                "tessel": "io.bazzite-tessel.commit=false\n",
                "duplicate": "example.invalid/label=one\nexample.invalid/label=two\n",
            }.items():
                path = root / name
                path.write_text(content)
                protected_files.append(path)
            for path in (root / "missing", link, invalid, *protected_files):
                with self.subTest(path=path.name):
                    args = b.build_parser().parse_args([
                        "--dry-run", "rechunk",
                        "--raw-image", "localhost/bazzite-tessel-mesa:raw",
                        "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
                        "--labels-file", str(path),
                    ])
                    with mock.patch.object(b, "run") as run, self.assertRaises(ValueError):
                        b.cmd_rechunk(args)
                    run.assert_not_called()

    def test_rechunk_accepts_custom_namespaced_labels(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            labels = root / "labels"
            labels.write_text("example.invalid/label=value\napp.kubernetes.io/name=demo\n")
            args = b.build_parser().parse_args([
                "--dry-run", "rechunk",
                "--raw-image", "localhost/bazzite-tessel-mesa:raw",
                "--chunked-image", "localhost/bazzite-tessel-mesa:local-proof",
                "--labels-file", str(labels),
            ])
            with mock.patch.object(b, "scratch_dir", return_value=temp), \
                    mock.patch.object(b, "run") as run, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(b.cmd_rechunk(args), 0)
            chunkah = next(call.args[0] for call in run.call_args_list if call.args[0][:2] == ["podman", "run"])
            self.assertIn("example.invalid/label=value", chunkah)
            self.assertIn("app.kubernetes.io/name=demo", chunkah)

    def test_rechunk_output_lock_covers_default_latest_alias(self):
        alias = "localhost/bazzite-tessel-mesa"
        output = "localhost/bazzite-tessel-mesa:latest"
        self.assertEqual(b.canonical_local_tag(alias, "chunked_image"), output)
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(b, "scratch_dir", return_value=temp):
            lock_path = b.rechunk_lock_path(output)
            with lock_path.open("a+") as held:
                b.fcntl.flock(held.fileno(), b.fcntl.LOCK_EX | b.fcntl.LOCK_NB)
                args = b.build_parser().parse_args([
                    "rechunk",
                    "--raw-image", "localhost/bazzite-tessel-mesa:raw",
                    "--chunked-image", alias,
                ])
                with mock.patch.object(b, "run") as run, self.assertRaisesRegex(ValueError, "output lock"):
                    b.cmd_rechunk(args)
                run.assert_not_called()
                b.fcntl.flock(held.fileno(), b.fcntl.LOCK_UN)

    def test_rechunk_canonicalizes_default_latest_everywhere(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(b, "scratch_dir", return_value=temp):
            args = b.build_parser().parse_args([
                "--dry-run", "rechunk",
                "--raw-image", "localhost/input",
                "--chunked-image", "localhost/output",
            ])
            with mock.patch.object(b, "run") as run, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(b.cmd_rechunk(args), 0)
            commands = [call.args[0] for call in run.call_args_list]
            self.assertEqual(commands[0], ["podman", "image", "exists", "localhost/output:latest"])
            self.assertEqual(commands[1][-3], "localhost/input:latest")
            self.assertEqual(commands[1][-2], "localhost/input:latest")
            chunkah = next(command for command in commands if command[:2] == ["podman", "run"])
            self.assertIn("--mount=type=image,src=localhost/input:latest,target=/chunkah", chunkah)

            aliased = b.build_parser().parse_args([
                "--dry-run", "rechunk",
                "--raw-image", "localhost/same",
                "--chunked-image", "localhost/same:latest",
            ])
            with mock.patch.object(b, "run") as run, self.assertRaises(ValueError):
                b.cmd_rechunk(aliased)
            run.assert_not_called()

    def test_rechunk_rejects_non_localhost_output(self):
        args = b.build_parser().parse_args([
            "--dry-run", "rechunk",
            "--raw-image", "bazzite-tessel-mesa:raw",
            "--chunked-image", "ghcr.io/example/forbidden:local-proof",
        ])
        with self.assertRaises(ValueError):
            b.cmd_rechunk(args)


if __name__ == "__main__":
    unittest.main()
