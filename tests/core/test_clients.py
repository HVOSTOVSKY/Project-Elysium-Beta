import hmac
import json
import threading
import time
from http.client import HTTPConnection
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from ely.conversation import Conversations
from ely.i18n import pack
from ely.web import identity, server


def signed():
    fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 72})}
    text = "\n".join(k + "=" + v for k, v in sorted(fields.items()))
    secret = hmac.digest(b"WebAppData", b"fixture", "sha256")
    fields["hash"] = hmac.digest(secret, text.encode(), "sha256").hex()
    return urlencode(fields)


def test_signature():
    value = signed()
    assert identity(value, "fixture", ["72"]) == "telegram:72"
    for bad, allowed, now in [
        (value.replace("72%7D", "73%7D"), ["73"], None),
        (value, [], None),
        (value, ["72"], time.time() + 4000),
        (value + "&hash=bad", ["72"], None),
    ]:
        with pytest.raises(ValueError):
            identity(bad, "fixture", allowed, now)


@pytest.mark.parametrize("mini", [False, True])
def test_web(mini):
    seen = []
    config = SimpleNamespace(
        locale="ja", telegram=SimpleNamespace(token="fixture", allowed_chats=["72"])
    )
    chat = SimpleNamespace(
        app=SimpleNamespace(cfg=config),
        ui=pack("ja")["ui"],
        reply=lambda scope, text, local: seen.append((scope, text, local)) or "OK",
    )
    with server(chat, 0, mini=mini) as srv:
        t = threading.Thread(target=srv.serve_forever, args=(0.01,))
        t.start()
        try:

            def ask(value):
                c = HTTPConnection("127.0.0.1", srv.server_port, timeout=3)
                if value is None:
                    c.request("GET", "/")
                else:
                    c.request(
                        "POST",
                        "/ask",
                        json.dumps({"text": "猫"}),
                        {"Content-Type": "application/json", "X-Session": value},
                    )
                r = c.getresponse()
                result = r.status, r.read().decode()
                c.close()
                return result

            assert ask("fake")[0] == 403 and not seen
            page = ask(None)[1]
            assert "送信" in page and ("telegram.org" in page) == mini
            assert ("window.Telegram?.WebApp" in page) == mini
            auth = signed() if mini else srv.entry.split("#")[1]
            assert auth not in page and ask(auth)[0] == 200
            assert seen == [("telegram:72" if mini else "default", "猫", not mini)]
        finally:
            srv.shutdown()
            t.join()


def test_specialists_see_only_current_message():
    seen = []
    cfg = SimpleNamespace(locale="zh")

    def client(role):
        return SimpleNamespace(
            chat=lambda msgs, preset: (
                seen.append((role, msgs)) or SimpleNamespace(content="回答")
            )
        )

    chat = Conversations(SimpleNamespace(cfg=cfg, model_for=client))
    for role in ["fast", "code", "vision"]:
        assert chat.reply("telegram:13", f"/{role} 新") == "回答"
        assert (
            seen[-1][0] == role
            and len(seen[-1][1]) == 2
            and seen[-1][1][1]["content"] == "新"
        )
    with pytest.raises(ValueError):
        chat.reply("default", "remote")


@pytest.mark.parametrize("name", ["telegram", "discord", "matrix"])
def test_two_way(name, tmp_path):
    from ely.channels import Transport
    from ely.core.store import Store

    sent = []
    seen = []
    fail = [True]

    def call(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {
                "ok": True,
                "result": [
                    {
                        "update_id": 43,
                        "message": {
                            "from": {"id": 7},
                            "chat": {"id": 7, "type": "private"},
                            "text": "go",
                        },
                    }
                ],
            }
        if method == "GET" and name == "discord":
            return [{"id": "43", "author": {"id": "7"}, "content": "go"}]
        if method == "GET":
            return {
                "next_batch": "next",
                "rooms": {
                    "join": {
                        "7": {
                            "timeline": {
                                "events": [
                                    {
                                        "type": "m.room.message",
                                        "event_id": "43",
                                        "sender": "7",
                                        "content": {"msgtype": "m.text", "body": "go"},
                                    }
                                ]
                            }
                        }
                    }
                },
            }
        if fail.pop() if fail else False:
            raise ConnectionRefusedError("offline")
        sent.append((method, url, data))
        if name == "matrix":
            return {"event_id": "$received"}
        if name == "discord":
            return {"id": "42", "channel_id": "7"}
        return {"ok": True, "result": {"message_id": 1}}

    store = Store(tmp_path / "chat.db")
    chat = SimpleNamespace(
        app=SimpleNamespace(store=store),
        reply=lambda scope, text: seen.append((scope, text)) or "👍" * 2100,
    )

    def make():
        return Transport(
            chat,
            name,
            {"users": ["7"], "rooms": ["7"], "server": "https://example.org"},
            "fixture",
            call,
        )

    try:
        transport = make()
        transport.save("1", "7" if name == "discord" else "")
        transport.deliver("1", "7", "1", "no")
        with pytest.raises(OSError):
            transport.poll()
        again = make()
        again.poll()
        again.poll()
        assert len(seen) == 1 and seen[0][0].startswith(name + ":7")
        assert len(sent) == (3 if name == "discord" else 2)
        assert ("PUT" if name == "matrix" else "POST") == sent[0][0]
        if name == "discord":
            assert sent[0][2]["allowed_mentions"] == {"parse": []}
    finally:
        store.db.close()


@pytest.mark.parametrize("channel", ["telegram", "discord", "matrix"])
def test_interrupted_turn_is_reported_without_replaying_tools(tmp_path, channel):
    from ely.channels import Transport
    from ely.core.store import Store

    store = Store(tmp_path / "chat.db")
    sent = []
    labels = pack("ja")["ui"]
    chat = SimpleNamespace(
        app=SimpleNamespace(store=store),
        reply=lambda *_: pytest.fail("A possibly committed action was replayed"),
        ui=labels,
    )
    opts = {"users": ["7"], "rooms": ["7"], "server": "https://example.org"}

    def send(method, url, headers, body):
        sent.append(body.get("text") or body.get("content") or body.get("body"))
        if channel == "matrix":
            return {"event_id": "$received"}
        if channel == "discord":
            return {"id": "42", "channel_id": "7"}
        return {"ok": True, "result": {"message_id": 1}}

    try:
        original = Transport(chat, channel, opts, "fixture", send)
        with store.db.transaction():
            store.db.execute(
                "INSERT INTO channel_delivery(channel,event,part) VALUES(?,?,-2)",
                (original.key, "42"),
            )
        restarted = Transport(chat, channel, opts, "fixture", send)
        restarted.deliver("42", "7", "7", "execute")
        restarted.deliver("42", "7", "7", "execute")
        assert sent == [labels["interrupted"]]
    finally:
        store.db.close()
