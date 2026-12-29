"""Memory checks across the installed Telegram transport and local profile."""

from contextlib import closing

from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


def test_review_buttons_check_sender_and_stale_claim(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram memory")
    sent, updates = [], []

    def call(method, url, headers, data):
        if url.endswith("/getUpdates"):
            return {"ok": True, "result": updates}
        if url.endswith("/sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("/sendMessage"):
            sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    def click(event, user, button):
        updates[:] = [
            {
                "update_id": event,
                "callback_query": {
                    "id": str(event),
                    "data": button,
                    "from": {"id": user},
                    "message": {
                        "chat": {"id": user, "type": "private"},
                        "message_id": 55,
                    },
                },
            }
        ]
        channel.poll()

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        core = app.registry.plugins["memory"].instance.core
        for scope, name, value in [
            ("telegram:72", "Аня", "музыкант"),
            ("telegram:73", "Ева", "художник"),
        ]:
            entity = core.entity("человек", name, scope=scope)
            core.offer(entity, "навыки", value, "я " + value + " с 2011 года")
            assert len(core.waiting(scope=scope)) == 1
        channel.deliver(1, "72", "72", "/memory")
        assert "музыкант" in sent[-1]["text"] and "2011" in sent[-1]["text"]
        assert "художник" not in sent[-1]["text"]
        yes, no = [
            b["callback_data"] for b in sent[-1]["reply_markup"]["inline_keyboard"][0]
        ]
        click(2, 73, yes)
        assert "музыкант" not in sent[-1]["text"]
        assert len(core.waiting(scope="telegram:72")) == 1
        click(3, 72, yes)
        assert not core.waiting(scope="telegram:72")
        click(4, 72, no)
        assert chat.ui["memory_stale"] in sent[-1]["text"]
        assert len(core.waiting(scope="telegram:73")) == 1
        assert (
            core.db.execute(
                "SELECT status FROM claims WHERE value='музыкант'"
            ).fetchone()[0]
            == "active"
        )


def test_media_observation_needs_a_real_receipt(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram memory")
    cfg.telegram.admin_chats = ["72"]
    cfg.telegram.attachments = True
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        mem = app.registry.plugins["memory"].instance
        calls = []
        monkeypatch.setattr(tg.bot, "send_file", lambda *args: calls.append(args))
        scope = "telegram:72"
        folder = tmp_path / "exports"
        folder.mkdir(exist_ok=True)
        path = folder / "data.json"
        path.write_bytes(b'{"ok":true}')
        mem._learning_turns["example"] = (scope, "turn")

        def emit(area):
            return app.bus.emit(
                "media.ready", scope=area, paths=[str(path)], session="example"
            )

        assert not emit("telegram:73").get("receipts")
        assert emit(scope).get("receipts") == [
            {"scope": scope, "recipient": 72, "path": str(path)}
        ]
        assert [
            r["status"] for r in mem.learning.pending(scope) if r["kind"] == "delivery"
        ] == ["validated"]
        assert not emit(scope).get("receipts")
        assert calls == [(72, path)]
