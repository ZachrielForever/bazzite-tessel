#!/usr/bin/env bash
# Run only inside a disposable Fedora build container.
set -Eeuo pipefail
trap 'echo "RPM build failed at line $LINENO: $BASH_COMMAND" >&2' ERR
export LC_ALL=C.UTF-8
: "${FEDORA_VERSION:=45}"
: "${TESSEL_REF:=main}"
: "${TESSEL_PATCH_DIR:=/build-patches/background-effects}"
: "${OUT:=/out}"
: "${CARGO_BUILD_JOBS:=2}"
export CARGO_BUILD_JOBS
[[ "$(rpm -E '%fedora')" == "$FEDORA_VERSION" ]] || { echo "Wrong Fedora builder" >&2; exit 1; }
mkdir -p "$OUT/rpms" "$OUT/logs" /work/{sources,rpmbuild,cargo-target}
[[ -d "$TESSEL_PATCH_DIR" ]] || {
    echo "Downstream patch directory is missing: $TESSEL_PATCH_DIR" >&2
    exit 1
}
(
    cd "$TESSEL_PATCH_DIR"
    sha256sum --strict -c SHA256SUMS
)
cp "$TESSEL_PATCH_DIR/SHA256SUMS" "$OUT/patch-inputs.sha256"
cp "$TESSEL_PATCH_DIR/components.json" "$OUT/patch-components.json"
# Compilers and dependencies are deliberately absent from the finished OS.
dnf5 -y install git curl tar gzip xz findutils python3 rpm-build rpmdevtools \
    redhat-rpm-config dnf5-plugins cargo rust gcc gcc-c++ make patch
git clone https://github.com/GloriousEggroll/tessel-desktop.git /work/tessel
cd /work/tessel
git checkout --detach "$(git rev-parse --verify --end-of-options "$TESSEL_REF^{commit}")"
git rev-parse HEAD | tee "$OUT/tessel-commit.txt"
specdir="$PWD/distribution/fedora"
meta="$specdir/tessel-meta/tessel-meta.spec"
test -f "$meta"
# The Nobara wallpaper collection is distribution branding. Tessel's own Slate
# wallpaper ships in tessel-wallpapers. Keep the other two non-core helpers
# optional so Fedora can resolve the desktop even if they are not packaged.
sed -i -E \
  -e '/^Requires:[[:space:]]+nobara-community-wallpapers([[:space:]]|$)/d' \
  -e 's/^Requires:([[:space:]]+)(papirus-folders|pdf4qt)([[:space:]]|$)/Recommends:\1\2\3/' \
  "$meta"

# Fedora 45 uses libinput 1.33, which added CAMERA_LENS_COVER. Older bundled
# wlroots handles unsupported switches by logging and returning, but the enum
# switch triggers -Werror=switch without a default. Preserve that behavior and
# all warning checks; apply only when the original upstream code still matches.
wc="$specdir/tessel-wc/tessel-wc.spec"
wc_patch="$(dirname "$wc")/bazzite-libinput-unknown-switch.patch"
wc_path=components/wc/subprojects/wlroots/backend/libinput/switch.c
wc_commit=$(rpmspec -P "$wc" | sed -nE 's@^Source0:[[:space:]]+.*archive/([^/]+)/.*@\1@p')
[[ "$wc_commit" =~ ^[0-9a-f]{40}$ ]]
cat > "$wc_patch" <<'PATCH'
--- a/components/wc/subprojects/wlroots/backend/libinput/switch.c
+++ b/components/wc/subprojects/wlroots/backend/libinput/switch.c
@@ -37,6 +37,10 @@ static bool switch_type_from_libinput(enum libinput_switch type, enum wlr_switch_
 		*out = WLR_SWITCH_TYPE_KEYPAD_SLIDE;
 		return true;
 #endif
+	/* Ignore switch types wlroots doesn't implement (e.g. camera lens cover
+	 * in libinput 1.33). The caller already handles a false return. */
+	default:
+		break;
 	}
 	return false;
 }
PATCH
wc_source=$(mktemp /work/wc-switch.XXXXXX)
git show "$wc_commit:$wc_path" > "$wc_source"
if patch --batch --forward --fuzz=0 --dry-run "$wc_source" < "$wc_patch"; then
    python3 - "$wc" <<'PY'
