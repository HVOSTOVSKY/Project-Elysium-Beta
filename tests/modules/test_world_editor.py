"""Campaign editor state as read by game clients and the narrator."""

import json
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.store import Store
from ely.i18n import LANGUAGES, pack
from plugins.gm.plugin import GameMaster


@pytest.fixture
def game(tmp_path):
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=Store(tmp_path / "town.db")))
    try:
        gm.gm_create("harbor", "Harbor", "Find a pilot", "Iris")
        gm.gm_npc(
            "harbor", "Kai", who="Pilot", wants="Repair ship", notes="Knows the signal"
        )
        yield gm
    finally:
        gm.db.close()


def state(gm):
    return json.loads(gm.gm_state("harbor"))


def edit(gm, op, **data):
    before = state(gm)
    reply = gm.panel_action("harbor", before["revision"], "edit", {"op": op, **data})
    current = state(gm)
    assert reply["revision"] == current["revision"] == before["revision"] + 1
    assert before["simulation"]["minutes"] == current["simulation"]["minutes"]
    return current


def view(gm):
    s = state(gm)
    return gm.panel_view(s, s)


def test_master_and_scene_share_fields_after_reopen_and_undo(game):
    for key, value in [
        ("полное имя", "Kai O."),
        ("облик", "Long hair"),
        ("манера речи", "Short"),
        ("голос", "Hello"),
        ("поза", "At the wheel"),
        ("факт", "Pilot licence"),
        ("факт", "Diver"),
        ("доверие", "150"),
        ("власть", -40),
        ("тайна", "Hidden keys"),
        ("мысли", "Private thought"),
    ]:
        edit(game, "npccard", name="Kai", field=key, value=value)
    edit(game, "birthday", name="Kai", value="14 марта")
    new = GameMaster()
    new.setup(game.ctx)
    card = view(new)["edit"]["npcs"][0]
    assert card["full"] == "Kai O." and card["goal"] == "Repair ship"
    assert card["birthday"] == "14.03" and card["pose"] == "At the wheel"
    assert card["voice"] == "Hello" and card["thinks"] == "Private thought"
    assert card["card"]["манера_речи"] == "Short"
    assert card["axes"] == {"доверие": 100, "власть": -40}
    assert card["facts"] == ["Pilot licence", "Diver"]
    lines = " ".join(view(new)["people"]["npcs"][0]["card"])
    assert all(t in lines for t in ("Diver", "Long hair", "Pilot", "Short"))
    assert "Private thought" not in lines and "Hidden keys" not in lines
    after = edit(game, "npccard", name="Kai", field="облик", value="-")
    assert "облик" not in view(game)["edit"]["npcs"][0]["card"]
    game.rewind("harbor", after["revision"])
    assert "Long hair" in view(game)["edit"]["npcs"][0]["card"]["облик"]


def test_legacy_details_and_structured_tool_text(game):
    game.gm_npc(
        "harbor",
        "Kai",
        card="характер: весёлый; голос: Привет; факт: Knows the captain",
    )
    old = game._read("harbor")
    assert old["npcs"]["Kai"]["details"]["характер"] == "весёлый"
    old["npcs"]["Kai"]["details"].update(
        {
            "профессия": "Engineer",
            "доверие": "67",
            "место": "Tower",
        }
    )
    raw = json.dumps(old)
    game.db.execute("UPDATE gm_campaign SET world=? WHERE campaign='harbor'", (raw,))
    card = view(game)["edit"]["npcs"][0]
    assert card["card"]["характер"] == "весёлый" and card["voice"] == "Привет"
    assert card["facts"] == ["Knows the captain"] and card["axes"]["доверие"] == 67
    assert card["place"] == "Tower" and card["card"]["профессия"] == "Engineer"
    assert (
        game.db.execute(
            "SELECT world FROM gm_campaign WHERE campaign='harbor'"
        ).fetchone()[0]
        == raw
    )


def test_place_edit_affects_scene_and_conversation(game):
    edit(game, "npccard", name="Kai", field="место", value="Inn")
    assert not view(game)["people"]["npcs"][0]["near"]
    assert "error" in json.loads(
        game.gm_act("harbor", "talk Kai", state(game)["revision"])
    )
    edit(game, "place", name="Inn")
    assert view(game)["people"]["near_count"] == 1
    assert "error" not in json.loads(
        game.gm_act("harbor", "talk Kai", state(game)["revision"])
    )
    edit(game, "npc", name="Kai", who="Guide", bond="Friend", value=0, key=True)
    npc = view(game)["edit"]["npcs"][0]
    assert (
        npc["who"] == "Guide"
        and npc["bond"] == "Friend"
        and npc["key"]
        and npc["attitude"] == 0
    )


