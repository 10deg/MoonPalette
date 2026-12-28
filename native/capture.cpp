#include "moon.hpp"
#include <opencv2/imgproc.hpp>
#include <opencv2/geometry.hpp>
#include <nlohmann/json.hpp>
#ifdef _WIN32
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#else
#include <CommonCrypto/CommonDigest.h>
#endif
#include <zlib.h>
#include <regex>
#include <ctime>
#include <map>
namespace mp {
using namespace cv;
using std::string;
using std::vector;
std::string utf8(const std::wstring &v) {
    return Path(v).u8string();
}
std::wstring wide(const string &v) {
    return std::filesystem::u8path(v).wstring();
}
static string fingerprint(const Image &im, const Mat &rgb) {
    string s = "(" + std::to_string(rgb.rows) + ", " + std::to_string(rgb.cols) + ", 3):" +
               (im.bits == 32   ? "float32"
                : im.bits == 16 ? "uint16"
                                : "uint8") +
               ":" + im.encoding;
    unsigned char out[32];
#ifdef _WIN32
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    bool ok = BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0) >= 0 &&
              BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0) >= 0;
    auto part = [&](const void *p, size_t n) {
        if (ok && n)
            ok = BCryptHashData(hash, (PUCHAR)p, ULONG(n), 0) >= 0;
    };
#else
    CC_SHA256_CTX context;
    bool ok = CC_SHA256_Init(&context);
    auto part = [&](const void *p, size_t n) {
        if (ok && n)
            ok = CC_SHA256_Update(&context, p, static_cast<CC_LONG>(n));
    };
#endif
    part(s.data(), s.size());
    part(im.icc.data(), im.icc.size());
    part(rgb.data, rgb.total() * rgb.elemSize());
#ifdef _WIN32
    ok = ok && BCryptFinishHash(hash, out, 32, 0) >= 0;
    if (hash)
        BCryptDestroyHash(hash);
    if (alg)
        BCryptCloseAlgorithmProvider(alg, 0);
#else
    ok = ok && CC_SHA256_Final(out, &context);
