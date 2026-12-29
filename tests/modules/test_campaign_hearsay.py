"""Campaign-level checks for word of mouth, personal costs and local reception."""

import json

import pytest
from test_campaign_broadcast import start
from test_campaign_employment import act, legacy, opened, restore, view
from test_campaign_payers import records
from test_campaign_rumors import copy_party

from tools.import_campaign import transfer


def play(gm, text, hero="Kai"):
    old = view(gm, hero)
    result = json.loads(gm.play("bay", text, old["revision"], hero=hero))
    assert "error" not in result, result.get("error")
    return view(gm, hero)


@pytest.mark.parametrize(
    "locale,tell,hush,deny",
    [
        ("ru", "Пустить слух: ", "Замять слух: ", "Опровергнуть слух: "),
        ("en", "Start a rumour: ", "Quiet a rumour: ", "Deny a rumour: "),
        ("ja", "噂を流す：", "噂を鎮める：", "噂を否定する："),
        ("zh", "散布传闻：", "平息传闻：", "澄清传闻："),
    ],
)
def test_selected_hero_can_quiet_a_story_once(tmp_path, locale, tell, hush, deny):
    restore(tmp_path, [], place="Port")
    with opened(tmp_path, locale) as gm:
        for who in ("Ada", "Bo", "Jo", "Zi"):
            gm.gm_npc("bay", who, place="Port")
        gm.gm_npc("bay", "Doll", who="mute", place="Port")
        gm.gm_npc("bay", "Other", place="Inn")
        old = gm._read("bay")
        claim = "Iris and Jo found the compass"
        first = play(gm, tell + claim)
        (row,) = first["simulation"]["rumors"]
        assert row["seeded"] and not row["public"]
        assert set(row["about"]) == {"Iris", "Jo"}
        assert row["heard"] == ["Ada", "Bo", "Zi"]
        assert claim in view(gm, "Iris")["reputation_line"]
        assert claim not in first.get("reputation_line", "")
        act(gm, "seed IRIS  and Jo found the compass", reject=True)
        for arg in ("1|-4", "1|abc", "1|1000000000", "1|1|1", "2|1"):
            act(gm, "hush " + arg, "Kai", reject=True)
        final = play(gm, hush + "#1 | 3")
        state = gm._read("bay")
        assert state["coins"] == old["coins"]
        assert state["heroes"]["Kai"]["coins"] == old["heroes"]["Kai"]["coins"] - 3
        assert state["heroes"]["Kai"]["payments"][-1]["amount"] == -3
        (row,) = final["simulation"]["rumors"]
        assert row["hushed"] and not row["denied"] and not row["public"]
        assert row["heard"] == ["Ada", "Zi"]
        for key in ("hands", "received"):
            assert set(row[key]) == set(row["heard"])
        assert claim not in view(gm).get("reputation_line", "")
        assert not json.loads(gm.gm_story("bay"))["simulation"]["heard_here"]
        act(gm, "hush 1|3", "Kai", reject=True)
        act(gm, "deny 1", reject=True)
    with opened(tmp_path, locale) as gm:
        gm.rewind("bay", view(gm)["revision"])
        assert (
            gm._read("bay")["heroes"]["Kai"]["coins"] == old["heroes"]["Kai"]["coins"]
        )
        assert view(gm)["simulation"]["rumors"][0]["heard"] == ["Ada", "Bo", "Zi"]
        result = play(gm, deny + "#1")
        assert result["simulation"]["rumors"][0]["denied"]
        assert gm.lines["hearsay"]["denied"] in view(gm)["reputation_line"]


def test_unheard_and_private_reports(tmp_path):
    with opened(tmp_path) as gm:
        start(gm)
        act(gm, "seed A ferry is coming")
        gm.gm_npc("bay", "Sam", place="Port")
        (row,) = act(gm, "wait 24")["simulation"]["rumors"]
        assert row["hushed"] and not row["heard"]
        act(gm, "rumor Kai|Lost passport")
        act(gm, "hush 2")
        assert not json.loads(gm.gm_story("bay"))["simulation"]["town_talk"]
        gm.panel_action(
            "bay", view(gm)["revision"], "system_toggle", {"name": "reputation"}
        )
        assert not view(gm).get("reputation_line")
        for command in ("hush 2", "seed A new ferry"):
            act(gm, command, reject=True)
        with pytest.raises(ValueError):
            records(gm, "Молва Кай: пустить: В городе ярмарка")


