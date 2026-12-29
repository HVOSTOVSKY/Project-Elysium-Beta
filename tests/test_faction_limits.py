"""Keep faction commands atomic at the limits of a campaign."""
from copy import deepcopy

import pytest

from plugins.gm import factions
from plugins.gm.campaigns import Party


@pytest.fixture
def party():
    return Party({"ledger": {}, "hour": 1, "minute": 40, "name": "Jo",
                  "memberships": {}, "heroes": {"Kai": {"memberships": {}}}})


def test_deletion_removes_only_affected_memberships(party):
    assert factions.record(party, "Guild")
    heroes = (party.state, party.state["heroes"]["Kai"])
    for hero in heroes:
        hero["memberships"] = {"Guild": 1, "Watch": 2}
    assert factions.record(party, "-Guild")
    assert all(hero["memberships"] == {"Watch": 2} for hero in heroes)


def test_full_roster_keeps_oldest_faction(party):
    for i in range(40):
        assert factions.record(party, f"Team{i}")
    assert not factions.record(party, "Team40")
    assert factions.record(party, "Team0|Founders")
    assert list(factions.items(party)) == [f"Team{i}" for i in range(40)]


@pytest.mark.parametrize("action", ["союз", "конфликт"])
def test_relation_limit_is_symmetric(party, action):
    opposite = "союз" if action == "конфликт" else "конфликт"
    assert factions.record(party, "Guild")
    for i in range(21):
        assert factions.record(party, f"Team{i}")
        assert factions.record(party, f"{action if i < 20 else opposite}|Guild|Team{i}")
    before = deepcopy(party.world())
    assert factions.record(party, f"{action}|Guild|Team0")
    for a, b in (("Guild", "Team20"), ("Team20", "Guild")):
        assert not factions.record(party, f"{action}|{a}|{b}")
        assert party.world() == before


@pytest.mark.parametrize("command", [
    "событие|Guild|60", "событие|Guild|0|Strike", "событие|Guild|²|Strike",
    "событие|Guild|1|Strike|влияние:no", "отношение|Guild|" + "1" * 5000,
    "событие|Guild|1|Strike|отношение:1000000001",
], ids=["partial", "zero", "unicode", "bad-effect", "overflow", "limit"])
def test_invalid_command_never_mutates(party, command):
    assert factions.record(party, "Guild")
    before = deepcopy(party.world())
    assert not factions.record(party, command)
    assert party.world() == before


def test_event_capacity_preserves_pending_and_ids(party):
    assert factions.record(party, "Guild")
    now = party.time_now().total()
    for i in range(80):
        assert factions.record(party, f"событие|Guild|{1 if i == 7 else 60}|Order {i}|влияние:-1")
    key = "события_фракций"
    original = deepcopy(party.world()[key])
    assert not factions.record(party, "событие|Guild|90|Overflow")
    assert party.world()[key] == original
    assert len(factions.tick(party, now, now+1)) == 1
    assert factions.tick(party, now, now+1) == []
    assert factions.items(party)["Guild"]["влияние"] == 49
    assert factions.record(party, "событие|Guild|90|Next")
    events = party.world()[key]
    assert len(events) == len({row["id"] for row in events}) == 80
    assert events[:-1] == original[:7] + original[8:]


def test_recreated_faction_has_no_inherited_effects(party):
    for name in ("Guild", "Watch"):
        assert factions.record(party, name)
        assert factions.record(party, f"событие|{name}|30|Arrival|отношение:+9")
    now = party.time_now().total()
    assert factions.record(party, "-Guild")
    assert factions.record(party, "Guild")
    assert len(factions.tick(party, now, now+30)) == 1
    assert factions.items(party)["Guild"]["отношение"] == 0
    assert factions.items(party)["Watch"]["отношение"] == 9
