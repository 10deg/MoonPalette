# MoonPalette · Windows x64 与 macOS 通用版

这是独立的 C++17 工作区。Windows 使用 Win32、GDI 和 GDI+。macOS 通过 Objective-C++ 接入 AppKit 和 Core Graphics。两端使用同一份编辑与处理代码，图像引擎静态链接 OpenCV、libtiff、libjpeg 和 libpng，JSON 由 nlohmann/json 处理。运行时只依赖各自平台的系统组件。原桌面程序和网页入口仍可单独运行。用户操作见 [使用说明](preview.txt)。

| 模块 | 内容 |
| --- | --- |
| macos/app.hpp、macos/drawing.hpp | Mac 窗口、文件对话框、鼠标键盘事件、Retina 绘制 |
| window.cpp | 工作区、工具面板、配色方案、月缘对比、逐盘选择、直方图、历史与异步输入输出 |
| capture.cpp、analysis.cpp | 输入曲线和矩阵 ICC、Seestar、观测时间、月食、平滑与定向 |
| geometry.cpp | 站心视角、正反投影、天平动与镜像配准、局部视角求解 |
| crescent.cpp、spectral.cpp | 细月牙弧线配准、WAC2 分区验证与空间色度校正 |
| engine.cpp、grade.cpp | LROC 地貌匹配、单图拟合、分块渲染、蒙版和后期 |
| joint.cpp | 共同位置、参考图、整月裁切检查、稳健拟合与空间校正 |
| project.cpp、output.cpp | 调整预设、报告与原片校验、透明图、批量 ZIP |
| entry.cpp、verify.cpp | 程序入口和离线诊断 |

## 构建

