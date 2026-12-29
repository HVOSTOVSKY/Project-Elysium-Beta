"""Private, revision-bound game buttons for the delivery journal."""

import json
import secrets
import time

from ely.conversation import active_scene, campaign, describe, mailbox, timetable
from ely.world_chat import describe_map, describe_person

from . import (
    game_broadcast,
    game_court,
    game_decisions,
    game_diary,
    game_feed,
    game_handoff,
    game_market,
    game_master,
    game_membership,
    game_timers,
    game_visits,
    game_words,
)
from .game_builder import WorldBuilder
from .game_panels import GamePanels
from .game_portrait import portrait
from .game_sheet import journal
from .game_wardrobe import WardrobeMenu


class PrivateMenu:
    prefix = "gm"
    token_tag = ""

    def __init__(self, db, ids, user, labels, callback):
        self.db, self.ids, self.user = db, ids, user
        self.labels, self.callback = labels, callback
        self.rows = []
        with db.transaction():
            db.execute("""CREATE TABLE IF NOT EXISTS telegram_game_menu(
                channel TEXT, event TEXT, user TEXT, token TEXT UNIQUE, expires INTEGER,
                buttons TEXT, PRIMARY KEY(channel,event))""")

    def row(self, *buttons):
        self.rows.append(list(buttons))

    def button(self, name, key="", move="", revision=None, caption=None):
        return (caption or self.labels["btn_" + name], name, key, move, revision)

    def persist(self):
        now = int(time.time())
        self.db.execute("DELETE FROM telegram_game_menu WHERE expires<=?", (now,))
        if self.rows:
            self.db.execute(
                "INSERT INTO telegram_game_menu VALUES(?,?,?,?,?,?)",
                (
                    *self.ids,
                    self.user,
                    self.prefix + "." + self.token_tag + secrets.token_urlsafe(16),
                    now + 86400,
                    json.dumps(self.rows),
                ),
            )
            self.db.execute(
                """DELETE FROM telegram_game_menu WHERE channel=? AND user=?
              AND rowid NOT IN (SELECT rowid FROM telegram_game_menu WHERE channel=? AND user=?
              ORDER BY rowid DESC LIMIT 64)""",
                (self.ids[0], self.user) * 2,
            )

    def markup(self):
        result = self.db.execute(
            "SELECT token,buttons FROM telegram_game_menu WHERE channel=? AND event=? AND user=? AND expires>?",
            (*self.ids, self.user, int(time.time())),
        ).fetchone()
        if result:
            token, buttons = result
            return {
                "inline_keyboard": [
                    [
                        {"text": item[0][:48], "callback_data": f"{self.prefix}:{token}:{i}:{j}"}
                        for j, item in enumerate(row)
                    ]
                    for i, row in enumerate(json.loads(buttons))
                ]
            }

        return None

    def consume(self):
        return self.db.execute(
            "DELETE FROM telegram_game_menu WHERE channel=? AND user=? AND token=? AND expires>?",
            (self.ids[0], self.user, self.callback.split(":")[1], int(time.time())),
        ).rowcount

    def resolve(self):
        parts = self.callback.split(":")
        if (
            len(parts) != 4
            or parts[0] != self.prefix
            or (not parts[1].startswith(self.prefix + ".") and
                (self.prefix != "gm" or "." in parts[1]))
            or not all(n.isascii() and n.isdigit() for n in parts[2:])
        ):
            return None
        result = self.db.execute(
            "SELECT buttons FROM telegram_game_menu WHERE channel=? AND user=? AND token=? AND expires>?",
            (self.ids[0], self.user, parts[1], int(time.time())),
        ).fetchone()
        if result:
            try:
                return json.loads(result[0])[int(parts[2])][int(parts[3])]
            except (IndexError, ValueError):
                return None

        return None