def test_journal_keeps_named_payer_and_refuses_ambiguous_matches(tmp_path):
    restore(tmp_path, [], place="Port")
    with opened(tmp_path, "ru") as gm:
        gm.gm_npc("bay", "Лея", place="Port")
        records(
            gm,
            "Молва Kai: пустить: Iris нашла карту\nМолва Kai: пустить: Iris нашла ключ",
        )
        before = gm._read("bay")
        for batch in (
            "Молва Kai: замять нашла | 3",
            "Молва Kai: замять карту | 3\nМолва Kai: -ничего",
            "Молва Ghost: замять карту | 3",
        ):
            with pytest.raises(ValueError):
                records(gm, batch)
            assert gm._read("bay") == before
        records(gm, "Молва Kai: замять карту | 3\nМолва Kai: -нашла ключ")
        after = gm._read("bay")
        assert after["heroes"]["Kai"]["coins"] == before["heroes"]["Kai"]["coins"] - 3
        assert after["rumors"][0]["hushed"] and after["rumors"][1]["denied"]


@pytest.mark.parametrize(
    "key,field",
    [("молчит", "hushed"), ("опровергнуто", "denied"), ("пущено", "seeded")],
)
def test_import_distinguishes_silence_from_denial(tmp_path, key, field):
    src = copy_party(tmp_path, **{key: True})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True)
    with opened(tmp_path) as gm:
        (row,) = view(gm)["simulation"]["rumors"]
        assert (
            row[field]
            and sum(bool(row.get(k)) for k in ("hushed", "denied", "seeded")) == 1
        )
        if field != "seeded":
            assert not json.loads(gm.gm_story("bay"))["simulation"]["heard_here"]
            assert act(gm, "wait 24")["simulation"]["rumors"][0]["heard"] == ["Jo"]


@pytest.mark.parametrize(
    "score,tone",
    [
        (-40, "hostile"),
        (-39, "cold"),
        (-15, "cold"),
        (-14, "neutral"),
        (14, "neutral"),
        (15, "known"),
        (39, "known"),
        (40, "warm"),
    ],
)
def test_local_standing_shared_by_narrator_and_both_sheets(tmp_path, score, tone):
    from plugins.gm.shop_stock import quote

    src = legacy(
        tmp_path, [], world={"репутация": {"город": 44, "dock": score, "Other": 90}}
    )
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_rumors=True)
    with opened(tmp_path) as gm:
        data = view(gm, "Kai")
        local = json.loads(gm.gm_story("bay"))["simulation"]["reception"]
        assert local == {"place": "Dock", "score": score, "tone": tone}
        assert gm.lines["hearsay"][tone] in data["reputation_line"]
        assert (
            data["reputation_line"]
            in gm.panel_view(data, data)["hero_details"]["state"]
        )
        assert quote(gm._read("bay"), 100) == (
            90 if score >= 40 else 115 if score <= -40 else 100
        )


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("カイ", "カイが鍵を拾った"),
        ("凯", "听说凯找到了钥匙"),
        ("Kai", "听说Kai找到了钥匙"),
    ],
)
def test_names_in_continuous_scripts(tmp_path, name, text):
    with opened(tmp_path) as gm:
        start(gm)
        if name != "Kai":
            gm.gm_npc("bay", name, place="Port")
        (row,) = act(gm, "seed " + text)["simulation"]["rumors"]
        assert row["about"] == [name]
        assert name not in row["heard"]
        (other,) = act(gm, "seed Kaila is here")["simulation"]["rumors"][-1:]
        assert "Kai" not in other["about"]


@pytest.mark.parametrize("flag", ["пущено", "опровергнуто"])
def test_bad_flags_do_not_create_a_campaign(tmp_path, flag):
    src = copy_party(tmp_path, **{flag: "false"})
    with pytest.raises(ValueError):
        transfer(src, tmp_path / "game.db", "p", "bay", with_rumors=True, apply=True)
    assert not (tmp_path / "game.db").exists()


@pytest.mark.parametrize(
    "unit,raw,expected",
    [
        ("Cu", "1 зол. 2 сер. 3 мед.", 10203),
        ("Cu", "2 silver 12 copper", 212),
        ("Cu", "1金 2銀 3銅", 10203),
        ("Cu", "3银 9铜", 309),
        ("RUB", "1 500 рублей", 1500),
        ("USD", "$20", 20),
        ("JPY", "20円", 20),
        ("CNY", "12元", 12),
        ("USD", "€20", None),
        ("RUB", "2 сер.", None),
        ("Cu", "-1 gold", None),
        ("Cu", "3 gold more", None),
        ("USD", "-2", None),
        ("USD", "1.25", None),
        ("USD", "|", None),
        ("USD", "2 $ 3", None),
    ],
)
def test_payment_follows_the_campaign_unit(unit, raw, expected):
    from plugins.gm.hearsay import payment

    assert payment(unit, raw) == expected
