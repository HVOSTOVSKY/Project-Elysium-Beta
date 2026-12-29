"""Verify wear over time, styling, laundry and per-hero isolation in saved campaigns."""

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
    return json.loads(gm.gm_state("port"))


def step(gm, action):
    revision = state(gm)["revision"]
    data = json.loads(gm.gm_act("port", action, revision))
    assert data.get("revision") == revision + 1, (action, data.get("error"))
    return data


def edit(gm, op, **data):
    gm.panel_action("port", state(gm)["revision"], "edit", {"op": op, **data})


def test_wear_face_boundary_retouch_and_portraits(gm):
    from plugins.gm import keyart

    edit(gm, "makeup", look="вечерний")
    edit(gm, "makeup", slot="веки", perm=1)
    step(gm, "wait 11")
    step(gm, "wait 59m")
    assert not state(gm).get("smudged")
    step(gm, "wait 1m")
    current = gm._read("port")
    assert current["smudged"] == ["губы"]
    assert "smudged" in json.loads(gm.gm_portrait("port"))["prompt"]
    assert "smudged" in keyart.describe("Iris", current)
    assert "smudged" in json.loads(gm.gm_story("port"))["appearance"]
    current = state(gm)
    assert "smudged" in str(gm.panel_view(current, current)["hero_details"]["state"])
    edit(gm, "makeup", look="дневной")
    assert not state(gm).get("smudged")
    assert step(gm, "wash")["cosmetics"] == {"веки": "графит"}


def test_wear_sleep_and_skill_are_personal(gm):
    gm.gm_hero("port", "two", "Kit")
    edit(gm, "makeup", look="дневной")
    edit(gm, "skill", name="макияж", value=10)
    edit(gm, "makeup", look="вечерний", hero="Kit")
    gm._resolve_turn("port", "rest 1", state(gm)["revision"], hero="Kit")
    assert state(gm)["heroes"]["Kit"]["smudged"] == ["губы", "веки"]
    assert not step(gm, "wait 12").get("smudged")
    assert step(gm, "wait 1")["smudged"] == ["губы", "щёки"]


def test_wear_polish_days_leave_shape_and_permanent_finish(gm):
    gm.panel_action("port", 0, "system_toggle", {"name": "needs"})
    gm.gm_hero("port", "two", "Kit")
    edit(gm, "nails", look="контрастный")
    edit(gm, "nails", look="нейтральный", hero="Kit")
    edit(gm, "nails", perm=1, hero="Kit")
    for day in range(1, 11):
        now = step(gm, "rest 24")
        assert bool(now.get("chipped")) == (5 <= day < 10)
    assert now["nail_style"] == {"форма": "квадрат"}
    assert now["heroes"]["Kit"]["nail_style"]["цвет"] == "прозрачный"


def test_wear_clothes_only_worn_at_midnight_and_laundry(gm):
    gm.gm_item("port", "Shirt", who="Iris", slot="top")
    gm.gm_item("port", "Boots", who="Iris", slot="shoes")
    gm.gm_wear("port", "Iris", "Boots", False)
    for _ in range(3):
        now = step(gm, "rest 24")
    assert now["damage_by_item"] == {"Shirt": {"wear": 21, "creased": True}}
    row = gm.wardrobe_view(now)["worn"][0]
    assert row["dirty"] and "creased" in row["warning"]
    gm.panel_action("port", now["revision"], "launder", {"value": "Shirt"})
    assert state(gm)["damage_by_item"] == {"Shirt": {"wear": 6}}
    with pytest.raises(ValueError):
        gm.panel_action("port", state(gm)["revision"], "launder", {"value": "Shirt"})


def test_wear_bedtime_cleanup_precedes_morning_style(gm):
    edit(gm, "sex", value="женщина")
    edit(gm, "era", value="современность")
    edit(gm, "habit_template", template="clean")
    edit(gm, "habit_template", template="makeup")
    edit(gm, "makeup", look="вечерний")
    edit(gm, "makeup", slot="веки", perm=1)
    after = step(gm, "rest 9")
    assert not after.get("smudged") and "smudged" not in after["last"]
    assert after["cosmetics"] == {"веки": "графит", "губы": "роза", "щёки": "персик"}
    assert not step(gm, "wait 11").get("smudged")
    assert step(gm, "wait 1")["smudged"] == ["губы", "щёки"]


def test_wear_gel_finish_editor_jump_and_rewind(gm):
    gm.panel_action("port", 0, "system_toggle", {"name": "needs"})
    edit(gm, "nails", look="контрастный")
    edit(gm, "nails", field="покрытие", value="Gel polish")
    assert state(gm)["nail_style"]["покрытие"] == "гель-лак"
    for _ in range(2):
        edit(gm, "time", value="+1 неделя")
    assert state(gm)["chipped"]
    edit(gm, "nails", field="форма", value="овал")
    assert state(gm)["chipped"]
    edit(gm, "time", value="+1 неделя")
    assert state(gm)["nail_style"] == {"форма": "овал"}
    gm.rewind("port", state(gm)["revision"])
    assert state(gm)["chipped"]
    edit(gm, "nails", field="цвет", value="коралл")
    assert not state(gm).get("chipped")


