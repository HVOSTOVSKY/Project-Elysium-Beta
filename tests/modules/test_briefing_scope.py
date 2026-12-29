"""The registered channel selects the scope for briefing preferences and facts."""
from datetime import datetime
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from modules.agent.briefing import plugin as briefing


@pytest.mark.parametrize("prefix", ["telegram", "tg"])
def test_registered_chat_owns_its_settings_and_daily_context(monkeypatch, prefix):
    scope = f"{prefix}:42"
    other = "telegram:42" if prefix == "tg" else "tg:42"
    channel = NS(scheduled_chat=lambda key: 42 if key == scope else None)
    if prefix == "tg":
        channel.private_scope_prefix = prefix
    registry = NS(plugins={"telegram": NS(instance=channel)}, channels={"telegram": channel})
    plugin = briefing.BriefingPlugin()
    plugin.setup(NS(cfg=NS(locale="en"), store=Mock(), log=Mock()))
    plugin.app = NS(registry=registry)
    row = {"chat_id": "42", "deliver_at": "06:30", "city": "", "topics": "",
           "prepare_min": 30, "enabled": 1}
    plugin.store.briefing.return_value = row
    monkeypatch.setattr(briefing, "current_role", lambda: "guest")
    for wrong in (other, f"{prefix}:54", f"{scope}:topic:8"):
        monkeypatch.setattr(briefing, "current_scope", lambda wrong=wrong: wrong)
        plugin.briefing_setup("42", "off")
        plugin.store.briefing_set.assert_not_called()
    monkeypatch.setattr(briefing, "current_scope", lambda: scope)
    assert "06:30" in plugin.briefing_setup("42", "time", "06:30")
    plugin.store.briefing_set.assert_called_once_with("42", deliver_at="06:30", enabled=1)
    monkeypatch.setattr(plugin, "weather", lambda _: {})
    monkeypatch.setattr(plugin, "_gather_news", lambda *_: "")
    goal = Mock(side_effect={scope: "own goal", other: "wrong goal"}.get)
    monkeypatch.setattr(plugin, "_goal_fact", goal)
    model = Mock(return_value="Morning")
    monkeypatch.setattr(plugin, "_ask_model", model)
    plugin.compose(row, datetime(2026, 12, 29, 6, 30))
    goal.assert_called_once_with(scope)
    assert model.call_args.kwargs["scope"] == scope
    assert "own goal" in model.call_args.args[0]
    assert "wrong goal" not in model.call_args.args[0]

    now = datetime(2026, 12, 29, 6, 30)
    plugin.store.briefing_due.return_value = [
        {"id": 5, "chat_id": "42", "text": "Hi", "deliver_ts": now.timestamp()}
    ]
    channel.send_scheduled = Mock(side_effect=[False, True])
    plugin._deliver(now)
    channel.send_scheduled.assert_called_once_with(scope, "Hi")
    plugin.store.briefing_mark_sent.assert_not_called()
    channel.send_scheduled.reset_mock()
    plugin._deliver(now)
    channel.send_scheduled.assert_called_once_with(scope, "Hi")
    plugin.store.briefing_mark_sent.assert_called_once_with(5)


def test_private_prefix_requires_matching_registration(monkeypatch):
    channel = NS(private_scope_prefix="tg", scheduled_chat=lambda key: 42)
    plugin = briefing.BriefingPlugin()
    plugin.store = Mock()
    registry = NS(channels={"telegram": channel}, plugins={"telegram": NS(instance=NS())})
    plugin.app = NS(registry=registry)
    monkeypatch.setattr(briefing, "current_role", lambda: "guest")
    monkeypatch.setattr(briefing, "current_scope", lambda: "tg:42")
    plugin.briefing_setup("42", "off")
    plugin.store.briefing_set.assert_not_called()
    assert plugin._chat_scope("42") == "telegram:42"
