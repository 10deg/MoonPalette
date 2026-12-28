#include "moon.hpp"
#include <opencv2/imgproc.hpp>
namespace mp {
using namespace cv;
using std::vector;

float interpolate(const Curve &c, float x) {
    auto slope = [&](int i) { return (c[i + 1][1] - c[i][1]) / (c[i + 1][0] - c[i][0]); };
    auto tangent = [&](int i) {
        if (!i)
            return slope(0);
        if (i == int(c.size()) - 1)
            return slope(i - 1);
        float a = slope(i - 1), b = slope(i);
        return a * b > 0 ? 2 * a * b / (a + b) : 0.f;
    };
    int i = 0;
    while (i + 2 < int(c.size()) && c[i + 1][0] <= x)
        ++i;
    float span = c[i + 1][0] - c[i][0], t = unit((x - c[i][0]) / span);
    return c[i][1] + (c[i + 1][1] - c[i][1]) * t * t * (3 - 2 * t) +
           span * t * (1 - t) * ((1 - t) * tangent(i) - t * tangent(i + 1));
}
V3 hsv(float h, float s, float v) {
    V3 rgb;
    for (int i = 0; i < 3; i++)
        rgb[i] = v * (1 - s + s * unit(std::abs(std::fmod(h / 60 + 6 - 2 * i, 6.f) - 3.f) - 1));
    return rgb;
}
static V3 weights(float y, float span) {
    V3 w;
    for (int i = 0; i < 3; i++) {
        float d = (y - .12f - .38f * i) / span;
        w[i] = std::exp(-.5f * d * d);
    }
    return w / (w[0] + w[1] + w[2]);
}
static void tint(Mat &img, const Grade &g) {
    vector<V3> lut(16385);
    V3 t[3];
    for (int i = 0; i < 3; i++) {
        auto w = g.wheels[i];
        V3 col = hsv(w[0], w[1] * .01f, 1);
        t[i] = col + V3::all(w[2] * .01f - col.dot(Y));
    }
    for (int i = 0; i <= 16384; i++) {
        float x = i / 16384.f;
        auto a = weights(x + g.pivot * .01f * x * (1 - x), .105f + g.blending * .0019f);
        auto b = weights(x, .19f);
        V3 delta{}, corr = g.balance[0];
        for (int j = 0; j < 3; j++) {
            delta += t[j] * a[j];
            corr += g.balance[j + 1] * b[j];
        }
        if (g.preserve)
            corr -= V3::all(corr.dot(Y));
        lut[i] = (delta * .25f + corr * .0024f) * (4 * x * (1 - x));
    }
    img.forEach<V3>([&](V3 &p, const int *) { p += lut[cvRound(unit(p.dot(Y)) * 16384)]; });
}
static void selective(Mat &img, const Grade &g) {
    Mat hls;
    cvtColor(img, hls, COLOR_RGB2HLS);
    constexpr int hues[] = {0, 30, 60, 120, 180, 240, 280, 325, 360};
    vector<V3> lut(3601);
    for (int i = 0, j = 0; i <= 3600; i++) {
        while (j < 7 && i >= hues[j + 1] * 10)
            ++j;
        float t = (i * .1f - hues[j]) / (hues[j + 1] - hues[j]);
        t = t * t * (3 - 2 * t);
        lut[i] = (g.hsl[j] * (1 - t) + g.hsl[(j + 1) % 8] * t) * .01f;
    }
    hls.forEach<V3>([&](V3 &p, const int *) {
        V3 d = lut[std::clamp(cvRound(p[0] * 10), 0, 3600)];
        p[0] = std::fmod(p[0] + 30 * d[0] + 360, 360.f);
        p[1] += d[2] * unit(p[2] * 8) * 1.4f * p[1] * (1 - p[1]);
        p[2] = unit(p[2] * (1 + d[1]));
    });
    cvtColor(hls, img, COLOR_HLS2RGB);
}
static float lookup(const vector<float> &lut, float v) {
    float x = unit(v) * 65535;
    int i = std::min(65534, int(x));
    return lut[i] + (lut[i + 1] - lut[i]) * (x - i);
}
void applyGrade(Mat &img, const Grade &g, const Mat &mask) {
    bool mix = g.mixer != identity, reg = g.regions != Grade{}.regions;
    bool tone =
        reg || g.tone != Grade{}.tone || g.levels != V3(0, 1, 255) || g.curves[0] != lineCurve;
    bool color = g.hsl != Grade{}.hsl,
         toning = g.wheels != Grade{}.wheels || g.balance != Grade{}.balance;
    bool separate = false;
    vector<float> lut[4];
    Curve regions = {{0, 0}, {32, 32}, {96, 96}, {159, 159}, {223, 223}, {255, 255}};
    for (int i = 0; i < 4; i++)
        regions[i + 1][1] += .28f * g.regions[3 - i];
    for (int i = 0; i < 4; i++) {
        if (i ? g.curves[i] == lineCurve : !tone)
            continue;
        if (i)
            separate = true;
        lut[i].resize(65536);
        for (int k = 0; k <= 65535; k++) {
            float x = display(k / 65535.f);
            if (!i) {
                auto [brightness, contrast, highlights, shadows, whites, blacks] = g.tone;
                const auto &l = g.levels;
                x = std::pow(unit((x * 255 - l[0]) / (l[2] - l[0])), 1 / l[1]);
                x += brightness / 105 * x * (1 - x);
                x += contrast / 110 * x * (1 - x) * (2 * x - 1);
                float m = x * x * (3 - 2 * x);
                x += (shadows * (1 - m) + highlights * m) / 130 * x * (1 - x);
                float lift = .0016f * whites * x * x * x * x;
                if (lift > 0)
                    lift *= (1 - x) / (1 - x + 1.25f * lift);
                x = unit(x + .0016f * blacks * std::pow(1 - x, 4) + lift);
                if (reg)
                    x = interpolate(regions, x * 255) / 255;
            }
            lut[i][k] = linearize(unit(interpolate(g.curves[i], x * 255) / 255));
        }
    }
    if (!(tone || mix || separate || color || toning))
        return;
    img.forEach<V3>([&](V3 &p, const int *pos) {
        if (!mask.empty() && !mask.at<ushort>(pos))
            return;
        if (mix) {
            V3 q = p;
            for (int j = 0; j < 3; j++)
                p[j] = unit(g.mixer[j].dot(q) * .01f);
        }
        if (tone) {
            float y = p.dot(Y), v = lookup(lut[0], y);
            float scale = v / std::max(y, 1e-8f);
            if (v > y)
                scale *= highlightScale(v, scale * (std::max({p[0], p[1], p[2]}) - y));
            for (float &x : p.val)
                x = unit(v + (x - y) * scale);
        }
        if (separate)
            for (int j = 0; j < 3; j++)
                if (!lut[j + 1].empty())
                    p[j] = lookup(lut[j + 1], p[j]);
        if (color || toning)
            for (float &x : p.val)
                x = display(x);
    });
    if (color)
        selective(img, g);
    if (toning)
        tint(img, g);
    if (color || toning)
        img.forEach<V3>([](V3 &p, const int *) {
            for (float &x : p.val)
                x = linearize(unit(x));
        });
}
} // namespace mp
