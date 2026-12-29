# MoonPalette 1.3.0 · 彩月调色盘

MoonPalette 是一款离线月面校色与后期处理工具。可以直接打开叠加、拼接或锐化后的彩色月面照片，也可以把不同波段的黑白图合成一张彩月。程序自动对齐地貌、修正色差并校准相对色彩，你可以在导出前比较配色、微调明暗和裁剪构图。

**[下载桌面版](https://github.com/10deg/MoonPalette/releases#release-v1.3.0)** · [1.3.0 更新说明](docs/release-1.3.0.md) · [使用指南](docs/guide.md) · [彩月的颜色是怎么校准的？](docs/color-moon.md)

在 GitHub Releases 的 **Assets** 中选择对应文件。两个版本均内置示例和校准数据，无需安装 Python。

| 平台 | 1.3.0 下载文件 | 启动方式 |
| --- | --- | --- |
| [Windows 10 / 11 x64](docs/windows.md) | `MoonPalette-1.3.0-Windows-x64.exe` | 双击运行单文件 EXE |
| [macOS 13 及以上](docs/macos.md) | `MoonPalette-1.3.0-macOS-universal.zip` | 解压后打开 `MoonPalette.app`，支持 Apple Silicon 和 Intel |

Windows 程序未签名，已在 Wine 11.6 下测试，实机显示与系统对话框仍待验证。Mac 应用使用本地签名，未经 Apple 公证。下载后可按[校验说明](docs/release-1.3.0.md#校验下载文件)核对 SHA-256。

![MoonPalette 1.3.0 工作区，内置示例北极朝上，明度基准和月面中值均为 100](docs/images/desktop.png)

## 第一次使用

**已有彩色照片**　拖入 TIFF、PNG 或 JPEG，或点击「试用示例文件」。选择「自动校色」即可查看 WAC2 相对校色和「经典彩月」配色。要保留自己的校色，选择「仅后期」。天空或地景需要保持原样时，开启「仅处理月亮」。

**有多张黑白原片**　从首页或左上角菜单打开[多通道合成](docs/guide.md#多通道合成)。推荐同一月相、有足够重叠地貌的 16 位线性 TIFF。

1. 手动指定三个互不相同的 R、G、B 文件。亮度 L 留空时跟随 G，也可复用任一颜色通道或单独选图。例如用 IR、L、UV 合成时，依次放入 R、G、B，亮度行留空即可保留 L 的细节。
2. 点「合成并配色」，软件自动对齐、修正色差、相对校色并拉伸亮度。在配色预览中比较不同方案。通过 WAC2 校验后，可放大查看阴影和坑壁，拖动「暗部保色」和「坑缘保护」实时预览，无需重新对齐。
3. 点「进入主界面」，合成底图暂存在内存中。可以继续换配色、调整或裁剪。退出前请导出成片，处理报告只记录参数，不含底图。

**对比与导出**　点击画布右下角的照片或星光图标切换原图和效果，按住空格可临时查看原图。按 Ctrl+S（Mac 用 ⌘S）导出成片、透明月亮或蒙版。要恢复调整，请保留原片、参考图和处理报告 JSON。

[通道选择](docs/images/bands.png) · [配色方案](docs/images/gallery.png) · [月缘修复](docs/images/edge.png) · [自动定向](docs/images/orientation.png) · [裁剪](docs/images/crop.png) · [窄窗口](docs/images/narrow.png) · [导出选项](docs/images/export.png)

## 1.3.0 的其他改进

| 素材或操作 | 使用建议 |
| --- | --- |
| 已拉伸的彩月 | WAC2「自适应彩度」会识别已有增色，必要时压缩色差再校色。明度基准和月面中值共用相对刻度，默认 100 保持原来的亮度。 |
| 细月牙 | 保留 WAC2 自动处理，或[指定自己的满月作参考](docs/guide.md#月牙与满月对照)，减轻外弧偏色。 |
| 高倍率特写 | 软件会用多个尺度的地貌匹配定位。通道对齐后切换「色差修正」，放大检查撞击坑边缘的彩边。 |
| Seestar 和月偏食 | 带 sRGB 标记的 Seestar 照片可保留输入曲线「自动识别」。改进了晨昏线蒙版和[月食判断](docs/guide.md#月食检查)。查看新版默认效果时请直接打开原片。 |
| 旋转和裁剪 | 内置示例默认北极朝上，自己的照片保留原方向。选择朝向后自动取景，点画布底部的[裁剪图标](docs/guide.md#裁剪)或按 C 可重新构图、去黑角或恢复完整画布。 |

## 从源码运行

Windows 和 macOS 桌面版使用 C++17，分别通过 Win32 和 AppKit 接入系统。[构建与测试说明](native/BUILD.md) 包含双平台编译、离线验证和按版本保存源码分支的步骤。

两个平台的 1.3.0 源码分支指向同一份提交，均包含完整的构建脚本。可分别查看 [Windows 源码](https://github.com/10deg/MoonPalette/tree/build/windows/v1.3.0)、[macOS 源码](https://github.com/10deg/MoonPalette/tree/build/macos/v1.3.0)和[配准与校色原理](native/CALIBRATION.md)。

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

[历史版本](https://github.com/10deg/MoonPalette/releases) · [Windows 1.2.0 下载](https://github.com/10deg/MoonPalette/releases/download/v1.2.0/MoonPalette-1.2.0-Windows-x64.exe) · [1.2.0 更新记录和校验值](https://github.com/10deg/MoonPalette/releases/tag/v1.2.0)
