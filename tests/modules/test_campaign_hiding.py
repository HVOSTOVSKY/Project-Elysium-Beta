"""Keep personal hiding places out of the public story until discovered."""

import json
import zlib
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, legacy, opened, view

from plugins.gm import housing
from tools.import_campaign import transfer


def migrate(tmp_path, *, hidden=None, searches=None, minute=720, place="Dock", include=True):
    home = {"место": "Dock", "вид": "своя", "класс": 1, "район": "глушь",
            "тайники": {"note": "Orange envelope"} if hidden is None else hidden}
    world = {"жильё": {"Iris": home, "Kai": {**home, "тайники": {}}},
             "обыски_жилья": {} if searches is None else searches}
    src = legacy(tmp_path, [], minute=minute, place=place, world=world)
    dest = tmp_path / "game.db"
    initial = src.read_bytes()
    kwargs = {"with_housing": True, "with_hiding_places": include}
    preview = transfer(src, dest, "p", "bay", **kwargs)
    assert not dest.exists() and "Orange envelope" not in str(preview)
    assert transfer(src, dest, "p", "bay", **kwargs, apply=True) == preview | {"applied": True}
    assert src.read_bytes() == initial
    return preview


def test_requires_separate_consent(tmp_path):
    (tmp_path / "empty").mkdir()
    src = legacy(tmp_path / "empty", [])
    with pytest.raises(ValueError):
        transfer(src, tmp_path / "game.db", "p", "bay", with_hiding_places=True)
    report = migrate(tmp_path, include=False)
    assert report["skipped_hiding_places"] == 1 and report["hiding_places"] == 0
    with opened(tmp_path) as gm:
        assert "Orange envelope" not in str(gm._read("bay"))


def test_home_notes_are_not_inventory_or_story(tmp_path):
    report = migrate(tmp_path)
    assert report["hiding_places"] == 1 and report["skipped_hiding_places"] == 0
    with opened(tmp_path) as gm:
        before = view(gm)
        assert before["hidden_count"] == 1 and view(gm, "Kai")["hidden_count"] == 0
        act(gm, "hidehome Orange envelope", reject=True)
        act(gm, "hidehome " + "a" * 121, reject=True)
        after = act(gm, "hidehome Brass compass")
        assert after["hidden_count"] == 2 and after["bag"] == before["bag"]
        assert before["simulation"]["minutes"] == after["simulation"]["minutes"]
        for item in ("Orange envelope", "Brass compass"):
            assert all(item not in str(x) for x in [
                after, gm.gm_state("bay"), gm.gm_story("bay"), view(gm, "Kai"),
                gm.panel_view(after, after), gm.gm_recall("bay"),
            ])
        act(gm, "leavehome")
        assert "Brass compass" not in str(gm._read("bay"))
        gm.rewind("bay", view(gm)["revision"])
        assert view(gm)["hidden_count"] == 2


@pytest.mark.parametrize("grade", range(1, 6))
@pytest.mark.parametrize("district", list(housing.DISTRICTS))
def test_original_risk(district, grade):
    danger = housing.DISTRICTS[district][2]
    for home in [{"district": district, "grade": grade},
                 {"district": district, "class": housing.CLASSES[grade-1][0]}]:
        assert housing.search_risk(home, 0) == 0
        assert housing.search_risk(home, 1) == max(10, min(90, 30 + danger*20 - grade*8))


@pytest.mark.parametrize("minute", (720, 721, 722, 723, 724))
def test_search_roll_once_per_hero_place_minute_across_restart(tmp_path, minute):
    migrate(tmp_path, minute=minute, hidden={"a": "Zinc token", "b": "Orange envelope"})
    seed = zlib.crc32(f"bay:Iris:Dock:{minute}".encode())
    items = ["Orange envelope", "Zinc token"]
    with opened(tmp_path) as gm:
        result = act(gm, "searchhome")
        assert result["hidden_count"] == 2
        found = [item for item in items if item in result["last"]]
        assert found == ([items[seed // 100 % 2]] if seed % 100 < 82 else [])
        assert "searchhome" not in result["actions"]
        assert "searchhome" in view(gm, "Kai")["actions"]
    with opened(tmp_path) as gm:
        act(gm, "searchhome", reject=True)
        gm.rewind("bay", view(gm)["revision"])
        assert act(gm, "searchhome")["last"] == result["last"]
        act(gm, "wait 1m")
        act(gm, "searchhome")


def test_saved_search_and_away_rules(tmp_path):
    migrate(tmp_path, searches={"Iris": ["Dock", 720]})
    with opened(tmp_path) as gm:
        act(gm, "searchhome", reject=True)
        act(gm, "searchhome", "Kai")
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "law"})
        act(gm, "wait 1m")
        act(gm, "searchhome", reject=True)
        act(gm, "hidehome Map")
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "housing"})
        act(gm, "hidehome Card", reject=True)


