#include "moon.hpp"
#include "mp_version.hpp"
#include <nlohmann/json.hpp>
#include <opencv2/features.hpp>
#include <opencv2/geometry.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <opencv2/video/tracking.hpp>

namespace mp {
using namespace cv;
using std::vector;
namespace {
using Json = nlohmann::json;

const char *methodName(BandColor mode) {
    switch (mode) {
    case BandColor::Direct: return "direct";
    case BandColor::Wac: return "wac2";
    case BandColor::Spatial: return "wac2-spatial";
    case BandColor::Relative: return "relative";
    default: return "auto";
    }
}


float percentile(vector<float> &samples, double p) {
    if (samples.empty())
        throw std::runtime_error("samples");
    auto it = samples.begin() + size_t((samples.size() - 1) * p);
    std::nth_element(samples.begin(), it, samples.end());
    return *it;
}
struct Plane {
    Mat values, descriptors, linear;
    vector<KeyPoint> points;
    float peak, black;
    explicit Plane(const Path &file, Json &info, bool luminance = false) {
        Mat raw = imdecode(read(file, 640u << 20), IMREAD_UNCHANGED);
        if (raw.empty() || raw.channels() != 1 || (raw.depth() != CV_16U && raw.depth() != CV_8U) ||
            std::min(raw.cols, raw.rows) < 192)
            throw std::runtime_error("bands");
        if (raw.total() > 25000000 || std::max(raw.cols, raw.rows) >= 32767)
            throw std::runtime_error("size");
        raw.convertTo(values, CV_32F, raw.depth() == CV_16U ? 1. / 65535 : 1. / 255);
        if (luminance)
            linear = values.clone();
        vector<float> sample;
        for (int y = 0; y < raw.rows; y += 5)
            for (int x = 0; x < raw.cols; x += 5)
                sample.push_back(values.at<float>(y, x));
        black = percentile(sample, .30);
        peak = percentile(sample, .998);
        if (peak < .001 || peak - black < .02 * peak)
            throw std::runtime_error("band_match");
        if (black > .04 * peak)
            black = 0;
        peak -= black;
        info = {{"black", black}, {"range", peak}, {"size", {raw.cols, raw.rows}},
                {"bits", raw.depth() == CV_16U ? 16 : 8}};
        values.convertTo(values, CV_32F, 1 / peak, -black / peak);
        cv::max(values, 0., values);
        double scale = std::min(1., 1200. / std::max(raw.cols, raw.rows));
        Mat small;
        resize(values, small, Size(), scale, scale, INTER_AREA);
        cv::sqrt(small, small);
        small.convertTo(small, CV_8U, 235);
        SIFT::create(2200, 3, .015)->detectAndCompute(small, noArray(), points, descriptors);
        for (auto &p : points)
            p.pt = (p.pt + Point2f(.5f, .5f)) / float(scale) - Point2f(.5f, .5f);
        if (points.size() < 20)
            throw std::runtime_error("band_match");
    }
};

// Inverse sampling map, luminance pixels to source pixels. Each SIFT keypoint
// is already in its own native coordinates, even for unequal sensor crops.
Matx23d match(const Plane &l, const Plane &band, Json &info) {
    vector<vector<DMatch>> pairs;
    BFMatcher(NORM_L2).knnMatch(l.descriptors, band.descriptors, pairs, 2);
    vector<Point2f> from, to;
    for (const auto &k : pairs)
        if (k.size() == 2 && k[0].distance < .75f * k[1].distance) {
            from.push_back(l.points[k[0].queryIdx].pt);
            to.push_back(band.points[k[0].trainIdx].pt);
        }
    if (from.size() < 20)
        throw std::runtime_error("band_match");
    Mat keep;
    Mat map = estimateAffine2D(from, to, keep, RANSAC, 4.);
    if (map.empty() || countNonZero(keep) < std::max(20, int(.20 * from.size())))
        throw std::runtime_error("band_match");
    vector<Point2f> inliers;
    for (size_t i = 0; i < from.size(); ++i)
        if (keep.at<uchar>(int(i)))
            inliers.push_back(from[i]);
    Matx23d h = map;
    double det = h(0, 0) * h(1, 1) - h(0, 1) * h(1, 0);
    double shear = std::hypot(h(0, 0) - h(1, 1), h(0, 1) + h(1, 0));
    if (det < .49 || det > 2.04 || shear > .12 || boundingRect(inliers).area() < .015 * l.values.total())
        throw std::runtime_error("band_match");
    info["affine"] = {{h(0, 0), h(0, 1), h(0, 2)}, {h(1, 0), h(1, 1), h(1, 2)}};
    info["inliers"] = inliers.size();
    return h;
}

Mat texture(const Mat &plane) {
    Mat fine, broad;
    GaussianBlur(plane, fine, Size(), 1.);
    GaussianBlur(fine, broad, Size(), 6.);
    subtract(fine, broad, fine);
    fine.convertTo(fine, CV_8U, 800., 127.);
    return fine;
}
Mat registeredPlane(const Plane &l, const Plane &band, Json &info) {
    auto h = match(l, band, info);
    Mat aligned;
    warpAffine(band.values, aligned, h, l.values.size(), INTER_CUBIC | WARP_INVERSE_MAP);
    Mat a = texture(l.values), b = texture(aligned);
    int side = std::max(a.cols, a.rows);
    vector<Point2f> src, dst, back;
    vector<uchar> ok, reverse;
    Mat mask = (l.values > .18) & (aligned > .10);
    erode(mask, mask, Mat::ones(21, 21, CV_8U));
    goodFeaturesToTrack(a, src, 800, .03, std::max(8., side / 76.), mask);
    if (src.size() < 24)
        throw std::runtime_error("band_match");
    calcOpticalFlowPyrLK(a, b, src, dst, ok, noArray(), Size(51, 51), 2);
    calcOpticalFlowPyrLK(b, a, dst, back, reverse, noArray(), Size(51, 51), 2);
    ResidualField flow{{}, std::max(16.f, side / 33.f), .2f, 1.f};
    for (size_t i = 0; i < src.size(); ++i)
        if (ok[i] && reverse[i] && norm(src[i] - back[i]) < .45 && norm(dst[i] - src[i]) < 3.)
            flow.add(src[i], V2(dst[i] - src[i]));
    if (flow.sites.size() < std::max<size_t>(20, src.size() / 3))
        throw std::runtime_error("band_match");
    vector<float> before, after;
    for (const auto &p : flow.sites) {
        before.push_back(float(norm(p.value)));
        after.push_back(float(norm(p.value - flow.predict(p.pt, p.fold))));
    }
    float base = percentile(before, .5), trial = percentile(after, .5);
    bool refine = trial < .94f * base && percentile(after, .9) < percentile(before, .9);
    info["flow"] = {{"sites", flow.sites.size()}, {"median_px", base},
                    {"heldout_px", trial}, {"applied", refine}};
    if (std::min(base, trial) > 1.)
        throw std::runtime_error("band_match");
    if (refine) {
        // Compose with the affine transform, then resample the original once.
        Mat coords;
        resize(flow.grid(a.size(), 40), coords, a.size(), 0, 0, INTER_CUBIC);
        coords.forEach<V2>([&](V2 &v, const int *p) {
            v = V2(h * Vec3d(p[1] + v[0], p[0] + v[1], 1));
        });
        remap(band.values, aligned, coords, Mat(), INTER_CUBIC);
    }
    cv::max(aligned, 0., aligned);
    return aligned;
}

// Estimate only broad offsets in the already validated WAC2 colour space.
// Leave whole tiles out when checking whether this extra step is useful.
bool fitBandField(Model &m, Size size, Json &info) {
    if (m.samples.size() < 600)
        return false;
    float radius = float(std::hypot(m.pose(0, 0), m.pose(0, 1)));
    ResidualField bias{{}, std::clamp(.10f * radius, 12.f, 85.f), 3.f, .85f};
    std::array<int, 4> count{};
    vector<float> before, after;
    auto residual = [&](const Sample &s) {
        V2 predicted = m.response.colored() ? m.response.correct(s.x)
                                            : m.transform * (s.x - m.center) + m.target;
        return s.y - predicted;
    };
    for (const auto &s : m.samples) {
        V2 d = residual(s);
        bias.add(s.pt, d * (.04f / std::max(.04f, float(norm(d)))));
        ++count[bias.sites.back().fold];
    }
    if (*std::min_element(count.begin(), count.end()) < 50)
        return false;
    for (size_t i = 0; i < m.samples.size(); ++i) {
        const auto &s = bias.sites[i];
        V2 d = residual(m.samples[i]);
        before.push_back(float(norm(d)));
        after.push_back(float(norm(d - bias.predict(s.pt, s.fold))));
    }
    float base = percentile(before, .5), held = percentile(after, .5);
    float high = percentile(before, .9), tail = percentile(after, .9);
    info["spatial"] = {{"sigma_px_preview", bias.sigma}, {"baseline", base}, {"heldout", held},
                       {"baseline_p90", high}, {"heldout_p90", tail}};
    if (held >= .90f * base || tail >= .95f * high)
        return false;
    // Match the renderer's node-centred jointField coordinates.
    m.jointField.create(96, 96, CV_32FC2);
    for (int y = 0; y < 96; ++y)
        for (int x = 0; x < 96; ++x)
            m.jointField.at<V2>(y, x) = bias.predict({x * size.width / 96.f, y * size.height / 96.f});
    return true;
}

// Meter the actual preview at registered terrain sites. Compare to the same
// WAC2 sites at the same lightness, so a different phase or exposure does
// not get forced to the whole-disc statistics of a particular photograph.
float automaticGain(Frame &frame, const Mat &support, Json &info) {
    constexpr float nominal = bandGains[defaultBandGain(BandColor::Auto)];
    frame.edit().saturation = nominal;
    Mat preview, weights;
    cvtColor(develop(frame, false), preview, COLOR_BGRA2RGB);
    preview.convertTo(preview, CV_32F, 1. / 255.);
    GaussianBlur(preview, preview, Size(), std::max(1., std::max(preview.cols, preview.rows) / 360.));
    resize(support, weights, preview.size(), 0, 0, INTER_AREA);
    vector<V3> colors;
    for (const auto &s : frame.image->model.samples) {
        if (weights.at<float>(s.pt) < .9f)
            continue;
        V3 rgb = preview.at<V3>(s.pt);
        for (auto &v : rgb.val)
            v = linearize(v);
        float light = rgb.dot(Y);
        if (light < .02f || light > .8f)
            continue;
        colors.push_back(rgb);
        colors.push_back(classicColor(s.y, light, nominal));
    }
    info = {{"sites", colors.size() / 2}, {"nominal", nominal}};
    if (colors.size() < 400)
        return nominal;
    // Make each row one measured/reference pair regardless of the default
    // orientation of OpenCV's vector-backed Mat constructor.
    Mat pairs(int(colors.size() / 2), 2, CV_32FC3, colors.data()), lab;
    cvtColor(pairs, lab, COLOR_LRGB2Lab);
    vector<float> measured, target;
    for (int i = 0; i < lab.rows; ++i) {
        V3 a = lab.at<V3>(i, 0), b = lab.at<V3>(i, 1);
        measured.push_back(std::hypot(a[1], a[2]));
        target.push_back(std::hypot(b[1], b[2]));
    }
    float mid = percentile(measured, .5), high = percentile(measured, .9);
    float goal = percentile(target, .5), tail = percentile(target, .9);
    info["preview_c"] = {mid, high};
    info["wac2_c"] = {goal, tail};
    if (mid < .5f || goal < .5f)
        return nominal;
    // Use a small dead band for stable near-matches. A few highly coloured
    // maria should not become excessive when enhancing a pale majority.
    float ratio = std::min(goal / mid, tail / high);
    if (std::abs(ratio - 1) <= .10f)
        return nominal;
    return std::clamp(std::round(2 * nominal * ratio) / 2, 3.f, 6.f);
}

// A single monotone curve for the complete luminance plane. Exposure and
// contrast come from the guide alone, never from any colour channel or tile.
void stretchLight(Mat &light, const Mat &normalized, Json &info) {
    vector<float> samples;
    for (int y = 0; y < light.rows; y += 3)
        for (int x = 0; x < light.cols; x += 3) {
            float v = light.at<float>(y, x);
            if (normalized.at<float>(y, x) > .09f && v > 0 && v < .995f)
                samples.push_back(v);
        }
    if (samples.size() < 256) {
        info["reason"] = "insufficient_signal";
        return;
    }
    const double mid = percentile(samples, .5), high = percentile(samples, .995);
    const double white = .96, target = linearize(balancedTarget / 255.f);
    auto logit = [](double x) { return std::log(x / (1 - x)); };
    double contrast = std::clamp((logit(.70 / white) - logit(target / white)) /
                                     std::max(.1, logit(high) - logit(mid)), .85, 1.35);
    double offset = logit(target / white) - contrast * logit(mid);
    vector<float> curve(65536);
    for (int i = 1; i < 65535; ++i)
        curve[i] = float(white / (1 + std::exp(-offset - contrast * logit(i / 65535.))));
    curve.back() = float(white);
    light.forEach<float>([&](float &v, const int *) { v = curve[cvRound(v * 65535)]; });
    info = {{"applied", true}, {"samples", samples.size()}, {"mid", mid}, {"p995", high},
            {"target", target}, {"contrast", contrast}, {"offset", offset}, {"white", white}};
}

// When a full WAC2 matrix is unsafe, keep the user's channel directions.
// Estimate broad colour variation separately from fine residuals, excluding
// sky, saturated areas and the borders of the overlapping footprints.
V2 relativeBalance(const Mat &r, const Mat &b, const Mat &support, const Mat &light,
                   float &gain, Json &info) {
    const double scale = std::min(1., 384. / std::max(r.cols, r.rows));
    Mat w, l, small[2], broad[2];
    resize(support, w, {}, scale, scale, INTER_AREA);
    resize(light, l, w.size(), 0, 0, INTER_AREA);
    Mat mask;
    GaussianBlur(w, mask, {}, 1.4);
    vector<float> spread[2], noise[2];
    vector<Point> points;
    for (int y = 0; y < w.rows; ++y)
        for (int x = 0; x < w.cols; ++x)
            if (mask.at<float>(y, x) > .94f && w.at<float>(y, x) > .95f &&
                l.at<float>(y, x) > .015f && l.at<float>(y, x) < .85f)
                points.emplace_back(x, y);
    info["sites"] = points.size();
    if (points.size() < 100) {
        gain = 1;
        return {1, 1};
    }
    V2 signal, residual;
    for (int k = 0; k < 2; ++k) {
        const auto &source = k ? b : r;
        resize(source.mul(support), small[k], w.size(), 0, 0, INTER_AREA);
        GaussianBlur(small[k], broad[k], {}, 1.4);
        divide(broad[k], mask + 1.e-6f, broad[k]);
        for (auto p : points) {
            float v = broad[k].at<float>(p);
            spread[k].push_back(std::abs(v));
            noise[k].push_back(std::abs(small[k].at<float>(p) / w.at<float>(p) - v));
        }
        signal[k] = percentile(spread[k], .80);
        residual[k] = percentile(noise[k], .80);
    }
    // Compress an over-responsive axis gently. Do not amplify the weaker
    // axis if its structure is indistinguishable from noise.
    float ratio = std::clamp(std::sqrt((signal[1] + .002f) / (signal[0] + .002f)), .70f, 1.43f);
    V2 weights(ratio, 1 / ratio);
    for (int k = 0; k < 2; ++k)
        weights[k] *= unit(signal[k] / std::max(.0015f, 1.4f * residual[k]));
    vector<V3> rgb;
    for (auto p : points) {
        V2 d(broad[0].at<float>(p) * weights[0], broad[1].at<float>(p) * weights[1]);
        V3 c(std::exp(6 * d[0]), 1, std::exp(6 * d[1]));
        rgb.push_back(c * (l.at<float>(p) / c.dot(Y)));
    }
    Mat lab;
    cvtColor(Mat(int(rgb.size()), 1, CV_32FC3, rgb.data()), lab, COLOR_LRGB2Lab);
    vector<float> colors;
    for (int i = 0; i < lab.rows; ++i) {
        V3 v = lab.at<V3>(i, 0);
        colors.push_back(std::hypot(v[1], v[2]));
    }
    float mid = percentile(colors, .5), high = percentile(colors, .90);
    float quality = unit(float(norm(signal)) / std::max(.005f, 2.f * float(norm(residual))));
    gain = std::clamp(6 * std::min(4.8f / std::max(.1f, mid), 12.f / std::max(.1f, high)),
                      1.f, 2.f + 15.f * quality);
    info["signal"] = {signal[0], signal[1]};
    info["residual"] = {residual[0], residual[1]};
    info["weights"] = {weights[0], weights[1]};
    info["preview_c"] = {mid, high};
    info["confidence"] = quality;
    return weights;
}

constexpr int wacInputGain = 6;

Vec3w ratioPixel(float y, float support, V2 d, float limit) {
    d *= support / std::sqrt(1.f + d.dot(d) / (limit * limit));
    V3 color(std::exp(d[0]), 1.f, std::exp(d[1]));
    color *= y / color.dot(Y);
    V3 neutral(y, y, y);
    color = neutral + (color - neutral) * highlightScale(y, std::max({color[0], color[1], color[2]}) - y);
    Vec3w rgb;
    for (int k = 0; k < 3; ++k)
        rgb[k] = saturate_cast<ushort>(65535 * display(unit(color[k])));
    return rgb;
}

Mat ratioImage(const Mat &light, const Mat &support, const Mat &r, const Mat &b, float gain,
               V2 weights = {1, 1}, float limit = .75f) {
    Mat result(light.size(), CV_16UC3);
    result.forEach<Vec3w>([&](Vec3w &pixel, const int *p) {
        V2 d(r.at<float>(p) * weights[0], b.at<float>(p) * weights[1]);
        Vec3w rgb = ratioPixel(light.at<float>(p), support.at<float>(p), d * gain, limit);
        pixel = {rgb[2], rgb[1], rgb[0]};
    });
    return result;
}

float ramp(float t) {
    t = unit(t);
    // Keep the original evaluation order for direct composites and WAC2 samples.
    return t * (t * (3 - 2 * t));
}

// Only the extension above the 1.2.11 taper varies in the gallery. Keep the
// original operands for those pixels, never a delta from the last render.
struct ShadowPixel {
    int x;
    V2 ratio;
    float light, strict, base, distance, level, contrast, inside, safe, dark, stable;
    float weight(BandShadows cfg) const {
        const float guard = cfg.edge < 100 ? .5f + cfg.edge / 200.f : cfg.edge / 100.f;
        float smooth = ramp((.4f - contrast * guard) / .25f);
        float margin = ramp(distance / ((1.6f - .6f * dark) * guard));
        float relaxed = std::sqrt(margin * ramp((level - .035f) / .05f));
        float extra = std::max(0.f, relaxed - base) * (smooth * stable);
        float target = std::min(1.f, base + extra * (cfg.color / 100.f));
        target = strict + (target - strict) * ramp((.4f - level) / .16f);
        return strict + (target - strict) * inside * safe;
    }
    Vec3w input(float w) const { return ratioPixel(light, w, ratio * wacInputGain, .75f); }
};
constexpr BandShadows conservative{0, 100}, strongest{BandShadows::maxColor, BandShadows::minEdge};
using ShadowRows = vector<vector<ShadowPixel>>;

// Keep the original, conservative master for feature matching, WAC2 fitting
// and metering. Only revise the full-size render input, never the fit.
void retainShadowColor(Image &image, const Mat &light, Mat &support, const Mat &distance,
                       const Mat &guide, const Mat &values, float sigma, const Mat &r,
                       const Mat &b, BandShadows cfg, ShadowRows *rows) {
    Mat second;
    multiply(values, values, second);
    GaussianBlur(second, second, Size(), sigma);
    const auto &m = image.model;
    const float scale = float(image.raw.cols) / image.preview.cols;
    const float cx = float(m.pose(0, 2)) * scale, cy = float(m.pose(1, 2)) * scale;
    const float radius = .5f * m.diameter;
    if (rows)
        rows->resize(light.rows);
    parallel_for_(Range(0, light.rows), [&](const Range &range) {
        for (int y = range.start; y < range.end; ++y) {
            for (int x = 0; x < light.cols; ++x) {
                float &w = support.at<float>(y, x);
                float d = distance.at<float>(y, x) / sigma, g = guide.at<float>(y, x);
                if (d == 0 || w == 1 || g >= .4f)
                    continue;
                float dx = x - cx, dy = y - cy;
                float depth = radius - std::sqrt(dx * dx + dy * dy);
                float inside = ramp((depth / radius - .04f) / .04f);
                if (!inside)
                    continue;
                V2 ratio(r.at<float>(y, x), b.at<float>(y, x));
                float safe = ramp((.07f - std::sqrt(ratio.dot(ratio))) / .045f);
                if (!safe)
                    continue;
                float visible = ramp((d - 1) / 1.2f) * ramp((g - .07f) / .07f);
                float base = std::sqrt(std::max(w, visible));
                float variance = std::max(0.f, second.at<float>(y, x) - g * g);
                float contrast = std::sqrt(variance) / std::max(.065f, g);
                float dark = ramp((.2f - g) / .1f);
                float magnitude = std::hypot(ratio[0], ratio[1]);
                float stable = dark + (1 - dark) * ramp((.03f - magnitude) / .018f);
                ShadowPixel pixel{x, ratio, light.at<float>(y, x), w, base, d, g, contrast,
                                  inside, safe, dark, stable};
                if (rows && pixel.weight(strongest) > pixel.weight(conservative))
                    (*rows)[y].push_back(pixel);
                float adjusted = pixel.weight(cfg);
                if (adjusted > w) {
                    w = adjusted;
                    image.raw.at<Vec3w>(y, x) = pixel.input(w);
                }
            }
        }
    });
}

void calibrateBands(Frame &frame, const Mat &support, float &strength, BandColor &mode, Json &info) {
    auto &m = frame.image->model;
    bool colored = m.response.colored();
    info = {{"profile", m.profile}, {"sites", m.samples.size()}, {"inliers", m.registration.inliers},
            {"input_gain", wacInputGain}, {"fit", colored ? "precolored" : "standard"},
            {"baseline", colored ? m.response.baseline : m.before},
            {"heldout", colored ? m.response.error : m.after}};
    bool automatic = mode == BandColor::Auto;
    if (automatic || mode == BandColor::Spatial) {
        bool spatial = fitBandField(m, frame.image->preview.size(), info);
        if (!automatic && !spatial)
            throw std::runtime_error("band_field");
        mode = spatial ? BandColor::Spatial : BandColor::Wac;
    }
    auto &cfg = frame.edit();
    // Only apply the spatial residual checked above (jointField), never
    // stack a second spectral/illumination field from the single-image path.
    cfg.spatial = false;
    cfg.stretch = cfg.moonBalance = cfg.highlightGuard = false;
    cfg.highlightRelief = 0;
    if (automatic)
        strength = automaticGain(frame, support, info["meter"]);
    // The meter uses the classic look as its reference. Leave the calibrated
    // master neutral so every gallery tile starts from exactly the same RGB.
    cfg.choosePalette(0);
    cfg.saturation = strength;
}

void renderBands(const Frame &frame, Mat &bgr, const Mat &linearL, const Mat &support) {
    // Request linear RGB. Only the chromaticity of this rendering survives.
    bgr = develop(frame, true, true);
    bgr.forEach<Vec3w>([&](Vec3w &pixel, const int *p) {
        float y = linearL.at<float>(p);
        V3 neutral = V3::all(y), color(pixel[2], pixel[1], pixel[0]);
        float light = color.dot(Y);
        if (light > 0) {
            color *= y / light;
            float peak = std::max({color[0], color[1], color[2]});
            color = neutral + (color - neutral) * (support.at<float>(p) * highlightScale(y, peak - y));
        } else
            color = neutral;
        for (int k = 0; k < 3; ++k)
            pixel[2 - k] = saturate_cast<ushort>(65535 * display(unit(color[k])));
    });
}
} // namespace

// Owned only by the open gallery. The rendering worker is the single writer
// of source.raw and support. Drag previews read only the frozen response maps.
struct BandCache {
    Frame source;
    Mat light, support;
    ShadowRows rows;
    BandShadows anchor;
    Mat original, lower, upper, limits;
    double sigma = 1;
    struct Sample {
        int index;
        float initial;
    };
    vector<Sample> samples;

