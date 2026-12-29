"""Integration checks for the optional Telegram catalog in a clean profile."""

import json
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


def catalog(tmp_path):
    root = tmp_path / "stickers"
    (root / "Demo").mkdir(parents=True)
    (root / "active").write_text("Demo")
    rows = [
        {
            "emotion": f"key-{n}",
            "file_id": f"F{n}",
            "when": f"scene-{n}",
            "rare": n >= 25,
        }
        for n in range(40)
    ]
    rows[0].update(owner_only=True)
    rows[1].update(words="happy радость")
    (root / "Demo" / "pack.json").write_text(json.dumps({"stickers": rows}))
    return root


def test_catalog_from_installed_channel(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web")
    cfg.telegram.admin_chats = ["72"]
    root = catalog(tmp_path)
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        web = app.registry.plugins["local_web"].instance
        assert len(tg.learning_catalog().rows) == 40
        assert len(tg.active_sticker_pack().rows) == 39
        assert web.sticker_catalog({"q": ["радость"]})["items"][0]["id"] == "F1"
        assert "key-0 →" not in tg.list_stickers("*")
        assert "key-39 →" in tg.list_stickers("*", 36)
        assert "key-39 →" not in tg.list_stickers()
        token = set_scope("telegram:72")
        try:
            assert "key-0 →" in tg.list_stickers("*")
            assert tg.active_sticker_pack().pick("happy") == "F1"
            assert not tg.active_sticker_pack().pick("not happy")
            tg.tg.stickers = {"legacy": "saved"}
            (root / "active").write_text("../stickers/Demo")
            assert not tg.active_sticker_pack().rows
            assert "legacy" not in tg.list_stickers()
            (root / "active").unlink()
            assert "legacy" in tg.list_stickers()
        finally:
            reset_scope(token)


def test_sticker_send_only_charges_success_and_persists(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.telegram.admin_chats = ["72"]
    catalog(tmp_path)
    sent = []
    token = set_scope("telegram:72")
    try:
        with closing(App(cfg)) as app:
            tg = app.registry.channels["telegram"]
            tg.bot = SimpleNamespace(
                sticker=lambda *_: (_ for _ in ()).throw(OSError("offline"))
            )
            with pytest.raises(OSError):
                tg.send_sticker("key-1")
            tg.bot.sticker = lambda *args: sent.append(args)
            assert tg.send_sticker("happy") == "OK"
            assert tg.send_sticker("key-2") != "OK"
        with closing(App(cfg)) as app:
            tg = app.registry.channels["telegram"]
            tg.bot = SimpleNamespace(sticker=lambda *args: sent.append(args))
            assert tg.send_sticker("key-2") != "OK"
            assert sent == [(72, "F1")]
    finally:
        reset_scope(token)


def test_gap_only_counts_new_incoming_messages_after_restart(tmp_path):
    from modules.communications.telegram.sticker_pack import Gap

    path = tmp_path / "usage.json"
    gap = Gap(path=path, min_turns=4)
    gap.turn(72, 10)
    gap.sent("72", now=1000, file_id="joy")
    for message in (10, 11, 12):
        gap.turn(72, message)
    gap = Gap(path=path, min_turns=4)
    for message in (11, 12, 0, -1, True, 13):
        gap.turn("72", message)
    assert gap.turns["72"] == 3
    assert gap.allow(72, now=9000, file_id="hug")
    gap.turn("72", 14)
    assert not gap.allow(72, now=9000, file_id="hug")
