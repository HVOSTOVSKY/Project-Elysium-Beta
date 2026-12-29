"""Check both directions of a familiar form of address independently of legal names."""

import json

import pytest
from test_campaign_activity import source
from test_campaign_employment import opened, restore, view
from test_campaign_payers import records

from ely.world_chat import describe_person
from tools.import_campaign import transfer


@pytest.mark.parametrize(
    "lang,head,given,received",
    [
        ("ru", "Обращение", "Солнышко", "Капитан"),
        ("en", "Address", "Sunshine", "Captain"),
        ("ja", "呼び方", "お日さま", "船長"),
        ("zh", "称呼", "小太阳", "船长"),
    ],
)
def test_pair_update_and_undo(tmp_path, lang, head, given, received):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Mira", attitude=-7)
        before = view(gm)["simulation"]["minutes"]
        records(gm, f"{head} Mira：{given} | {received}")
        pair = {"to_contact": given, "to_hero": received}
        npc = json.loads(gm.gm_npcs("bay"))["Mira"]
        assert npc["address"] == pair
        assert npc["attitude_points"] == -7 and npc.get("meeting") is None
        state = view(gm)
        assert state["simulation"]["minutes"] == before
        line = describe_person(gm.panel_view(state, state), {}, "Mira")
        assert given in line and received in line
        assert json.loads(gm.gm_story("bay"))["npcs"]["Mira"]["address"] == pair
        records(gm, f"{head} Mira: Beacon")
        records(gm, f"{head} Mira: - | Pilot")
        assert view(gm)["npcs"]["Mira"]["address"] == {
            "to_contact": "Beacon",
            "to_hero": "Pilot",
        }
    with opened(tmp_path, lang) as gm:
        gm.rewind("bay", view(gm)["revision"], steps=1)
        assert view(gm)["npcs"]["Mira"]["address"] == {
            "to_contact": "Beacon",
            "to_hero": received,
        }
        records(gm, "Introduction Mira: reset")
        assert given not in str(json.loads(gm.gm_story("bay"))["npcs"]["Mira"])
        assert received not in str(json.loads(gm.gm_story("bay"))["npcs"]["Mira"])


@pytest.mark.parametrize(
    "cards,facts", [(True, True), (True, False), (False, True), (False, False)]
)
def test_import_address_needs_cards_and_facts(tmp_path, cards, facts):
    src = source(
        tmp_path, {"обращение": {"герой": "Маяк", "он": "Капитан", "личное": "private"}}
    )
    transfer(
        src,
        tmp_path / "game.db",
        "p",
        "bay",
        with_characters=cards,
        with_facts=facts,
        apply=True,
    )
    with opened(tmp_path, "ru") as gm:
        row = json.loads(gm.gm_npcs("bay"))["Мира"]
        assert row.get("address") == (
            {"to_contact": "Маяк", "to_hero": "Капитан"} if cards and facts else None
        )
        assert "private" not in str(row)


@pytest.mark.parametrize(
    "line",
    [
        "Address Lea: Captain",
        "Address Mira: - | -",
        "Address Mira: A | B | C",
        "Address Mira: " + "x" * 61,
    ],
)
def test_invalid_record_is_atomic(tmp_path, line):
    restore(tmp_path, [])
    with opened(tmp_path, "en") as gm:
        gm.gm_npc("bay", "Mira")
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, "Contact Mira: +15\n" + line)
        assert before == view(gm)


def test_editor_changes_only_one_side(tmp_path):
    from test_campaign_npc_items import edit

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Mira")
        records(gm, 'Address Mira: "Beacon" | Captain')
        state = view(gm, "Kai")
        panel = gm.panel_view(state, state)
        assert panel["edit"]["field_labels"]["to_contact"] == "You call them"
        assert panel["edit"]["field_labels"]["to_hero"] == "They call you"
        assert panel["edit"]["npcs"][0]["card"]["to_contact"] == "Beacon"
        assert describe_person(panel, {}, "Mira").count("Captain") == 1
        edit(gm, "Skipper", "Mira", "to_hero")
        assert view(gm)["npcs"]["Mira"]["address"] == {
            "to_contact": "Beacon",
            "to_hero": "Skipper",
        }
        for bad in ("a|b", "a" * 61, None):
            before = view(gm)
            with pytest.raises(ValueError):
                edit(gm, bad, "Mira", "to_contact")
            assert view(gm) == before
        edit(gm, "", "Mira", "to_contact")
        assert view(gm)["npcs"]["Mira"]["address"] == {"to_hero": "Skipper"}
        edit(gm, "-", "Mira", "to_hero")
        assert "address" not in view(gm)["npcs"]["Mira"]


