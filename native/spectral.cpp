#include "moon.hpp"
#include <opencv2/imgproc.hpp>
namespace mp {
using namespace cv;
using std::vector;
namespace {
struct Row {
    Vec<float, 11> x;
    V2 y;
    int fold;
};
float quant(vector<float> v, double p = .5) {
    auto k = v.begin() + int(p * (v.size() - 1));
    std::nth_element(v.begin(), k, v.end());
    return *k;
}
// Use the reference's own colour distribution as slope prior. Scale penalties
// with training size so a partial view cannot remove regularisation.
enum class Basis { Color, Spatial, Crescent };
bool solveRows(const vector<Row> &rows, int hold, Basis basis, SpectralFit &coef) {
    const bool phase = basis == Basis::Crescent;
    vector<float> axis[4];
    for (auto &r : rows)
        if (r.fold != hold)
            for (int k = 0; k < 2; k++) {
                axis[k].push_back(r.x[k]);
                axis[k + 2].push_back(r.y[k]);
            }
    int n = int(axis[0].size()), cols = phase ? 6 : basis == Basis::Spatial ? 11 : 3;
    if (n < 300)
        return false;
    Mat prior = Mat::zeros(cols, 2, CV_64F);
    auto width = [&](int k) { return .5 * (quant(axis[k], .9) - quant(axis[k], .1)); };
    for (int k = 0; k < 2; ++k)
        prior.at<double>(k, k) = phase ? 1. : std::clamp(width(k + 2) / std::max(.012, width(k)), .25, 2.5);
    vector<double> weights(rows.size(), 1);
    for (int pass = 0; pass < 6; ++pass) {
        Mat lhs = Mat::zeros(cols, cols, CV_64F), rhs = Mat::zeros(cols, 2, CV_64F), result;
        for (int j = 0; j < cols; ++j) {
            double reg = n * (j < 2 ? (phase ? .006 * .006 : .0012 * .0012)
                                    : j == 2 ? 0. : phase ? .0009 : .0007);
            lhs.at<double>(j, j) = reg;
            for (int k = 0; k < 2; ++k)
                rhs.at<double>(j, k) = reg * prior.at<double>(j, k);
        }
        for (size_t i = 0; i < rows.size(); ++i) {
            auto &r = rows[i];
            if (r.fold == hold)
                continue;
            for (int j = 0; j < cols; ++j) {
                double u = weights[i] * r.x[j];
                for (int k = 0; k < cols; ++k)
                    lhs.at<double>(j, k) += u * r.x[k];
                for (int k = 0; k < 2; ++k)
                    rhs.at<double>(j, k) += u * r.y[k];
            }
        }
        if (!solve(lhs, rhs, result, DECOMP_CHOLESKY) || !checkRange(result))
            return false;
        coef = SpectralFit::zeros();
        for (int j = 0; j < cols; ++j)
            for (int k = 0; k < 2; ++k)
                coef(j, k) = float(result.at<double>(j, k));
        vector<float> errors;
        for (auto &r : rows)
            if (r.fold != hold)
                errors.push_back(float(norm(coef.t() * r.x - r.y)));
        double cap = 1.6 * quant(errors) + 1e-6;
        size_t index = 0;
        for (size_t i = 0; i < rows.size(); ++i)
            if (rows[i].fold != hold)
                weights[i] = std::min(1., cap / (errors[index++] + 1e-6));
    }
    Matx22f linear(coef(0, 0), coef(1, 0), coef(0, 1), coef(1, 1));
    Mat s;
    SVD::compute(linear, s);
    return determinant(linear) > 0 && s.at<float>(0) < (phase ? 4. : 6.) &&
           s.at<float>(1) > (phase ? .3 : .2) &&
           norm(Mat(coef).rowRange(3, 11)) < .15;
}
} // namespace
void fitSpectral(Model &m, const Mat &clean) {
    if (m.samples.size() < 600)
        return;
    Mat level;
    GaussianBlur(luminance(clean), level, Size(),
                 std::max(1., std::max(clean.cols, clean.rows) / 360.));
    vector<Row> rows;
    for (auto &s : m.samples) {
        float x = 2.f * s.pt.x / clean.cols - 1, y = 2.f * s.pt.y / clean.rows - 1;
        float light = std::log(std::clamp(level.at<float>(s.pt) / m.peak, .09f, .9f) / .3f);
        int fold = (int(s.atlas.x / 132) + 2 * int(s.atlas.y / 132)) % 4;
        rows.push_back({spectralBasis(s.x - m.center, x, y, light), s.y, fold});
    }
    vector<float> global, trial;
    for (int k = 0; k < 4; k++) {
        SpectralFit a, b;
        if (!solveRows(rows, k, Basis::Color, a) || !solveRows(rows, k, Basis::Spatial, b))
            return;
        size_t start = trial.size();
        for (auto &r : rows)
            if (r.fold == k) {
                global.push_back(float(norm(a.t() * r.x - r.y)));
                trial.push_back(float(norm(b.t() * r.x - r.y)));
            }
        if (trial.size() - start < 50)
            return;
    }
    m.spatialBase = quant(global);
    m.spectralError = quant(trial);
    SpectralFit fit;
    if (m.spectralError < .95f * m.spatialBase && quant(trial, .9) < quant(global, .9) &&
        solveRows(rows, -1, Basis::Spatial, fit))
        m.spectral = fit;
}

// On a crescent, illumination can dominate the colour spread of an already
// enhanced photo. Fit only an affine drift and one log-light term. Require
// the actual camera ratios to predict terrain beyond those three terms alone.
void fitCrescentColor(Model &m, const Mat &clean, const Mat &atlas, const Mat &valid) {
    if (m.samples.size() < 500 || !m.response.colored() || m.response.validated)
        return;
    // Estimate illumination over a broad area. A crater wall is not an
    // exposure gradient. Keep this map fixed across zooms and export strips.
    double scale = 192. / std::max(clean.cols, clean.rows);
    Mat levels, low;
    resize(luminance(clean), low, Size(), scale, scale, INTER_AREA);
    GaussianBlur(low, low, Size(), 192. / 36);
    resize(low, levels, clean.size(), 0, 0, INTER_LINEAR);
    for (auto &s : m.samples)
        s.logLight = std::log(std::clamp(levels.at<float>(s.pt) / m.peak, .09f, .9f) / .3f);
    vector<float> simple, neutral, trend, trial;
    CrescentColor result;
    for (int hold : {0, 1, 2, 3, -1}) {
        auto part = hold < 0 ? m.response : colorSpread(m.samples, hold);
        if (!part.colored())
            return;
        vector<Row> rows;
        for (auto &s : m.samples) {
            V2 v = (s.x - part.center) * part.scale;
            rows.push_back({{v[0], v[1], 1, 2.f * s.pt.x / clean.cols - 1,
                             2.f * s.pt.y / clean.rows - 1, s.logLight, 0, 0, 0, 0, 0},
                            s.y, colorFold(s)});
        }
        SpectralFit fit;
        if (!solveRows(rows, hold, Basis::Crescent, fit))
            return;
        if (hold >= 0) {
            size_t start = trial.size();
            for (auto &r : rows) {
                if (r.fold == hold) {
                    simple.push_back(float(norm(V2(r.x[0], r.x[1]) + part.target - r.y)));
                    neutral.push_back(float(norm(part.target - r.y)));
                    trial.push_back(float(norm(fit.t() * r.x - r.y)));
                }
                r.x[0] = r.x[1] = 0;
            }
            if (trial.size() - start < 50 || !solveRows(rows, hold, Basis::Crescent, fit))
                return;
            for (auto &r : rows)
                if (r.fold == hold)
                    trend.push_back(float(norm(fit.t() * r.x - r.y)));
            continue;
        }
        result.baseline = quant(simple);
        result.error = quant(trial);
        if (result.error >= .85f * std::min({result.baseline, quant(neutral), quant(trend)}) ||
            quant(trial, .9) >= quant(simple, .9))
            return;
        result.matrix = Matx22f(fit(0, 0), fit(1, 0), fit(0, 1), fit(1, 1)) * part.scale;
        result.target = V2(fit(2, 0), fit(2, 1));
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 2; ++j)
                result.drift(i, j) = fit(i + 3, j);
        vector<Sample> predicted;
        for (auto &r : rows)
            predicted.push_back({fit.t() * r.x, r.y, {}, {}});
        auto measured = colorSpread(predicted, -1);
        if (measured.inputSpread < .6f * part.referenceSpread ||
            measured.inputSpread > 1.4f * part.referenceSpread)
            return;
        // The display reference is the whole near side's colour distribution,
        // never an individual reference pixel or another user's exposure.
        vector<Sample> disc;
        for (auto &p : samplingGrid()) {
            Point at = p * (1152 * .477) + Point2d(575.5, 575.5);
            if (valid.at<uchar>(at))
                disc.push_back({{}, atlas.at<V2>(at), {}, {}});
        }
        auto global = colorSpread(disc, -1);
        if (global.referenceSpread < .005f)
            return;
        result.pivot = measured.center;
        result.neutral = global.target;
        result.gain = std::clamp(global.referenceSpread / measured.inputSpread, 1.f, 1.8f);
    }
    result.light = low;
    m.response.crescent = result;
}

