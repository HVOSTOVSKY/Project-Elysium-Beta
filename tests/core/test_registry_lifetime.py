"""Plugin lifetime and stale references after reload or shutdown."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.kernel import Bus, Context, Manifest, Plugin, Status, hook, tool
from ely.kernel.registry import Registry


@pytest.fixture
def registry(tmp_path, monkeypatch):
    bus = Bus()
    ctx = Context(None, bus, [], None, tmp_path, llm=Mock())
    reg = Registry(ctx, [])

    class Sample(Plugin):
        @tool("Record a call")
        def record(self):
            ctx.store.append(("tool", self.manifest.name))

        @hook("sample")
        def listen(self, event):
            ctx.store.append(("event", self.manifest.name))

        def teardown(self):
            ctx.store.append(("stop", self.manifest.name))
            super().teardown()

    module = SimpleNamespace(Sample=Sample, __name__=__name__)
    monkeypatch.setattr(reg, "_import", lambda manifest: module)
    try:
        yield reg
    finally:
        reg.teardown()
        bus.close()


def test_shutdown_removes_contributions_once(registry):
    entry = registry.load(Manifest("sample", provides=["service:test", "channel:test"]))
    assert entry.status is Status.LOADED
    registry.tools["record"].fn()
    registry.ctx.bus.emit_sync("sample")
    assert registry.ctx.store == [("tool", "sample"), ("event", "sample")]
    registry.teardown()
    registry.teardown()
    registry.ctx.bus.emit_sync("sample")
    assert registry.ctx.store[2:] == [("stop", "sample")]
    assert not registry.ctx.bus.listeners()
    assert not registry.tools and not registry.services and not registry.channels
    registry.ctx.llm.remove_extensions_of.assert_called_once_with("sample")
    assert entry.instance is None
    assert entry.status is Status.DISABLED


def test_reload_invalidates_cached_tool_and_inflight_listener(registry):
    manifest = Manifest("sample")
    registry.load(manifest)
    cached = registry.tools["record"].fn
    bus = registry.ctx.bus

    def replace(event):
        bus.off("reload")
        registry.load(manifest)

    bus.on("sample", replace, owner="reload", priority=1)
    bus.emit_sync("sample")
    assert registry.ctx.store == [("stop", "sample")]
    with pytest.raises(RuntimeError, match="sample"):
        cached()
    bus.emit_sync("sample")
    registry.tools["record"].fn()
    assert registry.ctx.store[1:] == [("event", "sample"), ("tool", "sample")]
    assert registry.plugins["sample"].failures == 0


@pytest.mark.parametrize("enabled", [True, False])
def test_lost_dependency_unloads_dependents(registry, monkeypatch, enabled):
    base = registry.load(Manifest("storage"))
    child = registry.load(Manifest("assistant", requires=["storage"]))
    leaf = registry.load(Manifest("client", requires=["assistant"]))
    assert all(e.instance for e in (base, child, leaf))
    if enabled:
        monkeypatch.setattr(registry, "_import", Mock(side_effect=ImportError("missing")))
    registry.load(Manifest("storage", enabled=enabled))
    for entry in (child, leaf):
        assert entry.status is Status.DISABLED
        assert entry.instance is None
        assert entry.manifest.requires[0] in entry.error
    assert not registry.ctx.bus.listeners()
    assert not registry.tools
    registry.ctx.llm.remove_extensions_of.assert_any_call("client")
    registry.ctx.llm.remove_extensions_of.assert_any_call("assistant")
