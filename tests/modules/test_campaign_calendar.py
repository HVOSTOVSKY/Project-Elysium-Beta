"""Keep the party's dates, appointments and the selected hero's next shift together."""

import json
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_campaign_employment import act, contract, legacy, opened, restore, view

from ely.conversation import describe
from ely.i18n import pack
from tools.import_campaign import transfer


def calendar(gm, who="Iris"):
    return view(gm, who)["simulation"]["datebook"]


@pytest.mark.parametrize(
    "lang,holiday,birthday",
    [
        ("en", "New Year’s Day", "Birthday"),
        ("ru", "Новый год", "День рождения"),
        ("ja", "元日", "誕生日"),
        ("zh", "元旦", "生日"),
    ],
)
def test_dates_do_not_overwrite_each_other_or_redirect_wait(
    tmp_path, lang, holiday, birthday
):
    world = {
        "календарь": {"год": 2025, "старт": 365},
        "дни_рождения": {"Iris": "01/01", "Kai": "31 декабря"},
    }
    restore(
        tmp_path,
        [contract("Porter", "14-18")],
        other=[contract("Runner", "13-17", kind="подработка")],
        world=world,
    )
    with opened(tmp_path, lang) as gm:
        act(gm, "event tomorrow 10:00|Ferry|Pier")
        act(gm, "event today 12:30|Lunch|Market|Jo")
        s = view(gm)
        book = calendar(gm)
        rows = book["week"]
        block = "\n".join(rows)
        assert holiday in block and any(
            birthday in row and "Kai" in row for row in rows
        )
        assert (
            block.index("Kai")
            < block.index("Lunch")
            < block.index("Porter")
            < block.index("Iris")
            < block.index("Ferry")
        )
        assert "Runner" not in block and "Runner" in "\n".join(
            calendar(gm, "Kai")["week"]
        )
        assert s["simulation"]["agenda"][0].endswith("Lunch · Market · Jo")
        assert (
            "Lunch" in book["alert"]
            and "30" in book["alert"]
            and "Market" in book["alert"]
        )
        assert describe(s, "bay", pack(lang)["game"], compact=True).count("Lunch") == 1
        assert gm.panel_view(s, s)["events"] == rows + book["later"] + book["distant"]
        assert view(gm) == s
        after = act(gm, "wait 30m")
        assert after["last"].count("Lunch") == 1 and "Lunch" not in str(calendar(gm))
        gm.rewind("bay", after["revision"], steps=1)
        assert calendar(gm) == book


def test_classic_birthdays_survive_a_leap_day_and_reopen(tmp_path):
    world = {
        "календарь": {"год": 2024, "старт": 59},
        "дни_рождения": {
            "Iris": "29/2",
            "Kai": "14-3",
            "Ari": "29 февраля",
            "Absent": "02.04",
        },
    }
    src = legacy(tmp_path, [], world=world)
    with closing(sqlite3.connect(src)) as db, db:
        db.execute("CREATE TABLE gm_npcs(party_key,name,who)")
        db.execute("INSERT INTO gm_npcs VALUES ('p','Ari','Pilot')")
    before = src.read_bytes()
    dest = tmp_path / "game.db"
    preview = transfer(src, dest, "p", "bay")
    assert preview["birthdays"] == 3 and not dest.exists()
    assert transfer(src, dest, "p", "bay", apply=True) == preview | {"applied": True}
    assert src.read_bytes() == before
    with opened(tmp_path) as gm:
        s = view(gm)
        assert s["simulation"]["birthdays"] == {
            "Iris": "29.02",
            "Kai": "14.03",
            "Ari": "29.02",
        }
        assert "Absent" not in json.dumps(s)
        assert sum("29.02.2024" in row for row in calendar(gm)["week"]) == 2
        act(gm, "wait 12")
    with opened(tmp_path) as gm:
        s = view(gm)
        assert s["last"].count("Birthday") == 2
        assert "Kai" in str(calendar(gm)["later"])
        gm.panel_action("bay", s["revision"], "system_toggle", {"name": "calendar"})
        assert not view(gm)["simulation"]["birthdays"]
        assert "Birthday" not in str(calendar(gm))


