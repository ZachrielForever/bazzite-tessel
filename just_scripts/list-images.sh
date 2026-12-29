#!/usr/bin/bash
set -euo pipefail
env -u APPIMAGE -u PYTHONPATH -u PYTHONEXECUTABLE -u PYTHONHOME -u LD_LIBRARY_PATH -u LD_LIBRARY_PATH_ORIG \
    podman images --filter 'reference=localhost/bazzite-tessel-*'
