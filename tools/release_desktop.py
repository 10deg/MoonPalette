"""Build a matched desktop release locally. Only the explicit push command contacts the remote."""

import argparse
import json
import os
import subprocess

from tools import package_macos, package_windows
from tools.native_release import MACOS, ROOT, VERSION, WINDOWS

TAG = f"v{VERSION}"
BRANCHES = (f"build/windows/{TAG}", f"build/macos/{TAG}")
MANIFEST = f"MoonPalette-{VERSION}-release.json"
CHECKSUMS = f"MoonPalette-{VERSION}-SHA256.txt"


def git(*args, stdin=None):
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, input=stdin, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def source():
    if git("branch", "--show-current") != "main" or git("status", "--porcelain", "-uall"):
        raise ValueError("请从已提交且工作区干净的 main 分支制作双平台发行包")
    return git("rev-parse", "HEAD")


def check_versions():
    metadata = (ROOT / "pyproject.toml").read_text(encoding="utf8").splitlines()
    notes = (ROOT / "native/preview.txt").read_text(encoding="utf8")
    if f'version = "{VERSION}"' not in metadata or not all(x in notes for x in (WINDOWS, MACOS)):
        raise ValueError("项目版本号和两端的使用说明不匹配")


def check_resources(exe, data):
    image = exe.read_bytes()
    assets = {p.name for p in data.iterdir()}
    names = {
        "lroc.dat",
        "wac.dat",
        "phase.dat",
        "crescent.dat",
        "geometry.dat",
        "sun.dat",
        "clem.dat",
        "demo.png",
        "symbols.png",
        "logo.png",
    }
    if assets != names | {"notices.txt"}:
        raise ValueError("Mac 应用内置文件清单不匹配")
    for name in sorted(names):
        content = (data / name).read_bytes()
        if not content or content not in image:
            raise ValueError(f"双平台内置资源不一致 {name}")


def manifest(commit):
    check_versions()
    dist = ROOT / "dist"
    app = dist / package_macos.APP
    hashes = {
        WINDOWS: package_windows.verify(dist / WINDOWS),
        MACOS: package_macos.verify(app, dist / MACOS),
    }
    check_resources(dist / WINDOWS, app / package_macos.DATA)
    return {"version": VERSION, "commit": commit, "branches": list(BRANCHES), "sha256": hashes}


def checksums(record):
    return "".join(f"{digest}  {name}\n" for name, digest in record["sha256"].items())


def refs():
    return ["refs/heads/" + name for name in BRANCHES] + ["refs/tags/" + TAG]


def ref_commands(commit, create):
    # Reject conflicts before replacing a previous build or writing any refs.
    commands = [f"verify refs/heads/main {commit}"]
    for ref in refs():
        existing = git("for-each-ref", "--format=%(objectname)", ref)
        if existing == commit:
            commands.append(f"verify {ref} {commit}")
        elif not existing and create:
            commands.append(f"create {ref} {commit}")
        else:
            raise ValueError(f"本地版本引用缺失或指向其他提交 {ref}")
    return commands


def local_refs(commit, create):
    commands = ref_commands(commit, create)
    if create:
        git("update-ref", "--stdin", stdin="\n".join(commands) + "\n")


def build(commit):
    check_versions()
    ref_commands(commit, create=True)
    for script in ("native/build.sh", "native/build-macos.sh"):
        subprocess.run(["bash", script], cwd=ROOT, check=True, env=dict(os.environ, MP_REBUILD="1"))
    record = manifest(commit)
    if source() != commit:
        raise ValueError("构建期间源代码已变化")
    dist = ROOT / "dist"
    (dist / MANIFEST).write_text(json.dumps(record, indent=2) + "\n", encoding="utf8")
    (dist / CHECKSUMS).write_text(checksums(record), encoding="utf8")
    local_refs(commit, create=True)


def check(commit):
    dist = ROOT / "dist"
    record = manifest(commit)
    if record != json.loads((dist / MANIFEST).read_text(encoding="utf8")) or (
        dist / CHECKSUMS
    ).read_text(encoding="utf8") != checksums(record):
        raise ValueError("源码或构建产物与发布记录不匹配，请重新构建")
    local_refs(commit, create=False)


def push(commit):
    check(commit)
    remote = git("ls-remote", "--refs", "origin", *refs())
    for line in remote.splitlines():
        oid, ref = line.split()
        if oid != commit:
            raise ValueError(f"远端已有不同的版本，停止推送 {ref}")
    if source() != commit:
        raise ValueError("验证期间源代码已变化")
    # Explicit refspecs keep unrelated branches, tags and local files private.
    targets = ["refs/heads/main", *refs()]
    git("push", "--atomic", "--no-follow-tags", "origin", *(f"{commit}:{ref}" for ref in targets))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "check", "push"])
    args = parser.parse_args()
    commit = source()
    {"build": build, "check": check, "push": push}[args.action](commit)
    print(TAG, commit, *BRANCHES, sep="\n")
    print(WINDOWS, MACOS, CHECKSUMS, MANIFEST, sep="\n")


if __name__ == "__main__":
    main()
