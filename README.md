# MoonPalette

MoonPalette 是一款离线月面校色与后期处理工具，可一键自动增强和校准月面色彩，并支持多种配色方案。导入经过叠加、拼接或锐化的月面照片后，程序会对齐月面地标、校正相对色彩。你可以在同一窗口中对比原图和成片，也可以只调整月亮，保留天空和地景。

**[下载 MoonPalette 1.1.0 · Windows x64 ZIP · 78.22 MiB](https://github.com/10deg/MoonPalette/releases/download/v1.1.0/MoonPalette-1.1.0-Windows-x64.zip)** · [更新记录与 SHA-256 校验值](https://github.com/10deg/MoonPalette/releases/tag/v1.1.0)

适用于 Windows 10 和 11 的 x64 电脑。完整解压 ZIP，双击 `MoonPalette.exe` 即可启动，无需另装 Python 或浏览器。移动程序时请一并保留同级的 `app` 和 `data` 文件夹。

本版未签名。已在 Wine 11.6 下验证启动、识别和导出，仍待 Windows 实机验证。[Windows 版本说明](docs/windows.md)

![MoonPalette 桌面工作区，使用 2026 年 11 月 24 日实拍月面](docs/images/desktop.png)

[使用指南](docs/guide.md) · [校色方案比较](docs/product-review.md) · [算法与实拍验证](docs/algorithm-history.md)

## 1.1.0 新功能与修复

| 拍摄场景 | 可以怎样处理 |
| --- | --- |
| 月亮旁有云层、建筑或树枝 | 开启[仅处理月亮](docs/guide.md#只调整月亮与导出透明图)，保留蒙版外的画面。可导出 16 位 PNG 蒙版或背景透明的月亮。 |
| 一张照片里有多个月亮 | 可以统一调整，也可以[点击编号逐个处理](docs/guide.md#多月盘和黑白素材)。切换时保留各自参数和效果，导出时可合并到原图、逐个打包为 ZIP 或只导出当前月亮。 |
| Seestar 拍摄 | 改善 TIFF 晨昏线附近的暗部断层，自动保护识别到的 JPEG 底部水印，并尝试从[观测记录或水印](docs/guide.md#seestar-水印与观测信息)读取拍摄时间和经纬度。 |
| 月亮大小不同或锐化过度 | 根据月盘在原图中的直径和高频细节自动调整色度平滑半径，也可手动设置。 |
| 月食或黑白素材 | 遇到疑似[血月](docs/guide.md#月食检查)时，处理前会请你确认是否继续。检测到黑白照片时，可切换到「仅后期」。 |

## 第一次使用

1. 点击「试用示例文件」，或拖入 TIFF、PNG、JPEG 格式的彩色或灰度照片。精细处理时建议使用 16 位 TIFF。
2. 「自动校色」会识别整月和局部。一起导入整月和从中直接裁出的局部时，匹配成功的裁片会沿用对应整月的参数，其余照片独立校色。已有校色结果的照片可选「仅后期」。
3. 点击「效果预览」试选基础配色、反相、通道交换和混色。用曲线、颜色分级、色彩平衡和颜色混合器微调后，可将设置保存为自己的配色。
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

薄云、细枝、重影或月盘重叠可能影响识别，导出前请检查蒙版。

MoonPalette 校正的是月面相对色彩。滤镜、拍摄条件和前期处理都会影响结果，增强后的颜色不能直接换算为矿物丰度或绝对反射率。

参考模板来自 [NASA SVS CGI Moon Kit](https://science.nasa.gov/svs/cgi-moon-kit/)，感谢 Ernie Wright、NASA/GSFC、LRO、LROC 和 LOLA 团队。[数据及验证方法](docs/guide.md#数据来源与验证) 记录了模板的使用方式及局限。

代码采用 [MIT 许可](LICENSE)。内置示例为实拍图的缩小版，原照片权利归拍摄者。原始 TIFF、历史实验输出和个人设置不随仓库分发。
