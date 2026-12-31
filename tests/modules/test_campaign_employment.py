"""Carry working contracts across the classic database, shared clock and saved turns."""

import json
import sqlite3
from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from plugins.gm.plugin import GameMaster
from tools.import_campaign import transfer


def contract(name="Porter", when="8-16", pay=100, kind="работа", place="Dock"):
    return {"name": name, "when": when, "pay": pay, "kind": kind, "place": place}


def legacy(
    tmp_path,
    jobs,
    *,
    other=(),
    progress=None,
    minute=720,
    day=1,
    place="Dock",
    world=None,
):
    src = tmp_path / "legacy.db"
    ledger = {"работы": {"Iris": progress or {}}} | (world or {})
    clock = {"day": day, "minute": minute, "week_start": 0}
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_parties(party_key,setting,story,here,clock,world)")
        db.execute("CREATE TABLE gm_heroes(party_key,name,money,jobs)")
        db.execute(
            "INSERT INTO gm_parties VALUES('p','Port','Life',?,?,?)",
            (place, json.dumps(clock), json.dumps(ledger)),
        )
        db.executemany(
            "INSERT INTO gm_heroes VALUES('p',?,10,?)",
            [("Iris", json.dumps(jobs)), ("Kai", json.dumps(other))],
        )
    return src


@contextmanager
def opened(tmp_path, lang="en"):
    store = Store(tmp_path / "game.db")
    try:
        gm = GameMaster()
        gm.setup(SimpleNamespace(store=store, cfg=SimpleNamespace(locale=lang)))
        try:
            yield gm
        finally:
            gm.teardown()
    finally:
        store.db.close()


def view(gm, who="Iris"):
    return json.loads(gm.actor_state("bay", who))


def act(gm, move, who="Iris", *, reject=False):
    before = view(gm, who)
    res = json.loads(gm._resolve_turn("bay", move, before["revision"], hero=who))
    after = view(gm, who)
    if reject:
        assert res.get("error") and before == after
    else:
        assert res.get("revision") == before["revision"] + 1, res.get("error")
    return after


def restore(tmp_path, jobs, **kwargs):
    src = legacy(tmp_path, jobs, **kwargs)
    dest = tmp_path / "game.db"
    raw = src.read_bytes()
    preview = transfer(src, dest, "p", "bay")
    assert not dest.exists()
    result = transfer(src, dest, "p", "bay", apply=True)
    assert src.read_bytes() == raw and preview | {"applied": True} == result
    return result


def test_import_preserves_shift_and_experience(tmp_path):
    report = restore(
        tmp_path,
        [contract()],
        progress={"стаж": 12, "прогулы": 2, "события": ["private"]},
    )
    with opened(tmp_path) as gm:
        s = view(gm)
        assert s["simulation"]["job"] and s["job"]["name"] == "Porter"
        assert report["contracts"] == 1 and "private" not in json.dumps(s)
        assert s["job"]["experience"] == 12 and s["job"]["access"] == 2
        assert s["job"]["missed"] == 2
        paid = act(gm, "shift")
        assert paid["coins"] == 122 and paid["hour"] == 16
        assert paid["job"]["experience"] == 13
        assert sum(r["amount"] for r in paid["payments"]) == 112
    with opened(tmp_path) as gm:
        act(gm, "shift", reject=True)
        assert view(gm)["coins"] == 122
        gm.rewind("bay", paid["revision"], steps=1)
        assert view(gm)["coins"] == 10
        assert act(gm, "wait 4")["coins"] == 122


def test_overnight_anchor_and_independent_payments(tmp_path):
    restore(
        tmp_path,
        [contract(when="будни 22-6")],
        minute=60,
        day=6,
        other=[contract("Watch", "пт 23-6", 300)],
    )
    with opened(tmp_path) as gm:
        kai = act(gm, "shift", "Kai")
        assert kai["coins"] == 310 and kai["hour"] == 126
        assert view(gm)["coins"] == 110
        act(gm, "shift", reject=True)
        assert act(gm, "wait 24")["coins"] == 110


