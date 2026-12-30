"""Check narrative claims against the selected campaign without replaying actions."""

import json
import threading
import time
from contextlib import closing
from unittest.mock import Mock

import pytest
from test_game_album import act, start
from test_game_session_tools import identity
from test_telegram_topics import bot as bot
from test_workstation_port import prepare

from ely.app import App

FALSE = "Jo was born in the inland town"
FACT = "Jo was born at sea"


def finding(phrase=FALSE, fact=FACT):
    return {"фраза": phrase, "канон": fact}


@pytest.fixture
def game(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        gm.gm_note("port", FACT)
        gm.gm_note("port", "Disputed birthplace")
        act(web, "canon_dispute", id=2)
        gm.gm_mode("port", "narrated")
        yield web


def move(web):
    gm = web._gm()
    return json.loads(gm.gm_act("port", "wait 1m", gm._read("port")["turn"]))


def review(web):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        state = web.game_state("port")
        if not state.get("checking_canon"):
            return state.get("canon_warning")
        time.sleep(0.025)
    pytest.fail("check still running")


def test_background(game):
    entered = threading.Event()
    release = threading.Event()

    def respond(messages, schema, **kw):
        if "narration" in schema["properties"]:
            return {"narration": FALSE + "."}
        entered.set()
        assert release.wait(8)
        return {
            "противоречия": [
                finding(),
                finding(),
                finding("Jo used to live abroad"),
                finding(FALSE, "Invented lineage"),
                None,
            ]
        }

    gm = game._gm()
    game.app.llm.chat_json = Mock(side_effect=respond)
    try:
        turn = move(game)
        assert turn["narration"] == FALSE + "."
        assert entered.wait(2)
        assert game.game_state("port")["checking_canon"]
        before = gm._read("port")
    finally:
        release.set()
    warning = review(game)
    assert warning["items"] == [{"quote": FALSE, "fact": FACT}]
    checked = json.loads(game.app.llm.chat_json.call_args.args[0][-1]["content"])
    assert FACT in str(checked) and "Disputed birthplace" not in str(checked)
    assert gm._read("port") == before


def dispute(web):
    web.app.llm.chat_json = Mock(
        side_effect=[
            {"narration": FALSE + ".", "choices": ["I leave."]},
            {"противоречия": [finding()]},
        ]
    )
    turn = move(web)
    assert review(web)
    return turn


def test_next_scene(game):
    gm = game._gm()
    turn = dispute(game)
    game.app.llm.chat_json = Mock(return_value={})
    offline = move(game)
    assert offline["scene_retry"]
    game.app.llm.chat_json = Mock(return_value={"narration": "A bell rings."})
    assert (
        json.loads(gm.retry_narration("port", offline["revision"]))["narration"]
        == "A bell rings."
    )
    request = json.loads(game.app.llm.chat_json.call_args.args[0][-1]["content"])
    assert request["canon_correction"] == [{"quote": FALSE, "fact": FACT}]
    assert FALSE not in str(request["history"])
    move(game)
    assert (
        "canon_correction"
        not in game.app.llm.chat_json.call_args.args[0][-1]["content"]
    )
    assert gm._read("port")["turn"] == turn["revision"] + 2


def test_rewrite_checks_the_reviewed_world_before_inference(game, monkeypatch):
    gm = game._gm()
    turn = dispute(game)
    narrate = gm._narrate
    game.app.llm.chat_json = Mock(return_value={"narration": "A new chapter."})

    def dispatch(*args, **kwargs):
        with gm.db.transaction("test.edit"):
            gm.db.execute(
                "UPDATE gm_campaign SET world=json_set(world,'$.weather_note','rain') WHERE campaign='port'"
            )
        return narrate(*args, **kwargs)

    monkeypatch.setattr(gm, "_narrate", dispatch)
    assert json.loads(gm.reviews.rewrite("port", turn["revision"])) == {"error": "stale"}
    game.app.llm.chat_json.assert_not_called()
    assert gm._read("port")["weather_note"] == "rain"
    assert not gm._scenes_running


def test_rewrite_only_the_text(game):
    gm = game._gm()
    turn = dispute(game)
    before = gm._read("port")
    previous = gm.snapshots("port", turn["revision"])
    game.app.llm.chat_json = Mock(return_value={})
    with pytest.raises(ValueError, match="offline"):
        act(game, "rewrite_scene")
    assert review(game) and gm._read("port") == before
    replacement = "The ship was Jo’s first home."
    game.app.llm.chat_json = Mock(
        return_value={"narration": replacement, "choices": ["I listen."]}
    )
    result = act(game, "rewrite_scene")
    assert result["narration"] == replacement and not review(game)
    prompt = json.loads(game.app.llm.chat_json.call_args.args[0][-1]["content"])
    assert prompt["canon_correction"] == [{"quote": FALSE, "fact": FACT}]
    assert prompt["rewrite_scene"] is True
    before["history"][-1]["text"] = before["narration"] = replacement
    before["choices"] = ["I listen."]
    assert gm._read("port") == before
    assert gm.snapshots("port", turn["revision"]) == previous
    with pytest.raises(ValueError, match="stale"):
        act(game, "rewrite_scene")
    assert game.app.llm.chat_json.call_count == 1


@pytest.mark.parametrize(
    "lang,false,fact,label",
    [
        ("en", "Iris grew up in the desert", "Iris grew up on an island", "Rewrite"),
        ("ru", "Ирис выросла в пустыне", "Ирис выросла на острове", "Переписать"),
        ("ja", "アイリスは砂漠で育った", "アイリスは島で育った", "書き直す"),
        ("zh", "艾莉丝在沙漠长大", "艾莉丝在岛上长大", "重写"),
    ],
)
def test_localized_review(tmp_path, monkeypatch, lang, false, fact, label):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        gm.gm_note("port", fact)
        gm.gm_mode("port", "narrated")
        app.llm.chat_json = Mock(
            side_effect=[{"narration": false}, {"противоречия": [finding(false, fact)]}]
        )
        move(web)
        warning = review(web)
        assert warning and label in warning["rewrite"]
        assert fact in warning["message"] and false in warning["message"]


def test_telegram_correction(bot):
    with bot() as c:
        tg = c.transport.rich
        tg.notifications = True
        tg.bot = Mock(token="fixture")
        sent = threading.Event()

        def deliver(chat, body, **options):
            sent.set()
            return {"message_id": 500, "chat": {"id": int(chat)}}

        tg.bot.send.side_effect = deliver
        with identity("telegram:72"):
            gm = c.app.registry.plugins["gm"].instance
            gm.gm_create("port", "Port", "Explore", "Jo")
            gm.gm_note("port", FACT)
            gm.gm_mode("port", "narrated")
            c.app.llm.chat_json = Mock(
                side_effect=[{"narration": FALSE + "."}, {"противоречия": [finding()]}]
            )
            rev = gm._read("port")["turn"]
            gm.gm_act("port", "wait 1m", rev)
            assert sent.wait(3)
            assert tg.bot.send.call_count == 1
            call = tg.bot.send.call_args
            assert str(call.args[0]) == "72" and FACT in call.args[1]
            button = call.kwargs["keyboard"][0][0]
            assert "Переписать" in button["text"]
        c.app.llm.chat_json = Mock(
            return_value={"narration": "The ship was Jo’s first home."}
        )
        assert "ship" in c.send(room=72, thread=None, button=button["callback_data"])
        c.send(room=72, thread=None, button=button["callback_data"])
        assert c.app.llm.chat_json.call_count == 1


def test_late_review_cannot_replace_a_newer_scene(game):
    gm = game._gm()
    entered, release = threading.Event(), threading.Event()

    def respond(messages, schema, **kwargs):
        if "narration" in schema["properties"]:
            return {"narration": "A bell rings." if entered.is_set() else FALSE + "."}
        entered.set()
        assert release.wait(6)
        return {"противоречия": [finding()]}

    game.app.llm.chat_json = Mock(side_effect=respond)
    try:
        old = move(game)
        assert entered.wait(3)
        worker = gm.reviews.worker
        assert move(game)["narration"] == "A bell rings."
    finally:
        release.set()
    worker.join(3)
    assert not worker.is_alive()
    assert not review(game)
    assert not gm.db.execute("SELECT 1 FROM gm_canon_review").fetchone()
    assert json.loads(gm.reviews.rewrite("port", old["revision"]))["error"] == "stale"
    assert game.app.llm.chat_json.call_count == 3


def test_no_owner_notice_for_another_player(bot):
    with bot() as c, identity("telegram:73"):
        tg = c.transport.rich
        tg.notifications = True
        tg.bot = Mock(token="fixture")
        gm = c.app.registry.plugins["gm"].instance
        gm.gm_create("port", "Port", "Explore", "Jo")
        gm.gm_note("port", FACT)
        gm.gm_mode("port", "narrated")
        c.app.llm.chat_json = Mock(
            side_effect=[{"narration": FALSE + "."}, {"противоречия": [finding()]}]
        )
        gm.gm_act("port", "wait 1m", gm._read("port")["turn"])
        worker = gm.reviews.worker
        if worker:
            worker.join(3)
        assert json.loads(gm.gm_state("port"))["canon_warning"]
        tg.bot.send.assert_not_called()


def test_review_worker_failure_preserves_the_turn_and_next_check(game, monkeypatch):
    gm = game._gm()
    start_thread = threading.Thread.start

    def start_worker(worker):
        if worker.name == "gm-review":
            raise RuntimeError("no worker")
        return start_thread(worker)

    game.app.llm.chat_json = Mock(return_value={"narration": FALSE + "."})
    before = gm._read("port")["turn"]
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", start_worker)
        saved = move(game)
        assert saved["revision"] == before + 1 and saved["narration"] == FALSE + "."
        assert not saved.get("checking_canon")
        assert gm.reviews.worker is None and not gm.reviews.tasks
        assert gm._read("port")["turn"] == before + 1
        game.app.llm.chat_json.assert_called_once()
    next_turn = dispute(game)
    assert next_turn["revision"] == before + 2
