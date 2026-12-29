"""Specialist studies should be playable from the same board on all clients."""

import json

import pytest
from test_campaign_career import records
from test_campaign_education import board, pick
from test_campaign_employment import act, contract, opened, restore, view


def select(gm, kind, who="Iris"):
    card = board(gm, who)
    command = pick(gm, card, kind)
    return act(gm, command, who)


@pytest.mark.parametrize(
    "lang,title",
    [
        ("ru", "Полевая медицина"),
        ("en", "Field medicine"),
        ("ja", "野外医療"),
        ("zh", "野外医疗"),
    ],
)
def test_practical_course_is_personal_and_distinct_from_school(tmp_path, lang, title):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(gm, "education Kai: university")
        options = board(gm, "Kai")
        assert title in str(options)
        s = act(gm, pick(gm, options, "medicine"), "Kai")
        assert s["academy"] == {
            "course": "medicine",
            "year": 1,
            "progress": 0,
            "passed": [],
        }
        assert s["education"]["kind"] == "university"
        assert not view(gm).get("academy")
        act(gm, "education academy teaching", "Kai", reject=True)
        failed = select(gm, "assessment", "Kai")
        assert "0/20" in failed["last"] and not failed["academy"]["passed"]
        assert failed["minute"] == 30
        s = select(gm, "practicum", "Kai")
        assert s["hour"] == 13 and s["minute"] == 30
        assert s["academy"]["progress"] == 10
        assert s["levels"]["медицина"] == 2
        assert s["needs"]["усталость"] >= 10
        assert not view(gm).get("levels", {}).get("медицина")
        assert not any(r["kind"] == "advance" for r in board(gm, "Kai")["варианты"])
        act(gm, "education advance medicine", "Kai", reject=True)
        act(gm, "education confirm_exit medicine", "Kai", reject=True)
        confirm = select(gm, "withdraw", "Kai")
        assert confirm["academy"] == s["academy"]
        card = gm.panel_offers(confirm)["choice_card"]
        assert [r["kind"] for r in card["варианты"]] == ["stay", "confirm_exit"]
        back = act(gm, pick(gm, card, "stay"), "Kai")
        assert back["academy"] == s["academy"]
        with pytest.raises(ValueError):
            pick(gm, card, "confirm_exit")
        confirm = select(gm, "withdraw", "Kai")
        card = gm.panel_offers(confirm)["choice_card"]
        exited = act(gm, pick(gm, card, "confirm_exit"), "Kai")
        assert exited["education"]["kind"] == "university"
        assert not view(gm, "Kai").get("academy")


def set_skill(gm, skill, value):
    gm.panel_action(
        "bay",
        view(gm)["revision"],
        "edit",
        {"op": "skill", "name": skill, "value": str(value), "hero": "Iris"},
    )


@pytest.mark.parametrize(
    "course,eligible",
    [("medicine", True), ("teaching", False), ("investigation", False)],
)
def test_only_matching_diploma_unlocks_a_career_and_undo_revokes_it(
    tmp_path, course, eligible
):
    from test_campaign_career import old

    restore(
        tmp_path,
        [contract("Nurse")],
        world={"карьера": {"Iris": old("Nurse", "медицина")}},
    )
    with opened(tmp_path) as gm:
        for skill in ("medicine", "perception", "persuasion", "stealth"):
            set_skill(gm, skill, 60)
        assert "promote" not in view(gm)["actions"]
        assert select(gm, course)["academy"]["progress"] == 100
        act(gm, f"education advance {course}", reject=True)
        years = 3 if course == "medicine" else 2
        for year in range(1, years + 1):
            assert select(gm, "assessment")["academy"]["passed"] == list(
                range(1, year + 1)
            )
            act(gm, f"education assessment {course}", reject=True)
            if year < years:
                act(gm, f"education graduate {course}", reject=True)
                row = select(gm, "advance")["academy"]
                assert row["year"] == year + 1 and row["progress"] == 0
        s = select(gm, "graduate")
        assert s["diplomas"] == [course] and "academy" not in s
        assert not s.get("qualifications") and not view(gm, "Kai").get("diplomas")
        assert json.loads(gm.gm_story("bay"))["diplomas"] == [course]
        act(gm, f"education academy {course}", reject=True)
    with opened(tmp_path, "zh") as gm:
        assert ("promote" in view(gm)["actions"]) is eligible
        if eligible:
            assert act(gm, "promote")["job"]["pay"] == 125
        else:
            act(gm, "promote", reject=True)
        gm.rewind("bay", view(gm)["revision"], steps=1 + int(eligible))
        s = view(gm)
        assert not s.get("diplomas") and "promote" not in s["actions"]
        assert s["academy"]["year"] == years and s["job"]["pay"] == 100


@pytest.mark.parametrize(
    "record,title",
    [
        ("academy", "teaching"),
        ("академия", "педагогика"),
        ("専門課程", "教育学"),
        ("专业", "教育学"),
    ],
)
def test_director_records_and_skill_aliases(tmp_path, record, title):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        set_skill(gm, "persuasion", 19)
        records(gm, f"{record} Iris: {title}")
        assert view(gm)["academy"]["progress"] == 10
        s = select(gm, "practicum")
        assert s["levels"]["persuasion"] == 20 and "убеждение" not in s["levels"]
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, "academy Iris: exam", "academy Iris: graduate")
        assert view(gm) == before
        records(gm, "academy Iris: exam")
        assert view(gm)["academy"]["passed"] == [1]
        act(gm, "education advance teaching", reject=True)
        gm.panel_action(
            "bay", view(gm)["revision"], "system_toggle", {"name": "education"}
        )
        assert "academy" not in json.loads(gm.gm_story("bay"))
        with pytest.raises(ValueError):
            records(gm, "academy Iris: withdraw")
        act(gm, "education practicum teaching", reject=True)
        gm.panel_action(
            "bay", view(gm)["revision"], "system_toggle", {"name": "education"}
        )
        assert view(gm)["academy"]["passed"] == [1]
        records(gm, "academy Iris: withdraw")
        assert not view(gm).get("academy")


def test_continuous_practice_rebinds_the_board_and_checks_the_actual_year(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        s = select(gm, "teaching")
        for year, subject in [(1, "убеждение"), (2, "внимательность")]:
            for i in range(10):
                old = gm.panel_offers(s)["choice_card"]
                cmd = pick(gm, old, "practicum")
                s = act(gm, cmd)
                assert s["levels"][subject] == 2 * (i + 1)
                expected = (
                    [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
                    if year == 1
                    else [20, 30, 40, 50, 60, 70, 80, 90, 100, 100]
                )
                assert s["academy"]["progress"] == expected[i]
                if year == 2 and i == 8:
                    assert "18/20" in str(gm.panel_offers(s)["choice_card"])
                    act(gm, "education graduate teaching", reject=True)
                with pytest.raises(ValueError):
                    pick(gm, old, "practicum")
            act(gm, "education practicum teaching", reject=True)
            s = act(gm, pick(gm, gm.panel_offers(s)["choice_card"], "assessment"))
            assert s["academy"]["passed"] == list(range(1, year + 1))
            choice = "advance" if year == 1 else "graduate"
            card = gm.panel_offers(s)["choice_card"]
            row = next(r for r in card["варианты"] if r["kind"] == choice)
            assert row["detail"] != row["button"]
            if year == 1:
                assert "Perception 20" in row["detail"]
            s = act(gm, pick(gm, card, choice))
        assert s["diplomas"] == ["teaching"]
        assert "academy" not in s
