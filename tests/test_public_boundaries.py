"""Release checks operate on distributable files, including staged additions."""

import re
import subprocess
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

import pytest

from tools.package_modules import package

ROOT = Path(__file__).resolve().parents[1]
BINARY_HEADERS = {
    **{f"docs/elysium-comics.{lang}.pdf": b"%PDF-" for lang in ("en", "ru", "ja", "zh")},
    "resources/eliza/avatar/eliza.vrm": b"glTF\x02\0\0\0",
    "plugins/tts/voices/eliza-anime/anime_5_studio_24k.wav": b"RIFF",
    "plugins/tts/voices/zonos/eliza-studio.embedding.npy": b"\x93NUMPY",
    "plugins/tts/voices/zonos/eliza-studio.codes.npy": b"\x93NUMPY",
}
PRIVATE = re.compile(
    r"(?:/(?:home|mnt|Users)/|[A-Z]:[\\/]+Users[\\/]+|-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"
    r"|\b\d{8,12}:[\w-]{32,}|\bgh[pour]_[a-zA-Z0-9]{27,}|\bsk-[a-zA-Z0-9_-]{22,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b|\bgithub_pat_\w{22,})",
    re.IGNORECASE,
)
REMOVED = re.compile(r"domains[./\\]+(?:adul[t]|kin[k]s?)\b", re.IGNORECASE)


def source_files():
    if (ROOT / ".git").exists():
        names = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
        ).decode("utf-8")
        return [ROOT / name for name in names.split("\0") if name]
    ignored = {
        ".work",
        ".venv",
        ".pytest_cache",
        ".ruff_cache",
        "__pycache__",
        "build",
        "dist",
        "target",
    }
    return [
        path
        for path in ROOT.rglob("*")
        if path.is_file() and ignored.isdisjoint(path.relative_to(ROOT).parts)
    ]


def test_public_sources():
    paths = source_files()
    assert ROOT / "install.py" in paths
    forbidden = {
        "output",
        "history",
        ".runs",
        ".env",
        "ely.toml",
        "__pycache__",
        "target",
        ".work",
    }
    for path in paths:
        rel = path.relative_to(ROOT)
        assert path.is_file() and not path.is_symlink(), rel
        assert forbidden.isdisjoint(rel.parts), rel
        assert path.suffix not in {
            ".db",
            ".sqlite",
            ".pyc",
            ".gguf",
            ".pem",
            ".safetensors",
        }, rel
        assert not REMOVED.search(rel.as_posix()), rel
        if path.suffix == ".woff2":
            assert path.read_bytes().startswith(b"wOF2")
            continue
        if rel.as_posix() == "docs/branding/social-preview.jpg":
            data = path.read_bytes()
            assert data.startswith(b"\xff\xd8\xff") and data.endswith(b"\xff\xd9"), rel
            continue
        if path.suffix in {".png", ".ttf"}:
            continue
        if header := BINARY_HEADERS.get(rel.as_posix()):
            data = path.read_bytes()
            assert data.startswith(header), rel
            # Keep ASCII paths and credentials visible to the same checks below.
            content = data.decode("latin-1")
        else:
            content = path.read_text(encoding="utf-8")
        assert not PRIVATE.search(content), rel
        assert not REMOVED.search(content), rel


@pytest.mark.parametrize("lang", ["", ".ru", ".ja", ".zh"])
def test_readme_assets_and_links(lang):
    text = (ROOT / f"README{lang}.md").read_text(encoding="utf-8")
    assets = {
        path.relative_to(ROOT).as_posix() for path in (ROOT / "docs/assets").iterdir()
    }
    links = set(re.findall(r'\]\(([^)]+)\)|(?:href|src)="([^"]+)"', text))
    targets = {md or html for md, html in links}
    assert assets <= targets and "docs/assets/banner-elysium.png" in assets
    assert f"docs/elysium-comics{lang or '.en'}.pdf" in targets
    for url in targets:
        if url.startswith("https://"):
            continue
        dest = (ROOT / url.split("#")[0]).resolve()
        assert dest.is_relative_to(ROOT) and dest.exists(), url
        if dest.suffix in {".png", ".svg"}:
            assert url in assets


