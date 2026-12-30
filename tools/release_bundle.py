"""Build deterministic source and module archives from a tested, clean export."""

import argparse
import gzip
import hashlib
import re
import sys
import tarfile
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __name__ == "__main__":
    sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from ely.install import VOICE_FILES, install
from tools.package_modules import build_catalog

DIRECTORIES = frozenset(
    [".github", "desktop", "distribution", "docs", "bundled_skills", "gamesmith", "locales", "modules", "native", "plugins", "resources", "scripts", "src", "tests", "tools"]
)
ROOT_FILES = frozenset(
    [".gitignore", "ABOUT.md", "LICENSE", "RELEASE.md", "README.md", "README.ja.md", "README.zh.md", "README.ru.md", "SOUL.md", "install.ps1", "install.py", "install.sh", "pyproject.toml"]
)
SUFFIXES = frozenset(
    [".md", ".ps1", ".py", ".sh", ".toml", ".lock", ".json", ".mjs", ".ini", ".txt", ".rs", ".ttf", ".cjs", ".dsp", ".lib", ".css", ".js", ".html", ".woff2", ".png", ".LICENSE", ".svg", ".orig", ".slint", ".tsv", ".yml"]
)
COMIC_GUIDES = {Path(f"docs/elysium-comics.{lang}.pdf") for lang in ("en", "ru", "ja", "zh")}
LOCAL = re.compile(rb"/(?:home|mnt|Users)/|[a-z]:[\\/]+Users[\\/]+", re.I)
SECRET = re.compile(
    rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\b\d{8,12}:[\w-]{32,}|\bgh[pour]_[a-zA-Z0-9]{27,}"
    rb"|\bsk-[a-zA-Z0-9_-]{22,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgithub_pat_\w{22,}",
    re.I,
)


def check_content(data, label):
    if LOCAL.search(data) or SECRET.search(data):
        raise ValueError(f"Local path or possible credential in {label}")


def check_binary(path):
    data = path.read_bytes()
    if not data.startswith(
        (b"\x7fELF", b"MZ", b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe")
    ):
        raise ValueError("Expected an ELF, PE or Mach-O executable")
    check_content(data, path.name)
    for match in re.finditer(rb"(?:[ -~]\x00){5,}", data):
        check_content(match[0][::2], path.name)
    for match in re.finditer(rb"(?:\x00[ -~]){5,}", data):
        check_content(match[0][1::2], path.name)


def inventory(root):
    files = []
    seen = set()
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_symlink():
            raise ValueError(f"Link in export: {rel}")
        if rel.parts[0] not in DIRECTORIES and rel.as_posix() not in ROOT_FILES:
            raise ValueError(f"Unexpected entry in export: {rel}")
        if {
            "target",
            ".env",
            ".git",
            ".work",
            "__pycache__",
            "ely.toml",
            "history",
            "build",
        }.intersection(rel.parts):
            raise ValueError(f"Local state in export: {rel}")
        if path.is_dir():
            continue
        if not path.is_file() or (
            path.name not in {"LICENSE", ".gitignore"} and path.suffix not in SUFFIXES
            and rel not in COMIC_GUIDES
            and not (rel.parts[:2] == ("plugins", "tts") and Path(*rel.parts[2:]).as_posix() in VOICE_FILES)
            and rel.as_posix() not in {
                "resources/eliza/avatar/eliza.vrm",
                "gamesmith/overlay/gamesmith.gd",
                "gamesmith/overlay/gamesmith.rpy",
                "docs/branding/social-preview.jpg",
            }
        ):
            raise ValueError(f"Unexpected file type: {rel}")
        key = rel.as_posix().casefold()
        if (
            key in seen
            or "\\" in key
            or ":" in key
            or any(not x.isprintable() for x in rel.parts)
        ):
            raise ValueError(f"Ambiguous archive path: {rel}")
        seen.add(key)
        data = path.read_bytes()
        check_content(data, rel)
        if rel in COMIC_GUIDES and not (
            data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")
        ):
            raise ValueError(f"Invalid PDF: {rel}")
        files.append(rel)
    if not (ROOT_FILES | DIRECTORIES).issubset({p.parts[0] for p in files}):
        raise ValueError("Incomplete export")
    return files


def source_archive(path, files):
    with (
        path.open("xb") as raw,
        gzip.GzipFile(
            filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=6
        ) as compressed,tarfile.open(fileobj=compressed, mode="w|") as archive
    ):
        for rel in files:
            info = tarfile.TarInfo("elysium-public/" + rel.as_posix())
            info.mode = 0o755 if rel.suffix == ".sh" else 0o644
            info.size = (ROOT / rel).stat().st_size
            with (ROOT / rel).open("rb") as stream:
                archive.addfile(info, stream)
    with tarfile.open(path, "r|gz") as archive:
        for rel, member in zip(files, archive, strict=True):
            if (
                member.name != "elysium-public/" + rel.as_posix()
                or not member.isfile()
                or archive.extractfile(member).read() != (ROOT / rel).read_bytes()
            ):
                raise ValueError(f"Source mismatch: {rel}")


def bundle(output, binary=None):
    if output.resolve().is_relative_to(ROOT) or output.exists() or output.is_symlink():
        raise ValueError("Choose a new output directory outside the source export")
    files = inventory(ROOT)
    if binary:
        check_binary(binary)
    modules = sorted(
        p.parent.name
        for p in files
        if p.name == "plugin.toml" and p.parts[0] in {"plugins", "modules"}
    )
    if not modules or len(modules) != len(set(modules)):
        raise ValueError("Missing or duplicate plugin names")
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "bundle"
        stage.mkdir()
        source_archive(stage / "elysium-public-source.tar.gz", files)
        catalog = stage / "catalog"
        entries = build_catalog(modules, catalog, True)
        for name, info in entries.items():
            install(
                catalog / (name + ".zip"), info["sha256"], Path(tmp) / "verification", locale="ru"
            )
        zip_path = stage / "elysium-modules.zip"
        with ZipFile(zip_path, "x") as archive:
            for path in sorted(catalog.iterdir()):
                archive.writestr(
                    ZipInfo("catalog/" + path.name),
                    path.read_bytes(),
                    compress_type=ZIP_DEFLATED,
                )
        with ZipFile(zip_path) as archive:
            if (
                archive.testzip() is not None
                or len(archive.namelist()) != len(entries) + 3
            ):
                raise ValueError("Module bundle mismatch")
        if binary:
            name = (
                "elysium-desktop.exe"
                if binary.suffix.lower() == ".exe"
                else "elysium-desktop"
            )
            (stage / name).write_bytes(binary.read_bytes())
            (stage / name).chmod(0o755)
            check_binary(stage / name)
        sums = [
            hashlib.sha256(p.read_bytes()).hexdigest()
            + "  "
            + p.relative_to(stage).as_posix()
            + "\n"
            for p in sorted(stage.rglob("*"))
            if p.is_file()
        ]
        (stage / "SHA256SUMS").write_text("".join(sums), encoding="utf8", newline="\n")
        stage.rename(output)
    print(f"Verified {len(files)} source files and {len(entries)} modules")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    bundle(args.output, args.binary)
