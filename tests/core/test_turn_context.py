"""Check local time, resource visibility and scoped preference limits."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from ely.core.prompt import PromptBuilder
from ely.kernel.bus import Event
from modules.companion.traits.plugin import TraitsPlugin


@pytest.mark.parametrize(
    "lang,day",
    [("en", "Wednesday"), ("ru", "среда"), ("ja", "水曜日"), ("zh", "星期三")],
)
def test_calendar_belongs_to_turn_context(monkeypatch, tmp_path, lang, day):
    class Clock:
        hour = 8

        @classmethod
        def now(cls):
            return datetime(2025, 1, 1, cls.hour, 25).astimezone()

    monkeypatch.setattr("ely.core.prompt.datetime", Clock)
    monkeypatch.setattr("ely.core.prompt.memory", lambda: (4567, 1234))
    cfg = SimpleNamespace(
        locale=lang,
        memory=SimpleNamespace(enabled=False),
        paths=SimpleNamespace(soul=tmp_path / "soul"),
    )
    builder = PromptBuilder(cfg, None, SimpleNamespace(core_tools=lambda: []))
    prefix, tail = builder.build_parts()
    Clock.hour = 10
    second, updated = builder.build_parts()
    assert day in tail and day not in prefix
    assert (
        "08:25" in tail and "10:25" in updated and updated != tail and second == prefix
    )
    assert "1234/4567" in updated and "1234/4567" not in prefix
    assert "1234/4567" not in builder.build_parts(role="guest")[1]


def test_traits_legacy_profile_uses_environment_locale(monkeypatch):
    monkeypatch.setenv("ELY_LOCALE", "ja")
    plugin = TraitsPlugin()

    def traits(scope):
        assert scope == "caller"
        return [{"kind": "choice", "text": f"row-{i:02d}"} for i in range(14, 0, -1)]

    plugin.setup(
        SimpleNamespace(store=SimpleNamespace(traits=traits), cfg={}, log=None)
    )
    event = Event("prompt.build", {"scope": "caller"})
    plugin.tell_traits(event)
    text = event.data["chunks"][0]
    from ely.i18n import tr

    assert text.startswith(tr("ja", "prompt.traits"))
    assert "row-14" in text and "row-02" not in text and text.count("row-") == 12


def test_plain_builder_does_not_query_tool_registry():
    from ely.core.loop import Agent

    agent = Agent.__new__(Agent)
    agent.messages = []
    agent.build_prompt = lambda: "keep this prompt"
    agent._ensure_system()
    assert agent.messages == [{"role": "system", "content": "keep this prompt"}]
    assert not agent._tail
    agent._tail = "current context"
    history = [{"role": "user", "content": [{"type": "text", "text": "ask"}]}]
    assert agent._with_tail(history)[0]["content"][-1]["text"] == "\n\ncurrent context"
    assert len(history[0]["content"]) == 1
