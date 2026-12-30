"""Check the committed lesson and its sources after an interrupted decision."""

import json

import pytest

from ely.core.learning import Outcome
from ely.core.store import Store
from modules.agent.memory.learning import Learning


def observe(db, key):
    return db.observe(Outcome(key, "default", "desk", key, None, "check", "validated",
                              [{"ref": "source:" + key}], "Checked locally", "", 1))


@pytest.fixture
def lesson(tmp_path):
    store = Store(tmp_path / "learning.db")
    try:
        db = Learning(store)
        active = db.propose("default", "catalog", "original", "", [observe(db, "old")])
        assert db.review(active, "default", accept=True, source="owner:initial")
        yield db, active, [observe(db, "one"), observe(db, "two")]
    finally:
        store.db.close()


def block(db, operation):
    db.db.execute(f"CREATE TEMP TRIGGER skip BEFORE {operation} BEGIN SELECT RAISE(IGNORE); END")


def reopen(tmp_path):
    store = Store(tmp_path / "learning.db")
    try:
        db = Learning(store)
        assert db.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        return [(r[0], r[1]) for r in db.db.execute(
            "SELECT rule,status FROM learning_lessons ORDER BY id")], len(db.pending("default"))
    finally:
        store.db.close()


def decide(db, new, mode):
    if mode == "owner":
        return db.review(new, "default", accept=True, source="owner:next")
    return db.confirm_checked(new, "default", lambda lesson, observations: bool(observations))


@pytest.mark.parametrize("mode", ["checker", "owner"])
@pytest.mark.parametrize("status", ["superseded", "validated"])
def test_interrupted_replacement_preserves_active_version(lesson, tmp_path, status, mode):
    db, old, refs = lesson
    new = db.propose("default", "catalog", "replacement", "", refs)
    before = [db.get(old), db.get(new)]
    block(db, f"UPDATE ON learning_lessons WHEN NEW.status='{status}'")
    with db.db.transaction("outer"):
        assert not decide(db, new, mode)
        assert [db.get(old), db.get(new)] == before
        observe(db, "unrelated")
    assert reopen(tmp_path) == ([("original", "validated"), ("replacement", "candidate")], 1)
    db.db.execute("DROP TRIGGER skip")
    assert decide(db, new, mode)
    assert not decide(db, new, mode)
    assert reopen(tmp_path) == ([("original", "superseded"), ("replacement", "validated")], 1)


@pytest.mark.parametrize("mode", ["checker", "owner"])
@pytest.mark.parametrize("damage", ["absent", "guest", "invalid", "deep", "object", "empty", "mixed", "duplicated"])
def test_cannot_accept_an_incomplete_evidence_list(lesson, tmp_path, damage, mode):
    db, old, refs = lesson
    new = db.propose("default", "catalog", "replacement", "", refs)
    with db.db.transaction():
        if damage == "absent":
            db.db.execute("DELETE FROM learning_observations WHERE id=?", (refs[1],))
        elif damage == "guest":
            db.db.execute("UPDATE learning_observations SET scope='guest' WHERE id=?", (refs[1],))
        else:
            raw = {"invalid": "{", "deep": "[" * 5000 + "]" * 5000,
                   "object": json.dumps({refs[0]: 1}), "empty": "[]",
                   "mixed": json.dumps([refs[0], None]), "duplicated": json.dumps([refs[0]] * 2)}[damage]
            db.db.execute("UPDATE learning_lessons SET evidence=? WHERE id=?", (raw, new))
    before = [db.get(old), db.get(new)]
    assert not decide(db, new, mode)
    assert [db.get(old), db.get(new)] == before
    assert reopen(tmp_path)[0] == [("original", "validated"), ("replacement", "candidate")]


@pytest.mark.parametrize("stage", ["insert", "second"])
def test_no_phantom_id_or_half_consumed_sources(lesson, tmp_path, stage):
    db, old, refs = lesson
    block(db, "INSERT ON learning_lessons" if stage == "insert"
          else f"UPDATE ON learning_observations WHEN OLD.id='{refs[1]}'")
    with pytest.raises(ValueError):
        db.propose("default", "catalog", "replacement", "", refs)
    assert reopen(tmp_path) == ([("original", "validated")], 2)
    db.db.execute("DROP TRIGGER skip")
    assert db.propose("default", "catalog", "replacement", "", refs) > old
    assert reopen(tmp_path) == ([("original", "validated"), ("replacement", "candidate")], 0)


def test_denied_retirement_is_not_reported_as_saved(lesson, tmp_path):
    db, old, _ = lesson
    block(db, "UPDATE ON learning_lessons")
    assert not db.review(old, "default", accept=False, source="owner:removed")
    assert reopen(tmp_path) == ([("original", "validated")], 2)


def test_unverified_sources_are_not_passed_to_checker(lesson):
    db, _, refs = lesson
    new = db.propose("default", "catalog", "replacement", "", refs)
    db.db.execute("DELETE FROM learning_observations WHERE id=?", (refs[1],))
    assert not db.confirm_checked(new, "default", lambda *_: pytest.fail("partial evidence"))


def test_checker_sees_unique_sources_in_proposal_order(lesson):
    db, old, refs = lesson
    new = db.propose("default", "catalog", "replacement", "", [refs[1], refs[0], refs[1]])
    assert db.confirm_checked(new, "default", lambda row, sources: [r["id"] for r in sources] == refs[::-1])
    assert db.get(old)["status"] == "superseded"
    assert db.review(new, "default", accept=False, source="owner:removed")
    assert db.get(new)["status"] == "retired"


@pytest.mark.parametrize("damage", ["{", "null", '{"checker":"training"}', '[null,1,"missing"]', "deep"])
def test_training_check_skips_unreadable_history(lesson, tmp_path, damage):
    db, _, _ = lesson
    checker = "coding-dedupe-training-v1"
    proof = [{"checker": checker, "code_hash": "trained"}]

    def record(key, scope="default", status="validated"):
        return db.observe(Outcome(key, scope, "desk", key, None, "coding", status,
                                  proof, "Practice", "", 1))

    broken = record("broken")
    raw = "[" * 5000 + "]" * 5000 if damage == "deep" else damage
    with db.db.transaction():
        db.db.execute("UPDATE learning_observations SET evidence=? WHERE id=?", (raw, broken))
    record("failed", status="failed")
    record("foreign", scope="other")
    assert not db.coding_trained("default", checker, "trained")
    good = record("successful")
    with db.db.transaction():
        db.db.execute("UPDATE learning_observations SET processed=1 WHERE id=?", (good,))

    store = Store(tmp_path / "learning.db")
    try:
        history = Learning(store)
        assert history.coding_trained("default", checker, "trained")
        assert not history.coding_trained("default", checker, "different")
        assert not history.coding_trained("default", "coding-api-training-v1", "trained")
        assert history.db.execute(
            "SELECT evidence FROM learning_observations WHERE id=?", (broken,)).fetchone()[0] == raw
    finally:
        store.db.close()
