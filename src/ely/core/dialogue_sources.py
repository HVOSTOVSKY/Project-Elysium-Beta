"""Select source messages for claims in ordinary chat."""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import dialogue_focus as cues
from .dialogue_focus import Turn, decision, terms

_CREATIVE = re.compile(
    r"\b(?:предложи|придумай|продолжи|посоветуй|как тебе|как бы|как думаешь|"
    r"помоги|что думаешь|как лучше|давай придумаем|почему|объясни)\b", re.I)
_ROLES = re.compile(
    r"\b(?:кто|чей|кого|кому)\b.*\b(?:что|кто|где|кому|кого)\b|"
    r"\b(?:что|где|кому)\b.*\bкто\b", re.I | re.S)
_CHECK = re.compile(r"\b(?:перепут\w*|переверну\w*|опять|снова|в итоге|напомни|обратно|верн[её]мся)\b", re.I)
_PLAN = re.compile(r"\b(?:собирались|планировали|хотели)\b", re.I)
_WITH = re.compile(r"\bмы (?:вместе )?с(?:о)? (?!тобой|вами|ним\b|ней\b|ними\b)\w+", re.I)
_TITLE = re.compile(r"\b(?:подписа\w*|называ\w*|назва\w*|назов\w*|названи\w*|озаглав\w*)\b", re.I)
_EXCLUDE = re.compile(r"\bникаких\s+[а-яё-]+(?:\s+[а-яё-]+)?(?=\s+(?:на|в|у|для|по|с)\b|[.,!?;]|$)", re.I)
_STYLE = re.compile(r"\b(?:от руки|вручную|никаких|только текст|надпись|напечата\w*)\b", re.I)
_NAMES = re.compile(r"\b[А-ЯЁ][а-яё]{2,}\b")
_GOODNIGHT = re.compile(
    r"^(?:(?:ну вс[её]|ладно|вс[её]|уже)[.,! ]+)*(?:(?:я )?(?:спать|иду спать|ложусь спать)|"
    r"спокойной ночи|доброй ночи|(?:я )?выключаю свет(?=[.! ]+спасибо))"
    r"[.! ]*(?:спасибо\b[^?!.]{0,60}[.! ]*)?$", re.I)
_NAMESAKE = re.compile(r"\bт[её]зк[аи]\b", re.I)
_REQUEST = re.compile(r"\b(?:просил[аи]?|попросил[аи]?|просит|просят)\b", re.I)
_OTHER = re.compile(r"\b(?:е[её]|его|их) (?:собственн[а-яё]+ )?([а-яё-]+)\b", re.I)
_OWN = re.compile(r"\b(?:(?:мо|тво)[йяеёи]|(?:на|ва)ш[аеёи]?) (?:собственн[а-яё]+ )?([а-яё-]+)\b", re.I)
_FIRST_PERSON = re.compile(r"\b(?:я ([а-яё]{2,}[ую])|([а-яё]{2,}[ую]) я)\b", re.I)
_REQUEST_SHIFT = re.compile(r"\b(?:ты|я) (?:сам[а]? |же |тоже |ведь ){0,2}(?:по)?просил[аи]?\b", re.I)
_REVISION = re.compile(r"\b(?:передумал[аи]?|переигра\w*|вместо|меняю решение)\b", re.I)
_INTENDED = re.compile(r"\b(?:напи(?:шу|шем)|подпи(?:шу|шем)|назов(?:у|[её]м)|нанесу|напечатаю)\b", re.I)
_COMPLETED = re.compile(r"\b(?:(?:написа|подписа|назва|напечата)(?:л[аио]?|н[аыо]?)|нан[её]с(?:л[аои])?)\b", re.I)
_UNWANTED = re.compile(r"\b(?:без|никаких)\s+([а-яё-]+(?:\s+(?:и|или)\s+[а-яё-]+)*)", re.I)
_WITHOUT = re.compile(r"\bбез\s+([а-яё-]{3,})\b", re.I)
_NEGATED = re.compile(r"\bне\s+([а-яё]{4,})", re.I)
_DAY = re.compile(r"\b(?:понедельник|вторник|сред[ау]|четверг|пятниц[ау]|суббот[ау]|воскресенье)\b", re.I)
_BLOCKED = re.compile(r"\b(?:занят[аоы]?|не (?:может|могу|получится|смож\w*|подходит))\b", re.I)
_MOVE = re.compile(r"\b(?:перен[её]с\w*|оказывается|договорились|в итоге|вс[её][ -]таки|поправка)\b", re.I)
_RECALL_DAY = re.compile(r"\b(?:(?:на|в) како[йе] (?:день|число)|на когда|во сколько)\b", re.I)
_ACCEPT = re.compile(r"^(?:да[,! ]+)?(?:так и (?:сделаем|оставим)|соглас[еа]\w*|бер[её]м|утверждаю)\b", re.I)
_SUMMARY = re.compile(r"\b(?:успел[аи]? утвердить|точно решено|уже утвердил\w*|что решили)\b", re.I)
_PICK = re.compile(r"\b(?:беру|бер[её]м|оставим|выбираю|вс[её][ -]таки) (?:перв|втор|трет)\w*\b", re.I)
_DOUBT = re.compile(
    r"\b(?:не (?:могу |могу точно |получается )?(?:подтвер\w*|установ\w*|знаю|помню|вижу|нашла|скажу)|"
    r"неясно|непонятно|нет подтверждения)\b[^.!?;]{0,45}(?:,| ли)\s*(?:что|был[аои]?)?$", re.I)
