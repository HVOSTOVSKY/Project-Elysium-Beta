"""Exercise accounts and personal charges on the shared campaign clock."""

import json
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm import bank, life
from plugins.gm.campaigns import Party
from plugins.gm.plugin import GameMaster


@pytest.fixture
def game(tmp_path):
    store = Store(tmp_path / "story.db")
    gm = GameMaster()
    gm.setup(SimpleNamespace(store=store))
    gm.gm_create("bay", "Quay", "Cross the river", "Iris")
    try:
        yield gm
    finally:
        store.db.close()


def state(game, who="Iris"):
    return json.loads(game.actor_state("bay", who))


def move(game, action, who="Iris", *, reject=False):
    before = state(game, who)
    rev = before["revision"]
    result = json.loads(game._resolve_turn("bay", action, rev, hero=who))
    after = state(game, who)
    if reject:
        assert result.get("error") and after == before
    else:
        assert result.get("revision") == rev + 1, (action, result.get("error"))
    return after


def test_bank_interest_applies_only_across_midnight_and_undo(game):
    s = move(game, "deposit 10")
    assert s["coins"] == 2
    s = move(game, "wait 23:59")
    assert s["simulation"]["account"] == 10
    midnight = move(game, "wait 1m")
    assert midnight["simulation"]["account"] == 11
    assert midnight["payments"][-1]["reason"] == "savings"
    assert midnight["payments"][-1]["amount"] == 1
    assert move(game, "look")["simulation"]["account"] == 11
    game.rewind("bay", state(game)["revision"], steps=2)
    assert state(game)["payments"] == s["payments"]
    assert move(game, "wait 1m")["simulation"]["account"] == 11


def test_loan_goes_only_to_account_and_can_be_repaid_from_both(game):
    s = move(game, "bank_loan 1000")
    assert s["coins"] == 12 and s["simulation"]["account"] == s["debt"] == 1000
    move(game, "bank_loan 2", reject=True)
    move(game, "borrow 5", reject=True)
    s = move(game, "wait 24")
    assert s["simulation"]["account"] == 1005 and s["debt"] == 1020
    move(game, "repay 1020", reject=True)
    move(game, "work")
    s = move(game, "repay 1020")
    assert s["coins"] == s["simulation"]["account"] == s["debt"] == 0
    assert not s.get("loan")
    assert move(game, "bank_loan 75")["debt"] == 75


def test_per_hero_interest_is_independent_of_who_took_the_turn(game):
    game.gm_hero("bay", "two", "Jo")
    move(game, "bank_loan 100000", "Jo")
    move(game, "borrow 100|Lee")
    move(game, "deposit 5")
    s = move(game, "wait 24")
    other = state(game, "Jo")
    assert s["debt"] == 103 and s["simulation"]["account"] == 6
    assert other["debt"] == 100500 and other["simulation"]["account"] == 100200
    assert [x["amount"] for x in other["payments"]] == [100000, 200, -500]
    assert not other["loan"].get("notice")
    move(game, "wait 24", "Jo")
    assert state(game)["debt"] == 106
    assert state(game)["simulation"]["account"] == 7
    assert state(game, "Jo")["debt"] == 101000
    assert state(game, "Jo")["simulation"]["account"] == 100400


def test_bank_availability_and_disabled_time_do_not_accrue_retroactively(game):
    move(game, "deposit 10")
    game.panel_action("bay", 1, "system_toggle", {"name": "bank"})
    s = move(game, "wait 24")
    assert not {"deposit", "withdraw", "bank_loan"}.intersection(s["actions"])
    assert not game.panel_view(s, s)["banking"]
    move(game, "bank_loan 50", reject=True)
    game.panel_action("bay", s["revision"], "system_toggle", {"name": "bank"})
    assert state(game)["simulation"]["account"] == 10
    assert move(game, "wait 24")["simulation"]["account"] == 11
    game.gm_create("castle", "A tower", "Find a key", "Kai", era="fantasy")
    old = json.loads(game.gm_state("castle"))
    assert not {"deposit", "withdraw", "bank_loan"}.intersection(old["actions"])
    assert not game.panel_view(old, old)["banking"]


def test_bank_commands_recheck_limits_and_reject_debt_with_no_funds(game):
    for bad in ("bank_loan -1", "bank_loan 0", "bank_loan 10000001", "bank_loan 10|bank"):
        move(game, bad, reject=True)
    game.panel_action("bay", 0, "system_toggle", {"name": "credit"})
    assert "bank_loan" not in state(game)["actions"]
    move(game, "bank_loan 10", reject=True)
    s = state(game)
    s.update(debt=50, coins=0)
    with pytest.raises(ValueError):
        bank.move(Party(s), "repay", "10")
    assert s["debt"] == 50
    for op, amount in [("deposit", "13"), ("deposit", True), ("withdraw", 1), ("try", "10")]:
        with pytest.raises(ValueError):
            game.panel_command("bay", "bank_move", {"hero": "Iris", "operation": op, "amount": amount})


def test_rent_follows_the_tenant_when_a_companion_advances_time(game):
    game.gm_hero("bay", "two", "Jo")
    game.panel_action("bay", state(game)["revision"], "system_toggle", {"name": "needs"})
    move(game, "bank_loan 1000", "Jo")
    home = move(game, "rent центр|квартира", "Jo")
    due = home["home"]["due"]
    game.panel_action("bay", home["revision"], "system_toggle", {"name": "housing"})
    s = move(game, "wait 24")
    assert state(game, "Jo")["home"]["due"] == due + 1
    game.panel_action("bay", s["revision"], "system_toggle", {"name": "housing"})
    for _ in range(7):
        move(game, "wait 24")
    other = state(game, "Jo")
    assert other["home"]["due"] == due + 8
    rents = [p for p in other["payments"] if p["reason"] == "rent"]
    assert len(rents) == 2
    assert rents[0]["time"] == Party(home).total()
    # The disabled day pushed the next rent date back by one midnight.
    assert rents[1]["time"] == due * 1440
    assert state(game)["coins"] == 12 and not state(game).get("debt")


