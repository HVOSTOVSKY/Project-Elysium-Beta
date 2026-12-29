"""Check retained plugin instances and late events across registry shutdown."""
from datetime import datetime
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.kernel import Context, Manifest, Plugin, Status
from ely.kernel.registry import Loaded, Registry
from modules.agent.briefing.plugin import BriefingPlugin
from modules.agent.daily.plugin import DailyPlugin
from modules.agent.sims.plugin import Sim, SimsPlugin
from modules.integrations.desktop.plugin import DesktopPlugin
from plugins.tts.advanced import TTSPlugin
from plugins.will.plugin import WillPlugin


@pytest.fixture
def ctx(tmp_path):
    return Context(SimpleNamespace(), Mock(), Mock(), Mock(), tmp_path)


def registered(plugin, ctx):
    registry = Registry(ctx, [])
    plugin.manifest = Manifest("test")
    registry.plugins["test"] = Loaded(plugin.manifest, plugin)
    plugin.setup(ctx)
    return registry


@pytest.fixture
def assignment(ctx, monkeypatch):
    from ely.core.store import Store
    from modules.agent.goals.plugin import GoalsPlugin
    from modules.agent.goals.recovery import Recovery

    ctx.store = Store(ctx.home / "assignments.sqlite")
    goals = GoalsPlugin()
    registry = registered(goals, ctx)
    goals.app = SimpleNamespace(registry=registry, llm=Mock())
    plan = {
        "kind": "work", "workflow": "simple", "code_route": "local", "title": "Review",
        "steps": ["Read"], "requirements": ["Check the brief"], "done_when": "Checked",
    }
    key = goals.work.create("web-local", "web:local", "Review", plan, origin="web")["id"]
    goals.work.claim(key, "web-local", "web:local")
    monkeypatch.setattr(Recovery, "start", lambda self: None)
    goals.start()
    try:
        yield registry, goals, goals.work.get(key)
    finally:
        registry.teardown()
        ctx.store.db.close()


def test_goals_recovery_has_one_owner(assignment):
    _, goals, _ = assignment
    first = goals._recovery
    goals.start()
    assert goals._recovery is first or first.stop_event.is_set()
    goals.stop()
    goals.start()
    assert not goals._recovery.stop_event.is_set()


def test_unload_during_recovery_setup(assignment, monkeypatch):
    from modules.agent.goals import recovery

    registry, goals, _ = assignment
    goals.stop()
    factory = recovery.Recovery

    def late_worker(plugin):
        worker = factory(plugin)
        registry.teardown()
        return worker

    monkeypatch.setattr(recovery, "Recovery", late_worker)
    goals.start()
    assert goals._recovery.stop_event.is_set()


def test_goals_recovery_stops_on_unload(assignment):
    registry, goals, row = assignment
    registry.teardown()
    assert goals._recovery.stop_event.is_set()
    goals._recovery.tick()
    assert goals.work.get(row["id"]) == row


@pytest.mark.parametrize("when", ["check", "dispatch"])
def test_stopped_recovery_cannot_dispatch(assignment, monkeypatch, when):
    from modules.agent.goals import recovery

    _, goals, row = assignment
    panel = Mock()
    calls = []

    def owner(app, scope):
        calls.append(scope)
        if len(calls) == (1 if when == "check" else 2):
            goals.stop()
        return panel

    monkeypatch.setattr(recovery, "owner_panel", owner)
    goals._recovery.tick()
    assert goals._recovery.stop_event.is_set()
    panel.chat_send.assert_not_called()
    if when == "check":
        assert goals.work.get(row["id"]) == row


@pytest.mark.parametrize("pending", [False, True])
def test_stopped_recovery_skips_late_channel(assignment, monkeypatch, pending):
    from modules.agent.goals import recovery

    _, goals, row = assignment
    queue = Mock()

    def closing_queue(app, data):
        goals.stop()
        return queue

    monkeypatch.setattr(recovery, "telegram_queue", closing_queue)
    if pending:
        goals.work.pending(row["id"], row["work_token"], "write_file")
        goals._recovery.block_pending(goals.work.get(row["id"]))
        assert goals.work.get(row["id"])["status"] == "blocked"
    else:
        goals._recovery.route(dict(row, work_origin="telegram"))
    queue.enqueue_work.assert_not_called()


