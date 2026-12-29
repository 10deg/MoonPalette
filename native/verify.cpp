#include "moon.hpp"
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
namespace mp {
static void checkBandResponse() {
    using namespace cv;
    Mat guide(192, 256, CV_32F), valid(guide.size(), CV_8U, Scalar(255));
    guide.forEach<float>([](float &v, const int *p) {
        v = .36f + .08f * std::sin(.34f * p[0]) * std::cos(.22f * p[1]) +
            .06f * std::sin(.6f * p[0] + .33f * p[1]);
    });
    Mat original = guide.clone(), same = guide * .77f;
    if (fitBandResponse(guide, same, valid, 2).active())
        throw std::runtime_error("uniform band gain");
    // A genuine spectral step should survive correction on both sides.
    Mat soft;
    GaussianBlur(guide, soft, Size(), 2);
    Mat band = .72f * guide + .28f * soft;
    band.colRange(0, 128) *= .86f;
    band.colRange(128, 256) *= 1.12f;
    valid.colRange(102, 154).setTo(0);
    auto fit = fitBandResponse(guide, band, valid, 2);
    if (!fit.active() || fit.after >= .1f * fit.before ||
        fitBandResponse(guide, band, Mat::zeros(valid.size(), CV_8U), 2).active())
        throw std::runtime_error("band validation");
    correctBand(guide, band, fit, 2);
    Mat ratio = band / guide;
    if (norm(original, guide, NORM_INF) || norm(ratio.colRange(0, 128) - .86, NORM_INF) > .002 ||
        norm(ratio.colRange(128, 256) - 1.12, NORM_INF) > .002)
        throw std::runtime_error("band colour step");
    Aberration optics;
    optics.bands[1] = fit;
    Controls c;
    if (optics.enabled(c, false))
        throw std::runtime_error("legacy optics");
    c.resetAppearance();
    if (!optics.enabled(c, false) || optics.enabled(c, true))
        throw std::runtime_error("optics mode");
    c.align = false;
    if (optics.enabled(c, false))
        throw std::runtime_error("unaligned optics");
}

static void checkPhaseResponse() {
    using namespace cv;
    Model m;
    m.peak = 1;
    Mat clean(320, 320, CV_32FC3, Scalar::all(.4));
    for (int i = 0; i < 32; ++i)
        for (int j = 0; j < 32; ++j) {
            V2 ref(.021f * std::sin(.9f * i), .033f * std::cos(.85f * j));
            V2 cast(.004f * j, -.006f * i);
            m.samples.push_back({5 * ref + cast, ref, {10 * i, 10 * j}, {30.f * i, 30.f * j}});
        }
    Mat atlas(1152, 1152, CV_32FC2), valid(atlas.size(), CV_8U, Scalar(255));
    atlas.forEach<V2>([](V2 &color, const int *p) {
        color = V2((p[0] - 576) * .0001f, (p[1] - 576) * .0001f);
    });
    m.response = colorSpread(m.samples, -1);
    fitCrescentColor(m, clean, atlas, valid);
    Controls c;
    c.resetAppearance();
    c.spatial = true;
    auto phase = m.responseFor(c, false);
    if (!phase.crescent || !phase.validated || phase.error > .85f * phase.baseline)
        throw std::runtime_error("crescent calibration");
    auto biased = m;
    for (auto &sample : biased.samples) {
        float x = sample.pt.x / 320.f, y = sample.pt.y / 320.f;
        sample.y += V2(.02f * std::cos(x * 6), .02f * std::sin(y * 6));
    }
    if (!fitCrescentResidual(biased, clean.size()) ||
        biased.responseFor(c, false).crescent->residual.empty())
        throw std::runtime_error("crescent spatial residual");
    c.terrainColor = false;
    if (!biased.responseFor(c, false).crescent->residual.empty())
        throw std::runtime_error("legacy crescent residual");
    c.terrainColor = true;
    Frame f;
    f.image = std::make_shared<Image>();
    f.image->model = m;
    f.image->model.matches = 30;
    f.image->raw = f.image->preview = clean;
    f.edit() = c;
    auto portable = loadCalibration(calibration(f));
    if (norm(portable.target - m.response.target) > 1.e-6 ||
        norm(portable.transform - m.response.matrix) > 1.e-6)
        throw std::runtime_error("crescent export");
    c.phaseColor = false;
    if (m.responseFor(c, false).crescent || m.responseFor(c, false).validated)
        throw std::runtime_error("legacy crescent");
    c.phaseColor = true;
    c.gradient = 2;
    if (m.responseFor(c, false).crescent)
        throw std::runtime_error("disabled phase gradient");
    // A field with only a colour gradient has no identifying terrain signal.
    for (auto &s : m.samples)
        s.x = 2 * (s.x - 5 * s.y);
    m.response = colorSpread(m.samples, -1);
    fitCrescentColor(m, clean, atlas, valid);
    if (!m.response.colored() || m.response.crescent)
        throw std::runtime_error("gradient without terrain");
}

static void checkColorResponse() {
    using namespace cv;
    static_assert(lightIndex(0) == 0 && lightIndex(110) == 75 && lightIndex(135) == 100 &&
                  lightIndex(150) == 115);
    Model m;
    m.profile = "WAC2";
    m.fallback = true;
    // Weak native colour under a large uniform cast must remain unclassified.
    for (int y = 0; y < 24; ++y)
        for (int x = 0; x < 24; ++x) {
            V2 ref(.025f * std::sin(x * .77f), .032f * std::cos(y * .58f));
            m.samples.push_back({ref + V2(.32f, -.23f), ref, {x, y}, {x * 40.f, y * 40.f}});
        }
    if (fitColorResponse(m, {960, 960}).colored())
        throw std::runtime_error("uniform tint");
    for (auto &s : m.samples)
        s.x = V2(.32f, -.23f) + Matx22f(5, -2, 2, 5) * s.y;
    auto r = fitColorResponse(m, {960, 960});
    if (!r.colored() || !r.validated || r.error >= r.baseline || r.scale > .25f)
        throw std::runtime_error("enhanced colour");
    Controls c;
    c.resetAppearance();
    r.median = 175;
    if (r.stretchGain(.8f, c) >= 1)
        throw std::runtime_error("bright input");
    r.median = 90;
    if (r.stretchGain(.2f, c) > 1.8f)
        throw std::runtime_error("dark input");
    c.stretch = false;
    if (r.stretchGain(.2f, c) != 1)
        throw std::runtime_error("disabled stretch");
    m.response = r;
    c.invert = 2;
    if (m.responseFor(c, false).colored())
        throw std::runtime_error("negative adaptation");
    c.invert = 0;
    if (m.responseFor(c, true).colored() || !m.responseFor(c, false).colored())
        throw std::runtime_error("post adaptation");
    c.autoColor = false;
    if (m.responseFor(c, false).colored())
        throw std::runtime_error("disabled adaptation");
    for (auto &s : m.samples)
        s.atlas = {};
    if (fitColorResponse(m, {960, 960}).validated)
        throw std::runtime_error("unverified matrix");
}
static void checkRegionalFit() {
    using namespace cv;
    Model model;
    model.pose(0, 0) = 720;
    for (int y = 10; y < 600; y += 20)
        for (int x = 10; x < 800; x += 20) {
            V2 color(.014f * std::sin(x * .05f), .019f * std::cos(y * .08f));
            V2 drift(.03f * (x - 400) / 400, .04f * (y - 300) / 300);
            model.samples.push_back({color + drift, color, {x, y}, {}});
        }
    auto flat = model;
    for (auto &s : flat.samples)
        s.y = {};
    if (fitRegional(flat, {800, 600}, true) || !fitRegional(model, {800, 600}, true) ||
        !model.regional() || model.after >= .5f * model.regionalBase ||
        norm(fieldAt(model.field, {799, 599}, {800, 600})) > .06501)
        throw std::runtime_error("regional calibration");
    model.profile = "WAC2";
    for (auto &s : model.samples) {
        s.y = V2(.032f * std::sin(.014f * s.pt.x), .037f * std::cos(.014f * s.pt.y));
        s.x = .24f * s.y + .2f * (s.x - s.y);
    }
    if (!fitRegional(model, {800, 600}, true))
        throw std::runtime_error("weak regional calibration");
    auto r = fitColorResponse(model, {800, 600});
    auto weak = r.enhance(V2(.01f, 0)), strong = r.enhance(V2(.3f, 0));
    if (r.localGain < 1.5f || weak[0] < .015f || weak[1] || strong[0] <= weak[0] ||
        strong[0] > .10f || strong[1])
        throw std::runtime_error("regional color range");
}

// The fixtures are Python geometry.ephemeris results, including the two
// ends of the UTC interval and a nonzero elevation in the southern hemisphere.
void checkGeometry() {
    using namespace cv;
    checkBandResponse();
    checkPhaseResponse();
    checkRegionalFit();
    checkColorResponse();
    Capture c{"", "", -22.1, 115.37, 2599};
    if (!eclipsePossible(c) || !eclipsePossible({"2026-08-28T04:14:00Z", ""}) ||
        eclipsePossible({"2026-07-25T22:14:00+08:00", ""}))
        throw std::runtime_error("shadow geometry");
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
            std::vector<Point2f> crop, reference;
            for (int i : {56, 58, 60, 82, 84, 86, 108, 110, 112}) {
                crop.push_back((pix[i] - Point2f(500, 500)) * 4 + Point2f(500, 500));
                reference.push_back(atlas[i]);
            }
            auto detail = solveLocal(crop, reference, mirror, constraint, valid, 1, true);
            if (detail.inliers != 9 || norm(detail.view - view) > .05 || detail.medianPx > .05)
                throw std::runtime_error("detail geometry");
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
    {
        auto edited = a;
        auto &fr = edited.current();
        auto src = fr.image->raw.size();
        fr.rotation = 27;
        fr.flipX = true;
        auto canvas = plan(fr).canvas(src);
        cv::Rect selection(canvas.width / 7, canvas.height / 8, canvas.width / 2, canvas.height / 2);
        fr.crop = cropFraction(selection, canvas);
        auto view = plan(fr);
        auto back = restore(a, report(edited));
        must(plan(back.current()).region(src) == selection);
        must(restore(edited, report(a)).current().crop == fullCrop);
        auto p = cv::Point2f(src.width * .35f, src.height * .52f);
        must(cv::norm(view.map(view.map(p, src), src, true) - p) < .01);
        auto clean = suggestedCrop(fr, true);
        view.crop = fullCrop;
        for (int x : {clean.x, clean.br().x - 1})
            for (int y : {clean.y, clean.br().y - 1}) {
                auto q = view.map(cv::Point2f(float(x), float(y)), src, true);
                must(q.x >= 0 && q.x < src.width && q.y >= 0 && q.y < src.height);
            }
        cv::Mat pixels(29, 41, CV_16U);
        for (int i = 0; i < int(pixels.total()); ++i)
            pixels.ptr<ushort>()[i] = ushort(i);
        cv::Rect area(4, 5, 18, 12);
        for (auto angle : {0.f, 90.f, -90.f, 180.f}) {
            fr.rotation = angle;
            fr.flipX = angle != 0;
            fr.crop = fullCrop;
            auto whole = plan(fr).apply(pixels);
            fr.crop = cropFraction(area, whole.size());
            auto part = plan(fr).apply(pixels);
            must(part.size() == area.size() && cv::norm(part, whole(area), cv::NORM_INF) == 0);
        }
    }
    must(f.edit().palette == (f.post || f.image->model.monochrome ? 0 : classicPalette));
    if (!f.post && !f.image->model.monochrome) {
        auto check = f;
        must(check.edit().autoColor && check.edit().balanceActive() && check.edit().moonTarget == 135 &&
             check.edit().highlightGuard && check.edit().highlightRelief == 1);
        auto saved = preset(check.edit(), false);
        check.edit().moonBalance = false;
        check.edit().autoColor = false;
        check.edit().aberration = check.edit().phaseColor = check.edit().terrainColor =
            check.edit().smoothEdges = false;
        check.edit().moonTarget = 114;
        auto recovered = loadPreset(check.edit(), saved);
        must(recovered.autoColor && recovered.balanceActive() && recovered.moonTarget == 135);
        must(recovered.aberration && recovered.phaseColor && recovered.terrainColor && recovered.smoothEdges);
        const std::string key = "\"auto_color\": true,";
        auto at = std::search(saved.begin(), saved.end(), key.begin(), key.end());
        must(at != saved.end());
        saved.erase(at, at + key.size());
        must(!loadPreset(recovered, saved).autoColor);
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
            must(lightIndex(median(baseline)) == 100);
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
    must(restored.current().edit().autoColor == f.edit().autoColor);
    must(restored.current().edit().aberration == f.edit().aberration &&
         restored.current().edit().terrainColor == f.edit().terrainColor &&
         restored.current().edit().smoothEdges == f.edit().smoothEdges &&
         restored.current().edit().phaseColor == f.edit().phaseColor);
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
