import json
import random
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from plugins.gm import dice, rules
from plugins.gm.plugin import GameMaster


def play(game, action):
    return rules.resolve(game, action, random.Random(16))


def test_original_dice_and_death():
    assert dice.roll("2д6+1", die=lambda a, b: b).total == 13
    for text in ("21d6", "0d4", "d1", "d101", "2d0"):
        with pytest.raises(ValueError):
            dice.roll(text)
    assert dice.death_save(lambda a, b: b).stood
    assert dice.death_save(lambda a, b: a).died


def test_combat_survival_and_recovery():
    game = rules.start("Aria", "medic")
    game["bleed"] = 2
    game["hp"] = 19
    game["wounds"] = ["arm"]
    treated = play(game, "bandage")
    assert treated["bleed"] == 0 and game["bleed"] == 2
    admitted = play(treated, "hospital")
    assert admitted["hp"] > treated["hp"] and not admitted["wounds"]
    fight = play(admitted, "patrol")
    assert fight["enemy"]
    with pytest.raises(ValueError):
        play(fight, "hospital")
    for _ in range(12):
        if not fight["enemy"] or fight["ended"]:
            break
        fight = play(fight, "attack")
    assert not fight["enemy"] or fight["ended"]
    assert fight["hour"] > game["hour"] and fight["hunger"] > 0


def test_justice_dependence_and_factions():
    g = rules.start("Fox", "scout")
    g["heat"] = 85
    held = play(g, "rest")
    assert held["custody"]
    assert "steal" not in rules.actions(held)
    served = play(held, "serve")
    assert not served["custody"] and served["hour"] >= held["hour"] + 12
    g["heat"] = 0
    g["dependence"] = 80
    g["illness"] = 3
    g["coins"] = 100
    treated = play(g, "hospital")
    assert treated["dependence"] < g["dependence"] and not treated["illness"]
    ally = play(g, "aid")
    assert ally["factions"]["ward"] > g["factions"]["ward"]
    assert ally["reputation"] > g["reputation"]


def test_random_walk_can_only_take_legal_actions():
    visited = set()
    for seed in range(64):
        rng = random.Random(seed)
        state = rules.start("Rue", "guard")
        for _ in range(120):
            actions = rules.actions(state)
            if state["ended"]:
                assert not actions
                break
            assert actions
            move = rng.choice(actions)
            visited.add(move)
            old = state
            state = rules.resolve(state, move, rng)
            assert state["turn"] == old["turn"] + 1
            assert 0 <= state["hp"] <= state["max_hp"]
            assert all(v >= 0 for v in state["bag"].values()) and state["coins"] >= 0
    assert {
        "steal",
        "bandage",
        "guard",
        "hospital",
        "serve",
        "hunt",
        "talk",
        "aid",
    } <= visited


def open_game(tmp_path):
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=Store(tmp_path / "world.db")))
    return gm


def test_campaign_scope_restart_and_stale_turns(tmp_path):
    engine = open_game(tmp_path)
    g = json.loads(engine.gm_start("harbour", "Iris", "scout"))
    assert g["revision"] == 0
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda _: json.loads(engine.gm_act("harbour", "talk", 0)), range(2)
            )
        )
    assert sum(r.get("revision") == 1 for r in results) == 1
    assert sum(r.get("error") == "stale" for r in results) == 1
    assert json.loads(engine.gm_start("harbour", "Other", "medic"))["error"] == "exists"
    token = set_scope("guest")
    try:
        assert json.loads(engine.gm_state("harbour"))["error"] == "missing"
    finally:
        reset_scope(token)
        engine.db.close()
    again = open_game(tmp_path)
    try:
        state = json.loads(again.gm_state("harbour"))
        assert state["revision"] == 1 and state["name"] == "Iris"
        assert state["history"][-1]["action"] == "talk"
    finally:
        again.db.close()


def test_package_and_registry(tmp_path):
    from hashlib import sha256

    from ely.app import App
    from ely.install import install
    from ely.kernel import Config
    from tools.package_modules import package

    cfg = Config()
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "profile.db"
    cfg.plugins.dirs = [str(tmp_path / "plugins")]
    archive = package("gm", tmp_path)
    install(archive, sha256(archive.read_bytes()).hexdigest(), tmp_path)
    app = App(cfg)
    try:
        entry = app.registry.plugins["gm"]
        assert {"gm_start", "gm_state", "gm_act", "gm_create", "gm_list", "gm_story",
                "gm_attack", "gm_roll", "gm_npc", "gm_item", "gm_sheet"} <= set(entry.tools)
        assert set(entry.tools) == {key.split(":")[1] for key in entry.manifest.provides}
        assert json.loads(entry.instance.gm_start("port", "Zed", "guard"))["actions"]
    finally:
        app.close()


def test_endings_progression_and_three_rolls():
    assert len(dice.death_save().dice) == 3
    g = rules.start("Reed", "guard")
    for move in ("aid", "aid", "aid", "work", "work"):
        g = play(g, move)
    assert g["level"] == 2 and "break_siege" not in rules.actions(g)
    g["clues"] = 3
    fight = play(g, "break_siege")
    assert fight["enemy"]["kind"] == "captain"
    fight["enemy"]["hp"] = 1
    win = play(fight, "attack")
    assert win["ended"] == "liberated" and not rules.actions(win)
    g["factions"]["smugglers"] = 3
    assert play(g, "betray")["ended"] == "sold_out"


@pytest.mark.parametrize(
    "locale,word", [("ru", "Мара"), ("en", "Mara"), ("zh", "玛拉"), ("ja", "マーラ")]
)
def test_dialogue(tmp_path, locale, word):
    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "store.db"), cfg=SimpleNamespace(locale=locale)
        )
    )
    try:
        assert word in json.loads(gm.gm_start("ward", "Nell", "guard"))["dialogue"][0]
        assert json.loads(gm.gm_act("ward", "unlisted", 0))["error"] == "illegal"
        assert json.loads(gm.gm_state("ward"))["revision"] == 0
    finally:
        gm.db.close()


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_playable_localized_card(tmp_path, locale):
    from ely.conversation import campaign
    from ely.i18n import pack

    gm = GameMaster()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "card.db"), cfg=SimpleNamespace(locale=locale)
        )
    )
    try:
        labels = pack(locale)["game"]
        first = campaign(gm, "start port scout Iris", labels)
        assert "patrol" in first and "arrival" not in first
        fight = campaign(gm, "port patrol", labels)
        assert "attack" in fight and labels["ambush"] in fight
        assert labels["rescued"] in fight and labels["clues"] in fight
        if locale != "en":
            assert not any(
                word in fight for word in ("cutthroat", "deserter", "ambush")
            )
        assert campaign(gm, "port", labels) == fight
    finally:
        gm.db.close()
