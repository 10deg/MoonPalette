"""Windows releases contain a standalone, versioned x64 executable."""

import struct
import sys

import pytest

from tools import package_windows as win


def test_single_exe(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    monkeypatch.setattr(win, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["package_windows"])

    def build(cmd, cwd, check):
        assert cmd == ["bash", "native/build.sh"] and cwd == tmp_path and check
        dist.mkdir()
        data = bytearray(128)
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 60, 64)
        data[64:70] = b"PE\0\0\x64\x86"
        struct.pack_into("<H", data, 88, 0x20B)
        (dist / win.FILENAME).write_bytes(data + win.FILENAME.encode("utf-16le"))

    monkeypatch.setattr(win.subprocess, "run", build)
    win.main()
    assert list(dist.iterdir()) == [dist / f"MoonPalette-{win.VERSION}-Windows-x64.exe"]


@pytest.mark.parametrize("data", [b"PK\x03\x04", b"MZ" + bytes(64)])
def test_reject_invalid_release(tmp_path, data):
    exe = tmp_path / win.FILENAME
    exe.write_bytes(data)
    with pytest.raises(ValueError):
        win.verify(exe)


def test_release_version():
    assert f'version = "{win.VERSION}"' in (win.ROOT / "pyproject.toml").read_text()
    assert win.FILENAME in (win.ROOT / "native/preview.txt").read_text()
