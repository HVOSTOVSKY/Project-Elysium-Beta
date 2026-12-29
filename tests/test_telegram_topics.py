"""Route real polling updates through the installed game, inbox and delivery journal."""

from contextlib import closing, contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import NotSubmitted, Transport
from ely.conversation import Conversations
from ely.kernel.config import Config


@pytest.fixture()
def bot(tmp_path, monkeypatch, request):
    prepare(tmp_path, monkeypatch, "gm telegram" + getattr(request, "param", ""))
    cfgfile = tmp_path / "ely.toml"
    with cfgfile.open("a") as fp:
        fp.write(
            'enabled=true\nadmin_chats=["72"]\nattachments=true\ngame_groups={"-1007"=["72","73"]}\n'
        )
    cfg = Config.load(cfgfile)
    sent, updates = [], []
    seq = 0
    state = SimpleNamespace(
        sent=sent, fail=False, fallback=False, bad_ack=False, cfg=cfg
    )

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            batch = updates[:]
            updates.clear()
            return {"ok": True, "result": batch}
        if url.endswith("answerCallbackQuery"):
            return {"ok": True}
        assert url.endswith(("sendRichMessage", "sendMessage"))
        if state.fail:
            raise NotSubmitted("not submitted")
        if state.fallback and url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        sent.append(data)
        result = {"message_id": len(sent), "chat": {"id": int(data["chat_id"])}}
        if "message_thread_id" in data:
            result["message_thread_id"] = (
                999 if state.bad_ack else data["message_thread_id"]
            )
        return {"ok": True, "result": result}

    def send(
        text="/game",
        *,
        room=-1007,
        user=72,
        thread=7,
        button=None,
        reply=None,
        forum=True,
        extra=None,
    ):
        nonlocal seq
        seq += 1
        private = room > 0
        message = {
            "chat": {
                "id": room,
                "type": "private" if private else "supergroup",
                "is_forum": forum,
            },
            "message_id": 1000 + seq,
        }
        if thread is not None:
            message["message_thread_id"] = thread
        if reply:
            message["reply_to_message"] = {
                "message_id": reply,
                "from": {"is_bot": True},
            }
        if extra:
            message.update(extra)
        actor = {"id": user}
        payload = (
            {
                "callback_query": {
                    "id": str(seq),
                    "from": actor,
                    "message": message,
                    "data": button,
                }
            }
            if button
            else {"message": {**message, "from": actor, "text": text}}
        )
        updates.append({"update_id": seq, **payload})
        n = len(sent)
        state.transport.poll()
        if n == len(sent):
            return ""
        assert sent[-1]["chat_id"] == str(room)
        assert sent[-1].get("message_thread_id") == thread
        return sent[-1].get("text") or sent[-1]["rich_message"]["markdown"]

    def buttons():
        return {
            b["text"]: b["callback_data"]
            for row in sent[-1]["reply_markup"]["inline_keyboard"]
            for b in row
        }

    def tap(label, **kw):
        return send(button=buttons()[label], **kw)

    def field(label, value, **kw):
        tap(label, **kw)
        return send(value, reply=len(sent), **kw)

    @contextmanager
    def reopen():
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            state.transport = Transport(
                chat, "telegram", {"users": [72, 73]}, "fixture", api
            )
            state.app, state.chat = app, chat
            state.t = chat.labels["game"]
            state.b = state.t["builder"]
            yield state

    state.send, state.tap, state.buttons, state.field = send, tap, buttons, field
    return reopen


def test_group_requires_opt_in_and_cannot_reach_private_tools(bot):
    with bot() as c:
        for kwargs in (
            {"room": -1008},
            {"forum": False},
            {"user": 74},
            {"thread": 0},
            {"thread": True},
            {"thread": "8"},
        ):
            assert not c.send(**kwargs)
        for text in ("Hello", "/memory", "/gm list", "/start", "/lesson", "/stop"):
            assert not c.send(text)
        assert not c.send(button="nav:nav.x:0:0")
        assert not c.sent
        assert c.t["btn_parties"] in c.send()
        assert c.b["open"] in c.buttons()
        c.cfg.telegram.game_groups.clear()
        assert not c.send()
        assert not c.tap(c.b["open"])


