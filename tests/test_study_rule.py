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


def reviewed_step(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    context = json.loads(goals.projects.get(key)["done_when"])
    lesson = memory.propose("default", "Cache missing", "Check path", "Local", context["evidence"])
    assert memory.review(lesson, "default", accept=True, source="owner")
    assert memory.store.add_candidate("Check the cache", scope="default", status="self_note")
    intention = memory.db.execute(
        "SELECT id FROM fact_candidates WHERE scope='default' AND status='self_note' AND text=?",
        ("Check the cache",)).fetchone()[0]
    memory.db.execute("UPDATE goals SET intention_id=? WHERE id=?", (intention, key))
    memory.db.execute("UPDATE goal_steps SET status='done' WHERE goal_id=? AND n<3", (key,))
    memory.db.commit()
    return will, goals, memory, key, calls, dict(context, lesson_id=lesson, completes_intention=True)


@pytest.mark.parametrize("restore", [True, False])
@pytest.mark.parametrize("fault", ["wrong_scope", "wrong_session", "not_an_id", "invalid_json", "criteria"])
def test_invalid_lesson_link_never_completes_a_project_or_intention(project, restore, fault):
    will, goals, memory, key, calls, context = reviewed_step(project)
    records = {
        "wrong_scope": [json.dumps(dict(context, scope="visitor"))],
        "wrong_session": [json.dumps(dict(context, session=s)) for s in ("s2", "", None)],
        "not_an_id": [json.dumps(dict(context, lesson_id=i)) for i in (True, "1", 1.0, [], {}, 2**63, -1, 0, 99, None)],
        "criteria": [json.dumps(dict(context, **fields)) for fields in (
            {"type": "task"}, {"scope": None}, {"evidence": {}}, {"evidence": [None]},
            {"completes_intention": "false"},
        )],
        "invalid_json": ["null", "[]", "[" * 2000 + "]" * 2000, "{"],
    }
    for raw in records[fault]:
        memory.db.execute("UPDATE goals SET status=?, done_when=? WHERE id=?",
                          ("blocked" if restore else "active", raw, key))
        memory.db.commit()
        before = goals.projects.get(key)
        if restore:
            will.reconcile_learning(goals, memory, 101)
        else:
            will.run_learning_step(key, now=101)
        assert goals.projects.get(key) == before
        assert memory.db.execute("SELECT status FROM goal_steps WHERE goal_id=? AND n=3",
                                 (key,)).fetchone()[0] == "todo"
        assert memory.db.execute("SELECT status FROM fact_candidates WHERE id=?",
                                 (before["intention_id"],)).fetchone()[0] == "self_note"
    assert not calls


def test_bad_criteria_do_not_block_a_reviewed_neighbour(project):
    will, goals, memory, key, calls, context = reviewed_step(project)
    memory.db.execute("UPDATE goals SET status='blocked', done_when='[]' WHERE id=?", (key,))
    memory.db.commit()
    before = goals.projects.get(key)
    good = goals.projects.start("Second", ["Evidence", "Rule", "Review"], scope="will",
                                intention_id=None, budget_steps=3,
                                done_when=json.dumps(dict(context, session="s")))["id"]
    assert key != good
    memory.db.execute("UPDATE goal_steps SET status='done' WHERE goal_id=? AND n<3", (good,))
    memory.db.execute("UPDATE goals SET status='blocked',spent_steps=3 WHERE id=?", (good,))
    memory.db.commit()
    for now in (101, 102):
        will.reconcile_learning(goals, memory, now)
        assert goals.projects.get(key) == before
        assert goals.projects.get(good)["status"] == "done"
        assert goals.projects.get(good)["spent_steps"] == 3
    assert not calls


@pytest.mark.parametrize("restore", [True, False])
def test_matching_review_completes_only_once(project, restore):
    will, goals, memory, key, calls, context = reviewed_step(project)
    memory.db.execute("UPDATE goals SET status=?, done_when=? WHERE id=?",
                      ("blocked" if restore else "active", json.dumps(dict(context, session="s")), key))
    memory.db.commit()
    if not restore:
        will.run_learning_step(key, now=101)
    will.reconcile_learning(goals, memory, 102)
    done = goals.projects.get(key)
    assert done["status"] == "done" and done["spent_steps"] == (0 if restore else 1)
    assert memory.db.execute("SELECT status FROM fact_candidates WHERE id=?",
                             (done["intention_id"],)).fetchone()[0] == "self_note_done"
    will.reconcile_learning(goals, memory, 103)
    assert goals.projects.get(key) == done
    assert not calls


def pending_experience(memory):
    return memory.observe(Outcome("fresh", "default", "s", "fresh", None, "tool", "failed",
                                  [], "Empty export", "Verify the file", 2))


@pytest.mark.parametrize("fault", ["criteria", "session", "absent", "missing_id", "no_step"])
def test_learning_queue_pauses_bad_project_and_picks_fresh_evidence(project, fault):
    will, goals, memory, key, calls, context = reviewed_step(project)
    if fault == "missing_id":
        del context["lesson_id"]
    elif fault == "absent":
        context["lesson_id"] += 1
    elif fault == "session":
        context["session"] = "another"
    elif fault == "no_step":
        del context["lesson_id"]
        memory.db.execute("DELETE FROM goal_steps WHERE goal_id=?", (key,))
    raw = "[]" if fault == "criteria" else json.dumps(context)
    memory.db.execute("UPDATE goals SET done_when=?, spent_steps=2 WHERE id=?", (raw, key))
    memory.db.commit()
    before = goals.projects.get(key)
    fresh = pending_experience(memory)
    chosen = will.learning_choice(101)
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and paused["note"] and "another" not in paused["note"]
    for field in ("done_when", "spent_steps", "budget_steps", "failures", "intention_id"):
        assert paused[field] == before[field]
    assert memory.db.execute("SELECT status FROM fact_candidates WHERE id=?",
                             (paused["intention_id"],)).fetchone()[0] == "self_note"
    assert chosen["id"] != key and json.loads(chosen["done_when"])["evidence"] == [fresh]
    assert will.learning_choice(102)["id"] == chosen["id"]
    assert goals.projects.get(key) == paused and not calls
    if fault == "session":
        context["session"] = "s"
        memory.db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
        memory.db.commit()
        assert will.learning_choice(103)["id"] == chosen["id"]
        assert goals.projects.get(key)["status"] == "done"


def test_damaged_project_is_untouched_until_its_lease_expires(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    assert goals.projects.claim(key, now=101, ttl=100)
    memory.db.execute("UPDATE goals SET done_when='null' WHERE id=?", (key,))
    memory.db.commit()
    fresh = pending_experience(memory)
    leased = goals.projects.get(key)
    assert not will.learning_choice(200)
    assert goals.projects.get(key) == leased
    assert fresh in {r["id"] for r in memory.pending("default")}
    chosen = will.learning_choice(201)
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and not paused["lease_token"] and not paused["lease_until"]
    assert paused["spent_steps"] == leased["spent_steps"]
    assert json.loads(chosen["done_when"])["evidence"] == [fresh]
    assert not calls


def test_valid_study_retry_keeps_its_priority(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    memory.db.execute("UPDATE goals SET retry_at=130 WHERE id=?", (key,))
    memory.db.commit()
    fresh = pending_experience(memory)
    before = goals.projects.get(key)
    assert not will.learning_choice(129)
    assert will.learning_choice(130)["id"] == key
    assert goals.projects.get(key) == before
    assert fresh in {r["id"] for r in memory.pending("default")} and not calls


@pytest.mark.parametrize("field,bad", [
    ("spent_steps", None), ("spent_steps", -1), ("budget_steps", "broken"),
    ("budget_steps", 1.5), ("failures", "broken"), ("failures", -1),
    ("failures", 99), ("retry_at", "later"), ("retry_at", float("inf")),
    ("lease_until", "later"), ("lease_until", float("inf")),
])
def test_malformed_study_schedule_is_paused_without_spending(project, field, bad):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    memory.db.execute(f"UPDATE goals SET {field}=? WHERE id=?", (bad, key))
    memory.db.commit()
    before = goals.projects.get(key)
    fresh = pending_experience(memory)
    assert will.run_learning_step(key, now=101) == before
    choice = will.learning_choice(102)
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and paused["note"]
    for name in ("done_when", "intention_id", "spent_steps", "budget_steps", "failures", "retry_at"):
        assert paused[name] == before[name]
    assert choice["id"] != key and json.loads(choice["done_when"])["evidence"] == [fresh]
    assert will.learning_choice(103)["id"] == choice["id"]
    assert goals.projects.get(key) == paused and not calls


def test_invalid_expiry_with_worker_token_is_not_reclaimed(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    assert goals.projects.claim(key, now=100, ttl=100)
    memory.db.execute("UPDATE goals SET lease_until='unknown' WHERE id=?", (key,))
    memory.db.commit()
    fresh = pending_experience(memory)
    leased = goals.projects.get(key)
    assert not will.learning_choice(101)
    assert will.run_learning_step(key, now=102) == leased
    assert goals.projects.get(key) == leased and not calls
    assert fresh in {item["id"] for item in memory.pending("default")}


@pytest.mark.parametrize("fault", ["scope", "session", "mixed", "excess", "surrogate"])
def test_broken_study_source_stays_pending_in_its_original_chat(project, fault):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    context = json.loads(goals.projects.get(key)["done_when"])
    guest = memory.pending("visitor")[0]["id"]
    if fault == "scope":
        context["evidence"] = [guest]
    elif fault == "mixed":
        context["evidence"].append(guest)
    elif fault == "session":
        context["session"] = "another"
    elif fault == "excess":
        context["evidence"] *= 9
    else:
        context["evidence"] = [chr(0xd800)]
    raw = json.dumps(context)
    memory.db.execute("UPDATE goals SET done_when=? WHERE id=?", (raw, key))
    memory.db.commit()
    before = goals.projects.get(key)
    pending = memory.pending("visitor")
    will.run_learning_step(key, now=101)
    assert memory.pending("visitor") == pending
    assert goals.projects.get(key) == before
    fresh = pending_experience(memory)
    chosen = will.learning_choice(102)
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and paused["done_when"] == raw
    assert paused["spent_steps"] == before["spent_steps"] and not paused["lease_token"]
    assert chosen["id"] != key and json.loads(chosen["done_when"])["evidence"] == [fresh]
    assert memory.pending("visitor") == pending and not calls


def test_declined_scope_never_consumes_another_chats_observation(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    pending = memory.pending("visitor")
    context = json.loads(goals.projects.get(key)["done_when"])
    context.update(scope="visitor", evidence=[pending[0]["id"]])
    memory.db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
    memory.db.commit()
    will.run_learning_step(key, now=101)
    assert memory.pending("visitor") == pending and not calls
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


def test_a_study_does_not_remark_an_observation_after_its_scope_changes(project):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    context = json.loads(goals.projects.get(key)["done_when"])
    source = context["evidence"][0]
    original = will._ask

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        memory.db.execute("UPDATE learning_observations SET scope='visitor', processed=0 WHERE id=?", (source,))
        memory.db.commit()
        return result

    will._ask = changed
    will.run_learning_step(key, now=101)
    assert source in {item["id"] for item in memory.pending("visitor")}
    assert calls == ["research"]
    assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 0


@pytest.mark.parametrize("fault", ["deleted", "other_owner"])
def test_queue_skips_unavailable_local_experience_without_spending_a_step(project, fault):
    will, memory, key, calls, _ = project
    goals, _ = will._learning_services()
    context = json.loads(goals.projects.get(key)["done_when"])
    if fault == "deleted":
        memory.db.execute("DELETE FROM learning_observations WHERE id=?", (context["evidence"][0],))
    else:
        context.update(scope="visitor", evidence=[memory.pending("visitor")[0]["id"]])
        memory.db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
    memory.db.commit()
    original = goals.projects.get(key)
    fresh = pending_experience(memory)
    guest = memory.pending("visitor")
    chosen = will.learning_choice(101)
    assert json.loads(chosen["done_when"])["evidence"] == [fresh]
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and paused["done_when"] == original["done_when"]
    assert paused["spent_steps"] == 0 and not calls and memory.pending("visitor") == guest


def test_queue_rechecks_local_experience_when_creating_a_project(project, monkeypatch):
    will, memory, key, calls, _ = project
    memory.db.execute("UPDATE goals SET status='blocked' WHERE id=?", (key,))
    memory.db.commit()
    fresh = pending_experience(memory)
    read = memory.pending

    def switch_scope(*args, **kwargs):
        rows = read(*args, **kwargs)
        if any(item["id"] == fresh for item in rows):
            memory.db.execute("UPDATE learning_observations SET scope='visitor' WHERE id=?", (fresh,))
            memory.db.commit()
        return rows

    monkeypatch.setattr(memory, "pending", switch_scope)
    assert not will.learning_choice(101)
    assert fresh in {r["id"] for r in read("visitor")}
    assert not memory.db.execute("SELECT 1 FROM goals WHERE scope='will' AND status='active'").fetchone()
    assert not calls


@pytest.mark.parametrize("fault", ["empty", "first", "review", "gap", "unfinished", "guest", "surrogate"])
def test_verified_lesson_cannot_bypass_a_broken_study(project, fault):
    will, goals, memory, key, calls, context = reviewed_step(project)
    db = memory.db
    if fault == "empty":
        db.execute("DELETE FROM goal_steps WHERE goal_id=?", (key,))
    elif fault in ("first", "review"):
        db.execute("DELETE FROM goal_steps WHERE goal_id=? AND n=?", (key, 1 if fault == "first" else 3))
    elif fault == "gap":
        db.execute("UPDATE goal_steps SET n=4 WHERE goal_id=? AND n=2", (key,))
    elif fault == "unfinished":
        db.execute("UPDATE goal_steps SET status='todo' WHERE goal_id=? AND n=1", (key,))
    elif fault == "guest":
        context["evidence"] = [memory.pending("visitor")[0]["id"]]
    else:
        context["evidence"] = [chr(0xd800)]
    db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
    db.commit()
    before = goals.projects.get(key)
    fresh = pending_experience(memory)
    will.reconcile_learning(goals, memory, 101)
    assert goals.projects.get(key) == before
    assert will.run_learning_step(key, now=102) == before
    choice = will.learning_choice(103)
    assert json.loads(choice["done_when"])["evidence"] == [fresh]
    paused = goals.projects.get(key)
    assert paused["status"] == "blocked" and paused["spent_steps"] == 0
    assert db.execute("SELECT status FROM fact_candidates WHERE id=?",
                      (before["intention_id"],)).fetchone()[0] == "self_note"
    assert not calls


@pytest.mark.parametrize("table", ["goal_steps", "goals", "fact_candidates"])
def test_recovery_retries_the_entire_review_after_a_skipped_write(project, table):
    will, goals, memory, key, calls, context = reviewed_step(project)
    db = memory.db
    db.execute("UPDATE goals SET status='blocked',done_when=? WHERE id=?", (json.dumps(context), key))
    db.execute(f"CREATE TEMP TRIGGER skip_write BEFORE UPDATE OF status ON {table} "
               "BEGIN SELECT RAISE(IGNORE); END")
    db.commit()
    before = goals.projects.get(key)

    def intention():
        return db.execute("SELECT status FROM fact_candidates WHERE id=?",
                          (before["intention_id"],)).fetchone()[0]

    will.reconcile_learning(goals, memory, 101)
    assert goals.projects.get(key) == before
    assert db.execute("SELECT status FROM goal_steps WHERE goal_id=? AND n=3", (key,)).fetchone()[0] == "todo"
    assert intention() == "self_note"
    db.execute("DROP TRIGGER skip_write")
    db.commit()
    will.reconcile_learning(goals, memory, 102)
    assert goals.projects.get(key)["status"] == "done"
    assert intention() == "self_note_done" and not calls


@pytest.mark.parametrize("table", ["goal_steps", "goals", "fact_candidates"])
def test_direct_review_is_retryable_when_one_write_is_ignored(project, table):
    will, goals, memory, key, calls, context = reviewed_step(project)
    db = memory.db
    db.execute("UPDATE goals SET done_when=? WHERE id=?", (json.dumps(context), key))
    db.execute(f"CREATE TEMP TRIGGER skip_write BEFORE UPDATE OF status ON {table} "
               "WHEN NEW.status IN ('done','self_note_done') BEGIN SELECT RAISE(IGNORE); END")
    db.commit()
    before = goals.projects.get(key)
    result = will.run_learning_step(key, now=101)
    assert result["status"] != "done" and not result["lease_token"]
    assert result["spent_steps"] == before["spent_steps"]
    assert db.execute("SELECT status FROM goal_steps WHERE goal_id=? AND n=3", (key,)).fetchone()[0] == "todo"
    assert db.execute("SELECT status FROM fact_candidates WHERE id=?",
                      (before["intention_id"],)).fetchone()[0] == "self_note"
    db.execute("DROP TRIGGER skip_write")
    db.commit()
    will.reconcile_learning(goals, memory, 201)
    assert goals.projects.get(key)["status"] == "done" and not calls