@pytest.mark.parametrize("note", [False, True])
def test_planner_result_cannot_pause_work_after_unload(assignment, monkeypatch, note):
    from ely.kernel.bus import Event as HookEvent

    registry, goals, row = assignment
    monkeypatch.setattr(goals, "_work_eligible", lambda ev: True)
    monkeypatch.setattr(goals, "_planning_history", lambda ev: [])
    monkeypatch.setattr(goals, "_write_plan", Mock())

    def late_plan(*args, **kwargs):
        registry.teardown()
        return {"kind": "pause"}

    goals.app.llm.chat_json.side_effect = late_plan
    data = {
        "turn_id": "a", "session": row["work_session"], "scope": row["scope"],
        "work_id": row["id"], "text": "Pause here",
    }
    if note:
        goals._work_turns["a"] = dict(data, id=row["id"], token=row["work_token"])
        goals.received_execution(HookEvent("work.received", data))
        row = goals.work.get(row["id"])
        goals.amend_execution(HookEvent("work.note", data))
        assert data.get("stop")
    else:
        event = HookEvent("turn.start", data)
        goals.prepare_execution(event)
        assert event.cancelled
    assert goals.work.get(row["id"]) == row
    goals._write_plan.assert_not_called()


def test_context_follows_lifecycle(ctx):
    plugin = Plugin()
    with pytest.raises(RuntimeError, match="context"):
        plugin._require_context()
    plugin.setup(ctx)
    assert plugin._require_context() is ctx
    plugin.teardown()
    with pytest.raises(RuntimeError, match="context"):
        plugin._require_context()
    replacement = Context(None, Mock(), Mock(), Mock(), ctx.home)
    plugin.setup(replacement)
    assert plugin._require_context() is replacement


@pytest.mark.parametrize("broken", [False, True])
def test_unwire_detaches_overrides(ctx, broken):
    class Custom(Plugin):
        def teardown(self):
            if broken:
                raise RuntimeError("cleanup failed")

    plugin = Custom()
    registry = registered(plugin, ctx)
    registry.teardown()
    assert registry.plugins["test"].status is Status.DISABLED
    assert plugin.ctx is None
    with pytest.raises(RuntimeError, match="context"):
        plugin._require_context()


@pytest.mark.parametrize("stop", [False, True])
def test_simulation_finishing_during_shutdown(ctx, stop):
    plugin = SimsPlugin()
    registry = registered(plugin, ctx)
    sim = Sim("study", "Check a hypothesis", "pass", 2, "")
    plugin.sims[sim.id] = sim
    plugin._running = 1

    def run(*args, **kwargs):
        if stop:
            registry.teardown()
        return "result"

    plugin._sandbox = lambda: SimpleNamespace(sandbox_run=run)
    plugin._worker(sim)
    assert plugin._running == 0 and sim.finished and sim.result == "result"
    assert ctx.bus.emit.call_count == int(not stop)
    if not stop:
        assert ctx.bus.emit.call_args.args == ("sims.done",)


def test_briefing_shutdown_during_compose(ctx):
    plugin = BriefingPlugin()
    registry = registered(plugin, ctx)
    plugin._building.add("77")

    def compose(row, deliver):
        registry.teardown()
        return "ready"

    plugin.compose = compose
    plugin._build_and_queue({"chat_id": "77"}, datetime.now())
    assert not plugin._building
    ctx.store.briefing_enqueue.assert_not_called()


