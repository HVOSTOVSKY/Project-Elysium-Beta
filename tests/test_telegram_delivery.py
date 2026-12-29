"""Verify single delivery for owner messages, captions and sticker reactions."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.initiative import OPENER, delivered
from ely.core.scope import reset_scope, set_scope
from ely.kernel.turnctx import reset_turn_id, set_turn_id


@pytest.fixture()
def channel(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.attachments = True
    cfg.telegram.stickers = {"радость": "happy", "грусть": "sad"}
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot = Mock()
        tg.bot.send.return_value = {"message_id": 101}
        yield tg


def test_one_caption_per_initiative_across_tools(channel):
    tg = channel
    emit = tg.app.bus.emit
    emit("turn.start", turn_id="first", text=OPENER)

    def attempt(i):
        token = set_turn_id("first")
        try:
            method = tg.telegram_notify if i % 2 else tg.tell_owner
            result = method("First mix")
            emit(
                "tool.post",
                turn_id="first",
                tool=method.__name__,
                result=result,
                ok=True,
                args={"text": "First mix"},
            )
        finally:
            reset_turn_id(token)

    with ThreadPoolExecutor(4) as workers:
        list(workers.map(attempt, range(6)))
    assert tg.bot.send.call_count == 1
    assert (
        emit("turn.finishing", turn_id="first", text="Draft").get("text") == "First mix"
    )
    turn = SimpleNamespace(notes=[])
    emit("turn.end", turn_id="first", turn=turn)
    emit("turn.closed", turn_id="first")
    assert delivered(turn)
    assert not tg._receipts
    tg.telegram_notify("First mix")
    assert tg.bot.send.call_count == 2


def test_media_event_then_tool_sends_caption_only(channel, tmp_path):
    tg = channel
    root = tmp_path / "exports"
    root.mkdir(exist_ok=True)
    image = root / "image.png"
    image.write_bytes(b"art")
    copy = root / "copy.png"
    copy.write_bytes(image.read_bytes())
    assert tg.app.bus.emit("media.ready", scope="telegram:72", paths=[str(image)]).get(
        "delivered"
    )
    token = set_turn_id("art")
    try:
        tg.app.bus.emit("turn.start", turn_id="art", text=OPENER)
        assert tg.tell_owner("Caption", str(copy)) == "OK"
        tg.bot.send.assert_called_once_with(72, "Caption")
        tg.tell_owner("Caption", str(copy))
        tg.telegram_notify("Caption")
        assert tg.bot.send_file.call_count == 1
        tg.bot.send.assert_called_once_with(72, "Caption")
        tg.telegram_notify("Caption", "73")
        assert tg.bot.send.call_count == 2
    finally:
        tg.app.bus.emit("turn.closed", turn_id="art")
        reset_turn_id(token)


def test_failed_delivery_can_be_retried(channel):
    tg = channel
    token = set_turn_id("retry")
    try:
        tg.app.bus.emit("turn.start", turn_id="retry", text=OPENER)
        tg.bot.send.side_effect = [OSError("offline"), {"message_id": 17}]
        with pytest.raises(OSError):
            tg.tell_owner("News")
        assert tg.telegram_notify("News") == "OK"
        tg.tell_owner("News")
        assert tg.bot.send.call_count == 2
    finally:
        tg.app.bus.emit("turn.closed", turn_id="retry")
        reset_turn_id(token)


@pytest.mark.parametrize("emotion", ["joy", "Smile!", "嬉しい", "高兴"])
def test_configured_sticker_aliases(channel, emotion):
    token = set_scope("telegram:72")
    try:
        with pytest.raises(ValueError):
            channel.send_sticker("не радость")
        assert channel.send_sticker(emotion) == "OK"
        channel.bot.sticker.assert_called_once_with(72, "happy")
    finally:
        reset_scope(token)


def test_missing_telegram_receipt_is_not_a_success(channel):
    token = set_turn_id("no-ack")
    try:
        channel.app.bus.emit("turn.start", turn_id="no-ack", text=OPENER)
        channel.bot.send.side_effect = [None, {"message_id": 22}]
        with pytest.raises(RuntimeError):
            channel.tell_owner("Result")
        assert channel.telegram_notify("Result") == "OK"
        assert channel.bot.send.call_count == 2
    finally:
        channel.app.bus.emit("turn.closed", turn_id="no-ack")
        reset_turn_id(token)


def test_non_export_and_symlink_cannot_reach_owner(channel, tmp_path):
    root = tmp_path / "exports"
    root.mkdir(exist_ok=True)
    secret = tmp_path / "credentials.png"
    secret.write_bytes(b"test")
    link = root / "art.png"
    try:
        link.symlink_to(secret)
    except OSError:
        pytest.skip("symlinks unavailable")
    for path in (secret, link):
        with pytest.raises(PermissionError):
            channel.tell_owner("Blocked", str(path))
    channel.bot.send.assert_not_called()
    channel.bot.send_file.assert_not_called()


@pytest.mark.parametrize(
    "receipt", [None, {}, {"message_id": True}, {"message_id": -1}]
)
def test_photo_requires_receipt_before_suppressing_retries(channel, tmp_path, receipt):
    from importlib import import_module

    bot = import_module(type(channel).__module__).Bot("offline")
    bot.upload = Mock(side_effect=[receipt, {"message_id": 77}])
    bot.send = Mock(
        side_effect=AssertionError("No fallback without an acknowledgement")
    )
    channel.bot = bot
    image = tmp_path / "exports" / "art.png"
    image.parent.mkdir(exist_ok=True)
    image.write_bytes(b"image")
    token = set_turn_id("photo")
    try:
        channel.app.bus.emit("turn.start", turn_id="photo", text=OPENER)
        with pytest.raises(RuntimeError):
            channel.tell_owner("Sketch", str(image))
        assert not channel._was_sent(72, image)
        assert channel.tell_owner("Sketch", str(image)) == "OK"
        assert channel._was_sent(72, image)
        channel.telegram_notify("Sketch")
        assert bot.upload.call_count == 2
        bot.send.assert_not_called()
    finally:
        channel.app.bus.emit("turn.closed", turn_id="photo")
        reset_turn_id(token)


def test_agent_initiative_records_only_delivered_text(channel, monkeypatch):
    from ely.core.llm import Reply, ToolCall

    app = channel.app
    body = "The mix is ready for review."
    report = "I sent you the mix."
    replies = [
        Reply(tool_calls=[ToolCall(str(i), name, {"text": body})], finish="tool_calls")
        for i, name in enumerate(("tell_owner", "telegram_notify"))
    ]
    replies.append(Reply(content=report, finish="stop"))
    model = Mock(side_effect=replies)
    monkeypatch.setattr(app.llm, "chat", model)
    monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
    monkeypatch.setattr(app.llm, "chat_json", lambda *a, **kw: {"kind": "chat"})
    with closing(
        app.agent(session_id="initiative", scope="telegram:72", approve=lambda *a: True)
    ) as agent:
        turn = agent.ask(OPENER + "]")
    channel.bot.send.assert_called_once_with(72, body)
    assert model.call_count == 3
    assert delivered(turn) and turn.text == body
    assert not channel._receipts and not channel._sent_turns
    rows = app.store.db.execute(
        "SELECT content FROM messages WHERE session_id=? AND role='assistant'",
        ("initiative",),
    ).fetchall()
    assert body in [row[0] for row in rows]
    assert report not in [row[0] for row in rows]


def test_work_progress_reuses_message_and_retries_after_failed_send(channel):
    report = channel._reporter(72)
    channel.bot.send.side_effect = [OSError("offline"), {"message_id": 41}]
    for n in (1, 1, 0, 1, 2, 2):
        report("work_progress", {"work_id": 9, "sequence": n, "text": f"Step {n}"})
    assert channel.bot.send.call_count == 2
    channel.bot.edit.assert_called_once_with(72, 41, "Step 2")
    channel.menu.set_setting("progress", False)
    report("work_progress", {"work_id": 9, "sequence": 3, "text": "Step 3"})
    assert channel.bot.edit.call_count == 1


def test_shared_panel_updates_only_after_explicit_owner_opt_in(tmp_path, monkeypatch):
    from test_workstation_port import wait_for_web_reply

    from ely.core.llm import Reply

    cfg = prepare(tmp_path, monkeypatch, "local_web telegram")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.enabled = True
    with closing(App(cfg)) as app:
        panel = app.registry.plugins["local_web"].instance
        tg = app.registry.channels["telegram"]
        tg.bot = Mock()
        tg.bot.send.return_value = {"message_id": 44}
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)

        def reply(*a, **kw):
            for n in (1, 1, 2):
                panel._agent.notify(
                    "work_progress", {"work_id": 1, "sequence": n, "text": f"Step {n}"}
                )
            return Reply(content="Reviewed", finish="stop")

        monkeypatch.setattr(app.llm, "chat", reply)

        def ask():
            job = wait_for_web_reply(panel, panel.chat_send("Check the mix")["job"])
            assert job["text"] == "Reviewed"

        ask()
        tg.bot.send.assert_not_called()
        assert panel.set_unified(True)["unified"]
        ask()
        assert [c.args[:2] for c in tg.bot.send.call_args_list] == [
            (72, "Step 1"),
            (72, "🖥 Check the mix"),
            (72, "Reviewed"),
        ]
        tg.bot.edit.assert_called_once_with(72, 44, "Step 2")
        tg.bot.reset_mock()
        tg.tg.admin_chats = ["73"]
        ask()
        tg.bot.send.assert_not_called()
        tg.tg.admin_chats = ["72"]
        panel.set_unified(False)
        ask()
        tg.bot.send.assert_not_called()
        tg.bot.edit.assert_not_called()


def test_generated_image_delivery_repeat_and_chat_boundaries(channel, tmp_path):
    folder = tmp_path / "imagegen" / "out"
    folder.mkdir(parents=True)
    image = folder / "sketch.png"
    image.write_bytes(b"picture")
    metadata = folder / "sketch.json"
    metadata.write_text("{}")

    def emit(scope, **kw):
        return channel.app.bus.emit(
            "media.ready", scope=scope, paths=[str(metadata), str(image)], **kw
        ).get("receipts")

    event = {"source": "imagine"}
    assert emit("tg:72", **event) == [
        {"scope": "tg:72", "recipient": 72, "path": str(image)}
    ]
    assert not emit("telegram:72", **event)
    for scope in (
        "desktop:imagine",
        "default",
        "tg:72#",
        "tg:0",
        "tg:72#t1x",
        "tg:73",
        "",
    ):
        assert not emit(scope, source="imagine-repeat", force=True)
    assert emit("telegram:72", source="imagine-repeat", force=True)
    assert channel.bot.send_file.call_count == 2
    channel.bot.send_file.assert_called_with(72, image)
    channel.attachments = False
    assert not emit("tg:72", source="imagine-repeat", force=True)
    assert channel.bot.send_file.call_count == 2


def test_window_file_does_not_fall_through_to_owner(tmp_path, monkeypatch):
    from ely.core.work import input_context

    cfg = prepare(tmp_path, monkeypatch, "telegram local_web")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot = Mock()
        web = app.registry.plugins["local_web"].instance
        job = {"id": "window", "state": "running"}
        web._jobs["window"] = job
        folder = tmp_path / "exports"
        folder.mkdir(exist_ok=True)
        path = folder / "score.mid"
        path.write_bytes(b"notes")
        with input_context("web", job_id="old"):
            assert "ОШИБКА" in tg.send_file(str(path))
        assert "offered" not in job
        with input_context("web", job_id="window"):
            assert "ЗАПРЕЩЕНО" in tg.send_file(str(tmp_path / "ely.toml"))
            assert "показан" in tg.send_file(str(path))
        ((_, key),) = job["offered"]
        assert web.offered_bytes(key)[0] == b"notes"
        path.write_bytes(b"replacement")
        assert web.offered_bytes(key) is None
        tg.bot.send_file.assert_not_called()


def test_legacy_receipt_is_scoped_and_cleared_on_cancel(channel):
    events = channel.app.bus.emit
    events("turn.start", text=OPENER, turn_id="old")
    for name, target, result in (
        ("Wrong", "73", "отправлено"),
        ("No", "", "не отправлено"),
        ("Yes", "72", "отправлено с картинкой"),
    ):
        events(
            "tool.post",
            turn_id="old",
            ok=True,
            tool="telegram_notify",
            args={"chat_id": target, "text": name},
            result=result,
        )
    assert events("turn.finishing", text="Report", turn_id="old").get("text") == "Yes"
    events("turn.closed", turn_id="old")
    assert not channel._receipts and not channel._sent_turns
    assert events("turn.finishing", text="Next", turn_id="other").get("text") == "Next"


def test_guest_only_receives_the_image_for_this_request(channel, tmp_path):
    folder = tmp_path / "imagegen" / "out"
    folder.mkdir(parents=True)
    image = folder / "guest.png"
    image.write_bytes(b"image")
    export = tmp_path / "exports" / "private.wav"
    export.parent.mkdir(exist_ok=True)
    export.write_bytes(b"private")
    channel.owner_only = False
    incoming = channel.incoming.set(("73", 15))
    scope = set_scope("telegram:73")
    try:
        for recipient in ("72", "73"):
            channel.app.bus.emit(
                "media.ready",
                source="imagine",
                scope=f"telegram:{recipient}",
                paths=[str(image), str(export)],
            )
    finally:
        reset_scope(scope)
        channel.incoming.reset(incoming)
    assert not channel._sendable(image, "guest", 73)
    channel.bot.send_file.assert_called_once_with(73, image)


def test_transport_hides_local_media_markers_without_uploading_paths(channel, tmp_path):
    from ely.channels import Transport
    from ely.conversation import Conversations

    secret = tmp_path / "private.png"
    secret.write_bytes(b"private")
    sent = []

    def capture(method, url, headers, data):
        sent.append(str(data))
        return {"ok": True, "result": {"message_id": 1}}

    with closing(Conversations(channel.app)) as chat:
        chat.reply = lambda *_: f"Ready!\n![art]({secret})\nMEDIA:{secret}\n"
        transport = Transport(chat, "telegram", {"users": ["72"]}, "fixture", capture)
        transport.deliver("one", "72", "72", "hi")
    assert len(sent) == 1 and "Ready!" in sent[0]
    assert "private.png" not in sent[0]
    channel.bot.send_file.assert_not_called()


def test_missing_attachment_only_reply_reports_error(channel, tmp_path):
    from ely.channels import Transport
    from ely.conversation import Conversations

    calls = []

    def capture(method, url, headers, data):
        calls.append(str(data))
        return {"ok": True, "result": {"message_id": 2}}

    with closing(Conversations(channel.app)) as chat:
        chat.reply = lambda *_: f"MEDIA:{tmp_path / 'missing.png'}"
        transport = Transport(chat, "telegram", {"users": ["72"]}, "fixture", capture)
        transport.deliver("two", "72", "72", "show")
        assert len(calls) == 1 and chat.ui["attachment_error"] in calls[0]
        assert "missing.png" not in calls[0]
    channel.bot.send_file.assert_not_called()


def test_scheduled_text_goes_through_polisher_without_recipient_changes(channel):
    tg = channel
    tg.tg.enabled = True
    tg.notifications = True
    received = []

    def polish(ev):
        received.append((ev.get("chat_id"), ev.get("text")))
        ev.data.update(chat_id=73, text="Spaced correctly")

    tg.app.bus.on("message.out", polish)
    assert not tg.system_notice("Do not expose", 73)
    assert tg.system_notice("Spaced  correctly", 72)
    assert received == [(72, "Spaced  correctly")]
    tg.bot.send.assert_called_once_with(72, "Spaced correctly", prose=True)
    tg.bot.send.return_value = None
    assert not tg.send_scheduled("telegram:72", "321")
    assert received[-1] == (72, "321")
    assert not tg.send_scheduled("telegram:99", "Private")
    assert len(received) == 2


@pytest.mark.parametrize("source", ["tool", "scheduled", "panel", "progress"])
def test_receipt_for_different_chat_does_not_commit_delivery(channel, source):
    channel.tg.enabled = channel.notifications = True
    channel.bot.send.side_effect = [
        {"message_id": 21, "chat": {"id": 73}},
        {"message_id": 22, "chat": {"id": 72}},
    ]
    if source == "tool":
        token = set_turn_id("wrong-room")
        try:
            channel.app.bus.emit("turn.start", turn_id="wrong-room", text=OPENER)
            with pytest.raises(RuntimeError):
                channel.tell_owner("Result")
            assert channel.telegram_notify("Result") == "OK"
        finally:
            channel.app.bus.emit("turn.closed", turn_id="wrong-room")
            reset_turn_id(token)
    elif source == "scheduled":
        assert not channel.send_scheduled("telegram:72", "Result")
        assert channel.send_scheduled("telegram:72", "Result")
    elif source == "panel":
        with pytest.raises(RuntimeError):
            channel.panel_notice({"text": "Result"})
        assert channel.panel_notice({"text": "Result"}) == {"ok": True}
    else:
        state = {}
        assert not channel._progress(72, "Result", state)
        assert not state
        assert channel._progress(72, "Result", state)
        assert state["message_id"] == 22
    assert channel.bot.send.call_count == 2


def test_model_recovery_requires_confirmed_outage_for_same_recipient(channel):
    channel.tg.enabled = channel.notifications = True
    emit = channel.app.bus.emit
    channel.bot.send.side_effect = [
        {"message_id": 37, "chat": {"id": 73}},
        {"message_id": 38, "chat": {"id": 72}},
        {"message_id": 39, "chat": {"id": 73}},
        {"message_id": 40, "chat": {"id": 73}},
    ]
    emit("model.down")
    emit("model.up")
    assert channel.bot.send.call_count == 1
    emit("model.down")
    emit("model.down")
    channel.tg.admin_chats = ["73"]
    emit("model.up")
    emit("model.down")
    emit("model.up")
    emit("model.up")
    assert [args.args for args in channel.bot.send.call_args_list] == [
        (72, channel.notices["model_down"]),
        (72, channel.notices["model_down"]),
        (73, channel.notices["model_down"]),
        (73, channel.notices["model_up"]),
    ]


def test_attachment_copies_are_deduplicated_only_in_the_target_topic(channel, tmp_path):
    image = tmp_path / "exports" / "art.png"
    image.parent.mkdir(exist_ok=True)
    image.write_bytes(b"same")
    copy = image.with_name("copy.png")
    copy.write_bytes(image.read_bytes())

    def deliver(scope, path=image):
        return channel.app.bus.emit("media.ready", scope=scope, paths=[str(path)]).get(
            "receipts"
        )

    assert deliver("tg:72#t7")
    assert not deliver("telegram:72#t7", copy)
    assert not channel._was_sent(72, image)
    assert (
        channel.attachment_text("72", f"MEDIA:{image}", "unavailable") == "unavailable"
    )
    assert deliver("telegram:72#t8")
    assert deliver("telegram:72")
    assert channel._was_sent(72, copy)
    assert not deliver("tg:72", copy)
    assert not deliver("tg:72#t8", copy)
    assert [c.kwargs.get("thread") for c in channel.bot.send_file.call_args_list] == [
        7,
        8,
        None,
    ]
    channel.forget_media(72)
    assert deliver("tg:72#t7")


def test_memory_accepts_only_an_acknowledged_delivery_in_the_same_topic(
    tmp_path, monkeypatch
):
    from importlib import import_module

    cfg = prepare(tmp_path, monkeypatch, "memory telegram")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.attachments = True
    report = tmp_path / "exports" / "report.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text('{"ok":true}', encoding="utf8")
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot = import_module(type(tg).__module__).Bot("fixture")
        tg.bot.upload = Mock(
            side_effect=[
                {"message_id": 1, "chat": {"id": 72}, "message_thread_id": 9},
                {"message_id": 2, "chat": {"id": 72}, "message_thread_id": 8},
            ]
        )
        learning = app.registry.plugins["memory"].instance.learning
        for topic, status in [(7, "inconclusive"), (8, "validated")]:
            scope = f"telegram:72#t{topic}"
            context = {"scope": scope, "session": "owner", "turn_id": f"turn{topic}"}
            app.bus.emit("turn.start", role="admin", text="Export", **context)
            event = app.bus.emit("media.ready", paths=[str(report)], **context)
            if topic == 7:
                assert not event.get("receipts")
            else:
                assert event.get("receipts") == [
                    {"scope": scope, "recipient": 72, "path": str(report)}
                ]
            assert {r["kind"]: r["status"] for r in learning.pending(scope)} == {
                "delivery": status,
                "artifact": "validated",
            }
            app.bus.emit("turn.closed", **context)
        assert tg.bot.upload.call_count == 2


def test_topic_history_is_bounded_per_chat_and_expires(channel, tmp_path, monkeypatch):
    from importlib import import_module

    receipts = import_module(
        import_module(type(channel).__module__).__package__ + ".receipts"
    )
    now = 1000
    monkeypatch.setattr(receipts, "time", SimpleNamespace(monotonic=lambda: now))
    monkeypatch.setattr(receipts, "_LIMIT", 2)
    path = tmp_path / "clip"
    path.write_bytes(b"same clip")

    def deliver(topic):
        return channel._deliver_file(72, path, channel.bot.send_file, thread=topic)

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(deliver, [1] * 4)) == 1
    assert deliver(2)
    assert not deliver(1)
    assert deliver(3)
    assert deliver(1)
    assert not deliver(3)
    now += receipts._TTL + 1
    assert deliver(3)
