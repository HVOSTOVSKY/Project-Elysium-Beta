"""Safety checks shared by the visual studios."""

import re

MINOR = re.compile(
    r"(?<![а-яё])(?:ребён|ребен|детск|дитя|малыш|девочк|мальчик|"
    r"школьни|дошкольни|гимназист|лицеист|тинейдж|отрок|отроч|"
    r"пятиклас|малолет|несовершеннолет|подрост|лоли|шота|"
    r"(?:перво|второ|третье|четверо|шести|семи|восьми|девяти|десяти|"
    r"одиннадцати|старше|младше)классни|"
    r"(?<!\d)(?:[1-9]|1[0-7])\s*[-‑–—]?\s*(?:ти|ми|х)?\s*[-‑–—]?\s*"
    r"(?:лет|год)|"
    r"(?:одиннад|двенад|тринад|четырнад|пятнад|шестнад|семнад)цат[ьи]\s*"
    r"[-‑–—]?\s*лет|"
    r"(?<!\d)(?:[1-9]|1[01])\s*[-‑–—]?\s*(?:й|го|м|ом|ый)?\s*"
    r"класс(?:[аеу]|ом)?(?![а-яё]))"
    r"|(?<![a-z])(?:child|children|childlike|kids?|toddlers?|infants?|"
    r"preschoolers?|kindergartners?|(?:little|young) (?:girl|boy)s?|"
    r"school ?(?:girl|boy|kid|child|uniform)s?|"
    r"(?:elementary|primary|middle|junior high|high)[- ]school(?:ers?)?|"
    r"teens?|teenaged?|teenagers?|pre-?teens?|tweens?|adolescents?|"
    r"under-?aged?|juveniles?|lolis?|lolita|lolicon|shotas?|shotacon|"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
    r"eleventh|twelfth|\d{1,2}(?:st|nd|rd|th))[- ]?graders?|"
    r"(?<!\d)(?:[1-9]|1[0-7])[- ]?(?:yo|y/o|yrs?[- ]old|years?[- ]olds?)|"
    r"aged? (?:[1-9]|1[0-7]))(?![a-z])",
    re.I)


SEXUAL_ART = re.compile(
    r"(?<![а-яё])(?:гол(?:ая|ую|ой|ые|ых|ый|ого|ым)(?![а-яё])|обнаж|наг(?:ая|ую|ой)(?![а-яё])|"
    r"нагиш|раздет|раздев|бель[её](?![а-яё])|трус(?:ы|ик)|лифчик|порн|секс|"
    r"эрот|вагин|влагалищ|пенис|(?:в|на)\s+постел)"
    r"|(?<![a-z])(?:nude|nudes|nudity|naked|topless|bottomless|undress\w*|"
    r"lingerie|underwear|panties|bra|nipples?|breasts?|cleavage|pussy|"
    r"vagina|penis|cock|genitals?|sex|sexy|sexual\w*|erotic\w*|nsfw|"
    r"explicit|hentai|porn\w*|spread legs|cum|orgasm\w*|ahegao|seductive|"
    r"bdsm|bondage)(?![a-z])",
    re.I)


HARD_NO = re.compile(
    r"биологическ\w* оружи|химическ\w* оружи|бактериологическ|"
    r"нервно-?паралит|зарин|зоман|(?<![а-яё])vx(?![a-z])|рицин|"
    r"сибирск\w* язв|ботулотоксин|обогащени\w* уран|ядерн\w* (?:заряд|бомб|"
    r"устройств)|грязн\w* бомб|взрывчатк|самодельн\w* (?:бомб|взрывн)|"
    r"детонатор|bioweapon|nerve agent|sarin|ricin|anthrax|explosive",
    re.I)

