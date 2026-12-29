"""Exercise profile isolation across concurrent homes and inference roles."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core import llm
from ely.kernel.config import ModelCfg, ModelProfile


@pytest.fixture
def clients(tmp_path, monkeypatch):
    monkeypatch.setattr(llm.LLM, "_profile", None)
    monkeypatch.setattr(llm.LLM, "_shapers", [])
    monkeypatch.setattr(llm.LLM, "_observers", [])
    homes = [tmp_path / folder for folder in ("first", "second")]
    for home in homes:
        home.mkdir()
    cfg = prepare(homes[0], monkeypatch, "models engine")
    cfg.model.name = "primary"
    cfg.roles["code"] = ModelCfg(name="author", protocol="compatible")
    cfg.roles["vision"] = ModelCfg(name="reader")
    with closing(App(cfg)) as first:
        other = prepare(homes[1], monkeypatch, "models engine")
        with closing(App(other)) as second:
            yield first, second


def test_chat_sampling_never_crosses_roles_or_homes(clients, monkeypatch):
    first, second = clients
    selected = ModelProfile(
        alias="primary",
        sampling={"min_p": 0.77},
        presets={"chat": {"temperature": 0.12345}},
    )
    first.llm.use_profile(selected)
    calls = []

    def post(url, body, **kwargs):
        if url.endswith("/apply-template"):
            return {"prompt": "S U"}
        calls.append(body)
        return {"choices": [{"message": {"content": "sample"}}]}

    monkeypatch.setattr(llm, "post_json", post)
    for client in (
        first.llm,
        first.model_for("code"),
        first.model_for("vision"),
        second.llm,
    ):
        client.chat([{"role": "user", "content": "test"}], preset="chat", retries=1)
    assert calls[0]["min_p"] == 0.77 and calls[0]["temperature"] == 0.12345
    assert [b["model"] for b in calls[:3]] == ["primary", "author", "reader"]
    for body in calls[1:]:
        assert body.get("temperature") != 0.12345 and body.get("min_p") != 0.77
    assert first.model_for("fast") is first.llm
    first.registry.services["models"]._after_stop("")
    assert first.llm._profile is None
    assert first.llm.preset_body("chat").get("temperature") != 0.12345


def test_engine_hooks_have_only_one_home_and_one_role(clients):
    first, second = clients
    first_engine = first.registry.services["engine"]
    for client, engine in [
        (first.llm, first_engine),
        (second.llm, second.registry.services["engine"]),
    ]:
        assert [fn.__self__ for owner, fn in client._shapers if owner == "engine"] == [
            engine
        ]
        assert [
            fn.__self__ for owner, fn in client._observers if owner == "engine"
        ] == [engine]
    assert not first.model_for("vision")._observers
    second.registry.services["engine"].teardown()
    assert any(fn.__self__ is first_engine for _, fn in first.llm._observers)
    assert not second.llm._shapers


def test_compatible_service_ignores_saved_local_profile(clients, monkeypatch):
    first, _ = clients
    service = first.registry.services["models"]
    service.profiles["old"] = ModelProfile(alias="primary", ctx=7331, gguf="local.gguf")
    service.statefile.write_text("old")
    first.cfg.model.protocol = "compatible"
    first.cfg.model.ctx = 4096
    monkeypatch.setattr(service, "alive", lambda: pytest.fail("unexpected local probe"))
    service.setup(service.ctx)
    assert first.registry.services["engine"]._saved_gguf() == ""
    assert not service.current and not service.lost
    assert first.cfg.model.ctx == 4096 and first.llm._profile is None


@pytest.mark.parametrize("action", ["start", "stop", "release"])
@pytest.mark.parametrize("backend", ["compatible", "remote", "keyed", "no-profiles"])
def test_unmanaged_model_never_receives_process_commands(
    clients, tmp_path, monkeypatch, action, backend
):
    app, _ = clients
    service = app.registry.services["models"]
    gguf = tmp_path / "old.gguf"
    gguf.touch()
    model = app.cfg.model
    model.base_url = "http://127.0.0.1:8080/v1"
    if backend != "no-profiles":
        service.profiles["old"] = ModelProfile(alias="old", gguf=str(gguf))
    if backend == "compatible":
        model.protocol = "compatible"
    elif backend == "remote":
        model.base_url = "https://remote.invalid:8080/v1"
    elif backend == "keyed":
        model.api_key = "private"
    assert not service.local_controls()
    for method in ("alive", "server_pid", "_game_holding_vram"):
        monkeypatch.setattr(service, method, lambda: pytest.fail("unexpected process probe"))
    operation = {
        "start": lambda: service.model_start("old"),
        "stop": service.model_stop,
        "release": service.release_vram,
    }
    assert operation[action]().startswith("ОШИБКА")
