"""Night checks run from the installed plugin without a source checkout."""

import json
from contextlib import closing

from test_workstation_port import prepare

from ely.app import App


def test_night_check_in_installed_profile(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "watchdog skills")
    path = tmp_path / "health/morning.json"
    with closing(App(cfg)) as app:
        watchdog = app.registry.services["watchdog"]
        watchdog._night_tests(path)

        def result():
            return json.loads(path.read_text(encoding="utf8"))["tests"]

        assert result()["ok"], result()
        assert result()["modules"] == 2
        assert result()["skills"] == 48
        assert app.store.user_setting("test", "example") is None
        (tmp_path / "plugins/skills/plugin.py").write_text(
            "not valid python private_marker"
        )
        watchdog._night_tests(path)
        assert not result()["ok"]
        assert any("skills/plugin.py" in line for line in result()["failed"])
        assert "private_marker" not in str(result())
        assert "private_marker" not in (path.parent / "nightly.json").read_text(
            encoding="utf8"
        )


def test_only_managed_chat_is_polled_for_slots(tmp_path, monkeypatch):
    from io import BytesIO

    cfg = prepare(tmp_path, monkeypatch, "watchdog")
    with closing(App(cfg)) as app:
        watchdog = app.registry.services["watchdog"]
        calls = []

        def slots(url, timeout):
            calls.append(url)
            return BytesIO(b'[{"is_processing": true}]')

        monkeypatch.setattr("urllib.request.urlopen", slots)
        for engine, endpoint, key in (
            ("compatible", "http://127.0.0.1:11434/v1", ""),
            ("native", "https://example.invalid/v1", ""),
            ("native", "http://localhost:1234/v1", "fixture"),
            ("anthropic", "https://example.invalid/v1", ""),
        ):
            cfg.model.protocol = engine
            cfg.model.base_url = endpoint
            cfg.model.api_key = key
            assert not watchdog._model_busy()
            assert not calls

        cfg.model.protocol = "native"
        cfg.model.base_url = "http://127.0.0.1:8001/v1"
        cfg.model.api_key = ""
        assert watchdog._model_busy()
        assert calls == ["http://127.0.0.1:8001/slots"]