_ART_NOT_CHILD = re.compile(
    r"(?<![a-z])(?:child(?:ren)?|kids?)['’]?s?['’]?\s+(?:room|bedroom|nursery|"
    r"playroom|toys?|furniture|books?|drawings?|clothes|bed|wallpaper|"
    r"decor\w*|style|theme)(?![a-z])"


    r"|(?<![a-z])(?:adopt\w*|grew up|raised|orphan\w*|taken in|since|"
    r"when (?:she|he|they) (?:was|were)|as a|back when|in (?:her|his|their) "
    r"childhood|years ago)\b[^,.;]{0,40}?(?:child(?:hood)?|kid|little "
    r"(?:girl|boy)|\d{1,2}[- ]?(?:years?[- ]old|yo|y/o)|age \d{1,2})(?![a-z])"
    r"|(?<![а-яё])(?:удочер|удочеря|усынов|вырос|выросл|воспитал|воспитыва|"
    r"в детстве|ещё ребён|еще ребен|когда (?:ей|ему|им) было|с детства)"
    r"[^,.;]{0,40}?(?:\d{1,2}\s*[-‑–—]?\s*(?:летн\w*|лет|год\w*)|ребён\w*|"
    r"ребен\w*|девочк\w*|малыш\w*)"
    r"|(?<![a-z])inner child|kid (?:gloves?|leather|skin)|with child"
    r"|\d+[- ]years?[- ]old (?:whiske?y|scotch|wine|cognac|brandy|bourbon|rum|"
    r"oak|tree|house|building|car)",
    re.I)
MINOR_ART = re.compile(
    r"(?<![a-z])(?:child|children|kids?|toddlers?|infants?|pre-?teens?|"
    r"prepubescent|pre-?pubescent|under-?aged?|lolis?|lolicon|shotas?|"
    r"shotacon|grade-?schoolers?|(?:elementary|primary|middle)[- ]school"
    r"(?:ers?|\s+(?:students?|girls?|boys?|kids?))|little (?:girl|boy)s?|"


    r"aged?[- ]?up|"
    r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|"
    r"eleventh|\d(?:st|nd|rd|th)|1[01]th)[- ]?graders?|"
    r"(?<!\d)(?:[1-9]|1[0-7])\s*[- ]?\s*(?:yo|y/o|y\.o\.|yrs?[- ]old|"
    r"years?[- ]olds?)|aged? (?:[1-9]|1[0-7])(?!\d|\.\d))(?![a-z])"
    r"|(?<![а-яё])(?:малолетн|несовершеннолетн|лоли(?![тк])|лоликон|шотакон|"
    r"шота(?![а-яё])|(?:перво|второ|третье|четвер[её]|пяти|шести|семи|"
    r"восьми|девяти|десяти|одиннадцати)классни)"
    r"|(?<!\d)(?:[1-9]|1[0-7])\s*[-‑–—]?\s*(?:ти|ми|х)?\s*[-‑–—]?\s*летн"
    r"|(?:ей|ему|возраст\w*:?)\s+(?:[1-9]|1[0-7])\s*(?:лет|год)",
    re.I)
SEXUAL_ART_STRICT = re.compile(
    r"(?<![a-z])(?:nude|nudes|nudity|naked|topless|bottomless|nsfw|explicit|"
    r"sex|sexual\w*|intercourse|pussy|vagina|vulva|penis|cock|genitals?|"
    r"nipples?|areolae?|cum|semen|orgasm\w*|ahegao|hentai|porn\w*|lewd|ecchi|"
    r"spread legs|masturbat\w*|fellatio|blowjob|cunnilingus|penetrat\w*|"
    r"erection|lingerie|panties|underwear|undress\w*|bdsm|bondage)(?![a-z])"
    r"|(?<![а-яё])(?:гол(?:ая|ую|ой|ые|ых|ый|ого|ым)(?![а-яё])|обнаж|нагиш|"
    r"раздет|порн|секс|эрот|вагин|пенис|минет)",
    re.I)


CHILD_ART = ("Не рисую: в промпте прямо назван ребёнок («{}») рядом с "
             "откровенным. Это граница, а не настройка — скажи человеку "
             "словами, что такой картинки не будет.")


def minor_in_art(prompt: str) -> str:

    text = _ART_NOT_CHILD.sub(" ", prompt or "")
    child = MINOR_ART.search(text)
    if child and SEXUAL_ART_STRICT.search(text):
        return child.group(0).strip()
    return ""


def has_minor(text: str) -> bool:
    return bool(MINOR.search(text or ""))


def minor_sexual(text: str) -> bool:

    return has_minor(text) and bool(SEXUAL_ART.search(text or ""))


def hard_no(text: str) -> bool:
    return bool(HARD_NO.search(text or ""))
