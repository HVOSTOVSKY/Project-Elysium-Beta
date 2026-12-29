"""Settle fictional wagers against the named hero's funds in one saved action."""

import pytest
from test_campaign_employment import act, opened, restore, view

from plugins.gm import dice


def rolls(monkeypatch, *values):
    source = iter(values)
    original = dice.roll

    def roll(record):
        assert record == "d20"
        return original(record, die=lambda lo, hi: next(source))

    monkeypatch.setattr(dice, "roll", roll)


def record(gm, text):
    return gm.panel_action("bay", view(gm)["revision"], "records", {"text": text})


@pytest.mark.parametrize(
    "line,draws,change",
    [
        ("игра Kai: кости против крупье | 4", [15, 12], 4),
        ("game Kai: dice | 4", [14, 14], 0),
        ("游戏 Kai: 骰子 | 4", [2, 5], -4),
        ("ゲーム Kai: カード | 4", [8, 9], 4),
        ("игра Kai: карты | 4", [8, 10], 0),
        ("ставка Kai: 4 на удачу", [14], -4),
        ("lottery Kai: 4", [15], 4),
        ("彩票 Kai: 4", [19], 4),
        ("宝くじ Kai: 4", [20], 36),
    ],
)
def test_wager_settles_once_for_second_actor(
    tmp_path, monkeypatch, line, draws, change
):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        before = view(gm, "Kai")
        rolls(monkeypatch, *draws)
        reply = record(gm, line)
        after = view(gm, "Kai")
        assert after["coins"] == before["coins"] + change
        assert after["hour"] == before["hour"] and after["minute"] == before["minute"]
        assert view(gm)["coins"] == 10 and not view(gm).get("payments")
        assert reply["result"] == after["last"] and "Kai" in after["last"]
        assert str(draws[0]) in after["last"]
        assert sum(row["amount"] for row in after.get("payments", [])) == change
        with pytest.raises(ValueError):
            gm.panel_action("bay", before["revision"], "records", {"text": line})
    with opened(tmp_path) as gm:
        assert view(gm, "Kai") == after
        gm.rewind("bay", after["revision"])
        assert view(gm, "Kai")["coins"] == before["coins"]
        assert not view(gm, "Kai").get("payments")


def test_ticket_uses_card_then_credits_cash_and_can_be_undone(tmp_path, monkeypatch):
    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        before = act(gm, "deposit 10")
        rolls(monkeypatch, 20)
        record(gm, "lottery Iris: 7")
        s = view(gm)
        assert s["coins"] == 70 and s["simulation"]["account"] == 5
        assert [r["amount"] for r in s["payments"][-2:]] == [-7, 70]
        gm.rewind("bay", s["revision"])
        assert view(gm)["coins"] == before["coins"]
        assert view(gm)["simulation"]["account"] == 10


def test_interleaved_clients_cannot_commit_one_stake_twice(tmp_path, monkeypatch):
    restore(tmp_path, [])
    with opened(tmp_path) as first, opened(tmp_path) as second:
        expect = first._require_revision
        before = view(first)
        line = "игра Iris: кости | 4"
        rolls(monkeypatch, 1, 9, 1, 9)

        def synchronized_read(s, revision):
            expect(s, revision)
            record(second, line)

        monkeypatch.setattr(first, "_require_revision", synchronized_read)
        with pytest.raises(ValueError):
            record(first, line)
        current = view(first)
        assert current["revision"] == before["revision"] + 1
        assert current["coins"] == 6 and len(current["payments"]) == 1


def test_wallet_offer_is_bound_to_hero_and_saved_turn(tmp_path, monkeypatch):
    from test_work_commute import web

    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        api = web(gm)
        s = api.game_state("bay", "Kai")
        offer = s["leisure"]
        assert offer["available"] == 10
        req = {
            "action": "leisure",
            "party": "bay",
            "hero": "Kai",
            "tag": offer["tag"],
            "revision": s["revision"],
            "operation": "cards",
            "amount": 4,
        }
        for change in (
            {"revision": None},
            {"hero": "Iris"},
            {"hero": ""},
            {"tag": "old"},
            {"operation": "cheat"},
            {"amount": True},
            {"amount": 1.5},
            {"amount": -1},
            {"amount": 0},
            {"amount": "1|7"},
            {"amount": 11},
        ):
            with pytest.raises(ValueError):
                api.game_act(req | change)
        assert api.game_state("bay", "Kai") == s
        rolls(monkeypatch, 7, 8)
        reply = api.game_act(req)
        after = api.game_state("bay", "Kai")
        assert after["coins"] == 14
        assert "7 + 2 = 9" in reply["result"] == after["leisure"]["last"]
        assert not api.game_state("bay", "Iris")["leisure"]["last"]
        with pytest.raises(ValueError):
            api.game_act(req | {"revision": after["revision"]})
        assert api.game_state("bay", "Kai") == after


def test_no_stakes_in_barter_or_on_credit(tmp_path, monkeypatch):
    from test_work_commute import web

    with opened(tmp_path) as gm:
        gm.start_blueprint(
            "bay",
            {
                "world": "Port",
                "era": "modern",
                "premise": "A barter economy.",
                "hero": "Iris",
            },
        )
        before = view(gm)
        assert before["economy"]["mode"] == "barter"
        assert not web(gm).game_state("bay", "Iris")["leisure"]
        rolls(monkeypatch)
        with pytest.raises(ValueError):
            record(gm, "lottery Iris: 1")
        assert view(gm) == before


@pytest.mark.parametrize(
    "amount,unit,stake",
    [
        ("MX$1 250", "MXN", 1250),
        ("150 кр.", "CR", 150),
        ("240 рублей", "RUB", 240),
        ("30 000 ₩", "KRW", 30000),
        ("200 JPY", "JPY", 200),
        ("¥5", "CNY", 5),
        ("3 зол. 2 сер. 5 мед.", "Cu", 30205),
        ("2", "Cu", 200),
    ],
)
def test_price_uses_the_campaign_unit(amount, unit, stake):
    from plugins.gm import leisure

    assert leisure._stake({"economy": {"unit": unit}}, amount) == stake


@pytest.mark.parametrize(
    "bad", ["-1", "0", "1.3", "1e2", "+", "00", "12 3", "1 | 2", "11", "1" + "0" * 120]
)
def test_invalid_and_unfunded_games_reject_whole_batch(tmp_path, monkeypatch, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        before = view(gm)
        rolls(monkeypatch)
        with pytest.raises(ValueError):
            record(gm, "hobby Iris: Flute\ngame Iris: dice | " + bad)
        assert view(gm) == before


def test_failed_second_entry_rolls_back_a_winning_ticket_and_statement(
    tmp_path, monkeypatch
):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        before = view(gm)
        rolls(monkeypatch, 20)
        with pytest.raises(ValueError):
            record(gm, "lottery Iris: 5\ngame Iris: invalid | 3")
        assert view(gm) == before


def test_disabled_bank_cannot_cover_a_ticket(tmp_path, monkeypatch):
    from test_work_commute import web

    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        s = act(gm, "deposit 10")
        gm.panel_action("bay", s["revision"], "system_toggle", {"name": "bank"})
        before = view(gm)
        assert web(gm).game_state("bay", "Iris")["leisure"]["available"] == 2
        rolls(monkeypatch)
        with pytest.raises(ValueError):
            record(gm, "lottery Iris: 3")
        assert before == view(gm)
