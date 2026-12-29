"""Shared conversational entry point. Remote identities never get local permissions."""

import base64
import json
import threading
from contextlib import ExitStack
from pathlib import Path

from .core.llm import LLMError
from .core.scope import reset_role, reset_scope, set_role, set_scope
from .core.vision import image_part, picture_mime
from .i18n import pack


def mailbox(state, labels, *, key="", offset=0, size=10):
    phone = state.get("phone", {})
    rows = [f'{phone.get("icon", "")} {phone.get("screen", labels["btn_mail"])} · {state["name"]}']
    if reason := phone.get("recv_why") or phone.get("send_why"):
        rows.append(reason)
    if phone.get("waiting"):
        rows.append(f'{labels["mail_waiting"]} · {phone["waiting"]}')
    inbox = phone.get("inbox", state.get("inbox", []))
    if not inbox and phone.get("recv_ok"):
        rows.append(labels["mail_empty"])
    for entry in list(reversed(inbox))[offset:offset + size]:
        at = entry["в"]
        address = "→ " + entry["кому"] if "кому" in entry else "← " + entry["от"]
        rows.append(
            f"{at // 1440 + 1} · {at // 60 % 24:02d}:{at % 60:02d} {address}\n"
            + entry["текст"]
        )
    if key and phone.get("send_ok") and phone["contacts"]:
        rows.append(" · ".join(phone["contacts"][:12]))
        rows.append(f'/gm as {key} {state["name"]} | message {phone["contacts"][0]}|…')
    return "\n\n".join(rows)


def timetable(state, labels, name=""):
    sim = state.get("simulation", {})
    plans = sim.get("routines", {})
    rows = [labels["btn_routine"] + " · " + sim.get("date", "")]
    projects = {k: v["project"] for k,v in state.get("npcs",{}).items()
                if v.get("project") and not v.get("dead")}
    for who in dict.fromkeys([*plans,*projects]):
        item = plans.get(who, {"place":state["npcs"][who]["location"],"activity":"","ahead":[]})
        if name and who != name:
            continue
        current = " · ".join(filter(None, [who, item["place"], item["activity"]]))
        changes = [
            " · ".join(filter(None, (e["date"], e["time"], e["place"], e["activity"])))
            for e in item["ahead"][:12 if name else 4]
        ]
        if project := projects.get(who):
            steps = project["steps"]
            done = project["done"]
            current += "\n" + project["goal"]
            if steps:
                current += f" · {done}/{len(steps)}"
            if done < len(steps):
                current += " → " + steps[done]
        rows.append("\n".join([current, *changes]))
        if len(rows) == 11 and not name:
            break
    return "\n\n".join(rows)


def routine_command(gm, command, labels, menu):
    front, sep, plan = command.partition("|")
    parts = front.strip().split(maxsplit=2)
    if len(parts) < 2:
        return labels["routine_hint"]
    key = parts[1]
    who = parts[2] if len(parts) > 2 else ""
    data = json.loads(gm.gm_state(key))
    if "error" in data:
        return labels[data["error"]]
    if data.get("mode") != "open" or (who and who not in data["npcs"]):
        return labels["invalid"]
    if sep:
        try:
            updated = gm.panel_action(key, data["revision"], "edit", {
                "op": "npc_schedule", "name": who, "value": plan.strip()
            })
        except ValueError:
            return labels["invalid"]
        data = json.loads(gm.gm_state(key))
        if data.get("revision") != updated["revision"]:
            return labels["stale"]
    if menu:
        menu.scene(key, data)
    result = timetable(data, labels, who)
    return result if menu else result + "\n\n" + labels["routine_hint"]


