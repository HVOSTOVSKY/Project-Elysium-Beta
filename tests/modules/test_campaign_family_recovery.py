"""Round trips between narration, history review, relationships and the family sheet."""

import pytest
from test_campaign_employment import opened, view
from test_campaign_kinship import edit, sample, setup
from test_campaign_payers import records
from test_campaign_scene_inventory import scene

from tools.import_campaign import transfer


@pytest.mark.parametrize(
    "line,who,role,basis",
    [
        ("Мира стала её приёмной дочерью.", "Мира", "adoptive_daughter", "adoptive"),
        ("Её приёмный сын Коля вырос.", "Коля", "adoptive_son", "adoptive"),
        (
            "Я удочерила Миру и вырастила как родную.",
            "Мира",
            "adoptive_daughter",
            "adoptive",
        ),
        ("Анна удочерила тебя еще ребенком.", "Анна", "adoptive_mother", "adoptive"),
        ("Олег усыновил тебя.", "Олег", "adoptive_father", "adoptive"),
        ("Мира была ей как дочь.", "Мира", "daughter", "chosen"),
        ("Ты стала матерью для Миры.", "Мира", "daughter", "chosen"),
        ("Мира — её падчерица.", "Мира", "stepdaughter", "legal"),
        ("Её мать Оксана была строга.", "Оксана", "mother", "blood"),
        ("Ты усыновил Колю.", "Коля", "adoptive_son", "adoptive"),
        ("Ты удочерила Софию.", "София", "adoptive_daughter", "adoptive"),
        ("Ты усыновила Игоря.", "Игорь", "adoptive_son", "adoptive"),
        ("Your adoptive mother Anna returned.", "Anna", "adoptive_mother", "adoptive"),
        ("Ада — твоя жена.", "Ада", "wife", "legal"),
    ],
)
def test_inflection(tmp_path, line, who, role, basis):
    setup(tmp_path)
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", who, place="Dock")
        gm.gm_mode("bay", "narrated")
        scene(gm, line)
        h = view(gm, "Kai")
        row = h["kinship"][who]
        assert (row["role"], row["basis"]) == (role, basis)
        assert not view(gm).get("kinship")
        if role == "wife":
            assert h["relations"][who] == "брак"


@pytest.mark.parametrize(
    "line",
    [
        "Ты удочерила Миру.",
        "«Я удочерила Миру!»",
        "Ты не удочерила Миру.",
        "Я хотела удочерить Миру.",
        "Анна стала матерью для Миры.",
        "Анна удочерила Миру.",
        "Анна удочерила её.",
        "Мира была ей не дочерью, а помощницей.",
        "Мира стала её приёмной дочерью?",
        "Твоя мать Мирабель вошла.",
        "Iris удочерила Миру.",
        "Iris сказала, что её мать Мира здесь.",
        "Ты удочерила Миру или Анну.",
        "Она думала, что Олег — твой отец.",
    ],
)
def test_ambiguous_roles_and_non_events(tmp_path, line):
    setup(tmp_path)
    with opened(tmp_path, "ru") as gm:
        for name in ("Мира", "Мир", "Анна", "Олег"):
            gm.gm_npc("bay", name)
        gm.gm_mode("bay", "narrated")
        scene(gm, line)
        assert not view(gm, "Kai").get("kinship")


def test_declined_names_and_heroes(tmp_path):
    setup(tmp_path)
    with opened(tmp_path, "ru") as gm:
        for who in ("Мира", "Игорь"):
            gm.gm_npc("bay", who)
        edit(gm, name="Мира")
        edit(gm, name="Игорь", value="father")
        gm.gm_mode("bay", "narrated")
        scene(gm, "Ты обняла Миру. Ты накричала на Игоря.")
        relatives = view(gm, "Kai")["kinship"]
        assert relatives["Мира"]["warmth"] == 43 and relatives["Игорь"]["tension"] == 4
        scene(gm, "Ты обняла Миру и Игоря. Ты утешила Миру вместе с Iris.")
        assert view(gm, "Kai")["kinship"] == relatives


def change(gm, status, **options):
    return gm.panel_action(
        "bay",
        view(gm)["revision"],
        "edit",
        dict(op="romance", name="Ada", hero="Kai", status=status, **options),
    )


def test_family_and_relationships_stay_consistent(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        edit(gm, value="wife", kind="legal")
        assert view(gm, "Kai")["relations"] == {"Ada": "брак"}
        change(gm, "брак")
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "wife"
        change(gm, "расстались")
        assert not view(gm, "Kai")["kinship"]
        change(gm, "брак", spouse="husband")
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "husband"
        edit(gm, value="remove", kind="")
        assert view(gm, "Kai")["relations"]["Ada"] == "расстались"
        change(gm, "брак")
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "spouse"
        assert not view(gm).get("relations")
    with opened(tmp_path) as gm:
        change(gm, "")
        assert not view(gm, "Kai")["kinship"]
        edit(gm)
        before = gm._read("bay")
        with pytest.raises(ValueError):
            change(gm, "брак")
        assert before == gm._read("bay")


def test_drop_relative_does_not_recreate_marriage(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Ada")
        change(gm, "брак")
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "npc", "name": "Ada", "delete": 1},
        )
        gm.gm_npc("bay", "Ada")
        h = view(gm, "Kai")
        assert not h.get("relations") and not h.get("kinship")