def test_graphics():
    for path in (ROOT / "docs/assets").iterdir():
        if path.suffix == ".svg":
            assert ET.parse(path).getroot().tag == "{http://www.w3.org/2000/svg}svg"
        else:
            with path.open("rb") as stream:
                assert stream.read(8) == b"\x89PNG\r\n\x1a\n"
                stream.seek(-8, 2)
                assert stream.read(4) == b"IEND"


def test_manifest_packages(tmp_path):
    graph = tomllib.loads(
        (ROOT / "distribution/modules.toml").read_text(encoding="utf-8")
    )["modules"]
    manifests = [
        *(ROOT / "plugins").glob("*/plugin.toml"),
        *(ROOT / "modules").glob("*/*/plugin.toml"),
    ]
    names = {path.parent.name for path in manifests}
    keys = graph.keys() - {
        "core",
        "web",
        "desktop",
        "workstation",
        "miniapp",
        "telegram",
        "discord",
        "matrix",
        "vcsl",
    }
    assert names == {graph[k].get("plugin", k) for k in keys}
    assert len(names) == len(keys)
    for name in sorted(names):
        with ZipFile(package(name, tmp_path)) as archive:
            assert archive.testzip() is None
            for item in archive.namelist():
                if item.endswith(".py"):
                    compile(archive.read(item), item, "exec")


def test_bundle_detects_paths_in_narrow_and_wide_binaries(tmp_path):
    from tools.release_bundle import check_binary

    binary = tmp_path / "native"
    binary.write_bytes(b"\x7fELF\x00/src/elysium/app.rs")
    check_binary(binary)
    binary.write_bytes(
        b"MZ"
        + b"0123456789"
        + bytes(3)
        + b":"
        + bytes(2)
        + b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    )
    check_binary(binary)
    for encoding in ("utf8", "utf-16-le", "utf-16-be"):
        path = "/".join(("", "home", "fixture", "app.rs"))
        binary.write_bytes(b"\x7fELF\x00" + path.encode(encoding))
        with pytest.raises(ValueError, match="Local path"):
            check_binary(binary)
        marker = "ghp" + "_" + "a" * 32
        binary.write_bytes(b"MZ" + bytes(3) + marker.encode(encoding))
        with pytest.raises(ValueError, match="credential"):
            check_binary(binary)
    binary.write_bytes(b"MZ\x00" + b"ghp" + b"_" + b"x" * 34)
    with pytest.raises(ValueError, match="credential"):
        check_binary(binary)


def test_bundle_rejects_extra_state_and_links(tmp_path):
    from tools.release_bundle import inventory

    (tmp_path / "src").mkdir()
    extra = tmp_path / "src" / "ely.toml"
    extra.write_text("secret", encoding="utf8")
    with pytest.raises(ValueError, match="Local state"):
        inventory(tmp_path)
    extra.unlink()
    link = tmp_path / "src" / "copy"
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        return
    with pytest.raises(ValueError, match="Link"):
        inventory(tmp_path)


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_bundle_accepts_only_the_reviewed_comic(tmp_path, lang):
    from tools.release_bundle import DIRECTORIES, ROOT_FILES, inventory

    for name in ROOT_FILES:
        (tmp_path / name).touch()
    for name in DIRECTORIES:
        folder = tmp_path / name
        folder.mkdir()
        (folder / "README.md").touch()
    guide = Path(f"docs/elysium-comics.{lang}.pdf")
    pdf = tmp_path / guide
    pdf.write_bytes((ROOT / guide).read_bytes())
    assert guide in inventory(tmp_path)
    other = pdf.with_name("other.pdf")
    pdf.rename(other)
    with pytest.raises(ValueError, match="Unexpected file type"):
        inventory(tmp_path)
    other.rename(pdf)
    for bad in (b"not a pdf", b"%PDF-1.4\ntruncated"):
        pdf.write_bytes(bad)
        with pytest.raises(ValueError, match="Invalid PDF"):
            inventory(tmp_path)
    pdf.write_bytes(b"%PDF-1.4\n" + b"ghp" + b"_" + b"a" * 32 + b"\n%%EOF\n")
    with pytest.raises(ValueError, match="credential"):
        inventory(tmp_path)
