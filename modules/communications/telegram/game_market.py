"""Present server-priced stock and confirm a purchase for the current party member."""

import json

from .game_sheet import _literal, panel_error

ACTIONS = {"market_list", "market_open", "market_page", "market_review", "market_buy"}
PAGE = 8


def render(menu, gm, key, actor, revision, action, move, message):
    labels = menu.labels
    words = gm.lines["scene_items"]
    heading = gm.lines["move_shop"]
    created, page, shop, item, price = move

    def button(kind, label, offset=0, seller="", product="", amount=""):
        payload = [created, offset, seller, product, amount]
        return (*menu.button(kind, key, payload, revision, label), actor)

    def pages(kind, count, seller=""):
        if page:
            menu.row(button(kind, labels["btn_back"], page - PAGE, seller))
        if page + PAGE < count:
            menu.row(button(kind, labels["btn_more"], page + PAGE, seller))

    def back():
        menu.row((*menu.button("inventory", key, 0, revision), actor))

    def current():
        state = json.loads(gm.actor_state(key, actor))
        if (
            state.get("name") != actor
            or state.get("revision") != revision
            or state.get("created_at") != created
            or "shop" not in state["actions"]
            or state.get("scene_retry")
            or state.get("pending_scene")
        ):
            raise LookupError
        return gm.panel_offers(state)

    def play(command):
        nonlocal revision
        reply = json.loads(
            gm._resolve_turn(key, command, revision, hero=actor, narrate=False)
        )
        if "error" in reply:
            raise ValueError(reply["error"])
        revision = reply["revision"]
        return reply

    try:
        with gm.db.transaction("telegram.market"):
            if message is not None or not actor or not menu.consume():
                raise LookupError
            offers = current()
            stores = offers.get("nearby_stores")
            if action == "market_list" and stores is not None:
                lines = [heading]
                for row in stores[page : page + PAGE]:
                    title = _literal(row["shop"])
                    detail = f"{title} · {_literal(row['hours'])}"
                    if row["open"]:
                        menu.row(button("market_open", title, seller=row["shop"]))
                    else:
                        detail += " · " + words["closed"]
                    lines.append(detail)
                pages("market_list", len(stores))
                back()
                return "\n".join(lines)
            if action in {"market_open", "market_list"}:
                if shop and not any(
                    row["open"] and row["shop"] == shop for row in stores or []
                ):
                    raise LookupError
                if "shop_card" not in offers or (
                    shop and offers["shop_card"]["shop"] != shop
                ):
                    play("shop " + shop if shop else "shop")
                    offers = current()
                shop = offers["shop_card"]["shop"]
            card = offers.get("shop_card")
            if not card or not card["open"] or card["shop"] != shop:
                raise LookupError
            names = card.get("item_labels", {})
            title = f"{_literal(actor)} · {_literal(shop)}"
            lines = [title]
            if action in {"market_review", "market_buy"}:
                if {"item": item, "price": price} not in card["goods"] or int(
                    price
                ) > int(card["money"]):
                    raise LookupError
                caption = f"{_literal(names.get(item, item))} · {price}"
                if action == "market_review":
                    menu.row(
                        button("market_buy", words["buy"], page, shop, item, price),
                        button("market_page", labels["sheet_cancel"], page, shop),
                    )
                    return title + "\n" + caption
                command = gm.panel_command(
                    key,
                    "shop_buy",
                    {"hero": actor, "revision": revision, "shop": shop, "item": item},
                )
                play(command)
                lines.append(words["bought"] + " · " + caption)
                card = current().get("shop_card")
                if not card or card["shop"] != shop or not card["open"]:
                    back()
                    return "\n".join(lines)
            lines.append(f"{card['funds_label']} · {card['money']}")
            goods = card["goods"]
            if not goods:
                lines.append(words["empty"])
            if page and page >= len(goods):
                page -= PAGE
            for row in goods[page : page + PAGE]:
                product, cost = row["item"], row["price"]
                caption = f"{_literal(names.get(product, product))} · {cost}"
                if int(cost) > int(card["money"]):
                    lines.append(caption + " · " + words["funds"])
                else:
                    menu.row(
                        button("market_review", caption, page, shop, product, cost)
                    )
            pages("market_page", len(goods), shop)
            if stores:
                menu.row(button("market_list", heading))
            back()
            return "\n".join(lines)
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(labels, error)
