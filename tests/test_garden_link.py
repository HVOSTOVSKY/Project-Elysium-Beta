"""Linked private conversations contribute flowers without granting wider access."""

import sqlite3
from types import SimpleNamespace

import pytest

from ely.core.personal import owner_scopes
from modules.communications.local_web.garden import GardenMixin
from modules.communications.local_web.unified import UnifiedMixin


class Panel(GardenMixin, UnifiedMixin):
    role = "admin"


@pytest.fixture
def garden():
    panel = Panel()
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE episodes (
        id INTEGER PRIMARY KEY, scope TEXT, title TEXT, summary TEXT, sentiment TEXT,
        outcome TEXT, turns INTEGER, created REAL, why TEXT, mood TEXT)""")
    for i, scope in enumerate(("default", "web:local", "tg:42", "tg:43", "tg:-42",
                               "tg:42:topic", "web:guest", "telegram:42"), 1):
        db.execute("INSERT INTO episodes(id,scope,created,sentiment) VALUES (?,?,?,'positive')",
                   (i, scope, i))
    db.execute("INSERT INTO episodes(scope,sentiment) VALUES ('tg:42','negative')")
    db.execute("INSERT INTO episodes(scope,sentiment,summary) VALUES ('tg:42','neutral','ely-smoke')")
    settings = {"unified_chat": 1, "unified_recipient": "42"}

    def setting(scope, key, default=None):
        assert scope == "web:local"
        return settings.get(key, default)

    tg = SimpleNamespace(tg=SimpleNamespace(enabled=True, admin_chats=[42, 43]),
                         _owner=lambda: "42")
    plugins = {"telegram": SimpleNamespace(instance=tg)}
    panel.app = SimpleNamespace(registry=SimpleNamespace(plugins=plugins),
                                store=SimpleNamespace(db=db, user_setting=setting))
    try:
        yield panel, tg, settings
    finally:
        db.close()


def ids(panel):
    data = panel.garden()
    assert len(data["moments"]) == data["count"]
    return [item["id"] for item in data["moments"]]


def test_link_tracks_the_same_conversation_without_changing_owner_rights(garden):
    panel, _, settings = garden
    assert ids(panel) == [3, 2, 1]
    assert set(panel.owner_scopes()) == owner_scopes(panel.app) == {"default", "web:local"}
    settings["unified_chat"] = 0
    assert ids(panel) == [2, 1]
    settings["unified_chat"] = 1
    assert ids(panel) == [3, 2, 1]


@pytest.mark.parametrize("primary", [-42, "042", "42:topic", 0, "*", 43])
def test_other_chats_are_never_inferred_from_admin_list(garden, primary):
    panel, tg, _ = garden
    tg.tg.admin_chats = [primary, 42]
    tg._owner = lambda: str(primary)
    assert ids(panel) == [2, 1]


def test_no_live_link(garden):
    panel, tg, settings = garden
    settings.clear()
    assert ids(panel) == [2, 1]
    settings.update(unified_chat=1, unified_recipient="43")
    assert ids(panel) == [2, 1]
    settings["unified_recipient"] = "42"
    tg.tg.enabled = False
    assert ids(panel) == [2, 1]
    tg.tg.enabled = True
    tg._owner = lambda: None
    assert ids(panel) == [2, 1]
    panel.app.registry.plugins.clear()
    assert ids(panel) == [2, 1]


def test_guest_cannot_read_even_local_flowers(garden):
    panel, _, _ = garden
    panel.role = "guest"
    assert ids(panel) == []
