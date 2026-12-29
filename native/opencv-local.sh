#!/bin/bash
set -eu
cd "$(dirname "$0")"
cd ../build/native
D="$PWD"
libs=${OPENCV_BUILD_DIR:-../local/opencv}
export PATH="$D/../local/tools/cmake/data/bin:$D/../local/tools/bin:$D/tools/cmake/data/bin:$D/tools/bin:$PATH"
if ! command -v cmake >/dev/null || ! command -v ninja >/dev/null; then
    ../../.venv/bin/python -m pip install --only-binary=:all: --target ../local/tools cmake==3.31.6 ninja==1.11.1.4
fi
cmake -S src/opencv -B "$libs" -G Ninja -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DWITH_AVFOUNDATION=OFF -DWITH_ADE=OFF -DWITH_CAROTENE=OFF -DWITH_KLEIDICV=OFF -DWITH_OPENMP=OFF \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS_RELEASE="-O2 -DNDEBUG -ffunction-sections -fdata-sections" \
 -DCMAKE_C_FLAGS_RELEASE="-O2 -DNDEBUG -ffunction-sections -fdata-sections" \
 -DCMAKE_INSTALL_PREFIX="$D/pkg" -DBUILD_SHARED_LIBS=OFF -DBUILD_LIST=core,imgproc,imgcodecs,geometry,flann,features,video \
 -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF -DBUILD_EXAMPLES=OFF -DBUILD_opencv_apps=OFF -DBUILD_JAVA=OFF -DBUILD_DOCS=OFF \
 -DWITH_OPENCL=OFF -DWITH_IPP=OFF -DWITH_ITT=OFF -DWITH_MSMF=OFF -DWITH_WIN32UI=OFF -DWITH_FFMPEG=OFF -DWITH_GSTREAMER=OFF \
 -DWITH_OPENEXR=OFF -DWITH_OPENJPEG=OFF -DWITH_WEBP=OFF -DWITH_AVIF=OFF -DWITH_JPEGXL=OFF -DWITH_JASPER=OFF -DWITH_IPP_IW=OFF \
 -DWITH_TIFF=ON -DBUILD_TIFF=ON -DWITH_PNG=ON -DBUILD_PNG=ON -DWITH_JPEG=ON -DBUILD_JPEG=ON -DBUILD_ZLIB=ON \
 -DWITH_LAPACK=OFF -DWITH_EIGEN=OFF -DWITH_PROTOBUF=OFF -DOPENCV_DOWNLOAD_PATH="$D/cache" \
 -DCPU_DISPATCH= -DWITH_ACCELERATE=OFF -DBUILD_opencv_python3=OFF -DOPENCV_PYTHON_SKIP_DETECTION=ON "$@"
ninja -C "$libs" -j8 opencv_imgcodecs opencv_features opencv_video
