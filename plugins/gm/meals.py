"""Resolve corroborated meals by participant, once per saved turn."""

import re

from ely.core.scope import current_scope

from . import chronicle, daily

_OPTIONS = re.compile(r"(?im)^\s*[*#_>🎲 ]*(?:варианты(?: действий)?|choices|options|選択肢|选项|選項)\s*[*_ ]*[:：]")
_SENTENCE = re.compile(r"[^.!?。！？\n;；]+[?？]?")
_UNCERTAIN = re.compile(
    r"[?？]|\b(?:если|не|бы|но|якобы|вчера|завтра|позже|только во сне|if|unless|but|not|never|yesterday|tomorrow|later|pretend)\b"
    r"|如果|并没有|没有|的话|假装|昨天|もし|ふり|昨日"
)
_EN_MEAL = r"(?:breakfast|lunch|dinner|supper|a meal)"
_EN_SNACK = r"(?:a snack|a sandwich|an apple|some bread|a slice of cake|a biscuit)"
_EN_DRINK = r"(?:(?:a cup of|some) )?(?:tea|coffee|cocoa|milk|broth)"
_RU_DRINK = r"(?:чай|чая|кофе|отвар|какао|молоко|бульон)"
_RU_FOOD = r"(?:бутерброд|пирог|булочку|хлеб|яблоко|суп|печенье)"
_JA_EAT = r"を食べ(?:る|た|ます|ました)"
_ZH_EAT = r"吃(?:完了?|了)?"

# Match the start of a direct statement. Each language keeps its own subject
# rules so an omitted subject in Japanese cannot turn an English command into evidence.
_FORMS = (
    (
        "en",
        (
            (45, rf"(?:eat|ate|eats|have|had|has|finish(?:es|ed)?) {_EN_MEAL}"),
            (15, rf"(?:eat|ate|eats|have|had|has) {_EN_SNACK}"),
            (5, rf"(?:drink|drank|drinks|sip|sipped|sips) {_EN_DRINK}"),
        ),
    ),
    (
        "ru",
        (
            (45, r"(?:(?:по)?обеда|(?:по)?ужина|(?:по)?завтрака)(?:ю|ем|ешь|ете|ет|ют|л[аи]?)"),
            (45, r"(?:съедаю|съедаешь|доедаю|доедаешь|съел[аи]?) (?:обед|ужин|завтрак)"),
            (15, r"перекусил[аи]?|перекусыва(?:ю|ем|ешь|ете|ет)"),
            (15, rf"(?:ем|едим|ешь|ел[аи]?|жую|жуешь|съел[аи]?|съедаю|съедаешь) {_RU_FOOD}"),
            (5, rf"(?:пью|пьешь|пьет|пил[аи]?|отпиваю|отпиваешь|отпил[аи]?) {_RU_DRINK}"),
        ),
    ),
    (
        "ja",
        (
            (45, rf"(?:朝食|昼食|夕食|朝ご飯|昼ご飯|晩ご飯){_JA_EAT}"),
            (15, rf"(?:おやつ|パン|軽食){_JA_EAT}"),
            (5, r"(?:お茶|紅茶|コーヒー|牛乳)を飲(?:む|んだ|みます|みました)"),
        ),
    ),
    (
        "zh",
        (
            (45, rf"{_ZH_EAT}(?:早饭|午饭|晚饭|早餐|午餐|晚餐)"),
            (15, rf"{_ZH_EAT}(?:点心|零食|面包)"),
            (5, r"喝(?:了|完了?)?(?:一杯)?(?:茶|咖啡|牛奶)"),
        ),
    ),
)


_PRONOUNS = {
    "en": (("i", "we"), ("you",)),
    "ru": (("я", "мы"), ("ты", "вы")),
    "ja": (("私",), ("あなた",)),
    "zh": (("我",), ("你",)),
}
_JOIN = {
    "en": (" and ",),
    "ru": (" и ", " с "),
    "ja": ("と",),
    "zh": ("和", "与", "跟"),
}


def _normalize(value):
    return " ".join(value.casefold().replace("ё", "е").split())


def _participants(line, lang, aliases, actor, player):
    names = []
    phrase = line
    while phrase:
        token = next((key for key in aliases if phrase.startswith(key)), None)
        if token is None:
            break
        names.append(aliases[token])
        phrase = phrase[len(token):]
        if lang == "ja" and phrase.startswith(("は", "が")):
            phrase = phrase[1:]
            # 私はKaiと夕食を食べる and 私とKaiは夕食を食べる.
            if not any(phrase.startswith(k + "と") for k in aliases):
                return names, phrase
            continue
        join = next((sep for sep in _JOIN[lang] if phrase.startswith(sep)), None)
        if not join:
            if lang in ("en", "ru") and not phrase.startswith(" "):
                return [], ""
            if lang == "ja":
                return [], ""
            return names, phrase.lstrip()
        phrase = phrase[len(join):]
    if names:
        return (names, phrase) if lang == "ja" and len(names) > 1 else ([], "")
    if lang == "ru":
        verb = phrase.partition(" ")[0].rstrip(",")
        endings = ("ю", "ем", "им", "м") if player else ("ешь", "ете", "ешься")
        if not verb.endswith(endings):
            return [], ""
    elif lang != "ja" and not (lang == "zh" and player):
        return [], ""
    return [actor], phrase


def _evidence(text, actor, roster, *, player):
    evidence = {key: set() for key in roster}
    sentences = _SENTENCE.findall(_OPTIONS.split(text, 1)[0])
    for lang, forms in _FORMS:
        aliases = {_normalize(key): key for key in roster}
        aliases.update(dict.fromkeys(_PRONOUNS[lang][0 if player else 1], actor))
        aliases = dict(sorted(aliases.items(), key=lambda pair: -len(pair[0])))
        end = r"(?=$|[，、,])" if lang in ("zh", "ja") else r"\b"
        for sentence in sentences:
            line = _normalize(sentence)
            if not line or _UNCERTAIN.search(line):
                continue
            names, phrase = _participants(line, lang, aliases, actor, player)
            if not names:
                continue
            for value, form in forms:
                if re.match(f"(?:{form}){end}", phrase):
                    for key in names:
                        evidence[key].add(value)
                    break
    return evidence


def apply(party, last, lines):
    state = party.state
    if not daily.enabled(state, "needs") or state.get("ended"):
        return
    actor = last.get("actor", state["name"])
    roster = {state["name"]: state, **state.get("heroes", {})}
    if actor not in roster or roster[actor].get("dead"):
        return
    intent = _evidence(last["action"], actor, roster, player=True)
    if not intent[actor]:
        return
    scene = _evidence(last["text"], actor, roster, player=False)
    if not intent[actor] & scene[actor]:
        return
    shared = state.get("party_mode") == "компания" or current_scope().startswith("forum:")
    for key, hero in roster.items():
        if hero.get("dead") or (shared and key != actor):
            continue
        hunger = daily.needs(hero)["голод"]
        amount = min(hunger, max(intent[key] & scene[key], default=0))
        if amount:
            daily.set_need(hero, "голод", hunger - amount)
            chronicle.add(party, f'{key} · {lines["need_labels"]["голод"]} −{amount}', kind="meal")
