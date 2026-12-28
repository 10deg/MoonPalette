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
bool solveRows(const vector<Row> &rows, int hold, bool spatial, SpectralFit &coef) {
    vector<float> axis[4];
    for (auto &r : rows)
        if (r.fold != hold)
            for (int k = 0; k < 2; k++) {
                axis[k].push_back(r.x[k]);
                axis[k + 2].push_back(r.y[k]);
            }
    int n = int(axis[0].size()), cols = spatial ? 11 : 3;
    if (n < 300)
        return false;
    Mat prior = Mat::zeros(cols, 2, CV_64F);
    auto width = [&](int k) { return .5 * (quant(axis[k], .9) - quant(axis[k], .1)); };
    for (int k = 0; k < 2; ++k)
        prior.at<double>(k, k) = std::clamp(width(k + 2) / std::max(.012, width(k)), .25, 2.5);
    vector<double> weights(rows.size(), 1);
    for (int pass = 0; pass < 6; ++pass) {
        Mat lhs = Mat::zeros(cols, cols, CV_64F), rhs = Mat::zeros(cols, 2, CV_64F), result;
        for (int j = 0; j < cols; ++j) {
            double reg = n * (j < 2 ? .0012 * .0012 : j == 2 ? 0. : .0007);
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
    return determinant(linear) > 0 && s.at<float>(0) < 6 && s.at<float>(1) > .2 &&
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
        if (!solveRows(rows, k, false, a) || !solveRows(rows, k, true, b))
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
        solveRows(rows, -1, true, fit))
        m.spectral = fit;
}
} // namespace mp
