"""Plan short sequences and resume at the first unwritten panel."""

from __future__ import annotations

import json

from ely.core.refusal import CHILD_ART, minor_in_art


def validate(idea):
    if not isinstance(idea, str) or not 1 <= len(idea.strip()) <= 24000:
        raise ValueError("Нужно от 1 до 24 000 знаков")
    if child := minor_in_art(idea):
        raise ValueError(CHILD_ART.format(child))


def continuation(plan, total):
    rows = plan["panels"]
    context = {"title": plan.get("title", ""), "place": plan.get("place", ""),
               "cast": plan.get("cast", ""), "previous": rows[-3:]}
    return {"offset": len(rows), "total": total,
            "previous": json.dumps(context, ensure_ascii=False)[:4000] if rows else ""}


def advance(plan, result):
    if not plan["panels"]:
        plan.update(result)
        return
    cards = plan.get("cast", "").splitlines()
    known = {c.partition("|")[0].strip() for c in cards}
    for card in result.get("cast", "").splitlines():
        name = card.partition("|")[0].strip()
        if name and name not in known:
            cards.append(card)
            known.add(name)
    plan["cast"] = "\n".join(cards)
    plan["panels"].extend(result["panels"])


def series(call, options, *, plan=None, saved=None, stop=None):
    """At most three shots per call, with one smaller retry on a slow connection."""
    plan = plan if plan is not None else {"panels": []}
    total = options["count"]
    size = min(3, options["per"])
    while len(plan["panels"]) < total and not (stop and stop.is_set()):
        count = min(size, total - len(plan["panels"]))
        try:
            result = call({**options, **continuation(plan, total), "count": count})
        except ValueError as error:
            if count == 1 or not any(word in str(error) for word in ("времени", "неполная")):
                raise
            size = 1
            continue
        if stop and stop.is_set():
            break
        advance(plan, result)
        if saved:
            saved(plan)
    return plan