@pytest.mark.parametrize("stop", [False, True])
def test_briefing_shutdown_during_proofread(ctx, stop):
    plugin = BriefingPlugin()
    registry = registered(plugin, ctx)
    tg = Mock()
    plugin.app = SimpleNamespace(registry=SimpleNamespace(channels={"telegram": tg}))
    now = datetime.now()
    ctx.store.briefing_due.return_value = [
        {"id": 1, "chat_id": "77", "deliver_ts": now.timestamp(), "text": "report"}]
    ctx.store.briefing.return_value = {"enabled": True}
    plugin._public_text = str

    def proofread(text):
        if stop:
            registry.teardown()
        return text

    plugin._proofread = proofread
    plugin._deliver(now)
    assert tg.send_scheduled.call_count == int(not stop)
    assert ctx.store.briefing_mark_sent.call_count == int(not stop)


def test_unwire_accepts_uninitialized_placeholder(ctx):
    registry = Registry(ctx, [])
    registry.plugins["empty"] = Loaded(Manifest("empty"), object())
    registry.teardown()
    assert registry.plugins["empty"].instance is None


def test_reminder_after_stop_stays_pending(ctx):
    plugin = DailyPlugin()
    registry = registered(plugin, ctx)
    tg = Mock()
    plugin.app = SimpleNamespace(registry=SimpleNamespace(channels={"telegram": tg}))
    plugin.stop()
    assert not plugin._notify("tg:77", "report")
    tg.send_scheduled.assert_not_called()
    registry.teardown()


def test_desktop_shutdown_wakes_steam_worker(ctx):
    ctx.cfg.paths = SimpleNamespace(home=ctx.home)
    plugin = DesktopPlugin()
    registry = registered(plugin, ctx)
    registry.teardown()
    assert plugin._steam_wake.is_set() and plugin._steam_stop.is_set()


def test_voice_completion_cannot_deliver_after_teardown(ctx):
    plugin = TTSPlugin()
    plugin.setup = lambda context: Plugin.setup(plugin, context)
    registry = registered(plugin, ctx)
    plugin.zonos = Mock()
    plugin.cosy = Mock()

    def speak(*args, **kwargs):
        registry.teardown()
        return ctx.home / "voice.wav"

    plugin.speak_reply = speak
    assert "voice.wav" in plugin.say_aloud("hello")
    ctx.bus.emit.assert_not_called()


def test_background_action_stops_with_plugin(ctx):
    plugin = WillPlugin()
    plugin.setup = lambda context: Plugin.setup(plugin, context)
    plugin._stop = Event()
    plugin._save = Mock()
    registry = registered(plugin, ctx)
    plugin.act("wave")
    registry.teardown()
    plugin.act("look")
    ctx.bus.emit.assert_called_once_with("avatar.act", act="wave", by="will")


@pytest.mark.parametrize("failure", [False, True])
def test_registry_binds_context_before_custom_setup(ctx, monkeypatch, failure):
    seen = []

    class Studio(Plugin):
        def setup(self, supplied):
            seen.append(self)
            assert supplied is self._require_context()
            if failure:
                raise ValueError("studio not ready")

    registry = Registry(ctx, [])
    module = SimpleNamespace(Studio=Studio, __name__=__name__)
    monkeypatch.setattr(registry, "_import", lambda manifest: module)
    entry = registry.load(Manifest("studio"))
    assert len(seen) == 1
    if failure:
        assert entry.status is Status.FAILED
        assert "studio not ready" in entry.error
        assert seen[0].ctx is None
    else:
        assert entry.status is Status.LOADED
        assert entry.instance._require_context() is ctx
        registry.teardown()
    with pytest.raises(RuntimeError, match="context"):
        seen[0]._require_context()