    Mat render(BandShadows cfg) {
        parallel_for_(Range(0, int(rows.size())), [&](const Range &range) {
            for (int y = range.start; y < range.end; ++y) {
                auto out = source.image->raw.ptr<Vec3w>(y);
                auto weights = support.ptr<float>(y);
                for (const auto &s : rows[y]) {
                    float w = s.weight(cfg);
                    weights[s.x] = w;
                    out[s.x] = s.input(w);
                }
            }
        });
        Mat bgr;
        renderBands(source, bgr, light, support);
        return bgr;
    }

    // Group native pixels by their footprint on the preview. Adjacent
    // colours share the WAC2 smoothing kernel, even at a hard shadow edge.
    Mat weights(BandShadows cfg, bool bounds) const {
        Mat map = Mat::zeros(original.size(), CV_32FC2);
        auto dst = map.ptr<V2>();
        size_t i = 0;
        for (const auto &line : rows)
            for (const auto &s : line) {
                const auto &p = samples[i++];
                auto &v = dst[p.index];
                if (bounds) {
                    v[0] += p.initial - s.weight(conservative);
                    v[1] += s.weight(strongest) - p.initial;
                } else {
                    float change = s.weight(cfg) - p.initial;
                    v[change > 0] += std::abs(change);
                }
            }
        GaussianBlur(map, map, {}, sigma);
        return map;
    }
    void prepare(const Mat &preview, BandShadows cfg) {
        original = preview;
        anchor = cfg;
        const double sx = double(preview.cols) / light.cols, sy = double(preview.rows) / light.rows;
        sigma = std::max(.55, sx * source.modelAt(0).chromaSigma(source.edit(), false));
        for (int y = 0; y < light.rows; ++y)
            for (const auto &s : rows[y]) {
                int idx = int((y + .5) * sy) * preview.cols + int((s.x + .5) * sx);
                samples.push_back({idx, s.weight(cfg)});
            }
        // Cache the calibrated extremes once. Interpolate in linear RGB,
        // with a separate local response on either side of the initial look.
        limits = weights(cfg, true);
        auto endpoint = [&](BandShadows setting) -> Mat {
            if (setting == cfg)
                return Mat::zeros(preview.size(), CV_32FC3);
            auto frame = bandPaletteFrame(render(setting), 0);
            return frame.image->preview - preview;
        };
        lower = endpoint(conservative);
        upper = endpoint(strongest);
    }
    Mat preview(BandShadows cfg) const {
        if (cfg == anchor)
            return original;
        Mat amount = weights(cfg, false);
        Mat result = original.clone();
        parallel_for_(Range(0, result.rows), [&](const Range &range) {
            for (int y = range.start; y < range.end; ++y) {
                auto pixels = result.ptr<V3>(y);
                const V2 *w = amount.ptr<V2>(y), *limit = limits.ptr<V2>(y);
                const auto low = lower.ptr<V3>(y), high = upper.ptr<V3>(y);
                for (int x = 0; x < result.cols; ++x) {
                    if (w[x][0] > 0 && limit[x][0] > 0)
                        pixels[x] += low[x] * unit(w[x][0] / limit[x][0]);
                    if (w[x][1] > 0 && limit[x][1] > 0)
                        pixels[x] += high[x] * unit(w[x][1] / limit[x][1]);
                }
            }
        });
        return result;
    }
};

Mat previewBandShadows(const BandComposite &proof, BandShadows cfg) {
    if (!cfg.valid() || !proof.cache)
        throw std::runtime_error("option");
    return proof.cache->preview(cfg);
}

// Use the same native render as the CLI on release, never export an
// interpolated preview. Reuse the editor geometry and mask measured on L.
BandComposite renderBandShadows(BandComposite proof, BandShadows cfg) {
    if (!cfg.valid() || !proof.cache)
        throw std::runtime_error("option");
    if (cfg == proof.shadows)
        return proof;
    auto master = bandPaletteFrame(proof.cache->render(cfg), 0);
    auto im = std::make_shared<Image>(*proof.frame.image);
    im->raw = im->original = master.image->raw;
    im->preview = master.image->preview;
    im->fingerprint = fingerprint(*im, im->raw);
    auto info = Json::parse(proof.report);
    info["shadows"] = {{"color_percent", cfg.color}, {"edge_protection_percent", cfg.edge},
                       {"applied", cfg.color != 0}};
    proof.report = im->bandReport = info.dump(2);
    proof.shadows = cfg;
    proof.frame.image = std::move(im);
    return proof;
}

BandComposite composeBands(const BandFiles &files, BandColor mode, float strength, bool stretch,
                           int palette, BandShadows shadows, bool interactive) {
    if (palette < -1 || palette >= int(std::size(palettes)) || !shadows.valid())
        throw std::runtime_error("option");
    if (!strength)
        strength = bandGains[defaultBandGain(mode)];
    const bool hasL = !files[3].empty();
    const int luminance = hasL ? 3 : 1;
    int reference = luminance;
    const char *role[] = {"R", "G", "B", "L"};
    for (int i = 0; i < (hasL ? 4 : 3); ++i) {
        if (files[i].empty())
            throw std::runtime_error("bands");
        for (int j = 0; j < i; ++j) {
            std::error_code error;
            if (files[i] == files[j] || std::filesystem::equivalent(files[i], files[j], error)) {
                if (i != 3)
                    throw std::runtime_error("bands");
                reference = j;
            }
        }
    }
    Json stats = {{"version", MP_VERSION}, {"mapping", hasL ? "LRGB" : "RGB"},
                  {"luminance", role[luminance]}, {"requested", methodName(mode)}};
    Plane l(files[luminance], stats[role[luminance]], true);
    if (hasL && reference != luminance) {
        stats[role[reference]] = stats["L"];
        stats["L"]["shared_with"] = role[reference];
    }
    Size size = l.values.size();
    stats["size"] = {size.width, size.height};
    Mat valid = (l.values > .065) & (l.linear < .995);
    float sigma = std::clamp(std::max(size.width, size.height) / 950.f, 1.f, 5.f);
    Mat guide, channels[3];
    GaussianBlur(l.values, guide, Size(), sigma);
    for (int k = 0; k < 3; ++k) {
        if (k == reference) {
            // The R and B buffers are converted to log ratios in place.
            // Their shared L guide must remain an unmodified intensity map.
            channels[k] = k == 1 ? guide : guide.clone();
            continue;
        }
        auto &info = stats[role[k]];
        Plane band(files[k], info);
        Mat channel = registeredPlane(l, band, info);
        valid &= (channel > .045) & (channel * band.peak + band.black < .995);
        GaussianBlur(channel, channels[k], Size(), sigma);
    }
    Mat support;
    distanceTransform(valid, support, DIST_L2, 3);
    valid.release();
    Mat trusted = (support > 4 * sigma) & (guide > .2);
    const int overlap = countNonZero(trusted);
    if (overlap < std::max(4096, countNonZero(l.values > .2) / 3))
        throw std::runtime_error("band_match");
    stats["overlap_pixels"] = overlap;
    for (int k = 0; k < 3; ++k) {
        if (k == reference)
            continue;
        auto &info = stats[role[k]];
        Mat &channel = channels[k];
        float radius = 1.25f * sigma;
        auto psf = fitBandResponse(guide, channel, trusted, radius);
        info["psf"] = {{"applied", psf.active()}, {"radius", radius},
                       {"weights", {psf.weights[0], psf.weights[1]}},
                       {"rms_before", psf.before}, {"rms_after", psf.after}};
        correctBand(guide, channel, psf, radius);
    }
    // The fourth plane controls detail only. All colour ratios use the
    // registered green channel even when the user supplies a separate L.
    for (int k : {0, 2}) {
        Mat &channel = channels[k];
        divide(channel, channels[1] + 1.e-7f, channel);
        cv::max(channel, .001, channel);
        cv::log(channel, channel);
        vector<float> sample;
        for (int y = 0; y < size.height; y += 3)
            for (int x = 0; x < size.width; x += 3)
                if (trusted.at<uchar>(y, x))
                    sample.push_back(channel.at<float>(y, x));
        if (sample.size() < 100)
            throw std::runtime_error("band_match");
        float pivot = percentile(sample, .5);
        stats[role[k]]["log_ratio_center"] = pivot;
        channel -= pivot;
    }
    trusted.release();
    channels[1].release();
    Mat distance = support;
    if (mode != BandColor::Direct)
        support = Mat(size, CV_32F);
    support.forEach<float>([&](float &weight, const int *p) {
        float d = distance.at<float>(p) / sigma;
        float g = guide.at<float>(p);
        weight = ramp(unit((d - 1) / 3.f) * unit((g - .07f) / .12f));
    });
    std::shared_ptr<BandCache> cache;
    // Fit in the original photometric domain, independently of the display
    // curve. The luminance plane is never warped or spatially smoothed.
    Mat output = ratioImage(l.linear, support, channels[0], channels[2],
                            mode == BandColor::Direct ? strength : wacInputGain);
    stats["tone"] = {{"applied", false}};
    if (mode != BandColor::Direct) {
        const bool automatic = mode == BandColor::Auto;
        auto frame = compositeFrame(output);
        output.release();
        if (frame) {
            calibrateBands(*frame, support, strength, mode, stats["calibration"]);
            if (interactive)
                cache = std::make_shared<BandCache>();
            retainShadowColor(*frame->image, l.linear, support, distance, guide, l.values, sigma,
                              channels[0], channels[2], shadows, cache ? &cache->rows : nullptr);
            channels[0].release();
            channels[2].release();
        } else if (!automatic)
            throw std::runtime_error("band_wac");
        distance.release();
        guide.release();
        if (stretch && automatic)
            stretchLight(l.linear, l.values, stats["tone"]);
        l.values.release();
        if (!frame) {
            mode = BandColor::Relative;
            stats["fallback"] = "band_wac";
            V2 weights = relativeBalance(channels[0], channels[2], support, l.linear,
                                         strength, stats["relative"]);
            output = ratioImage(l.linear, support, channels[0], channels[2], strength, weights, .45f);
        } else {
            renderBands(*frame, output, l.linear, support);
            if (cache) {
                cache->source = std::move(*frame);
                cache->light = std::move(l.linear);
                cache->support = std::move(support);
            }
            if (automatic && mode == BandColor::Wac)
                stats["fallback"] = "band_field";
        }
    }
    stats["method"] = methodName(mode);
    stats["strength"] = strength;
    const bool wac = mode == BandColor::Wac || mode == BandColor::Spatial;
    stats["shadows"] = {{"color_percent", shadows.color}, {"edge_protection_percent", shadows.edge},
                        {"applied", wac && shadows.color != 0}};
    if (palette == -1)
        palette = wac ? classicPalette : 0;
    stats["palette"] = palettes[palette];
    if (wac)
        stats["calibration"]["palette"] = palettes[palette];
    bool stretched = stats["tone"]["applied"];
    auto master = bandPaletteFrame(std::move(output), palette);
    if (cache && std::none_of(cache->rows.begin(), cache->rows.end(),
                              [](const auto &row) { return !row.empty(); }))
        cache.reset();
    if (cache)
        cache->prepare(master.image->preview, shadows);
    return {std::move(master), stats.dump(2), mode, stretched, shadows, std::move(cache)};
}
} // namespace mp
