"""The Telegram request should finish before the prompt model answers."""

import threading
import time

import pytest

from ely.core.scope import current_role, current_scope
from modules.communications.local_web.telegram_studio import TelegramStudio
from modules.studio.imagegen.plugin import ImagegenPlugin


def fixture_web(monkeypatch, work):
    studio = ImagegenPlugin()
    web = TelegramStudio()
    web._imagine_call = studio.imagine_api
    web._loras = lambda value: value.replace("unknown", "")
    monkeypatch.setattr(studio, "_api_assist", work)
    return web, studio


def send(web, uid=72, owner=True, key="a", op="start", **kw):
    auth = {"owner": owner, "user": {"id": uid}}
    data = {"action": "assist_" + op, "job": key * 32, **kw}
    return web.telegram_studio(auth, data)


def result(web, **kw):
    until = time.monotonic() + 4
    while time.monotonic() < until:
        r = send(web, op="status", **kw)
        if r.get("state") != "running":
            return r
        time.sleep(0.01)
    pytest.fail("no response to a completed prompt")


def test_prompt_returns_before_model_and_only_author_can_resume(monkeypatch):
    gate = threading.Event()
    entered = threading.Event()
    calls = []

    def wait(task):
        calls.append(task)
        entered.set()
        if not gate.wait(4):
            pytest.fail("request waited for model")
        return {"prompt": "quiet harbor", "negative": "fog", "notes": "private notes"}

    web, studio = fixture_web(monkeypatch, wait)
    try:
        first = send(web, ask="Море", model="Sakura", loras="unknown", _scope="fake")
        assert first["job"] == "a" * 32
        assert entered.wait(2)
        assert send(web, op="status")["state"] == "running"
        assert send(web, ask="Море")["job"] == first["job"]
        assert "error" in send(web, key="b", ask="Другая идея")
        assert len(calls) == 1
        assert calls[0]["model"] == "Sakura" and not calls[0].get("_scope")
        assert calls[0]["loras"] == ""
    finally:
        gate.set()
    expected = {"state": "done", "prompt": "quiet harbor", "negative": "fog"}
    assert result(web) == result(web) == expected
    for who, owner in [(13, False), (13, True), (72, False)]:
        assert send(web, who, owner, op="status", _actor="fake") == {"state": "missing"}
    assert not studio._jobs
    studio.teardown()
    assert result(web) == {"state": "missing"}
    assert "error" in send(web, ask="Ещё")


def test_guest_scope_prompt_and_regular_desktop_contract(monkeypatch):
    studio = ImagegenPlugin()
    web = TelegramStudio()
    web._imagine_call = studio.imagine_api
    seen = []

    def prompting(description, **kwargs):
        seen.append((current_role(), current_scope(), description, kwargs["model"]))
        return "ready"

    monkeypatch.setattr(studio, "image_prompting", prompting)
    monkeypatch.setattr(studio, "prepared_prompt", lambda scope: ("light", "dark"))
    send(web, 91, False, ask="Теплее", prompt="Morning", model="M", _scope="fake")
    assert result(web, uid=91, owner=False)["prompt"] == "light"
    assert seen[0][:2] == ("guest", web._scope_of({"user": {"id": 91}}))
    assert "Morning" in seen[0][2] and seen[0][3] == "M"
    assert studio.imagine_api({"action": "assist", "ask": "Пейзаж"}) == {
        "prompt": "light",
        "negative": "dark",
        "notes": "ready",
    }


def test_prompt_failure_retry_and_expiry(monkeypatch):
    def fail(task):
        raise ValueError("Model request deadline exceeded")

    web, studio = fixture_web(monkeypatch, fail)
    assert "error" in send(web, key="", ask="A")
    assert "error" in send(web)
    send(web, ask="A")
    assert result(web)["state"] == "failed"
    monkeypatch.setattr(
        studio, "_api_assist", lambda _: {"prompt": "ok", "negative": ""}
    )
    send(web, key="b", ask="B")
    assert result(web, key="b")["prompt"] == "ok"
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 7200)
    assert send(web, key="b", op="status") == {"state": "missing"}


def test_prompt_status_forwards_only_the_authenticated_ticket():
    web = TelegramStudio()
    web._imagine_call = lambda task: task
    actor = web._scope_of({"user": {"id": 72}})
    request = {"ask": "Sea", "model": "M", "prompt": "dusk", "_actor": "fake"}
    assert send(web, op="status", **request) == {
        "action": "assist_status",
        "job": "a" * 32,
        "_actor": actor,
    }
    assert send(web, owner=False, **request) == {
        "action": "assist_start",
        "job": "a" * 32,
        "ask": "Sea",
        "model": "M",
        "prompt": "dusk",
        "_actor": actor,
        "_scope": actor,
    }
    with pytest.raises(ValueError):
        send(web, op="unknown")
    with pytest.raises(PermissionError):
        send(web, owner=False, op="unknown")
