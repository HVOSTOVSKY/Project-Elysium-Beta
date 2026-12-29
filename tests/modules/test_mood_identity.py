"""Only the explicitly linked owner of the registered channel shares mood."""

from types import SimpleNamespace as NS

import pytest

from ely.core.store import Store
from modules.companion.affect.plugin import AffectPlugin


@pytest.mark.parametrize("prefix", ["telegram", "tg"])
def test_mood_follows_the_telegram_transport(tmp_path, prefix):
    store = Store(tmp_path / "ely.db")
    cfg = NS(enabled=True, admin_chats=[72, 73], allowed_chats=[72, 73], mood_chat="")
    tg = NS(private_scope_prefix=prefix, tg=cfg)
    channel = NS(channels={"telegram": tg}, plugins={"telegram": NS(instance=tg)})
    affect = AffectPlugin()
    try:
        affect.setup(
            NS(store=store, cfg=NS(affect={}), bus=NS(emit=lambda *a, **kw: None))
        )
        affect.app = NS(registry=channel)
        owner = f"{prefix}:72"
        other = "tg:72" if prefix == "telegram" else "telegram:72"
        assert affect.canonical_scope(owner) == owner
        cfg.mood_chat = "73"
        assert affect.canonical_scope(f"{prefix}:73") == f"{prefix}:73"
        cfg.mood_chat = "72"
        assert affect.canonical_scope(owner) == "default"
        affect.nudge(owner, {"valence": 0.6}, "Finished a project")
        assert affect.snapshot("web:local")["valence"] > 0.4
        for scope in (
            other,
            f"{prefix}:73",
            f"{owner}#t2",
            f"{prefix}:072",
            "web:guest",
        ):
            assert affect.canonical_scope(scope) == scope
            assert affect.snapshot(scope)["valence"] == 0
        channel.channels["telegram"] = NS(private_scope_prefix=prefix, tg=cfg)
        assert affect.canonical_scope(owner) == owner
        assert affect.canonical_scope(other) == other
        channel.channels["telegram"] = tg
        cfg.enabled = False
        assert affect.canonical_scope(owner) == owner
        cfg.enabled = True
        cfg.allowed_chats = [73]
        assert affect.canonical_scope(owner) == owner
        cfg.allowed_chats = [72, 73]
        cfg.admin_chats.reverse()
        assert affect.canonical_scope(owner) == owner
        cfg.admin_chats.reverse()
        cfg.mood_chat = ""
        assert affect.canonical_scope(owner) == owner
    finally:
        store.db.close()