def test_group_shares_game_until_owner_enables_separate_tables(bot):
    with bot() as c:
        c.send()
        toggle = c.buttons()[c.t["topics_on"]]
        assert c.t["stale"] in c.send(button=toggle, user=73)
        c.send()
        c.tap(c.b["open"])
        c.field(c.b["world"], "Estuary")
        c.field(c.b["premise"], "Board the ferry")
        c.field(c.b["hero"], "Kai")
        c.tap(c.b["start"])
        assert c.t["btn_portrait"] not in c.buttons()
        assert c.t["btn_profile"] not in c.buttons()
        c.tap(c.t["btn_sit"])
        assert "Kai" in c.send("wait 15 min", user=73, thread=8)
        assert c.send(button=toggle)
        assert c.t["topics_on"] not in c.buttons()
        c.send()
        c.tap(c.t["btn_leave"])
        c.send()
        c.tap(c.t["topics_on"])
        assert c.t["topics_off"] in c.buttons()
        assert "Kai" not in str(c.buttons())
        c.send(thread=1)
        assert "Kai" in str(c.buttons())
        c.send(thread=7)
        c.tap(c.b["open"])
        c.field(c.b["world"], "The pass")
        c.field(c.b["premise"], "Find a route")
        c.field(c.b["hero"], "Ira")
        c.tap(c.b["start"])
        c.tap(c.t["btn_sit"])
    with bot() as c:
        assert not c.send("wait 15 min", user=73, thread=8)
        assert "Ira" in c.send("wait 15 min", user=73, thread=7)
        c.send(user=73, thread=8)
        assert "Ira" not in str(c.buttons()) and "Kai" not in str(c.buttons())
        assert c.t["topics_off"] not in c.buttons()
        c.send(thread=7)
        c.tap(c.t["btn_leave"], thread=7)
        c.send(thread=8)
        c.tap(c.t["topics_off"], thread=8)
        assert "Kai" in str(c.buttons()) and "Ira" not in str(c.buttons())
        c.tap(c.t["topics_on"], thread=8)
        c.send(thread=7)
        assert "Ira" in str(c.buttons()) and "Kai" not in str(c.buttons())
        assert (
            len(
                c.app.store.db.execute(
                    "SELECT DISTINCT scope FROM gm_campaign"
                ).fetchall()
            )
            == 2
        )


def test_topic_buttons_and_replies_are_bound_to_their_origin(bot):
    with bot() as c:
        c.send()
        key = c.buttons()[c.b["open"]]
        assert c.t["stale"] in c.send(button=key, thread=8)
        assert c.t["stale"] in c.send(button=key, room=72)
        c.send(button=key)
        c.tap(c.b["world"])
        n = len(c.sent)
        assert not c.send("Other world", reply=n, thread=8)
        assert not c.send("Other author", reply=n, user=73)
        assert "Our world" in c.send("Our world", reply=n)


def test_retry_keeps_topic_after_restart_and_respects_membership(bot):
    with bot() as c:
        c.fail = True
        with pytest.raises(NotSubmitted):
            c.send()
        c.fail = False
        c.fallback = True
    with bot() as c:
        c.transport.poll()
        assert len(c.sent) == 1 and c.sent[-1]["message_thread_id"] == 7
        c.tap(c.b["open"])
        c.fail = True
        with pytest.raises(NotSubmitted):
            c.send(thread=8, user=73)
        c.cfg.telegram.game_groups["-1007"].remove("73")
        c.fail = False
    with bot() as c:
        c.transport.poll()
        assert len(c.sent) == 2


def test_unconfirmed_thread_does_not_retry_or_bind_buttons(bot):
    with bot() as c:
        c.bad_ack = True
        with pytest.raises(OSError):
            c.send()
        c.transport.poll()
        assert len(c.sent) == 1
        assert (
            c.transport.db.execute("SELECT part FROM channel_delivery").fetchone()[0]
            == -4
        )


def test_private_topic_replies_scope_and_generated_file(bot, tmp_path, monkeypatch):
    with bot() as c:
        tg = c.transport.rich
        image = tmp_path / "imagegen" / "out" / "poster.png"
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b"art")
        tg.bot.upload = Mock(return_value={"message_id": 8, "message_thread_id": 7})
        scopes = []

        def agent(**kw):
            scopes.append(kw["scope"])

            def ask(text):
                if text == "draw":
                    event = c.app.bus.emit(
                        "media.ready",
                        paths=[str(image)],
                        source="imagine",
                        scope=kw["scope"],
                    )
                    assert event.get("delivered") == 1
                return SimpleNamespace(text="reply")

            return SimpleNamespace(ask=ask, close=lambda: None)

        monkeypatch.setattr(c.app, "agent", agent)
        assert c.send("draw", room=72) == "reply"
        assert tg.bot.upload.call_args.kwargs == {"thread": 7}
        assert c.send("main", room=72, thread=None) == "reply"
        assert scopes == ["telegram:72#t7", "telegram:72"]


