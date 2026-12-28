#include "moon.hpp"
#include <opencv2/imgproc.hpp>
#include <opencv2/geometry.hpp>
#include <zlib.h>

namespace mp {
using namespace cv;
using std::vector;
namespace {
constexpr double rad = CV_PI / 180;
struct Arc {
    Point2d center;
    double radius, angle;
};
// The convex hull suppresses the terminator. Fit the outer limb robustly
// and require both appreciable curvature and an empty interior.
static std::optional<Arc> arcOf(const Mat &body, const Mat &gray) {
    Mat mask = body & (gray > 36);
    vector<Point> pts, hull;
    findNonZero(mask, pts);
    if (pts.size() < 650)
        return {};
    convexHull(pts, hull);
    if (hull.size() < 19)
        return {};
    auto mom = moments(mask, true);
    Point2d avg(mom.m10 / mom.m00, mom.m01 / mom.m00), c = avg;
    double r = 0;
    for (int k = 0; k < 4; k++) {
        Matx33d a = Matx33d::zeros();
        Vec3d b{};
        int n = 0;
        for (auto p : hull) {
            if (k && std::abs(norm(Point2d(p) - c) - r) > std::max(1.5, r * .008))
                continue;
            Point2d d = Point2d(p) - avg;
            Vec3d v(2 * d.x, 2 * d.y, 1);
            a += v * v.t();
            b += v * d.dot(d);
            ++n;
        }
        Vec3d ans;
        if (n < 18 || !solve(a, b, ans, DECOMP_CHOLESKY))
            return {};
        Point2d off(ans[0], ans[1]);
        c = avg + off;
        r = std::sqrt(std::max(0., off.dot(off) + ans[2]));
    }
    if (r < 72 || r > 1.1 * std::max(gray.rows, gray.cols) || norm(avg - c) < .55 * r ||
        pts.size() > .36 * CV_PI * r * r || contourArea(hull) < .66 * r * r)
        return {};
    int interior = 0;
    for (auto p : pts)
        interior += norm(Point2d(p) - c) < .52 * r;
    if (interior > .08 * pts.size())
        return {};
    return Arc{c, r, std::atan2(avg.y - c.y, avg.x - c.x)};
}
struct SamplePoint {
    double x, y, z;
    float detail;
    int sector;
};
struct Trial {
    double lon = 0, lat = 0, roll = 0;
    int side = 1, flip = 1;
    double score = -2;
};
struct Stats {
    double a = 0, b = 0, aa = 0, bb = 0, ab = 0;
    int n = 0;
    void add(double u, double v) {
        a += u;
        b += v;
        aa += u * u;
        bb += v * v;
        ab += u * v;
        ++n;
    }
    double correlation() const {
        if (n < 12 || n * bb - b * b < 1e-8 || n * aa - a * a < 1e-8)
            return -1;
        return (n * ab - a * b) / std::sqrt((n * aa - a * a) * (n * bb - b * b));
    }
};
// In the camera basis x points to the centre of the bright arc. Search
// east/west illumination and both handednesses independently of sky rotation.
static double score(const vector<SamplePoint> &points, const Trial &t, const Mat &map,
                    Stats *sectors = nullptr) {
    double a = std::cos(t.lon * rad), b = std::sin(t.lon * rad);
    double c = std::cos(t.lat * rad), d = std::sin(t.lat * rad);
    double e = std::cos(t.roll * rad), f = std::sin(t.roll * rad);
    Stats s;
    for (auto &p : points) {
        double x = t.side * (e * p.x - t.flip * f * p.y), y = f * p.x + t.flip * e * p.y;
        double front = c * p.z + d * y, east = a * x + b * front, down = c * y - d * p.z;
        double u = 4 * (std::asin(std::clamp(a * front - b * x, -1., 1.)) / rad + 14) - .5;
        double v = 4 * (std::atan2(down, t.side * east) / rad + 90) - .5;
        if (u < 0 || v < 0 || u >= 287 || v >= 719)
            continue;
        int i = int(u), j = int(v);
        u -= i;
        v -= j;
        auto q = map.ptr<float>(j + (t.side < 0 ? 0 : 720)) + i;
        double value = (1 - v) * ((1 - u) * q[0] + u * q[1]) + v * ((1 - u) * q[288] + u * q[289]);
        s.add(p.detail, value);
        if (sectors)
            sectors[p.sector].add(p.detail, value);
    }
    return s.n >= .92 * points.size() ? s.correlation() : -1;
}
static Mat strips() {
    auto packed = read(dataFile("crescent.dat"), 1024 * 1024);
    Mat raw(1440, 288, CV_8U), m;
    uLongf n = raw.total();
    if (uncompress(raw.data, &n, packed.data(), packed.size()) != Z_OK || n != raw.total())
        throw std::runtime_error("atlas");
    raw.convertTo(m, CV_32F, 1, -31.5);
    return m;
}
} // namespace
Registration solveCrescent(const Mat &gray, const Mat &body, const std::optional<Viewpoint> &geo) {
    auto limb = arcOf(body, gray);
    if (!limb)
        return {};
    auto [center, r, angle] = *limb;
    static const Mat map = strips();
    Mat coords(151, 51, CV_32FC2);
    for (int i = 0; i < coords.rows; ++i) {
        double theta = angle + (i - 75) * rad;
        for (int j = 0; j < coords.cols; ++j)
            coords.at<Point2f>(i, j) =
                center + Point2d(std::cos(theta), std::sin(theta)) * (r * std::cos((j + 4) * rad));
    }
    Mat src, ok, level, den, low, weight;
    remap(gray, src, coords, noArray(), INTER_LINEAR);
    remap(body, ok, coords, noArray(), INTER_NEAREST);
    ok &= src > 20;
    ok.convertTo(weight, CV_32F, 1. / 255.);
    src.convertTo(level, CV_32F);
    cv::log(level + 1, level);
    // The flux ratio of illumination to foreshortening is approximately
    // constant along lines of fixed z/x. Estimate the gradient from this
    // photo rather than imposing a phase angle or an exposure curve.
    Mat distance(level.size(), CV_32F);
    Mat massProfile = Mat::zeros(1, 92, CV_32F), profile = massProfile.clone();
    for (int i = 0; i < level.rows; i++)
        for (int j = 0; j < level.cols; j++) {
            double h = std::atan(std::tan((j + 4) * rad) / std::cos((i - 75) * rad)) / rad;
            distance.at<float>(i, j) = float(h);
            if (!ok.at<uchar>(i, j))
                continue;
            int k = cvRound(h);
            massProfile.at<float>(k)++;
            profile.at<float>(k) += level.at<float>(i, j);
        }
    GaussianBlur(profile, profile, Size(9, 1), 1.5);
    GaussianBlur(massProfile, massProfile, Size(9, 1), 1.5);
    profile /= massProfile + .00001;
    for (int i = 0; i < level.rows; i++)
        for (int j = 0; j < level.cols; j++) {
            float h = distance.at<float>(i, j);
            int k = int(h);
            level.at<float>(i, j) -=
                profile.at<float>(k) * (k + 1 - h) + profile.at<float>(k + 1) * (h - k);
        }
    GaussianBlur(level.mul(weight), low, Size(), 3.2);
    GaussianBlur(weight, den, Size(), 3.2);
    // Suppress fine-scale shadows and sensor noise without bleeding sky into the arc.
    Mat detail, mass;
    GaussianBlur(level.mul(weight), detail, Size(), .51);
    GaussianBlur(weight, mass, Size(), .51);
    detail = detail / (mass + .00001) - low / (den + .00001);
    vector<SamplePoint> grid, sparse, check;
    for (int i = 5; i < 146; i++)
        for (int j = 3; j < 44; j++) {
            if (!ok.at<uchar>(i, j) || den.at<float>(i, j) < .76)
                continue;
            double theta = (i - 75) * rad, h = (j + 4) * rad;
            SamplePoint p{std::cos(h) * std::cos(theta), std::cos(h) * std::sin(theta), std::sin(h),
                          std::clamp(detail.at<float>(i, j), -.42f, .42f), i / 15};
            if ((i / 5) % 3 == 1)
                check.push_back(p);
            else {
                grid.push_back(p);
                if (i % 2 == 0 && j % 2 == 1)
                    sparse.push_back(p);
            }
        }
    if (grid.size() < 260 || check.size() < 110 || sparse.size() < 40)
        return {};
    Mat coarse;
    GaussianBlur(map, coarse, Size(), 3.2);
    vector<Trial> trials;
    for (int side : {-1, 1})
        for (int flip : {-1, 1}) {
            Trial best;
            for (double lon = geo ? (*geo)[0] : -10; lon <= (geo ? (*geo)[0] : 10); lon += 2)
                for (double lat = geo ? (*geo)[1] : -8; lat <= (geo ? (*geo)[1] : 8); lat += 2)
                    for (int roll = -16; roll <= 16; roll += 2) {
                        Trial t{lon, lat, double(roll), side, flip};
                        t.score = score(sparse, t, coarse);
                        if (t.score > best.score)
                            best = t;
                    }
            trials.push_back(best);
        }
    for (auto &t : trials) {
        t.score = score(grid, t, map);
        for (double step : {1., .5, .25, .125}) {
            Trial seed = t;
            int k = geo ? 0 : 1;
            for (int i = -k; i <= k; i++)
                for (int j = -k; j <= k; j++)
                    for (int u = -1; u <= 1; u++) {
                        Trial q = seed;
                        q.lon += i * step;
                        q.lat += j * step;
                        q.roll += u * step;
                        if (!geo && (std::abs(q.lon) > 11 || std::abs(q.lat) > 10))
                            continue;
                        q.score = score(grid, q, map);
                        if (q.score > t.score)
                            t = q;
                    }
        }
    }
    std::sort(trials.begin(), trials.end(), [](auto &a, auto &b) { return a.score > b.score; });
    auto t = trials.front();
    Stats sectors[11];
    double test = score(check, t, map, sectors);
    int good = 0;
    for (auto &s : sectors)
        good += s.n >= 18 && s.correlation() > .2;
    if (t.score < .28 || test < .22 || t.score - trials[1].score < .075 || good < 3)
        return {};
    double a = std::cos(angle), b = std::sin(angle), e = std::cos(t.roll * rad),
           f = std::sin(t.roll * rad);
    Matx22d axes = Matx22d(a, -b, b, a) * Matx22d(t.side * e, f, -t.side * t.flip * f, t.flip * e);
    Registration reg;
    reg.transform =
        Matx23d(axes(0, 0) * r, axes(0, 1) * r, center.x, axes(1, 0) * r, axes(1, 1) * r, center.y);
    reg.view = geo.value_or(Viewpoint(t.lon, t.lat, .52));
    reg.timed = bool(geo);
    reg.inliers = int(check.size());
    reg.crescentScore = test;
    reg.arcSectors = good;
    return reg;
}
} // namespace mp
