#include "moon.hpp"
#include <opencv2/geometry.hpp>
#include <opencv2/imgproc.hpp>
#include <zlib.h>
#include <numeric>
#include <ctime>
namespace mp {
using namespace cv;
using std::vector;
static float percentile(vector<float> x, float p) {
    if (x.empty())
        return 0;
    size_t i = std::min(x.size() - 1, size_t(x.size() * p));
    std::nth_element(x.begin(), x.begin() + i, x.end());
    return x[i];
}
int eclipse(const Mat &image) {
    Mat rgb;
    double f = std::min(1., 512. / std::max(image.cols, image.rows));
    resize(image, rgb, Size(), f, f, INTER_AREA);
    auto gray = luminance(rgb);
    vector<float> all(gray.begin<float>(), gray.end<float>());
    float peak = percentile(all, .998f), sky = percentile(all, .05f);
    if (peak < 1e-5 || sky > .45 * peak)
        return 0;
    Mat level = (gray - sky) / peak;
    vector<vector<Point>> contours;
    findContours(level > .005, contours, RETR_EXTERNAL, CHAIN_APPROX_SIMPLE);
    if (contours.empty())
        return 0;
    auto it = std::max_element(contours.begin(), contours.end(),
                               [](auto &a, auto &b) { return contourArea(a) < contourArea(b); });
    Point2f center;
    float r;
    minEnclosingCircle(*it, center, r);
    if (r < 16 || contourArea(*it) < .72 * CV_PI * r * r)
        return 0;
    vector<Point> inner;
    vector<float> contrast;
    Mat smooth;
    GaussianBlur(level, smooth, Size(), 1.2);
    int red = 0, lit = 0;
    for (int y = 0; y < rgb.rows; y++)
        for (int x = 0; x < rgb.cols; x++) {
            Point pt(x, y);
            if (norm(Point2f(pt) - center) >= .84 * r)
                continue;
            inner.push_back(pt);
            V3 p = rgb.at<V3>(pt);
            red += p[0] > 2.1 * p[1] && p[0] > 4.6 * p[2] && p[0] > .01 * peak;
            lit += level.at<float>(pt) > .005;
            contrast.push_back(std::abs(level.at<float>(pt) - smooth.at<float>(pt)));
        }
    if (inner.size() < .55 * CV_PI * r * r || lit < .92 * inner.size() ||
        percentile(contrast, .8f) < .002)
        return 0;
    if (red * 2 > int(inner.size()))
        return 2;
    GaussianBlur(level, smooth, Size(), std::max(1., .035 * r));
    vector<float> values;
    for (auto pt : inner)
        values.push_back(smooth.at<float>(pt));
    float hi = percentile(values, .90f), lo = percentile(values, .05f);
    if (lo < .002 || lo > .13 * hi)
        return 0;
    Mat dark = smooth < hi * .165, rim;
    morphologyEx(dark, rim, MORPH_GRADIENT, Mat());
    vector<Point2f> arc;
    Point2f sum{};
    int count = 0;
    for (auto pt : inner) {
        Point2f p = (Point2f(pt) - center) / r;
        if (rim.at<uchar>(pt))
            arc.push_back(p);
        if (dark.at<uchar>(pt)) {
            sum += p;
            count++;
        }
    }
    if (arc.size() < .8 * r || count < .045 * inner.size() || count > .85 * inner.size())
        return 0;
    for (int k = -3; k <= 3; k++) {
        float a = std::atan2(sum.y, sum.x) + k / 15.f;
        Point2f dir(std::cos(a), std::sin(a));
        for (float radius : {2.4f, 1.8f, 3.2f}) {
            vector<float> d;
            for (auto p : arc) {
                float v = p.cross(dir);
                d.push_back(p.dot(dir) + std::sqrt(radius * radius - v * v));
            }
            float mid = percentile(d, .5f);
            if (mid < 1 || std::count_if(
                               d.begin(), d.end(),
                               [&](float x) { return std::abs(x - mid) < .085; }) < .75 * d.size())
                continue;
            int good = 0;
            for (auto pt : inner)
                good += ((norm((Point2f(pt) - center) / r - dir * mid) < radius) ==
                         bool(dark.at<uchar>(pt)));
            if (good > .945 * inner.size())
                return 1;
        }
    }
    return 0;
}

void measure(Image &im, const Mat &valid) {
    auto &m = im.model;
    float scale = float(im.raw.cols) / valid.cols;
    Rect box = boundingRect(valid);
    if (!m.diameter)
        m.diameter = std::max(box.width, box.height) * scale;
    int side = std::min({80, im.raw.cols, im.raw.rows});
    Mat inner;
    erode(valid, inner, Mat::ones(5, 5, CV_8U));
    vector<Point> pts;
    findNonZero(inner, pts);
    vector<float> fine, fraction;
    if (pts.size() > 128)
        for (int k = 1; k <= 24; k++) {
            Point p = pts[(pts.size() - 1) * k / 25] * scale;
            Rect tile(std::clamp(p.x - side / 2, 0, im.raw.cols - side),
                      std::clamp(p.y - side / 2, 0, im.raw.rows - side), side, side);
            auto lum = luminance(decode(im.raw(tile), im.linear));
            Rect region(8, 8, side - 16, side - 16);
            Mat mask = (lum(region) > .15 * m.peak) & (lum(region) < .99);
            if (countNonZero(mask) < region.area() / 2)
                continue;
            auto detail = [&](double s) {
                Mat smooth;
                GaussianBlur(lum, smooth, Size(), s);
                return mean(abs(lum(region) - smooth(region)), mask)[0];
            };
            double a = detail(.7);
            fine.push_back(a / std::max(1e-6, mean(lum(region), mask)[0]));
            fraction.push_back(a / std::max(1e-6, detail(4.5)));
        }
    float threshold = .35f - .13f * unit((m.diameter - 600) / 2000);
    m.sharp = 1 + .8f * unit((percentile(fraction, .5f) - threshold) / .14f) *
                      unit((percentile(fine, .5f) - .019f) / .03f);
    m.smoothing = m.sharp * std::clamp(std::pow(m.diameter / 2500, .55f), .42f, 2.8f);
}
// Fit a regularized residual field only if held-out terrain benefits from it.
void prepareField(Model &m, const Mat &clean) {
    Size size = clean.size();
    if (m.samples.size() < 40)
        return;
    auto basis = [&](Point pt) {
        float x = 2.f * pt.x / size.width - 1, y = 2.f * pt.y / size.height - 1;
        return Vec<float, 5>(x, y, x * x - .2f, y * y - .2f, x * y);
    };
    Matx<float, 5, 2> fit;
    for (int pass = 0; pass < 2; pass++) {
        Matx<float, 5, 5> a = Matx<float, 5, 5>::eye() * 2;
        Matx<float, 5, 2> b = Matx<float, 5, 2>::zeros();
        float before = 0, after = 0;
        for (int i = 0; i < int(m.samples.size()); i++) {
            auto &p = m.samples[i];
            auto x = basis(p.pt);
            V2 d = p.y - (m.transform * (p.x - m.center) + m.target);
            if (!pass && i % 4 == 0)
                continue;
            float weight = std::min(1., .02 / std::max(1e-8, norm(d)));
            a += weight * (x * x.t());
            b += weight * (x * d.t());
        }
        if (!solve(a, b, fit, DECOMP_CHOLESKY))
            return;
        if (!pass) {
            for (int i = 0; i < int(m.samples.size()); i += 4) {
                auto &p = m.samples[i];
                auto v = fit.t() * basis(p.pt);
                V2 d = p.y - (m.transform * (p.x - m.center) + m.target);
                before += norm(d);
                after += norm(d - V2(v(0), v(1)));
            }
            if (after > .97 * before)
                return;
        }
    }
    m.field.create(48, 48, CV_32FC2);
    for (int y = 0; y < 48; y++)
        for (int x = 0; x < 48; x++) {
            auto v = fit.t() * basis(Point(x * size.width / 47, y * size.height / 47));
            m.field.at<V2>(y, x) = V2(v(0), v(1)) * std::min(1., .04 / std::max(1e-8, norm(v)));
        }
    // Learn exposure / position interactions only with evidence on withheld lunar tiles.
    if (m.samples.size() < 120)
        return;
    Mat level;
    GaussianBlur(luminance(clean), level, Size(),
                 std::max(1., std::max(size.width, size.height) / 360.));
    using Coeff = Matx<float, 3, 2>;
    auto features = [&](Point p) {
        auto b = basis(p);
        return V3(1, b[0], b[1]) *
               std::log(std::clamp(level.at<float>(p) / m.peak, .09f, .9f) / .3f);
    };
    auto residual = [&](const Sample &s) {
        return s.y - (m.transform * (s.x - m.center) + m.target) - fit.t() * basis(s.pt);
    };
    vector<float> base, trial, dark, trialDark;
    auto tile = [&](Point p) {
        return (int(p.x * 8 / size.width) % 2) + 2 * (int(p.y * 8 / size.height) % 2);
    };
    for (int fold = 0; fold <= 4; fold++) {
        Matx33f lhs = Matx33f::eye() * 6;
        Coeff rhs = Coeff::zeros(), coeff;
        for (auto &s : m.samples)
            if (tile(s.pt) != fold) {
                V3 b = features(s.pt);
                V2 d = residual(s);
                float weight = std::min(1., .015 / std::max(1e-8, norm(d)));
                lhs += weight * (b * b.t());
                rhs += weight * (b * d.t());
            }
        if (!solve(lhs, rhs, coeff, DECOMP_CHOLESKY))
            return;
        if (fold == 4) {
            if (base.empty() || norm(coeff) > .05 ||
                percentile(trial, .90f) > 1.04 * percentile(base, .90f) ||
                percentile(trialDark, .5f) > percentile(dark, .5f))
                return;
            float ratio = percentile(trial, .5f) / std::max(1e-8f, percentile(base, .5f));
            if (ratio < 1) {
                m.exposure = coeff;
                m.exposureGain = ratio < .98f ? 1 : .5f;
            }
        } else
            for (auto &s : m.samples)
                if (tile(s.pt) == fold) {
                    auto d = residual(s);
                    auto b = features(s.pt);
                    base.push_back(norm(d));
                    trial.push_back(norm(d - coeff.t() * b));
                    if (b[0] < 0) {
                        dark.push_back(base.back());
                        trialDark.push_back(trial.back());
                    }
                }
    }
}
static Path home;
void setHome(Path p) { home = std::move(p); }
Path dataFile(const char *s) { return home / s; }
void validateTime(const Capture &c) {
    if (c.when.empty())
        return;
    auto s = c.when;
    if (s.back() == 'Z')
        s = s.substr(0, s.size() - 1) + "+00:00";
    auto error = []() { throw std::runtime_error("time"); };
    if (s.size() < 25 || s.size() > 40)
        error();
    auto zone = s.size() - 6;
    if (s[4] != '-' || s[7] != '-' || (s[10] != 'T' && s[10] != ' ') || s[13] != ':' ||
        s[16] != ':' || (s[zone] != '+' && s[zone] != '-') || s[zone + 3] != ':')
        error();
    if (zone > 19 && (s[19] != '.' || zone == 20 || s.find_first_not_of("0123456789", 20) != zone))
        error();
    auto part = [&](size_t i, int n = 2) {
        int v = 0;
        while (n--) {
            char t = s.at(i++);
            if (t < '0' || t > '9')
                error();
            v = v * 10 + t - '0';
        }
        return v;
    };
    int year = part(0, 4), mon = part(5), day = part(8);
    int lengths[] = {0,  31, 28 + (year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)),
                     31, 30, 31,
                     30, 31, 31,
                     30, 31, 30,
                     31};
    if (year < 1 || mon < 1 || mon > 12 || day < 1 || day > lengths[mon] || part(11) > 23 ||
        part(14) > 59 || part(17) > 59 || part(zone + 1) > 23 || part(zone + 4) > 59)
        error();
}
struct Observer {
    Vec3d position, normal;
    Matx33d axes;
};

