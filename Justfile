export project_root := `git rev-parse --show-toplevel`
export default_image := "bazzite-tessel-mesa"

alias run := run-container

_default:
    @just --list

# Print the reviewed external input pins.
pins:
    @env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG "{{ project_root }}/build.py" pins

# List the only two supported variants.
images:
    @env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG "{{ project_root }}/build.py" images

# Run all host-independent tests.
test:
    env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG python3 -m unittest -v test_builder.py
    env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG python3 -m unittest discover -s tests -v

# Build a raw local image from a reviewed flat RPM artifact.
build image=default_image rpms="rpms" commit="":
    #!/usr/bin/bash
    set -euo pipefail
    unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
    cd {{ quote(project_root) }}
    image={{ quote(image) }}
    rpms={{ quote(rpms) }}
    commit={{ quote(commit) }}
    if [[ -z "$commit" ]]; then
        commit=$(python3 build.py pins | jq -r '.tessel_commit')
    fi
    resolved=$(mktemp)
    trap 'rm -f "$resolved"' EXIT
    python3 build.py resolve --image "$image" --sha "$(git rev-parse HEAD)" --image-branch local > "$resolved"
    python3 build.py build --image "$image" --resolved-json "$resolved" \
        --tessel-rpms "$rpms" --tessel-commit "$commit" \
        --tag "localhost/$image:raw"

# Rechunk a raw local image into the local-proof tag; preserve the raw input.
rechunk image=default_image:
    #!/usr/bin/bash
    set -euo pipefail
    unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
    cd {{ quote(project_root) }}
    image={{ quote(image) }}
    python3 build.py rechunk --raw-image "$image:raw" \
        --chunked-image "localhost/$image:local-proof"

# Build if needed, then open a disposable container shell (not a VM test).
run-container image=default_image rpms="rpms" commit="":
    #!/usr/bin/bash
    set -euo pipefail
    unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
    cd {{ quote(project_root) }}
    image={{ quote(image) }}
    rpms={{ quote(rpms) }}
    commit={{ quote(commit) }}
    if [[ -z "$commit" ]]; then
        commit=$(python3 build.py pins | jq -r '.tessel_commit')
    fi
    resolved=$(mktemp)
    trap 'rm -f "$resolved"' EXIT
    python3 build.py resolve --image "$image" --sha "$(git rev-parse HEAD)" --image-branch local > "$resolved"
    python3 build.py shell --image "$image" --resolved-json "$resolved" \
        --tessel-rpms "$rpms" --tessel-commit "$commit" \
        --tag "localhost/$image:raw"

# List only this fork's local tags; never remove images.
list-images:
    @"{{ project_root }}/just_scripts/list-images.sh"

# Check Just syntax and formatting without modifying files.
just-check:
    #!/usr/bin/bash
    set -euo pipefail
    unset APPIMAGE PYTHONPATH PYTHONEXECUTABLE PYTHONHOME LD_LIBRARY_PATH LD_LIBRARY_PATH_ORIG
    while IFS= read -r -d '' file; do
        echo "Checking syntax: $file"
        just --unstable --fmt --check -f "$file"
    done < <(find {{ quote(project_root) }} -type f -name '*.just' -print0)
    just --unstable --fmt --check -f {{ quote(project_root + "/Justfile") }}