def test_concurrent_gig_wage_and_income_are_independent(tmp_path):
    report = restore(
        tmp_path,
        [
            contract(),
            contract("Runner", "день 1 14-16", 200, "подработка"),
            contract("Grant", "15-17", 15, "доход", ""),
        ],
        other=[contract("Cook", "8-16", 50, place="Inn")],
    )
    assert report["contracts"] == 2 and report["gigs"] == report["incomes"] == 1
    with opened(tmp_path) as gm:
        s = act(gm, "wait 4")
        assert s["coins"] == 10 + 15 + 100 + 202
        assert [r["time"] for r in s["payments"]] == [900, 960, 960]
        assert s["job"]["experience"] == 2 and not s.get("other_jobs")
        assert view(gm, "Kai")["coins"] == 10
        assert view(gm, "Kai")["job"]["missed"] == 1
        assert act(gm, "wait 24")["coins"] == 327 + 15 + 102


@pytest.mark.parametrize(
    "mark", [{"смены": {"работа|porter": 960}}, {"последняя": 960}]
)
def test_manual_marker_suppresses_only_the_same_window(tmp_path, mark):
    restore(tmp_path, [contract()], progress=mark)
    with opened(tmp_path) as gm:
        act(gm, "shift", reject=True)
        assert act(gm, "wait 4")["coins"] == 10
        assert act(gm, "wait 24")["coins"] == 110


def test_gig_only_disappears_when_completed(tmp_path):
    restore(tmp_path, [contract("Runner", "12-13", 100, "подработка", "Inn")])
    with opened(tmp_path) as gm:
        assert act(gm, "wait 1")["job"]["missed"] == 1
        act(gm, "travel Inn")
        act(gm, "wait 12:00")
        paid = act(gm, "shift")
        assert not paid.get("job") and paid["coins"] == 110
        assert act(gm, "wait 24")["coins"] == 110


@pytest.mark.parametrize(
    "bad",
    [
        {"pay": True},
        {"pay": -1},
        {"when": "25-27"},
        {"kind": "unknown"},
        {"place": 3},
    ],
)
def test_bad_contract_stops_before_profile_creation(tmp_path, bad):
    src = legacy(tmp_path, [contract() | bad])
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_barter_rejects_paid_contract(tmp_path):
    src = legacy(tmp_path, [contract()], world={"экономика": "бартер"})
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("UPDATE gm_heroes SET money=0")
    with pytest.raises(ValueError):
        transfer(src, tmp_path / "game.db", "p", "bay", apply=True)


@pytest.mark.parametrize(
    "lang,contract_key,gig_key,income_key",
    [
        ("en", "job", "gig", "income"),
        ("ru", "работа", "подработка", "доход"),
        ("ja", "仕事", "単発", "収入"),
        ("zh", "工作", "兼职", "收入"),
    ],
)
def test_job_board_and_named_records(tmp_path, lang, contract_key, gig_key, income_key):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records = (
            f"{contract_key} Iris: Guard | 18-23 | 100 | Dock\n"
            f"{gig_key} Iris: Runner | 8-13 | 70 | Dock\n"
            f"{income_key} Kai: Grant | 13-15 | 30"
        )
        gm.panel_action("bay", view(gm)["revision"], "records", {"text": records})
        state = act(gm, "jobhunt")
        labels = gm.lines["finance"]
        card = gm.panel_offers(state)["choice_card"]
        rows = card["варианты"]
        assert "Guard" in rows[0]["label"] and not rows[0]["available"]
        index = next(
            i
            for i, r in enumerate(rows)
            if r["label"].startswith(labels["shift_job"]) and "Runner" in r["label"]
        )
        req = {"tag": card["tag"], "index": index, "hero": "Iris"}
        for change in ({"hero": "Kai"}, {"index": 0}, {"index": -1}, {"index": True}):
            with pytest.raises(ValueError):
                gm.panel_command("bay", "choice_card", req | change)
        command = gm.panel_command("bay", "choice_card", req)
        paid = act(gm, command)
        assert paid["coins"] == 80 and paid["job"]["name"] == "Guard"
        assert view(gm, "Kai")["coins"] == 40
        with pytest.raises(ValueError):
            gm.panel_command("bay", "choice_card", req)
        with pytest.raises(ValueError):
            gm.panel_action(
                "bay",
                paid["revision"],
                "records",
                {
                    "text": f"{gig_key} Iris: New | 13-14 | 70 | Dock\n{income_key} Kai: Bad | 25-26 | 30"
                },
            )
        assert view(gm) == paid