static double epoch(const Capture &c) {
    validateTime(c);
    if (c.when.empty() || !std::isfinite(c.elevation) ||
        !(std::abs(c.lat) <= 90 && std::abs(c.lon) <= 180))
        throw std::runtime_error("time");
    auto s = c.when;
    if (s.back() == 'Z')
        s = s.substr(0, s.size() - 1) + "+00:00";
    auto num = [&](int i) { return std::stoi(s.substr(i, 2)); };
    std::tm tm{};
    tm.tm_year = std::stoi(s.substr(0, 4)) - 1900;
    tm.tm_mon = num(5) - 1;
    tm.tm_mday = num(8);
    tm.tm_hour = num(11);
    tm.tm_min = num(14);
    tm.tm_sec = num(17);
    auto z = s.size() - 6;
    int zone = (num(z + 1) * 60 + num(z + 4)) * (s[z] == '-' ? -1 : 1);
    double fraction = z > 19 ? std::stod("0" + s.substr(19, std::min<size_t>(7, z - 19))) : 0.;
#ifdef _WIN32
    auto epoch = _mkgmtime(&tm);
#else
    auto epoch = timegm(&tm);
#endif
    double days = (epoch + fraction - zone * 60. - 946684800.) / 86400.;
    if (days < 0 || days >= 18628)
        throw std::runtime_error("time");
    return days;
}