import pathlib
import re
import sys

spec = pathlib.Path(sys.argv[1])
text = spec.read_text()
text, n = re.subn(r"^(Source0:.*)$", r"\1\nPatch900:       bazzite-libinput-unknown-switch.patch", text, flags=re.M)
assert n == 1, "Unknown tessel-wc Source0 layout"
text, n = re.subn(r"^(%autosetup) -n (tessel-desktop-.*)$", r"\1 -p1 -n \2", text, flags=re.M)
assert n == 1, "Unknown tessel-wc %autosetup layout"
text, n = re.subn(r"^(Release:[^\n]+)$", r"\1.bazzite1", text, flags=re.M)
assert n == 1, "Unknown tessel-wc release layout"
spec.write_text(text)
PY
    echo "Applying the Fedora 45 libinput compatibility patch to tessel-wc $wc_commit"
else
    echo "Compatibility patch no longer matches; compiling upstream compositor unchanged"
fi
rm -f "$wc_source"

# Carry only the reviewed downstream fixes whose exact source pins and patch
# identities are configured in the read-only patch manifest. Any mismatch is
# fatal; an unpatched fallback must never be published as a fixed build.
patch_component_output=$(
    python3 - "$TESSEL_PATCH_DIR/components.json" <<'PY'
import json
import re
import sys

with open(sys.argv[1]) as handle:
    components = json.load(handle)["components"]
if not isinstance(components, dict):
    raise ValueError("components must be an object")
for name in sorted(components):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
        raise ValueError(f"unsafe component name: {name!r}")
    print(name)
PY
)
[[ -n "$patch_component_output" ]] || {
    echo "No downstream patch components configured" >&2
    exit 1
}
mapfile -t patch_components <<<"$patch_component_output"
for component in "${patch_components[@]}"; do
    component_spec="$specdir/tessel-$component/tessel-$component.spec"
    test -f "$component_spec"
    python3 "$TESSEL_PATCH_DIR/apply_patches.py" \
      --patch-dir "$TESSEL_PATCH_DIR" --component "$component" "$component_spec"
done

