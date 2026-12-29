"""Master forms use translated labels while action keys and saves stay stable."""

import json
import re
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster


@pytest.fixture(params=["en", "ru", "ja", "zh"])
def gm(tmp_path, request):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "game.db"), cfg=SimpleNamespace(locale=request.param)
        )
    )
    try:
        game.gm_create("port", "Port", "Cross the river", "Iris")
        yield game
    finally:
        game.db.close()


def view(gm, hero=""):
    state = json.loads(gm.actor_state("port", hero))
    return gm.panel_view(state, state)


def change(gm, action="edit", **data):
    return gm.panel_action("port", gm._read("port")["turn"], action, data)["result"]


def test_first_feature_removal_and_reversible_transformation(gm):
    edit = view(gm)["edit"]
    info = edit["race_info"]
    assert info["entries"] == [] and set(info["sign_labels"]) == set(info["all_entries"])
    assert {r["key"] for r in info["targets"]} == {
        r["key"] for r in edit["races"] if r["key"] != "human"
    }
    assert not info["can_revert"]
    change(gm, op="raceentry", value="крылья")
    change(gm, op="racefield", field="голос", value="Quiet")
    info = view(gm)["edit"]["race_info"]
    assert info["entries"] == ["крылья"]
    voice = next(f for f in info["fields"] if f["name"] == "голос")
    assert voice["own"] and voice["value"] == "Quiet"
    if gm.ctx.cfg.locale != "ru":
        assert not re.search("[а-яА-Я]", voice["label"] + info["sign_labels"]["крылья"])
    change(gm, op="racefield", field="голос", value="-")
    assert "голос" not in gm._read("port")["features"]
    change(gm, op="racetf", value="elf", pace="медленно")
    change(gm, op="racectl", value="+1")
    change(gm, op="racectl", value="пауза")
    info = view(gm)["edit"]["race_info"]
    elf = next(r["label"] for r in edit["races"] if r["key"] == "elf")
    assert info["tf"] == [f"{elf} · 1/3"] and info["paused"]
    change(gm, op="racectl", value="дальше")
    for _ in range(2):
        change(gm, op="racectl", value="+1")
    edit = view(gm)["edit"]
    assert edit["race"] == "elf" and edit["race_info"]["can_revert"]
    assert edit["race_info"]["lines"] == [elf]
    change(gm, op="racectl", value="прежнее")
    assert view(gm)["edit"]["race"] == "human"


def test_campaign_labels_keep_stable_era_population_and_style_ids(gm):
    panel = view(gm)
    assert set(panel["edit"]["era_labels"]) == set(panel["edit"]["eras"])
    change(gm, op="era", value="фэнтези")
    assert view(gm)["edit"]["era"] == "фэнтези"
    old = panel["party_life"]
    for choice in old["presets"]:
        assert change(gm, "conduct_preset", value=choice["key"]) == choice["label"]
    mode = change(gm, "party_mode")
    now = view(gm)["party_life"]
    assert now["mode_label"] == mode != old["mode_label"]
    assert gm._read("port")["party_mode"] == "компания"
    shown = [mode, *panel["edit"]["era_labels"].values()]
    for group in ("presets", "people_modes"):
        for option in now[group]:
            shown.extend([option["label"], option.get("about", "")])
    for group in now["conduct"]:
        shown.append(group["title"])
        shown.extend(item["label"] for item in group["items"])
    shown.append(change(gm, "conduct_toggle", value="quiet"))
    shown.append(change(gm, "conduct_reset"))
    if gm.ctx.cfg.locale != "ru":
        assert not re.search("[а-яА-Я]", " ".join(shown))


def test_mobile_edits_follow_hero_across_undo_and_keep_campaign_choices(gm):
    from ely.i18n import pack

    change(gm, "hero_add", name="Kai")
    labels = view(gm, "Kai")["edit"]["master_labels"]
    ui = pack(gm.ctx.cfg.locale)["workstation"]
    assert {"race", "era", "cast", "transform", "default_style"} <= set(labels)
    assert all(ui["gm_master_" + k] == v for k, v in labels.items())
    change(gm, hero="Kai", op="raceentry", value="крылья")
    change(gm, hero="Kai", op="racetf", value="elf", pace="медленно")
    change(gm, hero="Kai", op="racectl", value="+1")
    change(gm, hero="Kai", op="racectl", value="пауза")
    change(gm, "conduct_preset", hero="Kai", value="siege")
    kai, iris = view(gm, "Kai"), view(gm, "Iris")
    assert kai["edit"]["race_info"]["paused"]
    assert kai["edit"]["race_info"]["entries"] == ["крылья"]
    assert iris["edit"]["race_info"]["entries"] == []
    assert not iris["edit"]["race_info"]["tf"]
    assert kai["party_life"]["preset"] == iris["party_life"]["preset"] == "siege"
    change(gm, hero="Kai", op="racectl", value="вернуть")
    assert not view(gm, "Kai")["edit"]["race_info"]["tf"]
    gm.rewind("port", gm._read("port")["turn"])
    assert view(gm, "Kai")["edit"]["race_info"] == kai["edit"]["race_info"]


