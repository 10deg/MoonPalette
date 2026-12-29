#include "moon.hpp"
#include "mp_version.hpp"
#include <opencv2/geometry.hpp>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>
#ifdef _WIN32
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <objidl.h>
#include <gdiplus.h>
#include <shellapi.h>
#include <commdlg.h>
#include <shlobj.h>
#else
#import <AppKit/AppKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#endif
#include <thread>
#include <future>
#include <chrono>
#include <map>
#include <deque>
#include <numeric>
#include <condition_variable>
#include <fstream>
#include <cwchar>
#include <cwctype>
#include <algorithm>
#include <cmath>

namespace mp {
using std::to_wstring;
using std::vector;
using std::wstring;
using Action = std::function<void()>;
#ifdef _WIN32
constexpr UINT complete = WM_APP + 1, askChoice = WM_APP + 2;
#else
using HDC = CGContextRef;
using COLORREF = uint32_t;
using UINT = unsigned;
struct RECT { int left, top, right, bottom; };
constexpr COLORREF RGB(int r, int g, int b) { return r | (g << 8) | (b << 16); }
constexpr int GetRValue(COLORREF c) { return c & 255; }
constexpr int GetGValue(COLORREF c) { return (c >> 8) & 255; }
constexpr int GetBValue(COLORREF c) { return (c >> 16) & 255; }
constexpr UINT DT_LEFT = 0, DT_CENTER = 1, DT_RIGHT = 2, DT_WORDBREAK = 16;
constexpr int VK_RETURN = 13, VK_ESCAPE = 27, VK_SPACE = 32, VK_TAB = 9, VK_DELETE = 127,
              VK_LEFT = 256, VK_UP = 257, VK_RIGHT = 258, VK_DOWN = 259, VK_F11 = NSF11FunctionKey,
              VK_OEM_PLUS = '=', VK_ADD = '+', VK_OEM_MINUS = '-', VK_SUBTRACT = '_';
#endif
constexpr COLORREF bg = RGB(21, 23, 27), band = RGB(25, 28, 32), head = RGB(27, 30, 35),
                   sheet = RGB(14, 16, 20), ink = RGB(225, 230, 238), muted = RGB(162, 173, 189),
                   blue = RGB(158, 198, 255), line = RGB(52, 57, 67), accent = RGB(33, 54, 80),
                   rail = RGB(65, 71, 79), black = RGB(0, 0, 0);
constexpr COLORREF body = RGB(23, 25, 29), hoverFill = RGB(42, 48, 57), disabled = RGB(103, 110, 122),
                   checked = RGB(199, 224, 255), checkedBorder = RGB(77, 113, 154),
                   entryText = RGB(184, 215, 255), entryBorder = RGB(57, 62, 71),
                   entryFocus = RGB(128, 180, 253), knob = RGB(237, 243, 255);
constexpr COLORREF channels[] = {RGB(255, 130, 126), RGB(105, 218, 176), RGB(123, 182, 255)};
constexpr wchar_t title[] = L"MoonPalette " MP_VERSION_W L"  彩月调色盘 ©10deg";
RECT box(int l, int t, int w, int h) {
    return {l, t, l + w, t + h};
}
bool inside(RECT r, int x, int y) {
    return x >= r.left && x < r.right && y >= r.top && y < r.bottom;
}
// Layout and input use 96-dpi units. Round shared edges once and render the
// glyphs directly into the physical back buffer, without resampling the UI.
static int screenDpi = 96;
static int physical(int n) {
    return int(std::lround(double(n) * screenDpi / 96));
}
static int logical(int n) {
    return int(std::lround(double(n) * 96 / screenDpi));
}
static RECT device(RECT r) {
    return {physical(r.left), physical(r.top), physical(r.right), physical(r.bottom)};
}
#ifdef _WIN32
static void clipTo(HDC dc, int x, int y, int r, int b) {
    IntersectClipRect(dc, physical(x), physical(y), physical(r), physical(b));
}
// Use GDI+ for subpixel edges, leaving the large image blits on GDI.
struct Drawing {
    ULONG_PTR token{};
    Drawing() {
        Gdiplus::GdiplusStartupInput input;
        Gdiplus::GdiplusStartup(&token, &input, nullptr);
    }
    ~Drawing() {
        if (token)
            Gdiplus::GdiplusShutdown(token);
    }
};
static Gdiplus::Color paintColor(COLORREF c, BYTE alpha = 255) {
    return {alpha, GetRValue(c), GetGValue(c), GetBValue(c)};
}
void rect(HDC dc, RECT r, COLORREF color, int radius = 0) {
    r = device(r);
    radius = physical(radius);
    if (r.right <= r.left || r.bottom <= r.top || !RectVisible(dc, &r))
        return;
    if (radius) {
        Gdiplus::Graphics g(dc);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        g.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHalf);
        Gdiplus::SolidBrush b(paintColor(color));
        int w = r.right - r.left, h = r.bottom - r.top;
        int d = std::min({w, h, 2 * radius});
        if (w == d && h == d) {
            g.FillEllipse(&b, int(r.left), int(r.top), d, d);
            return;
        }
        Gdiplus::GraphicsPath path;
        path.AddArc(int(r.left), int(r.top), d, d, 180, 90);
        path.AddArc(int(r.right) - d, int(r.top), d, d, 270, 90);
        path.AddArc(int(r.right) - d, int(r.bottom) - d, d, d, 0, 90);
        path.AddArc(int(r.left), int(r.bottom) - d, d, d, 90, 90);
        path.CloseFigure();
        g.FillPath(&b, &path);
        return;
    }
    HBRUSH brush = CreateSolidBrush(color);
    FillRect(dc, &r, brush);
    DeleteObject(brush);
}
// Resolve the family the OS actually selected. A substitute may contain 月 yet use
// different metrics. Use the same outline font in controls, notes and in-place edits.
static wstring fontFamily(HDC dc) {
    wstring fallback;
    for (auto name : {L"Microsoft YaHei UI", L"Microsoft YaHei", L"PingFang SC", L"Noto Sans CJK SC",
                      L"Hiragino Sans GB", L"Heiti SC", L"SimHei", L"SimSun"}) {
        HFONT test = CreateFontW(-20, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                                 OUT_TT_ONLY_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY,
                                 DEFAULT_PITCH, name);
        if (!test)
            continue;
        auto saved = SelectObject(dc, test);
        wchar_t actual[LF_FACESIZE]{};
        GetTextFaceW(dc, LF_FACESIZE, actual);
        WORD idx[6]{};
        DWORD n = GetGlyphIndicesW(dc, L"配色月亮Aa", 6, idx, GGI_MARK_NONEXISTING_GLYPHS);
        SelectObject(dc, saved);
        DeleteObject(test);
        if (n == 6 && std::all_of(idx, idx + 6, [](WORD i) { return i && i != 0xffff; })) {
            if (!_wcsicmp(actual, name))
                return actual;
            if (fallback.empty())
                fallback = actual;
        }
    }
    return fallback.empty() ? L"Microsoft YaHei UI" : fallback;
}
static HFONT interfaceFont(HDC dc, int logicalSize, int weight = 400) {
    struct Fonts {
        std::map<std::pair<int, int>, HFONT> cache;
        ~Fonts() {
            for (auto &entry : cache)
                DeleteObject(entry.second);
        }
    };
    static const wstring family = fontFamily(dc);
    static Fonts fonts;
    int pixels = physical(logicalSize);
    auto &font = fonts.cache[{pixels, weight}];
    if (!font)
        font = CreateFontW(-pixels, 0, 0, 0, weight, FALSE, FALSE, FALSE, DEFAULT_CHARSET,
                           OUT_TT_ONLY_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH,
                           family.c_str());
    return font;
}
void text(HDC dc, RECT r, const wstring &s, int size, COLORREF c = ink, int weight = 400,
          UINT align = DT_LEFT) {
    r = device(r);
    if (!RectVisible(dc, &r) || s.empty())
        return;
    auto old = SelectObject(dc, interfaceFont(dc, size, weight));
    SetBkMode(dc, TRANSPARENT);
    SetTextColor(dc, c);
    UINT flags = align | DT_NOPREFIX;
    if (!(align & DT_WORDBREAK))
        flags |= DT_VCENTER | DT_SINGLELINE | DT_END_ELLIPSIS;
    DrawTextW(dc, s.c_str(), int(s.size()), &r, flags);
    SelectObject(dc, old);
}
#else
#include "macos/drawing.hpp"
#endif
void bitmap(HDC dc, RECT r, const cv::Mat &source) {
    r = device(r);
    const int w = r.right - r.left, h = r.bottom - r.top;
    if (w <= 0 || h <= 0 || source.empty() || !RectVisible(dc, &r))
        return;
    // Resample the photo once at device resolution. Driver stretch modes can
    // introduce steps on the limb, especially at fractional zoom and DPI.
    cv::Mat img;
    if (w == source.cols && h == source.rows)
        img = source.isContinuous() ? source : source.clone();
    else if (w <= source.cols && h <= source.rows)
        cv::resize(source, img, cv::Size(w, h), 0, 0, cv::INTER_AREA);
    else {
        RECT clip{}, visible{};
        if (GetClipBox(dc, &clip) == ERROR || !IntersectRect(&visible, &r, &clip))
            return;
        // At large zoom factors allocate only the visible portion of the photo.
        double sx = double(source.cols) / w, sy = double(source.rows) / h;
        cv::Matx23d map(sx, 0, (visible.left - r.left + .5) * sx - .5,
                        0, sy, (visible.top - r.top + .5) * sy - .5);
        r = visible;
        cv::warpAffine(source, img, map, cv::Size(r.right - r.left, r.bottom - r.top),
                       cv::INTER_LINEAR | cv::WARP_INVERSE_MAP, cv::BORDER_REPLICATE);
    }
#ifdef _WIN32
    BITMAPINFO info{};
    auto &b = info.bmiHeader;
    b.biSize = sizeof(b);
    b.biWidth = img.cols;
    b.biHeight = -img.rows;
    b.biPlanes = 1;
    b.biBitCount = 32;
    b.biCompression = BI_RGB;
    SetStretchBltMode(dc, HALFTONE);
    SetBrushOrgEx(dc, 0, 0, nullptr);
    StretchDIBits(dc, r.left, r.top, r.right - r.left, r.bottom - r.top, 0, 0, img.cols, img.rows,
                  img.data, &info, DIB_RGB_COLORS, SRCCOPY);
#else
    blit(dc, img, r.left, r.top, false);
#endif
}
enum Symbol {
    Sidebar,
    LayoutReset,
    Tray,
    Down,
    Hist,
    Sort,
    Rows,
    Grid,
    Left90,
    Right90,
    FlipX,
    FlipY,
    Grip,
    Enlarge,
    Shrink,
    Compare,
    Stacked,
    Flag,
    Expand,
    Photos,
    Lab,
    Bookmark,
    Undo,
    Redo,
    Open,
    Up,
    Tune,
    Rotate,
    Info,
    Download,
    Picture,
    Split,
    Arrows,
    Minus,
    Plus,
    Fit,
    Reset,
    Layers,
    Clock,
    External,
    Right,
    Close,
    Spark,
    Wand,
    Compass,
    North,
    South,
    Zenith,
    Celestial
};
const vector<wstring> paletteNames = {L"标准色", L"低饱和", L"暖色增强", L"冷色增强", L"冷暖对比",
                                      L"青橙",   L"紫金",   L"琥珀",     L"经典彩月"};
// Keep stored indices stable while placing the new default and standard side by side.
constexpr int paletteOrder[] = {classicPalette, 0, 1, 2, 3, 4, 5, 6, 7};
static_assert(std::size(paletteOrder) == std::size(palettes));
const vector<wstring> mixes = {L"不混色", L"弱化绿色", L"色差增强", L"三色混合", L"青紫", L"银灰"};
const vector<wstring> directions = {L"原始", L"北极朝上", L"南极朝上", L"天顶朝上", L"北天极朝上"};
const vector<wstring> negativeNames = {L"不反相", L"色度反相", L"全图负片", L"黑底负片"};
const vector<wstring> schemesText = {L"基础彩月",
                                     L"跨日期统一",
                                     L"近色保护",
                                     L"0.29 · 局部双峰色度与跨日期响应",
                                     L"0.28 · 局部色度分布与跨日期响应",
                                     L"0.27 · 地貌与共享材质分项校正",
                                     L"0.26 · 材质混合与双重约束",
                                     L"0.25 · 地理与近色双重约束",
                                     L"0.24 · 独立空间校正与邻点约束",
                                     L"0.23 · 空间与材质向量联合校正",
                                     L"0.22 · 分向色度可信度",
                                     L"0.21 · 材质覆盖与预测可信度",
                                     L"0.20 · 材质响应与蓝绿排序",
                                     L"0.19 · 分区光谱校正与短向量保护",
                                     L"0.18 · Clementine 光谱先验",
                                     L"0.15 · 逐项自适应",
                                     L"0.14 · 地貌与光照交互",
                                     L"0.13 · 局部相关长度",
                                     L"0.11 · 稳健代表色",
                                     L"0.10 · 色差方向与边缘校正",
                                     L"0.9 · 分亮度近色保护",
                                     L"0.8 · 暗区近色保护",
                                     L"0.7 · 两阶段联合",
                                     L"0.6 · 区分度保护",
                                     L"0.5 · 旧版联合"};
const std::array<V3, 3> mixerPresets[] = {
    {V3(100, 0, 0), V3(0, 100, 0), V3(0, 0, 100)},
    {V3(100, 0, 0), V3(20, 70, 10), V3(0, 0, 100)},
    {V3(120, -5, -15), V3(-6, 112, -6), V3(-15, -5, 120)},
    {V3(65, 35, 0), V3(0, 65, 35), V3(35, 0, 65)},
    {V3(75, 0, 25), V3(28, 100, -28), V3(0, 0, 100)},
    {V3(21.26f, 71.52f, 7.22f), V3(21.26f, 71.52f, 7.22f), V3(21.26f, 71.52f, 7.22f)}};
using Slider = std::function<void(int, int)>;
struct Hit {
    RECT area;
    Action action;
    wstring tip;
    Action reset;
};
static int width(RECT r) {
    return r.right - r.left;
}
static int height(RECT r) {
    return r.bottom - r.top;
}
static wstring num(double value, int places = 0) {
    wchar_t buf[80];
    swprintf(buf, 80, L"%.*f", places, value);
    return buf;
}
#ifdef _WIN32
static void stroke(HDC dc, int ax, int ay, int bx, int by, COLORREF color, int w = 1) {
    auto pen = CreatePen(PS_SOLID, physical(w), color);
    auto old = SelectObject(dc, pen);
    MoveToEx(dc, physical(ax), physical(ay), nullptr);
    LineTo(dc, physical(bx), physical(by));
    SelectObject(dc, old);
    DeleteObject(pen);
}
#endif
static void card(HDC dc, RECT r, COLORREF fill = sheet, COLORREF edge = line, int radius = 6) {
    rect(dc, r, edge, radius);
    r = {r.left + 1, r.top + 1, r.right - 1, r.bottom - 1};
    rect(dc, r, fill, radius - 1);
}
static void contain(HDC dc, RECT r, const cv::Mat &img) {
    if (img.empty())
        return;
    double k = std::min(double(width(r)) / img.cols, double(height(r)) / img.rows);
    int w = cvRound(k * img.cols), h = cvRound(k * img.rows);
    bitmap(dc, box(r.left + (width(r) - w) / 2, r.top + (height(r) - h) / 2, w, h), img);
}
static cv::Mat thumbnail(const cv::Mat &src, int side) {
    cv::Mat dst;
    double s = std::min(1., side / double(std::max(src.cols, src.rows)));
    cv::Size size(std::max(1, cvRound(src.cols * s)), std::max(1, cvRound(src.rows * s)));
    cv::resize(src, dst, size, 0, 0, cv::INTER_AREA);
    return dst;
}
static wstring errorText(const std::exception &e) {
    std::string key = e.what();
    if (key == "bands")
        return L"请为 R、G、B 分别选择不同的 8 或 16 位黑白图。L 可复用其中一张。";
    if (key == "band_match")
        return L"通道间共同地貌不足，请检查方向、重叠范围与曝光。";
    if (key == "band_wac")
        return L"未通过 WAC2 月面定位或校色检验，可使用「自动处理」。";
    if (key == "band_field")
        return L"空间校正未通过分区检验，请改用「WAC2 全局校色」。";
    if (key == "landmarks")
        return L"未确认月面，请保留更多月面地貌，或选择仅后期。";
    if (key == "atlas" || key == "file")
        return L"照片或参考数据不可读，请确认文件完整。";
    if (key == "format")
        return L"请检查图片格式、位深及透明通道选项。";
    if (key == "save")
        return L"无法保存，请检查文件是否被占用或目录是否可写。";
    if (key == "time")
        return L"请检查时间与时区，换算为 UTC 后须在 2000 至 2050 年内。";
    if (key == "size")
        return L"图像或压缩包过大，请缩小画布或分别导出。";
    if (key == "report" || key == "option" || key.find("json") != std::string::npos)
        return L"参数文件与当前照片、参考图或版本不符，原有调整未更改。";
    return L"处理失败，请检查输入文件和参数。";
}
enum class Page {
    None,
    Crop,
    Bands,
    Export,
    Setup,
    Observation,
    Info,
    Gallery,
    Edge,
    Inspection,
    About,
    Looks,
    Confirm
};
struct View {
#ifdef _WIN32
    HWND win{}, editBox{};
#else
    __weak NSView *win = nil;
    NSTextField *editBox = nil;
    NSTimer *repaintTimer = nil, *toastTimer = nil, *bandTimer = nil;
    void captureImage();
#endif
    HDC dc{};
    Path data, shot, storage, opening;
    BandFiles bandFiles;
    vector<Path> bandPool;
    bool bandStretch = true;
    std::optional<BandComposite> bandProof;
    BandColor bandMode = BandColor::Auto;
    int bandStrength = defaultBandGain(BandColor::Auto);
    BandShadows bandShadows;
    bool bandPreviewDirty = false;
    std::future<BandComposite> bandRender;
    std::weak_ptr<BandCache> renderingCache;
    BandShadows renderingShadows;
    Action afterBandRender;
    std::optional<Controls> bandLook;
    int bandZoom = 0;
    cv::Point2f bandCenter{.5f, .5f};
    Album doc;
    std::deque<Album> past, future;
    Frame &f() { return doc.current(); }
    Controls &c() { return f().edit(); }
    bool loaded() const { return !doc.frames.empty(); }
    int w = 1536, h = 940, left = 866, columns = 2, viewBottom = 940, pixelW = 1536, pixelH = 940;
    int activeWheel = 1;
    bool orientTray = false;
    int centerY() const { return viewBottom - (left < 550 ? 86 : 45); }
    int imageBottom() const { return centerY() - (orientTray ? 112 : 0); }
    int midY() const { return (43 + imageBottom()) / 2; }
    int dialogScroll = 0, dialogMax = 0;
    wstring scenario;
    int scroll[2]{}, maxScroll[2]{}, film = 0, layout = 0;
    bool side = true, tray = false, focus = false, hist = true, busy = false, dirty = false,
         closing = false;
    bool showMask = true, space = false, autoSum = true, reorder = false, moved = false;
    int histX = -1, histY = 53, histW = 273, histH = 146, bin = -1;
    bool histChannel[3] = {true, true, true};
    int viewMode = 0, lastSingle = 0;
    int curve = 0, mixer = 1, balance = 0, wheels = 0, hue = 0, point = -1;
    int order[9] = {0, 1, 2, 3, 4, 5, 6, 7, 8};
    bool folded[9]{};
    int draggingPanel = -1;
    float zoom = 1, panX = 0, panY = 0, split = .5f;
    int mx = -1, my = -1;
    cv::Mat before, after, overlay, symbols, logo, wheel;
    cv::Mat histData;
    int moonMedian = -1;
    std::map<std::pair<int, int>, cv::Mat> icons;
    std::map<int, cv::Mat> logoSizes;
    std::vector<cv::Mat> thumbs, samples;
    vector<Hit> hits;
    Slider drag;
    Action release;
    std::function<void(wstring)> onEdit;
    std::function<void(int)> menuAction;
    vector<wstring> menuItems;
    RECT menuRect{};
    int menuChoice = -1, menuStep = 29, sideWidth = 0;
    Page page = Page::None;
    Album draft;
    int tab = 0, obIndex = 0, edgeSide = 0, setupEncoding = 0;
    enum class PictureType { Full, Moon, Original, Mask };
    PictureType picture = PictureType::Full;
    Format photoFormat = Format::Tiff, moonFormat = Format::Cutout;
    int bits = 16;
    Scope scope = Scope::Merged;
    wstring message;
    std::thread worker;
    struct Result {
        Album album;
        std::optional<BandComposite> proof;
        wstring error, toast;
        bool load = false, cancel = false;
    };
    std::mutex mutex;
    std::condition_variable wake;
    int answer = 0, question = 0;
    struct Query {
        int code;
        Path path;
    };
    ~View() {
        if (worker.joinable())
            worker.join();
    }
#ifdef _WIN32
    void redraw() { InvalidateRect(win, nullptr, FALSE); }
    void timer(int type, int ms = 0) {
        if (ms)
            SetTimer(win, type, ms, nullptr);
        else
            KillTimer(win, type);
    }
    bool ask(const wchar_t *message, bool cancelDefault = true) {
        return MessageBoxW(win, message, title, MB_YESNO | (cancelDefault ? MB_DEFBUTTON2 : 0)) == IDYES;
    }
    void homePage() {
        ShellExecuteW(win, L"open", L"https://github.com/10deg/MoonPalette", nullptr, nullptr,
                      SW_SHOWNORMAL);
    }
#else
    void redraw() { win.needsDisplay = YES; }
    void timer(int type, int ms = 0);
    bool ask(const wchar_t *message, bool cancelDefault = true);
    void homePage() {
        [NSWorkspace.sharedWorkspace openURL:[NSURL URLWithString:@"https://github.com/10deg/MoonPalette"]];
    }
#endif
    void tick(int type) {
        if (type == 1 && dirty)
            refresh();
        if (type == 2)
            checkBandRender();
        if (type == 7) {
            message.clear();
            redraw();
        }
    }
    void say(wstring s) {
        message = std::move(s);
        timer(7, 5200);
        redraw();
    }
    void remember() {
        if (!loaded())
            return;
        past.push_back(doc);
        if (past.size() > 36)
            past.pop_front();
        future.clear();
    }
    void installAlbum(Album next) {
        if (loaded() && (next.hasComposite() || doc.hasComposite()))
            remember();
        else {
            past.clear();
            future.clear();
        }
        doc = std::move(next);
        thumbs.clear();
        viewMode = 0;
        tray = doc.frames.size() > 1;
        scroll[0] = scroll[1] = 0;
        film = doc.index;
        fit();
        refresh(true);
    }
    void history(bool back) {
        auto &src = back ? past : future;
        auto &dst = back ? future : past;
        if (src.empty() || !loaded())
            return;
        dst.push_back(doc);
        doc = std::move(src.back());
        src.pop_back();
        if (doc.frames.size() != dst.back().frames.size() ||
            doc.current().image != dst.back().current().image) {
            film = doc.index;
            tray = doc.frames.size() > 1;
            thumbs.clear();
            fit();
        }
        refresh(true);
    }
    void fit() {
        zoom = 1;
        panX = panY = 0;
        redraw();
    }
    void change(Action action, bool recalc = false) {
        remember();
        try {
            action();
            if (recalc)
                calibrateGroup(doc);
            refresh(true);
        } catch (...) {
            doc = past.back();
            past.pop_back();
            throw;
        }
    }
    void update() {
        dirty = true;
        timer(1, 24);
        redraw();
    }
    void histogram() {
        histData = cv::Mat::zeros(3, 256, CV_32F);
        if (after.empty())
            return;
        for (int y = 0; y < after.rows; y++) {
            auto row = after.ptr<cv::Vec4b>(y);
            for (int x = 0; x < after.cols; x++)
                if (std::max({row[x][0], row[x][1], row[x][2]}) > 6)
                    for (int j = 0; j < 3; j++)
                        histData.at<float>(j, row[x][2 - j])++;
        }
    }
    void refresh(bool original = false) {
        dirty = false;
        timer(1);
        if (!loaded()) {
            before.release();
            after.release();
            redraw();
            return;
        }
        auto &frame = f();
        auto transform = plan(frame);
        if (original || rotationDirty || before.empty())
            before = transform.apply(frame.image->originalView());
        rotationDirty = false;
        auto developed = develop(frame, false);
        moonMedian = -1;
        if (!frame.post && frame.count() && frame.edit().invert < 2) {
            MoonHistogram h(developed, opacity(frame, false, frame.active));
            if (h.count >= 512)
                moonMedian = h.percentile(50);
        }
        after = transform.apply(developed);
        overlay.release();
        if (frame.active && showMask) {
            overlay = after.clone();
            auto ids = transform.apply(frame.labels, true);
            overlay.forEach<cv::Vec4b>([&](cv::Vec4b &v, const int *p) {
                int id = ids.at<uchar>(p[0], p[1]);
                if (!id || (id != frame.active && frame.visited[id]))
                    return;
                cv::Vec4b col =
                    id == frame.active ? cv::Vec4b(190, 225, 41, 255) : cv::Vec4b(253, 142, 64, 255);
                for (int k = 0; k < 3; k++)
                    v[k] = uchar(v[k] * .72 + col[k] * .28);
            });
        }
        histogram();
        if (thumbs.size() != doc.frames.size())
            thumbs.resize(doc.frames.size());
        thumbs[doc.index] = thumbnail(after, 158);
        redraw();
    }
    void swapPhoto(int index) {
        if (index >= 0 && index < int(doc.frames.size())) {
            doc.index = index;
            if (index < film || index >= film + std::max(1, (left - 61) / 162))
                film = index;
            fit();
            refresh(true);
        }
    }
    void chooseDisc(int k) {
        if (k != f().active)
            change([&] { f().select(k); });
    }
    void remove(int index) {
        if (doc.frames.size() > 1 && doc.hasComposite())
            remember();
        else {
            past.clear();
            future.clear();
        }
        if (doc.index > index)
            --doc.index;
        doc.frames.erase(doc.frames.begin() + index);
        if (doc.frames.size() < 2)
            tray = false;
        if (doc.pin == index)
            doc.pin = -1;
        else if (doc.pin > index)
            --doc.pin;
        doc.index = std::max(0, std::min(doc.index, int(doc.frames.size()) - 1));
        thumbs.clear();
        calibrateGroup(doc);
        fit();
        refresh(true);
    }
    void hit(RECT r, Action cb, wstring tip = {}, Action reset = {}) {
        RECT clip{}, intersection{};
        GetClipBox(dc, &clip);
        clip = {logical(clip.left), logical(clip.top), logical(clip.right), logical(clip.bottom)};
        if (IntersectRect(&intersection, &clip, &r))
            hits.push_back({intersection, std::move(cb), std::move(tip), std::move(reset)});
    }
    void label(RECT r, const wstring &s, COLORREF color = ink, int size = 13, int weight = 400,
               UINT align = DT_LEFT) {
        text(dc, r, s, size, color, weight, align);
    }
    void icon(RECT r, int index, COLORREF color = ink, int pixels = 16) {
        if (symbols.empty() || index < 0 || index >= symbols.rows / 32)
            return;
        int px = physical(pixels);
        auto key = std::make_pair(index * 1024 + px, int(color));
        auto &img = icons[key];
        if (img.empty()) {
            cv::Mat src = symbols.rowRange(index * 32, index * 32 + 32);
            cv::resize(src, img, cv::Size(px, px), 0, 0, cv::INTER_AREA);
            img.forEach<cv::Vec4b>([&](cv::Vec4b &p, const int *) {
                int a = p[3];
                p[0] = GetBValue(color) * a / 255;
                p[1] = GetGValue(color) * a / 255;
                p[2] = GetRValue(color) * a / 255;
            });
        }
        blend(img, r.left + (width(r) - pixels) / 2, r.top + (height(r) - pixels) / 2);
    }
    void drawLogo(int x, int y, int size) {
        if (logo.empty())
            return;
        auto &img = logoSizes[physical(size)];
        if (img.empty())
            cv::resize(logo, img, cv::Size(physical(size), physical(size)), 0, 0, cv::INTER_AREA);
        blend(img, x, y);
    }
    void blend(const cv::Mat &img, int x, int y) {
#ifdef _WIN32
        BITMAPINFO info{};
        auto &b = info.bmiHeader;
        b.biSize = sizeof(b);
        b.biWidth = img.cols;
        b.biHeight = -img.rows;
        b.biPlanes = 1;
        b.biBitCount = 32;
        void *pixels = nullptr;
        HDC src = CreateCompatibleDC(dc);
        HBITMAP bmp = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &pixels, nullptr, 0);
        auto old = SelectObject(src, bmp);
        if (pixels) {
            memcpy(pixels, img.data, img.total() * 4);
            AlphaBlend(dc, physical(x), physical(y), img.cols, img.rows, src, 0, 0, img.cols, img.rows,
                       {AC_SRC_OVER, 0, 255, AC_SRC_ALPHA});
        }
        SelectObject(src, old);
        DeleteObject(bmp);
        DeleteDC(src);
#else
        blit(dc, img, physical(x), physical(y), true);
#endif
    }
    void tool(RECT r, int symbol, wstring tip, Action cb, bool on = false) {
        if (on)
            card(dc, r, accent, checkedBorder, 4);
        else if (inside(r, mx, my))
            rect(dc, r, hoverFill, 4);
        icon(r, symbol, on ? checked : ink);
        hit(r, std::move(cb), tip);
    }
    void button(RECT r, const wstring &s, Action cb, int style = 0, int symbol = -1) {
        bool hot = inside(r, mx, my);
        COLORREF col = style == 2   ? RGB(16, 31, 51)
                       : style == 1 ? checked
                       : style == 3 ? RGB(166, 202, 254)
                       : style == 5 ? RGB(193, 202, 214)
                                    : ink;
        if (style == 2)
            rect(dc, r, hot ? RGB(180, 212, 255) : blue, 4);
        else if (style == 1)
            card(dc, r, accent, checkedBorder, 4);
        else if (style == 4)
            card(dc, r, hot ? hoverFill : sheet);
        else if (hot)
            rect(dc, r, hoverFill, 4);
        int font = style == 3 || style == 5 ? 12 : 13;
        auto area = r;
        if (symbol >= 0) {
            int estimate = 0;
            for (auto ch : s)
                estimate += ch < 128 ? font / 2 : font;
            int gap = 4, px = style == 5 ? 14 : 16;
            int x = r.left + std::max(2, (width(r) - px - gap - estimate) / 2);
            icon(box(x, r.top, px, height(r)), symbol, col, px);
            area.left = x + px + gap;
        }
        label(area, s, col, font, style == 2 ? 600 : 400, symbol >= 0 ? DT_LEFT : DT_CENTER);
        hit(r, std::move(cb));
    }
    void toggle(int x, int y, bool on, Action cb) {
        RECT r = box(x, y, 31, 18);
        card(dc, r, on ? RGB(39, 60, 87) : RGB(48, 53, 62), on ? RGB(112, 154, 207) : RGB(88, 96, 106));
        rect(dc, box(x + (on ? 15 : 3), y + 3, 13, 12), on ? blue : RGB(177, 186, 200), 3);
        hit(box(x - 3, y - 4, 37, 26), std::move(cb));
    }
    void tabs(RECT r, const vector<wstring> &names, int selected, std::function<void(int)> cb) {
        card(dc, r);
        for (int i = 0; i < int(names.size()); i++) {
            int a = 2 + (width(r) - 4) * i / names.size(),
                b = 2 + (width(r) - 4) * (i + 1) / names.size();
            button(
                box(r.left + a, r.top + 3, b - a, height(r) - 6), names[i], [cb, i] { cb(i); },
                i == selected ? 1 : 0);
        }
    }
    void menu(RECT r, vector<wstring> names, int sel, std::function<void(int)> fn, int minWidth = 175) {
        menuItems = std::move(names);
        menuChoice = sel;
        menuAction = std::move(fn);
        menuStep = std::min(29, (h - 18) / std::max(1, int(menuItems.size())));
        int ww = std::max(minWidth, width(r)), hh = 8 + menuStep * menuItems.size();
        menuRect = box(std::clamp<int>(r.left, 4, w - ww - 5),
                       std::clamp<int>(r.bottom + 2, 4, h - hh - 4), ww, hh);
        redraw();
    }
    void combo(RECT r, vector<wstring> names, int sel, std::function<void(int)> fn) {
        card(dc, r, sheet, inside(r, mx, my) ? entryFocus : entryBorder, 5);
        label(box(r.left + 7, r.top, width(r) - 27, height(r)), sel >= 0 ? names.at(sel) : L"自定义");
        icon(box(r.right - 22, r.top, 18, height(r)), Down, muted, 13);
        hit(r, [=] { menu(r, names, sel, fn, names.size() >= 25 ? 303 : 175); });
    }
