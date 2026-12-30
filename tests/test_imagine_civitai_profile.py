"""Profile credentials stay with the request, including queued model downloads."""

import io
import json
import logging
import os
import threading
from types import SimpleNamespace as NS

import pytest

from ely.kernel.config import Config
from modules.studio.imagegen import civitai_api as api
from modules.studio.imagegen.plugin import ImagegenPlugin


def studio(home, credential):
    home.mkdir()
    config = home / "ely.toml"
    config.write_text('locale="en"')
    if credential:
        (home / ".env").write_text(f'{api.TOKEN_ENV}="{credential}"\n')
    model = ImagegenPlugin()
    model.ctx = NS(cfg=Config.load(config))
    model._roots = lambda: [str(home)]
    model.rescan = lambda **kw: "ok"
    model.log = logging.getLogger("test.civitai")
    return model


@pytest.mark.parametrize("sync", [False, True])
def test_profile_search_and_download_without_global_injection(
    tmp_path, monkeypatch, sync
):
    monkeypatch.delenv(api.TOKEN_ENV, raising=False)
    first = studio(tmp_path / "профиль", "first-demo")
    second = studio(tmp_path / "second", "second-demo")
    empty = studio(tmp_path / "empty", "")
    calls = []
    workers = []
    create = threading.Thread

    def spawn(*args, **kwargs):
        thread = create(*args, **kwargs)
        workers.append(thread)
        return thread

    def open_request(request, timeout):
        calls.append((request.full_url, request.get_header("Authorization")))
        metadata = {
            "model": {"type": "Checkpoint"},
            "files": [{"name": "test.safetensors"}],
        }
        body = (
            b"weights"
            if "/api/download/" in request.full_url
            else json.dumps(metadata).encode()
        )
        response = io.BytesIO(body)
        response.headers = {"Content-Length": str(len(body))}
        return response

    monkeypatch.setattr(threading, "Thread", spawn)
    monkeypatch.setattr(api.urllib.request, "urlopen", open_request)
    for model in (first, second, empty):
        model._civitai_sync = sync
        model._api_browse({"query": "test"})
        model._api_model({"model_id": 88})
        reply = model.civitai_install(123)
        for worker in workers:
            worker.join(timeout=3)
            assert not worker.is_alive()
        if model is empty:
            assert "нет ключа" in reply
        else:
            assert "нет ключа" not in reply and "-demo" not in reply
            assert (
                model.ctx.cfg.paths.home / "checkpoints/test.safetensors"
            ).read_bytes() == b"weights"
    assert [header for _, header in calls] == ["Bearer first-demo"] * 4 + [
        "Bearer second-demo"
    ] * 4 + [None] * 3
    assert all("-demo" not in url for url, _ in calls)
    assert api.TOKEN_ENV not in os.environ


def test_credential_never_follows_a_redirect_or_external_download(
    tmp_path, monkeypatch
):
    monkeypatch.setenv(api.TOKEN_ENV, "only-demo")
    calls = []

    def reply(request, timeout):
        calls.append(request)
        return io.BytesIO(b"{}")

    monkeypatch.setattr(api.urllib.request, "urlopen", reply)
    api.get("/models")
    with api._open("https://civitai.com/api/download/models/1", "only-demo"):
        pass
    for request in calls:
        assert request.get_header("Authorization") == "Bearer only-demo"
        assert "Authorization" not in request.headers
    ok, note = api.download(
        "https://cdn.invalid/file", tmp_path / "copy", "", "only-demo"
    )
    assert not ok and len(calls) == 2 and "only-demo" not in note


def test_config_snapshot_including_empty_key_beats_later_env_change(tmp_path, monkeypatch):
    monkeypatch.delenv(api.TOKEN_ENV, raising=False)
    active = studio(tmp_path / "configured", " saved-demo ")
    empty = studio(tmp_path / "blank", "")
    monkeypatch.setenv(api.TOKEN_ENV, "other-demo")
    assert api.token(active) == "saved-demo"
    assert not api.token(empty)
    assert api.token() == "other-demo"
