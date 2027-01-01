"""Ground a single conversational turn in the active thread."""
from __future__ import annotations

import re

from .morph import stems
from .temporal import calendar_note

Turn = tuple[str, str, float]

_LISTEN = re.compile(
    r"\b(?:без (?:твоих )?(?:советов|разбора|анализа|рекомендаций|вопросов)|"
    r"не (?:хочу|надо|нужно|давай|стоит) [^.!?]{0,55}(?:совет\w*|разбир\w*|анализ\w*|решени\w*|обсужда\w*)|"
    r"не (?:советуй|анализируй|разбирай|расспрашивай)|выговориться|выслушай|"
    r"побудь (?:со мной|рядом)|послушай меня|посидим (?:так|молча)|помолчим)\b", re.I)
_ASK = re.compile(
    r"\b(?:перевед\w+|цитир\w*|напиши|перепиши|разбери|посоветуй|подскажи|"
    r"дай совет|как (?:мне |нам )?(?:лучше )?поступить|что (?:мне )?делать|"
    r"теперь (?:хочу|давай|скажи)|помоги)\b", re.I)
_FEEL = re.compile(
    r"\b(?:обидн\w*|грустн\w*|одиноко|расстроен\w*|расстроил\w*|задело|тяжело|"
    r"больно|тоскливо|тревожно|страшно|не по себе|вымотал\w*|устал\w*|"
    r"в голове (?:гоняю|крутится)|не выходит из головы)\b", re.I)
_DECIDED = re.compile(
    r"\b(?:я решил[аи]?|мы решили|решено|передумал[аи]?|утверждаю|назову|выбираю|"
    r"останови(?:лся|лась|лись) на|оставляем|убираем|пусть|поправка|уточню|"
    r"перенесли|вс[её][ -]таки (?:перв\w*|втор\w*|трет\w*)|не кладу|в итоге)\b", re.I)
_MAYBE = re.compile(
    r"\b(?:а если|может быть|что если|допустим|представь|я бы|я пока думаю|"
    r"под вопросом|не решил\w*|не утвержда\w*|только спросил\w*)\b", re.I)
_OWNER = re.compile(
    r"\b(?:кто (?:из нас )?(?:предлож\w*|придум\w*|сказал\w*|решил\w*)|чья идея|"
    r"или ты (?:предлож\w*|сказал\w*|придум\w*)|ты (?:предлож\w*|придум\w*) или я)\b", re.I)
_RECALL = re.compile(
    r"\b(?:напомни|помнишь|договарив\w*|договорил\w+|утверд\w*|точно решено|"
    r"мы (?:его |её |это |в итоге )*назвали|(?:я|мы) (?:в итоге )?решил\w*|"
    r"что (?:у нас |тогда |там )*(?:решено|выбрали)|я (?:тебе )?(?:рассказывал|говорил)\w*)\b", re.I)
_WHEN = re.compile(r"\b(?:когда(?! [^,.!?]{1,45},)|(?:в|на) как\w+ день|во сколько|котор\w+ час|времени)\b", re.I)
_SCHEDULE = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|\b(?:понедельник\w*|вторник\w*|сред[ау]|"
    r"четверг\w*|пятниц\w*|суббот\w*|воскресень\w+|сегодня|завтра|вчера|послезавтра|"
    r"позавчера|(?:в|к|до|после|около|с) (?:\d{1,2}|полдень|полночь|час|два|три|четыре|"
    r"пять|шесть|семь|восемь|девять|десять|одиннадцать|двенадцать)(?: утра| ночи| вечера)?)\b(?! (?:раз\w*|слоя|руки|слова|счёта)\b)", re.I)
_BRIEF = re.compile(r"\b(?:в одной фразе|одн(?:ой фразой|им предложением|о предложение)|"
                    r"в двух словах|(?:скажи|ответь) (?:кратко|коротко))\b", re.I)
_ASSUMPTION = re.compile(r"\bкто (?:у нас |же )?(?:уже )?\w+(?:л[аи]?|лся|лась|лись)\b", re.I)
_QUOTED = re.compile(r'«[^»]*»|“[^”]*”|"[^"]*"|\x60[^\x60]*\x60')
_STOP = {"напомн", "помн", "элиз", "год", "нов", "предлож", "итог", "реш", "назва",
         "тепер", "слуша", "последн", "придумал", "дела", "вариант", "точн", "сказа",
         "имен", "договор", "утверд", "хоч", "дава", "говор", "сейчас", "ден", "успел", "поня", "взят", "сдела"}