def party_command(gm, command, labels, menu):
    op, key, *tail = command.split(maxsplit=2)
    body = tail[0] if tail else ""
    state = json.loads(gm.gm_state(key))
    if "error" in state:
        return labels[state["error"]]
    if state.get("mode") != "open":
        return labels["illegal"]
    rev = state["revision"]
    actor = ""
    sep = ""
    try:
        if op == "as":
            actor, sep, move = body.partition("|")
            actor = actor.strip()
            if not actor or (sep and not move.strip()):
                return labels["invalid"]
            selected = json.loads(gm.actor_state(key, actor))
            if selected.get("revision") != rev:
                return labels["stale"]
            if sep:
                state = json.loads(gm._resolve_turn(key, move.strip(), rev, hero=actor))
            else:
                state = selected
        else:
            data = {}
            if op in {"hero", "foe"}:
                fields = [v.strip() for v in body.split("|")]
                keys = (("name", "role", "hp", "player", "strong", "weak", "backstory")
                        if op == "hero" else ("name", "hp", "defence", "damage"))
                if len(fields) > len(keys) or not fields[0]:
                    return labels["invalid"]
                data = {k: v for k, v in zip(keys, fields, strict=False) if v}
                if op == "hero":
                    actor = data["name"]
            elif op == "order":
                data["order"] = [item.strip() for item in body.split(",")]
            elif body:
                return labels["invalid"]
            action = {"hero": "hero_add", "foe": "enemy_add", "order": "combat_start",
                      "next": "turn_pass", "endfight": "combat_stop"}[op]
            result = gm.panel_action(key, rev, action, data)
            state = json.loads(gm.actor_state(key, actor))
            if state.get("revision") != result["revision"]:
                return labels["stale"]
        if "error" in state:
            return labels[state["error"]]
        if sep:
            state = active_scene(gm, key, state, actor=actor)
    except (TypeError, ValueError):
        return labels["invalid"]
    if "error" in state:
        return labels[state["error"]]
    if menu:
        menu.scene(key, state)
    return describe(state, key, labels, compact=bool(menu))


