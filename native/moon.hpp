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
// Estimate a smooth, two-component correction. Nearby samples in the same
// block belong to the same validation fold. A zero prior fades the field
// where observations are scarce, including outside the shared footprint.
struct ResidualField {
    struct Site {
        cv::Point2f pt;
        V2 value;
        int fold;
    };
    std::vector<Site> sites;
    float sigma, prior, amount;
    void add(cv::Point2f point, V2 value) {
        float block = 1.5f * sigma;
        sites.push_back({point, value, (int(point.x / block) + 2 * int(point.y / block)) % 4});
    }
    V2 predict(cv::Point2f p, int hold = -1) const {
        V2 sum{};
        float total = prior;
        for (const auto &s : sites) {
            auto d = s.pt - p;
            float r2 = d.dot(d) / (sigma * sigma);
            if (r2 > 12 || s.fold == hold)
                continue;
            float w = std::exp(-.5f * r2);
            sum += s.value * w;
            total += w;
        }
        return sum * (amount / total);
    }
    cv::Mat grid(cv::Size size, int side) const {
        cv::Mat result(side, side, CV_32FC2);
        for (int j = 0; j < side; ++j)
            for (int i = 0; i < side; ++i)
                result.at<V2>(j, i) = predict({(i + .5f) * size.width / side - .5f,
                                              (j + .5f) * size.height / side - .5f});
        return result;
    }
};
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
// Use the slider's scale for the measured median as well. Below the slider
// range, taper to black rather than reporting negative lightness.
inline constexpr int lightIndex(int gray) {
    return gray >= 110 ? gray - lightOffset : (gray * (110 - lightOffset) + 55) / 110;
}
struct Controls {
    float saturation = 6, strength = 1, sigma = 2.5f;
    bool stretch = true, enabled = true, automatic = false, defringe = false, align = true,
         sky = true, protect = true, anchor = true, spatial = false;
    int palette = 0, order = 0, invert = 0, limb = 0, gradient = 0;
    // Optional display adjustments. Never used to fit calibration or masks.
    float highlightRelief = 0;
    bool highlightGuard = false, moonBalance = false, autoColor = false;
    bool phaseColor = false, terrainColor = false, aberration = false, smoothEdges = false;
    int moonTarget = balancedTarget;
    // New documents opt in. Older reports retain their original display curve.
    void resetAppearance() {
        moonBalance = highlightGuard = autoColor = true;
        terrainColor = phaseColor = aberration = smoothEdges = true;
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
    float logLight = 0;
};
// The two input planes are co-registered, linear and of equal size. A positive
// coefficient means the measured band is softer than the reference plane.
struct BandResponse {
    V2 weights{};
    float before = 0, after = 0;
    bool active() const { return before > 0; }
};
BandResponse fitBandResponse(const cv::Mat &reference, const cv::Mat &band, const cv::Mat &valid,
                             float radius);
void correctBand(const cv::Mat &reference, cv::Mat &band, const BandResponse &, float radius);
// Explicit destination roles, independent of filter names: R, G, B, optional L.
using BandFiles = std::array<Path, 4>;
enum class BandColor { Auto, Direct, Wac, Spatial, Relative };
// Percent of the recommended WAC2 shadow recovery and edge protection.
struct BandShadows {
    int color = 100, edge = 100;
    bool operator==(BandShadows other) const { return color == other.color && edge == other.edge; }
    static constexpr int minColor = 0, maxColor = 150, minEdge = 50, maxEdge = 150;
    bool valid() const {
        return color >= minColor && color <= maxColor && edge >= minEdge && edge <= maxEdge;
    }
};
inline constexpr std::array<float, 5> bandGains{1.f, 3.f, 4.5f, 6.f, 9.f};
inline constexpr int defaultBandGain(BandColor mode) {
    return mode == BandColor::Auto || mode == BandColor::Spatial ? 2 : 3;
}
struct Aberration {
    float radius = 0; // original pixels
    std::array<BandResponse, 2> bands{};
    bool active() const { return bands[0].active() || bands[1].active(); }
    bool enabled(const Controls &c, bool post) const {
        return active() && c.aberration && c.align && !post && c.invert < 2;
    }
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
    double textureScore = 0, detailScore = 0;
};
// Rows: centred camera ratios, offset, five flat-field terms, and log
// brightness with its two linear spatial interactions.
using SpectralFit = cv::Matx<float, 11, 2>;
struct CrescentColor {
    cv::Matx22f matrix{};
    cv::Matx<float, 3, 2> drift{};
    cv::Mat light, residual;
    bool external = false;
    float residualBase = 0, residualError = 0;
    int residualSamples = 0;
    V2 target{}, pivot{}, neutral{};
    float baseline = 0, error = 0, gain = 1, sigma = 0;
    V2 offset(float x, float y, float logLight) const {
        return drift.t() * V3(x, y, logLight);
    }
    V2 displayColor(V2 color) const;
    V2 applyResidual(V2 color, V3 field) const {
        return neutral + (color - neutral + V2(field[0], field[1])) * field[2];
    }
};
// Estimated once from the registered photograph. Keep the base fit intact
// for legacy reports, manual calibration and the unadapted view.
struct ColorResponse {
    static constexpr float maxGain = 1.85f;
    float inputSpread = 0, referenceSpread = 0, scale = 1, localGain = 1;
    float baseline = 0, error = 0;
    int median = 0;
    bool validated = false;
    V2 center{}, target{};
    cv::Matx22f matrix = cv::Matx22f::eye();
    cv::Mat field;
    std::optional<CrescentColor> crescent;
    bool colored() const { return scale < 1; }
    bool active() const { return colored() || localGain > 1; }
    V2 correct(V2 x) const { return matrix * (x - center) + target; }
    float stretchGain(float peak, const Controls &cfg) const;
    V2 enhance(V2 x) const;
};
struct Model {
    std::string profile;
    int referenceSide = 0;
    float referenceGain = 1;
    std::optional<SpectralFit> spectral;
    float spectralError = 0, spatialBase = 0;
    float regionalBase = 0, regionalP90 = 0;
    bool regional() const { return regionalBase > 0 && !field.empty(); }
    ColorResponse response;
    ColorResponse responseFor(const Controls &cfg, bool post) const {
        if (!cfg.autoColor || post || cfg.invert >= 2 || !cfg.anchor || !cfg.strength ||
            (response.localGain > 1 && (!cfg.spatial || !regional())))
            return {};
        auto r = response;
        if (!cfg.phaseColor || !cfg.spatial || cfg.gradient == 2)
            r.crescent.reset();
        if (r.crescent) {
            if (!cfg.terrainColor)
                r.crescent->residual.release();
            r.matrix = r.crescent->matrix;
            r.target = r.crescent->target;
            r.baseline = r.crescent->baseline;
            r.error = r.crescent->error;
            r.validated = true;
        }
        return r;
    }
    Registration registration;
    bool geodetic = false;
    cv::Mat training;
    V3 sky{};
    cv::Vec4i greenBorder{}; // left, top, right, bottom in sensor pixels
    cv::Point2f shifts[2]{};
    Aberration aberration;
    V2 center{}, target{};
    cv::Matx22f transform = cv::Matx22f::eye();
    cv::Matx23d pose{};
    cv::Mat field, jointField;
    cv::Matx<float, 3, 2> exposure = cv::Matx<float, 3, 2>::zeros();
    float exposureGain = 0;
    std::vector<Sample> samples, rimSamples;
    int matches = 0;
    float before = 0, after = 0, peak = 0, diameter = 0, smoothing = 1, sharp = 1;
    bool monochrome = false, partial = false, fallback = false;
    int footer = 0;
    float chromaSigma(const Controls &cfg, bool post) const {
        float value = cfg.sigma * (cfg.automatic ? smoothing : 1);
        if (cfg.automatic && value > .1f && response.crescent && responseFor(cfg, post).crescent)
            value = std::hypot(value, response.crescent->sigma);
        return std::min(36.f, value);
    }
};
struct Capture {
    std::string when, source;
    double lat = 31.23, lon = 121.47, elevation = 0;
};
struct Image {
    Path path;
    // For a live composite there is no backing file. Source paths are kept
    // locally for overwrite checks, never used as the name of the result.
    BandFiles bandSources;
    std::string bandReport; // Recipe and diagnostics only. No file paths or pixels.
    bool isComposite() const { return !bandSources[0].empty(); }
    Path name() const {
        if (!isComposite())
            return path.filename();
        return bandSources[3].empty() ? L"RGB · 临时合成" : L"LRGB · 临时合成";
    }
    cv::Mat raw, preview, alpha, labels, original;
    Bytes icc;
    std::string fingerprint, encoding;
    bool linear = false, tiff = false, useCGI = false, legacyRegional = false;
    int bits = 16, eclipse = 0;
    Capture capture, fittedCapture;
    Model model;
    std::vector<Model> models;
    std::vector<cv::Point2f> centers;
    cv::Mat originalView() const;
    cv::Mat previewView(const Controls &) const;
    Bytes exportFile(const Controls &, bool mask, Format format = Format::Png, int bits = 16) const;
};
// Normalized edges in the oriented canvas, independent of preview resolution.
inline const cv::Rect2d fullCrop(0, 0, 1, 1);
struct Frame {
    std::shared_ptr<Image> image;
    std::array<Controls, 10> looks;
    std::array<bool, 10> visited{};
    int active = 0;
    bool post = false, only = true, flipX = false, flipY = false;
    bool legacyRegional = false;
    int orient = 0, encoding = 0;
    float rotation = 0;
    cv::Rect2d crop = fullCrop;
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
    const Model &modelAt(int id) const {
        if (calibrated)
            return *calibrated;
        return id && id <= int(image->models.size()) ? image->models[id - 1] : image->model;
    }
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
    bool hasComposite() const {
        return std::any_of(frames.begin(), frames.end(),
                           [](const Frame &f) { return f.image->isComposite(); });
    }
};
struct BandCache;
struct BandComposite {
    Frame frame; // Calibrated, unstylized pixels and a separate, editable display look.
    std::string report;
    BandColor selected;
    bool stretched;
    BandShadows shadows{};
    std::shared_ptr<BandCache> cache;
};
BandComposite composeBands(const BandFiles &files, BandColor mode = BandColor::Auto, float strength = 0,
                           bool stretch = true, int palette = -1, BandShadows shadows = {},
                           bool interactive = false);
cv::Mat previewBandShadows(const BandComposite &, BandShadows);
BandComposite renderBandShadows(BandComposite, BandShadows);
Frame bandPaletteFrame(cv::Mat bgr, int palette);
void prepareBandWorkspace(Frame &, const BandFiles &);
std::string fingerprint(const Image &, const cv::Mat &);
struct Plan {
    cv::Matx22d matrix = cv::Matx22d::eye();
    cv::Rect2d crop = fullCrop;
    cv::Size canvas(cv::Size) const;
    cv::Rect region(cv::Size) const;
    cv::Size size(cv::Size) const;
    cv::Point2f map(cv::Point2f, cv::Size, bool inverse = false) const;
    cv::Mat apply(const cv::Mat &, bool labels = false) const;
};
cv::Rect2d cropFraction(cv::Rect, cv::Size);
cv::Rect suggestedCrop(const Frame &, bool trimCorners = false);
using Confirm = std::function<bool(int)>;
struct Cancelled : std::exception {};
Image open(const Path &, const Path &, bool linear, Confirm confirm = {}, int encoding = -1);
Frame loadFrame(const Path &, const Path &, Confirm, int encoding = 0, bool post = false);
std::optional<Frame> compositeFrame(const cv::Mat &bgr);
V3 classicColor(V2 chroma, float light, float gain);
void metadata(Image &, const Bytes &, const cv::Mat &, int);

int eclipse(const cv::Mat &, const Capture &);
bool eclipsePossible(const Capture &);
void measure(Image &, const cv::Mat &);
void fitSpectral(Model &, const cv::Mat &);
inline cv::Vec<float, 11> spectralBasis(V2 c, float x, float y, float light) {
    return {c[0], c[1], 1, x, y, x * x - .2f, y * y - .2f, x * y, light, x * light, y * light};
}
void prepareField(Model &, const cv::Mat &);
bool fitRegional(Model &, cv::Size, bool weak, float displayGain = 1);
ColorResponse fitColorResponse(const Model &, cv::Size);
int colorFold(const Sample &);
ColorResponse colorSpread(const std::vector<Sample> &, int holdout);
void fitCrescentColor(Model &, const cv::Mat &clean, const cv::Mat &atlas, const cv::Mat &valid);
bool fitCrescentResidual(Model &, cv::Size, const Image *reference = nullptr, int crop = 0);
V2 fieldAt(const cv::Mat &, cv::Point, cv::Size);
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
                        const std::optional<Viewpoint> &, const cv::Mat &, double, bool sparse = false);
std::vector<Registration> detailCandidates(const cv::Mat &, const cv::Mat &, const cv::Mat &,
                                            const cv::Mat &, const std::optional<Viewpoint> &, double);
bool verifyDetail(Registration &, const cv::Mat &, const cv::Mat &,
                  const std::vector<cv::Point2f> &, const std::vector<cv::Point2f> &);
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
