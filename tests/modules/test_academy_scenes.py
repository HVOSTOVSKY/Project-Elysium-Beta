"""Only completed, attributed lessons in accepted narration may affect a hero."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_career import records
from test_campaign_employment import act, opened, restore, view


def scene(gm, narration):
    gm.ctx.llm = SimpleNamespace(chat_json=lambda *_a, **_k: {"narration": narration})


@pytest.mark.parametrize(
    "lang,lesson,other",
    [
        (
            "en",
            "Kai completed a field medicine lesson.",
            "Kai completed a teaching lesson.",
        ),
        (
            "ru",
            "Kai завершила занятие по полевой медицине.",
            "Kai завершила занятие по педагогике.",
        ),
        ("ja", "Kaiは野外医療の実習を終えた。", "Kaiは教育学の実習を終えた。"),
        ("zh", "Kai完成了野外医疗实训。", "Kai完成了教育学实训。"),
    ],
)
def test_actor_course_and_one_lesson_per_narration(tmp_path, lang, lesson, other):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(
            gm,
            "academy Iris: teaching",
            "academy Kai: medicine",
            "education Kai: college",
        )
        gm.gm_mode("bay", "narrated")
        scene(gm, other)
        assert act(gm, "look", "Kai")["academy"]["progress"] == 0
        scene(gm, lesson + " " + lesson)
        s = act(gm, "look", "Kai")
        assert s["academy"]["progress"] == 10
        assert s["levels"]["медицина"] == 2
        assert s["education"]["kind"] == "college" and not s["education"]["grades"]
        assert view(gm)["academy"]["progress"] == 0
        assert s["hour"] == 12
        s = act(gm, "education practicum medicine", "Kai")
        assert s["academy"]["progress"] == 20 and s["levels"]["медицина"] == 4
        gm.rewind("bay", s["revision"], steps=2)
        assert view(gm, "Kai")["academy"]["progress"] == 0


def test_failed_retry_replayed_once_and_only_in_actor_context(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(gm, "academy Kai: investigation")
        gm.gm_mode("bay", "narrated")
        gm.ctx.llm = None
        s = act(gm, "look", "Kai")
        assert s.get("scene_retry") and s["academy"]["progress"] == 0
        scene(gm, "You finished the academy lesson.")
        gm.retry_narration("bay", s["revision"])
        assert view(gm, "Kai")["academy"]["progress"] == 10
        assert json.loads(gm.retry_narration("bay", s["revision"]))["error"] == "stale"
        assert view(gm, "Kai")["academy"]["progress"] == 10
        assert not view(gm).get("academy")


def test_quotes_plans_questions_different_people_and_ambiguous_class(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        records(
            gm,
            "academy Iris: teaching",
            "education Iris: college",
            "exam Iris: History | today",
        )
        gm.gm_mode("bay", "narrated")
        scene(
            gm,
            "“Last week. Iris completed a teaching lesson. Iris passed the exam in History. Good.” "
            "Iris will complete a teaching lesson. Iris did not finish the academy lesson. "
            "Iris completed a teaching lesson? Kai completed a teaching lesson. Iris completed a lesson.",
        )
        s = act(gm, "look")
        assert not s["academy"]["progress"]
        assert not s["education"]["exams"][0].get("passed")
        scene(gm, "Iris completed a teaching lesson. Iris passed the exam in History.")
        s = act(gm, "look")
        assert s["academy"]["progress"] == 10 and s["education"]["exams"][0]["passed"]


@pytest.mark.parametrize(
    "lang,report",
    [
        ("ru", "Ты завершила занятие в академии."),
        ("en", "You completed the academy lesson."),
        ("ja", "あなたは専門課程の実習を終えた。"),
        ("zh", "你完成了专业课程实训。"),
    ],
)
def test_opt_out_blocks_lesson_credit_and_reenable_restores_it(tmp_path, lang, report):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        records(gm, "academy Kai: teaching")
        gm.gm_mode("bay", "narrated")
        scene(gm, report)
        for progress in (0, 10):
            gm.panel_action(
                "bay", view(gm)["revision"], "system_toggle", {"name": "education"}
            )
            state = act(gm, "look", "Kai")
            assert state["academy"]["progress"] == progress
            assert not view(gm).get("academy")
        assert state["levels"]["убеждение"] == 2
