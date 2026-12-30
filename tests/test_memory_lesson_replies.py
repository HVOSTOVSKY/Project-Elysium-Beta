"""Direct lesson commands follow profile language and only report stored decisions."""

from types import SimpleNamespace

import pytest

from ely.core.learning import Outcome
from ely.core.store import Store
from ely.i18n import pack
from ely.kernel import Event
from modules.agent.memory.learning import Learning
from modules.agent.memory.plugin import MemoryPlugin


@pytest.fixture(params=["ru", "en", "ja", "zh"])
def inbox(tmp_path, request):
    store = Store(tmp_path / "lessons.db")
    try:
        memory = MemoryPlugin.__new__(MemoryPlugin)
        memory.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=request.param))
        memory.learning = db = Learning(store)
        memory.store = store
        memory._learning_turns = {}
        def propose(scope):
            obs = db.observe(Outcome("a", scope, "s", "o", None, "check", "validated",
                                     [{"ref": "test"}], "Checked", "", 1))
            return db.propose(scope, "playlist", "check every item", "", [obs])
        yield memory, pack(request.param)["ui"], propose("default"), propose("guest")
    finally:
        store.db.close()


def command(memory, text, role="admin"):
    event = Event("turn.start", {"scope": "default", "session": "s", "role": role,
                                "turn_id": "command", "text": "/lesson " + text})
    memory.learning_start(event)
    assert event.cancelled == (role == "admin")
    return event.get("reply")


def test_localized_owner_decisions_and_unavailable_ids(inbox):
    memory, ui, lesson, private = inbox
    assert command(memory, f"accept {private}") == ui["lesson_missing"]
    assert command(memory, "accept 9999") == ui["lesson_missing"]
    assert command(memory, f"accept {lesson}") == ui["lesson_saved"]
    assert command(memory, f"accept {lesson}") == ui["lesson_missing"]
    assert command(memory, f"reject {lesson}") == ui["lesson_saved"]
    assert memory.learning.get(lesson)["status"] == "retired"
    assert memory.learning.get(private)["status"] == "candidate"


def test_no_acknowledgement_when_review_not_persisted(inbox):
    memory, ui, lesson, _ = inbox
    memory.learning.db.execute("CREATE TEMP TRIGGER skip BEFORE UPDATE ON learning_lessons "
                               "BEGIN SELECT RAISE(IGNORE); END")
    assert command(memory, f"accept {lesson}") == ui["lesson_missing"]
    assert memory.learning.get(lesson)["status"] == "candidate"


def test_direct_feedback_checks_application_and_scope(inbox):
    memory, ui, lesson, private = inbox
    db = memory.learning
    assert db.review(lesson, "default", accept=True, source="owner:1")
    assert db.review(private, "guest", accept=True, source="guest:1")
    assert db.application(lesson, "default", "applied", session="s")
    assert db.application(private, "guest", "other", session="g")
    assert command(memory, "feedback missing failed") == ui["lesson_missing"]
    assert command(memory, "feedback other failed") == ui["lesson_missing"]
    assert command(memory, "feedback applied helped") == ui["lesson_saved"]
    assert command(memory, "feedback applied failed") == ui["lesson_saved"]
    assert db.get(private)["status"] == "validated"
    assert db.get(lesson)["status"] == "retired"
    assert not memory._learning_turns


def test_guest_cannot_confirm_through_direct_command(inbox):
    memory, _, lesson, __ = inbox
    assert not command(memory, f"accept {lesson}", role="guest")
    assert memory.learning.get(lesson)["status"] == "candidate"


@pytest.mark.parametrize("table", ["learning_applications", "learning_lessons"])
@pytest.mark.parametrize("route", ["chat", "direct"])
def test_refused_feedback_keeps_both_lessons_and_both_ratings(inbox, table, route):
    memory, ui, first, _ = inbox
    db = memory.learning
    obs = db.observe(Outcome("next", "default", "s", "next", None, "check", "validated",
                             [{"ref": "test"}], "Checked", "", 1))
    second = db.propose("default", "catalog", "check page count", "", [obs])
    for lesson in (first, second):
        assert db.review(lesson, "default", accept=True, source="owner:1")
        assert db.application(lesson, "default", "applied", session="s")
    column = "id" if table == "learning_lessons" else "lesson_id"
    db.db.execute(f"CREATE TEMP TRIGGER skip BEFORE UPDATE ON {table} WHEN OLD.{column}={second} "
                  "BEGIN SELECT RAISE(IGNORE); END")
    text = "feedback applied failed"
    reply = command(memory, text) if route == "direct" else memory.lesson_command("default", text, ui, local=True)
    statuses = [db.get(k)["status"] for k in (first, second)]
    results = [r[0] for r in db.db.execute("SELECT result FROM learning_applications")]
    assert (statuses, results) == (["validated", "validated"], ["unknown", "unknown"])
    assert reply == ui["lesson_missing"]
