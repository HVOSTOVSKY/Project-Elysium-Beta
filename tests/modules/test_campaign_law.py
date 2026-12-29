"""Court choices and legal records follow the selected hero in a saved campaign."""

import json

import pytest
from test_campaign_employment import act, legacy, opened, view

from plugins.gm import law
from plugins.gm.campaigns import Party
from tools.import_campaign import transfer


def case(**fields):
    return {"внимание": 45, "день": 1, "дело": ["кража", "драка"]} | fields


def restore(tmp_path, **rows):
    src = legacy(tmp_path, [], world={"закон": rows})
    dest = tmp_path / "game.db"
    before = src.read_bytes()
    report = transfer(src, dest, "p", "bay", with_law=True)
    assert not dest.exists() and "кража" not in str(report)
    assert transfer(src, dest, "p", "bay", with_law=True, apply=True) == report | {"applied": True}
    assert src.read_bytes() == before
    return report


def test_court_preview_matches_actual_debt_and_rewind(tmp_path):
    report = restore(tmp_path, Kai=case(розыск=1, внимание=87))
    assert report["open_cases"] == report["wanted_heroes"] == 1
    with opened(tmp_path) as gm:
        assert "court" not in view(gm)["actions"]
        before = view(gm, "Kai")
        card = before["justice"]
        assert card["fine"] == 300 and card["debt"] == 290
        assert "87/100" in card["summary"] and "Theft" in card["summary"]
        assert card["fine_label"] in card["choices"]["fine"]["detail"]
        assert str(card["debt"]) in card["choices"]["fine"]["detail"]
        after = act(gm, "court fine", "Kai")
        assert after["simulation"]["debt"] == card["debt"]
        assert after["coins"] == 0 and view(gm)["coins"] == 10
        assert after["simulation"]["law"]["судимость"] == "кража, драка"
        assert not after["simulation"]["law"].get("розыск")
        act(gm, "court fine", "Kai", reject=True)
        gm.rewind("bay", after["revision"])
        assert view(gm, "Kai")["justice"] == card
    with opened(tmp_path) as gm:
        assert view(gm, "Kai")["justice"] == card
        assert act(gm, "court free", "Kai")["simulation"]["law"] == {}


@pytest.mark.parametrize("lang,spoken,verdict", [
    ("en", "Court: probation", "probation"), ("ru", "Суд: работы", "service"),
    ("ja", "裁判：罰金", "fine"), ("zh", "审判：释放", "free"),
])
def test_localized_sentence_without_model(tmp_path, lang, spoken, verdict):
    with opened(tmp_path, lang) as gm:
        gm.gm_create("bay", "Dock", "Find a pilot", "Iris")
        gm.ctx.llm = None
        assert not view(gm)["justice"]
        before = act(gm, "steal")
        options = before["justice"]["choices"]
        assert set(options) == set(law.COURT) | {"bribe"}
        after = json.loads(gm.play("bay", spoken, before["revision"]))
        assert "error" not in after and not after["simulation"]["law"].get("дело")
        assert options[verdict]["label"] in after["last"]
        if lang != "ru":
            assert "Суд:" not in after["last"] and "кража" not in before["justice"]["summary"]
        if verdict in ("service", "probation"):
            assert after["simulation"]["law"]["срок"]["вид"] == verdict


@pytest.mark.parametrize("lang,request_text", [
    ("en", "Bribe: 4"), ("ru", "Взятка: 4"), ("zh", "行贿：4"), ("ja", "賄賂：4"),
])
def test_paid_attention_uses_selected_wallet_once(tmp_path, lang, request_text):
    restore(tmp_path, Kai=case())
    with opened(tmp_path, lang) as gm:
        state = view(gm, "Kai")
        result = json.loads(gm.play("bay", request_text, state["revision"], hero="Kai"))
        assert "error" not in result
        assert "error" in json.loads(gm.play("bay", request_text, state["revision"], hero="Kai"))
        after = view(gm, "Kai")
        assert after["coins"] == 6 and view(gm)["coins"] == 10
        assert after["simulation"]["law"] == case(внимание=33)
        assert after["simulation"]["debt"] == 0
        for bad in ["0", "-2", "+1", "7", "1.5", "1|2", "1e2", ""]:
            act(gm, "court bribe|" + bad, "Kai", reject=True)
        act(gm, "court bribe|1", reject=True)


def test_default_import_excludes_legal_data(tmp_path):
    src = legacy(tmp_path, [], world={"закон": {"Kai": case()}})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        assert view(gm, "Kai")["simulation"]["law"] == {}