#ifdef _WIN32
    void finishEdit(bool accept) {
        if (!editBox)
            return;
        wchar_t buf[300]{};
        GetWindowTextW(editBox, buf, 299);
        HWND old = editBox;
        editBox = nullptr;
        DestroyWindow(old);
        SetFocus(win);
        auto fn = std::move(onEdit);
        if (accept)
            fn(buf);
        redraw();
    }
    void edit(RECT r, const wstring &value, std::function<void(wstring)> fn) {
        finishEdit(true);
        editBox = CreateWindowExW(
            0, L"EDIT", value.c_str(), WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL | ES_CENTER,
            physical(r.left), physical(r.top), physical(width(r)), physical(height(r)), win, nullptr,
            GetModuleHandleW(nullptr), nullptr);
        onEdit = std::move(fn);
        SendMessageW(editBox, EM_SETLIMITTEXT, 290, 0);
        auto screen = GetDC(win);
        SendMessageW(editBox, WM_SETFONT, WPARAM(interfaceFont(screen, 12)), 1);
        ReleaseDC(win, screen);
        SetFocus(editBox);
        SendMessageW(editBox, EM_SETSEL, 0, -1);
    }
#else
    void finishEdit(bool accept);
    void edit(RECT r, const wstring &value, std::function<void(wstring)> fn);
