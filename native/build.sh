#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
d=build/native
libs=$d/win-build
src=$d/src/opencv
cc=$d/llvm/bin/x86_64-w64-mingw32-clang++
opts=(-std=c++17 -O3 -msse2 -ffp-contract=off -fdata-sections -ffunction-sections -DUNICODE -D_UNICODE -D_WIN32_WINNT=0x0a00 -Wall -I"$libs" -I"$libs/3rdparty/zlib" -I"$src/3rdparty/zlib" -I"$src/3rdparty/dlpack/include")
opts+=(-I"$d/tools/nlohmann_json/include" -I"$d" -I"$libs/3rdparty/libtiff" -I"$src/3rdparty/libtiff")
if [[ ! -f "$d/srgb.hpp" || native/build.sh -nt "$d/srgb.hpp" ]]; then
    .venv/bin/python - <<'PY' > "$d/srgb.hpp"
from PIL import ImageCms
profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
print("static constexpr unsigned char srgbProfile[] = {", ",".join(map(str, profile)), "};")
PY
fi
for m in core geometry imgproc imgcodecs features flann video; do
    opts+=(-I"$src/modules/$m/include")
done
mkdir -p "$d/MoonPalette-Native/data"
.venv/bin/python native/package.py --prepare "${1:-}"
modules=(analysis crescent spectral geometry grade capture engine project joint output entry window verify)
objects=()
for name in "${modules[@]}"; do
    o=$d/$name.o
    objects+=("$o")
    if [[ ! -f "$o" || native/$name.cpp -nt "$o" || native/moon.hpp -nt "$o" || build/native/mp_version.hpp -nt "$o" || native/build.sh -nt "$o" || ( "$name" = entry && "$d/resources.inc" -nt "$o" ) ]]; then
        "$cc" "${opts[@]}" -c native/$name.cpp -o "$o"
    fi
done

"$d"/llvm/bin/x86_64-w64-mingw32-windres -i "$d/icon.rc" -O coff -o "$d/icon.o"
exe="$d/MoonPalette.exe"
if [[ "${1:-}" = --loose ]]; then exe="$d/MoonPalette-Native/MoonPalette-Native.exe"; fi
"$cc" -static -municode -mwindows -s -Wl,--gc-sections,--icf=safe "${objects[@]}" "$d/icon.o" \
  -Wl,--start-group "$libs"/lib/*.a "$libs"/3rdparty/lib/*.a -Wl,--end-group \
  -lgdiplus -lbcrypt -lcrypt32 -lmsimg32 -lgdi32 -luser32 -lcomdlg32 -lshell32 -lole32 -luuid -lcomctl32 -lwinpthread \
  -o "$exe"
.venv/bin/python native/package.py --pack "${1:-}"