V2 CrescentColor::displayColor(V2 color) const {
    V2 v = (color - pivot) * gain;
    return neutral + v / std::sqrt(1.f + v.dot(v) / (.10f * .10f));
}

// Use the same coordinates as the inverse map of the renderer's 48x48 field.
V2 fieldAt(const Mat &field, Point p, Size size) {
    float x = p.x * float(field.cols) / size.width, y = p.y * float(field.rows) / size.height;
    int i = int(x), j = int(y);
    auto line = [&](int row) {
        auto q = field.ptr<V2>(row);
        return q[i] + (x - i) * (q[std::min(i + 1, field.cols - 1)] - q[i]);
    };
    return (1 - y + j) * line(j) + (y - j) * line(std::min(j + 1, field.rows - 1));
}

// Low-frequency offsets for partial views. Do not rotate colours or amplify
// an ill-conditioned channel. Only the photograph supplies local detail.
bool fitRegional(Model &m, Size size, bool weak, float displayGain) {
    if (m.samples.size() < 240)
        return false;
    auto fold = [&](Point p) {
        return (p.x * 10 / size.width + 2 * (p.y * 10 / size.height)) % 4;
    };
    constexpr int side = 48;
    // Use the same angular bandwidth in overlapping panels. On a very
    // narrow field cap it so the offset can still follow a broad gradient.
    double span = std::max(size.width, size.height);
    // When boosting weak colours, preserve the camera's original small-scale
    // variation. Only strengthen structure supported by neighbouring matches.
    const bool adapted = displayGain > 1;
    const float camera = 1 / displayGain;
    double radius = std::clamp((adapted ? .06 : .08) * std::hypot(m.pose(0, 0), m.pose(0, 1)),
                               (adapted ? .035 : .04) * span, .07 * span);
    const double sx = radius * side / size.width, sy = radius * side / size.height;
    vector<float> base, neutral, trial;
    for (int hold = 0; hold <= 4; ++hold) {
        if (hold == 4 &&
            (quant(trial) >= .9f * std::min(quant(neutral), quant(base)) ||
             quant(trial, .9) >= quant(base, .9) ||
             (adapted ? quant(trial) >= .98f * m.after || quant(trial, .9) >= m.regionalP90
                      : !weak && quant(trial) >= .9f * m.after)))
            return false;
        vector<float> x[2], y[2];
        for (auto &s : m.samples)
            if (fold(s.pt) != hold)
                for (int k = 0; k < 2; ++k) {
                    x[k].push_back(s.x[k]);
                    y[k].push_back(s.y[k]);
                }
        if (x[0].size() < 160)
            return false;
        V2 center(quant(x[0]), quant(x[1])), target(quant(y[0]), quant(y[1]));
        Mat votes = Mat::zeros(side, side, CV_32FC3);
        for (auto &s : m.samples) {
            if (fold(s.pt) == hold)
                continue;
            V2 d = (s.y - target) - camera * (s.x - center);
            float weight = float(std::min(1., .045 / std::max(1e-8, norm(d))));
            int i = std::min(side - 1, cvRound(double(s.pt.x) * side / size.width));
            int j = std::min(side - 1, cvRound(double(s.pt.y) * side / size.height));
            votes.at<V3>(j, i) += weight * V3(d[0], d[1], 1);
        }
        GaussianBlur(votes, votes, Size(), sx, sy, BORDER_CONSTANT);
        Mat field(side, side, CV_32FC2);
        for (int j = 0; j < side; ++j)
            for (int i = 0; i < side; ++i) {
                V3 v = votes.at<V3>(j, i);
                // Fade out in unsupported regions and cap extrapolation.
                double prior = (adapted ? 1 : 3) / (2 * CV_PI * sx * sy);
                V2 d = V2(v[0], v[1]) / (v[2] + float(prior));
                field.at<V2>(j, i) = d * std::min(1., .065 / std::max(1e-8, norm(d)));
            }
        if (hold == 4) {
            m.transform = Matx22f::eye() * camera;
            m.center = center;
            m.target = target;
            m.field = field;
            m.regionalBase = quant(base);
            m.regionalP90 = quant(trial, .9);
            m.after = quant(trial);
            return true;
        }
        // A held-out tile contributes neither to the centre nor to the field.
        size_t start = trial.size();
        for (auto &s : m.samples)
            if (fold(s.pt) == hold) {
                auto d = s.x - center;
                neutral.push_back(float(norm(target - s.y)));
                base.push_back(float(norm(target + .65f * d - s.y)));
                trial.push_back(float(norm(target + camera * d + fieldAt(field, s.pt, size) - s.y)));
            }
        if (trial.size() - start < 30)
            return false;
    }
    return false;
}
} // namespace mp
