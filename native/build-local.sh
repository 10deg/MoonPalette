#!/bin/bash
# Build the C++ rendering worker on macOS. No Wine or Windows SDK required.
set -euo pipefail
cd "$(dirname "$0")/.."
d=build/local
src=build/native/src/opencv
libs=$d/opencv
mkdir -p "$d" build/native/MoonPalette-Native/data
if [[ ! -f "$src/CMakeLists.txt" || ! -f build/native/tools/nlohmann_json/include/nlohmann/json.hpp ]]; then
    bash native/prepare.sh --macos
fi
if [[ ! -f "$d/v110/moonpalette/core.py" ]]; then
    mkdir -p "$d/v110"
    git archive 5ca5ebd6d63e7e7cfc51ea5dd97b078b1b6d6d6a moonpalette | tar -x -C "$d/v110"
fi
if [[ ! -f "$libs/lib/libopencv_video.a" ]]; then
    bash native/opencv-local.sh
fi
if [[ ! -f build/native/srgb.hpp ]]; then
    .venv/bin/python - <<'PY' > build/native/srgb.hpp
from PIL import ImageCms
profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
print("static constexpr unsigned char srgbProfile[] = {", ",".join(map(str, profile)), "};")
PY
fi
.venv/bin/python native/package.py --prepare --local
opts=(-std=c++17 -O3 -ffp-contract=off -Wall -Ibuild/native -Ibuild/native/tools/nlohmann_json/include
    -I"$libs" -I"$libs/3rdparty/zlib" -I"$src/3rdparty/zlib" -I"$src/3rdparty/dlpack/include"
    -I"$libs/3rdparty/libtiff" -I"$src/3rdparty/libtiff")
for m in core geometry imgproc imgcodecs features flann video; do
    opts+=(-I"$src/modules/$m/include")
done
objects=()
for name in analysis crescent spectral aberration geometry detail grade capture engine joint project output local; do
    o="$d/$name.o"
    objects+=("$o")
    if [[ ! -f "$o" || native/$name.cpp -nt "$o" || native/moon.hpp -nt "$o" || build/native/mp_version.hpp -nt "$o" || native/build-local.sh -nt "$o" ]]; then
        clang++ "${opts[@]}" -c "native/$name.cpp" -o "$o"
    fi
done
clang++ "${objects[@]}" "$libs"/lib/*.a "$libs"/3rdparty/lib/*.a -lresolv \
    -framework Accelerate -framework CoreFoundation -framework CoreGraphics \
    -framework ImageIO -framework Foundation -o "$d/moon-render"
