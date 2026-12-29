#include "moon.hpp"
#include <opencv2/features.hpp>
#include <opencv2/imgproc.hpp>
#include <set>

namespace mp {
using namespace cv;
using std::vector;
namespace {
// Match small terrain features on similar angular scales. The atlas is
// immutable and the larger index is only built after normal matching failed.
struct Index {
    vector<KeyPoint> keys;
    Mat desc;
    Index(const Mat &gray, const Mat &mask, int limit) {
        Mat logY, low, texture;
        gray.convertTo(logY, CV_32F);
        cv::max(logY, 8.8, logY);
        cv::log(logY, logY);
        GaussianBlur(logY, low, Size(), 18);
        subtract(logY, low, logY);
        logY.convertTo(texture, CV_8U, 95, 127.5);
        SIFT::create(limit, 3, .012)->detectAndCompute(texture, mask, keys, desc);
        for (int i = 0; i < desc.rows; ++i) {
            Mat row = desc.row(i);
            row /= sum(row)[0] + 1e-6;
            cv::sqrt(row, row); // RootSIFT
        }
    }
};

struct Hit {
    Point2f pixel, atlas;
    float ratio;
};

double correlation(const Mat &a, const Mat &b, const Mat &mask = {}) {
    if (!mask.empty() && countNonZero(mask) < 20)
        return 0;
    Scalar x, y, sx, sy;
    meanStdDev(a, x, sx, mask);
    meanStdDev(b, y, sy, mask);
    if (sx[0] < 1e-5 || sy[0] < 1e-5)
        return 0;
    return (mean(a.mul(b), mask)[0] - x[0] * y[0]) / (sx[0] * sy[0]);
}

Mat band(const Mat &gray, double scale) {
    Mat logY, a, b;
    gray.convertTo(logY, CV_32F);
    cv::max(logY, 8.8, logY);
    cv::log(logY, logY);
    GaussianBlur(logY, a, Size(), std::max(.55, .85 * scale));
    GaussianBlur(logY, b, Size(), std::max(1., 3.5 * scale));
    return a - b;
}

// For a tiny field a one-pixel error on the atlas is several sensor pixels.
// Refine from a separate intensity grid, holding the ephemeris fixed when
// present. Always resample the initial band, never a previously warped image.
Point2d observed(const Registration &r, Point2d ll) {
    auto p = project(ll, r.view);
    return Point2d(r.transform * Vec3d(p.x, p.y, 1));
}

void refine(Registration &r, const Mat &gray, const Mat &valid, const Mat &atlas, const Mat &mask,
            const vector<Point2f> &src, const vector<Point2f> &dst, double scale) {
    const double radius = atlas.cols * .477, span = std::max(gray.cols, gray.rows);
    const double ratio = std::hypot(r.transform(0, 0), r.transform(0, 1)) / radius;
    if (ratio < 1 || ratio > 16)
        return;
    const Point2d center((gray.cols - 1) * .5, (gray.rows - 1) * .5);
    const Point2d origin((atlas.cols - 1) * .5, (atlas.rows - 1) * .5);
    Model model;
    model.pose = r.transform;
    model.registration = r;
    vector<Point2f> pixels, coords;
    vector<Point2d> terrain;
    int step = std::max(4, cvRound(std::sqrt(valid.total() / 1200.)));
    for (int y = step; y + step < gray.rows; y += step)
        for (int x = step; x + step < gray.cols; x += step) {
            if (!valid.at<uchar>(y, x))
                continue;
            auto ll = lunarCoordinate(model, Point(x, y));
            if (!ll)
                continue;
            double depth;
            auto xy = project(*ll, {}, &depth);
            if (depth < .24 || !mask.at<uchar>(Point(xy * radius + origin)))
                continue;
            terrain.push_back(*ll);
            pixels.emplace_back(x, y);
            coords.emplace_back(xy * radius + origin);
        }
    if (pixels.size() < 100)
        return;
    Mat signal = band(gray, ratio), target, source, gx, gy;
    remap(band(atlas, 1), target, Mat(coords), noArray(), INTER_LINEAR);
    remap(signal, source, Mat(pixels), noArray(), INTER_LINEAR);
    double score = correlation(source, target);
    if (score < .32)
        return;
    Sobel(signal, gx, CV_32F, 1, 0, 3, .125);
    Sobel(signal, gy, CV_32F, 0, 1, 3, .125);
    Scalar avg, sd;
    meanStdDev(target, avg, sd);
    target = (target - avg[0]) / sd[0];
    Registration fit = r;
    vector<Point2f> positions = pixels;
    for (int pass = 0; pass < 12; ++pass) {
        Mat dx, dy;
        remap(gx, dx, Mat(positions), noArray(), INTER_LINEAR);
        remap(gy, dy, Mat(positions), noArray(), INTER_LINEAR);
        meanStdDev(source, avg, sd);
        Mat a(int(pixels.size()), r.timed ? 4 : 6, CV_64F), b(int(pixels.size()), 1, CV_64F);
        for (int i = 0; i < a.rows; ++i) {
            auto p = observed(fit, terrain[i]), arm = (p - center) / span;
            Point2d grad(dx.at<float>(i), dy.at<float>(i));
            double e = sd[0] * target.at<float>(i) + avg[0] - source.at<float>(i);
            double w = std::min(1., sd[0] / (std::abs(e) + 1e-7));
            auto row = a.ptr<double>(i);
            row[0] = w * grad.x;
            row[1] = w * grad.y;
            row[2] = w * grad.dot(arm);
            row[3] = w * arm.cross(grad);
            for (int j = 4; j < a.cols; ++j) {
                auto other = fit;
                other.view[j - 4] += .01;
                row[j] = 100 * w * grad.dot(observed(other, terrain[i]) - p);
            }
            b.at<double>(i) = w * e;
        }
        Mat step;
        if (!solve(a, b, step, DECOMP_SVD) || !checkRange(step))
            break;
        auto v = step.ptr<double>();
        Registration next = fit;
        if (!r.timed) {
            for (int j = 0; j < 2; ++j)
                next.view[j] += v[j + 4];
            if (norm(next.view - r.view) > 3 || std::abs(next.view[0]) > 11 ||
                std::abs(next.view[1]) > 10)
                break;
        }
        Matx22d change(v[2] / span, -v[3] / span, v[3] / span, v[2] / span);
        next.transform += change * fit.transform;
        auto offset = Point2d(v[0], v[1]) - Point2d(change * Vec2d(center.x, center.y));
        next.transform(0, 2) += offset.x;
        next.transform(1, 2) += offset.y;
        for (size_t i = 0; i < terrain.size(); ++i)
            positions[i] = observed(next, terrain[i]);
        if (norm(Mat(pixels), Mat(positions), NORM_INF) > 2 * ratio)
            break;
        remap(signal, source, Mat(positions), noArray(), INTER_LINEAR);
        double quality = correlation(source, target);
        if (quality <= score + .0001)
            break;
        score = quality;
        fit = next;
    }
    vector<double> errors;
    for (size_t i = 0; i < src.size(); ++i) {
        Point2d ll = unproject((Point2d(dst[i]) - origin) / radius, {});
        if (norm(observed(r, ll) - Point2d(src[i])) <= 2.6 * ratio)
            errors.push_back(norm(observed(fit, ll) - Point2d(src[i])) / scale);
    }
    if (errors.size() < 5)
        return;
    std::sort(errors.begin(), errors.end());
    fit.medianPx = .5 * (errors[errors.size() / 2] + errors[(errors.size() - 1) / 2]);
    if (fit.medianPx <= 1.5 * ratio / scale)
        r = fit;
}
} // namespace

vector<Registration> detailCandidates(const Mat &gray, const Mat &valid, const Mat &atlas,
                                      const Mat &mask, const std::optional<Viewpoint> &geo,
                                      double scale) {
    vector<Registration> candidates;
    const int side = std::max(gray.rows, gray.cols);
    if (countNonZero(valid) < 4000 || std::min(gray.rows, gray.cols) < 80)
        return candidates;
    static const Index index(atlas, mask, 30000);
    BFMatcher matcher(NORM_L2);
    // Sample a canonical landscape pyramid, including the mask. Flipping a
    // downsampled nearest-neighbour mask would shift marginal features.
    Mat landscape = gray, regionMask = valid;
    bool portrait = gray.rows > gray.cols;
    if (portrait) {
        rotate(gray, landscape, ROTATE_90_COUNTERCLOCKWISE);
        rotate(valid, regionMask, ROTATE_90_COUNTERCLOCKWISE);
    }
    for (bool mirror : {false, true}) {
        vector<Hit> hits;
        Mat input, support;
        if (mirror) {
            flip(landscape, input, 1);
            flip(regionMask, support, 1);
        } else {
            input = landscape;
            support = regionMask;
        }
        for (int target : {480, 320, 240, 192, 152, 120, 96}) {
            if (target > side)
                continue;
            Mat image, region;
            const double factor = double(target) / side;
            resize(input, image, Size(), factor, factor, INTER_AREA);
            resize(support, region, image.size(), 0, 0, INTER_NEAREST);
            Index scene(image, region, 1600);
            if (scene.desc.empty())
                continue;
            vector<vector<DMatch>> matches;
            matcher.knnMatch(scene.desc, index.desc, matches, 2);
            for (auto &pair : matches) {
                if (pair.size() < 2 || pair[0].distance >= .96f * pair[1].distance)
                    continue;
                auto p = scene.keys[pair[0].queryIdx].pt;
                p.x = (p.x + .5f) * input.cols / image.cols - .5f;
                p.y = (p.y + .5f) * input.rows / image.rows - .5f;
                if (mirror)
                    p.x = input.cols - 1 - p.x;
                if (portrait)
                    p = {gray.cols - 1 - p.y, p.x};
                hits.push_back(
                    {p, index.keys[pair[0].trainIdx].pt, pair[0].distance / pair[1].distance});
            }
        }
        std::stable_sort(hits.begin(), hits.end(),
                         [](const Hit &a, const Hit &b) { return a.ratio < b.ratio; });
        // Multiple orientations and pyramid levels must not vote repeatedly.
        std::set<std::pair<int, int>> source, dest;
        vector<Point2f> pixels, reference;
        for (auto &hit : hits) {
            auto a = std::make_pair(cvRound(hit.pixel.x / 3), cvRound(hit.pixel.y / 3));
            auto b = std::make_pair(cvRound(hit.atlas.x), cvRound(hit.atlas.y));
            if (source.count(a) || dest.count(b))
                continue;
            source.insert(a);
            dest.insert(b);
            pixels.push_back(hit.pixel);
            reference.push_back(hit.atlas);
            if (pixels.size() == 120)
                break;
        }
        auto r = solveLocal(pixels, reference, mirror, geo, valid, scale, true);
        if (r.inliers) {
            refine(r, gray, valid, atlas, mask, pixels, reference, scale);
            candidates.push_back(r);
        }
    }
    return candidates;
}

// Feature matches only propose a location. Require the independently sampled
// fine texture in several parts of the frame as well as the coarse grid.
bool verifyDetail(Registration &r, const Mat &gray, const Mat &atlas, const vector<Point2f> &pixels,
                  const vector<Point2f> &reference) {
    double scale = std::hypot(r.transform(0, 0), r.transform(0, 1)) / (atlas.cols * .477);
    if (scale < .4 || scale > 16 || std::min(gray.rows, gray.cols) < 19 * scale ||
        pixels.size() < 100)
        return false;
    Mat u, v;
    remap(band(gray, scale), u, Mat(pixels), noArray(), INTER_LINEAR);
    remap(band(atlas, 1), v, Mat(reference), noArray(), INTER_LINEAR);
    // Limit the influence of isolated black crater floors and clipped rims.
    for (auto *samples : {&u, &v}) {
        vector<float> values(samples->begin<float>(), samples->end<float>());
        std::sort(values.begin(), values.end());
        auto trim = values.size() / 50;
        cv::max(*samples, values[trim], *samples);
        cv::min(*samples, values[values.size() - 1 - trim], *samples);
    }
    r.detailScore = correlation(u, v);
    if (r.detailScore < .56)
        return false;
    Mat quadrants(u.size(), CV_8U);
    Scalar mid = mean(Mat(pixels));
    for (size_t i = 0; i < pixels.size(); ++i)
        quadrants.at<uchar>(int(i)) = (pixels[i].x > mid[0]) + 2 * (pixels[i].y > mid[1]);
    int verified = 0;
    for (int q = 0; q < 4; ++q)
        verified += correlation(u, v, quadrants == q) > .4;
    return verified >= 3;
}
} // namespace mp
