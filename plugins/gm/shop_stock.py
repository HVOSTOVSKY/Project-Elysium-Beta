"""Track sold listings and replenish a sparse shelf once on a change of day."""

import zlib

from . import circles

HISTORY_DAYS = 14
MAX_SALES = 20
RESTOCK_CAP = 4


def quote(state, base):
    if not base or "reputation" in state.get("disabled", ()):
        return base
    scores = state["ledger"].get(circles.SCORES, {})
    standing = scores.get(circles.place_key(scores, state["location"]), scores.get(circles.NAMES["town"], 0))
    if standing >= 40:
        return max(1, base * 9 // 10)
    if standing <= -40:
        whole, fraction = divmod(base * 115, 100)
        return whole + int(fraction > 50 or fraction == 50 and whole % 2)
    return base


def available(store):
    sold = store.get("sold", {})
    return {item: base for item, base in store["prices"].items() if item not in sold}


def sold(store, item, day):
    pending = store.setdefault("sold", {})
    pending.pop(item, None)
    pending[item] = day
    if len(pending) > MAX_SALES:
        oldest = next(iter(pending))
        del pending[oldest]
        del store["prices"][oldest]


def list_item(store, item, price):
    store["prices"][item] = price
    pending = store.get("sold")
    if pending:
        pending.pop(item, None)
        if not pending:
            del store["sold"]


def restock(party, previous, labels):
    day = party.day
    if day <= previous:
        return []
    notes = []
    for shop, store in party.state.get("stores", {}).items():
        pending = store.get("sold")
        if not pending:
            continue
        for item, stamp in list(pending.items()):
            if day - stamp > HISTORY_DAYS:
                del pending[item]
                del store["prices"][item]
        if not pending:
            del store["sold"]
            continue
        if store.get("refilled_on", 0) >= day or len(available(store)) >= RESTOCK_CAP:
            continue
        candidates = [item for item, stamp in pending.items() if stamp < day]
        if not candidates:
            continue
        seed = f"{party.key}:{shop}:{day}".encode()
        item = candidates[zlib.crc32(seed) % len(candidates)]
        change = zlib.crc32(f"{day}:{item}".encode()) % 41 - 20
        base = store["prices"][item]
        price = max(1, (base * (100 + change) + 50) // 100) if base else 0
        list_item(store, item, price)
        store["refilled_on"] = day
        notes.append(
            f"{shop} · {labels['restocked']} · {item} · {quote(party.state, price)}"
        )
    return notes
