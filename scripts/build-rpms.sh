#!/usr/bin/env bash
# Run only inside a disposable Fedora build container.
set -Eeuo pipefail
trap 'echo "RPM build failed at line $LINENO: $BASH_COMMAND" >&2' ERR
export LC_ALL=C.UTF-8
: "${FEDORA_VERSION:=45}"
: "${TESSEL_REF:=e490fd12ee56cc1178fe629facea10aee6d70ea4}"
OUT="${OUT-/out}"
: "${CARGO_BUILD_JOBS:=2}"
export CARGO_BUILD_JOBS
[[ "$TESSEL_REF" =~ ^[0-9a-f]{40}$ ]] || {
    echo "TESSEL_REF must be a full lowercase commit SHA" >&2; exit 1;
}
[[ -n "$OUT" && "$OUT" != "/" ]] || { echo "OUT must name a dedicated artifact directory" >&2; exit 1; }
[[ ! -L "$OUT" ]] || { echo "OUT must not be a symlink: $OUT" >&2; exit 1; }
OUT="$(realpath -m -- "$OUT")"
[[ -n "$OUT" && "$OUT" != "/" ]] || { echo "OUT must resolve to a dedicated artifact directory" >&2; exit 1; }
if [[ -e "$OUT" && ! -d "$OUT" ]]; then
    echo "OUT exists and is not a directory: $OUT" >&2; exit 1;
fi
if [[ -d "$OUT" ]]; then
    if ! first_entry="$(find "$OUT" -mindepth 1 -print -quit)"; then
        echo "Unable to inspect OUT for existing artifacts: $OUT" >&2; exit 1;
    fi
    [[ -z "$first_entry" ]] || {
        echo "OUT must be new or empty; refusing to mix RPM artifacts: $OUT" >&2; exit 1;
    }
fi
[[ "$(rpm -E '%fedora')" == "$FEDORA_VERSION" ]] || { echo "Wrong Fedora builder" >&2; exit 1; }
mkdir -p "$OUT/rpms" "$OUT/logs" /work/{sources,rpmbuild,cargo-target}
# Compilers and dependencies are deliberately absent from the finished OS.
dnf5 -y install git curl tar gzip xz findutils python3 rpm-build rpmdevtools \
    redhat-rpm-config dnf5-plugins cargo rust gcc gcc-c++ make patch
git clone https://github.com/GloriousEggroll/tessel-desktop.git /work/tessel
cd /work/tessel
resolved_ref=$(git rev-parse --verify --end-of-options "$TESSEL_REF^{commit}")
[[ "$resolved_ref" == "$TESSEL_REF" ]]
git checkout --detach "$resolved_ref"
[[ "$(git rev-parse HEAD)" == "$TESSEL_REF" ]]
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

def replace_once(pattern, replacement, label):
    global text
    text, count = re.subn(pattern, replacement, text, flags=re.M)
    if count != 1:
        raise SystemExit(f"Unknown tessel-wc {label} layout")

replace_once(r"^(Source0:.*)$", r"\1\nPatch900:       bazzite-libinput-unknown-switch.patch", "Source0")
replace_once(r"^(%autosetup) -n (tessel-desktop-.*)$", r"\1 -p1 -n \2", "%autosetup")
replace_once(r"^(Release:\s*\S+?)%\{\?dist\}(\s*)$", r"\1.bazzite1%{?dist}\2", "Release")
spec.write_text(text)
PY
    echo "Applying the Fedora 45 libinput compatibility patch to tessel-wc $wc_commit"
    printf 'status=applied\nwc_commit=%s\ntessel_commit=%s\n' "$wc_commit" "$TESSEL_REF" > "$OUT/tessel-patch-status.txt"
elif python3 - "$wc_source" <<'PY'
from pathlib import Path
import re
import sys

text = Path(sys.argv[1]).read_text()
function = re.search(r"(?ms)^static bool switch_type_from_libinput\(.*?^\}", text)
if function is None:
    raise SystemExit(1)
switch = re.search(r"(?ms)^\tswitch \(type\) \{\n(.*?)^\t\}", function.group(0))
if switch is None:
    raise SystemExit(1)
# Accept only the reviewed outer-switch default, not a nested or unrelated one.
raise SystemExit(0 if re.search(r"(?m)^\tdefault:\n\t\tbreak;$", switch.group(1)) else 1)
PY
then
    echo "Upstream tessel-wc $wc_commit already handles unknown switch types; no downstream patch applied"
    printf 'status=already-upstream-default\nwc_commit=%s\ntessel_commit=%s\n' "$wc_commit" "$TESSEL_REF" > "$OUT/tessel-patch-status.txt"