_ATTRIBUTED = re.compile(
    r"\b(?:(?:это|был[аои]?|была бы) (?:мо[еёяйи]|моим[аи]?|моей|тво[еёяйи]|твоим[аи]?|твоей)|"
    r"(?:мо[еёяйи]|тво[еёяйи]) (?:версия|вариант|сравнение|добавление|догадка|трактовка))\b|"
    r"\b(?:(?:моя|твоя|наша) (?:задумка|мысль|идея|версия)|(?:мо[её]|тво[её]) предложение|"
    r"(?:я|ты) (?:(?:как раз|ведь|это|тогда|сам[а]?|тебе|мне|и) ){0,4}(?:предлож|придум|сказал|добавил)\w*|"
    r"(?:предложил|придумал|сказал)[аи]? (?:это )?(?:я|ты)|(?:идея|предложение) (?:моя|твоя|мо[её]|тво[её]))\b", re.I)


def claims_author(text: str) -> bool:
    for match in _ATTRIBUTED.finditer(text):
        prefix = text[max(0, match.start() - 80):match.start()].lower().rstrip()
        if not (" " + prefix).endswith((" не", " ни")) and not _DOUBT.search(prefix):
            return True
    return False


_DIRECT = "Ответь по существу одной-двумя фразами. Не добавляй объяснений, догадок и новых обстоятельств."


