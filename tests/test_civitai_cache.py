"""Exercise the desktop and Mini App thumbnail endpoint without network access."""
import hashlib
import os
from pathlib import Path

import pytest

from modules.studio.imagegen import shop


@pytest.fixture
def feed(tmp_path, monkeypatch):
    plugin = shop.ShopMixin()
    plugin.dir = tmp_path
    monkeypatch.setattr(shop, "FEED_LIMIT", 12, raising=False)
    monkeypatch.setattr(shop.api, "fetch_image", lambda url, dest: bool(dest.write_bytes(b"abcd")))

    def request(item):
        return Path(plugin._api_thumb({"url": f"https://image.civitai.com/{item}"})["path"])

    return request


def test_trim_on_publish_preserves_recent_reads_and_references(feed):
    a, b, c = (feed(i) for i in range(3))
    for i, path in enumerate((a, b, c), 1):
        os.utime(path, (i, i))
    keep = [a.parent / name for name in ("civitai-42.png", "external.img", "models/7.json")]
    for path in keep:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"original")
    assert feed(0) == a
    d = feed(3)
    assert not b.exists() and not c.exists()
    assert a.read_bytes() == d.read_bytes() == b"abcd"
    assert all(path.read_bytes() == b"original" for path in keep)


def test_warm_cache_trims_on_first_hit_without_downloading(feed, tmp_path, monkeypatch):
    folder = tmp_path / "civitai-cache"
    folder.mkdir()
    for n in range(6):
        (folder / f"{n:020}.img").write_bytes(b"old")
    url = "https://image.civitai.com/old"
    wanted = folder / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".img")
    wanted.write_bytes(b"old")
    monkeypatch.setattr(shop.api, "fetch_image", lambda *_: pytest.fail("unexpected fetch"))
    assert feed("old") == wanted
    assert len(list(folder.glob("*.img"))) == 3
    monkeypatch.setattr(shop, "_trim_feed", lambda *_: pytest.fail("unnecessary scan"))
    assert feed("old") == wanted


def test_failed_download_leaves_no_partial_file(feed, tmp_path, monkeypatch):
    def fail(url, dest):
        dest.write_bytes(b"part")
        return False

    monkeypatch.setattr(shop.api, "fetch_image", fail)
    with pytest.raises(ValueError):
        feed("missing")
    assert not list(tmp_path.rglob("*.img"))


def test_reject_links_and_keep_other_paths(feed, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    folder = tmp_path / "civitai-cache"
    folder.symlink_to(outside)
    with pytest.raises(ValueError):
        feed(0)
    assert not list(outside.iterdir())
    folder.unlink()
    img = feed(0)
    img.unlink()
    source = outside / "work"
    source.write_bytes(b"protected")
    img.symlink_to(source)
    with pytest.raises(ValueError):
        feed(0)
    for i in range(1, 6):
        feed(i)
    assert img.is_symlink() and source.read_bytes() == b"protected"


def test_same_request_fetches_once(feed, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    calls = []

    def fetch(url, dest):
        calls.append(url)
        return dest.write_bytes(b"abcd")

    monkeypatch.setattr(shop.api, "fetch_image", fetch)
    with ThreadPoolExecutor(max_workers=8) as workers:
        assert len(set(workers.map(feed, [0] * 25))) == 1
    assert len(calls) == 1
