"""Witness memory, journal syntax and propagation through the social graph."""

import json

import pytest
from test_campaign_employment import act, opened, restore, view
from test_campaign_payers import records

EXAMPLES = [
    ("ru", "Знает Jo", "про ключ от маяка", "уверенность", "Jo знает", "ключ от маяка"),
    (
        "en",
        "Knows Jo",
        "about the lighthouse key",
        "confidence",
        "Jo knows",
        "the lighthouse key",
    ),
    ("ja", "知識 Jo", "灯台の鍵", "確度", "Joが知っている", "灯台の鍵"),
    ("zh", "知情 Jo", "灯塔钥匙", "可信度", "Jo知道", "灯塔钥匙"),
]


@pytest.mark.parametrize("lang,head,entry,level,spoken,fact", EXAMPLES)
def test_named_witness_from_journal_and_chat(
    tmp_path, lang, head, entry, level, spoken, fact
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Jo Lake")
        gm.gm_npc("bay", "Bo")
        act(gm, "npc_link Jo|Bo|friend")
        records(gm, f"{head}：{entry} | {level} 2")
        s = view(gm)
        assert s["simulation"]["knowledge"] == {
            "Jo Lake": [
                {
                    "факт": fact,
                    "уверенность": 2,
                    "день": 1,
                    "источник": gm.lines["knowledge"]["record"],
                }
            ]
        }
        assert s["simulation"]["minutes"] == 720
        day = act(gm, "wait 12")
        report = day["simulation"]["knowledge"]["Bo"][0]
        assert report["уверенность"] == 1 and report["источник"] == "слухи от Jo Lake"
        assert report["факт"].endswith(fact) and level not in report["факт"]
        records(gm, f"{head}: Атлас")
        before = view(gm)
        for manage, turn in [
            (False, before["revision"]),
            (True, before["revision"] - 1),
        ]:
            assert json.loads(gm.play("bay", f"{spoken}: -", turn, manage=manage)).get(
                "error"
            )
            assert view(gm) == before
        after = json.loads(gm.play("bay", f"{spoken}: -", before["revision"]))
        assert set(after["simulation"]["knowledge"]) == {"Bo"}
        assert "Bo" in after["simulation"]["ties"]
    with opened(tmp_path, lang) as gm:
        gm.rewind("bay", after["revision"], steps=1)
        assert len(view(gm)["simulation"]["knowledge"]["Jo Lake"]) == 2
        records(gm, f"{head}: —")
        assert set(view(gm)["simulation"]["knowledge"]) == {"Bo"}


def test_forget_cancels_only_pending_reactions_to_the_removed_fact(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Jo")
        gm.gm_npc("bay", "Bo")
        records(gm, "Knows Jo: Lighthouse\nKnows Jo: Island\nKnows Bo: Lighthouse")
        act(gm, "npc_forget Jo|1")
        assert not any(
            r["кто"] == "Jo" and r["факт"] == "Lighthouse"
            for r in gm._read("bay")["ledger"].get("знает_свежее", [])
        )
        records(gm, "Knows Jo: Key\nKnows Bo: Harbor\nKnows Jo: -")
        pending = gm._read("bay")["ledger"]["знает_свежее"]
        assert [r for r in pending if r["кто"] == "Bo" and r["факт"] == "Harbor"]
        assert all(r["кто"] != "Jo" for r in pending)


@pytest.mark.parametrize(
    "bad",
    [
        "Unknown: key",
        "Jo: key",
        "Jo West: —",
        "Jo West: key | confidence 4",
        "Jo West: key | confidence 2 | hidden",
        "Jo West: key | confidence x",
    ],
)
def test_ambiguous_or_invalid_reports_roll_back_the_whole_batch(tmp_path, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        for name in ("Jo West", "Jo Lake", "Bo"):
            gm.gm_npc("bay", name)
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, "Knows Bo: First\nKnows " + bad)
        assert view(gm) == before
        records(gm, "Knows Bo: First")
        gm.panel_action(
            "bay", view(gm)["revision"], "system_toggle", {"name": "reputation"}
        )
        with pytest.raises(ValueError):
            records(gm, "Knows Bo: -")
        assert "знает" not in view(gm)["ledger"]


def test_relative_reactions_follow_current_hero_without_replaying_old_knowledge(
    tmp_path,
):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Jo")
        records(gm, "Family Kai: Jo | sister")
        s = act(gm, "npc_learn Jo|Pier|3|Sunken bell", "Kai")
        expected = gm.lines["knowledge"]["news"].format(who="Jo", fact="Sunken bell")
        assert expected in s["last"]
        assert expected not in act(gm, "wait 1m", "Kai")["last"]
        first = act(gm, "npc_learn Jo|Pier|3|Storm", "Iris")
        assert (
            gm.lines["knowledge"]["news"].format(who="Jo", fact="Storm")
            not in first["last"]
        )
