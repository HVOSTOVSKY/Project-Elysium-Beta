"""Compare journal changes, exact corrections and automatic reactions across saves."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_campaign_employment import opened, restore, view
from test_campaign_payers import records

CASES = [
    ("ru", "НПС", "Знакомец", "отношение"),
    ("en", "NPC", "Contact", "attitude"),
    ("ja", "人物", "知人", "好感度"),
    ("zh", "角色", "熟人", "好感度"),
]


def check(gm, points, who="Lea"):
    state = view(gm)
    assert state["npcs"][who]["trust"] == points / 10
    item = next(
        n for n in gm.panel_view(state, state)["people"]["npcs"] if n["name"] == who
    )
    assert item["attitude_points"] == points and item["attitude"] == points / 10
    assert f"❤ {points:+d}" in item["card"]


def edit(gm, **kw):
    gm.panel_action(
        "bay", view(gm)["revision"], "edit", {"op": "npc", "name": "Lea", **kw}
    )


@pytest.mark.parametrize("lang,npc,alias,label", CASES)
def test_progress_and_absolute(tmp_path, lang, npc, alias, label):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Lea")
        for i, points in enumerate([15, 30, 35, 40]):
            records(gm, f"{npc} Lea: +45 (help {i})")
            check(gm, points)
        records(gm, f"{alias} Lea：+20 ({label} 80)")
        check(gm, 80)
        records(gm, f"{alias} Lea: +30 (map)")
        check(gm, 82)
        records(gm, f"{alias} Lea: −45 (lie)")
        check(gm, 37)
        records(gm, f"{alias} Lea: {label} 95")
        check(gm, 95)
        records(gm, f"{npc} Lea: +40")
        check(gm, 96)
    with opened(tmp_path, lang) as gm:
        check(gm, 96)
        gm.rewind("bay", view(gm)["revision"], steps=1)
        check(gm, 95)
        edit(gm, points="-98")
        check(gm, -98)
        records(gm, f"{npc} Lea: -20")
        check(gm, -100)
        edit(gm, value=7)
        check(gm, 70)
        records(gm, f"{npc} Lea: +25")
        check(gm, 73)


@pytest.mark.parametrize(
    "bad",
    ["+13.5", "+-10", "12:30", "+1; +20", "+50 (attitude 80) (attitude 60)", "−2.0"],
)
def test_invalid_record_rolls_back(tmp_path, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Lea")
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, "NPC Lea: +5 (boat)\nNPC Lea: " + bad)
        assert before == view(gm)


def play(gm, updates, prose="Lea returns the map."):
    gm.ctx.llm = SimpleNamespace(
        chat_json=Mock(return_value={"narration": prose, "attitudes": updates})
    )
    before = view(gm)
    result = json.loads(
        gm._resolve_turn("bay", "look", before["revision"], hero="Iris")
    )
    assert "narration_error" not in result and prose in view(gm)["narration"]
    return view(gm)


def change(delta=45, reason="lent the boat", who="Lea"):
    return {"name": who, "delta": delta, "reason": reason}


def test_repeat_does_not_farm_points(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Lea")
        gm.gm_mode("bay", "narrated")
        play(gm, [change(), change(45, "another reason")])
        check(gm, 15)
        assert "attitudes" in gm.ctx.llm.chat_json.call_args.args[1]["properties"]
    with opened(tmp_path) as gm:
        for _ in range(3):
            play(gm, [change(45, "LENT the BOAT")])
            check(gm, 15)
        play(gm, [])
        play(gm, [change()])
        check(gm, 30)
        play(gm, [change(45, "saved the crew")])
        check(gm, 35)
        play(gm, [change(-45, "stole the boat")])
        check(gm, -10)
        gm.rewind("bay", view(gm)["revision"], steps=1)
        check(gm, 35)


@pytest.mark.parametrize(
    "bad",
    [
        [change(who="Ren"), change(who="Iris"), change(who="Sam")],
        [change(True)],
        [change(1.5)],
        [change(reason="")],
        [change() | {"absolute": 100}],
        "NPC Lea: +99",
        [None],
        [{"name": "Lea", "points": 100}],
    ],
)
def test_reject_untrusted_change_without_losing_scene(tmp_path, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Lea")
        gm.gm_npc("bay", "Ren", place="Hill")
        gm.gm_mode("bay", "narrated")
        current = play(gm, bad)
        assert set(current["npcs"]) == {"Lea", "Ren"}
        check(gm, 0)
        check(gm, 0, "Ren")


def test_tool_and_manual_editor_use_original_units(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Lea", attitude=85)
        check(gm, 85)
        gm.gm_npc("bay", "Lea", attitude=24)
        check(gm, 100)
        gm.gm_npc("bay", "Lea", attitude=-8)
        check(gm, 92)
        for bad in [-101, 101, True, "1.5"]:
            with pytest.raises(ValueError):
                edit(gm, points=bad)
            check(gm, 92)


@pytest.mark.parametrize(
    "lang,word,goal,appearance,kin",
    [
        ("ru", "Знакомец", "хочет", "облик", "сестра"),
        ("en", "Contact", "wants", "appearance", "sister"),
        ("ja", "知人", "目的", "外見", "姉妹"),
        ("zh", "熟人", "目标", "外貌", "姐妹"),
    ],
)
def test_contact_introduces_role_goal_and_comment(
    tmp_path, lang, word, goal, appearance, kin
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(
            gm, f"{word} Lea: +10, pilot; {goal}: reach port; {appearance}: blue scarf"
        )
        check(gm, 10)
        person = view(gm)["npcs"]["Lea"]
        assert person["role"] == "pilot" and not person.get("notes")
        assert (
            person["wants"] == "reach port"
            and person["details"]["облик"] == "blue scarf"
        )
        assert not person["meeting"]["hero_knows"]
        records(gm, f"{word} Lea: +5, found the route")
        check(gm, 15)
        person = view(gm)["npcs"]["Lea"]
        assert person["role"] == "pilot" and person["notes"] == "found the route"
        assert person["wants"] == "reach port"
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "records",
            {"text": f"{word} Mira: +35, {kin}", "hero": "Kai"},
        )
        assert view(gm, "Kai")["kinship"]["Mira"]["role"] == "sister"
        assert "Mira" not in view(gm, "Iris").get("kinship", {})
        assert not view(gm)["npcs"]["Mira"].get("meeting")


def test_public_card_import_keeps_exact_score_and_opt_in_note(tmp_path):
    import sqlite3
    from contextlib import closing

    from test_campaign_activity import source

    from tools.import_campaign import transfer

    src = source(
        tmp_path,
        {},
        {
            "ходов": 50,
            "знакомец_эхо": {"Мира": {"строка": "45|lent the boat", "ход": 50}},
        },
    )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE gm_npcs ADD COLUMN attitude INTEGER")
        db.execute("ALTER TABLE gm_npcs ADD COLUMN notes TEXT")
        db.execute("UPDATE gm_npcs SET attitude=67, notes='Last voyage'")
    raw = src.read_bytes()
    for cards, facts in [(True, True), (True, False), (False, True), (False, False)]:
        root = tmp_path / f"{cards}{facts}"
        root.mkdir()
        transfer(
            src,
            root / "game.db",
            "p",
            "bay",
            with_characters=cards,
            with_facts=facts,
            apply=True,
        )
        with opened(root) as gm:
            check(gm, 67, "Мира")
            assert ("Last voyage" in str(view(gm))) == (cards and facts)
            gm.gm_mode("bay", "narrated")
            play(gm, [change(who="Мира")], "Мира вернулась.")
            check(gm, 67 if cards and facts else 70, "Мира")
    assert raw == src.read_bytes()


def test_no_reaction_for_absent_or_removed_contact(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        party = gm.for_campaign("bay")
        party.gm_npc("Lea", attitude=4)
        assert json.loads(party.gm_npcs())["Lea"]["attitude_points"] == 4
        gm.gm_mode("bay", "narrated")
        play(gm, [change()])
        check(gm, 19)
        edit(gm, delete=1)
        party.gm_npc("Lea")
        play(gm, [change()])
        check(gm, 15)


def test_scene_retry_does_not_double_score(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Lea")
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = SimpleNamespace(chat_json=Mock(return_value=None))
        gm._resolve_turn("bay", "look", view(gm)["revision"], hero="Iris")
        check(gm, 0)
        revision = view(gm)["revision"]
        gm.ctx.llm.chat_json.return_value = {
            "narration": "The boat arrives.",
            "attitudes": [change()],
        }
        gm.retry_narration("bay", revision)
        check(gm, 15)
        assert "error" in json.loads(gm.retry_narration("bay", revision))
        check(gm, 15)


@pytest.mark.parametrize(
    "lang,axes,memory,trust,fear,power,affection",
    [
        ("ru", "Отношение", "Память", "доверие", "страх", "власть", "любовь"),
        ("en", "Axes", "Memory", "trust", "fear", "power", "affection"),
        ("ja", "関係値", "記憶", "信頼", "恐怖", "権力", "好意"),
        ("zh", "关系值", "记忆", "信任", "恐惧", "权力", "好感"),
    ],
)
def test_independent_axes_and_bounded_events(
    tmp_path, lang, axes, memory, trust, fear, power, affection
):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Lea", attitude=47)
        records(gm, f"{axes} Lea: {trust} 42; {fear} 61; {power} 30; {affection} 2")
        records(gm, f"{axes} Lea: {trust} +90; {fear} −9; {power} -10")
        check(gm, 47)
        assert view(gm)["npcs"]["Lea"]["axes"] == {
            "доверие": 100,
            "страх": 52,
            "власть": 20,
            "любовь": 2,
        }
        records(gm, "\n".join(f"{memory} Lea：Encounter {i:02d}." for i in range(14)))
        old = view(gm)
        events = old["npcs"]["Lea"]["memories"]
        assert len(events) == 12 and events[0]["text"] == "Encounter 02"
        assert "Encounter 13" in str(
            gm.panel_view(old, old)["people"]["npcs"][0]["card"]
        )
        for bad in [
            f"{memory} Lea: encounter 13",
            f"{axes} Lea: {trust} -5; wrong +40",
            f"{memory} Ren: map",
        ]:
            with pytest.raises(ValueError):
                records(gm, bad)
            assert view(gm) == old
        records(gm, "Introduction Lea: -")
        assert "memories" not in json.loads(gm.gm_story("bay"))["npcs"]["Lea"]
    with opened(tmp_path, lang) as gm:
        assert view(gm)["npcs"]["Lea"]["memories"] == events
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert "memories" not in view(gm)["npcs"]["Lea"]


def test_event_import_has_two_switches(tmp_path):
    from test_campaign_activity import source

    from tools.import_campaign import transfer

    src = source(tmp_path, {"было": ["день 7: At the port", "Crossed the bridge"]})
    for cards, facts in [(True, True), (True, False), (False, True), (False, False)]:
        root = tmp_path / f"{cards}{facts}"
        root.mkdir()
        transfer(
            src,
            root / "game.db",
            "p",
            "bay",
            with_characters=cards,
            with_facts=facts,
            apply=True,
        )
        with opened(root) as gm:
            assert view(gm)["npcs"]["Мира"].get("memories", []) == (
                [
                    {"day": 7, "text": "At the port"},
                    {"day": 0, "text": "Crossed the bridge"},
                ]
                if cards and facts
                else []
            )
