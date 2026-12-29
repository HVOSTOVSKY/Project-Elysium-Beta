"""Infer a single household stock change per product from confirmed narration."""

import re
from decimal import Decimal

from . import harvest, scene_reports

ACTION = re.compile(
    r"\b(?:collected|gathered|picked|harvested|filled|brought|собрал[аи]?|принес(?:ла|ли)?|"
    r"(?:на|за)полнил[аи]?|наготовил[аи]?|снял[аи]? урожай)\b|"
    r"収穫した|採った|拾った|集めた|摘んだ|持ち帰った|采摘了|收获了|收集了|采集了|捡了|摘了|带回了"
)
UNCERTAIN = re.compile(
    r"\b(?:no|without|didn['’]t|hadn['’]t|dreamed|before|could|wanted|почудилось|снилось|"
    r"будто|раньше|вряд|думал[аи]?|мечтал[аи]?)\b|[「」『』“”«»\"]|‹quoted›|并未|没|似乎|未曾|夢で"
)
# Word boundaries apply only to space-delimited languages.
SPACE_WORDS = [k for k in harvest.GOOD if re.match(r"[a-zа-я]", k)]
CJK = [k for k in harvest.GOOD if k not in SPACE_WORDS]
PRODUCT = re.compile(
    r"\b(?:"
    + "|".join(SPACE_WORDS)
    + r")\b|"
    + "|".join(sorted(CJK, key=len, reverse=True))
)
TARE = re.compile(
    r"\b(?:buckets?|pails?|baskets?|bags?|jars?|jugs?|sacks?|bunch(?:es)?|"
    r"ведр\w*|ведер|бидон\w*|банк[аиуе]\w*|кувшин\w*|крынк\w*|корзин\w*|мешк\w*|мешок|пучк\w*)\b|"
    r"バケツ|かご|カゴ|籠|篮|桶|袋"
)
NUMBER = {
    token: Decimal(i)
    for i, words in enumerate(
        (
            "one a один одну одно 一",
            "two both два две оба обе 二 两",
            "three три 三",
            "four четыре 四",
            "five пять 五",
        ),
        1,
    )
    for token in words.split()
}
AMOUNT = re.compile(
    r"(?:[0-9]{1,9}(?:[.,][0-9]{1,3})?|[一二两三四五]|" + "|".join(NUMBER) + r")"
)
LITRES = re.compile(r"\s*(?:(?:литр\w*|л|l|lit(?:er|re)s?)\b|リットル|升)")
BOTH = re.compile(
    r"\b(?:об[ае] (?:ведра|банки|корзины) полн\w*|both (?:buckets|baskets|jars) (?:are |were )?full)\b"
)


JOIN = re.compile(r"\s+(?:and|и)\s+|[和与と、，]|,(?![0-9])")
COUNTER = re.compile(r"шт\b|штук[аи]?\b|pcs\b|個|个")
ARTICLE = re.compile(r"^(?:the|some)\s+")


def estimate(window, verb, japanese):
    product = PRODUCT.search(window)
    if not product:
        return None
    key = harvest.GOOD[product[0]]
    if japanese:
        measure = window[product.end() :].strip().removeprefix("を").strip()
    else:
        measure = ARTICLE.sub("", window[: product.start()].strip())
    number = AMOUNT.match(measure)
    amount = Decimal(1)
    if number:
        amount = NUMBER.get(number[0])
        if amount is None:
            amount = Decimal(number[0].replace(",", "."))
        measure = measure[number.end() :].strip()
        if not amount or measure.startswith((".", ",")):
            return None
    tare = TARE.match(measure)
    if not tare and verb.startswith(("принес", "brought", "持ち帰", "带回")):
        return None
    if litres := LITRES.match(measure):
        if not number or measure[litres.end() :].strip() not in ("", "of"):
            return None
        return key, 3, amount, "L"
    if tare:
        rest = measure[tare.end() :].strip()
        if rest not in ("", "of", "with"):
            return None
        return key, 1, amount, "bucket" if key == "milk" else "pcs"
    if measure and not COUNTER.fullmatch(measure):
        return None
    if key != "milk":
        return key, 2 if number else 0, amount, "pcs"
    return None


def estimates(line):
    event = ACTION.search(line)
    if not event:
        return
    japanese = event[0].endswith(("た", "だ"))
    window = line[: event.start()] if japanese else line[event.end() :]
    for part in JOIN.split(window):
        if repeated := ACTION.search(part):
            event = repeated
            part = part[event.end() :]
        if item := estimate(part.strip(), event[0], japanese):
            yield item


def observe(party, prose, labels):
    found = {}
    previous = None
    for sentence in scene_reports.sentences(prose):
        line = harvest.normalize(sentence)
        last, previous = previous, None
        if scene_reports._UNCERTAIN.search(line) or UNCERTAIN.search(line):
            continue
        if last and BOTH.search(line):
            rank, amount, unit = found[last]
            if rank == 1:
                found[last] = (rank, max(Decimal(2), amount), unit)
        for item in estimates(line):
            key, rank, amount, unit = item
            found[key] = max(found.get(key, (-1,)), (rank, amount, unit))
            previous = key
    receipts = []
    for key, (_, amount, unit) in found.items():
        pool = party.world().get("harvest", {})
        before = pool.get(key, {}).get("amount", 0)
        try:
            harvest.change(pool, key, "+", amount, unit)
        except ValueError:
            continue
        party.world()["harvest"] = pool
        delta = Decimal(str(pool[key]["amount"])) - Decimal(str(before))
        receipt = harvest.describe(
            key, {"amount": delta, "unit": pool[key]["unit"]}, labels
        )
        receipts.append(f"{labels['gain']} · {receipt}")
    return receipts