template <int N> static std::array<double, N> interpolateTable(double days) {
    static const auto table = []() {
        vector<float> t(37265 * N);
        auto bytes = read(dataFile(N == 12 ? "geometry.dat" : "sun.dat"), 3000000);
        uLongf length = t.size() * sizeof(float);
        if (uncompress(reinterpret_cast<Bytef *>(t.data()), &length, bytes.data(), bytes.size()) !=
                Z_OK ||
            length != t.size() * sizeof(float))
            throw std::runtime_error("atlas");
        return t;
    }();
    int i = int(2 * days);
    std::array<double, N> v{};
    for (int k = -3; k <= 4; k++) {
        double w = 1;
        for (int j = -3; j <= 4; j++)
            if (j != k)
                w *= (days * 2 - i - j) / (k - j);
        for (int j = 0; j < N; j++)
            v[j] += w * table[(i + k + 4) * N + j];
    }
    return v;
}

Vec3d sunlight(const Capture &c) {
    auto sun = interpolateTable<3>(epoch(c));
    return normalize(Vec3d(sun.data()));
}

static Observer observer(const Capture &c) {
    double days = epoch(c);
    auto v = interpolateTable<12>(days);
    double b = c.lat * CV_PI / 180, l = c.lon * CV_PI / 180 + 2 * CV_PI * std::fmod(days, 1.);
    double e2 = 1 - std::pow(6356.7519 / 6378.1366, 2),
           n = 6378.1366 / std::sqrt(1 - e2 * std::pow(std::sin(b), 2));
    Vec3d normal(std::cos(l) * std::cos(b), std::sin(l) * std::cos(b), std::sin(b));
    Matx33d axes(v.data() + 3);
    Vec3d site = normal * (n + c.elevation / 1000);
    site[2] -= e2 * n * normal[2];
    return {Vec3d(v.data()) + axes * site, normal, axes};
}

