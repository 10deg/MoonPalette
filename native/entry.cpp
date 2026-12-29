#include "moon.hpp"
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <shellapi.h>
#else
#import <AppKit/AppKit.h>
#include <unistd.h>
#endif
#include <chrono>
#include <sstream>
#include <iomanip>
#include <stdexcept>
#include <string_view>
#include <algorithm>
#include <cstdlib>

namespace mp {
#ifdef _WIN32
Bytes embedded(const Path &name, size_t limit) {
    static constexpr const wchar_t *names[] = {
#include "resources.inc"
    };
    size_t i = 0;
    while (i < std::size(names) && name != names[i])
        ++i;
    if (i == std::size(names))
        throw std::runtime_error("resource");
    HRSRC entry = FindResourceW(nullptr, MAKEINTRESOURCEW(101 + i), RT_RCDATA);
    DWORD size = entry ? SizeofResource(nullptr, entry) : 0;
    if (!size || size > limit)
        throw std::runtime_error("resource size");
    auto p = static_cast<const unsigned char *>(LockResource(LoadResource(nullptr, entry)));
    if (!p)
        throw std::runtime_error("resource data");
    return Bytes(p, p + size);
}

void save(const Path &destination, const Bytes &data, bool replace) {
    // Never expose an incomplete export and never overwrite an unrelated temp file.
    Path tmp = destination;
    tmp += L"." + std::to_wstring(GetCurrentProcessId()) + L".tmp";
    HANDLE file = CreateFileW(tmp.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                              FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        throw std::runtime_error("save");
    DWORD written = 0;
    bool ok = WriteFile(file, data.data(), DWORD(data.size()), &written, nullptr) &&
              written == data.size();
    CloseHandle(file);
    if (!ok ||
        !MoveFileExW(tmp.c_str(), destination.c_str(), replace ? MOVEFILE_REPLACE_EXISTING : 0)) {
        DeleteFileW(tmp.c_str());
        throw std::runtime_error("save");
    }
}
#else
void save(const Path &destination, const Bytes &data, bool replace) {
    // Create the temporary file on the same volume. RENAME_EXCL is an atomic
    // no-clobber operation even when another writer creates the target first.
    std::string tmp = (destination.parent_path() / ".moonpalette.XXXXXX").string();
    int fd = mkstemp(tmp.data());
    if (fd < 0)
        throw std::runtime_error("save");
    size_t pos = 0;
    while (pos < data.size()) {
        auto n = ::write(fd, data.data() + pos, std::min<size_t>(data.size() - pos, 1 << 24));
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        pos += n;
    }
    if (::close(fd) || pos != data.size() ||
        renamex_np(tmp.c_str(), destination.c_str(), replace ? 0 : RENAME_EXCL)) {
        unlink(tmp.c_str());
        throw std::runtime_error("save");
    }
}
#endif
int window(Path home, Path photo, Path capture, std::wstring scenario = {});
int bench(const Path &home, const Path &file, const Path &base, int count, bool linear) {
    using Clock = std::chrono::steady_clock;
    std::ostringstream report;
    report << std::setprecision(12);
    for (int i = 0; i < count; i++) {
        auto start = Clock::now();
        auto image = open(file, home / L"lroc.dat", linear);
        auto preview = image.previewView({});
        auto middle = Clock::now();
        auto png = image.exportFile({}, false);
        auto done = Clock::now();
        report << "seconds " << std::chrono::duration<double>(middle - start).count() << " "
               << std::chrono::duration<double>(done - middle).count() << " "
               << std::chrono::duration<double>(done - start).count() << "\n";
        if (i + 1 == count) {
            auto &m = image.model;
            report << "monochrome " << m.monochrome << "\n"
                   << "pairs " << m.matches << "\nerror " << m.before << " " << m.after << "\npeak "
                   << m.peak << "\nfooter " << m.footer << "\nsky " << m.sky[0] << " " << m.sky[1]
                   << " " << m.sky[2] << "\nshifts " << m.shifts[0].x << " " << m.shifts[0].y << " "
                   << m.shifts[1].x << " " << m.shifts[1].y << "\ncenter " << m.center[0] << " "
                   << m.center[1] << "\ntarget " << m.target[0] << " " << m.target[1] << "\nmatrix "
                   << m.transform(0, 0) << " " << m.transform(0, 1) << " " << m.transform(1, 0)
                   << " " << m.transform(1, 1) << "\n";
            save(base.wstring() + L".png", png, false);
            save(base.wstring() + L"-mask.png", image.exportFile({}, true), false);
        }
    }
    auto text = report.str();
    save(base.wstring() + L".txt", Bytes(text.begin(), text.end()), false);
    return 0;
}
} // namespace mp
static int run(const mp::Path &home, std::vector<std::wstring> a) {
    mp::setHome(home);
    int n = int(a.size());
    try {
        if (n >= 2 && a[1] == L"--bands-auto")
            return 1; // Retired: never infer channel roles from names or selection order.
        if (n >= 2 && (a[1] == L"--bands" || a[1] == L"--lrgb")) {
            const bool hasL = a[1] == L"--lrgb";
            const int red = hasL ? 3 : 2, outIndex = red + 3;
            int palette = -1;
            mp::BandShadows shadows;
            bool colorSet = false, edgeSet = false;
            while (n >= outIndex + 3 && a[n - 2].rfind(L"--", 0) == 0) {
                const auto &flag = a[n - 2], &value = a[n - 1];
                if (flag == L"--palette" && palette < 0) {
                    for (int i = 0; i < int(std::size(mp::palettes)); ++i)
                        if (value == mp::wide(mp::palettes[i]))
                            palette = i;
                    if (palette < 0)
                        throw std::runtime_error("option");
                } else if ((flag == L"--shadow-color" && !colorSet) ||
                           (flag == L"--edge-protection" && !edgeSet)) {
                    if (value.empty() || value.size() > 3 || value.find_first_not_of(L"0123456789") != std::wstring::npos)
                        throw std::runtime_error("option");
                    if (flag == L"--shadow-color") {
                        shadows.color = std::stoi(value);
                        colorSet = true;
                    } else {
                        shadows.edge = std::stoi(value);
                        edgeSet = true;
                    }
                } else
                    throw std::runtime_error("option");
                n -= 2;
            }
            if (n <= outIndex || n > outIndex + 3)
                return 1;
            mp::BandFiles files{a[red], a[red + 1], a[red + 2], hasL ? a[2] : L""};
            auto mode = mp::BandColor::Auto;
            bool stretch = true;
            if (n > outIndex + 1) {
                const auto &option = a[outIndex + 1];
                if (option == L"wac2")
                    mode = mp::BandColor::Wac;
                else if (option == L"wac2-spatial")
                    mode = mp::BandColor::Spatial;
                else if (option == L"direct")
                    mode = mp::BandColor::Direct;
                else if (option == L"auto-keep")
                    stretch = false;
                else if (option != L"auto")
                    throw std::runtime_error("option");
            }
            float gain = 0;
            if (n == outIndex + 3) {
                if (mode == mp::BandColor::Auto)
                    throw std::runtime_error("option");
                size_t used;
                const auto &value = a[outIndex + 2];
                gain = std::stof(value, &used);
                if (used != value.size() ||
                    std::find(mp::bandGains.begin(), mp::bandGains.end(), gain) == mp::bandGains.end())
                    throw std::runtime_error("option");
            }
            if (mode == mp::BandColor::Direct && (colorSet || edgeSet))
                throw std::runtime_error("option");
            auto composite = mp::composeBands(files, mode, gain, stretch, palette, shadows);
            const mp::Path out(a[outIndex]);
            mp::save(out / L"output.tif", mp::output(composite.frame, mp::Format::Tiff, 16), false);
            mp::save(out / L"report.json", mp::Bytes(composite.report.begin(), composite.report.end()), false);
            return 0;
        }
        if (n > 2 && a[2] == L"@demo" &&
            (a[1] == L"--capture" || a[1] == L"--limb" || a[1] == L"--geometry" ||
             a[1] == L"--geometry-cgi" || a[1] == L"--appearance" || a[1] == L"--verify"))
            a[2] = (home / L"demo.png").wstring();
        if (n == 3 && a[1] == L"--highlights")
            return mp::checkHighlights(a[2]);
        if ((n == 4 || n == 8 || (n == 5 && a[1] == L"--appearance")) &&
            (a[1] == L"--geometry" || a[1] == L"--geometry-cgi" || a[1] == L"--appearance")) {
            mp::checkGeometry();
            mp::Album album;
            album.frames.push_back(
                mp::loadFrame(a[2], home, [](int k) { return k != 2 && k != -1; }));
            album.useCGI = a[1] == L"--geometry-cgi";
            if (n == 5) {
                album.reference = mp::loadFrame(a[4], home, [](int k) { return k != 2 && k != -1; }).image;
                album.referenceCapture = album.reference->capture;
            }
            // Compare standards independently of display palettes.
            if (a[1] == L"--geometry")
                album.current().edit().choosePalette(0);
            auto original = album;
            original.useCGI = !album.useCGI;
            auto &f = album.current();
            const mp::Path out(a[3]);
            if (n == 8) {
                f.capture = {a[4] == L"-" ? "" : mp::utf8(a[4]), "diagnostic", std::stod(a[5]),
                             std::stod(a[6]), std::stod(a[7])};
            }
            if (n == 8 || album.useCGI || album.reference)
                mp::calibrateGroup(album);
            const auto &m = f.image->model;
            auto bytes = mp::report(album);
            mp::save(out / L"report.json", bytes, false);
            std::ostringstream points;
            points << std::setprecision(10)
                   << "atlas_x,atlas_y,x,y,input_rg,input_bg,ref_rg,ref_bg\n";
            for (auto &p : m.samples) {
                points << p.atlas.x << ',' << p.atlas.y << ',' << p.pt.x << ',' << p.pt.y << ','
                       << p.x[0] << ',' << p.x[1] << ',' << p.y[0] << ',' << p.y[1] << '\n';
            }
            auto s = points.str();
            mp::save(out / L"points.csv", mp::Bytes(s.begin(), s.end()), false);
            auto restored = mp::restore(original, bytes);
            auto preview = mp::develop(f, false);
            if (restored.useCGI != album.useCGI ||
                cv::norm(preview, mp::develop(restored.current(), false), cv::NORM_INF) != 0)
                throw std::runtime_error("roundtrip");
            mp::save(out / L"preview.png", mp::encode(preview, mp::Format::Png, 8), false);
            mp::save(out / L"output.png", mp::output(f, mp::Format::Png, 16), false);
            return 0;
        }
        if (n == 4 && a[1] == L"--limb") {
            auto frame = mp::loadFrame(a[2], home, [](int k) { return k != 2 && k != -1; });
            const mp::Path out(a[3]);
            mp::save(out / L"mask.png", mp::output(frame, mp::Format::Mask, 16), false);
            for (int mode = -1; mode < 3; mode++) {
                frame.edit().defringe = mode >= 0;
                frame.edit().limb = std::max(0, mode);
                for (int invert = 0; invert <= 3; invert++) {
                    frame.edit().invert = invert;
                    auto stem = std::wstring(mode < 0 ? L"off" : mp::wide(mp::limbs[mode])) + L"-" +
                                mp::wide(mp::inverts[invert]);
                    mp::save(out / (stem + L".png"), mp::output(frame, mp::Format::Png, 8), false);
                    if (mode == 0 && invert == 3) {
                        mp::save(out / L"preview.png",
                                 mp::encode(mp::develop(frame, false), mp::Format::Png, 8), false);
                        cv::Rect crop(0, 0, std::min(640, frame.image->raw.cols),
                                      std::min(256, frame.image->raw.rows));
                        mp::save(out / L"detail.png",
                                 mp::encode(mp::limbDetail(frame, crop), mp::Format::Png, 8),
                                 false);
                        frame.only = false;
                        mp::save(out / L"black-sky.png", mp::output(frame, mp::Format::Png, 8),
                                 false);
                        frame.only = true;
                    }
                }
            }
            return 0;
        }
        if (n == 4 && a[1] == L"--verify")
            return mp::verify(home, a[2], a[3]);
        if (n == 4 && (a[1] == L"--cases" || a[1] == L"--color-cases")) {
            auto in = mp::Path(a[2]), out = mp::Path(a[3]);
            int n = 0;
            std::ostringstream log;
            for (auto &file : std::filesystem::directory_iterator(in)) {
                if (file.path().extension() != L".tif")
                    continue;
                ++n;
                int choice = 0;
                try {
                    mp::Album group;
                    group.frames.push_back(mp::loadFrame(file.path(), home, [&](int kind) {
                        choice = kind;
                        return kind != 2 && kind != -1;
                    }));
                    if (a[1] == L"--color-cases")
                        group.current().edit().choosePalette(0);
                    mp::save(out / (file.path().stem().wstring() + L".json"), mp::report(group),
                             false);
                    if (a[1] == L"--color-cases") {
                        auto stem = file.path().stem().wstring();
                        mp::save(out / (stem + L".png"),
                                 mp::output(group.current(), mp::Format::Png, 16), false);
                        group.useCGI = true;
                        mp::calibrateGroup(group);
                        mp::save(out / (stem + L".cgi.json"), mp::report(group), false);
                        mp::save(out / (stem + L".cgi.png"),
                                 mp::output(group.current(), mp::Format::Png, 16), false);
                    }
                    log << file.path().filename().u8string() << ",ok," << group.current().count()
                        << "\n";
                } catch (const mp::Cancelled &) {
                    if (choice != 2)
                        throw;
                    log << file.path().filename().u8string() << ",blood,0\n";
                } catch (const std::runtime_error &e) {
                    if (choice != -1 || std::string(e.what()) != "landmarks")
                        throw;
                    log << file.path().filename().u8string() << ",unconfirmed,0\n";
                }
            }
            if (n == 0)
                return 1;
            auto values = log.str();
            mp::save(out / L"cases.csv", mp::Bytes(values.begin(), values.end()), false);
            return 0;
        }
        if (n >= 5 && a[1] == L"--methods") {
            mp::Album group;
            for (int i = 3; i < n; i++)
                group.frames.push_back(
                    mp::loadFrame(a[i], home, [](int k) { return k != 2 && k != -1; }));
            std::ostringstream csv;
            csv << "method,sites,frames_accepted,fields_accepted,after,seconds\n";
            for (int j = 0; j < int(std::size(mp::schemes)); j++) {
                group.algorithm = j;
                auto start = std::chrono::steady_clock::now();
                mp::calibrateGroup(group);
                int total = 0, fields = 0;
                double err = 0;
                for (auto &f : group.frames)
                    if (f.calibrated) {
                        total++;
                        fields += !f.calibrated->jointField.empty();
                        err += f.calibrated->after;
                        if (!cv::checkRange(cv::Mat(f.calibrated->transform)) ||
                            (!f.calibrated->jointField.empty() &&
                             !cv::checkRange(f.calibrated->jointField)))
                            throw std::runtime_error("range");
                    }
                auto sites = std::count(group.csv.begin(), group.csv.end(), '\n');
                if (sites < 2)
                    throw std::runtime_error("joint");
                csv << mp::schemes[j] << ',' << sites - 1 << ',' << total << ',' << fields << ','
                    << err / std::max(1, total) << ','
                    << std::chrono::duration<double>(std::chrono::steady_clock::now() - start)
                           .count()
                    << "\n";
            }
            auto s = csv.str();
            mp::save(a[2], mp::Bytes(s.begin(), s.end()), false);
            return 0;
        }
        if (n >= 4 && (a[1] == L"--inspect" || a[1] == L"--joint-geometry")) {
            mp::Album group;
            for (int i = 3; i < n; i++) {
                group.frames.push_back(
                    mp::loadFrame(a[i], home, [](int k) { return k != 2 && k != -1; }));
                if (a[1] == L"--joint-geometry") {
                    if (i + 4 >= n)
                        return 1;
                    group.frames.back().capture = {mp::utf8(a[i + 1]), "diagnostic",
                                                   std::stod(a[i + 2]), std::stod(a[i + 3]),
                                                   std::stod(a[i + 4])};
                    i += 4;
                }
            }
            mp::calibrateGroup(group);
            if (a[1] == L"--joint-geometry")
                mp::save(a[2] + L".csv", mp::Bytes(group.csv.begin(), group.csv.end()), false);
            mp::save(a[2], mp::report(group), false);
            return 0;
        }
        if (n >= 4 && a[1] == L"--bench")
            return mp::bench(home, a[2], a[3], n > 4 ? std::clamp(std::stoi(a[4]), 1, 10) : 1,
                             n > 5 && a[5] == L"linear");
        if (n == 4 && a[1] == L"--formats") {
            auto image = mp::open(a[2], home / L"lroc.dat", false);
            for (int bits : {8, 16}) {
                auto stem = a[3] + std::to_wstring(bits);
                mp::save(stem + L".png", image.exportFile({}, false, mp::Format::Png, bits), false);
                mp::save(stem + L".tif", image.exportFile({}, false, mp::Format::Tiff, bits),
                         false);
                mp::save(stem + L"-mask.png", image.exportFile({}, true, mp::Format::Png, bits),
                         false);
            }
            mp::save(a[3] + L"8.jpg", image.exportFile({}, false, mp::Format::Jpeg, 8), false);
            return 0;
        }
        if ((n == 4 || n == 5) && a[1] == L"--capture")
            return mp::window(home, a[2], a[3], n == 5 ? a[4] : L"");
        return mp::window(home, n > 1 ? mp::Path(a[1]) : mp::Path{}, {});
    } catch (const std::exception &e) {
        if (n == 3 && a[1] == L"--highlights")
            return 1;
        if (n >= 4 && a[1] != L"--inspect" && a[1] != L"--methods") {
            auto msg = std::string(e.what());
            try {
                int index = a[1] == L"--lrgb" ? 6 : a[1] == L"--bands" ? 5 : 3;
                mp::save(a.at(index) + L".error", mp::Bytes(msg.begin(), msg.end()), false);
            } catch (...) {
            }
        } else if (a.size() < 2 || (a[1] != L"--inspect" && a[1] != L"--methods")) {
#ifdef _WIN32
            MessageBoxW(nullptr, L"无法启动，请检查程序文件是否完整。", L"MoonPalette",
                        MB_ICONERROR);
#else
            fprintf(stderr, "MoonPalette: %s\n", e.what());
            if (n <= 2) {
                [NSApplication sharedApplication];
                NSAlert *alert = [NSAlert new];
                alert.messageText = @"无法启动，请检查程序文件是否完整。";
                [alert runModal];
            }
#endif
        }
        return 1;
    }
}
#ifdef _WIN32
int WINAPI wWinMain(HINSTANCE, HINSTANCE, LPWSTR, int) {
    auto aware = reinterpret_cast<BOOL(WINAPI *)(HANDLE)>(
        GetProcAddress(GetModuleHandleW(L"user32.dll"), "SetProcessDpiAwarenessContext"));
    if (!aware || !aware(reinterpret_cast<HANDLE>(-4)))
        SetProcessDPIAware();
    wchar_t path[32768];
    if (!GetModuleFileNameW(nullptr, path, 32768))
        return 1;
    auto home = FindResourceW(nullptr, MAKEINTRESOURCEW(101), RT_RCDATA)
                    ? mp::resourceRoot
                    : mp::Path(path).parent_path() / L"data";
    int n = 0;
    auto args = CommandLineToArgvW(GetCommandLineW(), &n);
    if (!args)
        return 1;
    std::vector<std::wstring> a(args, args + n);
    LocalFree(args);
    return run(home, std::move(a));
}
#else
int main(int argc, char **argv) {
    @autoreleasepool {
        std::vector<std::wstring> args;
        for (int i = 0; i < argc; ++i)
            if (std::string_view(argv[i]).substr(0, 5) != "-psn_")
                args.push_back(mp::wide(argv[i]));
        auto resources = NSBundle.mainBundle.resourceURL;
        if (!resources)
            return 1;
        return run(mp::Path(resources.fileSystemRepresentation) / "data", std::move(args));
    }
}
#endif