# Use upstream specs and their exact per-component source commits and lockfiles.
# A shared build root avoids compiling GTK bindings dozens of times. No Nobara
# binary repo or copied .fc44 libraries. Downstream component changes are
# explicit, manifest-verified, and fail closed on any source/patch mismatch.
mapfile -t remaining_specs < <(find "$specdir" -mindepth 2 -maxdepth 2 -name '*.spec' ! -name 'tessel-meta.spec' ! -name 'tessel-wc.spec' | sort)
# The private compositor builds first, so a changed graphics/input API fails fast.
specs=("$wc" "${remaining_specs[@]}" "$meta")
(( ${#specs[@]} > 20 )) || { echo "Unexpectedly few RPM specs" >&2; exit 1; }
dnf5 -y builddep "${specs[@]}" | tee "$OUT/logs/builddep.log"

prepare_sources() {
    local spec="$1" url name commit lock work relative
    local expanded
    expanded=$(rpmspec -P "$spec")
    while IFS= read -r url; do
        [[ -n "$url" ]] || continue
        name=${url##*/}
        case "$url" in
          https://github.com/GloriousEggroll/tessel-desktop/archive/*)
            [[ -s /work/sources/$name ]] && continue
            commit=${url%/*}; commit=${commit##*/}
            git cat-file -e "$commit^{commit}"
            git archive --format=tar.gz --prefix="tessel-desktop-$commit/" \
                --output="/work/sources/$name" "$commit"
            ;;
          https://github.com/GloriousEggroll/tessel-desktop/raw/*)
            relative=${url#*/raw/}; commit=${relative%%/*}; relative=${relative#*/}
            # A wallpaper filename may be unchanged across different commits.
            git show "$commit:$relative" > "/work/sources/$name"
            ;;
          https://github.com/GloriousEggroll/tessel-desktop/releases/download/vendor-*)
            [[ -s /work/sources/$name ]] && continue
            lock=${name##*-}; lock=${lock%.tar.xz}
            commit=$(sed -nE 's@^Source[0-9]*:[[:space:]]+.*archive/([^/]+)/.*@\1@p' <<<"$expanded" | head -n1)
            [[ -n "$commit" ]]
            work=$(mktemp -d /work/vendor.XXXXXX)
            mkdir "$work/src"
            git archive "$commit" | tar -x -C "$work/src"
            [[ "$(sha256sum "$work/src/Cargo.lock" | cut -c1-12)" == "$lock" ]] || {
                echo "Cargo.lock does not match $lock in $spec" >&2; exit 1;
            }
            (cd "$work/src"; cargo vendor --locked --versioned-dirs "$work/vendor" >/dev/null)
            # Follow upstream's vendor-archive format for Linux.
            find "$work/vendor" -path '*/windows*' \( -name '*.a' -o -name '*.lib' \) -delete
            XZ_OPT=-T2 tar -C "$work" -cJf "/work/sources/$name" vendor
            rm -rf "$work"
            ;;
          https://*)
            [[ -s /work/sources/$name ]] || curl --fail --location --retry 3 --output "/work/sources/$name" "$url"
            ;;
          *)
            test -f "$(dirname "$spec")/$name"
            cp "$(dirname "$spec")/$name" "/work/sources/$name"
            ;;
        esac
    done < <(sed -nE 's/^(Source|Patch)[0-9]*:[[:space:]]*([^[:space:]]+).*/\2/p' <<<"$expanded")
}

for spec in "${specs[@]}"; do
    name=$(basename "$spec" .spec)
    echo "::group::Building $name"
    prepare_sources "$spec"
    rpmbuild -bb "$spec" \
        --define "_topdir /work/rpmbuild" \
        --define "_sourcedir /work/sources" \
        --define "_rpmdir $OUT/rpms" \
        --define "tessel_cargo_target_dir /work/cargo-target" \
        --define "_smp_mflags -j$CARGO_BUILD_JOBS" \
        2>&1 | tee "$OUT/logs/$name.log"
    echo "::endgroup::"
done

# Keep a flat set of binary RPMs for image assembly; debug artifacts aren't needed.
mkdir -p "$OUT/flat"
find "$OUT/rpms" -type f -name '*.rpm' ! -name '*-debuginfo-*' ! -name '*-debugsource-*' \
    -exec cp -t "$OUT/flat" {} +
shopt -s nullglob
rpms=("$OUT"/flat/*.rpm)
(( ${#rpms[@]} > 20 ))
python3 - "$TESSEL_PATCH_DIR/components.json" "${rpms[@]}" <<'PY'
import json
import subprocess
import sys

with open(sys.argv[1]) as handle:
    components = json.load(handle)["components"]
expected = {
    f"tessel-{component}": entry["release_suffix"]
    for component, entry in components.items()
}
seen = set()
for package in sys.argv[2:]:
    result = subprocess.run(
        ["rpm", "-qp", "--qf", "%{NAME} %{RELEASE}", package],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"Cannot query built RPM {package}: {result.stderr}")
    name, release = result.stdout.strip().split(" ", 1)
    if name not in expected:
        continue
    if not release.endswith(expected[name]):
        raise SystemExit(
            f"Downstream RPM release mismatch for {name}: {release} "
            f"does not end with {expected[name]}"
        )
    seen.add(name)
missing = sorted(set(expected) - seen)
if missing:
    raise SystemExit(f"Configured downstream components missing from RPM output: {missing}")
for name in sorted(seen):
    print(f"Verified downstream RPM release: {name}{expected[name]}")
PY
for package in "${rpms[@]}"; do
    release=$(rpm -qp --qf '%{RELEASE}' "$package")
    [[ "$release" == *".fc$FEDORA_VERSION"* ]] || { echo "Unexpected RPM release: $package ($release)" >&2; exit 1; }
done
rpm -qp --qf '%{NAME} %{VERSION}-%{RELEASE}.%{ARCH}\n' "${rpms[@]}" | sort > "$OUT/rpm-manifest.txt"
(cd "$OUT/flat"; sha256sum *.rpm > SHA256SUMS)
