# MoonPalette 桌面版同步发布

- Windows 和 macOS 使用同一版本号、同一份 C++ 工作区、处理引擎、校准数据和报告格式。当前测试阶段只编译和验证 macOS，Windows 保留同步源码，待用户要求或正式发布时再构建并验证两端。系统窗口、绘制和文件对话框适配按平台实现。
- 每次完成 macOS 编译后，校验并试运行本次构建的 `dist/MoonPalette.app`，在回复中提供可直接双击测试的应用绝对路径链接，注明版本号。通用 ZIP 留作分发。
- 修改版本时同步更新 `moonpalette/__init__.py`、`pyproject.toml`、`native/preview.txt` 和构建说明。保留已发布版本的有效下载链接，待新附件上线后更新。
- 用户要求上传 GitHub 时，同步上传每个平台对应版本的可编译源码分支。从干净的 `main` 运行 `.venv/bin/python -m tools.release_desktop build` 和 `check`。使用 `.venv/bin/python -m tools.release_desktop push` 一起推送 `main`、`vX.Y.Z`、`build/windows/vX.Y.Z` 与 `build/macos/vX.Y.Z`。保留旧版本分支。
- 发布 GitHub Release 时，将同一版本的 Windows EXE、macOS 通用 ZIP、SHA-256 清单和构建记录作为附件一起发布。个人照片、含位置的报告、测试结果、工具链和构建目录不进 Git。
- 本地开发和测试无需推送。操作流程见 [native/BUILD.md](native/BUILD.md)。
- IR685+ 单滤镜素材不能作为可见光 RGB 校色、增色或色差修正的调参和验收依据。测试素材只读，预留的黑白多波段目录待用户要求开发时再使用。
