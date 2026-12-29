"""Network-free delivery acknowledgement tests for the bot API and album receipts."""

import io
import json
import urllib.error
from unittest.mock import Mock

import pytest

from modules.communications.telegram import api


def success(result):
    return io.BytesIO(json.dumps({"ok": True, "result": result}).encode())


@pytest.fixture
def request_spy(monkeypatch):
    request = Mock()
    monkeypatch.setattr(api.urllib.request, "urlopen", request)
    monkeypatch.setattr(api.time, "sleep", lambda _: None)
    return request


@pytest.mark.parametrize(
    "method", ["sendMessage", "sendRichMessage", "sendPhoto", "sendMediaGroup"]
)
@pytest.mark.parametrize("failure", ["timeout", "gateway"])
def test_uncertain_send_does_not_replay_the_post(
    method, failure, tmp_path, request_spy
):
    err = (
        TimeoutError("unknown")
        if failure == "timeout"
        else urllib.error.HTTPError(
            "offline", 502, "gateway", {}, io.BytesIO(b"Bad Gateway")
        )
    )
    request_spy.side_effect = err
    bot = api.Bot("fixture")
    bot.rich = True
    img = tmp_path / "poster.png"
    img.write_bytes(b"picture")
    with pytest.raises(api.TelegramError):
        if method == "sendPhoto":
            bot.send_file(72, img)
        elif method == "sendMediaGroup":
            bot.media_group(72, [img, img])
        else:
            bot.send(72, "Hello", prose=method == "sendRichMessage")
    assert request_spy.call_count == 1
    assert request_spy.call_args.args[0].full_url.endswith("/" + method)


def test_explicit_rejection_and_read_can_retry(request_spy):
    bot = api.Bot("fixture")
    rate = urllib.error.HTTPError(
        "offline", 429, "rate", {}, io.BytesIO(b'{"parameters":{"retry_after":1}}')
    )
    request_spy.side_effect = [
        rate,
        success({"message_id": 8}),
        TimeoutError("offline"),
        success({"id": 72}),
    ]
    assert bot.send(72, "Hello") == {"message_id": 8}
    assert bot.me() == {"id": 72}
    assert request_spy.call_count == 4


@pytest.mark.parametrize(
    "result",
    [
        [],
        [{"message_id": 1}],
        [{"message_id": True}, {"message_id": 2}],
        [{"message_id": 3}, {"message_id": 3}],
        [{"message_id": 2}, {"message_id": 1, "chat": {"id": 73}}],
    ],
)
def test_album_receipts_must_cover_each_requested_item(result, tmp_path, request_spy):
    bot = api.Bot("fixture")
    paths = [tmp_path / "a.png", tmp_path / "b.png"]
    for path in paths:
        path.write_bytes(path.name.encode())
    expected = [
        {"message_id": 1, "chat": {"id": 72}},
        {"message_id": 2, "chat": {"id": 72}},
    ]
    request_spy.side_effect = [success(result), success(expected)]
    with pytest.raises(api.TelegramError):
        bot.media_group(72, paths, "Draft")
    assert bot.media_group(72, paths, "Draft") == expected


@pytest.mark.parametrize("rich", [False, True])
def test_first_missing_ack_stops_multi_part_sends(rich, request_spy, monkeypatch):
    bot = api.Bot("fixture")
    bot.rich = rich
    monkeypatch.setattr(api, "split_rich", lambda *_: ["start", "end"])
    monkeypatch.setattr(api, "render_chunks", lambda *_: ["start", "end"])
    request_spy.side_effect = [success({}), success({"message_id": 8})]
    with pytest.raises(api.TelegramError):
        bot.send(72, "Start and finish", prose=rich)
    assert request_spy.call_count == 1


