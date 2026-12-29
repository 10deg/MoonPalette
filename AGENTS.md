# MoonPalette 桌面版同步发布

- Windows 和 macOS 使用同一版本号、同一份 C++ 工作区、处理引擎、校准数据和报告格式。共用功能和修复在两端一起验证。系统窗口、绘制和文件对话框适配按平台实现。
- 修改版本时同步更新 `moonpalette/__init__.py`、`pyproject.toml`、`native/preview.txt` 和构建说明。保留已发布版本的有效下载链接，待新附件上线后更新。
- 用户要求上传 GitHub 时，同步上传每个平台对应版本的可编译源码分支。从干净的 `main` 运行 `.venv/bin/python -m tools.release_desktop build` 和 `check`。使用 `.venv/bin/python -m tools.release_desktop push` 一起推送 `main`、`vX.Y.Z`、`build/windows/vX.Y.Z` 与 `build/macos/vX.Y.Z`。保留旧版本分支。
- 发布 GitHub Release 时，将同一版本的 Windows EXE、macOS 通用 ZIP、SHA-256 清单和构建记录作为附件一起发布。个人照片、含位置的报告、测试结果、工具链和构建目录不进 Git。
- 本地开发和测试无需推送。操作流程见 [native/BUILD.md](native/BUILD.md)。