def test_midnight_payments_match_split_turn_after_restart_and_undo(tmp_path):
    from test_campaign_employment import opened

    def payments(gm):
        return [state(gm, who)["payments"] for who in ("Iris", "Kai")]

    with opened(tmp_path) as gm:
        gm.gm_create("bay", "Quay", "Find the pier", "Iris")
        gm.gm_hero("bay", "two", "Kai")
        deposit = move(gm, "deposit 10")
        loan = move(gm, "bank_loan 1000", "Kai")
        before = payments(gm)
        assert before[0][-1]["time"] == Party(deposit).total()
        assert before[1][-1]["time"] == Party(loan).total()
        move(gm, "wait 23:59")
        long_turn = move(gm, "wait 121m")
        assert Party(long_turn).total() == 1560
        unsplit = payments(gm)

    with opened(tmp_path) as gm:
        assert payments(gm) == unsplit
        gm.rewind("bay", long_turn["revision"])
        assert payments(gm) == before
        move(gm, "wait 1m", "Kai")
        move(gm, "wait 120m")
        split = payments(gm)
        assert [(p["time"], p["amount"]) for rows in split for p in rows[1:]] == [
            (1440, 1), (1440, 5), (1440, -20),
        ]
        assert unsplit == split
        withdrawn = move(gm, "withdraw 1")
        assert withdrawn["payments"][-1]["time"] == Party(withdrawn).total() > 1560


@pytest.mark.parametrize("shared", [False, True])
def test_tick_dates_each_day_and_charges_shared_interest_only_once(game, shared):
    game.gm_hero("bay", "two", "Jo")
    move(game, "bank_loan 1000")
    world = game._read("bay")
    party = Party(world)
    before = party.total()
    world["shared_debt"] = shared
    world["hour"] += 72
    life.tick(party, before, game.lines["finance"])
    assert [(p["reason"], p["time"]) for p in world["payments"][1:]] == [
        (reason, midnight)
        for midnight in (1440, 2880, 4320)
        for reason in ("savings", "interest")
    ]
    # Each 2% charge rounds down independently on 1000, 1020 and 1040.
    assert world["debt"] == 1060


@pytest.mark.parametrize(
    "setup,command,expected",
    [
        ((), "deposit 10", [("deposit", 10)]),
        ((), "bank_loan 1000", [("bank_loan", 1000)]),
        (("deposit 10",), "withdraw 10", [("savings", 1), ("withdraw", 10)]),
        (("bank_loan 100",), "repay 100", [("savings", 1), ("interest", -2), ("repay", -100)]),
        (("deposit 10",), "bank_to_purse 10", [("savings", 1), ("bank_to_purse", -10)]),
        (("purse_in 10",), "purse_to_bank 10", [("purse_to_bank", 10)]),
    ],
)
def test_bank_action_crossing_midnight_settles_the_previous_balance(game, setup, command, expected):
    game.gm_hero("bay", "two", "Jo")
    for prep in setup:
        move(game, prep)
    before = move(game, "wait 23:59")
    moved = move(game, command)
    rows = moved["payments"][len(before.get("payments", [])):]
    assert [(r["reason"], r["amount"]) for r in rows] == expected
    assert [r["time"] for r in rows] == [1440] * (len(rows) - 1) + [1454]
    if command == "repay 100":
        assert moved["debt"] == 2
    game.rewind("bay", moved["revision"])
    assert state(game).get("payments") == before.get("payments")
    move(game, "wait 1m", "Jo")
    split = move(game, command)
    assert split["coins"] == moved["coins"]
    assert split["simulation"]["account"] == moved["simulation"]["account"]
    assert split.get("debt") == moved.get("debt")
    assert split.get("family_cash") == moved.get("family_cash")
    assert split["payments"][:-1] == moved["payments"][:-1]


def test_rent_and_interest_precede_the_tenants_withdrawal(game):
    game.gm_hero("bay", "two", "Jo")
    game.panel_action("bay", state(game)["revision"], "system_toggle", {"name": "needs"})
    move(game, "bank_loan 1000", "Jo")
    home = move(game, "rent центр|квартира", "Jo")["home"]
    for _ in range(6):
        move(game, "wait 24")
    move(game, "wait 23:59")
    before = state(game, "Jo")
    # A withdrawal that rent makes unaffordable cannot commit part of the day.
    move(game, f"withdraw {before['simulation']['account']}", "Jo", reject=True)
    assert state(game, "Jo") == before
    result = move(game, "withdraw 1", "Jo")
    assert result["home"]["due"] == home["due"] + 7
    midnight = (home["due"] - 1) * 1440
    assert [(r["time"], r["reason"]) for r in result["payments"][-4:]] == [
        (midnight, "savings"), (midnight, "rent"), (midnight, "interest"),
        (midnight + 14, "withdraw"),
    ]


def test_loan_paid_in_full_at_midnight_does_not_leave_an_open_contract(game):
    move(game, "bank_loan 100")
    move(game, "wait 23:45")
    result = move(game, "repay 102")
    assert Party(result).total() == 1440
    assert [(row["reason"], row["amount"]) for row in result["payments"][-3:]] == [
        ("savings", 1), ("interest", -2), ("repay", -102),
    ]
    assert result["debt"] == 0 and not result.get("loan")
    assert move(game, "bank_loan 20")["debt"] == 20
