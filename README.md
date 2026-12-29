# MoonPalette

MoonPalette 是一款离线月面校色与后期处理工具，可一键校准并增强月面色彩。导入经过叠加、拼接或锐化的月面照片后，程序会对齐月面地标，校正不同区域之间的相对色差。

**[下载 MoonPalette 1.2.0 · Windows x64 EXE · 19.04 MiB](https://github.com/10deg/MoonPalette/releases/download/v1.2.0/MoonPalette-1.2.0-Windows-x64.exe)** · [更新记录与 SHA-256 校验值](https://github.com/10deg/MoonPalette/releases/tag/v1.2.0)

适用于 Windows 10 和 11 的 x64 电脑。下载后双击 `MoonPalette-1.2.0-Windows-x64.exe` 即可运行。程序内置示例和离线校准数据，移动时只需复制这一个文件。

本版未签名。已在 macOS 的 Wine 11.6 环境中验证，Windows 实机上的显示和文件对话框仍待验证。[Windows 版本说明](docs/windows.md)

**新版源码 1.2.1** 支持 [macOS 13 及以上通用版](docs/macos.md)和 Windows x64。两端共用工作区与校色引擎，修复了 Seestar 暗月面蒙版和右下角原图切换。上方下载链接仍指向已发布的 1.2.0。

![MoonPalette 1.2.0 桌面工作区，使用 2026 年 11 月 24 日实拍月面](docs/images/desktop.png)

[使用指南](docs/guide.md) · [彩月的颜色是怎么校准的？](docs/color-moon.md) · [配准与校色原理](native/CALIBRATION.md)

## 1.2.0 更新

- **单文件运行**　Windows 桌面版改用 C++，无需安装 Python、Qt 或额外的运行库。
- **校色与配色**　默认采用 WAC2 多光谱相对校色和「经典彩月」配色。如需查看校准后的标准配色，可在「配色方案」中选择「标准色」。在「校色设置」中也可切换到 CGI 月面彩色底图相对校色。
- **月面明度**　程序根据月面直方图调整偏亮的中间调，保留亮坑附近的明暗层次。明度基准滑杆默认 100，对应目标中值 135。双击滑杆即可恢复该项的默认值。
- **恢复处理进度**　重新打开原片后，导入处理报告 JSON，可恢复调整参数、月面蒙版和每个月盘的独立设置。
- **分类导出**　在导出窗口顶部选择完整成片、仅月亮或月面蒙版，再选择格式和位深。新增 8 位输出和 JPG。

## 第一次使用

1. 点击「试用示例文件」，或拖入 TIFF、PNG、JPEG 照片。精细处理建议使用 16 位 TIFF。
2. 选择「自动校色」。如果想保留已有配色，可切换到「仅后期」。需要保护地景和天空时，开启「仅处理月亮」。
3. 在「配色方案」中对比配色、反相、通道顺序和混色。按住空格查看原图，放大检查亮坑、月缘和暗部。
4. 按 Ctrl+S（Mac 用 ⌘S）导出。需要日后继续调整时，在导出窗口另存「处理报告」，并保留原片和参考图。

[配色方案](docs/images/gallery.png) · [月缘修复对比](docs/images/edge.png) · [自动定向](docs/images/orientation.png) · [窄窗口](docs/images/narrow.png) · [导出选项](docs/images/export.png)

## 常见拍摄场景

| 拍摄场景 | 可以怎样处理 |
| --- | --- |
| 月亮旁有云层、建筑或树枝 | 开启[仅处理月亮](docs/guide.md#只调整月亮与导出透明图)，导出透明背景的月亮或灰度 PNG 蒙版。 |
| 一张照片里有多个月亮 | 可以统一调整，也可以[点击编号逐个处理](docs/guide.md#多月盘和黑白素材)。切换时保留各自参数和效果，导出时可合并到原图、逐个打包为 ZIP 或只导出当前月亮。 |
| Seestar 拍摄 | 自动保护识别到的 JPEG 底部水印，并尝试从[观测记录或水印](docs/guide.md#seestar-水印与观测信息)读取拍摄时间和经纬度。 |
| 月亮大小不同或锐化过度 | 根据月盘在原图中的直径和高频细节自动调整色度平滑半径，也可手动设置。 |
| 月食或黑白素材 | 遇到疑似[血月](docs/guide.md#月食检查)时，处理前会请你确认是否继续。检测到黑白照片时，可切换到「仅后期」。 |

## 从源码运行

Windows 和 macOS 桌面版使用 C++17，分别通过 Win32 和 AppKit 接入系统。[构建与测试说明](native/BUILD.md) 包含双平台编译、离线验证和按版本保存源码分支的步骤。

仓库保留 Python 桌面、网页和批处理入口。它们与 C++ 桌面版在校色、蒙版和界面上有差异。使用 Python 3.9 或更高版本，在项目根目录运行 `python -m venv .venv`，然后在 macOS 或 Linux 执行 `source .venv/bin/activate`，在 Windows PowerShell 执行 `.\.venv\Scripts\Activate.ps1`。

```sh
python -m pip install -e ".[desktop]"
python -m moonpalette.desktop
```

也可运行 `moonpalette serve --port 8917` 启动本地网页版，或运行 `moonpalette --help` 查看批处理命令。[使用指南](docs/guide.md) 包含拍摄时间格式、联合校色与 Python 接口示例。

## 适用范围与数据来源

薄云、细枝、重影或月盘重叠可能影响识别，导出前请检查蒙版。原片中已经过曝的细节无法恢复。分享处理报告前，请检查其中的拍摄时间和观测地点。

MoonPalette 校正的是月面相对色彩。滤镜、拍摄条件和前期处理都会影响结果，增强后的颜色不能直接换算为矿物丰度或绝对反射率。

WAC2 使用 [LROC WAC 光度归一化数据](https://data.lroc.im-ldi.com/lroc/view_rdr/WAC_HAPKE) 生成相对色度表。地貌模板和 CGI 颜色参考来自 [NASA SVS CGI Moon Kit](https://science.nasa.gov/svs/cgi-moon-kit/)。感谢 Ernie Wright、NASA/GSFC、亚利桑那州立大学、LRO、LROC 和 LOLA 团队。

代码采用 [MIT 许可](LICENSE)。内置示例为实拍图的缩小版，原照片权利归拍摄者。原始 TIFF、历史实验输出和个人设置不随仓库分发。