_DEVELOP = re.compile(
    r"\b(?:подроб\w*|сравни\w*|придумай|предложи|распиши|продолжи|объясни|разверни|"
    r"проанализируй|обоснуй|примеры|вариант[аы]|по пунктам)\b", re.I)
_PREFERENCE = re.compile(r"\b(?:как тебе|что (?:тебе )?(?:нравится|ближе|лучше)|како\w+ выбрала бы)\b", re.I)
_MENTION = re.compile(
    r"\bя (?:ведь |же |ещ[её] |тебе |так и )*не (?:сказал|говорил|упоминал|уточн(?:ил|ял)|"
    r"называл|рассказывал)[а]?\b", re.I)
_LOCATION = re.compile(
    r"\bя\s+(?:(?:уже|вот|пока|теперь|сейчас|тут|наконец|только что)\s+){0,3}"
    r"(?:(?:на|в|во|к|из|до)\s+(?:[а-яё-]+\s+){1,2})?(?:перебрал(?:ся|ась)|выш(?:ел|ла)|уш[её]л|ушла|приш[её]л|пришла|"
    r"вернул(?:ся|ась)|переехал[а]?|добрал(?:ся|ась))\b", re.I)
_IRONY = re.compile(r"\b(?:ну да|ага,? конечно|как раз то|ровно то|только (?:этого|об этом))\b", re.I)
_TENTATIVE = re.compile(r"\b(?:я (?:пока )?дума(?:л[а]?|ю)|я бы|хотел[а]? бы|возможно|может быть)\b", re.I)
_RETRACTED = re.compile(r"^[^.!?\n]{0,140}\bпередумал[аи]?\s*[.!]\s+", re.I)


def current_choice(turn: Turn) -> Turn:
    """Keep the revised choice when summarizing a correction."""
    role, text, when = turn
    if role == "user" and (match := _RETRACTED.match(text)):
        rest = text[match.end():]
        if (decision(rest) and not re.search(r"\bне\s+передумал", match[0], re.I)
                and not re.search(r"\b(?:перв|втор|трет)\w*", text, re.I) and not _SCHEDULE.search(match[0])):
            return role, rest, when
    return turn


def _tone(text: str, plain: str) -> str:
    if _ASK.search(plain) or _DEVELOP.search(plain):
        return ""
    if "?" in plain:
        if _MENTION.search(plain):
            return ("Сверь, было ли упоминание этой детали. Ответь только об этой детали, одной короткой фразой. "
                    "Не подбирай варианты и не угадывай ответ.")
        if _PREFERENCE.search(plain) and " или " in plain.lower():
            return ("Тебя спрашивают о личном предпочтении. Выбери по ощущению и одной короткой фразой скажи, "
                    "чем зацепило. Говори от себя в женском роде.")
        if _MAYBE.search(plain):
            return ("Дай один отклик на предложенную возможность в паре фраз. Сохрани, "
                    "где именно и у кого находится деталь. Не сочиняй продолжение.")
    if _IRONY.search(plain) and ("🙃" in text or re.search(r"\bмечтал[а]?\b", plain, re.I)):
        return ("Здесь возможна ирония. Подхвати настроение коротко, своими словами. "
                "Не подтверждай чужие слова как факт и не принимай шутку за решение.")
    return ""


def decision(text: str) -> bool:
    return bool(_DECIDED.search(text) and not _MAYBE.search(text) and "?" not in text)


def _listen(text: str) -> bool:
    return bool(_LISTEN.search(text) and not _ASK.search(text))


def terms(text: str) -> set[str]:
    return set(stems(re.sub(r"-то\b", "", text[:1500]), 3)) - _STOP


_STORY = re.compile(r"\b(?:\w*спектакл\w*|пьес\w*|сюжет\w*|рассказе|персонаж\w*|сценари\w*|романе|фильм\w*)\b", re.I)
_SWAP = re.compile(r"\b(?:перепутал[аи]?|поправка|наоборот (?:тебе )?сказал[аи]?|вс[её] наоборот|т[её]зка)\b", re.I)


def _same_name(text: str, users: list[Turn]) -> bool:
    for _, old, _ in users[:12]:
        if _STORY.search(old):
            for name in re.findall(r"(?<![.!?] )\b[А-ЯЁ][а-яё]{2,}\b", old[1:1000]):
                if name not in {"Сейчас", "Только", "Если", "Как", "Это", "Что", "Она", "Хочу", "Ещё"} and (
                        re.search(rf"\b{name}\b", text)):
                    return True
    return False