@dataclass(frozen=True)
class Selection:
    instruction: str
    sources: list[Turn]
    unknown_author: bool = False
    recap: bool = False
    direct: bool = False
    exclusion: str = ""
    anchor: str = ""
    discussion: bool = False
    requester: str = ""
    roles: bool = False

    def swaps_person(self, question: str, reply: str) -> bool:
        """Detect reversals of the people involved in the action."""
        plain = cues._QUOTED.sub("", reply)
        if self.roles:
            def actions(body: str) -> set[str]:
                return {a or b for a, b in _FIRST_PERSON.findall(cues._QUOTED.sub("", body.lower()))}

            first = actions(reply)
            return bool(first and any(first & actions(t[1]) for t in self.sources if t[0] == "user"))
        if self.requester:
            name = re.escape(self.requester)
            address = (rf"(?:,\s*{name}[,.!?]|(?:^|:\s+){name},\s+"
                       r"(?!(?:кажется|наверное|возможно|похоже|кстати|видимо|думаю)\b))")
            return bool(_REQUEST_SHIFT.search(plain) or re.search(address, plain, re.I))
        if self.anchor:
            source = cues._QUOTED.sub("", question)
            detail = set(_OTHER.findall(source.lower())) - set(_OWN.findall(source.lower()))
            return bool(detail.intersection(_OWN.findall(plain.lower())))
        return False

    def chosen_option(self) -> tuple[str, str]:
        """Match a confirmed option with its original wording."""
        rows = [row[1] for row in reversed(self.sources)]
        for i, options in enumerate(rows[:-1]):
            pick = _PICK.match(rows[i + 1])
            labels = cues._QUOTED.findall(options)
            if pick and len(labels) == 2 and " или " in options.lower():
                choice = pick[0].split()[-1].lower()
                if (re.fullmatch(r"(?:перв|втор)(?:ое|ая|ый|ой|ую)", choice)
                        and not cues._MAYBE.search(rows[i + 1]) and "?" not in rows[i + 1]):
                    title = labels[int(choice.startswith("втор"))]
                    rows[i] = "Выбран вариант " + title
                    return title[1:-1], "\n".join(rows)
        return "", "\n".join(rows)

    def loses_detail(self, text: str) -> bool:
        if not self.anchor:
            return False
        key = terms(self.anchor.split()[-1])
        return bool((key and not key.intersection(terms(text))) or re.search(
            r"\b(?:значит|то есть|выходит|получается|весь (?:день|вечер)|с самого начала|"
            r"(?:он|она) (?:сам[а]? |уже )?[а-яё]+л[а]?)\b", text, re.I))

    def reverses_choice(self, draft: str) -> bool:
        if self.exclusion:
            source = cues._QUOTED.sub("", " ".join(t[1] for t in self.sources if t[0] == "user"))
            if (_INTENDED.search(source) and not _COMPLETED.search(source)
                    and _COMPLETED.search(cues._QUOTED.sub("", draft))):
                return True
            denied_items = terms(" ".join(_UNWANTED.findall(draft)))
            return bool(denied_items - terms(self.exclusion))
        if not self.recap or "без " not in draft.lower():
            return False
        choices = " ".join(t[1] for t in self.sources if decision(t[1]))
        denied = terms(" ".join(_WITHOUT.findall(choices)))
        excluded = terms(" ".join(_WITHOUT.findall(draft)))
        return bool((excluded - denied) & terms(choices))


def _same_root(left: str, right: str) -> bool:
    return left == right or (len(left) >= 5 and len(right) >= 5 and left[:4] == right[:4]
                             and left.endswith(("ет", "ёт", "ит", "ут", "ют", "ат", "ят"))
                             and right.endswith(("ет", "ёт", "ит", "ут", "ют", "ат", "ят")))


def _origin(text: str, turns: list[Turn]) -> tuple[int, Turn] | None:
    """Find the original statement without treating questions as evidence."""
    keys = terms(text)
    negative = _NEGATED.findall(text.lower())
    for i in range(len(turns) - 1, -1, -1):
        role, body, stamp = turns[i]
        for sentence in re.split(r"(?<=[.!?])\s+|\n", body[:2000]):
            if cues._OWNER.search(sentence) or (role == "user" and "?" in sentence and not cues._MAYBE.search(sentence)):
                continue
            neg = _NEGATED.findall(sentence.lower())
            common = keys & terms(sentence)
            if negative:
                if not any(_same_root(x, y) for x in negative for y in neg):
                    continue
                if not common - terms(" ".join(negative)):
                    continue
            elif len(common) < 2 or neg:
                continue
            return i, (role, sentence, stamp)
    return None


def _roles(text: str, users: list[Turn]) -> list[Turn]:
    keys = terms(text) - {"доста", "ладн", "обратн", "опя", "важн", "момент"}
    matches = [i for i, u in enumerate(users) if terms(u[1]) & keys and "?" not in u[1]]
    if not matches:
        return []
    chosen = set(matches[:6])
    for i in list(chosen):
        for j in range(max(0, i - 5), i):
            if (decision(users[j][1]) and not cues._SCHEDULE.search(users[j][1])
                    and not _PICK.search(users[j][1])):
                chosen.add(j)
        if i and users[i - 1][1].lower().startswith(("в ней ", "в нём ", "там ", "в нем ")):
            chosen.add(i - 1)
    return [users[i] for i in sorted(chosen)[:10]]