def test_currency_changes_future_quotes_without_refunding_spent_money(gm):
    before = json.loads(gm.gm_state("port"))
    e = view(gm)["edit"]
    assert "JPY" in e["fiats"] and "KRW" in e["fiats"] and not e["coins"]
    change(gm, op="currency", value="JPY")
    s = json.loads(gm.gm_state("port"))
    assert s["economy"]["unit"] == view(gm)["edit"]["currency"] == "JPY"
    assert s["coins"] == before["coins"]
    assert json.loads(gm.gm_act("port", "buy", s["revision"])).get("error")
    change(gm, op="era", value="фэнтези")
    assert view(gm)["edit"]["coins"] and not view(gm)["edit"]["fiats"]
    assert json.loads(gm.gm_state("port"))["economy"]["unit"] == "Cu"
    with pytest.raises(ValueError):
        change(gm, op="currency", value="USD")
    change(gm, op="era", value="будущее")
    assert view(gm)["edit"]["currency"] == "CR"
    change(gm, op="currency", value="₽")
    assert view(gm)["edit"]["currency"] == "RUB"
    with pytest.raises(ValueError):
        change(gm, op="currency", value="unknown")
    assert view(gm)["edit"]["currency"] == "RUB"


def test_legacy_era_names_use_the_same_clock_and_currency(gm):
    for era, unit in (("modern", "USD"), ("fantasy", "Cu"), ("未来", "CR"), ("old", "Cu"), ("現代", "USD")):
        change(gm, op="era", value=era)
        saved = json.loads(gm.gm_state("port"))
        assert saved["era"] == era
        assert saved["economy"]["era"] == view(gm)["edit"]["era"]
        assert saved["economy"]["unit"] == unit
    change(gm, op="currency", value="JPY")
    change(gm, op="era", value="现代")
    assert view(gm)["edit"]["currency"] == "JPY"


def test_hero_portrait_uses_the_same_visible_details_as_the_album(gm):
    from plugins.gm import keyart

    change(gm, op="race", value="elf")
    change(gm, op="raceentry", value="крылья")
    change(gm, op="racefield", field="глаза", value="amber")
    change(gm, op="racefield", field="голос", value="whispering")
    change(gm, "body_art", kind="tattoo", text="Compass rose")
    gm.gm_body("port", "Iris", parts="left arm: brass prosthesis; scent: juniper")
    gm.gm_form("port", "Iris", parts="ears: pointed")
    gm.gm_hero("port", "pilot", "Mira")
    gm.gm_look("port", "Mira", "Silver braid")
    before = gm._read("port")
    album = {}
    keyart.enqueue(album, before, "Iris")
    queued = album["queue"][0]
    direct = json.loads(gm.gm_portrait("port", "Iris"))
    bound = json.loads(gm.for_campaign("port").gm_portrait("Iris"))
    for frame in (direct, bound, queued):
        prompt = frame["prompt"]
        for cue in ("Iris", "elf", "wings", "amber", "Compass rose", "brass prosthesis", "pointed"):
            assert cue in prompt, prompt
        for cue in ("whispering", "juniper", "Silver braid", "Mira"):
            assert cue not in prompt
        assert (frame["width"], frame["height"]) == (832, 1472)
        assert "extra fingers" in frame["negative"]
    assert direct == bound and direct["prompt"] == queued["prompt"]
    assert gm._read("port") == before


def test_location_and_combat_snapshot_shows_only_present_figures(gm):
    from plugins.gm import keyart

    gm.gm_npc("port", "Ada", place="Port", notes="Hidden motive",
              card="appearance: Blue cloak; pose: holding a lantern; secret: Hidden gold; voice: husky")
    gm.gm_npc("port", "Bea", place="Inn", card="appearance: Green scarf")
    gm.gm_enemy("port", "Wolf", hp=8)
    gm.gm_enemy("port", "Raven", hp=3)
    gm.gm_combat("port", "Iris,Wolf")
    saved = gm._read("port")
    data = {}
    keyart.enqueue(data, saved)
    frame = data["queue"][0]
    assert "Wolf" in frame["prompt"] and "Raven" not in frame["prompt"]
    for word in ("Ada", "Blue cloak", "holding a lantern"):
        assert word in frame["prompt"], saved["npcs"]
    for word in ("Hidden", "husky", "Bea", "Green scarf"):
        assert word not in frame["prompt"]
    assert "weather:" in frame["prompt"]
    assert json.loads(gm.gm_portrait("port"))["prompt"] == frame["prompt"]
    solo = json.loads(gm.gm_portrait("port", "Iris"))["prompt"]
    assert "Ada" not in solo and "Wolf" not in solo
    gm.gm_npc("port", "Ada", place="Inn")
    assert "Blue cloak" not in json.loads(gm.gm_portrait("port"))["prompt"]
    assert "Blue cloak" in frame["prompt"]


def test_single_player_scenario_has_a_portrait_without_a_world_map(gm):
    gm.gm_start("ward", "Mira", "medic")
    for who in ("", "Mira"):
        frame = json.loads(gm.gm_portrait("ward", who))
        assert "Mira" in frame["prompt"] and "medic" in frame["prompt"]
        assert "rain" in frame["prompt"] and frame["height"] > frame["width"]