def test_invalid_cards_roll_back(game):
    start = state(game)
    for field, value in [
        ("drop table", "x"),
        ("unknown", 4),
        ("доверие", "n/a"),
        ("голос", {}),
        ("факт", None),
    ]:
        with pytest.raises(ValueError):
            edit(game, "npccard", name="Kai", field=field, value=value)
        assert state(game) == start


def test_visited_flag_is_distinct_from_known_and_never_lost(game):
    game.gm_place("harbor", "Garden", about="Roses", ways="Inn", been=True)
    game.gm_place("harbor", "Garden", ways="Inn, Depot, Inn")
    game.gm_place("harbor", "Tower", about="Bell")
    places = json.loads(game.gm_places("harbor"))
    assert places["map"]["Garden"]["about"] == "Roses"
    assert places["map"]["Garden"]["exits"] == ["Inn", "Depot"]
    assert "Garden" in places["visited"] and "Tower" not in places["visited"]
    assert "Tower" in view(game)["place"]["known"]


def test_map_paths_are_directed_and_obey_turn_rules(game):
    for text in (
        "Harbor | Port | Park,Market | Guild",
        "Park | Green | Market,Harbor",
        "Market | Trade | Tower",
        "Tower | Watch",
        "Island",
    ):
        edit(game, "map_place", value=text)
    edit(game, "map_free", value=False)
    place = view(game)["place"]
    assert place["routes"]["Tower"] == ["Market", "Tower"]
    assert "Island" not in place["routes"]
    start = state(game)
    assert "error" in json.loads(
        game.gm_act("harbor", "travel Tower", start["revision"])
    )
    for stop in place["routes"]["Tower"]:
        later = json.loads(
            game.gm_act("harbor", "travel " + stop, state(game)["revision"])
        )
        assert later["location"] == stop
    assert later["simulation"]["minutes"] > start["simulation"]["minutes"]
    assert view(game)["place"]["routes"] == {}
    edit(game, "map_place", name="Tower", value="Watch | Harbor | Ward")
    assert view(game)["place"]["ways"] == ["Harbor"]
    edit(game, "map_place", name="Tower", value="Watch | | ")
    assert not view(game)["place"]["ways"]
    assert state(game)["map"]["Tower"]["visited"]


def test_reject_invalid_map_action_and_stale_change(game):
    first = state(game)
    edit(game, "map_place", value="Harbor | Port | Market")
    later = state(game)
    with pytest.raises(ValueError):
        game.panel_action(
            "harbor", first["revision"], "edit", {"op": "map_free", "value": False}
        )
    for value in ("Harbor||Harbor", "A||B|C|D", " | incomplete", "Depot||Harbor,,Inn"):
        with pytest.raises(ValueError):
            edit(game, "map_place", value=value)
    with pytest.raises(ValueError):
        edit(game, "map_free", value="false")
    assert state(game) == later


def test_chat_world_editor_across_locales(game):
    game.gm_create("other", "Unrelated")
    for lang in LANGUAGES:
        labels = pack(lang)["game"]

        def route(text, labels=labels):
            return campaign(game, text, labels)

        assert "North" in route("map harbor | Harbor | North | Market")
        assert "Tower" in route("map harbor | Market | South | Tower")
        assert "Market → Tower" in route("route harbor Tower")
        assert "Kai" in route("person harbor Kai")
        assert "Diver" in route("person harbor Kai | profession | Diver")
        assert "Diver" not in route("person other Kai")
        assert "Tower" not in route("map other")


def test_language_editor_matches_the_barrier_and_preserves_lists(game):
    edit(game, "lang", value="Coastal")
    edit(game, "lang", name="Kai", value="River; Hill, River")
    langs = view(game)["edit"]["langs"]
    assert langs["near"] == [{"name": "Kai", "langs": ["River", "Hill"], "lost": True}]
    assert langs["barrier"] is True
    assert "Kai" in json.loads(game.gm_story("harbor"))["speech"]
    edit(game, "lang", value="+ Hill")
    assert not view(game)["edit"]["langs"]["near"][0]["lost"]
    edit(game, "lang", value="- Hill")
    game.panel_action("harbor", state(game)["revision"], "system_toggle", {"name": "languages"})
    disabled = view(game)["edit"]["langs"]
    assert not disabled["barrier"] and not disabled["near"][0]["lost"]
    assert not json.loads(game.gm_story("harbor"))["speech"]
    edit(game, "lang", name="Kai", value="海岸语、山地语，谷地语；海岸语")
    assert view(game)["edit"]["langs"]["near"][0]["langs"] == ["海岸语", "山地语", "谷地语"]


def selected(game, who):
    s = json.loads(game.actor_state("harbor", who))
    return game.panel_view(s, s)