@pytest.mark.parametrize("bad", [
    [], {"Unknown": case()}, {"Kai": case(внимание=True)}, {"Kai": case(внимание=101)},
    {"Kai": case(день=2)}, {"Kai": case(дело=["кража"] * 2)}, {"Kai": case(дело="secret")},
    {"Kai": case(дело=["x\ny"])}, {"Kai": case(розыск=-1)}, {"Kai": case(судимость=9)},
    {"Kai": case(срок={"вид": "service", "до": 15, "смен": 8})},
    {"Kai": case(срок={"вид": "probation", "до": 15, "смен": 1})},
    {"Kai": case(срок={"вид": "unknown", "до": 1, "смен": 0})},
])
def test_malformed_record_aborts_transfer(tmp_path, bad):
    src = legacy(tmp_path, [], world={"закон": bad})
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", with_law=True, apply=True)
    assert not dest.exists()


def test_service_is_personal_and_runs_across_midnight(tmp_path):
    term = {"вид": "service", "до": 15, "смен": 4}
    assert restore(tmp_path, Kai=case(срок=term, розыск=1, внимание=61))["sentences"] == 1
    with opened(tmp_path) as gm:
        act(gm, "wait 24")
        row = view(gm, "Kai")["simulation"]["law"]
        assert row["внимание"] == 58 and "розыск" not in row
        assert row["срок"]["смен"] == 3
        p = Party(gm._read("bay"))
        assert not law.state(p, "Iris")


def test_disabled_law_and_barter_cannot_collect_fines(tmp_path):
    restore(tmp_path, Iris=case())
    with opened(tmp_path) as gm:
        s = gm._read("bay")
        from plugins.gm.campaigns import options

        assert "court" not in options(dict(s, disabled=["law"], custody=True))
        s["economy"] = {"mode": "barter"}
        card = law.card(Party(s), gm.lines["justice"])
        assert set(card["choices"]) == {"free", "service", "probation"}


@pytest.mark.parametrize("line,expected", [
    ("Iris украла компас.", 15), ("You stole a compass.", 15),
    ("あなたは羅針盤を盗んだ。", 15), ("你偷走了指南针。", 15),
    ("You got into a fight with the guard.", 12), ("Ты подралась со стражником.", 12),
    ("あなたは警備員と喧嘩した。", 12), ("你和警卫打了一架。", 12),
    ("You started a fight.", 0), ("You stole a glance at him.", 0),
    ("Iris не украла компас.", 0), ("You stole the book?", 0), ("Bo stole the book.", 0),
    ("Iris whispers. “You stole the book.”", 0),
    ("You arrive.\nChoices:\nYou stole a compass.", 0),
    ("You stole a compass. You stole a compass.", 15),
])
def test_law_in_confirmed_scene(tmp_path, line, expected):
    from test_campaign_scene_reports import narrate

    with opened(tmp_path) as gm:
        gm.gm_create("port", "Bay", "Find a lighthouse", "Iris")
        narrate(gm, line)
        assert law.attention(Party(gm._read("port")), "Iris") == expected


def test_sentence_retry_is_bound_to_the_right_hero(tmp_path):
    from types import SimpleNamespace

    restore(tmp_path, Kai=case())
    with opened(tmp_path) as gm:
        gm.ctx.llm = None
        result = json.loads(gm._resolve_turn("bay", "look", view(gm)["revision"], player_text="I steal it.", hero="Kai"))
        assert result["scene_retry"] and view(gm, "Kai")["simulation"]["law"] == case()
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *a, **kw: {"narration": "You stole the keys in front of the guard."})
        gm.retry_narration("bay", result["revision"])
        assert not view(gm)["custody"]
        assert view(gm, "Kai")["custody"]
        assert view(gm, "Kai")["simulation"]["law"]["внимание"] == 20
        assert "error" in json.loads(gm.retry_narration("bay", result["revision"]))
        gm.rewind("bay", result["revision"])
        assert not view(gm, "Kai")["custody"]
        assert view(gm, "Kai")["simulation"]["law"] == case()


def test_law_and_public_reputation_are_independent(tmp_path):
    from test_campaign_scene_reports import narrate

    with opened(tmp_path) as gm:
        gm.gm_create("port", "Market", "Meet a friend", "Iris")
        gm.panel_action("port", gm._read("port")["turn"], "system_toggle", {"name": "reputation"})
        assert not narrate(gm, "You got into a fight.")
        assert law.attention(Party(gm._read("port")), "Iris") == 6
        gm.panel_action("port", gm._read("port")["turn"], "system_toggle", {"name": "law"})
        narrate(gm, "You stole the purse.")
        assert law.attention(Party(gm._read("port")), "Iris") == 6
        assert not json.loads(gm.actor_state("port", "Iris"))["justice"]
