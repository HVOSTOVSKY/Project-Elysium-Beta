"""Profile controls through an installed Telegram channel and model supervisor."""

from types import SimpleNamespace

import pytest
from test_telegram_home import mobile as mobile

from ely.core.llm import LLM
from ely.kernel.config import ModelProfile

pytestmark = pytest.mark.parametrize("mobile", [" models"], indirect=True)


def profiles(p, tmp_path):
    service = p.app.registry.plugins["models"].instance
    weights = tmp_path / "local.gguf"
    weights.touch()
    service.profiles.update(
        {
            name: ModelProfile(alias=name.upper(), gguf=str(weights), ctx=8192)
            for name in ("local", "writing", "code")
        }
    )
    service.profiles["absent"] = ModelProfile(gguf=str(tmp_path / "gone"))
    service.cfg.router["coder_profile"] = "code"
    return service


def test_launch_requires_new_alias_and_restores_only_that_alias(
    mobile, tmp_path, monkeypatch
):
    monkeypatch.setattr(LLM, "_profile", None)
    with mobile() as p:
        service = profiles(p, tmp_path)
        api = service.ready.__globals__
        proc = SimpleNamespace(pid=123, poll=lambda: None)
        monkeypatch.setattr(api["subprocess"], "Popen", lambda *a, **k: proc)
        monkeypatch.setitem(
            api,
            "time",
            SimpleNamespace(
                time=lambda: 100, sleep=lambda _: pytest.fail("unexpected wait")
            ),
        )
        monkeypatch.setitem(
            api, "get_json", lambda *a, **k: {"data": [{"id": "WRITING"}]}
        )
        assert not service.ready()
        service._launch("writing", service.profiles["writing"], ["fixture"])
        assert service.current == "writing" and service.ready()
        assert service.cfg.model.name == "WRITING"
        assert service.statefile.read_text() == "writing"
        assert p.app.llm._profile is service.profiles["writing"]
        assert LLM._profile is None
        monkeypatch.setitem(api, "get_ok", lambda *a, **k: True)
        monkeypatch.setitem(
            api, "get_json", lambda *a, **k: {"data": [{"id": "OTHER"}]}
        )
        service.cfg.model.name = "OTHER"
        service.setup(service.ctx)
        assert not service.current and service.cfg.model.name == "OTHER"
        assert p.app.llm._profile is None


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_confirm_switch_refresh_stop_and_no_replay(mobile, tmp_path, monkeypatch, lang):
    with mobile(lang) as p:
        service = profiles(p, tmp_path)
        calls = []

        def start(name):
            calls.append(name)
            service.current = name
            return "OK"

        def stop():
            calls.append("stop")
            service.current = ""
            return "OK"

        monkeypatch.setattr(service, "model_start", start)
        monkeypatch.setattr(service, "model_stop", stop)
        monkeypatch.setattr(
            service, "server_pid", lambda: 123 if service.current else None
        )
        monkeypatch.setattr(service, "alive", lambda: bool(service.current))
        monkeypatch.setattr(service, "ready", lambda *a: bool(service.current))
        t = p.labels["navigation"]
        p.tap()
        listing = p.tap(t["models"])
        assert "8192" in listing and "absent" not in listing and "code" not in listing
        assert str(tmp_path) not in listing
        assert "writing" in p.tap(next(k for k in p.buttons() if "writing" in k))
        confirm = p.buttons()[t["load_model"]]
        assert "writing" not in confirm
        p.tap(value=confirm, user=73)
        p.tap(value=confirm, thread=42)
        assert not calls
        assert "writing" in p.tap(value=confirm)
        p.tap(value=confirm)
        assert calls == ["writing"]
        p.tap()
        assert "writing" in p.tap(t["models"])
        p.tap(t["unload_model"])
        confirm = p.buttons()[t["stop_model"]]
        assert calls == ["writing"]
        p.tap(value=confirm)
        p.tap(value=confirm)
        assert calls == ["writing", "stop"]
        assert not service.current


def test_owner_and_profile_change_invalidate_old_confirmation(
    mobile, tmp_path, monkeypatch
):
    with mobile() as p:
        service = profiles(p, tmp_path)
        monkeypatch.setattr(service, "swap_to", lambda *_: pytest.fail("stale action"))
        t = p.labels["navigation"]
        p.tap(user=73)
        assert t["models"] not in p.buttons()
        p.tap()
        p.tap(t["models"])
        p.tap(next(k for k in p.buttons() if "writing" in k))
        token = p.buttons()[t["load_model"]]
        service.profiles["writing"].alias = "replaced"
        assert t["model_stale"] in p.tap(value=token)
        service.cfg.model.base_url = "https://provider.invalid/v1"
        p.tap()
        assert t["models"] not in p.buttons()


def test_pagination_and_failure_keep_diagnostics_private(mobile, tmp_path, monkeypatch):
    with mobile("en") as p:
        service = profiles(p, tmp_path)
        service.profiles.update(
            {f"extra-{i}": service.profiles["local"] for i in range(8)}
        )
        t = p.labels["navigation"]
        monkeypatch.setattr(
            service, "model_start", lambda _: "ОШИБКА: /private/test.log"
        )
        p.tap()
        p.tap(t["models"])
        assert not any("extra-7" in k for k in p.buttons())
        p.tap(next(k for k in p.buttons() if not k[0].isdigit()))
        p.tap(next(k for k in p.buttons() if "extra-7" in k))
        token = p.buttons()[t["load_model"]]
        answer = p.tap(value=token)
        assert t["model_failed"] in answer and "private" not in answer
        assert t["expired_button"] in p.tap(value=token)
        assert not service.estimate("extra-7")


def test_external_server_and_removed_owner_cannot_switch(mobile, tmp_path, monkeypatch):
    with mobile("en") as p:
        service = profiles(p, tmp_path)
        t = p.labels["navigation"]
        monkeypatch.setattr(service, "swap_to", lambda *_: pytest.fail("stale action"))
        p.tap()
        p.tap(t["models"])
        p.tap(next(k for k in p.buttons() if "writing" in k))
        token = p.buttons()[t["load_model"]]
        monkeypatch.setattr(service, "alive", lambda: True)
        assert t["model_stale"] in p.tap(value=token)
        p.tap()
        assert t["model_busy"] in p.tap(t["models"])
        monkeypatch.setattr(service, "alive", lambda: False)
        service.cfg.telegram.admin_chats[:] = ["73", "72"]
        assert "writing" not in p.tap(value=token)