使用安装了命令行开发工具的 Mac。在项目根目录准备 Python 3.9 或更高版本的环境。构建时的 Python 依赖为 NumPy 和 Pillow。运行完整回归测试前，另执行 `.venv/bin/python -m pip install -e ".[test,desktop]"`。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install numpy 'Pillow>=10'
```

### macOS

```sh
bash native/build-macos.sh
.venv/bin/python -m tools.package_macos --check
```

生成 `dist/MoonPalette.app` 和 `dist/MoonPalette-1.2.1-macOS-universal.zip`。脚本在首次构建时自动准备 OpenCV 和 JSON 依赖，分别静态编译 arm64 与 x86_64，合成一个 macOS 13 及以上的通用应用。应用使用本地签名，未经 Apple 公证。校验覆盖两个架构、最低系统版本、动态库依赖、签名、压缩包文件内容与执行权限。运行和快捷键见 [Mac 版说明](../docs/macos.md)。

### Windows

在 macOS 项目根目录使用项目的 `.venv`。NumPy、Pillow 仅参与构建和验证。首次准备需要联网下载并验证 LLVM-MinGW、OpenCV 和 nlohmann/json。脚本也会在缺少 CMake、Ninja 时将它们装入构建目录。工具链、静态库和测试产物不进入发行包。

```sh
bash native/prepare.sh
bash native/opencv.sh
bash native/build.sh
```

只修改应用代码后重复最后一行即可。缓存位于 `build/native`。Windows 构建生成 `dist/MoonPalette-1.2.1-Windows-x64.exe`。运行 `.venv/bin/python -m tools.package_windows --check` 检查架构和版本号，并计算校验值。程序从 Win32 RCDATA 直接读取内置资源，无需解包至临时目录。只嵌入白名单中的图像、离线校准表、使用说明和许可证。用户可在「关于」中导出说明与许可。构建时用 macOS 的 sips 将内置示例从 1024 × 993 缩至 768 × 744，项目原图不变。旧示例报告应使用原分辨率的文件恢复。

## 双平台同步与 GitHub 分支

日常开发可以单独构建任一平台。发布前用上面的 Windows 准备命令装好交叉编译器与静态库。更新版本号、说明和测试后，提交到本地 `main`，在干净的工作区运行以下命令。

```sh
.venv/bin/python -m tools.release_desktop build
.venv/bin/python -m tools.release_desktop check
```

`build` 从同一提交重新编译两端的应用代码，检查版本号、平台、示例、图标和七份校准表。确认两端资源一致后在 `dist` 写入 SHA-256 清单和包含提交号的发布记录，创建本地版本标签与两个源码分支。两个分支都保留完整的共用源码和构建脚本，切出任意一个都能独立构建。以 1.2.1 为例，`build/windows/v1.2.1`、`build/macos/v1.2.1` 和 `v1.2.1` 指向相同提交。下一版本新建对应分支，保留旧分支。

`check` 重新核对当前提交、两个分支、标签、包和校验值。仅在准备上传 GitHub 时执行以下命令。

```sh
.venv/bin/python -m tools.release_desktop push
```

`push` 会先执行校验，然后将 `main`、两个平台的版本分支和标签在同一次原子推送中提交到 `origin`。如已有同名分支或标签指向其他提交，停止上传。发布 GitHub Release 时，选择同一标签并附上本次的 Windows EXE、macOS ZIP、`MoonPalette-1.2.1-SHA256.txt` 和 `MoonPalette-1.2.1-release.json`。Git 分支只存可编译源码与项目资源。个人原片、测试报告和构建缓存均留在本机。

## 自适应月面明度

两端新照片默认使用明度基准 100、亮区层次 100 和高光颜色通道保护。明度基准滑杆为 75 至 115，显示值加 35 得到原有的参考中值。默认值对应 135。旧报告和预设继续存储实际参考中值。双击可编辑的滑杆或色阶滑块，恢复该项默认值。算法沿用本机对照页的月面直方图与曲线，按亮度分布下调，保留较暗原片。显示的月面中值取自应用所有调整后的预览。
预览在校色后、手动后期前测量。导出和局部预览从同一完整预览计算曲线，所有分块使用同一条曲线。逐月盘处理独立测量，统一处理使用合并蒙版。新参数保存在报告的 editor 和预设的 light 字段中。旧报告未记录自动平衡时按关闭恢复，避免对已有曲线重复调整。旧版程序可读取公共设置，会忽略新增参数。

## 离线回归

以下 PowerShell 命令在项目根目录运行。使用装好项目测试依赖的 Python 环境，并将单文件 EXE 放在 dist 中。测试需要本地原片和项目模拟集。每次选择新的输出目录。诊断模式不会覆盖已有文件。

```powershell
$app = "dist/MoonPalette-1.2.1-Windows-x64.exe"
$out = "results/parity/test01"
$nov = "2026-11-24.tif"
$may = "2026-05-31.tif"
$mono = "427238715190d3a9e38a1a1f52d0edaa.PNG"
$cases = "results/observation-stress/tiff"
python -m native.check_workspace $out --prepare
& $app --verify moonpalette/data/demo.png "$out/demo" | Out-Null
& $app --verify "$cases/2026-11-24-multiple-2.tif" "$out/discs" | Out-Null
& $app --verify $mono "$out/mono" | Out-Null
& $app --formats $nov "$out/format" | Out-Null
& $app --inspect "$out/joint.json" $nov $may seestar.JPG IMG_7198.TIF | Out-Null
New-Item -ItemType Directory -Path "$out/jpeg", "$out/siril" | Out-Null
& $app --appearance seestar.JPG "$out/jpeg" | Out-Null
& $app --appearance IMG_7198.TIF "$out/siril" | Out-Null
& $app --methods "$out/methods.csv" $nov $may | Out-Null
New-Item -ItemType Directory "$out/stress" | Out-Null
& $app --cases $cases "$out/stress" | Out-Null
& $app --capture $nov "$out/workspace.png" north | Out-Null
foreach ($page in @("dpi125","dpi150","dpi200","small","narrow","gallery","edge","orient","setup","observation","inspection","export")) {
    & $app --capture $nov "$out/$page.png" $page | Out-Null
}
foreach ($mode in @("effect","toggle-original","toggle-effect","toggle-space","toggle-compare")) {
    & $app --capture "@demo" "$out/$mode.png" $mode | Out-Null
}
python -m native.check_workspace $out
```

Mac 版支持相同的离线命令，程序路径为 `dist/MoonPalette.app/Contents/MacOS/MoonPalette`。以下按钮回归只用内置示例。在已安装测试依赖的环境中运行，检查实际点击后原图、空格预览、处理效果与连续切换对比模式的画面。

```sh
app=dist/MoonPalette.app/Contents/MacOS/MoonPalette
out=$(mktemp -d)
for mode in effect toggle-original toggle-effect toggle-space toggle-compare; do
    "$app" --capture @demo "$out/$mode.png" "$mode"
