"""Check that studios leave independently hosted chat providers running."""

from threading import Event, Lock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.core.vram import VramLoan
from modules.studio.comfyui.plugin import ComfyPlugin
from modules.studio.video import director, generator


@pytest.fixture
def external():
    model = Mock(current="old")
    model.local_controls.return_value = False
    model.alive.side_effect = lambda: pytest.fail("contacted an unrelated server")
    model.release_vram.side_effect = lambda *args: pytest.fail(
        "asked external chat to stop"
    )
    yield model
    model.default_profile.assert_not_called()
    model.swap_to.assert_not_called()
    model.model_start.assert_not_called()
    model.release_vram.assert_not_called()


@pytest.mark.parametrize("required", [True, False])
def test_studio_does_not_wait_for_unmanaged_model(external, required):
    with VramLoan(external, required=required, retry_seconds=0) as loan:
        assert not loan.taken and not loan.profile


def test_comfyui_never_promises_to_unload_an_external_model(external):
    studio = ComfyPlugin.__new__(ComfyPlugin)
    studio.app = SimpleNamespace(
        registry=SimpleNamespace(services={"models": external})
    )
    assert studio._models() is None


def test_video_job_does_not_probe_or_stop_nonlocal_chat(tmp_path, external):
    web = Mock()
    web.ctx.cfg.paths.home = tmp_path
    web.plugin_of.return_value = external
    with generator.lease(web, Event(), Mock()):
        pass


def test_storyboard_uses_configured_chat_without_starting_a_server(
    tmp_path, external, monkeypatch
):
    studio = Mock()
    studio.base = tmp_path / "clips"
    studio.web.plugin_of.return_value = external
    studio.cancel = Event()
    studio.lock = Lock()
    story = Mock(return_value=("Film", {"track": None, "portrait": False}))
    monkeypatch.setattr(director, "plan", story)
    director.run(studio, "story-plan", {})
    story.assert_called_once()
    studio.commit.assert_called_once()


def test_idle_profile_is_not_started_when_studio_finishes():
    models = Mock(current="", proc=None)
    models.local_controls.return_value = True
    models.alive.return_value = False
    models.default_profile.return_value = "first"
    models.expected_profile.return_value = ""
    models.release_vram.return_value = "нечего останавливать"
    with VramLoan(models, required=True, retry_seconds=0):
        pass
    models.model_start.assert_not_called()
    models.release_vram.assert_not_called()


def test_local_storyboard_can_still_borrow_a_stopped_profile(tmp_path, monkeypatch):
    studio = Mock()
    studio.base = tmp_path / "clips"
    studio.cancel = Event()
    studio.lock = Lock()
    model = studio.web.plugin_of.return_value
    model.local_controls.return_value = True
    model.current = ""
    model.proc = None
    model.alive.return_value = False
    model.default_profile.return_value = "first"
    model.swap_to.return_value = (True, "ok", 1)
    monkeypatch.setattr(
        director, "plan", lambda *_: ("Film", {"track": None, "portrait": False})
    )
    director.run(studio, "story-plan", {})
    model.swap_to.assert_called_once_with("first")
    model.release_vram.assert_called_once()