def test_compact_scene_respects_presence_and_introductions(tmp_path):
    from test_campaign_scene_inventory import scene

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Mira")
        gm.gm_npc("bay", "Ada", place="Hill")
        gm.gm_npc("bay", "Ren")
        records(
            gm,
            "Address Mira: Beacon | Skipper\nAddress Ada: FarAway\nAddress Ren: OldFriends\nIntroduction Ren: reset",
        )
        gm.gm_mode("bay", "narrated")
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "a" * 17000}
        )
        scene(gm, "Fog over the harbour.", "Iris")
        prompt = str(gm.ctx.llm.chat_json.call_args)
        assert "Beacon" in prompt and "Skipper" in prompt
        assert (
            "FarAway" not in prompt
            and "OldFriends" not in prompt
            and "filler" not in prompt
        )


@pytest.mark.parametrize(
    "lang,text",
    [
        ("ru", "Мира улыбается. «Привет, солнышко!»"),
        ("en", "Мира smiles. “Hello, sweetheart!”"),
        ("ja", "Мираが笑った。「おかえり、ダーリン！」"),
        ("zh", "Мира笑了。“回来啦，亲爱的！”"),
    ],
)
def test_scene_prompts_for_missing_address_without_writing(tmp_path, lang, text):
    from test_campaign_scene_inventory import scene

    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира")
        gm.gm_mode("bay", "narrated")
        scene(gm, text, "Iris")
        state = view(gm)
        assert "address" not in state["npcs"]["Мира"]
        assert "Мира" in gm.panel_view(state, state)["edit"]["address_hint"]
        records(gm, "Address Мира: - | Captain")
        state = view(gm)
        assert not gm.panel_view(state, state)["edit"].get("address_hint")


def test_aliases_merge_both_sides_and_reject_hidden_contact_in_hint(tmp_path):
    from test_campaign_scene_inventory import scene

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Stranger", who="pilot")
        gm.gm_npc("bay", "Rain", who="pilot")
        records(
            gm,
            "Introduction Stranger: reset\nAddress Stranger: Beacon\nAddress Rain: - | Pilot",
        )
        gm.gm_mode("bay", "narrated")
        scene(gm, "My name is Rain.", "Iris")
        assert view(gm)["npcs"]["Rain"]["address"] == {
            "to_contact": "Beacon",
            "to_hero": "Pilot",
        }
        with pytest.raises(ValueError):
            records(gm, "Address Stranger: - | Captain")
        gm.gm_npc("bay", "Ada")
        records(gm, "Introduction Ada: reset")
        scene(gm, "Ada nods. Hello, sweetheart!", "Iris")
        state = view(gm)
        assert not gm.panel_view(state, state)["edit"].get("address_hint")


def test_previous_personal_name_is_still_valid(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Luca")
        records(gm, "Address Luca: Beacon | Captain")
        gm.ctx.llm = SimpleNamespace(
            chat_json=Mock(return_value={"narration": "Echo suits me."})
        )
        gm._resolve_turn(
            "bay",
            "look",
            view(gm)["revision"],
            hero="Iris",
            player_text="I'll call you Echo.",
        )
        records(gm, "Address Luca: - | Pilot")
        assert view(gm)["npcs"]["Echo"]["address"] == {
            "to_contact": "Beacon",
            "to_hero": "Pilot",
        }


def test_unintroduced_party_stays_anonymous(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        records(
            gm,
            "Address Ada: Beacon | Captain\nIntroduction Ada: reset\nIntroduction Ada: introduced",
        )
        npc = json.loads(gm.gm_story("bay"))["npcs"]["Ada"]
        assert npc["address"] == {"to_contact": "Beacon"}
        records(gm, "Introduction Ada: both")
        assert (
            json.loads(gm.gm_story("bay"))["npcs"]["Ada"]["address"]["to_hero"]
            == "Captain"
        )


@pytest.mark.parametrize(
    "bad", ["wrong", {"он": "a|b"}, {"он": "a" * 61}, {"герой": []}]
)
def test_invalid_import_does_not_create_destination(tmp_path, bad):
    src = source(tmp_path, {"обращение": bad})
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(
            src, dest, "p", "bay", with_characters=True, with_facts=True, apply=True
        )
    assert not dest.exists()
