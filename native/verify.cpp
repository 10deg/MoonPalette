#include "moon.hpp"
#include <opencv2/imgcodecs.hpp>
namespace mp {
// The fixtures are Python geometry.ephemeris results, including the two
// ends of the UTC interval and a nonzero elevation in the southern hemisphere.
void checkGeometry() {
    using namespace cv;
    Capture c{"", "", -22.1, 115.37, 2599};
    auto expect = [&](const char *when, Viewpoint value) {
        c.when = when;
        if (norm(ephemeris(c) - value) > 1e-9)
            throw std::runtime_error("observer");
    };
    expect("2000-01-01T00:00:00Z", {5.517050725460471, -6.999600244200674, .5044306172524841});
    expect("2050-12-31T23:59:59Z", {2.3032141361232026, 6.308152572239986, .500709286424745});
    expect("2026-05-31T22:00:01.123456+08:00",
           {.9071522070440318, 6.4377908744727215, .4966106648451993});
    for (auto t : {"2000-01-01T00:00:00+00:01", "2051-01-01T00:00:00Z", "2026-02-29T14:00:01Z"}) {
        c.when = t;
        try {
            ephemeris(c);
        } catch (const std::runtime_error &error) {
            if (std::string(error.what()) == "time")
                continue;
        }
        throw std::runtime_error("range");
    }
    Viewpoint view(-2.3, 6.4, .52);
    Mat valid(1000, 1000, CV_8U, Scalar(255));
    for (bool mirror : {false, true}) {
        std::vector<Point2f> pix, atlas;
        for (int y = -6; y <= 6; ++y)
            for (int x = -6; x <= 6; ++x) {
                Point2d p(x * .1, y * .1);
                auto ll = unproject(p, {}), q = project(ll, view);
                if (norm(unproject(q, view) - ll) > 1e-9)
                    throw std::runtime_error("projection");
                atlas.emplace_back(p * (1152 * .477) + Point2d(575.5, 575.5));
                double u = 420 * q.x - 144 * q.y;
                pix.emplace_back(500 + (mirror ? -u : u), 500 + 144 * q.x + 420 * q.y);
            }
        for (bool timed : {false, true}) {
            std::optional<Viewpoint> constraint;
            if (timed)
                constraint = view;
            auto full = solveDisc(pix, atlas, mirror, constraint, valid.size(), 1);
            if (full.inliers < 160 || norm(full.view - view) > .15 || full.medianPx > .2)
                throw std::runtime_error("disc");
            auto local = solveLocal(pix, atlas, mirror, constraint, valid, 1);
            if (local.inliers < 160 || norm(local.view - view) > .01 || local.medianPx > .01)
                throw std::runtime_error("local");
        }
    }
}

int checkHighlights(const Path &out) {
    Frame f;
    f.image = std::make_shared<Image>();
    auto &im = *f.image;
    im.linear = true;
    im.model.peak = .5f;
    im.raw.create(4, 8193, CV_16UC3);
    for (int x = 0; x < im.raw.cols; ++x) {
        double v = .375 + .625 * x / (im.raw.cols - 1.);
        for (int i = 0; i < 4; ++i)
            im.raw.at<cv::Vec3w>(i, x) = cv::Vec3d(v * (i == 1   ? 1.06
                                                        : i == 2 ? 1.16
                                                                 : 1),
                                                   v, v * (i == 1 || i == 2 ? .96 : 1)) *
                                         65535;
    }
    im.preview = decode(im.raw, true);
    f.alpha = im.alpha = cv::Mat(im.raw.size(), CV_32F, cv::Scalar(1));
    f.visited[0] = true;
    auto &c = f.edit();
    c.align = c.sky = false;
    c.sigma = 0;
    auto linear = develop(f, true, true);
    c.grade.tone[4] = 65;
    auto graded = develop(f, true, true);
    graded.row(3).copyTo(linear.row(3));
    save(out, encode(linear, Format::Png, 16), false);
    return 0;
}
// Exercise public processing paths, including the distinction between editing and viewing a disc.
int verify(const Path &home, const Path &file, const Path &out) {
    auto must = [](bool ok) {
        if (!ok)
            throw std::runtime_error("check");
    };
    Album a;
    a.frames.push_back(loadFrame(file, home, [](int k) { return k != -1 && k != 2; }));
    auto &f = a.current();
    must(f.edit().palette == (f.post || f.image->model.monochrome ? 0 : classicPalette));
    if (!f.post && !f.image->model.monochrome) {
        auto check = f;
        must(check.edit().balanceActive() && check.edit().moonTarget == 135 &&
             check.edit().highlightGuard && check.edit().highlightRelief == 1);
        auto saved = preset(check.edit(), false);
        check.edit().moonBalance = false;
        check.edit().moonTarget = 114;
        auto recovered = loadPreset(check.edit(), saved);
        must(recovered.balanceActive() && recovered.moonTarget == 135);
        check.edit() = recovered;
        auto baseline = develop(check, false);
        check.edit().moonTarget = 140;
        auto light = develop(check, false);
        check.edit().moonTarget = 114;
        auto dark = develop(check, false);
        auto mask = opacity(check, false, check.active);
        auto median = [&](const cv::Mat &image) {
            return MoonHistogram(image, mask).percentile(50);
        };
        must(median(light) >= median(baseline) && median(baseline) >= median(dark));
        if (file.filename() == L"demo.png" && check.image->raw.cols == 768) {
            must(median(light) == 140 && median(baseline) == 135 && median(dark) == 115);
            check.edit().moonTarget = 126;
            must(median(develop(check, false)) == 126);
            auto transparent = cv::imdecode(archive(a, Format::Png, 16, Scope::Merged, true),
                                            cv::IMREAD_UNCHANGED);
            must(transparent.type() == CV_16UC4);
            cv::Mat alpha;
            cv::extractChannel(transparent, alpha, 3);
            must(norm(alpha, opacity(f, true), cv::NORM_INF) == 0);
            check.edit().moonBalance = false;
            must(median(develop(check, false)) == 156);
            check.edit().moonBalance = true;
        }
        for (int mode : {0, 1, 2}) {
            auto skip = check;
            if (mode == 0)
                skip.edit().stretch = false;
            if (mode == 1)
                skip.edit().invert = 2;
            if (mode == 2)
                skip.mode(true);
            auto before = develop(skip, false);
            skip.edit().moonBalance = false;
            must(norm(before, develop(skip, false), cv::NORM_INF) == 0);
        }
        // Loading a preset pins its palette. Start the automatic palette test
        // from a fresh copy of the original document.
        check = f;
        check.mode(true);
        must(check.edit().palette == 0);
        check.mode(false);
        must(check.edit().palette == classicPalette);
        check.edit().choosePalette(0);
        must(loadPreset(check.edit(), saved).palette == classicPalette);
        auto standard = check;
        standard.edit().saturation = 0;
        check.edit().saturation = 0;
        check.resetPalette();
        must(norm(develop(check, false), develop(standard, false), cv::NORM_INF) == 0);
    }
    if (f.count() > 1) {
        f.select(1);
        f.edit().moonTarget = 140;
        f.edit().grade.tone[0] = -23;
        f.edit().choosePalette(2);
        f.select(2);
        f.edit().moonTarget = 114;
        f.edit().grade.tone[0] = 17;
        f.edit().choosePalette(3);
        f.select(1);
        must(f.edit().grade.tone[0] == -23);
        f.select(2);
        save(out / L"discs.zip", archive(a, Format::Png, 8, Scope::Each), false);
        save(out / L"merged.png", output(f, Format::Png, 8), false);
        f.rotation = 90;
        f.flipX = true;
    }
    auto bytes = report(a);
    save(out / L"report.json", bytes, false);
    auto restored = restore(a, bytes);
    must(!restored.useCGI && !restored.current().image->useCGI);
    // The fit is immutable under workspace history. Switching the reference
    // back must reproduce the original, including per-disc adjustments.
    if (!f.image->model.monochrome && f.count()) {
        auto before = develop(f, false);
        auto other = a;
        other.useCGI = true;
        calibrateGroup(other);
        must(other.current().image->useCGI && !f.image->useCGI);
        must(other.current().edit().palette == (f.count() > 1 ? 3 : 0));
        auto back = restore(other, bytes);
        must(!back.useCGI && norm(before, develop(back.current(), false), cv::NORM_INF) == 0);
        auto legacy = restore(a, report(other));
        must(legacy.useCGI && norm(develop(other.current(), false),
                                   develop(legacy.current(), false), cv::NORM_INF) == 0);
    }
    for (auto field : {f.image->fingerprint, std::string("data\": \"")}) {
        auto test = bytes;
        auto at = std::search(test.begin(), test.end(), field.begin(), field.end());
        must(at != test.end());
        at[field == f.image->fingerprint ? 0 : field.size()] = '!';
        bool rejected = false;
        try {
            restore(a, test);
        } catch (const std::exception &) {
            rejected = true;
        }
        must(rejected);
    }
    must(norm(f.alpha, restored.current().alpha, cv::NORM_INF) == 0 &&
         norm(f.labels, restored.current().labels, cv::NORM_INF) == 0);
    must(norm(develop(f, false), develop(restored.current(), false), cv::NORM_INF) == 0);
    auto &c = f.edit();
    if (f.count() > 1) {
        f.select(0);
        auto parked = restore(a, report(a));
        parked.current().select(1);
        must(parked.current().edit().grade.tone[0] == -23);
        must(parked.current().edit().moonTarget == 140);
        parked.current().select(2);
        must(parked.current().edit().moonTarget == 114);
        f.select(2);
    }
    save(out / (L"original." + extension(f, Format::Original)), output(f, Format::Original, 8),
         false);
    if (f.count() == 1) {
        f.mode(true);
        f.only = false;
        c.grade.tone = {15, -5, 20, -10, -5, 2};
        c.grade.mixer[0] = {92, 8, 0};
        c.grade.wheels[1] = {245, 9, 4};
        c.grade.hsl[0] = {5, 5, 2};
        c.grade.curves[1] = {{0, 0}, {110, 90}, {255, 255}};
        c.grade.regions = {5, -10, 6, 3};
        c.grade.balance[1] = {-4, 8, 3};
        c.grade.levels = {3, 1.1f, 246};
        auto look = preset(c, true);
        save(out / L"grade.json", look, false);
        c = loadPreset(c, look);
        save(out / L"grade.png", output(f, Format::Png, 16), false);
    }
    save(out / L"mask.png", output(f, Format::Mask, 16), false);
    save(out / L"cutout.tif", output(f, Format::Linear, 8, 0, true), false);
    save(out / L"result.jpg", output(f, Format::Jpeg, 8), false);
    auto legacy = out / L"from-desktop.json";
    if (std::filesystem::exists(legacy)) {
        auto restored = restore(a, read(legacy, 67108864));
        save(out / L"roundtrip.json", report(restored), false);
    }
    return 0;
}
} // namespace mp
