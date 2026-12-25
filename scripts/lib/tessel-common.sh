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

# --- Image identity regeneration (fix/bazzite-ification, 2026-12-25) ---------
# Stop reporting as the base: regenerate /usr/share/ublue-os/image-info.json
# and the identifying /usr/lib/os-release fields for the composed variant,
# mirroring upstream Bazzite's build_files/image-info.sh (which regenerates
# both at image build time) with this project's strings.
#
# CONFIRMED STRINGS (user decision 2026-12-25, via main agent — shared-project
# branding chosen over the personal namespace):
#   image-name     = bazzite-tessel-<variant>   (variant: amd | nvidia-open)
#   image-vendor   = andy10115
#   image-ref      = ostree-image-signed:docker://ghcr.io/andy10115/bazzite-tessel-<variant>
# NOTE: the image-ref records the project's canonical registry namespace; it
# does NOT decide the delivery method for any given machine (local
# containers-storage / oci-archive transfer remains a separate decision).
#   image-tag      = stable ; image-branch = stable   (matches lorica:stable)
#   version        = the BASE version (base date, e.g. 45.20261221), read from
#                      the base image-info.json — "derived from the base date"
#   version-pretty = "Bazzite Tessel <variant> (F<version>)"
#   tessel-commit  = the built RPM set commit (extra traceability field; MOTD
#                      reads only the upstream fields, so this is additive)
#
# Safety carve-outs (deliberate, documented): os-release ID, ID_LIKE,
# VERSION_ID, VERSION, NAME, CPE_NAME, ANSI_COLOR, LOGO, HOME_URL and every
# other field stay byte-identical to the base. Only VARIANT_ID, IMAGE_ID,
# BUILD_ID, BOOTLOADER_NAME, OSTREE_VERSION and PRETTY_NAME are rewritten —
# each guarded exactly-one-match, fail-closed on any unexpected layout, with
# the base line's quoting style preserved. Rationale: ID/VERSION_ID feed dnf
# repo variables, grub EFIDIR and vendor tooling; VARIANT_ID/IMAGE_ID are the
# display identity (fastfetch/neofetch), and the MOTD reads image-info.json
# (/etc/profile.d/user-motd.sh + /usr/share/ublue-os/motd/env.sh), so the MOTD
# shows this project's identity after the rewrite. uupd does NOT read
# image-info.json (it derives the image ref from `bootc status`).
#
# The python block (PYIDENTITY) takes the target paths as arguments so the
# behavioral fixtures can execute the REAL block against temp files, exactly
# like the PYENVIRONMENT/PYCONF blocks (tests/test_variants.py,
# tests/test_amd.py). Usage: tessel_image_identity <variant> <tessel-commit>
tessel_image_identity() {
    local variant="$1"
    local tessel_commit="$2"
    case "$variant" in
        amd|nvidia-open) ;;
        *) echo "tessel_image_identity: unknown variant: $variant" >&2; return 1 ;;
    esac
    [[ "$tessel_commit" =~ ^[0-9a-f]{40}$ ]] || {
        echo "tessel_image_identity: tessel commit must be 40-hex, got: $tessel_commit" >&2
        return 1
    }
    local image_info=/usr/share/ublue-os/image-info.json
    local os_release=/usr/lib/os-release
    test -f "$image_info" || { echo "base image-info.json missing: $image_info" >&2; return 1; }
    test -f "$os_release" || { echo "base os-release missing: $os_release" >&2; return 1; }
    python3 - "$image_info" "$os_release" "$variant" "$tessel_commit" <<'PYIDENTITY'
import json
import pathlib
import re
import sys

info_path = pathlib.Path(sys.argv[1])
release_path = pathlib.Path(sys.argv[2])
variant = sys.argv[3]
commit = sys.argv[4]

# --- read the BASE identity (fail loud on unexpected layout) ---------------
base_info = json.loads(info_path.read_text())
for key in ("base-image-name", "fedora-version", "version"):
    if not isinstance(base_info.get(key), str) or not base_info[key]:
        print(f"identity gate: base image-info.json missing string field {key!r}",
              file=sys.stderr)
        sys.exit(1)
