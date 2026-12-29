# Future rebase and session test

> **Phase 0 publishes no registry images.** Before publication, use only a **local development image** built from reviewed source or an explicitly exported OCI archive, and record its exact digest. After any future publication, use the signed image from `ZachrielForever/bazzite-tessel` and independently verify its digest. Never use historical registry links as current instructions. The final target has **no KDE/GNOME fallback**; any fallback mentioned below is temporary bring-up coverage only. Use a spare Bazzite installation.

## Before rebasing

- Check `rpm-ostree status` and record the current exact image, existing layered packages, pending deployment (if any), and kernel arguments.
- Match the exact local development or published variant and its verified base digest to the target machine. Do not change the base family, GPU policy, and desktop session in one untracked step.
- Pin the currently booted, known-good deployment using its actual index from `sudo ostree admin status` (`sudo ostree admin pin <index>`). Confirm that you can access the boot menu.
- Back up important files to separate storage. Back up `/etc`, especially local system overrides, and `/var/home`, including hidden files and application settings.

### Optional read-only Btrfs home snapshot

First establish that `/var/home` is itself a Btrfs subvolume and verify the filesystem layout:

```sh
findmnt -T /var/home
findmnt -T /var
sudo btrfs subvolume show /var/home
```

Only if the last command succeeds and `/var` and `/var/home` are on the **same Btrfs filesystem**, create a read-only snapshot in the persistent `/var` tree:

```sh
snapshot="/var/home-pre-tessel-$(date +%Y%m%d-%H%M%S)"
sudo btrfs subvolume snapshot -r /var/home "$snapshot"
sudo btrfs subvolume show "$snapshot"
```

Do this with applications closed (ideally while logged out of the graphical desktop) for best consistency. A parent subvolume snapshot does not recursively capture nested subvolumes or separately mounted filesystems; back those up separately. If the paths are on different filesystems, if home is not a subvolume, or if the command otherwise fails, use a conventional external backup instead. Never delete the working subvolume. A deployment rollback leaves home and persistent system configuration unchanged.

## Runtime check

Record the exact successful build digest, Bazzite base digest, Tessel source commit, and hardware. Work through this checklist without changing unrelated configuration:

- [ ] Game Mode starts normally after the rebase.
- [ ] Controller, Wi-Fi, audio and GPU acceleration work in Game Mode.
- [ ] During temporary bring-up only, `steamosctl get-valid-desktop-sessions` lists `tessel.desktop` and the original session. The final no-fallback image must instead list Tessel and no KDE/GNOME fallback session.
- [ ] `steamosctl get-default-desktop-session` returns `tessel.desktop`.
- [ ] Steam's **Switch to Desktop** launches Tessel.
- [ ] Tessel desktop is Wayland; display scaling, multi-monitor, refresh rate and VRR work as expected.
- [ ] App startup, file manager, terminal, network, notifications, keyring and Polkit prompts work.
- [ ] Flatpak file chooser and PipeWire screen sharing work using the appropriate Tessel/GTK portals.
- [ ] Suspend/resume works on the target hardware.
- [ ] Tessel’s **Return to Gaming Mode** menu entry returns to Steam (it uses the native Bazzite helper plus Tessel’s own compositor exit).
- [ ] Repeat the Steam–Tessel round trip and reboot.
- [ ] During temporary bring-up only, the original fallback can still start through SDDM. Final acceptance instead proves that no KDE/GNOME fallback session or desktop environment remains.

Useful diagnostics, from the logged-in desktop user:

```sh
printf 'Desktop=%s Session=%s\n' "$XDG_CURRENT_DESKTOP" "$XDG_SESSION_TYPE"
steamosctl get-valid-desktop-sessions
steamosctl get-default-desktop-session
systemctl --user status bazzite-tessel-default-session.service
systemctl --user status steamos-manager.service
journalctl --user -b -u bazzite-tessel-default-session.service -u steamos-manager.service
journalctl -b -u sddm
journalctl -b -t tessel-session
```

If the Return to Gaming Mode entry fails, inspect the bridge and SDDM before manually logging out:

```sh
journalctl --user -b -u bazzite-tessel-return-to-gamemode.service
journalctl -b -u sddm
```

SteamOS Manager sets a temporary SDDM session and stops `graphical-session.target`; the Tessel compositor runs directly under SDDM and may still need its own exit. The menu's transient bridge preserves the native switch command, requesting `tessel-wc --exit` only if the switch succeeded and the initiating user's exact compositor is still running. The general Bazzite helper is untouched. This is a source-derived integration, not evidence that the actual transition has been tested.

Logs can contain usernames, paths, connected devices and other system information. Inspect before sharing.

## If something fails

Boot the pinned original deployment from the boot menu; use `sudo rpm-ostree rollback` only when the desired previous deployment is available. Reboot. If SteamOS Manager retains the Tessel desktop setting, restore the original desktop using the matching one of:

- KDE: `steamosctl set-default-desktop-session plasma.desktop`
- GNOME: `steamosctl set-default-desktop-session gnome.desktop`

If a user setting has changed, recover the specific affected files from the backup or read-only snapshot after exiting the graphical session. Do not replace a live home directory wholesale. Do not use destructive package resets, SELinux policy changes, or forced erasures as a first response.

## Exit criteria

Local hardware evaluation may begin with a recorded local development image. Wider testing or publication requires a successful future build, a verified signed digest, both directions of the session switch working on real hardware, and a final image with no KDE/GNOME fallback. Any original-desktop retention is temporary bring-up scaffolding and must be removed with evidence before publication.