class GameMenu(GamePanels, WardrobeMenu, PrivateMenu):
    forum = None
    preview = None

    def table_address(self):
        if self.forum:
            return self.forum.table, self.forum.room
        return self.ids[0], self.user

    def _seated(self):
        row = self.db.execute(
            "SELECT campaign FROM telegram_tables WHERE channel=? AND sender=?",
            self.table_address(),
        ).fetchone()
        return row[0] if row else ""

    def _leave(self, key):
        return self.db.execute(
            "DELETE FROM telegram_tables WHERE channel=? AND sender=? AND campaign=?",
            (*self.table_address(), key),
        ).rowcount

    def _player(self, gm, key, state):
        return gm.player_focus(
            key, self.table_address()[0], self.user, state, shared=bool(self.forum)
        )

    def _focused(self, gm, key, state):
        hero = self._player(gm, key, state)
        if hero and hero != state.get("name") and hero not in state.get("heroes", {}):
            hero = ""
        return active_scene(gm, key, state, actor=hero, shared=bool(self.forum))

    def _seat(self, gm, key, revision):
        state = json.loads(gm.gm_state(key))
        if (state.get("revision") != revision or state.get("mode") != "open"
                or state.get("ended") or state.get("awaiting_hero")):
            self.row(self.button("parties"))
            return self.labels["stale"]
        state = self._focused(gm, key, state)
        if "error" in state:
            self.row(self.button("parties"))
            return self.labels["stale"]
        with self.db.transaction():
            if self.forum and self._seated() not in ("", key):
                self.row(self.button("parties"))
                return self.labels["stale"]
            self.db.execute(
                "INSERT OR REPLACE INTO telegram_tables(channel,sender,campaign) VALUES(?,?,?)",
                (*self.table_address(), key),
            )
        self.scene(key, state)
        lines = [self.labels["seated"], *state.get("recap", [])]
        lines.append(describe(state, key, self.labels, compact=True))
        return "\n".join(lines)

    def play_turn(self, gm, text):
        key = self._seated()
        if not key:
            self.row(self.button("parties"))
            return self.labels["stale"]
        state = json.loads(gm.gm_state(key))
        if "error" in state or state.get("ended"):
            self._leave(key)
            self.row(self.button("parties"))
            return self.labels["left_table"]
        hero = self._player(gm, key, state)
        result = json.loads(gm.play(key, text, state["revision"], hero=hero, preview=self.preview,
                                    manage=not self.forum or self.forum.owner()))
        result = active_scene(gm, key, result, actor=hero, shared=bool(self.forum))
        if "error" in result:
            self.row(self.button("refresh", key), self.button("leave", key))
            return self.labels[result["error"]]
        self.scene(key, result)
        return describe(result, key, self.labels, compact=True)

    def parties(self, entries, labels, start=0):
        if start >= len(entries):
            start = 0
        for p in entries[start : start + 8]:
            if not p["hero"]:
                self.row(self.button(
                    "resume_sheet", p["key"], revision=p["turn"],
                    caption=f"{labels['sheet_title']} · {p['title']}",
                ))
                continue
            self.row(
                self.button(
                    "refresh",
                    p["key"],
                    caption=f"{p['title']} · {p['hero']} ({p['turn']})",
                )
            )
        pages = []
        if start:
            pages.append(
                self.button("parties", move=start - 8, caption=labels["btn_back"])
            )
        if len(entries) > start + 8:
            pages.append(
                self.button("parties", move=start + 8, caption=labels["btn_more"])
            )
        if pages:
            self.row(*pages)
        if seated := self._seated():
            self.row(self.button("leave", seated))
        self.row(self.button("new_party", "p" + secrets.token_hex(8)))
        self.row(self.button("builder", move=["open", ""], caption=labels["builder"]["open"]))
        self.row(self.button("salt", "p" + secrets.token_hex(8)))
        if self.forum and self.forum.owner() and not self.forum.busy():
            mode = "topics_off" if self.forum.separate else "topics_on"
            self.row(self.button("topics", caption=labels[mode]))
        return f"{labels['btn_parties']} · {len(entries)}"

    def roster(self, key, state, start):
        people = [(state["name"], state["hp"])]
        people.extend((k, v["hp"]) for k, v in state.get("heroes", {}).items())
        for who, hp in people[start:start + 8]:
            self.row(self.button("select", key, who, state["revision"], f"{who} · {hp} HP"))
        nav = []
        for offset, caption in ((start - 8, "btn_back"), (start + 8, "btn_more")):
            if 0 <= offset < len(people):
                nav.append(self.button("roster", key, offset, state["revision"], self.labels[caption]))
        if nav:
            self.row(*nav)
        if not state.get("initiative") and not state.get("ended"):
            self.row(self.button("add_hero", key, "", state["revision"]))
        self.row(self.button("refresh", key), self.button("parties"))
        return f"{self.labels['btn_roster']} · {len(people)}"

    def directory(self, gm, key, state, name, move, actor):
        labels=self.labels
        panel=gm.panel_view(state,state)
        def bound(action, value, caption):
            return (*self.button(action,key,value,state["revision"],caption),actor)
        if name=="person":
            self.row(bound("people",0,labels["btn_people"]),self.button("refresh",key))
            return describe_person(panel,labels,move)
        listing=name=="people"
        if listing:
            if "visit" in state["actions"] and (not self.forum or self.forum.owner()):
                self.row((*self.button("visits", key, [state["created_at"], None], state["revision"]),
                          actor or state["name"]))
            choices=[(("● " if n["near"] else "○ ")+n["name"], "person", n["name"]) for n in panel["people"]["npcs"]]
        else:
            place=panel["place"]
            choices = []
            if place["leave_ok"]:
                choices.extend(("→ " + p, "move", "travel " + p) for p in place["ways"])
                for dest, offers in place["trips"].items():
                    for code, offer in offers.items():
                        choices.append((f"{offer['label']} → {dest}", "move", f"travel {dest}|{code}"))
        for label,action,value in choices[move:move+8]:
            self.row(bound(action,value,label))
        nav=[]
        for offset,caption in ((move-8,"btn_back"),(move+8,"btn_more")):
            if 0<=offset<len(choices):
                nav.append(bound(name,offset,labels[caption]))
        if nav:
            self.row(*nav)
        self.row(self.button("refresh",key))
        return describe_person(panel,labels) if listing else describe_map(panel,labels)

    def scene(self, key, state):
        seated = self._seated()
        if seated and (
            (key == seated and state.get("ended")) or (key != seated and not self.forum)
        ):
            self._leave(seated)
            seated = ""
        moves = []
        if card := state.get("shift_card") or state.get("calendar_card"):
            for i, option in enumerate(card["варианты"]):
                button = self.button("shift_pick", key, [card["tag"], i], state["revision"], option["label"])
                self.row((*button, state["name"]))
        warning = state.get("canon_warning")
        if warning and (not self.forum or self.forum.owner()):
            self.row(self.button("rewrite_scene", key, "", state["revision"], warning["rewrite"]))
        if state.get("scene_retry") and (not self.forum or self.forum.owner()):
            self.row(self.button("retry_narration", key, "", state["revision"], state["scene_retry"]))
        if state.get("narration") and not state.get("ended") and state["actions"]:
            for i, option in enumerate(state.get("choices", []), 1):
                long = len(option) > 48
                title = f"{option[:41]}… · {i}" if long else option
                kind = "review_choice" if long else "choice"
                self.row((*self.button(kind, key, option, state["revision"], title), state["name"]))
        actor = state["name"] if state.get("heroes") else ""

        def bound(name, *args):
            button = self.button(name, key, *args)
            return (*button, actor) if actor else button

        def add(verb, target=""):
            if verb in state["actions"]:
                caption = self.labels["btn_" + verb]
                if target:
                    caption += " · " + target
                moves.append(
                    bound(
                        "move",
                        (verb + " " + target).strip(),
                        state["revision"],
                        caption,
                    )
                )

        if state.get("mode") == "open":
            spells = [
                title for title, info in state.get("spells", {}).items()
                if info["cost"] <= state.get("mana", 0) and "|" not in title
            ][:3]
            for enemy in state.get("initiative", []):
                if enemy in state.get("enemies", {}):
                    add("attack", enemy)
                    for spell in spells:
                        if len(moves) < 9 and "|" not in enemy:
                            add("cast", f"{spell}|{enemy}")
            for move in (
                "death_save",
                "counter",
                "retreat",
                "serve",
                "look",
                "work",
            ):
                add(move)
            if not state.get("initiative"):
                for spell in spells:
                    add("cast", spell)
                add("train", "60")
            if state["bag"].get("ration"):
                add("eat")
            if state["bag"].get("bandage") and (
                state["hp"] < state["max_hp"] or state["bleed"] or state["wounds"]
            ):
                add("heal")
            here = state["location"]
            for name in state["simulation"]["nearby"]:
                if len(moves) < 9:
                    add("talk", name)
            for place in state.get("map", {}).get(here, {}).get("exits", [])[:3]:
                add("travel", place)
        else:
            for move in state["actions"]:
                if "btn_" + move in self.labels:
                    add(move)
        for i in range(0, len(moves), 2):
            self.row(*moves[i : i + 2])
        if state.get("initiative") and state["acting_hero"] == state["name"]:
            self.row(bound("pass", "", state["revision"]))
        if state.get("simulation", {}).get("routines") or any(
            npc.get("project") and not npc.get("dead") for npc in state.get("npcs", {}).values()
        ):
            self.row(bound("routine"))
        phone = state.get("phone", {})
        if phone.get("contacts") or phone.get("inbox"):
            self.row(bound("mail", [0, 0], state["revision"]))
        if state.get("mode") == "open":
            if seated == key:
                self.row(self.button("leave", key))
            elif not seated and not state.get("ended"):
                self.row(self.button("sit", key, "", state["revision"]))
            self.row(bound("ask", "", state["revision"]),
                     bound("table", "", state["revision"]))
            roster = self.button("roster", key, 0, state["revision"])
            if not state.get("ended") and not state.get("awaiting_hero"):
                guide = self.button("scene_guide", key, str(state.get("created_at", 0)),
                                    state["revision"], self.labels["table_actions"]["gm_craft"])
                self.row(roster, (*guide, state["name"]))
            else:
                self.row(roster)
            if not self.forum:
                if offer := state.get("theme_offer"):
                    self.row(
                        bound("theme_offer", [offer["key"], 1], state["revision"], offer["yes"] + " · " + offer["label"]),
                        bound("theme_offer", [offer["key"], 0], state["revision"], offer["no"]),
                    )
                self.row(
                    bound("profile", "", state["revision"]),
                    (*self.button("portrait", key, "", state["revision"]), state["name"]),
                )
            if state.get("clocks"):
                self.row(bound("progress", 0, state["revision"]))
            if not state["ended"] and (not self.forum or self.forum.owner()):
                mode = "disable_narration" if state.get("play_mode") == "narrated" else "enable_narration"
                self.row(bound(mode, "", state["revision"]))
            self.row(bound("people",0,state["revision"]),bound("map",0,state["revision"]))
        if state.get("mode") == "open":
            rev = state["revision"]
            care = []
            if feed := state.get("social"):
                self.row((*self.button("feed_menu", key, [state["created_at"], "", ""], rev,
                                       feed["title"]), state["name"]))
            if guild := state.get("membership"):
                if guild["groups"] or not self.forum or self.forum.owner():
                    self.row((*self.button("guild_menu", key, [state["created_at"], ""], rev,
                                           guild["title"]), state["name"]))
            if channel := state.get("broadcast"):
                self.row((*self.button("show_menu", key, [state["created_at"], ""], rev,
                                       channel["title"]), state["name"]))
            if book := state.get("dilemmas"):
                self.row((*self.button("dilemmas", key, [state["created_at"], "", ""], rev,
                                       book["title"]), state["name"]))
            if "court" in state["actions"] and state.get("justice"):
                self.row((*self.button("justice", key, [state["created_at"], ""], rev,
                                       self.labels["btn_court"]), state["name"]))
            if "wait" in state["actions"] or "rest" in state["actions"]:
                care.append(bound("clock", "", rev))
            if state.get("clinic_title"):
                care.append((*self.button("clinic", key, "", rev, state["clinic_title"]), state["name"]))
            if care:
                self.row(*care)
            self.row(bound("inventory", 0, rev), bound("wardrobe", 0, rev))
            journal_button = bound("journal", [state.get("created_at"), rev + 1], rev)
            if not self.forum and state.get("diary") and state.get("name"):
                self.row(journal_button, (*self.button(
                    "diary", key, 0, rev, state["diary"]["labels"]["title"]
                ), state["name"]))
            else:
                self.row(journal_button)
        else:
            self.row(bound("journal"), bound("inventory"))
        self.row(bound("refresh"), self.button("parties"))

    def mail(self, key, state, page=0, directory=0):
        phone = state["phone"]
        contacts = phone["contacts"] if phone["send_ok"] else []
        def button(name, target, caption):
            return (*self.button(name, key, target, state["revision"], caption), state["name"])

        choices = [button("mail_write", who, "✎ " + who) for who in contacts[directory:directory+6]]
        for i in range(0, len(choices), 2):
            self.row(*choices[i:i+2])
        for index, count, step, numbers in (
            (page, len(phone["inbox"]), 4, lambda n: [n, directory]),
            (directory, len(contacts), 6, lambda n: [page, n]),
        ):
            nav = []
            for offset, caption in ((index-step, "btn_back"), (index+step, "btn_more")):
                if 0 <= offset < count:
                    icon = "✉ " if step == 4 else "✎ "
                    nav.append(button("mail", numbers(offset), icon + self.labels[caption]))
            if nav:
                self.row(*nav)
        self.row(button("select", state["name"], self.labels["btn_refresh"]))
        return mailbox(state, self.labels, offset=page, size=4)

    def _write(self, gm, key, actor, revision, contact, message):
        labels = self.labels
        try:
            state = json.loads(gm.actor_state(key, actor))
        except ValueError:
            return labels["stale"]
        phone = state.get("phone", {})
        if (state.get("revision") != revision or not phone.get("send_ok")
                or contact not in phone["contacts"]):
            return labels["stale"]
        if message is None:
            self.reply_prefix = f"/gm compose {self.callback}"
            self.row((*self.button("mail", key, [0, 0], revision), actor))
            return f'{actor} → {contact}\n{labels["sheet_reply"]}'
        message = " ".join(message.split())
        if not 1 <= len(message) <= 500:
            return labels["invalid"]
        result = json.loads(gm._resolve_turn(key, f"message {contact}|{message}", revision, hero=actor, preview=self.preview))
        if "error" in result:
            return labels[result["error"]]
        return self.mail(key, json.loads(gm.actor_state(key, actor)))

    def _prompt(self, gm, action, key, revision, message, actor):
        labels = self.labels
        state = json.loads(gm.gm_state(key))
        creating = action == "new_party"
        if (creating and "error" not in state) or (
            not creating and ("error" in state or state["revision"] != revision)
        ):
            self.row(self.button("parties"))
            return labels["stale"]
        if message is None:
            prompt = {"new_party": "new_title", "ask": "ask_scene", "table": "table_scene"}
            self.reply_prefix = f"/gm compose {self.callback}"
            self.row(self.button("parties") if creating else self.button("refresh", key))
            return labels[prompt[action]] + "\n" + labels["sheet_reply"]
        if creating:
            if "|" in message or not message.strip():
                self.row(self.button("new_party", key))
                return labels["invalid"]
            result = gm.sheet_action(key, "party", labels, self, value=message)
            if not self.rows:
                self.row(self.button("parties"))
            return result
        if action == "ask":
            reply = gm.ask_party(
                key, message, preview=self.preview, actor=actor, menu=self, revision=revision
            )
            result = labels[reply["error"]] if "error" in reply else reply["narration"]
        else:
            result = gm.table_action(key, "table", message, labels, self, revision=revision, actor=actor)
        self.row(self.button("refresh", key), self.button("parties"))
        return result

    def render(self, gm, body, labels):
        message = None
        if not self.callback and body.partition(" ")[0] == "compose":
            parts = body.split(maxsplit=2)
            if len(parts) != 3:
                return labels["invalid"]
            _, self.callback, message = parts
            if self.callback.startswith("sheet:"):
                try:
                    _, token, encoded = self.callback.split(":")
                    key = bytes.fromhex(encoded).decode()
                except ValueError:
                    return labels["invalid"]
                return gm.sheet_action(key, "answer", labels, self, token=token, value=message)
        if not self.callback:
            return campaign(gm, body or "list", labels, menu=self)
        button = self.resolve()
        if not button:
            self.row(self.button("parties"))
            return labels["stale"]
        _, name, key, move, revision, *binding = button
        actor = binding[0] if binding else ""
        clinic = name in {"clinic", "clinic_back", "clinic_confirm"}
        banking = name in {"banking", "bank_move", "bank_confirm", "bank_cancel"}
        housing = name in {"residence", "home_hide", "home_move", "home_confirm", "home_cancel"}
        leisure = name in {"leisure_menu", "leisure_ask", "leisure_confirm", "leisure_cancel"}
        personal = name in {
            "ask", "table", "table_request", "inventory", "pet_care", "inspect", "consume", "equip",
            "education", "study_select", "jobs", "job_select",
            "exchange", "shift_pick", "workshop", "workshop_add", "workshop_make",
        }
        if actor and (personal or name in game_market.ACTIONS or name in game_handoff.ACTIONS or name in game_feed.ACTIONS or name in game_membership.ACTIONS or name in game_broadcast.ACTIONS or name in game_decisions.ACTIONS or name in game_court.ACTIONS or name in game_visits.ACTIONS or name in game_words.ACTIONS or name in game_timers.ACTIONS or self.forum or clinic or banking or housing or leisure):
            table = gm._read(key)
            if not table or self._player(gm, key, table) not in ("", actor):
                self.row(self.button("refresh", key), self.button("parties"))
                return labels["stale"]
        if name in {"job_select", "study_select"}:
            if message is not None or not actor or not self.consume():
                return labels["stale"]
            try:
                if name == "job_select":
                    created, index, tag = move
                else:
                    created, index = move
                    tag = None
                move = gm.panel_command(key, name, {
                    "created": created, "index": index, "hero": actor, "revision": revision, "tag": tag,
                })
            except (TypeError, ValueError):
                return labels["stale"]
            name = "move"
        if name in {"exchange", "shift_pick"}:
            if message is not None or not actor or not self.consume() or table.get("turn") != revision:
                return labels["stale"]
            try:
                tag, index = move
                move = gm.panel_command(key, "choice_card", {"tag": tag, "index": index, "hero": actor})
            except (TypeError, ValueError):
                return labels["stale"]
            name = "move"
        if name == "home_hide" and message is None:
            if not actor or table.get("created_at") != move[0] or table.get("turn") != revision:
                return labels["stale"]
            self.reply_prefix = f"/gm compose {self.callback}"
            return gm.lines["residence"]["hint"] + "\n" + labels["sheet_reply"]
        if name in {"home_move", "home_confirm", "home_cancel", "home_hide"}:
            if (message is not None and name != "home_hide") or not actor or not self.consume():
                return labels["stale"]
            if name == "home_cancel":
                return self.open_panel(gm, "residence", key, move, revision, actor)
            created, section, choice = move
            if table.get("created_at") != created or table.get("turn") != revision:
                return labels["stale"]
            try:
                move = gm.panel_command(key, "home_move", {
                    "hero": actor, "section": section, "choice": choice, "note": message,
                })
                message = None
            except ValueError:
                return labels["illegal"]
            name = "move"
        if leisure:
            if self.forum or not actor or revision is None:
                return labels["stale"]
            return self.leisure_panel(gm, key, actor, revision, name, move, message)
        if name == "bank_move":
            return self.bank_request(gm, key, actor, revision, move, message)
        if name in {"bank_confirm", "bank_cancel"}:
            if message is not None or not actor or not self.consume():
                return labels["stale"]
            if name == "bank_cancel":
                return self.open_panel(gm, "banking", key, 0, revision, actor)
            created, move = move
            if table.get("created_at") != created or table.get("turn") != revision:
                return labels["stale"]
            name = "move"
        if name in {"workshop_add", "workshop_make"}:
            state = json.loads(gm.actor_state(key, actor))
            if not actor or state.get("revision") != revision or "craft" not in state.get("actions", []):
                self.row(self.button("refresh", key), self.button("parties"))
                return labels["stale"]
            if name == "workshop_add" and self.forum and not self.forum.owner():
                return labels["stale"]
            if name == "workshop_add" and message is None:
                book = gm.lines["panel"]["workshop"]
                self.reply_prefix = f"/gm compose {self.callback}"
                return "\n".join([book["hint"], book["example"], labels["sheet_reply"]])
            if name == "workshop_make" and message is not None:
                return labels["stale"]
            try:
                move = gm.panel_command(key, name, {"hero": actor, "item": move, "recipe": message})
            except ValueError:
                return labels["illegal"]
            name, message = "move", None
        if name in {"clinic_back", "clinic_confirm"}:
            if message is not None or not actor or not self.consume():
                return labels["stale"]
            if name == "clinic_back":
                name, move = "clinic", ""
            else:
                move = self.confirm_treatment(gm, key, actor, revision, move)
                if not move:
                    self.row(self.button("refresh", key), self.button("parties"))
                    return labels["stale"]
                name = "move"
        if name == "topics" and self.forum and message is None:
            return self.forum.toggle(self, gm)
        if name == "builder":
            return WorldBuilder(self, gm).render(key, move, revision, message)
        if not self.forum and name in {"salt", "new_party", "resume_sheet"}:
            if seated := self._seated():
                self._leave(seated)
        if name == "salt" and message is None:
            for role in ("scout", "medic", "guard"):
                self.row(self.button("choose_role", key, role, caption=labels["role_" + role]))
            self.row(self.button("parties"))
            return labels["pick_role"]
        if name == "choose_role":
            if message is None:
                self.reply_prefix = f"/gm compose {self.callback}"
                self.row(self.button("parties"))
                return labels["pick_name"] + "\n" + labels["sheet_reply"]
            state = json.loads(gm.gm_start(key, message.strip(), move))
            if "error" in state:
                self.row(self.button("parties"))
                return labels[state["error"]]
            self.scene(key, state)
            return describe(state, key, labels, compact=True)
        if name in {"new_party", "ask", "table"}:
            return self._prompt(gm, name, key, revision, message, actor)
        if name in self.WARDROBE and revision is not None:
            return self.wardrobe_menu(gm, key, actor, revision, name, move, message)
        if name == "master":
            return game_master.render(self, gm, key, actor, revision, move, message)
        if name in game_diary.ACTIONS:
            return game_diary.render(self, gm, key, actor, revision, name, move, message)
        if name in game_market.ACTIONS:
            return game_market.render(self, gm, key, actor, revision, name, move, message)
        if name in game_handoff.ACTIONS:
            return game_handoff.render(self, gm, key, actor, revision, name, move, message)
        if name in game_feed.ACTIONS:
            return game_feed.render(self, gm, key, actor, revision, name, move, message)
        if name in game_membership.ACTIONS:
            return game_membership.render(self, gm, key, actor, revision, name, move, message)
        if name in game_broadcast.ACTIONS:
            return game_broadcast.render(self, gm, key, actor, revision, name, move, message)
        if name in game_decisions.ACTIONS:
            return game_decisions.render(self, gm, key, actor, revision, name, move, message)
        if name in game_court.ACTIONS:
            return game_court.render(self, gm, key, actor, revision, name, move, message)
        if name in game_visits.ACTIONS:
            return game_visits.render(self, gm, key, actor, revision, name, move, message)
        if name in game_words.ACTIONS:
            return game_words.render(self, gm, key, actor, revision, name, move, message)
        if name in game_timers.ACTIONS:
            return game_timers.render(self, gm, key, actor, revision, name, move, message)
        if name in self.HABIT_PANELS:
            return self.habit_panel(gm, key, actor, revision, name, move, message)
        if name == "mail_write":
            return self._write(gm, key, actor, revision, move, message)
        if message is not None:
            return labels["stale"]
        if name in {"portrait", "draw_portrait", "cancel_portrait"}:
            return portrait(self, gm, key, actor, revision, name, move)
        if name in self.PANELS and revision is not None:
            return self.open_panel(gm, name, key, move, revision, actor)
        if name == "sit":
            return self._seat(gm, key, revision)
        if name == "leave":
            self.row(self.button("parties"))
            return labels["left_table" if self._leave(key) else "stale"]
        if name == "scene_guide":
            self.row(self.button("refresh", key), self.button("parties"))
            return gm.scene_guide(key, self, actor, revision, move)
        if name == "table_request":
            verb, token = move
            result = gm.table_action(key, verb, token, labels, self, actor=actor)
            self.row(self.button("refresh", key), self.button("parties"))
            return result
        if name in {"add_hero", "resume_sheet"}:
            result = gm.sheet_action(key, "sheet", labels, self, revision=revision, adding=name == "add_hero")
            if not self.rows:
                self.row(self.button("parties"))
            return result
        if name == "sheet":
            verb, token, value = move
            return gm.sheet_action(key, verb, labels, self, token=token, value=value)
        if name == "parties":
            return self.parties(json.loads(gm.gm_list())["parties"], labels, move or 0)
        try:
            if name in {"enable_narration", "confirm_narration", "disable_narration", "cancel_narration"}:
                if self.forum and not self.forum.owner():
                    return labels["stale"]
                if name in {"cancel_narration", "confirm_narration"} and not self.consume():
                    return labels["stale"]
                state = json.loads(gm.actor_state(key, actor))
                if state.get("revision") != revision:
                    return labels["stale"]
                if name == "enable_narration":
                    self.row((*self.button("confirm_narration", key, "", revision), actor),
                             (*self.button("cancel_narration", key, "", revision, labels["btn_back"]), actor))
                    return labels["narration_consent"]
                if name == "cancel_narration":
                    self.scene(key, state)
                    return describe(state, key, labels, compact=True)
                on = name == "confirm_narration"
                gm.set_narration(key, revision, on)
                state = json.loads(gm.actor_state(key, actor))
                self.scene(key, state)
                return labels["narration_on" if on else "narration_off"]
            if name == "review_choice":
                state = json.loads(gm.actor_state(key, actor))
                if state.get("revision") != revision or move not in state.get("choices", []):
                    return labels["stale"]
                self.row((*self.button("choice", key, move, revision, labels["btn_choose"]), actor),
                         self.button("refresh", key, caption=labels["btn_back"]))
                return move
            if name == "theme_offer":
                if self.forum:
                    return labels["stale"]
                reply = gm.panel_action(key, revision, name, {"value":move[0], "yes":move[1], "hero":actor})
                state = json.loads(gm.actor_state(key, actor))
                if state.get("revision") != reply["revision"]:
                    return labels["stale"]
                self.scene(key, state)
                return reply["result"]
            if name in {"retry_narration", "rewrite_scene"}:
                if self.forum and not self.forum.owner():
                    return labels["stale"]
                if not self.consume():
                    return labels["stale"]
                retry = gm.reviews.rewrite if name == "rewrite_scene" else gm.retry_narration
                state = json.loads(retry(key, revision, preview=self.preview))
                if state.get("narration_error"):
                    self.row(self.button("refresh", key))
                    return labels[state["narration_error"]]
                state = active_scene(gm, key, state, actor=actor, shared=bool(self.forum))
            elif name == "choice":
                state = json.loads(gm.choose(key, move, revision, hero=actor, preview=self.preview))
                state = active_scene(gm, key, state, actor=actor, shared=bool(self.forum))
            elif name == "move":
                state = json.loads(gm._resolve_turn(key, move, revision, hero=actor, preview=self.preview))
                state = active_scene(gm, key, state, actor=actor, shared=bool(self.forum))
            elif name == "pass":
                reply = gm.panel_action(key, revision, "turn_pass", {"hero": actor})
                state = json.loads(gm.actor_state(key, actor if self.forum else ""))
                if state.get("revision") != reply["revision"]:
                    state = {"error": "stale"}
            else:
                if name == "select":
                    actor = move
                state = json.loads(gm.actor_state(key, actor) if actor else gm.gm_state(key))
                if name in {"select", "roster","people","person","map"} and state.get("revision") != revision:
                    state = {"error": "stale"}
                elif name in {"people","person","map"}:
                    return self.directory(gm,key,state,name,move,actor)
                elif name == "roster":
                    return self.roster(key, state, move)
                elif name == "select":
                    gm.focus_hero(
                        key, self.table_address()[0], self.user, actor, revision, shared=bool(self.forum)
                    )
                elif name == "refresh" and not actor:
                    state = self._focused(gm, key, state)
                elif not actor and name != "journal":
                    state = active_scene(gm, key, state)
        except ValueError as error:
            state = {"error": "save_busy" if str(error) == "save_busy" else "stale"}
        if "error" in state:
            self.row(self.button("refresh", key), self.button("parties"))
            return labels[state["error"]]
        if name == "journal" and state.get("mode") == "open":
            return journal(self, gm, key, state, move, revision, actor)
        if name == "mail":
            if revision is not None and revision != state.get("revision"):
                return labels["stale"]
            return self.mail(key, state, *(move or [0, 0]))
        if name == "move" and isinstance(move, str) and move.startswith("education ") and state.get("academy"):
            self.next_study(gm, key, state)
        self.scene(key, state)
        if name == "routine":
            return timetable(state, labels)
        if name == "inventory":
            items = [
                f"{item} × {count}" for item, count in state["bag"].items() if count
            ]
            return (
                labels["btn_inventory"]
                + " · "
                + state["name"]
                + "\n"
                + ("\n".join(items) or "—")
            )
        if name == "journal":
            lines = [h.get("text") or h["action"] for h in state["history"][-6:]]
            return (
                labels["btn_journal"]
                + " · "
                + state["name"]
                + "\n"
                + ("\n\n".join(lines) or "—")
            )
        return describe(state, key, labels, compact=True)
