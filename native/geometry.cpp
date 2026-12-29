#include "moon.hpp"
#include <opencv2/geometry.hpp>
#include <opencv2/imgproc.hpp>
#include <map>
#include <numeric>

namespace mp {
using namespace cv;
using std::vector;
constexpr double rad = CV_PI / 180., atlasRadius = 1152 * .477;
static const Point2d atlasCenter(575.5, 575.5);

// Camera x points right, y down. A zero apparent diameter gives the
// orthographic projection used to construct the near-side atlas.
Point2d project(Point2d ll, Viewpoint view, double *depth) {
    const double l = (ll.x - view[0]) * rad, b = view[1] * rad, d = view[2] * rad * .5;
    const double north = std::sin(ll.y * rad), c = std::cos(ll.y * rad), front = c * std::cos(l);
    double z = north * std::sin(b) + front * std::cos(b);
    if (depth)
        *depth = z;
    double k = std::cos(d) / (1. - z * std::sin(d));
    return {k * c * std::sin(l), k * (std::sin(b) * front - std::cos(b) * north)};
}

Point2d unproject(Point2d p, Viewpoint view) {
    const double b = view[1] * rad, d = view[2] * rad * .5, r = norm(p);
    const double t = r * std::sin(d), k = std::cos(d);
    const double angle = std::asin(std::min(1., r / std::hypot(k, t))) - std::atan2(t, k);
    double f = std::sin(angle) / std::max(r, 1e-12);
    double east = p.x * f, north = -p.y * f, z = std::cos(angle);
    return {view[0] + std::atan2(east, z * std::cos(b) - north * std::sin(b)) / rad,
            std::asin(std::clamp(north * std::cos(b) + z * std::sin(b), -1., 1.)) / rad};
}

static Point2d applyPose(Matx23d m, Point2d xy) { return Point2d(m * Vec3d(xy.x, xy.y, 1)); }

Point2d lunarPixel(const Model &m, Point2d xy, double *depth) {
    double z = 1;
    if (m.registration.inliers)
        xy = project(unproject(xy, {}), m.registration.view, &z);
    if (depth)
        *depth = z;
    return applyPose(m.pose, xy);
}

std::optional<Point2d> lunarCoordinate(const Model &m, Point2d pixel) {
    if (!m.registration.inliers)
        return {};
    Matx23d inverse;
    invertAffineTransform(m.pose, inverse);
    auto p = applyPose(inverse, pixel);
    if (p.dot(p) > 1.)
        return {};
    return unproject(p, m.registration.view);
}

const vector<Point2d> &samplingGrid() {
    static const auto grid = [] {
        vector<Point2d> samples;
        for (int i = 0; i < 80; i++)
            for (int j = 0; j < 80; j++) {
                Point2d p(-.95 + .024 * i, -.95 + .024 * j);
                if (p.dot(p) < .92 * .92)
                    samples.push_back(p);
            }
        return samples;
    }();
    return grid;
}

static double median(vector<double> v) {
    std::sort(v.begin(), v.end());
    return (v[v.size() / 2] + v[(v.size() - 1) / 2]) * .5;
}

// Estimate the sight line as the cross product of two orthographic camera
// rows. Depth spread is necessary to separate libration from translation.
static std::optional<Viewpoint> estimateView(const vector<Point2d> &xy,
                                             const vector<Point2d> &pix) {
    if (xy.size() < 40)
        return {};
    Mat design(int(xy.size()), 4, CV_64F), target(int(xy.size()), 2, CV_64F), rows;
    for (int i = 0; i < design.rows; i++) {
        auto p = xy[i];
        double *v = design.ptr<double>(i);
        v[0] = p.x;
        v[1] = p.y;
        v[2] = std::sqrt(std::max(0., 1. - p.dot(p)));
        v[3] = 1.;
        target.at<double>(i, 0) = pix[i].x;
        target.at<double>(i, 1) = pix[i].y;
    }
    vector<double> errors(xy.size());
    double gate = 1;
    for (int pass = 0; pass < 6; pass++) {
        Mat a, b;
        double lo = 1., hi = 0.;
        for (int i = 0; i < design.rows; i++)
            if (errors[i] < gate) {
                a.push_back(design.row(i));
                b.push_back(target.row(i));
                lo = std::min(lo, design.at<double>(i, 2));
                hi = std::max(hi, design.at<double>(i, 2));
            }
        if (a.rows < 30 || hi - lo < .22 || !solve(a, b, rows, DECOMP_SVD))
            return {};
        Mat residual = design * rows - target;
        for (int i = 0; i < design.rows; i++)
            errors[i] = std::hypot(residual.at<double>(i, 0), residual.at<double>(i, 1));
        gate = std::max(2., 2.8 * median(errors));
    }
    auto axis = [&](int j) {
        return Vec3d(rows.at<double>(0, j), rows.at<double>(1, j), rows.at<double>(2, j));
    };
    Vec3d v = axis(0).cross(axis(1));
    if (std::abs(v[2]) < 1)
        return {};
    v *= (v[2] > 0 ? 1. : -1.) / norm(v);
    double l = std::atan2(v[0], v[2]) / rad, b = -std::asin(v[1]) / rad;
    if (!(std::abs(l) <= 11 && std::abs(b) <= 10))
        return {};
    return Viewpoint(l, b, .52);
}

Registration solveDisc(const vector<Point2f> &pixels, const vector<Point2f> &atlas, bool mirror,
                       const std::optional<Viewpoint> &geo, Size size, double scale) {
    std::map<std::pair<int, int>, size_t> unique;
    for (size_t i = 0; i < pixels.size(); i++)
        unique.emplace(std::make_pair(cvRound(pixels[i].x), cvRound(pixels[i].y)), i);
    if (unique.size() < 16)
        return {};
    vector<Point2d> xy, pix;
    for (auto &entry : unique) {
        size_t i = entry.second;
        xy.push_back((Point2d(atlas[i]) - atlasCenter) / atlasRadius);
        pix.emplace_back(pixels[i]);
    }
    auto view = geo ? geo : estimateView(xy, pix);
    if (!view)
        return {};
    for (auto &p : xy) {
        p = project(unproject(p, {}), *view);
        if (mirror)
            p.x = -p.x;
    }
    Mat inliers;
    auto a = estimateAffinePartial2D(
        xy, pix, inliers, RANSAC, std::max(1.5, std::max(size.width, size.height) * .0026), 5000);
    if (a.empty() || countNonZero(inliers) < std::max(16., .3 * pix.size()))
        return {};
    Matx23d m = a;
    vector<Point2f> pts, hull;
    vector<double> errors;
    for (int i = 0; i < int(pix.size()); i++)
        if (inliers.at<uchar>(i)) {
            pts.emplace_back(xy[i]);
            errors.push_back(norm(applyPose(m, xy[i]) - pix[i]));
        }
    convexHull(pts, hull);
    if (contourArea(hull) < .12)
        return {};
    if (mirror) {
        m(0, 0) *= -1;
        m(1, 0) *= -1;
    }
    return {*view, m, int(pts.size()), median(errors) / scale, bool(geo)};
}
// Variable projection for cropped views. At each trial libration eliminate
// the four linear similarity parameters before updating longitude/latitude.
Registration solveLocal(const vector<Point2f> &pixels, const vector<Point2f> &atlas, bool mirror,
                        const std::optional<Viewpoint> &geo, const Mat &valid, double scale,
                        bool sparse) {
    int n = int(pixels.size());
    const int minimum = sparse ? 5 : 9;
    if (n < (sparse ? minimum : 12))
        return {};
    vector<Point2d> ll, pix;
    for (int i = 0; i < n; ++i) {
        ll.push_back(unproject((Point2d(atlas[i]) - atlasCenter) / atlasRadius, {}));
        pix.emplace_back(mirror ? valid.cols - 1 - pixels[i].x : pixels[i].x, pixels[i].y);
    }
    Viewpoint view = geo.value_or(Viewpoint(0, 0, .52));
    Mat seed;
    Mat initial;
    if (sparse) {
        // Seed in the observation plane, avoiding the shear of limb terrain.
        auto trial = [&](Viewpoint sight) {
            vector<Point2d> projected;
            for (auto p : ll)
                projected.push_back(project(p, sight) * atlasRadius);
            Mat mask;
            Mat fit = estimateAffinePartial2D(pix, projected, mask, RANSAC, 2, 5000);
            if (!fit.empty() && (seed.empty() || countNonZero(mask) > countNonZero(seed))) {
                initial = fit;
                seed = mask;
                view = sight;
            }
        };
        trial(view);
        // At the limb even a few degrees of unknown libration cause enough
        // foreshortening to lose the seed. Refine the winning view below.
        if (!geo)
            for (int l : {0, -8, 8})
                for (int b : {-7, 0, 7})
                    if (l || b)
                        trial({double(l), double(b), .52});
    } else
        initial = estimateAffine2D(pix, atlas, seed, RANSAC, 2, 5000);
    if (initial.empty() || countNonZero(seed) < minimum || determinant(initial.colRange(0, 2)) <= 0)
        return {};
    Mat sv;
    SVD::compute(initial.colRange(0, 2), sv);
    if (sv.at<double>(0) > 2 * sv.at<double>(1))
        return {};
    vector<double> w(n);
    for (int i = 0; i < n; ++i)
        w[i] = seed.at<uchar>(i) != 0;
    Matx23d m;
    auto fit = [&](Viewpoint v, Matx23d &transform) {
        vector<Point2d> r;
        Point2d u{}, t{};
        double total = 0;
        for (int i = 0; i < n; ++i) {
            r.push_back(project(ll[i], v));
            total += w[i];
            u += w[i] * r[i];
            t += w[i] * pix[i];
        }
        if (total <= 1e-10)
            return vector<Point2d>{};
        u /= total;
        t /= total;
        double den = 0, a = 0, b = 0;
        for (int i = 0; i < n; ++i) {
            Point2d p = r[i] - u, q = pix[i] - t;
            den += w[i] * p.dot(p);
            a += w[i] * p.dot(q);
            b += w[i] * p.cross(q);
        }
        if (den < total * 1e-8)
            return vector<Point2d>{};
        a /= den;
        b /= den;
        transform = Matx23d(a, -b, t.x - a * u.x + b * u.y, b, a, t.y - b * u.x - a * u.y);
        for (int i = 0; i < n; ++i)
            r[i] = applyPose(transform, r[i]) - pix[i];
        return r;
    };
    for (int step = 0; step < 9; ++step) {
        auto r = fit(view, m);
        if (r.empty())
            return {};
        if (!geo) {
            Matx23d unused;
            auto x = fit(view + Viewpoint(.02, 0, 0), unused);
            auto y = fit(view + Viewpoint(0, .02, 0), unused);
            if (x.empty() || y.empty())
                return {};
            Matx22d h = .002 * Matx22d::eye();
            Vec2d rhs{};
            for (int i = 0; i < n; ++i) {
                auto a = (x[i] - r[i]) * 50., b = (y[i] - r[i]) * 50.;
                Matx22d j(a.x, b.x, a.y, b.y);
                h += w[i] * (j.t() * j);
                rhs -= w[i] * (j.t() * Vec2d(r[i]));
            }
            auto d = h.inv() * rhs;
            for (int k = 0; k < 2; ++k)
                view[k] = std::clamp(view[k] + std::clamp(d[k], -5., 5.), -11. + k, 11. - k);
            r = fit(view, m);
            if (r.empty())
                return {};
        }
        double gate =
            (step < 3 ? 4.5 : 2.6) * std::max(.01, std::hypot(m(0, 0), m(0, 1)) / atlasRadius);
        int keep = 0;
        for (int i = 0; i < n; ++i) {
            double z = std::max(0., 1. - r[i].dot(r[i]) / (gate * gate));
            w[i] = z * z;
            keep += z > 0;
        }
        if (keep < minimum)
            return {};
    }
    auto r = fit(view, m);
    double radius = std::hypot(m(0, 0), m(0, 1));
    if (r.empty() || radius <= .28 * std::min(valid.rows, valid.cols) ||
        radius >= 25 * std::max(valid.rows, valid.cols))
        return {};
    vector<double> err;
    vector<Point2f> pts, hull;
    for (int i = 0; i < n; ++i)
        if (w[i] > 0) {
            err.push_back(norm(r[i]));
            pts.push_back(pixels[i]);
        }
    if (pts.size() < (sparse ? double(minimum) : std::max(12., .2 * n)))
        return {};
    convexHull(pts, hull);
    if (contourArea(hull) < (sparse ? .025 : .08) * countNonZero(valid))
        return {};
    if (mirror) {
        for (int i = 0; i < 3; ++i)
            m(0, i) *= -1;
        m(0, 2) += valid.cols - 1;
    }
    return {view, m, int(pts.size()), median(err) / scale, bool(geo), true};
}
} // namespace mp