def _choices(users: list[Turn], keys: set[str]) -> list[Turn]:
    decided = [t for t in users[:24] if decision(t[1]) and not cues._SCHEDULE.search(t[1])]
    direct = [t for t in decided if terms(t[1]) & keys]
    if direct:
        return direct[:3]
    recent = decided[:3]
    for i, t in enumerate(users[:24]):
        if _PICK.search(t[1]) and i + 1 < len(users) and " или " in users[i + 1][1].lower():
            return [u for u in recent if u != t] + [t, users[i + 1]]
    return recent


def _changed_day(sources: list[Turn]) -> Turn | None:
    for role, text, stamp in sources:
        if not _DAY.search(text):
            continue
        if len(_DAY.findall(text)) != 2 or not _BLOCKED.search(text):
            return None
        parts = re.split(r"(?<=[.!?])\s+|\n|, (?:а|но|потому что) ", text)
        choices = [s for s in parts if _DAY.search(s) and not _BLOCKED.search(s)]
        if len(choices) == 1 and _MOVE.search(choices[0]) and not re.search(
                r"\b(?:не|если|может|свобод\w*)\b", choices[0], re.I):
            return role, choices[0], stamp
        return None
    return None


def history_limit(text: str) -> int:
    if len(text) <= 500 and "?" in text and _PLAN.search(text) and cues._QUOTED.search(text):
        return 160
    return 80


