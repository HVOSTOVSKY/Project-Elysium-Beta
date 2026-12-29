"""Retarget structured references across a campaign without rewriting its history."""

from . import knowledge, promises, scene_runtime, social


def _keys(record, fields, old, new):
    for field in fields:
        data = record.get(field, {})
        if old in data:
            data.setdefault(new, data.pop(old))


def _names(record, fields, old, new):
    for key in fields:
        if old in record.get(key, ()):
            record[key] = list(
                dict.fromkeys(new if x == old else x for x in record[key])
            )


def _fields(rows, fields, old, new):
    for row in rows:
        for field in fields:
            if row.get(field) == old:
                row[field] = new


def _mail(hero, old, new):
    _fields(hero.get("inbox", []), ("от", "кому"), old, new)
    queue = hero.get("outbox", {})
    if old not in queue:
        return
    messages = []
    for who in (new, old):
        if who in queue:
            first = queue.pop(who)
            messages.append(first)
            messages.extend(first.pop("following", []))
    messages.sort(key=lambda item: item["due"])
    queue[new] = messages[0]
    if len(messages) > 1:
        queue[new]["following"] = messages[1:]


def _social(ledger, old, new):
    facts = ledger.get(knowledge.FACTS, {})
    if old in facts:
        combined = facts.pop(old) + facts.get(new, [])
        facts[new] = list(
            {knowledge.stem(row["факт"]): row for row in combined}.values()
        )[-8:]
    _fields(ledger.get(knowledge.FRESH, []), ("кто",), old, new)
    for graph in ledger.get(knowledge.TIES, {}).values():
        if old in graph:
            graph.setdefault(new, []).extend(graph.pop(old))
        for left, rows in list(graph.items()):
            edges = {}
            for edge in sorted(rows, key=lambda r: r["с кем"] == old):
                right = new if edge["с кем"] == old else edge["с кем"]
                if right != left:
                    edges.setdefault(right, edge | {"с кем": right})
            if edges:
                graph[left] = list(edges.values())
            else:
                del graph[left]


def move(state, old, new):
    for hero in (state, *state.get("heroes", {}).values()):
        _keys(
            hero,
            ("kinship", "relations", "declined_kin", "_family_notes", "_seen_looks"),
            old,
            new,
        )
        _names(hero, ("known_by",), old, new)
        _fields([hero.get("channel", {}).get("rival", {})], ("name",), old, new)
        _fields(hero.get("appointments", []), ("who",), old, new)
        _mail(hero, old, new)
    _keys(state, ("seen", "absent", "family_aid", "_attitude_echo"), old, new)
    _names(state.get("company", {}), ("names",), old, new)
    _fields(state.get("visits", []), ("name",), old, new)
    _fields(state.get("notes", []), ("subject",), old, new)
    for row in state.get("rumors", []):
        _fields([row], ("subject",), old, new)
        _names(row, ("heard", "about"), old, new)
        _keys(row, ("hands", "received", "reactions"), old, new)
    ledger = state.get("ledger", {})
    _social(ledger, old, new)
    _names(ledger.get(scene_runtime.KEY, {}), ("участники",), old, new)
    _keys(ledger, (promises.SCORES,), old, new)
    for key in (social.KEY, promises.KEY):
        _fields(ledger.get(key, []), ("кто", "кому"), old, new)
