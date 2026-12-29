"""Character crises stay with the affected hero through changes of control."""

import json

import pytest
from test_campaign_employment import act, opened, view


def party(gm):
    gm.gm_create("bay", "Harbour", "Find the pilot", "Iris")
    gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})


def injury(gm, hero):
    act(gm, "injury arm|2", hero)
    return act(gm, "illness Fever|2", hero)


@pytest.mark.parametrize("who,other", [("Iris", "Kai"), ("Kai", "Iris")])
def test_healthy_player_cannot_end_another_heros_crisis(tmp_path, who, other):
    with opened(tmp_path) as gm:
        party(gm)
        first = injury(gm, who)["simulation"]["crises"]
        assert [row["key"] for row in first] == ["triage"]
        assert not view(gm, other)["simulation"]["crises"]
        act(gm, "look", other)
        assert view(gm, who)["simulation"]["crises"] == first
        assert not view(gm, other).get("crisis_log")
    with opened(tmp_path) as gm:
        assert view(gm, who)["simulation"]["crises"] == first
        assert not view(gm, other)["simulation"]["crises"]
        after = act(gm, "hospital", who)
        assert after["crisis_log"] == [dict(first[0], result="resolved", until=after["simulation"]["minutes"])]
        assert not view(gm, other).get("crisis_log")
        gm.rewind("bay", after["revision"])
        assert view(gm, who)["simulation"]["crises"] == first
        assert not view(gm, other)["simulation"]["crises"]


def test_two_injured_heroes_keep_their_own_times_and_history(tmp_path):
    with opened(tmp_path) as gm:
        party(gm)
        iris = injury(gm, "Iris")["simulation"]["crises"]
        kai = injury(gm, "Kai")["simulation"]["crises"]
        assert iris[0]["since"] < kai[0]["since"]
        act(gm, "hospital", "Kai")
        assert view(gm)["simulation"]["crises"] == iris
        assert not view(gm).get("crisis_log")
        assert not view(gm, "Kai")["simulation"]["crises"]
        assert view(gm, "Kai")["crisis_log"][0]["since"] == kai[0]["since"]
        first = json.loads(gm.gm_state("bay"))
        assert first["simulation"]["crises"] == iris


@pytest.mark.parametrize("locale", ("en", "ru", "ja", "zh"))
def test_crisis_notice_uses_profile_language(tmp_path, locale):
    with opened(tmp_path, locale) as gm:
        party(gm)
        before = injury(gm, "Iris")
        labels = gm.lines["crises"]
        assert labels["triage"] in before["last"] and "⚠ triage" not in before["last"]
        assert labels["triage"] in act(gm, "hospital")["last"]


@pytest.mark.parametrize("locale", ("en", "ru", "ja", "zh"))
def test_overlapping_crises_have_distinct_open_and_resolved_notices(tmp_path, locale):
    from plugins.gm import law, world_events
    from plugins.gm.campaigns import Party

    with opened(tmp_path, locale) as gm:
        party(gm)
        s = gm._read("bay")
        s.update(bleed=1, hunger=4, reputation=-5, home={"weekly": 500}, coins=2, debt=900)
        p = Party(s)
        law.bump(p, "Iris", 65)
        labels = gm.lines["crises"]
        keys = ["insolvency", "wanted", "exposure"]
        assert world_events.crises(p, labels) == ["⚠ " + labels[k] for k in keys]
        assert world_events.crises(p, labels) == []
        s.update(coins=501, bleed=0, reputation=0)
        assert world_events.crises(p, labels) == [
            "✓ " + labels["resolved"].format(event=labels[k]) for k in keys
        ]
        assert [row["key"] for row in s["crisis_log"]] == keys
        assert world_events.crises(p, labels) == []
