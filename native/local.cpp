// Single-render macOS worker. Paths come only from the local service, controls via stdin.
// stdout is the encoded image or report. stderr carries a small machine-readable status.
#include "moon.hpp"
#include <nlohmann/json.hpp>
#include <iostream>

namespace {
using namespace mp;
using J = nlohmann::json;

// Use a regular master curve so the experiment can be restored in the desktop app.
// Hold dark and middle values steady and leave a smooth path to display white.
Curve shoulder(int strength) {
    if (!strength)
        return lineCurve;
    Curve c;
    for (float x : {0.f, 128.f, 150.f, 160.f, 176.f, 192.f, 208.f, 224.f, 236.f, 246.f, 255.f}) {
        float t = unit((x - 150) / 105);
        float drop = 6.75f * t * t * (1 - t);
        c.push_back({x, x - .18f * strength * drop});
    }
    return c;
}

// The stretch T_g(y)=g*y/(1+(g-1)*y) composes by multiplying gains.
// Use T_(requested/full) on the master curve so existing desktop reports
// reproduce the reduced stretch without introducing a new settings schema.
Curve reduceStretch(const Curve &highlights, float ratio) {
    if (ratio == 1.f)
        return highlights;
    Curve result;
    for (float x : {0.f, 8.f, 24.f, 48.f, 72.f, 96.f, 120.f, 144.f, 160.f, 176.f, 192.f, 208.f,
                    224.f, 236.f, 246.f, 255.f}) {
        float y = linearize(x / 255.f);
        float v = display(unit(y * ratio / (1 + (ratio - 1) * y)));
        result.push_back({x, x == 255 ? 255.f : interpolate(highlights, 255 * v)});
    }
    return result;
}

J stats(const MoonHistogram &h) {
    return {{"bins", h.bins}, {"p50", h.percentile(50)}, {"p90", h.percentile(90)}};
}

void render(const Path &file, const Path &home, const J &options) {
    setHome(home);
    const bool post = options.value("post", false);
    auto ask = [&](int kind) {
        if (kind == 2 && !options.value("allow_blood", false))
            throw std::runtime_error("blood");
        if (kind == 1 && !post && !options.value("allow_mono", false))
            throw std::runtime_error("mono");
        return kind == 2;
    };
    Album album;
    album.frames.push_back(loadFrame(file, home, ask, options.value("encoding", 0), post));
    auto &frame = album.current();
    if (!post && options.value("cgi", false)) {
        album.useCGI = true;
        calibrateGroup(album);
    }
    frame.only = options.value("only", true) && frame.count();
    auto &c = frame.edit();
    // This test worker also supports combining balance with its custom stretch curve.
    // Do not run the desktop adaptive pass twice or change legacy comparisons.
    c.moonBalance = c.highlightGuard = false;
    c.autoColor = c.phaseColor = c.terrainColor = c.aberration = c.smoothEdges = false;
    c.highlightRelief = 0;
    c.choosePalette(std::clamp(options.value("palette", post ? 0 : frame.defaultPalette()), 0, 8));
    c.stretch = !post && options.value("stretch", true);
    c.saturation = std::clamp(options.value("saturation", post ? 1.f : 6.f), 0.f, 12.f);
    c.defringe = options.value("defringe", true);
    c.invert = std::clamp(options.value("invert", 0), 0, 3);
    if (!post && c.invert < 2) {
        c.highlightRelief = std::clamp(options.value("relief", 0.f), 0.f, 100.f) / 100.f;
        c.highlightGuard = options.value("guard", false);
    }
    const auto &m = frame.image->model;
    // Negatives are inverted before grading. Leave their original stretch switch intact.
    int amount = c.invert >= 2 ? 100 : std::clamp(options.value("stretch_percent", 100), 0, 100);
    c.stretch = c.stretch && amount > 0;
    const float fullGain = c.stretch ? toneGain(m.peak) : 1.f;
    const float gain = amount == 100 ? fullGain : std::pow(fullGain, amount / 100.f);
    c.grade.curves[0] =
        reduceStretch(shoulder(std::clamp(options.value("shoulder", 0), 0, 100)), gain / fullGain);
    const std::string fmt = options.value("format", "preview");
    const int bits = options.value("bits", 16);
    int target = options.value("moon_target", 0);
    if (target && (target < 110 || target > 150))
        throw std::runtime_error("target");
    if (post || c.invert >= 2 || !c.stretch)
        target = 0;
    cv::Mat preview, mask;
    J histogram;
    bool measure = options.value("histogram", false) && fmt == "preview";
    if (frame.count() && (target || measure) && fmt != "source" && fmt != "mask") {
        mask = opacity(frame, false, 0);
        preview = develop(frame, false);
        MoonHistogram h(preview, mask);
        float shift = balanceMidtones(c.grade.curves[0], h, target);
        if (shift > 0)
            preview.release();
        if (measure && h.count) {
            if (preview.empty())
                preview = develop(frame, false);
            histogram = {{"before", stats(h)}, {"after", stats(MoonHistogram(preview, mask))},
                         {"shift", shift}, {"count", h.count}};
        }
    }
    Bytes bytes;
    if (fmt == "preview" || fmt == "source") {
        auto pixels = fmt == "source" ? frame.image->originalView()
                     : preview.empty() ? develop(frame, false) : preview;
        bytes = encode(pixels, Format::Png, 8);
    } else if (fmt == "report") {
        bytes = report(album);
        auto restored = restore(album, bytes);
        if (restored.current().edit().grade.curves[0] != c.grade.curves[0] ||
            restored.current().edit().highlightRelief != c.highlightRelief ||
            restored.current().edit().highlightGuard != c.highlightGuard)
            throw std::runtime_error("roundtrip");
    } else {
        auto format = fmt == "mask"     ? Format::Mask
                      : fmt == "cutout" ? Format::Cutout
                      : fmt == "jpg"    ? Format::Jpeg
                      : fmt == "tiff"   ? Format::Tiff
                                        : Format::Png;
        bytes = output(frame, format, format == Format::Jpeg ? 8 : bits);
    }
    J meta = {{"width", frame.image->raw.cols},
              {"height", frame.image->raw.rows},
              {"peak", m.peak},
              {"gain", gain},
              {"moons", frame.count()},
              {"inliers", m.registration.inliers},
              {"spectral", m.spectral.has_value()},
              {"tiff", frame.image->tiff}};
    if (!histogram.is_null())
        meta["histogram"] = std::move(histogram);
    std::cerr << meta.dump() << '\n';
    std::cout.write(reinterpret_cast<const char *>(bytes.data()), bytes.size());
}
} // namespace

int main(int argc, char **argv) {
    if (argc != 3)
        return 2;
    try {
        render(argv[1], argv[2], J::parse(std::cin));
        return 0;
    } catch (const std::exception &e) {
        std::cerr << J{{"error", e.what()}}.dump() << '\n';
        return 1;
    }
}
