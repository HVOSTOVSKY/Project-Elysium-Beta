"""Exercise academic records across real campaign commands, saves and time changes."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_career import old, records
from test_campaign_employment import act, contract, legacy, opened, restore, view

from plugins.gm import table
from tools.import_campaign import transfer


def school(**fields):
    return {
        "заведение": "институт",
        "класс": 6,
        "старт": 1,
        "место": "Dock",
        "расписание": {"будни 9-15": "пары"},
        "предметы": {"Medicine": 30},
        "домашки": [
            {
                "что": "Essay",
                "предмет": "Medicine",
                "до": 730,
                "сделана": False,
                "напомнено": False,
            }
        ],
        "экзамены": [{"предмет": "Medicine", "день": 2, "готовность": 37}],
        "оценки": ["Medicine: 4"],
        "стипендия": 120,
        "выплата": 720,
        "прогулы": 0,
        "тайна": "private note",
        **fields,
    }


def board(gm, who="Iris"):
    s = act(gm, "education", who)
    card = gm.panel_offers(s)["choice_card"]
    assert card["kind"] == "education" and card["герой"] == who
    return card


def pick(gm, card, kind):
    index = next(i for i, v in enumerate(card["варианты"]) if v["kind"] == kind)
    return gm.panel_command(
        "bay",
        "choice_card",
        {"tag": card["tag"], "hero": card["герой"], "index": index},
    )


def test_classic_final_year_homework_grade_diploma_and_career(tmp_path):
    result = restore(
        tmp_path,
        [contract("Nurse")],
        world={
            "учёба": {"Iris": school()},
            "карьера": {"Iris": old("Nurse", "медицина")},
        },
    )
    assert result["students"] == result["assignments"] == result["exams"] == 1
    with opened(tmp_path) as gm:
        before = view(gm)
        assert "private note" not in json.dumps(before)
        assert before["education"]["year"] == 6
        act(gm, "promote", reject=True)
        late = act(gm, "wait 10m")
        assert "Essay" in late["last"]
        assert (
            table.test_roll(late, late, "тело", "d20", 10)["modifier"]
            == table.test_roll(before, before, "тело", "d20", 10)["modifier"] - 1
        )
        with pytest.raises(ValueError):
            records(gm, "lesson Iris: Medicine +2")
        card = board(gm)
        assert "Essay" in str(card) and "37" in str(card)
        with pytest.raises(ValueError):
            gm.panel_command(
                "bay", "choice_card", {"tag": card["tag"], "hero": "Kai", "index": 0}
            )
        done = act(gm, pick(gm, card, "submit"))
        assert done["education"]["homework"][0]["done"]
        with pytest.raises(ValueError):
            pick(gm, card, "submit")
        records(gm, "lesson Iris: Medicine +2", "grade Iris: Medicine 5")
        data = view(gm)["education"]
        assert data["subjects"] == {"Medicine": 35} and not data["exams"]
        records(gm, "year Iris: +1")
        s = view(gm)
        assert not s.get("education") and s["qualifications"] == ["degree"]
        assert not view(gm, "Kai").get("qualifications")
        assert act(gm, "promote")["job"]["pay"] == 125
    with opened(tmp_path) as gm:
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert view(gm)["education"]["year"] == 6 and not view(gm).get("qualifications")
        act(gm, "promote", reject=True)


@pytest.mark.parametrize(
    "lang,lines",
    [
        (
            "en",
            [
                "education Iris: school | weekdays 9-14 | Dock",
                "subject Iris: History 20",
                "homework Iris: History essay | tomorrow",
                "exam Iris: History | day 2 | ready 40",
                "year Iris: 11",
            ],
        ),
        (
            "ru",
            [
                "учёба Iris: школа | будни 9-14 | Dock",
                "предмет Iris: History 20",
                "домашка Iris: History essay | до завтра",
                "экзамен Iris: History | день 2 | готовность 40",
                "класс Iris: 11",
            ],
        ),
        (
            "ja",
            [
                "通学 Iris: 学校 | 平日 9-14 | Dock",
                "科目 Iris: History 20",
                "宿題 Iris: History essay | 明日",
                "試験 Iris: History | 2日目 | 準備 40",
                "学年 Iris: 11",
            ],
        ),
        (
            "zh",
            [
                "就读 Iris: 学校 | 工作日 9-14 | Dock",
                "科目 Iris: History 20",
                "作业 Iris: History essay | 明天",
                "考试 Iris: History | 第2天 | 准备 40",
                "年级 Iris: 11",
            ],
        ),
    ],
)
def test_four_languages_and_training_once_per_day(tmp_path, lang, lines):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(gm, *lines)
        first = act(gm, "look")
        data = first["education"]
        assert data["homework"][0]["due"] == 1980
        assert data["subjects"]["History"] == 21
        assert act(gm, "look")["education"]["subjects"] == data["subjects"]
        assert json.loads(gm.gm_story("bay"))["education"]["year"] == 11
        card = board(gm)
        assert "History" in str(card)
        act(gm, pick(gm, card, "submit"))
        morning = act(gm, "wait 09:00")
        assert morning["education"]["subjects"]["History"] == 22
        assert "History" in morning["last"]
        records(gm, "year Iris: graduate")
        assert view(gm)["qualifications"] == ["certificate"]


def test_overnight_no_double_absence_and_previous_day_penalty(tmp_path):
    restore(tmp_path, [], minute=22 * 60)
    with opened(tmp_path) as gm:
        records(
            gm, "education Kai: college | mon 23-2 | Hall", "subject Kai: History 20"
        )
        act(gm, "wait 1")
        s = act(gm, "wait 2", "Kai")
        assert s["education"]["absences"] == 1
        assert not view(gm).get("education")
        assert (
            table.test_roll(s, s, "ум", "d20", 10)["modifier"]
            == s.get("traits", {}).get("ум", 0) - 1
        )
        act(gm, "wait 1", "Kai")
        assert view(gm, "Kai")["education"]["absences"] == 1


def test_stipend_cadence_vacation_disabled_and_rewind(tmp_path):
    restore(
        tmp_path,
        [],
        world={"учёба": {"Kai": school(**{"место": "Inn", "каникулы": 30 * 1440})}},
        day=29,
        minute=719,
    )
    with opened(tmp_path) as gm:
        s = act(gm, "wait 1m", "Kai")
        assert s["coins"] == 130 and s["education"]["absences"] == 0
        assert s["payments"][-1]["reason"] == "stipend"
        assert s["education"]["homework"][0]["warned"]
        assert act(gm, "wait 1m", "Kai")["coins"] == 130
        gm.rewind("bay", view(gm)["revision"], steps=2)
        assert view(gm, "Kai")["coins"] == 10
        gm.panel_action(
            "bay", view(gm)["revision"], "system_toggle", {"name": "education"}
        )
        assert act(gm, "wait 1", "Kai")["coins"] == 10
        act(gm, "education", "Kai", reject=True)
        with pytest.raises(ValueError):
            records(gm, "year Kai: graduate")


def test_transfer_school_progress_schedule_conflict_and_exam_retry(tmp_path):
    restore(tmp_path, [contract("Porter")])
    with opened(tmp_path) as gm:
        records(
            gm,
            "учеба Iris: колледж | будни 8-13 | Dock | стипендия 90",
            "предмет Iris: анатомия 25",
            "домашка Iris: реферат по анатомии | через 3 ч",
            "класс Iris: 3",
        )
        assert gm.lines["education"]["overlap"] in board(gm)["вопрос"]
        with pytest.raises(ValueError):
            records(gm, "класс Iris: выпускной")
        records(gm, "учёба Iris: институт", "экзамен Iris: анатомия | сегодня")
        e = view(gm)["education"]
        assert e["year"] == 0 and e["stipend"] == 0 and len(e["homework"]) == 1
        assert e["homework"][0]["subject"] == "анатомия"
        gm.ctx.llm = None
        gm.gm_mode("bay", "narrated")
        pending = act(gm, "look")
        assert pending.get("scene_retry") and not pending["education"]["exams"][0].get(
            "passed"
        )
        gm.ctx.llm = SimpleNamespace(
            chat_json=lambda *_a, **_k: {"narration": "Iris сдала экзамен по анатомии."}
        )
        gm.retry_narration("bay", pending["revision"])
        assert view(gm)["education"]["exams"][0]["passed"]
        assert not view(gm).get("qualifications")


@pytest.mark.parametrize(
    "bad",
    [
        {"класс": 7},
        {"стипендия": -1},
        {"прогулы": True},
        {"расписание": {"26-30": "night"}},
        {"предметы": {"X": 101}},
        {"домашки": [{"что": "task", "до": True}]},
        {"экзамены": [{"день": 1, "предмет": "X", "готовность": -1}]},
    ],
)
def test_invalid_study_data_rejected_before_write(tmp_path, bad):
    src = legacy(tmp_path, [], world={"учёба": {"Iris": school(**bad)}})
    dest = tmp_path / "result.db"
    with pytest.raises(ValueError):
        transfer(src, dest, "p", "bay", apply=True)
    assert not dest.exists()


def test_schedule_learns_location_and_respects_school_break(tmp_path):
    restore(tmp_path, [], minute=420)
    with opened(tmp_path, "ru") as gm:
        records(
            gm,
            "учёба Iris: школа",
            "расписание Iris: будни 8-12 — Библиотека",
            "каникулы Iris: +1",
        )
        assert view(gm)["education"]["site"] == "Библиотека"
        assert act(gm, "wait 1")["education"]["absences"] == 0
        assert act(gm, "wait 24")["education"]["absences"] == 1


def test_grade_practice_and_progress_caps(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        gm.panel_action(
            "bay",
            view(gm)["revision"],
            "edit",
            {"op": "skill", "name": "medicine", "value": "20", "hero": "Iris"},
        )
        records(
            gm,
            "subject Iris: Medicine 99",
            "grade Iris: Medicine 4",
            "lesson Iris: History +500",
            "grade Iris: History fail",
        )
        first = view(gm)
        assert first["levels"]["medicine"] == 21
        assert "History" not in first["levels"]
        assert first["education"]["subjects"] == {"Medicine": 100, "History": 100}
        with pytest.raises(ValueError):
            records(gm, "grade Iris: Medicine | 4")
        assert view(gm) == first


def test_deadlines_prefix_ambiguity_and_atomic_records(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(
            gm,
            "домашка Iris: Эссе 1 | через три часа",
            "домашка Iris: Эссе 2 | до дня 5",
        )
        initial = view(gm)
        assert [r["due"] for r in initial["education"]["homework"]] == [900, 7199]
        for bad in ("Эссе | сделана", "Эссе 1", "Новая | до 28:00", "- Эссе"):
            with pytest.raises(ValueError):
                records(gm, "subject Iris: Science 50", "домашка Iris: " + bad)
            assert view(gm) == initial
        records(gm, "домашка Iris: Эссе 1 | сделана", "домашка Iris: - Эссе 2")
        tasks = view(gm)["education"]["homework"]
        assert len(tasks) == 1 and tasks[0]["done"]


def test_long_jump_keeps_payout_anchor_and_prevents_duplicate_practice(tmp_path):
    fixture = school(**{"старт": 1, "выплата": 600, "домашки": [], "экзамены": []})
    restore(
        tmp_path,
        [],
        world={
            "учёба": {"Iris": fixture},
            "учёба_практика": {"Iris": {"день": 61, "предмет": "Medicine"}},
        },
        day=61,
    )
    with opened(tmp_path) as gm:
        s = act(gm, "wait 1m")
        assert s["coins"] == 250 and s["education"]["paid"] == 600 + 56 * 1440
        assert s["education"]["subjects"]["Medicine"] == 30
        assert act(gm, "wait 1m")["coins"] == 250


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("en", "Iris passed the exam in History."),
        ("ru", "Iris сдала экзамен по History."),
        ("ja", "IrisはHistoryの試験に合格した。"),
        ("zh", "Iris通过了History考试。"),
    ],
)
def test_exact_exam_among_multiple_and_unconfirmed_speech(tmp_path, lang, phrase):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(gm, "exam Iris: History | today", "exam Iris: French | today")
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = SimpleNamespace(
            chat_json=lambda *_a, **_k: {
                "narration": "Iris passed the exam. Kai passed the exam in French."
            }
        )
        assert not any(e.get("passed") for e in act(gm, "look")["education"]["exams"])
        gm.ctx.llm = SimpleNamespace(chat_json=lambda *_a, **_k: {"narration": phrase})
        exams = act(gm, "look")["education"]["exams"]
        assert exams[0].get("passed") and not exams[1].get("passed")


@pytest.mark.parametrize("score", ["15", "-5", "3/5", "3 / 5", "4,5", "4, 5", "4.5", "4. 5", "4 of 5", "4 из 5"])
def test_partial_grade_cannot_create_a_subject_or_advance_a_skill(tmp_path, score):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(gm, "exam Iris: Medicine | today")
        before = view(gm)
        with pytest.raises(ValueError):
            records(gm, "grade Iris: Medicine " + score)
        assert view(gm) == before


def test_numbered_exam_accepts_a_comma_before_the_grade(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(gm, "exam Iris: Lab 1 | today", "exam Iris: Lab 2 | tomorrow")
        records(gm, "grade Iris: Lab 2, 5")
        data = view(gm)["education"]
        assert data["grades"][-1] == "Lab 2: 5"
        assert [row["subject"] for row in data["exams"]] == ["Lab 1"]
