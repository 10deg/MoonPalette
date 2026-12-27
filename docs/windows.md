# MoonPalette 1.0.0 · Windows x64

**推荐 [ZIP 目录版](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.zip)。** 完整解压到新文件夹，双击里面的「MoonPalette.exe」。再次启动时程序直接从该目录读取资源。移动时请带上同级的 `app` 和 `data`。如果已有 7-Zip，可选择体积更小的 [7z 目录版](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.7z)。

主窗口标题为「MoonPalette 彩月调色盘 ©10deg」。首次启动会读取旧版布局和自定义配色，后续写入新设置目录。

当前构建未签名。macOS 上的 67 项回归测试全部通过，实拍图像取自 5 月和 11 月两张原片及其裁切、缩小版本。另验证了启动器文件属性、单文件版缓存、两种压缩包的逐文件一致性，并用包内应用代码和离线数据检查了 Qt 窗口。Windows 实机上的文件对话框、高分屏、系统安全提示、启动速度仍待确认。[历史版本 0.43.1 的 Wine 测试](windows-0.43.1-checks.md) · [文件校验清单](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64-SHA256.txt)

目标为 Windows 10 和 11 的 x64 电脑。Qt 6.10 对 x64 列出的系统范围是 Windows 10 1809 及之后的版本和 Windows 11。[Qt 6.10 平台说明](https://doc.qt.io/qt-6.10/windows.html) 软件随包携带 Qt Widgets、嵌入式 Python、图像处理库和九份离线资源。预览在进程内传递，不需要浏览器、WebView2、Electron 或本地网页服务。

## 下载与磁盘占用

| 发布方式 | 下载体积 | 运行所需磁盘空间 | 启动方式 |
|---|---:|---:|---|
| [ZIP 目录版](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.zip) | 78.20 MiB | 197.67 MiB | 解压一次，直接双击 |
| [7z 目录版](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.7z) | 55.30 MiB | 197.67 MiB | 目录内容与 ZIP 完全一致 |
| [单文件 EXE](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette.exe) | 79.52 MiB | 275.22 MiB | 首次启动展开组件，后续复用 |

1 MiB = 1,048,576 字节。目录版的占用按解压后移除压缩包计算，单文件版包括程序与缓存。均不计文件系统开销、个人偏好、原片和导出文件。0.42.0 的目录版为 466.53 MiB，本版减少了 57.6%。

```text
MoonPalette/
├── MoonPalette.exe
├── app/
│   ├── runtime/        桌面窗口、计算引擎和运行库
│   └── licenses/       Qt 等组件的许可说明
└── data/
    ├── terrain/         高程和地形参考
    ├── textures/        LROC、Clementine、月缘和极区参考
    ├── ephemeris/       月球和太阳离线星历
    └── demo.png         11 月实拍缩小图，拍摄时间为 2026 年 11 月 24 日 22:55 UTC+8
```

两种目录包都保留独立的高程和纹理目录。数据经过投影、降采样和量化，普通 TIFF 无法直接替换。程序按启动器位置查找资源，缺少地图时会提示具体文件。

## 启动开销

单文件版首次启动会在当前用户的 `%LOCALAPPDATA%\MoonPalette\bundles\<内容标识>` 内准备 195.70 MiB 组件。后续检查文件清单、存在性及长度，仅补回丢失或截短的文件。这个检查无法识别等长篡改。不同内容的缓存相互独立。关闭旧版本后可清理旧版缓存，删除当前版本缓存会在下次启动时重新展开。

在 macOS ARM64 开发机上，用同一份 Go 启动代码和实际 Windows EXE 测量组件准备时间。5 次首次展开的中位数为 **0.48 秒**，25 次复用缓存的中位数为 **1.54 毫秒**。这些数字只计组件准备，窗口显示还需要系统检查、动态库加载和图像引擎初始化。目录版完全跳过解包步骤。

## 原生工作区

[单栏](images/narrow.png) · [双栏](images/desktop.png) · [定向菜单](images/orientation.png) · [效果预览](images/gallery.png) · [月缘修复](images/edge.png)

- 把 RGB TIFF、PNG、JPEG 拖到窗口，按住 Shift 拖入可追加。单张默认收起照片栏。多张中符合条件的整月可用旗标设为参考图。局部匹配成功后可从照片栏跳回原片。自动校色和仅后期各自保留处理结果。
- 预览方式按单图、滑动对比、左右并排、上下并排、回到单图循环。按住空格看原图，F11 展开画面。方向按钮和旋转滑条之间没有状态行，具体角度在照片信息里。手动输入或拖动角度从原图起算。
- 桌面版最小窗口为 720 × 480。拖动分隔线，调整栏达到 590 个逻辑像素时自动分两列。默认左侧是效果预览、月缘修复、基础调整、明暗调整和曲线，右侧是通道混合器、色彩平衡、颜色分级和颜色混合器。双击分隔线恢复默认宽度。
- 在左上角的下箭头菜单进入采样检查。有可联合处理的整月时可比较单张和联合结果，检查共同位置、采样区域和验证详情，选择历史算法。研究窗口的「应用方案」会更新主工作区，完整数据可从导出窗口保存为 JSON 和 CSV。
- 原网页仍可从源码单独启动。浏览器中保存的配色和布局不会自动迁移。使用「预设 → 管理我的配色」导出并在桌面版导入配色 JSON。完整的后期预设仍使用 `MoonPalette-grade-1` 格式。

## 体积来源

| 组成 | ZIP 内压缩数据 | 展开文件 |
|---|---:|---:|
| OpenCV Headless | 29.33 MiB | 86.26 MiB |
| Qt Widgets、PySide6、Shiboken6 | 16.27 MiB | 41.70 MiB |
| NumPy | 9.81 MiB | 31.15 MiB |
| CPython 嵌入版 | 10.91 MiB | 21.77 MiB |
| 高程、纹理、星历和实拍示例 | 8.84 MiB | 8.84 MiB |
| Pillow | 1.46 MiB | 4.09 MiB |
| tifffile | 0.26 MiB | 1.22 MiB |
| 应用源码、图标与许可说明 | 0.30 MiB | 0.67 MiB |

另有顶层启动器、目录及压缩包头。旧版 Electron 窗口组件展开为 310.49 MiB，本次减少约 268.79 MiB。当前最大的组件是 OpenCV，约占 43.6%。保留完整离线数据可避免影响月面定位和校色。若继续压缩，优先评估按实际调用的模块定制编译 OpenCV。例如其体积减少三分之一，目录还可减约 28.8 MiB。这一项是估算，需用定制二进制验证定位精度、色彩和速度。

## 校验和复现

[SHA-256 清单](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64-SHA256.txt)记录了这次构建的三个文件。打包工具仅供开发者使用。需要 Python、Go、用于嵌入图标的 Node.js，以及可选的 7-Zip 命令行程序。

```sh
npm ci --prefix tools/windows --ignore-scripts
python tools/package_windows.py --seven-zip 7zz
MOONPALETTE_TEST_EXE="$PWD/dist/MoonPalette.exe" go test -count=5 -v tools/windows/launch.go tools/windows/launch_test.go
```

默认下载并核对固定的 7 份 Windows 依赖档案。可通过 `--sources <档案目录>` 本地构建。构建时也可以通过 `--runtime-zip` 从本地留存的 0.43.0 目录版 ZIP 复用同一组依赖，脚本首先校验完整 ZIP 的 SHA-256，再提取第三方运行库。启动器重新编译，应用、界面、图标和离线数据均从当前项目读取。省略 `--seven-zip` 时只生成 ZIP 和单文件 EXE。用 `--out <文件.zip>` 或 `--out <文件.exe>` 可指定输出路径。

[打包脚本](../tools/package_windows.py) · [原生入口](../moonpalette/desktop/__main__.py) · [Windows 启动器](../tools/windows/main_windows.go) · [单文件缓存](../tools/windows/launch.go) · [资源路径](../moonpalette/assets.py) · [Qt 许可说明](../tools/windows/licenses/Qt.txt)
