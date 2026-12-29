"""Fetch pinned resources and build private runtimes after plan approval."""

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

LOCK = json.loads(Path(__file__).with_name("components.json").read_bytes())
FILES = LOCK["files"]
EXE = ".exe" if os.name == "nt" else ""
PY = "Scripts/python.exe" if EXE else "bin/python"


def verify(path, record):
    if not path.is_file() or path.stat().st_size != record[2]:
        raise ValueError(f"Unexpected file size · {path}")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != record[1]:
            raise ValueError(f"SHA-256 · {path}")


def acquire(target, record, opener=urllib.request.urlopen):
    url, _, size = record
    if target.is_symlink():
        raise ValueError(str(target))
    if target.exists():
        verify(target, record)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        temp = Path(work) / "download"
        print("↓", target.name, flush=True)
        total = 0
        with opener(url, timeout=120) as source, temp.open("xb") as out:
            while block := source.read(1024 * 1024):
                total += len(block)
                if total > size:
                    raise ValueError(f"Download too large · {target}")
                out.write(block)
        verify(temp, record)
        os.link(temp, target)


def checked(*argv, cwd=None):
    subprocess.run(
        [str(arg) for arg in argv], cwd=cwd, check=True, stdin=subprocess.DEVNULL
    )


def checkout(key, path):
    repo, rev = LOCK["repos"][key]
    if path.exists():
        head = subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
        ).strip()
        if head != rev or path.is_symlink():
            raise ValueError(f"Existing checkout differs · {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        root = Path(work) / "repo"
        checked("git", "init", "-q", root)
        checked(
            "git",
            "fetch",
            "--depth=1",
            "https://github.com/" + repo + ".git",
            rev,
            cwd=root,
        )
        checked("git", "checkout", "--detach", "FETCH_HEAD", cwd=root)
        if key in {"sd", "zonos", "cosy"}:
            targets = ["servers/ggml/ggml"] if key == "zonos" else []
            checked(
                "git",
                "submodule",
                "update",
                "--init",
                "--recursive",
                *targets,
                cwd=root,
            )
        root.rename(path)


def build(root, target):
    out = root / "build"
    checked("cmake", "-S", root, "-B", out, "-DCMAKE_BUILD_TYPE=Release")
    checked(
        "cmake",
        "--build",
        out,
        "--config",
        "Release",
        "--target",
        target,
        "--parallel",
        "2",
    )
    binary = next((p for p in out.rglob(target + EXE) if p.is_file()), None)
    if not binary:
        raise ValueError(f"Missing {target}")
    return binary


def environment(path, requirements, version):
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("uv")
    checked(uv, "venv", "--python", version, "--allow-existing", path)
    for file in requirements:
        if not file.is_file():
            raise ValueError(str(file))
        checked(
            uv, "pip", "install", "--python", path / PY, "-r", file, cwd=file.parent
        )
    return path / PY


def ace_archive():
    arch = platform.machine().lower()
    tag = {
        ("darwin", "arm64"): "darwin-arm64.tar.gz",
        ("linux", "x86_64"): "linux-x86_64.tar.gz",
        ("win32", "amd64"): "windows-amd64.zip",
        ("win32", "x86_64"): "windows-amd64.zip",
    }.get((sys.platform, arch))
    if not tag:
        raise ValueError("ACE-Music · unsupported platform")
    return "acemusic-" + tag


def ace_binary(root):
    name = ace_archive()
    archive = root / name
    acquire(archive, FILES["ace"][name])
    exe = "acemusic" + EXE
    opener = zipfile.ZipFile if EXE else tarfile.open
    with opener(archive) as box:
        matches = [
            n
            for n in (box.namelist() if EXE else box.getnames())
            if Path(n).name == exe
        ]
        if len(matches) != 1:
            raise ValueError(name)
        source = box.open(matches[0]) if EXE else box.extractfile(matches[0])
        if not source:
            raise ValueError(name)
        with source, tempfile.TemporaryDirectory(dir=root) as work:
            path = Path(work) / exe
            with path.open("xb") as out:
                shutil.copyfileobj(source, out)
            path.chmod(0o755)
            path.replace(root / exe)
    return root / exe
