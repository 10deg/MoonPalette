# MoonPalette

MoonPalette 是一款在本机运行的月面校色与后期处理工具。导入已经叠加、拼接或锐化的月面照片，即可对齐月面地标、校正相对色彩，并在同一窗口里比较调整前后的细节。

[使用指南](docs/guide.md) · [Windows 版本说明](docs/windows.md) · [校色方案比较](docs/product-review.md) · [算法与实拍验证](docs/algorithm-history.md)

![MoonPalette 桌面工作区，使用 2026 年 11 月 24 日实拍月面](docs/images/desktop.png)

## Windows 下载

[1.0.0](https://github.com/10deg/MoonPalette/releases/tag/v1.0.0) 适用于 Windows 10 和 11 的 x64 电脑。内置 Qt 桌面窗口、图像处理引擎和离线参考数据，无需另装 Python 或浏览器。

| 下载 | 大小 | 运行方式 |
| --- | ---: | --- |
| [ZIP 目录版（推荐）](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.zip) | 78.20 MiB | 完整解压后，双击 `MoonPalette.exe` |
| [7z 目录版](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64.7z) | 55.30 MiB | 与 ZIP 内容相同，适合已安装 7-Zip 的用户 |
| [单文件 EXE](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette.exe) | 79.52 MiB | 首次启动展开组件，之后复用本机缓存 |

目录版移动时请保留同级的 `app` 和 `data` 文件夹。当前构建未签名，尚待 Windows 实机验证。可用 [SHA-256 清单](https://github.com/10deg/MoonPalette/releases/download/v1.0.0/MoonPalette-1.0.0-Windows-x64-SHA256.txt) 核对下载文件。

## 第一次使用

1. 点击「试用示例文件」，或拖入 RGB TIFF、PNG、JPEG。精细处理建议使用 16 位 TIFF。
2. 「自动校色」会识别整月和局部。一起导入整月和从中直接裁出的局部时，匹配成功的裁片会沿用对应整月的参数，其余照片独立校色。已有校色结果的照片可选「仅后期」。
3. 点击「效果预览」试选基础配色、反相、通道交换和混色。用曲线、颜色分级、色彩平衡和颜色混合器微调，可保存为自己的配色。
4. 在画面底部切换原图、滑动对比、左右或上下并排，检查月缘与暗部。导出时可选 16 位 sRGB TIFF、线性 TIFF 或 sRGB PNG。

[效果预览](docs/images/gallery.png) · [月缘修复对比](docs/images/edge.png) · [自动定向](docs/images/orientation.png) · [窄窗口](docs/images/narrow.png)

## 从源码运行

在 Python 3.9 或更高版本的环境中，进入项目根目录，先创建虚拟环境。

```sh
python -m venv .venv
```

macOS 或 Linux 执行 `source .venv/bin/activate`，Windows PowerShell 执行 `.\.venv\Scripts\Activate.ps1`。激活后安装依赖并打开桌面窗口。

```sh
python -m pip install -e ".[desktop]"
python -m moonpalette.desktop
```

也可运行 `moonpalette serve --port 8917` 启动本地网页版，或运行 `moonpalette --help` 查看批处理命令。[使用指南](docs/guide.md) 包含局部匹配、拍摄时间格式、联合校色与 Python 接口示例。

## 适用范围与数据来源

MoonPalette 校正的是月面相对色彩。滤镜、拍摄条件和前期处理都会影响结果，增强后的颜色不能直接换算为矿物丰度或绝对反射率。

参考模板来自 [NASA SVS CGI Moon Kit](https://science.nasa.gov/svs/cgi-moon-kit/)，感谢 Ernie Wright、NASA/GSFC、LRO、LROC 和 LOLA 团队。[数据及验证方法](docs/guide.md#数据来源与验证) 记录了模板的使用方式及局限。

代码采用 [MIT 许可](LICENSE)。内置示例为实拍图的缩小版，原照片权利归拍摄者。原始 TIFF、历史实验输出和个人设置不随仓库分发。
