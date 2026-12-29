"""Exercise career progression through saves, turns, the director and the work board."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, contract, legacy, opened, restore, view

from tools.import_campaign import transfer


def records(gm, *lines):
    return gm.panel_action(
        "bay", view(gm)["revision"], "records", {"text": "\n".join(lines)}
    )


def old(title="Secretary", track="офис", *, step=0, growth=100, risk=20, **extra):
    return {
        "профессия": title,
        "должность": title,
        "род": track,
        "рост": growth,
        "ступень": step,
        "провал": risk,
        "история": ["private notes"],
        **extra,
    }


def test_career_is_bound_to_the_right_contract_on_import_and_undo(tmp_path):
    jobs = [
        contract("Runner", "16-18", 70, "подработка"),
        contract("Secretary", pay=2200),
    ]
    report = restore(tmp_path, jobs, world={"карьера": {"Iris": old()}})
    with opened(tmp_path) as gm:
        s = view(gm)
        assert s.get("career", {}).get("job") == "Secretary"
        assert "private notes" not in json.dumps(s)
        assert report["careers"] == 1
        board = gm.panel_offers(act(gm, "jobhunt"))["choice_card"]
        idx = next(
            i for i, row in enumerate(board["варианты"]) if row["kind"] == "promote"
        )
        req = {"hero": "Iris", "tag": board["tag"], "index": idx}
        cmd = gm.panel_command("bay", "choice_card", req)
        promoted = act(gm, cmd)
        assert promoted["hour"] == 12 and promoted["other_jobs"][0]["pay"] == 2750
        assert (
            promoted["other_jobs"][0]["name"] == "Secretary"
            and promoted["job"]["pay"] == 70
        )
        row = promoted["career"]
        assert (row["step"], row["growth"], row["risk"]) == (1, 0, 10)
        assert "Senior Secretary" in gm.job_board(promoted)["вопрос"]
        with pytest.raises(ValueError):
            gm.panel_command("bay", "choice_card", req)
        act(gm, "promote", reject=True)
    with opened(tmp_path) as gm:
        paid = act(gm, "shift 2")
        assert paid["coins"] == 2760
        assert paid["career"]["growth"] == 8 and paid["career"]["risk"] == 5
        gm.rewind("bay", paid["revision"], steps=2)
        assert view(gm)["other_jobs"][0]["pay"] == 2200
        assert view(gm)["career"]["step"] == 0


@pytest.mark.parametrize(
    "track,title,step,paper",
    [
        ("медицина", "Nurse", 0, "диплом"),
        ("учитель", "Teacher", 0, "диплом"),
        ("офис", "Secretary", 1, "аттестат"),
        ("служба", "Inspector", 1, "диплом"),
    ],
)
def test_proof_of_education_and_turn_replay(tmp_path, track, title, step, paper):
    restore(
        tmp_path,
        [contract(title)],
        world={
            "карьера": {"Iris": old(title, track, step=step)},
            "грамоты": {"Kai": [{"вид": "диплом", "заведение": "private notes"}]},
        },
    )
    with opened(tmp_path, "ru") as gm:
        before = view(gm)
        assert paper in gm.job_board(before)["вопрос"]
        assert "private notes" not in json.dumps(before, ensure_ascii=False)
        act(gm, "promote", reject=True)
        with pytest.raises(ValueError):
            records(gm, "повышение Iris: да")
        assert before == view(gm)
        records(gm, f"грамота Iris: {paper}")
        assert act(gm, "promote")["career"]["step"] == step + 1
        records(gm, "понижение Iris: да")
        assert view(gm)["job"]["pay"] == 100
        assert view(gm)["career"]["step"] == step
        records(gm, "карьера Iris: увольнение")
        assert not view(gm).get("job") and not view(gm).get("career")
        assert view(gm)["career_history"][-1]["action"] == "fire"


def test_hero_changes_and_missed_shift_warning(tmp_path):
    restore(
        tmp_path,
        [contract("Waiter", place="Inn")],
        other=[contract("Cook")],
        world={"карьера": {"Iris": old("Waiter", "сервис", growth=0, risk=70)}},
    )
    with opened(tmp_path) as gm:
        kai = act(gm, "wait 4", "Kai")
        iris = view(gm)
        assert kai["career"]["job"] == "Cook"
        assert iris["career"]["risk"] == 85 and iris["career"]["growth"] == 0
        assert "85/100" in gm.job_board(iris)["вопрос"]
        assert view(gm, "Kai")["career"]["risk"] == 0
        records(
            gm,
            "career Kai: growth",
            "career Kai: growth",
            "career Kai: growth",
            "career Kai: growth",
        )
        assert view(gm, "Kai")["career"]["growth"] == 100
        assert view(gm)["career"]["growth"] == 0
        records(gm, "promotion Kai: yes")
        assert view(gm, "Kai")["job"]["pay"] == 125
        assert view(gm)["job"]["pay"] == 100


@pytest.mark.parametrize(
    "bad", [{"рост": True}, {"провал": 101}, {"ступень": -1}, {"ступень": 500}]
)
def test_bad_progress_fails_before_any_destination_write(tmp_path, bad):
    src = legacy(
        tmp_path, [contract("Secretary")], world={"карьера": {"Iris": old() | bad}}
    )
    path = tmp_path / "output.db"
    with pytest.raises(ValueError):
        transfer(src, path, "p", "bay", apply=True)
    assert not path.exists()


@pytest.mark.parametrize(
    "lang,title,skill",
    [
        ("ru", "врач", "медицина"),
        ("en", "Nurse", "medicine"),
        ("zh", "医生", "医学"),
        ("ja", "看護師", "医療"),
    ],
)
def test_nearby_reminder_work_event_and_one_practice_per_day(
    tmp_path, lang, title, skill
):
    restore(tmp_path, [contract(title, when="14-17")], minute=12 * 60 + 29)
    with opened(tmp_path, lang) as gm:
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "skill", "name": skill, "value": "20", "hero": "Iris"},
        )
        assert not view(gm).get("work_alerts")
        s = act(gm, "wait 12:30")
        assert title in s["work_alerts"][0] and "90" in s["work_alerts"][0]
        s = act(gm, "wait 14:00")
        assert s["levels"][skill] == 21
        cue = json.loads(gm.gm_story("bay"))["work_event"]
        assert title in cue
        act(gm, "look")
        assert not json.loads(gm.gm_story("bay")).get("work_event")
        assert view(gm)["levels"][skill] == 21
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert view(gm)["levels"][skill] == 20
        act(gm, "wait 14:00")
        assert json.loads(gm.gm_story("bay"))["work_event"] == cue
    with opened(tmp_path, lang) as gm:
        assert act(gm, "wait 1")["levels"][skill] == 21
        assert act(gm, "wait 24")["levels"][skill] == 22


def test_feedback_only_for_actor_once_after_successful_retry(tmp_path):
    restore(
        tmp_path,
        [contract("Porter")],
        other=[contract("Nurse")],
        world={
            "карьера": {
                "Iris": old("Porter", "сервис", growth=0),
                "Kai": old("Nurse", "медицина", growth=0),
            }
        },
    )
    with opened(tmp_path) as gm:
        gm.ctx.llm = None
        gm.gm_mode("bay", "narrated")
        pending = act(gm, "look", "Kai")
        assert pending["scene_retry"] and pending["career"]["growth"] == 0
    with opened(tmp_path) as gm:

        def respond(*args, **kwargs):
            return {
                "narration": "The supervisor praised Kai. The supervisor praised Iris. Kai insulted a client."
            }

        gm.ctx.llm = SimpleNamespace(chat_json=respond)
        gm.retry_narration("bay", pending["revision"])
        row = view(gm, "Kai")["career"]
        assert (row["growth"], row["risk"]) == (10, 40)
        assert act(gm, "look", "Kai")["career"] == row
        assert view(gm)["career"]["growth"] == 0


@pytest.mark.parametrize(
    "prose",
    [
        "The supervisor did not praise Iris.",
        "If the manager praised Iris, she would smile.",
        "«Начальник похвалил Iris».",
        "The manager praised Irisa.",
        "Iris remembered how the manager praised Iris.",
        "The manager praised Kai.",
    ],
)
def test_ambiguous_feedback_does_not_change_progress(tmp_path, prose):
    restore(
        tmp_path, [contract("Secretary")], world={"карьера": {"Iris": old(growth=0)}}
    )
    with opened(tmp_path) as gm:
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *_a, **_k: {"narration": prose})
        gm.gm_mode("bay", "narrated")
        after = act(gm, "look")
        assert after["narration"] == prose
        assert after["career"]["growth"] == 0


def test_saved_credentials_and_work_markers_and_top_rank(tmp_path):
    restore(
        tmp_path,
        [contract("Nurse")],
        progress={"события": {"смена": 480, "список": ["private"]}},
        world={
            "грамоты": {"Iris": [{"вид": "диплом", "заведение": "private"}]},
            "карьера": {"Iris": old("Nurse", "медицина", step=2)},
        },
    )
    with opened(tmp_path) as gm:
        act(gm, "look")
        assert not json.loads(gm.gm_story("bay")).get("work_event")
        assert "private" not in json.dumps(view(gm))
        assert act(gm, "promote")["career"]["step"] == 3
        records(gm, *(["career Iris: growth"] * 4))
        act(gm, "promote", reject=True)
        records(gm, "career Iris: reset")
        assert not view(gm).get("career") and view(gm)["job"]["pay"] == 125


def test_unmatched_contract_reported_without_redirecting_to_another_job(tmp_path):
    result = restore(
        tmp_path, [contract("Courier")], world={"карьера": {"Iris": old()}}
    )
    assert result["skipped_careers"] == 1 and result["careers"] == 0
    with opened(tmp_path) as gm:
        act(gm, "promote", reject=True)
        assert view(gm)["job"]["pay"] == 100
