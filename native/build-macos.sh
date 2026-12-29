#!/bin/bash
# Build a self-contained, universal AppKit application on macOS.
set -euo pipefail
cd "$(dirname "$0")/.."
d=build/macos
src=build/native/src/opencv
mkdir -p "$d"
if [[ ! -f "$src/CMakeLists.txt" || ! -f build/native/tools/nlohmann_json/include/nlohmann/json.hpp ]]; then
    bash native/prepare.sh --macos
fi
source native/desktop.sh
.venv/bin/python native/package.py --prepare --macos
for arch in arm64 x86_64; do
    libs="$d/opencv-$arch"
    flags=(-DCMAKE_OSX_DEPLOYMENT_TARGET=13.0)
    if [[ "$arch" == x86_64 ]]; then
        flags+=(-DCPU_BASELINE=SSE3)
    fi
    if [[ ! -f "$libs/lib/libopencv_video.a" || native/opencv-local.sh -nt "$libs/build.ninja" ||
          native/build-macos.sh -nt "$libs/build.ninja" ]]; then
        OPENCV_BUILD_DIR="$PWD/$libs" bash native/opencv-local.sh -DCMAKE_OSX_ARCHITECTURES="$arch" \
            -DCMAKE_SYSTEM_PROCESSOR="$arch" -DCMAKE_SYSTEM_NAME=Darwin "${flags[@]}"
    fi
    target=(-arch "$arch" -mmacosx-version-min=13.0)
    opts=(-std=c++17 -O3 -ffp-contract=off -Wall -Ibuild/native -Ibuild/native/tools/nlohmann_json/include
        -I"$libs" -I"$libs/3rdparty/zlib" -I"$src/3rdparty/zlib" -I"$src/3rdparty/dlpack/include"
        -I"$libs/3rdparty/libtiff" -I"$src/3rdparty/libtiff")
    for m in core geometry imgproc imgcodecs features flann video; do
        opts+=(-I"$src/modules/$m/include")
    done
    mkdir -p "$d/$arch"
    objects=()
    for name in "${modules[@]}"; do
        o="$d/$arch/$name.o"
        objects+=("$o")
        lang=(-x c++)
        if [[ "$name" == entry || "$name" == window ]]; then
            lang=(-x objective-c++ -fobjc-arc)
        fi
        if [[ "${MP_REBUILD:-}" == 1 || ! -f "$o" || native/$name.cpp -nt "$o" || native/moon.hpp -nt "$o" ||
              "$libs/build.ninja" -nt "$o" || native/desktop.sh -nt "$o" || native/build-macos.sh -nt "$o" || build/native/mp_version.hpp -nt "$o" ||
              build/native/srgb.hpp -nt "$o" || ( "$name" == window && ( native/macos/drawing.hpp -nt "$o" ||
              native/macos/app.hpp -nt "$o" ) ) ]]; then
            clang++ "${target[@]}" "${opts[@]}" "${lang[@]}" -c "native/$name.cpp" -o "$o"
        fi
    done
    clang++ "${target[@]}" -Wl,-dead_strip "${objects[@]}" "$libs"/lib/*.a "$libs"/3rdparty/lib/*.a \
        -lresolv -framework Accelerate -framework AppKit -framework CoreFoundation -framework CoreGraphics \
        -framework ImageIO -framework Foundation -framework UniformTypeIdentifiers -o "$d/$arch/MoonPalette"
done
lipo -create "$d"/{arm64,x86_64}/MoonPalette -output "$d/MoonPalette"
.venv/bin/python -m tools.package_macos --pack
