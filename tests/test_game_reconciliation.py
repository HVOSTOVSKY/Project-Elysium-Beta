"""Exercise a packaged game backend with real campaign state and separate players."""

import json
from contextlib import closing

import pytest
from test_game_album import act, client, start
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, set_scope


@pytest.fixture()
def web(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        yield start(app)


def review(web, hero=""):
    return web.game_state("port", hero)["edit"]["history_analysis"]


def test_meters_per_hero_and_partial_reconciliation(web):
    act(web, "hero_add", name="Kai")
    act(web, "edit", op="scale", hero="Jo", name="Focus", value=91)
    act(
        web,
        "records",
        text="chronicle: scale Jo: focus 4; trust 9; fear +8\n"
        "chronicle: scale Jo: Trust 15; fatigue -3; fever 300\n"
        "fact: шкала Kai: лоск 32; опыт +2\n"
        "fact: Наставник обучил Kai фехтованию.\n"
        "fact: Jo learned a new recipe.\n"
        "fact: Мастер обучил фехтованию.\n"
        "fact: Jo не учил иностранный язык.",
    )
    prev = web.game_state("port")
    assert review(web)["recoverable_scales"] == {"trust": 15, "fever": 100}
    assert review(web, "Kai")["recoverable_scales"] == {"лоск": 32}
    assert len(review(web)["reports"]) == 2
    assert web.game_state("port") == prev
    r = act(web, "history_sync", step="scales", hero="Kai")["history_sync"]
    assert r["scales_added"] == 3 and r["habits_added"] == 0
    assert web.game_state("port")["hero"]["scales"] == {
        "Focus": 91,
        "trust": 15,
        "fever": 100,
    }
    assert web.game_state("port", "Kai")["hero"]["scales"] == {"лоск": 32}
    assert not web.game_state("port")["edit"]["habits"]
    assert act(web, "history_sync")["history_sync"]["habits_added"] == 2
    for hero, text in (("Jo", "рецепт"), ("Kai", "боевые")):
        (habit,) = web.game_state("port", hero)["edit"]["habits"]
        assert not habit["on"] and text in habit["what"]
    assert not review(web)["pending"]
    act(web, "edit", hero="Kai", op="habit", index=0)
    assert act(web, "history_sync")["history_sync"]["habits_added"] == 0
    assert web.game_state("port", "Kai")["edit"]["habits"][0]["on"]
    assert not web.game_state("port")["edit"]["habits"][0]["on"]


def test_ambiguous_or_disputed_evidence_does_not_become_a_routine(web):
    act(
        web,
        "records",
        text="факт: Наставник обучил Jo этикету.\n"
        "факт: Может быть, Jo научился готовить?\n"
        "факт: Каждый вечер перед сном Jo проверяет снаряжение.\n"
        "факт: Jo хочет научиться фехтованию.\n"
        "факт: Jo did not learn a new recipe.",
    )
    act(web, "canon_dispute", id=1)
    report = review(web)
    assert report["habit_candidates"] and not any(
        x["safe"] for x in report["habit_candidates"]
    )
    assert act(web, "history_sync")["history_sync"]["habits_added"] == 0
    with pytest.raises(ValueError):
        act(web, "history_sync", step="unknown")


@pytest.mark.parametrize(
    ("lang", "line", "skill"),
    [
        ("ru", "шкала Jo: ловкость 42. Наставница обучила Jo этикету.", "ловкость"),
        ("en", "scale Jo: focus 42. Jo learned a new recipe.", "focus"),
        ("ja", "メーター Jo：集中力 42。Joは剣術を学んだ。", "集中力"),
        ("zh", "量表 Jo：专注 42。Jo学会了剑术。", "专注"),
    ],
)
def test_reopen_and_undo_reconciliation(tmp_path, monkeypatch, lang, line, skill):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = start(app)
        act(web, "records", text="fact: " + line)
        assert review(web)["recoverable_scales"] == {skill: 42}
        assert act(web, "history_sync")["history_sync"]["habits_added"] == 1
    with closing(App(cfg)) as app:
        web = client(app)
        assert not review(web)["pending"]
        assert web.game_state("port")["hero"]["scales"] == {skill: 42}
        act(web, "turn_undo")
        assert review(web)["pending"] and not web.game_state("port")["hero"]["scales"]


def test_theme_offer_requires_matching_answer_and_dismissal_survives_reload(web):
    assert "theme_offer" not in web.game_state("port")
    act(web, "records", text="факт: Началась осада крепости.")
    before = web.game_state("port")
    assert before["theme_offer"]["key"] == "siege"
    assert web.game_history("port")["theme_offer"] == before["theme_offer"]
    assert not before["party_life"]["themes"]
    for data in ({"yes": 5}, {"yes": True}, {"yes": 1, "value": "storm"}):
        with pytest.raises(ValueError):
            act(web, "theme_offer", **data)
    assert before == web.game_state("port")
    act(web, "theme_offer", value="siege", yes=0)
    act(web, "look")
    assert "theme_offer" not in web.game_state("port")
    assert not web.game_state("port")["party_life"]["themes"]
    act(web, "theme_toggle", value="siege")
    assert web.game_state("port")["themes"] == ["siege"]
    act(web, "theme_toggle", value="siege")
    assert "theme_offer" not in web.game_state("port")


def test_acceptance_changes_direction_only_for_this_campaign(web):
    gm = web._gm()
    gm.gm_create("isle", "Island", "An expedition to the north", "Ivy")
    assert web.game_state("isle")["theme_offer"]["key"] == "expedition"
    web.game_act(
        {
            "party": "isle",
            "action": "theme_offer",
            "yes": 1,
            "value": "expedition",
            "revision": 0,
        }
    )
    assert json.loads(gm.gm_story("isle"))["direction"]["themes"] == ["Экспедиция"]
    assert "theme_offer" not in web.game_state("isle")
    assert web.game_state("port")["party_life"]["themes"] == []
    token = set_scope("elsewhere")
    try:
        gm.gm_create(
            "isle", "Island", "No expedition. Без магии. 魔法はない。没有魔法。", "Ivy"
        )
        assert "theme_offer" not in web.game_state("isle")
        assert web.game_state("isle")["party_life"]["themes"] == []
    finally:
        reset_scope(token)


def test_newer_chronicle_wins_and_facts_have_a_subject(web):
    gm = web._gm()
    act(web, "hero_add", name="Kai")
    gm.gm_note("port", "Изучил рецепт супа", "Kai")
    act(web, "records", text="fact: scale Jo: Focus 4")
    act(web, "records", text="chronicle: scale Jo: Focus 71")
    act(web, "records", text="chronicle: scale Jo: Focus +2; Frost 2.5")
    assert review(web)["recoverable_scales"] == {"focus": 71}
    assert not review(web)["habit_candidates"]
    assert review(web, "Kai")["habit_candidates"][0]["training"] == "cooking"


def test_only_current_training_can_be_recovered(web):
    act(
        web,
        "records",
        text="fact: Jo taught the apprentice a recipe.\nfact: The pilot learned fencing.",
    )
    assert not review(web)["pending"]
    act(web, "records", text="fact: Jo learned fencing.")
    act(web, "history_sync", step="habits")
    act(web, "edit", op="habit", index=0, delete=1)
    assert not review(web)["pending"]
    assert act(web, "history_sync")["history_sync"]["habits_added"] == 0


def test_answer_does_not_erase_narrator_choices(web, monkeypatch):
    gm = web._gm()
    monkeypatch.setattr(
        web.app.llm,
        "chat_json",
        lambda *a, **k: {
            "narration": "A storm hits the shore. Jo learned fencing.",
            "choices": ["wait 15 min", "Look for the pilot"],
        },
    )
    gm.gm_mode("port", "narrated")
    act(web, "wait 15m")
    first = web.game_state("port")
    assert first["theme_offer"]["key"] == "storm"
    act(web, "theme_offer", value="storm", yes=1)
    act(web, "history_sync")
    after = web.game_state("port")
    assert (
        after["choices"] == first["choices"]
        and after["narration"] == first["narration"]
    )
    assert after["edit"]["habits"][0]["training"] == "combat"
    assert "theme_offer" not in after
    assert "error" not in json.loads(
        gm.choose("port", "wait 15 min", after["revision"])
    )


def test_review_localized_names_and_all_public_topics(web):
    gm = web._gm()
    from plugins.gm import guidance, topic

    assert set(topic._PATTERNS) == set(guidance.THEMES) == set(gm.lines["topics"])
    for lang, label in (
        ("ru", "Магия"),
        ("en", "Magic"),
        ("ja", "魔法"),
        ("zh", "魔法"),
    ):
        from ely.i18n import pack

        data = {"mode": "open", "world": label}
        assert topic.pending(data) == "magic"
        assert pack(lang)["mini"]["gm_themes"]["magic"] == label


@pytest.mark.parametrize(
    "lang,when,events,health",
    [
        ("en", "Before sleep", ("Habit added", "Habit disabled", "Habit enabled", "Habit removed"), "Health"),
        ("ru", "Перед сном", ("Привычка добавлена", "Привычка отключена", "Привычка включена", "Привычка удалена"), "Здоровье"),
        ("ja", "就寝前", ("習慣を追加しました", "習慣を無効にしました", "習慣を有効にしました", "習慣を削除しました"), "体力"),
        ("zh", "睡前", ("已添加习惯", "已停用习惯", "已启用习惯", "已删除习惯"), "生命值"),
    ],
)
def test_master_receipts_survive_restart(tmp_path, monkeypatch, lang, when, events, health):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = start(app)
        act(web, "hero_add", name="Kai", hp=12)
        for status, data in zip(events, [
            {"add": 1, "when": "перед сном", "what": "Lock door"},
            {"index": 0}, {"index": 0}, {"index": 0, "delete": 1},
        ], strict=True):
            result = act(web, "edit", hero="Kai", op="habit", **data)
            expected = f"Kai · {status} · {when} · Lock door"
            assert result["result"] == expected
            assert web.game_state("port")["history"][-1]["text"] == expected
        assert not web.game_state("port", "Kai")["edit"]["habits"]
        result = act(web, "edit", hero="Kai", op="hp", value=8)
        assert result["result"] == f"Kai · {health} · 8/12"
    with closing(App(cfg)) as app:
        state = client(app).game_state("port", "Kai")
        assert state["history"][-1]["text"] == result["result"]
        assert state["hero"]["hp"] == 8
        assert state["edit"]["habit_triggers"][1] == {"value": "перед сном", "label": when}


def test_nonfunctional_habit_cannot_enter_history(web):
    before = web.game_state("port")
    with pytest.raises(ValueError):
        act(web, "edit", op="habit", when="no such trigger", what="Lock door", add=1)
    assert web.game_state("port") == before


def test_habit_trigger_survives_a_language_change_and_rewind(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = "ja"
    with closing(App(cfg)) as app:
        web = start(app)
        before = web.game_state("port")
        triggers = before["edit"]["habit_triggers"]
        assert len({t["value"] for t in triggers}) == 6
        sleep = next(t["value"] for t in triggers if t["label"] == "就寝前")
        act(web, "edit", op="habit", add=1, when=sleep, what="Lock door")
    cfg.locale = "zh"
    with closing(App(cfg)) as app:
        web = client(app)
        state = web.game_state("port")
        (habit,) = state["edit"]["habits"]
        assert habit["when_label"] == "睡前" and habit["when"] == sleep
        act(web, "sleep", hours=7)
        assert "Lock door" in web.game_state("port")["last"]
        act(web, "turn_undo")
        act(web, "edit", op="habit", index=0)
        act(web, "sleep", hours=7)
        assert "Lock door" not in web.game_state("port")["last"]


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_new_game_offers_live_rules_before_any_party_exists(tmp_path, monkeypatch, locale):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    cfg.locale = locale
    with closing(App(cfg)) as app:
        web = client(app)
        directory = web.game_parties()
        assert directory["parties"] == []
        setup = directory["setup"]
        topics = {it["key"]: it["label"] for g in directory["themes"] for it in g["items"]}
        from ely.i18n import pack

        mini = web.telegram_g_parties({"user": {"id": 72}}, {})["setup"]
        assert mini == setup
        for key in ("routes", "consent", "auto"):
            assert mini[key] == pack(locale)["workstation"]["gm_new_" + key]
        assert ["slow_scene", "fast_cut"] in mini["exclusive"]
        assert set(mini["tones"]) == {"всерьёз", "пополам", "комедия"}
        assert topics == pack(locale)["mini"]["gm_themes"]
        assert all(g["title"] for g in directory["themes"])
        web.gm_start({
            "campaign": "harbour", "hero": "Jo", "world": "Port", "story": "Meet",
            "facts": ["Fog", "Fog", "No boats"], "themes": ["travel"],
            "conduct": ["fast_cut", "five_senses"], "style": "novel",
            "era": "фэнтези", "map_free": False, "people": "few",
        })
        st = web.game_state("harbour")
        assert setup["eras"] == st["edit"]["era_labels"]
        assert setup["people_modes"] == st["party_life"]["people_modes"]
        assert setup["presets"] == st["party_life"]["presets"]
        assert {x["key"]: x["label"] for g in setup["conduct"] for x in g["items"]} == {
            x["key"]: x["label"] for g in st["party_life"]["conduct"] for x in g["items"]
        }
        assert not st["map_free"] and st["era"] == "фэнтези"
        assert "fast_cut" in st["directions"] and "slow_scene" not in st["directions"]
        assert [f["text"] for f in st["lore"]] == ["Fog", "No boats"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_history_recovery_selected_relative_undo_and_reopen(tmp_path, monkeypatch, lang):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = start(app)
        act(web, "hero_add", name="Kai")
        web._gm().gm_npc("port", "Ada")
        act(web, "records", text="fact: Ada is Kai's wife.")
        assert not review(web)["family_candidates"]
        assert review(web, "Kai")["family_candidates"][0]["safe"]
        act(web, "history_sync", step="family", hero="Kai")
        assert web.game_state("port", "Kai")["edit"]["romance"] == [
            {"name": "Ada", "status": "брак"}
        ]
        assert not web.game_state("port")["edit"]["romance"]
    with closing(App(cfg)) as app:
        web = client(app)
        assert not review(web, "Kai")["family_candidates"]
        act(web, "turn_undo")
        assert review(web, "Kai")["family_candidates"][0]["role"] == "wife"
        assert not web.game_state("port", "Kai")["edit"]["romance"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_undo_surname_preserves_other_hero_and_papers(tmp_path, monkeypatch, lang):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    cfg.locale = lang
    with closing(App(cfg)) as app:
        web = start(app)
        act(web, "hero_add", name="Kai Bell")
        web._gm().gm_npc("port", "Ada Stone")
        act(web, "edit", op="romance", name="Ada Stone", status="брак", hero="Kai Bell")
        act(web, "edit", op="surname", value="docs", hero="Kai Bell")
        result = act(web, "edit", op="surname", value="double", hero="Kai Bell")
        assert result["hero"] == "Kai Bell-Stone"
    with closing(App(cfg)) as app:
        web = client(app)
        assert web.game_state("port", "Kai Bell-Stone")["edit"]["surname"]["mismatch"]
        act(web, "turn_undo")
        restored = web.game_state("port", "Kai Bell")["edit"]["surname"]
        assert not restored["mismatch"] and "double" in restored["choices"]
        assert web.game_state("port")["hero"]["name"] == "Jo"
