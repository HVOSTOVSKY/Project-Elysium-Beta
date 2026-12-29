"""Exercise streamed game replies through the installed Telegram inbox."""

import json
from unittest.mock import Mock

import pytest
from test_telegram_topics import bot as bot

from ely.core.llm import Reply

FIRST = "За причалом уже погасли фонари, на воде дрожит свет маяка."
NEXT = "Паром медленно подходит к последнему деревянному столбу."


def table(c, room):
    opts = {"room": room}
    c.send(**opts)
    c.tap(c.b["open"], **opts)
    c.field(c.b["world"], "Порт", **opts)
    c.field(c.b["premise"], "Найти капитана", **opts)
    c.field(c.b["hero"], "Ира", **opts)
    c.tap(c.b["start"], **opts)
    tg = c.transport.rich
    api = tg.bot
    api.draft = Mock(return_value=True)
    api.send = Mock(
        return_value={
            "message_id": 51,
            "chat": {"id": room},
            "message_thread_id": 7,
        }
    )
    api.edit = Mock(return_value=51)
    api.delete = Mock()
    return api


@pytest.mark.parametrize("room", [-1007, 72])
@pytest.mark.parametrize("scene", ["ask", "play"])
def test_game_preview_uses_current_table_only(bot, monkeypatch, room, scene):
    with bot() as c:
        api = table(c, room)
        seen = []
        monkeypatch.setattr("ely.core.loop.STREAM_EVERY", 0)

        def chat(messages, tools=None, on_delta=None, **kwargs):
            assert not tools
            seen.append(kwargs.get("preset"))
            if scene == "play":
                if "verb" in messages[0]["content"]:
                    assert not on_delta
                    return Reply(
                        content='{"verb":"look","argument":"-"}', finish="stop"
                    )
                result = json.dumps(
                    {"narration": FIRST + " " + NEXT, "choices": ["Изучить карту"]},
                    ensure_ascii=False,
                )
                chunks = [result[:30], result[: result.index(NEXT) + 3], result]
            else:
                result = FIRST + "\n" + NEXT
                chunks = [FIRST[:20], FIRST + "\nПа", result + "\n[ЗАПИСИ]\nзакрыто"]
            for chunk in chunks:
                if on_delta:
                    on_delta(chunk)
            if scene == "ask":
                result += "\n[ЗАПИСИ]\nзакрыто"
            return Reply(content=result, finish="stop")

        monkeypatch.setattr(c.app.llm, "chat", chat)
        monkeypatch.setattr(c.app.llm, "count", lambda text: len(text) // 3)
        if scene == "ask":
            answer = c.field(c.t["btn_ask"], "Что видно с берега?", room=room)
        else:
            c.tap(c.t["btn_sit"], room=room)
            answer = c.send("Изучаю дальний причал", room=room)
        assert seen and FIRST in answer and NEXT in answer, (seen, answer)
        assert "закрыто" not in answer
        if scene == "ask":
            saved = c.transport.db.execute("SELECT answer FROM gm_dialogue").fetchone()[
                0
            ]
            assert NEXT in saved and "закрыто" not in saved
        if room < 0:
            api.draft.assert_not_called()
            api.send.assert_called_once_with(room, FIRST + " ▍", silent=True, thread=7)
            api.edit.assert_called_once_with(
                room, 51, FIRST + (" " if scene == "play" else "\n") + NEXT + " ▍"
            )
            api.delete.assert_called_once_with(room, 51)
        else:
            api.send.assert_not_called()
            assert api.draft.call_count == 2
            first, last = api.draft.call_args_list
            assert first.args[:2] == last.args[:2] and first.args[0] == room
            assert first.args[2] == FIRST + " ▍"
            assert first.kwargs == last.kwargs == {"thread": 7}
            assert (
                last.args[2] == FIRST + (" " if scene == "play" else "\n") + NEXT + " ▍"
            )


@pytest.mark.parametrize("case", ["normal", "wrong_topic", "revoked", "off", "stop"])
def test_narrated_turn_over_stream(bot, monkeypatch, case):
    room = 72 if case == "stop" else -1007
    with bot() as c:
        api = table(c, room)
        t = c.transport
        c.tap(c.t["btn_enable_narration"], room=room)
        c.tap(c.t["btn_confirm_narration"], room=room)
        c.tap(c.t["btn_sit"], room=room)
        if case == "off":
            t.rich.menu.set_setting("stream", False)
        if case == "wrong_topic":
            api.send.return_value["message_thread_id"] = 5
        transcript = FIRST + " " + NEXT
        complete = json.dumps(
            {
                "narration": transcript + "\n[RECORDS]\nprivate note",
                "choices": ["Прочитать вывеску"],
            },
            ensure_ascii=False,
        )
        requests = []

        def unstreamed(url, data, **kw):
            requests.append("plain")
            return {"choices": [{"message": {"content": complete}}]}

        def wire(url, data, **kw):
            requests.append("stream")
            assert "narration" in str(data["response_format"])
            assert data["stream"] is True
            pivot = complete.index(NEXT)
            for delta in (
                {"reasoning_content": "internal"},
                {"content": complete[:pivot]},
                {"content": complete[pivot:]},
            ):
                yield "data: " + json.dumps({"choices": [{"delta": delta}]})
                if delta.get("content") == complete[:pivot]:
                    if case == "revoked":
                        c.cfg.telegram.game_groups.clear()
                    if case == "stop":
                        draft = api.draft.call_args.args[1]
                        for topic in [8, 7]:
                            t.inbox.stop_preview(
                                {
                                    "chat": {"type": "private", "id": room},
                                    "message_thread_id": topic,
                                    "draft_id": draft,
                                }
                            )
                            assert kw["abort"].is_set() == (topic == 7)
            yield "data: [DONE]"

        monkeypatch.setattr("ely.core.llm.post_stream", wire)
        monkeypatch.setattr("ely.core.llm.post_json", unstreamed)
        monkeypatch.setattr("ely.core.loop.STREAM_EVERY", 0)
        answer = c.send("wait 15 min", room=room)
        assert requests == (["plain"] if case == "off" else ["stream"])
        if case in {"revoked", "stop"}:
            assert not answer
        else:
            assert FIRST in answer and NEXT in answer
            assert "private note" not in answer and "[RECORDS]" not in answer
        if room < 0:
            api.draft.assert_not_called()
        else:
            api.draft.assert_called_once()
        if case not in {"off", "stop"}:
            api.send.assert_called_once_with(room, FIRST + " ▍", silent=True, thread=7)
        else:
            api.send.assert_not_called()
        if case == "normal":
            api.edit.assert_called_once_with(room, 51, transcript + " ▍")
        else:
            api.edit.assert_not_called()
        if case in {"normal", "revoked"}:
            api.delete.assert_called_once_with(room, 51)
        else:
            api.delete.assert_not_called()
        world = t.db.execute("SELECT revision,world FROM gm_campaign").fetchone()
        assert json.loads(world[1])["history"][-1]["action"] == "wait 15 min"
        assert "private note" not in world[1]
        assert not t.db.execute("SELECT 1 FROM telegram_inbox").fetchone()


def test_only_the_narration_field_is_visible():
    from plugins.gm.scene_stream import passage

    for line in [
        FIRST,
        'The "clock" strikes nine.',
        "灯台に明かりがともった。",
        "灯塔亮了。",
    ]:
        data = {"choices": ['"narration": "hidden."'], "narration": line + " xx"}
        raw = json.dumps(data)
        assert passage(raw[:-2]) == line
        assert passage(raw) == line
        assert passage(json.dumps({"choices": [line]})) == ""
        assert passage(json.dumps({"hidden": data})) == ""
    assert passage('{"narration":"unfinished') == ""
    assert passage('{"narration":"bad\\u12') == ""


def test_stream_does_not_cross_revision_or_scope(monkeypatch):
    from plugins.gm import scene_stream

    clock = [20.0]
    monkeypatch.setattr(scene_stream, "monotonic", lambda: clock[0])
    preview, db = Mock(), Mock()
    db.execute.return_value.fetchone.return_value = (1,)
    stream = scene_stream.SceneStream(db, "pier", 9, preview)
    stream.event("reasoning", {"text": FIRST})
    stream.event("text_delta", {"text": FIRST + "\n[記録]\nprivate"})
    stream.event("text_delta", {"text": FIRST + " " + NEXT})
    preview.update.assert_called_once_with(FIRST)
    clock[0] += 5
    stream.event("text_delta", {"text": NEXT})
    stream.event("text_delta", {"text": FIRST + "\nChoices: test"})
    db.execute.return_value.fetchone.return_value = None
    stream.event("text_delta", {"text": FIRST + " " + NEXT})
    assert db.execute.call_args.args[1] == (scene_stream.current_scope(), "pier", 9)
    assert db.execute.call_count == 2
    preview.update.assert_called_once_with(FIRST)


@pytest.mark.parametrize("block", ["[ЗАПИСИ]", "[RECORDS]", "【記録】", "［记录］"])
def test_internal_marks_never_become_choices(block):
    from plugins.gm.scene_options import scene

    result = scene({"narration": FIRST + "\n" + block + "\nChoices: reveal | hidden"})
    assert result == {"narration": FIRST}
    assert scene(
        {"narration": FIRST, "choices": ["Go " + block + " hidden", "Run"]}
    ) == {"narration": FIRST, "choices": ["Run"]}


@pytest.mark.parametrize("ending", ["eof", "error", "disconnect", "length", "corrupt"])
def test_interrupted_stream_requires_explicit_scene_retry(bot, monkeypatch, ending):
    with bot() as c:
        api = table(c, 72)
        c.tap(c.t["btn_enable_narration"], room=72)
        c.tap(c.t["btn_confirm_narration"], room=72)
        c.tap(c.t["btn_sit"], room=72)
        attempts = []

        def wire(url, data, **kwargs):
            attempts.append("stream")
            text = FIRST if len(attempts) == 1 else NEXT
            chunk = json.dumps({"narration": text}, ensure_ascii=False)
            yield "data: " + json.dumps({"choices": [{"delta": {"content": chunk}}]})
            if len(attempts) == 1:
                if ending == "eof":
                    return
                if ending == "disconnect":
                    raise ConnectionError("socket closed")
                if ending == "error":
                    yield 'data: {"error":{"message":"stream failed"}}'
                if ending == "length":
                    yield 'data: {"choices":[{"finish_reason":"length"}]}'
                if ending == "corrupt":
                    yield 'data: {"choices":['
            yield "data: [DONE]"

        def plain(*args, **kwargs):
            attempts.append("plain")
            return {"choices": [{"message": {"content": json.dumps({"narration": FIRST})}}]}

        monkeypatch.setattr("ely.core.llm.post_stream", wire)
        monkeypatch.setattr("ely.core.llm.post_json", plain)
        answer = c.send("wait 15 min", room=72)
        assert api.draft.called
        assert attempts == ["stream"]
        assert FIRST not in answer

        def world():
            return json.loads(c.transport.db.execute("SELECT world FROM gm_campaign").fetchone()[0])

        pending = world()
        assert pending["pending_scene"]["turn"] == pending["turn"]
        assert FIRST not in str(pending)
        gm = c.app.registry.plugins["gm"].instance
        retry = c.buttons()[gm.lines["scene_retry"]]
        assert NEXT in c.send(button=retry, room=72)
        current = world()
        assert current["narration"] == NEXT and "pending_scene" not in current
        assert attempts == ["stream", "stream"]
        for key in ("hour", "minute", "turn", "coins", "needs", "rolls"):
            assert current.get(key) == pending.get(key)
        assert len(current["history"]) == len(pending["history"])
        assert c.t["stale"] in c.send(button=retry, room=72)
        assert attempts == ["stream", "stream"]