def _proposal(keys: set[str], turns: list[Turn]) -> Turn | None:
    best = None
    score = 1
    for role, body, stamp in reversed(turns):
        if role != "assistant":
            continue
        for sentence in re.split(r"(?<=[.!?])\s+|\n", body[:2000]):
            common = len(keys.intersection(terms(sentence)))
            if common >= 2 and common > score:
                best = (role, sentence, stamp)
                score = common
    return best


_RECAP = re.compile(
    r"\b(?:что (?:у нас |тогда |там |в итоге |точно )*(?:решено|выбрали)|"
    r"(?:что|чем) я в итоге решил[а]?|(?:успел[а]? |уже )утвердить|мы (?:\w+ ){0,2}назвали)\b", re.I)
_ORDINAL = re.compile(r"\b(?:вс[её][ -]таки|выбираю|бер[её]м|оставляем) (?:перв|втор|трет)\w*\b", re.I)
_RESCHEDULE = re.compile(r"\b(?:перенес\w*|перен[её]с|вместо|вс[её][ -]таки|оказывается|поправка)\b", re.I)


def _recap(plain: str, users: list[Turn], keys: set[str]) -> list[Turn]:
    """Include the surrounding statements when recapping a choice."""
    broad = bool(_RECAP.search(plain))
    matching = [u for u in users if decision(u[1]) and terms(u[1]) & keys]
    if not broad or (matching and "назвали" not in plain.lower()):
        return matching[:3]
    found = []
    for i, turn in enumerate(users):
        body = turn[1]
        if i < 12:
            if _ORDINAL.search(body) and i + 1 < len(users):
                alternatives = users[i + 1]
                if " или " in alternatives[1].lower():
                    found.extend([turn, alternatives])
                    break
            if _MAYBE.search(body) and "?" in body:
                found.append(turn)
                continue
        if not decision(body):
            continue
        if terms(body) & keys or (i < 8 and not _SCHEDULE.search(body)):
            found.append(turn)
    return found[:4]


