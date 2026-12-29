"""Shared character sheet for the campaign, party editor and player-facing views."""

import re
from datetime import datetime

from . import attitudes, dates, knowledge, meetings, npc_activity, npc_items, social
from .campaigns import checked, public

FIELDS = (
    "полное_имя",
    "возраст",
    "облик",
    "телосложение",
    "характер",
    "профессия",
    "статус",
    "манера_речи",
    "занятие",
    "любит",
    "нельзя",
    "тайна",
    "заблуждение",
    "голос",
    "мысли",
    "место",
    "поза",
    "факт",
    "инвентарь",
    "кошелёк",
    "любовь",
    "доверие",
    "страх",
    "власть",
)
ALIASES = dict(
    zip(
        ["full", "age", "appearance", "build", "personality", "profession", "status", "speech", "activity", "likes", "boundaries", "secret", "belief", "voice", "thoughts", "place", "pose", "fact", "inventory", "wallet", "affection", "trust", "fear", "power"],
        FIELDS,
        strict=True,
    )
)
ALIASES.update(
    {"делает": "занятие", "полное": "полное_имя", "speech_style": "манера_речи"}
)
ALIASES.update(dict.fromkeys(("предметы", "при_нём", "при_нем", "items", "持ち物", "随身物品"), "инвентарь"))
ALIASES.update(dict.fromkeys(("кошелек", "所持金", "钱包"), "кошелёк"))
ALIASES.update(dict.fromkeys(npc_activity.FIELDS, "занятие"))
ALIASES.update(zip("氏名 年齢 外見 体格 性格 職業 状態 話し方 行動 好み 境界 秘密 思い違い 声 考え 場所 姿勢 事実 持ち物 所持金 好意 信頼 恐怖 権力".split(), FIELDS, strict=True))
ALIASES.update(zip("全名 年龄 外貌 体格 性格 职业 状态 说话方式 活动 喜好 界限 秘密 误解 声音 想法 地点 姿势 事实 随身物品 钱包 好感 信任 恐惧 权力".split(), FIELDS, strict=True))
ALIASES.update({"full_name":"полное_имя", "location":"место", "границы":"нельзя",
                "внешность":"облик", "нрав":"характер", "работа":"профессия"})
HEADERS = attitudes.CONTACT | {"нпс", "персонаж", "карточка", "npc", "人物", "角色"}
COLUMNS = {"голос": "voice", "мысли": "thinks", "место": "location", "поза": "pose"}
AXES = FIELDS[-4:]
HIDDEN = {"тайна", "заблуждение", "мысли"}
CLEAR = {"", "-", "—", "–"}


def resolve(field):
    key = "_".join(checked(field, 40).casefold().split())
    key = ALIASES.get(key, key)
    if key not in FIELDS and key not in meetings.DIRECTIONS:
        raise ValueError("unknown character field")
    return key


def birthday(value):
    value = checked(value, 32).casefold()
    parts = value.split()
    if len(parts) == 2:
        day, month = parts
        if month in dates.MONTHS:
            value = f"{day}.{dates.MONTHS.index(month) + 1}"
        elif month in dates.OWN_MONTHS:
            value = f"{day}.{dates.OWN_MONTHS.index(month) + 1}"
        else:
            months = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
            if month in months:
                value = f"{day}.{months.index(month) + 1}"
    if m := re.fullmatch(r"(\d{1,2})月(\d{1,2})日", value):
        value = f"{m[2]}.{m[1]}"
    return datetime.strptime(value + ".2000", "%d.%m.%Y").strftime("%d.%m")


def apply(npc, field, raw, *, home, append=False):
    key = resolve(field)
    if key in meetings.DIRECTIONS:
        value = meetings.form(raw)
        if value in CLEAR:
            npc.get("address", {}).pop(key, None)
            if not npc.get("address"):
                npc.pop("address", None)
        else:
            npc.setdefault("address", {})[key] = value
        return
    if key == "кошелёк":
        value = str(raw).strip()
        if value in CLEAR:
            npc.pop("wallet", None)
        elif re.fullmatch(r"[0-9]{1,15}", value):
            npc["wallet"] = int(value)
        else:
            raise ValueError("invalid wallet")
        return
    if key == "инвентарь":
        if isinstance(raw, str) and raw.strip() in CLEAR:
            if not append:
                npc_items.assign(npc, [])
        else:
            npc_items.assign(npc, raw, append=append)
        return
    if key in AXES:
        if type(raw) is int or (type(raw) is float and raw.is_integer()):
            raw = str(int(raw))
        raw = checked(raw, 12)
        axes = npc.setdefault("axes", {})
        if raw in CLEAR:
            axes.pop(key, None)
        elif re.fullmatch(r"[-+]?\d{1,9}", raw):
            axes[key] = max(-100 if key == "власть" else 0, min(100, int(raw)))
        else:
            raise ValueError("invalid axis")
        return
    if type(raw) is int and key == "возраст":
        raw = str(raw)
    value = public(checked(raw, 300))
    clear = value in CLEAR
    if key == "место":
        where = home if clear else public(checked(value, 100))
        if not where:
            raise ValueError("missing place")
        if "base" in npc:
            npc["base"] = where
        npc["location"] = where
    elif key == "факт":
        if clear:
            npc.pop("facts", None)
        else:
            npc["facts"] = list(dict.fromkeys([*npc.get("facts", []), value]))[-20:]
    else:
        target = npc if key in COLUMNS else npc.setdefault("details", {})
        dest = COLUMNS.get(key, key)
        if clear:
            target.pop(dest, None)
        else:
            target[dest] = value


