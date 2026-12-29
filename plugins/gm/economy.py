"""Fixed, fictional starting budgets and catalogue rates for the campaign era."""

import re

from . import barter

RATES = {
    "USD": 1.0,
    "EUR": 0.92,
    "GBP": 0.79,
    "RUB": 90.0,
    "KRW": 1350.0,
    "JPY": 150.0,
    "INR": 83.0,
    "TRY": 32.0,
    "UAH": 41.0,
    "THB": 36.0,
    "KZT": 480.0,
    "CHF": 0.9,
    "AED": 3.67,
    "MXN": 17.0,
    "BRL": 5.0,
    "CNY": 7.0,
}
LOCALITY = {
    "CHF": 1.5,
    "AED": 1.1,
    "GBP": 1.0,
    "USD": 1.0,
    "EUR": 0.9,
    "KRW": 0.8,
    "JPY": 0.8,
    "INR": 0.3,
    "THB": 0.4,
    "TRY": 0.4,
    "MXN": 0.45,
    "BRL": 0.45,
    "RUB": 0.45,
    "UAH": 0.35,
    "KZT": 0.4,
    "CR": 1.0,
    "CNY": 0.8,
}
LOCATION = (
    (
        "RUB",
        re.compile(
            "\\bрф\\b|росси|москв|петербург|питер\\b|рубл|ссср|екатеринбург|новосибирск|\\bказан|нижегород|\\bсамар|ростов|краснодар|владивосток|калининград|волгоград|пермь|воронеж|саратов|улиц[аеыу]\\s+ленин|проспект\\s+ленин|площад\\w*\\s+ленин|\\brussia\\b|\\bmoscow\\b|モスクワ|ロシア|莫斯科|俄罗斯",
            re.I,
        ),
    ),
    (
        "UAH",
        re.compile(
            "\\bукраин|киев|кіїв|kyiv|львов|львів|одесс|харьков|харків|днепр|запорож|гривн|uah|\\bukraine\\b|キーウ|ウクライナ|乌克兰|基辅",
            re.I,
        ),
    ),
    (
        "KZT",
        re.compile(
            "\\bказахст|алмат|астан|astana|almaty|тенге|kzt|\\bkazakhstan\\b|カザフスタン|哈萨克斯坦",
            re.I,
        ),
    ),
    (
        "KRW",
        re.compile(
            "\\bкоре\\w|корейск|сеул|seoul|пусан|pusan|инчхон|incheon|\\bkr\\b|korean|k-pop|к-поп|манхв|манхва|\\bвон(?:ах|ами)\\b|\\bквон\\b|тэгу|тэджон|чхунчхон|\\bkorea\\b|韓国|韩国|ソウル|首尔|서울",
            re.I,
        ),
    ),
    (
        "JPY",
        re.compile(
            "\\bяпони|токио|tokyo|\\bосак\\w*|kyoto|киото|нагоя|yokohama|иокогам|\\bjp\\b|\\bjpy\\b|\\byen\\b|\\bиен\\w*|аниме|манга|отаку|косплей|сэйнэн|сёнэн|гейша|самура|сёгун|кимоно|якудз|\\bjapan\\b|日本|東京|东京|大阪|京都|円",
            re.I,
        ),
    ),
    (
        "CNY",
        re.compile(
            "\\bкита\\w|пекин\\w*|beijing|шанха\\w*|shanghai|гуанчжо\\w*|guangzhou|шэньчжэнь\\w*|shenzhen|чэнду\\w*|chengdu|rmb|cny|\\bюан\\w*|\\byuan\\b|сичуань|сычуань|харбин|тяньцзинь|nanjing|нанькин|\\bchina\\b|中国|上海|北京|广州|深圳|人民币",
            re.I,
        ),
    ),
    (
        "INR",
        re.compile(
            "\\bинди[яию]\\b|\\bиндийск|мумбаи|mumbai|delhi|\\bдели\\b|bangalore|бангало|калькутт|kolkata|ченнаи|chennai|\\bрупи[яийю]\\w*|\\binr\\b|hindi|\\bхинди\\b|\\bindia\\b|インド|印度",
            re.I,
        ),
    ),
    (
        "THB",
        re.compile(
            "\\bтаиланд|тайланд|бангкок|bangkok|пхукет|phuket|чианг|chiang|\\bбат(?:ов|ах|ами)\\b|\\bthb\\b|\\bthailand\\b|バンコク|泰国|曼谷",
            re.I,
        ),
    ),
    (
        "TRY",
        re.compile(
            "\\bтурци|стамбул|istanbul|анкара|ankara|измир|antalya|антали|турецк\\w*\\s+лир|\\btry\\b(?=\\s*\\d)|осман\\w*|султан|\\bturkey\\b|türkiye|トルコ|土耳其",
            re.I,
        ),
    ),
    (
        "AED",
        re.compile(
            "\\bэмират\\w|\\boae\\b|дубай|dubai|абу-даби|abu dhabi|шарджа|sharjah|дирхам\\w*|\\baed\\b|\\bemirates\\b|ドバイ|迪拜|阿联酋",
            re.I,
        ),
    ),
    (
        "CHF",
        re.compile(
            "\\bшвейцар|zurich|цюрих|женев|geneva|\\bbern\\b|\\bберн\\b|базель|basel|chf|франк\\w*\\s+швейцар|\\bswitzerland\\b|スイス|瑞士",
            re.I,
        ),
    ),
    (
        "MXN",
        re.compile(
            "\\bмексик|mexico|мехико|mexico city|канкун|cancun|тихуан|tijuana|монтеррей|monterrey|песо\\b|mxn|méxico|メキシコ|墨西哥",
            re.I,
        ),
    ),
    (
        "BRL",
        re.compile(
            "\\bбразил|brazil|são paulo|сао-?паулу|рио-?де-?жанейро|rio de janeiro|бразилиа|brasilia|\\bреал(?:ов|ах|ами)\\b|\\bbrl\\b|сан-?паулу|ブラジル|巴西",
            re.I,
        ),
    ),
    (
        "GBP",
        re.compile(
            "британ|лондон|англи[яи]|шотланд|валлий|фунт\\s*стерл|manchester|liverpool|эдinburgh|кардифф|\\blondon\\b|\\bbritain\\b|\\bengland\\b|ロンドン|英国|伦敦|イギリス",
            re.I,
        ),
    ),
    (
        "EUR",
        re.compile(
            "еврозон|европ(?!еоид|ейск\\w*\\s+союз)|берлин|париж|\\bрим\\b|мадрид|амстердам|\\bвен[аеу]\\b(?![а-яё])|\\bпраг[аеиу]\\b|варшав|стокгольм|\\bосло\\b|хельсинки|германи|франци[яи]|итали[яи]|испани|польш|австри|бельги|нидерланд|швеци|финлянд|португал|греци|ирланд|\\bparis\\b|\\bberlin\\b|\\bfrance\\b|\\bgermany\\b|パリ|フランス|法国|巴黎|德国|柏林",
            re.I,
        ),
    ),
    (
        "USD",
        re.compile(
            "америк|сша\\b|usa\\b|доллар|нью-?йорк|лос-?анджел|чикаг|техас|калифорн|флорид|вашингтон|бостон|майами|канада|торонто|австрали|сидней|мельбурн|zealand|auckland|огайо|ohio|охайо|detroit|детройт|seattle|сиэтл|portland|портленд|denver|денвер|atlanta|атлант|philadelphia|филадельф|houston|хьюстон|dallas|даллас|phoenix|феникс|vegas|вегас|orlando|орландо|austin|остин|nashville|нэшвилл|minneapolis|миннеапол|midwest|мидвест|манхэттен|manhattan|\\bnyc\\b|brooklyn|бруклин|\\bnew york\\b|\\bunited states\\b|ニューヨーク|アメリカ|纽约|美国",
            re.I,
        ),
    ),
)

