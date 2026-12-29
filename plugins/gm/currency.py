"""Resolve a provisional modern denomination inside the scene's guarded write."""

import re

from . import economy

# Narrative text needs stronger signals than the setting wizard. A genre,
# personal name or reference to a film cannot establish the local currency.
_PLACES = {
    "RUB": (
        r"москв[аыеу]|росси[яию]|рф|(?:санкт[- ])?петербург[аеу]?|moscow|russia|saint petersburg",
        "モスクワ ロシア 莫斯科 俄罗斯",
    ),
    "UAH": (
        r"украин[аеуы]|киев[аеу]?|київ|kyiv|ukraine",
        "キーウ ウクライナ 基辅 乌克兰",
    ),
    "KZT": (
        r"казахстан[аеу]?|астан[аеуы]|алматы|kazakhstan|astana|almaty",
        "カザフスタン アスタナ 哈萨克斯坦 阿斯塔纳",
    ),
    "KRW": (
        r"(?:южн\w+ )?коре[яиею]|сеул[аеу]?|пусан[аеу]?|(?:south )?korea|seoul|busan",
        "韓国 ソウル 韩国 首尔 서울",
    ),
    "JPY": (
        r"япони[ияю]|токио|осака|киото|tokyo|japan|osaka|kyoto",
        "日本 東京 东京 京都 大阪",
    ),
    "CNY": (
        r"кита[йяею]|пекин[аеу]?|шанха[йея]|beijing|shanghai|china",
        "中国 北京 上海",
    ),
    "INR": (
        r"инди[яию]|мумбаи|дели|ченна[йея]|калькутт[аеуы]|india|mumbai|delhi|bangalore|kolkata|chennai",
        "インド デリー 印度 德里",
    ),
    "THB": (
        r"та[ий]ланд[аеу]?|бангкок[аеу]?|пхукет[аеу]?|thailand|bangkok|phuket",
        "タイ王国 バンコク 泰国 曼谷",
    ),
    "TRY": (
        r"турци[ияю]|стамбул[аеу]?|анкар[аеыу]|türkiye|istanbul|ankara|turkey",
        "トルコ イスタンブール 土耳其 伊斯坦布尔",
    ),
    "AED": (
        r"оаэ|эмират(?:ы|ах|ов)|дуба[йея]|абу[- ]даби|uae|united arab emirates|dubai|abu dhabi",
        "ドバイ 迪拜 阿联酋",
    ),
    "CHF": (
        r"швейцари[яию]|цюрих[аеу]?|женев[аеыу]|switzerland|z[uü]rich|geneva",
        "スイス チューリッヒ 瑞士 苏黎世",
    ),
    "MXN": (
        r"мексик[аеуи]|мехико|канкун[аеу]?|mexico|méxico|canc[uú]n",
        "メキシコ 墨西哥 坎昆",
    ),
    "BRL": (
        r"бразили[яию]|са[оу][- ]паулу|рио[- ]де[- ]жанейро|bra[sz]il|s[aã]o paulo|rio de janeiro",
        "ブラジル サンパウロ 巴西 圣保罗",
    ),
    "GBP": (
        r"британи[яию]|англи[яию]|лондон[аеу]?|шотланди[яию]|britain|uk|united kingdom|england|scotland|london|manchester|liverpool",
        "イギリス ロンドン 英国 伦敦",
    ),
    "EUR": (
        r"германи[яию]|берлин[аеу]?|франци[яию]|париж[аеу]?|итали[яию]|испани[яию]|амстердам[аеу]?|праг[аеу]|варшав[аеуы]|стокгольм[аеу]?|хельсинки|осло|germany|berlin|france|paris|italy|spain|amsterdam|helsinki",
        "フランス パリ ドイツ ベルリン 法国 巴黎 德国 柏林",
    ),
    "USD": (
        r"америк[аеиу]|сша|нью[- ]йорк[аеу]?|лос[- ]анджелес[аеу]?|чикаго|вашингтон[аеу]?|бостон[аеу]?|торонто|usa|united states|new york|chicago|los angeles|washington|boston|canada|toronto",
        "アメリカ ニューヨーク 美国 纽约",
    ),
}
_COUNTRIES = {
    unit: re.compile(r"\b(?:" + latin + r")\b|" + "|".join(east.split()), re.I)
    for unit, (latin, east) in _PLACES.items()
}
_NEGATED = re.compile(
    r"\b(?:не|ни|вместо|вспомнил[аи]?|мечта\w*|not|never|neither|outside|remember\w*|dream\w*)\b(?:\s+\w+){0,2}\s*$|"
    r"(?:不在|不是|并非|想起|思い出す)$",
    re.I,
)


def evidence(text):
    found = set()
    for unit, pattern in _COUNTRIES.items():
        for match in pattern.finditer(text):
            prefix = text[max(match.start() - 48, 0) : match.start()]
            if _NEGATED.search(prefix) or text.startswith(
                ("ではない", "じゃない", "ではなく"), match.end()
            ):
                continue
            found.add(unit)
            if len(found) > 1:
                return None
    return next(iter(found), None)


def pending(s):
    settings = s.get("economy", {})
    return (
        settings.get("provisional") is True
        and settings.get("era") == "современность"
        and settings.get("unit") in economy.RATES
        and not settings.get("mode")
    )


def settle(s, narration):
    if not pending(s):
        return
    target = evidence(narration)
    if not target:
        return
    before = s["economy"]["unit"]
    if before == target:
        s["economy"].pop("provisional")
        return

    # Represent catalogue rates in hundredths so a balance never loses a
    # whole unit because a binary float fell just below an integer.
    numerator = round(economy.RATES[target] * 100)
    denominator = round(economy.RATES[before] * 100)

    def scale(row, key, *, price=False):
        value = row.get(key)
        if type(value) is int and value > 0:
            row[key] = max(int(price), value * numerator // denominator)

    for actor in (s, *s.get("heroes", {}).values()):
        scale(actor, "coins")
        scale(actor.get("education", {}), "stipend", price=True)
        scale(actor, "debt", price=True)
        for key in ("payment", "weekly"):
            scale(actor.get("home", {}), key, price=True)
        for job in (actor.get("job", {}), *actor.get("other_jobs", []), *actor.get("incomes", [])):
            scale(job, "pay", price=True)
        for entry in actor.get("payments", []):
            entry.setdefault("unit", before)
    for account in s.get("ledger", {}).get("банк", {}).values():
        scale(account, "счёт")
    scale(s, "family_cash")
    for npc in s.get("npcs", {}).values():
        scale(npc, "wallet")
        scale(npc, "spent")
    for item in s.get("appraisals", {}):
        scale(s["appraisals"], item, price=True)
    for store in s.get("stores", {}).values():
        for item in store["prices"]:
            scale(store["prices"], item, price=True)
    for post in s.get("openings", {}).values():
        scale(post, "pay", price=True)
    economy.denominate(s, "современность", target)
    s["economy"].update(converted_from=before, converted_turn=s["turn"])
