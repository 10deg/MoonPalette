#include "moon.hpp"
#include <opencv2/imgproc.hpp>
#include <zlib.h>
#include <sstream>
namespace mp {
using namespace cv;
using std::string;
using std::wstring;
wstring extension(const Frame &f, Format fmt) {
    if (fmt == Format::Report)
        return L"json";
    if (fmt == Format::Csv)
        return L"csv";
    if (fmt == Format::Jpeg)
        return L"jpg";
    if (fmt == Format::Cutout || fmt == Format::Original)
        return f.image->tiff ? L"tif" : L"png";
    return fmt == Format::Linear || fmt == Format::Tiff ? L"tif" : L"png";
}
Bytes output(const Frame &f, Format fmt, int bits, int target, bool separate) {
    bool raw = fmt == Format::Original, transparent = separate || fmt == Format::Cutout || raw;
    bool mask = fmt == Format::Mask;
    auto &im = *f.image;
    if ((transparent || mask) && !f.count())
        throw std::runtime_error("landmarks");
    if ((transparent && fmt == Format::Jpeg) || (fmt == Format::Jpeg && bits != 8) || target < 0 ||
        target > f.count())
        throw std::runtime_error("format");
    if (raw)
        bits = im.bits;
    auto orientation = plan(f);
    Mat alpha;
    if (mask || transparent) {
        alpha = orientation.apply(opacity(f, true, target));
        if (mask)
            return encode(alpha, Format::Png, bits, true);
    }
    Mat bgr;
    if (raw || (target && f.active && !f.visited[target] && im.linear == (fmt == Format::Linear))) {
        cvtColor(raw ? im.original : im.raw, bgr, COLOR_RGB2BGR);
    } else
        bgr = develop(f, true, fmt == Format::Linear, target, transparent);
    bgr = orientation.apply(bgr);
    if (!transparent)
        return encode(bgr, fmt, bits);
    if (bits == 8) {
        if (bgr.depth() == CV_16U)
            bgr.convertTo(bgr, CV_8U, 1. / 257);
        alpha.convertTo(alpha, CV_8U, 1. / 257);
    } else if (bits == 32)
        alpha.convertTo(alpha, CV_32F, 1. / 65535);
    Mat rgba;
    cv::cvtColor(bgr, rgba, COLOR_BGR2BGRA);
    insertChannel(alpha, rgba, 3);
    rgba.setTo(Scalar(), alpha == 0);
    if (fmt == Format::Original || fmt == Format::Cutout)
        fmt = im.tiff ? Format::Tiff : Format::Png;
    return encode(rgba, fmt, bits, false, raw ? &im.icc : nullptr);
}
// A ZIP32 writer with UTF-8 names and explicit size limits. No temporary extract directory.
struct Zip {
    Bytes bytes, central;
    uint16_t count = 0;
    static void put(Bytes &b, uint32_t n, int k = 4) {
        for (int i = 0; i < k; i++) {
            b.push_back(n & 255);
            n >>= 8;
        }
    }
    void add(const string &name, const Bytes &src) {
        if (count == 65535 || src.size() > 0x7fffffffu || name.size() > 65535 ||
            name.find_first_of("/\\:") != string::npos)
            throw std::runtime_error("size");
        uint32_t offset = bytes.size(), crc = crc32(0, src.data(), src.size());
        Bytes deflated;
        bool compress = name.size() >= 4 && name.substr(name.size() - 4) == ".tif";
        if (compress) {
            z_stream stream{};
            deflated.resize(compressBound(src.size()) + 64);
            if (deflateInit2(&stream, 2, Z_DEFLATED, -15, 8, Z_DEFAULT_STRATEGY) != Z_OK)
                throw std::runtime_error("zip");
            stream.next_in = const_cast<Bytef *>(src.data());
            stream.avail_in = src.size();
            stream.next_out = deflated.data();
            stream.avail_out = deflated.size();
            int status = deflate(&stream, Z_FINISH);
            deflateEnd(&stream);
            if (status != Z_STREAM_END)
                throw std::runtime_error("zip");
            deflated.resize(stream.total_out);
        }
        const auto &payload = compress ? deflated : src;
        if (bytes.size() + payload.size() + central.size() + name.size() * 2 + 128 > 0x7fffffffu)
            throw std::runtime_error("size");
        auto common = [&](Bytes &b) {
            put(b, 20, 2);
            put(b, 0x0800, 2);
            put(b, compress ? 8 : 0, 2);
            put(b, 0x00210000);
            put(b, crc);
            put(b, payload.size());
            put(b, src.size());
            put(b, name.size(), 2);
            put(b, 0, 2);
        };
        put(bytes, 0x04034b50);
        common(bytes);
        bytes.insert(bytes.end(), name.begin(), name.end());
        bytes.insert(bytes.end(), payload.begin(), payload.end());
        put(central, 0x02014b50);
        put(central, 20, 2);
        common(central);
        put(central, 0, 2);
        put(central, 0);
        put(central, 0);
        put(central, offset);
        central.insert(central.end(), name.begin(), name.end());
        count++;
    }
    Bytes finish() {
        auto offset = bytes.size();
        bytes.insert(bytes.end(), central.begin(), central.end());
        put(bytes, 0x06054b50);
        put(bytes, 0);
        put(bytes, count, 2);
        put(bytes, count, 2);
        put(bytes, central.size());
        put(bytes, offset);
        put(bytes, 0, 2);
        return std::move(bytes);
    }
};
Bytes archive(const Album &a, Format fmt, int bits, Scope scope, bool transparent) {
    if (fmt == Format::Report)
        return report(a);
    if (fmt == Format::Csv) {
        if (a.csv.empty())
            throw std::runtime_error("joint");
        return Bytes(a.csv.begin(), a.csv.end());
    }
    auto &f = a.current();
    if (scope == Scope::Merged || scope == Scope::Current)
        return output(f, fmt, bits, scope == Scope::Current ? f.active : 0, transparent);
    Zip z;
    if (scope == Scope::Each) {
        if (f.count() < 2 || !f.active || fmt == Format::Jpeg)
            throw std::runtime_error("format");
        for (int k = 1; k <= f.count(); k++)
            z.add(f.image->name().stem().u8string() + "_moon" + std::to_string(k) + "." +
                      utf8(extension(f, fmt)),
                  output(f, fmt, bits, k, true));
    } else {
        int i = 0;
        for (auto &frame : a.frames) {
            i++;
            string stem = (i < 10 ? "0" : "") + std::to_string(i) + "_" +
                          frame.image->name().stem().u8string() + "_palette";
            z.add(stem + "." + utf8(extension(frame, fmt)), output(frame, fmt, bits, 0, transparent));
            Album a1;
            a1.frames = {frame};
            a1.reference = a.reference;
            a1.refCrop = a.refCrop;
            a1.refEncoding = a.refEncoding;
            a1.referenceCapture = a.referenceCapture;
            z.add(stem + ".json", report(a1));
        }
        if (!a.csv.empty())
            z.add("consensus.csv", Bytes(a.csv.begin(), a.csv.end()));
        if (a.frames.size() > 1)
            z.add("joint.json", report(a));
    }
    return z.finish();
}
} // namespace mp
