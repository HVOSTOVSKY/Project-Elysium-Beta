"""A plot outcome does not heal injuries or spend a character's money."""

import json

import pytest
from test_campaign_crisis import act, injury, opened, party, view


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_story_can_settle_one_dilemma_without_curing_it(tmp_path, lang):
    with opened(tmp_path, lang) as gm:
        party(gm)
        before = injury(gm, "Kai")
        (row,) = before["dilemmas"]["open"]
        assert row["title"] == gm.lines["crises"]["triage"]
        assert row["prompt"] in json.dumps(
            json.loads(gm.gm_story("bay"))["simulation"]["dilemmas"], ensure_ascii=False
        )
        command = row["command"] + "|Ask the pilot for help"
        act(gm, command, "Iris", reject=True)
        for bad in ["", "  ", "x" * 121, "x\ny"]:
            act(gm, row["command"] + "|" + bad, "Kai", reject=True)
        after = act(gm, command, "Kai")
        assert after["wounds"] == before["wounds"] and after["coins"] == before["coins"]
        assert after["simulation"]["minutes"] == before["simulation"]["minutes"]
        assert not after["simulation"]["crises"]
        assert not view(gm)["dilemmas"]
        assert after["crisis_log"][-1]["outcome"] == "Ask the pilot for help"
        assert "Ask the pilot for help" in after["last"]
        assert (
            json.loads(gm.gm_story("bay"))["simulation"]["decisions"][0]["outcome"]
            == "Ask the pilot for help"
        )
        act(gm, command, "Kai", reject=True)
    with opened(tmp_path, lang) as gm:
        saved = act(gm, "look", "Kai")
        assert not saved["simulation"]["crises"]
        (done,) = saved["dilemmas"]["closed"]
        assert done["outcome"] == "Ask the pilot for help"
        again = act(gm, done["command"], "Kai")
        assert len(again["simulation"]["crises"]) == 1
        act(gm, done["command"], "Kai", reject=True)
        gm.rewind("bay", again["revision"])
        assert not view(gm, "Kai")["simulation"]["crises"]
        treated = act(gm, "hospital", "Kai")
        assert not treated["dilemmas"]["closed"][0].get("command")
        assert len(treated["crisis_log"]) == 1
        act(gm, done["command"], "Kai", reject=True)


def test_repeated_outcomes_in_same_minute_have_separate_history(tmp_path):
    with opened(tmp_path) as gm:
        party(gm)
        first = injury(gm, "Iris")
        command = first["dilemmas"]["open"][0]["command"]
        answer = "|" + "選" * 120
        chosen = act(gm, command + answer)
        second = act(gm, chosen["dilemmas"]["closed"][0]["command"])
        act(gm, command + answer, reject=True)
        last = act(gm, second["dilemmas"]["open"][0]["command"] + answer)
        assert last["dilemmas"]["closed"][0]["outcome"] == answer[1:]
        assert len(last["crisis_log"]) == 2
        assert len(last["dilemmas"]["history"]) == 1
