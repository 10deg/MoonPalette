# Shared by both native desktop builds. Source from the repository root.
modules=(analysis crescent spectral aberration bands geometry detail grade capture engine project joint output verify entry window)
if [[ ! -f build/native/srgb.hpp ]]; then
    .venv/bin/python - <<'PY' > build/native/srgb.hpp.tmp
from PIL import ImageCms
profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
print("static constexpr unsigned char srgbProfile[] = {", ",".join(map(str, profile)), "};")
PY
    mv build/native/srgb.hpp.tmp build/native/srgb.hpp
fi
