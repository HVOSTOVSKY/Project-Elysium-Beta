"""Carry personal hobbies through old saves, shared parties and the game master's records."""

import json

import pytest
from test_campaign_employment import opened, restore, view
from test_work_commute import web


def record(gm, line):
    return gm.panel_action("bay", view(gm)["revision"], "records", {"text": line})


def legacy_hobby(xp=30):
    return {"что": "Flute", "опыт": xp, "день": 1, "ещё": ["Clay", "Chess"]}


@pytest.mark.parametrize(
    "lang,word,minute",
    [
        ("en", "hobby", "min"),
        ("ru", "хобби", "мин"),
        ("ja", "趣味", "分"),
        ("zh", "爱好", "分钟"),
    ],
)
def test_hobby_updates_only_its_owner(tmp_path, lang, word, minute):
    restore(tmp_path, [], world={"хобби": {"Kai": legacy_hobby()}})
    with opened(tmp_path, lang) as gm:
        before = view(gm, "Kai")
        assert before["hobby"]["experience"] == 30
        assert "hobby" not in view(gm)
        assert "Flute" in gm.gm_story("bay")
        gm.panel_action(
            "bay",
            before["revision"],
            "edit",
            {"op": "need", "hero": "Kai", "name": "стресс", "value": 75},
        )
        assert view(gm, "Kai")["needs"]["стресс"] == 75
        line = f"{word} Kai: Paint | 60 {minute}"
        reply = record(gm, line)
        with pytest.raises(ValueError):
            gm.panel_action("bay", reply["revision"] - 1, "records", {"text": line})
        s = view(gm, "Kai")
        assert s["hobby"] == {
            "name": "Paint",
            "experience": 32,
            "day": 1,
            "other": ["Flute", "Clay", "Chess"],
        }
        assert s["needs"]["стресс"] == 69 and "hobby" not in view(gm)
        assert (s["hour"], s["minute"]) == (before["hour"], before["minute"])
        rows = web(gm).game_state("bay", "Kai")["hero"]["state"]
        assert any(
            "Paint" in row and "32/100" in row and "Flute" in row for row in rows
        )
        assert "Paint" not in str(web(gm).game_state("bay", "Iris")["hero"]["state"])
    with opened(tmp_path, lang) as gm:
        assert view(gm, "Kai")["hobby"] == s["hobby"]
        reply = record(gm, f"{word} Kai: -")
        assert "hobby" not in view(gm, "Kai")
        gm.rewind("bay", reply["revision"])
        assert view(gm, "Kai")["hobby"] == s["hobby"]


def test_stress_and_mastery(tmp_path):
    restore(tmp_path, [], world={"хобби": {"Iris": legacy_hobby(99)}})
    with opened(tmp_path) as gm:
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {
                "op": "need",
                "name": "стресс",
                "value": 78,
            },
        )
        record(gm, "hobby Iris: Chess | 1 min")
        state = view(gm)
        assert state["needs"]["стресс"] == 70
        assert state["hobby"]["experience"] == 100
        assert state["hobby"]["other"] == ["Flute", "Clay"]
        assert json.loads(gm.gm_story("bay"))["hobby"] == state["hobby"]
        record(gm, "hobby Iris: Chess | 720 min")
        assert view(gm)["hobby"]["experience"] == 100
        record(gm, "хобби Iris: сброс")
        assert "hobby" not in view(gm)
        record(gm, "hobby Iris: Flute")
        assert view(gm)["hobby"]["experience"] == 2


def test_reject_bad_hobby_without_partial_changes(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        before = view(gm)
        for value in [
            "Iris: Flute | 0 min",
            "Kai: Flute | 721 min",
            "Iris: | 60 min",
            "Nobody: Flute",
            "Kai: Flute | 5",
            "Iris: Flute | 12 min | 1 min",
        ]:
            with pytest.raises(ValueError):
                record(gm, "hobby Kai: Flute\nhobby " + value)
            assert view(gm) == before


@pytest.mark.parametrize("xp", [True, -1, 101, 7.5, "bad"])
def test_invalid_hobby_import_does_not_create_a_destination(tmp_path, xp):
    with pytest.raises(ValueError):
        restore(tmp_path, [], world={"хобби": {"Iris": legacy_hobby(xp)}})
    assert not (tmp_path / "game.db").exists()


def test_hobby_leaves_disabled_needs_untouched(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "need", "name": "стресс", "value": 78},
        )
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "needs"})
        assert not view(gm)["hobby_line"]
        record(gm, "hobby Iris: Garden")
        assert view(gm)["needs"]["стресс"] == 78
        assert view(gm)["hobby"]["experience"] == 2


@pytest.mark.parametrize(
    "extra", [{"что": ""}, {"ещё": "bad"}, {"день": -1}, {"ещё": [None]}]
)
def test_malformed_activity_does_not_overwrite_valid_characters(tmp_path, extra):
    rows = {"Iris": legacy_hobby(), "Kai": legacy_hobby() | extra}
    with pytest.raises(ValueError):
        restore(tmp_path, [], world={"хобби": rows})
    assert not (tmp_path / "game.db").exists()