else
    echo "Compatibility patch drifted and upstream has no reviewed default case; refusing to build" >&2
    exit 1
fi
rm -f "$wc_source"

# Use upstream specs and their exact per-component source commits and lockfiles.
# A shared build root avoids compiling GTK bindings dozens of times. No Nobara
# binary repo or copied .fc44 libraries. Any compatibility patch is explicit,
# recorded in tessel-patch-status.txt, and unexpected drift stops the build.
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
            commit=${url%/*}; commit=${commit##*/}
            [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || {
                echo "Component archive ref is not a full lowercase commit: $url" >&2; exit 1;
            }
            git cat-file -e "$commit^{commit}"
            git archive --format=tar.gz --prefix="tessel-desktop-$commit/" \
                --output="/work/sources/$name" "$commit"
            ;;
          https://github.com/GloriousEggroll/tessel-desktop/raw/*)
            relative=${url#*/raw/}; commit=${relative%%/*}; relative=${relative#*/}
            [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || {
                echo "Component raw ref is not a full lowercase commit: $url" >&2; exit 1;
            }
            # A wallpaper filename may be unchanged across different commits.
            git show "$commit:$relative" > "/work/sources/$name"
            ;;
          https://github.com/GloriousEggroll/tessel-desktop/releases/download/vendor-*)
            lock=${name##*-}; lock=${lock%.tar.xz}
            [[ "$lock" =~ ^[0-9a-f]{12}$ ]] || {
                echo "Invalid vendor lock in $url" >&2; exit 1;
            }
            commit=$(sed -nE 's@^Source[0-9]*:[[:space:]]+.*archive/([^/]+)/.*@\1@p' <<<"$expanded" | head -n1)
            [[ "$commit" =~ ^[0-9a-f]{40}$ ]] || {
                echo "Vendor source ref is not a full lowercase commit: $spec" >&2; exit 1;
            }
            git cat-file -e "$commit^{commit}"
            lock_sha256=$(git show "$commit:Cargo.lock" | sha256sum | cut -d' ' -f1)
            [[ "${lock_sha256:0:12}" == "$lock" ]] || {
                echo "Cargo.lock does not match $lock in $spec at $commit" >&2; exit 1;
            }
            mkdir -p /work/sources/.cache
            cache_key=$(printf '%s\0%s\0%s' "$url" "$commit" "$lock_sha256" | sha256sum | cut -d' ' -f1)
            cached="/work/sources/.cache/$cache_key-$name"
            if [[ ! -s "$cached" ]]; then
                work=$(mktemp -d /work/vendor.XXXXXX)
                mkdir "$work/src"
                git archive "$commit" | tar -x -C "$work/src"
                [[ "$(sha256sum "$work/src/Cargo.lock" | cut -c1-12)" == "$lock" ]] || {
                    echo "Cargo.lock does not match $lock in $spec" >&2; exit 1;
                }
                (cd "$work/src"; cargo vendor --locked --versioned-dirs "$work/vendor" >/dev/null)
                # Follow upstream's vendor-archive format for Linux.
                find "$work/vendor" -path '*/windows*' \( -name '*.a' -o -name '*.lib' \) -delete
                cached_tmp=$(mktemp /work/sources/.cache/.vendor.XXXXXX)
                XZ_OPT=-T2 tar -C "$work" -cJf "$cached_tmp" vendor
                mv "$cached_tmp" "$cached"
                rm -rf "$work"
            fi
            cp "$cached" "/work/sources/$name"
            ;;
          https://*)
            echo "Unrecognized HTTPS source without an immutable pin: $url" >&2; exit 1;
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
for package in "${rpms[@]}"; do
    release=$(rpm -qp --qf '%{RELEASE}' "$package")
    [[ "$release" == *".fc$FEDORA_VERSION" && "$release" != ".fc$FEDORA_VERSION" ]] || {
        echo "RPM release does not end with exact disttag .fc$FEDORA_VERSION: $package ($release)" >&2; exit 1;
    }
done
rpm -qp --qf '%{NAME} %{EPOCHNUM} %{VERSION}-%{RELEASE}.%{ARCH} %{PAYLOADSHA256}\n' "${rpms[@]}" | sort > "$OUT/rpm-manifest.txt"
cp "$OUT/rpm-manifest.txt" "$OUT/tessel-commit.txt" "$OUT/tessel-patch-status.txt" "$OUT/flat/"
(
    cd "$OUT/flat"
    sha256sum *.rpm rpm-manifest.txt tessel-commit.txt tessel-patch-status.txt > SHA256SUMS
    sha256sum --strict -c SHA256SUMS
)
