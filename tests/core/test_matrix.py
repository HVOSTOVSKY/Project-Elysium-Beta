"""Matrix incremental timeline recovery across outages and profile restarts."""

from contextlib import closing, contextmanager
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from ely.channels import Transport
from ely.core.store import Store
from ely.i18n import pack

ROOM = "!work:server.test"
USER = "@river:server.test"
SINCE = "s/1?&+"


def text(key, sender=USER, **extra):
    return {
        "event_id": "$" + key,
        "type": "m.room.message",
        "sender": sender,
        "content": {"msgtype": "m.text", "body": key, **extra},
    }


def batch(*events, prev="p+5"):
    timeline = {"limited": True, "prev_batch": prev, "events": list(events)}
    return {"next_batch": "after", "rooms": {"join": {ROOM: {"timeline": timeline}}}}


@pytest.fixture
def server(tmp_path):
    state = SimpleNamespace(
        pages={}, calls=[], replies=[], sent=[], sync=batch(text("new"))
    )

    def call(method, url, headers, data):
        path = urlsplit(url)
        if method == "PUT":
            state.sent.append((path.path, data["body"]))
            return {"event_id": "$receipt"}
        if path.path.endswith("/sync"):
            return state.sync
        assert path.path.endswith("/rooms/" + quote(ROOM, safe="") + "/messages")
        args = parse_qs(path.query)
        assert args["dir"] == ["f"] and args["to"] == ["p+5"]
        start = args["from"][0]
        state.calls.append(start)
        reply = state.pages[start]
        if isinstance(reply, Exception):
            raise reply
        return reply

    @contextmanager
    def client():
        store = Store(tmp_path / "chat.db")
        chat = SimpleNamespace(
            app=SimpleNamespace(store=store),
            ui=pack("en")["ui"],
            reply=lambda scope, body: state.replies.append((scope, body)) or body,
        )
        with closing(store.db):
            yield Transport(
                chat,
                "matrix",
                {"server": "https://server.test", "rooms": [ROOM], "users": [USER]},
                "fixture",
                call,
            )

    state.client = client
    return state


def test_fill_gap_before_live_events(server):
    server.pages = {
        SINCE: {
            "chunk": [text("a"), text("private", sender="@else:server.test")],
            "end": "x",
        },
        "x": {"chunk": [], "end": "y"},
        "y": {
            "chunk": [
                text("a"),
                text("b"),
                text("edit", **{"m.relates_to": {"rel_type": "m.replace"}}),
            ]
        },
    }
    server.sync = batch(text("b"), text("new"))
    server.sync["rooms"]["join"]["!other:server.test"] = {"timeline": {"limited": True}}
    with server.client() as client:
        client.poll()
        assert not server.calls and not server.replies
        client.save(SINCE)
        client.poll()
        assert server.replies == [
            ("matrix:" + USER + ":" + ROOM, k) for k in ("a", "b", "new")
        ]
        assert server.calls == [SINCE, "x", "y"]
        assert client.cursor() == "after"


def test_restart_preserves_all_ids_until_sync_commits(server):
    server.pages = {
        SINCE: {"chunk": [text("first"), text("middle")], "end": "later"},
        "later": OSError("disconnected"),
    }
    with server.client() as client:
        client.save(SINCE)
        client.deliver("$first", ROOM, USER, "first")
        # Simulate a long uncommitted batch without issuing thousands of replies.
        with client.db.transaction():
            client.db.execute(
                """WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i < 2048)
                INSERT INTO channel_delivery(channel,event,part) SELECT ?, 'ev'||i,-1 FROM n""",
                (client.key,),
            )
        with pytest.raises(OSError, match="disconnected"):
            client.poll()
        assert client.cursor() == SINCE
    server.pages["later"] = {"chunk": [text("last")], "end": "p+5"}
    with server.client() as client:
        client.poll()
        assert [v for _, v in server.replies] == ["first", "middle", "last", "new"]
        assert client.cursor() == "after"
        assert (
            client.db.execute("SELECT count(*) FROM channel_delivery").fetchone()[0]
            <= 2048
        )


@pytest.mark.parametrize("problem", ["cursor", "page", "cycle", "token", "stop"])
def test_no_advance_on_incomplete_pages(server, problem):
    server.pages[SINCE] = {"chunk": [], "end": "x"}
    server.pages["x"] = {"chunk": [], "end": SINCE}
    with server.client() as client:
        client.save(SINCE)
        if problem == "cursor":
            server.sync = batch(text("new"), prev="")
        if problem == "page":
            server.pages[SINCE] = {}
        if problem == "token":
            server.sync["next_batch"] = None
        if problem == "stop":
            client.stop.set()
        with pytest.raises((ValueError, InterruptedError)):
            client.poll()
        assert client.cursor() == SINCE and not server.replies


@pytest.mark.parametrize(
    "name,invalid",
    [
        ("matrix", {}),
        ("matrix", {"event_id": " "}),
        ("matrix", {"event_id": "$valid", "errcode": "M_FORBIDDEN"}),
        ("discord", {"id": "123", "channel_id": "42"}),
        ("discord", {"id": True, "channel_id": "7"}),
        ("discord", {"id": "123", "channel_id": "7", "nonce": "wrong"}),
    ],
)
def test_bad_receipt_retries_same_part_without_second_turn(tmp_path, name, invalid):
    replies, attempts = [], []

    def send(method, url, headers, data):
        attempts.append((url, data))
        if len(attempts) == 1:
            return invalid
        if name == "discord":
            return {"id": "182", "channel_id": "7", "nonce": data["nonce"]}
        return {"event_id": "$confirmed"}

    def client():
        chat = SimpleNamespace(
            app=SimpleNamespace(store=Store(tmp_path / "room.db")),
            ui=pack("en")["ui"],
            reply=lambda *a: replies.append(a) or "hello",
        )
        return Transport(
            chat,
            name,
            {"users": ["7"], "rooms": ["7"], "server": "https://server.test"},
            "fixture",
            send,
        )

    channel = client()
    with closing(channel.db), pytest.raises(OSError, match="unconfirmed"):
        channel.deliver("e", "7", "7", "msg")
    channel = client()
    with closing(channel.db):
        channel._retry_pending()
        channel.deliver("e", "7", "7", "msg")
        assert channel.db.execute("SELECT body,part FROM channel_delivery").fetchone()[
            :
        ] == (None, -1)
    assert len(replies) == 1 and len(attempts) == 2 and attempts[0] == attempts[1]


def test_replayed_own_receipt_never_becomes_a_new_question(server):
    with server.client() as client:
        client.save(SINCE)
        server.sync = batch(text("question"), prev=SINCE)
        client.poll()
    with server.client() as client:
        echo = text("receipt")
        echo["content"]["body"] = "sent reply"
        wrong_room = text("wrong-room")
        wrong_room["room_id"] = "!other:server.test"
        server.sync = batch(echo, wrong_room, text("next"), prev="after")
        client.poll()
        assert [v for _, v in server.replies] == ["question", "next"]


def test_stop_during_backfill_leaves_rest_for_restart(server):
    server.pages[SINCE] = {"chunk": [text("first"), text("later")]}
    with server.client() as client:
        client.save(SINCE)
        reply = client.chat.reply

        def stop_after_first(*args):
            client.stop.set()
            return reply(*args)

        client.chat.reply = stop_after_first
        with pytest.raises(InterruptedError):
            client.poll()
        assert client.cursor() == SINCE
        assert [v for _, v in server.replies] == ["first"]
    with server.client() as client:
        client.poll()
        assert [v for _, v in server.replies] == ["first", "later", "new"]