#endif
    if (!ok)
        throw std::runtime_error("hash");
    string r, hex = "0123456789abcdef";
    for (auto c : out) {
        r += hex[c >> 4];
        r += hex[c & 15];
    }
    return r;
}
struct Reader {
    const Bytes &b;
    size_t start = 0;
    bool little = false;
    unsigned get(size_t i, int n = 4) const {
        if (i + start + n > b.size())
            throw std::runtime_error("tag");
        unsigned v = 0;
        for (int j = 0; j < n; j++)
            v = v * 256 + b[start + i + (little ? n - 1 - j : j)];
        return v;
    }
    Bytes range(size_t i, size_t n) const {
        if (i + start + n > b.size() || n > 16 * 1024 * 1024)
            throw std::runtime_error("tag");
        return Bytes(b.begin() + start + i, b.begin() + start + i + n);
    }
    Bytes tag(unsigned id) const {
        size_t base = get(4);
        for (int level = 0; level < 2; level++) {
            size_t len = get(base, 2), sub = 0;
            for (size_t i = base + 2; i < base + 2 + len * 12; i += 12) {
                auto k = get(i, 2);
                if (k == 34665)
                    sub = get(i + 8);
                if (k == id) {
                    auto n = get(i + 4);
                    return range(n <= 4 ? i + 8 : get(i + 8), n);
                }
            }
            if (!sub)
                break;
            base = sub;
        }
        return {};
    }
};
static void observe(Capture &c, string stamp, double lat, double lon, string source, bool utc) {
    std::tm time{};
    int y, mo;
    if (sscanf(stamp.c_str(), "%d-%d-%dT%d:%d:%d", &y, &mo, &time.tm_mday, &time.tm_hour, &time.tm_min,
               &time.tm_sec) < 5 ||
        y < 2000 || y > 2050 || mo < 1 || mo > 12 || time.tm_mday < 1 || time.tm_mday > 31 ||
        time.tm_hour > 23 || time.tm_min > 59 || time.tm_sec > 59 ||
        !(std::abs(lat) <= 90 && std::abs(lon) <= 180))
        return;
    time.tm_year = y - 1900;
    time.tm_mon = mo - 1;
#ifdef _WIN32
    auto t = _mkgmtime(&time);
#else
    auto t = timegm(&time);
#endif
    if (utc)
        t += 8 * 3600;
    auto zone = stamp.find_first_of("+-", 16);
    if (zone != string::npos && zone + 6 <= stamp.size())
        t -= (std::stoi(stamp.substr(zone + 1, 2)) * 60 + std::stoi(stamp.substr(zone + 4, 2))) * 60 *
             (stamp[zone] == '-' ? -1 : 1);
#ifdef _WIN32
    if (t < 0 || gmtime_s(&time, &t))
#else
    if (t < 0 || !gmtime_r(&t, &time))
#endif
        return;
    char d[64];
    strftime(d, sizeof d, "%Y-%m-%dT%H:%M:%S+08:00", &time);
    c = {d, source, std::round(lat * 1e6) / 1e6, std::round(lon * 1e6) / 1e6, 0};
}
static Mat glyph(Mat mask) {
    Mat f;
    mask(boundingRect(mask)).convertTo(f, CV_32F, 1. / 255);
    resize(f, f, Size(12, 18), 0, 0, INTER_AREA);
    GaussianBlur(f, f, Size(3, 3), .65);
    return f;
}
static void watermark(Image &im) {
    Mat line;
    extractChannel(im.raw.rowRange(im.raw.rows - (im.model.footer * 2 + 4) / 5, im.raw.rows), line, 1);
    vector<ushort> values(line.begin<ushort>(), line.end<ushort>());
    auto pick = [&](float x) {
        auto pos = values.begin() + size_t(values.size() * x);
        std::nth_element(values.begin(), pos, values.end());
        return int(*pos);
    };
    int bg = pick(.5), ink = pick(.97);
    if (ink - bg < 22 * 257)
        return;
    Mat labels, stats, centers;
    int n = connectedComponentsWithStats(line > ((ink + bg) / 2), labels, stats, centers);
    vector<std::array<int, 5>> boxes;
    for (int i = 1; i < n; i++)
        if (stats.at<int>(i, 4) >= 2)
            boxes.push_back({stats.at<int>(i, 0), stats.at<int>(i, 1), stats.at<int>(i, 2),
                             stats.at<int>(i, 3), i});
    if (boxes.size() < 22 || boxes.size() > 160)
        return;
    std::sort(boxes.begin(), boxes.end());
    if (boxes.size() > 31)
        boxes.erase(boxes.begin(), boxes.end() - 31);
    vector<int> heights;
    for (auto i = boxes.end() - 22; i != boxes.end(); i++)
        heights.push_back((*i)[3]);
    std::sort(heights.begin(), heights.end());
    float size = (heights[10] + heights[11]) * .5f;
    if (size < 9)
        return;
    std::map<char, vector<Mat>> forms;
    for (char ch : string("0123456789NSEW/")) {
        Mat g = Mat::zeros(64, 64, CV_8U);
        putText(g, string(1, ch), Point(4, 45), FONT_HERSHEY_SIMPLEX, 1.3, 255, 2);
        forms[ch].push_back(glyph(g));
        g.setTo(0);
        vector<Point> path;
        if (ch == '1')
            path = {{3, 7}, {10, 3}, {10, 31}};
        if (ch == '2')
            path = {{3, 10}, {5, 5}, {11, 3}, {17, 4}, {20, 8}, {19, 14}, {3, 31}, {21, 31}};
        if (ch == 'E')
            path = {{21, 3}, {3, 3}, {3, 17}, {19, 17}, {3, 17}, {3, 31}, {21, 31}};
        if (!path.empty())
            polylines(g, path, false, 255, 2);
        if (ch == '0')
            ellipse(g, {12, 17}, {9, 14}, 0, 0, 360, 255, 2);
        if (ch == '8') {
            ellipse(g, {12, 10}, {8, 7}, 0, 0, 360, 255, 2);
            ellipse(g, {12, 24}, {9, 7}, 0, 0, 360, 255, 2);
        }
        if (countNonZero(g))
            forms[ch].push_back(glyph(g));
    }
    string text;
    for (auto [x, y, w, h, id] : boxes) {
        if (h < .65 * size) {
            text += w > 2 * h ? '-' : w > size * .33 ? 'o' : '.';
            continue;
        }
        Mat g = glyph(labels(Rect(x, y, w, h)) == id);
        vector<std::pair<double, char>> scores;
        for (auto &[ch, variants] : forms) {
            double score = 1;
            for (auto &t : variants)
                score = std::min(score, norm(t, g, NORM_L2SQR) / 216);
            scores.emplace_back(score, ch);
        }
        std::sort(scores.begin(), scores.end());
        text +=
            scores[0].first < .17 && scores[1].first - scores[0].first > .015 ? scores[0].second : '?';
    }
    std::smatch m;
    if (std::regex_search(
            text, m,
            std::regex(R"(/(\d{1,3})o([EW])\.(\d{1,2})o([NS])/(20\d\d-\d\d-\d\d)(\d\d)\.\.(\d\d)$)")))
        observe(im.capture, m[5].str() + "T" + m[6].str() + ":" + m[7].str(),
                std::stoi(m[3]) * (m[4] == "S" ? -1 : 1), std::stoi(m[1]) * (m[2] == "W" ? -1 : 1),
                "Seestar 水印 · 整度、分钟，时区请核对", false);
}
static void tags(Image &im, const Bytes &data) {
    Reader r{data};
    if (im.tiff) {
        r.little = data[0] == 'I';
        im.icc = r.tag(34675);
        auto desc = r.tag(270);
        string s(desc.begin(), desc.end());
        auto val = [&](string k) {
            std::smatch m;
            return std::regex_search(s, m, std::regex("(^|\\n)" + k + " *= *'?([^'\\r\\n/]+)"))
                       ? m[2].str()
                       : string();
        };
        if (s.size() < 65536 &&
            std::regex_search(val("CREATOR"), std::regex("seestar", std::regex::icase)))
            observe(im.capture, val("DATE-OBS"), std::stod(val("SITELAT")), std::stod(val("SITELONG")),
                    "Seestar FITS · UTC 转 +08:00", true);
    } else if (data[0] == 0xff) {
        Bytes note;
        std::map<int, Bytes> chunks;
        for (size_t i = 2; i + 12 < data.size() && data[i] == 255 && data[i + 1] != 218;) {
            size_t n = r.get(i + 2, 2);
            if (n < 2 || i + 2 + n > data.size())
                break;
            if (data[i + 1] == 225 && n >= 16 && !memcmp(&data[i + 4], "Exif\0\0", 6)) {
                Reader exif{data, i + 10, data[i + 10] == 'I'};
                note = exif.tag(37500);
            }
            if (data[i + 1] == 226 && n >= 16 && !memcmp(&data[i + 4], "ICC_PROFILE", 12))
                chunks[data[i + 16]] = r.range(i + 18, n - 16);
            i += n + 2;
        }
        for (auto &[i, b] : chunks)
            im.icc.insert(im.icc.end(), b.begin(), b.end());
        if (note.empty() || note.size() > 65536)
            return;
        auto j = nlohmann::json::parse(note).at("result");
        if (std::regex_search(j.at("creator").get<string>(),
                              std::regex("seestar", std::regex::icase))) {
            auto p = j.at("lon_lat");
            observe(im.capture, j.at("header_date"), p.at(1), p.at(0), "Seestar EXIF · UTC 转 +08:00",
                    true);
        }
    } else {
        for (size_t i = 8; i + 12 < data.size();) {
            size_t n = r.get(i);
            if (i + 12 + n > data.size())
                break;
            string tag((const char *)&data[i + 4], 4);
            if (tag == "IDAT")
                break;
            if (tag == "gAMA" && r.get(i + 8) == 100000)
                im.encoding = "linear";
            if (tag == "sRGB")
                im.encoding = "srgb";
            if (tag == "iCCP") {
                size_t j = i + 8;
                while (j < i + 8 + n && data[j])
                    j++;
                j += 2;
                Bytes profile(4194304);
                uLongf len = profile.size();
                if (j < i + 8 + n &&
                    uncompress(profile.data(), &len, &data[j], i + 8 + n - j) == Z_OK) {
                    profile.resize(len);
                    im.icc = std::move(profile);
                }
            }
            i += n + 12;
        }
    }
}
// Matrix-shaper ICC inputs use D50 PCS colorants and individual tone curves.
static void profile(Image &im, bool convert) {
    if (im.icc.empty())
        return;
    Reader r{im.icc};
    std::map<string, Bytes> tags;
    if (r.get(128) > 512)
        return;
    for (unsigned i = 0; i < r.get(128); i++) {
        auto j = 132 + i * 12;
        auto name = r.range(j, 4);
        string k(name.begin(), name.end());
        if (k == "A2B0" || k == "D2B0")
            return;
        tags[k] = r.range(r.get(j + 4), r.get(j + 8));
    }
    Matx33f base(.436075f, .385065f, .14308f, .222505f, .71688f, .060615f, .01393f, .097105f, .71417f),
        matrix;
    vector<V3> levels(65536);
    float err = 0, lin = 0;
    for (int j = 0; j < 3; j++) {
        string k(1, "rgb"[j]);
        Reader xyz{tags.at(k + "XYZ")}, trc{tags.at(k + "TRC")};
        for (int i = 0; i < 3; i++)
            matrix(i, j) = int32_t(xyz.get(8 + i * 4)) / 65536.f;
        unsigned type = trc.get(0), n = trc.get(8);
        for (int i = 0; i < 65536; i++) {
            float x = i / 65535.f, y = x;
            if (type == 0x63757276) {
                if (n == 1)
                    y = std::pow(x, trc.get(12, 2) / 256.f);
                else if (n > 1) {
                    if (n > 1000000)
                        throw std::runtime_error("icc");
                    double pos = double(i) * (n - 1) / 65535;
                    unsigned a = unsigned(pos), b = std::min(a + 1, n - 1);
                    y = (trc.get(12 + 2 * a, 2) * (1 - pos + a) + trc.get(12 + 2 * b, 2) * (pos - a)) /
                        65535;
                }
            } else if (type == 0x70617261) {
                int kind = trc.get(8, 2);
                if (kind > 4)
                    return;
                float v[7]{};
                int lengths[] = {1, 3, 4, 5, 7};
                for (int t = 0; t < lengths[kind]; t++)
                    v[t] = int32_t(trc.get(12 + t * 4)) / 65536.f;
                y = kind == 0 ? std::pow(x, v[0])
                    : kind >= 3 && x < v[4]
                        ? v[3] * x + v[6]
                        : std::pow(std::max(0.f, v[1] * x + v[2]), v[0]) + (kind < 3 ? v[3] : v[5]);
            } else
                return;
            if (!(y >= -.01f && y <= 1.1f))
                return;
            err = std::max(err, std::abs(y - linearize(x)));
            lin = std::max(lin, std::abs(y - x));
            levels[i][j] = y;
        }
    }
    matrix = base.inv() * matrix;
    if (norm(matrix - Matx33f::eye(), NORM_INF) < .003 && std::min(err, lin) < .0005) {
        im.encoding = err < lin ? "srgb" : "linear";
        return;
    }
    im.encoding = "icc";
    if (convert) {
        im.raw = im.raw.clone();
        im.raw.forEach<Vec3w>([&](Vec3w &p, const int *) {
            auto v = matrix * V3(levels[p[0]][0], levels[p[1]][1], levels[p[2]][2]);
            for (int j = 0; j < 3; j++)
                p[j] = cvRound(unit(v[j]) * 65535);
        });
    }
}
void metadata(Image &im, const Bytes &data, const Mat &rgb, int encoding) {
    im.original = rgb;
    im.bits = rgb.elemSize1() * 8;
    im.tiff = data[0] == 'I' || data[0] == 'M';
    im.encoding = im.tiff ? "linear" : "srgb";
    try {
        tags(im, data);
    } catch (const std::exception &) {
    }
    try {
        profile(im, encoding == 0);
    } catch (const std::exception &) {
    }
    if (encoding >= 0)
        im.linear = encoding == 1 || (encoding == 0 && im.encoding != "srgb");
    if (im.capture.when.empty() && im.model.footer)
        try {
            watermark(im);
        } catch (const std::exception &) {
        }
    if (im.capture.when.empty()) {
        string name = im.path.stem().u8string();
        std::smatch m;
        if (name == "demo")
            im.capture.when = "2026-11-24T22:55:00+08:00";
        else if (
            std::regex_search(
                name, m,
                std::regex(
                    R"((20\d\d)[-_. ]?(\d\d)[-_. ]?(\d\d)[T _.-]+(\d\d)[-_.:]?(\d\d)(?:[.:_-](\d{1,3})|(\d\d))?)"))) {
            bool win = m[6].length() == 1;
            string sec = win            ? std::to_string(6 * std::stoi(m[6]))
                         : m[6].matched ? m[6].str()
                         : m[7].matched ? m[7].str()
                                        : "00";
            if (sec.size() == 1)
                sec = "0" + sec;
            im.capture.when = m[1].str() + "-" + m[2].str() + "-" + m[3].str() + "T" + m[4].str() +
                              ":" + m[5].str() + ":" + sec +
                              (win || name.find("UTC") != string::npos ? "+00:00" : "+08:00");
            im.capture.source = "文件名";
        }
    }
    try {
        if (!im.capture.when.empty())
            ephemeris(im.capture);
    } catch (const std::runtime_error &e) {
        if (std::string(e.what()) != "time")
            throw;
        im.capture.when.clear();
        im.capture.source = "时间无效或超出离线星历范围";
    }
    im.fingerprint = fingerprint(im, rgb);
}
} // namespace mp