#endif
    void field(RECT r, const wstring &v, std::function<void(wstring)> cb) {
        card(dc, r, sheet, inside(r, mx, my) ? entryFocus : entryBorder, 5);
        label(r, v, entryText, 12, 400, DT_CENTER);
        hit(r, [=] { edit(r, v, cb); });
    }
    void slide(RECT r, const wstring &name, float value, float low, float high, int decimals,
               std::function<void(float)> set, COLORREF a = rail, COLORREF b = rail, int nameWidth = 75,
               int numberWidth = 51, wstring suffix = L"", bool enabled = true,
               float normal = 0) {
        if (r.bottom < 42 || r.top >= h)
            return;
        int cy = (r.top + r.bottom) / 2;
        label(box(r.left, r.top, nameWidth, height(r)), name, enabled ? ink : disabled);
        int end = r.right - numberWidth -
                  (suffix.empty()    ? 0
                   : suffix == L"px" ? 20
                                     : 14),
            x = r.left + nameWidth + 6, len = end - x - 14;
        if (len < 12)
            return;
        auto tone = [=](COLORREF c) {
            if (enabled)
                return c;
            return RGB(21 + (GetRValue(c) - 21) * .35, 23 + (GetGValue(c) - 23) * .35,
                       27 + (GetBValue(c) - 27) * .35);
        };
        int pos = x + cvRound(len * unit((value - low) / (high - low))),
            start = x + cvRound(len * unit((normal - low) / (high - low)));
        if (a == b) {
            rect(dc, box(x, cy - 1, len, 3), tone(a), 2);
            if (start != pos && enabled)
                rect(dc, box(std::min(start, pos), cy - 1, abs(pos - start), 3), blue, 2);
        } else {
            vector<COLORREF> stops{a, b};
            if (name == L"饱和度增益")
                stops = {RGB(123, 132, 144), RGB(138, 218, 234), RGB(244, 218, 120),
                         RGB(238, 143, 114)};
            for (int i = 0; i < len; i++) {
                float u = float(i) * (stops.size() - 1) / len;
                int k = int(u);
                u -= k;
                auto v = stops[k], w = stops[k + 1];
                rect(dc, box(x + i, cy - 1, 1, 3),
                     tone(RGB(GetRValue(v) * (1 - u) + GetRValue(w) * u,
                              GetGValue(v) * (1 - u) + GetGValue(w) * u,
                              GetBValue(v) * (1 - u) + GetBValue(w) * u)));
            }
        }
        card(dc, box(pos - 6, cy - 6, 13, 13), tone(knob), tone(RGB(16, 18, 22)), 7);
        if (!enabled) {
            auto field = box(end, cy - 12, numberWidth, 24);
            card(dc, field, sheet, entryBorder, 5);
            label(field, num(value, decimals), entryText, 12, 400, DT_CENTER);
            if (!suffix.empty())
                label(box(end + numberWidth + 5, r.top, 17, height(r)), suffix, muted, 11);
            return;
        }
        // Sliders in a modal form edit its inputs, not the open photograph.
        const bool document = page == Page::None;
        auto apply = [=](float v) {
            float k = std::pow(10.f, float(decimals));
            set(std::round(std::clamp(v, low, high) * k) / k);
            if (document)
                update();
            else
                redraw();
        };
        hit(box(x - 7, cy - 12, len + 14, 24), [=] {
            if (document)
                remember();
            drag = [=](int px, int) { apply(low + (high - low) * unit(float(px - x) / len)); };
            drag(mx, my);
        }, L"双击复位至 " + num(normal, decimals) + suffix, [=] { apply(normal); });
        field(box(end, cy - 12, numberWidth, 24), num(value, decimals), [=](wstring s) {
            float v = std::stof(s);
            if (!std::isfinite(v))
                return;
            if (document)
                remember();
            apply(v);
        });
        if (!suffix.empty())
            label(box(end + numberWidth + 5, r.top, 16, height(r)), suffix, muted, 11);
    }

    RECT curveBounds{};
    void curveGraph(RECT r, Grade &g) {
        curveBounds = r;
        if (r.bottom <= 42 || r.top > h)
            return;
        rect(dc, r, sheet);
        for (int j = 1; j < 4; j++) {
            int x = r.left + j * width(r) / 4, y = r.top + j * height(r) / 4;
            stroke(dc, x, r.top, x, r.bottom, RGB(34, 37, 44));
            stroke(dc, r.left, y, r.right, y, RGB(34, 37, 44));
        }
        if (!histData.empty())
            drawHistogram(r, true);
        Curve knots;
        if (curve == 0) {
            knots = {{0, 0}, {32, 32}, {96, 96}, {159, 159}, {223, 223}, {255, 255}};
            for (int i = 0; i < 4; i++)
                knots[i + 1][1] += .28f * g.regions[3 - i];
        } else
            knots = g.curves[curve - 1];
        auto color = curve < 2 ? blue : channels[curve - 2];
        int x = r.left, y = r.bottom - 1 - cvRound(interpolate(knots, 0) * (height(r) - 1) / 255);
        for (int i = 1; i < width(r); i += 2) {
            int v = r.bottom - 1 -
                    cvRound(interpolate(knots, i * 255.f / (width(r) - 1)) * (height(r) - 1) / 255);
            stroke(dc, x, y, r.left + i, v, color, 2);
            x = r.left + i;
            y = v;
        }
        if (!curve)
            return;
        int nearby = -1;
        for (size_t j = 0; j < knots.size(); j++) {
            auto [a, b] = knots[j];
            int x = r.left + cvRound(a * (width(r) - 1) / 255),
                y = r.bottom - 1 - cvRound(b * (height(r) - 1) / 255);
            rect(dc, box(x - 4, y - 4, 9, 9), int(j) == point ? blue : ink, 9);
            if (std::abs(mx - x) + std::abs(my - y) < 13)
                nearby = j;
        }
        hit(
            r,
            [this, r, nearby] {
                auto &knots = c().grade.curves[curve - 1];
                remember();
                point = nearby;
                if (point < 0) {
                    if (knots.size() >= 16)
                        return;
                    float x = (mx - r.left) * 255.f / width(r);
                    auto it = std::lower_bound(knots.begin(), knots.end(), x,
                                               [](auto p, float v) { return p[0] < v; });
                    if (it == knots.begin() || it == knots.end() || (*it)[0] - (*(it - 1))[0] < 2)
                        return;
                    point = it - knots.begin();
                    knots.insert(it, {x, 0});
                }
                drag = [this, r](int x, int y) {
                    auto &k = c().grade.curves[curve - 1];
                    if (point < 0 || point >= int(k.size()))
                        return;
                    if (point > 0 && point + 1 < int(k.size()))
                        k[point][0] = std::clamp(255.f * (x - r.left) / width(r), k[point - 1][0] + 1,
                                                 k[point + 1][0] - 1);
                    k[point][1] = 255 * unit(float(r.bottom - y) / height(r));
                    update();
                };
                drag(mx, my);
            },
            L"点击添加控制点，拖动调整，Delete 删除");
    }
    void colorWheel(int x, int y, int radius, int index) {
        if (y + radius < 42 || y - radius > h)
            return;
        if (wheel.empty()) {
            wheel.create(180, 180, CV_8UC4);
            wheel.forEach<cv::Vec4b>([](cv::Vec4b &p, const int *pt) {
                float x = pt[1] - 89.5f, y = 89.5f - pt[0], r = std::hypot(x, y) / 89;
                V3 col = hsv(std::fmod(360.f + float(std::atan2(y, x) * 180 / CV_PI), 360.f),
                             190 / 255.f, 228 / 255.f);
                col = col * (255 * r) + V3(172, 176, 180) * (1 - r);
                float coverage = unit(89.5f - r * 89);
                for (int j = 0; j < 3; j++)
                    p[j] = cv::saturate_cast<uchar>(col[2 - j] * coverage);
                p[3] = cvRound(255 * coverage);
            });
        }
        auto &v = c().grade.wheels[index];
        label(box(x - 60, y - radius - 24, 120, 21),
              index == 0   ? L"阴影"
              : index == 1 ? L"中间调"
                           : L"高光",
              muted, 12, 400, DT_CENTER);
        card(dc, box(x - radius - 5, y - radius - 5, 2 * radius + 10, 2 * radius + 10), RGB(11, 14, 17),
             RGB(66, 72, 82), 2 * radius + 10);
        cv::Mat wheelImage;
        cv::resize(wheel, wheelImage, cv::Size(physical(radius * 2), physical(radius * 2)), 0, 0,
                   cv::INTER_AREA);
        blend(wheelImage, x - radius, y - radius);
        double a = v[0] * CV_PI / 180;
        int cx = x + cvRound(radius * v[1] * .01 * std::cos(a)),
            cy = y - cvRound(radius * v[1] * .01 * std::sin(a));
        if (v[1] > 0) {
            int tx = x + cvRound((radius + 4) * std::cos(a)),
                ty = y - cvRound((radius + 4) * std::sin(a));
            stroke(dc, x, y, tx, ty, RGB(85, 99, 118));
            rect(dc, box(tx - 3, ty - 3, 6, 6), ink, 3);
        }
        {
#ifdef _WIN32
            Gdiplus::Graphics g(dc);
            g.ScaleTransform(screenDpi / 96.f, screenDpi / 96.f);
            g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
            Gdiplus::Pen rim(paintColor(black), 3), ring(paintColor(knob), 1.6f);
            g.DrawEllipse(&rim, cx - 4, cy - 4, 9, 9);
            g.DrawEllipse(&ring, cx - 4, cy - 4, 9, 9);
#else
            wheelRing(dc, cx, cy);
#endif
        }
        hit(box(x - radius, y - radius, 2 * radius, 2 * radius), [this, x, y, index, radius] {
            activeWheel = index;
            remember();
            drag = [this, x, y, index, radius](int px, int py) {
                auto &v = c().grade.wheels[index];
                v[0] = std::fmod(360.f + float(atan2(y - py, px - x) * 180 / CV_PI), 360.f);
                v[1] = 100 * unit(float(hypot(px - x, py - y) / radius));
                update();
            };
            drag(mx, my);
        });
        rect(dc, box(x - radius, y + radius + 17, 2 * radius, 3), rail, 3);
        rect(dc, box(x + cvRound(radius * v[2] * .01f) - 5, y + radius + 13, 11, 11), ink, 11);
        hit(box(x - radius, y + radius + 8, radius * 2, 21), [this, x, radius, index] {
            activeWheel = index;
            remember();
            drag = [this, x, radius, index](int px, int) {
                c().grade.wheels[index][2] = std::clamp((px - x) * 100.f / radius, -100.f, 100.f);
                update();
            };
            drag(mx, my);
        }, L"双击复位明度", [this, index] {
            c().grade.wheels[index][2] = 0;
            update();
        });
    }
    void resetPanel(int id) {
        change([&] {
            auto &g = c().grade;
            if (id == 0) {
                f().resetPalette();
                c().order = 0;
                c().invert = 0;
            }
            if (id == 1) {
                c().limb = 0;
                c().defringe = !f().post;
            }
            if (id == 2) {
                c().stretch = !f().post;
                c().resetAppearance();
                c().automatic = true;
                c().sigma = 2.5;
                c().saturation = f().post ? 1 : 6;
                c().strength = 1;
            }
            if (id == 3) {
                g.tone = {};
                g.levels = {0, 1, 255};
            }
            if (id == 4) {
                g.curves = Grade{}.curves;
                g.regions = {};
            }
            if (id == 5)
                g.mixer = identity;
            if (id == 6) {
                g.balance = {};
                g.preserve = true;
            }
            if (id == 7) {
                g.wheels = {};
                g.pivot = 0;
                g.blending = 50;
            }
            if (id == 8)
                g.hsl = {};
        });
    }
    int panel(int id, int x, int y, int width, int col) {
        const wchar_t *names[] = {L"配色方案",   L"月缘修复", L"基础调整", L"明暗调整",  L"曲线",
                                  L"通道混合器", L"色彩平衡", L"颜色分级", L"颜色混合器"};
        auto &g = c().grade;
        int r = x + width - 12, l = x + 12, sw = r - l;
        if (id == 1 && f().post)
            return y;
        rect(dc, box(x, y, width, 34), head);
        icon(box(x + 7, y, 17, 34), reorder ? Grip : folded[id] ? Right : Down, ink, reorder ? 17 : 13);
        label(box(x + 28, y, 125, 34), names[id], ink, 13, 600);
        hit(box(x, y, 130, 34), [this, id] {
            if (reorder) {
                draggingPanel = id;
                release = [this, id] {
                    if (draggingPanel != id)
                        std::iter_swap(std::find(order, order + 9, id),
                                       std::find(order, order + 9, draggingPanel));
                    draggingPanel = -1;
                    redraw();
                };
                drag = [](int, int) {};
            } else
                folded[id] = !folded[id];
            redraw();
        });
        if (reorder && inside(box(x, y, width, 34), mx, my) && draggingPanel >= 0)
            draggingPanel = id;
        if (id == 0)
            button(box(r - 91, y + 3, 91, 28), L"存为配色", [this] { saveLook(); }, 5, Bookmark);
        else if (id == 1)
            toggle(l + 87, y + 8, c().defringe,
                   [this] { change([&] { c().defringe = !c().defringe; }); });
        else
            tool(box(r - 23, y + 3, 26, 28), Reset, L"重置本组", [this, id] { resetPanel(id); });
        y += 34;
        if (folded[id] || reorder)
            return y + 1;
        y += 8;
        auto row = [&](const wstring &title, float &value, float lo = -100, float hi = 100,
                       int decimal = 0, COLORREF a = rail, COLORREF b = rail, int lw = 75, int nw = 51,
                       wstring suffix = L"", float normal = 0) {
            slide(
                box(l, y, sw, 31), title, value, lo, hi, decimal, [ptr = &value](float v) { *ptr = v; },
                a, b, lw, nw, suffix, true, normal);
            y += 31;
        };
        if (id == 0) {
            RECT r0 = box(l, y, sw, 54);
            card(dc, r0);
            if (!thumbs.empty() && !thumbs[doc.index].empty())
                contain(dc, box(l + 6, y + 5, 54, 44), thumbs[doc.index]);
            label(box(l + 70, y, sw - 80, 54),
                  paletteNames[c().palette] + L"   ·   " + wide(orders[c().order]) +
                      (c().invert ? L"   ·   " + negativeNames[c().invert] : L""));
            hit(r0, [this] { dialog(Page::Gallery); });
            y += 57;
        } else if (id == 1) {
            label(box(l, y, 55, 32), L"修复方案", muted, 12);
            combo(box(l + 55, y, sw - 136, 32), {L"综合（推荐）", L"仅光学补偿", L"仅邻色补偿"},
                  std::min(2, c().limb), [this](int i) {
                      change([&] {
                          c().limb = i;
                          c().defringe = true;
                      });
                  });
            button(box(r - 76, y, 76, 32), L"对比预览", [this] { dialog(Page::Edge); }, 3);
            y += 33;
        } else if (id == 2) {
            if (f().count()) {
                label(box(l, y, sw - 55, 28), f().count() > 1
                                                  ? L"仅处理月亮   ·   " + num(f().count()) + L" 个月盘"
                                                  : L"仅处理月亮");
                toggle(r - 31, y + 4, f().only, [this] {
                    if (f().count() == 1)
                        change([&] { f().only = !f().only; });
                    else
                        say(L"多月盘模式下始终保护月面以外区域");
                });
                y += 28;
            }
            if (!f().post) {
                label(box(l, y, 160, 28), L"自动拉伸明度");
                toggle(r - 31, y + 4, c().stretch,
                       [this] { change([&] { c().stretch = !c().stretch; }); });
                y += 28;
                if (c().invert < 2 && c().stretch && f().count()) {
                    label(box(l, y, sw - 40, 28), L"自适应月面明度");
                    if (moonMedian >= 0)
                        label(box(r - 132, y, 89, 28), L"月面中值 " + num(lightIndex(moonMedian)),
                              muted, 12, 400, DT_RIGHT);
                    toggle(r - 31, y + 4, c().moonBalance,
                           [this] { change([&] { c().moonBalance = !c().moonBalance; }); });
                    y += 28;
                    if (c().moonBalance) {
                        slide(box(l, y, sw, 31), L"明度基准", lightIndex(c().moonTarget),
                              lightIndex(110), lightIndex(150), 0,
                              [this](float v) { c().moonTarget = cvRound(v) + lightOffset; },
                              rail, rail, 75, 51, L"", true, 100);
                        y += 31;
                    }
                }
                if (c().invert < 2 && f().count() && !doc.useCGI && !f().image->eclipse) {
                    const auto response = f().modelAt(f().active).responseFor(c(), false);
                    label(box(l, y, sw - 40, 28), L"自适应彩度");
                    if (c().autoColor)
                        label(box(r - 151, y, 108, 28),
                              response.crescent && response.crescent->external &&
                                      !response.crescent->residual.empty() ? L"月牙 · 参考图"
                              : response.crescent ? L"月牙校色"
                              : response.colored() ? L"已有彩色"
                              : response.localGain > 1 ? L"局部增强" : L"常规",
                              muted, 12, 400, DT_RIGHT);
                    toggle(r - 31, y + 4, c().autoColor,
                           [this] { change([&] {
                               c().autoColor = !c().autoColor;
                               c().terrainColor = c().phaseColor = true;
                           }); });
                    y += 28;
                }
                const auto &optics = f().modelAt(f().active).aberration;
                if (c().invert < 2 && optics.radius > 0) {
                    label(box(l, y, sw - 40, 28), L"色差修正");
                    if (c().aberration)
                        label(box(r - 151, y, 108, 28),
                              !c().align ? L"需通道对齐" : !optics.active() ? L"未检出"
                              : !optics.bands[0].active() ? L"蓝通道"
                              : !optics.bands[1].active() ? L"红通道" : L"红蓝通道",
                              muted, 12, 400, DT_RIGHT);
                    toggle(r - 31, y + 4, c().aberration,
                           [this] { change([&] { c().aberration = !c().aberration; }); });
                    y += 28;
                }
            }
            row(L"饱和度增益", c().saturation, 0, 12, 1, RGB(120, 142, 160), RGB(247, 213, 143), 75, 51,
                L"×", f().post ? 1.f : 6.f);
            if (!f().post) {
                slide(
                    box(l, y, sw, 31), L"校色强度", 100 * c().strength, 0, 100, 0,
                    [this](float v) { c().strength = v * .01f; }, rail, rail, 75, 51, L"%", true, 100);
                y += 31;
                label(box(l, y, sw - 36, 24), L"自适应色度平滑");
                toggle(r - 31, y + 3, c().automatic,
                       [this] { change([&] { c().automatic = !c().automatic; }); });
                y += 28;
                const auto &model = f().modelAt(f().active);
                int count = hits.size();
                slide(
                    box(l, y, sw, 31), L"色度平滑",
                    model.chromaSigma(c(), f().post), 0, 12, 1,
                    [this](float v) { c().sigma = v; }, rail, rail, 75, 51, L"px", !c().automatic, 2.5f);
                if (c().automatic) {
                    hits.resize(count);
                    hit(
                        box(l, y, sw, 31), [] {},
                        L"按月面直径和锐化程度设置。关闭自适应后可手动调整。");
                }
                y += 31;
                if (c().invert < 2) {
                    slide(box(l, y, sw, 31), L"亮区层次", c().highlightRelief * 100, 0, 100, 0,
                          [this](float v) { c().highlightRelief = v * .01f; }, rail, rail, 75, 51, L"%", true, 100);
                    y += 31;
                    label(box(l, y, sw - 40, 28), L"保护高光颜色通道");
                    toggle(r - 31, y + 4, c().highlightGuard,
                           [this] { change([&] { c().highlightGuard = !c().highlightGuard; }); });
                    y += 28;
                }
            }
        } else if (id == 3) {
            int span = sw - 10;
            for (int j = 0; j < span; j++) {
                int v = 255 * j / (span - 1);
                rect(dc, box(l + 5 + j, y + 2, 1, 7), RGB(v, v, v));
            }
            auto level = [this](int j, float v) {
                auto &k = c().grade.levels;
                k[j] = j == 0   ? std::clamp(v, 0.f, k[2] - 1)
                       : j == 1 ? std::clamp(v, .1f, 3.f)
                                : std::clamp(v, k[0] + 1, 255.f);
                update();
            };
            for (int j = 0; j < 3; j++) {
                int a = l + 5 +
                        cvRound(span *
                                (j == 1 ? (g.levels[0] +
                                           (g.levels[2] - g.levels[0]) * std::pow(.5f, g.levels[1]))
                                        : g.levels[j]) /
                                255);
                {
#ifdef _WIN32
                    Gdiplus::Graphics g(dc);
                    g.ScaleTransform(screenDpi / 96.f, screenDpi / 96.f);
                    g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
                    Gdiplus::Point shape[] = {{a, y + 10},
                                              {a + 4, y + 14},
                                              {a + 4, y + 19},
                                              {a - 4, y + 19},
                                              {a - 4, y + 14}};
                    Gdiplus::SolidBrush fill(paintColor(j == 0   ? black
                                                        : j == 1 ? RGB(120, 126, 136)
                                                                 : knob));
                    Gdiplus::Pen pen(paintColor(muted));
                    g.FillPolygon(&fill, shape, 5);
                    g.DrawPolygon(&pen, shape, 5);
#else
                    levelHandle(dc, a, y, j);
#endif
                }
                hit(box(a - 7, y + 5, 15, 19), [=] {
                    remember();
                    drag = [=](int x, int) {
                        float v = 255.f * (x - l - 5) / span;
                        auto &t = c().grade.levels;
                        level(j, j == 1 ? std::log(std::max(.01f, (v - t[0]) / (t[2] - t[0]))) /
                                              std::log(.5f)
                                        : std::round(v));
                    };
                }, L"双击复位当前色阶", [=] { level(j, Grade{}.levels[j]); });
                field(box(r - 177 + j * 60, y + 29, 56, 24), num(g.levels[j], j == 1 ? 2 : 0),
                      [=](wstring s) {
                          float v = std::stof(s);
                          if (std::isfinite(v)) {
                              remember();
                              level(j, v);
                          }
                      });
            }
            label(box(l, y + 29, 80, 24), L"色阶", muted);
            y += 56;
            const wchar_t *label[] = {L"亮度", L"对比度", L"高光", L"阴影", L"白点", L"黑点"};
            for (int i = 0; i < 6; i++)
                row(label[i], g.tone[i]);
        } else if (id == 4) {
            tabs(box(l, y, sw, 34), {L"区域", L"明度", L"R", L"G", L"B"}, curve, [this](int i) {
                curve = i;
                point = -1;
                redraw();
            });
            y += 42;
            curveGraph(box(l + 2, y, sw - 4, 178), g);
            y += 188;
            if (!curve) {
                const wchar_t *zones[] = {L"高光", L"亮部", L"暗部", L"阴影"};
                for (int j = 0; j < 4; j++)
                    row(zones[j], g.regions[j]);
            } else {
                auto &knots = g.curves[curve - 1];
                if (point >= 0 && point < int(knots.size())) {
                    label(box(l, y, 43, 26), L"输入", muted, 12);
                    label(box(l + sw / 2, y, 43, 26), L"输出", muted, 12);
                    for (int i = 0; i < 2; i++) {
                        field(box(l + i * sw / 2 + 44, y, sw / 2 - 50, 25), num(knots[point][i]),
                              [this, i](wstring s) {
                                  auto &k = c().grade.curves[curve - 1];
                                  float v = std::stof(s);
                                  if (!std::isfinite(v))
                                      return;
                                  remember();
                                  if (i)
                                      k[point][1] = std::clamp(v, 0.f, 255.f);
                                  else if (point > 0 && point + 1 < int(k.size()))
                                      k[point][0] =
                                          std::clamp(v, k[point - 1][0] + 1, k[point + 1][0] - 1);
                                  update();
                              });
                    }
                    y += 31;
                }
                button(box(l, y, 112, 28), L"删除控制点", [this] { deletePoint(); }, 4);
                button(
                    box(r - 100, y, 100, 28), L"重置曲线",
                    [this] {
                        change([&] {
                            c().grade.curves[curve - 1] = lineCurve;
                            point = -1;
                        });
                    },
                    4);
                y += 33;
            }
        } else if (id == 5) {
            int k = -1;
            for (int j = 0; j < 6; j++)
                if (g.mixer == mixerPresets[j])
                    k = j;
            label(box(l, y, 32, 32), L"效果", muted, 12);
            combo(box(l + 32, y, sw - 90, 32), mixes, k,
                  [this](int i) { change([&] { c().grade.mixer = mixerPresets[i]; }); });
            button(box(r - 52, y, 52, 32), L"对比", [this] { dialog(Page::Gallery, 3); }, 3);
            y += 38;
            tabs(box(l, y, sw, 33), {L"输出 R", L"输出 G", L"输出 B"}, mixer, [this](int k) {
                mixer = k;
                redraw();
            });
            y += 35;
            for (int j = 0; j < 3; j++) {
                slide(
                    box(l, y, sw, 31), wstring(1, L"RGB"[j]) + L" (%)", g.mixer[mixer][j], -200, 200, 2,
                    [this, j](float v) {
                        auto &t = c().grade.mixer[mixer];
                        t[j] = v;
                        if (autoSum && mixer != j) {
                            int k = 3 - mixer - j;
                            t[k] =
                                std::clamp(t[k], std::max(-200.f, -100 - v), std::min(200.f, 300 - v));
                            t[mixer] = 100 - v - t[k];
                        }
                    },
                    rail, channels[j], 76, 59, L"", !(autoSum && mixer == j), identity[mixer][j]);
                y += 31;
            }
            button(box(l, y, 148, 28), autoSum ? L"✓  自动补足至 100%" : L"□  自动补足至 100%", [this] {
                autoSum = !autoSum;
                if (autoSum)
                    change([&] {
                        auto &t = c().grade.mixer[mixer];
                        int i = (mixer + 1) % 3, j = (mixer + 2) % 3;
                        t[j] = std::clamp(t[j], std::max(-200.f, -100 - t[i]),
                                          std::min(200.f, 300 - t[i]));
                        t[mixer] = 100 - t[i] - t[j];
                    });
                redraw();
            });
            V3 v = g.mixer[mixer];
            label(box(r - 115, y, 115, 28), L"合计 " + num(v[0] + v[1] + v[2]) + L"%", muted, 12, 400,
                  DT_RIGHT);
            y += 25;
        } else if (id == 6) {
            tabs(box(l, y, sw, 32), {L"全局", L"阴影", L"中间调", L"高光"}, balance, [this](int k) {
                balance = k;
                redraw();
            });
            y += 36;
            row(L"青 − 红", g.balance[balance][0], -100, 100, 0, RGB(60, 220, 241), channels[0]);
            row(L"洋红 − 绿", g.balance[balance][1], -100, 100, 0, RGB(223, 97, 211), channels[1]);
            row(L"黄 − 蓝", g.balance[balance][2], -100, 100, 0, RGB(230, 206, 74), channels[2]);
            label(box(l, y, 140, 26), L"保持明度");
            toggle(r - 31, y + 4, g.preserve,
                   [this] { change([&] { c().grade.preserve = !c().grade.preserve; }); });
            y += 26;
        } else if (id == 7) {
            tabs(box(l, y, sw, 32), {L"三色轮", L"阴影", L"中间调", L"高光"}, wheels, [this](int k) {
                wheels = k;
                redraw();
            });
            y += 40;
            if (wheels == 0) {
                int radius = std::min(50, sw / 5);
                colorWheel(l + sw / 2, y + radius + 30, radius, 1);
                y += radius * 2 + 71;
                colorWheel(l + sw / 4, y + radius + 24, radius, 0);
                colorWheel(r - sw / 4, y + radius + 24, radius, 2);
                y += radius * 2 + 63;
                auto value = g.wheels[activeWheel];
                wstring titles[] = {L"阴影", L"中间调", L"高光"};
                button(
                    box(l, y, 208, 28),
                    titles[activeWheel] + L"     H " + num(value[0]) + L"°    S " + num(value[1]) +
                        L"    L " + num(value[2]) + L"    ›",
                    [this] {
                        wheels = activeWheel + 1;
                        redraw();
                    },
                    5);
                y += 29;
            } else {
                colorWheel(l + sw / 2, y + 116, 90, wheels - 1);
                y += 236;
                auto &v = g.wheels[wheels - 1];
                row(L"色相", v[0], 0, 360);
                row(L"饱和度", v[1], 0, 100);
                row(L"明度", v[2]);
            }
            row(L"混合", g.blending, 0, 100, 0, rail, rail, 75, 51, L"", 50);
            row(L"平衡", g.pivot);
        } else {
            card(dc, box(l, y, sw, 31));
            const wchar_t *hues[] = {L"红", L"橙", L"黄", L"绿", L"青", L"蓝", L"紫", L"洋红"};
            constexpr COLORREF tints[] = {RGB(255, 118, 111), RGB(239, 171, 96),  RGB(231, 223, 93),
                                          RGB(105, 220, 128), RGB(101, 224, 219), RGB(128, 164, 255),
                                          RGB(204, 141, 246), RGB(255, 128, 195)};
            for (int k = 0; k < 8; k++) {
                int x0 = l + 2 + (sw - 4) * k / 8;
                auto cell = box(x0, y + 3, l + 2 + (sw - 4) * (k + 1) / 8 - x0, 25);
                if (k == hue)
                    card(dc, cell, accent, checkedBorder, 4);
                else if (inside(cell, mx, my))
                    rect(dc, cell, hoverFill, 4);
                label(cell, hues[k], tints[k], 12, 400, DT_CENTER);
                hit(cell, [this, k] {
                    hue = k;
                    redraw();
                });
            }
            y += 37;
            row(L"色相", g.hsl[hue][0]);
            row(L"饱和度", g.hsl[hue][1]);
            row(L"明度", g.hsl[hue][2]);
        }
        y += 8;
        rect(dc, box(x, y, width, 1), RGB(48, 51, 59));
        return y + 1;
    }

    void deletePoint() {
        if (!loaded() || curve < 1 || point <= 0 ||
            point + 1 >= int(c().grade.curves[curve - 1].size()))
            return;
        change([&] {
            auto &k = c().grade.curves[curve - 1];
            k.erase(k.begin() + point);
            point = -1;
        });
    }
    void inspector() {
        if (left == w)
            return;
        rect(dc, box(left, 0, w - left, h), bg);
        rect(dc, box(left, 0, w - left, 43), band);
        rect(dc, box(left, 0, 3, h), std::abs(mx - left) < 4 ? RGB(112, 158, 217) : RGB(48, 52, 59));
        hit(
            box(left - 3, 0, 8, h),
            [this] {
                drag = [this](int x, int) {
                    sideWidth = std::clamp(w - x - 3, 315, std::min(864, w - 393));
                    redraw();
                };
            },
            L"拖动更改侧栏宽度，双击复位");
        toggle(left + 13, 12, c().enabled, [this] { change([&] { c().enabled = !c().enabled; }); });
        label(box(left + 49, 0, 60, 42), L"应用后期");
        auto presets = box(left + 109, 6, 65, 30);
        button(presets, L"预设", [=] { presetMenu(presets); }, 0, Bookmark);
        tool(box(w - 126, 6, 29, 30), Undo, L"撤销  Ctrl+Z", [this] { history(true); });
        tool(box(w - 96, 6, 29, 30), Redo, L"重做  Ctrl+Y", [this] { history(false); });
        tool(box(w - 66, 6, 29, 30), Reset, L"重置当前调整", [this] {
            change([&] {
                c() = Controls{};
                c().resetAppearance();
                f().resetPalette();
                c().automatic = true;
                c().defringe = !f().post;
                c().spatial = true;
                if (f().post) {
                    c().stretch = false;
                    c().saturation = 1;
                }
            });
        });
        tool(
            box(w - 36, 6, 29, 30), Sort, L"拖动面板标题排序",
            [this] {
                reorder = !reorder;
                scroll[0] = scroll[1] = 0;
                redraw();
            },
            reorder);
        int colW = (w - left - 3) / columns;
        for (int col = 0; col < columns; col++) {
            int x = left + 3 + col * colW;
            int y = 43 - scroll[col];
            SaveDC(dc);
            clipTo(dc, x, 43, x + colW - 8, h);
            for (int i = 0; i < 9; i++)
                if (columns == 1 || (i < 5 ? 0 : 1) == col)
                    y = panel(order[i], x, y, colW - 8, col);
            RestoreDC(dc, -1);
            maxScroll[col] = std::max(0, y + scroll[col] - h);
            if (scroll[col] > maxScroll[col]) {
                scroll[col] = maxScroll[col];
                redraw();
            }
            if (maxScroll[col]) {
                int hh = h - 43, thumb = std::max(30, hh * hh / (hh + maxScroll[col]));
                int yy = 43 + (hh - thumb) * scroll[col] / maxScroll[col];
                rect(dc, box(x + colW - 8, yy, 8, thumb),
                     mx >= x + colW - 8 && mx < x + colW ? RGB(96, 109, 125) : RGB(66, 73, 84), 3);
                hit(box(x + colW - 9, 43, 10, hh), [=] {
                    int origin = my >= yy && my < yy + thumb ? my - yy : thumb / 2;
                    drag = [=](int, int pos) {
                        scroll[col] =
                            std::clamp((pos - origin - 43) * maxScroll[col] / std::max(1, hh - thumb),
                                       0, maxScroll[col]);
                        redraw();
                    };
                    drag(mx, my);
                });
            }
        }
    }
    void drawHistogram(RECT r, bool backdrop) {
        if (histData.empty())
            return;
        float low = backdrop ? 0 : histLow, range = backdrop ? 255 : 255 / histScale;
        float peak = 1;
        for (int j = 0; j < 3; j++)
            if (histChannel[j])
                for (int i = int(low); i <= std::min(255, cvCeil(low + range)); i++)
                    peak = std::max(peak, histData.at<float>(j, i));
        auto bounds = device(r);
        cv::Mat area(height(bounds), width(bounds), CV_8UC4, cv::Scalar(20, 16, 14, 255));
        for (int i = 1; i < 4; i++) {
            area.row(i * area.rows / 4).setTo(cv::Scalar(42, 38, 35, 255));
            area.col(i * area.cols / 4).setTo(cv::Scalar(42, 38, 35, 255));
        }
        for (int j = 0; j < 3; j++)
            if (histChannel[j]) {
                cv::Mat path = area.clone();
                auto color = channels[j];
                cv::Scalar col(GetBValue(color), GetGValue(color), GetRValue(color), 255);
                vector<cv::Point> pts;
                for (int x = 0; x < area.cols; x++) {
                    float at = std::clamp(low + x * range / (area.cols - 1), 0.f, 255.f);
                    int bin = int(at);
                    float count = histData.at<float>(j, bin) * (1 - at + bin) +
                                  histData.at<float>(j, std::min(255, bin + 1)) * (at - bin);
                    int y = area.rows - 1 - cvRound((area.rows - 3) * unit(count / peak));
                    pts.emplace_back(x, y);
                    cv::line(path, {x, area.rows - 1}, {x, y}, col);
                }
                double amount = backdrop ? .115 : .27;
                cv::addWeighted(path, amount, area, 1 - amount, 0, area);
                cv::polylines(area, pts, false, backdrop ? col * .5 : col, physical(1), cv::LINE_AA);
            }
        bitmap(dc, r, area);
    }
    void floatingHistogram() {
        int ww = std::min(histW, left - 20), hh = std::min(histH, viewBottom - 80);
        int x = histX < 0 ? left - ww - 11 : std::clamp(histX, 3, left - ww - 3),
            y = std::clamp(histY, 43, viewBottom - hh - 4);
        auto r = box(x, y, ww, hh);
        histBounds = r;
        card(dc, r);
        hit(r, [] {});
        hit(
            box(x, y, ww - 117, 31),
            [=] {
                int dx = mx - x, dy = my - y;
                drag = [=](int a, int b) {
                    histX = a - dx;
                    histY = b - dy;
                    redraw();
                };
            },
            L"拖动移动直方图");
        icon(box(x + 9, y, 17, 31), Hist);
        label(box(x + 31, y, 72, 31), L"直方图", ink, 13);
        button(
            box(x + 82, y + 4, 41, 23), num(histScale, histScale > 1) + L"×",
            [this] {
                histScale = 1;
                histLow = 0;
                bin = -1;
                redraw();
            },
            3);
        for (int j = 0; j < 3; j++) {
            auto b = box(x + ww - 113 + j * 21, y, 20, 30);
            label(b, wstring(1, L"RGB"[j]), histChannel[j] ? channels[j] : rail, 12, 400, DT_CENTER);
            hit(b, [this, j] {
                histChannel[j] = !histChannel[j];
                redraw();
            });
        }
        tool(box(x + ww - 47, y + 3, 22, 23), Reset, L"直方图复位", [this] {
            histScale = 1;
            histLow = 0;
            bin = -1;
            histX = -1;
            histY = 53;
            histW = 273;
            histH = 146;
            for (bool &b : histChannel)
                b = true;
            redraw();
        });
        tool(box(x + ww - 24, y + 3, 22, 23), Close, L"隐藏直方图", [this] {
            hist = false;
            redraw();
        });
        auto area = box(x + 11, y + 32, ww - 22, hh - 60);
        drawHistogram(area, false);
        stroke(dc, area.left, area.bottom, area.right, area.bottom, line);
        label(box(area.left, y + hh - 26, 28, 24), num(histLow), muted, 11);
        label(box(area.right - 32, y + hh - 26, 28, 24), num(histLow + 255 / histScale), muted, 11, 400,
              DT_RIGHT);
        wstring sample = L"滚轮缩放  ·  单击取样";
        if (bin >= histLow && bin <= histLow + 255 / histScale) {
            int i = area.left + (bin - histLow) * width(area) * histScale / 255;
            stroke(dc, i, area.top, i, area.bottom, muted);
            sample = num(bin) + L"   R " + num(histData.at<float>(0, bin)) + L"  G " +
                     num(histData.at<float>(1, bin)) + L"  B " + num(histData.at<float>(2, bin));
        }
        label(box(x + 27, y + hh - 26, ww - 57, 23), sample, muted, 11, 400, DT_CENTER);
        hit(area, [=] {
            drag = [=](int x, int) {
                bin = cvRound(std::clamp(histLow + (x - area.left) * 255.f / width(area) / histScale,
                                         0.f, 255.f));
                redraw();
            };
            drag(mx, my);
        });
        stroke(dc, x + ww - 12, y + hh - 4, x + ww - 4, y + hh - 12, rail);
        hit(box(x + ww - 18, y + hh - 18, 18, 18), [=] {
            drag = [=](int u, int v) {
                histW = std::clamp(u - x, 260, left - 20);
                histH = std::clamp(v - y, 115, viewBottom - 80);
                redraw();
            };
        });
    }
    RECT canvas(int i = 0) const {
        int up = 43, dh = std::max(32, imageBottom() - up);
        if (viewMode == 3)
            return box(left / 2 * i, up, left / 2, dh);
        if (viewMode == 4)
            return box(0, up + dh / 2 * i, left, dh / 2);
        return box(0, up, left, dh);
    }
    RECT extent(int i = 0) const {
        auto r = canvas(i);
        double scale =
            std::min(double(width(r) - 12) / after.cols, double(height(r) - 12) / after.rows) * zoom;
        int ww = std::max(1, cvRound(after.cols * scale)),
            hh = std::max(1, cvRound(after.rows * scale));
        return box(r.left + (width(r) - ww) / 2 + int(panX), r.top + (height(r) - hh) / 2 + int(panY),
                   ww, hh);
    }
    void magnify(float ratio, int x = -1, int y = -1) {
        if (!loaded() || after.empty())
            return;
        auto r = canvas(viewMode == 3 ? x > left / 2 : viewMode == 4 ? y > midY() : 0);
        float next = std::clamp(zoom * ratio, .15f, 24.f), gain = next / zoom;
        panX = panX * gain + (x < 0 ? 0 : x - (r.left + r.right) / 2) * (1 - gain);
        panY = panY * gain + (y < 0 ? 0 : y - (r.top + r.bottom) / 2) * (1 - gain);
        zoom = next;
        redraw();
    }
    cv::Size cropCanvas;
    cv::Rect cropBox;
    int cropAspect = 0;
    cv::Size cropRatio() const {
        const cv::Size ratios[] = {{0, 0}, {1, 1}, {4, 3}, {3, 4}, {16, 9}};
        return ratios[cropAspect];
    }
    void beginCrop() {
        if (!loaded() || busy || page != Page::None)
            return;
        auto transform = plan(f());
        cv::Size src = f().image->raw.size();
        cropCanvas = transform.canvas(src);
        cropBox = transform.region(src);
        cropAspect = 0;
        transform.crop = fullCrop;
        // Always work on the original oriented canvas, including previously
        // hidden pixels. Moving the handles does not develop the image again.
        auto image = transform.apply(develop(f(), false));
        closeDialog();
        combination = std::move(image);
        page = Page::Crop;
        dialogMax = dialogScroll = 0;
        message.clear();
        space = false;
        redraw();
    }
    void finishCrop() {
        auto area = cropFraction(cropBox, cropCanvas);
        closeDialog();
        orientTray = false;
        if (area != f().crop)
            change([&] { f().crop = area; });
        fit();
    }
    void moveCrop(int x, int y) {
        cropBox.x = std::clamp(x, 0, cropCanvas.width - cropBox.width);
        cropBox.y = std::clamp(y, 0, cropCanvas.height - cropBox.height);
        redraw();
    }
    void setCropAspect(int k) {
        cropAspect = k;
        if (k) {
            auto ratio = cropRatio();
            int n = std::max(1, std::min(cropBox.width / ratio.width, cropBox.height / ratio.height));
            auto old = cropBox;
            cropBox.width = n * ratio.width;
            cropBox.height = n * ratio.height;
            moveCrop(old.x + (old.width - cropBox.width) / 2, old.y + (old.height - cropBox.height) / 2);
        }
        redraw();
    }
    RECT cropImageRect() const {
        double scale = std::min(double(w - 44) / cropCanvas.width, double(h - 148) / cropCanvas.height);
        int ww = std::max(1, cvRound(cropCanvas.width * scale));
        int hh = std::max(1, cvRound(cropCanvas.height * scale));
        return box((w - ww) / 2, 60 + (h - 136 - hh) / 2, ww, hh);
    }
    RECT cropScreenRect(RECT photo) const {
        double sx = double(width(photo)) / cropCanvas.width;
        double sy = double(height(photo)) / cropCanvas.height;
        return {photo.left + cvRound(cropBox.x * sx), photo.top + cvRound(cropBox.y * sy),
                photo.left + cvRound(cropBox.br().x * sx), photo.top + cvRound(cropBox.br().y * sy)};
    }
    void grabCrop(RECT photo, RECT selection) {
        auto axis = [](int pos, int a, int b) {
            if (std::min(std::abs(pos - a), std::abs(pos - b)) > 9)
                return 0;
            return std::abs(pos - a) < std::abs(pos - b) ? -1 : 1;
        };
        bool nearSelection = mx >= selection.left - 9 && mx <= selection.right + 9 &&
                             my >= selection.top - 9 && my <= selection.bottom + 9;
        int hx = nearSelection ? axis(mx, selection.left, selection.right) : 0;
        int hy = nearSelection ? axis(my, selection.top, selection.bottom) : 0;
        bool move = !hx && !hy && inside(selection, mx, my) && cropBox.size() != cropCanvas;
        bool draw = !move && !hx && !hy;
        int ox = mx, oy = my;
        double sx = double(cropCanvas.width) / width(photo), sy = double(cropCanvas.height) / height(photo);
        auto old = cropBox;
        int ax = draw ? std::clamp(cvRound((ox - photo.left) * sx), 0, cropCanvas.width)
                      : hx < 0 ? old.br().x : old.x;
        int ay = draw ? std::clamp(cvRound((oy - photo.top) * sy), 0, cropCanvas.height)
                      : hy < 0 ? old.br().y : old.y;
        drag = [=](int x, int y) {
            int dx = cvRound((x - ox) * sx), dy = cvRound((y - oy) * sy);
            if (move) {
                moveCrop(old.x + dx, old.y + dy);
                return;
            }
            int ix = draw ? (dx < 0 ? -1 : 1) : hx;
            int iy = draw ? (dy < 0 ? -1 : 1) : hy;
            int maxW = ix < 0 ? ax : ix > 0 ? cropCanvas.width - ax : cropCanvas.width;
            int maxH = iy < 0 ? ay : iy > 0 ? cropCanvas.height - ay : cropCanvas.height;
            if (maxW < 1 || maxH < 1)
                return;
            int ww = std::clamp(draw ? std::abs(dx) : old.width + ix * dx, 1, maxW);
            int hh = std::clamp(draw ? std::abs(dy) : old.height + iy * dy, 1, maxH);
            if (cropAspect) {
                auto ratio = cropRatio();
                int limit = std::min(maxW / ratio.width, maxH / ratio.height);
                if (!limit)
                    return;
                double n = !iy ? double(ww) / ratio.width : !ix ? double(hh) / ratio.height
                    : double(ww * ratio.width + hh * ratio.height) /
                      (ratio.width * ratio.width + ratio.height * ratio.height);
                int k = std::clamp(cvRound(n), 1, limit);
                ww = k * ratio.width;
                hh = k * ratio.height;
            }
            cropBox = cv::Rect(0, 0, ww, hh);
            moveCrop(ix < 0 ? ax - ww : ix ? ax : old.x + (old.width - ww) / 2,
                     iy < 0 ? ay - hh : iy ? ay : old.y + (old.height - hh) / 2);
        };
    }
    void cropPage() {
        rect(dc, box(0, 0, w, h), RGB(11, 13, 16));
        auto photo = cropImageRect(), sel = cropScreenRect(photo);
        card(dc, box(photo.left - 1, photo.top - 1, width(photo) + 2, height(photo) + 2), black, rail, 0);
        bitmap(dc, photo, combination);
#ifdef _WIN32
        {
            Gdiplus::Graphics g(dc);
            Gdiplus::SolidBrush dim(paintColor(black, 157));
            g.FillRectangle(&dim, physical(photo.left), physical(photo.top),
                            physical(width(photo)), physical(height(photo)));
        }
#else
        CGContextSetRGBFillColor(dc, 0, 0, 0, .62);
        CGContextFillRect(dc, bounds(photo));
#endif
        SaveDC(dc);
        clipTo(dc, sel.left, sel.top, sel.right, sel.bottom);
        bitmap(dc, photo, combination);
        RestoreDC(dc, -1);
        int l = sel.left, r = sel.right, t = sel.top, b = sel.bottom;
        if (width(sel) > 75 && height(sel) > 75) {
            for (int i : {1, 2}) {
                int x = l + i * (r - l) / 3, y = t + i * (b - t) / 3;
                stroke(dc, x, t, x, b, RGB(105, 117, 131));
                stroke(dc, l, y, r, y, RGB(105, 117, 131));
            }
        }
        for (int y : {t, b}) {
            stroke(dc, l, y, r, y, blue);
            rect(dc, box((l + r) / 2 - 9, y - 2, 18, 4), ink, 2);
        }
        for (int x : {l, r}) {
            stroke(dc, x, t, x, b, blue);
            rect(dc, box(x - 2, (t + b) / 2 - 9, 4, 18), ink, 2);
            for (int y : {t, b})
                card(dc, box(x - 5, y - 5, 11, 11), ink, checkedBorder, 3);
        }
        hit(box(photo.left - 9, photo.top - 9, width(photo) + 18, height(photo) + 18),
            [=] { grabCrop(photo, sel); });
        rect(dc, box(0, 0, w, 48), body);
        label(box(20, 0, 68, 48), L"裁剪", ink, 16, 600);
        label(box(88, 0, w - 300, 48),
              w < 940 ? L"拖动边角调整范围，拖动框内移动位置。" :
                        L"拖动边角调整范围，拖动框内移动位置。方向键微调，按住 Shift 每次移动 10 像素。",
              muted, 13);
        label(box(w - 209, 0, 188, 48), num(cropBox.width) + L" × " + num(cropBox.height) + L" px",
              blue, 14, 600, DT_RIGHT);
        rect(dc, box(0, h - 65, w, 65), body);
        int x = (w - 680) / 2, y = h - 50;
        tabs(box(x, y, 232, 35), {L"自由", L"1:1", L"4:3", L"3:4", L"16:9"}, cropAspect,
             [this](int i) { setCropAspect(i); });
        auto suggest = [this](bool trimCorners) {
            cropAspect = 0;
            cropBox = suggestedCrop(f(), trimCorners);
            redraw();
        };
        button(box(x + 240, y, 85, 35), L"自动裁剪", [=] { suggest(false); }, 4);
        button(box(x + 331, y, 72, 35), L"去黑角", [=] { suggest(true); });
        button(box(x + 409, y, 96, 35), L"完整画布", [this] {
            cropAspect = 0;
            cropBox = cv::Rect({}, cropCanvas);
            redraw();
        }, 3, Reset);
        button(box(x + 513, y, 60, 35), L"取消", [this] { closeDialog(); });
        button(box(x + 580, y, 100, 35), L"应用裁剪", [this] { finishCrop(); }, 2);
    }
    static void applyRotationCrop(Frame &frame) {
        auto view = plan(frame);
        frame.crop = fullCrop;
        if (frame.orient || std::min(std::abs(view.matrix(0, 0)), std::abs(view.matrix(0, 1))) > 1.e-10)
            frame.crop = cropFraction(suggestedCrop(frame), view.canvas(frame.image->raw.size()));
    }
    void frameAfterRotation() {
        applyRotationCrop(f());
        rotationDirty = true;
        fit();
    }
    // A mirror or a quarter turn only permutes the edges of a finished crop.
    void turnImage(int which) {
        auto &frame = f();
        auto old = plan(frame).matrix;
        if (which <= 2)
            frame.rotation = std::remainder(frame.rotation + (which == 1 ? -90.f : 90.f), 360.f);
        else if (which == 3)
            frame.flipX = !frame.flipX;
        else
            frame.flipY = !frame.flipY;
        if (frame.crop == fullCrop)
            return;
        auto transform = plan(frame).matrix * old.t();
        auto area = frame.crop;
        auto edge = [&](int i) {
            bool row = std::abs(transform(i, 1)) > .5;
            double len = row ? area.height : area.width;
            double start = row ? area.y : area.x;
            return std::make_pair(transform(i, row) < 0 ? std::max(0., 1 - start - len) : start, len);
        };
        auto x = edge(0), y = edge(1);
        frame.crop = {x.first, y.first, x.second, y.second};
    }
    void orientationPanel() {
        int x = left / 2 - 177, y = centerY() - 112;
        auto bounds = box(x, y, 354, 107);
        card(dc, bounds, body, entryBorder);
        hit(bounds, [] {});
        card(dc, box(x + 10, y + 10, 334, 53));
        for (int i = 0; i < 5; i++) {
            int start[] = {13, 58, 126, 194, 261, 341};
            auto area = box(x + start[i], y + 13, start[i + 1] - start[i] - 1, 47);
            bool on = f().orient == i;
            if (on)
                card(dc, area, accent, checkedBorder, 4);
            else if (inside(area, mx, my))
                rect(dc, area, hoverFill, 4);
            icon(box(area.left, y + 15, width(area), 20), i == 0 ? Compass : North + i - 1,
                 on ? checked : ink);
            label(box(area.left, y + 36, width(area), 19), directions[i], on ? checked : ink, 12, 400,
                  DT_CENTER);
            hit(area, [this, i] {
                if (i >= 3 && f().capture.when.empty()) {
                    dialog(Page::Observation);
                    return;
                }
                if (i && !f().count()) {
                    say(L"定向需要可辨认的月面地貌");
                    return;
                }
                change([&] {
                    f().orient = i;
                    frameAfterRotation();
                });
            });
        }
        slide(
            box(x + 10, y + 68, 300, 31), L"旋转", f().rotation, -180, 180, 3,
            [this](float v) {
                f().rotation = v;
                f().crop = fullCrop;
                rotationDirty = true;
                if (drag)
                    release = [this] { frameAfterRotation(); refresh(true); };
                else
                    frameAfterRotation();
            },
            rail, rail, 31, 70, L"°");
        tool(box(x + 318, y + 69, 25, 27), Reset, L"复位旋转", [this] {
            change([&] { f().rotation = 0; frameAfterRotation(); });
        });
    }
    bool rotationDirty = false;
    // Single views and the sliding comparison have identical canvas geometry.
    // Preserve the exact zoom and pan when inspecting the same patch of the Moon.
    void selectView(int mode) {
        if (viewMode <= 1)
            lastSingle = viewMode;
        bool resize = mode != viewMode && (mode >= 3 || viewMode >= 3);
        viewMode = mode;
        if (resize)
            fit();
        else
            redraw();
    }
    void viewer() {
        if (after.empty())
            return;
        auto &frame = f();
        for (int i = 0; i < (viewMode >= 3 ? 2 : 1); i++) {
            auto view = canvas(i), dst = extent(i);
            SaveDC(dc);
            clipTo(dc, view.left, view.top, view.right, view.bottom);
            bool source = space || viewMode == 1 || (viewMode >= 3 && !i);
            bitmap(dc, dst, source ? before : overlay.empty() ? after : overlay);
            if (viewMode == 2 && !space) {
                int edge = left * split;
                SaveDC(dc);
                clipTo(dc, 0, 43, edge, viewBottom);
                bitmap(dc, dst, before);
                RestoreDC(dc, -1);
                stroke(dc, edge, 43, edge, viewBottom, ink);
                int y = midY();
                rect(dc, box(edge - 14, y - 14, 28, 28), ink, 28);
                label(box(edge - 14, y - 14, 28, 28), L"‹ ›", sheet, 17, 600, DT_CENTER);
                hit(box(edge - 11, 43, 22, viewBottom - 43), [this] {
                    drag = [this](int x, int) {
                        split = unit(float(x) / left);
                        redraw();
                    };
                });
            }
            if (frame.active && showMask && !source) {
                for (int j = 0; j < frame.count(); j++) {
                    auto p = plan(frame).map(frame.centers[j], frame.labels.size());
                    if (p.x < 0 || p.y < 0 || p.x >= after.cols || p.y >= after.rows)
                        continue;
                    int x = dst.left + cvRound(p.x * width(dst) / after.cols),
                        y = dst.top + cvRound(p.y * height(dst) / after.rows);
                    auto r = box(x - 14, y - 14, 29, 29);
                    card(dc, r, j + 1 == frame.active ? RGB(23, 129, 111) : accent, ink, 29);
                    label(r, num(j + 1), ink, 15, 600, DT_CENTER);
                    hit(r, [this, j] { chooseDisc(j + 1); });
                }
            }
            RestoreDC(dc, -1);
        }
        if (viewMode == 3)
            rect(dc, box(left / 2, 43, 1, viewBottom - 43), line);
        if (viewMode == 4)
            rect(dc, box(0, midY(), left, 1), line);
        if (hist && !focus)
            floatingHistogram();
        if (frame.count() > 1) {
            RECT r = box(10, 53, frame.active ? 252 : 151, 35);
            card(dc, r, bg);
            vector<wstring> names{L"全部统一处理"};
            for (int i = 1; i <= frame.count(); i++)
                names.push_back(L"月盘 " + to_wstring(i) + (frame.visited[i] ? L"   ✓" : L""));
            combo(box(14, 56, 142, 29), names, frame.active, [this](int k) { chooseDisc(k); });
            if (frame.active)
                button(
                    box(160, 56, 96, 29), showMask ? L"✓ 显示蒙版" : L"显示蒙版",
                    [this] {
                        showMask = !showMask;
                        refresh();
                    },
                    showMask ? 1 : 0);
        }
        int y = viewBottom - 45;
        card(dc, box(9, y, 166, 36), bg);
        tool(box(13, y + 4, 28, 28), Minus, L"缩小", [this] { magnify(.8f); });
        button(box(39, y + 4, 55, 28), num(100. * zoom) + L"%",
               [this] { magnify(float(after.cols) / width(extent())); });
        tool(box(93, y + 4, 26, 28), Plus, L"放大", [this] { magnify(1.25f); });
        tool(box(119, y + 4, 26, 28), Fit, L"适应窗口", [this] { fit(); });
        tool(box(145, y + 4, 26, 28), focus ? Shrink : Enlarge, L"专注模式", [this] {
            focus = !focus;
            redraw();
        });
        {
            int x = left / 2 - 92, y = centerY();
            card(dc, box(x, y, 184, 36), bg);
            int symbols[] = {frame.orient ? North + frame.orient - 1 : Compass, Left90, Right90, FlipX,
                             FlipY};
            const wchar_t *names[] = {L"自动定向", L"左转 90°", L"右转 90°", L"水平镜像", L"垂直镜像"};
            for (int j = 0; j < 5; j++)
                tool(
                    box(x + 4 + 28 * j, y + 4, 27, 28), symbols[j], names[j],
                    [this, j] {
                        if (!j) {
                            orientTray = !orientTray;
                            fit();
                            return;
                        }
                        change([&] { turnImage(j); });
                        fit();
                    },
                    (j == 3 && frame.flipX) || (j == 4 && frame.flipY) ||
                        (!j && (frame.orient || orientTray)));
            rect(dc, box(x + 147, y + 8, 1, 20), line);
            auto area = box(x + 152, y + 4, 28, 28);
            bool cropped = frame.crop != fullCrop;
            if (cropped)
                card(dc, area, accent, checkedBorder, 4);
            else if (inside(area, mx, my))
                rect(dc, area, hoverFill, 4);
            auto tint = cropped ? checked : ink;
            int u = area.left + 6, v = area.top + 7;
            stroke(dc, u + 3, v - 1, u + 3, v + 11, tint, 2);
            stroke(dc, u + 3, v + 11, u + 15, v + 11, tint, 2);
            stroke(dc, u, v + 3, u + 11, v + 3, tint, 2);
            stroke(dc, u + 11, v + 3, u + 11, v + 15, tint, 2);
            hit(area, [this] { beginCrop(); }, L"裁剪或恢复完整画布 · C");
        }
        if (orientTray)
            orientationPanel();
        card(dc, box(left - 80, y, 70, 36), bg);
        bool comparing = viewMode >= 2;
        bool original = comparing ? lastSingle == 1 : space || viewMode == 1;
        RECT single = box(left - 76, y + 4, 30, 28);
        if (!comparing)
            card(dc, single, accent, checkedBorder, 4);
        else if (inside(single, mx, my))
            rect(dc, single, hoverFill, 4);
        icon(single, original ? Picture : Spark, original ? ink : RGB(136, 224, 191));
        hit(single, [this] { selectView(viewMode >= 2 ? lastSingle : 1 - viewMode); },
            comparing ? (original ? L"返回原图" : L"返回处理效果")
                      : viewMode == 1 ? L"当前为原图 · 点击查看处理效果"
                                      : L"点击查看原图 · 按住空格临时对照");
        tool(box(left - 44, y + 4, 30, 28),
             viewMode == 2 ? Split : viewMode == 4 ? Stacked : Compare,
             L"切换对比方式 · 右键展开菜单",
             [this] { selectView(viewMode == 4 ? lastSingle : std::max(2, viewMode + 1)); },
             comparing);
    }
    void filmstrip() {
        if (viewBottom == h)
            return;
        int top = viewBottom + 5;
        rect(dc, box(0, viewBottom, left, h - viewBottom), band);
        rect(dc, box(0, viewBottom, left, 1), line);
        const auto &im = *f().image;
        auto outputSize = plan(f()).size(im.raw.size());
        wstring status = num(doc.index + 1) + L" / " + num(doc.frames.size()) + L"    ·    " +
                         num(outputSize.width) + L" × " + num(outputSize.height) + L"    ·    " +
                         num(im.bits) + L" 位    ·    " + im.name().wstring();
        label(box(10, h - 33, left - 88, 27), status, muted, 12);
        button(box(left - 69, h - 33, 60, 27), L"追加", [this] { choose(true); }, 5, Plus);
        int fitCount = std::max(1, (left - 61) / 162);
        film = std::clamp(film, 0, std::max(0, int(doc.frames.size()) - fitCount));
        if (film > 0) {
            auto prev = box(2, top + 26, 26, 30);
            if (inside(prev, mx, my))
                rect(dc, prev, hoverFill, 4);
            stroke(dc, 17, top + 37, 13, top + 41, ink);
            stroke(dc, 13, top + 41, 17, top + 45, ink);
            hit(prev, [this, fitCount] { film -= fitCount; redraw(); }, L"上一组");
        }
        if (film + fitCount < int(doc.frames.size()))
            tool(box(left - 29, top + 26, 26, 30), Right, L"下一组", [this, fitCount] {
                film += fitCount;
                redraw();
            });
        for (int i = film; i < std::min(int(doc.frames.size()), film + fitCount); i++) {
            int x = 31 + (i - film) * 162;
            auto &fr = doc.frames[i];
            auto r = box(x, top, 156, 80);
            card(dc, r, sheet, i == doc.index ? blue : line);
            hit(r, [this, i] { swapPhoto(i); });
            if (thumbs[i].empty())
                thumbs[i] = thumbnail(fr.image->originalView(), 158);
            contain(dc, box(x + 2, top + 2, 152, 54), thumbs[i]);
            label(box(x + 7, top + 56, 121, 22), fr.image->name().wstring(), ink, 12);
            if (doc.frames.size() > 1)
                tool(
                    box(x + 3, top + 3, 24, 24), Flag, L"设为参考图",
                    [this, i] { change([&] { doc.pin = doc.pin == i ? -1 : i; }, true); },
                    doc.pin == i);
            tool(box(x + 128, top + 3, 24, 24), Close, L"移除照片", [this, i] { remove(i); });
            tool(box(x + 128, top + 54, 24, 23), Info, L"照片信息", [this, i] {
                swapPhoto(i);
                dialog(Page::Info);
            });
        }
    }
    void topbar() {
        rect(dc, box(0, 0, left, 43), band);
        rect(dc, box(0, 42, left, 1), line);
        const bool tiny = left < 430, compact = left < 545;
        const int gap = left >= 602 ? 4 : 1, iconW = tiny ? 28 : 32;
        int x = tiny ? 2 : 7;
        auto take = [&](int width) {
            auto r = box(x, 5, width, 32);
            x += width + gap;
            return r;
        };
        auto home = take(tiny ? 30 : 32);
        card(dc, home, inside(home, mx, my) ? hoverFill : sheet);
        drawLogo(home.left + 1, 6, 29);
        hit(home, [this] { homePage(); }, L"打开 MoonPalette 的 GitHub 主页");
        auto more = take(18);
        icon(more, Down, ink, 14);
        hit(more, [this] { mainMenu(); }, L"更多操作");
        if (!loaded()) {
            button(take(103), L"导入照片", [this] { choose(); }, 0, Open);
            return;
        }

        // Keep the file controls together. Only the gap between the setup
        // controls and the view controls expands with the workspace.
        const bool automatic = !f().post, add = left >= 640;
        const bool joint = automatic && doc.frames.size() > 1 && left >= 1020;
        const int space = left - (joint ? 113 + gap : 0);
        const int modeW = compact ? 94 : 139;
        const int setupW = space >= 754 ? 86 : iconW, geoW = space >= 860 ? 110 : iconW;
        const int histWidth = space >= 918 ? 72 : iconW, saveW = space >= 682 ? 84 : iconW + 8;
        int right = left - (tiny ? 3 : 8) - saveW - 3 * (iconW + gap) - histWidth - gap;
        int room = right - x - 2 * gap - modeW - (add ? iconW + 1 + 2 * gap : 0) -
                   (joint ? 113 + gap : 0) - (automatic ? setupW + geoW + 2 * gap : 0);
        room = std::clamp(room, 29, 260);
        auto name = f().image->name().wstring();
#ifdef _WIN32
        auto old = SelectObject(dc, interfaceFont(dc, 13));
        auto measure = [&](const wstring &s) {
            SIZE size{};
            GetTextExtentPoint32W(dc, s.c_str(), int(s.size()), &size);
            return logical(size.cx) + 1;
        };
#else
        auto measure = [](const wstring &s) { return textWidth(s, 13); };
#endif
        int nameW = measure(name);
        bool iconOnly = room < 72, withIcon = iconOnly || room >= std::min(145, nameW + 32);
        int padding = withIcon ? 32 : 10;
        auto shown = name;
        for (size_t n = name.size(); !iconOnly && n > 0 && measure(shown) > room - padding; --n)
            shown = name.substr(0, (n - 1) / 2) + L"…" + name.substr(name.size() - n / 2);
        auto file = take(iconOnly ? 29 : std::min(room, measure(shown) + padding));
#ifdef _WIN32
        SelectObject(dc, old);
#endif
        if (inside(file, mx, my))
            rect(dc, file, hoverFill, 4);
        if (withIcon)
            icon(box(file.left + 2, 5, 22, 32), Open, ink, 17);
        if (!iconOnly) {
            auto title = file;
            title.left += withIcon ? 25 : 5;
            label(title, shown);
        }
        hit(file, [this] { choose(); }, name + L" · 更换照片  Ctrl+O");
        if (add) {
            tool(take(iconW), Plus, L"追加照片  Ctrl+Shift+O", [this] { choose(true); });
            auto sep = take(1);
            rect(dc, box(sep.left, 11, 1, 20), line);
        }
        tabs(take(modeW), {compact ? L"自动" : L"自动校色", L"仅后期"},
             f().post ? 1 : 0, [this](int k) {
                 if (bool(k) != f().post)
                     change([&] {
                         for (auto &frame : doc.frames)
                             frame.mode(k);
                     }, true);
             });
        if (joint) {
            vector<wstring> names(schemesText.begin(), schemesText.begin() + 3);
            if (doc.algorithm >= 3)
                names.push_back(schemesText[doc.algorithm]);
            combo(take(113), names, std::min(doc.algorithm, 3), [this](int k) {
                if (k >= 3 || k == doc.algorithm)
                    return;
                if (k && std::any_of(doc.frames.begin(), doc.frames.end(), [](const Frame &fr) {
                        return fr.capture.when.empty() && !fr.image->model.partial;
                    })) {
                    dialog(Page::Observation);
                    draft.algorithm = k;
                } else
                    change([&] { doc.algorithm = k; }, true);
            });
        }
        if (automatic) {
            auto setting = [&](int width, int symbol, const wchar_t *name, Page page) {
                auto open = [this, page] { dialog(page); };
                if (width == iconW)
                    tool(take(width), symbol, name, open);
                else
                    button(take(width), name, open, 5, symbol);
            };
            setting(setupW, Tune, L"校色设置", Page::Setup);
            setting(geoW, Clock, L"观测信息设置", Page::Observation);
        }
        x = right;
        auto toggleHist = [this] { hist = !hist; redraw(); };
        if (histWidth == iconW)
            tool(take(histWidth), Hist, L"直方图", toggleHist, hist);
        else
            button(take(histWidth), L"直方图", toggleHist, hist ? 1 : 5, Hist);
        tool(take(iconW), Tray, L"显示或收起照片栏", [this] { tray = !tray; redraw(); }, tray);
        tool(take(iconW), Sidebar, L"显示或收起调整栏", [this] {
            side = !side;
            focus = false;
            redraw();
        }, side && !focus);
        tool(take(iconW), LayoutReset, L"布局复位", [this] { resetLayout(); });
        auto save = take(saveW);
        if (saveW == 84)
            button(save, L"导出", [this] { dialog(Page::Export); }, 2, Download);
        else {
            rect(dc, save, inside(save, mx, my) ? RGB(180, 212, 255) : blue, 4);
            icon(save, Download, RGB(16, 31, 51), 16);
            hit(save, [this] { dialog(Page::Export); }, L"导出  Ctrl+S");
        }
    }

    void resetLayout() {
        histScale = 1;
        histLow = 0;
        bin = -1;
        hist = true;
        histX = -1;
        histY = 53;
        histW = 273;
        histH = 146;
        side = true;
        layout = 0;
        sideWidth = 0;
        tray = focus = reorder = false;
        scroll[0] = scroll[1] = 0;
        orientTray = false;
        viewMode = 0;
        std::fill(folded, folded + 9, false);
        std::iota(order, order + 9, 0);
        fit();
    }
    void preferences(bool write) {
        if (storage.empty() || !shot.empty())
            return;
        auto file = storage / L"layout.ini";
        if (write) {
            std::error_code ec;
            std::filesystem::create_directories(storage, ec);
            std::ofstream out(file);
            out << side << " " << tray << " " << hist << " " << histW << " " << histH << " " << histX
                << " " << histY << " " << layout << " " << autoSum << " " << showMask << " ";
            for (int i : order)
                out << i << " ";
            for (bool b : folded)
                out << b << " ";
            out << sideWidth;
        } else {
            std::ifstream in(file);
            if (!in)
                return;
            in >> side >> tray >> hist >> histW >> histH >> histX >> histY >> layout >> autoSum >>
                showMask;
            int seen = 0;
            for (int &i : order) {
                in >> i;
                if (i >= 0 && i <= 8)
                    seen |= 1 << i;
            }
            for (bool &b : folded)
                in >> b;
            in >> sideWidth;
            if (!in || sideWidth < 0 || sideWidth > 864 || seen != 511 || layout < 0 || layout > 2 ||
                histW < 245 || histH < 110 || histX > 30000 || histY > 30000)
                resetLayout();
        }
    }
