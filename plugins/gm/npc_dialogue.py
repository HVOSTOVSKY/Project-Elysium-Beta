"""Keep a short memory of speech and pace unsolicited contact across played turns."""

import re

from . import knowledge, scene_runtime

QUOTES = {"реплика", "quote", "台詞", "セリフ", "台词"}
NEARBY = {"реплики рядом", "nearby quotes", "周囲の台詞", "在场台词"}
PAUSE = {"инициатива", "initiative", "自発行動", "主动行动"}
PAIRS = {
    "«": "»",
    '"': '"',
    "'": "'",
    "„": "“",
    "“": "”",
    "‘": "’",
    "「": "」",
    "『": "』",
}
LIMIT = 2
LIFETIME = 360
REST = 3


def handles(key):
    return key in NEARBY or key in PAUSE or key.partition(" ")[0] in QUOTES


def live(npc, now):
    return [row for row in npc.get("quotes", ()) if row["until"] > now][-LIMIT:]


def remember(npc, now, text, until):
    if len(text) < 2 or not now < until <= now + LIFETIME:
        raise ValueError("invalid line")
    text = text[:200]
    rows = live(npc, now)
    if any(row["text"].casefold() == text.casefold() for row in rows):
        raise ValueError("duplicate line")
    npc["quotes"] = [*rows, {"text": text, "until": until}][-LIMIT:]


def record(party, header, text):
    key = header.strip().casefold()
    text = " ".join(text.split())
    if len(text) >= 2 and PAIRS.get(text[0]) == text[-1]:
        text = text[1:-1].strip()
    clear = text in {"-", "–", "—"}
    cast = party.state["npcs"]
    if key in NEARBY or key in PAUSE:
        if not clear:
            raise ValueError("expected reset")
        if key in PAUSE:
            for npc in cast.values():
                npc.pop("initiative_left", None)
        else:
            for person in party.near_npcs():
                cast[person.name].pop("quotes", None)
        return
    who = knowledge.roster(cast).get(knowledge.roster_key(key.partition(" ")[2]))
    if not who:
        raise ValueError("missing or ambiguous contact")
    if clear:
        cast[who].pop("quotes", None)
    else:
        remember(cast[who], party.total(), text, party.total() + LIFETIME)


def tick(party):
    for npc in party.state["npcs"].values():
        if "quotes" in npc:
            if kept := live(npc, party.total()):
                npc["quotes"] = kept
            else:
                del npc["quotes"]
        if "initiative_left" in npc:
            npc["initiative_left"] -= 1
            if npc["initiative_left"] <= 0:
                del npc["initiative_left"]


def snapshot(party):
    cast = party.state["npcs"]
    now = party.total()
    return {
        "recent_lines": {
            who: [row["text"] for row in rows]
            for who, npc in cast.items()
            if (rows := live(npc, now)) and scene_runtime.present(party.state, who)
        },
        "recent_initiative": {
            who: npc["initiative_left"]
            for who, npc in cast.items()
            if npc.get("initiative_left") and not npc.get("dead")
        },
    }


def describe(npc, now, labels):
    for row in live(npc, now):
        yield labels["recent"].format(text=row["text"], minutes=row["until"] - now)
    if left := npc.get("initiative_left"):
        yield labels["pause"].format(turns=left)


_LOCAL = re.compile(
    r"^\s*[,—–]?\s*(?:сам[аи]? (?:предложил[аи]?|подошел|подошла|позвал[аи]?|пришел|пришла)|"
    r"перв(?:ым|ой) заговорил[аи]?|(?:пришел|пришла|явил[а-я]+) без приглашения|"
    r"spoke first|started the conversation|came uninvited|(?:offered|suggested|approached) [^.!?]{0,50}on (?:his|her|their) own)\b|"
    r"^[はが](?:自分から|先に)(?:話しかけた|提案した|声をかけた)|^主动(?:提出|开口|走来|搭话)"
)
_REMOTE = re.compile(
    r"^\s*(?:сам[аи]? (?:написал[аи]?|позвонил[аи]?)|(?:texted|called|wrote) first)\b|"
    r"^(?:から(?:手紙|電話|メッセージ)が(?:届いた|来た|あった)|[はが]自分から電話した)|^主动(?:打电话|发来)"
)
_FROM = re.compile(
    r"(?:^|\s)(?:(?:письмо|сообщение|звонок) от|(?:letter|message|call) from) $"
)
_DOUBT = re.compile(
    r"\b(?:может|будто|сказал[аи]?|говорит|says?|said|will|may|might|didn['’]t)\b|はず|打算|并未"
)


def observe(state, prose):
    from . import family_language, scene_reports

    cast = state["npcs"]
    if not cast:
        return
    aliases = family_language.aliases(cast)
    # Keep the attribution, but never treat dialogue itself as an action.
    for raw in scene_reports.sentences(prose):
        line = knowledge.roster_key(raw)
        if (
            scene_reports._UNCERTAIN.search(line)
            or family_language._DOUBT.search(line)
            or _DOUBT.search(line)
        ):
            continue
        for alias, who in aliases.items():
            if not who or cast[who].get("dead") or alias not in line:
                continue
            edge = r"[^\W\u3040-\u30ff\u3400-\u9fff]"
            for hit in re.finditer(rf"(?<!{edge}){re.escape(alias)}(?!{edge})", line):
                before, after = line[: hit.start()], line[hit.end() :]
                if (
                    _FROM.search(before)
                    or _REMOTE.match(after)
                    or (
                        before.endswith(("收到了", "收到", "接到了", "接到"))
                        and after.startswith(("的来信", "的来电", "的消息"))
                    )
                    or (_LOCAL.match(after) and scene_runtime.present(state, who))
                ):
                    cast[who]["initiative_left"] = REST
                    break
