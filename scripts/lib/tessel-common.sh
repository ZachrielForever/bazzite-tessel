#!/usr/bin/env bash
# Shared install helpers for Bazzite Tessel variant images (variant matrix).
#
# Source-only library: sourcing this file must have no side effects (no
# package transactions, no file writes, no set options). Every variant
# installer (scripts/install-tessel-amd.sh, scripts/install-tessel-nvidia-open.sh)
# sources this file inside the image build and calls the shared helpers, so
# proven fixes live in ONE place and both variants inherit them — see
# docs/VARIANTS.md. Variant-specific policy (gaming track, session defaults,
# visuals) stays in the variant installers.
#
# The build mounts this file read-only at /run/tessel-common.sh (override with
# TESSEL_COMMON_LIB for fixture testing); installers fail loudly if it is
# missing.

# --- GTK4 background-effects conflict: session-wide disable (SHARED) ---------
# Proven root cause (live VM testing, not re-derived here): gtk4-4.24.1-1.fc45
# automatically binds the Wayland protocol ext_background_effect_manager_v1 and
# creates an ext_background_effect_surface_v1 for every new surface. Tessel's
# blur client also creates an effect per surface, and the protocol allows only
# ONE effect object per surface. The compositor raises "Protocol error 0 on
# object ext_background_effect_manager_v1" and the GTK app's Wayland connection
# is killed (Error 71 / Lost connection), taking down every stock GTK4 app.
# The verified workaround is GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1.
# core-graphics-override.patch applies this only during dock/shell GTK startup
# (GraphicsOverride); this helper extends it SESSION-WIDE via image config in
# BOTH variants. Dock/shell blur is preserved: their effects come from
# Tessel's own blur client, not GTK's binding.
#
# Two launch paths read different files, so BOTH are covered (neither alone
# reaches GTK apps launched the other way):
#   * systemd user services read /etc/environment.d (shared payload copied by
#     each variant Containerfile from system_files/etc/environment.d/, hash-
#     verified here);
#   * plasmalogin/PAM sessions read /etc/environment via pam_env (appended
#     below, idempotent and fail-closed).
#
# Anti-drift: the protocol string is pinned to GTK_BACKGROUND_EFFECT_PROTOCOL
# in scripts/patches/background-effects/core-graphics-override.patch by
# tests/test_variants.py.
tessel_gtk4_background_effects_fix() {
    local gtk4_env_conf=/etc/environment.d/90-tessel-gtk4-background-effects.conf
    local gtk4_colors_css=/etc/skel/.config/gtk-4.0/colors.css

    for payload in "$gtk4_env_conf" "$gtk4_colors_css"; do
        if [[ ! -f "$payload" ]]; then
            echo "Missing GTK4 fix payload: $payload" >&2
            return 1
        fi
    done

    sha256sum -c - <<'GTK4_HASHES'
76c4b9ef4e3ed9e93e1b6c11eb168b9a5f86c1fb27018db3b51fa0736a5b9ed4  /etc/environment.d/90-tessel-gtk4-background-effects.conf
a6fbd9d39365b2a7e2606909de40c845a371e6c656bb9359ca155a2d17e7740f  /etc/skel/.config/gtk-4.0/colors.css
GTK4_HASHES
    printf '%s\n' "GTK4 fix payloads: environment.d conf + skel colors.css present, SHA256 verified"

    # The base skel gtk.css line 1 is "@import 'colors.css';" but the base ships
    # no colors.css, so every GTK4 app logs "No such file or directory". The
    # placeholder payload above satisfies the import for NEW accounts (skel is
    # copied at useradd time). Already-deployed users keep their old skel copy
    # and would need to run: touch ~/.config/gtk-4.0/colors.css
    test -f /etc/skel/.config/gtk-4.0/gtk.css
    grep -qxF "@import 'colors.css';" /etc/skel/.config/gtk-4.0/gtk.css

    # INTENTIONAL /etc CHANGE (preservation evidence): pam_env (plasmalogin)
    # reads /etc/environment; append the disable idempotently and fail-closed.
    # An existing GDK_WAYLAND_DISABLE line must already be exactly ours (safe
    # on re-run); any other value is refused rather than clobbered, and
    # unrelated lines are preserved byte-for-byte. On rpm-ostree/bootc rebases
    # /etc is three-way merged, as with other deliberate /etc defaults.
    python3 - /etc/environment <<'PYENVIRONMENT'
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
line = "GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1"
if path.exists():
    text = path.read_text()
    existing = [l for l in text.splitlines() if l.startswith("GDK_WAYLAND_DISABLE=")]
    if existing:
        assert all(l == line for l in existing), (
            f"Unexpected GDK_WAYLAND_DISABLE in {path}: {existing!r}"
        )
    else:
        with path.open("a") as handle:
            if text and not text.endswith("\n"):
                handle.write("\n")
            handle.write(line + "\n")
else:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(line + "\n")
PYENVIRONMENT
    grep -qxF 'GDK_WAYLAND_DISABLE=ext_background_effect_manager_v1' /etc/environment
    printf '%s\n' "GTK4 background-effects disable: /etc/environment append (guarded, idempotent)"
}