#ifdef _WIN32
    vector<Path> pickFiles(bool exporting, const wstring &ext, wstring stem, bool many,
                           const wchar_t *caption) {
        vector<wchar_t> path(65536);
        if (exporting) {
            stem += L"." + ext;
            wcsncpy(path.data(), stem.c_str(), path.size() - 1);
        }
        OPENFILENAMEW p{};
        p.lStructSize = sizeof(p);
        p.hwndOwner = win;
        p.lpstrTitle = caption;
        p.lpstrFile = path.data();
        p.nMaxFile = path.size();
        wstring filters = ext + L" (*." + ext + L")";
        filters += L'\0';
        filters += L"*." + ext;
        filters += L'\0';
        p.lpstrFilter = ext.empty() ? L"照片 · TIFF / PNG / JPEG\0*.tif;*.tiff;*.png;*.jpg;*.jpeg\0\0"
                                    : filters.c_str();
        p.lpstrDefExt = ext.empty() ? nullptr : ext.c_str();
        p.Flags = OFN_NOCHANGEDIR | OFN_PATHMUSTEXIST | OFN_EXPLORER |
                  (exporting ? OFN_OVERWRITEPROMPT : OFN_FILEMUSTEXIST) |
                  (many ? OFN_ALLOWMULTISELECT : 0);
        if (!(exporting ? GetSaveFileNameW(&p) : GetOpenFileNameW(&p)))
            return {};
        Path first(path.data());
        auto q = path.data() + wcslen(path.data()) + 1;
        if (!many || !*q)
            return {first};
        vector<Path> files;
        for (; *q; q += wcslen(q) + 1)
            files.push_back(first / q);
        return files;
    }
#else
    vector<Path> pickFiles(bool exporting, const wstring &ext, wstring stem, bool many,
                           const wchar_t *caption);
