# MoonPalette 1.3.0 · Windows 与 macOS

在 [GitHub Releases](https://github.com/10deg/MoonPalette/releases#release-v1.3.0) 展开 **Assets**，选择对应系统的文件。两端共用 C++ 处理引擎、校准数据、预设和报告格式，照片在本机处理。

| 文件 | 用途 |
| --- | --- |
| `MoonPalette-1.3.0-Windows-x64.exe` | [Windows 10 / 11 x64](windows.md) 单文件版，下载后双击运行 |
| `MoonPalette-1.3.0-macOS-universal.zip` | [macOS 13 及以上](macos.md) 通用版，解压后打开 `MoonPalette.app` |
| `MoonPalette-1.3.0-SHA256.txt` | 两个应用包的 SHA-256 校验值 |
| `MoonPalette-1.3.0-release.json` | 版本、源码提交、两个平台的构建分支和校验值 |

## 从 1.2.0 升级

- **RGB 和 LRGB 合成**。在[多通道合成](guide.md#多通道合成)中手动指定 R、G、B。L 可以独立指定、复用任意颜色通道或留空跟随 G。软件自动对齐、修正色差、相对校色和拉伸。WAC2 校验失败时，自动模式采用通道相对平衡。
- **先比较配色，再继续后期**。通过 WAC2 校验时，可在放大的预览中实时调节暗部保色和坑缘保护。进入主界面后使用「仅后期」，无需先保存。临时合成底图只存在内存中，退出前请导出需要保留的结果。
- **单图校色**。改进高倍率特写的定位和坑缘色差修正。已增色的照片可自动减轻重复拉伸。月牙可用 WAC2 或指定满月作参考。改进 Seestar 的输入曲线识别、晨昏线蒙版和月偏食判断。
- **构图和对比**。示例默认北极朝上，自己的照片保留原方向。定向后自动取景，按 C 可手动裁剪。点击右下角图标切换原图与效果。明度基准和月面中值统一刻度，原来的默认亮度显示为 100。

想查看新算法的默认效果，请直接打开原片。导入旧报告会沿用已保存的参数和蒙版。多波段颜色反映相对差异，不宜用于推算绝对反射率。

## 校验下载文件

下载对应系统的程序包和 SHA-256 清单。在下载目录运行适用的命令，将输出与清单中同名文件的校验值逐字对照。

Windows PowerShell

```powershell
Get-FileHash -Algorithm SHA256 .\MoonPalette-1.3.0-Windows-x64.exe
```

macOS 终端

```sh
shasum -a 256 MoonPalette-1.3.0-macOS-universal.zip
```

Windows EXE 未签名，桌面测试环境为 macOS 上的 Wine 11.6。Windows 实机的显示、系统对话框与多显示器行为仍待验证。Mac 通用应用使用本地签名，未经 Apple 公证，下载的应用可能被系统拦截。

[使用指南](guide.md) · [源码构建与离线测试](../native/BUILD.md) · [返回项目首页](../README.md)
