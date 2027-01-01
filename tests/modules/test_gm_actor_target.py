"""Character selection must be checked before editing or swapping state."""

from copy import deepcopy

import pytest

from plugins.gm import actors, table


@pytest.mark.parametrize("target", [False, 0, None, [], {}, "   "])
def test_malformed_target_does_not_default_to_current_hero(target):
    state = {"name": "Kai", "mode": "open"}
    assert table.person(state, "") is state
    with pytest.raises(ValueError):
        table.person(state, target)


@pytest.mark.parametrize("select", [actors.select, table.person])
@pytest.mark.parametrize("member", [{"name": "Jay"}, {}, None])
def test_misfiled_party_member_keeps_both_sheets_intact(select, member):
    state = {"name": "Kai", "mode": "open", "heroes": {"Ray": member}}
    before = deepcopy(state)
    with pytest.raises(ValueError):
        select(state, "Ray")
    assert state == before