#endif
    static bool suffixMatches(const Path &file, const wstring &ext) {
        auto suffix = file.extension().wstring();
        std::transform(suffix.begin(), suffix.end(), suffix.begin(), [](wchar_t c) {
            return wchar_t(std::towlower(c));
        });
        return suffix == L"." + ext || (ext == L"tif" && suffix == L".tiff") ||
               (ext == L"jpg" && suffix == L".jpeg");
    }
    vector<Path> picker(bool exporting = false, wstring ext = L"", wstring stem = L"",
                        bool many = false, const wchar_t *caption = nullptr) {
        auto files = pickFiles(exporting, ext, stem, many, caption);
        if (files.empty())
            return {};
        auto &first = files.front();
        if (exporting) {
            if (!suffixMatches(first, ext)) {
                say(L"扩展名与所选格式不符");
                return {};
            }
            auto source = [&](const Path &p) { return sameBand(first, p); };
            for (const auto &frame : doc.frames) {
                const auto &im = *frame.image;
                if (source(im.path) || std::any_of(im.bandSources.begin(), im.bandSources.end(), source)) {
                    say(L"请另存文件，不能覆盖原片。");
                    return {};
                }
            }
            if (doc.reference && source(doc.reference->path)) {
                say(L"不能覆盖参考图。");
                return {};
            }
        }
        return files;
    }
    void closeDialog() {
        page = Page::None;
        bandPreviewDirty = false;
        afterBandRender = {};
        bandProof.reset();
        bandLook.reset();
        menuItems.clear();
        samples.clear();
        combination.release();
        draft = Album{};
        redraw();
    }
    void choose(bool append = false) {
        auto files = picker(false, L"", L"", true, append ? L"追加照片" : L"导入照片");
        if (!files.empty())
            import(files, append);
    }
    bool confirm(int kind, const Path &file) {
        Query q{kind, file};
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (closing)
                throw Cancelled();
            answer = 0;
        }
#ifdef _WIN32
        if (!PostMessageW(win, askChoice, 0, LPARAM(&q)))
            throw Cancelled();
#else
        dispatch_async(dispatch_get_main_queue(), ^{ showQuestion(q); });
