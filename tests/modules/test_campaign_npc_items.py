"""Verify transfers across character cards, the narrator and campaign saves."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import opened, view


def edit(gm, value, name="Ада", field="inventory"):
    return gm.panel_action(
        "bay",
        view(gm)["revision"],
        "edit",
        {"op": "npccard", "name": name, "field": field, "value": value},
    )


def items(gm, name="Ада"):
    return json.loads(gm.gm_npcs("bay"))[name].get("inventory", [])


@pytest.mark.parametrize(
    "lang,label",
    [("en", "Inventory"), ("ru", "Инвентарь"), ("zh", "随身物品"), ("ja", "持ち物")],
)
def test_card_is_shared_but_only_the_owner_replaces_it(tmp_path, lang, label):
    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_npc(
            "bay", "Ада", card="инвентарь: ключ, старое письмо + ключ; голос: тихий"
        )
        gm.gm_npc("bay", "Ада", card="inventory: ticket、map，ключ")
        assert items(gm) == ["ключ", "старое письмо", "ticket", "map"]
        edit(gm, "Ring, Pin")
        assert items(gm) == ["Ring", "Pin"]
        state = view(gm)
        panel = gm.panel_view(state, state)
        assert panel["edit"]["field_labels"]["инвентарь"] == label
        assert panel["edit"]["npcs"][0]["card"]["инвентарь"] == "Ring, Pin"
        assert label + " · Ring, Pin" in panel["people"]["npcs"][0]["card"]
        edit(gm, "-", field="инвентарь")
        assert not items(gm)
        gm.rewind("bay", view(gm)["revision"])
        assert items(gm) == ["Ring", "Pin"]
    with opened(tmp_path, lang) as gm:
        assert items(gm) == ["Ring", "Pin"]


@pytest.mark.parametrize(
    "lang,command",
    [
        ("ru", "Передать Аде: Письмо"),
        ("en", "Give Ада: Письмо"),
        ("ja", "Адаに渡す：Письмо"),
        ("zh", "交给Ада：Письмо"),
    ],
)
def test_transfer_to_present_npc_from_second_hero(tmp_path, lang, command):
    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_npc("bay", "Ада")
        gm.gm_npc("bay", "Bo", place="West")
        gm.gm_item("bay", "Письмо", "Kai")
        old = view(gm, "Kai")
        recipients = {r["name"]: r["token"] for r in old["handoff"]["recipients"]}
        assert set(recipients) == {"Iris", "Ада"}
        info = {
            "hero": "Kai",
            "revision": old["revision"],
            "target": recipients["Ада"],
            "item": "Письмо",
        }
        cmd = gm.panel_command("bay", "handoff_move", info)
        result = json.loads(gm._resolve_turn("bay", cmd, info["revision"], hero="Kai"))
        assert items(gm) == ["Письмо"] and not view(gm, "Kai")["bag"].get("Письмо")
        assert "Kai → Ада" in result["last"]
        assert (
            json.loads(gm._resolve_turn("bay", cmd, info["revision"], hero="Kai"))[
                "error"
            ]
            == "stale"
        )
        gm.rewind("bay", result["revision"])
        assert not items(gm) and view(gm, "Kai")["bag"]["Письмо"] == 1
        gm.play("bay", command, view(gm, "Kai")["revision"], hero="Kai")
        assert items(gm) == ["Письмо"] and not view(gm, "Kai")["bag"].get("Письмо")


def test_duplicate_or_full_card_does_not_consume_anything(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ада", card="items: map")
        for item in ("map", "key"):
            gm.gm_item("bay", item, "Iris")
        for command in ("Give Ада: key, map", "Give Ада: key"):
            if command.endswith("key"):
                edit(gm, ",".join(str(i) for i in range(100)))
                assert len(items(gm)) == 100
            before = gm._read("bay")
            assert json.loads(gm.play("bay", command, before["turn"], hero="Iris")).get(
                "error"
            )
            assert gm._read("bay") == before


@pytest.mark.parametrize(
    "lang,name,item,prose,back",
    [
        (
            "ru",
            "Ада",
            "металлический жетон академии",
            "Ты отдала металлический жетон академии Аде.",
            "Ада подарила тебе металлический жетон академии.",
        ),
        (
            "ru",
            "Ада",
            "металлический жетон академии",
            "Ты протягиваешь Аде металлический жетон академии.",
            "Ада передала тебе металлический жетон академии.",
        ),
        (
            "en",
            "Ada",
            "Silver token",
            "You handed the silver token to Ada.",
            "Ada gave you the silver token.",
        ),
        (
            "ja",
            "アダ",
            "銀の札",
            "あなたはアダに銀の札を渡した。",
            "アダはあなたに銀の札を渡した。",
        ),
        ("zh", "艾达", "银牌", "你把银牌交给了艾达。", "艾达把银牌还给了你。"),
    ],
)
def test_narrated_round_trip_is_bound_to_the_actor(
    tmp_path, lang, name, item, prose, back
):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with opened(tmp_path, lang) as gm:
        start(gm)
        gm.gm_npc("bay", name)
        gm.gm_item("bay", item, "Kai")
        gm.gm_mode("bay", "narrated")
        llm = SimpleNamespace(
            chat_json=Mock(side_effect=[{"narration": prose}, {}, {"narration": back}])
        )
        gm.ctx.llm = llm

        def observe():
            return json.loads(
                gm._resolve_turn("bay", "look", view(gm, "Kai")["revision"], hero="Kai")
            )

        first = observe()
        assert items(gm, name) == [item], first.get("narration_error")
        assert not view(gm, "Kai")["bag"].get(item)
        assert "Kai → " + name in first["narration"]
        attempt = observe()
        assert attempt.get("narration_error") and items(gm, name) == [item]
        reply = json.loads(gm.retry_narration("bay", attempt["revision"]))
        assert view(gm, "Kai")["bag"][item] == 1
        assert not items(gm, name) and name + " → Kai" in reply["narration"]
        assert not view(gm)["bag"].get(item)
        assert (
            json.loads(gm.retry_narration("bay", attempt["revision"]))["error"]
            == "stale"
        )
        assert llm.chat_json.call_count == 3


@pytest.mark.parametrize("include", [True, False])
def test_legacy_inventory_requires_character_opt_in(tmp_path, include):
    import sqlite3
    from contextlib import closing

    from test_campaign_employment import legacy

    from tools.import_campaign import transfer

    src = legacy(tmp_path, [])
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,place,card)")
        db.execute(
            "INSERT INTO gm_npcs VALUES('p','Ada','Pier',?)",
            (
                json.dumps(
                    {"инвентарь": ["Ring", "Key, A", "Ring"], "other": "redacted"}
                ),
            ),
        )
    before = src.read_bytes()
    dest = tmp_path / "game.db"
    plan = transfer(src, dest, "p", "bay", with_characters=include)
    assert "Ring" not in str(plan)
    assert transfer(
        src, dest, "p", "bay", with_characters=include, apply=True
    ) == plan | {"applied": True}
    assert src.read_bytes() == before
    with opened(tmp_path) as gm:
        assert items(gm, "Ada") == (["Ring", "Key, A"] if include else [])
        assert "redacted" not in gm.gm_npcs("bay")


def test_compact_prompt_keeps_present_possessions(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="inventory: Jet ring")
        gm.gm_npc("bay", "Bo", place="West", card="inventory: Silver fork")
        gm.gm_item("bay", "Clockwork", "Kai")
        gm.gm_mode("bay", "narrated")
        original = gm.gm_story
        gm.gm_story = lambda key: json.dumps(
            json.loads(original(key)) | {"filler": "z" * 15000}
        )
        llm = SimpleNamespace(
            chat_json=Mock(return_value={"narration": "A light flickers."})
        )
        gm.ctx.llm = llm
        gm._resolve_turn("bay", "look", view(gm, "Kai")["revision"], hero="Kai")
        prompt = str(llm.chat_json.call_args)
        assert "filler" not in prompt and "Silver fork" not in prompt
        assert "Jet ring" in prompt and "Clockwork" in prompt


def test_only_unambiguous_exchanges_modify_ownership(tmp_path):
    from copy import deepcopy

    from plugins.gm import npc_items

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada", card="inventory: Token")
        gm.gm_npc("bay", "Bo", place="West")
        state = gm._read("bay")
    state["bag"] = {"Key": 1}

    def narrate(text):
        return npc_items.observe(state, {"text": text, "actor": "Iris"}, {})

    for line in [
        "You gave Ada Key?",
        "You almost gave Ada Key.",
        "You never gave Ada Key.",
        "If you gave Ada Key.",
        "He said “You gave Ada Key.”",
        "Options:\nYou gave Ada Key.",
        "Ada gave you cash.",
        "You gave Bo Key.",
        "Kai gave Ada Key.",
        "You gave Ada and Bo Key.",
        "You gave Ada Token.",
        "Ada gave Kai Token.",
    ]:
        before = deepcopy(state)
        assert narrate(line) == [] and before == state, line
    state["bag"] = {str(i): 1 for i in range(18)}
    before = deepcopy(state)
    assert not narrate("Ada gave you Token.") and before == state
    state["bag"] = {"Key": 1}
    state["heroes"]["Ada"] = dict(state["heroes"]["Kai"], name="Ada")
    assert not narrate("You gave Ada Key.")


def test_garment_condition_and_lock_are_respected(tmp_path):
    from plugins.gm import npc_items

    with opened(tmp_path) as gm:
        start(gm)
        gm.gm_npc("bay", "Ada")
        state = gm._read("bay")
    state.update(
        gear={"body": "Coat"},
        from_closet=["Coat"],
        dirty=["Coat"],
        damage_by_item={"Coat": 2},
        things={"Coat": {"slot": "body", "removable": False}},
    )
    move = {"text": "You handed Ada Coat."}
    assert not npc_items.observe(state, move, {})
    assert state["gear"]["body"] == "Coat"
    state["things"]["Coat"]["removable"] = True
    assert npc_items.observe(state, move, {}) == ["Iris → Ada · Coat"]
    assert state["npcs"]["Ada"]["damage_by_item"] == {"Coat": 2}
    assert not any(state[x] for x in ["from_closet", "gear", "dirty", "damage_by_item"])
    assert npc_items.observe(state, {"text": "Ada returned Coat to you."}, {}) == [
        "Ada → Iris · Coat"
    ]
    assert state["bag"]["Coat"] == 1 and state["dirty"] == ["Coat"]
    assert state["damage_by_item"] == {"Coat": 2}


def test_list_round_trip_and_preview():
    from plugins.gm import npc_items

    row = {}
    entries = [".token", "Key, A", "Pass + ticket", "letter."]
    npc_items.assign(row, npc_items.listing(entries))
    assert row["inventory"] == entries
    npc_items.assign(row, npc_items.listing([".token"]))
    assert row["inventory"] == [".token"]


@pytest.mark.parametrize("renamed", [False, True])
@pytest.mark.parametrize("lang,name,sent,returned", [
    ("ru", "Ирис", "Ты передала Ирису Компас.", "Ирис вернула тебе Компас."),
    ("en", "Pilot", "You handed Compass to Pilot.", "Pilot returned Compass to you."),
    ("ja", "アダ", "あなたはアダに羅針盤を渡した。", "アダはあなたに羅針盤を返した。"),
    ("zh", "艾达", "你把指南针交给了艾达。", "艾达把指南针还给了你。"),
])
def test_ambiguous_narration_keeps_possessions_until_explicit_selection(
    tmp_path, renamed, lang, name, sent, returned
):
    from types import SimpleNamespace
    from unittest.mock import Mock

    item = {"ru": "Компас", "en": "Compass", "ja": "羅針盤", "zh": "指南针"}[lang]
    with opened(tmp_path, lang) as gm:
        gm.gm_create("bay", "Port", "Find a pilot", "Iris", era="modern")
        if renamed:
            gm.gm_hero("bay", "Sailor", name)
            gm.gm_hero("bay", "Sailor", "Kai")
            assert name in gm._read("bay")["heroes"]["Kai"]["former_names"]
        else:
            gm.gm_hero("bay", name, "Kai")
        gm.gm_npc("bay", name)
        gm.gm_item("bay", item, "Iris")
        gm.gm_mode("bay", "narrated")

        def narrate(line):
            model = Mock(return_value={"narration": line})
            gm.ctx.llm = SimpleNamespace(chat_json=model)
            before = view(gm)["revision"]
            result = json.loads(gm._resolve_turn("bay", "look", before, hero="Iris"))
            assert result["revision"] == before + 1
            assert gm._read("bay")["history"][-1]["text"].startswith(line)

        narrate(sent)
        assert view(gm)["bag"][item] == 1
        assert not items(gm, name)
        state = view(gm)
        target = next(r for r in state["handoff"]["recipients"] if r["name"] == name)
        command = gm.panel_command("bay", "handoff_move", {
            "hero": "Iris", "revision": state["revision"], "item": item, "target": target["token"],
        })
        gm.ctx.llm = SimpleNamespace(chat_json=Mock(return_value={"narration": "OK."}))
        gm._resolve_turn("bay", command, state["revision"], hero="Iris")
        assert items(gm, name) == [item]
        narrate(returned)
        assert items(gm, name) == [item]
        assert not view(gm)["bag"].get(item)
        assert not view(gm, "Kai")["bag"].get(item)
    with opened(tmp_path, lang) as gm:
        assert items(gm, name) == [item]
        gm.rewind("bay", view(gm)["revision"])
        assert items(gm, name) == [item]
        gm.rewind("bay", view(gm)["revision"])
        assert view(gm)["bag"][item] == 1
        assert not items(gm, name)


def test_same_first_name_contacts_need_an_unambiguous_exchange(tmp_path):
    from copy import deepcopy

    from plugins.gm import npc_items

    with opened(tmp_path, "ru") as gm:
        start(gm)
        gm.gm_npc("bay", "Лия", card="inventory: Компас")
        gm.gm_npc("bay", "Лия Ветрова", card="inventory: Ключ")
        state = gm._read("bay")
    state["bag"] = {"Письмо": 1}
    before = deepcopy(state)
    for text in ("Ты передала Лии Письмо.", "Лия вернула тебе Компас."):
        assert npc_items.observe(state, {"text": text}, {}) == []
        assert state == before
    assert npc_items.observe(state, {"text": "Лия Ветрова передала тебе Ключ."}, {})
    assert state["bag"] == {"Письмо": 1, "Ключ": 1}


@pytest.mark.parametrize("previous", [["Лия Ветрова"], "Лия Ветрова", 42])
def test_incomplete_or_malformed_contact_history_never_selects_a_namesake(tmp_path, previous):
    from copy import deepcopy

    from plugins.gm import handoff, npc_items

    with opened(tmp_path, "ru") as gm:
        start(gm)
        gm.gm_npc("bay", "Лия")
        gm.gm_npc("bay", "Марина")
        state = gm._read("bay")
    state["npcs"]["Марина"]["former_names"] = previous
    state["bag"] = {"Ключ": 1}
    before = deepcopy(state)
    assert handoff.spoken(state, "Передать Лии: Ключ", {}) == "handoff invalid"
    assert npc_items.observe(state, {"text": "Ты передала Лии Ключ."}, {}) == []
    assert state == before
    chosen = next(r for r in handoff.card(state, {})["recipients"] if r["name"] == "Лия")
    assert handoff.command(state, chosen["token"], ["Ключ"]).startswith("handoff ")
