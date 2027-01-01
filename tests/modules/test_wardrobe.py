"""Run the same wardrobe payloads as the character sheet and Mini App."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from modules.communications.local_web.game import GameMixin
from plugins.gm.plugin import GameMaster


@pytest.fixture
def closet(tmp_path):
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "closet.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    gm.gm_create("p", "Дом", "Find the pilot", "Iris")

    def read(hero=""):
        return web.game_state("p", hero)

    def act(action="cheat", **data):
        return web.game_act(
            {"party": "p", "revision": read()["revision"], "action": action, **data}
        )

    try:
        yield gm, read, act
    finally:
        gm.db.close()


def test_desktop_outfit_save_wear_undo(closet):
    gm, read, act = closet
    for item, slot in [("Coat", "body"), ("Boots", "feet"), ("Pendant", "neck")]:
        gm.gm_item("p", item, "Iris", slot=slot)
    act(key="outfits.save:Morning")
    gm.gm_item("p", "Jacket", "Iris", slot="body")
    before = read()
    closet = before["hero"]["wardrobe"]
    assert [x["name"] for x in closet["carried"]] == ["Coat"]
    look = closet["looks"]["items"][0]
    assert look["name"] == "Morning" and set(look["items"]) == {"Boots", "Coat"}
    reply = act(key="outfits.wear:Morning")
    after = read()
    assert after["gear"] == {"neck": "Pendant", "body": "Coat", "feet": "Boots"}
    assert after["bag"]["Jacket"] == 1 and after["bag"].get("Coat", 0) == 0
    assert after["revision"] == before["revision"] + 1 == reply["revision"]
    assert after["hero"]["wardrobe"]["looks"]["current"] == "Morning"
    assert "Morning" in after["last"]
    with pytest.raises(ValueError):
        act(key="outfits.wear:Morning", revision=before["revision"])
    gm.rewind("p", after["revision"])
    assert read()["gear"] == before["gear"] and read()["bag"] == before["bag"]


def test_closet_location_and_carry(closet):
    gm, read, act = closet
    act("edit", op="stash", name="Рубашка")
    info = read()["hero"]["wardrobe"]
    assert info["near"] and info["stash"][0]["slot"] == "верх"
    act("wear", item="Рубашка")
    assert read()["gear"]["верх"] == "Рубашка" and not read()["stash"]
    act("unwear", item="Рубашка")
    assert read()["stash"] == ["Рубашка"]
    act("move", place="Pier")
    away = read()
    assert not away["hero"]["wardrobe"]["near"]
    with pytest.raises(ValueError):
        act("wear", item="Рубашка")
    assert read()["revision"] == away["revision"]
    act("move", place="Дом")
    act("wardrobe", op="pack", value="Рубашка")
    act("move", place="Pier")
    act("wear", item="Рубашка")
    act("unwear", item="Рубашка")
    assert read()["bag"]["Рубашка"] == 1 and not read()["stash"]
    with pytest.raises(ValueError):
        act("wardrobe", op="store", value="Рубашка")
    act("move", place="Дом")
    act("wardrobe", op="store", value="Рубашка")
    assert read()["stash"] == ["Рубашка"] and not read()["bag"]["Рубашка"]


def test_seed_and_lock_are_per_hero(closet):
    gm, read, act = closet
    gm.gm_hero("p", "second", "Mira")
    for item in ("Рубашка", "Брюки", "Кроссовки", "Спортивная куртка"):
        act("edit", op="stash", name=item, hero="Mira")
    act(key="outfits.seed", hero="Mira")
    assert not read()["hero"]["wardrobe"]["looks"]["items"]
    looks = read("Mira")["hero"]["wardrobe"]["looks"]["items"]
    assert len(looks) >= 2
    gm.gm_item("p", "Seal", "Mira", slot="верх", cursed=True)
    before = read("Mira")
    with pytest.raises(ValueError):
        act("wardrobe", hero="Mira", op="wear", value=looks[0]["name"])
    assert read("Mira") == before
    with pytest.raises(ValueError):
        act("wardrobe", hero="Iris", op="wear", value=looks[0]["name"])


def test_named_outfit_in_chat(closet):
    gm, read, act = closet
    gm.gm_item("p", "Coat", "Iris", slot="body")
    act(key="outfits.save:Рабочая")
    gm.gm_item("p", "Jacket", "Iris", slot="body")
    assert not gm.local_command(read(), "Не переодеваюсь на работу")
    assert not gm.local_command(read(), "Она сказала: «Надеваю образ Рабочая»")
    assert not gm.local_command(read(), "Надеть образ Рабочая?")
    reply = json.loads(gm.play("p", "Переодеваюсь на работу", read()["revision"]))
    assert reply["gear"]["body"] == "Coat" and "Рабочая" in reply["last"]


@pytest.mark.parametrize(
    "locale,example",
    [
        ("ru", "Льняная рубашка"),
        ("en", "Linen shirt"),
        ("ja", "リネンシャツ"),
        ("zh", "亚麻衬衫"),
    ],
)
def test_world_and_questionnaire_supply_a_working_closet(closet, locale, example):
    gm, read, act = closet
    gm.ctx.cfg.locale = locale
    gm.setup(gm.ctx)
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    )
    web.gm_start({"party": "custom", "world": "Home", "story": "Ferry", "hero": "Iris"})
    gm.gm_party("table", title="Ferry")
    gm.gm_create(
        "table",
        player="P1",
        name="Mira",
        role="Pilot",
        strong="ум",
        weak="тело",
        backstory="Sailing",
    )
    for key in ("table", "custom"):
        before = web.game_state(key)
        w = before["hero"]["wardrobe"]
        assert len(w["stash"]) >= 50 and len(w["worn"]) >= 3
        assert example in {i["name"] for i in w["stash"]}
        assert all(i["slot"] != "прочее" for i in w["stash"])
        assert {i["season"] for i in w["stash"]} >= {"warm", "cold"}
        assert len(w["looks"]["items"]) >= 3
        assert w["looks"]["current"] == w["labels"]["daily"]
        owned = sorted([*before["stash"], *before["gear"].values()])
        for look in w["looks"]["items"]:
            if look["name"] == w["looks"]["current"]:
                continue
            web.game_act(
                {
                    "action": "cheat",
                    "key": "outfits.wear:" + look["name"],
                    "party": key,
                    "revision": before["revision"],
                }
            )
            before = web.game_state(key)
            assert sorted([*before["stash"], *before["gear"].values()]) == owned
            assert before["hero"]["wardrobe"]["looks"]["current"] == look["name"]


def test_one_piece_replaces_separates_and_blocking_is_atomic(closet):
    gm, read, act = closet
    gm.gm_item("p", "Shirt", "Iris", slot="верх")
    gm.gm_item("p", "Skirt", "Iris", slot="низ")
    gm.gm_item("p", "Amulet", "Iris", slot="neck")
    gm.gm_item("p", "Dress", "Iris", slot="платье")
    assert read()["gear"] == {"neck": "Amulet", "платье": "Dress"}
    assert read()["bag"]["Shirt"] == read()["bag"]["Skirt"] == 1
    gm.gm_item("p", "Seal", "Iris", slot="верх", cursed=True)
    before = read()
    with pytest.raises(ValueError):
        act("wear", item="Dress")
    assert before == read()


def test_missing_piece_does_not_partially_swap_a_set(closet):
    gm, read, act = closet
    gm.gm_item("p", "Shirt", "Iris", slot="верх")
    gm.gm_item("p", "Boots", "Iris", slot="обувь")
    act(key="outfits.save:Day")
    gm.gm_item("p", "Coat", "Iris", slot="верх")
    gm.gm_wear("p", "Iris", "Boots", False)
    gm.gm_item("p", "Boots", "Iris", drop_lowest=True)
    before = read()
    assert not before["hero"]["wardrobe"]["looks"]["items"][0]["available"]
    with pytest.raises(ValueError):
        act(key="outfits.wear:Day")
    assert before == read()


@pytest.mark.parametrize(
    "locale,expected",
    [
        ("en", "Hunger|Thirst|Fatigue|Toilet|Hygiene|Pain|Stress"),
        ("ru", "Голод|Жажда|Усталость|Туалет|Гигиена|Боль|Стресс"),
        ("zh", "饥饿|口渴|疲劳|如厕|卫生|疼痛|压力"),
        ("ja", "空腹|のどの渇き|疲労|トイレ|衛生|痛み|ストレス"),
    ],
)
def test_localized_needs_keep_original_keys(closet, locale, expected):
    gm, read, _ = closet
    before = read()
    gm.ctx.cfg.locale = locale
    gm.setup(gm.ctx)
    after = read()
    fields = after["hero"]["needs"]
    assert [row["label"] for row in fields] == expected.split("|")
    assert [row["name"] for row in fields] == before["edit"]["need_names"]
    assert [row["value"] for row in fields] == [
        row["value"] for row in before["hero"]["needs"]
    ]
    assert after["revision"] == before["revision"]


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_seasonal_outfit_moves_owned_layers_and_respects_locked_slots(closet, locale):
    gm, _, _ = closet
    gm.ctx.cfg.locale = locale
    gm.setup(gm.ctx)
    web = GameMixin()
    web.app = SimpleNamespace(registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)}))
    web.gm_start({"party": "ward", "world": "Home", "story": "Ferry", "hero": "Iris"})

    def read():
        return web.game_state("ward")

    def submit(action, **params):
        return web.game_act(dict(party="ward", revision=read()["revision"], action=action, **params))

    def wardrobe():
        return read()["hero"]["wardrobe"]

    submit("season_set", value="winter")
    assert any(x["op"] == "weather_wear" for x in wardrobe()["weather"]["actions"])
    original = {i["name"] for k in ("worn", "stash", "carried") for i in wardrobe()[k]}
    submit("wardrobe", op="weather_wear")
    coat = next(i["name"] for i in wardrobe()["worn"] if i["slot"] == "верхняя")
    submit("season_set", value="summer")
    assert coat in wardrobe()["weather"]["summary"]
    submit("wardrobe", op="weather_remove")
    after = wardrobe()
    assert coat in {x["name"] for x in after["stash"]}
    assert {i["name"] for k in ("worn", "stash", "carried") for i in after[k]} == original
    gm.gm_item("ward", "Winter coat", "Iris", slot="верхняя", cursed=True)
    before = read()
    with pytest.raises(ValueError):
        submit("wardrobe", op="weather_remove")
    assert read() == before


def test_weather_change_obeys_the_selected_heros_home(closet):
    gm, read, act = closet
    gm.gm_create("p", player="2", name="Mira")
    act("records", text="жильё: Iris|Дом|0|Кухня")
    act("records", text="жильё: Mira|Loft|0|Desk")
    act("season_set", value="winter")
    before = read("Mira")
    assert before["hero"]["wardrobe"]["stash"] or before["stash"]
    assert not before["hero"]["wardrobe"]["near"]
    with pytest.raises(ValueError):
        act("wardrobe", op="weather_wear", hero="Mira")
    assert read("Mira") == before
    act("move", place="Loft")
    assert read("Mira")["hero"]["wardrobe"]["near"]
    iris = read().get("gear", {})
    act("wardrobe", op="weather_wear", hero="Mira")
    assert "верхняя" in read("Mira")["gear"]
    assert read().get("gear", {}) == iris


def test_conflicting_title_does_not_replace_the_saved_outfit(closet):
    gm, read, act = closet
    gm.gm_item("p", "Jacket", "Iris", slot="body")
    act("wardrobe", op="save", value="Morning")
    gm.gm_item("p", "Coat", "Iris", slot="body")
    before = read()
    with pytest.raises(ValueError):
        act("wardrobe", op="save", value="morning")
    after = read()
    assert after["revision"] == before["revision"]
    assert after["hero"]["wardrobe"]["looks"] == before["hero"]["wardrobe"]["looks"]


def test_unsupported_outfit_operation_is_not_advertised_or_recorded(closet):
    _, read, act = closet
    before = read()
    operations = before["hero"]["wardrobe"]["operations"]
    assert {"save", "wear", "delete", "pack", "store", "seed"} == set(operations)
    with pytest.raises(ValueError):
        act(action="wardrobe", op="create", value="Morning", pieces="Coat")
    assert read()["revision"] == before["revision"]
