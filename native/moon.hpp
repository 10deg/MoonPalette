#pragma once
#include <opencv2/core.hpp>
#include <filesystem>
#include <memory>
#include <array>
#include <string>
#include <vector>
#include <functional>
#include <optional>
#include <stdexcept>
#include <algorithm>
#include <cmath>

namespace mp {
using Path = std::filesystem::path;
using Bytes = std::vector<unsigned char>;
using V2 = cv::Vec2f;
using V3 = cv::Vec3f;
using Curve = std::vector<std::array<float, 2>>;
inline const Curve lineCurve = {{0, 0}, {255, 255}};
inline const std::array<V3, 3> identity = {V3(100, 0, 0), V3(0, 100, 0), V3(0, 0, 100)};
inline const V3 Y(.2126f, .7152f, .0722f);
inline float unit(float x) { return std::clamp(x, 0.f, 1.f); }
// Compress only the final fifth of available chroma headroom. The two
// branches agree in value and slope. Scaling RGB-Y keeps linear Y unchanged.
inline float highlightScale(float y, float excursion) {
    float room = std::max(0.f, 1 - y);
    if (excursion <= .8f * room)
        return 1;
    float knee = .2f * room;
    return (room - knee * (knee / (excursion - .6f * room))) / excursion;
}
inline float toneGain(float peak) {
    return std::clamp((.65f / .35f) * (1 - peak) / std::max(peak, 1e-6f), 1.f, 8.f);
}
inline float display(float v) {
    return v <= .0031308f ? 12.92f * v : 1.055f * std::pow(v, 1.f / 2.4f) - .055f;
}
inline float linearize(float v) {
    return v <= .04045f ? v / 12.92f : std::pow((v + .055f) / 1.055f, 2.4f);
}
enum class Format { Png, Tiff, Jpeg, Linear, Mask, Cutout, Original, Report, Csv, Separate };
enum class Scope { Merged, Current, Each, Album };
struct Grade {
    std::array<V3, 3> mixer = identity, wheels{};
    std::array<V3, 4> balance{};
    std::array<V3, 8> hsl{};
    std::array<Curve, 4> curves = {lineCurve, lineCurve, lineCurve, lineCurve};
    V3 levels{0, 1, 255};
    std::array<float, 6> tone{};
    std::array<float, 4> regions{};
    float blending = 50, pivot = 0;
    bool preserve = true;
};
inline constexpr int classicPalette = 8;
struct MoonHistogram {
    std::array<int, 256> bins{};
    int count = 0;
    MoonHistogram(const cv::Mat &preview, const cv::Mat &mask);
    int percentile(int pct) const;
};
float balanceMidtones(Curve &, const MoonHistogram &, int target);
inline constexpr int balancedTarget = 135;
// Display 100 at the current default without reinterpreting stored absolute values.
inline constexpr int lightOffset = balancedTarget - 100;
struct Controls {
    float saturation = 6, strength = 1, sigma = 2.5f;
    bool stretch = true, enabled = true, automatic = false, defringe = false, align = true,
         sky = true, protect = true, anchor = true, spatial = false;
    int palette = 0, order = 0, invert = 0, limb = 0, gradient = 0;
    // Optional display adjustments. Never used to fit calibration or masks.
    float highlightRelief = 0;
    bool highlightGuard = false, moonBalance = false;
    int moonTarget = balancedTarget;
    // New documents opt in. Older reports retain their original display curve.
    void resetLight() {
        moonBalance = highlightGuard = true;
        highlightRelief = 1;
        moonTarget = balancedTarget;
    }
    bool balanceActive() const { return moonBalance && stretch && invert < 2; }
    bool followPalette = false;
    void choosePalette(int value) {
        palette = value;
        followPalette = false;
    }
    Grade grade;
};
struct Sample {
    V2 x, y;
    cv::Point pt;
    cv::Point2f atlas;
};
// East longitude, north latitude and apparent disc diameter, all in degrees.
using Viewpoint = cv::Vec3d;
struct Registration {
    Viewpoint view{};
    cv::Matx23d transform{};
    int inliers = 0;
    double medianPx = 0;
    bool timed = false, local = false;
    int templatePhase = 0;
    double crescentScore = 0;
    int arcSectors = 0;
};
// Rows: centred camera ratios, offset, five flat-field terms, and log
// brightness with its two linear spatial interactions.
using SpectralFit = cv::Matx<float, 11, 2>;
struct Model {
    std::string profile;
    int referenceSide = 0;
    float referenceGain = 1;
    std::optional<SpectralFit> spectral;
    float spectralError = 0, spatialBase = 0;
    Registration registration;
    bool geodetic = false;
    cv::Mat training;
    V3 sky{};
    cv::Point2f shifts[2]{};
    V2 center{}, target{};
    cv::Matx22f transform = cv::Matx22f::eye();
    cv::Matx23d pose{};
    cv::Mat field, jointField;
    cv::Matx<float, 3, 2> exposure = cv::Matx<float, 3, 2>::zeros();
    float exposureGain = 0;
    std::vector<Sample> samples;
    int matches = 0;
    float before = 0, after = 0, peak = 0, diameter = 0, smoothing = 1, sharp = 1;
    bool monochrome = false, partial = false, fallback = false;
    int footer = 0;
};
struct Capture {
    std::string when, source;
    double lat = 31.23, lon = 121.47, elevation = 0;
};
struct Image {
    Path path;
    cv::Mat raw, preview, alpha, labels, original;
    Bytes icc;
    std::string fingerprint, encoding;
    bool linear = false, tiff = false, useCGI = false;
    int bits = 16, eclipse = 0;
    Capture capture, fittedCapture;
    Model model;
    std::vector<Model> models;
    std::vector<cv::Point2f> centers;
    cv::Mat originalView() const;
    cv::Mat previewView(const Controls &) const;
    Bytes exportFile(const Controls &, bool mask, Format format = Format::Png, int bits = 16) const;
};
struct Frame {
    std::shared_ptr<Image> image;
    std::array<Controls, 10> looks;
    std::array<bool, 10> visited{};
    int active = 0;
    bool post = false, only = true, flipX = false, flipY = false;
    int orient = 0, encoding = 0;
    float rotation = 0;
    Capture capture;
    cv::Mat alpha, labels;
    std::vector<cv::Point2f> centers;
    std::optional<Model> calibrated;
    std::optional<cv::Matx23d> savedPose;
    struct ModeSettings {
        float saturation;
        bool stretch, defringe;
    };
    std::array<std::optional<ModeSettings>, 10> suspended;
    std::string method;
    Bytes manual;
    Controls &edit() { return looks[active]; }
    const Controls &edit() const { return looks[active]; }
    void select(int n);
    void mode(bool postOnly);
    int defaultPalette() const {
        return post || image->useCGI || image->model.monochrome ? 0 : classicPalette;
    }
    void resetPalette() {
        edit().palette = defaultPalette();
        edit().followPalette = true;
    }
    void refreshPalette() {
        for (auto &look : looks)
            if (look.followPalette)
                look.palette = defaultPalette();
    }
    int count() const { return int(centers.size()); }
};
struct Album {
    std::vector<Frame> frames;
    int index = 0, algorithm = 0, pin = -1, refCrop = 0, refEncoding = 0;
    bool useCGI = false;
    Capture referenceCapture;
    std::shared_ptr<Image> reference;
    std::string csv, diagnosis;
    Frame &current() { return frames.at(index); }
    const Frame &current() const { return frames.at(index); }
};
struct Plan {
    cv::Matx22d matrix = cv::Matx22d::eye();
    cv::Size size(cv::Size) const;
    cv::Point2f map(cv::Point2f, cv::Size, bool inverse = false) const;
    cv::Mat apply(const cv::Mat &, bool labels = false) const;
};
using Confirm = std::function<bool(int)>;
struct Cancelled : std::exception {};
Image open(const Path &, const Path &, bool linear, Confirm confirm = {}, int encoding = -1);
Frame loadFrame(const Path &, const Path &, Confirm, int encoding = 0, bool post = false);
void metadata(Image &, const Bytes &, const cv::Mat &, int);

int eclipse(const cv::Mat &);
void measure(Image &, const cv::Mat &);
void fitSpectral(Model &, const cv::Mat &);
inline cv::Vec<float, 11> spectralBasis(V2 c, float x, float y, float light) {
    return {c[0], c[1], 1, x, y, x * x - .2f, y * y - .2f, x * y, light, x * light, y * light};
}
void prepareField(Model &, const cv::Mat &);
Path dataFile(const char *);
void validateTime(const Capture &);
Viewpoint ephemeris(const Capture &);
cv::Vec3d sunlight(const Capture &);
std::optional<double> skyRoll(const Capture &, bool);
cv::Point2d project(cv::Point2d lonLat, Viewpoint view, double *depth = nullptr);
cv::Point2d unproject(cv::Point2d xy, Viewpoint view);
cv::Point2d lunarPixel(const Model &, cv::Point2d xy, double *depth = nullptr);
std::optional<cv::Point2d> lunarCoordinate(const Model &, cv::Point2d pixel);
const std::vector<cv::Point2d> &samplingGrid();
Registration solveDisc(const std::vector<cv::Point2f> &pixels,
                       const std::vector<cv::Point2f> &atlas, bool mirror,
                       const std::optional<Viewpoint> &, cv::Size, double);
Registration solveLocal(const std::vector<cv::Point2f> &, const std::vector<cv::Point2f> &, bool,
                        const std::optional<Viewpoint> &, const cv::Mat &, double);
Registration solveCrescent(const cv::Mat &, const cv::Mat &, const std::optional<Viewpoint> &);
cv::Mat wacColors();
void updateGeometry(Album &);
void calibrateGroup(Album &);
void setHome(Path);
Plan plan(const Frame &);
cv::Mat decode(const cv::Mat &, bool);
cv::Mat luminance(const cv::Mat &);
cv::Mat develop(const Frame &, bool full, bool linear = false, int target = 0,
                bool isolated = false);
cv::Mat opacity(const Frame &, bool full, int target = 0);
cv::Mat limbDetail(const Frame &, cv::Rect);
void applyGrade(cv::Mat &, const Grade &, const cv::Mat &mask = {});
float interpolate(const Curve &, float);
V3 hsv(float, float, float);
inline const char *palettes[] = {"neutral", "pearl", "copper", "ocean",  "mineral",
                                 "jade",    "iris",  "amber",  "classic"};
inline const char *orders[] = {"RGB", "RBG", "GRB", "GBR", "BRG", "BGR"};
inline const char *inverts[] = {"none", "chroma", "negative", "negative_black"};
inline const char *limbs[] = {"adaptive", "optical", "local", "spectral", "guarded", "ridge"};
inline const char *orients[] = {"original", "north", "south", "zenith", "celestial"};
inline const char *encodings[] = {"auto", "linear", "srgb"};
inline const char *gradients[] = {"auto", "full", "off"};
enum Algorithm {
    Surface,
    Mixture,
    Contrast,
    Modes,
    Response,
    Branches,
    Hybrid,
    Dualgraph,
    Neighbors,
    Vector,
    Components,
    Coverage,
    Material,
    Regional,
    Prior,
    Termwise,
    Interaction,
    Rangefield,
    Robust,
    Directional,
    Balanced,
    Local,
    Adaptive,
    Protected,
    Legacy
};
inline const char *schemes[] = {
    "surface",   "mixture",   "contrast",    "modes",      "response", "branches",    "hybrid",
    "dualgraph", "neighbors", "vector",      "components", "coverage", "material",    "regional",
    "prior",     "termwise",  "interaction", "rangefield", "robust",   "directional", "balanced",
    "local",     "adaptive",  "protected",   "legacy"};
#ifdef _WIN32
inline const Path resourceRoot = L":MoonPalette:";
Bytes embedded(const Path &, size_t);
#endif
Bytes read(const Path &, size_t);
void save(const Path &, const Bytes &, bool);
std::wstring extension(const Frame &, Format);
Bytes encode(const cv::Mat &, Format, int bits, bool mask = false, const Bytes *original = nullptr);
Bytes output(const Frame &, Format, int bits, int target = 0, bool separate = false);
Bytes archive(const Album &, Format, int bits, Scope, bool transparent = false);
Bytes report(const Album &);
Album restore(const Album &, const Bytes &);
Bytes preset(const Controls &, bool);
Controls loadPreset(const Controls &, const Bytes &);
Bytes calibration(const Frame &);
Model loadCalibration(const Bytes &);
std::string utf8(const std::wstring &);
std::wstring wide(const std::string &);
void checkGeometry();
int checkHighlights(const Path &);
int verify(const Path &, const Path &, const Path &);
} // namespace mp
