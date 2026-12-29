"""Track visual concepts that must survive prompt preparation."""
from __future__ import annotations

import re
from dataclasses import dataclass

CYRILLIC_RX = re.compile(r"[а-яёА-ЯЁ]")
TRANSLATE_RX = re.compile(r"[а-яёА-ЯЁ\u3041-\u3096\u30a1-\u30fa\u3400-\u9fff\uff66-\uff9f]")

@dataclass(frozen=True)
class Concept:
    """Match a source concept, express it in English and verify the result."""

    key: str
    ru: re.Pattern[str]
    tag: str
    phrase: str
    en: re.Pattern[str]
    adult: bool = False

def _c(key: str, ru: str, tag: str, phrase: str, en: str,
       adult: bool = False) -> Concept:
    return Concept(key, re.compile(ru, re.I), tag, phrase,
                   re.compile(en, re.I), adult)

CONCEPTS: tuple[Concept, ...] = (

    _c("limbless",
       r"без\s+рук\s+и\s+ног|рук\w*\s+и\s+ног\w*\s+(были\s+)?удален|"
       r"ампутаци\w*\s+(всех\s+)?конечност",
       "quadruple amputee, arm stumps, leg stumps",
       "a quadruple amputee whose arms and legs end in short stumps",
       r"amputee|limbless|stump"),
    _c("armless",
       r"без\s+рук(?!\s+и\s+ног)|рук[аи]?\W{1,3}(удален|ампутир|отсутств)",
       "amputee, arm stumps",
       "armless, with short arm stumps at the shoulders",
       r"amputee|armless|arm stump|limbless"),
    _c("legless",
       r"(?<!рук\s)(?<!рук\sи\s)без\s+ног|ног[аи]?\W{1,3}(удален|ампутир|отсутств)",
       "amputee, leg stumps",
       "legless, with short leg stumps at the hips",
       r"amputee|legless|leg stump|limbless"),
    _c("cyber_ports",
       r"хаб\w*|разъ[её]м\w*|порт\w*\s+для\s+протез",
       "cybernetic ports, glowing sockets",
       "glowing cybernetic ports capping the stumps",
       r"cybernetic (port|socket|hub)|glowing (port|socket)"),
    _c("prosthetic",
       r"протез\w*\s+(рук|ног|конечност|лап)|(рук|ног)\w*[\s-]+протез",
       "prosthetic limbs, cybernetic arm",
       "cybernetic prosthetic limbs",
       r"prosthe"),
    _c("cyborg",
       r"киборг|кибернетизир|киберимплант|кибер-?имплант",
       "cyborg, cybernetic implants",
       "a cyborg with visible cybernetic implants",
       r"cyborg|cybernetic"),
    _c("metal_body",
       r"(железн|металлическ|механическ)\w*\s+тел|тел\w*\s+из\s+"
       r"(тёмного\s+|темного\s+)?металл",
       "mechanical body, metal body",
       "a mechanical body of dark metal",
       r"mechanical|metal(lic)? body|robot"),

    _c("genderswap",
       r"естеств\w*\s+смени|смени\w*\s+пол|пол\s+смени|"
       r"превра\w+\s+в\s+(девушк|женщин)|стал\w*\s+(девушк|женщин)",
       "genderswap (mtf), female body",
       "a young man magically turned into a woman, now with a clearly "
       "female body",
       r"genderswap|turned into a woman|female body"),
    _c("feminine_body",
       r"(женствен|феминн)\w*\s+тел|сложени\w*\W+женск|женск\w*\s+сложени|"
       r"тел\w*\s+(\w+\s+)?(приближ\w+\s+к\s+)?женск|женск\w*\s+(черт|силуэт)",
       "feminine body, narrow shoulders, wide hips",
       "a feminine body with narrow shoulders and wide hips",
       r"feminine|female body|wide hips|female figure"),
    _c("male_face",
       r"мужск\w*\s+лиц|мальчишеск\w*\s+лиц|лиц\w*\s+мальчик|"
       r"мальчиковат|по\s+лицу\s+.{0,40}парень",
       "boyish face, male face",
       "a boyish male face",
       r"boyish|male face|masculine face"),
    _c("androgynous", r"андрогин",
       "androgynous", "androgynous", r"androgyn"),

    _c("flat_chest", r"плоск\w*\s+(\w+\s+)?груд|груд\w*\W+(\w+\W+)?плоск",
       "flat chest", "a flat chest", r"flat[- ]chest"),
    _c("large_breasts", r"(больш|пышн)\w*\s+(\w+\s+)?груд",
       "large breasts", "large breasts", r"large (breasts|bust)|big breasts"),
    _c("femboy", r"фембо", "femboy, 1boy, feminine",
       "a femboy (a feminine young man)", r"femboy"),
    _c("cuntboy", r"cuntboy|кантбо", "cuntboy, 1boy, pussy",
       "a cuntboy (a male with a vagina)", r"cuntboy", adult=True),
    _c("vagina", r"вагин|влагалищ", "pussy", "a vagina", r"pussy|vagina",
       adult=True),

    _c("penis", r"пенис|(?<!\w)член(ом|у)?(?!\w)", "penis", "a penis", r"penis",
       adult=True),
    _c("nude", r"(?<!\w)гол(ый|ая|ую|ые|ой|ого|ым|ыми|ых)(?!\w)|обнаж[её]н|"
       r"без\s+одежд|нагишом",
       "nude, completely nude", "completely nude", r"nude|naked",
       adult=True),
    _c("sixty_nine", r"поз\w*\s+69|69\s+поз|шестьдесят\s+девят", "69 (sex position)",
       "in a 69 position", r"\b69\b", adult=True),
    _c("fellatio", r"отсас|минет|оральн", "fellatio, oral", "performing oral sex",
       r"fellatio|oral|blowjob", adult=True),
    _c("cunnilingus", r"кун+илингус", "cunnilingus", "performing cunnilingus",
       r"cunnilingus", adult=True),

    _c("anthro", r"фурр?и(?![а-яё])|антропоморф|anthro",
       "furry, anthro", "an anthropomorphic furry character", r"anthro|furry"),
    _c("cat_girl", r"кошкодевоч|кошачь\w*\s+уш|неко(?!\w)",
       "cat girl, cat ears, cat tail", "a girl with cat ears and a cat tail",
       r"cat ?girl|cat ears|nekomimi"),
    _c("succubus", r"суккуб", "succubus, demon horns, demon tail",
       "a succubus with demon horns and a demon tail", r"succubus"),
    _c("incubus", r"инкуб", "incubus, demon horns, demon tail",
       "an incubus with demon horns and a demon tail", r"incubus"),
    _c("horns", r"(?<!\w)рог(а|ами|ов)?(?!\w)|завит\w*\s+рог",
       "horns", "horns", r"horn"),
    _c("heart_tail", r"хвост\w*.{0,40}сердц|сердц\w*.{0,20}хвост",
       "spade-tipped tail, heart-shaped tail tip",
       "a tail ending in a heart-shaped tip", r"heart[- ]shaped|spade"),
    _c("necron", r"некрон", "necron, warhammer 40k", "a Warhammer 40k necron",
       r"necron"),

    _c("glasses", r"(?<![а-яё])очк(и|ах|ами)|очечк", "glasses", "glasses",
       r"glasses|spectacles"),
    _c("striped_stockings", r"полосат\w*\s+(\w+\s+)?чул",
       "striped thighhighs", "striped thigh-high stockings",
       r"striped (thigh|stock)"),
    _c("stockings", r"чул(к|оч)|тайхай", "thighhighs", "thigh-high stockings",
       r"thigh-?highs?|stocking"),
    _c("fingerless_gloves", r"мит[еи]нк|перчатк\w*\s+без\s+пальц",
       "fingerless gloves", "fingerless gloves", r"fingerless"),
    _c("oversized", r"оверсайз|oversize", "oversized clothes",
       "oversized clothes", r"oversized"),

    _c("sign", r"табличк|плакат|транспарант|вывеск|看板|標識|路牌|招牌|标牌|\bsign(?:board)?\s+(?:that\s+)?(?:reads?|saying|with text)\b", "holding sign",
       "a signboard", r"\bsign(?:board)?s?\b|\bplacards?\b"),
    _c("smoking", r"кур(ит|ящ|ени)|сигарет", "smoking, cigarette",
       "smoking a cigarette", r"smok|cigarette"),
    _c("hard_hat", r"(?<!\w)каск", "hard hat", "a hard hat",
       r"hard ?hat|helmet"),
    _c("spacesuit", r"скафандр", "spacesuit", "a spacesuit", r"space ?suit"),

    _c("pixel_art", r"пиксел|пиксель", "pixel art", "pixel art",
       r"pixel"),
    _c("chibi", r"чиби", "chibi", "chibi style", r"chibi"),
    _c("anime", r"аниме|анимешн", "anime", "anime style", r"anime"),
    _c("cyberpunk", r"киберпанк", "cyberpunk, neon lights",
       "cyberpunk setting with neon lights", r"cyberpunk"),
    _c("engraving", r"гравюр|офорт", "engraving, cross-hatching",
       "an engraving with cross-hatching", r"engrav|woodcut|etching"),
    _c("watercolor", r"акварел", "watercolor (medium)", "watercolor painting",
       r"watercolou?r"),
    _c("monochrome", r"ч[её]рно-бел\w*\s+(рисун|картин|стил|скетч|набросок|фото|гравюр|арт)|в\s+ч[её]рно-бел|монохром", "monochrome, greyscale",
       "black and white", r"monochrome|black and white|greyscale|grayscale"),
)

