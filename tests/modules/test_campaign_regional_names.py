"""Give local surnames only to eligible contacts in settings that expect names."""

import pytest
from test_campaign_employment import act, opened, view


@pytest.mark.parametrize(
    "city,last",
    [
        ("Москва", "Соколова"),
        ("Лондон", "Уитакер"),
        ("Берлин", "Вебер"),
        ("Пекин", "Ван"),
        ("Токио", "Сато"),
        ("Сеул", "Ким"),
        ("Огайо", "Миллер"),
        ("Москва, у всех только имена", ""),
    ],
)
def test_names_depend_on_setting_not_ui_language(tmp_path, city, last):
    with opened(tmp_path, "en") as gm:
        gm.gm_create("bay", city, "Найти компас", "Iris", era="modern")
        for who in (
            "Мира",
            "Виктор",
            "Дмитрий",
            "Павел",
            "Nick_779",
            "Пёс",
            "Кот",
            "Незнакомец",
        ):
            gm.gm_npc("bay", who, who="знакомый")

        def names(h):
            return {
                n: v["details"]["полное_имя"]
                for n, v in h["npcs"].items()
                if v.get("details", {}).get("полное_имя")
            }

        assert not names(view(gm))
        initial = names(act(gm, "look"))
        assert len(initial) == (3 if last else 0)
        after = names(act(gm, "look"))
        if last:
            assert set(after) == {"Мира", "Виктор", "Дмитрий", "Павел"}
            assert after["Мира"] == (
                last + " Мира" if city in ("Сеул", "Пекин") else "Мира " + last
            )
        assert initial.items() <= after.items()
    with opened(tmp_path, "ja") as gm:
        assert names(act(gm, "look")) == after


@pytest.mark.parametrize(
    "world,era,premise,expected",
    [
        ("Moscow", "modern", "First names only", False),
        ("Москва", "fantasy", "У каждого есть фамилия", True),
        ("Москва", "fantasy", "Найти пропавшего героя", False),
        ("Москва", "modern", "Здесь живут только антро", False),
        ("東京", "modern", "姓なし", False),
        ("北京", "modern", "只有名字", False),
        ("Огайо", "modern", "В этом мире фамилий нет", False),
    ],
)
def test_idea_overrides_era(tmp_path, world, era, premise, expected):
    with opened(tmp_path, "ru") as gm:
        gm.gm_create("bay", world, premise, "Iris", era=era)
        gm.gm_npc("bay", "Мира")
        gm.gm_npc("bay", "Пушок", who="котёнок")
        gm.gm_npc("bay", "Анна", card="полное_имя: Анна Ветрова")
        h = act(gm, "look")
        assert bool(h["npcs"]["Мира"].get("details", {}).get("полное_имя")) == expected
        assert not h["npcs"]["Пушок"].get("details", {}).get("полное_имя")
        assert h["npcs"]["Анна"]["details"]["полное_имя"] == "Анна Ветрова"


@pytest.mark.parametrize(
    "city,first,mate,given",
    [
        ("Пекин", "Ван Лин", "Ли Вэй", "Лин"),
        ("Сеул", "Ким Минджи", "Пак Чон", "Минджи"),
    ],
)
def test_family_first_when_married(tmp_path, city, first, mate, given):
    from test_campaign_surnames import card, edit

    with opened(tmp_path, "ru") as gm:
        gm.gm_create("bay", city, "Найти компас", first, era="modern")
        gm.gm_npc("bay", mate)
        edit(gm, "romance", name=mate, status="брак")
        edit(gm, value="docs")
        assert card(gm)["choices"]["take"].endswith(mate.split()[0])
        assert edit(gm, value="take")["hero"] == mate.split()[0] + " " + given
        assert card(gm)["mismatch"]
        edit(gm, "romance", name=mate, status="расстались")
        assert edit(gm, value="restore")["hero"] == first


def test_family_first_contact_preserves_given_name(tmp_path):
    from test_campaign_surnames import edit

    with opened(tmp_path, "zh") as gm:
        gm.gm_create("bay", "北京", "Найти компас", "Ван Лин", era="modern")
        gm.gm_npc("bay", "Чэнь Вэй")
        edit(gm, "romance", name="Чэнь Вэй", status="брак")
        edit(gm, value="spouse")
        assert view(gm, "")["npcs"]["Чэнь Вэй"]["details"]["полное_имя"] == "Ван Вэй"


def test_individual_turn_and_card_priority(tmp_path):
    with opened(tmp_path, "en") as gm:
        gm.gm_create("bay", "Москва", "Найти компас", "Iris", era="modern")
        gm.panel_action("bay", 0, "hero_add", {"name": "Kai"})
        gm.gm_npc("bay", "Саша", who="брат подруги")
        gm.gm_npc("bay", "Мишель", who="владелица магазина")
        gm.gm_npc("bay", "Илья")
        second = act(gm, "look", "Kai")
        assert all(not row.get("details") for row in second["npcs"].values())
        h = act(gm, "look")
        who = h["npcs"]
        assert who["Мишель"]["details"]["полное_имя"].endswith("а")
        for key in ("Саша", "Илья"):
            assert not who[key]["details"]["полное_имя"].endswith("а")


def test_explicit_name_editor_follows_region(tmp_path):
    from test_campaign_surnames import edit

    with opened(tmp_path, "ja") as gm:
        gm.gm_create("bay", "首尔", "Find a guide", "Ким Минджи", era="modern")
        h = view(gm, "")
        data = gm.panel_view(h, h)["edit"]
        assert data["given_name"] == "Минджи" and data["family_name"] == "Ким"
        assert edit(gm, "rename", last="Пак")["hero"] == "Пак Минджи"
        assert edit(gm, "rename", first="Мира")["hero"] == "Пак Мира"