def campaign(gm, command, labels, *, menu=None):
    parts = command.split(maxsplit=3)
    if parts and parts[0] in {"table", "apply", "discard"}:
        return gm.table_command(command, labels, menu)
    if parts and parts[0] in {"party", "sheet", "answer", "back", "save", "cancel"}:
        if len(parts) == 1:
            return labels["sheet_help"]
        return gm.sheet_command(command, labels, menu)
    if parts and parts[0] in ("person","map","route"):
        from .world_chat import world_command

        return world_command(gm,command,labels,menu)
    if len(parts) >= 2 and parts[0] == "story":
        key = parts[1]
        state = json.loads(gm.gm_state(key))
        if "error" in state:
            return labels[state["error"]]
        if state.get("mode") != "open":
            return labels["invalid"]
        if len(parts) > 2:
            if len(parts) == 3 and parts[2] in ("free", "goal"):
                data = {"op": "story_mode", "value": parts[2] == "free"}
            elif len(parts) == 4 and parts[2] == "goal":
                data = {"op": "story_goal", "value": parts[3]}
            else:
                return labels["invalid"]
            try:
                gm.panel_action(key, state["revision"], "edit", data)
            except ValueError:
                return labels["illegal"]
            state = json.loads(gm.gm_state(key))
        if menu:
            menu.scene(key, state)
        return state["story_line"]
    if parts and parts[0] == "routine":
        return routine_command(gm,command,labels,menu)
    if len(parts) >= 2 and parts[0] in {"hero", "foe", "order", "next", "endfight", "as"}:
        return party_command(gm, command, labels, menu)
    if len(parts) == 2 and parts[0] == "actions":
        data = json.loads(gm.gm_state(parts[1]))
        if "error" in data:
            return labels[data["error"]]
        return labels["actions"] + " · " + ", ".join(data["actions"])
    if parts and parts[0] == "medium":
        if len(parts) != 3:
            return labels["mail_method"]
        key = parts[1]
        state = json.loads(gm.gm_state(key))
        if "error" in state:
            return labels[state["error"]]
        if state.get("mode") != "open":
            return labels["illegal"]
        try:
            gm.panel_action(key, state["revision"], "edit", {"op": "medium", "value": parts[2]})
        except ValueError:
            return labels["mail_method"]
        parts = ["mail", key]
    if len(parts) >= 2 and parts[0] == "mail":
        try:
            data = json.loads(gm.actor_state(parts[1], " ".join(parts[2:])))
        except ValueError:
            return labels["invalid"]
        if "error" in data:
            return labels[data["error"]]
        if data.get("mode") != "open":
            return labels["illegal"]
        if menu:
            return menu.mail(parts[1], data)
        return mailbox(data, labels, key=parts[1])
    if len(parts) == 2 and parts[0] == "history":
        data = json.loads(gm.gm_state(parts[1]))
        if "error" in data:
            return labels[data["error"]]
        return "\n".join(
            f"{row['action']} · {row['place']}  /gm undo {parts[1]} {i}"
            for i, row in enumerate(gm.snapshots(parts[1], data["revision"]), 1)
        ) or labels["turn"] + " · " + str(data["revision"])
    if parts == ["list"]:
        entries = json.loads(gm.gm_list())["parties"]
        if menu:
            return menu.parties(entries, labels)
        return (
            "\n".join(
                f"{p['key']} · {p['title']} · {p['hero']} ({p['turn']})"
                if p["hero"] else f"{p['key']} · {p['title']} · /gm sheet {p['key']}"
                for p in entries
            )
            or labels["start"] + "\n" + labels["sheet_help"] + "\n" + labels["table_help"]
        )
    if len(parts) >= 3 and parts[0] == "ask":
        result = gm.ask_party(parts[1], command.split(maxsplit=2)[2])
        return labels[result["error"]] if "error" in result else result["narration"]
    if len(parts) >= 3 and parts[0] == "generate":
        state = json.loads(gm.gm_party(parts[1], command.split(maxsplit=2)[2]))
    elif len(parts) == 2 and parts[0] == "narrate":
        result = json.loads(gm.gm_narrate(parts[1]))
        return labels[result["error"]] if "error" in result else result["narration"]
    elif len(parts) == 3 and parts[0] == "mode":
        if parts[2] not in ("manual", "narrated", "соло", "компания", "solo", "group"):
            return labels["invalid"]
        result = json.loads(gm.gm_mode(parts[1], parts[2]))
        return (
            labels[result["error"]] if "error" in result else result["result"]["mode"]
        )
    elif parts and parts[0] == "new":
        fields = [v.strip() for v in command[3:].split("|")]
        if not 1 <= len(fields) <= 7 or len(fields) == 7 and not fields[6]:
            return labels["invalid"]
        state = json.loads(
            gm.gm_create(
                *fields[:5],
                era=fields[5] if len(fields) >= 6 else "",
                freeplay=len(fields) < 7,
                objective=fields[6] if len(fields) == 7 else "",
            )
        )
    elif (len(parts) in (2, 3) and parts[0] == "undo") or (
        len(parts) >= 3 and parts[0] == "rewrite"
    ):
        state = json.loads(gm.gm_state(parts[1]))
        if "revision" in state:
            try:
                replacement = (
                    command.split(maxsplit=2)[2] if parts[0] == "rewrite" else None
                )
                steps = int(parts[2]) if parts[0] == "undo" and len(parts) == 3 else 1
                state = json.loads(
                    gm.rewind(parts[1], state["revision"], replacement, steps=steps)
                )
            except ValueError:
                return labels["illegal"]
    elif len(parts) >= 3 and parts[0] in {"do", "play"}:
        state = json.loads(gm.gm_state(parts[1]))
        if "revision" in state:
            act = gm.play if parts[0] == "play" else gm.gm_act
            state = json.loads(
                act(parts[1], command.split(maxsplit=2)[2], state["revision"])
            )
    elif len(parts) == 4 and parts[0] == "start":
        state = json.loads(gm.gm_start(parts[1], parts[3], parts[2]))
    elif len(parts) in {1, 2} and parts[0] != "start":
        state = json.loads(gm.gm_state(parts[0]))
        if len(parts) == 2 and "revision" in state:
            state = json.loads(gm.gm_act(parts[0], parts[1], state["revision"]))
    else:
        return labels["start"]
    if "error" in state:
        return labels[state["error"]]
    key = parts[0]
    if parts[0] == "new":
        key = fields[0]
    elif len(parts) > 1 and key in {
        "play",
        "do",
        "generate",
        "start",
        "undo",
        "rewrite",
    }:
        key = parts[1]
    state = active_scene(gm, key, state)
    if "error" in state:
        return labels[state["error"]]
    if menu:
        menu.scene(key, state)
    return describe(state, key, labels, compact=bool(menu))


def active_scene(gm, key, state, *, actor="", shared=False):
    """Keep the displayed inventory and legal actions on the same turn."""
    if "error" in state:
        return state
    combat = state.get("initiative")
    selected = actor if actor and (shared or not combat) else state.get("acting_hero")
    # A general combat snapshot can contain the active player's actions under the party leader's name.
    if not selected or (
        selected == state.get("name") and (not combat or selected == state.get("acting_hero"))
    ):
        return state
    try:
        focused = json.loads(gm.actor_state(key, selected))
    except ValueError:
        return {"error": "stale"}
    if focused.get("revision") != state["revision"]:
        return {"error": "stale"}
    for field in ("narration", "narration_error"):
        if field in state:
            focused[field] = state[field]
    return focused