_COVERED_BY = {
    "armless": "limbless",
    "legless": "limbless",
    "stockings": "striped_stockings",
    "horns": "succubus",
}

_LOSS = {"limbless", "armless", "legless"}

_NEG_BEFORE = re.compile(r"(?<!\w)(без|нет|не)\s+(\w+\s+)?$", re.I)
_NEG_AFTER = re.compile(
    r"^\W*(\w+\W+){0,2}?(удал|ампутир|отсутств|убран|сн[яю]т|нет(?!\w))", re.I)
_REPLACED = re.compile(r"замен[её]н|заменил|сменил", re.I)

def _negated(text: str, start: int, end: int) -> bool:

    left = max(text.rfind(sep, 0, start) for sep in ",.;:\n") + 1
    rights = [i for i in (text.find(sep, end) for sep in ",.;\n") if i >= 0]
    right = min(rights) if rights else len(text)
    if _NEG_BEFORE.search(text[left:start]):
        return True
    if _NEG_AFTER.search(text[end:right]):
        return True
    swap = _REPLACED.search(text, left, right)
    return bool(swap and swap.start() > end)

def merge(concepts: list[Concept]) -> list[Concept]:
    """Prefer specific concepts, remove duplicates and preserve glossary priority."""
    keys = {c.key for c in concepts}
    order = {c.key: i for i, c in enumerate(CONCEPTS)}
    unique = {c.key: c for c in concepts
              if _COVERED_BY.get(c.key) not in keys}
    return sorted(unique.values(), key=lambda c: order[c.key])

