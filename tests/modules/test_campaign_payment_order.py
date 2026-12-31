"""Payment order must be independent of how a player splits a wait."""

import pytest
from test_campaign_education import school
from test_campaign_employment import act, contract, opened, restore, view

from plugins.gm.school import PERIOD


def statement(gm, name):
    return [
        (row["time"] - PERIOD, row["reason"], row["cash"])
        for row in view(gm, name).get("payments", [])
    ]


@pytest.mark.parametrize("at", [720, 840, 900, 960])
def test_stipend_between_contracts_across_restart_and_rewind(tmp_path, at):
    restore(
        tmp_path,
        [
            contract("Porter", "10-15", 100),
            contract("Sea", "14-15", 50, "доход"),
        ],
        other=[contract("Light", "13-14", 40, "доход")],
        world={"учёба": {"Iris": school(выплата=at), "Kai": school(выплата=750)}},
        day=29,
        minute=719,
    )
    with opened(tmp_path) as gm:
        act(gm, "wait 241m")
        one = {name: view(gm, name)["payments"] for name in ("Iris", "Kai")}
    with opened(tmp_path) as gm:
        for name in one:
            assert one[name] == view(gm, name)["payments"]
        gm.rewind("bay", view(gm)["revision"])
        for name in one:
            assert not statement(gm, name)
            assert view(gm, name)["coins"] == 10
        previous = 719
        for minute in sorted({720, 750, 780, 840, 900, 960, at}):
            act(gm, f"wait {minute - previous}m")
            previous = minute
        assert statement(gm, "Kai") == [(750, "stipend", 130), (780, "income", 170)]
        cash = 10
        expected = []
        events = [(840, "income", 50), (900, "shift", 100), (at, "stipend", 120)]
        for when, kind, pay in sorted(events, key=lambda event: event[0]):
            cash += pay
            expected.append((when, kind, cash))
        assert statement(gm, "Iris") == expected
        for name in one:
            assert one[name] == view(gm, name)["payments"]
        assert gm.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
