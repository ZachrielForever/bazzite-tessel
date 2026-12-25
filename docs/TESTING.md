# First rebase and session test

> **Variant matrix note:** this checklist targets the **`amd` variant**
> (gaming track included — Game Mode ↔ Tessel session switching). The
> **`nvidia-open` variant** is desktop-only (GameMode suppressed per user
> request); for it, skip the Game Mode / Return to Gaming Mode items and
> validate the desktop session, visuals, and the shared GTK4 fix instead. See
> [VARIANTS.md](VARIANTS.md), [AMD.md](AMD.md), and
> [NVIDIA-OPEN.md](NVIDIA-OPEN.md).
>
> **BPM deferral (user decision 2026-12-25):** Big Picture Mode / gaming-mode
> switch work is DEFERRED. The "Return to Gaming Mode" desktop entry is
> **pulled from the AMD image** until BPM resumes (the helper binary and
> default-session unit remain). Treat every Game Mode / steamosctl /
> Return-to-Gaming-Mode checklist item below as **deferred** — do not expect
> them to work, and do not file them as image defects. The steamos-manager
> root-daemon startup failure on this base is documented in
> `amd-gamemode-failure-chain.md` (scratch) and is out of scope while BPM is
> deferred.

**Do not run these commands until the chosen image variant has completed successfully, its package is public, and you have independently verified the exact signed digest using the README.** Use a spare Bazzite installation if available.

## Before rebasing

- Check `rpm-ostree status` and record the current exact image, existing layered packages, pending deployment (if any), and kernel arguments.
- Match KDE to the KDE-based image or GNOME to the GNOME-based image. Do not change both the base desktop and the session in one test.
- Pin the currently booted deployment as described in the README. Confirm that you can access the boot menu.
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
- [ ] `steamosctl get-valid-desktop-sessions` lists `tessel.desktop` and the original desktop session.
- [ ] `steamosctl get-default-desktop-session` returns `tessel.desktop`.
- [ ] Steam's **Switch to Desktop** launches Tessel.
- [ ] Tessel desktop is Wayland; display scaling, multi-monitor, refresh rate and VRR work as expected.
- [ ] App startup, file manager, terminal, network, notifications, keyring and Polkit prompts work.
- [ ] Flatpak file chooser and PipeWire screen sharing work using the appropriate Tessel/GTK portals.
- [ ] Suspend/resume works on the target hardware.
- [ ] Tessel’s **Return to Gaming Mode** menu entry returns to Steam (it uses the native Bazzite helper plus Tessel’s own compositor exit).
- [ ] Repeat the Steam–Tessel round trip and reboot.
- [ ] Plasma/GNOME fallback can still start through SDDM.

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

## Booted-system verification (read-only, user-run; fix/bazzite-ification 2026-12-25)

Run these from a terminal on the booted image — they confirm what container
probes (`matchpathcon` against the image policy) already showed statically:

```sh
# SELinux labels of the variant's new /etc files (expect etc_t; /etc/greetd -> xdm_etc_t)
ls -Z /etc/environment.d/ /etc/skel/.config/gtk-4.0/ /etc/tessel/ \
      /etc/xdg/xdg-desktop-portal-tessel/ /etc/environment /etc/pam.d/passwd \
      /etc/security/limits.d/10-gamemode.conf /etc/greetd/ 2>&1
# Policy expectation for the same paths (must agree with ls -Z)
matchpathcon /etc/environment.d/90-tessel-gtk4-background-effects.conf \
             /etc/skel/.config/gtk-4.0/colors.css /etc/tessel/displays/cfg.yaml \
             /etc/xdg/xdg-desktop-portal-tessel/config /etc/greetd/config.toml

# Image identity (fix/bazzite-ification): the MOTD source fields must show the
# project identity, not the base's
jq '{image_name, "image-name", vendor: ."image-vendor", ref: ."image-ref", version, commit: ."tessel-commit"}' \
   /usr/share/ublue-os/image-info.json
grep -E '^(VARIANT_ID|IMAGE_ID|PRETTY_NAME|BUILD_ID)=' /usr/lib/os-release
/usr/libexec/ublue-motd        # MOTD must render the project identity

# Tessel just recipes (fix/bazzite-ification, user-approved 2026-12-25):
ujust --list | grep tessel          # tessel-about / tessel-verify / tessel-motd listed
ujust tessel-about                 # identity: bazzite-tessel-<variant>, vendor andy10115
ujust tessel-verify                 # all shared payload hashes OK
ujust tessel-motd                   # MOTD renders the project identity

# Greeter wallpaper repoint: the referenced file must exist
grep -E '^(Image|PreviewImage)=' /usr/lib/plasmalogin/defaults.conf
test -f /usr/share/wallpapers/convergence.jxl && echo "wallpaper OK"

# Fish vendor greeting/prompt present with pinned hashes
sha256sum /usr/share/fish/vendor_functions.d/fish_greeting.fish \
          /usr/share/fish/vendor_functions.d/fish_prompt.fish

# GTK4 fix present via BOTH launch paths
grep -x 'GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1' /etc/environment
cat /etc/environment.d/90-tessel-gtk4-background-effects.conf | tail -1

# The pulled desktop entry must be ABSENT (BPM deferred)
test ! -e /usr/share/applications/bazzite-tessel-return-to-game-mode.desktop \
  && echo "gaming-mode desktop entry pulled (expected while BPM is deferred)"

# Visible rebrand (fix/bazzite-ification, user-approved 2026-12-25, fix3):
# the dock app-menu button must show the COLORED Bazzite logo (blue->purple
# gradient with white cube marks — the default on both bar variants since
# fix3), NOT the old "n"-with-penguin mark — visual check on the dock
# (leftmost button of the centered group). The embedded mark assets were
# replaced at the source level.
strings /usr/lib/tessel/tessel-dock | grep -i nobara
#   expect: NO output (the old mark's SVG comments are gone from the binary)
strings /usr/lib/tessel/tessel-settings | grep -i nobara
#   expect: only the two "GTK themes (Nobara)" code-comment lines (allowed
#   internal reference, deliberately not touched)
strings /usr/lib/tessel/tessel-welcome | grep -i nobara
#   expect: only the one "GTK themes (Nobara)" code-comment line (allowed)
# The colored gradient is embedded in the dock binary (fix3 default):
strings /usr/lib/tessel/tessel-dock | grep -c '0047AB'
#   expect: >= 1 (the gradient stop color of the colored Bazzite logo)
# The default-wallpaper override carries no old-branding reference; the
# Bazzite convergence cube is the first candidate, Tessel Slate the fallback
# (fix3, user-approved default):
grep -ri nobara /etc/tessel/default-wallpapers
#   expect: NO output
grep -v '^#' /etc/tessel/default-wallpapers | grep -v '^$'
#   expect: /usr/share/wallpapers/convergence.png then
#           /usr/share/wallpapers/tessel/slate-3840x2160.png
# The default wallpaper artwork itself is present (base-image file):
test -f /usr/share/wallpapers/convergence.png && echo "convergence cube OK"
```

## If something fails

Boot the pinned original deployment from the boot menu; use `sudo rpm-ostree rollback` only when the desired previous deployment is available. Reboot. If SteamOS Manager retains the Tessel desktop setting, restore the original desktop using the matching one of:

- KDE: `steamosctl set-default-desktop-session plasma.desktop`
- GNOME: `steamosctl set-default-desktop-session gnome.desktop`

If a user setting has changed, recover the specific affected files from the backup or read-only snapshot after exiting the graphical session. Do not replace a live home directory wholesale. Do not use destructive package resets, SELinux policy changes, or forced erasures as a first response.

## Exit criteria

This project is ready for wider testing only when the build succeeds, the signed digest is verified, and both directions of the session switch work on real hardware. Keeping the original desktop is intentional during this phase. Removing it is a separate decision after runtime checks pass.
