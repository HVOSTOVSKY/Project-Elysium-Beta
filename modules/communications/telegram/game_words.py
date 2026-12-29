"""Let a player review, give and resolve promises at the campaign clock."""

import json

from .game_sheet import panel_error

ACTIONS = {"words", "word_to", "word_text", "word_read", "word_ask", "word_apply", "word_cancel"}


def render(menu, gm, key, actor, revision, action, move, message):
    t = menu.labels
    owner = not menu.forum or menu.forum.owner()
    if not actor or (message is not None and action != "word_text"):
        return t["stale"]

    def button(kind, data, label):
        return (*menu.button(kind, key, [created, data], revision, label), actor)

    def confirm(command):
        menu.row(button("word_apply", command, t["word_save"]), button("word_cancel", None, t["sheet_cancel"]))

    try:
        with gm.db.transaction("telegram.words"):
            state = json.loads(gm.actor_state(key, actor))
            created, data = move
            if (state.get("name") != actor or state.get("mode") != "open" or state.get("revision") != revision
                    or state.get("created_at") != created or "pledge" not in state["actions"]):
                raise LookupError
            if (message is not None or action in {"word_apply", "word_cancel"}) and not menu.consume():
                raise LookupError
            sim = state["simulation"]
            scores = sim["word_scores"]
            rows = sim["pledges"]
            now = sim["minutes"]

            def caption(row):
                who = row["кто"]
                dest = " → " + row["кому"] if row["кому"] else ""
                status = {"сдержано": t["word_keep"], "нарушено": t["word_break"]}.get(row["статус"])
                if not status:
                    if row["до"]:
                        delta = row["до"] - now
                        status = t["timer_row"].format(minutes=delta, title="").strip(" ·") if delta > 0 else t["word_due"]
                    else:
                        status = t["word_open"]
                return f'{who}{dest} · {row["что"]} · {status} · {scores.get(who, 50)}/100'

            if action == "words":
                page = [actor + " · " + t["word_score"] + f" {scores.get(actor, 50)}/100"]
                recent = list(reversed(rows))
                for row in recent[data:data + 6]:
                    prefix = f'#{row["id"]} '
                    page.append(prefix + caption(row))
                    if row["id"] in sim["open_words"] and (owner or row["кто"] == actor):
                        menu.row(button("word_read", row["id"], prefix + row["что"]))
                if data:
                    menu.row(button("words", data - 6, t["btn_back"]))
                if len(rows) > data + 6:
                    menu.row(button("words", data + 6, t["btn_more"]))
                menu.row(button("word_to", [False, 0], t["word_new"]))
                if owner and sim["nearby"]:
                    menu.row(button("word_to", [True, 0], t["word_npc"]))
                menu.row((*menu.button("clock", key, 0, revision), actor))
                return "\n".join(page)
            if action == "word_to":
                npc, offset = data
                if npc and not owner:
                    raise LookupError
                people = list(sim["nearby"])
                if not npc:
                    people.extend(state.get("heroes", {}))
                    menu.row(button("word_text", [False, ""], t["word_none"]))
                for name in people[offset:offset + 8]:
                    menu.row(button("word_text", [npc, name], name))
                if len(people) > offset + 8:
                    menu.row(button("word_to", [npc, offset + 8], t["btn_more"]))
                menu.row(button("words", 0, t["btn_back"]))
                return t["word_npc" if npc else "word_new"]
            if action == "word_text":
                npc, other = data
                if npc and not owner:
                    raise LookupError
                if message is None:
                    menu.reply_prefix = f"/gm compose {menu.callback}"
                    return t["word_hint"] + "\n" + t["sheet_reply"]
                amount, _, task = message.strip().partition(" ")
                task = task.strip()
                if not (amount.isascii() and amount.isdigit() and len(amount) <= 6 and int(amount) <= 525600
                        and 1 <= len(task) <= 100 and task.isprintable() and "|" not in task + other):
                    return t["word_hint"]
                verb = "npc_pledge" if npc else "pledge"
                confirm(f"{verb} {amount}|{other}|{task}")
                return caption({"кто": other if npc else actor, "кому": actor if npc else other, "что": task,
                                "до": now + int(amount) if int(amount) else 0, "статус": "живёт"})
            if action in {"word_read", "word_ask"}:
                ident, kept = (data, None) if action == "word_read" else data
                row = next((r for r in rows if r["id"] == ident), None)
                if not row or ident not in sim["open_words"] or (row["кто"] != actor and not owner):
                    raise LookupError
                if kept is None:
                    menu.row(button("word_ask", [ident, True], t["word_keep"]),
                             button("word_ask", [ident, False], t["word_break"]))
                    menu.row(button("words", 0, t["btn_back"]))
                    return caption(row)
                confirm(("keep_word " if kept else "break_word ") + str(ident))
                return caption(row) + "\n" + t["word_keep" if kept else "word_break"]
            if action == "word_apply":
                if not owner and (data.startswith("npc_pledge ") or (
                        data.startswith(("keep_word ", "break_word ")) and not any(
                            row["кто"] == actor and str(row["id"]) == data.split()[1] for row in rows))):
                    raise LookupError
                reply = json.loads(gm._resolve_turn(key, data, revision, hero=actor, narrate=False))
                if "error" in reply:
                    raise ValueError(reply["error"])
                revision = reply["revision"]
    except (ValueError, LookupError) as error:
        menu.row(menu.button("refresh", key))
        return panel_error(t, error)
    return render(menu, gm, key, actor, revision, "words", [created, 0], None)