Viewpoint ephemeris(const Capture &c) {
    auto p = observer(c).position;
    double dist = norm(p);
    return Vec3d(std::atan2(p[1], p[0]), std::asin(p[2] / dist), 2 * std::asin(1737.4 / dist)) *
           (180 / CV_PI);
}

std::optional<double> skyRoll(const Capture &c, bool zenith) {
    auto o = observer(c);
    Vec3d u = normalize(o.position), right = normalize(Vec3d(0, 0, 1).cross(u)),
          up = u.cross(right);
    auto target = o.axes * (zenith ? o.normal : Vec3d(0, 0, 1));
    double x = target.dot(right), y = target.dot(up);
    if (std::hypot(x, y) < 1e-5)
        return {};
    return -std::atan2(x, y);
}
Plan plan(const Frame &f) {
    double angle = f.rotation * CV_PI / 180;
    bool mirror = false;
    auto p = f.savedPose.value_or(f.image->model.pose);
    if (f.orient && f.image->model.matches >= 12 && (f.orient < 3 || !f.capture.when.empty())) {
        mirror = p(0, 0) * p(1, 1) - p(0, 1) * p(1, 0) < 0;
        angle += std::atan2(mirror ? -p(0, 1) : p(0, 1), p(1, 1));
        if (f.orient == 2)
            angle += CV_PI;
        if (f.orient >= 3) {
            auto roll = skyRoll(f.capture, f.orient == 3);
            if (roll)
                angle += *roll;
            else {
                angle = f.rotation * CV_PI / 180;
                mirror = false;
            }
        }
    }
    double c = std::cos(angle), s = std::sin(angle), a = f.flipX ? -1 : 1, b = f.flipY ? -1 : 1,
           d = mirror ? -1 : 1;
    return {Matx22d(c * a * d, -s * a, s * b * d, c * b)};
}
Size Plan::size(Size s) const {
    auto len = [&](int i) {
        return int(
            std::ceil(std::abs(matrix(i, 0)) * s.width + std::abs(matrix(i, 1)) * s.height - 1e-8));
    };
    return {len(0), len(1)};
}
Point2f Plan::map(Point2f p, Size s, bool inverse) const {
    auto center = [](Size sz) { return Vec2d((sz.width - 1) * .5, (sz.height - 1) * .5); };
    Vec2d x(p.x, p.y);
    auto a = center(s), b = center(size(s));
    auto t = inverse ? matrix.t() * (x - b) + a : matrix * (x - a) + b;
    return Point2f(t[0], t[1]);
}
Mat Plan::apply(const Mat &input, bool label) const {
    if (norm(matrix - Matx22d::eye()) < 1e-10)
        return input;
    auto dst = size(input.size());
    if (int64_t(dst.width) * dst.height > 200000000)
        throw std::runtime_error("size");
    Mat result;
    if (std::min(std::abs(matrix(0, 0)), std::abs(matrix(0, 1))) < 1e-10) {
        if (std::abs(matrix(0, 0)) < .5)
            transpose(input, result);
        else
            result = input.clone();
        bool x = matrix(0, 0) + matrix(0, 1) < 0, y = matrix(1, 0) + matrix(1, 1) < 0;
        if (x || y)
            flip(result, result, x ? (y ? -1 : 1) : 0);
    } else {
        auto d = map({}, input.size());
        warpAffine(input, result,
                   Matx23d(matrix(0, 0), matrix(0, 1), d.x, matrix(1, 0), matrix(1, 1), d.y), dst,
                   label ? INTER_NEAREST : INTER_CUBIC);
    }
    return result;
}
} // namespace mp