base_name = base_info["base-image-name"]
fedora_version = base_info["fedora-version"]
version = base_info["version"]

if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", variant):
    print(f"identity gate: unsafe variant name {variant!r}", file=sys.stderr)
    sys.exit(1)

image_name = f"bazzite-tessel-{variant}"
vendor = "andy10115"  # CONFIRMED 2026-12-25 (shared-project branding)
image_ref = f"ostree-image-signed:docker://ghcr.io/{vendor}/{image_name}"
version_pretty = f"Bazzite Tessel {variant} (F{version})"

new_info = {
    "image-name": image_name,
    "image-vendor": vendor,
    "image-ref": image_ref,
    "image-tag": "stable",
    "image-branch": "stable",
    "base-image-name": base_name,
    "fedora-version": fedora_version,
    "version": version,
    "version-pretty": version_pretty,
    "tessel-commit": commit,
}

# --- guarded os-release rewrite plan (identifying fields only) ---------------
# Validate EVERY target key before writing anything (atomic fail-closed): each
# key must appear EXACTLY once; the base line's quoting style is preserved;
# every other line stays byte-for-byte. Fail loud otherwise.
targets = {
    "VARIANT_ID": image_name,
    "IMAGE_ID": f"{image_name}-{version}",
    "BUILD_ID": version_pretty,
    "BOOTLOADER_NAME": version_pretty,
    "OSTREE_VERSION": version,
    "PRETTY_NAME": f"Bazzite Tessel {variant}",
}
text = release_path.read_text()
lines = text.splitlines(keepends=True)
planned = []  # (line_index, new_line)
for key, value in targets.items():
    pattern = re.compile(rf"^{re.escape(key)}=(.*)$")
    matches = [i for i, line in enumerate(lines) if pattern.match(line.rstrip("\n"))]
    if len(matches) != 1:
        print(f"identity gate: expected exactly one {key}= line in os-release, "
              f"found {len(matches)}; refusing to write", file=sys.stderr)
        sys.exit(1)
    i = matches[0]
    line = lines[i].rstrip("\n")
    ending = "\n" if lines[i].endswith("\n") else ""
    old_value = pattern.match(line).group(1)
    # preserve the base line's quoting style
    if old_value.startswith('"') and old_value.endswith('"') and len(old_value) >= 2:
        new_line = f'{key}="{value}"'
    elif old_value.startswith("'") and old_value.endswith("'") and len(old_value) >= 2:
        new_line = f"{key}='{value}'"
    else:
        new_line = f"{key}={value}"
    planned.append((i, new_line + ending))

# All validation passed — now write both files.
info_path.write_text(json.dumps(new_info, indent=2) + "\n")
for i, new_line in planned:
    lines[i] = new_line
release_path.write_text("".join(lines))

# post-write verification: re-parse and assert the identity fields
check = json.loads(info_path.read_text())
assert check["image-name"] == image_name
assert check["image-ref"] == image_ref
assert check["version"] == version
assert check["base-image-name"] == base_name
assert check["tessel-commit"] == commit
final = release_path.read_text()
for key, value in targets.items():
    m = re.search(rf"^{re.escape(key)}=(.*)$", final, flags=re.M)
    assert m, f"post-write check: {key} missing"
    got = m.group(1).strip('"\'')
    assert got == value, f"post-write check: {key}={got!r} != {value!r}"
print(f"identity: image-info.json + os-release regenerated for {image_name} "
      f"(version {version}, commit {commit[:12]})")
PYIDENTITY
    # shell-level post-write proofs (fail-closed; quoting-agnostic)
    grep -qE "^VARIANT_ID=\"?bazzite-tessel-$variant\"?$" "$os_release"
    jq -er --arg n "bazzite-tessel-$variant" '."image-name" == $n' "$image_info" >/dev/null
    jq -er --arg c "$tessel_commit" '."tessel-commit" == $c' "$image_info" >/dev/null
    printf '%s\n' "image identity: regenerated for bazzite-tessel-$variant (guarded, fail-closed)"
}
