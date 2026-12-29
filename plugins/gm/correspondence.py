"""Character mail on the campaign clock, with shared-world contacts and individual queues."""

import re

from . import daily, mailbox, routines, rumors, social, visits

MAX_CONTACTS = 30
MAX_MESSAGES = 60
WHERE = re.compile(r"\b(where|где|куда)\b|在哪|哪里|どこ", re.I)
NEWS = re.compile(r"\b(news|gossip|rumou?rs?|новости|слухи)\b|消息|噂|うわさ", re.I)


def store(actor, other, body, kind, at, outgoing=False):
    row = {"в": at, "вид": kind, "текст": body, "кому" if outgoing else "от": other}
    actor["inbox"] = [*actor.get("inbox", []), row][-MAX_MESSAGES:]


def post(party, verb, arg, channel):
    s = party.state
    other, _, body = arg.partition("|")
    other, body = other.strip(), body.strip()
    npc = s["npcs"].get(other)
    if (
        not channel["send_ok" if verb == "message" else "recv_ok"]
        or not npc
        or npc.get("dead")
        or not body
        or len(body) > 500
    ):
        raise ValueError("invalid correspondence")
    queue = s.setdefault("outbox", {})
    if verb == "message":
        if len(queue) >= MAX_CONTACTS and other not in queue:
            raise ValueError("mailbox full")
        if sum(1 + len(e.get("following", [])) for e in queue.values()) >= MAX_MESSAGES:
            raise ValueError("mailbox full")
        delay = {"post": 180, "terminal": 2, "phone": 15}[channel["medium"]]
        if delay > 15 and (npc["location"] != s["location"] or other in s.get("absent", {})):
            delay *= 2
        entry = {
            "due": party.total() + delay,
            "question": body,
            "kind": channel["kind"],
        }
        if other in queue:
            queue[other].setdefault("following", []).append(entry)
        else:
            queue[other] = entry
    else:
        _pop(queue, other)
    store(s, other, body, channel["kind"], party.total(), verb == "message")
    return f"{other} · {body}"


def answer(s, actor, name, npc, at, question, lines):
    if npc.get("trust", 0) < -2:
        return lines["mail_refusal"]
    from .campaigns import Party

    visit = visits.at(s, name, at)
    place = visit["place"] if visit else routines.current(Party(s), npc, at)
    if WHERE.search(question):
        return lines["mail_here"].format(place=place)
    if NEWS.search(question) and daily.enabled(s, "reputation"):
        for report in reversed(s.get("rumors", [])):
            if (
                rumors.heard(report, name)
                and report.get("received", {}).get(name, report["day"]) <= at // 1440 + 1
            ):
                return lines["mail_news"].format(
                    subject=report["subject"], claim=report["text"]
                )
        return lines["mail_quiet"]
    if daily.enabled(s, "favors"):
        for row in social.items(s["ledger"]):
            if row["кто"] == name and row.get("герой", actor["name"]) == actor["name"]:
                key = "mail_promise" if row["кому"] == "героиня" else "mail_favor"
                return lines[key].format(task=row["что"])
    if npc.get("motive"):
        return lines["mail_goal"].format(goal=npc["motive"], place=place)
    return lines["mail_here"].format(place=place)


def _pop(queue, key):
    previous = queue.pop(key, {})
    following = previous.get("following", [])
    if following:
        queue[key] = following[0]
        if len(following) > 1:
            queue[key]["following"] = following[1:]


def tick(party, start, lines):
    s = party.state
    if not daily.enabled(s, "correspondence"):
        return []
    method = mailbox.medium(s, party.era())
    kind = mailbox.CHANNELS[method][1]
    now = party.total()
    notices = []
    for actor in [s, *s.get("heroes", {}).values()]:
        queue = actor.get("outbox", {})
        if actor.get("dead") or actor.get("hp", 0) <= 0:
            continue
        if not mailbox.reachable(actor, method):
            continue
        while queue:
            name, entry = min(queue.items(), key=lambda pair: pair[1]["due"])
            if entry["due"] > now:
                break
            _pop(queue, name)
            npc = s["npcs"].get(name)
            if not npc or npc.get("dead"):
                continue
            at = max(start, entry["due"])
            reply = answer(s, actor, name, npc, at, entry["question"], lines)
            store(actor, name, reply, entry["kind"], at)
            if actor is s:
                notices.append("✉ " + name + " · " + reply)
        morning = start + ((9 * 60 - start) % 1440 or 1440)
        if not start < morning <= now or actor.get("custody") or actor.get("ward"):
            continue
        for name, npc in s["npcs"].items():
            if (
                name in queue
                or npc.get("dead")
                or (npc["location"] == s["location"] and name not in s.get("absent", {}))
                or npc.get("trust", 0) < 2
                or not npc.get("motive")
            ):
                continue
            known = actor.get("mail_goals", {})
            if known.get(name) == npc["motive"] or any(
                name in (m.get("кому"), m.get("от")) and m["в"] >= morning - 1440
                for m in actor.get("inbox", [])
            ):
                continue
            reply = answer(s, actor, name, npc, morning, "", lines)
            store(actor, name, reply, kind, morning)
            actor.setdefault("mail_goals", {})[name] = npc["motive"]
            if actor is s:
                notices.append("✉ " + name + " · " + reply)
            break
    return notices
