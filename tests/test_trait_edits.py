"""Trait edits must report the persisted result in the current conversation."""

import logging
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from ely.kernel.bus import Event
from modules.companion.traits.plugin import TraitsPlugin

TEXT = "Люблю записывать шум дождя"


@contextmanager
def profile(home, events):
    store = Store(home / "traits.db")
    plugin = TraitsPlugin()
    plugin.setup(SimpleNamespace(
        cfg=SimpleNamespace(locale="ru", traits={}), store=store,
        log=logging.getLogger("trait-edits"),
        bus=SimpleNamespace(emit=lambda name, **data: events.append((name, data))),
    ))
    token = set_scope("default")
    try:
        yield plugin
    finally:
        reset_scope(token)
        plugin.teardown()
        store.db.close()


def prompt(plugin):
    event = Event("prompt.build", {"role": "admin", "scope": "web:local", "session": "web-local"})
    plugin.tell_traits(event)
    return "\n".join(event.data.get("chunks", []))


def test_ignored_retirement_keeps_active_trait_until_successful_retry(tmp_path):
    events = []
    with profile(tmp_path, events) as plugin:
        key = plugin.store.trait_add("default", "preference", TEXT)
        plugin.store.db.execute(
            "CREATE TEMP TRIGGER skip_once BEFORE UPDATE ON traits BEGIN SELECT RAISE(IGNORE); END"
        )
        with pytest.raises(ValueError, match=f"Не удалось отменить черту #{key}"):
            plugin.trait_retire(key)
        assert TEXT in prompt(plugin)
        assert not plugin.store.traits("default", "retired")
        assert not events
    with profile(tmp_path, events) as plugin:
        assert TEXT in prompt(plugin)
        assert "отменена" in plugin.trait_retire(key)
        assert "уже отменена" in plugin.trait_retire(key)
        assert events == [("traits.changed", {"what": "retired", "text": TEXT, "trait_id": key})]
    with profile(tmp_path, events) as plugin:
        assert TEXT not in prompt(plugin)
        assert [row["id"] for row in plugin.store.traits("default", "retired")] == [key]


@pytest.mark.parametrize("bad", [True, False, 1.25, "1.25", "1_0", [], None, "", "0", "9" * 25])
def test_invalid_identifier_never_selects_an_existing_trait(tmp_path, bad):
    events = []
    with profile(tmp_path, events) as plugin:
        for n in range(10):
            plugin.store.trait_add("default", "preference", f"{TEXT} {n}")
        before = plugin.store.traits("default")
        reply = plugin.trait_retire(bad)
        assert not events
        assert plugin.store.traits("default") == before
        assert "номер" in reply.lower()


def test_exact_number_and_scope_required_to_retire(tmp_path):
    events = []
    with profile(tmp_path, events) as plugin:
        key = plugin.store.trait_add("default", "preference", TEXT)
        other = plugin.store.trait_add("guest", "preference", TEXT)
        token = set_scope("guest")
        try:
            assert "нет черты" in plugin.trait_retire(key)
            assert not events
            assert "отменена" in plugin.trait_retire(str(other))
        finally:
            reset_scope(token)
        assert TEXT in prompt(plugin)
        assert "отменена" in plugin.trait_retire(f"  {key} ")
        assert [data["trait_id"] for _, data in events] == [other, key]


@pytest.mark.parametrize("bad", [None, "?", "inf", b"NaN", 1e100, -1])
def test_unreadable_date_keeps_personal_and_local_context_without_changing_rows(tmp_path, bad):
    local = "Проверяю факты перед спором"
    older = "Сохраняю исходную запись песни"
    with profile(tmp_path, []) as plugin:
        store = plugin.store
        store.trait_add("default", "preference", TEXT, created=1_700_000_001)
        store.trait_add("web:local", "principle", local, created=1_700_000_002)
        key = store.trait_add("default", "decision", older, origin="private diary")
        store.trait_add("guest", "preference", "foreign record", created=1_700_000_003)
        store.db.execute("UPDATE traits SET created=? WHERE id=?", (bad, key))
        store.db.commit()
        before = store.traits("default")
        context = prompt(plugin)
        assert context.index(older) < context.index(TEXT) < context.index(local)
        assert "foreign record" not in context and "private diary" not in context
        summary = plugin.traits()
        assert older in summary and TEXT in summary and "с ?," in summary
        assert store.traits("default") == before
        assert store.trait_set_status(key, "retired")
        store.db.execute("UPDATE traits SET retired_at=? WHERE id=?", (bad, key))
        store.db.commit()
        assert older in plugin.traits("retired")
        assert older not in prompt(plugin)


def test_broken_dates_do_not_displace_recent_dated_traits_at_the_limit(tmp_path):
    with profile(tmp_path, []) as plugin:
        store = plugin.store
        store.trait_add("default", "preference", TEXT, created=1_700_000_001)
        for i in range(14):
            key = store.trait_add("default", "decision", f"Архивная запись {i}")
            store.db.execute("UPDATE traits SET created='unknown' WHERE id=?", (key,))
        store.db.commit()
        context = prompt(plugin)
        assert TEXT in context
        assert context.count("Архивная запись") == 11
        assert "Архивная запись 13" in context and "Архивная запись 0" not in context
        listing = plugin.traits(limit=1)
        assert TEXT in listing and "Архивная запись" not in listing


def test_rejected_insert_cannot_borrow_an_unrelated_rowid(tmp_path):
    with profile(tmp_path, []) as plugin:
        db = plugin.store.db
        db.execute("CREATE TEMP TABLE other (id INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO other (id) VALUES (97)")
        db.execute("CREATE TEMP TRIGGER skip_insert BEFORE INSERT ON traits BEGIN SELECT RAISE(IGNORE); END")
        with pytest.raises(ValueError, match="Не удалось записать"):
            plugin.store.trait_add("default", "preference", TEXT)
        assert not plugin.store.traits("default")
    with profile(tmp_path, []) as plugin:
        assert not plugin.store.traits("default")
        key = plugin.store.trait_add("default", "preference", TEXT)
        assert [r["id"] for r in plugin.store.traits("default")] == [key]
        assert not plugin.store.traits("web:local")


def test_panel_and_diary_do_not_report_ignored_traits(tmp_path):
    from unittest.mock import Mock

    from modules.communications.local_web.plugin import LocalWebPlugin
    from plugins.will.plugin import WillPlugin

    events = []
    with profile(tmp_path, events) as plugin:
        app = SimpleNamespace(store=plugin.store, registry=SimpleNamespace(
            plugins={"traits": SimpleNamespace(instance=plugin)}))
        panel = SimpleNamespace(app=app)
        will = SimpleNamespace(app=app, repeated_trait=Mock(return_value=True),
                               trait_kept=Mock(), log=Mock(), mood={})
        data = {"action": "add", "text": TEXT, "origin": "Вечер у окна"}
        db = plugin.store.db
        db.execute("CREATE TEMP TRIGGER skip_insert BEFORE INSERT ON traits BEGIN SELECT RAISE(IGNORE); END")
        with pytest.raises(ValueError, match="Не удалось записать"):
            LocalWebPlugin.traits_action(panel, data)
        WillPlugin._keep_trait(will, TEXT, "2026-12-30")
        will.trait_kept.assert_not_called()
        assert not events
        db.execute("DROP TRIGGER skip_insert")
        WillPlugin._keep_trait(will, TEXT, "2026-12-30")
        will.trait_kept.assert_called_once_with(TEXT)
        assert len(events) == 1
        assert "записана" in LocalWebPlugin.traits_action(panel, data)["result"]
