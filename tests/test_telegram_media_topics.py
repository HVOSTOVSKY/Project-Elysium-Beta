"""Keep automatic and explicit file deliveries in the initiating topic."""

from contextlib import contextmanager
from threading import Event

import pytest
from test_telegram_ack import request_spy as request_spy
from test_telegram_ack import success
from test_telegram_delivery import channel as channel

from ely.core.scope import reset_scope, set_scope
from modules.communications.telegram.api import Bot, TelegramError
from modules.communications.telegram.turns import Job


@contextmanager
def chatting(tg, topic, chat=72):
    job = Job(chat, "Play", 1, "", thread=topic, stop=Event())
    token = tg.active_turn.set(job)
    incoming = tg.incoming.set((str(chat), 1))
    scope = set_scope(f"telegram:{chat}" + (f"#t{topic}" if topic else ""))
    try:
        yield job
    finally:
        reset_scope(scope)
        tg.incoming.reset(incoming)
        tg.active_turn.reset(token)


@pytest.fixture()
def files(tmp_path):
    root = tmp_path / "exports"
    root.mkdir(exist_ok=True)
    paths = [root / f"sample{i}.png" for i in (1, 2)]
    for path in paths:
        path.write_bytes(path.name.encode())
    return paths


def emit(tg, scope, files):
    return tg.app.bus.emit("media.ready", scope=scope, paths=list(map(str, files))).get(
        "receipts"
    )


def test_media_aliases_in_a_live_topic(channel, files):
    with chatting(channel, 7):
        assert emit(channel, "tg:72#t7", files[:1])
        assert not emit(channel, "telegram:72#t7", files[:1])
        assert not emit(channel, "telegram:72", files[1:])
        assert not emit(channel, "telegram:72#t8", files[1:])
        assert emit(channel, "", files[1:])
    assert [call.kwargs for call in channel.bot.send_file.call_args_list] == [
        {"thread": 7},
        {"thread": 7},
    ]


def test_wrong_topic_and_cancelled_turn_cannot_upload(channel, files):
    with chatting(channel, None) as job:
        assert not emit(channel, "telegram:72#t8", files)
        job.stop.set()
        assert not emit(channel, "telegram:72", files)
    assert not emit(channel, "", files)
    assert not emit(channel, "tg:72#t9223372036854775808", files)
    channel.bot.send_file.assert_not_called()


def test_revocation_during_batch(channel, files):
    with chatting(channel, 7) as job:
        channel.bot.send_file.side_effect = lambda *a, **kw: job.stop.set()
        assert len(emit(channel, "telegram:72#t7", files)) == 1
        channel.bot.send_file.assert_called_once_with(72, files[0], thread=7)


def test_files_and_captions_share_per_topic_receipts(channel, files):
    api = channel.bot
    api.send.return_value = {
        "message_id": 31,
        "chat": {"id": 72},
        "message_thread_id": 7,
    }
    with chatting(channel, 7):
        assert emit(channel, "telegram:72#t7", files[:1])
        assert channel.tell_owner("Title", str(files[0])) == "OK"
        api.send.assert_called_once_with(72, "Title", thread=7)
        api.send_file.assert_called_once_with(72, files[0], thread=7)
        assert channel.send_file(str(files[0])) == "Already sent"
        assert channel.send_file(str(files[1])) == "OK"
        api.send_file.assert_called_with(72, files[1], thread=7)
    with chatting(channel, None):
        assert channel.send_file(str(files[1])) == "OK"
        api.send_file.assert_called_with(72, files[1])


def test_album_receipts_are_topic_specific(channel, files):
    paths = "\n".join(map(str, files))
    for topic in (7, 9, None):
        with chatting(channel, topic):
            assert channel.send_media_group(paths, "View") == "OK"
            assert channel.send_media_group(paths, "View") == "Already sent"
            assert not emit(channel, "", files)
    assert [x.kwargs for x in channel.bot.media_group.call_args_list] == [
        {"thread": 7},
        {"thread": 9},
        {},
    ]