def handles(key):
    header, _, who = key.partition(" ")
    return bool(who) and (header in HEADERS or header in npc_activity.FIELDS
                          or header in attitudes.AXES or header in attitudes.MEMORY)


def record(s, key, value, selected=""):
    header, _, raw = key.strip().partition(" ")
    raw = " ".join(raw.split())
    target = knowledge.roster_key(raw)
    roster = knowledge.roster(s["npcs"])
    who = roster.get(target)
    new = not who
    if new:
        reserved = [s["name"], *s.get("heroes", {}), *s.get("enemies", {})]
        if (header.casefold() not in HEADERS or target in roster
                or target in knowledge.roster(reserved)
                or target in {"__proto__", "prototype", "constructor"}
                or not any(c.isalpha() for c in raw) or re.search(r"[|;；=]", raw)):
            raise ValueError("missing or ambiguous contact")
        who = raw
        npc = {"motive": "", "location": s["location"], "trust": 0}
        s["npcs"][who] = npc
    npc = s["npcs"][who]
    if npc.get("dead"):
        raise ValueError("unavailable contact")
    kind = header.casefold()
    if kind in attitudes.AXES:
        attitudes.adjust(npc, value)
    elif kind in attitudes.MEMORY:
        attitudes.remember(npc, s["hour"] // 24 + 1, value)
    elif kind in attitudes.CONTACT:
        fields = attitudes.contact(s, who, value, new=new, selected=selected)
        if fields:
            parse(s, who, fields, strict=True)
    elif kind in npc_activity.FIELDS:
        npc_activity.set_task(s, who, value)
    elif change := attitudes.parse(value):
        attitudes.update(npc, change)
    else:
        parse(s, who, value, strict=True)
    if new:
        if not any(npc.get(k) for k in ("role", "details", "facts", "voice", "pose")):
            raise ValueError("missing description")
        if not npc.get("bond"):
            meetings.initialize(s, who, npc)
    npc.pop("introduced", None)


def parse(s, who, raw, *, strict=False):
    """Accept labelled segments from gm_npc, preserving unstructured notes."""
    npc = s["npcs"][who]
    rest = []
    for item in re.split(r"[;；]", public(checked(raw, 500))):
        pieces = re.split(r"[:：=]", item, maxsplit=1)
        if len(pieces) == 2:
            try:
                key = resolve(pieces[0])
            except ValueError:
                pass
            else:
                if strict and key in {"кошелёк", "инвентарь", "место"}:
                    raise ValueError("use the dedicated inventory or location editor")
                if key == "занятие":
                    npc_activity.set_task(s, who, pieces[1])
                else:
                    apply(npc, key, pieces[1], home=s["location"], append=True)
                continue
        if item.strip():
            rest.append(item.strip())
    if strict:
        if rest or not raw.strip(" ;；"):
            raise ValueError("expected labelled character fields")
        return
    if rest:
        npc["card"] = "; ".join(rest)
    else:
        npc.pop("card", None)


def restore(s):
    for who, npc in s["npcs"].items():
        if npc.pop("identity_knows", False) and who not in s.get("known_by", []):
            s.setdefault("known_by", []).append(who)
        npc.pop("identity_call", None)
        raw = npc.get("card")
        if isinstance(raw, str) and any(c in raw for c in ":：="):
            try:
                parse(s, who, raw)
            except ValueError:
                pass
        for key, value in list(npc.get("details", {}).items()):
            try:
                target = resolve(key)
                if target == key and target not in (*COLUMNS, *AXES, "факт", "инвентарь", "кошелёк"):
                    continue
                apply(npc, target, value, home=s["location"], append=True)
            except ValueError:
                continue
            npc["details"].pop(key, None)
        if "занятие" in npc.get("details", {}) and "activity_at" not in npc:
            try:
                npc_activity.set_task(s, who, npc["details"]["занятие"])
            except ValueError:
                npc_activity.clear(npc)


def editor(who, npc):
    values = {k: v for k, v in npc.get("details", {}).items() if k in FIELDS}
    values.update(npc.get("address", {}))
    if "wallet" in npc:
        values["кошелёк"] = str(npc["wallet"])
    if npc.get("inventory"):
        values["инвентарь"] = npc_items.listing(npc["inventory"])
    return {
        **npc,
        "name": who,
        "attitude": npc["trust"],
        "attitude_points": attitudes.points(npc),
        "who": npc.get("role", ""),
        "goal": npc.get("wants") or npc.get("motive", ""),
        "place": npc["location"],
        "full": values.get("полное_имя", ""),
        "birthday": npc.get("birthday") or social.date_of(who),
        "card": values,
        "axes": npc.get("axes", {}),
        "facts": npc.get("facts", []),
    }


def field_labels(lines):
    return dict(zip(FIELDS, lines["card_fields"], strict=True)) | {
        key: lines["meetings"][key] for key in meetings.DIRECTIONS
    }


def people(s, lines):
    from . import knowledge, npc_dialogue, npc_mood, rumors, scene_runtime

    status = knowledge.snapshot(s)
    entries = []
    labels = field_labels(lines)
    for who, npc in s["npcs"].items():
        row = editor(who, npc)
        near = scene_runtime.present(s, who)
        trip = s.get("absent", {}).get(who, {})
        if "until" in trip:
            row["place"] = lines["trip"]["until"].format(
                day=trip["until"] // 1440 + 1,
                time=f'{trip["until"] // 60 % 24:02}:{trip["until"] % 60:02}',
            )
        title = row["full"] or who
        summary = [
            title,
            " · ".join(
                filter(
                    None, (row["who"], row.get("bond"), row["place"], row.get("pose"))
                )
            ),
            f"❤ {row['attitude_points']:+d}",
            "🎂 " + row["birthday"],
        ]
        now = s["hour"] * 60 + s.get("minute", 0)
        if "until" in trip and trip["reason"] != row["card"].get("занятие"):
            summary.append(trip["reason"])
        summary.extend(meetings.describe(npc, lines["meetings"]))
        summary.extend(npc_mood.describe(npc, now, lines["knowledge"]))
        summary.extend(npc_dialogue.describe(npc, now, lines["dialogue"]))
        for event in npc.get("memories", [])[-3:]:
            label = lines["dialogue"]["memory"] if event["day"] else lines["dialogue"]["undated"]
            summary.append(label.format(**event))
        for key, value in row["card"].items():
            if key == "инвентарь":
                items = row["inventory"]
                more = f" (+{len(items)-8})" if len(items)>8 else ""
                summary.append(f"{labels[key]} · {', '.join(items[:8])}{more}")
            elif key not in HIDDEN and key != "полное_имя":
                summary.append(f"{labels[key]} · {value}")
        for key in ("voice", "notes"):
            if npc.get(key):
                summary.append(npc[key])
        if npc.get("card") and isinstance(npc["card"], str):
            summary.append(npc["card"])
        if "reputation" not in s.get("disabled", ()):
            summary.extend(rumors.describe(s.get("rumors", []), who, lines["reports"]))
        summary.extend(knowledge.describe(who, status, lines["knowledge"]))
        heard = {r["факт"] for r in status["knowledge"].get(who, [])}
        summary.extend("• " + v for v in row["facts"] if v not in heard)
        for key, val in row["axes"].items():
            if key in AXES:
                count = min(10, abs(val) // 10)
                summary.append(f"{labels[key]} {'▰' * count}{'▱' * (10 - count)} {val}")
        entries.append(
            {
                k: row.get(k, "")
                for k in (
                    "name",
                    "who",
                    "full",
                    "bond",
                    "attitude",
                    "attitude_points",
                    "place",
                    "pose",
                    "birthday",
                    "location",
                    "routine",
                    "role",
                )
            }
            | {
                "near": near,
                "available": scene_runtime.available(s, who),
                "card": summary,
                "born": row["birthday"],
                "dead": bool(npc.get("dead")),
                "places": npc.get("places", []),
                "project": npc.get("project"),
                "can_plan": bool(row["goal"]),
            }
        )
    entries.sort(key=lambda r: (not r["near"], -abs(r["attitude"])))
    return {"npcs": entries, "near_count": sum(r["near"] for r in entries), "dialogue": lines["dialogue"], "trip_hint": lines["trip"]["hint"], "meetings": lines["meetings"]}