done
.venv/bin/python -c 'import sys; from pathlib import Path; from native.check_workspace import check_toggle; check_toggle(Path(sys.argv[1]))' "$out"
```

`--verify` 检查恢复前后渲染、损坏蒙版、原片指纹、多盘参数与暂存状态。`--methods` 对各联合方案拟合并检查系数，记录共同采样数、采纳张数和空间校正数。after 为全局步骤的平均验证误差，不能用来比较各局部算法的最终图像质量。`--cases` 遇到血月和无法确认月面的照片时不批准继续。

Seestar 回归使用同一次拍摄的 JPEG 与 Siril TIFF。检查脚本从原片独立选取晨昏线附近亮度为月面峰值 1.6% 至 3.5% 的像素，核对自动 sRGB 解码、蒙版覆盖、预览和全尺寸导出的亮度增益，并逐像素核对蒙版外的天空和水印。

`--capture` 使用隐藏窗口和与日常界面相同的绘制路径。绘图坐标和鼠标坐标按 96 DPI 布局。实际文本、图标和图像按目标显示器像素栅格化。诊断模式可模拟 100%、125%、150% 和 200% 缩放，检查字体边缘和面板尺寸。该测试不能代替真实多显示器或远程桌面验证。

## 实现差异

- 25 个方案保留原标识。原生版用投影月面、共同采样、分块验证、地貌与光谱特征重写了拟合。历史方案与 Python 的逐项回归、视角校正与地理模型有差异。报告可在两端恢复常用调整，跨引擎重新渲染可能不同。
- 自动校色、月缘和遮挡使用独立算法。多盘识别要求有足够可辨认的地貌，合成月面仍可能通过。对地貌匹配较弱的图，请检查蒙版。原生版仅复用整月参数中的全局变换。
- Windows 输入框和系统文件对话框保留系统原生行为。图像 ICC 支持常见矩阵与曲线配置。未签名，尚未通过 Windows 实机验证。

## 基准测试

`--bench 原片 输出前缀 4` 会生成 16 位 PNG、蒙版和计时文本。计时依次包括首张预览、全分辨率渲染与 PNG 编码、两段合计。该诊断沿用早期基准参数，不等同于启用自适应、月缘修复和空间校正的交互工作区。


## 月缘与反相回归

[原生版的地貌配准和颜色基准](CALIBRATION.md) 说明了配准与实测轮廓的分工。使用上文的应用路径和新输出目录，针对原尺寸示例和内置示例运行以下检查。测试覆盖四种修复设置、四种反相设置、预览、局部对比和导出。追加照片测试向原片追加原片自身和示例，检查去重和自动选择。

```powershell
New-Item -ItemType Directory "$out/limb" | Out-Null
& $app --limb moonpalette/data/demo.png "$out/limb" | Out-Null
python -m native.check_limb "$out/limb"
New-Item -ItemType Directory "$out/embedded" | Out-Null
& $app --limb "@demo" "$out/embedded" | Out-Null
& $app --capture "@demo" "$out/negative.png" negative | Out-Null
& $app --capture $nov "$out/append.png" append | Out-Null
```

如果有修复前通过同一诊断导出的结果，可给检查脚本加上 `--before 目录`。色差指标在两个版本都完全不透明的月缘取点，与向内六像素的颜色比较。它仅用于检查示例图的色彩过渡。用 `python -m native.check_negative 旧目录 新目录` 比较同一尺寸的反相结果。脚本测量月缘环带沿圆周方向的亮度二阶差分均方根，真实月面起伏也会影响数值。

## 站心星历、颜色基准与高光回归

发布程序内置 WAC2、CGI、侧光模板和月缘条带，构建时直接读取 native/data。下面复现早期未增益 WAC 对照。先在构建机运行 `bash native/build.sh --loose`，生成仅供替换校准表的本地实验包 `build/native/loose.zip`，解压至 `build/native/test-loose`。单文件发行包忽略外置表。`--geometry-cgi` 使用内置 CGI 槽，试验目录用未增益的 WAC 数据替代该槽。首次使用 `--fetch` 从 NASA PDS 下载约 1.75 GB，缓存齐全后可省略。不要把输出目录指向正式包或源数据。比较脚本使用根目录两晚的 TIFF 和上海示例时间。

```powershell
$out = "results/geometry-run"
$package = "build/native/test-loose/MoonPalette-Native"
python -m tools.build_wac build/wac $package build/wac/experiment --fetch
foreach ($version in "cgi","wac") {
    $exe = if ($version -eq "cgi") { "$package/MoonPalette-Native.exe" } else { "build/wac/experiment/MoonPalette-Native.exe" }
    foreach ($day in "2026-05-31","2026-11-24") {
        $stamp = if ($day -eq "2026-05-31") { "2026-05-31T22:00:00+08:00" } else { "2026-11-24T22:55:00+08:00" }
        $dir = "$out/$version/$day"
        New-Item -ItemType Directory "$dir/timed","$dir/blind" | Out-Null
        & $exe --geometry-cgi "$day.tif" "$dir/timed" $stamp 31.23 121.47 0 | Out-Null
        & $exe --geometry-cgi "$day.tif" "$dir/blind" "-" 31.23 121.47 0 | Out-Null
    }
}
& $app --highlights "$out/ramp-final.png" | Out-Null
& $app --joint-geometry "$out/joint-timed.json" $may "2026-05-31T22:00:00+08:00" 31.23 121.47 0 $nov "2026-11-24T22:55:00+08:00" 31.23 121.47 0 | Out-Null
python -m native.check_geometry $out
```

`--geometry` 自检时区、海拔、星历边界、投影往返、镜像、局部拟合和报告恢复，并导出配准、色度样本和图片。检查脚本会在缺少 reference.json 时计算 Python 对照。若手头有相同配准下原高光算法的输出，可添加 first/日期/timed 与 ramp-before.png。脚本先检查报告和取样是否相同再比较满值像素。

当前标准包对照两套内置基准时，两个版本都指定标准包的 `$exe`。WAC2 使用 `--geometry`，CGI 使用 `--geometry-cgi`。两个命令会检查从另一基准恢复报告后的预览是否完全相同。

## WAC2 实验复现

先运行前一节的普通包与 WAC 对照，准备 build/wac/wac.npz 和两晚的 cgi、wac 结果。以下命令中的目录用于一次新的测试。构建地标需要相邻项目中 NASA 的 ldem_64.tif 和 lroc_color_16bit_srgb_8k.tif。每个对照包单独解压。

```sh
python -m tools.test_phase_atlas ../Moon/kernels build/wac2/phase --prepare
python -m tools.wac_profile build/wac2/release.zip --phase 384
python -m tools.wac_profile build/wac2/gain.zip --profile WAC1 --side 384 --gain 2.18
python -m tools.wac_profile build/wac2/classic.zip --profile CGI2 --side 384 --gain .958
python -m tools.wac_profile build/wac2/fine.zip --side 384 --gain 2.283
python -m tools.wac_profile build/wac2/coarse.zip --side 128 --gain 2.40
```

用前一节的 --geometry 模式处理解压后的程序，将各组结果保存到 results/wac2/组名/日期/timed 或 blind。gain 组只需跑 timed。若基础对照位置不同，给以下脚本指定 --base。

```sh
python -m native.check_wac gain classic release fine coarse
python -m native.check_wac --mode blind classic release fine coarse
python -m native.check_wac_tables
```

用相同 WAC2 包分别在不包含 phase.dat、--phase 384 和 --phase 768 三种情况下执行 --cases build/wac2/phase/tiff，输出至 results/wac2/ph0、ph384、ph768，再运行 `python -m native.check_phase results/wac2 ph0 ph384 ph768`。通过条件是用合成时已知的视角在受光面独立网格上验证位置，重投影中位偏差小于 3 像素。

## 细月牙和相机模拟

先按上面的步骤准备 build/wac/wac.npz。标准包已经包含运行所需的条带。要重新生成，可运行 `python -m tools.build_crescent ../Moon/kernels build/crescent.dat`。以下步骤在新目录生成无拍摄信息的 TIFF。给第二组另加了画面旋转和新视点。每张确认存在月面的图，程序分别按默认 WAC2 和切换到 CGI 后的结果导出 16 位 PNG 与 JSON。

```powershell
foreach ($batch in "full","holdout") {
    $inputs = "build/new-grid/$batch"
    $dest = "results/new-grid/$batch"
    $extra = @()
    if ($batch -eq "holdout") { $extra = @("--holdout") }
    python -m tools.simulate_devices ../Moon/kernels $inputs @extra
    New-Item -ItemType Directory -Force $dest | Out-Null
    & $app --color-cases "$inputs/frames" $dest | Out-Null
    python -m native.check_cameras $dest --inputs $inputs --color
}
New-Item -ItemType Directory results/new-grid/fake | Out-Null
& $app --cases build/new-grid/full/negatives results/new-grid/fake | Out-Null
```

核对 measurements.csv 和 consistency.csv。几何误差取可见受光区的重投影中位数，低于 3 原图像素才算通过。色差用线性输出的 ln(R/G) 与 ln(B/G) 除以默认增强倍数 6，对照模拟注入值，至少有 30 点才计分。每对至少有 50 个相同有效位置，relative 为该对差异中位数除以两图色彩幅度均值。汇总时对照片或配对取中位数。模拟表与内置表有共同来源，不能据此检验绝对真色。


## 配色回归

用 `--appearance` 导出实际默认成片，用 `--geometry` 固定 WAC2 标准色，用 `--geometry-cgi` 检查切换后的原 CGI 默认成片。三者参数与星历回归相同，结果分别放在 `<root>/classic`、`<root>/wac2`、`<root>/cgi` 下的日期及 blind、timed 子目录。运行 `python -m native.check_appearance <root> --baseline <旧版结果目录>`，确认配色前后的月面采样点、拟合矩阵、光谱模型、透明度、满值像素统计与亮度，以及旧版标准色和 CGI 的输出。没有旧版结果时可省略 --baseline。每隔四个像素采样，选标准色与 CGI 的 sRGB 通道均在 0.19 至 0.96 之间的点，比较与 CGI 成片的 ΔE76 中位数与第 90 百分位数。这两张照片参与了配色选择。用于校色准确性测试的 --color-cases 固定标准色。


## Mac 本机对照服务

在装有项目 .venv 的 Mac 上执行 `bash native/build-local.sh`，然后运行 `bash native/启动本机服务.command`。也可直接双击启动脚本。浏览器打开 [高光对照](http://127.0.0.1:8918/) 或 [Python 工作区](http://127.0.0.1:8918/studio)。本地测试命令为 `.venv/bin/python -B -m native.check_local`。终端前台运行时按 Ctrl+C 停止。若通过 launchctl submit 启动，执行 `launchctl remove local.moonpalette.preview` 停止。

- 服务只监听本机回环地址。新对照页通过 Python 标准库调用原生 C++ 渲染进程，临时上传文件在请求结束时清理。多月盘在对照页统一调整，复杂工作流可进入 Python 工作区。
- 构建时从 Git 取出 v1.1.0 的原始 Python 包到 build/local/v110，仅用于左侧旧版预览。首次构建需要本地历史中的 5ca5ebd 和命令行开发工具。缺少工具或依赖时构建脚本会下载。原生渲染器使用本机编译的 OpenCV 和项目离线数据。
- 对照页的正片默认试用 100% 自动拉伸、高光压缩 0、亮区层次 100 和通道保护。拉伸百分比按对数增益插值，0% 关闭，100% 与原版一致。中间值通过 16 点主曲线近似，处理报告可保留曲线。负片继续使用原有的拉伸开关。高光压缩仍可独立选择 0、16、60 等数值。试调仅影响右侧结果。左侧沿用对应版本的默认基准、配色、自动拉伸与饱和度，共享输入曲线、反相、选区范围和仅后期选项。Windows 使用相同的平衡算法，默认目标中值为 135。
- `.venv/bin/python -B -m native.display_check` 生成 `results/highlight/windows/MoonPalette-SDR.html`，可单独复制到其他设备离线比较。亮坑统计固定取 768 × 744 示例的 [221,413) × [92,284) 区域。`detail_rms` 为灰度与 σ=1.5 像素的高斯平滑结果之差的均方根近似值（残差标准差），会受噪声影响。
- `.venv/bin/python -B -m native.check_relief` 在同一曝光下核对示例和两晚原片，生成 `results/highlight/relief/MoonPalette-Detail.html`。页面只包含已渲染的 PNG，便于跨机器离线查看。亮区层次使用局部亮度均值和拉伸前后的亮度残差，仅对不透明的明亮月面生效。通道保护保持线性 Y，在色彩通道接近上限时减弱色度。反相负片和仅后期模式跳过这两个选项。
- 亮区层次和通道保护使用报告 editor 中的 highlight_relief 和 highlight_guard 保存。旧版程序会忽略这两个字段，仍可读取其他参数。
- 本机正片对照页默认开启月面明度平衡，参考中值 126，可切换明亮 140 或深调 114。灰线和蓝线分别对应右图平衡前后的分布，统计范围限于蒙版完全不透明的月面。按 sRGB 解码后计算线性亮度 Y，再编码到 0–255。中位数、75% 和 90% 分位数共同决定主曲线的下调幅度。参考值用于调整观感，不能视为测光标定。负片、仅后期、关闭拉伸或有效样本少于 512 像素时跳过调整。报告保存合并后的主曲线。
- 执行 `.venv/bin/python -B -m native.check_balance` 核对示例、5 月和 11 月原片的全分辨率 16 位输出、蒙版外区域、暗部和报告，生成 `results/highlight/balance/MoonPalette-Histogram.html` 供 Windows 离线查看。局部放大时直方图仍按整个月面统计。