def find(text: str, adult: bool = True) -> list[Concept]:

    low = str(text or "")
    hits: list[tuple[int, Concept]] = []
    for concept in CONCEPTS:
        if concept.adult and not adult:
            continue
        for match in concept.ru.finditer(low):
            if concept.key in _LOSS or not _negated(low, match.start(),
                                                    match.end()):
                hits.append((match.start(), concept))
                break
    keys = {c.key for _pos, c in hits}
    hits = [(pos, c) for pos, c in hits
            if _COVERED_BY.get(c.key) not in keys]
    hits.sort(key=lambda pair: pair[0])
    return [c for _pos, c in hits]

def coverage(prompt: str, concepts: list[Concept]) -> tuple[float, list[Concept]]:

    if not concepts:
        return 1.0, []
    lost = [c for c in concepts if not c.en.search(prompt or "")]
    return 1.0 - len(lost) / len(concepts), lost

_QUALITY_TAG = re.compile(
    r"^(score_\d(_up)?|masterpiece|best quality|amazing quality|great quality|"
    r"good quality|very aesthetic|newest|year20\d\d|absurdres|highres)$", re.I)

def ensure(prompt: str, concepts: list[Concept], style: str) -> str:

    _score, lost = coverage(prompt, concepts)
    if not lost:
        return prompt
    tagged = style in ("pony", "danbooru", "anima")
    forms = [c.tag if tagged else c.phrase for c in lost]
    head = ", ".join(forms)
    body = (prompt or "").strip()
    if not body:
        return head
    if tagged:

        tags = [t.strip() for t in body.split(",")]
        lead = 0
        while lead < len(tags) and _QUALITY_TAG.match(tags[lead]):
            lead += 1
        return ", ".join([*tags[:lead], head, *tags[lead:]])
    return f"{head[0].upper()}{head[1:]}. {body}"

