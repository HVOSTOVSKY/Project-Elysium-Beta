"""Check memory and assignment instructions in installed multilingual profiles."""

from contextlib import closing
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.i18n import pack, response_language


@pytest.mark.parametrize("code", ["en", "ru", "ja", "zh"])
def test_profile_language(tmp_path, monkeypatch, code):
    cfg = prepare(tmp_path, monkeypatch, "memory")
    cfg.locale = code
    prompts = []

    def chat(messages, **kwargs):
        prompts.append(messages[0]["content"])
        return SimpleNamespace(content="River builds synths.")

    with closing(App(cfg)) as app:
        mem = app.registry.plugins["memory"].instance
        monkeypatch.setattr(app.llm, "chat", chat)
        monkeypatch.setattr(app.llm, "health", lambda: (True, "ready"))
        claims = [{"slot": "work", "value": "synths", "status": "disputed"}]
        mem.pages.rebuild(1, "River", "artist", claims, llm=app.llm)
        assert response_language(cfg) in prompts[-1]
        labels = pack(code)["memory_card"]
        assert labels["disputed"] in prompts[-1]
        assert mem.pages.get(1)["prose"] == "River builds synths."
        mem.pages.rebuild(1, "Ren", "artist", claims, llm=app.llm)
        assert "Ren" in mem.pages.get(1)["facts"]
        mem.pages.rebuild(2, "River", "artist", [])
        assert labels["empty"] in mem.pages.text(2)
        mem._maybe_persona("telegram:42", force=True)
        assert response_language(cfg) in prompts[-1] and "1200" in prompts[-1]
        assert "на русском" not in prompts[-1]
        monkeypatch.setattr(app.llm, "health", lambda: (False, "offline"))
        mem._maybe_persona("telegram:43", force=True)
        assert labels["unknown"] in app.store.persona("telegram:43")["text"]


def test_page_stamp_and_length(tmp_path, monkeypatch):
    from modules.agent.memory.pages import Pages

    cfg = prepare(tmp_path, monkeypatch, "memory")
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        claims = [{"slot": "work", "value": "synths", "status": "active"}]
        pages = app.registry.plugins["memory"].instance.pages
        fake = SimpleNamespace(
            chat=lambda *a, **kw: SimpleNamespace(content="a" * 2001 + " synths")
        )
        pages.rebuild(1, "River", "artist", claims, llm=fake)
        assert "synths" in pages.text(1)
        pages.rebuild(2, "River", "artist", [])
        jp = Pages(app.store.db, cfg=SimpleNamespace(locale="ja"))
        jp.rebuild(2, "River", "artist", [])
        assert pack("ja")["memory_card"]["empty"] in jp.text(2)


def test_personal_edits_survive_refresh(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "memory")
    with closing(App(cfg)) as app:
        mem = app.registry.plugins["memory"].instance
        scope = "telegram:42"
        manual = "I prefer to be called 凛."

        def edit_during_reply(source):
            app.store.persona_set(scope, manual, manual=True)
            return "Outdated text"

        monkeypatch.setattr(mem, "_persona_model", edit_during_reply)
        mem._maybe_persona(scope, force=True)
        assert app.store.persona(scope)["text"] == manual
        monkeypatch.setattr(
            mem, "_persona_model", lambda *_: pytest.fail("overwriting manual edits")
        )
        mem._maybe_persona(scope, force=True)
        assert app.store.persona(scope)["manual"]


def test_generated_plan_and_internal_reminder(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        plan = {
            "kind": "work",
            "title": "音楽",
            "steps": ["音を聞く"],
            "requirements": ["Listen"],
            "done_when": "Checked",
        }
        row = goals.work.create("web", "web", "Listen", plan)
        goals._write_plan(row["id"])
        path = goals._plan_dir() / f"goal-{row['id']}.md"
        text = path.read_text(encoding="utf8")
        assert "generated" in text and "goal_step_done(n)" in text
        assert "- [ ] 1. 音を聞く" in text and "# 音楽" in text
        assert "Next" in goals._card(row)
        path.write_text(text.replace("[ ]", "[x]"), encoding="utf8")
        assert "goal_step_done" in goals._divergence(dict(row, plan_path=str(path)))
        assert goals._steps(row["id"])[0]["status"] == "todo"


@pytest.mark.parametrize(
    "locale,status,plan,criteria,outcome",
    [
        ("ru", "Статус:", "План", "Критерии завершения", "Результат"),
        ("en", "Status", "Plan", "Completion criteria", "Outcome"),
        ("ja", "状態", "計画", "完了条件", "結果"),
        ("zh", "状态", "计划", "完成条件", "结果"),
    ],
)
def test_plan_language_follows_profile(
    tmp_path, monkeypatch, locale, status, plan, criteria, outcome
):
    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    cfg.locale = locale
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        task = {
            "kind": "work",
            "title": "Demo",
            "steps": ["Check"],
            "requirements": ["Report"],
            "done_when": "Approved",
        }
        row = goals.work.create("web", "web", "Audit", task)
        path = goals._plan_dir() / f"goal-{row['id']}.md"
        for state in ("active", "paused", "abandoned", "done"):
            app.store.db.execute(
                "UPDATE goals SET status=?, note='Details' WHERE id=?",
                (state, row["id"]),
            )
            app.store.db.commit()
            goals._write_plan(row["id"])
            body = path.read_text(encoding="utf-8")
            assert f"{status} **{state}**" in body
            assert f"## {plan}\n- [ ] 1. Check" in body
            assert criteria in body and "Approved" in body
            assert f"## {outcome}\nDetails" in body
            assert "goal_step_done(n)" in body