def test_group_menu_registers_only_game_and_checks_the_bot_name(bot):
    with bot() as c:
        requests = []
        base = c.transport.call

        def capture(method, url, headers, data):
            if url.endswith("getMe"):
                return {"ok": True, "result": {"username": "Game_TestBot"}}
            if url.endswith("setMyCommands"):
                requests.append(data)
                return {"ok": True}
            return base(method, url, headers, data)

        c.transport.call = capture
        c.transport._register_shortcuts()
        assert requests[0]["scope"]["type"] == "all_private_chats"
        assert requests[1]["scope"] == {"type": "chat", "chat_id": -1007}
        assert [item["command"] for item in requests[1]["commands"]] == ["game"]
        assert not c.send("/game@AnotherBot")
        assert c.t["btn_parties"] in c.send("/game@game_testbot")


def test_queued_stop_and_albums_are_local_to_the_topic(bot):
    import json

    with bot() as c:
        box = c.transport.inbox
        box.background = True
        for n, t in enumerate([7, 8], 1):
            box.accept(n, "72", "72", "wait", n, thread=t)
            box.accept(
                n + 10,
                "72",
                "72",
                None,
                n + 10,
                thread=t,
                attachment={"photo": [{"file_id": str(t)}], "media_group_id": "123"},
            )
        rows = c.transport.db.execute("SELECT payload FROM telegram_inbox").fetchall()
        assert len(rows) == 4
        box.accept(4, "72", "72", "/stop", 4, thread=7)
        rows = [
            json.loads(r[0])
            for r in c.transport.db.execute("SELECT payload FROM telegram_inbox")
        ]
        assert [r["thread"] for r in rows] == [8, 8, 7]
        assert list(rows[1]["attachment"]["album"]) == ["12"]


def test_private_draft_voice_and_multi_part_fallback_keep_topic(
    bot, tmp_path, monkeypatch
):
    from threading import Event

    with bot() as c:
        c.fallback = True
        t = c.transport
        tg = t.rich
        message = "A long answer to the player. " * 160
        path = tmp_path / "speech" / "reply.ogg"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"audio")
        voice = SimpleNamespace(
            ready=lambda: True,
            asks_voice=lambda _: True,
            skip_voice_reply=lambda _: False,
            speak=lambda _: path,
            out=path.parent,
        )
        c.app.registry.services["tts"] = voice
        ready = Event()

        def upload(*args, **kwargs):
            ready.set()
            return {"message_id": 100, "message_thread_id": 7}

        tg.bot.upload = Mock(side_effect=upload)
        tg.bot.draft = Mock(return_value=True)

        def agent(**kw):
            def ask(text):
                kw["on_event"]("text_delta", {"text": message[:95]})
                return SimpleNamespace(text=message)

            return SimpleNamespace(ask=ask, close=lambda: None)

        monkeypatch.setattr(c.app, "agent", agent)
        c.send("speak", room=72)
        assert len(c.sent) >= 3 and all(d.get("message_thread_id") == 7 for d in c.sent)
        assert tg.bot.draft.call_args.kwargs == {"thread": 7}
        assert ready.wait(3)
        assert tg.bot.upload.call_args.kwargs == {"thread": 7}


def test_idle_forum_conversation_and_forwards_do_not_enter_the_queue(bot):
    with bot() as c:
        c.transport.inbox.background = True
        c.send("A personal note")
        c.send("/game", extra={"forward_origin": {"type": "channel"}})
        c.send("/game", extra={"sender_chat": {"id": -1007}})
        c.send("/game", extra={"via_bot": {"id": 5}})
        assert not c.transport.db.execute("SELECT 1 FROM telegram_inbox").fetchone()
        c.send()
        assert (
            c.transport.db.execute("SELECT count(*) FROM telegram_inbox").fetchone()[0]
            == 1
        )
        c.cfg.telegram.enabled = False
        c.transport.inbox.drain()
        assert not c.sent


def test_reply_channel_is_rechecked_between_parts(bot, monkeypatch):
    with bot() as c:
        base = c.transport.call

        def capture(method, url, headers, data):
            result = base(method, url, headers, data)
            if url.endswith("sendRichMessage"):
                c.cfg.telegram.game_groups.clear()
            return result

        c.transport.call = capture
        monkeypatch.setattr(c.chat, "reply", lambda *args, **kw: "long story. " * 600)
        c.send()
        assert len(c.sent) == 1
        assert not c.transport.db.execute("SELECT 1 FROM channel_pending").fetchone()
