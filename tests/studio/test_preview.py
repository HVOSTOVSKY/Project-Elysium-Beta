"""Catalog choices, optional instruments and video process handling."""

import hashlib
import itertools
import subprocess
import sys
import threading
from pathlib import Path
from zipfile import ZipFile

import pytest

from ely.catalog import plan, read_catalog
from ely.install import install
from modules.studio.video.generator import invoke

ROOT = Path(__file__).resolve().parents[2]


def test_catalog_combinations(tmp_path):
    names = sorted(p.parent.name for p in [*(ROOT / "modules").glob("*/*/plugin.toml"), *(ROOT / "plugins").glob("*/plugin.toml")])
    subprocess.run([sys.executable, str(ROOT / "tools/package_modules.py"), *names,
                    "--output", str(tmp_path)], check=True)
    raw = (tmp_path / "catalog.json").read_bytes()
    modules, _ = read_catalog(raw, hashlib.sha256(raw).hexdigest())
    assert set(modules) == set(names)
    profile = tmp_path / "profile"
    original = sorted(["affect", "habits", "tom", "traits", "trace", "rss", "design", "music", "video"])
    for size in range(len(original) + 1):
        for choice in itertools.combinations(original, size):
            assert plan(modules, list(choice), profile) == list(choice)
    for size in (1, 2, len(names)):
        for choice in itertools.combinations(names, size):
            ordered = plan(modules, list(choice), profile)
            expected = set(choice)
            queue = list(choice)
            while queue:
                for dep in modules[queue.pop()]["requires"]:
                    if dep not in expected:
                        expected.add(dep)
                        queue.append(dep)
            assert sorted(ordered) == sorted(expected)
            for key in ordered:
                for dep in modules[key]["requires"]:
                    assert ordered.index(dep) < ordered.index(key)
    assert not profile.exists()
    archive = tmp_path / "music.zip"
    install(archive, modules["music"]["sha256"], profile)
    files = profile / "plugins/music"
    assert (files / "ely.lib").is_file()
    assert len(list(files.glob("*.dsp"))) == 8


@pytest.mark.parametrize("name,filename", [("rss", "sirin.dsp"), ("music", "foo.lib"), ("music", "../test.dsp")])
def test_instrument_layout(tmp_path, name, filename):
    path = tmp_path / f"{name}.zip"
    with ZipFile(path, "w") as z:
        z.writestr(f"{name}/plugin.py", "")
        z.writestr(f"{name}/plugin.toml", f'name = "{name}"')
        z.writestr(f"{name}/{filename}", "")
    with pytest.raises(ValueError, match="Invalid module layout"):
        install(path, hashlib.sha256(path.read_bytes()).hexdigest(), tmp_path)


def test_video_worker_failure():
    with pytest.raises(ValueError, match="render failed"):
        invoke([sys.executable, "-c", "raise SystemExit('render failed')"], threading.Event(), print)


def test_video_cancel():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(ValueError, match="Остановлено"):
        invoke([sys.executable, "-c", "import time; time.sleep(10)"], cancel, print)
