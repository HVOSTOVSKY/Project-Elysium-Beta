"""A player can defer a shift and reopen it for the same contract."""

import pytest
from test_campaign_employment import act, contract, opened, restore, view
from test_shift_episodes import offer, pick
from test_work_commute import web


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_close_and_reopen_at_work(tmp_path, lang):
    restore(tmp_path, [contract()], other=[contract()])
    with opened(tmp_path, lang) as gm:
        s = act(gm, "look")
        card = offer(gm, s)
        assert len(card["варианты"]) == 3
        assert card["варианты"][2]["label"] == gm.lines["finance"]["dismiss_shift"]
        packet = {
            "party": "bay",
            "revision": s["revision"],
            "action": "choice_card",
            "hero": "Iris",
            "tag": card["tag"],
            "index": 2,
        }
        api = web(gm)
        with pytest.raises(ValueError):
            api.game_act(packet | {"hero": "Kai"})
        t = api.game_act(packet)
        assert not offer(gm, t)
        assert (s["hour"], s["minute"], s["coins"], s["location"]) == (
            t["hour"],
            t["minute"],
            t["coins"],
            t["location"],
        )
        with pytest.raises(ValueError):
            api.game_act(packet)
        assert not offer(gm, act(gm, "wait 1m"))
        kai = act(gm, "look", "Kai")
        assert offer(gm, kai)["герой"] == "Kai"
        assert not offer(gm, view(gm))
    with opened(tmp_path, lang) as gm:
        assert not offer(gm, view(gm))
        board = act(gm, "jobhunt")
        choices = offer(gm, board)
        index = next(
            i
            for i, item in enumerate(choices["варианты"])
            if item["kind"] == "ask_shift"
        )
        again = web(gm).game_act(
            packet
            | {"revision": board["revision"], "index": index, "tag": choices["tag"]}
        )
        assert (
            offer(gm, again)["герой"] == "Iris"
            and "Porter" in offer(gm, again)["вопрос"]
        )
        assert offer(gm, again)["tag"] != card["tag"] and again["coins"] == s["coins"]
        assert (
            again["minute"] == board["minute"] == kai["minute"]
            and again["hour"] == kai["hour"] == 12
        )
        paid = act(gm, pick(gm, again, 0))
        assert paid["hour"] == 16 and paid["coins"] == 110
        assert not any(
            row["kind"] == "ask_shift" for row in gm.job_board(paid)["варианты"]
        )
        gm.rewind("bay", paid["revision"])
        assert offer(gm, view(gm))["вопрос"] == offer(gm, again)["вопрос"]


def test_local_controls_do_not_create_pending_narration(tmp_path):
    from test_academy_scenes import scene

    restore(tmp_path, [contract()], minute=449)
    with opened(tmp_path) as gm:
        gm.gm_mode("bay", "narrated")
        scene(gm, "The lights are already on.")
        s = act(gm, "shift commute 1")
        assert len(offer(gm, s)["варианты"]) == 3
        gm.ctx.llm = None
        t = act(gm, pick(gm, s, 2))
        assert not t.get("scene_retry") and not offer(gm, t)
        assert t["coins"] == s["coins"] and t["minute"] == s["minute"]
        items = gm.job_board(t)["варианты"]
        i = next(i for i, item in enumerate(items) if item["kind"] == "ask_shift")
        action = gm.panel_command(
            "bay",
            "job_select",
            {
                "hero": "Iris",
                "index": i,
                "revision": t["revision"],
                "created": t["created_at"],
                "tag": gm.job_board(t)["tag"],
            },
        )
        again = act(gm, action)
        assert offer(gm, again)["kind"] == "shift" and not again.get("scene_retry")
        assert again["minute"] == 29 and again["hour"] == 7
        scene(gm, "A ship arrives.")
        start = act(gm, pick(gm, again, 1))
        gm.ctx.llm = None
        done = act(gm, pick(gm, start, 1))
        assert not done.get("scene_retry") and not offer(gm, done)
        assert done["coins"] == s["coins"] and (done["hour"], done["minute"]) == (8, 0)
        act(gm, "shift next", reject=True)


def test_prompt_keeps_the_actual_hero_and_episode_after_resume(tmp_path):
    import json
    from types import SimpleNamespace

    restore(tmp_path, [contract()], other=[contract("Guide")])
    with opened(tmp_path) as gm:
        act(gm, "shift play 1")
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = None
        s = act(gm, "shift play 1", "Kai")
        assert s.get("scene_retry") and not offer(gm, s)
    with opened(tmp_path) as gm:
        frames = []

        def chat(messages, schema, **kw):
            frames.append((messages[0]["content"], json.loads(messages[-1]["content"])))
            return {
                "narration": "A colleague stops beside the door.",
                "choices": ["Next scene", "I check the ledger."],
            }

        gm.ctx.llm = SimpleNamespace(chat_json=chat)
        gm.retry_narration("bay", s["revision"])
        first = view(gm, "Kai")
        assert first["revision"] == s["revision"] and first["hour"] == 12
        prompt, story = frames[-1]
        shift = story["work_scene"]
        assert shift["hero"] == "Kai" and shift["job"] == "Guide"
        assert (shift["episode"], shift["total"], shift["phase"]) == (1, 3, "episode")
        assert shift["question"] == offer(gm, first)["вопрос"]
        assert "work_scene" in prompt and "shift_play" not in story["heroes"]["Iris"]
        assert "shift_asked" not in story["heroes"]["Iris"]
        other = act(gm, "look", "Kai")
        assert frames[-1][1]["work_scene"] == shift
        assert offer(gm, other)["вопрос"] == shift["question"]
        for episode in (2, 3):
            t = act(gm, "shift next", "Kai")
            assert frames[-1][1]["work_scene"]["episode"] == episode
            assert offer(gm, t)["вопрос"] == frames[-1][1]["work_scene"]["question"]
        end = act(gm, "shift next", "Kai")
        assert end["coins"] == 110 and not frames[-1][1].get("work_scene")