#endif
        std::unique_lock<std::mutex> lock(mutex);
        wake.wait(lock, [&] { return answer || closing; });
        if (answer < 0 || closing)
            throw Cancelled();
        return answer == 1;
    }
    void respond(int value) {
        closeDialog();
        {
            std::lock_guard<std::mutex> lock(mutex);
            answer = value;
        }
        wake.notify_one();
    }
    void task(wstring progress, std::function<void(Result &)> work, bool keepDialog = false) {
        if (busy)
            return;
        if (!keepDialog)
            closeDialog();
        busy = true;
        message = progress;
        timer(7);
        redraw();
        worker = std::thread([this, work = std::move(work)] {
            auto result = std::make_unique<Result>();
            try {
                work(*result);
            } catch (const Cancelled &) {
                result->cancel = true;
            } catch (const std::exception &e) {
                result->error = errorText(e);
            }
#ifdef _WIN32
            if (PostMessageW(win, complete, 0, LPARAM(result.get())))
                result.release();
#else
            auto ptr = result.release();
            dispatch_async(dispatch_get_main_queue(), ^{
                try {
                    receive(ptr);
                    if (!closing && !shot.empty() && loaded() && !busy)
                        captureImage();
                } catch (const std::exception &e) {
                    if (shot.empty())
                        say(errorText(e));
                    else {
                        quitCode = 4;
                        CFRunLoopStop(CFRunLoopGetMain());
                    }
                }
            });
#endif
        });
    }
    void receive(Result *ptr) {
        worker.join();
        std::unique_ptr<Result> job(ptr);
        busy = false;
        if (closing) {
#ifdef _WIN32
            DestroyWindow(win);
#else
            if (shot.empty())
                [NSApp replyToApplicationShouldTerminate:YES];
            else
                CFRunLoopStop(CFRunLoopGetMain());
#endif
            return;
        }
        if (job->cancel || !job->error.empty()) {
            if (!shot.empty()) {
#ifdef _WIN32
                PostQuitMessage(3);
#else
                quitCode = 3;
                CFRunLoopStop(CFRunLoopGetMain());
#endif
                return;
            }
            say(job->cancel ? L"已取消，保留原有工作区" : job->error);
            return;
        }
        message.clear();
        if (job->proof) {
            showBandPalette(std::move(*job->proof));
            return;
        }
        if (job->load) {
            installAlbum(std::move(job->album));
            if (!doc.diagnosis.empty())
                job->toast = wide(doc.diagnosis);
            if (f().image->eclipse == 1)
                job->toast = L"疑似月偏食，请核对暗区和蒙版。";
            if (f().image->model.footer)
                job->toast =
                    L"已保护底部水印  ·  " + wide(f().capture.source + "  " + f().capture.when);
        }
        if (!job->toast.empty())
            say(job->toast);
        if (!shot.empty() && loaded()) {
            if (scenario == L"narrow" || scenario == L"small")
                for (int i = 4; i < 9; i++)
                    folded[i] = true;
            if (scenario == L"append") {
                if (doc.frames.size() == 1 && f().image->path != data / L"demo.png") {
                    import({f().image->path, data / L"demo.png"}, true);
                    return;
                }
                if (doc.frames.size() != 2 || doc.index != 1)
                    throw std::runtime_error("append");
                sideWidth = 324;
                message.clear();
            }
            if (scenario == L"about")
                dialog(Page::About);
            if (scenario == L"bands" || scenario == L"bands-assigned") {
                dialog(Page::Bands);
                if (scenario == L"bands-assigned") {
                    import({L"moon_UV.tif", L"moon_IR850.tif", L"moon_L.tif", L"moon_G.tif"});
                    if (bandFiles != BandFiles{} || bandPool.size() != 4)
                        throw std::runtime_error("band roles");
                    for (int i = 0; i < 4; ++i)
                        setBand(i, bandPool[std::array<int, 4>{1, 3, 0, 2}[i]]);
                    if (bandFiles != BandFiles{L"moon_IR850.tif", L"moon_G.tif", L"moon_UV.tif", L"moon_L.tif"})
                        throw std::runtime_error("band assignment");
                    setBand(3, bandPool[1]);
                    if (bandFiles[3] != bandFiles[0])
                        throw std::runtime_error("shared luminance");
                    setBand(3, bandPool[2]);
                }
            }
            if (scenario == L"negative") {
                c().invert = 3;
                refresh(true);
            }
            if (scenario == L"gallery")
                dialog(Page::Gallery);
            if (scenario == L"bands-live") {
                // Explicit synthetic fixture from check_lrgb_shadows. Its
                // output.tif is the independent, uncached reference.
                const auto dir = f().image->path.parent_path();
                bandFiles = {dir / "R.tif", dir / "G.tif", dir / "B.tif", dir / "L.tif"};
                bandStretch = false;
                bandShadows = {150, 100};
                prepareBands();
                return;
            }
            if (scenario == L"bands-palette" || scenario == L"bands-editor" || scenario == L"bands-home") {
                // The offline fixture is the neutral JPEG/TIFF proof supplied
                // by the caller. Keep the open document as a separate control.
                cv::Mat bgr;
                cv::cvtColor(f().image->raw, bgr, cv::COLOR_RGB2BGR);
                auto frame = bandPaletteFrame(std::move(bgr), classicPalette);
                bandFiles = {L"first.tif", L"second.tif", L"third.tif", L"fourth.tif"};
                prepareBandWorkspace(frame, bandFiles);
                showBandPalette({std::move(frame), {}, BandColor::Spatial, true});
            }
            if (scenario == L"edge")
                dialog(Page::Edge);
            if (scenario == L"observation")
                dialog(Page::Observation);
            if (scenario == L"setup")
                dialog(Page::Setup);
            if (scenario == L"export")
                dialog(Page::Export);
            if (scenario == L"inspection")
                dialog(Page::Inspection);
            if (scenario == L"orient")
                orientTray = true;
            if (scenario == L"north" || scenario == L"orient" || scenario.rfind(L"dpi", 0) == 0) {
                f().orient = 1;
                frameAfterRotation();
                refresh(true);
            }
        }
        redraw();
    }
    static bool sameBand(const Path &a, const Path &b) {
        std::error_code ec;
        return !a.empty() && !b.empty() && (a == b || std::filesystem::equivalent(a, b, ec));
    }
    void importBands(const vector<Path> &files) {
        // Dropping files here adds candidates only. Channel assignments are
        // made exclusively by an explicit choice in a destination row.
        for (const auto &p : files) {
            if (std::none_of(bandPool.begin(), bandPool.end(),
                             [&](const Path &q) { return sameBand(p, q); })) {
                if (bandPool.size() >= 12) {
                    say(L"候选列表最多 12 张，请清空后再添加。");
                    return;
                }
                bandPool.push_back(p);
            }
        }
        message.clear();
        redraw();
    }
    void setBand(int index, const Path &file) {
        for (int j = 0; index < 3 && j < 3; ++j)
            if (j != index && sameBand(file, bandFiles[j])) {
                say(L"R、G、B 需使用不同原片。L 可复用其中一张。");
                return;
            }
        if (bandFiles[index] != file)
            resetBandView();
        bandFiles[index] = file;
        message.clear();
        redraw();
    }
    void resetBandView() {
        bandLook.reset();
        bandShadows = {};
        bandZoom = 0;
        bandCenter = {.5f, .5f};
    }
    void revisitBands() {
        // Revisiting the inputs releases the old master and its live cache.
        auto look = draft.current().edit();
        dialog(Page::Bands);
        bandLook = std::move(look);
    }
    void prepareBands() {
        if (bandFiles[0].empty() || bandFiles[1].empty() || bandFiles[2].empty()) {
            say(L"请手动指定 R、G、B 各一张原片。L 可留空。");
            return;
        }
        const auto files = bandFiles;
        const auto mode = bandMode;
        const float gain = mode == BandColor::Auto ? 0 : bandGains[bandStrength];
        const bool stretch = mode == BandColor::Auto && bandStretch;
        const auto shadows = mode == BandColor::Direct ? BandShadows{} : bandShadows;
        task(L"正在对齐、修正色差并生成配色预览…", [=](Result &result) {
            result.proof = composeBands(files, mode, gain, stretch, -1, shadows, true);
            prepareBandWorkspace(result.proof->frame, files);
            result.proof->frame.image->bandReport = result.proof->report;
        }, true);
    }
    void showBandPalette(BandComposite proof) {
        auto look = std::move(bandLook);
        closeDialog();
        bandProof = std::move(proof);
        bandShadows = bandProof->shadows;
        draft.frames.push_back(bandProof->frame);
        if (look)
            draft.current().edit() = *look;
        page = Page::Gallery;
        dialogScroll = lookScroll = 0;
        lookChoice = -1;
        gallery(0);
    }
    bool bandPending() const {
        return bandProof && bandProof->cache && !(bandShadows == bandProof->shadows);
    }
    void updateBandPreview(bool tiles) {
        if (!bandPreviewDirty || !bandProof)
            return;
        bandPreviewDirty = false;
        auto &fr = draft.current();
        fr.image = bandProof->frame.image;
        if (bandPending()) {
            // The draft shares the immutable master. Replace only its working
            // preview, never the source used by the editor or an export.
            fr.image = std::make_shared<Image>(*fr.image);
            fr.image->preview = previewBandShadows(*bandProof, bandShadows);
        }
        if (tiles)
            gallery(tab);
        else
            combination = plan(fr).apply(develop(fr, false));
    }
    void startBandRender() {
        if (!bandPending() || bandRender.valid() || drag)
            return;
        renderingCache = bandProof->cache;
        renderingShadows = bandShadows;
        try {
            bandRender = std::async(std::launch::async, renderBandShadows, *bandProof, bandShadows);
            timer(2, 24);
        } catch (...) {
            restoreBandMaster();
            throw;
        }
    }
    void restoreBandMaster() {
        afterBandRender = {};
        bandShadows = bandProof->shadows;
        draft.current().image = bandProof->frame.image;
        bandPreviewDirty = false;
        gallery(tab);
    }
    void checkBandRender() {
        if (closing || !bandRender.valid())
            return;
        if (bandRender.wait_for(std::chrono::milliseconds(0)) != std::future_status::ready) {
            timer(2, 24);
            return;
        }
        const bool same = bandProof && bandProof->cache && renderingCache.lock() == bandProof->cache &&
                          renderingShadows == bandShadows;
        try {
            auto next = bandRender.get();
            // A previous drag or a closed gallery may finish late. Never
            // replace the user's latest palette, pan or parameter choice.
            if (same) {
                bandProof = std::move(next);
                draft.current().image = bandProof->frame.image;
                bandPreviewDirty = false;
                gallery(tab);
            }
        } catch (const std::exception &e) {
            if (same) {
                restoreBandMaster();
                say(errorText(e));
                return;
            }
        }
        if (bandPending())
            startBandRender();
        else if (afterBandRender) {
            auto done = std::move(afterBandRender);
            afterBandRender = {};
            done();
        }
        redraw();
    }
    void changeBandShadows(BandShadows next) {
        if (!bandProof || !bandProof->cache || next == bandShadows)
            return;
        bandShadows = next;
        bandPreviewDirty = true;
        auto finish = [this] {
            if (!bandProof)
                return;
            startBandRender();
            if (bandPreviewDirty)
                updateBandPreview(true);
            else
                gallery(tab);
        };
        if (drag)
            release = finish;
        else
            finish();
        redraw();
    }
    void withBandMaster(Action action) {
        if (!bandPending())
            action();
        else {
            afterBandRender = std::move(action);
            startBandRender();
            redraw();
        }
    }
    void editBandPalette() {
        // closeDialog releases both preview objects. Move the entire draft
        // first so later palette edits still start from its neutral master.
        auto next = std::move(draft);
        closeDialog();
        installAlbum(std::move(next));
        say(L"合成图已暂存于内存，退出前请导出成片。");
    }
    void saveBandPalette() {
        auto stem = bandFiles[3].empty() ? wstring(L"RGB_彩月_") : wstring(L"LRGB_彩月_");
        auto picked = picker(true, L"tif", stem + paletteNames[draft.current().edit().palette]);
        if (picked.empty())
            return;
        const auto dest = picked.front();
        auto source = [&](const Path &p) { return sameBand(dest, p); };
        if (std::any_of(bandFiles.begin(), bandFiles.end(), source) ||
            std::any_of(bandPool.begin(), bandPool.end(), source)) {
            say(L"请选择新的文件名，不能覆盖原片。");
            return;
        }
        const auto selected = draft.current();
        task(L"正在保存所选配色…", [=](Result &result) {
            save(dest, output(selected, Format::Tiff, 16), true);
            result.toast = L"已保存  ·  " + dest.filename().wstring();
        }, true);
    }
    void import(vector<Path> files, bool append = false) {
        if (files.empty() || busy)
            return;
        if (page == Page::Bands) {
            importBands(files);
            return;
        }
        if (files.size() == 1 && suffixMatches(files[0], L"json")) {
            restoreFile(files[0]);
            return;
        }
        Album a = append ? doc : Album{};
        vector<Path> fresh;
        for (const auto &file : files) {
            auto same = [&](const Path &other) {
                return sameBand(file, other);
            };
            if (std::none_of(a.frames.begin(), a.frames.end(),
                             [&](const Frame &frame) { return same(frame.image->path); }) &&
                std::none_of(fresh.begin(), fresh.end(), same))
                fresh.push_back(file);
        }
        if (fresh.empty()) {
            say(L"照片已在工作区中");
            return;
        }
        a.index = int(a.frames.size());
        bool post = loaded() && f().post && (append || !doc.hasComposite());
        if (!append && loaded()) {
            a.useCGI = doc.useCGI;
            if (f().image->path != data / L"demo.png")
                a.algorithm = doc.algorithm;
        }
        task(L"正在识别月面、匹配地貌…", [=](Result &result) mutable {
            for (auto &file : fresh) {
                auto frame = loadFrame(file, data, [&](int k) { return confirm(k, file); }, 0, post);
                if (frame.post && !post) {
                    post = true;
                    for (auto &prior : a.frames)
                        prior.mode(true);
                }
                a.frames.push_back(std::move(frame));
            }
            calibrateGroup(a);
            // Apply the initial view only to newly opened bundled examples.
            // Appending photos must preserve any edits to an existing demo.
            for (size_t i = a.index; i < a.frames.size(); ++i) {
                auto &frame = a.frames[i];
                if (frame.image->path == data / L"demo.png") {
                    frame.orient = 1;
                    applyRotationCrop(frame);
                }
            }
            result.album = std::move(a);
            result.load = true;
        });
    }
    void exportTo(Format kind, Scope mode = Scope::Merged, bool transparent = false) {
        bool zip = mode == Scope::Each || mode == Scope::Album;
        wstring ext = zip ? L"zip" : extension(f(), kind);
        const auto &im = *f().image;
        wstring name = im.isComposite() ? (im.bandSources[3].empty() ? L"RGB" : L"LRGB")
                                        : im.path.stem().wstring();
        name += kind == Format::Csv        ? L"_联合校色数据"
                : kind == Format::Report   ? L"_处理报告"
                : kind == Format::Mask     ? L"_月面蒙版"
                : kind == Format::Original ? L"_原片月亮"
                : kind == Format::Cutout || transparent ? L"_透明月亮"
                : mode == Scope::Each      ? L"_逐盘"
                                           : L"_彩月";
        auto files = picker(true, ext, name);
        if (files.empty())
            return;
        auto job = doc;
        int precision = kind == Format::Jpeg ? 8 : bits;
        task(L"正在导出  " + name, [=](Result &result) {
            auto bytes = archive(job, kind, precision, mode, transparent);
            save(files.front(), bytes, true);
            result.toast = L"已导出  " + files.front().filename().wstring();
        });
    }
    void restoreFile(Path path = {}) {
        if (!loaded()) {
            say(L"请先按报告中的顺序打开原片。");
            return;
        }
        if (path.empty()) {
            auto files = picker(false, L"json");
            if (files.empty())
                return;
            path = files[0];
        }
        Album next = restore(doc, read(path, 67108864));
        for (auto &frame : next.frames)
            if (frame.encoding != doc.frames[&frame - next.frames.data()].encoding) {
                auto image = loadFrame(
                    frame.image->path, data, [](int k) { return k == 2; }, frame.encoding, frame.post);
                frame.image = image.image;
            }
        if (next.reference && next.refEncoding != doc.refEncoding)
            next.reference =
                loadFrame(
                    next.reference->path, data, [](int k) { return k == 2; }, next.refEncoding)
                    .image;
        calibrateGroup(next);
        change([&] { doc = std::move(next); });
        say(L"已恢复原片的调整参数与月面蒙版");
    }
    void saveLook() {
        if (storage.empty())
            return;
        dialog(Page::Looks);
    }
    vector<Path> looks() {
        vector<Path> files;
        std::error_code ec;
        for (auto &e : std::filesystem::directory_iterator(storage / L"looks", ec))
            if (e.is_regular_file() && e.path().extension() == L".json")
                files.push_back(e.path());
        std::sort(files.begin(), files.end());
        return files;
    }
    void loadLook(Path p) {
        auto look = loadPreset(c(), read(p, 65536));
        closeDialog();
        change([&] { c() = look; });
    }
    void presetMenu(RECT r) {
        menu(
            r,
            {L"保存后期预设…", L"载入后期预设…", L"导入处理报告 JSON…", L"存为我的配色…",
             L"管理我的配色…"},
            -1,
            [this](int i) {
                if (i == 0) {
                    auto files = picker(true, L"json", L"MoonPalette_配色");
                    if (!files.empty())
                        save(files[0], preset(c(), f().post), true);
                }
                if (i == 1) {
                    auto files = picker(false, L"json");
                    if (!files.empty())
                        loadLook(files.front());
                }
                if (i == 2)
                    restoreFile();
                if (i >= 3)
                    saveLook();
            },
            200);
    }
    void mainMenu() {
        vector<wstring> items = {L"导入照片…    Ctrl+O", L"追加照片…", L"试用示例文件"};
        if (loaded())
            items.insert(items.end(), {L"导入处理报告 JSON…", L"照片与处理信息    Ctrl+I",
                                       L"观测信息设置", L"校色设置", L"联合校准研究与采样检查",
                                       L"保存整月校色参数…", L"载入整月校色参数…", L"取消复用整月参数",
                                       tray ? L"收起照片栏" : L"展开照片栏", L"移除当前照片",
                                       L"后期预设与配色", L"切换单栏 / 双栏布局"});
        items.insert(items.end(),
                     {L"多通道合成…", hist ? L"隐藏直方图" : L"显示直方图", L"布局复位", L"关于 MoonPalette"});
        menu(
            box(6, 4, 46, 35), items, -1,
            [this](int i) {
                if (!loaded() && i >= 3)
                    i += 12;
                switch (i) {
                case 0:
                    choose();
                    break;
                case 1:
                    choose(true);
                    break;
                case 2:
                    import({data / L"demo.png"});
                    break;
                case 3:
                    restoreFile();
                    break;
                case 4:
                    dialog(Page::Info);
                    break;
                case 5:
                    dialog(Page::Observation);
                    break;
                case 6:
                    dialog(Page::Setup);
                    break;
                case 7:
                    dialog(Page::Inspection);
                    break;
                case 8: {
                    auto bytes = calibration(f());
                    auto files = picker(true, L"json", L"MoonPalette_整月参数");
                    if (!files.empty())
                        save(files.front(), bytes, true);
                    break;
                }
                case 9: {
                    auto files = picker(false, L"json");
                    if (!files.empty()) {
                        auto manual = read(files.front(), 262144);
                        auto m = loadCalibration(manual);
                        change([&] {
                            f().manual = manual;
                            auto model = f().image->model;
                            model.center = m.center;
                            model.target = m.target;
                            model.transform = m.transform;
                            model.response = {};
                            model.peak = m.peak;
                            model.field.release();
                            model.spectral.reset();
                            f().calibrated = model;
                            f().method = "manual";
                        });
                    }
                    break;
                }
                case 10:
                    change(
                        [&] {
                            f().manual.clear();
                            f().method = "lroc";
                            f().calibrated.reset();
                        },
                        true);
                    break;
                case 11:
                    tray = !tray;
                    break;
                case 12:
                    remove(doc.index);
                    break;
                case 13:
                    presetMenu(box(6, 4, 46, 35));
                    break;
                case 14:
                    sideWidth = 0;
                    layout = columns == 1 ? 2 : 1;
                    scroll[0] = scroll[1] = 0;
                    break;
                case 15:
                    dialog(Page::Bands);
                    break;
                case 16:
                    hist = !hist;
                    break;
                case 17:
                    resetLayout();
                    break;
                case 18:
                    dialog(Page::About);
                    break;
                }
                redraw();
            },
            231);
    }

    wstring customName = L"我的配色";
    int lookScroll = 0, lookChoice = -1;
    cv::Mat combination;
    vector<Path> galleryLooks;
    static void transfer(Controls &dest, const Controls &src) {
        dest.order = src.order;
        dest.invert = src.invert;
        dest.choosePalette(src.palette);
        dest.enabled = true;
        auto &g = dest.grade;
        g.mixer = src.grade.mixer;
        g.hsl = src.grade.hsl;
        g.wheels = src.grade.wheels;
        g.blending = src.grade.blending;
        g.pivot = src.grade.pivot;
        g.balance = src.grade.balance;
        g.preserve = src.grade.preserve;
        for (int j = 1; j < 4; j++)
            g.curves[j] = src.grade.curves[j];
    }
    void gallery(int t) {
        tab = t;
        samples.clear();
        combination = plan(draft.current()).apply(develop(draft.current(), false));
        if (t == 4)
            galleryLooks = looks();
        Frame proxy = draft.current();
        auto im = std::make_shared<Image>(*proxy.image);
        proxy.image = im;
        im->preview = thumbnail(im->preview, 275);
        proxy.labels.release();
        proxy.alpha.release();
        cv::resize(draft.current().labels, proxy.labels, im->preview.size(), 0, 0, cv::INTER_NEAREST);
        cv::resize(draft.current().alpha, proxy.alpha, im->preview.size(), 0, 0, cv::INTER_AREA);
        int count = t == 0   ? int(std::size(paletteOrder))
                    : t == 2 ? 4
                    : t == 4 ? std::min(8, std::max(0, int(galleryLooks.size()) - lookScroll))
                             : 6;
        for (int i = 0; i < count; i++) {
            auto &a = proxy.edit();
            if (!t)
                a.choosePalette(paletteOrder[i]);
            if (t == 1)
                a.order = i;
            if (t == 2)
                a.invert = i;
            if (t == 3) {
                a.grade.mixer = mixerPresets[i];
                a.enabled = true;
            }
            if (t == 4) {
                a = draft.current().edit();
                transfer(a, loadPreset(a, read(galleryLooks[i + lookScroll], 65536)));
            }
            samples.push_back(plan(proxy).apply(develop(proxy, false)));
        }
        redraw();
    }
    void dialog(Page p, int k = 0) {
        if (busy || (!loaded() && p != Page::About && p != Page::Bands))
            return;
        if (p == Page::Bands && !bandProof)
            resetBandView();
        defaultZone = "+08:00";
        closeDialog();
        dialogScroll = 0;
        page = p;
        tab = k;
        draft = doc;
        obIndex = doc.index;
        if (loaded())
            setupEncoding = f().encoding;
        if (p == Page::Export) {
            scope = Scope::Merged;
        }
        if (p == Page::Looks) {
            lookScroll = 0;
            customName = L"我的配色 " + num(looks().size() + 1);
        }
        if (p == Page::Gallery) {
            lookChoice = -1;
            lookScroll = 0;
            gallery(k);
        }
        if (p == Page::Edge)
            edgePreview();
        if (p == Page::Inspection) {
            tab = doc.csv.empty() ? 1 : 0;
            inspection();
        }
        redraw();
    }
    int edgeZoom = 0, edgeX = 0, edgeY = 0;
    void edgePreview() {
        samples.clear();
        edgeX = edgeY = 0;
        auto &frame = f();
        auto &im = *frame.image;
        int w = im.raw.cols, h = im.raw.rows;
        auto mask = frame.active ? frame.labels == frame.active : frame.labels > 0;
        cv::Mat ids = mask;
        auto bounds = cv::boundingRect(ids);
        if (bounds.empty())
            throw std::runtime_error("landmarks");
        cv::Point2f dir;
        if (edgeSide < 4) {
            float a = (edgeSide - 1) * float(CV_PI / 2);
            dir = {cosf(a), sinf(a)};
        } else {
            auto p = frame.savedPose.value_or(im.model.pose);
            float sign = edgeSide == 4 ? 1.f : -1.f;
            dir = cv::Point2f(p(0, 1), p(1, 1));
            dir *= sign / std::max(1., cv::norm(dir));
        }
        cv::Point2f center(bounds.x + bounds.width * .5f, bounds.y + bounds.height * .5f),
            best = center;
        float score = -1;
        for (int y = bounds.y; y < bounds.br().y; y++)
            for (int x = bounds.x; x < bounds.br().x; x++)
                if (ids.at<uchar>(y, x)) {
                    auto v = cv::Point2f(x, y) - center;
                    float s = v.dot(dir) - .45f * std::abs(v.cross(dir));
                    if (s > score) {
                        score = s;
                        best = {float(x), float(y)};
                    }
                }
        int cw = std::min(w, 240), ch = std::min(h, 156);
        cv::Rect area(std::clamp(cvRound(best.x * w / ids.cols) - cw / 2, 0, w - cw),
                      std::clamp(cvRound(best.y * h / ids.rows) - ch / 2, 0, h - ch), cw, ch);
        for (int i = 0; i < 4; i++) {
            Frame alt = frame;
            alt.edit().defringe = i > 0;
            alt.edit().limb = std::max(0, i - 1);
            samples.push_back(limbDetail(alt, area));
        }
    }
    void edgePage(int l, int top, int sw, int b, Action &ok) {
        auto &a = draft.current().edit();
        tabs(box(l, top, std::min(516, sw - 154), 32),
             {L"上缘", L"右缘", L"下缘", L"左缘", L"南极侧", L"北极侧"}, edgeSide, [this](int i) {
                 edgeSide = i;
                 edgePreview();
                 redraw();
             });
        tabs(box(l + sw - 139, top, 139, 32), {L"1×", L"2×", L"4×"}, edgeZoom, [this](int i) {
            edgeZoom = i;
            edgeX = edgeY = 0;
            redraw();
        });
        if (samples.empty())
            return;
        auto &frame = f();
        float band = std::clamp(frame.image->model.diameter * .004f, 2.f, 22.f);
        label(box(l, top + 38, sw, 28),
              L"原片方向    ·    " + num(samples[0].cols) + L" × " + num(samples[0].rows) +
                  L" px    ·    修复宽度 " + num(band, 1) + L" px    ·    放大后可同步拖动四张图",
              muted, 12);
        for (int i = 0; i < 4; i++) {
            auto &m = samples[i];
            int x = l + sw * i / 4 + 3;
            auto r = box(x, top + 74, sw / 4 - 6, b - top - 131);
            rect(dc, r, RGB(7, 9, 11));
            int cw = m.cols >> edgeZoom, ch = m.rows >> edgeZoom;
            int ox = std::clamp((m.cols - cw) / 2 + edgeX, 0, m.cols - cw),
                oy = std::clamp((m.rows - ch) / 2 + edgeY, 0, m.rows - ch);
            contain(dc, r, m(cv::Rect(ox, oy, cw, ch)).clone());
            hit(r, [this, ox, oy, cw, ch, r, i] {
                int x = mx, y = my, dx = (samples[i].cols - cw) / 2, dy = (samples[i].rows - ch) / 2;
                float k = std::max(float(cw) / width(r), float(ch) / height(r));
                if (edgeZoom)
                    drag = [=](int u, int v) {
                        edgeX = std::clamp(ox - dx + cvRound((x - u) * k), -dx, dx);
                        edgeY = std::clamp(oy - dy + cvRound((y - v) * k), -dy, dy);
                        redraw();
                    };
            });
        }
        int which = a.defringe ? std::min(a.limb + 1, 3) : 0;
        tabs(box(l, b - 44, sw, 32), {L"修复前", L"综合（推荐）", L"仅光学补偿", L"仅邻色补偿"}, which,
             [this](int k) {
                 auto &a = draft.current().edit();
                 a.defringe = k > 0;
                 a.limb = std::max(0, k - 1);
                 redraw();
             });
        const wchar_t *descriptions[] = {L"不进行月缘修复。",
                                         L"结合光学补偿和邻近区域的颜色去除色边，尽量保留月面本色。",
                                         L"抑制月缘的通道色差。", L"使用月缘内侧的颜色补偿色边。"};
        label(box(l, b, sw - 185, 32), descriptions[which], muted, 12);
        ok = [this] {
            auto cfg = draft.current().edit();
            closeDialog();
            change([&] { c() = cfg; });
        };
    }
    std::string defaultZone = "+08:00";
    void clockField(RECT r, Capture &p) {
        auto split = p.when.find_first_of("Z+-", 19);
        std::string time = p.when.substr(0, split);
        if (time.size() > 10)
            time[10] = ' ';
        std::string zone = split != std::string::npos ? p.when.substr(split) : defaultZone;
        field(box(r.left, r.top, width(r) - 119, 31), wide(time), [&p, zone](wstring s) {
            auto value = utf8(s);
            if (value.size() == 16)
                value += ":00";
            if (value.size() > 10)
                value[10] = 'T';
            p.when = value.empty() ? "" : value + zone;
        });
        label(box(r.right - 113, r.top, 35, 31), L"UTC", muted, 12);
        field(box(r.right - 76, r.top, 76, 31), wide(zone), [this, &p](wstring s) {
            auto v = utf8(s);
            if (!p.when.empty())
                p.when = p.when.substr(0, p.when.find_first_of("Z+-", 19)) + v;
            else
                defaultZone = v;
        });
    }
    void places(int x, int y, int span, Capture &p, bool elevation) {
        auto col = [&](int i, wstring title, double &v, double lo, double hi, int decimals) {
            int cw = (span + 8) / (elevation ? 3 : 2);
            label(box(x + cw * i, y, cw - 8, 25), title, muted, 12);
            field(box(x + cw * i, y + 27, cw - 8, 28), num(v, decimals), [ptr = &v, lo, hi](wstring s) {
                double n = std::stod(s);
                if (!(n >= lo && n <= hi))
                    throw std::runtime_error("time");
                *ptr = n;
            });
        };
        col(0, L"纬度 °N", p.lat, -90, 90, 6);
        col(1, L"经度 °E", p.lon, -180, 180, 6);
        if (elevation)
            col(2, L"海拔 m", p.elevation, -500, 10000, 0);
    }
    void shadowControls(int x, int y, int sw) {
        card(dc, box(x, y, sw, 48), sheet, line, 7);
        const int cell = (sw - 124) / 2;
        const int nameWidth = sw < 790 ? 62 : 78;
        slide(box(x + 12, y + 9, cell - 16, 30), L"暗部保色", bandShadows.color,
              BandShadows::minColor, BandShadows::maxColor, 0,
              [this](float v) { changeBandShadows({int(v), bandShadows.edge}); },
              rail, rail, nameWidth, 45, L"%", true, 100);
        rect(dc, box(x + cell + 6, y + 11, 1, 26), line);
        slide(box(x + cell + 20, y + 9, cell - 16, 30), L"坑缘保护", bandShadows.edge,
              BandShadows::minEdge, BandShadows::maxEdge, 0,
              [this](float v) { changeBandShadows({bandShadows.color, int(v)}); },
              rail, rail, nameWidth, 45, L"%", bandShadows.color != 0, 100);
        button(box(x + sw - 105, y + 9, 96, 30), L"重置暗部",
               [this] { changeBandShadows({}); }, 3, Reset);
    }
    void dialogBox() {
        if (page == Page::None)
            return;
        hits.clear();
        {
#ifdef _WIN32
            Gdiplus::Graphics g(dc);
            Gdiplus::SolidBrush scrim(paintColor(black, 104));
            g.FillRectangle(&scrim, 0, 0, physical(w), physical(h));
#else
            dimBackground(dc, w, h);
#endif
        }
        const bool compactBands = page == Page::Bands && h < 487;
        int ww = 444, hh = 326;
        wstring caption, action = L"应用";
        switch (page) {
        case Page::Bands:
            caption = L"多通道合成";
            ww = 584;
            hh = compactBands ? 412 : 465;
            action = L"合成并配色";
            break;
        case Page::Export:
            caption = L"导出图像";
            ww = 382;
            hh =
                296 + (f().active && scope != Scope::Album ? 94 : 0) + (doc.frames.size() > 1 ? 40 : 0);
            action = L"导出…";
            break;
        case Page::Info:
            caption = L"照片与处理信息";
            hh = 498;
            ww = 494;
            action = L"完成";
            break;
        case Page::Inspection:
            caption = doc.csv.empty() ? L"校色与采样检查" : L"联合校准研究与采样检查";
            ww = 1050;
            hh = 660;
            action = L"应用方案";
            break;
        case Page::Observation:
            caption = L"观测信息设置";
            hh = draft.frames.size() > 1 ? 356 : 322;
            ww = 472;
            break;
        case Page::Setup:
            caption = L"校色设置";
            ww = 490;
            hh = 470 + (draft.frames.size() > 1 ? 40 : 0) + (draft.reference ? 179 : 0);
            break;
        case Page::Looks:
            caption = L"我的配色";
            hh = 418;
            action = L"完成";
            break;
        case Page::About:
            caption = L"关于 MoonPalette";
            hh = 268;
            action = L"完成";
            break;
        case Page::Gallery:
            caption = L"配色方案";
            if (bandProof) {
                auto mode = bandProof->selected;
                caption = L"多通道合成  ·  配色方案     ";
                caption += mode == BandColor::Spatial ? L"WAC2 空间校色"
                           : mode == BandColor::Wac ? L"WAC2 全局校色"
                           : mode == BandColor::Relative ? L"通道相对平衡"
                           : L"直接合成";
                caption += bandProof->stretched ? L"  ·  自动拉伸" : L"  ·  保留原亮度";
            }
            ww = 1080;
            hh = bandProof && bandProof->cache ? 720 : 660;
            action = L"应用到照片";
            break;
        case Page::Edge:
            caption = L"月缘修复 · 对比预览";
            ww = 1200;
            hh = 454;
            action = L"应用修复";
            break;
        case Page::Confirm:
            caption = question == 1   ? L"检测到黑白素材"
                      : question == 2 ? L"疑似血月"
                      : question < 0  ? L"无法确认月面"
                                      : L"检测到 " + num(question - 10) + L" 个月盘";
            action = question == 2 ? L"继续处理" : question > 10 ? L"逐个处理" : L"切换到仅后期";
            ww = 454;
            hh = 450;
            break;
        default:
            return;
        }
        ww = std::min(ww, w - 28);
        if (page == Page::Gallery || page == Page::Inspection || page == Page::Edge)
            hh = std::min(hh, h - 28);
        dialogMax = std::max(0, hh + 22 - h);
        dialogScroll = std::clamp(dialogScroll, 0, dialogMax);
        int x = (w - ww) / 2, y = std::max(11, (h - hh) / 2) - dialogScroll, l = x + 18,
            r = x + ww - 18, sw = ww - 36, b = y + hh - (compactBands ? 46 : 50);
        card(dc, box(x - 4, y - 4, ww + 8, hh + 8), black, black, 10);
        card(dc, box(x, y, ww, hh), body, entryBorder, 9);
        label(box(l, y + 6, sw - 30, 35), caption, ink, 16, 600);
        auto dismiss = [this] {
            if (page == Page::Confirm)
                respond(-1);
            else
                closeDialog();
        };
        tool(box(r - 20, y + 9, 24, 25), Close, L"关闭", dismiss);
        int top = y + (compactBands ? 46 : 52);
        const int rowStep = compactBands ? 34 : 40;
        auto row = [&](int lineIndex, const wstring &name) {
            int yy = top + lineIndex * rowStep;
            label(box(l, yy, 98, 31), name, ink);
            return box(l + 98, yy, sw - 98, 31);
        };
        auto note = [&](RECT area, const wstring &s) {
            text(dc, area, s, page == Page::Confirm ? 13 : 12, muted, 400, DT_WORDBREAK);
        };
        Action ok = [this] { closeDialog(); };
        switch (page) {
        case Page::Bands: {
            button(box(l, top, sw - 78, 31), bandPool.empty() ? L"添加候选图…   也可将黑白图拖到此窗口"
                   : L"继续添加候选图…   已载入 " + num(bandPool.size()) + L" 张", [this] {
                auto files = picker(false, L"", L"", true, L"添加候选图，再手动分配通道");
                if (!files.empty())
                    importBands(files);
            }, 4, Open);
            button(box(r - 70, top, 70, 31), L"清空", [this] {
                bandPool.clear();
                bandFiles = {};
                resetBandView();
                redraw();
            }, 4);
            const wchar_t *names[] = {L"R    红", L"G    绿", L"B    蓝", L"L    亮度"};
            for (int i = 0; i < 4; ++i) {
                auto rect = row(i + 1, names[i]);
                rect.right -= 78;
                auto browse = [this, i] {
                    const wchar_t *prompts[] = {L"指定红通道 R", L"指定绿通道 G",
                                                L"指定蓝通道 B", L"指定亮度 L，可复用 R、G 或 B"};
                    auto picked = picker(false, L"", L"", false, prompts[i]);
                    if (!picked.empty())
                        setBand(i, picked.front());
                };
                vector<Path> choices = bandPool;
                auto include = [&](const Path &file) {
                    if (!file.empty() && std::none_of(choices.begin(), choices.end(),
                            [&](const Path &p) { return sameBand(p, file); }))
                        choices.push_back(file);
                };
                if (i == 3)
                    for (int j = 0; j < 3; ++j)
                        include(bandFiles[j]);
                else
                    include(bandFiles[3]);
                include(bandFiles[i]);
                if (choices.empty()) {
                    button(rect, i == 3 ? L"可选，留空使用 G 的亮度" : L"选择黑白图…", browse, 4);
                } else {
                    const auto &selected = bandFiles[i];
                    vector<wstring> labels{i == 3 ? L"留空 · 跟随 G 通道" : L"未分配"};
                    int index = 0;
                    for (const auto &file : choices) {
                        auto labelText = file.filename().wstring();
                        if (std::count_if(choices.begin(), choices.end(), [&](const Path &other) {
                                return file.filename() == other.filename();
                            }) > 1)
                            labelText = file.parent_path().filename().wstring() + L" / " + labelText;
                        if (i == 3)
                            for (int j = 0; j < 3; ++j)
                                if (sameBand(file, bandFiles[j]))
                                    labelText = L"复用 " + wstring(1, L"RGB"[j]) + L"  ·  " + labelText;
                        labels.push_back(labelText);
                        if (sameBand(file, selected))
                            index = int(labels.size()) - 1;
                    }
                    combo(rect, labels, index, [this, i, choices](int k) {
                        setBand(i, k ? choices.at(k - 1) : Path{});
                    });
                }
                button(box(r - 70, rect.top, 70, 31), L"浏览…", browse, 4);
            }
            combo(row(5, L"处理方式"), {L"自动处理  ·  相对校色", L"直接合成", L"WAC2 全局校色", L"WAC2 空间校色"},
                  int(bandMode), [this](int k) {
                      if (bandMode != BandColor(k))
                          bandLook.reset();
                      bandMode = BandColor(k);
                      bandStrength = defaultBandGain(bandMode);
                      redraw();
                  });
            if (bandMode == BandColor::Auto) {
                tabs(row(6, L"亮度处理"), {L"自动拉伸", L"保留原亮度"}, bandStretch ? 0 : 1,
                     [this](int k) { bandStretch = k == 0; redraw(); });
            } else {
                vector<wstring> levels{L"1×", L"3×", L"4.5×", L"6×", L"9×"};
                levels[defaultBandGain(bandMode)] += L"  默认";
                combo(row(6, L"色彩倍率"), levels, bandStrength, [this](int k) { bandStrength = k; redraw(); });
            }
            if (!compactBands) {
                note(box(l, top + 281, sw, 22), L"R、G、B 使用不同的线性黑白图。L 可复用其中一张，也可另选亮度图。");
                note(box(l, top + 303, sw, 22), bandMode == BandColor::Auto
                     ? L"自动对齐并修正色差。若 WAC2 校验未通过，将按实拍通道平衡颜色。"
                     : L"手动模式保留原亮度。若指定的 WAC2 校色未通过检验，将停止出图。");
            }
            if (bandMode != BandColor::Direct)
                note(box(l, top + (compactBands ? 244 : 325), sw, 22),
                     L"通过 WAC2 校验后，可在配色预览中实时调节暗部保色与坑缘保护。");
            label(box(l, b, sw - 170, 32), bandLook ? L"返回预览可保留所选配色和预览位置。" :
                  L"先预览配色方案，再进入主界面或另存 TIFF。", muted, 12);
            ok = [this] { prepareBands(); };
            break;
        }
        case Page::Confirm: {
            if (!samples.empty())
                contain(dc, box(l, top, sw, 212), samples[0]);
            label(box(l, top + 218, sw, 24), opening.filename().wstring(), ink, 13, 500, DT_CENTER);
            wstring prompt =
                question == 2 ? L"疑似血月，自动校色和饱和度增强可能改变月食原有的红色。低空或偏暖的照"
                                L"片也可能触发提示。是否继续处理？"
                : question == 1 ? L"这张照片没有可用的色差信息。是否切换到仅后期，直接调整明暗和色调？"
                                  L"切换将作用于工作区内的全部照片。"
                : question < 0
                    ? L"地貌匹配未通过，无法可靠分离月面。可以进入仅后期模式处理整张照片，或取消导入。"
                    : L"全部统一处理会对所有月盘使用同一组参数。逐个处理会分别记住每个月盘的调整，支持"
                      L"合并成片或逐盘导出。";
            note(box(l, top + 253, sw, 88), prompt);
            if (question == 1 || question > 10)
                button(
                    box(l, b, 146, 32), question == 1 ? L"继续彩月处理" : L"全部统一处理",
                    [this] { respond(2); }, 4);
            ok = [this] { respond(1); };
            break;
        }
        case Page::Export: {
            int rowIndex = 0;
            bool canIsolate = scope == Scope::Album
                ? std::all_of(doc.frames.begin(), doc.frames.end(),
                              [](const Frame &fr) { return fr.count() > 0; })
                : f().count() > 0;
            vector<wstring> types{L"完整成片"};
            if (canIsolate)
                types.insert(types.end(), {L"仅月亮  ·  处理后", L"仅月亮  ·  原片", L"月面蒙版"});
            else
                picture = PictureType::Full;
            combo(row(rowIndex++, L"图片类型"), types, int(picture), [this](int i) {
                picture = PictureType(i);
                if (picture == PictureType::Full && scope == Scope::Each)
                    scope = Scope::Merged;
                redraw();
            });
            if (doc.frames.size() > 1) {
                tabs(box(l, top + rowIndex * 40, sw, 32),
                     {L"当前照片", L"全部 " + num(doc.frames.size()) + L" 张  ·  ZIP"},
                     scope == Scope::Album, [this](int i) {
                         scope = i ? Scope::Album : Scope::Merged;
                         redraw();
                     });
                rowIndex++;
            }
            if (f().active && scope != Scope::Album) {
                combo(row(rowIndex++, L"月盘导出"),
                      {picture == PictureType::Full ? L"合并到原图" : L"合并已选月盘",
                       L"逐盘导出 · ZIP", L"仅当前月盘"},
                      scope == Scope::Each      ? 1
                      : scope == Scope::Current ? 2
                                                : 0,
                      [this](int i) {
                          scope = i == 1 ? Scope::Each : i == 2 ? Scope::Current : Scope::Merged;
                          if (scope == Scope::Each && picture == PictureType::Full) {
                              picture = PictureType::Moon;
                              moonFormat = photoFormat == Format::Jpeg ? Format::Png : photoFormat;
                          }
                          redraw();
                      });
                note(box(l, top + rowIndex * 40, sw, 54),
                     scope == Scope::Each
                         ? L"每个月盘独立保存为透明图或蒙版，共用当前裁剪范围。未选过的月盘保留原样。"
                     : scope == Scope::Current
                         ? L"只应用当前月盘的调整。其他月盘在成片中保留原样。"
                         : L"成片保留画面中的全部调整。蒙版和透明图包含已选过的月盘。");
                top += 54;
            }
            const bool moon = picture == PictureType::Moon;
            Format fmt = picture == PictureType::Mask ? Format::Mask
                       : picture == PictureType::Original ? Format::Original
                       : moon ? moonFormat : photoFormat;
            auto formatRow = row(rowIndex++, L"图像格式");
            auto fixed = [&](RECT field, const wstring &value) {
                card(dc, field);
                label(box(field.left + 7, field.top, width(field) - 10, 31), value, muted, 13);
            };
            const wstring sourceFormat = scope == Scope::Album ? L"随原片  ·  TIFF / PNG"
                                         : f().image->tiff ? L"TIFF" : L"PNG";
            if (fmt == Format::Mask)
                fixed(formatRow, L"PNG  ·  单通道");
            else if (fmt == Format::Original)
                fixed(formatRow, sourceFormat);
            else {
                vector<Format> kinds{Format::Tiff, Format::Linear, Format::Png};
                vector<wstring> names{L"TIFF  ·  sRGB", L"TIFF  ·  线性 RGB", L"PNG  ·  sRGB"};
                if (moon) {
                    kinds.push_back(Format::Cutout);
                    names.push_back(L"自动  ·  " + sourceFormat);
                } else {
                    kinds.push_back(Format::Jpeg);
                    names.push_back(L"JPG  ·  sRGB");
                }
                int selected = int(std::find(kinds.begin(), kinds.end(), fmt) - kinds.begin());
                combo(formatRow, names, selected, [this, moon, kinds](int i) {
                    (moon ? moonFormat : photoFormat) = kinds.at(i);
                    redraw();
                });
            }
            auto depth = row(rowIndex++, L"位深");
            if (fmt == Format::Jpeg)
                fixed(depth, L"8 位");
            else if (fmt == Format::Original)
                fixed(depth, scope == Scope::Album ? L"随原片" : num(f().image->bits) + L" 位 · 原始精度");
            else
                combo(depth, {L"16 位", L"8 位"}, bits == 8, [this](int k) {
                    bits = k ? 8 : 16;
                    redraw();
                });
            auto dimensions = plan(f()).size(f().image->raw.size());
            wstring summary = scope == Scope::Album
                                  ? L"各图使用各自的方向和裁剪范围。"
                                  : num(dimensions.width) + L" × " + num(dimensions.height) + L" px  ·  ";
            note(box(l, top + rowIndex * 40 + 4, sw, 60),
                 summary + (fmt == Format::Jpeg ? L"JPG 仅支持 8 位有损压缩，不支持透明背景。"
                 : fmt == Format::Original ? L"保留原始位深，应用当前方向和裁剪。"
                 : fmt == Format::Mask     ? L"白色为月面，黑色为背景，灰色保留边缘过渡。"
                 : moon                    ? L"按当前画布导出，月面以外区域透明。"
                 : fmt == Format::Linear   ? L"线性 TIFF 包含已启用的明度拉伸与后期调整。"
                                           : L"保留当前旋转、镜像和裁剪。"));
            button(box(l, b, 77, 32), L"处理报告", [this] { exportTo(Format::Report); }, 3);
            if (!doc.csv.empty())
                button(box(l + 80, b, 77, 32), L"联合数据", [this] { exportTo(Format::Csv); }, 3);
            ok = [this, fmt, moon] { exportTo(fmt, scope, moon); };
            break;
        }
        case Page::Observation: {
            vector<wstring> list;
            for (auto &fr : draft.frames)
                list.push_back(fr.image->name().wstring());
            auto &p = draft.frames[obIndex].capture;
            card(dc, box(l, top, sw, 200));
            if (list.size() > 1)
                combo(box(l + 10, top + 10, sw - 20, 30), list, obIndex, [this](int i) {
                    obIndex = i;
                    redraw();
                });
            else
                label(box(l + 12, top + 8, sw - 24, 30), list[0], blue);
            label(box(l + 11, top + 47, 72, 31), L"拍摄时间");
            clockField(box(l + 86, top + 47, sw - 98, 31), p);
            label(box(l + 12, top + 83, sw - 24, 26),
                  p.source.empty() ? L"当地时间格式   2026-11-24 22:55:00" : L"来自 " + wide(p.source),
                  muted, 12);
            places(l + 12, top + 116, sw - 24, p, true);
            if (draft.frames.size() > 1)
                button(
                    box(l, top + 208, 194, 32), L"同步地点到全部照片",
                    [this] {
                        auto p = draft.frames[obIndex].capture;
                        for (auto &fr : draft.frames) {
                            fr.capture.lat = p.lat;
                            fr.capture.lon = p.lon;
                            fr.capture.elevation = p.elevation;
                        }
                        redraw();
                    },
                    3);
            button(
                box(l, b, 127, 32), L"重新读取原片",
                [this] {
                    draft.frames[obIndex].capture = draft.frames[obIndex].image->capture;
                    redraw();
                },
                5, Reset);
            ok = [this] { commitDraft(); };
            break;
        }
        case Page::Setup: {
            auto &cfg = draft.current().edit();
            label(box(l, top, sw - 72, 28), L"校色与预处理", ink, 14, 600);
            button(
                box(r - 66, top, 66, 28), L"复位",
                [this] {
                    auto &config = draft.current().edit();
                    config.align = config.sky = config.protect = config.spatial = config.anchor = true;
                    config.gradient = 0;
                    draft.reference.reset();
                    draft.refEncoding = draft.refCrop = 0;
                    draft.useCGI = false;
                    setupEncoding = draft.algorithm = 0;
                    redraw();
                },
                5, Reset);
            top += 35;
            if (draft.frames.size() > 1) {
                auto names = vector<wstring>(schemesText.begin(), schemesText.begin() + 3);
                if (doc.algorithm >= 3)
                    names.push_back(schemesText[doc.algorithm]);
                combo(row(0, L"联合校色方案"), names, std::min(3, draft.algorithm), [this](int k) {
                    draft.algorithm = k == 3 ? doc.algorithm : k;
                    redraw();
                });
                top += 40;
            }
            combo(row(0, L"内置校色基准"),
                  {L"WAC2  ·  多光谱相对校色（默认）", L"CGI  ·  月面彩色底图相对校色"}, draft.useCGI ? 1 : 0,
                  [this](int i) {
                      draft.useCGI = i == 1;
                      redraw();
                  });
            top += 40;
            vector<wstring> curves{L"自动识别", L"线性 RGB", L"sRGB"};
            label(box(l, top, 90, 31), L"原图输入曲线");
            if (draft.current().image->isComposite())
                label(box(l + 92, top, sw / 2 - 103, 31), L"sRGB  ·  合成底图", muted, 12);
            else
                combo(box(l + 92, top, sw / 2 - 103, 31), curves, setupEncoding, [this](int k) {
                    setupEncoding = k;
                    redraw();
                });
            label(box(l + sw / 2 + 5, top, 73, 31), L"亮度梯度");
            combo(box(l + sw / 2 + 80, top, sw - sw / 2 - 80, 31), {L"自动平衡", L"完整补偿", L"关闭"},
                  cfg.gradient, [this](int k) {
                      draft.current().edit().gradient = k;
                      redraw();
                  });
            top += 41;
            const wchar_t *names[] = {L"通道对齐", L"天光扣除", L"暗月海保护", L"空间校正",
                                      L"内置 LROC 地貌匹配"};
            bool *checks[] = {&cfg.align, &cfg.sky, &cfg.protect, &cfg.spatial, &cfg.anchor};
            card(dc, box(l, top, sw, 154));
            for (int i = 0; i < 5; i++) {
                label(box(l + 12, top + 6 + i * 28, sw - 60, 28), names[i]);
                toggle(r - 44, top + 11 + i * 28, *checks[i], [this, ptr = checks[i]] {
                    *ptr = !*ptr;
                    redraw();
                });
            }
            top += 165;
            label(box(l, top, sw, 28), L"外部参考图", ink, 14, 600);
            top += 30;
            label(box(l, top, sw - 158, 32),
                  draft.reference ? draft.reference->path.filename().wstring()
                                  : L"未选择，使用内置月面数据",
                  muted, 12);
            button(
                box(r - 150, top, 94, 31), L"选择参考图",
                [this] {
                    auto files = picker();
                    if (files.empty())
                        return;
                    draft.reference =
                        loadFrame(files[0], data, [this](int k) {
                            return k == 2 && ask(L"疑似血月，是否继续加载参考图？");
                        }).image;
                    draft.referenceCapture = draft.reference->capture;
                    draft.refEncoding = 0;
                    draft.refCrop = 0;
                    redraw();
                },
                4);
            if (draft.reference)
                button(
                    box(r - 53, top, 53, 31), L"移除",
                    [this] {
                        draft.reference.reset();
                        redraw();
                    },
                    3);
            if (draft.reference) {
                top += 41;
                card(dc, box(l, top, sw, 166));
                label(box(l + 12, top + 10, 64, 31), L"输入曲线");
                combo(box(l + 82, top + 10, 130, 31), curves, draft.refEncoding, [this](int i) {
                    draft.refEncoding = i;
                    redraw();
                });
                label(box(l + 225, top + 10, 68, 31), L"参考区域");
                combo(box(l + 296, top + 10, sw - 308, 31), {L"整张", L"左半幅", L"右半幅"},
                      draft.refCrop, [this](int i) {
                          draft.refCrop = i;
                          redraw();
                      });
                label(box(l + 12, top + 50, 68, 31), L"当地时间");
                clockField(box(l + 82, top + 50, sw - 94, 31), draft.referenceCapture);
                places(l + 12, top + 88, sw - 24, draft.referenceCapture, false);
            }
            ok = [this] {
                auto &frame = draft.current();
                if (draft.reference) {
                    validateTime(draft.referenceCapture);
                    if (draft.refEncoding != (draft.reference == doc.reference ? doc.refEncoding : 0))
                        draft.reference = loadFrame(
                                              draft.reference->path, data, [](int k) { return k == 2; },
                                              draft.refEncoding)
                                              .image;
                }
                if (frame.encoding != setupEncoding) {
                    auto input = loadFrame(
                        frame.image->path, data, [](int k) { return k == 2; }, setupEncoding,
                        frame.post);
                    if (input.count() != frame.count())
                        throw std::runtime_error("landmarks");
                    frame.image = input.image;
                    frame.encoding = setupEncoding;
                }
                if (frame.count() > 1)
                    frame.only = true;
                if (!frame.count() && frame.only)
                    throw std::runtime_error("landmarks");
                commitDraft();
            };
            break;
        }
        case Page::Info: {
            auto &im = *f().image;
            const auto &disc = f().active && f().active <= int(im.models.size())
                                   ? im.models[f().active - 1]
                                   : im.model;
            const auto &m = f().calibrated ? *f().calibrated : disc;
            const auto response = m.responseFor(c(), f().post);
            const auto &pose = disc.registration;
            label(box(l, top, sw, 26), im.name().wstring(), blue);
            vector<wstring> lines = {
                num(im.raw.cols) + L" × " + num(im.raw.rows) + L"   ·   " + num(im.bits) +
                    L" 位   ·   " + wide(im.encoding),
                L"处理模式    " + (f().post ? wstring(L"仅后期") : wide(f().method)) +
                    L"    月盘数  " + num(f().count()),
                wstring(pose.crescentScore > 0 ? L"弧线取样    " : L"匹配点    ") + num(m.matches) +
                    (response.colored()
                         ? (response.validated ? L"    已有彩色    " + num(response.baseline, 4) +
                                                   L" → " + num(response.error, 4)
                                               : wstring(L"    已有彩色，保守校正"))
                     : m.regional()
                         ? (f().post || !c().spatial || !c().anchor
                                ? wstring(L"    区域偏色校正已关闭")
                                : L"    区域校色    " + num(m.regionalBase, 4) + L" → " +
                                      num(response.localGain > 1 ? response.error : m.after, 4))
                     : m.fallback
                         ? wstring(L"    校色置信度低，已采用保守校正")
                         : L"    色度偏差    " + num(m.before, 4) + L" → " + num(m.after, 4)),
                L"月面直径    " + num(m.diameter) + L" px    锐化补偿    " + num(m.sharp, 2) + L"×",
                L"实际平滑    " + num(m.chromaSigma(c(), f().post), 2) +
                    L" px    底部保护    " + num(m.footer) + L" 行",
                L"观测时间    " + wide(f().capture.when),
                L"地点    " + num(f().capture.lat, 6) + L"° N    " + num(f().capture.lon, 6) +
                    L"° E",
                wide(f().capture.source) +
                    (doc.useCGI ? wstring(L"    校色表  CGI")
                     : disc.profile.empty()
                         ? wstring()
                         : L"    校色表  " + wide(disc.profile) + L"  " + num(disc.referenceSide) +
                               L" px  ·  " + num(disc.referenceGain, 3) + L"×"),
                pose.crescentScore > 0 ? L"细月牙配准    纹理相关  " + num(pose.crescentScore, 2) +
                                             L"    已核对弧段  " + num(pose.arcSectors)
                : pose.inliers         ? wstring(pose.timed   ? L"星历"
                                                 : pose.local ? L"局部估计"
                                                              : L"地貌估计") +
                                             L"    月面视点  " + num(pose.view[0], 2) + L"° E   " +
                                             num(pose.view[1], 2) + L"° N    中位残差  " +
                                             num(pose.medianPx, 2) + L" px"
                : im.model.matches     ? L"仿射配准，未采用球面模型"
                                       : L"无月面配准",
                wide(doc.diagnosis)};
            int i = 1;
            for (auto &s : lines) {
                label(box(l, top + 31 * i, sw, 26), s, muted);
                i++;
            }
            button(box(l, b, 100, 32), L"处理报告", [this] { exportTo(Format::Report); }, 3);
            break;
        }
        case Page::Looks: {
            auto saved = looks();
            int n = saved.size();
            lookScroll = std::clamp(lookScroll, 0, std::max(0, n - 6));
            field(box(l, top, sw - 90, 31), customName, [this](wstring value) { customName = value; });
            button(
                box(r - 84, top, 84, 31), L"保存当前",
                [this] {
                    if (customName.empty() || customName.size() > 60 ||
                        customName.find_first_of(L"/\\:*?\"<>|") != wstring::npos)
                        throw std::runtime_error("save");
                    auto dir = storage / L"looks";
                    std::filesystem::create_directories(dir);
                    Path name = dir / (customName + L".json");
                    if (std::filesystem::exists(name) &&
                        !ask(L"覆盖同名配色？", false))
                        return;
                    save(name, preset(c(), f().post), true);
                    redraw();
                },
                4);
            if (!n)
                label(box(l, top + 66, sw, 40), L"还没有保存的配色", muted, 13, 400, DT_CENTER);
            for (int i = lookScroll; i < std::min(n, lookScroll + 6); i++) {
                auto file = saved[i];
                int yy = top + 48 + 40 * (i - lookScroll);
                button(
                    box(l, yy, sw - 48, 34), file.stem().wstring(), [this, file] { loadLook(file); },
                    4);
                tool(box(r - 35, yy, 33, 34), Close, L"删除配色", [this, file] {
                    if (ask(L"删除这份配色？"))
                        std::filesystem::remove(file);
                    redraw();
                });
            }
            break;
        }
        case Page::About: {
            drawLogo(l, top, 63);
            label(box(l + 80, top, sw - 80, 34), L"MoonPalette  " MP_VERSION_W, ink, 20, 600);
            label(box(l + 80, top + 37, sw - 80, 25), L"月面校色与后期处理    ©10deg", muted);
            note(
                box(l, top + 85, sw, 70),
                L"参考数据来自 NASA / GSFC / LROC。增强后的颜色用于观察相对差异，不代表绝对矿物含量。");
            button(
                box(l, b, 114, 31), L"项目主页",
                [this] { homePage(); },
                3, External);
            button(box(l + 122, b, 152, 31), L"导出说明与许可…", [this] {
                auto files = picker(true, L"txt", L"MoonPalette_说明与许可");
                if (!files.empty())
                    save(files[0], read(data / L"notices.txt", 1024 * 1024), true);
            }, 3, External);
            break;
        }
        case Page::Gallery:
        case Page::Edge:
        case Page::Inspection:
            galleryPage(l, top, sw, b, ok);
            break;
        default:
            break;
        }
        if (bandProof) {
            button(box(l + 96, b, 98, 32), L"返回通道", [this] { revisitBands(); }, 3);
            const auto method = bandProof->selected;
            wstring summary = method == BandColor::Relative ? L"通道相对平衡未使用暗部调节"
                              : method == BandColor::Direct ? L"直接合成未使用暗部调节"
                              : !bandProof->cache ? L"未检测到可额外保色的暗部"
                              : afterBandRender ? L"正在等待全分辨率结果…"
                              : drag && bandPending() ? L"实时预览中…"
                              : bandPending() ? L"正在更新全分辨率结果…"
                              : !bandShadows.color ? L"保守处理 · 坑缘保护已停用"
                              : sw < 850 ? L"拖动预览，双击滑杆复位"
                              : L"暗部偏淡时提高保色，出现彩边时提高保护。双击滑杆可复位。";
            label(box(l + 208, b, sw - 450, 32), summary, muted, 12);
            button(box(r - 231, b, 108, 32), L"另存 TIFF…",
                   [this] { withBandMaster([this] { saveBandPalette(); }); }, 3);
            button(box(r - 115, b, 115, 32), L"进入主界面",
                   [this] { withBandMaster([this] { editBandPalette(); }); }, 2);
            return;
        }
        if (page != Page::Info && page != Page::About)
            button(box(r - (page == Page::Confirm ? 174 : 158), b, 63, 32), L"取消", dismiss, 0);
        button(page == Page::Confirm ? box(r - 104, b, 104, 32) : box(r - 90, b, 90, 32), action, ok,
               2);
    }
    void commitDraft() {
        for (auto &frame : draft.frames) {
            validateTime(frame.capture);
            plan(frame);
        }
        auto a = draft;
        calibrateGroup(a);
        closeDialog();
        change([&] { doc = std::move(a); });
    }

    void inspection() {
        samples.clear();
        auto &f = draft.frames[obIndex];
        Frame single = f;
        single.calibrated.reset();
        auto view = plan(f);
        auto current = develop(f, false);
        if (tab == 0) {
            samples.push_back(view.apply(develop(single, false)));
            samples.push_back(view.apply(current));
        } else {
            samples.push_back(view.apply(current));
            auto markers = current.clone();
            const auto &m = f.modelAt(f.active);
            const auto response = m.responseFor(f.edit(), f.post);
            for (auto &s : m.samples) {
                auto residual = (response.active() ? response.correct(s.x)
                                                     : m.transform * (s.x - m.center) + m.target) - s.y;
                if (response.crescent) {
                    const auto &phase = *response.crescent;
                    residual += phase.offset(2.f * s.pt.x / f.image->preview.cols - 1,
                                             2.f * s.pt.y / f.image->preview.rows - 1, s.logLight);
                    if (!phase.residual.empty()) {
                        auto dim = f.image->preview.size();
                        int x = int((s.pt.x + .5f) * phase.residual.cols / dim.width);
                        int y = int((s.pt.y + .5f) * phase.residual.rows / dim.height);
                        auto color = phase.displayColor(residual + s.y);
                        residual = phase.applyResidual(color, phase.residual.at<V3>(y, x)) -
                                   (s.y - m.response.target + phase.neutral);
                    }
                }
                if (!response.colored() && m.regional() && f.edit().spatial && f.edit().anchor)
                    residual += fieldAt(response.field.empty() ? m.field : response.field, s.pt,
                                        f.image->preview.size());
                auto c = cv::norm(residual) < .018 ? cv::Scalar(176, 218, 105, 255)
                                                   : cv::Scalar(126, 130, 255, 255);
                cv::drawMarker(markers, s.pt, c, cv::MARKER_CROSS, 13, 2, cv::LINE_AA);
            }
            samples.push_back(view.apply(markers));
        }
        redraw();
    }
    void bandPreview(RECT r) {
        const int span = width(r);
        tabs(box(r.right - 164, r.top - 38, 164, 31), {L"全图", L"2×", L"4×"}, bandZoom,
             [this](int i) { bandZoom = i; redraw(); });
        if (!bandZoom || combination.empty()) {
            contain(dc, r, combination);
            return;
        }
        if (span > 350)
            label(box(r.left + 74, r.top - 37, span - 242, 29), L"拖动查看", muted, 12);
        const int cols = combination.cols, rows = combination.rows;
        int cw = std::max(1, cols >> bandZoom), ch = std::max(1, rows >> bandZoom);
        int x = std::clamp(cvRound(bandCenter.x * cols - .5f * cw), 0, cols - cw);
        int y = std::clamp(cvRound(bandCenter.y * rows - .5f * ch), 0, rows - ch);
        contain(dc, r, combination(cv::Rect(x, y, cw, ch)));
        float scale = std::min(float(span) / cw, float(height(r)) / ch);
        hit(r, [=] {
            int ox = mx, oy = my;
            drag = [=](int px, int py) {
                float left = std::clamp(x + (ox - px) / scale, 0.f, float(cols - cw));
                float top = std::clamp(y + (oy - py) / scale, 0.f, float(rows - ch));
                bandCenter = {(left + .5f * cw) / cols, (top + .5f * ch) / rows};
                redraw();
            };
        }, L"拖动查看局部，双击返回全图", [this] { bandZoom = 0; redraw(); });
    }
    void galleryPage(int l, int top, int sw, int b, Action &ok) {
        if (page == Page::Inspection) {
            auto &fr = draft.frames[obIndex];
            auto &m = fr.calibrated ? *fr.calibrated : fr.image->model;
            vector<wstring> list;
            for (auto &frame : draft.frames)
                list.push_back(frame.image->name().wstring());
            if (!doc.csv.empty()) {
                combo(box(l, top, sw / 3, 31), list, obIndex, [this](int i) {
                    obIndex = i;
                    inspection();
                });
                combo(box(l + sw / 3 + 10, top, sw - sw / 3 - 10, 31), schemesText, draft.algorithm,
                      [this](int i) {
                          draft.algorithm = i;
                          calibrateGroup(draft);
                          inspection();
                      });
                top += 41;
                tabs(box(l, top, 234, 32), {L"单图 / 联合", L"效果 / 采样区"}, tab, [this](int i) {
                    tab = i;
                    inspection();
                });
            } else
                label(box(l, top, 224, 31), L"效果 / 采样区", ink, 14, 600);
            label(box(l + 248, top, sw - 248, 32),
                  draft.diagnosis.empty() ? fr.image->name().wstring() : wide(draft.diagnosis),
                  blue);
            for (int i = 0; i < 2; i++) {
                auto area = box(l + (sw + 10) * i / 2, top + 42, (sw - 10) / 2, b - top - 100);
                rect(dc, area, black, 6);
                if (samples.size() == 2)
                    contain(dc, area, samples[i]);
            }
            label(box(l, b - 48, sw, 28),
                  L"地貌配对  " + num(fr.image->model.samples.size()) + L"    色度偏差  " +
                      num(m.before, 5) + L" → " + num(m.after, 5) +
                      (tab             ? L"    绿色标记为单图残差小于 0.018 的位置"
                       : fr.calibrated ? L"    右侧为联合结果"
                                       : L"    保留单图结果"),
                  muted);
            if (!draft.csv.empty())
                button(
                    box(l, b, 160, 32), L"导出共同采样 CSV",
                    [this] {
                        auto files = picker(true, L"csv", L"MoonPalette_联合采样");
                        if (!files.empty())
                            save(files.front(), archive(draft, Format::Csv, 8, Scope::Merged), true);
                    },
                    3);
            ok = [this] { commitDraft(); };
            return;
        }
        if (page == Page::Edge) {
            edgePage(l, top, sw, b, ok);
            return;
        }
        auto &a = draft.current().edit();
        vector<wstring> names;
        int selected = -1;
        {
            int mix = -1;
            for (int j = 0; j < 6; j++)
                if (a.grade.mixer == mixerPresets[j])
                    mix = j;
            const wchar_t *labels[] = {L"全局配色", L"全局反相", L"通道交换", L"混色预设"};
            wstring values[] = {paletteNames[a.palette], negativeNames[a.invert], wide(orders[a.order]),
                                mix < 0 ? L"自定义" : mixes[mix]};
            bool lit[] = {a.palette != 0, a.invert != 0, a.order != 0, mix != 0};
            int target[] = {0, 2, 1, 3};
            for (int i = 0; i < 4; i++) {
                int k = target[i];
                auto r = box(l + (sw + 8) * i / 4, top, (sw + 8) / 4 - 8, 44);
                bool on = tab == k || (tab == 4 && !i), hot = inside(r, mx, my);
                auto fill = lit[i] ? RGB(35, 66, 99) : on ? RGB(30, 39, 51) : RGB(17, 20, 25);
                card(dc, r, hot && !on ? hoverFill : fill,
                     on       ? blue
                     : lit[i] ? RGB(81, 126, 172)
                              : line);
                label(box(r.left + 9, r.top, 73, 44), labels[i], ink, 14, 600);
                label(box(r.left + 75, r.top, width(r) - 84, 44), values[i], RGB(192, 202, 218), 13,
                      400, DT_RIGHT);
                hit(r, [this, k] { gallery(k); });
            }
            int span = sw * 44 / 100;
            int footer = b;
            if (bandProof && bandProof->cache) {
                b -= 60;
                shadowControls(l, b, sw);
            }
            label(box(l, top + 45, span, 34), L"组合预览", ink, 14, 600);
            auto r = box(l, top + 84, span, b - top - 98);
            rect(dc, r, black);
            if (bandProof)
                bandPreview(r);
            else
                contain(dc, r, combination);
            button(
                box(l, footer, 88, 32), bandProof ? L"还原配色" : L"还原",
                [this] {
                    if (bandProof)
                        draft.current().edit() = bandProof->frame.edit();
                    else
                        draft = doc;
                    lookChoice = -1;
                    gallery(0);
                },
                3, Reset);
            if (!bandProof && doc.frames.size() > 1)
                button(
                    box(l + 95, b, 120, 32), L"应用到整组",
                    [this] {
                        auto cfg = draft.current().edit();
                        closeDialog();
                        change([&] {
                            for (auto &fr : doc.frames)
                                transfer(fr.edit(), cfg);
                        });
                    },
                    4);
            sw -= span + 12;
            l += span + 12;
            if (tab == 0 || tab == 4)
                tabs(box(l, top + 46, 205, 31), {L"基础配色", L"我的配色"}, tab == 4, [this](int i) {
                    lookScroll = 0;
                    gallery(i ? 4 : 0);
                });
            if (tab == 4) {
                if (samples.empty())
                    label(box(l, top + 101, sw, 30),
                          L"还没有保存的配色，可在配色方案标题旁点「存为配色」。", muted, 12);
                if (galleryLooks.size() > 8) {
                    button(
                        box(l + sw - 125, top + 44, 59, 32), L"上一页",
                        [this] {
                            lookScroll = std::max(0, lookScroll - 8);
                            gallery(4);
                        },
                        4);
                    button(
                        box(l + sw - 61, top + 44, 59, 32), L"下一页",
                        [this] {
                            if (lookScroll + 8 < int(galleryLooks.size()))
                                lookScroll += 8;
                            gallery(4);
                        },
                        4);
                }
                for (int i = 0; i < int(samples.size()); i++)
                    names.push_back(galleryLooks[lookScroll + i].stem().wstring());
                selected = lookChoice - lookScroll;
            }
            top += 38;
            if (tab == 0) {
                for (int id : paletteOrder) {
                    if (id == a.palette)
                        selected = int(names.size());
                    names.push_back(paletteNames[id]);
                }
            }
            if (tab == 1) {
                for (auto s : orders)
                    names.push_back(wide(s));
                selected = a.order;
            }
            if (tab == 2) {
                names = negativeNames;
                selected = a.invert;
            }
            if (tab == 3) {
                names = mixes;
                for (int j = 0; j < 6; j++)
                    if (a.grade.mixer == mixerPresets[j])
                        selected = j;
            }
        }
        int rows = tab == 0 ? 3 : 2;
        int cols = tab == 4 ? 4 : std::max(1, (int(names.size()) + rows - 1) / rows),
            ww = sw / cols, hh = std::min((b - top - 57) / rows, ww + 35);
        for (int i = 0; i < int(samples.size()); i++) {
            int x = l + i % cols * ww, y = top + 46 + i / cols * hh;
            auto r = box(x, y, ww - 6, hh - 6);
            card(dc, r, selected == i ? accent : sheet, selected == i ? blue : line);
            if (bandProof && hh < 88 && ww >= 108) {
                int side = std::min(hh - 14, ww - 73);
                contain(dc, box(x + 5, y + (hh - 6 - side) / 2, side, side), samples[i]);
                label(box(x + side + 7, y, ww - side - 16, hh - 6), names[i],
                      selected == i ? blue : ink, 12, 500, DT_CENTER);
            } else {
                contain(dc, box(x + 4, y + 5, ww - 14, hh - 46), samples[i]);
                label(box(x, y + hh - 38, ww - 6, 31), names[i], selected == i ? blue : ink, 13, 500,
                      DT_CENTER);
            }
            hit(r, [this, i] {
                auto &cfg = draft.current().edit();
                if (!tab)
                    cfg.choosePalette(paletteOrder[i]);
                else if (tab == 1)
                    cfg.order = i;
                else if (tab == 2)
                    cfg.invert = i;
                else if (tab == 4) {
                    lookChoice = lookScroll + i;
                    transfer(cfg, loadPreset(cfg, read(galleryLooks[lookChoice], 65536)));
                } else {
                    cfg.grade.mixer = mixerPresets[i];
                    cfg.enabled = true;
                }
                gallery(tab);
                redraw();
            });
        }
        ok = [this] {
            auto cfg = draft.current().edit();
            closeDialog();
            change([&] { c() = cfg; });
        };
    }
    void paint() {
        if (capturing && !shot.empty() && !busy && bandProof) {
            // Exercise the same gallery hit targets as the user, including
            // switching back to classic and restoring the initial selection.
            auto select = [&](int x, int y) {
                paintWorkspace();
                down(x, y);
                up();
            };
            const auto original = c().palette;
            auto first = combination.clone();
            int l = (w - 1080) / 2 + 18, y = (h - (bandProof->cache ? 720 : 660)) / 2;
            if (scenario == L"bands-live") {
                auto cache = bandProof->cache;
                auto undoSize = past.size();
                int row = y + 634;
                select(l + 430, y + 113);
                paintWorkspace();
                down(l + 96, row);
                paintWorkspace();
                if (!cache || !drag || bandShadows.color || bandRender.valid() ||
                    !cv::norm(first, combination, cv::NORM_INF))
                    throw std::runtime_error("shadow drag");
                up();
                select(l + 564, row);
                if (bandShadows.edge != 100)
                    throw std::runtime_error("disabled edge guard");
                select(l + 985, row);
                bool ready = false;
                withBandMaster([&] { ready = true; });
                while (bandRender.valid()) {
                    bandRender.wait();
                    checkBandRender();
                }
                timer(2);
                auto actual = cv::imdecode(output(draft.current(), Format::Tiff, 16), -1);
                cv::Mat expected;
                cv::cvtColor(f().image->raw, expected, cv::COLOR_RGB2BGR);
                if (!ready || bandZoom != 2 || bandProof->cache != cache || past.size() != undoSize ||
                    !(bandProof->shadows == BandShadows{}) || cv::norm(expected, actual, cv::NORM_INF))
                    throw std::runtime_error("cached shadow result");
                paintWorkspace();
                return;
            }
            auto tile = [&](int i) { select(l + 471 + 191 * i + 90, y + 240); };
            tile(1);
            if (samples.size() != 9 || draft.current().edit().palette != 0 ||
                !cv::norm(first, combination, cv::NORM_INF))
                throw std::runtime_error("palette preview");
            tile(0);
            if (cv::norm(first, combination, cv::NORM_INF))
                throw std::runtime_error("palette stacking");
            tile(2);
            select(l + 44, y + 625);
            if (c().palette != original || draft.current().edit().palette != classicPalette ||
                cv::norm(first, combination, cv::NORM_INF))
                throw std::runtime_error("palette restore");
            if (scenario == L"bands-editor" || scenario == L"bands-home") {
                auto prior = f().image;
                if (scenario == L"bands-home")
                    doc = Album{};
                tile(1);
                auto expected = combination.clone();
                auto pixels = draft.current().image->raw.data;
                select(l + 990, y + 625);
                if (!loaded() || page != Page::None || bandProof || f().image->raw.data != pixels ||
                    !f().image->isComposite() || !f().image->path.empty() || c().palette ||
                    cv::norm(after, expected, cv::NORM_INF))
                    throw std::runtime_error("memory workspace");
                change([&] { c().choosePalette(classicPalette); });
                if (cv::norm(after, first, cv::NORM_INF))
                    throw std::runtime_error("workspace palette");
                auto saved = report(doc);
                history(true);
                if (cv::norm(after, expected, cv::NORM_INF))
                    throw std::runtime_error("workspace undo");
                if (scenario == L"bands-editor") {
                    history(true);
                    if (f().image != prior)
                        throw std::runtime_error("previous workspace");
                    history(false);
                }
                auto recovered = restore(doc, saved);
                if (cv::norm(develop(recovered.current(), false), first, cv::NORM_INF) ||
                    recovered.current().image->fingerprint.empty() ||
                    (f().count() && output(f(), Format::Original, 16).empty()))
                    throw std::runtime_error("composite restore");
                history(false);
                message.clear();
            }
        }
        // Drive the actual hit targets for the offline preview regression.
        if (capturing && !shot.empty() && !busy && loaded() && scenario == L"crop") {
            change([&] {
                f().rotation = 31;
                frameAfterRotation();
            });
            auto src = f().image->raw.size();
            auto automatic = plan(f()).region(src);
            paintWorkspace();
            down(left / 2 + 74, centerY() + 18);
            up();
            if (page != Page::Crop || cropBox != automatic || cropBox.size() == cropCanvas)
                throw std::runtime_error("automatic crop");
            paintWorkspace();
            auto sel = cropScreenRect(cropImageRect());
            down(sel.right, sel.bottom);
            if (!drag)
                throw std::runtime_error("crop handle");
            drag(sel.right - 28, sel.bottom - 19);
            up();
            auto manual = cropBox;
            key(VK_RETURN, false, false);
            if (manual.width >= automatic.width || manual.height >= automatic.height ||
                plan(f()).region(src) != manual || before.size() != after.size())
                throw std::runtime_error("manual crop");
            history(true);
            if (plan(f()).region(src) != automatic)
                throw std::runtime_error("undo crop");
            history(false);
            key('C', false, false);
            if (page != Page::Crop || cropBox != manual)
                throw std::runtime_error("restore crop");
        }
        if (capturing && !shot.empty() && !busy && loaded() && scenario.rfind(L"toggle-", 0) == 0) {
            auto click = [&](int offset) {
                paintWorkspace();
                down(left - offset, viewBottom - 27);
                up();
            };
            magnify(1.4f, 160, 250);
            float scale = zoom, x = panX, y = panY;
            click(61);
            if (viewMode != 1 || zoom != scale || panX != x || panY != y)
                throw std::runtime_error("original preview");
            if (scenario == L"toggle-compare") {
                for (int expected : {2, 3, 4, 1}) {
                    click(29);
                    if (viewMode != expected)
                        throw std::runtime_error("comparison");
                }
            } else if (scenario != L"toggle-original") {
                click(61);
                if (viewMode || zoom != scale || panX != x || panY != y)
                    throw std::runtime_error("processed preview");
                if (scenario == L"toggle-space")
                    key(VK_SPACE, false, false);
            }
            fit();
        }
        paintWorkspace();
    }
    void paintWorkspace() {
        // Coalesce pointer events into a single preview for each paint.
        updateBandPreview(false);
        hits.clear();
        curveBounds = {};
        if (page == Page::Crop) {
            cropPage();
            return;
        }
        int target = std::clamp(sideWidth                               ? sideWidth
                                : layout == 2 || (!layout && w >= 1400) ? 668
                                                                        : 324,
                                315, std::max(315, w - 393));
        columns = target >= 590 ? 2 : 1;
        left = loaded() && side && !focus ? w - target - 3 : w;
        viewBottom = loaded() && tray && !focus ? h - 126 : h;
        rect(dc, box(0, 0, w, h), black);
        if (loaded()) {
            viewer();
            filmstrip();
            inspector();
        } else {
            rect(dc, box(0, 0, w, h), body);
            int x = w / 2, y = h / 2 - 119;
            drawLogo(x - 40, y, 80);
            label(box(x - 230, y + 96, 460, 40), L"MoonPalette 彩月调色盘", ink, 25, 600, DT_CENTER);
            label(box(x - 250, y + 139, 500, 30), L"拖入一张或多张月面照片   ·   TIFF / PNG / JPEG",
                  muted, 14, 400, DT_CENTER);
            button(box(x - 134, y + 196, 128, 38), L"导入照片", [this] { choose(); }, 2, Open);
            button(
                box(x + 6, y + 196, 128, 38), L"试用示例文件", [this] { import({data / L"demo.png"}); },
                4);
            button(box(x - 134, y + 246, 268, 34), L"多通道合成  ·  RGB / LRGB…",
                   [this] { dialog(Page::Bands); }, 4);
        }
        topbar();
        dialogBox();
        if (!message.empty() && page != Page::Confirm) {
            int ww = std::min(left - 24, 56 + int(message.size()) * 15), x = left / 2 - ww / 2,
                y = viewBottom - 92;
            if (page != Page::None) {
                x = (w - ww) / 2;
                y = h - 45;
            }
            card(dc, box(x, y, ww, 36), band, rail, 12);
            label(box(x + 12, y, ww - 24, 36), message, ink, 13, 400, DT_CENTER);
        }
        if (!menuItems.empty()) {
            card(dc, menuRect, band, rail);
            for (int j = 0; j < int(menuItems.size()); j++) {
                auto r = box(menuRect.left + 4, menuRect.top + 4 + menuStep * j, width(menuRect) - 8,
                             menuStep);
                if (inside(r, mx, my) || j == menuChoice)
                    rect(dc, r, inside(r, mx, my) ? RGB(44, 67, 96) : accent, 4);
                label(box(r.left + 10, r.top, width(r) - 17, menuStep), menuItems[j],
                      menuChoice == j ? blue : ink);
            }
        } else if (!drag && !busy && !editBox && hover) {
            for (auto i = hits.rbegin(); i != hits.rend(); ++i)
                if (inside(i->area, mx, my)) {
                    if (!i->tip.empty()) {
                        int ww = std::min(w - 8, int(i->tip.size()) * 13 + 20);
                        auto r =
                            box(std::min(w - ww - 4, mx + 6), my + 49 < h ? my + 20 : my - 33, ww, 28);
                        card(dc, r, band, rail);
                        label(r, i->tip, ink, 12, 400, DT_CENTER);
                    }
                    break;
                }
        }
    }
    bool hover = false;

