"""Each shared memory candidate appears once in a multi-scope review."""
from __future__ import annotations

import sqlite3

from modules.agent.memory.core import SHARED_SCOPE, Core


def test_waiting_across_scopes_once_each():
    c = Core(sqlite3.connect(":memory:"))
    project = c.entity("проект", "Project Elysium", SHARED_SCOPE)
    hero = c.entity("человек", "Ника", "tg:1")
    c.offer(project, "состав", "есть навык long-task", "в составе есть навык long-task для длинных задач")
    c.offer(hero, "ос", "CachyOS", "у меня CachyOS стоит")
    scopes = ["tg:1", "tg:2", "tg:3", "default"]
    got = c.waiting_in(scopes)
    ids = [x["id"] for x in got]
    assert len(ids) == len(set(ids)) == 2, got

    assert [x["value"] for x in c.waiting_in(["tg:2"])] == ["есть навык long-task"]
