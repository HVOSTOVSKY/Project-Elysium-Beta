"""One queue may serve multiple Imagine instances. Their job records stay private."""

import threading

import pytest

from ely.core.creative import CreativeQueue
from modules.studio.imagegen import studio
from modules.studio.imagegen.comics import batch
from modules.studio.imagegen.plugin import ImagegenPlugin


@pytest.fixture
def drawing_queue(monkeypatch):
    queue = CreativeQueue()
    monkeypatch.setattr(studio, "creative", queue)
    monkeypatch.setattr(batch, "creative", queue)
    release = threading.Event()
    entered = threading.Event()
    queue.submit("video", "video", "", lambda: (entered.set(), release.wait(5)))
    assert entered.wait(2)
    try:
        yield queue
    finally:
        for task in queue.rows({"", "guest"}):
            if task["cancel"]:
                queue.cancel(task["id"], {"", "guest"})
        release.set()


def test_receipts_are_local_even_for_the_same_guest(drawing_queue):
    first = ImagegenPlugin()
    second = ImagegenPlugin()
    key = first.imagine_api({"action": "draw", "prompt": "sea", "_scope": "guest"})[
        "job"
    ]
    read = {"action": "job", "job": key, "_scope": "guest"}
    assert first.imagine_api(read)["position"] == 1
    assert "error" in second.imagine_api(read)
    assert "error" in first.imagine_api(dict(read, _scope="another"))


def test_only_originating_studio_can_cancel_a_batch(drawing_queue, monkeypatch):
    first, second = ImagegenPlugin(), ImagegenPlugin()
    monkeypatch.setattr(first, "_runtime_problem", lambda: "")
    key = first.imagine_api({"action": "comic_batch", "frames": [{"prompt": "cloud"}]})[
        "job"
    ]
    stop = {"action": "comic_stop", "job": key}
    assert not second.imagine_api(stop)["stopping"]
    assert drawing_queue.position(key)
    assert first.imagine_api(stop)["stopping"]
    assert not drawing_queue.position(key)
    assert not first.imagine_api(stop)["stopping"]


def test_shutdown_releases_own_pending_images_and_comics(drawing_queue, monkeypatch):
    first, second = ImagegenPlugin(), ImagegenPlugin()
    monkeypatch.setattr(first, "_runtime_problem", lambda: "")
    request = {"action": "draw", "prompt": "fog", "_scope": "guest"}
    other = second.imagine_api(request)["job"]
    image = first.imagine_api(request)["job"]
    comic = first.imagine_api({"action": "comic_batch", "frames": [{"prompt": "fog"}]})[
        "job"
    ]
    first.teardown()
    first.teardown()
    assert drawing_queue.position(other)
    assert not drawing_queue.position(image)
    assert not drawing_queue.position(comic)
    assert "error" in first.imagine_api(request)
    assert first._jobs[image]["finished"] and first._jobs[comic]["finished"]


def test_rejected_submission_leaves_no_job_or_flag(monkeypatch):
    plugin = ImagegenPlugin()
    monkeypatch.setattr(plugin, "_runtime_problem", lambda: "")

    def reject(*args):
        raise RuntimeError("worker offline")

    monkeypatch.setattr(studio.creative, "submit", reject)
    for request in (
        {"action": "draw", "prompt": "fog"},
        {"action": "comic_batch", "frames": [{"prompt": "fog"}]},
    ):
        assert "worker offline" in plugin.imagine_api(request)["error"]
    assert not plugin._jobs and not plugin._comic_stops


def test_shutdown_can_report_unavailability_without_using_old_context():
    plugin = ImagegenPlugin()
    plugin.teardown()
    ok, why = plugin.health()
    assert not ok and "остановлен" in why
    assert "остановлен" in plugin.imagine_draw("cloud")
    assert "остановлен" in plugin.image_prompting("cloud")


@pytest.mark.parametrize("mode", ["orphan", "link"])
def test_free_name_preserves_previous_metadata(tmp_path, mode):
    from modules.studio.imagegen.engine import Engine

    engine = Engine.__new__(Engine)
    engine.out_dir = tmp_path
    meta = tmp_path / "image.json"
    if mode == "link":
        try:
            meta.symlink_to(tmp_path / "missing")
        except OSError:
            pytest.skip("symbolic links unavailable")
    else:
        meta.write_text("earlier generation")
    assert engine._free_path("image.png") == tmp_path / "image-2.png"


@pytest.mark.parametrize("mode", ["file", "link"])
def test_late_metadata_must_not_be_replaced_or_followed(tmp_path, mode):
    from types import SimpleNamespace
    from unittest.mock import Mock

    plugin = ImagegenPlugin()
    plugin.log = Mock()
    plugin.ctx = Mock()
    meta = tmp_path / "sea.json"
    earlier = tmp_path / "other.json" if mode == "link" else meta
    earlier.write_text("keep this file")
    if mode == "link":
        try:
            meta.symlink_to(earlier)
        except OSError:
            pytest.skip("symbolic links unavailable")
    path = tmp_path / "sea.png"
    path.touch()
    plugin._passport(SimpleNamespace(), SimpleNamespace(), {"path": str(path)})
    assert earlier.read_text() == "keep this file"
    assert meta.is_symlink() == (mode == "link")
    plugin.ctx.store.db.commit.assert_called_once()


def test_successful_metadata_still_survives_shutdown(tmp_path):
    import json
    from types import SimpleNamespace
    from unittest.mock import Mock

    plugin = ImagegenPlugin()
    plugin.log = Mock()
    plugin.teardown()
    path = tmp_path / "sea.png"
    path.touch()
    plugin._passport(SimpleNamespace(seed=414), SimpleNamespace(), {"path": str(path)})
    assert json.loads(path.with_suffix(".json").read_text())["request"]["seed"] == 414
    plugin.log.warning.assert_not_called()


def test_private_render_copy_observes_studio_shutdown(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    studio = ImagegenPlugin()
    studio.ctx = Mock()
    studio.log = Mock()
    request = studio._art_request()
    assert not request._studio_closed
    studio.teardown()
    assert request._studio_closed
    assert "остановлен" in request.imagine_draw("shoreline")
    assert "остановлен" in request.image_prompting("shoreline")
    path = tmp_path / "sea.png"
    path.touch()
    request._passport(SimpleNamespace(), SimpleNamespace(), {"path": str(path)})
    request.ctx.store.db.commit.assert_not_called()
    assert path.with_suffix(".json").exists()