def focus(text: str, turns: list[Turn], now: float, *, adjacent: bool) -> tuple[list[str], list[Turn]]:
    """Collect a transient hint and its supporting utterances."""
    plain = _QUOTED.sub("", text)
    users = [t for t in turns if t[0] == "user"]
    previous = users[0][1] if users and adjacent else ""
    if _listen(plain) or (_FEEL.search(plain) and _listen(_QUOTED.sub("", previous))
                          and "?" not in plain and not _ASK.search(plain)):
        return (["Человек просит просто побыть рядом. Ответь одной тёплой фразой, без советов, "
                 "вопросов, разбора причин и оценок. Не объясняй за него, что он чувствует."], [])
    tone = _tone(text, plain)
    notes = [tone] if tone else []
    sources: list[Turn] = []
    if _SWAP.search(plain):
        notes.append("Это поправка. Прими её буквально, не меняй роли местами повторно.")
    elif _same_name(plain, users) and not _STORY.search(plain):
        notes.append("То же имя может относиться к другому человеку. Не переноси сюжет в быт. "
                     "Если связь с историей неясна, откликнись без догадок или коротко уточни, о ком речь.")
    if ("?" not in plain and _STORY.search(plain) and re.search(r"\bпридумал[аи]?\b", plain, re.I)
            and not _ASK.search(plain) and not _DEVELOP.search(plain)):
        notes.append("Человек делится завязкой. Откликнись на одну деталь и дай ему продолжить. "
                     "Не пересказывай завязку, не меняй обстоятельства и не оценивай ещё не рассказанный конец.")
    if plain.count("?") > 1 and re.search(r"\b(?:кто|что) из (?:двух|них)\b", plain, re.I):
        notes.append("Здесь два отдельных вопроса. На каждый ответь одной фразой. Не связывай темы между собой.")
    if _BRIEF.search(plain):
        notes.append("Уложись в одну короткую фразу, сохрани ключевые слова.")
    if _FEEL.search(plain) and not _ASK.search(plain) and "?" not in plain:
        notes.append("Откликнись коротко и по-человечески, без оценки и совета. Не толкуй чужие слова и мотивы. "
                     "Не придумывай длительность переживания.")
    if not tone and _MAYBE.search(plain) and not _RECAP.search(plain):
        notes.append("Это обсуждение возможности. Не утверждай, что так всё и было или так уже решили.")
    if _ASSUMPTION.search(plain):
        notes.append("Проверь предпосылку вопроса. Если факт неизвестен, скажи, что его не называли. "
                     "Отсутствие сведений ещё не означает, что этого не было. Не обосновывай ответ "
                     "похожими словами из другой темы. Если сведений нет, достаточно одной фразы.")
    if re.search(r"\bтолько то,? что я (?:сам[а]? )?(?:говорил|рассказывал|писал)[а]?\b", plain, re.I):
        notes.append("Ответь по словам человека из истории только о том, о ком или о чём спросили. "
                     "Не добавляй сведения о других людях, не меняй родственные связи.")
    own = bool(_OWNER.search(plain))
    remember = bool(_RECALL.search(plain) and ("?" in text or "напомни" in plain.lower()))
    if own or remember or ("?" in text and _RECAP.search(plain)):
        notes.append("Отдели прямо подтверждённые решения человека от вопросов и предложений. "
                     "Твои идеи остаются твоими. Ограничь ответ тем, о чём спросили. Неизвестное не дополняй. Если источник неясен, скажи об этом.")
        keys = terms(text)
        if own and (proposal := _proposal(keys, turns)):
            sources.append(proposal)
        if not _WHEN.search(plain):
            sources.extend(_recap(plain, users, keys))
            if _RECAP.search(plain):
                notes.append("В ответ включи лишь явный выбор и последние поправки. "
                             "Всё, о чём человек лишь спросил «а если», исключи из списка решений.")
    when = bool(_WHEN.search(plain))
    if _SCHEDULE.search(plain) or _SCHEDULE.search(previous) or when:
        if when:
            dated = [u for u in users if _SCHEDULE.search(u[1]) and "?" not in u[1]]
            keys = terms(plain)
            matches = [t for t in dated if terms(t[1]).intersection(keys)]
            if matches:
                newer = dated[:dated.index(matches[0])]
                moves = [t for t in newer if _RESCHEDULE.search(t[1])]
                sources.extend(moves[:1] + matches[:2])
            elif re.search(r"\b(?:договор\w+|договарив\w+)\b", plain, re.I):
                sources.extend(dated[:2])
            if any(_RESCHEDULE.search(t[1]) for t in sources):
                notes.append("Если договорённость уточняли, назови только последний вариант со слов человека. "
                             "Не оспаривай его на основании прежнего ответа Элизы.")
        if when or _RESCHEDULE.search(plain):
            notes.append(calendar_note(now))
            if re.search(r"\bкогда (?:я |мы )?(?:должен|должна|должны|нужно|надо)\b", plain, re.I):
                notes.append("Человек сверяет расписание. Назови дни, не утверждай, что дела уже сделаны.")
        notes.append("Сохрани связь времени с действием и его участником. Сохрани отрицания и условия. Планы, ирония и пожелания "
                     "не означают, что событие произошло. Не добавляй время, если оно не нужно.")
    return notes, sources[:4]


def spoken_reply(question: str, draft: str) -> str:
    """Remove a service preamble only when a spoken reply follows."""
    if "\n\n" not in draft or _ASK.search(question) or _DEVELOP.search(question):
        return draft
    plan, _, rest = draft.partition("\n\n")
    if (rest.strip() and len(plan) <= 250 and re.match(
            r"^(?:Коротко|Задача|Нужно|План ответа):\s*(?:отреагировать|откликнуться|подхватить|"
            r"ответить|уточнить|не додумывать)\b", plan, re.I)
            and re.search(r"\.\s*Не [а-яё]+(?:ть|ться)\b", plan, re.I)):
        return rest.strip()
    return draft


def before_idea(text: str) -> str:
    """Separate a correction from an unrelated new proposal."""
    parts = re.split(r"(?<=[.!])\s+", text)
    last = parts[-1]
    if (len(parts) < 2 or not _TENTATIVE.search(_QUOTED.sub("", last)) or decision(last)
            or re.search(r"\b(?:но|решил[аи]?|выбрал[аи]?|утвердил[аи]?)\b", last, re.I)):
        return text
    confirmed = text[:text.rindex(last)].rstrip()
    return confirmed if len(terms(confirmed)) >= 3 else text


