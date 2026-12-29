"""Campaign endpoints shared with the desktop and authenticated Mini App."""

import json
import uuid
from functools import wraps

from ely.core.personal import owner_chat_id
from ely.core.scope import current_role, current_scope
from ely.telegram_receipt import acknowledged


def _game_errors(fn):
    @wraps(fn)
    def localized(self, data):
        try:
            result = fn(self, data)
        except ValueError as exc:
            if str(exc) not in ("save_busy", "scene_busy"):
                raise
            raise ValueError(self._gm().lines["save_errors"][str(exc)]) from exc
        if isinstance(result, dict) and result.get("error") == "save_busy":
            raise ValueError(self._gm().lines["save_errors"]["save_busy"])
        return result

    return localized


class GameMixin:
    def _gm(self):
        entry = self.app.registry.plugins.get("gm")
        if not entry or not entry.instance:
            raise ValueError("GM is not installed")
        return entry.instance

    def game_parties(self):
        entry = self.app.registry.plugins.get("gm")
        if not entry or entry.instance is None:
            return {"parties": []}
        gm = entry.instance
        return {
            **json.loads(gm.gm_list()),
            "themes": gm.panel_themes(),
            "setup": gm.panel_setup(),
        }

    games = game_parties

    @_game_errors
    def gm_start(self, data):
        key = data.get("campaign") or data.get("party") or uuid.uuid4().hex[:12]
        if isinstance(key, str):
            key = key.strip()
        conduct = data.get("conduct", "")
        result = self._gm().create_world(
            key,
            data.get("world", ""),
            data.get("story") or data.get("plot") or data.get("premise", ""),
            data.get("hero") or data.get("name", ""),
            data.get("tone", ""),
            title=data.get("title", ""),
            style=data.get("style", ""),
            era=data.get("era", ""),
            freeplay=data.get("freeplay", True),
            objective=data.get("objective", ""),
            map_free=data.get("map_free", True),
            conduct=conduct if not isinstance(conduct, list) else "",
            setup={
                "people": data.get("people", "none"),
                "model_cast": data.get("model_cast", False),
                "themes": data.get("themes", []),
                "facts": data.get("facts", []),
                "conduct": conduct if isinstance(conduct, list) else [],
            },
        )
        state = json.loads(result)
        if "error" in state:
            raise ValueError(state["error"])
        return {"party": key, "result": state["world"], **state}

    def game_state(self, key, hero_name="", **options):
        state = json.loads(self._gm().actor_state(key, hero_name))
        if "error" in state:
            return state
        hero = state
        things = state.get("things", {})
        items = []
        for name, count in hero["bag"].items():
            if not count:
                continue
            item = things.get(name, {})
            info = self._gm().item_info(state, name)
            if not item.get("slot") or info.get("sell_label"):
                items.append({"name": name, "count": count, **info})
        extra = (
            self._gm().panel_view(state, hero) if state.get("mode") == "open" else {}
        )
        if state.get("mode") == "open":
            extra["assistant"] = self._gm().assistant_card(key, state)
            extra["snapshots"] = self._gm().snapshots(key, state["revision"])
            extra["journal_archive"] = self._gm().journal_archived(key)
            extra["can_undo"] = bool(extra["snapshots"])
            extra["party_life"]["can_undo"] = extra["can_undo"]
            extra.update(self._gm().panel_offers(state, include_calendar=True))
        cards = extra.pop("hero_details", {})
        if state.get("mode") == "open" and not state.get("awaiting_hero"):
            album = self._gm().album_view(key)
            if album is not None:
                extra["album"] = album
                portrait = next((f["url"] for f in album["frames"] if f["who"] == hero["name"]), "")
                if portrait:
                    cards["portrait"] = portrait
        return {
            **state,
            "party": key,
            "title": state.get("title") or state.get("world", key),
            "hero": {
                "name": hero["name"],
                "role": hero["role"],
                "hp": hero["hp"],
                "hp_max": hero["max_hp"],
                "money": str(hero["coins"]),
                "items": items,
                **cards,
                "scales": hero.get("scales", {}),
                "skills": hero.get("levels", {}),
                "mana": hero.get("mana", 0),
                "mana_max": hero.get("mana_max", 0),
                "wardrobe": self._gm().wardrobe_view(state),
                "look": hero.get("look", ""),
            },
            "episode": state.get("scene"),
            "at_table": not state["ended"],
            "people":{"npcs":[],"near_count":0},
            "place":{"name":state.get("location",""),"ways":[],"known":[],"leave_ok":False},
            **extra,
            "time": f"{state['hour'] // 24 + 1} · {state['hour'] % 24:02}:{state.get('minute', 0):02}",
            "scene": state.get("premise", ""),
            "combat": bool(state.get("enemy") or state.get("initiative")),
        }

    def game_journal(self, key, before, revision):
        def number(value):
            raw = str(value)
            if len(raw) > 19 or not raw.isascii() or not raw.isdecimal():
                raise ValueError("invalid journal cursor")
            return int(raw)

        return self._gm().journal_page(key, number(before), number(revision))

    def game_history(self, key, after=0, limit=40):
        state = json.loads(self._gm().actor_state(key, ""))
        if "error" in state:
            return state
        if state.get("mode") == "open":
            state["history"] = self._gm().panel_history(state)
        return {
            **self._gm().panel_offers(state, include_calendar=True),
            **self.recent_moves(state, after, limit),
        }

    @staticmethod
    def recent_moves(state, after=0, limit=12):
        """Project the chat from the selected sheet without fetching another hero."""
        rows = []
        if not after:
            rows.append(
                {
                    "role": "gm",
                    "text": state.get("premise") or " ".join(state["dialogue"]),
                }
            )
        first = state["revision"] - len(state["history"]) + 1
        for index, x in enumerate(state["history"], first):
            if x.get("turn", index) > after and (x["action"] != "gm_note" or "minute" in x):
                if not x.get("caption"):
                    rows.append({"role": "player", "text": x["action"]})
                rows.append({"role": "gm", "text": x.get("text") or " ".join(x.get("events", []))})
        if rows and state.get("choices") and state.get("narration") and not state["ended"]:
            rows[-1]["choices"] = state["choices"]
        return {
            "messages": rows[-limit:],
            "last_id": state["revision"],
            "busy": False,
        }

    def _mirror_target(self):
        entry = self.app.registry.plugins.get("telegram")
        if getattr(self, "role", None) != "admin" or not entry or not entry.instance:
            raise ValueError("Telegram is unavailable here")
        telegram = entry.instance
        try:
            chat = telegram.destination()
            if chat != owner_chat_id(telegram) or current_scope() not in ("default", f"telegram:{chat}"):
                raise PermissionError
            return telegram, chat
        except PermissionError as exc:
            raise ValueError("Telegram is not configured") from exc

    def _turn_delivery(self, key):
        """Bind optional Telegram delivery before entering the game engine."""
        sender = destination = None
        if current_role() == "admin":
            try:
                channel, destination = self._mirror_target()
                sender = channel.bot
            except (ValueError, RuntimeError, OSError):
                pass

        def finish(result):
            if "error" in result:
                raise ValueError(result["error"])
            if result.get("narration_error") == "stale":
                return result
            if not result.get("mirror_tg") or current_role() != "admin":
                return result
            if sender is None:
                result["delivery_error"] = "telegram"
                return result
            try:
                state = self._gm()._read(key)
                if (
                    not state or not state.get("mirror_tg")
                    or state["turn"] != result["revision"]
                    or state["created_at"] != result["created_at"]
                ):
                    raise ValueError("Campaign changed during delivery")
                channel, chat = self._mirror_target()
                if chat != destination or channel.bot is not sender:
                    raise ValueError("Telegram destination changed")
                receipt = sender.send(chat, result.get("narration") or result["last"])
                if not acknowledged(receipt, chat):
                    result["delivery_error"] = "telegram"
            except Exception:
                # The move has already committed. Never ask the player to replay it.
                result["delivery_error"] = "telegram"
            return result

        return finish

    @_game_errors
    def game_act(self, data):
        return self._act(data, self._turn_delivery(data.get("party", "")))

    def _act(self, data, finish):
        key = data.get("party", "")
        action = data.get("action") or data.get("text") or data.get("act", "")
        if not isinstance(action, str) or not action.strip():
            raise ValueError("Empty action")
        revision = data.get("revision")
        if data.get("action") in ("table_ask", "table_propose", "table_accept", "table_cancel"):
            return self._gm().assistant_action(key, data)
        if action in {"retry_narration", "rewrite_scene"}:
            gm = self._gm()
            run = gm.retry_narration if action == "retry_narration" else gm.reviews.rewrite
            result = json.loads(run(key, revision))
            failure = result.get("error") or result.get("narration_error")
            if failure:
                raise ValueError(failure)
            return result
        if action in {"clinic", "clinic_wait"}:
            hero = data.get("hero")
            if type(revision) is not int or not isinstance(hero, str) or not hero:
                raise ValueError("missing revision or hero")
            if action == "clinic_wait" or "quote" in data:
                command = action if action == "clinic_wait" else data.get("what")
                if action == "clinic" and command == "clinic_wait":
                    raise ValueError("invalid treatment")
                return finish(json.loads(self._gm()._resolve_turn(
                    key, command, revision, hero=hero, clinic_quote=data.get("quote") or ""
                )))
        if action.split(maxsplit=1)[0] == "pet" and (revision is None or not data.get("hero")):
            raise ValueError("missing revision or hero")
        if action.split(maxsplit=1)[0] == "sell":
            raise ValueError("select an appraised item")
        if revision is None:
            revision = self.game_state(key).get("revision")
        if type(revision) is not int:
            raise ValueError("invalid revision")
        if action in {"keyart", "keyart_draw", "portrait", "scene_frame"}:
            return self._gm().album_action(key, action, revision, data.get("hero", ""))
        if action == "narration":
            return self._gm().set_narration(key, data.get("revision"), data.get("enabled"))
        if action == "cheat":
            code = data.get("key")
            if not isinstance(code, str):
                raise ValueError("invalid shortcut")
            verb, sep, value = code.partition(":")
            if not (code == "outfits.seed" or sep and verb in {"outfits.wear", "outfits.save"}):
                raise ValueError("unknown shortcut")
            data = {**data, "op": verb.split(".")[1], "value": value}
            action = "wardrobe"
        if action == "diagnostic":
            state = self.game_state(key, data.get("hero", ""))
            if "error" in state or state.get("mode") != "open":
                raise ValueError("invalid campaign")
            choice = {
                "time": state["simulation"],
                "story": state["chronicle"],
                "systems": state["systems"],
            }.get(data.get("key"))
            if choice is None:
                raise ValueError("unknown report")
            return {"result": json.dumps(choice, ensure_ascii=False, indent=2)}
        if action in ("turn_undo", "turn_rewrite"):
            replacement = data.get("text") if action == "turn_rewrite" else None
            if action == "turn_rewrite" and not replacement:
                raise ValueError("replacement required")
            return json.loads(
                self._gm().rewind(
                    key, revision, replacement, steps=data.get("steps", 1)
                )
            )
        if action in {"wear", "unwear", "use"}:
            gm = self._gm()
            with gm.db.transaction():
                focused = self.game_state(key, data.get("hero", ""))
                if focused.get("revision") != revision:
                    raise ValueError("stale")
                if focused.get("combat") and focused["whose_turn"] != focused["hero"]["name"]:
                    raise ValueError("not this hero's turn")
                args = (key, focused["hero"]["name"], data.get("item", ""))
                result = (
                    gm.gm_use(*args)
                    if action == "use"
                    else gm.gm_wear(*args, on=action == "wear")
                )
                return json.loads(result)
        if action == "choice_card" and str(data.get("tag", "")).startswith(("exchange-", "job-", "study-", "shift-", "calendar-")) and (
            data.get("revision") is None or not data.get("hero")
        ):
            raise ValueError("missing revision or hero")
        if action in {"home_move", "broadcast_move", "social_move", "handoff_move", "sell_item", "membership_move", "crisis_move", "bank_move", "workshop_add", "workshop_make", "leisure"} and (
            data.get("revision") is None or not data.get("hero")
        ):
            raise ValueError("missing revision or hero")
        if action in {"home_move", "broadcast_move", "social_move", "handoff_move", "sell_item", "membership_move", "crisis_move", "bank_move", "shop_buy", "choice_card", "clinic", "pay_debt", "workshop_add", "workshop_make"}:
            action = self._gm().panel_command(key, action, data)
        elif action == "phone_send":
            target = data.get("name")
            msg = data.get("text")
            if not isinstance(target, str) or "|" in target or not isinstance(msg, str):
                raise ValueError("invalid message")
            action = f"message {target}|{msg}"
        elif action in {"job_quit", "job_shift"}:
            action = self._gm().panel_command(key, action, data)
        elif action == "sleep":
            action = "rest " + str(data.get("hours", 8))
        elif action == "wait" and "minutes" in data:
            minutes = str(data["minutes"])
            if (
                not minutes.isascii()
                or not minutes.isdigit()
                or not 1 <= int(minutes) <= 1440
            ):
                raise ValueError("invalid duration")
            action = f"wait {minutes}m"
        elif action == "move":
            action = "travel " + str(data.get("place", ""))
        elif action == "explore":
            action = "try " + str(data.get("goal", "explore"))
        elif (
            action
            in {
                "edit",
                "mirror",
                "seat",
                "stand",
                "alarm",
                "trigger_remove",
                "party_mode",
                "system_toggle",
                "party_rename",
                "clue_confirm",
                "clue_refute",
            }
            or action.startswith("canon_")
            or action in self._gm().panel_controls()
        ):
            if action == "mirror" and data.get("on"):
                self._mirror_target()
            return self._gm().panel_action(key, revision, action, data)

        result = json.loads(
            self._gm()._resolve_turn(key, action, revision, hero=data.get("hero", ""))
        )
        return finish(result)

    @_game_errors
    def game_say(self, data):
        if "move_id" not in data:
            return self._say(data)
        if not isinstance(data.get("text"), str) or not data["text"].strip():
            raise ValueError("empty move")
        with self._gm().submitting(
            data.get("party"), data["move_id"], data.get("created"), data.get("revision")
        ):
            return self._say(data)

    def _say(self, data):
        key = data.get("party", "")
        finish = self._turn_delivery(key)
        message = data.get("text")
        if not isinstance(message, str) or not message.strip():
            return self._act(data, finish)
        gm = self._gm()
        hero = data.get("hero", "")
        state = json.loads(gm.actor_state(key, hero))
        if "error" in state:
            raise ValueError(state["error"])
        if data.get("action") == "choice" or message in state.get("choices", ()):
            return finish(json.loads(
                gm.choose(key, message, data.get("revision"), hero=hero)
            ))
        if state.get("mode") == "open" and gm.local_command(state, message):
            return finish(json.loads(
                gm.play(key, message, data.get("revision", state["revision"]), hero=hero)
            ))
        if (
            state.get("mode") == "open"
            and state.get("play_mode") != "narrated"
            and message.strip().partition(" ")[0] not in state["actions"]
        ):
            if state.get("initiative") or "death_save" in state["actions"]:
                return finish(json.loads(gm.play(
                    key, message, data.get("revision", state["revision"]), hero=hero
                )))
            if state.get("ward") or state["custody"]:
                raise ValueError("illegal")
            return self._act({**data, "text": "try " + message}, finish)
        if state.get("play_mode") != "narrated" or message.strip().partition(" ")[
            0
        ] in state.get("actions", []):
            return self._act(data, finish)
        result = json.loads(
            gm.play(key, message, data.get("revision", state["revision"]), hero=hero)
        )
        return finish(result)
