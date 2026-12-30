"""Exercise evidence collection and bounded structured reflection."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from ely.core.learning import Outcome
from ely.core.llm import LLM, Reply
from ely.kernel import Config, Event


@pytest.fixture()
def project(tmp_path, monkeypatch):
    from test_workstation_port import prepare
    from ely.app import App

    app = App(prepare(tmp_path, monkeypatch, "will verify goals memory"))
    will = app.registry.services["will"]
    memory = app.registry.plugins["memory"].instance.learning
    assert app.registry.plugins["goals"].instance
    assert will._learning_services()[1] is memory
    assert "default" in will.owner_scopes()
    will.intentions = lambda: []
    memory.observe(Outcome("source", "default", "s", "turn", None, "tool", "failed",
                           [], "Cache file missing", "Check the path", 1))
    memory.observe(Outcome("other", "visitor", "s2", "t2", None, "tool", "validated",
                           [], "not for this request", "private", 2))
    goal = will.learning_choice(100)
    calls = []
    cfg = Config()
    cfg.paths.home = tmp_path
    answer = SimpleNamespace(data={"trigger": "File not found", "rule": "Check the path",
                                   "limits": "Local cache files only"}, interrupt=False)

    def study(**kwargs):
        assert kwargs["scope"] == "will" and kwargs["session_id"].startswith("will-learning-")
        agent = SimpleNamespace(cfg=cfg, llm=LLM(cfg.model), abort=threading.Event(),
                                should_stop=lambda: False, close=lambda: None)
        def ask(prompt):
            calls.append("research")
            assert "Cache file missing" in prompt and "not for this request" not in prompt
            return SimpleNamespace(text="Проверила путь, файл отсутствует.", stopped="")
        agent.ask = ask
        return agent

    def chat(self, messages, **kwargs):
        calls.append("rule")
        assert "not for this request" not in repr(messages)
        assert "Cache file missing" in repr(messages)
        assert not kwargs.get("tools")
        schema = kwargs["response_format"]["json_schema"]["schema"]
        assert set(schema["required"]) == {"trigger", "rule", "limits"}
        assert schema["additionalProperties"] is False
        assert 0 < kwargs["max_tokens"] <= 600
        assert 0 < kwargs["deadline"] - time.monotonic() <= 120
        if answer.interrupt:
            will.learning_foreground(Event("turn.opening", {"scope": "default", "turn_id": "other"}))
            assert kwargs["abort"].is_set()
        return Reply(content=json.dumps(answer.data), finish="stop")

    monkeypatch.setattr(will.app, "agent", study, raising=False)
    monkeypatch.setattr(LLM, "chat", chat)
    try:
        yield will, memory, goal["id"], calls, answer
    finally:
        app.close()


def test_prose_research_then_schema_then_review(project):
    will, memory, key, calls, _ = project
    step1 = will.run_learning_step(key, now=101)
    assert step1["failures"] == 0, step1["note"]
    assert calls == ["research"]
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0
    step2 = will.run_learning_step(key, now=102)
    assert step2["failures"] == 0, step2["note"]
    assert calls == ["research", "rule"]
    lesson = json.loads(step2["done_when"])["lesson_id"]
    assert memory.get(lesson)["status"] == "candidate"
    assert memory.get(lesson)["scope"] == "default"
    assert not memory.application(lesson, "default", "early")
    assert will.run_learning_step(key, now=103)["status"] == "blocked"
    assert memory.review(lesson, "default", accept=True, source="owner")
    assert memory.application(lesson, "default", "later")
    assert calls == ["research", "rule"]


@pytest.mark.parametrize("invalid", [None, {"trigger": "when", "rule": "x", "limits": " "},
                                      {"trigger": "when", "rule": "x", "limits": "test", "status": "validated"}])
def test_invalid_rule_keeps_evidence_and_has_bounded_retries(project, invalid):
    will, memory, key, calls, answer = project
    answer.data = invalid
    assert will.run_learning_step(key, now=101)["failures"] == 0
    failed = will.run_learning_step(key, now=102)
    assert failed["failures"] == 1
    again = will.run_learning_step(key, now=failed["retry_at"] + 1)
    assert again["status"] == "blocked"
    assert calls == ["research", "rule", "rule"]
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_live_chat_interrupts_rule_without_spending_an_attempt(project):
    will, memory, key, calls, answer = project
    answer.interrupt = True
    first = will.run_learning_step(key, now=101)
    second = will.run_learning_step(key, now=102)
    assert calls == ["research", "rule"]
    assert second["spent_steps"] == first["spent_steps"]
    assert second["failures"] == 0 and second["status"] == "active"
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_missing_evidence_does_not_become_a_rule(project):
    will, memory, key, calls, _ = project
    assert will.run_learning_step(key, now=101)["failures"] == 0
    memory.db.execute("DELETE FROM learning_observations WHERE scope='default'")
    memory.db.commit()
    failed = will.run_learning_step(key, now=102)
    assert failed["failures"] == 1
    assert calls == ["research"]
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_private_scope_is_checked_before_a_second_request(project):
    will, memory, key, calls, _ = project
    assert will.run_learning_step(key, now=101)["failures"] == 0
    will.owner_scopes = lambda: []
    failed = will.run_learning_step(key, now=102)
    assert failed["failures"] == 1
    assert calls == ["research"]
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_research_text_alone_cannot_supply_evidence(project):
    will, memory, key, calls, _ = project
    context = json.loads(memory.db.execute("SELECT done_when FROM goals WHERE id=?", (key,)).fetchone()[0])
    context.update(scope="will", evidence=[])
    memory.db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
    memory.db.commit()
    first = will.run_learning_step(key, now=101)
    assert calls == ["research"]
    assert first["failures"] == 1
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_collected_evidence_does_not_consume_a_research_request(project):
    will, memory, key, calls, _ = project
    memory.db.execute("UPDATE learning_observations SET evidence=? WHERE scope='default'",
                      (json.dumps([{"type": "journal", "ref": "s:turn"}]),))
    memory.db.commit()
    assert will.run_learning_step(key, now=101)["failures"] == 0
    assert calls == []
    assert will.run_learning_step(key, now=102)["failures"] == 0
    assert calls == ["rule"]
    assert memory.db.execute("SELECT status FROM learning_lessons").fetchone()[0] == "candidate"


@pytest.mark.parametrize("proof", [
    {"ref": "   "}, {"ref": True}, {"ref": ["s:turn"]}, {"checker": 1}, {"checker": "   "},
])
def test_empty_or_malformed_proof_cannot_skip_research(project, proof):
    will, memory, key, calls, _ = project
    memory.db.execute("UPDATE learning_observations SET evidence=? WHERE scope='default'",
                      (json.dumps([proof]),))
    memory.db.commit()
    assert will.run_learning_step(key, now=101)["failures"] == 0
    assert calls == ["research"]


def test_shared_observations_skip_broken_rows_without_consuming_them(project):
    from plugins.will.learning_projects import shared_observations

    _, memory, _, calls, _ = project
    room = "tg:27"

    def add(key, evidence, session="web-local"):
        return memory.observe(Outcome(str(key), room, session, "turn", None, "tool", "failed",
                                      evidence, "Cache file missing", "Check file", key))

    for n in range(12):
        add(n, [{"ref": "  "}, {"checker": False}])
    add(12, [{"ref": "unrelated"}], "other-session")
    for n, (column, value) in enumerate([
        ("summary", b"not text"), ("next_step", b"not text"),
        ("evidence", "[" * 2000 + "]" * 2000),
    ], 13):
        key = add(n, [{"ref": "s:turn"}])
        memory.db.execute(f"UPDATE learning_observations SET {column}=? WHERE id=?", (value, key))
    memory.db.commit()
    valid = [add(16, [{"ref": "s:turn"}]), add(17, [{"checker": "artifact-format-v1"}])]
    assert [row["id"] for row in shared_observations(memory, room, "web-local")] == valid
    assert len(memory.pending(room, limit=50)) == 18
    assert not calls