def test_master_edit_clear_and_restore_details(game):
    edit(game, "body", key="wings", value="small")
    edit(game, "body", key="arm", value="sleeve")
    edit(game, "body", key="arm", value="-")
    assert view(game)["hero_details"]["body"] == {"wings": "small"}
    for key in ("backstory", "pose", "aka", "makeup", "look"):
        edit(game, "text", field=key, value="Old port")
        assert view(game)["hero_details"][key] == "Old port"
        edit(game, "text", field=key, value="-")
        assert not view(game)["hero_details"][key]


def test_master_edit_identity_is_specific_to_the_selected_hero(game):
    game.panel_action("harbor", state(game)["revision"], "hero_add", {"name": "Jo"})
    edit(game, "identity", value="женщина", hero="Jo")
    edit(game, "identity_npc", name="Kai", knows="да", hero="Jo")
    assert selected(game, "Jo")["edit"]["npcs"][0]["identity_call"] == "женщина"
    assert not selected(game, "Iris")["edit"]["npcs"][0].get("identity_knows")
    edit(game, "identity", value="мужчина", hero="Jo")
    assert selected(game, "Jo")["edit"]["npcs"][0]["identity_call"] == "мужчина"
    edit(game, "rename", first="Jules", hero="Jo")
    assert selected(game, "Jules")["edit"]["npcs"][0]["identity_knows"]
    edit(game, "identity_npc", name="Kai", knows="нет", hero="Jules")
    assert not selected(game, "Jules")["edit"]["npcs"][0]["identity_knows"]


def test_master_edit_styles_do_not_cross_between_heroes(game):
    game.panel_action("harbor", state(game)["revision"], "hero_add", {"name": "Jo"})
    edit(game, "makeup", look="дневной")
    edit(game, "makeup", look="вечерний", hero="Jo")
    edit(game, "nails", look="контрастный", hero="Jo")
    edit(game, "nails", perm=1, hero="Jo")
    edit(game, "text", field="pose", value="Reading", hero="Jo")
    other = selected(game, "Jo")
    assert other["edit"]["beauty"]["slots"][0]["value"] == "слива"
    assert other["edit"]["beauty"]["nails_perm"]
    assert other["hero_details"]["pose"] == "Reading"
    first = selected(game, "Iris")
    assert first["edit"]["beauty"]["slots"][0]["value"] == "роза"
    assert not first["edit"]["beauty"]["nails_perm"]
    assert not first["hero_details"]["pose"]


def test_master_edit_style_presets_respect_permanent_slots(game):
    edit(game, "makeup", look="дневной")
    edit(game, "makeup", slot="губы", perm=1)
    edit(game, "makeup", look="вечерний")
    assert state(game)["cosmetics"] == {"губы": "роза", "веки": "графит"}
    edit(game, "nails", look="нейтральный")
    edit(game, "nails", perm=1)
    edit(game, "nails", look="контрастный")
    assert state(game)["nail_style"]["форма"] == "овал"
    edit(game, "nails", perm=1)
    edit(game, "nails", look="контрастный")
    assert state(game)["nail_style"]["форма"] == "квадрат"


def test_master_edit_story_exact_titles_and_first_stage(game):
    for text in ("Port | Repair", "Port gate | Guard | Lock"):
        edit(game, "story", kind="задание", value=text)
    edit(game, "story", kind="задание", value="этап Port | Find wood")
    rows = {q["название"]: q for q in state(game)["quests"]}
    assert set(rows) == {"Port", "Port gate"}
    assert rows["Port"]["этапы"] == [{"текст": "Find wood", "статус": "текущий"}]
    edit(game, "story", kind="задание", value="поручить Port | Kai")
    edit(game, "story", kind="задание", value="этап Port | Build")
    edit(game, "story", kind="задание", value="шаг Port")
    edit(game, "story", kind="задание", value="+ Port")
    rows = {q["название"]: q for q in state(game)["quests"]}
    assert rows["Port"]["этапы"][0]["поручено"] == "Kai"
    assert rows["Port gate"]["статус"] == "активно"
    for command in ("этап Port | New", "! Port", "шаг Port"):
        with pytest.raises(ValueError):
            edit(game, "story", kind="задание", value=command)


def test_master_edit_clue_exact_title_and_ambiguous_partial(game):
    for text in ("Gate | Locked", "Gate key | Metal"):
        edit(game, "story", kind="зацепка", value=text)
    edit(game, "story", kind="зацепка", value="+ Gate")
    assert [x["статус"] for x in state(game)["evidence"]] == ["подтверждена", "непроверена"]
    with pytest.raises(ValueError):
        edit(game, "story", kind="зацепка", value="! Gat")


def test_master_edit_ambiguous_shortcuts_never_create_new_quests(game):
    for text in ("Port gate | Guard", "Port tower | Build"):
        edit(game, "story", kind="задание", value=text)
    before = state(game)
    for command in ("+ Port", "шаг Port", "этап Port | Stage"):
        with pytest.raises(ValueError):
            edit(game, "story", kind="задание", value=command)
    assert state(game) == before