def test_manual_only_and_same_day_rehire_cannot_duplicate_pay(tmp_path):
    restore(tmp_path, [contract(place="")])
    with opened(tmp_path) as gm:
        assert act(gm, "wait 4")["coins"] == 10
        act(gm, "wait 20")
        assert act(gm, "shift")["coins"] == 110
        assert act(gm, "quit")["seniority"] == 1


def test_vacancy_checks_all_skill_levels_and_is_taken_once(tmp_path):
    src = legacy(tmp_path, [])
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("ALTER TABLE gm_heroes ADD COLUMN scales TEXT")
        db.execute(
            "UPDATE gm_heroes SET scales=? WHERE name='Iris'",
            (json.dumps({"Care": 25, "Focus": 30}),),
        )
        db.execute(
            "CREATE TABLE gm_vacancies(party_key,name,place,when_text,pay,needs)"
        )
        db.executemany(
            "INSERT INTO gm_vacancies VALUES('p',?,'Dock','пн 8-16',100,?)",
            [("Medic", "care 25, Focus 30"), ("Head", "Care 25; Focus 31")],
        )
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True)
    with opened(tmp_path) as gm:
        board = gm.panel_offers(act(gm, "jobhunt"))["choice_card"]
        assert [r["available"] for r in board["варианты"]] == [True, False]
        act(gm, "hire Head", reject=True)
        act(gm, "hire Medic")
        assert "Medic" not in view(gm, "Kai")["openings"]
        act(gm, "hire Medic", "Kai", reject=True)
        assert act(gm, "shift")["coins"] == 110


def test_recurring_income_crosses_midnight_after_currency_change(tmp_path):
    restore(
        tmp_path,
        [
            contract(),
            contract("Side", "17-18", 40, "подработка"),
            contract("Dividend", "0-1", 25, "доход", ""),
        ],
        world={"валюта": "$", "валюта_по_умолчанию": True},
    )
    with opened(tmp_path) as gm:
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *_a, **_k: {"narration": "Tokyo"})
        gm.gm_mode("bay", "narrated")
        first = act(gm, "look")
        assert first["job"]["pay"] == 15000 and first["other_jobs"][0]["pay"] == 6000
        assert first["incomes"][0]["pay"] == 3750
        assert act(gm, "wait 00:00")["coins"] == (10 + 100 + 40 + 25) * 150 + 60


def test_early_morning_before_day_one_is_not_a_shift(tmp_path):
    restore(tmp_path, [contract(when="22-6")], minute=60)
    with opened(tmp_path) as gm:
        act(gm, "shift", reject=True)
        assert act(gm, "wait 6")["coins"] == 10


def test_shared_clock_does_not_pay_the_dead_or_disabled(tmp_path):
    restore(tmp_path, [contract()], other=[contract()])
    with opened(tmp_path) as gm:
        from plugins.gm.campaigns import Party
        from plugins.gm.life import tick

        s = gm._read("bay")
        s["hour"] = 16
        s["heroes"]["Kai"]["dead"] = True
        s["disabled"] = ["jobs"]
        tick(Party(s), 720, gm.lines["finance"])
        assert s["coins"] == s["heroes"]["Kai"]["coins"] == 10
        s["disabled"] = []
        tick(Party(s), 720, gm.lines["finance"])
        assert s["coins"] == 110 and s["heroes"]["Kai"]["coins"] == 10


@pytest.mark.parametrize(
    "lang,title,site",
    [
        ("en", "Barista", "Coffee shop"),
        ("ru", "бариста", "кофейня"),
        ("ja", "バリスタ", "喫茶店"),
        ("zh", "咖啡师", "咖啡馆"),
    ],
)
def test_catalogue_hiring_preserves_the_displayed_location(tmp_path, lang, title, site):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        state = act(gm, "jobhunt")
        board = gm.panel_offers(state)["choice_card"]
        row = board["варианты"][3]
        assert title in row["label"] and site in row["label"]
        command = gm.panel_command(
            "bay", "choice_card", {"index": 3, "tag": board["tag"]}
        )
        job = act(gm, command)["job"]
        assert job["name"] == title and job["site"] == site
        assert act(gm, "travel " + site)["location"] == site


