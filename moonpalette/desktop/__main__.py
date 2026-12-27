"""Native entry point. Desktop startup needs no listening socket."""

import os
import sys
import traceback
from pathlib import Path

from .. import APP_NAME, __version__


def main():
    if sys.platform == "win32" and os.environ.get("MOONPALETTE_DESKTOP_DATA"):
        site = Path(sys.executable).parent / "Lib" / "site-packages"
        # Keep the search handles alive while Qt loads platform and image plugins.
        _dll_paths = [
            os.add_dll_directory(str(site / package)) for package in ("shiboken6", "PySide6")
        ]
    from PySide6.QtWidgets import QApplication

    from ..assets import check_desktop_assets
    from .ui import theme
    from .window import Window

    check_desktop_assets()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(APP_NAME)
    app.setApplicationVersion(__version__)
    theme(app)
    window = Window()
    window.show()
    if len(sys.argv) > 1:
        window.open_files([Path(p) for p in sys.argv[1:] if Path(p).is_file()])
    return app.exec()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        if sys.platform == "win32" and os.environ.get("MOONPALETTE_DESKTOP_DATA"):
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                "请确认完整解压程序和数据。\n" + traceback.format_exc()[-1200:],
                f"{APP_NAME} · 启动失败",
                16,
            )
        else:
            raise
