"""Loss of an HTTP reply must not turn a saved action into another player's draft."""

import json

import pytest
from test_campaign_employment import opened
from test_work_commute import web

from ely.core.scope import reset_scope, set_scope

TOKEN = "ab" * 16


def begin(gm):
    gm.gm_create("port", "Bay", "Find a key", "Iris")
    state = json.loads(gm.actor_state("port", "Iris"))
    return {
        "party": "port",
        "text": "wait 1h",
        "hero": "Iris",
        "revision": 0,
        "move_id": TOKEN,
        "created": state["created_at"],
    }


def test_receipt_survives_restart_but_not_campaign_replacement(tmp_path):
    with opened(tmp_path) as gm:
        move = begin(gm)
        assert web(gm).game_say(move)["revision"] == 1
    with opened(tmp_path) as gm:
        assert gm.move_revision("port", TOKEN) == 1
        assert gm.move_revision("pier", TOKEN) is None
        with pytest.raises(ValueError, match="stale"):
            web(gm).game_say(move | {"revision": 1})
        token = set_scope("telegram:72")
        try:
            assert gm.move_revision("port", TOKEN) is None
            other = begin(gm)
            assert web(gm).game_say(other)["revision"] == 1
        finally:
            reset_scope(token)
        with gm.db.transaction("test.replace"):
            gm.db.execute(
                "DELETE FROM gm_campaign WHERE scope='default' AND campaign='port'"
            )
        assert gm.move_revision("port", TOKEN) is None
        new = begin(gm)
        with pytest.raises(ValueError, match="stale"):
            web(gm).game_say(move)
        assert json.loads(gm.actor_state("port", "Iris"))["revision"] == 0
        assert gm.move_revision("port", TOKEN) is None
        assert new["created"] != move["created"]


@pytest.mark.parametrize(
    "change",
    [
        {"move_id": "not-a-token"},
        {"move_id": []},
        {"created": True},
        {"revision": True},
        {"created": 0},
        {"revision": 1},
    ],
)
def test_untrusted_or_stale_metadata_does_not_advance_the_world(tmp_path, change):
    with opened(tmp_path) as gm:
        move = begin(gm)
        with pytest.raises(ValueError):
            web(gm).game_say(move | change)
        assert json.loads(gm.actor_state("port", "Iris"))["revision"] == 0
        assert gm.move_revision("port", TOKEN) is None


def test_rollback_and_legacy_turn_cannot_leak_a_receipt(tmp_path, monkeypatch):
    with opened(tmp_path) as gm:
        move = begin(gm)

        def abort(*args):
            raise RuntimeError("interrupted")

        with monkeypatch.context() as m:
            m.setattr(gm, "capture_turn", abort)
            with pytest.raises(RuntimeError, match="interrupted"):
                web(gm).game_say(move)
        assert gm.move_revision("port", TOKEN) is None
        assert json.loads(gm.actor_state("port", "Iris"))["revision"] == 0
        assert (
            web(gm).game_say(
                {"party": "port", "hero": "Iris", "text": "wait 1h", "revision": 0}
            )["revision"]
            == 1
        )
        assert gm.move_revision("port", TOKEN) is None


def test_newer_scene_is_never_narrated_for_an_old_request(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with opened(tmp_path) as gm:
        begin(gm)
        gm.gm_mode("port", "narrated")
        chat = Mock(return_value={"narration": "The ferry is back."})
        gm.ctx.llm = SimpleNamespace(chat_json=chat)
        original = gm.gm_story

        def advance_then_read(key):
            gm.gm_note(key, "A new clue.")
            return original(key)

        monkeypatch.setattr(gm, "gm_story", advance_then_read)
        answer = json.loads(gm.gm_act("port", "look", 1))
        assert answer["revision"] == 3
        assert answer["narration_error"] == "stale"
        chat.assert_not_called()


def test_late_narration_does_not_mirror_a_different_clients_turn(tmp_path, monkeypatch):
    from unittest.mock import Mock

    with opened(tmp_path) as gm:
        panel = web(gm)
        send = Mock()
        monkeypatch.setattr(panel, "_mirror_target", lambda: (send, 77))
        move = begin(gm)
        gm.panel_action("port", 0, "mirror", {"on": True})
        finish = panel._turn_delivery("port")
        result = {"mirror_tg": True, "created_at": move["created"], "revision": 1}
        finish({**result, "last": "Newer move", "narration_error": "stale"})
        send.bot.send.assert_not_called()
        send.bot.send.return_value = {"message_id": 7, "chat": {"id": 77}}
        finish({**result, "last": "Current move"})
        send.bot.send.assert_called_once_with(77, "Current move")


@pytest.mark.parametrize("switch", ["owner", "bot", "turn", "missing", "wrong", "offline", "send_error", "ok"])
def test_mirror_keeps_the_recipient_of_the_submitted_turn(tmp_path, monkeypatch, switch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with opened(tmp_path) as gm:
        move = begin(gm)
        panel = web(gm)
        panel.role = "admin"
        bot, other = Mock(), Mock()
        channel = SimpleNamespace(bot=bot, tg=SimpleNamespace(admin_chats=["72", "73"]))
        channel.destination = lambda: int(channel.tg.admin_chats[0])
        panel.app.registry.plugins["telegram"] = SimpleNamespace(instance=channel)
        panel.game_act({"party": "port", "action": "mirror", "on": True, "revision": 0})
        move["revision"] = 1
        resolve = gm._resolve_turn

        def interleave(*args, **kwargs):
            result = resolve(*args, **kwargs)
            if switch == "owner":
                channel.tg.admin_chats.reverse()
            if switch == "bot":
                channel.bot = other
            if switch == "turn":
                gm.panel_action("port", 2, "mirror", {"on": False})
            return result

        if switch == "offline":
            channel.destination = Mock(side_effect=OSError("offline"))
        if switch == "send_error":
            bot.send.side_effect = OSError("connection lost")
        bot.send.return_value = None if switch == "missing" else {
            "message_id": 9, "chat": {"id": 73 if switch == "wrong" else 72}
        }
        monkeypatch.setattr(gm, "_resolve_turn", interleave)
        result = panel.game_say(move)
        assert result["revision"] == 2
        assert gm.move_revision("port", TOKEN) == 2
        if switch in ("owner", "bot", "turn", "offline"):
            bot.send.assert_not_called()
        else:
            bot.send.assert_called_once()
            assert bot.send.call_args.args[0] == 72
        other.send.assert_not_called()
        if switch != "ok":
            assert result.get("delivery_error") == "telegram"
        else:
            assert "delivery_error" not in result
        with pytest.raises(ValueError, match="stale"):
            panel.game_say(move)
        assert gm._read("port")["turn"] == (3 if switch == "turn" else 2)
