"""A reminder belongs to the selected hero and expires with the underlying task."""

import pytest
from test_campaign_career import records
from test_campaign_employment import act, opened, restore, view

from ely.conversation import describe
from ely.i18n import pack


@pytest.mark.parametrize(
    "lang,tomorrow,day",
    [
        ("en", "Tomorrow", "Day 3"),
        ("ru", "Завтра", "День 3"),
        ("zh", "明天", "第3天"),
        ("ja", "明日", "3日目"),
    ],
)
def test_actor_bound_study_notices_and_local_calendar(tmp_path, lang, tomorrow, day):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(
            gm,
            "subject Kai: History 42",
            "exam Kai: History | tomorrow | ready 61",
            "homework Kai: Essay | 12:01",
            "homework Kai: Notes | day 3",
        )
        s = view(gm, "Kai")
        assert len(s["education_alerts"]) == 1 and tomorrow in s["education_alerts"][0]
        assert "61%" in s["education_alerts"][0]
        assert not view(gm).get("education_alerts")
        s = act(gm, "wait 1m", "Kai")
        assert len(s["education_alerts"]) == 2 and "Essay" in s["education_alerts"][1]
        assert gm.panel_view(s, s)["hero_details"]["alerts"] == s["education_alerts"]
        message = describe(s, "bay", pack(lang)["game"], compact=True)
        assert (
            tomorrow in message and "History" in message and message.count("Essay") == 1
        )
        s = act(gm, "education", "Kai")
        items = gm.panel_offers(s)["choice_card"]["варианты"]
        assert day in next(r["detail"] for r in items if r["title"] == "Notes")
        assert tomorrow in next(r["detail"] for r in items if r["kind"] == "exam")
        records(gm, "homework Kai: Essay | done")
        assert len(view(gm, "Kai")["education_alerts"]) == 1
        assert not act(gm, "wait 00:00", "Kai")["education_alerts"]
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert len(view(gm, "Kai")["education_alerts"]) == 2


def test_limits_and_paused_study_do_not_erase_assignments(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(gm, *(f"homework Iris: Task{i} | 12:01" for i in range(6)))
        s = act(gm, "wait 1m")
        assert len(s["education_alerts"]) == 3
        before = s["education"]
        gm.panel_action("bay", s["revision"], "system_toggle", {"name": "education"})
        after = view(gm)
        assert not after.get("education_alerts") and after["education"] == before
        assert not gm.panel_view(after, after)["hero_details"]["alerts"]
