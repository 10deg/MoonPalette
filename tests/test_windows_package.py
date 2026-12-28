"""The public Windows build produces a single portable ZIP."""

import sys
from zipfile import ZipFile

import pytest

from tools import package_windows as win


def test_portable_only(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    monkeypatch.setattr(win, "ROOT", tmp_path)
    monkeypatch.setattr(win, "build_launcher", lambda out: out.write_bytes(b"launcher"))
    monkeypatch.setattr(
        win, "verified_runtime", lambda path: [("runtime/pythonw.exe", b"py", "py")]
    )
    monkeypatch.setattr(win, "application_files", lambda: [("runtime/moonpalette/core.py", b"app")])
    monkeypatch.setattr(sys, "argv", ["package_windows", "--runtime-zip", "runtime.zip"])
    win.main()
    output = dist / f"MoonPalette-{win.VERSION}-Windows-x64.zip"
    assert list(dist.iterdir()) == [output]
    with ZipFile(output) as z:
        assert z.read("MoonPalette/MoonPalette.exe") == b"launcher"
        assert z.read("MoonPalette/app/runtime/pythonw.exe") == b"py"
        assert z.read("MoonPalette/app/runtime/moonpalette/core.py") == b"app"
        for name in win.ASSETS.values():
            assert z.getinfo(f"MoonPalette/data/{name}").file_size > 0


@pytest.mark.parametrize("suffix", [".exe", ".7z"])
def test_reject_non_zip_output(tmp_path, monkeypatch, suffix):
    out = tmp_path / f"MoonPalette{suffix}"
    monkeypatch.setattr(sys, "argv", ["package_windows", "--out", str(out)])
    with pytest.raises(SystemExit) as error:
        win.main()
    assert error.value.code == 2
    assert not out.exists()