def test_master_edit_clue_links_survive_reopen_without_id_reuse(game):
    for text in ("Key", "Key ring", "Latch", "связать Key | Latch", "связать Key | Latch"):
        edit(game, "story", kind="зацепка", value=text)
    assert view(game)["clue_links"] == [["Key", "Latch"]]
    edit(game, "story", kind="зацепка", value="- Key")
    edit(game, "story", kind="зацепка", value="Lock")
    assert len({r["id"] for r in state(game)["evidence"]}) == 3
    assert not view(game)["clue_links"]
    edit(game, "story", kind="зацепка", value="связать Lock | Latch")
    new = GameMaster()
    new.setup(game.ctx)
    assert len(view(new)["clue_links"]) == 1
    assert set(view(new)["clue_links"][0]) == {"Lock", "Latch"}


def test_master_edit_legacy_identity_stays_with_original_and_expires_on_contact_removal(game):
    old = game._read("harbor")
    old["npcs"]["Kai"].update(identity_knows=True, identity_call="мужчина")
    game.db.execute("UPDATE gm_campaign SET world=? WHERE campaign='harbor'", (json.dumps(old),))
    game.panel_action("harbor", old["turn"], "hero_add", {"name": "Jo"})
    assert selected(game, "Iris")["edit"]["npcs"][0]["identity_knows"]
    assert not selected(game, "Jo")["edit"]["npcs"][0]["identity_knows"]
    edit(game, "npc", name="Kai", delete=1)
    edit(game, "npc", name="Kai", add=1, who="Cook")
    assert not selected(game, "Iris")["edit"]["npcs"][0]["identity_knows"]


def test_journal_keeps_card_position_and_rejects_stale_panel(game):
    for value in ("Port | Repair | Find;Build", "Port gate | Guard | Watch"):
        edit(game, "story", kind="задание", value=value)
    before = state(game)
    assigned = edit(game, "story", kind="задание", value="поручить Port | Kai")
    assert [q["название"] for q in assigned["quests"]] == ["Port", "Port gate"]
    with pytest.raises(ValueError):
        game.panel_action("harbor", before["revision"], "edit", {
            "op": "story", "kind": "задание", "value": "шаг Port",
        })
    assert state(game) == assigned
    rows = edit(game, "story", kind="задание", value="шаг Port")["quests"]
    assert rows[1] == before["quests"][1]
    assert rows[0]["этапы"][0]["поручено"] == "Kai"
    assert rows[0]["этапы"][1]["статус"] == "текущий"


def test_journal_repeat_preserves_the_completed_run(game):
    for value in ("Patrol | Old | Roof", "+ Patrol"):
        edit(game, "story", kind="задание", value=value)
    old = state(game)["quests"][0]
    edit(game, "story", kind="задание", value="Patrol | New | Gate")
    rows = edit(game, "story", kind="задание", value="поручить Patrol | Kai")["quests"]
    assert len(rows) == 2
    assert rows[0] == old
    assert rows[1]["id"] != old["id"]
    assert rows[1]["этапы"][0]["поручено"] == "Kai"


def test_journal_limit_preserves_active_jobs_and_reports_full(game):
    from plugins.gm import quests
    from plugins.gm.campaigns import Party

    party = Party(game._read("harbor"))
    for i in range(60):
        assert quests.record(party, f"Route {i} | Visit | Wait")
    assert quests.record(party, "+ Route 12")
    assert quests.record(party, "Route 60 | Sail")
    full = quests.items(party)
    assert [row["название"] for row in full] == [
        f"Route {i}" for i in range(61) if i != 12
    ]
    assert not quests.record(party, "Route 61 | Lost")
    assert not quests.record(party, "шаг Route 62")
    assert quests.items(party) == full
    assert quests.record(party, "! Route 55")
    assert quests.record(party, "шаг Route 62")
    assert len({row["id"] for row in quests.items(party)}) == 60


def test_journal_snapshot_merges_disjoint_writes_without_sharing_steps(game):
    from plugins.gm import quests
    from plugins.gm.campaigns import Party

    party = Party(game._read("harbor"))
    assert quests.record(party, "Harbor | Repair | Deck")
    first, second, stale = (quests.items(party) for _ in range(3))
    first[0]["этапы"][0]["поручено"] = "Kai"
    assert "поручено" not in quests.items(party)[0]["этапы"][0]
    second.append({"название": "Bridge"})
    assert quests._save(party, first)
    assert quests._save(party, second)
    stale[0]["описание"] = "Conflict"
    assert not quests._save(party, stale)
    assert quests.items(party) == second
    assert second[0]["этапы"][0]["поручено"] == "Kai"
    assert second[1]["название"] == "Bridge"
    stale[0].clear()
    assert quests.items(party) == second