QUOTED = re.compile(r'["«“„「『]([^"»”“」』\n]{1,80})["»”“」』]')
_BEFORE_TEXT = re.compile(
    r"(?:написан\w*|надпис\w*|текст\w*|таблич\w*|плакат\w*|вывеск\w*|"
    r"\b(?:reading|reads|says|saying|text|lettering|label|sign|caption|inscription)|"
    r"看板|標識|ポスター|文字|ロゴ|表札|招牌|路牌|标牌|海报|标语|标题|写着|写有|印着|"
    r"書いて|書かれた|印字)(?:には?|に|の|上|上面|は|为)?[\s:：,，=—-]{0,25}$", re.I)
_AFTER_TEXT = re.compile(r"^\s*(?:と(?:書|描|印刷)|という(?:文字|看板)|の文字|的(?:字样|标语|文字))")


def is_lettering(text: str, match: re.Match) -> bool:
    return bool(_BEFORE_TEXT.search(text[:match.start()][-64:])
                or _AFTER_TEXT.search(text[match.end():match.end()+16]))


def quoted_text(text: str) -> list[str]:
    text = str(text or "")
    return [m[1].strip() for m in QUOTED.finditer(text)
            if m[1].strip() and is_lettering(text, m)]


_ADULT_WORDS = re.compile(
    r"порн|секс|эрот|nsfw|18\+|хентай|hentai|откровенн|разде(н|т)|"
    r"сиськ|(?<!\w)грудь\s+наружу|трах|(?<!\w)конч(ил|ает|ать|ить|ая)|оргазм|возбужд", re.I)

def is_adult(text: str) -> bool:

    body = str(text or "")
    if _ADULT_WORDS.search(body):
        return True
    return any(c.adult and c.ru.search(body) for c in CONCEPTS)

_META = re.compile(
    r"\b(\d{1,2}\s*[:x×]\s*\d{1,2}\s+(aspect ratio|format|portrait|ratio)|"
    r"(vertical|horizontal|square)\s+(orientation|format|composition\s+\d+:\d+)|"
    r"aspect ratio\s+\d{1,2}\s*[:x]\s*\d{1,2}|\d{1,2}:\d{1,2}\s+aspect ratio|"
    r"(vertical|horizontal)(\s+portrait)?\s+\d{1,2}:\d{1,2}(\s+portrait)?|"
    r"\d{1,2}:\d{1,2} (vertical|horizontal)|square format|"
    r"8k|4k|16k|uhd|trending on artstation)\b", re.I)

def strip_meta(prompt: str) -> str:
    """Strip render settings such as aspect ratio and resolution from the scene."""
    cleaned = _META.sub("", str(prompt or ""))
    cleaned = re.sub(r"\s*,\s*(,\s*)+", ", ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip(" ,.;") + ("." if cleaned.strip().endswith(".") else "")