def describe(state, key, labels, *, compact=False):
    lines = [f"{state['name']} · {labels['turn']} {state['revision']}"]
    if state.get("story_line") and (state.get("ended") or not state.get("freeplay")):
        lines.append(state["story_line"])
    if combat := state.get("combat_label"):
        lines.append(combat)
    if state.get("narration"):
        lines.append(state["narration"])
        if warning := state.get("canon_warning"):
            lines.append(warning["message"])
        if not compact:
            lines.extend("• " + item for item in state.get("choices", []))
    else:
        lines.extend(state["dialogue"])
    if state.get("narration_error"):
        lines.append(labels[state["narration_error"]])
    lines.append(
        " · ".join(
            f"{labels[key]} {state[field]}"
            for key, field in (
                ("health", "hp"),
                ("hunger", "hunger"),
                ("money", "coins"),
            )
        )
    )
    if state.get("mode") == "open":
        sim = state["simulation"]
        lines.append(
            f"{state['location']} · {sim['date']} · {state['hour'] % 24:02}:{state.get('minute', 0):02}"
        )
        extra = [f"{labels[k]} {sim[k]}" for k in ("account", "debt") if sim[k]]
        if state.get("mana_max"):
            extra.append(f"MP {state.get('mana', 0)}/{state['mana_max']}")
        if state.get("fitness"):
            extra.append(f"{labels['fitness']} {state['fitness']}/100")
        if sim.get("disease"):
            extra.append(sim["disease"]["что"] + " · " + sim["disease"]["стадия"])
        if extra:
            lines.append(" · ".join(extra))
        for icon, field in (("💼", "work_alerts"), ("📚", "education_alerts")):
            for notice in state.get(field, []):
                if not any(notice in line for line in lines):
                    lines.append(f"{icon} {notice}")
        if card := state.get("shift_card") or state.get("calendar_card"):
            if not any(card["вопрос"] in line for line in lines):
                lines.append(("📅 " if card.get("kind") == "calendar" else "💼 ") + card["вопрос"])
        book = sim.get("datebook", {})
        if alert := book.get("alert"):
            receipt = (book.get("next_event") or {}).get("label")
            if not any((receipt and receipt in line) or alert in line for line in lines):
                lines.append("📅 " + alert)
        if notice := book.get("timer_notice"):
            if not any(notice in line for line in lines):
                lines.append("⏱ " + notice)
        elif sim["deadlines"]:
            soon = min(sim["deadlines"], key=lambda d: d["до"])
            lines.append(
                f"{labels['due']} · {soon['что']} · ⏱ {soon['до'] - sim['minutes']} min"
            )
        if state["actions"] and not compact:
            quick = [
                verb
                for verb in (
                    "look",
                    "talk",
                    "travel",
                    "try",
                    "rest",
                    "wait",
                    "serve",
                    "court",
                    "attack",
                    "retreat",
                    "death_save",
                    "counter",
                )
                if verb in state["actions"]
            ]
            if state.get("initiative"):
                lines.append(
                    " · ".join(
                        f"{n} {e['hp']} HP"
                        for n, e in state.get("enemies", {}).items()
                        if n in state["initiative"]
                    )
                )
            lines.append(
                labels["moves"]
                + " → "
                + ", ".join(quick)
                + " · /gm actions "
                + key.strip("|")
            )
        return "\n".join(dict.fromkeys(lines))
    lines.append(
        f"{labels['clues']} {state['clues']}/3 · {labels['rescued']} {state['rescued']}/3"
    )
    conditions = [
        f"{labels[k]} {state[k]}"
        for k in ("bleed", "illness", "heat", "dependence")
        if state[k]
    ]
    if conditions:
        lines.append(" · ".join(conditions))
    if enemy := state["enemy"]:
        lines.append(f"{labels['enemy']} · {labels[enemy['kind']]} ({enemy['hp']})")
    # The first event identifies the move. Story events already have dialogue.
    outcomes = [labels[k] for k in state["events"][1:] if k in labels]
    if outcomes:
        lines.append(" · ".join(outcomes))
    if state["actions"] and not compact:
        lines.append(labels["moves"] + " → " + ", ".join(state["actions"]))
    return "\n".join(lines)


