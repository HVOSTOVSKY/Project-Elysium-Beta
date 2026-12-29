"""Play a shift through the same public actions as the clients."""

import json

import pytest
from test_campaign_employment import act, contract, opened, restore, view


def offer(gm, s):
    return gm.panel_offers(s).get("choice_card", {})


def pick(gm, s, i):
    c = offer(gm, s)
    assert c["kind"] == "shift"
    return gm.panel_command(
        "bay", "choice_card", {"tag": c["tag"], "index": i, "hero": s["name"]}
    )


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_three_responses_and_one_settlement(tmp_path, lang):
    restore(tmp_path, [contract("Cook", "8-17")], minute=499)
    with opened(tmp_path, lang) as gm:
        s = act(gm, "wait 1m")
        assert pick(gm, s, 0) == "shift 1"
        assert gm.lines["finance"]["play_shift"] == offer(gm, s)["варианты"][1]["label"]
        t = act(gm, pick(gm, s, 1))
        assert t["hour"] == 8 and t["minute"] == 20
        with pytest.raises(ValueError):
            pick(gm, s, 1)
        act(gm, "shift play 1", reject=True)
    with opened(tmp_path, lang) as gm:
        cues = []
        for hour, minute in [(11, 13), (14, 6), (17, 0)]:
            s = view(gm)
            cue = offer(gm, s)["вопрос"]
            assert "Cook" in cue and cue in s["last"]
            cues.append(cue)
            assert s["coins"] == 10
            end = act(gm, pick(gm, s, 0))
            assert (end["hour"], end["minute"]) == (hour, minute)
        assert len(set(cues)) == 3 and not offer(gm, end)
        assert end["coins"] == 110 and end["job"]["experience"] == 1
        act(gm, "shift next", reject=True)
        gm.rewind("bay", end["revision"], steps=1)
        s = view(gm)
        assert offer(gm, s)["вопрос"] == cues[-1] and s["coins"] == 10
        assert act(gm, pick(gm, s, 0))["coins"] == 110


def test_actor_and_revision_bound_even_for_same_job(tmp_path):
    restore(tmp_path, [contract()], other=[contract()])
    with opened(tmp_path) as gm:
        iris = act(gm, "look")
        tag = offer(gm, iris)["tag"]
        for hero, i in [
            ("Kai", 1),
            ("", 0),
            ("Iris", -1),
            ("Iris", True),
            ("Iris", len(offer(gm, iris)["варианты"])),
        ]:
            with pytest.raises(ValueError):
                gm.panel_command(
                    "bay", "choice_card", {"tag": tag, "index": i, "hero": hero}
                )
        s = act(gm, pick(gm, iris, 1))
        act(gm, "shift next", "Kai", reject=True)
        kai = act(gm, "look", "Kai")
        assert offer(gm, view(gm))["вопрос"] == offer(gm, s)["вопрос"]
        act(gm, pick(gm, kai, 0), "Kai")
        assert not offer(gm, view(gm))
        act(gm, "shift next", reject=True)
        assert view(gm)["coins"] == view(gm, "Kai")["coins"] == 110


def test_stop_does_not_repeat_offer_and_board_can_resume(tmp_path):
    restore(tmp_path, [contract()])
    with opened(tmp_path) as gm:
        s = act(gm, "look")
        s = act(gm, pick(gm, s, 1))
        t = act(gm, pick(gm, s, 1))
        assert not offer(gm, t) and t["hour"] == s["hour"]
        assert not offer(gm, act(gm, "look"))
        assert any(x["kind"] == "play_shift" for x in gm.job_board(t)["варианты"])
        act(gm, "shift play 1")
        act(gm, "quit")
        act(gm, "shift next", reject=True)


@pytest.mark.parametrize("place,minute", [("Dock", 479), ("Dock", 960), ("Quay", 600)])
def test_not_at_work(tmp_path, place, minute):
    restore(tmp_path, [contract()], place=place, minute=minute)
    with opened(tmp_path) as gm:
        act(gm, "shift play 1", reject=True)
        assert not offer(gm, act(gm, "wait 1m")) or minute == 479


def test_short_overnight_gig(tmp_path):
    restore(tmp_path, [contract(when="22-1", kind="подработка")], minute=1429)
    with opened(tmp_path) as gm:
        act(gm, "wait 1m")
        act(gm, "shift play 1")
        for h, m in [(24, 13), (24, 36), (25, 0)]:
            s = act(gm, "shift next")
            assert (s["hour"], s["minute"]) == (h, m)
        assert s["coins"] == 110 and not s.get("job") and not offer(gm, s)


def test_resume_imported_scene_without_private_text(tmp_path):
    record = {
        "работа": "Porter",
        "герой": "Kai",
        "осталось": 2,
        "всего": 3,
        "extra": "private note",
    }
    restore(
        tmp_path,
        [contract()],
        other=[contract()],
        minute=935,
        world={"смена_эпизоды": record},
    )
    with opened(tmp_path) as gm:
        assert not offer(gm, view(gm))
        s = view(gm, "Kai")
        assert "private note" not in json.dumps(s)
        assert "2/3" in offer(gm, s)["вопрос"]
        t = act(gm, pick(gm, s, 0), "Kai")
        assert t["minute"] == 35
        assert act(gm, pick(gm, t, 0), "Kai")["coins"] == 110


def test_free_reply_advances_one_episode(tmp_path):
    restore(tmp_path, [contract()])
    with opened(tmp_path) as gm:
        s = act(gm, "shift play 1")
        reply = "I ask my colleague to help."
        t = json.loads(gm.play("bay", reply, s["revision"], hero="Iris"))
        assert t["revision"] == s["revision"] + 1
        assert "2/3" in offer(gm, t)["вопрос"]
        assert t["history"][-1]["action"] == reply


def test_retry_does_not_take_an_extra_step(tmp_path):
    from test_academy_scenes import scene

    restore(tmp_path, [contract("Guide")])
    with opened(tmp_path) as gm:
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = None
        s = act(gm, "shift play 1")
        assert s["scene_retry"] and not offer(gm, s)
        event = json.loads(gm.gm_story("bay"))["work_event"]
        assert "1/3" in event and any(
            text in event for text in gm.lines["finance"]["general_events"]
        )
        act(gm, "shift next", reject=True)
        scene(gm, "A colleague arrives.")
        gm.retry_narration("bay", s["revision"])
        assert json.loads(gm.retry_narration("bay", s["revision"]))["error"] == "stale"
        t = view(gm)
        assert t["hour"] == 12 and offer(gm, t)["вопрос"] == event
        assert "2/3" in offer(gm, act(gm, pick(gm, t, 0)))["вопрос"]
