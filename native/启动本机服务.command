#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
if [[ ! -x build/local/moon-render || ! -f build/local/v110/moonpalette/core.py || ! -f build/native/MoonPalette-Native/data/demo.png ]]; then
    bash native/build-local.sh
fi
exec .venv/bin/python -B -m native.local_server --port 8918