class Conversations:
    def __init__(self, app):
        self.app = app
        self.agents = {}
        self.labels = pack(app.cfg.locale)
        self.ui = self.labels["ui"]
        self.lock = threading.RLock()

    def _telegram_turn(self, scope, local):
        if local or not scope.startswith("telegram:"):
            return None
        channel = self.app.registry.channels.get("telegram")
        if not channel or not hasattr(channel, "reply_turn"):
            return None
        incoming = channel.incoming.get()
        if not incoming:
            return None
        job = channel.active_turn.get()
        thread = job.thread if job else None
        if scope != "telegram:" + str(incoming[0]) + (f"#t{thread}" if thread else ""):
            raise ValueError("Telegram conversation mismatch")
        return channel

    def reply(
        self,
        scope,
        text,
        *,
        local=False,
        image=None,
        game_ui=None,
        photo=None,
        dictated=False,
        reference="",
    ):
        if not isinstance(text, str) or not 0 < len(text.strip()) <= 16000:
            raise ValueError("message")
        role = "admin" if local and scope == "default" else "guest"
        if reference and (role != "admin" or not isinstance(reference, str)
                          or len(text) + len(reference) + 2 > 16000):
            raise ValueError("attachment")
        if not local and (scope == "default" or not scope):
            raise ValueError("scope")
        with self.lock, ExitStack() as stack:
            stack.callback(reset_scope, set_scope(scope))
            stack.callback(reset_role, set_role(role))
            context = {"reference": reference} if reference else {}
            command, _, body = text.strip().partition(" ")
            if dictated or photo is not None or reference:
                command, body = "", text
            if command in ("/help", "/start"):
                return self.ui["help"]
            if command == "/lesson":
                entry = self.app.registry.plugins.get("memory")
                handler = getattr(getattr(entry, "instance", None), "lesson_command", None)
                if not handler:
                    return self.ui["offline"]
                return handler(scope, body, self.ui, local=local)
            if game_ui and not command.startswith("/"):
                entry = self.app.registry.plugins.get("gm")
                if not entry or not entry.instance:
                    return self.ui["offline"]
                return game_ui.play_turn(entry.instance, text)
            if command == "/gm" or (game_ui and command == "/game"):
                entry = self.app.registry.plugins.get("gm")
                if not entry or not entry.instance:
                    return self.ui["offline"]
                if game_ui:
                    return game_ui.render(entry.instance, "" if command == "/game" else body, self.labels["game"])
                return campaign(entry.instance, body, self.labels["game"])
            if command in ("/fast", "/code", "/vision") or image or photo is not None:
                if image and not local:
                    return self.ui["denied"]
                if (image or photo is not None) and not self.app.cfg.model.vision:
                    return self.ui["vision_disabled"]
                name = "vision" if image or photo is not None else command[1:]
                if image and command != "/vision":
                    body = text
                if not body.strip():
                    return self.ui["help"]
                data = body
                if photo is not None:
                    pictures = photo if isinstance(photo, list) else [photo]
                    if not 1 <= len(pictures) <= 10:
                        return self.ui["attachment_error"]
                    data = [{"type": "text", "text": body}]
                    size = 0
                    for picture in pictures:
                        if not isinstance(picture, bytes) or len(picture) > 8_000_000:
                            return self.ui["attachment_error"]
                        size += len(picture)
                        if size > 20 * 1024 * 1024:
                            return self.ui["attachment_error"]
                        mime = picture_mime(picture)
                        if not mime:
                            return self.ui["attachment_error"]
                        encoded = base64.b64encode(picture).decode("ascii")
                        data.append({
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{encoded}"},
                        })
                elif image:
                    data = [{"type": "text", "text": body}, image_part(Path(image))]
                client = self.app.model_for(name)
                if photo is not None and client is self.app.llm:
                    if role == "admin":
                        from .core.work import input_context

                        with input_context("local"):
                            return self._agent(scope, role).ask(body, images=data[1:], **context).text or self.ui["error"]
                    channel = self._telegram_turn(scope, local)
                    if channel:
                        return channel.reply_turn(self, body, images=data[1:])
                if reference and photo is not None:
                    data[0]["text"] += "\n\n" + reference
                try:
                    answer = client.chat(
                        [
                            {"role": "system", "content": self.labels["prompt"]["soul"]},
                            {"role": "user", "content": data},
                        ],
                        preset={"fast": "exact", "code": "code", "vision": "chat"}[name],
                    )
                except LLMError:
                    if photo is not None or image:
                        return self.ui["vision_failed"]
                    raise
                return answer.content or self.ui["error"]
            if role == "admin":
                from .core.work import input_context

                stack.enter_context(input_context("local"))
            channel = self._telegram_turn(scope, local)
            if channel:
                return channel.reply_turn(self, text)
            return self._agent(scope, role).ask(text, **context).text or self.ui["error"]

    def _agent(self, scope, role):
        if scope not in self.agents:
            self.agents[scope] = self.app.agent(
                scope=scope, role=role, session_id=scope if role == "admin" else None
            )
        return self.agents[scope]

    def close(self):
        with self.lock:
            for agent in self.agents.values():
                agent.close()
            self.agents.clear()