@pytest.mark.parametrize("enabled", [False, True])
def test_legacy_marriage_status_only(tmp_path, enabled):
    src = sample(
        tmp_path,
        world={"любовь": {"Kai": {"Bo": {"статус": "брак", "как": "Private"}}}},
    )
    transfer(src, tmp_path / "game.db", "p", "bay", with_family=enabled, apply=True)
    with opened(tmp_path) as gm:
        assert "Private" not in str(gm._read("bay"))
        h = view(gm, "Kai")
        assert ("Bo" in h.get("kinship", {})) == enabled
        if enabled:
            assert h["relations"]["Bo"] == "брак"


def review(gm, who="Kai"):
    s = view(gm, who)
    return gm.panel_view(s, s)["edit"]["history_analysis"]


def sync(gm, who="Kai", step="family"):
    return gm.panel_action(
        "bay", view(gm)["revision"], "history_sync", {"hero": who, "step": step}
    )["history_sync"]


@pytest.mark.parametrize(
    "lang,text,role",
    [
        ("ru", "Мира стала приёмной дочерью Kai.", "adoptive_daughter"),
        ("en", "Мира is Kai's adopted daughter.", "adoptive_daughter"),
        ("ja", "МираはKaiの養女です。", "adoptive_daughter"),
        ("zh", "Мира是Kai的养女。", "adoptive_daughter"),
    ],
)
def test_history_review_matches_one_hero(tmp_path, lang, text, role):
    setup(tmp_path)
    with opened(tmp_path, lang) as gm:
        gm.gm_npc("bay", "Мира")
        records(gm, "chronicle: " + text + "\nfact: " + text)
        old = gm._read("bay")
        assert not review(gm, "Iris").get("family_candidates")
        (item,) = review(gm)["family_candidates"]
        assert item["role"] == role and item["safe"] and "Мира" in item["text"]
        assert gm._read("bay") == old
        assert sync(gm, step="habits")["family_added"] == 0
        assert sync(gm)["family_added"] == 1
        assert view(gm, "Kai")["kinship"]["Мира"]["basis"] == "adoptive"
        assert not view(gm).get("kinship")
    with opened(tmp_path, lang) as gm:
        assert not review(gm)["family_candidates"]
        assert sync(gm, step="")["family_added"] == 0
        edit(gm, name="Мира", value="remove", kind="")
        assert not review(gm)["family_candidates"]


def test_conflicting_secret_and_disputed_records(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        for who in ("Ada", "Bo", "Ben"):
            gm.gm_npc("bay", who)
        records(
            gm,
            "chronicle: тайно | Ada is Kai's mother.\nfact: Bo is Kai's father.\nfact: Ben is Kai's father.\nfact: Ben is Kai's brother.\nchronicle: Ada is your sister.",
        )
        gm.panel_action("bay", view(gm)["revision"], "canon_dispute", {"id": 1})
        (entry,) = review(gm)["family_candidates"]
        assert entry["name"] == "Ben" and not entry["safe"]
        assert sync(gm, step="")["family_added"] == 0
        assert not view(gm, "Kai").get("kinship")


def test_restore_legacy_one_sided_links_without_rewriting_database(tmp_path):
    import json

    setup(tmp_path)
    with opened(tmp_path) as gm:
        for name in ("Ada", "Bo"):
            gm.gm_npc("bay", name)
        data = gm._read("bay")
        data["heroes"]["Kai"]["relations"] = {"Ada": "брак"}
        data["kinship"] = {
            "Bo": {
                "role": "husband",
                "basis": "legal",
                "mutual": False,
                "warmth": 81,
                "tension": 7,
            }
        }
        original = json.dumps(data)
        gm.db.execute(
            "UPDATE gm_campaign SET world=? WHERE campaign='bay'", (original,)
        )
        assert view(gm)["relations"] == {"Bo": "брак"}
        assert view(gm, "Kai")["kinship"]["Ada"]["role"] == "spouse"
        assert gm._read_snapshot("bay")[0] == original
        records(gm, "Семья Iris: сброс")
        assert view(gm)["relations"]["Bo"] == "расстались"
        assert view(gm, "Kai")["relations"]["Ada"] == "брак"


def test_absent_owner_and_conflicting_adoption_do_not_create_links(tmp_path):
    setup(tmp_path)
    with opened(tmp_path) as gm:
        gm.gm_npc("bay", "Мира")
        gm.gm_npc("bay", "Анна")
        gm.gm_mode("bay", "narrated")
        scene(gm, "Мира — мать. Анна удочерила Миру.")
        assert not view(gm, "Kai").get("kinship")
        assert not review(gm)["family_candidates"]
        records(
            gm,
            "chronicle: secret | Мира стала приёмной дочерью Kai.\nchronicle: secret | На пристани. Анна стала приёмной дочерью Kai.",
        )
        assert not review(gm)["family_candidates"]
