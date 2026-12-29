#include "moon.hpp"
#include <opencv2/imgproc.hpp>
#include <sstream>
#include <zlib.h>
#include <numeric>
namespace mp {
using namespace cv;
using std::vector;
// Grid points are expressed in a common projected lunar frame. Fit in log ratios.
struct Terrain {
    float albedo = 0, illum = 0;
    V2 color{}, uv{}, edge{};
};
struct Site {
    Point2f xy;
    vector<V2> values;
    V2 consensus;
    Terrain ground;
    float weight = 1;
};
static float median(vector<float> v) {
    if (v.empty())
        return 0;
    auto i = v.begin() + v.size() / 2;
    std::nth_element(v.begin(), i, v.end());
    return *i;
}
// Compare the same 13 x 13 tangent-plane patches for every observation.
// Accumulate the variance online to bound memory independently of album size.
static void reliability(vector<Site> &sites, const vector<const Image *> &images) {
    if (sites.empty() || images.size() < 2)
        return;
    for (auto *im : images)
        if (!im->model.registration.inliers || im->model.training.empty())
            return;
    constexpr int size = 169;
    int n = int(sites.size());
    bool timed = std::all_of(images.begin(), images.end(),
                             [](auto im) { return im->model.registration.timed; });
    Mat avg = Mat::zeros(n, size, CV_32F), coords(n, size, CV_32FC2);
    vector<double> variance(n), texture(n), lo(n, 1e6), hi(n, -1e6);
    int count = 0;
    for (auto *im : images) {
        ++count;
        const auto &m = im->model;
        auto sun = timed ? sunlight(im->fittedCapture) : Vec3d();
        Mat y = luminance(im->preview - Scalar(m.sky[0], m.sky[1], m.sky[2])), low;
        cv::max(y / m.peak, .03, y);
        cv::log(y, y);
        GaussianBlur(y, low, Size(), std::max(1., std::max(y.cols, y.rows) / 360.));
        for (int i = 0; i < n; ++i) {
            Point2d p = sites[i].xy;
            auto ll = unproject(p, {});
            if (timed) {
                double emit;
                project(ll, m.registration.view, &emit);
                Vec3d normal(std::sqrt(std::max(0., 1. - p.dot(p))), p.x, -p.y);
                double inc = std::max(.01, normal.dot(sun));
                double light = std::log(2 * inc / (inc + std::max(.01, emit)));
                lo[i] = std::min(lo[i], light);
                hi[i] = std::max(hi[i], light);
            }
            double dx = .16 / std::cos(ll.y * CV_PI / 180);
            for (int j = 0; j < size; ++j) {
                auto xy = project(ll + Point2d((j % 13 - 6) * dx, (6 - j / 13) * .16),
                                  m.registration.view);
                coords.at<Point2f>(i, j) = Point2d(m.pose * Vec3d(xy.x, xy.y, 1));
            }
        }
        Mat patch, mask;
        remap(y - low, patch, coords, noArray(), INTER_LINEAR);
        remap(m.training, mask, coords, noArray(), INTER_NEAREST);
        for (int i = 0; i < n; ++i) {
            if (countNonZero(mask.row(i)) != size) {
                sites[i].weight = 0;
                continue;
            }
            Mat row = patch.row(i);
            row -= mean(row);
            double rms = norm(row) / 13;
            if (rms < .003) {
                sites[i].weight = 0;
                continue;
            }
            texture[i] += rms;
            for (int j = 0; j < size; ++j) {
                float &a = avg.at<float>(i, j);
                double v = row.at<float>(0, j) / rms, delta = v - a;
                a += delta / count;
                variance[i] += delta * (v - a);
            }
        }
    }
    for (int i = 0; i < n; ++i) {
        double mismatch = variance[i] / ((count - 1) * size), t = texture[i] / (count * .24);
        double light = timed ? (hi[i] - lo[i]) / .22 : 0;
        sites[i].weight /= 1 + mismatch / .18 + light * light + t * t;
    }
    sites.erase(
        std::remove_if(sites.begin(), sites.end(), [](const Site &s) { return s.weight <= 0; }),
        sites.end());
}

static bool sample(const Image &im, Point2f xy, V2 &out, bool raw, int crop = 0,
                   const Mat &smooth = {}) {
    auto &m = im.model;
    double z;
    Point2i p = lunarPixel(m, xy, &z);
    if (z <= (smooth.empty() ? .34 : .18))
        return false;
    if (p.x < 3 || p.x >= im.preview.cols - 3 || p.y < 3 || p.y >= im.preview.rows - 3 ||
        im.alpha.at<float>(p) < .98 || (!m.training.empty() && !m.training.at<uchar>(p)))
        return false;
    if ((crop == 1 && p.x * 2 >= im.preview.cols) || (crop == 2 && p.x * 2 < im.preview.cols))
        return false;
    V3 q;
    if (smooth.empty()) {
        auto c = mean(im.preview(Rect(p.x - 2, p.y - 2, 5, 5)));
        q = V3(float(c[0]), float(c[1]), float(c[2])) - m.sky;
    } else
        q = smooth.at<V3>(p) - m.sky;
    if (q.dot(Y) < .11 * m.peak || std::min({q[0], q[1], q[2]}) < .02 * m.peak ||
        std::max({q[0], q[1], q[2]}) > .99)
        return false;
    out = V2(logf(q[0] / q[1]), logf(q[2] / q[1]));
    if (!raw)
        out = m.transform * (out - m.center) + m.target;
    return true;
}
// Estimate only a low-frequency colour residual on the visible lunar surface.
// Do not project intensity, fine texture or the reference's terminator.
bool fitCrescentResidual(Model &m, Size size, const Image *ref, int crop) {
    if (!m.response.crescent || m.samples.size() < 500)
        return false;
    Mat smooth;
    if (ref) {
        auto &r = ref->model;
        // A pre-coloured full disc can fail the ordinary RGB fit while the
        // separately validated colour-response fit is still well constrained.
        if (!r.geodetic || r.monochrome || r.response.crescent || ref->eclipse ||
            r.profile != m.profile || r.matches < 10 ||
            ((r.fallback || r.partial || r.response.colored()) && !r.response.validated))
            return false;
        GaussianBlur(ref->preview, smooth, Size(), std::max(1., std::max(ref->preview.cols, ref->preview.rows) / 360.));
    }
    auto &phase = *m.response.crescent;
    float radius = float(std::hypot(m.pose(0, 0), m.pose(0, 1)));
    ResidualField field{{}, std::clamp(.047f * radius, 10.f, 60.f), 1.5f, .96f};
    vector<V2> delta;
    int count[4]{};
    auto observe = [&](const Sample &s) {
        V2 target = s.y - m.response.target + phase.neutral;
        if (ref) {
            Point2f xy = (s.atlas - Point2f(575.5f, 575.5f)) / (1152.f * .477f);
            V2 input;
            if (!sample(*ref, xy, input, true, crop, smooth))
                return;
            auto &r = ref->model;
            target = r.response.colored() ? r.response.correct(input)
                                          : r.transform * (input - r.center) + r.target;
        }
        V2 drift = phase.offset(2.f * s.pt.x / size.width - 1, 2.f * s.pt.y / size.height - 1, s.logLight);
        V2 prediction = phase.displayColor(phase.matrix * (s.x - m.response.center) + phase.target + drift);
        V2 d = target - prediction;
        delta.push_back(d);
        field.add(s.pt, d * (.045f / std::max(.045f, float(norm(d)))));
        ++count[field.sites.back().fold];
    };
    for (const auto &s : m.samples)
        observe(s);
    for (const auto &s : m.rimSamples)
        observe(s);
    if (delta.size() < 300 || delta.size() < m.samples.size() / 3 ||
        *std::min_element(count, count + 4) < 40)
        return false;
    vector<float> before, after;
    for (size_t i = 0; i < delta.size(); ++i) {
        const auto &s = field.sites[i];
        before.push_back(float(norm(delta[i])));
        after.push_back(float(norm(delta[i] - field.predict(s.pt, s.fold))));
    }
    std::sort(before.begin(), before.end());
    std::sort(after.begin(), after.end());
    const size_t mid = delta.size() / 2, tail = delta.size() * 9 / 10;
    if (before[mid] > .04f || after[mid] >= .90f * before[mid] || after[tail] >= .95f * before[tail])
        return false;
    // Near the limb the inversion from a camera pixel to longitude is
    // ill-conditioned. Gradually limit colour extrapolation there, retaining
    // more of a well-supported second observation of the same terrain.
    Mat bias = field.grid(size, 96);
    Mat result(bias.size(), CV_32FC3);
    for (int y = 0; y < bias.rows; ++y)
        for (int x = 0; x < bias.cols; ++x) {
            Point2d p((x + .5) * size.width / bias.cols - .5, (y + .5) * size.height / bias.rows - .5);
            float radius = 1.f;
            if (auto ll = lunarCoordinate(m, p)) {
                double visible;
                auto xy = project(*ll, {}, &visible);
                if (visible > 0)
                    radius = float(norm(xy));
            }
            float t = unit((1.f - radius) / (ref ? .10f : .15f));
            auto b = bias.at<V2>(y, x);
            result.at<V3>(y, x) = {b[0], b[1], .15f + .85f * t * t * (3 - 2 * t)};
        }
    phase.residual = result;
    phase.external = ref != nullptr;
    phase.residualBase = before[mid];
    phase.residualError = after[mid];
    phase.residualSamples = int(delta.size());
    return true;
}
static bool cropMatch(const Image &source, const Image &sub) {
    if (source.raw.cols < sub.raw.cols || source.raw.rows < sub.raw.rows ||
        source.raw.size() == sub.raw.size())
        return false;
    double s = std::min(1., 640. / std::max(source.raw.cols, source.raw.rows));
    Mat a, b, scores;
    resize(luminance(source.preview), a,
           Size(cvRound(source.raw.cols * s), cvRound(source.raw.rows * s)), 0, 0, INTER_AREA);
    resize(luminance(sub.preview), b, Size(cvRound(sub.raw.cols * s), cvRound(sub.raw.rows * s)), 0,
           0, INTER_AREA);
    if (std::min(b.cols, b.rows) < 18)
        return false;
    matchTemplate(a, b, scores, TM_CCOEFF_NORMED);
    Point loc;
    double peak;
    minMaxLoc(scores, nullptr, &peak, nullptr, &loc);
    if (peak < .94)
        return false;
    int pad = cvCeil(1.6 / s);
    for (int y = std::max(0, cvRound(loc.y / s) - pad);
         y <= std::min(source.raw.rows - sub.raw.rows, cvRound(loc.y / s) + pad); y++)
        for (int x = std::max(0, cvRound(loc.x / s) - pad);
             x <= std::min(source.raw.cols - sub.raw.cols, cvRound(loc.x / s) + pad); x++) {
            bool same = true;
            for (int k = 1; k <= 32 && same; k++) {
                Point pt(k * 173 % sub.raw.cols, k * 859 % sub.raw.rows);
                same = source.raw.at<Vec3w>(pt + Point(x, y)) == sub.raw.at<Vec3w>(pt);
            }
            if (same &&
                norm(source.raw(Rect(x, y, sub.raw.cols, sub.raw.rows)), sub.raw, NORM_INF) == 0)
                return true;
        }
    return false;
}

// Keep the astronomical predictors independent of the photographs being compared.
struct Orbital {
    Mat uv, albedo, chroma;
    static Bytes unpack(const char *file, size_t n) {
        Bytes buf(n);
        uLongf len = n;
        auto src = read(dataFile(file), 4000000);
        if (uncompress(buf.data(), &len, src.data(), src.size()) != Z_OK || len != n)
            throw std::runtime_error("atlas");
        return buf;
    }
    Orbital() {
        auto bands = unpack("clem.dat", 341 * 141 * 4 * 4);
        Mat raw(141, 341, CV_32FC4, bands.data());
        for (auto &p : Mat_<Vec4f>(raw))
            for (int i = 0; i < 3; i++)
                p[i] *= p[3];
        GaussianBlur(raw, uv, Size(), 2, 1, BORDER_CONSTANT);
        auto lroc = unpack("lroc.dat", 1152 * 1152 * 2 + 384 * 384 * 4);
        resize(Mat(1152, 1152, CV_8UC1, lroc.data()), albedo, Size(384, 384), 0, 0, INTER_AREA);
        GaussianBlur(albedo, albedo, Size(), 3);
        Mat(384, 384, CV_16SC2, lroc.data() + 1152 * 1152 * 2).convertTo(chroma, CV_32F, .0001);
        GaussianBlur(chroma, chroma, Size(), 3);
    }
};
static Terrain orbital(Point2f xy, bool useCGI) {
    static const Orbital atlas;
    Terrain q;
    double z = std::sqrt(std::max(0., 1. - xy.dot(xy)));
    double lon = std::atan2(xy.x, z) * 180 / CV_PI, lat = std::asin(-xy.y) * 180 / CV_PI;
    int x = cvRound((lon + 85) * 2), y = cvRound(lat + 70);
    if (unsigned(x) < 341 && unsigned(y) < 141) {
        auto v = atlas.uv.at<Vec4f>(y, x);
        if (v[1] > 1e-6f) {
            V2 a(logf(std::max(.01f, v[0] / v[1]) / .6f) / .05f,
                 logf(std::max(.01f, v[2] / v[1]) / 1.05f) / .03f);
            q.uv =
                a * unit((v[3] - .7f) / .25f) * unit(5 - std::max(std::abs(a[0]), std::abs(a[1])));
        }
    }
    Point p(cvRound(191.5 + xy.x * 183), cvRound(191.5 + xy.y * 183));
    q.albedo = (atlas.albedo.at<uchar>(p) - 120.f) / 60.f;
    static const Mat wac = [] {
        Mat c = wacColors();
        GaussianBlur(c, c, Size(), 3);
        return c;
    }();
    q.color = (useCGI ? atlas.chroma : wac).at<V2>(p) * 20.f;
    q.illum = float(z);
    return q;
}
static int fold(const Site &s) {
    int i = cvFloor((1 + s.xy.x) * 6), j = cvFloor((1 + s.xy.y) * 6);
    return (i + 3 * j) % 5;
}
struct Patch {
    V2 delta;
    float light;
    V2 edge;
};
static float distance2(V2 x) { return x.dot(x); }
static float magnitude(V2 x) { return std::sqrt(x.dot(x)); }
// Estimate the residual bias at common sites. Withhold entire patches, including each
// query's own neighbours in the same fold. Never extrapolate into unobserved terrain.
static V2 predict(int id, int kind, int j, const vector<Site> &sites, const vector<Patch> &patch,
                  bool validation) {
    auto &q = sites[id];
    auto &a = q.ground;
    auto &u = patch[id];
    V2 pooled{}, material{}, location{}, graph{}, terrain{}, direction{}, interaction{}, mode{},
        squared{};
    float count = 0, sum = 0, local = 0, similar = 0, classes = 0, edge = 0, power = 0,
          modeWeight = 0;
    float geographic =
        (kind == Rangefield ? .009f + .045f * unit((a.albedo + 1.f) * .5f) * a.illum : .029f);
    for (int i = 0; i < int(sites.size()); i++) {
        auto &s = sites[i];
        if (i == id || (validation && fold(s) == fold(q)))
            continue;
        auto &v = patch[i];
        auto &b = s.ground;
        auto d = s.xy - q.xy;
        float dist = d.dot(d) + std::pow(a.illum - b.illum, 2.f);
        float light = u.light - v.light;
        float nearColor = distance2(q.values[j] - s.values[j]);
        float da = a.albedo - b.albedo;
        float terrainDist = da * da + distance2(a.color - b.color) * .6f;
        float materialDist = terrainDist + distance2(a.uv - b.uv) * .3f;
        float confidence = s.weight * std::min(1.f, .012f / std::max(.00001f, magnitude(v.delta)));
        auto kernel = [](float x) {
            float w = 1 / (1 + x);
            return w * w;
        };
        float space = kernel(dist / geographic) * confidence;
        float w = space * kernel(terrainDist * 1.6f);
        float spectral = kernel(materialDist * 1.5f) * kernel(dist / .38f) * confidence;
        float linked = kernel(nearColor / .0008f) * space;
        if (kind == Local)
            linked *= unit(1.2f - v.light * 1.8f);
        if (kind == Balanced)
            linked *= kernel(light * light * 36.f);
        float directed = space * kernel(distance2(v.edge - u.edge) * 70.f);
        float joint = w * kernel(light * light * 26.f);
        float branch = spectral * kernel(std::pow(s.values[j][1] - q.values[j][1], 2.f) / .00018f);
        count += confidence;
        pooled += v.delta * confidence;
        sum += spectral;
        material += v.delta * spectral;
        local += space;
        location += v.delta * space;
        similar += linked;
        graph += v.delta * linked;
        classes += w;
        terrain += v.delta * w;
        edge += directed;
        direction += v.delta * directed;
        power += joint;
        interaction += v.delta * joint;
        modeWeight += branch;
        mode += v.delta * branch;
        squared += v.delta.mul(v.delta) * spectral;
    }
    pooled /= count + 1;
    location /= local + 2;
    terrain /= classes + 1.5f;
    material /= sum + 3;
    graph /= similar + 1;
    direction /= edge + 1.5f;
    interaction /= power + 1.5f;
    mode /= modeWeight + 2;
    V2 mixed = (terrain + material) * .5f;
    float support = unit(sum / 25.f);
    float protect = unit(magnitude(q.values[j]) / .035f);
    switch (kind) {
    case Surface:
    case Rangefield:
        return location;
    case Mixture:
        return terrain;
    case Contrast:
    case Balanced:
        return graph;
    case Local:
        return graph * unit(1.2f - u.light * 1.8f);
    case Robust:
        return pooled * .45f + location * .55f;
    case Directional:
        return direction;
    case Adaptive:
        return pooled + (terrain - pooled) * unit(classes / 9.f);
    case Interaction:
        return interaction;
    case Termwise: {
        V2 out;
        for (int k = 0; k < 2; k++)
            out[k] = (location[k] + terrain[k] * unit(classes / 12.f) +
                      interaction[k] * unit(power / 8.f)) /
                     (1 + unit(classes / 12.f) + unit(power / 8.f));
        return out;
    }
    case Prior:
        return material;
    case Regional:
        return (.5f * material + .5f * location) * protect;
    case Material:
        return V2(material[0], (material[1] + mode[1]) * .5f);
    case Coverage:
        return mixed * support;
    case Components: {
        V2 out = mixed;
        for (int k = 0; k < 2; k++)
            out[k] *= unit(sum * mixed[k] * mixed[k] / (squared[k] / std::max(.01f, sum) + 1e-6f));
        return out;
    }
    case Vector:
        return (location + mixed) * .5f;
    case Neighbors:
        return (location + graph) * .5f;
    case Dualgraph:
        return (graph + location + material) / 3.f;
    case Hybrid:
        return mixed * .5f + (graph + location) * .25f;
    case Branches:
        return (material * support + terrain * unit(classes / 8.f) + interaction) /
               (1 + support + unit(classes / 8.f));
    case Response:
        return (material + mode + interaction) * .333333f;
    case Modes:
        return (modeWeight * mode + 3 * terrain) / (modeWeight + 3);
    default:
        return {};
    }
}
static void refine(const vector<Site> &sites, int j, const Frame &f, int kind, V2 pivot, Matx22f t,
                   V2 shift, Model &model) {
    auto &im = *f.image;
    vector<Patch> patches;
    Mat y = luminance(im.preview);
    GaussianBlur(y, y, Size(), 2.);
    for (auto &s : sites) {
        auto p = lunarPixel(model, s.xy);
        int x = cvRound(p.x), v = cvRound(p.y);
        float peak = std::max(.0001f, model.peak);
        V2 edge(y.at<float>(v, x + 2) - y.at<float>(v, x - 2),
                y.at<float>(v + 2, x) - y.at<float>(v - 2, x));
        patches.push_back({s.consensus - (t * (s.values[j] - pivot) + pivot + shift),
                           y.at<float>(v, x) / peak, edge / peak});
    }
    vector<float> first, last, base, trial;

    for (int i = 0; i < int(sites.size()); i++) {
        auto increment = predict(i, kind, j, sites, patches, true);
        auto d = patches[i].delta;
        first.push_back(magnitude(d));
        last.push_back(magnitude(d - increment));
        auto color = sites[i].consensus - d;
        base.push_back(magnitude(color - pivot));
        trial.push_back(magnitude(color + increment - pivot));
    }
    if (median(last) >= .995f * median(first) || median(trial) < .96f * median(base))
        return;
    Mat numerator = Mat::zeros(96, 96, CV_32FC2), denominator = Mat::zeros(96, 96, CV_32F);
    for (int i = 0; i < int(sites.size()); i++) {
        auto v = predict(i, kind, j, sites, patches, false);
        v *= std::min(1.f, .018f / std::max(1e-7f, magnitude(v)));
        auto p = lunarPixel(model, sites[i].xy);
        Point pt(std::clamp(cvRound(96 * p.x / y.cols), 0, 95),
                 std::clamp(cvRound(96 * p.y / y.rows), 0, 95));
        numerator.at<V2>(pt) += v;
        denominator.at<float>(pt)++;
    }
    GaussianBlur(numerator, numerator, Size(), 2.1);
    GaussianBlur(denominator, denominator, Size(), 2.1);
    for (int y = 0; y < 96; y++)
        for (int x = 0; x < 96; x++)
            numerator.at<V2>(y, x) /= denominator.at<float>(y, x) + .035f;
    model.jointField = numerator;
}

void calibrateGroup(Album &a) {
    updateGeometry(a);
    a.csv.clear();
    a.diagnosis.clear();
    vector<int> jobs;
    int fixed = -1;
    for (size_t i = 0; i < a.frames.size(); i++) {
        auto &f = a.frames[i];
        if (f.method == "manual")
            continue;
        f.calibrated.reset();
        f.method = !f.count() ? "post" : f.image->model.partial ? "partial" : "lroc";
        if (f.post || f.count() != 1 || f.image->model.monochrome)
            continue;
        if (f.image->model.partial) {
            for (auto &g : a.frames)
                if (&g != &f && !g.image->model.partial && g.count() == 1 &&
                    cropMatch(*g.image, *f.image)) {
                    auto m = g.image->model;
                    m.greenBorder = f.image->model.greenBorder;
                    // A cropped field does not share the parent's coordinates
                    // or optical residuals, even if its overall colour matches.
                    m.response.crescent.reset();
                    m.aberration = {};
                    m.field.release();
                    m.spectral.reset();
                    m.shifts[0] = m.shifts[1] = {};
                    f.calibrated = m;
                    f.method = "crop";
                    break;
                }
            if (f.calibrated)
                continue;
        }
        if (f.image->model.response.crescent && f.edit().terrainColor &&
            f.image->model.responseFor(f.edit(), false).crescent && (a.reference || a.pin >= 0)) {
            const Image *source = a.reference.get();
            if (!source && a.pin != int(i) && a.pin < int(a.frames.size()) && a.frames[a.pin].count() == 1)
                source = a.frames[a.pin].image.get();
            if (source && source != f.image.get()) {
                Model fit = f.image->model;
                if (fitCrescentResidual(fit, f.image->preview.size(), source, a.reference ? a.refCrop : 0)) {
                    f.calibrated = std::move(fit);
                    f.method = a.reference ? "reference" : "joint";
                }
                continue;
            }
        }
        if (int(i) == a.pin)
            fixed = jobs.size();
        jobs.push_back(int(i));
    }
    if (jobs.empty() || (!a.reference && jobs.size() < 2))
        return;
    vector<Site> sites;
    vector<Point2d> grid;
    if (a.reference)
        grid = samplingGrid();
    else
        for (int y = -22; y <= 22; y++)
            for (int x = -22; x <= 22; x++)
                if (x * x + y * y <= .84 * 24 * 24)
                    grid.emplace_back(x / 24., y / 24.);
    for (Point2f xy : grid) {
        Site s{xy, {}, {}, {}};
        for (int i : jobs) {
            V2 v;
            if (!sample(*a.frames[i].image, xy, v, bool(a.reference)))
                break;
            s.values.push_back(v);
        }
        if (s.values.size() != jobs.size())
            continue;
        if (a.reference) {
            if (!sample(*a.reference, xy, s.consensus, true, a.refCrop))
                continue;
        } else if (fixed >= 0)
            s.consensus = s.values[fixed];
        else {
            V2 avg{};
            for (auto v : s.values)
                avg += v;
            avg /= double(jobs.size());
            for (int k = 0; k < 3; k++) {
                float total = 0;
                V2 center{};
                for (auto v : s.values) {
                    float w = std::min(1., .012 / std::max(1e-9, norm(v - avg)));
                    center += w * v;
                    total += w;
                }
                avg = center / total;
            }
            s.consensus = avg;
        }
        sites.push_back(s);
    }
    vector<const Image *> observations;
    for (int i : jobs)
        observations.push_back(a.frames[i].image.get());
    if (a.reference)
        observations.push_back(a.reference.get());
    reliability(sites, observations);
    if (sites.size() < 36) {
        a.diagnosis = "共同采样不足，保留单张校色";
        return;
    }
    for (auto &s : sites)
        s.ground = orbital(s.xy, a.useCGI);
    std::ostringstream csv;
    csv << "projected_x,projected_y,consensus_log_rg,consensus_log_bg";
    for (int i : jobs)
        csv << ",log_rg_" << i + 1 << ",log_bg_" << i + 1;
    csv << ",reliability\r\n";
    for (auto &s : sites) {
        csv << s.xy.x << ',' << s.xy.y << ',' << s.consensus[0] << ',' << s.consensus[1];
        for (auto v : s.values)
            csv << ',' << v[0] << ',' << v[1];
        csv << ',' << s.weight << "\r\n";
    }
    a.csv = csv.str();
    int accepted = 0;
    for (int j = 0; j < int(jobs.size()); j++) {
        if (!a.reference && j == fixed)
            continue;
        auto &f = a.frames[jobs[j]];
        auto m = f.image->model;
        V2 pivot = a.reference ? m.center : m.target;
        Matx<float, 3, 2> coeff = Matx<float, 3, 2>::zeros();
        vector<float> weights;
        double sumWeight = 0;
        for (auto &s : sites) {
            weights.push_back(s.weight);
            sumWeight += s.weight;
        }
        for (int k = 0; k < 5; k++) {
            Matx33f lhs = Matx33f::zeros();
            lhs(0, 0) = lhs(1, 1) = sumWeight * (a.algorithm == 2 ? .0004f : .00004f);
            Matx<float, 3, 2> rhs = Matx<float, 3, 2>::zeros();
            for (size_t i = 0; i < sites.size(); i++)
                if (fold(sites[i]) != 0) {
                    auto &s = sites[i];
                    auto v = s.values[j];
                    V3 x(v[0] - pivot[0], v[1] - pivot[1], 1);
                    lhs += weights[i] * (x * x.t());
                    rhs += weights[i] * (x * (s.consensus - v).t());
                }
            if (!solve(lhs, rhs, coeff, DECOMP_CHOLESKY))
                break;
            for (size_t i = 0; i < sites.size(); i++) {
                auto &s = sites[i];
                auto v = s.values[j];
                V2 d = coeff.t() * V3(v[0] - pivot[0], v[1] - pivot[1], 1);
                weights[i] =
                    s.weight * std::min(1., .012 / std::max(1e-8, norm(d + v - s.consensus)));
            }
        }
        Matx22f t(1 + coeff(0, 0), coeff(1, 0), coeff(0, 1), 1 + coeff(1, 1));
        if (a.algorithm == Legacy || a.algorithm == Robust)
            t = Matx22f::eye();
        if (a.algorithm == Protected || a.algorithm == Balanced || a.algorithm == Local ||
            a.algorithm == Contrast || a.algorithm == Dualgraph) {
            Matx22f u, vt;
            Vec2f singular;
            SVD::compute(t, singular, u, vt);
            float floor = a.algorithm == Contrast ? .94f : .9f;
            t = u * Matx22f(std::max(floor, singular[0]), 0, 0, std::max(floor, singular[1])) * vt;
        }
        if (determinant(t) < (a.algorithm == 2 ? .8 : .25) || norm(t) > 4)
            continue;
        V2 shift(coeff(2, 0), coeff(2, 1));
        vector<float> before, after;
        for (size_t i = 0; i < sites.size(); i++)
            if (fold(sites[i]) == 0) {
                auto &s = sites[i];
                V2 v = s.values[j];
                before.push_back(norm(v - s.consensus));
                after.push_back(norm(t * (v - pivot) + pivot + shift - s.consensus));
            }
        if (before.empty() || median(after) >= .995 * median(before))
            continue;
        m.transform = a.reference ? t : t * m.transform;
        m.response = {};
        m.target = pivot + shift;
        m.before = median(before);
        m.after = median(after);
        m.field.release();
        m.spectral.reset();
        m.exposureGain = 0;
        if (!a.reference && a.algorithm != Legacy && a.algorithm != Protected)
            refine(sites, j, f, a.algorithm, pivot, t, shift, m);
        f.calibrated = m;
        f.method = a.reference ? "reference" : "joint";
        accepted++;
    }
    a.diagnosis = "共同位置 " + std::to_string(sites.size()) + " · 通过验证 " +
                  std::to_string(accepted) + " 张";
}
} // namespace mp
