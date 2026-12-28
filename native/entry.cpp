#include "moon.hpp"
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <shellapi.h>
#include <chrono>
#include <sstream>
#include <iomanip>
#include <stdexcept>
#include <algorithm>
#include <cstdlib>

namespace mp {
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
int window(HINSTANCE instance, Path home, Path photo, Path capture, std::wstring scenario = {});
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
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, LPWSTR, int) {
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
    mp::setHome(home);
    int n = 0;
    auto args = CommandLineToArgvW(GetCommandLineW(), &n);
    if (!args)
        return 1;
    std::vector<std::wstring> a(args, args + n);
    LocalFree(args);
    try {
        if (n > 2 && a[2] == L"@demo" &&
            (a[1] == L"--capture" || a[1] == L"--limb" || a[1] == L"--geometry" ||
             a[1] == L"--geometry-cgi" || a[1] == L"--appearance" || a[1] == L"--verify"))
            a[2] = (home / L"demo.png").wstring();
        if (n == 3 && a[1] == L"--highlights")
            return mp::checkHighlights(a[2]);
        if ((n == 4 || n == 8) &&
            (a[1] == L"--geometry" || a[1] == L"--geometry-cgi" || a[1] == L"--appearance")) {
            mp::checkGeometry();
            mp::Album album;
            album.frames.push_back(
                mp::loadFrame(a[2], home, [](int k) { return k != 2 && k != -1; }));
            album.useCGI = a[1] == L"--geometry-cgi";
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
            if (n == 8 || album.useCGI)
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
            return mp::bench(home, a[2], a[3], n > 4 ? std::clamp(_wtoi(a[4].c_str()), 1, 10) : 1,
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
            return mp::window(instance, home, a[2], a[3], n == 5 ? a[4] : L"");
        return mp::window(instance, home, n > 1 ? mp::Path(a[1]) : mp::Path{}, {});
    } catch (const std::exception &e) {
        if (n == 3 && a[1] == L"--highlights")
            return 1;
        if (n >= 4 && a[1] != L"--inspect" && a[1] != L"--methods") {
            auto msg = std::string(e.what());
            try {
                mp::save(a[3] + L".error", mp::Bytes(msg.begin(), msg.end()), false);
            } catch (...) {
            }
        } else if (a.size() < 2 || (a[1] != L"--inspect" && a[1] != L"--methods"))
            MessageBoxW(nullptr, L"无法启动，请检查程序文件是否完整。", L"MoonPalette",
                        MB_ICONERROR);
        return 1;
    }
}