def test_away_cannot_search(tmp_path):
    migrate(tmp_path, place="Hill")
    with opened(tmp_path) as gm:
        act(gm, "hidehome Ledger")
        act(gm, "searchhome", reject=True)


@pytest.mark.parametrize("bad", [{"a": ""}, {"x": "one\ntwo"}, {"a": "x", "b": "x"},
                                 {"x": "x"*121}, {"a": 3}, {"a": None}])
def test_bad_notes_do_not_create_profile(tmp_path, bad):
    with pytest.raises(ValueError):
        migrate(tmp_path, hidden=bad)
    assert not (tmp_path / "game.db").exists()


@pytest.mark.parametrize("prose,observed", [
    ("The guards searched your home.", True), ("Стража обыскала ваш дом.", True),
    ("衛兵があなたの家を捜索した。", True), ("警卫搜查了你的房子。", True),
    ("The guards searched your home?", False), ("Стража не обыскала ваш дом.", False),
    ("The guards searched Jo's house.", False), ("“The guards searched your home.”", False),
    ("You arrive.\nChoices:\n- The guards searched your home.", False),
])
def test_confirmed_search_belongs_to_actor(tmp_path, prose, observed):
    migrate(tmp_path)
    with opened(tmp_path) as gm:
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": prose})
        result = json.loads(gm._resolve_turn("bay", "look", view(gm)["revision"],
                                            hero="Kai", player_text="I look around."))
        assert ("searchhome" not in view(gm, "Kai")["actions"]) == observed
        assert "searchhome" in view(gm)["actions"]
        if observed:
            assert gm.lines["residence"]["no_hides"] in result["narration"]
        assert "Orange envelope" not in str(result)


@pytest.mark.parametrize("locale", ["ru", "ja", "en", "zh"])
def test_home_events_depend_on_risk_lease_and_hiding_places(tmp_path, locale):
    import random

    from plugins.gm.campaigns import Party

    migrate(tmp_path)
    with opened(tmp_path, locale) as gm:
        s = gm._read("bay")
        party = Party(s)
        labels = gm.lines["residence"]
        all_events = labels["events"]
        assert len(all_events) == 8
        assert housing.event_pool(s["home"], labels, True) == [e for i,e in enumerate(all_events) if i != 3]
        assert housing.event_pool({"district": "центр", "weekly": 50}, labels, False) == [
            all_events[i] for i in [0, 1, 3, 4, 5]
        ]
        s["heroes"].clear()
        rng = random.Random(zlib.crc32(b"bay:" + "жильё".encode() + b":Iris:720"))
        minute = 720 + rng.randint(360, 720)
        expected = rng.choice(housing.event_pool(s["home"], labels, True))
        s["hour"], s["minute"] = divmod(minute-1, 60)
        assert not list(housing.events(party, 720, labels))
        s["hour"], s["minute"] = divmod(minute, 60)
        assert list(housing.events(party, minute-1, labels)) == ["Iris · " + expected]
        assert not list(housing.events(party, minute-1, labels))


@pytest.mark.parametrize("lang,hide,search", [
    ("en","Hide at home: Blue folder","Search home"), ("ru","Тайник: Blue folder","Обыск дома"),
    ("zh","藏在家里：Blue folder","搜查住所"), ("ja","家に隠す：Blue folder","家宅捜索"),
])
def test_spoken_hiding_does_not_reveal_player_text(tmp_path, lang, hide, search):
    migrate(tmp_path)
    with opened(tmp_path, lang) as gm:
        gm.ctx.llm = None
        first = json.loads(gm.play("bay", hide, view(gm)["revision"]))
        assert "Blue folder" not in str(first) and "Blue folder" not in gm.gm_story("bay")
        assert first["hidden_count"] == 2
        second = json.loads(gm.play("bay", search, first["revision"]))
        assert second["hidden_count"] == 2 and "searchhome" not in second["actions"]
