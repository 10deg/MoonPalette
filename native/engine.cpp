#include "moon.hpp"
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#include <opencv2/features.hpp>
#include <opencv2/geometry.hpp>
#include <opencv2/video/tracking.hpp>
#include <zlib.h>
#include <tiffio.h>
#include "srgb.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <map>
#include <set>
#include <stdexcept>

namespace mp {
using namespace cv;
using std::vector;
using V2 = Vec2f;
using V3 = Vec3f;
using RGB16 = Vec<unsigned short, 3>;
template <class T> double quantile(vector<T> a, double p = .5) {
    if (a.empty())
        throw std::runtime_error("samples");
    double f = (a.size() - 1) * p;
    size_t i = size_t(f);
    std::nth_element(a.begin(), a.begin() + i, a.end());
    double v = a[i];
    return f == i ? v : v + (f - i) * (*std::min_element(a.begin() + i + 1, a.end()) - v);
}
Bytes read(const Path &path, size_t limit) {
#ifdef _WIN32
    if (path.parent_path() == resourceRoot)
        return embedded(path.filename(), limit);
#endif
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    auto n = in.tellg();
    if (n <= 0 || size_t(n) > limit)
        throw std::runtime_error("file");
    Bytes data(static_cast<size_t>(n));
    in.seekg(0);
    if (!in.read(reinterpret_cast<char *>(data.data()), n))
        throw std::runtime_error("file");
    return data;
}
// Immutable lookup tables for the two transfer curves.
struct Curves {
    std::array<float, 65536> srgb, linear;
    std::array<unsigned short, 65536> encoded;
    Curves() {
        for (int i = 0; i <= 65535; i++) {
            float f = i / 65535.f;
            linear[i] = f;
            srgb[i] = f <= .04045f ? f / 12.92f : std::pow((f + .055f) / 1.055f, 2.4f);
            float y = f <= .0031308f ? 12.92f * f : 1.055f * std::pow(f, 1 / 2.4f) - .055f;
            encoded[i] = saturate_cast<ushort>(y * 65535);
        }
    }
} const curves;
Mat decode(const Mat &raw, bool linear) {
    const auto &lut = linear ? curves.linear : curves.srgb;
    Mat rgb(raw.size(), CV_32FC3);
    parallel_for_(Range(0, raw.rows), [&](const Range &r) {
        for (int y = r.start; y < r.end; y++) {
            auto src = raw.ptr<ushort>(y);
            auto dst = rgb.ptr<float>(y);
            for (int x = 0; x < 3 * raw.cols; x++)
                dst[x] = lut[src[x]];
        }
    });
    return rgb;
}
Mat luminance(const Mat &rgb) {
    Mat gray;
    transform(rgb, gray, Matx13f(Y[0], Y[1], Y[2]));
    return gray;
}
int footerRows(const Mat &raw) {
    int h = raw.rows, w = raw.cols, y0 = h * 3 / 4, step = std::max(1, w / 512);
    if (std::min(h, w) < 160)
        return 0;
    Mat strip(h - y0, (w + step - 1) / step, CV_32F);
    vector<float> levels;
    float gap = 4;
    int best = 0;
    for (int y = 0; y < strip.rows; y++) {
        vector<float> row, diff;
        for (int x = 0; x < strip.cols; x++) {
            float v = raw.at<RGB16>(y0 + y, x * step)[1] / 257.f;
            strip.at<float>(y, x) = v;
            row.push_back(v);
            if (y)
                diff.push_back(v - strip.at<float>(y - 1, x));
        }
        levels.push_back(float(quantile(row)));
        if (y && y < strip.rows - std::max(14, h / 32)) {
            float q = float(quantile(diff));
            if (q >= gap) {
                gap = q;
                best = y;
            }
        }
    }
    if (!best)
        return 0;
    float level = float(quantile(vector<float>(levels.begin() + best, levels.end())));
    Mat panel = strip.rowRange(best, strip.rows);
    if (level > 60 || std::abs(level - levels[best]) > 9 ||
        countNonZero(abs(panel - level) < 5) < .65 * panel.total())
        return 0;
    int split = panel.rows * 2 / 3;
    auto bright = [&](int x1, int x2, int y1, int y2, float d) {
        Mat region = panel(Range(y1, y2), Range(x1, x2));
        return countNonZero(region > level + d) / double(region.total());
    };
    int n = panel.cols;
    return bright(0, n / 2, 0, split, 80) >= .008 && bright(2 * n / 3, n, 0, split, 80) >= .003 &&
                   bright(0, 3 * n / 4, split, panel.rows, 24) >= .01
               ? panel.rows
               : 0;
}

Mat aligned(const Mat &clean, const Model &m, float scale) {
    vector<Mat> ch;
    split(clean, ch);
    for (int i = 0; i < 2; i++) {
        auto t = m.shifts[i] * scale;
        if (t.x == 0 && t.y == 0)
            continue;
        Mat out;
        warpAffine(ch[i * 2], out, Matx23f(1, 0, t.x, 0, 1, t.y), clean.size(), INTER_CUBIC,
                   BORDER_REPLICATE);
        ch[i * 2] = out;
    }
    Mat result;
    merge(ch, result);
    cv::max(result, 0, result);
    cv::min(result, 1, result);
    return result;
}
void registration(const Image &im, const Mat &valid, Model &m) {
    vector<Point> points, origins;
    findNonZero(valid, points);
    int w = im.raw.cols, h = im.raw.rows;
    int tile = std::min({w, h, 384});
    if (points.empty() || tile < 48)
        return;
    for (int j = 0; j < 150; j++) {
        Point pt = points[j * (points.size() - 1) / 149];
        Point corner(std::clamp(int(pt.x * double(w) / valid.cols) - tile / 2, 0, w - tile),
                     std::clamp(int(pt.y * double(h) / valid.rows) - tile / 2, 0, h - tile));
        if (std::none_of(origins.begin(), origins.end(), [&](Point a) {
                return abs(a.x - corner.x) + abs(a.y - corner.y) <= tile * .85;
            }))
            origins.push_back(corner);
    }
    vector<float> xs[2], ys[2];
    int n = std::min(9, int(origins.size()));
    for (int j = 0; j < n; j++) {
        Point pt = origins[j * (origins.size() - 1) / std::max(1, n - 1)];
        Mat patch = decode(im.raw(Rect(pt, Size(tile, tile))), im.linear), smooth;
        GaussianBlur(patch, smooth, Size(), 4);
        vector<Mat> channels;
        split(patch - smooth, channels);
        for (int i = 0; i < 2; i++) {
            Mat warp = Mat::eye(2, 3, CV_32F);
            try {
                auto score = findTransformECC(
                    channels[1], channels[2 * i], warp, MOTION_TRANSLATION,
                    TermCriteria(TermCriteria::COUNT | TermCriteria::EPS, 35, 1e-5), noArray(), 5);
                if (score > .72 && norm(warp.col(2)) <= 5) {
                    xs[i].push_back(-warp.at<float>(0, 2));
                    ys[i].push_back(-warp.at<float>(1, 2));
                }
            } catch (const cv::Exception &) {
                continue;
            }
        }
    }
    for (int i = 0; i < 2; i++)
        if (!xs[i].empty())
            m.shifts[i] = Point2f(float(quantile(xs[i])), float(quantile(ys[i])));
}

struct Features {
    vector<KeyPoint> points;
    Mat desc;
    Features(const Mat &gray, const Mat &mask, bool flip) {
        Mat image, valid;
        if (flip) {
            cv::flip(gray, image, 1);
            cv::flip(mask, valid, 1);
        } else {
            image = gray;
            valid = mask;
        }
        SIFT::create(2400, 3, .018)->detectAndCompute(image, valid, points, desc);
        if (flip)
            for (auto &p : points)
                p.pt.x = gray.cols - 1 - p.pt.x;
    }
};
struct Atlas {
    Mat colors, cgiColors, valid, grayImage;
    vector<Features> features;
    std::string profile;
    int referenceSide = 0;
    float gain = 1;
    explicit Atlas(const Path &path) {
        constexpr int w = 1152, s = 384;
        Bytes src = read(path, 4 * 1024 * 1024), buf(w * w * 2 + s * s * 4);
        uLongf n = buf.size();
        if (uncompress(buf.data(), &n, src.data(), src.size()) != Z_OK || n != buf.size())
            throw std::runtime_error("atlas");
        Mat gray(w, w, CV_8U, buf.data()), mask(w, w, CV_8U, buf.data() + w * w);
        Mat c(s, s, CV_16SC2, buf.data() + 2 * w * w), small;
        c.convertTo(small, CV_32F, .0001);
        resize(small, cgiColors, Size(w, w));
        GaussianBlur(cgiColors, cgiColors, Size(), w / 360.);
        auto file = path.parent_path() / "wac.dat";
        {
            auto packed = read(file, 1024 * 1024);
            Bytes table(8 + s * s * 4);
            uLongf length = table.size();
            if (uncompress(table.data(), &length, packed.data(), packed.size()) != Z_OK ||
                length < 8)
                throw std::runtime_error("atlas");
            profile.assign(table.begin(), table.begin() + 4);
            int side = referenceSide = table[4] + 256 * table[5];
            gain = (table[6] + 256 * table[7]) / 1000.f;
            if ((profile != "WAC2" && profile != "WAC1" && profile != "CGI2") || side < 64 ||
                side > s || length != 8u + 4u * side * side || gain < .5 || gain > 4)
                throw std::runtime_error("atlas");
            Mat source(side, side, CV_16SC2, table.data() + 8);
            source.convertTo(small, CV_32F, .0001 * (profile == "WAC1" ? 1 : gain));
        }
        resize(small, colors, Size(w, w));
        GaussianBlur(colors, colors, Size(), w / 360.);
        erode(mask, valid, Mat::ones(7, 7, CV_8U));
        grayImage = gray.clone();
        features.emplace_back(gray, mask, false);
        features.emplace_back(gray, mask, true);
    }
};

static const Atlas &atlasFor(const Path &reference) {
    static const Atlas atlas(reference);
    return atlas;
}
Mat wacColors() {
    Mat result;
    resize(atlasFor(dataFile("lroc.dat")).colors, result, Size(384, 384), 0, 0, INTER_AREA);
    return result;
}

// Additional side-lit terrain is for feature matching only. Descriptors
// are cached lazily so the normal full-disc path has no extra SIFT cost.
static const vector<Features> &phaseViews(const Atlas &ref) {
    static const auto views = [&] {
        vector<Features> list;
        auto path = dataFile("phase.dat");
#ifdef _WIN32
        if (path.parent_path() != resourceRoot && !std::filesystem::exists(path))
#else
        if (!std::filesystem::exists(path))
#endif
            return list;
        auto bytes = read(path, 1024 * 1024);
        Bytes raw(8 + 2 * 960 * 960);
        uLongf length = raw.size();
        if (uncompress(raw.data(), &length, bytes.data(), bytes.size()) != Z_OK || length < 8 ||
            std::string(raw.begin(), raw.begin() + 4) != "P077")
            throw std::runtime_error("atlas");
        int side = raw[4] + 256 * raw[5], bits = raw[6];
        if (side < 256 || side > 960 || length != 8u + 2u * side * side || bits < 4 || bits > 8)
            throw std::runtime_error("atlas");
        for (int i = 0; i < 2; i++) {
            Mat small(side, side, CV_8U, raw.data() + 8 + i * side * side), gray;
            small.convertTo(gray, CV_8U, 255. / ((1 << bits) - 1));
            resize(gray, gray, ref.valid.size(), 0, 0, INTER_LINEAR);
            Mat valid = ref.valid & (gray > 12);
            if (countNonZero(valid) < 1000)
                throw std::runtime_error("atlas");
            for (bool flip : {false, true}) {
                list.emplace_back(gray, valid, flip);
                if (list.back().desc.rows < 16)
                    throw std::runtime_error("atlas");
            }
        }
        return list;
    }();
    return views;
}

struct Pair {
    V2 x, y;
    Point pt;
};
struct Fit {
    V2 center, b;
    Matx22f matrix;
    V2 operator()(V2 c) const { return matrix * (c - center) + b; }
};
Fit solveFit(const vector<Pair> &pairs, const V2 prior, int holdout, double penalty = .004) {
    vector<float> red, blue;
    vector<Pair> train;
    for (size_t i = 0; i < pairs.size(); i++)
        if (int(i % 4) != holdout) {
            auto p = pairs[i];
            train.push_back(p);
            red.push_back(p.x[0]);
            blue.push_back(p.x[1]);
        }
    Fit f;
    f.center = V2(float(quantile(red)), float(quantile(blue)));
    vector<double> weights(train.size(), 1);
    for (int pass = 0; pass < 6; pass++) {
        Matx33d lhs = Matx33d::zeros();
        Matx<double, 3, 2> rhs = Matx<double, 3, 2>::zeros(), params;
        for (size_t i = 0; i < train.size(); i++) {
            V2 x = train[i].x - f.center;
            Vec3d v(x[0], x[1], 1);
            for (int j = 0; j < 3; j++) {
                for (int k = 0; k < 3; k++)
                    lhs(j, k) += weights[i] * v[j] * v[k];
                for (int k = 0; k < 2; k++)
                    rhs(j, k) += weights[i] * v[j] * train[i].y[k];
            }
        }
        double ridge = train.size() * penalty * penalty;
        for (int k = 0; k < 2; k++) {
            lhs(k, k) += ridge;
            rhs(k, k) += ridge * prior[k];
        }
        if (!solve(lhs, rhs, params, DECOMP_CHOLESKY))
            throw std::runtime_error("fit");
        f.matrix = Matx22f(params(0, 0), params(1, 0), params(0, 1), params(1, 1));
        f.b = V2(params(2, 0), params(2, 1));
        vector<double> errors;
        for (auto &p : train)
            errors.push_back(norm(f(p.x) - p.y));
        double cap = 1.6 * quantile(errors) + 1e-6;
        for (size_t i = 0; i < train.size(); i++)
            weights[i] = std::min(1., cap / (errors[i] + 1e-6));
    }
    return f;
}

// Compare terrain variation, not absolute colour. A uniformly orange frame
// and a neutral one should give the same result. These are spatially smoothed
// matches inside the illuminated surface, before display saturation.
int colorFold(const Sample &s) {
    return (int(s.atlas.x / 132) + 2 * int(s.atlas.y / 132)) % 4;
}
ColorResponse colorSpread(const vector<Sample> &samples, int holdout) {
    vector<float> u, v, a, b;
    for (auto &s : samples)
        if (colorFold(s) != holdout) {
            u.push_back(s.x[0]);
            v.push_back(s.x[1]);
            a.push_back(s.y[0]);
            b.push_back(s.y[1]);
        }
    ColorResponse r;
    if (u.size() < 64)
        return r;
    r.center = V2(quantile(u), quantile(v));
    r.target = V2(quantile(a), quantile(b));
    for (size_t i = 0; i < u.size(); ++i) {
        u[i] = float(norm(V2(u[i], v[i]) - r.center));
        a[i] = float(norm(V2(a[i], b[i]) - r.target));
    }
    r.inputSpread = float(quantile(u));
    r.referenceSpread = float(quantile(a));
    if (r.inputSpread >= .06f && r.inputSpread > 1.75f * r.referenceSpread) {
        r.scale = std::clamp(r.referenceSpread / r.inputSpread, .025f, .55f);
        r.matrix *= r.scale;
    }
    return r;
}

ColorResponse fitColorResponse(const Model &m, Size size) {
    if (m.monochrome || m.profile != "WAC2" || m.samples.size() < 100 ||
        (!m.fallback && !m.regional()))
        return {};
    auto r = colorSpread(m.samples, -1);
    if (!r.colored()) {
        // Only lift a validated regional correction with actual colour signal.
        // Use a common ceiling across neighbouring tiles to limit seams.
        if (m.regional() && r.inputSpread > .003f && r.referenceSpread > .012f) {
            float t = unit((r.referenceSpread / r.inputSpread - 1.f) / .8f);
            float gain = 1 + (ColorResponse::maxGain - 1) * t * t * (3 - 2 * t);
            if (gain > 1) {
                Model trial = m;
                if (fitRegional(trial, size, false, gain)) {
                    r.localGain = gain;
                    r.matrix = trial.transform;
                    r.center = trial.center;
                    r.target = trial.target;
                    r.field = trial.field;
                    r.baseline = m.after;
                    r.error = trial.after;
                }
            }
        }
        return r;
    }

    // Normalize the axes before fitting. On already enhanced photographs an
    // ordinary unconstrained fit often collapses one axis. Regularize toward
    // a pure change of scale. Validate against this simpler alternative and
    // against a neutral field on unseen terrain, refitting scale in each fold.
    vector<float> simple, neutral, trial;
    for (int hold = 0; hold <= 4; ++hold) {
        auto part = hold == 4 ? r : colorSpread(m.samples, hold);
        if (!part.colored())
            return r;
        vector<Pair> train;
        for (auto &s : m.samples)
            if (colorFold(s) != hold)
                train.push_back({s.x * part.scale, s.y, s.pt});
        if (hold < 4 && train.size() + 20 > m.samples.size())
            return r;
        auto fit = solveFit(train, V2(1, 1), -1, .017);
        Mat singular;
        SVD::compute(fit.matrix, singular);
        if (determinant(fit.matrix) <= 0 || singular.at<float>(0) > 2 ||
            singular.at<float>(1) < .35f)
            return r;
        if (hold == 4) {
            r.matrix = fit.matrix * r.scale;
            r.target = fit.b;
            r.validated = true;
            break;
        }
        for (auto &s : m.samples)
            if (colorFold(s) == hold) {
                simple.push_back(float(norm(part.correct(s.x) - s.y)));
                neutral.push_back(float(norm(part.target - s.y)));
                trial.push_back(float(norm(fit(s.x * part.scale) - s.y)));
            }
        if (hold == 3) {
            r.baseline = float(quantile(simple));
            r.error = float(quantile(trial));
            if (r.error >= .92f * std::min(r.baseline, float(quantile(neutral))) ||
                quantile(trial, .9) >= quantile(simple, .9))
                return r;
        }
    }
    return r;
}

// Check a local solution on a separate grid of surface texture, not just
// the feature correspondences that selected it.
static bool localGrid(Registration &r, const Mat &gray, const Mat &valid, const Atlas &ref,
                      vector<Point2f> &src, vector<Point2f> &dst, bool detailMatch = false) {
    Model model;
    model.pose = r.transform;
    model.registration = r;
    Mat safe, atlas;
    erode(valid, safe, Mat::ones(5, 5, CV_8U));
    erode(ref.valid, atlas, Mat::ones(3, 3, CV_8U));
    int step = std::max(3, cvRound(std::sqrt(countNonZero(valid) / 1600.))), total = 0;
    vector<Point2f> a, b;
    for (int x = step / 2; x < safe.cols; x += step)
        for (int y = step / 2; y < safe.rows; y += step) {
            if (!safe.at<uchar>(y, x))
                continue;
            ++total;
            auto ll = lunarCoordinate(model, Point(x, y));
            if (!ll)
                continue;
            double z;
            auto q = project(*ll, {}, &z) * (1152 * .477) + Point2d(575.5, 575.5);
            if (z > .14 && atlas.at<uchar>(Point(q))) {
                a.emplace_back(x, y);
                b.emplace_back(q);
            }
        }
    if (a.size() < 40 || a.size() < .35 * total)
        return false;
    auto detail = [](const Mat &in, const vector<Point2f> &p, double sigma) {
        Mat y, fine, coarse, sampled;
        in.convertTo(y, CV_32F);
        cv::max(y, 8.8, y);
        cv::log(y, y);
        GaussianBlur(y, fine, Size(), std::max(.6, sigma / 5));
        GaussianBlur(y, coarse, Size(), sigma);
        remap(fine - coarse, sampled, Mat(p), noArray(), INTER_LINEAR);
        vector<float> values(sampled.ptr<float>(), sampled.ptr<float>() + p.size());
        cv::max(sampled, quantile(values, .04), sampled);
        cv::min(sampled, quantile(values, .96), sampled);
        sampled -= mean(sampled);
        return sampled;
    };
    double radius = std::hypot(model.pose(0, 0), model.pose(0, 1));
    Mat u = detail(gray, a, std::clamp(radius / 70, 2., 35.)),
        v = detail(ref.grayImage, b, 1152 * .477 / 70);
    r.textureScore = u.dot(v) / std::max(1e-10, norm(u) * norm(v));
    if (r.textureScore <= (detailMatch ? .56 : .35))
        return false;
    if (detailMatch && !verifyDetail(r, gray, ref.grayImage, a, b))
        return false;
    src.swap(a);
    dst.swap(b);
    return true;
}

void calibrate(Image &im, const Mat &valid, const Mat &clean, float scale, const Atlas &ref,
               const Mat &body) {
    auto &m = im.model;
    Mat gray;
    luminance(im.preview).convertTo(gray, CV_8U, 220 / m.peak, -.49999);
    Features scene(gray, valid, false);

    vector<Point2f> src, dst;
    std::optional<Viewpoint> geo;
    if (!im.fittedCapture.when.empty())
        geo = ephemeris(im.fittedCapture);
    Registration best;
    vector<Registration> local;
    for (int branch = 0; scene.points.size() >= 12 && branch < 2; ++branch) {
        if (branch && best.inliers)
            break;
        const auto &views = branch ? phaseViews(ref) : ref.features;
        for (size_t k = 0; k < views.size(); ++k) {
            const Features &refView = views[k];
            bool mirror = k % 2;
            int templatePhase = branch ? (k < 2 ? -77 : 77) : 0;
            vector<vector<DMatch>> hits;
            BFMatcher matcher(NORM_L2);
            matcher.knnMatch(scene.desc, refView.desc, hits, 2);
            vector<Point2f> scenePoints, atlasPoints;
            for (auto &h : hits)
                if (h.size() == 2 && h[0].distance < .74f * h[1].distance) {
                    scenePoints.push_back(scene.points[h[0].queryIdx].pt);
                    atlasPoints.push_back(refView.points[h[0].trainIdx].pt);
                }
            auto fit = solveDisc(scenePoints, atlasPoints, mirror, geo, gray.size(), scale);
            fit.templatePhase = templatePhase;
            if (fit.inliers > best.inliers)
                best = fit;
            if (!best.inliers) {
                scenePoints.clear();
                atlasPoints.clear();
                hits.erase(std::remove_if(hits.begin(), hits.end(),
                                          [](const auto &h) { return h.size() != 2; }),
                           hits.end());
                std::sort(hits.begin(), hits.end(), [](const auto &a, const auto &b) {
                    return a[0].distance / (a[1].distance + 1e-6f) <
                           b[0].distance / (b[1].distance + 1e-6f);
                });
                std::set<std::pair<int, int>> used, target;
                for (auto &h : hits)
                    if (h.size() == 2 && h[0].distance < .85f * h[1].distance) {
                        auto p = scene.points[h[0].queryIdx].pt;
                        auto q = refView.points[h[0].trainIdx].pt;
                        if (used.emplace(cvRound(p.x), cvRound(p.y)).second &&
                            target.emplace(cvRound(q.x), cvRound(q.y)).second) {
                            scenePoints.push_back(p);
                            atlasPoints.push_back(q);
                        }
                    }
                auto r = solveLocal(scenePoints, atlasPoints, mirror, geo, valid, scale);
                r.templatePhase = templatePhase;
                if (r.inliers)
                    local.push_back(r);
            }
            if (branch)
                continue;
            // Retain an independent affine consensus for sparse or distorted images.
            std::map<int, int> good;
            for (auto &h : hits)
                if (h.size() == 2 && h[0].distance < .76f * h[1].distance)
                    good[h[0].trainIdx] = h[0].queryIdx;
            if (good.size() < 12)
                continue;
            vector<Point2f> a, b;
            for (auto [i, j] : good) {
                a.push_back(scene.points[j].pt);
                b.push_back(refView.points[i].pt);
            }
            Mat inliers;
            auto affine = estimateAffine2D(a, b, inliers, RANSAC, 1152 * .015);
            if (affine.empty())
                continue;
            Mat s;
            SVD::compute(affine.colRange(0, 2), s);
            if (s.at<double>(0) > 1.45 * s.at<double>(1))
                continue;
            std::set<std::pair<int, int>> seen;
            vector<Point2f> x, y, hull;
            for (size_t i = 0; i < a.size(); i++)
                if (inliers.at<uchar>(int(i)) &&
                    seen.emplace(cvRound(a[i].x), cvRound(a[i].y)).second) {
                    x.push_back(a[i]);
                    y.push_back(b[i]);
                }
            if (x.size() < 12 || x.size() <= src.size())
                continue;
            convexHull(x, hull);
            if (contourArea(hull) < .06 * countNonZero(valid))
                continue;
            Mat reverse;
            invertAffineTransform(affine, reverse);
            const double radius = 1152 * .477;
            for (int row = 0; row < 2; row++) {
                const double *p = reverse.ptr<double>(row);
                m.pose(row, 0) = p[0] * radius;
                m.pose(row, 1) = p[1] * radius;
                m.pose(row, 2) = p[2] + 575.5 * (p[0] + p[1]);
            }
            m.diameter =
                2 * std::sqrt(std::abs(m.pose(0, 0) * m.pose(1, 1) - m.pose(1, 0) * m.pose(0, 1))) /
                scale;
            m.matches = int(x.size());
            src = x;
            dst = y;
        }
    }
    if (!best.inliers)
        for (auto &r : local)
            if (r.inliers > best.inliers && localGrid(r, gray, valid, ref, src, dst))
                best = r;
    if (!best.inliers)
        best = solveCrescent(gray, body, geo);
    if (!best.inliers && src.empty())
        for (auto &r : detailCandidates(gray, valid, ref.grayImage, ref.valid, geo, scale))
            if (r.inliers > best.inliers && localGrid(r, gray, valid, ref, src, dst, true))
                best = r;
    if (best.inliers) {
        m.geodetic = best.local;
        m.registration = best;
        m.pose = best.transform;
        m.diameter = float(2 * std::hypot(m.pose(0, 0), m.pose(0, 1)) / scale);
        m.matches = best.inliers;
        m.training = valid;
    } else if (src.size() < 12)
        throw std::runtime_error("landmarks");
    // Grayscale still requires a real terrain match, but has no chroma to fit.
    if (m.monochrome)
        return;
    Mat smooth;
    double side = std::max(clean.rows, clean.cols);
    GaussianBlur(aligned(clean, m, scale), smooth, Size(), std::max(1., side / 520));
    Mat c(clean.size(), CV_32FC2);
    vector<float> axes[2];
    for (int y = 0; y < c.rows; y++)
        for (int x = 0; x < c.cols; x++) {
            V3 pix = smooth.at<V3>(y, x);
            for (int j = 0; j < 2; j++) {
                float v = std::log(std::max(1e-7f, pix[2 * j]) / std::max(1e-7f, pix[1]));
                c.at<V2>(y, x)[j] = v;
                if (valid.at<uchar>(y, x))
                    axes[j].push_back(v);
            }
        }
    if (!im.useCGI) {
        m.profile = ref.profile;
        m.referenceSide = ref.referenceSide;
        m.referenceGain = ref.gain;
    }
    // Keep a neutral white point even if there is too little support for a fit.
    m.center = V2(float(quantile(axes[0])), float(quantile(axes[1])));
    V2 prior;
    for (int j = 0; j < 2; j++) {
        double spread = (quantile(axes[j], .9) - quantile(axes[j], .1)) / 2;
        if (spread < .003)
            throw std::runtime_error("mono");
        prior[j] = spread < .004
                       ? 1.f
                       : float(std::clamp((j ? .057 : .035) / std::max(spread, .012), .4, 2.5));
    }
    if (m.profile == "WAC2") {
        prior[0] *= .0085f * ref.gain / .035f;
        prior[1] *= .026f * ref.gain / .057f;
    }
    if (best.inliers && !best.local) {
        vector<Point2f> pixels, reference;
        Mat safe;
        erode(valid, safe, Mat::ones(7, 7, CV_8U));
        for (auto xy : samplingGrid()) {
            double z;
            auto p = lunarPixel(m, xy, &z);
            auto a = xy * (1152 * .477) + Point2d(575.5, 575.5);
            Point px = p, at = a;
            if (z > .34 && Rect({}, safe.size()).contains(px) && safe.at<uchar>(px) &&
                ref.valid.at<uchar>(at)) {
                pixels.emplace_back(p);
                reference.emplace_back(a);
            }
        }
        if (best.crescentScore > 0 && pixels.size() < 320) {
            // Sample the arc in image space. The near-side disc grid ends
            // before a thin crescent and would throw away most of its light.
            pixels.clear();
            reference.clear();
            erode(valid, safe, Mat::ones(3, 3, CV_8U));
            int step = std::max(3, cvRound(std::sqrt(countNonZero(safe) / 1600.)));
            for (int y = step / 2; y < safe.rows; y += step)
                for (int x = step / 2; x < safe.cols; x += step) {
                    if (!safe.at<uchar>(y, x))
                        continue;
                    auto ll = lunarCoordinate(m, Point(x, y));
                    if (!ll)
                        continue;
                    double z;
                    auto p = project(*ll, {}, &z) * (1152 * .477) + Point2d(575.5, 575.5);
                    if (z > .14 && ref.valid.at<uchar>(Point(p))) {
                        pixels.emplace_back(x, y);
                        reference.emplace_back(p);
                    }
                }
        }
        if (pixels.size() >= (best.crescentScore > 0 ? 40 : 100)) {
            src.swap(pixels);
            dst.swap(reference);
            m.geodetic = true;
        }
    }
    auto originalPoints = src;
    double sigma = best.local ? m.diameter * scale / 360. : side / (m.geodetic ? 360. : 300.);
    if (sigma > 12) {
        Size prev = c.size();
        resize(c, c, Size(), 8 / sigma, 8 / sigma, INTER_AREA);
        for (auto &p : src)
            p = {(p.x + .5f) * c.cols / prev.width - .5f, (p.y + .5f) * c.rows / prev.height - .5f};
        sigma = 8;
    }
    GaussianBlur(c, c, Size(), std::max(1., sigma));
    vector<Pair> pairs;
    vector<double> baseline, rx, ry;
    if (src.size() < 12)
        throw std::runtime_error("landmarks");
    Mat measured, expected;
    remap(c, measured, Mat(src), noArray(), INTER_LINEAR);
    remap(im.useCGI ? ref.cgiColors : ref.colors, expected, Mat(dst), noArray(), INTER_LINEAR);
    for (size_t i = 0; i < src.size(); i++) {
        Point a = originalPoints[i], b = dst[i];
        if (!Rect(0, 0, clean.cols, clean.rows).contains(a) ||
            !Rect(0, 0, ref.colors.cols, ref.colors.rows).contains(b))
            continue;
        V2 u = measured.at<V2>(int(i)), v = expected.at<V2>(int(i));
        pairs.push_back({u, v, a});
        m.samples.push_back({u, v, a, dst[i]});
        baseline.push_back(norm(u - v));
        rx.push_back(v[0]);
        ry.push_back(v[1]);
    }
    if (pairs.size() < 12)
        throw std::runtime_error("landmarks");
    if (!best.inliers)
        m.matches = int(pairs.size());
    m.before = float(quantile(baseline));
    vector<double> test, scatter;
    V2 mid(float(quantile(rx)), float(quantile(ry)));
    for (int k = 0; k < 4; k++) {
        auto trial = solveFit(pairs, prior, k);
        for (size_t i = k; i < pairs.size(); i += 4) {
            test.push_back(norm(trial(pairs[i].x) - pairs[i].y));
            scatter.push_back(norm(pairs[i].y - mid));
        }
    }
    m.after = float(quantile(test));
    Fit f = solveFit(pairs, prior, -1);
    Mat s;
    SVD::compute(f.matrix, s);
    double spread = std::max(.003, quantile(scatter));
    bool weak = m.after >= .9 * spread || determinant(f.matrix) <= 0 ||
                s.at<float>(0) >= 6 || s.at<float>(1) <= .2f;
    // The previous regional model was evaluated on IR-pass images. Keep
    // it for reproducing saved work only, not as a visible-light prior.
    const double edge = std::min({m.pose(0, 2), m.pose(1, 2), clean.cols - m.pose(0, 2),
                                  clean.rows - m.pose(1, 2)});
    if (im.legacyRegional && m.profile == "WAC2" && best.inliers && !best.crescentScore && m.geodetic &&
        !im.eclipse && edge < .45 * m.diameter * scale && (weak || !best.local) &&
        fitRegional(m, clean.size(), weak))
        return;
    if (weak) {
        // Reject the unstable matrix. Align only the median of the sampled
        // region and attenuate noise, retaining the camera's local differences.
        m.center = f.center;
        m.target = mid;
        m.transform *= .65f;
        throw std::runtime_error("weak");
    }
    m.center = f.center;
    m.target = f.b;
    m.transform = f.matrix;
    prepareField(m, clean);
    if (m.profile == "WAC1") {
        // Gain-only control. No change to fitting or spatial regularization.
        m.transform *= ref.gain;
        m.target *= ref.gain;
        if (!m.field.empty())
            m.field *= ref.gain;
        m.exposure *= ref.gain;
    } else if (!m.profile.empty() && m.geodetic && !best.local)
        fitSpectral(m, clean);
}

// Landmark registration estimates surface coordinates, not the actual silhouette.
// A slight centre error at the poles must not crop a well observed, nearly full disc.
static Mat observedLimb(const Mat &body, Point2f center, float radius, const Mat &kernel) {
    vector<vector<Point>> contours;
    findContours(body, contours, RETR_EXTERNAL, CHAIN_APPROX_NONE);
    if (contours.empty())
        return {};
    const auto &c = *std::max_element(contours.begin(), contours.end(), [](auto &a, auto &b) {
        return contourArea(a) < contourArea(b);
    });
    if (c.size() < 32)
        return {};
    auto oval = fitEllipse(c);
    float a = oval.size.width * .5f, b = oval.size.height * .5f;
    if (!(a > .75f * radius && b < 1.25f * radius && norm(oval.center - center) < .2 * radius &&
          countNonZero(body) > .86 * CV_PI * a * b))
        return {};
    // Only extend as far as the observed component supports. Never paint a solid
    // fitted ellipse over a foreground silhouette, a stitching gap or another disc.
    Mat nearby, bounds = Mat::zeros(body.size(), CV_8U);
    dilate(body, nearby, kernel, Point(-1, -1), 2);
    oval.size *= 1.015f;
    ellipse(bounds, oval, Scalar(255), FILLED);
    oval.size *= .89f;
    ellipse(bounds, oval, Scalar(0), FILLED);
    return bounds & nearby;
}

// Use the bright component for registration, then follow connected signal into
// the terminator for rendering. A gibbous moon can itself fit a good ellipse.
static Mat connectedShadows(const Mat &lum, const Mat &body, const Mat &occupied, const Mat &limb,
                            float radius, float peak, float noise) {
    const int area = countNonZero(body);
    if (area >= .86 * CV_PI * radius * radius)
        return {};
    const Rect box = boundingRect(body);
    Point seed;
    minMaxLoc(lum, nullptr, nullptr, nullptr, &seed, body);
    // As in analysis.render_mask, reject halos before clipping to the pose.
    // Flood actual signal so black seams and detached lights stay separate.
    for (float fraction : {.003f, .012f, .022f}) {
        float cutoff = std::max(fraction * peak, 5 * noise);
        if (cutoff >= .035f * peak)
            break;
        Mat candidate = (lum > cutoff) & (occupied == 0);
        Rect bounds;
        int size = floodFill(candidate, seed, 128, &bounds, {}, {}, 8);
        if (size > 1.18 * area ||
            std::max(bounds.width, bounds.height) > 1.05 * std::max(box.width, box.height))
            continue;
        // Require a band of faint terrain beyond the already measured limb.
        Mat connected = candidate == 128;
        Mat added = connected & (body == 0);
        if (!limb.empty())
            added.setTo(0, limb);
        if (countNonZero(added) < .02 * area)
            break;
        return connected;
    }
    return {};
}

static Image identify(Image im, const Path &reference, Confirm confirm);

static void preparePreview(Image &im) {
    double scale = std::min(1., 1440. / std::max(im.raw.cols, im.raw.rows));
    Mat lin = decode(im.raw, im.linear);
    if (scale < 1.)
        resize(lin, im.preview, Size(), scale, scale, INTER_AREA);
    else
        im.preview = lin;
    im.fittedCapture = im.capture;
}

Image open(const Path &file, const Path &reference, bool linear, Confirm confirm, int encoding) {
    Image im;
    im.path = file;
    im.linear = linear;
    auto data = read(file, 640u << 20);
    Mat rgb = imdecode(data, IMREAD_UNCHANGED);
    if (rgb.empty() || (rgb.channels() != 3 && rgb.channels() != 1) ||
        (rgb.depth() != CV_8U && rgb.depth() != CV_16U && rgb.depth() != CV_32F) ||
        std::min(rgb.rows, rgb.cols) < 48 || rgb.total() > 100000000)
        throw std::runtime_error("format");
    cvtColor(rgb, rgb, rgb.channels() == 1 ? COLOR_GRAY2RGB : COLOR_BGR2RGB);
    if (rgb.depth() == CV_32F) {
        if (!checkRange(rgb, true, nullptr, 0., 1.0000001))
            throw std::runtime_error("format");
        rgb.convertTo(im.raw, CV_16U, 65535.);
    } else if (rgb.depth() == CV_8U)
        rgb.convertTo(im.raw, CV_16U, 257);
    else
        im.raw = rgb;
    auto &m = im.model;
    m.footer = footerRows(im.raw);
    metadata(im, data, rgb, encoding);
    data.clear();
    data.shrink_to_fit();
    preparePreview(im);
    return identify(std::move(im), reference, confirm);
}

// Some stacked RGB frames lack red and/or blue in their outer sensor rows.
// Require entire lines of missing channels and normal RGB immediately inside.
static Vec4i greenBorder(const Mat &raw) {
    Vec4i widths{};
    if (std::min(raw.cols, raw.rows) < 16)
        return widths;
    for (int edge = 0; edge < 4; ++edge) {
        for (int i = 0; i <= 4; ++i) {
            int n = edge % 2 ? raw.cols : raw.rows, missing = 0, rgb = 0;
            for (int j = 0; j < n; ++j) {
                int x = edge == 0 ? i : edge == 2 ? raw.cols - i - 1 : j;
                int y = edge == 1 ? i : edge == 3 ? raw.rows - i - 1 : j;
                auto q = raw.at<RGB16>(y, x);
                missing += q[1] && (!q[0] || !q[2]);
                rgb += q[0] && q[1] && q[2];
            }
            if (missing != n) {
                if (rgb > n / 2)
                    widths[edge] = i;
                break;
            }
        }
    }
    return widths;
}

// Borrow ratios only for the affected lines. Keep measured green and leave
// the immutable input, original view, post-only path and sky compositing alone.
static Mat repairBorder(const Mat &src, const Model &m, float scale, Size size, int left, int top) {
    auto b = m.greenBorder;
    if (b == Vec4i())
        return src;
    int x0 = std::max(0, cvCeil(b[0] * scale) - left);
    int y0 = std::max(0, cvCeil(b[1] * scale) - top);
    int x1 = std::min(src.cols, size.width - left - cvCeil(b[2] * scale));
    int y1 = std::min(src.rows, size.height - top - cvCeil(b[3] * scale));
    if (x0 >= x1 || y0 >= y1 || (!x0 && !y0 && x1 == src.cols && y1 == src.rows))
        return src;
    Mat out = src.clone();
    for (int y = 0; y < src.rows; ++y)
        for (int x = 0; x < src.cols; ++x) {
            if (y >= y0 && y < y1 && x == x0) {
                x = x1 - 1;
                continue;
            }
            V3 q = src.at<V3>(std::clamp(y, y0, y1 - 1), std::clamp(x, x0, x1 - 1));
            auto &p = out.at<V3>(y, x);
            if (q[1] > 1e-6f)
                for (int k : {0, 2})
                    p[k] = unit(p[1] * q[k] / q[1]);
        }
    return out;
}

static Image identify(Image im, const Path &reference, Confirm confirm) {
    auto &m = im.model;
    double scale =
        double(std::max(im.preview.cols, im.preview.rows)) / std::max(im.raw.cols, im.raw.rows);
    int w = im.preview.cols, h = im.preview.rows;
    int end = int(int64_t(im.raw.rows - m.footer) * h / im.raw.rows);
    im.eclipse = eclipse(im.preview.rowRange(0, end), im.fittedCapture);
    if (im.eclipse == 2 && (!confirm || !confirm(2)))
        throw Cancelled();
    im.labels = Mat::zeros(h, w, CV_8U);
    im.alpha = Mat::zeros(h, w, CV_32F);
    m.greenBorder = greenBorder(im.raw);
    // A per-channel robust dark level from the outer frame. Ignore the footer.
    vector<float> rim[3];
    for (int y = 0; y < end; y += 3)
        for (int x = 0; x < w; x += 3)
            if (x < w * .1 || x > w * .9 || y < end * .1 || y > end * .9)
                for (int k = 0; k < 3; k++)
                    rim[k].push_back(im.preview.at<V3>(y, x)[k]);
    for (int k = 0; k < 3; k++)
        m.sky[k] = float(quantile(rim[k], .18));
    // A bright, textured rim on a filled frame is terrain, not a dark level.
    // Removing that "sky" erases the mare and fragments the registration mask.
    const bool filled = quantile(rim[1], .02) > .1 * quantile(rim[1], .995) &&
                        quantile(rim[1], .75) > 1.15 * quantile(rim[1], .25) &&
                        countNonZero(luminance(im.preview.rowRange(0, end)) < .25 * m.sky[1]) <
                            .005 * w * end;
    if (filled)
        m.sky = {};
    Mat clean;
    Mat signal = repairBorder(im.preview, m, float(scale), im.preview.size(), 0, 0);
    cv::max(signal - Scalar(m.sky[0], m.sky[1], m.sky[2]), 0, clean);
    if (end < h)
        clean.rowRange(end, h).setTo(0);
    Mat lum = luminance(clean);
    m.peak =
        float(quantile(vector<float>(lum.ptr<float>(), lum.ptr<float>() + size_t(end) * w), .998));

    auto fallback = [&]() {
        if (!confirm || !confirm(-1))
            throw std::runtime_error("landmarks");
        m.peak = std::max(m.peak, 1e-5f);
        return im;
    };
    if (m.peak < 1e-5f)
        return fallback();
    Mat labels, stats, centers, seed = lum > .035 * m.peak;
    int r = std::max(1, cvRound(std::min(w, end) / 320.));
    Mat kernel = getStructuringElement(MORPH_ELLIPSE, Size(2 * r + 1, 2 * r + 1));
    morphologyEx(seed, seed, MORPH_CLOSE, kernel);
    int n = connectedComponentsWithStats(seed, labels, stats, centers);
    vector<int> ids;
    for (int i = 1; i < n; i++)
        if (stats.at<int>(i, CC_STAT_AREA) >= std::max(256, w * h / 1000) &&
            std::min(stats.at<int>(i, CC_STAT_WIDTH), stats.at<int>(i, CC_STAT_HEIGHT)) >= 24)
            ids.push_back(i);
    std::stable_sort(ids.begin(), ids.end(), [&](int a, int b) {
        return stats.at<int>(a, CC_STAT_AREA) > stats.at<int>(b, CC_STAT_AREA);
    });
    if (ids.empty())
        return fallback();
    const auto baseline = m;
    const auto &atlas = atlasFor(reference);
    Mat smooth;
    GaussianBlur(lum, smooth, Size(), std::max(.8, r * .65));
    Mat detail;
    absdiff(smooth, lum, detail);
    blur(detail, detail, Size(11, 11));
    const float noise = filled ? 0 : std::max(0.f, float(m.sky[1] - quantile(rim[1], .05)));
    Mat occupied = Mat::zeros(h, w, CV_8U);
    Mat measured = Mat::zeros(h, w, CV_8U);
    for (size_t index = 0; index < std::min<size_t>(ids.size(), 9); index++) {
        int id = ids[index];
        m = baseline;
        Mat body = (labels == id) & (occupied == 0);
        Mat valid;
        erode(body, valid, kernel, Point(-1, -1), 2);
        valid &= lum > .075 * m.peak;
        int coloured = 0;
        for (int y = 0; y < end; y++)
            for (int x = 0; x < w; x++)
                if (valid.at<uchar>(y, x)) {
                    auto p = clean.at<V3>(y, x), q = im.preview.at<V3>(y, x);
                    if (std::min({p[0], p[1], p[2]}) < (im.eclipse ? .001 : .025) * m.peak ||
                        std::max({p[0], p[1], p[2]}) >= .997)
                        valid.at<uchar>(y, x) = 0;
                    else if (std::max(std::abs(q[0] - q[1]), std::abs(q[2] - q[1])) > .0001f)
                        coloured++;
                }
        int area = countNonZero(valid);
        if (area < 128)
            continue;
        m.monochrome = coloured * 100 < area;
        if (!m.monochrome)
            registration(im, valid, m);
        try {
            calibrate(im, valid, clean, float(scale), atlas, body);
        } catch (const std::runtime_error &error) {
            if (std::string(error.what()) == "time" || std::string(error.what()) == "atlas")
                throw;
            if (!m.matches)
                continue;
            m.fallback = true;
            m.partial = true;
        }
        measure(im, valid);
        Point2f center(m.pose(0, 2), m.pose(1, 2));
        float radius = m.diameter * scale * .5f;
        if (!std::isfinite(radius) || radius < 10 || radius > 30 * std::max(w, h))
            continue;
        m.partial |= std::min({center.x, center.y, w - center.x, end - center.y}) < radius * .9;
        Mat region = Mat::zeros(h, w, CV_8U);
        Matx22d inv = Matx22d(m.pose(0, 0), m.pose(0, 1), m.pose(1, 0), m.pose(1, 1)).inv();
        const bool dim = m.monochrome || im.eclipse || area < .52 * CV_PI * radius * radius;
        float threshold = im.eclipse ? .004f * m.peak
                          : dim      ? std::clamp(5 * noise, .0075f * m.peak, .035f * m.peak)
                                     : .035f * m.peak;
        bool luminous = countNonZero(lum.row(0) > .035 * m.peak) +
                            countNonZero(lum.row(end - 1) > .035 * m.peak) +
                            countNonZero(lum.col(0) > .035 * m.peak) +
                            countNonZero(lum.col(w - 1) > .035 * m.peak) >
                        .12 * (end + w);
        Mat observed, shadows;
        if (!luminous && !m.partial && !im.eclipse) {
            observed = observedLimb(body, center, radius, kernel);
            if (!dim)
                shadows = connectedShadows(lum, body, occupied, observed, radius, m.peak, noise);
        }
        const float floor = std::max(.006f * m.peak, 5 * noise);
        for (int y = 0; y < end; y++)
            for (int x = 0; x < w; x++) {
                if (occupied.at<uchar>(y, x))
                    continue;
                float value = lum.at<float>(y, x);
                if (!observed.empty() && observed.at<uchar>(y, x) && value > floor) {
                    region.at<uchar>(y, x) = 255;
                    continue;
                }
                auto v = inv * Vec2d(x - center.x, y - center.y);
                if (v.dot(v) > 1.04 && !body.at<uchar>(y, x))
                    continue;
                if (v.dot(v) > 1.18 && !m.partial)
                    continue;
                // A smooth, dim mare on a registered crop is still surface.
                // Only exempt connected signal inside the fitted disc. The
                // brightness floor below still protects black gaps and sky.
                const bool terrain = m.partial && m.registration.inliers && body.at<uchar>(y, x) &&
                                     v.dot(v) < .99 * .99;
                if (luminous && !filled && !terrain && value < .18 * m.peak &&
                    detail.at<float>(y, x) < .002 * m.peak)
                    continue;
                if ((!shadows.empty() && shadows.at<uchar>(y, x)) ||
                    (value > .004f * m.peak && (dim ? smooth.at<float>(y, x) : value) > threshold))
                    region.at<uchar>(y, x) = 255;
            }
        if (countNonZero(region) < 128)
            continue;
        if (!observed.empty()) {
            // Bridge only tiny, non-black crater shadows surrounded by surface.
            // Keep wide gaps and genuinely dark foreground objects transparent.
            Mat gaps, sizes, centroids;
            int count = connectedComponentsWithStats(region == 0, gaps, sizes, centroids);
            float shadow = std::max(.0025f * m.peak, 5 * noise);
            for (int i = 1; i < count; ++i) {
                const int *s = sizes.ptr<int>(i);
                if (s[CC_STAT_AREA] > std::max(4, r * r) || !s[0] || !s[1] || s[0] + s[2] >= w ||
                    s[1] + s[3] >= end)
                    continue;
                Rect roi(s[0], s[1], s[2], s[3]);
                Mat hole = gaps(roi) == i;
                if (!countNonZero(hole & ((observed(roi) == 0) | (occupied(roi) != 0) |
                                          (lum(roi) <= shadow))))
                    region(roi).setTo(255, hole);
            }
            measured |= region & observed;
        }
        if (!im.eclipse) {
            m.response = fitColorResponse(m, clean.size());
            // A whole crescent can register through local features. Classify
            // by measured lit area and disc bounds, independently of solver.
            if (m.response.colored() && !m.response.validated && m.geodetic &&
                m.matches >= 10 && area < .40 * CV_PI * radius * radius &&
                std::min({center.x, center.y, w - center.x, end - center.y}) >= .95f * radius) {
                fitCrescentColor(m, clean, atlas.colors, atlas.valid);
                if (m.response.crescent) {
                    // Increase sampling of the outer arc for the residual.
                    // Local registration already includes some of this terrain.
                    Mat color, safe, light;
                    GaussianBlur(aligned(clean, m, float(scale)), color, Size(), std::max(1., std::max(w, h) / 360.));
                    erode(valid, safe, Mat::ones(9, 9, CV_8U));
                    resize(m.response.crescent->light, light, clean.size());
                    int step = std::max(4, cvRound(radius / 55));
                    for (int y = step / 2; y < h; y += step)
                        for (int x = step / 2; x < w; x += step) {
                            Point p(x, y);
                            if (!safe.at<uchar>(p))
                                continue;
                            auto ll = lunarCoordinate(m, p);
                            if (!ll)
                                continue;
                            double z;
                            auto xy = project(*ll, {}, &z);
                            auto at = xy * (1152 * .477) + Point2d(575.5, 575.5);
                            if (z < .16 || xy.dot(xy) < .92 * .92 || !atlas.valid.at<uchar>(Point(at)))
                                continue;
                            auto v = color.at<V3>(p);
                            if (std::min({v[0], v[1], v[2]}) < .025f * m.peak)
                                continue;
                            V2 ratios(std::log(v[0] / v[1]), std::log(v[2] / v[1]));
                            float level = std::log(std::clamp(light.at<float>(p) / m.peak, .09f, .9f) / .3f);
                            m.rimSamples.push_back({ratios, atlas.colors.at<V2>(Point(at)), p, at, level});
                        }
                    fitCrescentResidual(m, clean.size());
                }
                // Apply high display gain at the spatial scale of the fit.
                // The manual smoothing setting remains independent.
                if (m.response.crescent)
                    m.response.crescent->sigma = std::min(30.f, std::max(im.raw.cols, im.raw.rows) / 360.f);
            }
            if (!m.monochrome && !m.response.colored() && radius > .8f * std::max(w, end)) {
                auto &optics = m.aberration;
                float sigma = std::clamp(float(2.5 * m.smoothing * scale), 1.f, 3.f);
                optics.radius = std::min(10.f, float(1.25 * sigma / scale));
                Mat planes[3], sample;
                GaussianBlur(aligned(clean, m, float(scale)), sample, Size(), sigma);
                split(sample, planes);
                for (int j = 0; j < 2; ++j)
                    optics.bands[j] = fitBandResponse(planes[1], planes[2 * j], valid,
                                                      optics.radius * float(scale));
            }
        }
        im.models.push_back(m);
        im.centers.push_back(
            {std::clamp(center.x, 0.f, float(w - 1)), std::clamp(center.y, 0.f, float(end - 1))});
        im.labels.setTo(int(im.models.size()), region);
        dilate(im.labels, occupied, kernel);
    }
    if (im.models.empty()) {
        m = baseline;
        return fallback();
    }
    // Integrate coverage across the measured limb instead of quantizing the
    // feather to a handful of distances on the pixel grid. Never extend a label.
    Mat coverage, visible = im.labels != 0;
    visible.convertTo(coverage, CV_32F, 1. / 255);
    coverage.forEach<float>([&](float &v, const int *p) {
        if (measured.at<uchar>(p))
            v = unit((lum.at<float>(p) / m.peak - .01f) / .055f);
    });
    GaussianBlur(coverage, coverage, Size(), 1.45);
    distanceTransform(im.labels, im.alpha, DIST_L2, 5);
    im.alpha.forEach<float>([&](float &v, const int *p) {
        if (!v)
            return;
        float t = unit((coverage.at<float>(p) - .42f) / .54f);
        // Retain thin structures, deep shadows and the report's label/alpha invariant.
        float keep = measured.at<uchar>(p) ? unit((v - 2.5f) / 1.5f) : unit((v - .85f) / 2.4f);
        t = std::max(t, keep);
        v = std::max(1.f / 255, t * t * (3 - 2 * t));
    });
    for (size_t i = 0; i < im.models.size(); ++i) {
        auto &r = im.models[i].response;
        if (r.colored()) {
            Mat mask = (im.labels == int(i + 1)) & (im.alpha >= .99999f);
            mask.convertTo(mask, CV_16U, 257);
            MoonHistogram h(clean, mask);
            if (h.count >= 512)
                r.median = h.percentile(50);
        }
    }
    m = im.models.front();
    return im;
}
// Rebuild from the immutable preview, leaving undo snapshots and reported masks alone.
static bool refit(std::shared_ptr<Image> &image, const Capture &capture, bool useCGI,
                  bool legacyRegional = false) {
    const auto &prev = image->fittedCapture;
    if ((image->useCGI == useCGI && image->legacyRegional == legacyRegional && capture.when == prev.when &&
         (capture.when.empty() || (capture.lat == prev.lat && capture.lon == prev.lon &&
                                   capture.elevation == prev.elevation))) ||
        image->models.empty())
        return false;
    if (!capture.when.empty())
        ephemeris(capture);
    Image next = *image;
    next.fittedCapture = capture;
    next.useCGI = useCGI;
    next.legacyRegional = legacyRegional;
    next.model = Model{};
    next.model.footer = image->model.footer;
    next.models.clear();
    next.centers.clear();
    next.alpha.release();
    next.labels.release();
    auto found = identify(std::move(next), dataFile("lroc.dat"), [](int k) { return k == 2; });
    if (found.models.size() != image->models.size())
        throw std::runtime_error("landmarks");
    image = std::make_shared<Image>(std::move(found));
    return true;
}

void updateGeometry(Album &a) {
    for (auto &f : a.frames) {
        if ((f.post && f.image->useCGI == a.useCGI) || !f.manual.empty())
            continue;
        bool automatic = f.labels.data == f.image->labels.data;
        if (!refit(f.image, f.capture, a.useCGI, f.legacyRegional))
            continue;
        f.refreshPalette();
        f.savedPose.reset();
        if (automatic) {
            f.alpha = f.image->alpha;
            f.labels = f.image->labels;
            f.centers = f.image->centers;
        }
    }
    if (a.reference)
        refit(a.reference, a.referenceCapture, a.useCGI);
}

Mat Image::originalView() const {
    Mat view(preview.size(), CV_8UC4);
    for (int y = 0; y < view.rows; y++)
        for (int x = 0; x < view.cols; x++) {
            V3 p = preview.at<V3>(y, x);
            auto &d = view.at<Vec4b>(y, x);
            for (int i = 0; i < 3; i++)
                d[2 - i] = uchar((curves.encoded[cvRound(unit(p[i]) * 65535)] + 128) / 257);
            d[3] = 255;
        }
    return view;
}

void Frame::select(int n) {
    if (n < 0 || n > count())
        throw std::runtime_error("disc");
    if (!visited[n]) {
        looks[n] = looks[0];
        suspended[n] = suspended[0];
    }
    active = n;
    visited[n] = true;
    if (n)
        only = true;
}
void Frame::mode(bool postOnly) {
    if (post == postOnly)
        return;
    if (!postOnly && count() == 0)
        throw std::runtime_error("landmarks");
    post = postOnly;
    refreshPalette();
    for (size_t i = 0; i < looks.size(); i++) {
        auto &c = looks[i];
        ModeSettings old{c.saturation, c.stretch, c.defringe};
        auto next = suspended[i].value_or(ModeSettings{post ? 1.f : 6.f, !post, !post});
        c.saturation = next.saturation;
        c.stretch = next.stretch;
        c.defringe = next.defringe;
        suspended[i] = old;
    }
}
static Frame frameOf(const Image &im, const Controls &cfg) {
    Frame f;
    f.image = std::shared_ptr<Image>(const_cast<Image *>(&im), [](Image *) {});
    f.capture = im.capture;
    f.centers = im.centers;
    f.labels = im.labels;
    f.alpha = im.alpha;
    f.looks[0] = cfg;
    f.visited[0] = true;
    f.post = im.model.monochrome;
    f.method = im.model.partial ? "partial" : "lroc";
    return f;
}
static Frame initialFrame(std::shared_ptr<Image> image) {
    Controls cfg;
    cfg.resetAppearance();
    cfg.automatic = true;
    cfg.spatial = true;
    cfg.defringe = true;
    Frame f = frameOf(*image, cfg);
    f.post = false;
    f.image = std::move(image);
    f.resetPalette();
    return f;
}
// Temporary palette proof. The composite already has its final luminance and
// colour balance. Use the look renderer only, without opening another photo,
// inferring a transfer curve, or requiring a successful landmark fit.
Frame bandPaletteFrame(Mat bgr, int palette) {
    auto im = std::make_shared<Image>();
    cvtColor(bgr, im->raw, COLOR_BGR2RGB);
    bgr.release();
    im->encoding = "srgb";
    preparePreview(*im);
    im->alpha = luminance(im->preview);
    double peak;
    minMaxLoc(im->alpha, nullptr, &peak);
    im->alpha.forEach<float>([&](float &v, const int *) {
        v = unit(float(v / std::max(1.e-6, .04 * peak)));
    });
    // Keep a soft foreground mask for the black-sky negative preset, even
    // if the bands did not have enough landmarks for WAC2 registration.
    im->labels = (im->alpha > 0) / 255;
    auto moments = cv::moments(im->alpha);
    if (moments.m00 > 0)
        im->centers.emplace_back(moments.m10 / moments.m00, moments.m01 / moments.m00);
    Frame f = initialFrame(std::move(im));
    f.mode(true);
    f.only = false;
    f.edit().choosePalette(palette);
    return f;
}
// Desktop only. The palette proof and editor share immutable pixels and
// preview, but the editor also needs a source for masks, orientation, report
// verification and original-pixel export. Measure on the neutral master once,
// before showing the gallery, without applying a second calibration.
void prepareBandWorkspace(Frame &frame, const BandFiles &sources) {
    Image im;
    im.bandSources = sources;
    im.raw = im.original = frame.image->raw;
    im.preview = frame.image->preview;
    im.tiff = true;
    im.encoding = "srgb";
    im.icc.assign(std::begin(srgbProfile), std::end(srgbProfile));
    im.fingerprint = fingerprint(im, im.raw);
    auto measured = identify(std::move(im), dataFile("lroc.dat"), [](int) { return true; });
    auto editor = initialFrame(std::make_shared<Image>(std::move(measured)));
    editor.encoding = 2;
    editor.mode(true);
    editor.only = false;
    editor.edit() = frame.edit();
    frame = std::move(editor);
}
// Feed the same sRGB pixels as the direct TIFF into the desktop WAC2 path.
// No temporary file and no date or encoding inference from a generated name.
std::optional<Frame> compositeFrame(const Mat &bgr) {
    CV_Assert(bgr.type() == CV_16UC3);
    Image im;
    cvtColor(bgr, im.raw, COLOR_BGR2RGB);
    im.encoding = "srgb";
    preparePreview(im);
    auto found = identify(std::move(im), dataFile("lroc.dat"), [](int) { return true; });
    const auto &m = found.model;
    if (found.models.size() != 1 || found.eclipse || m.profile != "WAC2" ||
        !m.geodetic || m.monochrome || m.response.crescent)
        return std::nullopt;
    // Weak IR/L/UV ratios can pass the ordinary WAC2 fit without triggering
    // the pre-coloured image detector. Require both its neutral-field test
    // and improvement over the raw ratios. Never accept the weak-fit matrix.
    if (m.response.colored() ? !m.response.validated
                             : m.fallback || m.samples.size() < 100 || !(m.after < .9f * m.before))
        return std::nullopt;
    return initialFrame(std::make_shared<Image>(std::move(found)));
}
Frame loadFrame(const Path &file, const Path &data, Confirm ask, int encoding, bool post) {
    bool fallback = false;
    auto check = [&](int n) {
        if (n == -1) {
            fallback = post || (ask && ask(n));
            return fallback;
        }
        return ask && ask(n);
    };
    auto image = std::make_shared<Image>(open(file, data / L"lroc.dat", false, check, encoding));
    Frame f = initialFrame(image);
    f.encoding = encoding;
    if (fallback) {
        f.only = false;
        f.method = "post";
    }
    f.mode(post || fallback || (image->model.monochrome && (!ask || ask(1))));
    if (f.count() > 1 && ask && ask(f.count() + 10))
        f.select(1);
    return f;
}
Mat opacity(const Frame &f, bool full, int target) {
    auto &im = *f.image;
    Mat alpha = f.alpha.clone();
    if (target)
        alpha.setTo(0, f.labels != target);
    else if (f.active)
        for (int i = 1; i <= f.count(); i++)
            if (!f.visited[i])
                alpha.setTo(0, f.labels == i);
    if (full)
        resize(alpha, alpha, im.raw.size(), 0, 0, INTER_LINEAR);
    int end = int(int64_t(im.raw.rows - im.model.footer) * alpha.rows / im.raw.rows);
    if (end < alpha.rows)
        alpha.rowRange(end, alpha.rows).setTo(0);
    Mat out;
    alpha.convertTo(out, CV_16U, 65535.);
    return out;
}
static const Matx22f paletteMatrix[] = {{1, 0, 0, 1},
                                        {.53f, .05f, .05f, .55f},
                                        {1.22f, -.13f, .06f, .94f},
                                        {.93f, .07f, -.16f, 1.18f},
                                        {1.12f, -.14f, -.09f, 1.08f},
                                        {.92f, -.38f, .55f, .81f},
                                        {.87f, .66f, -.48f, 1.04f},
                                        {.75f, -.05f, -.75f, .81f},
                                        // Classic shifts yellow-green towards copper and violet
                                        // towards blue after calibration. Neutral grey stays fixed.
                                        {1.18f, -.25f, .26f, 1.06f}};
static_assert(std::size(paletteMatrix) == std::size(palettes));
// Recover fine contrast attenuated by the stretch separately from the broad
// brightness of a highlight. Normalization excludes sky and occulted areas.
static Mat brightNeighborhood(const Mat &lum, const Mat &alpha, float gain, double sigma) {
    Mat sums(lum.size(), CV_32FC3);
    sums.forEach<V3>([&](V3 &p, const int *i) {
        const float y = lum.at<float>(i), v = display(gain * y / (1 + (gain - 1) * y));
        float w = unit((v - .51f) / .12f) * (alpha.at<ushort>(i) / 65535.f);
        p = {v * w, (display(y) - v) * w, w};
    });
    GaussianBlur(sums, sums, Size(), sigma);
    return sums;
}

static float brightLevel(float y, float level, const V3 &sum, float strength) {
    if (level <= .38f || sum[2] < .05f)
        return level;
    float v = display(level), local = sum[0] / sum[2];
    // Residual of the original vs stretched lightness at this spatial scale.
    // Constant patches have no detail term. Limit excursions at abrupt edges.
    float detail = std::clamp(display(y) - v - sum[1] / sum[2], -.025f, .025f);
    float base = .75f * local + .25f * v;
    float x = base - .69f;
    float lift = x < -.04f ? 0.f : x > .04f ? x : (x + .04f) * (x + .04f) / .16f;
    float excess = v - display(.38f);
    float w = unit(excess / .08f);
    // Taper the contrast boost across strong boundaries. Keep bright ridges and
    // shadowed rims from ringing, and never cross the untouched midtones.
    float d = v - local;
    float contrast = .39f * d / (1 + d * d / (.06f * .06f));
    float delta = 1.05f * detail + contrast - .56f * lift;
    // Leave headroom even for isolated glints against a much darker local mean.
    delta = std::clamp(w * w * (3 - 2 * w) * delta, -.52f * excess, .30f * std::max(0.f, 1 - v));
    return linearize(unit(v + strength * delta));
}

static V3 recolor(V2 c, float light, float guard = 0) {
    V3 rgb(std::exp(std::clamp(c[0], -8.f, 8.f)), 1, std::exp(std::clamp(c[1], -8.f, 8.f)));
    rgb *= light / rgb.dot(Y);
    float excursion = std::max({rgb[0], rgb[1], rgb[2]}) - light;
    float scale = highlightScale(light, excursion);
    if (guard && light > .38f && excursion > 0) {
        // Bring only near-white channel excursions towards neutral at fixed Y.
        float room = std::max(.865f - light, .42f * (1 - light));
        float w = unit((light - .38f) / .1f);
        scale += guard * w * w * (3 - 2 * w) * (highlightScale(1 - room, excursion) - scale);
    }
    return V3::all(light) + (rgb - V3::all(light)) * scale;
}
V3 classicColor(V2 chroma, float light, float gain) {
    return recolor((paletteMatrix[classicPalette] * chroma) * gain, light);
}
static V2 ratios(V3 q) {
    float g = std::max(q[1], 1e-7f);
    return {std::log(std::max(q[0], 1e-7f) / g), std::log(std::max(q[2], 1e-7f) / g)};
}
// Use the same 8-bit displayed values for the local comparison page and the
// desktop working preview. Only fully covered lunar pixels enter the histogram.
MoonHistogram::MoonHistogram(const Mat &preview, const Mat &mask) {
    CV_Assert(mask.size() == preview.size() && mask.type() == CV_16U &&
              (preview.type() == CV_8UC4 || preview.type() == CV_32FC3));
    static const auto decode = [] {
        std::array<float, 256> lut;
        for (int i = 0; i < 256; ++i)
            lut[i] = linearize(i / 255.f);
        return lut;
    }();
    // Avoid a power function per pixel when binning into display levels.
    static const auto boundaries = [] {
        std::array<float, 255> lut;
        for (int i = 0; i < 255; ++i)
            lut[i] = linearize((i + .5f) / 255.f);
        return lut;
    }();
    for (int y = 0; y < preview.rows; ++y) {
        auto alpha = mask.ptr<ushort>(y);
        auto rgb = preview.type() == CV_32FC3 ? preview.ptr<V3>(y) : nullptr;
        auto bgra = rgb ? nullptr : preview.ptr<Vec4b>(y);
        for (int x = 0; x < preview.cols; ++x) {
            if (alpha[x] != 65535)
                continue;
            V3 color;
            for (int j = 0; j < 3; ++j) {
                int v = rgb ? (curves.encoded[cvRound(unit(rgb[x][j]) * 65535)] + 128) / 257
                            : bgra[x][2 - j];
                color[j] = decode[v];
            }
            auto bin = std::upper_bound(boundaries.begin(), boundaries.end(), color.dot(Y));
            ++bins[bin - boundaries.begin()];
            ++count;
        }
    }
}
int MoonHistogram::percentile(int pct) const {
    int sum = 0;
    for (int i = 0; i < 256; ++i) {
        sum += bins[i];
        if (100LL * sum >= static_cast<long long>(pct) * count)
            return i;
    }
    return 255;
}

static float transition(float x) {
    x = unit(x);
    return x * x * (3 - 2 * x);
}

// A broad midtone shift with a fixed black toe, full midtone contrast and
// a gradual return towards white. Hold a little more separation above 150.
static float toneWeight(float x) {
    return transition((x - 28) / 93) * (1 - .30f * transition((x - 150) / 60)) *
           (1 - transition((x - 210) / 45));
}

float balanceMidtones(Curve &master, const MoonHistogram &h, int target) {
    if (h.count < 512 || !target)
        return 0;
    // Limits on the median and upper half, not a histogram equalization.
    // The limits are aesthetic controls, not a radiometric reference.
    auto excess = [&](int pct, int offset) {
        float x = h.percentile(pct);
        return (x - target - offset) / std::max(.7f, toneWeight(x));
    };
    // Do not push an already dark lunar mare far below the selected target
    // just because a few highlands occupy the upper quarter.
    float cap = std::clamp(h.percentile(50) - target + 3.f, 0.f, 42.f);
    float amount = std::clamp(std::max({excess(50, 0), excess(75, 21), excess(90, 36)}), 0.f, cap);
    if (amount > 0) {
        Curve combined;
        for (float x : {0.f, 27.f, 28.f, 48.f, 72.f, 96.f, 112.f, 124.f,
                        140.f, 152.f, 168.f, 184.f, 200.f, 212.f, 234.f, 255.f}) {
            float v = interpolate(master, x);
            combined.push_back({x, std::clamp(v - amount * toneWeight(v), 0.f, 255.f)});
        }
        master = std::move(combined);
    }
    return amount;
}

float ColorResponse::stretchGain(float peak, const Controls &cfg) const {
    if (!cfg.stretch)
        return 1;
    if (!colored() || !median)
        return toneGain(peak);
    // Invert T_g(Y) at the measured median. Allow mild compression for a
    // bright processed image, and never lift it more than a fresh exposure.
    float y = linearize(median / 255.f);
    float target = linearize((cfg.balanceActive() ? cfg.moonTarget : balancedTarget) / 255.f);
    return std::clamp(target * (1 - y) / (y * (1 - target)), .72f,
                      std::min(1.8f, toneGain(peak)));
}

V2 ColorResponse::enhance(V2 x) const {
    // A monotone radial shoulder keeps the hue of stronger local colours.
    // Bound their excursion before applying the user's palette and gain.
    constexpr float slope = maxGain, limit = .10f;
    float gain = slope / std::sqrt(1.f + x.dot(x) * (slope * slope / (limit * limit)));
    return x * (1 + (localGain - 1) / (slope - 1) * (gain - 1));
}

static Mat processStrip(const Mat &input, const Mat &alpha, const Model &m, const Controls &cfg,
                        bool post, float scale, Size size, int top, double rimSigma, int left = 0) {
    float sigma = m.chromaSigma(cfg, post) * scale;
    const auto response = m.responseFor(cfg, post);
    float gain = post ? 1 : response.stretchGain(m.peak, cfg);
    Mat clean, blurred, luma, support, inner, field, edge, levels, joint;
    const bool spectral =
        !post && cfg.anchor && cfg.spatial && cfg.gradient != 2 && m.spectral.has_value();
    if (!post) {
        Mat signal = repairBorder(input, m, scale, size, left, top);
        if (cfg.sky)
            cv::max(signal - Scalar(m.sky[0], m.sky[1], m.sky[2]), 0, clean);
        else
            clean = signal;
        if (cfg.align)
            clean = aligned(clean, m, scale);
        luma = luminance(clean);
        if (sigma > .1f)
            GaussianBlur(clean, blurred, Size(), sigma);
        else
            blurred = clean;
        if (m.aberration.enabled(cfg, post)) {
            // The aligned luminance above remains untouched, including at
            // sigma zero where clean and blurred initially share storage.
            Mat planes[3], corrected;
            split(blurred, planes);
            for (int j = 0; j < 2; ++j)
                correctBand(planes[1], planes[2 * j], m.aberration.bands[j],
                            m.aberration.radius * scale);
            merge(planes, 3, corrected);
            blurred = corrected;
        }
        GaussianBlur(luma, support, Size(), std::max(.65f, 2.5f * scale));
        if (!m.jointField.empty())
            warpAffine(m.jointField, joint,
                       Matx23d(size.width / 96., 0, -left, 0, size.height / 96., -top),
                       input.size(), INTER_LINEAR, BORDER_REPLICATE);
        if (response.crescent) {
            const auto &map = response.crescent->light;
            double sx = double(size.width) / map.cols, sy = double(size.height) / map.rows;
            warpAffine(map, levels, Matx23d(sx, 0, .5 * (sx - 1) - left, 0, sy, .5 * (sy - 1) - top),
                       input.size(), INTER_LINEAR, BORDER_REPLICATE);
            const auto &bias = response.crescent->residual;
            if (!bias.empty()) {
                sx = double(size.width) / bias.cols;
                sy = double(size.height) / bias.rows;
                warpAffine(bias, field, Matx23d(sx, 0, .5 * (sx - 1) - left, 0, sy, .5 * (sy - 1) - top),
                           input.size(), INTER_LINEAR, BORDER_REPLICATE);
            }
        } else if (spectral)
            GaussianBlur(luma, levels, Size(),
                         std::max(1., std::max(size.width, size.height) / 360.));
        else if (cfg.spatial && cfg.anchor && !response.colored() && !m.field.empty()) {
            if (cfg.gradient != 2 && m.exposureGain > 0)
                GaussianBlur(luma, levels, Size(),
                             std::max(1., std::max(size.width, size.height) / 360.));
            warpAffine(response.field.empty() ? m.field : response.field, field,
                       Matx23d(size.width / 48., 0, -left, 0, size.height / 48., -top),
                       input.size(), INTER_LINEAR, BORDER_REPLICATE);
        }
    }
    auto calibratedChroma = [&](int y, int x) {
        V2 chroma = ratios(blurred.at<V3>(y, x));
        V2 corrected = response.active()  ? response.correct(chroma)
                       : cfg.anchor       ? m.transform * (chroma - m.center) + m.target
                                          : chroma - m.center;
        if (!field.empty() && !response.crescent)
            corrected += field.at<V2>(y, x);
        if (!levels.empty()) {
            float logY = std::log(std::clamp(levels.at<float>(y, x) / m.peak, .09f, .9f) / .3f);
            V3 b(1, 2.f * (x + left) / size.width - 1, 2.f * (y + top) / size.height - 1);
            if (response.crescent) {
                auto &phase = *response.crescent;
                corrected = phase.displayColor(corrected + phase.offset(b[1], b[2], logY));
                if (!field.empty())
                    corrected = phase.applyResidual(corrected, field.at<V3>(y, x));
            } else if (spectral) {
                const auto z = spectralBasis(chroma - m.center, b[1], b[2], logY);
                corrected = m.spectral->t() * z;
            } else
                corrected += (m.exposure.t() * b) * (logY * (cfg.gradient ? 1.f : m.exposureGain));
        }
        if (!joint.empty())
            corrected += joint.at<V2>(y, x);
        if (response.localGain > 1)
            corrected = response.enhance(corrected);
        return chroma + cfg.strength * (corrected - chroma);
    };
    Mat correctedMap;
    if (!post && cfg.defringe) {
        float band = std::clamp(m.diameter * scale * .004f, 2.f, 22.f);
        distanceTransform(alpha > 33000, edge, DIST_L2, 5);
        edge /= band;
        // Interpolate calibrated log ratios, normalized by confidence. The third
        // channel is the weight, so sky and empty mask pixels cannot dilute colour.
        Mat weighted = Mat::zeros(input.size(), CV_32FC3);
        correctedMap.create(input.size(), CV_32FC2);
        correctedMap.forEach<V2>([&](V2 &c, const int *p) {
            if (!alpha.at<ushort>(p))
                return;
            c = calibratedChroma(p[0], p[1]);
            float weight =
                unit((edge.at<float>(p) - 1.35f) * 2) * unit(luma.at<float>(p) / (.1f * m.peak));
            weighted.at<V3>(p) = {c[0] * weight, c[1] * weight, weight};
        });
        GaussianBlur(weighted, inner, Size(), std::max(1.f, band * .75f));
    }
    // A sky-contaminated sample would become an intense white point if
    // inverted directly. Estimate surface light from nearby opaque pixels.
    Mat surface;
    if (!post && cfg.invert >= 2) {
        surface.create(input.size(), CV_32FC2);
        surface.forEach<V2>([&](V2 &q, const int *p) {
            float w = unit((alpha.at<ushort>(p) / 65535.f - .9f) * 10.f);
            q = {luma.at<float>(p) * w, w};
        });
        GaussianBlur(surface, surface, Size(), rimSigma);
    }
    Mat neighborhood;
    if (!post && cfg.invert < 2 && cfg.highlightRelief > 0)
        neighborhood = brightNeighborhood(luma, alpha, gain,
                                          std::clamp(m.diameter * scale / 170.f, 1.5f, 12.f));
    Mat base(input.size(), CV_32FC3);
    const char *route = orders[cfg.order];
    base.forEach<V3>([&](V3 &p, const int *index) {
        int y = index[0], x = index[1];
        p = input.at<V3>(y, x);
        bool outside = !alpha.at<ushort>(y, x);
        if (outside && !post) {
            if (cfg.invert == 3) {
                p = V3();
                return;
            }
        } else if (post) {
            if (cfg.palette || cfg.invert == 1)
                p = recolor((paletteMatrix[cfg.palette] * ratios(p)) *
                                (cfg.saturation * (cfg.invert == 1 ? -1 : 1)),
                            p.dot(Y));
            else if (cfg.saturation != 1) {
                float l = p.dot(Y);
                V3 d = (p - V3::all(l)) * cfg.saturation;
                float k = std::min({highlightScale(l, std::max({d[0], d[1], d[2]})),
                                    l / std::max({-d[0], -d[1], -d[2], 1e-8f})});
                p = V3::all(l) + k * d;
            }
        } else {
            V2 chroma = edge.empty() ? calibratedChroma(y, x) : correctedMap.at<V2>(y, x);
            if (!edge.empty() && edge.at<float>(y, x) < 2.55f) {
                auto q = inner.at<V3>(y, x);
                // Small differences in the measured diameter can move one
                // pixel across the old binary threshold. Fade in the estimate
                // as support becomes reliable, keeping old reports exact.
                float confidence = cfg.smoothEdges ? transition((q[2] - .5e-4f) / 1.e-4f)
                                                   : float(q[2] > 1.e-4f);
                if (confidence > 0) {
                    V2 delta = V2(q[0], q[1]) * (1.f / q[2]) - chroma;
                    float t = unit((2.55f - edge.at<float>(y, x)) / 1.6f);
                    t = t * t * (3 - 2 * t);
                    // Suppress anomalous channel ratios relative to the local surface,
                    // without pushing the rim toward a global grey before inversion.
                    float fringe = unit((std::sqrt(delta.dot(delta)) - .008f) / .035f);
                    float mix = cfg.limb == 1 ? fringe : cfg.limb == 2 ? 1.f : .9f + .1f * fringe;
                    chroma += delta * (t * mix * confidence);
                }
            }
            float l = luma.at<float>(y, x);
            if (!surface.empty() && alpha.at<ushort>(index) < 65535) {
                V2 q = surface.at<V2>(index);
                if (q[1] > 1e-5f)
                    l += (q[0] / q[1] - l) * unit(3 * (1 - alpha.at<ushort>(index) / 65535.f));
            }
            float level = gain * l / (1 + (gain - 1) * l);
            // Smooth the last 1/1024 of mask coverage to avoid a full
            // highlight correction switching on a one-count rounding change.
            int missing = 65535 - alpha.at<ushort>(index);
            float interior = cfg.smoothEdges ? transition(1 - missing / 64.f) : float(!missing);
            if (interior > 0 && !neighborhood.empty())
                level = brightLevel(l, level, neighborhood.at<V3>(index), cfg.highlightRelief * interior);
            float fade = cfg.protect ? unit((support.at<float>(y, x) / m.peak - .025f) / .055f) *
                                           unit(l / (.025f * m.peak))
                                     : 1;
            // A clipped channel no longer measures the colour ratio. Ease out
            // its influence before saturation without a slope break at the cap.
            float head = unit((1 - std::max({p[0], p[1], p[2]})) / .16f);
            fade *= head * head * (3 - 2 * head);
            V2 c = (paletteMatrix[cfg.palette] * chroma) *
                   (cfg.saturation * fade * (cfg.invert == 1 ? -1 : 1));
            for (float &v : c.val)
                v = std::clamp(v, -5.f, 5.f);
            p = recolor(c, level, cfg.highlightGuard && cfg.invert < 2 ? interior : 0.f);
        }
        if (cfg.order) {
            auto q = p;
            for (int i = 0; i < 3; i++)
                p[i] = q[route[i] == 'R' ? 0 : route[i] == 'G' ? 1 : 2];
        }
        if (cfg.invert >= 2)
            for (float &v : p.val)
                v = linearize(1 - display(unit(v)));
    });
    return base;
}

// Meter the complete preview once per look. Export strips and zoomed details
// must not choose their own exposures. Keep the editable grade independent.
static Curve meter(const Mat &base, const Mat &mask, const Controls &cfg) {
    Curve curve = lineCurve;
    balanceMidtones(curve, MoonHistogram(base, mask), cfg.moonTarget);
    return curve;
}
static void finishStrip(Mat &base, const Mat &mask, const Controls &cfg, const Curve &curve) {
    if (curve != lineCurve) {
        Grade light;
        light.curves[0] = curve;
        applyGrade(base, light, mask);
    }
    if (cfg.enabled)
        applyGrade(base, cfg.grade);
}

// Avoid compositing a negative over the partly exposed *positive* moon.
// Sample the actual adjacent sky/foreground, keeping all unselected pixels intact.
static double rimSigma(const Image &im, bool full) {
    // The mask is measured in preview pixels, then enlarged for native exports.
    return full ? std::clamp(1.65 * im.raw.cols / im.preview.cols, 1.65, 8.) : 1.65;
}
static Curve previewCurve(const Frame &f, int id) {
    const auto &cfg = f.looks[id];
    if (f.post || !f.count() || !cfg.balanceActive())
        return lineCurve;
    const auto &im = *f.image;
    Mat mask = opacity(f, false, id);
    Mat base = processStrip(im.preview, mask, f.modelAt(id), cfg, false,
                            float(im.preview.cols) / im.raw.cols, im.preview.size(), 0,
                            rimSigma(im, false));
    return meter(base, mask, cfg);
}
static Mat background(const Mat &input, const Mat &alpha, bool needed, double sigma) {
    if (!needed)
        return {};
    Mat exterior = alpha == 0, weight, sky = Mat::zeros(input.size(), CV_32FC3);
    input.copyTo(sky, exterior);
    exterior.convertTo(weight, CV_32F, 1. / 255);
    GaussianBlur(weight, weight, Size(), sigma);
    GaussianBlur(sky, sky, Size(), sigma);
    sky.forEach<V3>([&](V3 &v, const int *p) {
        float w = weight.at<float>(p);
        if (alpha.at<ushort>(p) < 65535)
            v = w > 1e-5f ? v * (1.f / w) : input.at<V3>(p);
    });
    return sky;
}

// The preview, detail crop and export share a single inward feather. A cutout
// has straight RGB because its coverage is written to the alpha channel.
static V3 composite(V3 src, V3 result, ushort a, bool limited, bool isolated, bool blackSky) {
    if (isolated || a == 65535)
        return result;
    if (!limited)
        return blackSky ? result * (a / 65535.f) : result;
    return src + (result - src) * (a / 65535.f);
}
// Evaluate a native-resolution detail with padding for the optical and chroma filters.
Mat limbDetail(const Frame &f, Rect area) {
    auto &im = *f.image;
    int pad = 160;
    const auto &optics = f.modelAt(f.active).aberration;
    if (optics.enabled(f.edit(), f.post))
        pad += cvCeil(8 * optics.radius);
    Rect region = (area + Size(2 * pad, 2 * pad) - Point(pad, pad)) & Rect({}, im.raw.size());
    Mat src = decode(im.raw(region), im.linear);
    auto alpha = opacity(f, false, f.active);
    Mat mask;
    double sx = double(im.raw.cols) / alpha.cols, sy = double(im.raw.rows) / alpha.rows;
    warpAffine(alpha, mask, Matx23d(sx, 0, .5 * sx - .5 - region.x, 0, sy, .5 * sy - .5 - region.y),
               region.size(), INTER_LINEAR, BORDER_REPLICATE);
    auto &m = f.modelAt(f.active);
    auto result = processStrip(src, mask, m, f.edit(), false, 1, im.raw.size(), region.y,
                               rimSigma(im, true), region.x);
    finishStrip(result, mask, f.edit(), previewCurve(f, f.active));
    Mat sky =
        background(src, mask, (f.only || f.active) && f.edit().invert >= 2, rimSigma(im, true));
    Mat patch(area.size(), CV_8UC4);
    for (int j = 0; j < area.height; j++)
        for (int i = 0; i < area.width; i++) {
            Point p = Point(i, j) + area.tl() - region.tl();
            auto v = composite(sky.empty() || !mask.at<ushort>(p) ? src.at<V3>(p) : sky.at<V3>(p),
                               result.at<V3>(p), mask.at<ushort>(p), f.only || f.active, false,
                               f.edit().invert == 3);
            auto &dst = patch.at<Vec4b>(j, i);
            dst[3] = 255;
            for (int k = 0; k < 3; k++)
                dst[2 - k] = (curves.encoded[cvRound(65535 * unit(v[k]))] + 128) / 257;
        }
    return patch;
}
Mat develop(const Frame &f, bool full, bool linear, int target, bool isolated) {
    auto &im = *f.image;
    Size size = full ? im.raw.size() : im.preview.size();
    float scale = float(size.width) / im.raw.cols;
    Mat result(size, full ? CV_16UC3 : CV_8UC4);
    const int end = int(int64_t(im.raw.rows - im.model.footer) * size.height / im.raw.rows);
    auto write = [&](uchar *row, int x, V3 p) {
        for (int j = 0; j < 3; j++) {
            int k = cvRound(unit(p[j]) * 65535.f);
            ushort val = linear ? k : curves.encoded[k];
            if (full)
                reinterpret_cast<RGB16 *>(row)[x][2 - j] = val;
            else
                row[4 * x + 2 - j] = (val + 128) / 257;
        }
        if (!full)
            row[4 * x + 3] = 255;
    };
    std::array<Curve, 10> light;
    if (full)
        for (int i = f.active ? 1 : 0; i <= (f.active ? f.count() : 0); ++i)
            if (f.visited[i] && (!i || !target || i == target))
                light[i] = previewCurve(f, i);
    Mat ruled = opacity(f, full, target);
    const bool limited = f.only || f.active || target || isolated;

    Mat ids;
    if (f.active)
        resize(f.labels, ids, size, 0, 0, INTER_NEAREST);
    for (int first = 0; first < size.height; first += full ? 384 : size.height) {
        int last = std::min(first + 384, size.height);
        if (!full)
            last = size.height;
        int pad = 0;
        for (int i = 0; i <= f.count(); i++)
            if (f.visited[i]) {
                auto &c = f.looks[i];
                const auto &model = f.modelAt(i);
                float sigma = model.chromaSigma(c, f.post);
                if (model.aberration.enabled(c, f.post))
                    pad = std::max(pad, 12 + cvCeil(8 * model.aberration.radius + 4 * sigma));
                if (c.highlightRelief > 0 && !f.post)
                    pad = std::max(pad, 48);
                if (c.invert >= 2 && !f.post)
                    pad = std::max(pad, int(std::ceil(4 * rimSigma(im, full))));
                pad = std::max(
                    pad,
                    10 + std::max(size.width, size.height) / 88 +
                        cvCeil(4 * std::max(sigma, c.defringe ? 22.f : 2.5f)));
            }
        int top = std::max(0, first - pad), bottom = std::min(last + pad, size.height);
        Mat input = full ? decode(im.raw.rowRange(top, bottom), im.linear) : im.preview;
        Mat alpha = ruled.rowRange(top, bottom);
        Mat blended = input.clone();
        for (int i = f.active ? 1 : 0; i <= (f.active ? f.count() : 0); i++) {
            if (!f.visited[i] || (f.active && target && i != target))
                continue;
            auto &cfg = f.looks[i];
            Mat mask = alpha;
            if (f.active) {
                mask = alpha.clone();
                mask.setTo(0, ids.rowRange(top, bottom) != i);
            }
            const Model &model = f.modelAt(i);
            if (limited && !countNonZero(mask))
                continue;
            Mat base =
                processStrip(input, mask, model, cfg, f.post, scale, size, top, rimSigma(im, full));
            if (!full)
                light[i] = !f.post && f.count() && cfg.balanceActive() ? meter(base, mask, cfg)
                                                                       : lineCurve;
            finishStrip(base, mask, cfg, light[i]);
            Mat sky = background(input, mask, limited && !isolated && !f.post && cfg.invert >= 2,
                                 rimSigma(im, full));
            parallel_for_(Range(first - top, last - top), [&](const Range &range) {
                for (int y = range.start; y < range.end && y + top < end; y++)
                    for (int x = 0; x < size.width; x++) {
                        auto a = mask.at<ushort>(y, x);
                        V3 p = base.at<V3>(y, x);
                        auto &dest = blended.at<V3>(y, x);
                        if (!a && limited)
                            continue;
                        if (!a && !f.post && !cfg.order && !cfg.invert && !cfg.enabled)
                            continue;
                        dest = composite(sky.empty() ? dest : sky.at<V3>(y, x), p, a, limited,
                                         isolated, cfg.invert == 3 && f.count());
                    }
            });
        }
        for (int y = first; y < last; y++) {
            auto row = result.ptr(y);
            for (int x = 0; x < size.width; x++) {
                if (full && linear == im.linear && (limited || y >= end) &&
                    !ruled.at<ushort>(y, x)) {
                    auto p = im.raw.at<RGB16>(y, x);
                    reinterpret_cast<RGB16 *>(row)[x] = {p[2], p[1], p[0]};
                } else
                    write(row, x, blended.at<V3>(y - top, x));
            }
        }
    }
    return result;
}
Mat Image::previewView(const Controls &cfg) const { return develop(frameOf(*this, cfg), false); }
Bytes Image::exportFile(const Controls &cfg, bool mask, Format format, int bits) const {
    auto f = frameOf(*this, cfg);
    return encode(mask ? opacity(f, true) : develop(f, true), mask ? Format::Png : format, bits,
                  mask);
}

// OpenCV's TIFF encoder does not write ICC profiles. Use the same bundled
// libtiff in memory so the atomic save path works for every output format.
struct TiffBuffer {
    Bytes data;
    size_t pos = 0;
    static tmsize_t readPart(thandle_t handle, void *out, tmsize_t n) {
        auto &b = *static_cast<TiffBuffer *>(handle);
        if (n <= 0 || b.pos >= b.data.size())
            return 0;
        size_t size = std::min(size_t(n), b.data.size() - b.pos);
        std::memcpy(out, b.data.data() + b.pos, size);
        b.pos += size;
        return tmsize_t(size);
    }
    static tmsize_t writePart(thandle_t handle, void *src, tmsize_t n) {
        auto &b = *static_cast<TiffBuffer *>(handle);
        if (n < 0 || size_t(n) > b.data.capacity() - b.pos)
            return -1;
        b.data.resize(std::max(b.data.size(), b.pos + size_t(n)));
        std::memcpy(b.data.data() + b.pos, src, size_t(n));
        b.pos += size_t(n);
        return n;
    }
    static toff_t seek(thandle_t handle, toff_t offset, int origin) {
        auto &b = *static_cast<TiffBuffer *>(handle);
        auto pos = (origin == SEEK_END ? b.data.size() : origin == SEEK_CUR ? b.pos : 0) + offset;
        if (pos > b.data.capacity())
            return toff_t(-1);
        return b.pos = pos;
    }
    static toff_t size(thandle_t handle) { return static_cast<TiffBuffer *>(handle)->data.size(); }
    static int close(thandle_t) { return 0; }
};

static Bytes encodeTiff(const Mat &bgr, int bits, bool linear, const Bytes *original) {
    TiffBuffer buf;
    // 64 scanlines per uncompressed strip, plus header, strip offsets and ICC.
    buf.data.reserve(bgr.total() * bgr.elemSize() + (original ? original->size() : 0) + 8192 +
                     16 * ((bgr.rows + 63) / 64));
    std::unique_ptr<TIFF, decltype(&TIFFClose)> tif(
        TIFFClientOpen("MoonPalette", "w", &buf, TiffBuffer::readPart, TiffBuffer::writePart,
                       TiffBuffer::seek, TiffBuffer::close, TiffBuffer::size, nullptr, nullptr),
        TIFFClose);
    TIFF *t = tif.get();
    if (!t || !TIFFSetField(t, TIFFTAG_IMAGEWIDTH, bgr.cols) ||
        !TIFFSetField(t, TIFFTAG_IMAGELENGTH, bgr.rows) ||
        !TIFFSetField(t, TIFFTAG_SAMPLESPERPIXEL, bgr.channels()) ||
        !TIFFSetField(t, TIFFTAG_BITSPERSAMPLE, bits) ||
        !TIFFSetField(t, TIFFTAG_PHOTOMETRIC, PHOTOMETRIC_RGB) ||
        !TIFFSetField(t, TIFFTAG_PLANARCONFIG, PLANARCONFIG_CONTIG) ||
        !TIFFSetField(t, TIFFTAG_COMPRESSION, COMPRESSION_NONE) ||
        !TIFFSetField(t, TIFFTAG_ROWSPERSTRIP, 64) ||
        !TIFFSetField(t, TIFFTAG_SAMPLEFORMAT,
                      bits == 32 ? SAMPLEFORMAT_IEEEFP : SAMPLEFORMAT_UINT))
        throw std::runtime_error("tiff");
    if (bgr.channels() == 4) {
        uint16_t extra = EXTRASAMPLE_UNASSALPHA;
        if (!TIFFSetField(t, TIFFTAG_EXTRASAMPLES, 1, &extra))
            throw std::runtime_error("tiff");
    }
    if (original && !original->empty())
        TIFFSetField(t, TIFFTAG_ICCPROFILE, uint32_t(original->size()), original->data());
    else if (!original && !linear)
        TIFFSetField(t, TIFFTAG_ICCPROFILE, uint32_t(sizeof(srgbProfile)), srgbProfile);
    if (linear)
        TIFFSetField(t, TIFFTAG_IMAGEDESCRIPTION, "linear RGB (sRGB primaries)");
    Mat rgb;
    for (int y = 0; y < bgr.rows; y += 64) {
        cvtColor(bgr.rowRange(y, std::min(y + 64, bgr.rows)), rgb,
                 bgr.channels() == 4 ? COLOR_BGRA2RGBA : COLOR_BGR2RGB);
        auto length = tmsize_t(rgb.total() * rgb.elemSize());
        if (TIFFWriteEncodedStrip(t, y / 64, rgb.data, length) != length)
            throw std::runtime_error("tiff");
    }
    if (!TIFFWriteDirectory(t))
        throw std::runtime_error("tiff");
    tif.reset();
    return std::move(buf.data);
}

Bytes encode(const Mat &input, Format format, int bits, bool mask, const Bytes *original) {
    if ((bits != 8 && bits != 16 && !(original && bits == 32)) ||
        (format == Format::Jpeg && (bits != 8 || input.channels() != 3)))
        throw std::runtime_error("format");
    Mat pixels = input;
    if (bits == 8 && pixels.depth() == CV_16U)
        input.convertTo(pixels, CV_8U, 1. / 257);
    if (format == Format::Tiff || format == Format::Linear)
        return encodeTiff(pixels, bits, format == Format::Linear, original);
    Bytes data;
    if (format == Format::Jpeg) {
        vector<Mat> profile{
            Mat(1, int(sizeof(srgbProfile)), CV_8U, const_cast<uchar *>(srgbProfile))};
        if (!imencodeWithMetadata(".jpg", pixels, {IMAGE_METADATA_ICCP}, profile, data,
                                  {IMWRITE_JPEG_QUALITY, 95, IMWRITE_JPEG_SAMPLING_FACTOR,
                                   IMWRITE_JPEG_SAMPLING_FACTOR_444}))
            throw std::runtime_error("jpeg");
        return data;
    }
    if (!imencode(".png", pixels, data) || data.size() < 33)
        throw std::runtime_error("encode");
    // Perceptual rendering intent for sRGB. Masks are linear scalar data.
    if (original && !original->empty()) {
        Bytes payload = {0, 0, 0, 0, 'i', 'C', 'C', 'P', 'I', 'C', 'C', 0, 0};
        uLongf n = compressBound(original->size());
        payload.resize(n + 13);
        if (compress(payload.data() + 13, &n, original->data(), original->size()) != Z_OK)
            throw std::runtime_error("icc");
        payload.resize(n + 17);
        uint32_t crc = crc32(0, payload.data() + 4, n + 9);
        for (int j = 0; j < 4; j++) {
            payload[j] = (n + 5) >> (24 - 8 * j);
            payload[n + 13 + j] = crc >> (24 - 8 * j);
        }
        data.insert(data.begin() + 33, payload.begin(), payload.end());
    } else if (!mask) {
        const uchar chunk[] = {0, 0, 0, 1, 's', 'R', 'G', 'B', 0, 0xae, 0xce, 0x1c, 0xe9};
        data.insert(data.begin() + 33, std::begin(chunk), std::end(chunk));
    }
    return data;
}
} // namespace mp