def test_reload_with_cyclic_dependencies_retires_previous_plugins(ctx, tmp_path):
    import sys

    studio = tmp_path / "studio"
    studio.mkdir()
    (studio / "plugin.py").write_text(
        "from ely.kernel import Plugin, tool\n"
        "class Studio(Plugin):\n"
        "    @tool('Check readiness')\n"
        "    def ready(self):\n"
        "        return self._require_context() is not None\n"
    )
    manifest = studio / "plugin.toml"
    manifest.write_text('provides = ["service:studio", "channel:studio"]')
    registry = Registry(ctx, [tmp_path])
    try:
        registry.load_all()
        old = registry.plugins["studio"].instance
        package = type(old).__module__
        ready = registry.tools["ready"].fn
        assert ready() and package in sys.modules
        assert registry.channels["studio"] is registry.services["studio"] is old

        # A separately loaded dependent is outside the discovery directory.
        extra = tmp_path / "external"
        extra.mkdir()
        (extra / "plugin.py").write_text("from ely.kernel import Plugin\nclass Preview(Plugin): pass\n")
        preview = registry.load(Manifest("preview", requires=["studio"], path=extra)).instance
        assert preview._require_context() is ctx

        manifest.write_text('requires = ["gallery"]')
        gallery = tmp_path / "gallery"
        gallery.mkdir()
        (gallery / "plugin.toml").write_text('requires = ["studio"]')
        registry.load_all()
        assert old.ctx is preview.ctx is None
        assert all(entry.status is Status.DISABLED for entry in registry.plugins.values())
        assert package not in sys.modules
        assert not registry.tools and not registry.services and not registry.channels
        with pytest.raises(RuntimeError, match="studio"):
            ready()

        manifest.write_text('requires = []')
        (gallery / "plugin.toml").write_text("enabled = false")
        registry.load_all()
        assert registry.plugins["studio"].instance is not old
        assert registry.tools["ready"].fn()
        with pytest.raises(RuntimeError, match="studio"):
            ready()
    finally:
        registry.teardown()


@pytest.mark.parametrize("change", ["delete", "invalid", "rename", "manual"])
def test_rescan_retires_only_missing_discovered_plugins(ctx, tmp_path, change):
    import sys

    studio = tmp_path / "studio"
    studio.mkdir()
    (studio / "plugin.py").write_text(
        "from ely.kernel import Plugin, tool\n"
        "class Studio(Plugin):\n"
        "    @tool('Check readiness')\n"
        "    def ready(self): return self._require_context() is not None\n"
    )
    descriptor = studio / "plugin.toml"
    descriptor.write_text('provides = ["service:studio", "channel:studio"]')
    extra = tmp_path / "extra"
    extra.mkdir()
    (extra / "plugin.py").write_text("from ely.kernel import Plugin\nclass Extra(Plugin): pass\n")
    registry = Registry(ctx, [tmp_path])
    try:
        registry.load_all()
        original = registry.plugins["studio"].instance
        package = type(original).__module__
        ready = registry.tools["ready"].fn
        assert ready()
        standalone = registry.load(Manifest("independent", path=extra)).instance
        if change == "manual":
            replacement = registry.load(Manifest("studio", path=extra)).instance
        dependent = registry.load(Manifest("preview", requires=["studio"], path=extra)).instance
        assert dependent._require_context() is ctx
        if change == "invalid":
            descriptor.write_text("requires = [")
        elif change == "rename":
            descriptor.write_text('name = "gallery"')
        else:
            descriptor.unlink()
        registry.load_all()
        registry.load_all()
        assert standalone._require_context() is ctx
        assert original.ctx is None
        with pytest.raises(RuntimeError, match="studio"):
            ready()
        if change == "manual":
            assert registry.plugins["studio"].instance is replacement
            assert replacement._require_context() is dependent._require_context() is ctx
            return
        assert dependent.ctx is None
        assert registry.plugins["preview"].status is Status.DISABLED
        assert "studio" not in registry.services and "studio" not in registry.channels
        assert package not in sys.modules
        if change == "rename":
            assert registry.tools["ready"].owner == "gallery"
        else:
            assert "ready" not in registry.tools
        descriptor.write_text("enabled = true")
        registry.load_all()
        assert registry.tools["ready"].owner == "studio"
        assert registry.tools["ready"].fn()
    finally:
        registry.teardown()
