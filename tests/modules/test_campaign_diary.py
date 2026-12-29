"""Per-character before/after history in saved campaigns."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture()
def gm(tmp_path):
    game = GameMaster()
    store = Store(tmp_path / "party.db")
    game.setup(SimpleNamespace(store=store))
    game.gm_create("port", "Harbour", "Find the pilot", "Iris")
    try:
        yield game
    finally:
        store.db.close()


def state(gm):
    return json.loads(gm.actor_state("port", ""))


def step(gm, action):
    revision = state(gm)["revision"]
    data = json.loads(gm.gm_act("port", action, revision))
    assert data.get("revision") == revision + 1, (action, data.get("error"))
    return state(gm)


def edit(gm, op, **data):
    gm.panel_action("port", state(gm)["revision"], "edit", {"op": op, **data})


def test_start_diary_and_compare_reversible_changes(gm):
    edit(gm, "scale", name="Focus", value=14)
    assert not state(gm).get("diary", {}).get("enabled")
    edit(gm, "diary_start")
    assert state(gm)["diary"]["enabled"]
    with pytest.raises(ValueError):
        edit(gm, "diary_start")
    edit(gm, "scale", name="Focus", value=47)
    now = state(gm)
    assert now["diary"]["comparison"] == ["Focus: 14 → 47"]
    assert "Focus: 14 → 47" in now["diary"]["entries"][0]
    assert "_diary" not in now
    edit(gm, "scale", name="Focus", value=14)
    assert state(gm)["diary"]["comparison"] == []
    assert "Focus: 47 → 14" in state(gm)["diary"]["entries"][0]
    gm.rewind("port", state(gm)["revision"])
    assert state(gm)["diary"] == now["diary"]


def test_diary_follows_character_and_survives_restart(gm):
    gm.gm_hero("port", "two", "Kit")
    edit(gm, "diary_start", hero="Kit")
    edit(gm, "diary_write", value="A note about the ferry.", hero="Kit")
    edit(gm, "rename", first="Jay", hero="Kit")
    edit(gm, "body", key="Iris", value="blue", hero="Jay")
    assert "A note about the ferry." not in gm.gm_state("port")
    assert "A note about the ferry." not in str(gm._read("port")["history"])
    other = GameMaster()
    other.setup(gm.ctx)
    info = json.loads(other.actor_state("port", "Jay"))["diary"]
    assert info["comparison"] == ["Iris: — → blue"]
    assert info["entries"][1] == "Day 1 · A note about the ferry."
    with pytest.raises(ValueError):
        edit(gm, "diary_clear", hero="Jay")
    edit(gm, "diary_clear", confirm=True, hero="Jay")
    assert not json.loads(gm.actor_state("port", "Jay"))["diary"]["enabled"]
    gm.rewind("port", state(gm)["revision"])
    assert json.loads(gm.actor_state("port", "Jay"))["diary"] == info


def test_diary_tracks_automatic_stages_across_midnight(gm):
    edit(gm, "diary_start")
    edit(gm, "racetf", value="elf", pace="быстро")
    day = step(gm, "wait 24")["diary"]
    assert "Day 2" in day["entries"][0]
    assert "1/3 → 2/3" in day["entries"][0]
    step(gm, "wait 24")
    final = step(gm, "wait 24")["diary"]
    assert any("Human → Elf" in line for line in final["comparison"])
    assert len(final["entries"]) == 5
    for lang in ("ru", "ja", "zh"):
        reader = GameMaster()
        reader.setup(SimpleNamespace(store=gm.ctx.store, cfg=SimpleNamespace(locale=lang)))
        summary = state(reader)["diary"]
        assert summary["comparison"] != final["comparison"]
        assert "Day 2" not in str(summary)


def test_diary_limits_and_rejects_invalid_lines(gm):
    from plugins.gm import hero_diary

    with pytest.raises(ValueError):
        edit(gm, "diary_write", value="Offline")
    edit(gm, "diary_start")
    for value in ("", "  ", "A" * 201, None, "Bad\nentry"):
        with pytest.raises(ValueError):
            edit(gm, "diary_write", value=value)
    actor = gm._read("port")
    for n in range(65):
        actor["scales"] = {"Flight": n}
        hero_diary.track(actor)
    entries = hero_diary.project(actor, gm.lines, selected=True)["diary"]["entries"]
    assert len(entries) == 60
    assert "Flight: 63 → 64" in entries[0]
    assert "Flight: 4 → 5" in entries[-1]


def test_diary_is_not_passed_to_narrator_in_a_second_sheet(gm):
    gm.gm_hero("port", "two", "Kit")
    edit(gm, "diary_start", hero="Kit")
    edit(gm, "diary_write", value="Lost lighthouse", hero="Kit")
    assert "Lost lighthouse" not in gm.gm_story("port")
    assert "_diary" not in gm.gm_story("port")


def test_diary_content_only_on_selected_sheet(gm):
    edit(gm, "diary_start")
    edit(gm, "diary_write", value="Lost lighthouse")
    assert "Lost lighthouse" in gm.actor_state("port", "Iris")
    assert "Lost lighthouse" not in gm.gm_state("port")
    assert "Lost lighthouse" not in gm.gm_act("port", "wait 1", 2)
    assert "Lost lighthouse" not in gm.gm_story("port")


def test_rewritten_turn_records_only_the_replacement_day(gm):
    edit(gm, "diary_start")
    edit(gm, "racetf", value="elf", pace="быстро")
    old = step(gm, "wait 1")
    gm.rewind("port", old["revision"], replacement="wait 24")
    report = state(gm)["diary"]
    assert report["entries"][0] == "Day 2 · Elf: 1/3 → 2/3"
    assert len(report["entries"]) == 3
    assert step(gm, "wait 1")["diary"] == report