def test_route_menu_and_long_scene_keep_the_player_decision(tmp_path):
    import json
    from types import SimpleNamespace

    restore(tmp_path, [contract("Guide", "8-16", place="Tower")], place="Dock")
    with opened(tmp_path) as gm:
        gm.gm_place("bay", "Dock", ways="Tower @ 10m")
        recorded = []

        def chat(messages, schema, **kw):
            recorded.append(json.loads(messages[-1]["content"]))
            return {"narration": "A boat docks."}

        gm.ctx.llm = SimpleNamespace(chat_json=chat)
        gm.gm_mode("bay", "narrated")
        s = act(gm, "shift commute 1")
        assert recorded[-1]["work_scene"]["phase"] == "route"
        assert recorded[-1]["work_scene"]["buttons"] == [
            b["label"] for b in offer(gm, s)["варианты"]
        ]
        t = act(gm, pick(gm, s, 0))
        assert (
            recorded[-1]["work_scene"]["phase"] == "choice" and t["location"] == "Tower"
        )
        current = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(current(key)) | {"notes": ["A" * 2000] * 8}
        )
        gm.gm_narrate("bay")
        assert "notes" not in recorded[-1]
        assert recorded[-1]["work_scene"]["question"] == offer(gm, t)["вопрос"]
        assert "calendar_actions" not in recorded[-1]


def test_narrator_buttons_never_advance_another_players_shift(tmp_path):
    import json
    from types import SimpleNamespace

    restore(tmp_path, [contract()], other=[contract("Guide")])
    with opened(tmp_path) as gm:
        act(gm, "shift play 1")
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = SimpleNamespace(
            chat_json=lambda *a, **kw: {
                "narration": "A colleague waves.",
                "choices": [
                    "Next scene",
                    "I ask about the schedule.",
                    "Leave scene mode.",
                ],
            }
        )
        t = act(gm, "shift play 1", "Kai")
        assert t["choices"] == ["I ask about the schedule."]
        revision = t["revision"]
        assert json.loads(gm.choose("bay", t["choices"][0], revision, hero="Iris")).get(
            "error"
        )
        assert view(gm, "Kai") == t
        assert not view(gm, "Iris").get("choices")
        assert (
            json.loads(gm.choose("bay", t["choices"][0], revision, hero="Kai"))[
                "revision"
            ]
            == revision + 1
        )
        assert "2/3" in view(gm, "Kai")["shift_card"]["вопрос"]
        assert "1/3" in view(gm, "Iris")["shift_card"]["вопрос"]


def test_work_menu_from_a_previous_layout_is_stale(tmp_path):
    restore(tmp_path, [contract()], other=[contract("Guide")])
    with opened(tmp_path) as gm:
        state = act(gm, "jobhunt")
        menu = offer(gm, state)
        old = {"index": 3, "tag": "job-" + str(state["revision"]), "hero": "Iris"}
        with pytest.raises(ValueError):
            gm.panel_command("bay", "choice_card", old)
        callback = {
            "hero": "Iris",
            "index": 3,
            "revision": state["revision"],
            "created": state["created_at"],
        }
        with pytest.raises(ValueError):
            gm.panel_command("bay", "job_select", callback)
        packet = callback | {"tag": menu["tag"]}
        assert gm.panel_command("bay", "job_select", packet) == "shift ask 1"
        with pytest.raises(ValueError):
            gm.panel_command("bay", "job_select", packet | {"hero": "Kai"})
        assert view(gm) == state


def test_job_board_does_not_strand_an_early_arrival(tmp_path):
    restore(tmp_path, [contract()], minute=450)
    with opened(tmp_path) as gm:
        early = act(gm, "shift commute 1")
        s = act(gm, "jobhunt")
        assert offer(gm, s)["kind"] == "jobs"
        board = offer(gm, s)
        rows = board["варианты"]
        assert "ask_shift" in [x["kind"] for x in rows]
        index = next(i for i, item in enumerate(rows) if item["kind"] == "ask_shift")
        action = gm.panel_command(
            "bay", "choice_card", {"hero": "Iris", "index": index, "tag": board["tag"]}
        )
        t = act(gm, action)
        assert (
            offer(gm, t)["вопрос"] == offer(gm, early)["вопрос"] and t["minute"] == 30
        )
        play = act(gm, pick(gm, t, 1))
        assert not any(o["kind"] == "ask_shift" for o in gm.job_board(play)["варианты"])
        act(gm, "shift ask 1", reject=True)