def brief_retry(text: str, draft: str) -> tuple[str, str] | None:
    """Retry a self-contained utterance without unrelated context."""
    if len(text) > 350 or "\n" in text or "`" in text:
        return None
    plain = _QUOTED.sub("", text)
    if _ASK.search(plain) or _DEVELOP.search(plain) or _RECAP.search(plain) or _OWNER.search(plain):
        return None
    if _RETRACTED.match(plain):
        _, decision_text, _ = current_choice(("user", text, 0.0))
        if (decision_text != text and (terms(text) - terms(decision_text)) & terms(draft)
                and not re.search(r"\b(?:без|вместо|не|отмен\w*)\b", draft, re.I)):
            return "Прими новое решение. Сохрани все его детали, включая отрицания.", decision_text
    if "?" not in plain and "🙃" in text and len(draft) > 160:
        if _IRONY.search(plain):
            return "Понимаешь, что человек иронизирует. Посочувствуй ему по-дружески, без советов и планов.", text
        if _LOCATION.search(plain):
            return ("Посочувствуй с улыбкой. Не меняй детали, не давай советов и не сочиняй "
                    "истории о себе."), text
    if _SWAP.search(plain) and "?" not in plain:
        confirmed = before_idea(text)
        if (confirmed != text and (terms(text[len(confirmed):]) - terms(confirmed)) & terms(draft)
                and not re.search(r"\b(?:иде\w*|задумк\w*|дума\w*|можно|вариант\w*|возмож\w*|пока|если|предлож\w*)\b|\?",
                                  draft, re.I)):
            return "Коротко подтверди только исправленные роли. Сохрани действия каждого.", confirmed
        if (re.search(r"\bт[её]зка\b", plain, re.I) and (len(draft) > 160
                or re.search(r"\b(?:я|мне|меня|со мной|мы|твой т[её]зка)\b", draft, re.I))):
            return ("Подхвати шутку собеседника. Не пересказывай его планы. "
                    "Не добавляй участников или советов."), text
    if (len(draft) > 160 and "?" in plain and " или " in plain.lower()
            and _PREFERENCE.search(plain) and len(_QUOTED.findall(text)) == 2):
        return "Назови один вариант и опиши ощущение от его звучания. Без разбора сюжета.", text
    return None


def short_result(question: str, reply: str) -> str:
    """Extract a complete statement from a longer comparison."""
    if len(reply) <= 200:
        return reply
    titles = _QUOTED.findall(question)
    if len(titles) == 2 and _PREFERENCE.search(question):
        first = re.split(r"(?<=[.!])\s+", reply, maxsplit=1)[0]
        if (len(first) <= 160 and sum(t in first for t in titles) == 1
                and not re.search(r"\b(?:но|не|хотя|а вот|хуже)\b", first, re.I)
                and re.search(r"\b(?:мне|ближе|нравится|выбрала|взяла|я за)\b", first, re.I)):
            return first
    return ""


def review_request(question: str, draft: str, messages: list[dict]) -> str:
    """Check whether a fact was attributed to the wrong speaker."""
    if not _RECAP.search(question) or _OWNER.search(question) or len(question) > 500:
        return ""
    users: list[Turn] = []
    for m in reversed(messages[-60:]):
        body = m.get("content")
        if m.get("role") != "user" or not isinstance(body, str) or body == question:
            continue
        if body.lstrip().startswith("[") or len(body) > 1500:
            break
        users.append(("user", body, 0.0))
    evidence = _recap(question, users, terms(question))
    choices = [t for t in evidence if decision(t[1])]
    if not choices:
        return ""
    for i, t in enumerate(users[:12]):
        if "?" not in t[1] or not _MAYBE.search(t[1]):
            continue
        later = users[:i]
        if not any(u in choices for u in later):
            continue
        if any(re.match(r"^(?:да[,! ]|соглас\w+|так и сделаем|именно|хорошо|так и оставим)", u[1], re.I)
               for u in later):
            continue
        def shared(body: str, hypothesis: str = t[1]) -> set[str]:
            stems_here = terms(body)
            return {w for w in terms(hypothesis) if w in stems_here or (
                len(w) >= 4 and any(len(v) == len(w) + 1 and v.startswith(w) for v in stems_here))}
        uncertain = shared(draft) - shared(question)
        for u in later:
            uncertain -= shared(u[1])
        if not uncertain:
            continue
        facts = [current_choice(u)[1] for u in reversed(evidence)
                 if u in choices or (" или " in u[1].lower() and not _MAYBE.search(u[1]))]
        if "назвали" in question.lower() and not any(" или " in s.lower() or "назов" in s.lower()
                                                      for s in facts):
            return ""
        return "\n".join(facts)
    return ""
