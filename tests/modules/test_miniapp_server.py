"""An interrupted Mini App response should end only its own connection."""

from unittest.mock import Mock

import pytest

from modules.communications.miniapp.server import make


@pytest.mark.parametrize(
    "error", [BrokenPipeError, ConnectionResetError, ConnectionAbortedError]
)
@pytest.mark.parametrize("part", ["headers", "body"])
def test_disconnect_during_reply(error, part):
    with make(("127.0.0.1", 0), lambda: "", access_key="fixture") as srv:
        handler = Mock(headers={}, close_connection=False)
        writer = handler.end_headers if part == "headers" else handler.wfile.write
        writer.side_effect = error()
        srv.RequestHandlerClass.reply(handler, 200, b"ok")
        assert handler.close_connection
        writer.assert_called_once()
        if part == "headers":
            handler.wfile.write.assert_not_called()


def test_other_write_errors_are_visible():
    with make(("127.0.0.1", 0), lambda: "", access_key="fixture") as srv:
        handler = Mock(headers={})
        handler.wfile.write.side_effect = OSError("unexpected")
        with pytest.raises(OSError, match="unexpected"):
            srv.RequestHandlerClass.reply(handler, 200, b"ok")


def test_loopback_redirect_stops_at_first_response():
    from http.client import HTTPConnection
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    seen = []

    class Backend(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers.get("X-Elysium-Key")))
            if self.path == "/telegram/api/home":
                self.send_response(302)
                self.send_header("Location", "/redirect")
            else:
                self.send_response(200)
            self.end_headers()

    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Backend) as back,
        make(
            ("127.0.0.1", 0),
            lambda: f"http://127.0.0.1:{back.server_port}",
            access_key="fixture",
        ) as proxy,
    ):
        threads = [Thread(target=s.serve_forever, args=(0.02,)) for s in (back, proxy)]
        for thread in threads:
            thread.start()
        client = HTTPConnection(*proxy.server_address, timeout=3)
        try:
            client.request("GET", "/telegram/api/home")
            assert client.getresponse().status == 502
            assert seen == [("/telegram/api/home", "fixture")]
        finally:
            client.close()
            for server in (proxy, back):
                server.shutdown()
            for thread in threads:
                thread.join(2)


def test_loopback_only():
    with pytest.raises(ValueError):
        with make(("0.0.0.0", 0), lambda: "", access_key="fixture"):
            pass


def test_game_journal_uses_shared_editor_labels_without_mutating_pack():
    import json

    from ely.i18n import LANGUAGES, pack
    from modules.communications.miniapp.server import translations

    before = {lang: json.dumps(pack(lang), ensure_ascii=False) for lang in LANGUAGES}
    data = translations().decode().split("const labels=", 1)[1]
    labels, _ = json.JSONDecoder().raw_decode(data)
    for lang in LANGUAGES:
        profile = pack(lang)
        mobile, controls = labels[lang]
        assert json.dumps(profile, ensure_ascii=False) == before[lang]
        assert mobile == profile["mini"]
        assert controls == profile["mini_game"]["labels"]
        for key in ("assign", "step", "fail", "link_clues", "new_step", "pose", "alias", "id_yes"):
            assert mobile["master"][key] == profile["workstation"]["gm_master_" + key]


def test_appearance_options_have_mobile_labels_for_each_language():
    import json

    from ely.i18n import LANGUAGES
    from modules.communications.miniapp.server import translations
    from plugins.gm.appearance import FACE, LOOKS, NAILS, POLISH

    data = translations().decode().split("const labels=", 1)[1]
    labels, _ = json.JSONDecoder().raw_decode(data)
    expected = set(FACE) | set(LOOKS) | set(NAILS) | set(POLISH)
    for options in (FACE, NAILS):
        for values in options.values():
            expected.update(values)
    for lang in LANGUAGES:
        mobile, _ = labels[lang]
        assert expected == set(mobile["style"])
        assert all(mobile["style"].values())
        for key in ("new_quest", "new_clue"):
            assert len(mobile["master"][key].split("|")) == 3


def test_action_picker_covers_campaign_combat_and_sample_in_each_language():
    from ely.i18n import LANGUAGES, pack
    from plugins.gm import bank, life, simulation

    sample = {
        "serve", "appeal", "bandage", "ember", "attack", "guard", "flee", "rest", "hunt",
        "talk", "patrol", "steal", "work", "eat", "aid", "buy", "hospital", "forge",
        "break_siege", "betray",
    }
    world = {
        "train", "learn", "cast", "forget", "message", "reply", "shop", "purchase", "store",
        "retrieve", "jobhunt", "schedule", "plan",
        "pledge", "npc_pledge", "keep_word", "break_word", "promise", "favor", "fulfill", "birthday",
        "lesson", "drink", "wash", "encounter", "rumor", "seed", "deny", "hush", "try", "travel", "meet",
        "talk", "clue", "scene", "rest", "work", "quest", "faction", "conflict", "buy", "eat",
        "aid", "fight", "steal", "heal", "look", "wait", "finish", "death_save", "attack",
        "counter", "retreat", "serve", "crisis", "broadcast", "social", "handoff",
    }
    world.update(life.ACTIONS, simulation.ACTIONS)
    for lang in LANGUAGES:
        labels = pack(lang)
        moves = labels["mini"]["moves"]
        assert set(moves) == (world | sample) - set(bank.OPERATIONS)
        assert all(moves.values())
        assert moves["seed"] != moves["hush"] != moves["deny"]
        assert all(labels["mini"]["knowledge"][key] for key in ("report", "payment", "confirm_hush"))
        assert all(labels["game"]["btn_" + key] == moves[key] for key in sample)