@pytest.mark.parametrize(
    "locale, hours",
    [
        ("ru", "Каждый день 15:00–17:00"),
        ("en", "every day 15-17"),
        ("ja", "毎日 15:00〜17:00"),
        ("zh", "每天15:00到17:00"),
    ],
)
def test_daily_income_window_survives_transfer_reopen_and_undo(tmp_path, locale, hours):
    report = restore(tmp_path, [contract("Seminar", hours, 120, "доход")])
    assert report["incomes"] == 1
    with opened(tmp_path, locale) as gm:
        first = act(gm, "wait 24")
        assert first["coins"] == 130
        assert first["payments"][-1]["time"] == 900
        act(gm, "wait 24", "Kai")
        second = view(gm)
        assert second["coins"] == 250
        assert [row["time"] for row in second["payments"]] == [900, 2340]
    with opened(tmp_path, locale) as gm:
        assert view(gm)["payments"] == second["payments"]
        gm.rewind("bay", second["revision"])
        assert view(gm)["payments"] == first["payments"]
        assert act(gm, "wait 24")["payments"] == second["payments"]


def test_explicit_daily_schedule_does_not_inherit_weekdays():
    from plugins.gm import timetable

    plan = timetable.parse("будни утро — Док, день — Порт, каждый день 18-21 — Дом")
    assert [timetable.window(key).group for key in plan] == ["weekday", "weekday", "all"]
    assert timetable.window("every day").length == timetable.DAY
    assert timetable.window("день 5 15-17").number == 5
    assert timetable.window("daily 22-6").length == 480
    for bad in ("daily 25-26", "every day 15:70-17", "каждый день 7", "毎日25-28", "每天9点半"):
        with pytest.raises(ValueError):
            timetable.window(bad)


def test_older_routine_keys_with_inherited_group_still_open():
    from plugins.gm import timetable

    # Earlier versions prefixed subsequent all-day items with the preceding group.
    assert timetable.window("weekday каждый день") == timetable.window("будни")
    assert timetable.window("weekend каждый день") == timetable.window("выходные")


@pytest.mark.parametrize(
    "hour, paid_hours, earlier_hours, paid_until, first_due, duration",
    [(12, "8-16", "9-13", 960, 780, 4), (23, "22-6", "22-3", 1800, 1620, 7)],
)
def test_legacy_paid_shift_does_not_cancel_an_earlier_contract(
    tmp_path, hour, paid_hours, earlier_hours, paid_until, first_due, duration
):
    restore(
        tmp_path,
        [contract("Port", paid_hours), contract("Mail", earlier_hours, 200)],
        progress={"стаж": 1, "последняя": paid_until},
        minute=hour * 60,
    )
    with opened(tmp_path) as gm:
        initial = view(gm)
        assert initial["shift_ends"] == {"работа|port": paid_until}
        act(gm, f"wait {duration}", "Kai")
        first = view(gm)
        assert first["coins"] == 212
        assert [(row["time"], row["amount"]) for row in first["payments"]] == [(first_due, 202)]
    with opened(tmp_path) as gm:
        assert view(gm)["payments"] == first["payments"]
        gm.rewind("bay", first["revision"])
        assert view(gm)["shift_ends"] == initial["shift_ends"]
        assert act(gm, f"wait {duration}")["payments"] == first["payments"]
        following = act(gm, "wait 24")
        assert following["coins"] == 212 + 204 + 103
        assert following["seniority"] == 4


def test_contract_specific_marks_override_old_aggregate_timestamp(tmp_path):
    restore(
        tmp_path,
        [contract("Port", "8-16"), contract("Mail", "9-13", 200)],
        progress={"стаж": 1, "последняя": 960, "смены": {"работа|mail": 780}},
    )
    with opened(tmp_path) as gm:
        assert act(gm, "wait 4")["coins"] == 111
