"""A partial branch change must not invalidate the remaining restore points."""

import json

import pytest
from test_campaign_employment import act, view
from test_campaign_resume import open_party
from test_campaign_world_fields import records

from ely.core.scope import current_scope


def saved(gm):
    return records(gm) | {
        "dialogue": [
            tuple(row) for row in gm.db.execute("SELECT * FROM gm_dialogue ORDER BY rowid")
        ]
    }


@pytest.mark.parametrize(
    "operation",
    [
        "DELETE ON gm_snapshots",
        "UPDATE ON gm_snapshots",
        "DELETE ON gm_dialogue",
        "DELETE ON gm_activity",
        "DELETE ON gm_journal",
        "INSERT ON gm_activity",
    ],
)
def test_skipped_branch_write_preserves_every_turn_and_allows_retry(tmp_path, operation):
    # Cross the archive boundary for journal faults, keep the other cases small.
    revision = 63 if operation.endswith("gm_journal") else 4
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        for turn in range(revision):
            assert json.loads(gm.gm_act("bay", "wait 1m", turn))["revision"] == turn + 1
        gm.db.execute(
            "INSERT INTO gm_dialogue VALUES(?,?,?,?,?)",
            (current_scope(), "bay", revision, "When?", "Now"),
        )
        gm.db.commit()
        before = saved(gm)
        gm.db.execute(
            f"CREATE TEMP TRIGGER skip_write BEFORE {operation} BEGIN SELECT RAISE(IGNORE); END"
        )
        for replacement in (("look",) if operation.startswith("INSERT") else (None, "look")):
            with pytest.raises(ValueError, match="incomplete rewind"):
                gm.rewind("bay", revision, replacement, steps=2)
            assert saved(gm) == before

    with open_party(tmp_path) as (gm, _):
        assert saved(gm) == before
        gm.rewind("bay", revision, "look", steps=2)
        assert gm.can_undo("bay", revision + 1)
        assert not saved(gm)["dialogue"]
        gm.rewind("bay", revision + 1)
        assert gm._read("bay")["history"][-1]["turn"] == revision - 2


def test_transfer_undo_moves_receipts_back_across_the_archive_boundary(tmp_path):
    deposit, transfer = "a" * 32, "b" * 32
    with open_party(tmp_path) as (gm, _):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        gm.gm_hero("bay", "two", "Kai")
        created = view(gm)["created_at"]
        with gm.submitting("bay", deposit, created, 1):
            act(gm, "deposit 2")
        for _ in range(58):
            act(gm, "wait 1m")
        assert view(gm)["revision"] == 60
        balances = [view(gm, who) for who in ("Iris", "Kai")]
        with gm.submitting("bay", transfer, created, 60):
            act(gm, "bank_to_purse 2")
        act(gm, "purse_to_bank 2", "Kai")
        paid = act(gm, "withdraw 2", "Kai")
        assert paid["coins"] == balances[1]["coins"] + 2
        assert gm.journal_archived("bay")
        assert gm.move_revision("bay", deposit) == 2
        assert gm.move_revision("bay", transfer) == 61

    with open_party(tmp_path) as (gm, _):
        gm.rewind("bay", 63, steps=3)

    with open_party(tmp_path) as (gm, _):
        assert not gm.journal_archived("bay")
        assert gm.move_revision("bay", deposit) == 2
        assert gm.move_revision("bay", transfer) is None
        assert [r["turn"] for r in gm._read("bay")["history"]] == list(range(1, 61))
        for name, before in zip(("Iris", "Kai"), balances, strict=True):
            after = view(gm, name)
            for field in ("coins", "family_cash", "payments"):
                assert after.get(field) == before.get(field)
            assert after["simulation"]["account"] == before["simulation"]["account"]
        with pytest.raises(ValueError, match="stale"):
            with gm.submitting("bay", transfer, created, 64):
                pytest.fail("an undone request must not spend the same money again")