def test_album_payload_and_all_receipts_include_the_topic(request_spy, files):
    api = Bot("fixture")
    good = [
        {"message_id": n, "chat": {"id": 72}, "message_thread_id": 7} for n in (1, 2)
    ]
    request_spy.side_effect = [
        success([good[0], good[1] | {"message_thread_id": 9}]),
        success(good),
    ]
    with pytest.raises(TelegramError):
        api.media_group(72, files, thread=7)
    assert api.media_group(72, files, thread=7) == good
    for call in request_spy.call_args_list:
        assert b'name="message_thread_id"\r\n\r\n7\r\n' in call.args[0].data


def test_tools_require_matching_scope_and_valid_receipt(channel, files):
    with chatting(channel, 7) as job:
        other = set_scope("telegram:72#t8")
        try:
            with pytest.raises(PermissionError):
                channel.send_file(str(files[0]))
        finally:
            reset_scope(other)
        with pytest.raises(RuntimeError, match="acknowledge"):
            channel.tell_owner("Waiting")
        channel.bot.send.assert_called_once_with(72, "Waiting", thread=7)
        job.stop.set()
        with pytest.raises(PermissionError):
            channel.send_media_group("\n".join(map(str, files)))
        channel.bot.send_file.assert_not_called()
        channel.bot.media_group.assert_not_called()


@pytest.mark.parametrize("topic", [0, -1, True, "7", 2**63])
def test_album_rejects_invalid_topic_before_upload(request_spy, files, topic):
    with pytest.raises(ValueError):
        Bot("fixture").media_group(72, files, thread=topic)
    request_spy.assert_not_called()


@pytest.mark.parametrize("address", ["tg:72#t7", "", "telegram:72#t7"])
def test_memory_tracks_delivered_alias_only_in_active_topic(
    tmp_path, monkeypatch, address
):
    from contextlib import closing
    from unittest.mock import Mock

    from test_workstation_port import prepare

    from ely.app import App

    cfg = prepare(tmp_path, monkeypatch, "memory telegram")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.attachments = True
    report = tmp_path / "exports" / "note.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text('{"ok":true}', encoding="utf8")
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot = Bot("fixture")
        tg.bot.upload = Mock(
            return_value={"message_id": 1, "chat": {"id": 72}, "message_thread_id": 7}
        )
        learning = app.registry.plugins["memory"].instance.learning
        scope = "telegram:72#t7"
        context = {"session": "owner", "turn_id": "first"}
        with chatting(tg, 7):
            app.bus.emit(
                "turn.start", role="admin", text="Export", scope=scope, **context
            )
            event = app.bus.emit(
                "media.ready", paths=[str(report)], scope=address, **context
            )
            assert event.get("delivered") == 1
            assert {r["kind"]: r["status"] for r in learning.pending(scope)} == {
                "artifact": "validated",
                "delivery": "validated",
            }
            assert event.get("receipts") == [
                {"scope": scope, "recipient": 72, "path": str(report)}
            ]
            for other in ("tg:72#t7", "telegram:72", "telegram:72#t8"):
                assert not learning.pending(other)
            app.bus.emit("turn.closed", scope=scope, **context)


def test_receipt_keeps_explicit_address_outside_an_active_job(channel, files):
    token = set_scope("telegram:72#t7")
    try:
        assert not emit(channel, "", files)
        assert emit(channel, "tg:72#t7", files[:1]) == [
            {"scope": "tg:72#t7", "recipient": 72, "path": str(files[0])}
        ]
    finally:
        reset_scope(token)


def test_rejected_upload_cannot_relabel_a_media_event(channel, files):
    channel.bot.send_file.side_effect = TelegramError("wrong topic")
    with chatting(channel, 7):
        event = channel.app.bus.emit(
            "media.ready", scope="tg:72#t7", paths=[str(files[0])]
        )
        channel.bot.send_file.assert_called_once_with(72, files[0], thread=7)
        assert event.get("scope") == "tg:72#t7"
        assert not event.get("receipts")