def test_attachment_targets_the_requested_topic(tmp_path, request_spy):
    bot = api.Bot("fixture")
    image = tmp_path / "poster.png"
    image.write_bytes(b"picture")
    request_spy.side_effect = [
        success({"message_id": 11, "message_thread_id": 7}),
        success({"message_id": 12, "message_thread_id": 8}),
        success({"message_id": 13}),
    ]
    bot.send_file(72, image, thread=7)
    assert (
        b'name="message_thread_id"\r\n\r\n7\r\n' in request_spy.call_args.args[0].data
    )
    for _ in range(2):
        with pytest.raises(api.TelegramError):
            bot.send_file(72, image, thread=7)


@pytest.mark.parametrize(
    "receipt", [None, {"message_id": True}, {"message_id": 5, "chat": {"id": 99}}]
)
def test_sticker_requires_delivery_receipt(request_spy, receipt):
    request_spy.side_effect = [
        success(receipt),
        success({"message_id": 7, "chat": {"id": 72}}),
    ]
    bot = api.Bot("testing")
    with pytest.raises(api.TelegramError):
        bot.sticker(72, "joy")
    assert request_spy.call_count == 1
    assert bot.sticker(72, "joy")["message_id"] == 7


@pytest.mark.parametrize("mode", ["rejected", "invalid", "long", "replaced"])
def test_one_disposable_preview(request_spy, mode):
    from types import SimpleNamespace as NS

    from modules.communications.telegram.preview import Preview

    bot = api.Bot("testing")
    job = NS(chat_id=72, stop=NS(is_set=lambda: False), authorized=None, session=None)
    transport = NS(
        token=bot.token,
        rich=NS(bot=bot, menu=NS(setting=lambda *_: True)),
        inbox=NS(current=job, recipient_allowed=lambda _: True),
    )
    preview = Preview(transport, job)
    msg = {"message_id": 50, "chat": {"id": 72}}
    if mode == "rejected":
        request_spy.side_effect = [success(False), success(msg), success(True)]
    else:
        bot.draft = Mock(side_effect=RuntimeError("unsupported method"))
        if mode == "invalid":
            bot.send = Mock(return_value={"message_id": 50, "chat": {"id": 73}})
        if mode == "replaced":
            bot.edit = Mock(return_value=51)
        request_spy.side_effect = lambda *_a, **_kw: success(msg)
    preview.update("!" * 3400 if mode == "long" else "A paragraph " * 6)
    if mode in ("replaced", "invalid"):
        preview.update("Another paragraph " * 5)
    preview.close()
    methods = [
        call.args[0].full_url.split("/")[-1] for call in request_spy.call_args_list
    ]
    if mode == "invalid":
        assert methods == []
        return
    assert methods == (["sendMessageDraft"] if mode == "rejected" else []) + [
        "sendMessage",
        "deleteMessage",
    ]
    assert json.loads(request_spy.call_args_list[-1].args[0].data)["message_id"] == (
        51 if mode == "replaced" else 50
    )


@pytest.mark.parametrize("failure", ["gateway", "body", "timeout", "not_boolean"])
def test_uncertain_rich_post_never_falls_back_on_a_quoted_format_error(
    request_spy, failure
):
    bot = api.Bot("fixture")
    bot.rich = True
    detail = "Bad Request: can't parse entities"
    if failure == "gateway":
        issue = urllib.error.HTTPError(
            "offline", 502, "gateway", {}, io.BytesIO(detail.encode())
        )
    elif failure == "timeout":
        issue = TimeoutError(detail)
    elif failure == "not_boolean":
        issue = io.BytesIO(b'{"ok": "false", "result": {"message_id": 2}}')
    else:
        issue = io.BytesIO(
            json.dumps({"ok": False, "error_code": 503, "description": detail}).encode()
        )
    request_spy.side_effect = [issue, success({"message_id": 3})]
    with pytest.raises(api.TelegramError):
        bot.send(72, "Hello", prose=True)
    assert request_spy.call_count == 1


def test_reaction_must_be_acknowledged(request_spy):
    bot = api.Bot("fixture")
    request_spy.side_effect = [success(False), success(True)]
    with pytest.raises(api.TelegramError):
        bot.react(72, 9, "👍")
    bot.react(72, 9, "👍")
