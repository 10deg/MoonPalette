#include "moon.hpp"
#include <opencv2/imgproc.hpp>

namespace mp {
using namespace cv;
namespace {
struct EdgeSample {
    Vec2d detail;
    double difference;
    int fold;
};
Mat smooth(const Mat &plane, float radius) {
    Mat out;
    GaussianBlur(plane, out, Size(), radius, radius, BORDER_REFLECT_101 | BORDER_ISOLATED);
    return out;
}
// Fit a relative point spread function with unit DC gain. A signed
// combination allows the band to be either sharper or softer than the guide.
bool estimate(const std::vector<EdgeSample> &samples, int held, Vec2d &weights) {
    weights = {};
    for (int pass = 0; pass < 4; ++pass) {
        Matx22d normal = Matx22d::eye() * (samples.size() * 1.e-6);
        Vec2d rhs{};
        for (auto &s : samples) {
            if (s.fold == held)
                continue;
            double error = std::abs(s.difference - s.detail.dot(weights));
            double w = pass ? std::min(1., .004 / (error + 1.e-9)) : 1.;
            normal += (s.detail * s.detail.t()) * w;
            rhs += s.detail * (s.difference * w);
        }
        if (!solve(normal, rhs, weights, DECOMP_CHOLESKY))
            return false;
    }
    return norm(weights) < .75 && std::abs(weights[0] + weights[1]) < .65;
}
} // namespace

BandResponse fitBandResponse(const Mat &reference, const Mat &band, const Mat &valid, float radius) {
    CV_Assert(reference.type() == CV_32F && band.type() == CV_32F && valid.type() == CV_8U &&
              reference.size() == band.size() && valid.size() == band.size() && radius > 0);
    if (countNonZero(valid) < 4096)
        return {};
    // Remove local colour and band exposure before measuring edge residuals.
    // Use the same high pass on the predictors to avoid learning the colour
    // difference between broad surface features as an optical effect.
    const float window = 4 * radius;
    Mat base = smooth(reference, window), other = smooth(band, window);
    Mat near = smooth(reference, radius), far = smooth(reference, 2 * radius);
    Mat lowNear = smooth(reference, std::hypot(window, radius));
    Mat lowFar = smooth(reference, std::hypot(window, 2 * radius));
    int margin = cvCeil(2 * radius), block = std::max(32, margin * 12);
    Mat safe;
    erode(valid, safe, Mat::ones(2 * margin + 1, 2 * margin + 1, CV_8U));
    std::vector<EdgeSample> edges;
    for (int y = margin; y < band.rows - margin; y += 3)
        for (int x = margin; x < band.cols - margin; x += 3) {
            Point p(x, y);
            if (!safe.at<uchar>(p))
                continue;
            float g = reference.at<float>(p), low = base.at<float>(p);
            if (g < 1.e-6f || low < 1.e-6f || other.at<float>(p) < 1.e-6f)
                continue;
            double ratio = band.at<float>(p) * low / (g * other.at<float>(p)) - 1.;
            Vec2d detail(near.at<float>(p) / g - lowNear.at<float>(p) / low,
                         far.at<float>(p) / g - lowFar.at<float>(p) / low);
            double energy = detail.dot(detail);
            if (std::abs(ratio) < .15 && energy > .0001 && energy < .16)
                edges.push_back({detail, ratio, (x / block + 2 * (y / block)) % 4});
        }
    if (edges.size() < 600)
        return {};
    Vec2d weights;
    double before = 0, after = 0;
    for (int hold = 0; hold < 4; ++hold) {
        if (!estimate(edges, hold, weights))
            return {};
        int count = 0;
        double a = 0, b = 0;
        for (auto &e : edges)
            if (e.fold == hold) {
                ++count;
                double error = e.difference - e.detail.dot(weights);
                a += e.difference * e.difference;
                b += error * error;
            }
        if (count < 80 || b >= .94 * a)
            return {};
        before += a;
        after += b;
    }
    if (before < edges.size() * 1.e-6 || after > .77 * before || !estimate(edges, -1, weights))
        return {};
    return {V2(weights), float(std::sqrt(before / edges.size())),
            float(std::sqrt(after / edges.size()))};
}

void correctBand(const Mat &reference, Mat &band, const BandResponse &fit, float radius) {
    if (!fit.active())
        return;
    CV_Assert(reference.type() == CV_32F && band.type() == CV_32F && reference.size() == band.size()
              && radius > 0 && reference.data != band.data);
    Mat near = smooth(reference, radius), far = smooth(reference, 2 * radius);
    band.forEach<float>([&](float &v, const int *p) {
        float g = reference.at<float>(p);
        if (g <= 1.e-6f)
            return;
        float delta = fit.weights.dot(V2(near.at<float>(p) - g, far.at<float>(p) - g));
        // Estimate the band/guide ratio at matching resolution. Limit the
        // correction around black shadows without changing the guide itself.
        v /= 1.f + std::clamp(delta / g, -.15f, .15f);
    });
}
} // namespace mp