def test_distant_events_are_retained_and_narration_has_a_short_horizon(
    tmp_path, monkeypatch
):
    restore(tmp_path, [], world={"календарь": {"год": 2026, "старт": 1}})
    with opened(tmp_path) as gm:
        act(gm, "event 2026-01-15 12:02|Departure")
        act(gm, "event 2026-01-15 12:01|Workshop")
        act(gm, "event today 13:31|Briefing")
        assert not calendar(gm)["alert"]
        s = act(gm, "wait 1m")
        b = calendar(gm)
        assert (
            "90" in b["alert"]
            and "Workshop" in str(b["later"])
            and "Departure" in str(b["distant"])
        )
        long_story = json.loads(gm.gm_story("bay"))
        long_story["notes"] = ["x" * 15000]
        captured = {}

        def record(messages, schema, **kw):
            captured.update(json.loads(messages[-1]["content"]))
            return {"narration": "Clear."}

        monkeypatch.setattr(
            gm.ctx, "llm", SimpleNamespace(chat_json=record), raising=False
        )
        monkeypatch.setattr(gm, "gm_story", lambda _: json.dumps(long_story))
        gm.gm_narrate("bay")
        assert "Briefing" in str(captured["simulation"]["upcoming"])
        assert "Departure" not in str(captured["simulation"]["upcoming"])
        assert b["alert"] == captured["simulation"]["event_alert"]
        assert s["simulation"]["minutes"] == 721


def test_invalid_saved_date_rejected_before_write(tmp_path):
    src = legacy(tmp_path, [], world={"дни_рождения": {"Iris": "31.02"}})
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


@pytest.mark.parametrize(
    "lang,title",
    [
        ("en", "Flower Festival"),
        ("ru", "Праздник цветов"),
        ("ja", "花祭り"),
        ("zh", "鲜花节"),
    ],
)
def test_own_calendar_uses_the_right_era_and_follows_disabled_jobs(
    tmp_path, lang, title
):
    restore(
        tmp_path,
        [contract("Runner", "13-16")],
        world={
            "эпоха": "фэнтези",
            "календарь": {"год": 321, "старт": 79, "вид": "свой", "эра": "Dawn"},
        },
    )
    with opened(tmp_path, lang) as gm:
        b = calendar(gm)
        assert any(title in row and "321 Dawn" in row for row in b["week"])
        assert "Runner" in str(b["week"])
        gm.panel_action("bay", view(gm)["revision"], "system_toggle", {"name": "jobs"})
        assert "Runner" not in str(calendar(gm)["week"])


def test_missed_event_is_not_reported_again_on_the_next_turn(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        s = act(gm, "event today 12:15|Catch ferry|Dock")
        s = act(gm, "wait 1m")
        alert = calendar(gm)["alert"]
        assert (
            alert
            and describe(s, "bay", pack("en")["game"], compact=True).count(alert) == 1
        )
        act(gm, "cancel_event 1")
        assert not calendar(gm)["alert"]
        assert "Catch ferry" not in act(gm, "wait 1")["last"]


@pytest.mark.parametrize(
    "lang,stamp,expected",
    [
        ("ru", "день 3, 10:30", 2 * 1440 + 630),
        ("en", "day 3, 10:30", 2 * 1440 + 630),
        ("ja", "3日目 10:30", 2 * 1440 + 630),
        ("zh", "第3天 10:30", 2 * 1440 + 630),
        ("ru", "через 3 дня вечером", 3 * 1440 + 1140),
        ("en", "in 3 days evening", 3 * 1440 + 1140),
        ("ja", "3日後の夕方", 3 * 1440 + 1140),
        ("zh", "3天后晚上", 3 * 1440 + 1140),
        ("ru", "в среду в 7 вечера", 2 * 1440 + 1140),
        ("en", "on Wednesday at 19:00", 2 * 1440 + 1140),
        ("ja", "水曜日 19:00", 2 * 1440 + 1140),
        ("zh", "周三19:00", 2 * 1440 + 1140),
        ("ru", "понедельник, 09:00", 7 * 1440 + 540),
        ("en", "13:00", 780),
        ("ru", "послезавтра", 2 * 1440 + 600),
        ("ru", "завтра к завтраку", 1440 + 510),
        ("ja", "明後日", 2 * 1440 + 600),
        ("zh", "后天", 2 * 1440 + 600),
    ],
)
def test_record_accepts_calendar_phrases(tmp_path, lang, stamp, expected):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        key = {"en": "event", "ru": "событие", "ja": "予定", "zh": "日程"}[lang]
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "records",
            {"text": f"{key}: {stamp} | Ferry | Pier"},
        )
        assert view(gm)["appointments"][0]["at"] == expected


