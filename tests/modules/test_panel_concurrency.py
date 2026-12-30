"""A stale panel must not change a newer save even during a nested operation."""

from contextlib import nullcontext

import pytest
from test_campaign_employment import opened, restore, view


@pytest.mark.parametrize(
    "action,data",
    [
        ("edit", {"op": "time", "value": "+4 ч"}),
        ("hero_add", {"name": "Vera"}),
        ("enemy_add", {"name": "Moth"}),
        ("combat_start", {"order": ["Iris", "Kai"]}),
        ("turn_pass", {"hero": "Iris"}),
        ("combat_stop", {}),
    ],
)
def test_concurrent_panel_actions(tmp_path, monkeypatch, action, data):
    restore(tmp_path, [])
    with opened(tmp_path) as first, opened(tmp_path) as second:
        if action in ("turn_pass", "combat_stop"):
            first.panel_action(
                "bay", view(first)["revision"], "combat_start", {"order": ["Iris", "Kai"]}
            )
        revision = view(first)["revision"]
        expect = first._require_revision
        committed = []

        def interleave(state, turn):
            expect(state, turn)
            second.panel_action("bay", turn, "mirror", {"on": True})
            committed.append(second._read("bay"))

        monkeypatch.setattr(first, "_require_revision", interleave)
        with pytest.raises(ValueError):
            first.panel_action("bay", revision, action, data)
        assert committed and committed[0]["turn"] == revision + 1
        assert first._read("bay") == second._read("bay") == committed[0]


@pytest.mark.parametrize("op", ["sheet", "turn", "undo"])
def test_late_scene_must_survive_a_stale_write(tmp_path, monkeypatch, op):
    _late_scene(tmp_path, monkeypatch, op, nested=False)


@pytest.mark.parametrize("op", ["sheet", "turn", "undo"])
def test_late_scene_survives_in_a_caller_transaction(tmp_path, monkeypatch, op):
    _late_scene(tmp_path, monkeypatch, op, nested=True)


def _late_scene(tmp_path, monkeypatch, op, *, nested):
    import json

    from ely.core.scope import current_scope

    restore(tmp_path, [])
    with opened(tmp_path) as first, opened(tmp_path) as second:
        first.panel_action("bay", view(first)["revision"], "mirror", {"on": True})
        current = second._read("bay")
        revision = current["turn"]
        current["narration"] = "The ferry returns."
        original = first.db.execute
        writes = []

        def interleave(sql, params=()):
            if sql.lstrip().startswith("UPDATE gm_campaign") and not writes:
                with second.db.transaction():
                    changed = second.db.execute(
                        "UPDATE gm_campaign SET world=? WHERE scope=? AND campaign=? AND revision=?",
                        (json.dumps(current), current_scope(), "bay", revision),
                    )
                    writes.append(changed.rowcount)
            return original(sql, params)

        monkeypatch.setattr(first.db, "execute", interleave)
        with first.db.transaction("client") if nested else nullcontext():
            if op == "turn":
                assert json.loads(first.gm_act("bay", "wait 1m", revision)).get("error") == "stale"
            else:
                with pytest.raises(ValueError, match="stale"):
                    if op == "sheet":
                        first.panel_action("bay", revision, "mirror", {"on": False})
                    else:
                        first.rewind("bay", revision)
        assert writes == [1]
        assert first._read("bay") == second._read("bay") == current
        assert first.can_undo("bay", revision)
        assert not first.can_undo("bay", revision + 1)


def test_npc_plan_does_not_replace_a_late_scene(tmp_path, monkeypatch):
    import json

    from ely.core.scope import current_scope
    from plugins.gm import npc_projects

    restore(tmp_path, [])
    with opened(tmp_path) as first, opened(tmp_path) as second:
        first.gm_npc("bay", "Mara", who="Pilot", wants="Repair ship")
        current = second._read("bay")
        current["narration"] = "Mara has sold her boat."

        def answer(ctx, state, who):
            assert who == "Mara"
            with second.db.transaction():
                changed = second.db.execute(
                    "UPDATE gm_campaign SET world=? WHERE scope=? AND campaign=? AND revision=?",
                    (json.dumps(current), current_scope(), "bay", current["turn"]),
                )
                assert changed.rowcount == 1
            return "Repair ship | Buy paint; Fix boat | 2h"

        monkeypatch.setattr(npc_projects, "draft", answer)
        with pytest.raises(ValueError, match="stale"):
            first.panel_action("bay", current["turn"], "npc_generate", {"name": "Mara"})
        assert first._read("bay") == second._read("bay") == current
