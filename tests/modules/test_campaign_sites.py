"""Attendance, route lengths and wages must refer to the same building."""

import json

import pytest
from test_campaign_career import records
from test_campaign_employment import act, contract, opened, restore, view

from plugins.gm import employment, roads


@pytest.mark.parametrize(
    "lang,site,room",
    [
        ("ru", "Замок", "Кухня в замке"),
        ("ru", "Таверна «Лебедь»", "Кухня таверны"),
        ("en", "Tavern", "Tavern kitchen"),
        ("ja", "酒場", "酒場の厨房"),
        ("zh", "酒馆", "酒馆厨房"),
        ("en", "Swan Inn", "Swan Inn / Kitchen"),
    ],
)
def test_shift_and_classes_in_an_interior_room(tmp_path, lang, site, room):
    restore(tmp_path, [contract(when="12-14", place=site)], place=room)
    with opened(tmp_path, lang) as gm:
        records(
            gm,
            f"education Iris: college | weekdays 12-15 | {site}",
            "subject Iris: History 20",
        )
        s = view(gm)
        assert roads.duration(s, site, room) == 2
        assert employment.same_site(room, site)
        assert any(
            i["kind"] == "shift_job" and i["available"]
            for i in gm.job_board(s)["варианты"]
        )
        s = act(gm, "wait 1m")
        assert (
            s["education"]["absences"] == 0
            and s["education"]["subjects"]["History"] == 21
        )
        assert json.loads(gm.gm_story("bay"))["work_event"]
        after = act(gm, "shift")
        assert after["coins"] == 110 and after["job"]["missed"] == 0
        gm.rewind("bay", after["revision"], steps=1)
        assert act(gm, "wait 14:00")["coins"] == 110


@pytest.mark.parametrize(
    "lang,site,room",
    [
        ("ru", "Таверна «Лебедь»", "Кухня таверны «Кит»"),
        ("en", 'Tavern "Swan"', "Tavern “Whale” / Kitchen"),
        ("ja", "酒場「白鳥」", "酒場「鯨」の厨房"),
        ("zh", "酒馆“天鹅”", "酒馆“鲸鱼”的厨房"),
        ("ru", "Башня 2", "Башня 20"),
        ("en", "East Tower", "West Tower"),
        ("ru", "Академия", "Академический проспект"),
    ],
)
def test_different_sites_never_pay_for_the_same_shift(tmp_path, lang, site, room):
    restore(tmp_path, [contract(when="12-14", place=site)], place=room)
    with opened(tmp_path, lang) as gm:
        records(gm, f"education Iris: college | weekdays 12-15 | {site}")
        s = view(gm)
        assert roads.duration(s, site, room) > 2
        assert not employment.same_site(room, site)
        act(gm, "shift", reject=True)
        s = act(gm, "wait 14:00")
        assert s["coins"] == 10 and s["job"]["missed"] == 1
        assert s["education"]["absences"] == 1


def test_recorded_edges_override_guesses_and_site_check_is_symmetric():
    a, b = "Замок «Север»", "Кухня замка «Север»"
    assert employment.same_site(a, b) and employment.same_site(b, a)
    s = {"ledger": {roads.KEY: {roads.edge(a, b): 33}}}
    assert roads.duration(s, a, b) == roads.duration(s, b, a) == 33
    for x, y in [
        ("", ""),
        ("Port", "Airport"),
        ("Castle", "Newcastle"),
        ("Ward / Bed 2", "Garden / Bed 2"),
    ]:
        assert not employment.same_site(x, y)


@pytest.mark.parametrize(
    "lang,late", [("en", "late"), ("ru", "опаздыва"), ("ja", "遅刻"), ("zh", "迟到")]
)
def test_shift_reminder_follows_the_selected_hero_and_expires_on_arrival(
    tmp_path, lang, late
):
    from ely.conversation import describe
    from ely.i18n import pack

    site = "Swan Inn"
    room = site + " / Kitchen"
    restore(tmp_path, [contract("Cook", "12-14", place=site)], minute=719)
    with opened(tmp_path, lang) as gm:
        gm.gm_place("bay", "Dock", ways=room + " @ 4m")
        s = view(gm)
        assert site in s["work_alerts"][0]
        s = act(gm, "wait 1m")
        (notice,) = s["work_alerts"]
        assert late in notice.casefold() and site in notice and "Cook" in notice
        assert not view(gm, "Kai").get("work_alerts")
        assert describe(s, "bay", pack(lang)["game"], compact=True).count(notice) == 1
        assert json.loads(gm.gm_story("bay"))["work_alerts"] == [notice]
        assert gm.panel_view(s, s)["hero_details"]["alerts"] == [notice]
        s = act(gm, "travel " + room)
        assert not s["work_alerts"] and not json.loads(gm.gm_story("bay")).get(
            "work_alerts"
        )
        assert act(gm, "shift")["coins"] == 110


@pytest.mark.parametrize("mapped", [False, True])
def test_direct_walk_in_the_same_building_matches_the_quote(tmp_path, mapped):
    site, room = "Swan Inn", "Swan Inn / Kitchen"
    restore(tmp_path, [], place=site)
    with opened(tmp_path) as gm:
        if mapped:
            gm.gm_place("bay", site, ways=room)
            trips = json.loads(gm.gm_places("bay"))["trips"][room]
            assert list(trips) == ["walk"] and trips["walk"]["minutes"] == 2
        else:
            gm.panel_action(
                "bay", view(gm)["revision"], "edit", {"op": "map_free", "value": True}
            )
        assert act(gm, "travel " + room)["history"][-1]["elapsed_minutes"] == 2
