"""Parse named, confirmed movements and remember absences across scene changes."""

import re

from . import knowledge

_UNSURE = re.compile(
    r"[?？]|\b(?:если|бы|вчера|завтра|якобы|во сне|кажется|будто|приснил\w*|"
    r"if|unless|allegedly|perhaps|yesterday|tomorrow|in a dream|would|might)\b|"
    r"なら|もし|夢の中|[ただ]ら|ない|なかった|と言|かもしれ|でしょう|らしい|そうだ|か$|"
    r"如果|假如|没有|不曾|也许|据说|听说|梦中|梦里|的话|吗$|了吗$")
_CLAUSE = re.compile(r"(?:,\s*|\s+)(?:(?:but|and|но|а|и) )?(?:then |затем |потом )|,\s*(?:but|но|а) ")
_LOCAL = re.compile(r"(?:на кухн|за (?:чаем|водой)|в (?:ванн|сосед|гардероб)|к зеркал)|"
                    r"(?:for |to )(?:the )?(?:kitchen|tea|water|bathroom)\b")
_MOTION = {
    "gone": re.compile(
        r"(?:(?:ушел|ушл[аи]|уехал[аи]?|улетел[аи]?|покинул[аи]?|уходит|покидает|отбыл[аи]?)\b|"
        r"(?:has )?left(?=$| (?:the (?:room|house|building|scene|city|town|office|hall|tavern)\b|town\b|for |to ))|"
        r"(?:walked out|departed|went away|leaves the room)\b|"
        r"[はが](?:部屋を出た|立ち去った|去った|出発した)$|(?:离开了|走了$|出发了))"),
    "back": re.compile(
        r"(?:вернул(?:ся|ась|ись)|возвращается|приехал[аи]?|пришел|пришл[аи]|вошел|вошл[аи]|"
        r"входит|зашел|зашл[аи]|прибыл[аи]?)\b|(?:came back|arrived|walked in|entered|"
        r"(?:has )?returned)(?=$| (?:home\b|to |from |at |the room\b|through |again\b|and ))|"
        r"[はが](?:帰ってきた|戻ってきた|到着した|部屋に入った)$|(?:回来了|回到这里|进来了|到了)$"),
    "far": re.compile(
        r"(?:далеко(?! (?:не|до))|в другом городе|не здесь|в отъезде|за границей|нет дома|"
        r"is (?:abroad|away|far away|out of town))\b|[はが](?:遠くにいる|旅行中だ|海外にいる)$|"
        r"(?:在外地|在国外|不在这里)$"),
}


def movements(state, line, roster):
    if _UNSURE.search(line):
        return
    subject = None
    for clause in _CLAUSE.split(line):
        for key in roster:
            if not clause.startswith(key):
                continue
            tail = clause[len(key):]
            if tail.startswith((" ", "は", "が", "离", "走", "出", "回", "进", "到", "在", "不")):
                subject = roster[key]
                clause = tail.lstrip()
                break
        if subject not in state["npcs"] or state["npcs"][subject].get("dead"):
            continue
        for status, pattern in _MOTION.items():
            hit = pattern.match(clause)
            if hit:
                if status != "gone" or not _LOCAL.match(clause[hit.end():].strip()):
                    yield subject, status
                break


def roster(state):
    people = knowledge.roster([*state["npcs"], state["name"], *state.get("heroes", {})])
    return {key: people[key] for key in sorted(people, key=len, reverse=True)}


def spoken(state, message):
    match = re.fullmatch(r"(?:presence|присутствие|所在|在场)\s+([^:：|]+)[:：]\s*(.+)", message.strip(), re.I)
    if not match:
        return ""
    who = roster(state).get(knowledge.roster_key(match[1]))
    if who not in state["npcs"] or "|" in who:
        return ""
    for status, words in (
        ("gone", ("gone", "left", "ушла", "ушел", "離れた", "离开")),
        ("far", ("away", "far", "далеко", "遠出中", "外出")),
        ("back", ("back", "here", "рядом", "戻った", "返回")),
    ):
        if knowledge.roster_key(match[2]) in words:
            return f"company {status}|{who}"
    return ""


def sight(state, names):
    for who in names:
        state.setdefault("seen", {})[who] = {
            "place": state["location"], "at": state["hour"] * 60 + state.get("minute", 0),
        }


def clear_trip(state, who):
    from . import npc_activity

    npc = state["npcs"][who]
    trip = state.get("absent", {}).get(who, {})
    if "until" in trip and trip["reason"] == npc.get("details", {}).get("занятие"):
        npc_activity.clear(npc)


def change(state, who, status):
    person = state["npcs"].get(who)
    if not person or person.get("dead"):
        raise ValueError("unknown character")
    absent = state.get("absent", {})
    cast = state.get("company", {})
    seats = cast.get("names", [])
    if status == "back":
        clear_trip(state, who)
        absent.pop(who, None)
        if person["location"] == state["location"]:
            sight(state, [who])
        if (cast.get("place") == state["location"] == person["location"]
                and who not in seats and len(seats) < 6):
            seats.append(who)
    elif status in ("gone", "far"):
        if "until" not in absent.get(who, {}) and absent.get(who, {}).get("status") != status:
            since = state["hour"] * 60 + state.get("minute", 0)
            state.setdefault("absent", {})[who] = {"status": status, "since": since}
        person.pop("pose", None)
        if who in seats:
            seats.remove(who)
    else:
        raise ValueError("invalid presence")


def restore(state, raw):
    if not isinstance(raw, dict):
        raise ValueError("invalid presence records")
    for who in state["npcs"]:
        if who not in raw:
            continue
        info = raw[who]
        if not isinstance(info, dict) or info.get("статус") not in ("рядом", "ушла", "ушёл", "ушел", "далеко"):
            raise ValueError("invalid presence record")
        if info["статус"] == "рядом" or state["npcs"][who].get("dead"):
            continue
        row = {"status": "far" if info["статус"] == "далеко" else "gone"}
        stamp = re.fullmatch(r"день ([1-9][0-9]{0,6}), ([01]\d|2[0-3]):([0-5]\d)", str(info.get("когда", "")))
        if stamp:
            day, hour, minute = map(int, stamp.groups())
            row["since"] = ((day - 1) * 24 + hour) * 60 + minute
        if "until" not in state.get("absent", {}).get(who, {}):
            state.setdefault("absent", {})[who] = row