def test_wear_rain_outer_layers_dry_at_three_hours(gm, monkeypatch):
    from plugins.gm import weather

    monkeypatch.setattr(weather, "weather_of", lambda *_: "холодный дождь")
    for item, slot in [("Shirt", "top"), ("Coat", "outer"), ("Boots", "shoes")]:
        gm.gm_item("port", item, who="Iris", slot=slot)
    step(gm, "travel Home")
    flooded = step(gm, "travel Dock")
    assert set(flooded["damage_by_item"]) == {"Coat", "Boots"}
    with pytest.raises(ValueError):
        gm.panel_action("port", flooded["revision"], "launder", {"value": "Coat"})
    assert step(gm, "wait 179m")["damage_by_item"]["Boots"]["wet_until"]
    assert not step(gm, "wait 1m")["damage_by_item"].get("Boots", {}).get("wet_until")


def test_wear_retouch_single_slot_and_legacy_text(gm):
    edit(gm, "makeup", look="дневной")
    edit(gm, "text", field="makeup", value="Blue eyeliner")
    step(gm, "wait 11")
    edit(gm, "makeup", slot="губы", value="слива")
    assert step(gm, "wait 1")["smudged"] == ["щёки", "makeup"]
    assert "smudged" not in step(gm, "wait 1")["last"]
    assert "Blue eyeliner" in json.loads(gm.gm_portrait("port"))["prompt"]
    gm.panel_action("port", state(gm)["revision"], "fix", {"code": "unmakeup"})
    assert not state(gm).get("smudged") and not state(gm).get("face_minutes")


def test_wear_shared_names_parked_heroes_and_equipment(gm):
    gm.panel_action("port", 0, "system_toggle", {"name": "needs"})
    gm.gm_hero("port", "two", "Kit")
    gm.gm_item("port", "Shirt", who="Iris", slot="top")
    edit(gm, "item", name="Shirt", hero="Kit")
    gm.gm_wear("port", "Kit", "Shirt")
    gm.gm_item("port", "Sword", who="Iris", slot="weapon")
    step(gm, "rest 1")
    edit(gm, "time", value="+1 неделя")
    now = state(gm)
    assert now["damage_by_item"] == {"Shirt": {"wear": 49, "creased": True}}
    assert now["heroes"]["Kit"]["damage_by_item"] == {"Shirt": {"wear": 49}}
    gm.panel_action("port", now["revision"], "launder", {"value": "Shirt"})
    assert state(gm)["heroes"]["Kit"]["damage_by_item"]["Shirt"]["wear"] == 49
    gm.gm_wear("port", "Iris", "Shirt", False)
    for _ in range(2):
        edit(gm, "time", value="+1 неделя")
    now = state(gm)
    assert now["damage_by_item"]["Shirt"]["wear"] == 34
    assert now["heroes"]["Kit"]["damage_by_item"]["Shirt"]["wear"] == 100
    assert "Threadbare" in json.loads(gm.actor_state("port", "Kit"))["wear_status"][0]


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_stale_wardrobe_explains_refresh_and_never_replays(gm, locale):
    from ely.i18n import pack
    from modules.communications.local_web.game import GameMixin

    reader = GameMaster()
    reader.setup(SimpleNamespace(store=gm.ctx.store, cfg=SimpleNamespace(locale=locale)))
    web = GameMixin()
    web.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"gm": SimpleNamespace(instance=reader)})
    )
    gm.gm_item("port", "Shirt", "Iris", slot="top")
    step(gm, "rest 1")
    rev = state(gm)["revision"]
    step(gm, "look")
    old = state(gm)
    request = {"party": "port", "revision": rev, "action": "launder", "value": "Shirt"}
    with pytest.raises(ValueError) as problem:
        web.game_act(request)
    assert str(problem.value) == pack(locale)["workstation"]["gm_sheet_mismatch"]
    assert state(gm) == old
    web.game_act(dict(request, revision=old["revision"]))
    assert not state(gm).get("dirty")
    assert state(gm)["revision"] == old["revision"] + 1


def test_nail_finish_keeps_mobile_keys_and_native_labels(gm):
    from ely.i18n import LANGUAGES, pack
    from plugins.gm.wear import FINISHES

    def finish():
        current = state(gm)
        slots = gm.panel_view(current, current)["edit"]["beauty"]["nails"]
        return next(row for row in slots if row["key"] == "покрытие")

    row = finish()
    assert row["option_keys"] == list(FINISHES)
    assert not row["value_key"]
    edit(gm, "nails", field=row["key"], value="гель-лак")
    selected = finish()
    assert selected["value"] == "Gel polish"
    assert selected["value_key"] == "гель-лак"
    for lang in LANGUAGES:
        translated = pack(lang)["mini"]["style"]
        assert len({translated[key] for key in row["option_keys"]}) == len(FINISHES)
    assert pack("ja")["mini"]["style"][selected["value_key"]] == "ジェルネイル"