def select(text: str, turns: list[Turn], sources: list[Turn]) -> Selection | None:
    """Select relevant sources from the active conversation."""
    plain = cues._QUOTED.sub("", text)
    if (not turns or len(text) > 500 or cues._ASK.search(plain) or _CREATIVE.search(plain)
            or (cues._DEVELOP.search(plain) and not cues._RECAP.search(plain))):
        return None
    users = [u for u in turns if u[0] == "user"]
    if (not users or cues._listen(plain)
            or re.search(r"\b(?:запомни|запиши|сохрани|обнови|внеси|удали|забудь)\b", plain, re.I)):
        return None
    if _GOODNIGHT.fullmatch(text.strip()):
        return Selection("Собеседник прощается. Ответь тепло и коротко, без вопросов и напоминаний о планах.",
                         [], direct=True)
    if ("?" not in plain and _RECALL_DAY.search(users[0][1]) and _changed_day([("user", text, 0.0)])
            and re.search(r"\b(?:нам|мы) с(?:о)? (?!тобой\b|вами\b)\w+", users[0][1], re.I)):
        return Selection("Коротко подтверди новый день, указанный собеседником. Это их встреча. "
                         "Не включай себя в планы, не добавляй даты и время.", users[:1], direct=True)
    if ("?" not in plain and _PICK.match(plain) and len(text) <= 120
            and " или " in users[0][1].lower()
            and len(cues._QUOTED.findall(users[0][1])) == 2):
        return Selection("Человек только что выбрал один из своих двух вариантов. "
                         "Подхвати его впечатление одной фразой. Не возвращайся к другим идеям.",
                         users[:1], direct=True)
    if ("?" not in plain and cues._IRONY.search(plain) and "🙃" in text
            and re.search(r"\b(?:пишет|написал[аи]?|говорит|сказал[аи]?),? что\b", plain, re.I)
            and (tone := cues._tone(text, plain))):
        return Selection(tone, [], direct=True)
    if ("?" in plain and cues._MAYBE.search(plain)
            and any(cues._STORY.search(u[1]) for u in users[:16])):
        location = re.search(r"\bесли ((?:на|в|под|над) [а-яё-]+(?: [а-яё-]+){0,2}?) (?:был[аои]?|будет)\b", plain, re.I)
        if location:
            obj = terms(location[1].split()[-1])
            source = next((u for u in users[:16] if obj & terms(u[1])), None)
            if source and cues._SWAP.search(source[1]):
                confirmed = cues.before_idea(source[1])
                if obj & terms(confirmed):
                    source = (source[0], confirmed, source[2])
                return Selection("Обсуждается деталь «" + location[1] + "». Что в этой идее цепляет? "
                                 "Поделись ощущением, которое она вызывает. Подойдёт одна короткая фраза. "
                                 "По внешнему признаку нельзя судить о содержимом или о том, кто его создал.",
                                 [source], direct=True, anchor=location[1], discussion=True)
    if ("?" not in plain and cues._LOCATION.search(plain) and not cues._STORY.search(plain)
            and not re.search(r"\b(?:вспомн\w*|обсуждал\w*|верн[её]мся|геро\w*|сцен\w*|сюжет\w*|глав[аеуы]|реплик\w*)\b", plain, re.I)
            and any(cues._STORY.search(u[1]) for u in users[:6])):
        return Selection("Человек рассказывает, что с ним происходит сейчас. Подхвати его тон "
                         "в одной короткой фразе. Не изменяй детали, не давай советов, не придумывай свой опыт.",
                         [], direct=True)
    if "?" not in plain and cues._SWAP.search(plain):
        if _NAMESAKE.search(plain):
            return Selection("Человек уточнил, о ком говорил. Участники уже названы. "
                             "Не включай себя в их планы и не переспрашивай о сказанном. "
                             "Подхвати шутку без совета. Достаточно одной короткой реплики.", users[:1], direct=True)
        names = set(_NAMES.findall(plain))
        if any(len(names.intersection(_NAMES.findall(u[1]))) >= 2 for u in users[:4]):
            tentative = bool(cues._TENTATIVE.search(plain))
            guide = (" Подтверди только роли. Отдельная задумка пока не решение, её пересказывать не нужно."
                     if tentative else "")
            return Selection("Человек сам заново распределил роли. Коротко подтверди новые действия "
                             "каждого. Не развивай историю и не добавляй действий." + guide, [],
                             discussion=tentative)
    elif ("?" not in plain and not cues._STORY.search(plain) and not cues._STORY.search(users[0][1])
          and cues._same_name(plain, users)):
        names = set(_NAMES.findall(plain))
        repeated = set().union(*(names.intersection(_NAMES.findall(u[1]))
                                 for u in users[1:12] if cues._STORY.search(u[1])))
        if repeated and repeated.isdisjoint(_NAMES.findall(users[0][1])):
            request = (" Сохрани, кто попросил и о чём. Просьба ещё не означает, что её выполнили."
                       if _REQUEST.search(plain) else "")
            requester = ""
            if request and len(repeated) == 1 and len(_REQUEST.findall(plain)) == 1:
                name = next(iter(repeated))
                if re.search(rf"(?:^|[.!]\s+){name} (?:(?!(?:я|ты|не|он|она|мы|они)\b)[а-яё-]+ ){{0,2}}"
                             r"(?:по)?просила?\b", plain):
                    requester = name
            return Selection("Откликнись коротко на то, что происходит сейчас. Не угадывай, кто "
                             "этот человек и что он думает. Не повторяй шутку. Если нужно, уточни, о ком речь."
                             + request, users[:1], requester=requester)
    if _REVISION.search(plain) and decision(plain):
        return Selection("Это поправка автора. Коротко откликнись на новый выбор. Не приписывай "
                         "прежние идеи себе. Не упоминай отменённый вариант и не оценивай собеседника.", [])
    if "?" not in plain and "напомни" not in plain.lower():
        return None
    if cues._OWNER.search(plain):
        origin = _origin(plain, turns)
        found = ([cues.current_choice(t) for t in _choices(users, terms(text))]
                 if _SUMMARY.search(plain) else [])
        if origin:
            index, source = origin
            found.append(source)
            if index and turns[index - 1][0] == "user" and _ACCEPT.search(turns[index - 1][1]):
                found.insert(0, turns[index - 1])
            who = "Элиза" if source[0] == "assistant" else "собеседник"
            guide = f"Первое найденное упоминание принадлежит автору с меткой «{who}»."
        else:
            guide = ("В доступной переписке подтверждения нет. Не приписывай эту идею ни себе, "
                     "ни собеседнику. Скажи, что источник неясен. Не перечисляй другие вопросы.")
        return Selection(guide + " Отдели авторство предложения от явного согласия. " + _DIRECT, found, unknown_author=origin is None)
    if _PLAN.search(plain) and (title_ref := cues._QUOTED.search(text)):
        keys = terms(title_ref[0])
        plans = [t for t in users if keys and keys <= terms(t[1])
                 and (decision(t[1]) or re.match(r"^Решил[аи]?, что ", t[1], re.I))
                 and "?" not in t[1] and not cues._MAYBE.search(t[1])]
        if len(plans) == 1 and _WITH.search(plans[0][1]):
            return Selection("Восстанови план из цитаты. Назови, с кем собеседник договорился. "
                             "Слово «мы» внутри цитаты принадлежит ему. Не включай себя в их планы. "
                             + _DIRECT, plans, direct=True)
    if _RECALL_DAY.search(plain) and sources and all(cues._SCHEDULE.search(t[1]) for t in sources):
        if "день" in plain.lower() and "во сколько" not in plain.lower() and (day := _changed_day(sources)):
            return Selection("Назови только день недели из последней поправки. Не добавляй дату и время.",
                             [day], direct=True)
        return Selection("Назови только запрошенный день или время последней договорённости. " + _DIRECT, sources)
    if _SUMMARY.search(plain) and not _TITLE.search(plain):
        sources = _choices(users, terms(text))
    if (_SUMMARY.search(plain) or cues._RECAP.search(plain)) and any(decision(t[1]) for t in sources):
        if _TITLE.search(plain) and not any(_TITLE.search(u[1]) or " или " in u[1].lower() for u in sources):
            return None
        sources = [cues.current_choice(u) for u in sources
                   if decision(u[1]) or (" или " in u[1].lower() and not cues._MAYBE.search(u[1]))]
        return Selection("Назови сам результат, без рассказа о том, как выбирали. Из двух вариантов возьми "
                         "выбранный. Не смешивай отменённый вариант с новым. Сохрани смысл "
                         "отрицаний дословно. Вопросы и предложения не включай. "
                         + _DIRECT, sources, recap=True)
    if _TITLE.search(plain) and cues._RECALL.search(plain):
        title = next((i for i, u in enumerate(users) if decision(u[1]) and _TITLE.search(u[1])
                      and terms(text) & terms(u[1])), None)
        if title is not None:
            facts = [u for i, u in enumerate(users) if i == title or
                     (abs(i - title) <= 3 and _STYLE.search(u[1]) and "?" not in u[1])]
            ban = next((m[0] for _, body, _ in facts if (m := _EXCLUDE.search(body))), "")
            limit = f" Ограничение «{ban}» касается только названного в нём предмета." if ban else ""
            return Selection("Назови дословно выбранную надпись и способ. Это план, само решение "
                             "ещё не означает, что он выполнен. Не вводи дополнительных условий."
                             + limit + " " + _DIRECT, facts, direct=True, exclusion=ban)
    if _ROLES.search(plain) and _CHECK.search(plain):
        if relevant := _roles(text, users):
            person = (" В выдержках «я» — собеседник. В ответе называй его «ты»."
                      if any(_FIRST_PERSON.search(t[1]) for t in relevant) else "")
            return Selection("Сверь роли и действия с последними поправками человека. "
                             "Укажи, кто именно что делает. Действие не означает владения предметом. "
                             "Не обсуждай, кто ошибался, не добавляй поз и движений. " + _DIRECT + person,
                             relevant, roles=True)
    return None
