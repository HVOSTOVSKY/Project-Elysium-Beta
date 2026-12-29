"""Keep measured produce shared by all heroes, separate from shops and bags."""

import re
from decimal import Decimal

RECORDS = {
    "harvest",
    "produce",
    "pantry",
    "запасы",
    "урожай",
    "хозяйство",
    "収穫",
    "備蓄",
    "收成",
    "储备",
}
# Canonical identifiers, followed by accepted forms in each language.
PRODUCTS = {
    "milk": "молоко молока молоком молоку 牛乳 ミルク 牛奶",
    "cream": "сливки сливок сливками クリーム 奶油",
    "eggs": "egg яйца яйцо яиц яйцами 卵 たまご 鸡蛋",
    "wool": "шерсть шерсти шерстью 羊毛",
    "honey": "мед меда медом меду 蜂蜜 はちみつ",
    "wax": "воск воска воском 蜜蝋 蜂蜡",
    "vegetables": "vegetable овощ овоща овощи овощей овощами 野菜 蔬菜",
    "fruit": "fruits фрукт фрукта фрукты фруктов фруктами 果物 水果",
    "apples": "apple яблоки яблоко яблока яблок яблоками 林檎 りんご リンゴ 苹果",
    "grain": "зерно зерна зерном 穀物 谷物",
    "hay": "сено сена сеном 干し草 干草",
    "grass": "herbs herb трава травы траву травой 草 ハーブ 药草",
    "fish": "рыба рыбу рыбы рыбой рыб рыбину рыбины рыбин 魚 鱼",
    "mushrooms": "mushroom гриб гриба грибы грибов грибами きのこ キノコ 蘑菇",
    "berries": "berry ягода ягоды ягоду ягод ягодами ベリー 浆果",
}
GOOD = {word: key for key, names in PRODUCTS.items() for word in [key, *names.split()]}
UNITS = {
    "L": "l liter liters litre litres л литр литра литров リットル 升",
    "pcs": "pc pcs piece pieces шт штука штуки штук 個 个",
    "bucket": "bucket buckets ведро ведра ведер ведрами バケツ 桶",
}
UNIT = {word: key for key, names in UNITS.items() for word in names.split()}
ENTRY = re.compile(
    r"([^\s:+\d=-]+)\s*:?\s*([+=-]?)\s*([0-9]{1,9}(?:[.,][0-9]{1,3})?)\s*([^\s\d.,]*)"
)


def normalize(text):
    return text.casefold().replace("ё", "е")


def change(pool, key, op, amount, unit):
    """Combine like measures. A household milk pail holds three litres."""
    old = pool.get(key, {})
    unit = unit or old.get("unit") or ("L" if key == "milk" else "pcs")
    if key == "milk" and unit == "bucket":
        unit, amount = "L", amount * 3
    if op in {"+", "-"}:
        if old and old["unit"] != unit:
            raise ValueError("incompatible measure")
        base = Decimal(str(old.get("amount", 0)))
        amount = base + amount if op == "+" else max(Decimal(0), base - amount)
    if not 0 <= amount < 1_000_000_000:
        raise ValueError("produce amount")
    if amount:
        pool[key] = {"amount": float(amount), "unit": unit}
    else:
        pool.pop(key, None)


def record(party, value):
    world = party.world()
    if value in {"-", "—"}:
        world.pop("harvest", None)
        return
    match = ENTRY.fullmatch(normalize(value))
    if not match:
        raise ValueError("produce record")
    name, op, number, unit = match.groups()
    if name not in GOOD or (unit and unit not in UNIT):
        raise ValueError("unknown produce or unit")
    change(
        world.setdefault("harvest", {}),
        GOOD[name],
        op,
        Decimal(number.replace(",", ".")),
        UNIT.get(unit),
    )


def describe(key, entry, labels):
    amount = format(Decimal(str(entry["amount"])).normalize(), "f")
    return f"{labels[key]} {amount} {labels[entry['unit']]}"


def brief(party, labels=None):
    pool = party.world().get("harvest")
    if not pool:
        return {}
    if not labels:
        return {"harvest": pool}
    items = [describe(key, entry, labels) for key, entry in pool.items()]
    return {
        "harvest": pool,
        "harvest_line": labels["title"] + " · " + " · ".join(items),
    }


def restore(party, world):
    """Import only public products and validated quantities from the old ledger."""
    rows = world.get("хозяйство", {})
    if not isinstance(rows, dict):
        raise ValueError("invalid household inventory")
    skipped = 0
    for word, entry in rows.items():
        key = GOOD.get(normalize(word.strip()))
        if not key:
            skipped += 1
            continue
        if not isinstance(entry, dict):
            raise ValueError("invalid produce entry")
        value = entry.get("всего")
        unit = entry.get("ед", "")
        if not isinstance(unit, str) or not re.fullmatch(
            r"[0-9]{1,9}(?:[.,][0-9]{1,3})?", str(value)
        ):
            raise ValueError("invalid produce quantity")
        record(party, f"{key} +{value} {unit}")
    return skipped
