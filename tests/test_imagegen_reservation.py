"""Cover GPU reservations without loading models or entering a real render job."""
import logging
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from modules.studio.imagegen import engine
from modules.studio.imagegen.comics import batch
from modules.studio.imagegen.plugin import ImagegenPlugin


@pytest.fixture
def studio(monkeypatch, tmp_path):
    plugin = ImagegenPlugin()
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(comfyui={"workdir": str(tmp_path / "offline")}))
    plugin.log = logging.getLogger("test")
    monkeypatch.setattr(plugin, "_models_service", lambda: None)
    monkeypatch.setattr(plugin, "take_frame", lambda frame: None)
    monkeypatch.setattr(plugin, "draw_on_button", lambda scope: "model unavailable")
    return plugin


@pytest.mark.parametrize("mode", ["comic_batch", "comic_train", "frames", "album"])
def test_no_reservation_if_engine_is_missing(studio, monkeypatch, mode):
    def unexpected(*args, **kwargs):
        pytest.fail("submitted or reserved GPU before checking the engine")

    monkeypatch.setattr(batch.creative, "submit", unexpected)
    monkeypatch.setattr(engine, "VramLoan", unexpected)
    frames = [{"prompt": "lighthouse", "who": "Jo"}]
    if mode == "frames":
        assert studio.draw_frames("play", frames) == frames
    elif mode == "album":
        with pytest.raises(ValueError, match="offline"):
            studio.draw_album("play", frames, lambda: False, [])
    else:
        answer = studio.imagine_api({"action": mode, "frames": [{"prompt": "lighthouse"}]})
        assert "offline" in answer["error"] and not studio._jobs
    assert studio.imagine_api({"action": "comic_stop", "job": "absent"}) == {"stopping": False}


def test_retry_failed_frames_only(studio, monkeypatch):
    monkeypatch.setattr(engine, "VramLoan", lambda *a, **k: nullcontext())
    monkeypatch.setattr(studio, "_runtime_problem", lambda: "", raising=False)
    replies = iter(["no output", "файл: lighthouse.png"])
    monkeypatch.setattr(studio, "draw_on_button", lambda scope: next(replies))
    frames = [{"prompt": name} for name in ("quay", "lighthouse")]
    done = []
    assert studio.draw_frames("play", frames, drawn=done) == frames[:1]
    assert done == [(frames[1], "файл: lighthouse.png")]


def test_disconnect_while_queued_keeps_language_model_running(studio, monkeypatch):
    pending = []
    calls = []
    problems = iter(["", "offline"])
    monkeypatch.setattr(studio, "_runtime_problem", lambda: next(problems))
    monkeypatch.setattr(batch.creative, "submit", lambda *args: pending.append(args[3]))
    monkeypatch.setattr(batch, "VramLoan", lambda *a, **k: calls.append("loan"))
    result = studio.imagine_api({"action": "comic_batch", "frames": [{"prompt": "bay"}]})
    key = result["job"]
    assert key in studio._comic_stops
    pending.pop()()
    assert not calls and key not in studio._comic_stops
    assert studio._jobs[key]["text"] == "offline" and not studio._jobs[key]["paths"]