BASE = {"современность": 1500, "будущее": 3000, "фэнтези": 800, "старина": 500}
COIN = {"фэнтези", "старина"}
POOR = re.compile(
    r"без гроша|без денег|нет денег|ни копейки|\b(?:penniless|broke|no money|no cash)\b|一文無し|無一文|身无分文|没钱",
    re.I,
)
ROLE = (
    (
        3,
        re.compile(
            r"\b(?:аристократ|дворян|принцесс|наследни|миллионер|миллиардер|олигарх|магнат|барон|графин|бизнесмен|ceo\b|aristocrat|heiress|millionaire|nobleman|billionaire)|貴族|贵族|富豪|社長|总裁",
            re.I,
        ),
    ),
    (
        2,
        re.compile(
            r"\b(?:врач|хирург|юрист|адвокат|профессор|архитектор|инженер|менеджер|разработчик|программист|банкир|предпринимат|купец|купчиха|торговец|гильдмастер|чемпион|(?:doctor|surgeon|lawyer|professor|architect|engineer|developer|banker|merchant|champion)\b)|医師|医生|工程师|エンジニア|商人|教授",
            re.I,
        ),
    ),
    (
        0.5,
        re.compile(
            r"\b(?:бездомн|нищ|бродяг|бежен|сирот|в долгах|безработн|(?:homeless|jobless|unemployed|refugee|orphan)\b)|失業|無職|失业|无家可归|ホームレス",
            re.I,
        ),
    ),
)


SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₽": "RUB",
    "₩": "KRW",
    "¥": "JPY",
    "₹": "INR",
    "₺": "TRY",
    "₴": "UAH",
    "฿": "THB",
    "₸": "KZT",
    "MX$": "MXN",
    "R$": "BRL",
    "кр.": "CR",
    "монеты": "Cu",
    "кредиты": "CR",
}


FIATS = (*RATES, "CR")


def denominate(s, era, unit):
    """Change future catalogue quotes. Existing contracts and balances stay literal."""
    if era not in BASE or (unit != "Cu" if era in COIN else unit not in FIATS):
        raise ValueError("currency incompatible with era")
    s["currency"] = unit
    s["economy"] = {"unit": unit, "era": era, "locality": LOCALITY.get(unit, 1.0)}


def sync_era(party):
    s, era = party.state, party.era()
    if s.get("economy", {}).get("era") == era:
        return
    if barter.active(s):
        s["economy"]["era"] = era
        return
    current = s.get("economy", {}).get("unit")
    unit = current if current in RATES else "USD"
    if era in COIN:
        unit = "Cu"
    elif era == "будущее":
        unit = "CR"
    denominate(s, era, unit)


def configure(party, idea=""):
    """Fix the denomination at world creation, independently of the UI language."""
    s = party.state
    if barter.setting(s["world"], s["premise"], idea):
        barter.begin(s, party.era())
        return
    for field in (s["world"], s["premise"], idea):
        unit = next((code for code, pattern in LOCATION if pattern.search(field)), None)
        if unit:
            break
    era = party.era()
    if not unit and not s.get("era"):
        return
    if era in COIN:
        unit = "Cu"
    elif era == "будущее":
        unit = "CR"
    denominate(s, era, unit or "USD")
    if era == "современность" and not unit:
        s["economy"]["provisional"] = True


def rounded(value):
    step = 10 ** max(0, len(str(value)) - 2)
    return round(value / step) * step


def fund(s, actor):
    """Only called for a new sheet. Returning players keep their actual balances."""
    if barter.active(s):
        actor["coins"] = 0
        return
    if not (settings := s.get("economy")):
        return
    role = " ".join(str(actor.get(key) or "") for key in ("role", "backstory", "look"))
    if POOR.search(role):
        actor["coins"] = 0
        return
    mult = next((factor for factor, pattern in ROLE if pattern.search(role)), 1)
    era = settings["era"]
    raw = int(BASE[era] * mult * settings["locality"])
    if era in COIN:
        cash = max(50, round(raw / 10) * 10)
    elif era == "будущее":
        cash = max(500, round(raw / 100) * 100)
    else:
        cash = max(100, rounded(int(raw * RATES.get(settings["unit"], 1.0))))
    actor["coins"] = cash


def price(s, amount):
    """Convert a built-in quote exactly once, before it becomes a stored amount."""
    rate = RATES.get(s.get("economy", {}).get("unit"), 1)
    if rate == 1 or not amount:
        return amount
    return max(1, rounded(int(amount * rate)))


def label(s, summary):
    unit = s.get("economy", {}).get("unit")
    return f"{unit} · {summary}" if unit else summary
