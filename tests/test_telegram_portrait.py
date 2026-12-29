"""A private character portrait uses the selected sheet and the original Telegram topic."""

from unittest.mock import Mock

import pytest
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def hero(c, room=72, thread=7):
    gm = c.app.registry.plugins["gm"].instance
    scope = f"telegram:{room}" + (f"#t{thread}" if thread else "")
    token = set_scope(scope)
    try:
        gm.gm_create("crew", world="Station", hero="Kit")
        gm.gm_hero("crew", "P2", "Jo", "pilot", 13)
    finally:
        reset_scope(token)
    dest = {"room": room, "user": room, "thread": thread}
    c.send(**dest)
    c.tap(next(label for label in c.buttons() if "Kit" in label), **dest)
    c.tap(c.t["btn_roster"], **dest)
    c.tap(next(label for label in c.buttons() if "Jo" in label), **dest)
    return c.tap(c.t["btn_portrait"], **dest)


def test_portrait_without_studio_and_guest(bot):
    with bot() as c:
        for room in (72, 73):
            text = hero(c, room)
            assert "Jo" in text and "pilot" in text and "Kit" not in text
            assert c.t["btn_draw_portrait"] not in c.buttons()
            assert c.t["btn_refresh"] in c.buttons()


@pytest.mark.parametrize("bot", [" comfyui imagegen"], indirect=True)
@pytest.mark.parametrize(
    "case", ["ok", "revoke", "changed", "bad_ack", "no_model", "cancel"]
)
def test_private_hero_portrait(bot, tmp_path, monkeypatch, case):
    with bot() as c:
        from plugins.imagegen.registry import Entry

        image = c.app.registry.plugins["imagegen"].instance
        tg = c.transport.rich
        scope = "telegram:72#t7"
        image.take_frame(
            {"scope": scope, "prompt": "old lake", "reference": "previous", "seed": 42}
        )
        image._prompted_negative[scope] = "previous negative"
        model = tmp_path / "test.safetensors"
        model.touch()
        entry = Entry(
            path=str(model),
            name=model.name,
            title="Test",
            kind="checkpoints",
            base="SDXL",
        )
        monkeypatch.setattr(
            image.registry, "entries", [] if case == "no_model" else [entry]
        )
        engine = Mock(models_root=tmp_path)
        engine.check.return_value = True
        monkeypatch.setattr(image, "_engine", lambda: engine)
        monkeypatch.setattr(image, "_models_service", lambda: None)
        monkeypatch.setattr(image, "_passport", Mock())
        monkeypatch.setattr(image, "_translate", lambda text: text)
        monkeypatch.setattr(c.app, "agent", lambda **kw: pytest.fail("chat turn"))
        path = tmp_path / "imagegen" / "out" / "portrait.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"portrait")

        def worker(req, engine):
            if case == "revoke":
                tg.tg.admin_chats.clear()
            return {"ok": True, "path": str(path)}

        render = Mock(side_effect=worker)
        monkeypatch.setattr(image, "_run_worker", render)
        tg.bot.upload = Mock(
            return_value={
                "message_id": 9,
                "message_thread_id": 6 if case == "bad_ack" else 7,
            }
        )
        text = hero(c)
        assert "Jo" in text and "pilot" in text and "Kit" not in text
        confirm = c.buttons()[c.t["btn_draw_portrait"]]
        assert not render.called and not tg.bot.upload.called
        if case == "cancel":
            c.tap(c.t["btn_cancel_portrait"], room=72)
        if case == "changed":
            token = set_scope(scope)
            try:
                c.app.registry.plugins["gm"].instance.gm_hero(
                    "crew", "P3", "Mira", "pilot", 12
                )
            finally:
                reset_scope(token)
        assert c.t["stale"] in c.send(room=72, thread=8, button=confirm)
        assert c.t["stale"] in c.send(room=73, user=73, button=confirm)
        result = c.send(room=72, button=confirm)
        assert str(tmp_path) not in result
        assert c.t["stale"] in c.send(room=72, button=confirm)
        assert image.last_frame(scope)["reference"] == "previous"
        assert image.prepared_prompt(scope) == ("old lake", "previous negative")
        if case in ("changed", "cancel", "no_model"):
            assert not render.called and not tg.bot.upload.called
            assert c.t["portrait_failed" if case == "no_model" else "stale"] in result
            return
        assert render.call_count == 1, result
        req = render.call_args.args[0]
        assert "Jo" in req.prompt and "pilot" in req.prompt
        assert not req.reference and "previous" not in req.negative
        assert (req.width, req.height) == (832, 1472)
        assert "extra fingers" in req.negative
        if case == "revoke":
            assert not tg.bot.upload.called
        else:
            assert tg.bot.upload.call_count == 1
            assert tg.bot.upload.call_args.kwargs == {"thread": 7}
        assert c.t["portrait_sent" if case == "ok" else "portrait_failed"] in result


@pytest.mark.parametrize("bot", [" comfyui imagegen"], indirect=True)
def test_portrait_permissions_in_main_chat(bot):
    with bot() as c:
        hero(c, 73, None)
        assert c.t["btn_draw_portrait"] not in c.buttons()
        hero(c, 72, None)
        confirm = c.buttons()[c.t["btn_draw_portrait"]]
        c.transport.rich.attachments = False
        assert c.t["stale"] in c.send(room=72, thread=None, button=confirm)
        c.transport.rich.attachments = True
        assert c.t["stale"] in c.send(room=72, thread=None, button=confirm)
