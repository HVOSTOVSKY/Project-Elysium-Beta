"""Agent activation and language selection with pre-localization profiles."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from ely.core.loop import Agent
from ely.i18n import pack
from ely.kernel.bus import Bus
from modules.companion.tom.plugin import TomPlugin


class RacingBus(Bus):
    def on(self, event, fn, *, owner="?", priority=50):
        super().on(event, fn, owner=owner, priority=priority)
        self.emit("tools.activate", names=["late_tool"])


class Registry:
    tools = {"core_tool": object(), "late_tool": object()}

    def core_tools(self):
        return [SimpleNamespace(name="core_tool")]


class Store:
    def open_session(self, *_args, **_kwargs):
        pass


def test_activation_between_subscription_and_lock_initialization_is_preserved(
    monkeypatch,
) -> None:
    monkeypatch.setenv("ELY_LOCALE", "ja")
    with TemporaryDirectory() as directory:
        cfg = SimpleNamespace(
            safety=SimpleNamespace(
                approvals="manual", forbidden=[], dangerous=[], protected=[]
            ),
            agent=SimpleNamespace(compact_at=0.7, keep_last=4, keep_first=1),
            paths=SimpleNamespace(home=Path(directory)),
        )
        agent = Agent(
            cfg=cfg,
            llm=object(),
            store=Store(),
            registry=Registry(),
            bus=RacingBus(),
            prompt_builder=lambda: "system",
        )

    assert "late_tool" in agent.active
    assert agent.strings == pack("ja")
    assert agent.ctxman.history == pack("ja")["history"]


def test_observations_respect_explicit_locale_then_environment(monkeypatch):
    monkeypatch.setenv("ELY_LOCALE", "ru")
    plugin = TomPlugin()
    plugin.enabled = True
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace())
    plugin.snapshot = lambda scope: [{"kind": "устал", "hits": 1}]
    for lang in ("ru", "zh"):
        if lang == "zh":
            plugin.ctx.cfg.locale = lang
        event = SimpleNamespace(get={}.get, data={})
        plugin.tell_beliefs(event)
        assert event.data["tail"][0].startswith(pack(lang)["prompt"]["observations"])
