"""Recovery must complete the saved scene without playing the move twice."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from modules.communications.local_web.game import GameMixin
from plugins.gm.plugin import GameMaster


@contextmanager
def open_party(tmp_path, chat=None):
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "party.db"),
            cfg=SimpleNamespace(locale="en"),
            llm=SimpleNamespace(chat_json=chat) if chat else None,
        )
    )
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    try:
        yield gm, web
    finally:
        gm.db.close()


def state(gm):
    return json.loads(gm.gm_state("bay"))


def begin(gm):
    gm.gm_create("bay", "Quay", "Pilot", "Iris")
    gm.gm_mode("bay", "narrated")


def test_resume_after_crash_once_and_only_for_saved_turn(tmp_path):
    def interrupted(*args, **kwargs):
        raise InterruptedTurn

    class InterruptedTurn(BaseException):
        pass

    with open_party(tmp_path, interrupted) as (gm, web):
        begin(gm)
        with pytest.raises(InterruptedTurn):
            gm.gm_act("bay", "buy", 1)
        after = state(gm)
        assert after["revision"] == 2 and after["scene_retry"]
        snapshots = gm.snapshots("bay", 2)
    calls = []

    def scene(*args, **kwargs):
        calls.append(1)
        return {"narration": "The shopkeeper waves.", "choices": ["Go outside"]}

    request = {"party": "bay", "action": "retry_narration", "revision": 2}
    with open_party(tmp_path, scene) as (gm, web):
        for revision in (1, None, True):
            with pytest.raises(ValueError):
                web.game_act(dict(request, revision=revision))
        assert not calls
        reply = web.game_act(request)
        assert reply["revision"] == 2
        with pytest.raises(ValueError):
            web.game_act(request)
        assert calls == [1]
    with open_party(tmp_path) as (gm, web):
        current = state(gm)
        assert not current.get("scene_retry")
        assert current["narrations"] == 1 and gm.snapshots("bay", 2) == snapshots
        assert (
            web.game_history("bay")["messages"][-1]["text"] == "The shopkeeper waves."
        )
        assert current["choices"] == ["Go outside"]
        for key in ("coins", "bag", "hour", "minute", "needs", "rolls", "revision"):
            assert current.get(key) == after.get(key)
        gm.rewind("bay", 2)
        assert state(gm)["coins"] > after["coins"]


def test_resume_preserves_pending_when_offline_and_expires_on_edit(tmp_path):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        reply = json.loads(gm.gm_act("bay", "wait 1", 1))
        assert reply["narration_error"] == "offline"
        assert state(gm)["scene_retry"]
        assert json.loads(gm.retry_narration("bay", 2))["narration_error"] == "offline"
        assert state(gm)["scene_retry"]
        gm.gm_note("bay", "A private clue")
        assert not state(gm).get("scene_retry")
        assert json.loads(gm.retry_narration("bay", 2))["error"] == "stale"
        assert json.loads(gm.retry_narration("bay", 3))["error"] == "stale"


def test_resume_late_output_does_not_replace_the_next_turn(tmp_path):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        gm.gm_act("bay", "look", 1)

        def competing(*args, **kwargs):
            gm.gm_note("bay", "New clue")
            return {"narration": "Wrong turn"}

        gm.ctx.llm = SimpleNamespace(chat_json=competing)
        assert json.loads(gm.retry_narration("bay", 2))["narration_error"] == "stale"
        assert "Wrong turn" not in gm.gm_state("bay")
        assert state(gm)["revision"] == 3


def test_resume_no_model_request_for_manual_resolution(tmp_path):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        gm.gm_act("bay", "look", 0)
        assert not state(gm).get("scene_retry")
        assert json.loads(gm.retry_narration("bay", 1))["error"] == "stale"


def test_resume_advances_one_stage_only_and_concurrent_press_is_rejected(tmp_path):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        gm.panel_action(
            "bay",
            0,
            "edit",
            {
                "op": "story",
                "kind": "задание",
                "value": "Port | Report | Find the compass;Find the compass",
            },
        )
        result = json.loads(
            gm._resolve_turn("bay", "look", 1, player_text="I look for the compass.")
        )
        assert result["narration_error"] == "offline"
        assert result["quests"][0]["этапы"][0]["статус"] == "текущий"
    with open_party(tmp_path) as (gm, web):

        def reply(messages, *args, **kwargs):
            assert json.loads(gm.retry_narration("bay", 2)) == {"error": "stale"}
            assert "I look for the compass." in messages[-1]["content"]
            return {"narration": "Iris found the compass."}

        gm.ctx.llm = SimpleNamespace(chat_json=reply)
        result = json.loads(gm.retry_narration("bay", 2))
        assert "error" not in result
        stages = state(gm)["quests"][0]["этапы"]
        assert [s["статус"] for s in stages] == ["готово", "текущий"]
        assert stages[0]["закрыто"]["ход"] == 2
        gm.rewind("bay", 2)
        assert state(gm)["quests"][0]["этапы"][0]["статус"] == "текущий"


def test_resume_defers_offers_until_the_scene_is_available(tmp_path):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "A storm", "Iris")
        gm.gm_mode("bay", "narrated")
        assert state(gm)["theme_offer"]["key"] == "storm"
        before = json.loads(gm.gm_act("bay", "jobhunt", 1))
        assert before.get("scene_retry")
        assert "theme_offer" not in before
        assert "theme_offer" not in web.game_history("bay")
        assert "choice_card" not in gm.panel_offers(before)
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "New jobs."})
        after = web.game_act({"party": "bay", "action": "retry_narration", "revision": 2})
        assert after["revision"] == 2
        assert state(gm)["theme_offer"]["key"] == "storm"
        card = gm.panel_offers(state(gm))["choice_card"]
        assert gm.panel_command("bay", "choice_card", {"tag": card["tag"], "index": 0}).startswith("hire ")


@pytest.mark.parametrize("action", ["theme_offer", "choice_card"])
def test_old_offer_cannot_discard_the_saved_turn(tmp_path, action):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "A storm", "Iris")
        gm.gm_mode("bay", "narrated")
        gm.gm_act("bay", "jobhunt", 1)
        assert state(gm)["scene_retry"]
        with pytest.raises(ValueError):
            if action == "theme_offer":
                gm.panel_action("bay", 2, action, {"value": "storm", "yes": 1})
            else:
                gm.panel_command("bay", action, {"tag": "job-2", "index": 0})
        assert state(gm)["revision"] == 2 and state(gm)["scene_retry"]


@pytest.mark.parametrize("interrupted", [True, False])
def test_long_campaign_keeps_last_spoken_action_for_the_narrator(tmp_path, interrupted):
    said = "I eat dinner under the orange canopy."
    received = []

    def answer(messages, schema, **kwargs):
        if "verb" in schema["properties"]:
            return {"verb": "eat", "argument": "-"}
        received.append(json.loads(messages[-1]["content"]))
        if interrupted and len(received) == 1:
            return None
        return {"narration": "You finish dinner under the orange canopy."}

    with open_party(tmp_path, answer) as (gm, web):
        begin(gm)
        gm.gm_hero("bay", "second", "Kai")
        gm.panel_action("bay", 2, "edit", {"op": "need", "name": "голод", "value": 80, "hero": "Kai"})
        saved = gm._read("bay")
        saved["heroes"]["Kai"]["bag"] = {f"crate {i}": 1 for i in range(1500)}
        with gm.db.transaction():
            gm.db.execute("UPDATE gm_campaign SET world=?", (json.dumps(saved),))
        result = web.game_say({"party": "bay", "text": said, "hero": "Kai", "revision": 3})
        if interrupted:
            assert result["scene_retry"]
    with open_party(tmp_path, answer) as (gm, web):
        if interrupted:
            result = web.game_act({"party": "bay", "action": "retry_narration", "revision": 4})
        assert len(received) == 1 + interrupted
        for prompt in received:
            assert "bag" not in prompt and "crate 1499" not in str(prompt)
            assert prompt["hero"] == "Kai" and prompt["elapsed_minutes"] == 25
            assert prompt["history"][-1]["action"] == said
            assert prompt["history"][-1]["actor"] == "Kai"
            assert prompt["history"][-1]["resolved"] == "dine"
        assert result["revision"] == 4 and result["heroes"]["Kai"]["needs"]["голод"] == 36


@pytest.mark.parametrize("image,thought,voice", [
    ("A red sail rises above the pier.", "Iris thinks about the code.", "The bell sounds loud."),
    ("Алый парус поднимается над причалом.", "Ирис думает о пароле.", "Слышен звон."),
    ("赤い帆が桟橋の上に広がる。", "イリスは暗証番号を思い出す。", "鐘の音が聞こえる。"),
    ("红帆在码头上升起。", "伊莉丝想起了密码。", "传来钟声。"),
])
def test_narrated_frame_recovers_only_the_visible_action(tmp_path, monkeypatch, image, thought, voice):
    def reply(*args, **kwargs):
        return {"narration": f"{image} {thought} {voice}", "choices": ["Return home"]}

    with open_party(tmp_path) as (gm, web):
        begin(gm)
        monkeypatch.setattr(gm, "_wake_album", lambda: None)
        gm._save_album("bay", {"mode": "now"})
        gm.gm_act("bay", "look", 1)
        queued = gm._album("bay")
        assert "due" not in queued
        initial = next(f for f in queued["queue"] if not f["who"])
        assert initial["turn"] == 2
    with open_party(tmp_path, reply) as (gm, web):
        monkeypatch.setattr(gm, "_wake_album", lambda: None)
        answer = json.loads(gm.retry_narration("bay", 2))
        assert answer["revision"] == 2 and answer["narration"]
        ready = gm._album("bay")
        assert ready["due"] > 0
        frame = next(f for f in ready["queue"] if not f["who"])
        assert (frame["width"], frame["height"]) == (1472, 832)
        assert (frame["id"], frame["seed"]) == (initial["id"], initial["seed"])
        assert image in frame["prompt"]
        assert all(s not in frame["prompt"] for s in (voice, thought, "Return home"))
        assert all(image not in f["prompt"] for f in ready["queue"] if f["who"])
        assert image in json.loads(gm.for_campaign("bay").gm_portrait())["prompt"]
        assert image not in json.loads(gm.gm_portrait("bay", "Iris"))["prompt"]
        gm.gm_note("bay", "The boat leaves")
        assert frame in gm._album("bay")["queue"]


@pytest.mark.parametrize("intervene", ["edit", "disable", "undo"])
def test_late_illustration_cannot_revive_a_cancelled_frame(tmp_path, monkeypatch, intervene):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        monkeypatch.setattr(gm, "_wake_album", lambda: None)
        gm._save_album("bay", {"mode": "now"})

        def delayed(*args, **kwargs):
            assert "due" not in gm._album("bay")
            if intervene == "edit":
                gm.gm_note("bay", "Moved on")
            elif intervene == "undo":
                gm.rewind("bay", 2)
            else:
                monkeypatch.setattr(gm, "_studio", lambda: True)
                monkeypatch.setattr(gm, "_allowed", lambda scope: True)
                gm.album_action("bay", "keyart", 2, "")
            return {"narration": "Late lighthouse."}

        gm.ctx.llm = SimpleNamespace(chat_json=delayed)
        result = json.loads(gm.gm_act("bay", "look", 1))
        album = gm._album("bay")
        assert "waiting_turn" not in album
        assert "Late lighthouse" not in str(album)
        if intervene == "disable":
            assert album["mode"] == "off" and "due" not in album
            assert "Late lighthouse" in result["narration"]
        else:
            assert result["narration_error"] == "stale"


def test_undo_restores_an_interrupted_scene_without_replaying_its_purchase(tmp_path):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        before = state(gm)
        bought = json.loads(gm.gm_act("bay", "buy", 1))
        assert bought["scene_retry"] and bought["coins"] < before["coins"]
        gm.gm_act("bay", "wait 1", 2)
        gm.gm_act("bay", "look", 3)
        web.game_act({"party": "bay", "action": "turn_undo", "revision": 4, "steps": 2})
        restored = state(gm)
        assert restored["revision"] == 5
        assert restored.get("scene_retry")
        assert restored["history"] == bought["history"]

    with open_party(tmp_path, lambda *a, **kw: {"narration": "A paper parcel arrives."}) as (gm, web):
        for stale in (2, 3, 4):
            assert json.loads(gm.retry_narration("bay", stale))["error"] == "stale"
        result = web.game_act({"party": "bay", "action": "retry_narration", "revision": 5})
        assert result["narration"] == "A paper parcel arrives."
        assert result["history"][-1]["turn"] == 2
        assert result["history"][-1]["text"] == result["narration"]
        assert not result.get("scene_retry")
        for key in ("hour", "minute", "coins", "bag", "needs", "rolls"):
            assert result.get(key) == bought.get(key)
        assert json.loads(gm.retry_narration("bay", 5))["error"] == "stale"
        gm.rewind("bay", 5)
        assert state(gm)["coins"] == before["coins"]


def test_undo_keeps_an_interrupted_frame_waiting_for_the_restored_scene(tmp_path, monkeypatch):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        monkeypatch.setattr(gm, "_wake_album", lambda: None)
        gm._save_album("bay", {"mode": "now"})
        gm.gm_act("bay", "look", 1)
        queued = next(f for f in gm._album("bay")["queue"] if not f["who"])
        gm.gm_note("bay", "This move will be undone")
        gm.rewind("bay", 3)
        pending = gm._album("bay")
        assert pending.get("waiting_turn") == 4
        assert "due" not in pending
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "A blue sail fills the sky."})
        web.game_act({"party": "bay", "action": "retry_narration", "revision": 4})
        ready = gm._album("bay")
        frame = next(f for f in ready["queue"] if not f["who"])
        assert ready["due"] and "waiting_turn" not in ready
        assert frame["id"] == queued["id"] and frame["seed"] == queued["seed"]
        assert "A blue sail fills the sky." in frame["prompt"]
