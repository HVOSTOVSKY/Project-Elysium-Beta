"""Automatic wake-up follows the hero's actual next shift and the shared calendar."""

import sqlite3
from contextlib import closing

import pytest
from test_campaign_employment import act, contract, legacy, opened, restore, view

from tools.import_campaign import transfer


@pytest.mark.parametrize(
    "when,minute,expected",
    [
        ("8-16", 360, 420),
        ("5:30-11", 250, 300),
        ("5-9", 180, 240),
        ("0:30-7", 1350, 1410),
        ("1:30-9", 1380, 1470),
    ],
)
def test_wake_on_the_right_day_and_restore_after_rewind(
    tmp_path, when, minute, expected
):
    restore(tmp_path, [contract(when=when)], minute=minute)
    with opened(tmp_path) as gm:
        first = view(gm)
        wake = first["work_alarm"]
        assert wake["at"] == expected and wake["job"] == "Porter"
        assert "alarm" not in first
        assert gm.panel_view(first, first)["party_life"]["alarm"] == wake["time"]
        s = act(gm, "rest 8")
        assert s["simulation"]["minutes"] == expected and s["last"].count("⏰") == 1
        assert wake["time"] in s["last"] and "Porter" in s["last"]
        assert "⏰" not in act(gm, "wait 1m")["last"]
        s = view(gm)
        gm.rewind("bay", s["revision"], steps=2)
        assert view(gm)["work_alarm"] == wake
        assert act(gm, "rest 8")["simulation"]["minutes"] == expected


def test_workday_does_not_wake_at_weekend_and_income_is_not_work(tmp_path):
    restore(
        tmp_path,
        [contract(when="weekdays 8-16"), contract("Grant", "6-8", kind="доход")],
        day=6,
        minute=360,
    )
    with opened(tmp_path) as gm:
        assert view(gm)["work_alarm"]["at"] == 7 * 1440 + 420
        s = act(gm, "rest 8")
        assert s["hour"] == 5 * 24 + 14 and "⏰" not in s["last"]
        act(gm, "quit 1")
        assert not view(gm).get("work_alarm")


def test_personal_override_gig_and_shared_clock(tmp_path):
    restore(
        tmp_path,
        [contract(when="11-16"), contract("Guide", "9-10", kind="подработка")],
        other=[contract("Cook", "8-12")],
        minute=360,
    )
    with opened(tmp_path) as gm:
        assert view(gm)["work_alarm"]["job"] == "Guide"
        assert view(gm, "Kai")["work_alarm"]["time"] == "07:00"
        gm.panel_action(
            "bay", view(gm)["revision"], "alarm", {"hero": "Iris", "value": "08:20"}
        )
        assert not view(gm).get("work_alarm")
        s = act(gm, "rest 4")
        assert s["minute"] == 20 and s["hour"] == 8
        assert s["last"].index("07:00") < s["last"].index("08:20")
        assert "08:00" not in s["last"] and "alarm" not in s


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_work_board_disables_and_rearms_without_spending_a_turn_of_time(tmp_path, lang):
    restore(tmp_path, [contract()], minute=360)
    with opened(tmp_path, lang) as gm:

        def toggle(kind):
            s = act(gm, "jobhunt")
            card = gm.panel_offers(s)["choice_card"]
            items = card["варианты"]
            index = next(i for i, item in enumerate(items) if item["kind"] == kind)
            assert items[index]["button"] == gm.lines["finance"][kind]
            payload = {"tag": card["tag"], "hero": "Iris", "index": index}
            move = gm.panel_command("bay", "choice_card", payload)
            result = act(gm, move)
            assert result["simulation"]["minutes"] == 360
            with pytest.raises(ValueError):
                gm.panel_command("bay", "choice_card", payload)
            return result

        assert not toggle("wake_off").get("work_alarm")
        assert toggle("wake_on")["work_alarm"]["time"] == "07:00"
        gm.panel_action(
            "bay", view(gm)["revision"], "alarm", {"hero": "Iris", "value": "off"}
        )
    with opened(tmp_path, lang) as gm:
        assert not view(gm).get("work_alarm")
        assert "⏰" not in act(gm, "rest 3")["last"]


def test_import_distinguishes_explicit_alarm_from_old_automatic_time(tmp_path):
    flags = {"Iris": {"время": "06:15"}, "Kai": {"ручной": True}}
    src = legacy(
        tmp_path,
        [contract()],
        other=[contract()],
        minute=360,
        world={"календарь": {"автобудильники": flags}},
    )
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN alarm TEXT")
        db.execute("UPDATE gm_heroes SET alarm='06:15'")
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        assert view(gm)["work_alarm"]["time"] == "07:00"
        assert view(gm, "Kai")["alarm"] == "06:15"
        assert not view(gm, "Kai").get("work_alarm")
        s = act(gm, "wait 65m")
        assert s["last"].index("Kai · 06:15") < s["last"].index("Iris · 07:00")


def test_disabled_or_continuous_shift_never_sets_an_alarm(tmp_path):
    restore(
        tmp_path,
        [contract(when="0-24")],
        other=[contract()],
        minute=360,
        world={"календарь": {"автобудильники": {"Kai": {"выкл": True}}}},
    )
    with opened(tmp_path) as gm:
        assert not view(gm).get("work_alarm") and not view(gm, "Kai").get("work_alarm")
        assert "⏰" not in act(gm, "wait 2")["last"]


def test_bad_manual_alarm_does_not_leave_a_partial_party(tmp_path):
    src = legacy(tmp_path, [contract()])
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN alarm TEXT")
        db.execute("UPDATE gm_heroes SET alarm='24:01'")
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_not_woken_by_crew_while_off(tmp_path):
    restore(tmp_path, [], other=[contract("Cook", "8-12")], minute=360)
    with opened(tmp_path) as gm:
        s = act(gm, "rest 3")
        assert s["hour"] == 9 and "Kai · 07:00" in s["last"]
        assert not s.get("work_alarm")
