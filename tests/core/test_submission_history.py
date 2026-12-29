"""A client retry must identify a stored input without changing the prompt."""

import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.core import panel_history as history
from ely.core.store import Store


def test_input_receipt_is_for_the_initial_user_message_only(tmp_path):
    store = Store(tmp_path / "fixture.db")
    journal = Mock()
    token = "f" * 32
    try:
        for sid in ("a", "b"):
            store.open_session(sid)

        def write(sid, role, text, **kw):
            msg = {"role": role, "content": text}
            history.record_turn(
                store,
                journal,
                sid,
                "user",
                msg,
                lambda value: (value, False),
                None,
                text if role == "user" else None,
                None,
                **kw,
            )

        with history.submitted_input("a", token):
            write("a", "user", "transient", journal_only=True)
            write("a", "assistant", "draft")
            write("b", "user", "independent")
            write("a", "user", "move")
            write("a", "user", "follow-up")
        write("a", "user", "next")
        rows = store.db.execute(
            "SELECT id,content,payload FROM messages ORDER BY id"
        ).fetchall()
        assert [r["content"] for r in rows if token in r["payload"]] == ["move"]
        assert history.submitted_message_id(store.db, "a", token) == rows[2]["id"]
        assert history.submitted_message_id(store.db, "b", token) is None
        assert token not in str(journal.mock_calls)
        assert json.loads(rows[2]["payload"])["original_input"]
    finally:
        store.db.close()


def test_failed_input_does_not_stamp_unrelated_calls():
    store, journal = Mock(), Mock()

    def write():
        history.record_turn(
            store,
            journal,
            "a",
            "user",
            {"role": "user", "content": "x"},
            lambda value: (value, False),
            None,
            "x",
            None,
        )

    with pytest.raises(OSError):
        with history.submitted_input("a", "c" * 32):
            store.log.side_effect = OSError("interrupted")
            write()
    store.log.side_effect = None
    write()
    assert store.log.call_args.kwargs["payload"] == {"original_input": True}


def test_invalid_old_payload_is_harmless():
    db = SimpleNamespace(
        execute=lambda *args: [(1, ""), (2, "None"), (3, "[]"), (4, None)]
    )
    assert history.submitted_message_id(db, "a", "c" * 32) is None