@pytest.mark.parametrize(
    "bad",
    [
        "today 12:00",
        "день 0",
        "tomorrow 24:60",
        "31.02.2026",
        "день 34, 27:00",
        "tonight maybe",
        "in 2 hours",
        "в 25",
        "14 магазина 2028",
        "14 маркета 2028",
        "3天后25:00",
    ],
)
def test_invalid_phrases_do_not_create_surprise_events(tmp_path, bad):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        act(gm, f"event {bad}|Rejected", reject=True)


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_saved_deadlines_keep_secrets_until_the_right_minute(tmp_path, lang):
    timers = [
        {"что": "Sunrise", "до": 1455, "скрытый": False, "день_создан": 0, "private": "omit"},
        {"что": "Fog bank", "до": 1454, "скрытый": True, "день_создан": 0},
        {"что": "Already gone", "до": 1410},
    ]
    src = legacy(tmp_path, [], minute=1410, world={"таймеры": timers})
    original = src.read_bytes()
    db = tmp_path / "game.db"
    preview = transfer(src, db, "p", "bay", with_deadlines=True)
    assert not db.exists() and "Fog bank" not in str(preview)
    assert preview["deadlines"] == 2 and preview["hidden_deadlines"] == 1
    assert preview["expired_deadlines"] == 1
    result = transfer(src, db, "p", "bay", apply=True, with_deadlines=True)
    assert result == preview | {"applied": True} and src.read_bytes() == original
    with opened(tmp_path, lang) as gm:
        state = view(gm)
        for output in (gm.gm_state("bay"), gm.gm_story("bay"), gm.actor_state("bay", "Kai")):
            assert "Sunrise" in output
            assert not any(x in output for x in ("Fog bank", "Already gone", "omit"))
        assert "private" not in gm._read("bay")["ledger"]["таймеры"][0]
        book = calendar(gm)
        assert "Sunrise" in book["alert"] and "45" in book["alert"]
        assert any("Sunrise" in row and "00:15" in row for row in book["week"])
        assert "Sunrise" in state["calendar_card"]["вопрос"]
        assert describe(state, "bay", pack(lang)["game"], compact=True).count("Sunrise") == 1
        assert "Fog bank" not in json.dumps(act(gm, "wait 43m", "Kai"))
    with opened(tmp_path, lang) as gm:
        first = act(gm, "wait 1m")
        assert "Fog bank" in first["last"] and "Sunrise" not in first["last"]
        assert "Sunrise" in calendar(gm)["alert"]
        second = act(gm, "wait 1m")
        assert "Sunrise" in second["last"] and "Fog bank" not in second["last"]
        assert not second["simulation"]["deadlines"]
        assert not second.get("calendar_card")
        gm.rewind("bay", second["revision"], steps=2)
        assert "Fog bank" not in gm.gm_state("bay")
        again = act(gm, "wait 2m")
        assert again["last"].count("Sunrise") == again["last"].count("Fog bank") == 1


@pytest.mark.parametrize("timers", [
    {}, [{"что": "A", "до": True}], [{"что": "A", "до": 750, "скрытый": "false"}],
    [{"что": "A", "до": 750, "день_создан": 5}], [{"что": "A\nB", "до": 750}],
    [{"что": "", "до": 750}], [{"что": "A", "до": 750}] * 16,
])
def test_saved_deadlines_validate_only_on_opt_in(tmp_path, timers):
    src = legacy(tmp_path, [], world={"таймеры": timers})
    db = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(src, db, "p", "bay", apply=True, with_deadlines=True)
    assert not db.exists()
    assert transfer(src, db, "p", "bay", apply=True)["deadlines"] == 0
    with opened(tmp_path) as gm:
        assert view(gm)["simulation"]["deadlines"] == []


def test_saved_deadlines_have_independent_controls_for_duplicates(tmp_path):
    src = legacy(tmp_path, [], world={"таймеры": [
        {"что": "Gate", "до": 830, "id": 1},
        {"что": "Gate", "до": 850, "id": 1},
        {"что": "Veil", "до": 810, "id": 3, "скрытый": True},
    ]})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_deadlines=True)
    with opened(tmp_path) as gm:
        after = act(gm, "deadline 40|Third")
        timers = after["simulation"]["deadlines"]
        assert len({t["id"] for t in timers}) == len(timers) == 3
        assert "Veil" not in str(after)
        gm.panel_action("bay", after["revision"], "trigger_remove", {"value": timers[1]["id"]})
        assert [t["до"] for t in view(gm)["simulation"]["deadlines"]] == [760, 850]
        assert "Veil" in act(gm, "wait 90m")["last"]


def test_saved_deadlines_hidden_only_give_no_hint(tmp_path):
    src = legacy(tmp_path, [], world={"таймеры": [{"что": "Undercover", "до": 725, "скрытый": True}]})
    transfer(src, tmp_path / "game.db", "p", "bay", apply=True, with_deadlines=True)
    with opened(tmp_path) as gm:
        before = view(gm)
        assert "таймеры" not in before["ledger"] and not before.get("calendar_card")
        assert not calendar(gm)["alert"] and calendar(gm)["next_event"] is None
        assert "Undercover" not in gm.gm_story("bay")
        with pytest.raises(ValueError):
            gm.panel_action("bay", 0, "trigger_remove", {"value": 1})
        assert "Undercover" in act(gm, "wait 5m")["last"]
