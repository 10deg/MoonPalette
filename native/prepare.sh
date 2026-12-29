#!/bin/bash
# macOS host. Prepare a self-contained cross compiler in build/native.
set -eu
cd "$(dirname "$0")/.."
lab=build/native
mkdir -p "$lab"/{src,llvm}
fetch() {
    if ! test -e "$lab/$1"; then
        curl -fsSL --retry 2 "$3" -o "$lab/$1"
    fi
    printf '%s  %s\n' "$2" "$lab/$1" | shasum -a 256 -c -
}
fetch opencv.tar.gz 9002add14b121b9a0d64dcaff48e5cac69a7987efcf2847f7db075c2d3b9633b https://files.pythonhosted.org/packages/6b/51/33b8c7255f3bdd920d6238aa478faf1e2136d5a51f17d826c13902ca7195/opencv_python_headless-5.1.0.95.tar.gz
if [[ "${1:-}" != --macos ]]; then
    fetch llvm.tar.xz b4351e7d29b9b0a706802a29e9006b0c617e06608d8d781d521d463c783bf46c https://github.com/mstorsjo/llvm-mingw/releases/download/20261215/llvm-mingw-20261215-ucrt-macos-universal.tar.xz
fi

if ! command -v cmake >/dev/null || ! command -v ninja >/dev/null; then
    .venv/bin/python -m pip install --target "$lab/tools" --only-binary=:all: cmake==3.31.6 ninja==1.11.1.4
fi
mkdir -p "$lab/tools"
dep=nlohmann_json-3.12.0-py3-none-any.whl
if ! test -e "$lab/tools/$dep"; then
    .venv/bin/python -m pip download nlohmann_json==3.12.0 --no-deps -d "$lab/tools"
fi
printf '%s  %s\n' 5f6132720fb25d0d70bf0742f8397b49a540dcc193e7312a914f6aa49f054810 "$lab/tools/$dep" | shasum -a 256 -c -
unzip -oq "$lab/tools/$dep" -d "$lab/tools"
tar -xzf "$lab/opencv.tar.gz" -C "$lab/src" --strip-components 1
if [[ "${1:-}" != --macos ]]; then
    tar -xJf "$lab/llvm.tar.xz" -C "$lab/llvm" --strip-components 1
fi