#ifdef _WIN32
    void draw(HDC screen) {
        BITMAPINFO b{};
        b.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
        b.bmiHeader.biWidth = pixelW;
        b.bmiHeader.biHeight = -pixelH;
        b.bmiHeader.biPlanes = 1;
        b.bmiHeader.biBitCount = 32;
        void *pixels = nullptr;
        HDC buffer = CreateCompatibleDC(screen);
        auto bmp = CreateDIBSection(screen, &b, DIB_RGB_COLORS, &pixels, nullptr, 0);
        if (!bmp) {
            DeleteDC(buffer);
            return;
        }
        auto old = SelectObject(buffer, bmp);
        dc = buffer;
        paint();
        dc = nullptr;
        if (shot.empty())
            BitBlt(screen, 0, 0, pixelW, pixelH, buffer, 0, 0, SRCCOPY);
        if (capturing && !shot.empty() && ((!busy && loaded()) || page == Page::Confirm)) {
            GdiFlush();
            cv::Mat rgb;
            cv::cvtColor(cv::Mat(pixelH, pixelW, CV_8UC4, pixels), rgb, cv::COLOR_BGRA2BGR);
            Bytes png;
            try {
                cv::imencode(".png", rgb, png);
                save(shot, png, false);
                quitCode = 0;
            } catch (...) {
                quitCode = 2;
            }
            PostMessageW(win, WM_CLOSE, 0, 0);
            capturing = false;
        }
        SelectObject(buffer, old);
        DeleteObject(bmp);
        DeleteDC(buffer);
    }

