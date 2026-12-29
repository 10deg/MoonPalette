"""Use temporary local Git repositories. No network or platform SDK is required."""

import json

import pytest

from tools import package_macos as mac
from tools import release_desktop as release


def test_shared_versions():
    release.check_versions()
    info = mac.metadata()
    assert info["CFBundleShortVersionString"] == info["CFBundleVersion"] == release.VERSION
    assert release.MACOS == f"MoonPalette-{release.VERSION}-macOS-universal.zip"
    assert release.BRANCHES == (
        f"build/windows/v{release.VERSION}",
        f"build/macos/v{release.VERSION}",
    )


def test_detect_mismatched_atlas(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    names = ["lroc", "wac", "phase", "crescent", "geometry", "sun", "clem"]
    for name in [f"{n}.dat" for n in names] + ["demo.png", "symbols.png", "logo.png"]:
        (data / name).write_bytes(name.encode())
    exe = tmp_path / "app.exe"
    exe.write_bytes(b"|".join(p.read_bytes() for p in data.iterdir()))
    (data / "notices.txt").write_text("macOS")
    release.check_resources(exe, data)
    (data / "wac.dat").write_bytes(b"outdated")
    with pytest.raises(ValueError, match="wac.dat"):
        release.check_resources(exe, data)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "work"
    root.mkdir()
    monkeypatch.setattr(release, "ROOT", root)
    git = release.git
    git("init", "--quiet", "--initial-branch=main")
    git("config", "user.email", "test@example.invalid")
    git("config", "user.name", "Desktop release test")
    git("config", "commit.gpgsign", "false")
    git("init", "--bare", "--quiet", str(tmp_path / "remote.git"))
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    (root / ".gitignore").write_text("/dist/\n")
    git("add", ".gitignore")
    git("commit", "--quiet", "-m", "initial")
    (root / "dist").mkdir()
    monkeypatch.setattr(
        release, "manifest", lambda oid: {"commit": oid, "sha256": {"app.exe": "a", "app.zip": "b"}}
    )
    return root


def test_both_sources_are_published_together(repo):
    git = release.git
    oid = release.source()
    release.local_refs(oid, create=True)
    release.local_refs(oid, create=True)
    assert not git("ls-remote", "--refs", "origin")
    record = release.manifest(oid)
    (repo / "dist" / release.MANIFEST).write_text(json.dumps(record))
    sums = repo / "dist" / release.CHECKSUMS
    sums.write_text("incomplete")
    with pytest.raises(ValueError, match="发布记录"):
        release.push(oid)
    assert not git("ls-remote", "--refs", "origin")
    sums.write_text(release.checksums(record))
    release.push(oid)
    assert set(git("ls-remote", "--refs", "origin").splitlines()) == {
        f"{oid}\t{ref}" for ref in ["refs/heads/main", *release.refs()]
    }


def test_release_refuses_dirty_source_and_moved_branches(repo):
    git = release.git
    old = release.source()
    (repo / "new.txt").write_text("local edits")
    with pytest.raises(ValueError, match="main"):
        release.source()
    git("add", "new.txt")
    git("commit", "--quiet", "-m", "changed")
    git("branch", release.BRANCHES[1], old)
    with pytest.raises(ValueError, match="其他提交"):
        release.local_refs(release.source(), create=True)
    assert not git("branch", "--list", release.BRANCHES[0])
    assert git("rev-parse", release.BRANCHES[1]) == old
    assert not git("tag", "--list")


def test_remote_branch_is_never_retargeted(repo, monkeypatch):
    git = release.git
    old = release.source()
    remote_branch = release.refs()[0]
    git("push", "--quiet", "origin", f"{old}:{remote_branch}")
    git("commit", "--allow-empty", "--quiet", "-m", "second")
    monkeypatch.setattr(release, "check", lambda oid: None)
    with pytest.raises(ValueError, match="远端"):
        release.push(release.source())
    assert git("ls-remote", "--refs", "origin") == f"{old}\t{remote_branch}"
