# MoonPalette 1.1.0 · Windows x64

**[下载 Windows x64 ZIP](https://github.com/10deg/MoonPalette/releases/download/v1.1.0/MoonPalette-1.1.0-Windows-x64.zip)** · [更新记录与 SHA-256 校验值](https://github.com/10deg/MoonPalette/releases/tag/v1.1.0)

1. 将 ZIP 完整解压到新文件夹。升级时请先关闭旧版，避免混用两个版本的运行库。
2. 进入解压后的 `MoonPalette` 目录，双击 `MoonPalette.exe`。移动程序时请一并保留同级的 `app` 和 `data` 目录。
3. 点击「试用示例文件」查看内置的月面照片，或将自己的照片拖入窗口。

适用于 Windows 10（1809 或更新版本）和 Windows 11 的 x64 电脑。[Qt 6.10 平台说明](https://doc.qt.io/qt-6.10/windows.html) 包内含 Qt 桌面窗口、嵌入式 Python、图像处理库和九份离线资源，无需另装 Python、浏览器或本地网页服务。

## 下载与磁盘占用

从 1.1.0 起，Windows 版本仅提供 ZIP 目录包。本次下载约 78.22 MiB，解压后文件共约 197.73 MiB，另需为原片与导出文件预留空间。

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

启动器按自身位置查找运行库和离线资源。若提示缺少组件，请核对文件夹结构并重新完整解压。地形和纹理数据经过投影、降采样和量化，普通 TIFF 无法直接替换。

## 原生工作区

[单栏](images/narrow.png) · [双栏](images/desktop.png) · [定向菜单](images/orientation.png) · [效果预览](images/gallery.png) · [月缘修复](images/edge.png)

- 把彩色或灰度 TIFF、PNG、JPEG 拖到窗口，按住 Shift 拖入可追加。单张默认收起照片栏。多张中符合条件的整月可用旗标设为参考图。局部匹配成功后可从照片栏跳回原片。自动校色和仅后期各自保留处理结果。
- [仅处理月亮](guide.md#只调整月亮与导出透明图)可保护蒙版以外的区域。检测到多个独立月盘时，可选统一处理或[逐个调整](guide.md#多月盘和黑白素材)。逐个调整可合并到原图，也可打包导出每个月亮的透明图或蒙版。
- 预览方式按单图、滑动对比、左右并排、上下并排、回到单图循环。按住空格看原图，F11 展开画面。方向按钮和旋转滑条之间没有状态行，具体角度在照片信息里。手动输入或拖动角度从原图起算。
- 桌面版最小窗口为 720 × 480。拖动分隔线，调整栏达到 590 个逻辑像素时自动分两列。默认左侧是效果预览、月缘修复、基础调整、明暗调整和曲线，右侧是通道混合器、色彩平衡、颜色分级和颜色混合器。双击分隔线恢复默认宽度。
- 在左上角的下箭头菜单进入采样检查。有可联合处理的整月时可比较单张和联合结果，检查共同位置、采样区域和验证详情，选择历史算法。研究窗口的「应用方案」会更新主工作区，完整数据可从导出窗口保存为 JSON 和 CSV。
- 原网页仍可从源码单独启动。浏览器中保存的配色和布局不会自动迁移。使用「预设 → 管理我的配色」导出并在桌面版导入配色 JSON。完整的后期预设仍使用 `MoonPalette-grade-1` 格式。

## 文件校验

在下载目录打开 PowerShell，执行下列命令，将结果与[本版发布说明](https://github.com/10deg/MoonPalette/releases/tag/v1.1.0)中的 SHA-256 比较。

```powershell
Get-FileHash -Algorithm SHA256 .\MoonPalette-1.1.0-Windows-x64.zip
```

本版未签名。已校验 ZIP 内的 576 份文件、81 个 Windows 二进制文件的 x64 架构、启动器版本和图标。另在 macOS 的 Wine 11.6 兼容环境中，将 ZIP 解压到含中文和空格的路径，验证启动器能打开示例并正常退出。包内图像引擎通过了 Seestar 底栏与黑白素材识别、三月盘独立调色、合并和逐盘透明 PNG 导出检查。Windows 实机上的文件对话框、高分屏和系统提示仍待验证。

## 从源码打包

开发者需要 Python、Go 和 Node.js。在项目根目录执行以下命令。

```sh
npm ci --prefix tools/windows --ignore-scripts
python tools/package_windows.py
```

默认输出 `dist/MoonPalette-1.1.0-Windows-x64.zip`。脚本在写入最终文件前检查 ZIP 完整性，并打印 SHA-256 校验值。使用 `--out <文件.zip>` 可指定输出路径。

打包脚本会下载并核对七份固定版本的 Windows 依赖。已有依赖档案时可用 `--sources <档案目录>` 离线构建。也可以用 `--runtime-zip <文件.zip>` 复用本地 0.43.0 目录版中的第三方运行库。脚本先校验整个旧包的 SHA-256，再提取运行库。启动器从当前源码重新编译，应用、图标和离线数据均取自当前项目。

[打包脚本](../tools/package_windows.py) · [程序入口](../moonpalette/desktop/__main__.py) · [Windows 启动器](../tools/windows/main_windows.go) · [资源路径](../moonpalette/assets.py) · [Qt 许可说明](../tools/windows/licenses/Qt.txt)