#endif
    bool capturing = true;
    int quitCode = 0;
    void down(int x, int y, bool twice = false) {
        if (closing || afterBandRender || (busy && page != Page::Confirm))
            return;
        if (twice && !busy && page == Page::None && loaded()) {
            if (std::abs(x - left) < 5) {
                sideWidth = 324;
                redraw();
                return;
            }
            if (curve && inside(curveBounds, x, y)) {
                deletePoint();
                return;
            }
        }
        mx = x;
        my = y;
        hover = false;
        finishEdit(true);
        if (!menuItems.empty()) {
            int i = (y - menuRect.top - 4) / menuStep;
            bool accept = inside(menuRect, x, y) && y >= menuRect.top + 4 && i < int(menuItems.size());
            auto cb = std::move(menuAction);
            menuItems.clear();
            redraw();
            if (accept)
                cb(i);
            return;
        }
        for (auto it = hits.rbegin(); it != hits.rend(); ++it)
            if (inside(it->area, x, y)) {
                // The first WM_LBUTTONDOWN has already created the undo point.
                Action cb = twice && it->reset ? it->reset : it->action;
                cb();
#ifdef _WIN32
                if (drag || release)
                    SetCapture(win);
#endif
                redraw();
                return;
            }
        if (page != Page::None || !loaded() || x >= left || y < 43 || y >= viewBottom)
            return;
        int which = viewMode == 3 ? x >= left / 2 : viewMode == 4 ? y >= midY() : 0;
        RECT r = extent(which);
        moved = false;
        float ox = panX, oy = panY;
        drag = [=](int a, int b) {
            if (std::abs(a - x) + std::abs(b - y) > 3)
                moved = true;
            if (moved) {
                panX = ox + a - x;
                panY = oy + b - y;
                redraw();
            }
        };
        release = [=] {
            if (!moved && f().active && inside(r, x, y)) {
                auto p = plan(f()).map({(x - r.left + .5f) * after.cols / width(r) - .5f,
                                        (y - r.top + .5f) * after.rows / height(r) - .5f},
                                       f().labels.size(), true);
                int ix = cvRound(p.x), iy = cvRound(p.y);
                if ((unsigned)ix < (unsigned)f().labels.cols &&
                    (unsigned)iy < (unsigned)f().labels.rows) {
                    int id = f().labels.at<uchar>(iy, ix);
                    if (id)
                        chooseDisc(id);
                }
            }
        };
#ifdef _WIN32
        SetCapture(win);
#endif
    }
    void wheelInput(int x, int y, int d) {
        if (busy || drag || !menuItems.empty())
            return;
        finishEdit(true);
        if (page != Page::None && dialogMax > 0) {
            dialogScroll = std::clamp(dialogScroll - d * 48, 0, dialogMax);
            redraw();
            return;
        }
        if (page == Page::Looks) {
            lookScroll -= d;
            redraw();
            return;
        }
        if (page != Page::None || !loaded())
            return;
        if (x >= left) {
            int j = x >= (left + 3 + (w - left - 3) / 2) && columns == 2;
            scroll[j] = std::clamp(scroll[j] - d * 73, 0, maxScroll[j]);
            redraw();
        } else if (y >= viewBottom) {
            film -= d;
            redraw();
        } else if (hist && !focus && inside(histBounds, x, y)) {
            float t = unit(float(x - histBounds.left - 11) / (width(histBounds) - 22));
            float anchor = histLow + t * 255 / histScale;
            histScale = std::clamp(histScale * std::pow(1.5f, float(d)), 1.f, 32.f);
            histLow = std::clamp(anchor - t * 255 / histScale, 0.f, 255 - 255 / histScale);
            redraw();
        } else
            magnify(std::pow(1.17f, float(d)), x, y);
    }
    RECT histBounds{};
    float histScale = 1, histLow = 0;
    void key(int k, bool command, bool shift) {
        if (drag || (busy && page != Page::Confirm))
            return;
        if (!menuItems.empty()) {
            if (k == VK_ESCAPE) {
                menuItems.clear();
                redraw();
            } else if (k == VK_DOWN || k == VK_UP) {
                menuChoice = (menuChoice + int(menuItems.size()) + (k == VK_DOWN ? 1 : -1)) %
                             int(menuItems.size());
                redraw();
            } else if (k == VK_RETURN && menuChoice >= 0) {
                menuItems.clear();
                auto action = std::move(menuAction);
                action(menuChoice);
                redraw();
            }
            return;
        }
        if (page != Page::None) {
            if (page == Page::Crop) {
                int step = shift ? 10 : 1;
                if (k == VK_RETURN)
                    finishCrop();
                else if (k == VK_LEFT || k == VK_RIGHT)
                    moveCrop(cropBox.x + (k == VK_LEFT ? -step : step), cropBox.y);
                else if (k == VK_UP || k == VK_DOWN)
                    moveCrop(cropBox.x, cropBox.y + (k == VK_UP ? -step : step));
            }
            if (k == VK_ESCAPE) {
                if (page == Page::Confirm)
                    respond(-1);
                else
                    closeDialog();
            }
            return;
        }
        if (busy)
            return;
        if (command) {
            if (k == 'O')
                choose(shift);
            if (!loaded())
                return;
            if (k == 'I')
                dialog(Page::Info);
            if (k == 'S')
                dialog(Page::Export);
            if (k == 'Z')
                history(!shift);
            if (k == 'Y')
                history(false);
            if (k == '0')
                fit();
            if (k == '1')
                magnify(float(after.cols) / width(extent()));
            return;
        }
        if (!loaded())
            return;
        if (k == 'C') {
            beginCrop();
            return;
        }
        if (bin >= 0 && (k == VK_LEFT || k == VK_RIGHT || k == VK_ESCAPE)) {
            bin = k == VK_ESCAPE ? -1 : std::clamp(bin + (k == VK_RIGHT ? 1 : -1), 0, 255);
            redraw();
            return;
        }
        if (k == VK_ESCAPE) {
            focus = false;
            orientTray = false;
        }
        if (k == VK_TAB)
            side = !side;
        if (k == VK_SPACE)
            space = true;
        if (curve > 0 && point >= 0 && point < int(c().grade.curves[curve - 1].size()) &&
            k >= VK_LEFT && k <= VK_DOWN) {
            auto &line = c().grade.curves[curve - 1];
            int step = shift ? 10 : 1;
            remember();
            if (k == VK_UP || k == VK_DOWN)
                line[point][1] = std::clamp(line[point][1] + (k == VK_UP ? step : -step), 0.f, 255.f);
            else if (point > 0 && point + 1 < int(line.size()))
                line[point][0] = std::clamp(line[point][0] + (k == VK_RIGHT ? step : -step),
                                            line[point - 1][0] + 1, line[point + 1][0] - 1);
            update();
            return;
        }
        if (k == VK_LEFT || k == VK_RIGHT)
            swapPhoto(doc.index + (k == VK_RIGHT ? 1 : -1));
        if (k == VK_DELETE)
            deletePoint();
        if (k == 'F' || k == VK_F11)
            focus = !focus;
        if (k == VK_OEM_PLUS || k == VK_ADD)
            magnify(1.2f);
        if (k == VK_OEM_MINUS || k == VK_SUBTRACT)
            magnify(1 / 1.2f);
        redraw();
    }
    void initialize(const Path &home, const Path &capture, const wstring &mode) {
        data = home;
        shot = capture;
        scenario = mode;
        symbols = cv::imdecode(read(home / L"symbols.png", 500000), cv::IMREAD_UNCHANGED);
        // Both drawing backends expect premultiplied alpha at the rounded corners.
        cv::cvtColor(cv::imdecode(read(home / L"logo.png", 4000000), cv::IMREAD_UNCHANGED), logo,
                     cv::COLOR_RGBA2mRGBA);
        if (symbols.type() != CV_8UC4 || symbols.cols != 32)
            throw std::runtime_error("icons");
    }
    void showQuestion(const Query &query) {
        if (closing)
            return;
        question = query.code;
        opening = query.path;
        if (!shot.empty() && scenario == L"discs" && question > 10) {
            respond(1);
            return;
        }
        page = Page::Confirm;
        try {
            auto img = cv::imdecode(read(opening, 256u << 20), cv::IMREAD_COLOR);
            if (!img.empty()) {
                cv::Mat preview;
                cv::cvtColor(thumbnail(img, 400), preview, cv::COLOR_BGR2BGRA);
                samples.push_back(preview);
            }
        } catch (const std::exception &) {
        }
        if (!shot.empty()) {
#ifdef _WIN32
            PostMessageW(win, WM_APP + 4, 0, 0);
#else
            captureImage();
#endif
        }
        redraw();
    }
    void rightClick(int x, int y) {
        if (page == Page::None && loaded() && !busy && x < left)
            menu(box(x, y, 1, 1),
                 {L"处理结果", L"原图", L"滑动对比", L"左右并排", L"上下并排"}, viewMode,
                 [this](int i) { selectView(i); });
    }
    void up() {
        drag = {};
        auto done = std::move(release);
        release = {};
#ifdef _WIN32
        if (GetCapture() == win)
            ReleaseCapture();
#endif
        if (done)
            done();
        if (bandPending())
            startBandRender();
        if (dirty)
            refresh();
    }
    void cancelWorker() {
        {
            std::lock_guard<std::mutex> lock(mutex);
            closing = true;
        }
        wake.notify_all();
    }
#ifdef _WIN32
    LRESULT event(UINT msg, WPARAM wp, LPARAM lp) {
        switch (msg) {
        case WM_DPICHANGED: {
            if (!shot.empty())
                return 0;
            finishEdit(false);
            screenDpi = std::clamp<int>(HIWORD(wp), 96, 480);
            auto rect = reinterpret_cast<RECT *>(lp);
            SetWindowPos(win, nullptr, rect->left, rect->top, width(*rect), height(*rect),
                         SWP_NOZORDER | SWP_NOACTIVATE);
            redraw();
            return 0;
        }
        case WM_GETMINMAXINFO: {
            auto &minimum = reinterpret_cast<MINMAXINFO *>(lp)->ptMinTrackSize;
            minimum = {physical(736), physical(519)};
            return 0;
        }
        case WM_SIZE:
            if (wp != SIZE_MINIMIZED) {
                pixelW = LOWORD(lp);
                pixelH = HIWORD(lp);
                w = logical(pixelW);
                h = logical(pixelH);
                menuItems.clear();
                redraw();
            }
            return 0;
        case WM_CTLCOLOREDIT: {
            auto target = HDC(wp);
            SetTextColor(target, entryText);
            SetBkColor(target, sheet);
            SetDCBrushColor(target, sheet);
            return LRESULT(GetStockObject(DC_BRUSH));
        }
        case WM_ERASEBKGND:
            return 1;
        case WM_PAINT: {
            PAINTSTRUCT p;
            auto screen = BeginPaint(win, &p);
            try {
                if (w > 0 && h > 0)
                    draw(screen);
            } catch (...) {
                EndPaint(win, &p);
                throw;
            }
            EndPaint(win, &p);
            return 0;
        }
        case WM_DROPFILES: {
            auto item = HDROP(wp);
            vector<Path> files;
            for (UINT i = 0, n = DragQueryFileW(item, 0xffffffff, nullptr, 0); i < n; i++) {
                wchar_t file[32768]{};
                if (DragQueryFileW(item, i, file, 32768))
                    files.emplace_back(file);
            }
            DragFinish(item);
            if (!busy && (page == Page::None || page == Page::Bands)) {
                finishEdit(true);
                menuItems.clear();
                import(files, GetKeyState(VK_CONTROL) & 0x8000);
            }
            return 0;
        }
        case WM_KEYDOWN:
            key(int(wp), GetKeyState(VK_CONTROL) & 0x8000, GetKeyState(VK_SHIFT) & 0x8000);
            return 0;
        case WM_KEYUP:
        case WM_KILLFOCUS:
            if (wp == VK_SPACE || msg == WM_KILLFOCUS) {
                space = false;
                redraw();
            }
            return 0;
        case WM_RBUTTONDOWN:
            rightClick(logical(GET_X_LPARAM(lp)), logical(GET_Y_LPARAM(lp)));
            return 0;
        case WM_LBUTTONDBLCLK:
            down(logical(GET_X_LPARAM(lp)), logical(GET_Y_LPARAM(lp)), true);
            return 0;
        case WM_LBUTTONDOWN:
            down(logical(GET_X_LPARAM(lp)), logical(GET_Y_LPARAM(lp)));
            return 0;
        case WM_LBUTTONUP:
        case WM_CAPTURECHANGED: {
            up();
            return 0;
        }
        case WM_MOUSEWHEEL: {
            POINT p{GET_X_LPARAM(lp), GET_Y_LPARAM(lp)};
            ScreenToClient(win, &p);
            int d = GET_WHEEL_DELTA_WPARAM(wp);
            wheelInput(logical(p.x), logical(p.y), d > 0 ? 1 : -1);
            return 0;
        }
        case WM_MOUSEMOVE: {
            int x = logical(GET_X_LPARAM(lp)), y = logical(GET_Y_LPARAM(lp));
            if (x == mx && y == my)
                return 0;
            mx = x;
            my = y;
            hover = false;
            if (drag)
                drag(x, y);
            else {
                TRACKMOUSEEVENT request{sizeof(TRACKMOUSEEVENT), TME_HOVER | TME_LEAVE, win, 540};
                TrackMouseEvent(&request);
            }
            redraw();
            return 0;
        }
        case WM_MOUSELEAVE:
            mx = my = -1;
            hover = false;
            redraw();
            return 0;
        case WM_MOUSEHOVER:
            hover = true;
            redraw();
            return 0;
        case WM_TIMER:
            timer(int(wp));
            tick(int(wp));
            return 0;
        case askChoice:
            showQuestion(*reinterpret_cast<Query *>(lp));
            return 0;
        case complete:
            receive(reinterpret_cast<Result *>(lp));
            if (!closing && !shot.empty() && loaded())
                PostMessageW(win, WM_APP + 4, 0, 0);
            return 0;
        case WM_APP + 4: {
            if (!closing && capturing && !shot.empty()) {
                auto screen = GetDC(nullptr);
                draw(screen);
                ReleaseDC(nullptr, screen);
            }
            return 0;
        }
        case WM_CLOSE: {
            preferences(true);
            if (busy) {
                cancelWorker();
                ShowWindow(win, SW_HIDE);
            } else
                DestroyWindow(win);
            return 0;
        }
        case WM_DESTROY:
            PostQuitMessage(quitCode);
            return 0;
        }
        return DefWindowProcW(win, msg, wp, lp);
    }
};
LRESULT CALLBACK handler(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == WM_NCCREATE) {
        auto view = static_cast<View *>(reinterpret_cast<CREATESTRUCTW *>(lp)->lpCreateParams);
        view->win = hwnd;
        SetWindowLongPtrW(hwnd, GWLP_USERDATA, LONG_PTR(view));
    }
    auto view = reinterpret_cast<View *>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));
    if (!view)
        return DefWindowProcW(hwnd, msg, wp, lp);
    try {
        return view->event(msg, wp, lp);
    } catch (const std::exception &e) {
        if (msg == WM_PAINT || msg == WM_APP + 4 || (!view->shot.empty() && msg == complete)) {
            view->quitCode = 4;
            PostMessageW(hwnd, WM_CLOSE, 0, 0);
        } else
            view->say(errorText(e));
        return 0;
    }
}
int window(Path home, Path file, Path capture, wstring scenario) {
    HINSTANCE instance = GetModuleHandleW(nullptr);
    Drawing drawing;
    WNDCLASSW wc{};
    wc.hInstance = instance;
    wc.lpfnWndProc = handler;
    wc.lpszClassName = L"MoonPalette.NativeWorkspace";
    wc.style = CS_HREDRAW | CS_VREDRAW | CS_DBLCLKS;
    wc.hIcon = LoadIconW(instance, MAKEINTRESOURCEW(1));
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    if (!RegisterClassW(&wc))
        return 1;
    View view;
    view.initialize(home, capture, scenario);
    wchar_t storage[MAX_PATH]{};
    if (SUCCEEDED(SHGetFolderPathW(nullptr, CSIDL_LOCAL_APPDATA, nullptr, 0, storage)))
        view.storage = Path(storage) / L"MoonPaletteNative";
    view.preferences(false);
    RECT bounds{};
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &bounds, 0);
    auto screen = GetDC(nullptr);
    screenDpi = capture.empty()         ? std::clamp(GetDeviceCaps(screen, LOGPIXELSX), 96, 480)
                : scenario == L"dpi125" ? 120
                : scenario == L"dpi150" ? 144
                : scenario == L"dpi200" ? 192
                                        : 96;
    ReleaseDC(nullptr, screen);
    RECT r = device(box(0, 0, 1536, 940));
    AdjustWindowRect(&r, WS_OVERLAPPEDWINDOW, FALSE);
    int ww = width(r), hh = height(r);
    if (scenario == L"narrow" || scenario == L"small") {
        RECT sr = box(0, 0, scenario == L"small" ? 720 : 960, scenario == L"small" ? 480 : 754);
        AdjustWindowRect(&sr, WS_OVERLAPPEDWINDOW, FALSE);
        ww = width(sr);
        hh = height(sr);
    }
    if (capture.empty()) {
        ww = std::min(ww, width(bounds));
        hh = std::min(hh, height(bounds));
    }
    auto hwnd = CreateWindowExW(
        WS_EX_ACCEPTFILES | WS_EX_APPWINDOW, wc.lpszClassName, title,
        WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN, (bounds.right + bounds.left - ww) / 2,
        (bounds.bottom + bounds.top - hh) / 2, ww, hh, nullptr, nullptr, instance, &view);
    if (!hwnd)
        return 1;
    if (capture.empty())
        ShowWindow(hwnd, SW_SHOWNORMAL);
    else {
        // A hidden diagnostic window may not get WM_SIZE until it is shown.
        view.w = scenario == L"small" ? 720 : scenario == L"narrow" ? 960 : 1536;
        view.h = scenario == L"small" ? 480 : scenario == L"narrow" ? 754 : 940;
        view.pixelW = physical(view.w);
        view.pixelH = physical(view.h);
    }
    if (!file.empty())
        view.import({file});
    MSG msg{};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        if (view.editBox && msg.hwnd == view.editBox && msg.message == WM_KEYDOWN &&
            (msg.wParam == VK_RETURN || msg.wParam == VK_ESCAPE || msg.wParam == VK_TAB)) {
            try {
                view.finishEdit(msg.wParam != VK_ESCAPE);
            } catch (const std::exception &e) {
                view.say(errorText(e));
            }
            continue;
        }
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
    return int(msg.wParam);
}
} // namespace mp
#else
};
} // namespace mp
#include "macos/app.hpp"
#endif
