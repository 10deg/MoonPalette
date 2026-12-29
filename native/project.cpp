#include "moon.hpp"
#include "mp_version.hpp"
#include <nlohmann/json.hpp>
#include <opencv2/imgproc.hpp>
#include <zlib.h>
#ifdef _WIN32
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wincrypt.h>
#else
#include <resolv.h>
#endif
namespace mp {
using namespace cv;
using J = nlohmann::json;
using std::string;
static void require(bool ok) {
    if (!ok)
        throw std::runtime_error("report");
}
static J parse(const Bytes &bytes) {
    require(!bytes.empty() && bytes.size() <= 67108864);
    return J::parse(bytes, [](int depth, J::parse_event_t, J &) {
        require(depth < 48);
        return true;
    });
}
static Bytes dump(const J &j) {
    auto s = j.dump(2);
    return Bytes(s.begin(), s.end());
}
static string base64(const Bytes &src) {
#ifdef _WIN32
    DWORD size = 0;
    DWORD mode = CRYPT_STRING_BASE64 | CRYPT_STRING_NOCRLF;
    require(CryptBinaryToStringA(src.data(), src.size(), mode, nullptr, &size));
    string s(size, 0);
    require(CryptBinaryToStringA(src.data(), src.size(), mode, s.data(), &size));
    s.resize(size);
    while (!s.empty() && !s.back())
        s.pop_back();
#else
    string s(4 * ((src.size() + 2) / 3) + 1, 0);
    int n = b64_ntop(src.data(), src.size(), s.data(), s.size());
    require(n >= 0);
    s.resize(n);
#endif
    return s;
}
static Bytes unpack(const string &src) {
    require(src.size() % 4 == 0 &&
            src.find_first_not_of(
                "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ+/=") ==
                string::npos);
#ifdef _WIN32
    DWORD size = 0;
    require(CryptStringToBinaryA(src.data(), src.size(), CRYPT_STRING_BASE64, nullptr, &size,
                                 nullptr, nullptr));
    Bytes b(size);
    require(CryptStringToBinaryA(src.data(), src.size(), CRYPT_STRING_BASE64, b.data(), &size,
                                 nullptr, nullptr));
#else
    Bytes b(3 * (src.size() / 4) + 1);
    int size = b64_pton(src.c_str(), b.data(), b.size());
    require(size >= 0);
    b.resize(size);
#endif
    require(base64(b) == src);
    return b;
}
template <int N> static J vec(const Vec<float, N> &v) {
    return J(std::vector<float>(v.val, v.val + N));
}
template <class T> static J rows(const T &data) {
    J j = J::array();
    for (auto &v : data)
        j.push_back(vec(v));
    return j;
}
static double num(const J &v, double lo, double hi) {
    require(v.is_number());
    double n = v.get<double>();
    require(n >= lo && n <= hi);
    return n;
}
static int integer(const J &v, int lo, int hi) {
    require(v.is_number_integer());
    return int(num(v, lo, hi));
}
template <int N> static void readVec(const J &src, Vec<float, N> &v, float lo, float hi) {
    require(src.is_array() && src.size() == N);
    for (int i = 0; i < N; i++)
        v[i] = num(src[i], lo, hi);
}
template <class T> static void readRows(const J &src, T &a, int limit = 100) {
    require(src.is_array() && src.size() == a.size());
    for (size_t i = 0; i < a.size(); i++)
        readVec(src[i], a[i], -limit, limit);
}
template <size_t N> static int choice(const J &v, const char *const (&list)[N]) {
    for (size_t i = 0; i < N; i++)
        if (v == list[i])
            return i;
    throw std::runtime_error("option");
}
static constexpr const char *tones[] = {"brightness", "contrast", "highlights",
                                        "shadows",    "whites",   "blacks"};
static J grade(const Grade &g) {
    J j = {{"mixer", rows(g.mixer)},     {"hsl", rows(g.hsl)},     {"wheels", rows(g.wheels)},
           {"balance", rows(g.balance)}, {"curves", g.curves},     {"levels", vec(g.levels)},
           {"regions", g.regions},       {"blending", g.blending}, {"pivot", g.pivot},
           {"preserve_luma", g.preserve}};
    for (int i = 0; i < 6; i++)
        j[tones[i]] = g.tone[i];
    return j;
}
static Grade readGrade(const J &input) {
    require(input.is_object());
    Grade g;
    J j = grade(g);
    for (auto &[k, v] : input.items()) {
        require(j.contains(k));
        j[k] = v;
    }
    for (int i = 0; i < 6; i++)
        g.tone[i] = num(j[tones[i]], -100, 100);
    readRows(j["mixer"], g.mixer, 200);
    readRows(j["hsl"], g.hsl);
    readRows(j["balance"], g.balance);
    readRows(j["wheels"], g.wheels, 360);
    for (auto &w : g.wheels)
        require(w[0] >= 0 && w[1] >= 0 && w[1] <= 100 && std::abs(w[2]) <= 100);
    readVec(j["levels"], g.levels, 0, 255);
    require(g.levels[0] + 1 <= g.levels[2] && g.levels[1] >= .1f && g.levels[1] <= 3);
    require(j["regions"].size() == 4 && j["curves"].size() == 4);
    for (int i = 0; i < 4; i++) {
        g.regions[i] = num(j["regions"].at(i), -100, 100);
        auto &arr = j["curves"].at(i);
        require(arr.is_array() && arr.size() >= 2 && arr.size() <= 16);
        auto &c = g.curves[i];
        c.clear();
        for (auto &pair : arr) {
            V2 v;
            readVec(pair, v, 0, 255);
            require(c.empty() ? v[0] == 0 : v[0] >= c.back()[0] + 1);
            c.push_back({v[0], v[1]});
        }
        require(c.back()[0] == 255);
    }
    g.blending = num(j["blending"], 0, 100);
    g.pivot = num(j["pivot"], -100, 100);
    g.preserve = j.at("preserve_luma").get<bool>();
    return g;
}
static J look(const Controls &c) {
    return {{"palette", palettes[c.palette]}, {"order", orders[c.order]},
            {"invert", inverts[c.invert]},    {"saturation", c.saturation},
            {"strength", c.strength},         {"sigma", c.sigma},
            {"stretch", c.stretch},           {"auto_sigma", c.automatic},
            {"defringe", c.defringe},         {"limb_mode", limbs[c.limb]},
            {"auto_align", c.align},          {"remove_sky", c.sky},
            {"use_anchor", c.anchor},         {"protect", c.protect},
            {"spatial", c.spatial},           {"gradient", gradients[c.gradient]},
            {"grade", grade(c.grade)}};
}
static Controls readLook(Controls c, const J &input) {
    require(input.is_object());
    J j = look(c);
    j.update(input);
    c.saturation = num(j["saturation"], 0, 12);
    c.strength = num(j["strength"], 0, 1);
    c.sigma = num(j["sigma"], 0, 12);
    if (input.contains("palette"))
        c.choosePalette(choice(j["palette"], palettes));
    c.order = choice(j["order"], orders);
    c.invert = choice(j["invert"], inverts);
    c.gradient = choice(j["gradient"], gradients);
    c.limb = choice(j["limb_mode"], limbs);
    c.automatic = j["auto_sigma"].get<bool>();
    c.stretch = j["stretch"].get<bool>();
    c.defringe = j["defringe"].get<bool>();
    c.align = j["auto_align"].get<bool>();
    c.sky = j["remove_sky"].get<bool>();
    c.anchor = j["use_anchor"].get<bool>();
    c.spatial = j["spatial"].get<bool>();
    c.protect = j["protect"].get<bool>();
    c.grade = readGrade(j["grade"]);
    return c;
}
// Keep extra appearance settings out of the strict legacy Settings schema.
static J lightSettings(const Controls &c) {
    return {{"moon_balance", c.moonBalance}, {"moon_target", c.moonTarget},
            {"auto_color", c.autoColor}, {"phase_color", c.phaseColor}, {"terrain_color", c.terrainColor},
            {"aberration", c.aberration}, {"smooth_edges", c.smoothEdges},
            {"highlight_relief", c.highlightRelief}, {"highlight_guard", c.highlightGuard}};
}
static void readLight(Controls &c, const J &v) {
    require(v.is_object());
    c.moonBalance = v.value("moon_balance", false);
    c.autoColor = v.value("auto_color", false);
    c.phaseColor = v.value("phase_color", false);
    c.terrainColor = v.value("terrain_color", false);
    c.aberration = v.value("aberration", false);
    c.smoothEdges = v.value("smooth_edges", false);
    c.moonTarget = v.contains("moon_target") ? integer(v.at("moon_target"), 110, 150) : balancedTarget;
    c.highlightRelief = v.contains("highlight_relief") ? num(v.at("highlight_relief"), 0, 1) : 0;
    c.highlightGuard = v.value("highlight_guard", false);
}
Bytes preset(const Controls &c, bool post) {
    J a = look(c), p = J::object();
    for (auto k : {"palette", "order", "invert", "saturation"})
        p[k] = a[k];
    if (!post)
        for (auto k : {"stretch", "auto_sigma", "sigma", "strength", "defringe", "limb_mode"})
            p[k] = a[k];
    J doc = {{"format", "MoonPalette-grade-1"}, {"appearance", p}, {"grade", a["grade"]}};
    if (!post)
        doc["light"] = lightSettings(c);
    return dump(doc);
}
Controls loadPreset(const Controls &c, const Bytes &bytes) {
    require(bytes.size() <= 65536);
    auto j = parse(bytes);
    auto out = c;
    if (j.value("format", "") == "MoonPalette-grade-1") {
        if (j.contains("appearance"))
            out = readLook(c, j.at("appearance"));
        if (j.contains("light"))
            readLight(out, j.at("light"));
        out.grade = readGrade(j.at("grade"));
    } else
        out.grade = readGrade(j);
    out.enabled = true;
    return out;
}
static J matrix(const cv::Matx22f &m) {
    return {{m(0, 0), m(1, 0)}, {m(0, 1), m(1, 1)}};
}
Bytes calibration(const Frame &f) {
    auto &im = *f.image;
    auto &m = im.model;
    // Disc-1 transfers just a global matrix. The crescent intercept is only
    // meaningful together with its original position and illumination map.
    auto transferable = f.edit();
    transferable.phaseColor = false;
    const auto response = m.responseFor(transferable, f.post);
    require(!m.monochrome && m.matches >= 12);
    Mat y = luminance(im.preview), small;
    double ratio = 176. / std::max(im.raw.cols, im.raw.rows);
    resize(
        y, small,
        Size(std::max(1, cvRound(im.raw.cols * ratio)), std::max(1, cvRound(im.raw.rows * ratio))),
        0, 0, INTER_AREA);
    sqrt(small, small);
    small.convertTo(small, CV_8U, 255.);
    return dump({{"format", "MoonPalette-disc-1"},
                 {"width", im.raw.cols},
                 {"height", im.raw.rows},
                 {"peak", m.peak},
                 {"center", vec(response.colored() ? response.center : m.center)},
                 {"target", vec(response.colored() ? response.target : m.target)},
                 {"matrix", matrix(response.colored() ? response.matrix : m.transform)},
                 {"field", J::array()},
                 {"geometry", J::array()},
                 {"thumbnail", base64(Bytes(small.datastart, small.dataend))}});
}
Model loadCalibration(const Bytes &bytes) {
    auto j = parse(bytes);
    require(j.at("format") == "MoonPalette-disc-1");
    Model m;
    m.peak = num(j.at("peak"), .00001, 1.01);
    readVec(j.at("center"), m.center, -50, 50);
    readVec(j.at("target"), m.target, -50, 50);
    for (int i = 0; i < 2; i++)
        for (int k = 0; k < 2; k++)
            m.transform(k, i) = num(j.at("matrix").at(i).at(k), -50, 50);
    return m;
}
static constexpr const char *crops[] = {"full", "left", "right"};
static J record(const Frame &f, const Album &a) {
    const Image *reference = a.reference.get();
    const auto &im = *f.image;
    const auto &m = f.modelAt(f.active);
    const auto response = m.responseFor(f.edit(), f.post);
    auto actual = [&](int id) {
        auto j = look(f.looks[id]);
        if (!f.looks[id].enabled)
            j["grade"] = grade({});
        return j;
    };
    J s = actual(f.active), edits = J::array(), editor = J::object();
    for (int i = 0; i <= f.count(); i++)
        if (f.visited[i]) {
            if (f.active && i && f.active != i) {
                J e = actual(i);
                e["moon_index"] = i;
                edits.push_back(e);
            }
            editor[std::to_string(i)] = {{"look", look(f.looks[i])},
                                         {"follow_palette", f.looks[i].followPalette},
                                         {"enabled", f.looks[i].enabled}};
            editor[std::to_string(i)].update(lightSettings(f.looks[i]));
        }
    s.update({{"encoding", encodings[f.encoding]},
              {"mode", f.post             ? "post"
                       : im.model.partial ? "partial"
                                          : "full"},
              {"when", f.capture.when},
              {"lat", f.capture.lat},
              {"lon", f.capture.lon},
              {"elevation", f.capture.elevation},
              {"orientation", orients[f.orient]},
              {"rotation", f.rotation},
              {"flip_x", f.flipX},
              {"flip_y", f.flipY},
              {"moon_only", f.only},
              {"moon_index", f.count() > 1 ? f.active : -1},
              {"moon_edits", edits}});
    if (reference) {
        s["ref_encoding"] = encodings[a.refEncoding];
        s["ref_crop"] = crops[a.refCrop];
        s["ref_when"] = a.referenceCapture.when;
        s["ref_lat"] = a.referenceCapture.lat;
        s["ref_lon"] = a.referenceCapture.lon;
    }
    if (!f.post && !f.manual.empty()) {
        s["mode"] = "partial";
        s["calibration"] = parse(f.manual);
    }
    J state = {{"format", "MoonPalette-report-1"},
               {"image", im.fingerprint},
               {"reference", reference ? J(reference->fingerprint) : J(nullptr)}};
    if (f.crop != fullCrop)
        state["crop_fraction"] = {f.crop.x, f.crop.y, f.crop.width, f.crop.height};
    if (f.count()) {
        size_t n = f.labels.total();
        Bytes raw(n * 5);
        memcpy(raw.data(), f.labels.data, n);
        memcpy(raw.data() + n, f.alpha.data, n * 4);
        uLongf length = compressBound(raw.size());
        Bytes buf(length);
        require(compress2(buf.data(), &length, raw.data(), raw.size(), 6) == Z_OK);
        buf.resize(length);
        auto matrixPose = f.savedPose.value_or(im.model.pose);
        J pose = J::array();
        for (int i = 0; i < 2; i++)
            pose.push_back({matrixPose(i, 0), matrixPose(i, 1), matrixPose(i, 2)});
        state["mask"] = {{"shape", {f.labels.rows, f.labels.cols}},
                         {"count", f.count()},
                         {"transform", pose},
                         {"data", base64(buf)}};
    }
    auto outputSize = plan(f).size(im.raw.size());
    J doc = {
        {"version", MP_VERSION},
        {"source", im.name().u8string()},
        {"size", {im.raw.cols, im.raw.rows}},
        {"output_size", {outputSize.width, outputSize.height}},
        {"dtype", im.bits == 8    ? "uint8"
                  : im.bits == 16 ? "uint16"
                                  : "float32"},
        {"settings", s},
        {"editor", editor},
        {"restoration", state},
        {"method", f.post ? "post" : f.method},
        {"detected_moons", f.count()},
        {"monochrome", im.model.monochrome},
        {"chroma_sigma_px", m.chromaSigma(f.edit(), f.post)},
        {"smoothing",
         {{"diameter_px", m.diameter}, {"sharpening_gain", m.sharp}, {"scale", m.smoothing}}},
        {"center", vec(response.active() ? response.center : m.center)},
        {"target", vec(response.active() ? response.target : m.target)},
        {"matrix", matrix(response.active() ? response.matrix : m.transform)},
        {"pairs", m.matches},
        {"before", m.before},
        {"after", m.after},
        {"footer_rows", m.footer},
        {"eclipse", im.eclipse ? J(im.eclipse == 2 ? "blood" : "partial") : J(nullptr)},
        {"input_profile", {{"detected", im.encoding}, {"applied", im.linear ? "linear" : "srgb"}}}};
    doc["color_fallback"] = response.colored() ? !response.validated : m.fallback;
    if (response.active()) {
        auto &info = doc["color_response"];
        info = {{"mode", response.colored() ? "precolored" : "regional"},
                {"input_spread", response.inputSpread},
                {"reference_spread", response.referenceSpread},
                {"stretch_gain", response.stretchGain(m.peak, f.edit())}};
        if (response.colored()) {
            info["normalization"] = response.scale;
            info["matrix_validated"] = response.validated;
            if (response.crescent) {
                auto &phase = *response.crescent;
                info["crescent"] = {{"display_gain", phase.gain},
                                    {"pivot", vec(phase.pivot)}, {"neutral", vec(phase.neutral)},
                                    {"drift", {{phase.drift(0, 0), phase.drift(0, 1)},
                                               {phase.drift(1, 0), phase.drift(1, 1)},
                                               {phase.drift(2, 0), phase.drift(2, 1)}}}};
                if (!phase.residual.empty())
                    info["crescent"]["residual"] = {
                        {"source", phase.external ? "photo" : m.profile},
                        {"sites", phase.residualSamples}, {"baseline", phase.residualBase},
                        {"heldout", phase.residualError}};
            }
        } else
            info["weak_color_gain"] = response.localGain;
        if (response.validated || response.localGain > 1) {
            info["baseline_error"] = response.baseline;
            info["heldout_error"] = response.error;
            doc["after"] = response.error;
        }
    }
    if (f.legacyRegional)
        doc["legacy_regional"] = true;
    if (m.aberration.radius > 0 && !f.post) {
        auto &a = m.aberration;
        J info = {{"active", a.enabled(f.edit(), f.post)}, {"radius_px", a.radius}};
        for (int j = 0; j < 2; ++j) {
            auto &fit = a.bands[j];
            if (fit.active())
                info[j ? "blue" : "red"] = {{"weights", vec(fit.weights)},
                                              {"aligned_rms", fit.before},
                                              {"heldout_rms", fit.after}};
        }
        doc["chromatic_aberration"] = info;
    }
    if (!f.post && m.greenBorder != cv::Vec4i())
        doc["green_border_px"] = {m.greenBorder[0], m.greenBorder[1], m.greenBorder[2],
                                  m.greenBorder[3]};
    if (m.regional())
        doc["local_calibration"] = {{"method", "regional_offset"},
                                    {"active", !f.post && !response.colored() && f.edit().anchor &&
                                                   f.edit().spatial},
                                    {"baseline_error", m.regionalBase},
                                    {"heldout_error", response.localGain > 1 ? response.error : m.after}};
    doc["color_reference"] = a.useCGI ? "cgi" : "wac2";
    const auto &reg = im.model.registration;
    if (!im.model.profile.empty()) {
        bool active = !f.post && f.edit().anchor && f.edit().spatial && f.edit().gradient != 2 &&
                      m.spectral.has_value();
        doc["spectral_profile"] = {
            {"id", im.model.profile},           {"side", im.model.referenceSide},
            {"gain", im.model.referenceGain},   {"active", active},
            {"heldout_error", m.spectralError}, {"global_error", m.spatialBase}};
        if (active) {
            auto rows = J::array();
            for (int k = 0; k < 11; k++)
                rows.push_back({(*m.spectral)(k, 0), (*m.spectral)(k, 1)});
            doc["spectral_profile"]["coefficients"] = rows;
        }
    }
    doc["geodetic"] = im.model.geodetic;
    doc["pairs"] = im.model.samples.empty() ? im.model.matches : int(im.model.samples.size());
    if (reg.inliers) {
        J transform = J::array();
        for (int i = 0; i < 2; ++i)
            transform.push_back({reg.transform(i, 0), reg.transform(i, 1), reg.transform(i, 2)});
        doc["pose"] = {{"origin", reg.timed   ? "ephemeris"
                                  : reg.local ? "local"
                                              : "estimated"},
                       {"geometry", {reg.view[0], reg.view[1], reg.view[2]}},
                       {"transform", transform},
                       {"inliers", reg.inliers},
                       {"median_px", reg.medianPx},
                       {"radius_px", im.model.diameter / 2.},
                       {"mirrored", reg.transform(0, 0) * reg.transform(1, 1) <
                                        reg.transform(0, 1) * reg.transform(1, 0)}};
    } else
        doc["pose"] = nullptr;
    if (reg.textureScore > 0)
        doc["pose"]["texture_correlation"] = reg.textureScore;
    if (reg.detailScore > 0)
        doc["pose"]["fine_correlation"] = reg.detailScore;
    if (reg.crescentScore > 0) {
        doc["pose"]["origin"] = reg.timed ? "ephemeris" : "crescent";
        doc["pose"]["arc_correlation"] = reg.crescentScore;
        doc["pose"]["arc_sectors"] = reg.arcSectors;
        doc["pose"]["arc_samples"] = reg.inliers;
        doc["pairs"] = int(im.model.samples.size());
        doc["pose"]["median_px"] = nullptr;
        doc["pose"]["inliers"] = 0;
    }
    if (reg.templatePhase)
        doc["pose"]["template_phase_deg"] = reg.templatePhase;
    if (reg.timed && !f.capture.when.empty()) {
        auto s = sunlight(f.capture);
        doc["pose"]["sun"] = {s[0], s[1], s[2]};
        for (bool zenith : {true, false}) {
            auto roll = skyRoll(f.capture, zenith);
            doc["pose"][zenith ? "zenith_deg" : "celestial_deg"] =
                roll ? J(*roll * 180 / CV_PI) : J(nullptr);
        }
    }
    if (im.isComposite() && !im.bandReport.empty())
        doc["band_composition"] = J::parse(im.bandReport);
    if (reference)
        doc["reference_profile"] = {{"detected", reference->encoding}};
    return doc;
}
Bytes report(const Album &a) {
    require(!a.frames.empty());
    if (a.frames.size() == 1)
        return dump(record(a.frames[0], a));
    J rows = J::array();
    for (auto &f : a.frames)
        rows.push_back({{"source", f.image->name().u8string()}, {"output", record(f, a)}});
    return dump({{"observations", rows},
                 {"joint",
                  {{"algorithm", schemes[a.algorithm]},
                   {"reference", a.pin < 0 ? J(nullptr) : J(a.pin)},
                   {"diagnosis", a.diagnosis}}}});
}
static void readMask(Frame &f, const J &mask) {
    int w = f.image->preview.cols, h = f.image->preview.rows;
    require(mask.at("shape") == J::array({h, w}));
    int count = integer(mask.at("count"), 0, 9);
    f.savedPose.reset();
    if (mask.contains("transform") && !mask["transform"].is_null()) {
        cv::Matx23d pose;
        auto &rows = mask["transform"];
        require(rows.is_array() && rows.size() == 2);
        for (int i = 0; i < 2; i++) {
            require(rows[i].is_array() && rows[i].size() == 3);
            for (int k = 0; k < 3; k++)
                pose(i, k) = num(rows[i][k], -1e8, 1e8);
        }
        f.savedPose = pose;
    }
    size_t n = size_t(w) * h;
    string text = mask.at("data");
    require(text.size() <= 7 * n + 1024);
    Bytes compressed = unpack(text), raw(5 * n);
    uLongf len = raw.size(), input = compressed.size();
    require(uncompress2(raw.data(), &len, compressed.data(), &input) == Z_OK && len == raw.size() &&
            input == compressed.size());
    f.labels = Mat(h, w, CV_8U);
    f.alpha = Mat(h, w, CV_32F);
    memcpy(f.labels.data, raw.data(), n);
    memcpy(f.alpha.data, raw.data() + n, 4 * n);
    std::array<Point2d, 10> sums{};
    std::array<int, 10> counts{};
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            int id = f.labels.at<uchar>(y, x);
            float a = f.alpha.at<float>(y, x);
            require(id <= count && a >= 0 && a <= 1 && bool(id) == (a > 0));
            counts[id]++;
            sums[id] += Point2d(x, y);
        }
    f.centers.clear();
    for (int i = 1; i <= count; i++) {
        require(counts[i] > 0);
        f.centers.push_back(sums[i] / counts[i]);
    }
}
Album restore(const Album &source, const Bytes &bytes) {
    auto j = parse(bytes);
    Album a = source;
    a.pin = -1;
    a.algorithm = 0;
    auto docs = J::array();
    if (j.contains("observations")) {
        for (auto &r : j.at("observations"))
            docs.push_back(r.at("output"));
        if (j.contains("joint")) {
            auto &joint = j.at("joint");
            a.algorithm = choice(joint.value("algorithm", "surface"), schemes);
            a.pin = joint.contains("reference") && !joint["reference"].is_null()
                        ? integer(joint["reference"], 0, int(a.frames.size()) - 1)
                        : -1;
        }
    } else
        docs.push_back(j);
    require(docs.size() == a.frames.size() && !a.frames.empty());
    for (size_t i = 0; i < a.frames.size(); i++) {
        auto &f = a.frames[i];
        auto &doc = docs[i];
        const std::string version = doc.value("version", "");
        f.legacyRegional = doc.value("legacy_regional", false) ||
                           ((version == "1.2.2" || version == "1.2.3") &&
                            (doc.contains("local_calibration") || f.count() > 1));
        // Native reports before the WAC trial and Python reports used CGI.
        bool experimental = doc.contains("spectral_profile") &&
                            doc.at("spectral_profile").value("id", "") == "WAC2";
        std::string reference = doc.value("color_reference", experimental ? "wac2" : "cgi");
        require(reference == "cgi" || reference == "wac2");
        if (i == 0)
            a.useCGI = reference == "cgi";
        else
            require(a.useCGI == (reference == "cgi"));
        auto &s = doc.at("settings");
        auto &im = *f.image;
        if (im.isComposite())
            require(doc.contains("restoration") && !im.fingerprint.empty());
        require(doc.at("size") == J::array({im.raw.cols, im.raw.rows}) &&
                doc.at("dtype") == (im.bits == 8    ? "uint8"
                                    : im.bits == 16 ? "uint16"
                                                    : "float32"));
        if (doc.contains("restoration")) {
            auto &state = doc.at("restoration");
            require(state.at("format") == "MoonPalette-report-1" &&
                    state.at("image") == im.fingerprint);
            if (!state.at("reference").is_null()) {
                require(a.reference && state.at("reference") == a.reference->fingerprint);
                a.refEncoding = choice(s.value("ref_encoding", "auto"), encodings);
                a.refCrop = choice(s.value("ref_crop", "full"), crops);
                a.referenceCapture.when = s.value("ref_when", "");
                validateTime(a.referenceCapture);
                a.referenceCapture.lat = num(s.value("ref_lat", 0.), -90, 90);
                a.referenceCapture.lon = num(s.value("ref_lon", 0.), -180, 180);
            } else
                a.reference.reset();
            if (state.contains("mask"))
                readMask(f, state.at("mask"));
            else
                require(!s.value("moon_only", false));
        } else
            require(doc.contains("version") && doc.contains("method"));
        require(s.at("mode") == "full" || s.at("mode") == "partial" || s.at("mode") == "post");
        f.suspended = {};
        f.post = s.at("mode") == "post";
        f.only = s.value("moon_only", false);
        f.capture.when = s.value("when", "");
        validateTime(f.capture);
        f.capture.lat = num(s.value("lat", 0.), -90, 90);
        f.capture.lon = num(s.value("lon", 0.), -180, 180);
        f.capture.elevation = num(s.value("elevation", 0.), -500, 10000);
        f.orient = choice(s.value("orientation", "original"), orients);
        f.encoding = choice(s.value("encoding", "auto"), encodings);
        if (im.isComposite()) {
            require(f.encoding != 1);
            f.encoding = 2;
        }
        f.rotation = num(s.value("rotation", 0.), -360, 360);
        f.flipX = s.value("flip_x", false);
        f.flipY = s.value("flip_y", false);
        f.crop = fullCrop;
        if (doc.contains("restoration") && doc.at("restoration").contains("crop_fraction")) {
            const auto &box = doc.at("restoration").at("crop_fraction");
            require(box.is_array() && box.size() == 4);
            f.crop = cv::Rect2d(num(box[0], 0, 1), num(box[1], 0, 1),
                                num(box[2], 0, 1), num(box[3], 0, 1));
            require(!f.crop.empty() && f.crop.br().x <= 1. + 1.e-12 && f.crop.br().y <= 1. + 1.e-12);
        }
        int index = s.contains("moon_index") ? integer(s.at("moon_index"), -1, f.count()) : -1;
        if (index >= 0)
            require(f.count() >= 2 && doc.at("detected_moons") == f.count());
        f.visited = {};
        f.looks = {};
        f.active = std::max(0, index);
        f.visited[f.active] = true;
        f.edit() = readLook({}, s);
        if (s.contains("moon_edits"))
            for (auto &e : s.at("moon_edits")) {
                int id = integer(e.at("moon_index"), 1, f.count());
                require(f.active && !f.visited[id]);
                f.visited[id] = true;
                f.looks[id] = readLook({}, e);
            }
        if (doc.contains("editor"))
            for (auto &[key, v] : doc.at("editor").items()) {
                require(key.size() == 1 && key[0] >= '0' && key[0] <= '0' + f.count());
                int id = key[0] - '0';
                bool enabled = v.at("enabled").get<bool>();
                auto stored = readLook({}, v.at("look"));
                if (!f.visited[id]) {
                    require(!id || !f.active);
                    f.looks[id] = stored;
                }
                if (!enabled)
                    f.looks[id].grade = stored.grade;
                f.looks[id].enabled = enabled;
                readLight(f.looks[id], v);
                f.looks[id].followPalette =
                    v.value("follow_palette", false) &&
                    f.looks[id].palette ==
                        (a.useCGI || f.post || im.model.monochrome ? 0 : classicPalette);
                f.visited[id] = true;
            }
        f.manual.clear();
        f.method = "lroc";
        f.calibrated.reset();
        if (s.contains("calibration") && !s["calibration"].is_null()) {
            f.manual = dump(s["calibration"]);
            auto saved = loadCalibration(f.manual);
            auto m = im.model;
            m.peak = saved.peak;
            m.center = saved.center;
            m.target = saved.target;
            m.transform = saved.transform;
            m.response = {};
            m.field.release();
            m.spectral.reset();
            f.calibrated = m;
            f.method = "manual";
        }
        if (i)
            require(f.post == a.frames.front().post);
        if (f.active || f.count() > 1)
            f.only = true;
        plan(f);
        if (!f.visited[0]) {
            f.visited[0] = true;
            f.looks[0] = f.edit();
        }
        if (f.only)
            require(f.count() > 0);
    }
    calibrateGroup(a);
    return a;
}
} // namespace mp
