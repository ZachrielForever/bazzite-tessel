# Disposable-VM testing and evidence

> **Use only a local development image or an explicitly exported OCI archive with a recorded digest.** Builds and boot tests are isolated from the host. Never rebase Helius or another daily-use machine for this experiment. Current testing uses **virtual hardware**; physical GPU passthrough is **deferred**.

The final target has **no KDE/GNOME fallback** sessions or desktop environments. Current `bring-up` images may retain base-desktop material while integration is debugged. The exact package manifest is **pending**, so a boot or a green `bootc container lint` result is not final acceptance evidence.

## Before starting a VM

- Record the raw and local-proof image digests, `build.py pins` output, `build_files/download-pins.json`, Tessel commit, Bazzite source commit, kernel/driver/firmware NEVRAs, and the OCI archive checksum.
- Use a new snapshotable qcow2 overlay or equivalent disposable disk. Keep the base image unchanged so every attempt can be rolled back.
- Do not stop, redefine, snapshot, overwrite, or prune the existing `bazzite-tessel`, `bazzite-tessel-visual-proof-14`, or `win2k3` VMs and their disks.
- Record CPU, memory, firmware, disk, network, display, USB, and GPU configuration before boot.
- Confirm the recovery path inside the disposable environment. Physical VFIO is not part of the current test pass; any future attempt needs separate approval, a reviewed XML, and a tested host recovery/rollback plan.

## Mesa virtual-GPU tests

Configure virtio-gpu with virgl, and Venus where available. Software rendering is useful for session testing but is not GPU acceleration evidence.

- [ ] Boot reaches the expected Game Mode or Tessel Desktop Mode without a KDE/GNOME fallback being selected.
- [ ] `eglinfo -B` and `vulkaninfo --summary` identify the intended virtual renderer; record the actual output rather than assuming acceleration.
- [ ] Game Mode starts, controllers and audio work, and Steam can switch to Tessel Desktop Mode.
- [ ] Tessel's Return to Game Mode entry uses the native switch first and returns successfully.
- [ ] Repeat both directions, reboot, and verify that the saved session choice is preserved.
- [ ] Seed an invalid persisted Plasma default and verify the versioned setup migrates only that value to Tessel; a valid Tessel default and the separate Game Mode/Desktop Mode login choice remain unchanged.
- [ ] In a snapshot-disposable VM, make the autologin helper fail and verify `display-manager.service` does not start because the helper is required. Restore the snapshot afterward.
- [ ] `steamosctl get-default-desktop-session` returns `tessel.desktop` when Desktop Mode is selected.
- [ ] App startup, terminal, files, networking, notifications, keyring, and Polkit prompts work.
- [ ] Flatpak file dialogs and PipeWire screen sharing use the intended Tessel/GTK portals.
- [ ] Printing, Wi-Fi, multi-monitor layout, scaling, refresh rate, VRR, and suspend/resume are tested only to the extent the virtual hardware models them; record every limitation.

Useful Mesa-only diagnostics inside the VM:

```sh
steamosctl get-valid-desktop-sessions
steamosctl get-default-desktop-session
journalctl --user -b -u steamos-manager.service
journalctl -b -u sddm
```

## NVIDIA Open virtual-hardware tests

Virtual hardware can test image assembly and userspace behavior, not the physical RTX 3060 driver.

- [ ] Boot/autologin selects `tessel.desktop` directly.
- [ ] No Game Mode session, Return shortcut, Steam autostart, SteamOS Manager platform config, or dependent autologin hook is present.
- [ ] Existing system and global-user SteamOS/Game Mode units are masked and have no wants/requires links; the session inventory contains only Tessel and the explicitly temporary Plasma scaffold.
- [ ] The retired session-resetting user service and KDE/GNOME display bootstrap are absent.
- [ ] A forced autologin-helper failure prevents `display-manager.service` from starting; restore the disposable snapshot afterward.
- [ ] Tessel startup, apps, networking, audio, keyring, Polkit, Flatpak dialogs, and screen sharing work to the extent virtual hardware permits.
- [ ] `/usr/share/ublue-os/tessel/nvidia-modules.txt` and the RPM transaction reports are recorded as static evidence only.
- [ ] Physical NVIDIA Open driver behavior, hybrid displays, VRR, and suspend/resume remain explicitly untested and deferred.

## Both variants

- [ ] Save `session-inventory.txt`, `validation.txt`, `artifact.json`, before/after RPM reports, `rpm-missing.txt`, and `rpm-critical.txt` from `/usr/share/ublue-os/tessel/`.
- [ ] Audit every Wayland/X11 session, display-manager link and requires/wants entry, autostart entry, and portal backend. The current allowlist's `plasma.desktop` entry is temporary bring-up scaffolding; final acceptance requires its reviewed removal and a new explicit allowlist, not merely the absence of one known file.
- [ ] Test bootc/uupd update and rollback only inside a disposable VM using a documented local-image transport. Record the exact source and destination digests and prove the previous deployment can be selected again.
- [ ] Collect `journalctl -b`, `bootc status`, SDDM logs, Tessel logs, and relevant user-unit logs. Inspect logs for personal information before sharing.
- [ ] Record failures with the image digest and VM configuration; do not hide dependency problems with `--allowerasing`, forced driver replacement, SELinux changes, or host configuration edits.

## Exit criteria

Current success means only `static-bring-up-checks-passed`. Wider testing requires the reviewed no-fallback **package manifest**, successful disposable-VM session tests, update/rollback evidence, and independent review. Publication additionally requires a separately reviewed workflow and a verified signed digest.

Physical-driver acceptance criteria remain deferred until virtual testing is exhausted and a separate physical-passthrough plan is approved. No result in this document authorizes a host rebase, driver change, VFIO binding, SSH change, or modification of existing VMs.
