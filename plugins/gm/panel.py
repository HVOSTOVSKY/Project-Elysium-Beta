"""Validated actions for the native character sheet and campaign controls."""

import json
import re
from datetime import datetime, timedelta

from . import (
    appearance,
    bank,
    barter,
    character,
    daily,
    dates,
    display,
    economy,
    guidance,
    hero_habits,
    household,
    housing,
    investigation,
    kinship,
    leisure,
    market,
    pets,
    proficiencies,
    retrofit,
    school_board,
    social_graph,
    story_setup,
    surnames,
    topic,
    visits,
    workshop,
)
from .battle import affordable
from .campaigns import Party
from .saving import saving
from .table import name, person, record, require, set_condition


def number(value, low=0, high=100):
    if isinstance(value, str) and re.fullmatch(r"-?\d{1,10}", value):
        value = int(value)
    require(
        type(value) in (float, int) and low <= value <= high and int(value) == value
    )
    return int(value)


def details(state, hero, lines):
    needs = daily.needs(hero)
    info = character.describe(state, hero, lines)
    cards = display.cards(state, hero, lines["panel"])
    from . import effects

    cards["hero_details"].update(info["hero_details"])
    statuses = list(effects.lines(hero, state["simulation"]["minutes"], lines["effects"]))
    cards["hero_details"]["effect_lines"] = statuses
    cards["hero_details"]["state"].extend(statuses)
    return {
        "heroes": [
            {"name": h["name"], "hp": h["hp"]}
            for h in [state, *state.get("heroes", {}).values()]
        ],
        "party_life": info["party_life"],
        "lore": daily.lore(state),
        "clue_links": investigation.links(Party(state)),
        "diagnostics": guidance.diagnostics(state),
        **cards,
        "fitness": hero.get("fitness", 0),
        "spells": hero.get("spells", {}),
        "fight": [
            {"label": f"✦ {spell} → {n} · {hero['spells'][spell]['cost']} MP", "text": f"cast {spell}|{n}"}
            for n in state.get("initiative", [])
            if "cast" in state["actions"] and n in state["enemies"]
            if "|" not in n
            for spell in affordable(hero)[:8]
        ] + [
            {"label": f"⚔ {n} · {state['enemies'][n]['hp']} HP", "text": "attack " + n}
            for n in state.get("initiative", [])
            if "attack" in state["actions"] and n in state["enemies"]
        ]
        + [
            {"label": lines["move_" + v], "text": v}
            for v in ("retreat", "counter")
            if v in state["actions"]
        ],
        "at_table": state.get("at_table", True) and not state["ended"],
        "mirror_tg": bool(state.get("mirror_tg")),
        "systems": [
            {
                "title": lines["panel"]["title"],
                "items": [
                    {
                        "name": key,
                        "label": lines["systems"][key],
                        "on": daily.enabled(state, key),
                        "locked": False,
                    }
                    for key in daily.SYSTEMS
                ],
            }
        ],
        "edit": {
            **info["edit"],
            "money": str(hero["coins"]),
            "need_names": list(needs),
            "history_analysis": guidance.analysis(state, lines["recovery"], hero),
            "mana": hero.get("mana", 0),
            "mana_max": hero.get("mana_max", 0),
        },
    }


def canon(s, action, data):
    key = number(data.get("id"), 1, 10**9)
    notes = daily.migrate_notes(s)
    row = next((row for row in notes if row["id"] == key), None)
    require(row is not None)
    if action == "canon_remove":
        notes.remove(row)
    elif action == "canon_pin":
        row.update(pinned=True, status="confirmed")
    else:
        statuses = {
            "canon_confirm": "confirmed",
            "canon_reopen": "preliminary",
            "canon_dispute": "disputed",
            "canon_cancel": "cancelled",
        }
        require(action in statuses)
        row.update(status=statuses[action], pinned=False)
    return {"result": action, "id": key}


def habit_labels(lines):
    from .hero_habits import TIMES

    return dict(zip(TIMES, lines["recovery"]["times"], strict=True))


def edit(s, data, lines):
    hero = person(s, data.get("hero", ""))
    op = data.get("op")
    raw = data.get("value")
    labels = lines["changes"]
    detail = []
    if op == "contacts":
        result = social_graph.change(Party(s), hero["name"], data)
        return {"result": lines["knowledge"]["contacts"]["title"] + " · " + result, "hero": hero["name"]}
    if op == "surname":
        return surnames.choose(s, hero, raw, lines["surname"])
    if op == "home_warmth":
        require(raw in ("warm", "cold"))
        require(household.warmth(Party(s), 10 if raw == "warm" else -10, manual=True))
        s["household"]["kept"] = True
        return {"result": lines["household"]["title"] + " · " + str(s["household"]["warmth"]), "hero": hero["name"]}
    if op == "tradition":
        require(data.get("kind") in ("add", "remove"))
        household.tradition(s, name(raw, 100), remove=data["kind"] == "remove")
        return {"result": lines["household"]["ritual"] + " · " + raw, "hero": hero["name"]}
    if op == "family_adjust":
        who = data.get("name")
        require(isinstance(who, str) and who in hero.get("kinship", {}))
        require(raw in ("warmth", "tension"))
        row = hero["kinship"][who]
        row[raw] = min(100, row[raw] + 10)
        return {"result": f'{who} · {lines["kinship"][raw]} {row[raw]}', "hero": hero["name"]}
    if op == "kinship":
        who = data.get("name")
        basis = data.get("kind", "")
        require(isinstance(raw, str) and isinstance(basis, str))
        require(raw == "remove" or raw in kinship.ROLES)
        require(not basis or basis in kinship.BASIS)
        if basis == "adoptive":
            raw = kinship.ADOPTION.get(raw, raw)
        kinship.link(s, hero, who, raw, basis, mutual=data.get("mutual", True))
        return {"result": " · ".join([lines["kinship"]["title"], hero["name"], who]), "hero": hero["name"]}
    if op in ("diary_start", "diary_write", "diary_clear"):
        from . import hero_diary

        message = hero_diary.edit(s, hero, op, data, lines["diary"])
        return {"result": hero["name"] + " · " + message, "hero": hero["name"]}
    if op == "medium":
        from . import mailbox

        require(not s.get("initiative") and not s.get("awaiting_hero"))
        require(raw == "auto" or (isinstance(raw, str) and raw in mailbox.CHANNELS))
        if raw == "auto":
            s.pop("mail_medium", None)
        else:
            s["mail_medium"] = raw
        return {"result": raw}
    if op in ("story_goal", "story_mode"):
        from . import storyline

        require(not s.get("initiative") and not s.get("awaiting_hero"))
        if op == "story_mode":
            storyline.configure(s, raw)
        else:
            storyline.configure(s, False, name(raw, 1600))
        return {"result": s["objective"] or op, "freeplay": s["freeplay"]}
    if op in ("map_place","map_free"):
        from . import atlas

        return {"result":atlas.edit(s,data),"hero":hero["name"]}
    if op == "npc_plan":
        from . import npc_projects

        who = name(data.get("name", ""))
        message = npc_projects.change(Party(s), who, name(raw, 590))
        return {"result": message, "hero": hero["name"]}
    if op == "npc_schedule":
        from . import routines

        require(daily.enabled(s, "routine") and not s.get("initiative"))
        who = name(data.get("name", ""))
        npc = s["npcs"].get(who)
        require(npc and not npc.get("dead"))
        routines.assign(s, who, npc, name(raw, 500))
        daily.routines(s, Party(s).total())
        return {"result": f"{who} · {npc['location']}", "hero": hero["name"]}
    if op == "money":
        require(not barter.active(s))
        delta = data.get("delta")
        if delta is not None:
            raw = hero["coins"] + number(delta, -(10**9), 10**9)
        hero["coins"] = number(raw, 0, 10**9)
        detail = [str(hero["coins"])]
    elif op in ("hp", "mana"):
        maximum = "max_hp" if op == "hp" else "mana_max"
        if "max" in data:
            hero[maximum] = number(data["max"], int(op == "hp"), 100000)
        require(not hero.get("dead"))
        hero[op] = number(raw, 0, hero.get(maximum, 0))
        detail = [f"{hero[op]}/{hero.get(maximum, 0)}"]
    elif op in ("skill", "scale", "need"):
        key = name(data.get("name", ""))
        if op == "skill":
            skills = s.get("skills", {})
            canonical, _ = proficiencies.lookup(skills, key)
            for old in list(hero.get("levels", {})):
                if proficiencies.lookup(skills, old)[0] == canonical:
                    key = old
                    break
        target = {"skill": "levels", "scale": "scales", "need": "needs"}[op]
        if op == "need":
            require(key in daily.NEEDS)
            daily.set_need(hero, key, number(raw))
            detail = [lines["need_labels"].get(key, key), str(hero["needs"][key])]
        else:
            hero.setdefault(target, {})[key] = number(raw)
            detail = [key, str(hero[target][key])]
    elif op == "place":
        where = name(data.get("name", ""))
        require(not s.get("ward") and not s["custody"] and not s.get("initiative"))
        detail = [where]
        s["location"] = where
        if where not in s["places"]:
            s["places"].append(where)
    elif op == "body":
        key = name(data.get("key", ""))
        value = name(raw, 300) if raw else ""
        set_condition(hero, key, "" if value == "-" else value, now=Party(s).total())
    elif op == "time":
        party = Party(s)
        previous = party.total()
        if "back" in data:
            total = party.total() - number(data["back"], 1, 1440)
            require(total >= 0)
            s["hour"], s["minute"] = divmod(total, 60)
        else:
            try:
                when = datetime.strptime(name(raw), "%d.%m.%Y, %H:%M")
                start = when.date() - timedelta(days=party.day - 1)
            except OverflowError as error:
                raise ValueError("invalid date") from error
            dates.set_in(
                party.world(), {"старт": start.timetuple().tm_yday, "год": start.year}
            )
            s["hour"] = (party.day - 1) * 24 + when.hour
            s["minute"] = when.minute
        # Moving the clock back corrects the time without replaying elapsed events.
        if party.total() < previous:
            for row in s.get("visits", ()):
                if "closed" not in row:
                    row["start"] = max(0, row["start"] + party.total() - previous)
                    row["end"] += party.total() - previous
        detail.extend(pets.tick(party, previous, lines["companion"]))
        detail.extend(visits.expire(party, lines["visits"]))
        daily.routines(s, party.total())
    elif op == "habit_reset":
        require(not s.get("initiative") and hero.get("habit_progress"))
        hero.pop("habit_progress")
        return {"result": hero["name"] + " · " + lines["practice"]["cleared"], "hero": hero["name"]}
    elif op == "habit_template":
        require(not s.get("initiative"))
        choices = hero_habits.available(hero, Party(s).era(), lines["routines"])
        wanted = data.get("template")
        require(isinstance(wanted, str) and choices and (wanted == "all" or wanted in choices))
        selected = choices if wanted == "all" else {wanted: choices[wanted]}
        rows = hero.setdefault("habits", [])
        require(len(rows) + len(selected) <= hero_habits.LIMIT)
        for key, (when, what) in selected.items():
            rows.append({
                "index": len(rows), "on": True, "source": "base", "template": key,
                "when": when, "what": name(what, 240),
            })
        if wanted == "all":
            op, detail = "pack", [str(len(selected))]
        else:
            op, detail = "added", [habit_labels(lines)[when], what]
    elif op == "habit":
        op, habit = character.edit_habit(hero, data, number, lines["routines"])
        when = habit["when"]
        detail = [habit_labels(lines).get(when, when), hero_habits.describe(habit, lines["routines"])]
    else:
        if op == "nails" and data.get("field") == "покрытие":
            keys = {v: k for k, v in lines["master"]["finish"].items()}
            data = dict(data, value=keys.get(data.get("value"), data.get("value")))
        character.change(s, hero, data, number)
        if op in ("identity", "sex") and " " in hero["name"]:
            surnames.rename(s, hero, surnames.name_parts(s, hero["name"])[1])
        if op in ("item", "stash", "npc", "npcwants", "npccard", "birthday", "romance"):
            detail = [name(data["name"])]
    result = " · ".join([hero["name"], labels[op], *detail])
    return {"result": result, "hero": hero["name"]}


def duration(s, data):
    if data.get("op") != "time" or "back" in data:
        return None
    raw = name(data.get("value", ""))
    if relative := re.fullmatch(r"\+(\d+) (мин|ч|день|неделя)", raw):
        return (
            number(relative[1], 1, 10080)
            * {"мин": 1, "ч": 60, "день": 1440, "неделя": 10080}[relative[2]]
        )
    if moment := re.fullmatch(r"(завтра )?([01]?\d|2[0-3]):([0-5]\d)", raw):
        delta = 60 * int(moment[2]) + int(moment[3]) - Party(s).total() % 1440
        return delta + 1440 if moment[1] or delta <= 0 else delta
    return None


class Panel:
    @staticmethod
    def habit_triggers():
        from .hero_habits import TIMES

        return TIMES

    def habit_learning(self, hero):
        from .habit_learning import review

        return review(hero, self.lines)

    def habit_options(self, state):
        choices = hero_habits.available(state, Party(state).era(), self.lines["routines"])
        return choices, max(0, hero_habits.LIMIT - len(state.get("habits", [])))

    def wardrobe_view(self, state):
        from . import seasonal, wardrobe

        card = wardrobe.view(state, state, self.lines["wardrobe"])
        card["weather"] = seasonal.report(state, state, self.lines["seasonal"], self.lines["panel"]["weather"])
        return card

    def panel_themes(self):
        groups = guidance.story_setup.themes(self.lines["topics"])
        for group in groups:
            group["title"] = self.lines["topic_groups"][group["title"]]
        return groups

    def panel_setup(self):
        master = self.lines["master"]
        return {
            **self.lines["setup"],
            **guidance.story_controls(master),
            "eras": master["eras"],
            "exclusive": [list(group) for group in story_setup.EXCLUSIVE],
        }

    def panel_history(self, state):
        """Format table actions with the same captions as the character sheet."""
        from .timeline import public_event

        labels = self.lines["panel"]["timeline"]
        return [public_event(row, labels) for row in state["history"]]

    def panel_view(self, state, hero):
        from . import atlas, meetings, npc_cards, promises, seasonal

        cards = details(state, hero, self.lines)
        if state.get("harvest_line"):
            cards["hero_details"]["state"].append(state["harvest_line"])
        if state.get("household_line"):
            cards["hero_details"]["state"].append(state["household_line"])
        if state.get("kinship_line"):
            cards["hero_details"]["state"].append(state["kinship_line"])
        if state.get("reputation_line"):
            cards["hero_details"]["state"].append(state["reputation_line"])
        if state.get("neighborhood_line"):
            cards["hero_details"]["state"].append(state["neighborhood_line"])
        if state.get("pet_line") and hero["name"] == state["name"]:
            cards["hero_details"]["state"].append(state["pet_line"])
            if "pet" in state["actions"] and not state.get("scene_retry"):
                for action in ("feed", "play"):
                    title = self.lines["companion"][action]
                    cards["quick_moves"].append({
                        "text": "pet " + action,
                        "label": f"{title} · {hero['pet']['name']}",
                    })
        cards["hero_details"]["state"].extend(promises.sheet(state["simulation"], hero["name"], self.lines))
        if not state.get("initiative") and not state["ended"]:
            cards["season_control"] = seasonal.control(Party(state), self.lines["seasonal"])
        cards["leisure"] = leisure.card(state, hero, self.lines["leisure"], state["turn"])
        cards["banking"] = bank.card(Party(state), self.lines)
        cards["residence"] = housing.card(Party(state), self.lines)
        for item in cards["party_life"]["themes"]:
            item["label"] = self.lines["topics"][item["key"]]
        for field in cards["hero_details"]["needs"]:
            field["label"] = self.lines["need_labels"].get(field["name"], field["name"])
        cards["phone"] = state["phone"]
        cards["people"]=npc_cards.people(state,self.lines)
        cards["place"]=atlas.describe(state,self.lines)
        edit=cards["edit"]
        if state.get("surname_card"):
            edit["surname"] = state["surname_card"]
            edit["given_name"], edit["family_name"] = surnames.name_parts(state, hero["name"])
            if edit["surname"]["line"]:
                cards["hero_details"]["state"].append(edit["surname"]["line"])
        edit["household"] = {**self.lines["household"], "items": state.get("household", {}).get("rituals", [])}
        if edit.get("npcs"):
            edit["kinship"] = kinship.editor(hero, self.lines["kinship"])
            if daily.enabled(state, "reputation") and len(state["npcs"]) > 1:
                edit["contacts"] = social_graph.editor(state, hero["name"], self.lines["knowledge"])
        times = habit_labels(self.lines)
        edit["habit_triggers"] = [{"value": k, "label": v} for k, v in times.items()]
        edit["habits"] = [
            dict(h, when_label=times.get(h["when"], h["when"]), what=hero_habits.describe(h, self.lines["routines"]))
            for h in edit["habits"]
        ]
        options, free = self.habit_options(hero)
        if not free:
            edit["habit_triggers"] = []
        edit["master_labels"] = self.lines["master_labels"]
        edit["habit_learning"] = self.habit_learning(hero)
        edit["habit_slots"] = free
        edit["habit_templates"] = [
            {"key": key, "when": times[when], "what": what}
            for key, (when, what) in options.items()
        ]
        if hint := meetings.address_hint(state, self.lines["meetings"]):
            edit["address_hint"] = hint
        edit["field_labels"] = npc_cards.field_labels(self.lines)
        edit["locations"]=atlas.editor(state)
        if not state.get("initiative") and not state["ended"]:
            if "finish" in state["actions"]:
                edit["story_labels"] = self.lines["story_labels"]
            edit.update(map_label=self.lines["map_label"],travel_label=self.lines["travel_label"])
        if "schedule" in state["actions"]:
            edit["schedule_label"]=self.lines["move_schedule"]
        if "plan" in state["actions"]:
            edit["plan_label"]=self.lines["plan_label"]
        if "death_save" in state["actions"]:
            cards["quick_moves"].append(
                {"label": self.lines["move_death_save"], "text": "death_save"}
            )
        return cards

    PARTY = {"hero_add", "enemy_add", "combat_start", "turn_pass", "combat_stop"}

    def panel_controls(self):
        return guidance.ACTIONS | {"season_set", "leisure", "npc_generate", "body_art", "fix", "launder", "wardrobe"} | self.PARTY

    def _party_action(self, key, state, action, data, source):
        from .actors import active

        if action in {"turn_pass", "combat_stop"}:
            require(state.get("initiative"))
            require(data.get("hero", "") in ("", active(state)))
            change = self.gm_turn if action == "turn_pass" else self.gm_combat_end
            result = change(key, _expected_world=source)
        else:
            require(not state.get("initiative"))
            if action == "hero_add":
                who = name(data.get("name"), 40)
                result = self._join(
                    key, data.get("player") or who, who, data.get("role", ""),
                    data.get("strong", ""), data.get("weak", ""), data.get("backstory", ""),
                    number(data.get("hp", 10), 4, 30), group=True, _expected_world=source,
                )
            elif action == "enemy_add":
                result = self.gm_enemy(
                    key, name(data.get("name")), number(data.get("hp", 6), 1, 500),
                    number(data.get("defence", 11), 1, 50), name(data.get("damage", "d6"), 24),
                    _expected_world=source,
                )
            else:
                require(action == "combat_start")
                result = self._start_order(key, data.get("order"), _expected_world=source)
        reply = json.loads(result)
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply

    @record
    def _start_order(self, state, order):
        from . import initiative

        require(isinstance(order, list) and 1 <= len(order) <= 100)
        initiative.start(state, [name(n) for n in order])
        return state["initiative"]

    def job_board(self, state):
        require("jobhunt" in state["actions"])
        return market.work_card(Party(state), self.lines["finance"])

    def education_board(self, state):
        require("education" in state["actions"])
        return school_board.card(Party(state), self.lines["education"])

    def panel_offers(self, state, *, include_calendar=False):
        if barter.active(state):
            offers = barter.offers(state, self.lines["panel"])
        else:
            offers = market.offers(state, self.lines["finance"])
        if (
            state.get("study_card") == [state["turn"], state["name"]]
            and "education" in state.get("actions", ())
            and not state.get("scene_retry") and not state.get("pending_scene")
        ):
            offers["choice_card"] = self.education_board(state)
        if state.get("shift_card") and "choice_card" not in offers:
            offers["choice_card"] = state["shift_card"]
        if include_calendar and state.get("calendar_card"):
            offers.setdefault("choice_card", state["calendar_card"])
        if "theme_offer" in state:
            offers["theme_offer"] = state["theme_offer"]
        if "shop_card" in offers:
            labels = self.lines["panel"]
            if not offers["shop_card"]["goods"]:
                offers["shop_card"]["empty_label"] = self.lines["scene_items"]["empty"]
            offers["shop_card"]["funds_label"] = economy.label(state, labels["funds"])
            if not state.get("stores"):
                offers["shop_card"]["item_labels"] = labels["goods"]
        return offers

    def panel_command(self, key, action, data):
        s = self._read(key)
        require(s and s.get("mode") == "open")
        from .actors import active, select

        hero = data.get("hero", "")
        select(s, active(s) if hero == "" else hero)
        if action == "shop_buy" and s.get("stores"):
            require(hero and type(data.get("revision")) is int and data["revision"] == s["turn"])
        if action == "choice_card" and str(data.get("tag", "")).startswith("calendar-"):
            from .calendar_actions import command
            from .campaigns import options

            return command(Party(s), data, self.lines, options(s))
        if action == "choice_card" and str(data.get("tag", "")).startswith("shift-"):
            from .campaigns import options
            from .shift_play import command

            require("shift" in options(s))
            return command(Party(s), data, self.lines["finance"], lines=self.lines)
        if action in {"job_quit", "job_shift"}:
            from . import employment
            from .campaigns import options

            verb = "quit" if action == "job_quit" else "shift"
            require(hero and verb in options(s) and data.get("revision") == s["turn"])
            for index, job in enumerate(employment.contracts(s), 1):
                if job["name"] == data.get("value"):
                    require(verb == "quit" or employment.remaining(Party(s), job))
                    return f"{verb} {index}"
            raise ValueError("unknown contract")
        if action == "study_select" or (
            action == "choice_card" and str(data.get("tag", "")).startswith("study-")
        ):
            return school_board.command(Party(s), data, self.lines["education"], open_card=action == "study_select")
        if action == "job_select":
            from .campaigns import options
            require(
                hero and "jobhunt" in options(s)
                and data.get("created") == s["created_at"]
                and data.get("revision") == s["turn"]
            )
            return market.work_move(Party(s), data.get("index"), self.lines["finance"], data.get("tag"))
        if action in {"workshop_add", "workshop_make"}:
            return workshop.command(s, action, data)
        if action == "membership_move":
            from . import membership
            from .campaigns import options

            require(hero and type(data.get("revision")) is int and data["revision"] == s["turn"])
            require("faction" in options(s))
            command = data.get("choice")
            book = membership.card(Party(s), self.lines["membership"])
            require(any(item["command"] == command for _, item in membership.choices(book)))
            return command
        if action == "sell_item":
            from . import appraisals
            from .campaigns import options

            item = data.get("item")
            require(hero and type(data.get("revision")) is int and data["revision"] == s["turn"])
            require(isinstance(item, str) and "sell" in options(s) and item in appraisals.carried(s))
            return "sell " + item
        if action == "handoff_move":
            from . import handoff
            from .campaigns import options

            require(hero and type(data.get("revision")) is int and data["revision"] == s["turn"])
            require("handoff" in options(s) and isinstance(data.get("item"), str))
            return handoff.command(s, data.get("target"), [data["item"]])
        if action == "social_move":
            from . import feed
            from .campaigns import options

            require(hero and data.get("revision") == s["turn"] and "social" in options(s))
            command = data.get("choice")
            _, caption = feed.select(Party(s), command, data.get("caption"))
            return command + "|" + caption
        if action == "broadcast_move":
            from . import broadcast
            from .campaigns import options

            require(hero and data.get("revision") == s["turn"] and "broadcast" in options(s))
            offers = broadcast.card(Party(s), self.lines["broadcast"], True)["offers"]
            choice = data.get("choice")
            require(any(row["ready"] and row["command"] == choice for row in offers.values()))
            return choice
        if action == "crisis_move":
            from . import world_events
            from .campaigns import options

            require(hero and data.get("revision") == s["turn"] and "crisis" in options(s))
            book = world_events.card(Party(s), self.lines["crises"], True)
            choice = data.get("choice")
            if any(row.get("command") == choice for row in book["open"]):
                outcome = data.get("outcome")
                require(isinstance(outcome, str) and 1 <= len(outcome.strip()) <= 120)
                return choice + "|" + outcome.strip()
            require(choice and "outcome" not in data and any(row.get("command") == choice for row in book["closed"]))
            return choice
        if action == "home_move":
            from .campaigns import options

            require(isinstance(hero, str) and hero)
            s["actions"] = options(s)
            return housing.command(Party(s), self.lines, data)
        if action == "bank_move":
            return bank.command(Party(s), data)
        return market.translate(Party(s), action, data, self.lines["finance"])

    @record
    def panel_change(self, s, action, data):
        if action == "leisure":
            return {"result": leisure.play(Party(s), data, self.lines["leisure"], s["turn"] - 1)}
        if action == "season_set":
            from .seasonal import set_season

            return {"result": set_season(Party(s), data.get("value"), self.lines["seasonal"])}
        if action == "wardrobe":
            from .actors import select
            from .wardrobe import apply

            original = s["name"]
            select(s, data.get("hero", ""))
            try:
                if data.get("op") in ("weather_remove", "weather_wear"):
                    from . import seasonal, weather

                    require(s["hp"] > 0 and not s.get("dead") and not s.get("initiative") and not s.get("awaiting_hero"))
                    party = Party(s)
                    changes = seasonal.apply(s, s, weather.season_for_day(party, party.day), data["op"])
                    return {"result": ", ".join(changes)}
                result = apply(s, s, data.get("op"), data.get("value"), self.lines["wardrobe"])
                return {"result": result}
            finally:
                select(s, original)
        if action == "alarm":
            s = person(s, data.get("hero", ""))
            value = data.get("value") or ""
            if value in ("", "нет", "off"):
                s.pop("alarm", None)
                s["work_alarm_off"] = True
            elif value == "auto":
                s.pop("alarm", None)
                s.pop("work_alarm_off", None)
            else:
                require(re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", name(value, 5)))
                s["alarm"] = value
            return {"result": value}
        if action == "trigger_remove":
            key = number(data.get("value"), 1, 10**9)
            triggers = s["ledger"].get("таймеры", [])
            match = next((t for t in triggers if t.get("id") == key and not t.get("скрытый")), None)
            require(match)
            triggers.remove(match)
            return {"result": match["что"]}
        if action in guidance.ACTIONS or action in {"body_art", "fix", "launder"}:
            h = person(s, data.get("hero", ""))
            if action == "theme_offer":
                return {"result": topic.answer(s, data, self.lines)}
            if action == "history_sync":
                analysis = guidance.analysis(s, self.lines["recovery"], h)
                return retrofit.sync(s, analysis, data.get("step", ""))
            if action == "body_art":
                result = appearance.mark(s, h, data)
            elif action == "fix":
                result = guidance.fix(s, h, data.get("code"))
            elif action == "launder":
                result = name(data.get("value"))
                from .wardrobe import launder

                launder(s, h, result)
            else:
                # Characters keep their original identities across client language changes.
                cast = self.casts.get(s.get("cast_locale"), self.casts["ru"])
                original = h["name"]
                result = guidance.change(s, h, action, data, cast=cast, lines=self.lines)
                if action == "records" and h["name"] != original:
                    return {"result": result, "selected": h["name"]}
            return {"result": result}
        if action in ("clue_confirm", "clue_refute"):
            clue = name(data.get("name", ""), 100)
            party = Party(s)
            row = next(
                (x for x in investigation.items(party) if x["название"] == clue), None
            )
            require(row)
            items = investigation.items(party)
            for item in items:
                if item["id"] == row["id"]:
                    item["статус"] = (
                        "подтверждена" if action == "clue_confirm" else "опровергнута"
                    )
            investigation._save(party, items)
            return {"result": clue}
        if action == "party_rename":
            s["title"] = name(data.get("value") or data.get("key"), 120)
            return {"result": s["title"]}
        if action.startswith("canon_"):
            return canon(s, action, data)
        if action == "system_toggle":
            key = name(data.get("name", ""))
            require(key in daily.SYSTEMS)
            if key == "broadcasts":
                require(not any(hero.get("channel", {}).get("live") for hero in (s, *s.get("heroes", {}).values())))
            disabled = set(s.get("disabled", []))
            disabled.symmetric_difference_update([key])
            s["disabled"] = sorted(disabled)
            if key == "routine":
                daily.routines(s, Party(s).total())
            return {"result": self.lines["systems"][key], "on": key not in disabled}
        if action in ("stand", "seat"):
            s["at_table"] = action == "seat"
            return {"result": self.lines["master"][action], "at_table": s["at_table"]}
        if action == "mirror":
            require(type(data.get("on")) is bool)
            s["mirror_tg"] = data["on"]
            return {"result": action, "mirror_tg": s["mirror_tg"]}
        if action == "edit":
            return edit(s, data, self.lines)
        raise ValueError("unknown action")

    def _require_revision(self, state, revision):
        require(type(revision) is int)
        if state["turn"] != revision:
            raise ValueError(self.lines["sheet_mismatch"])

    def panel_action(self, key, revision, action, data):
        if action == "edit" and data.get("op") == "story_end":
            result = json.loads(self.gm_act(key, "finish " + name(data.get("value"), 590), revision))
            if "error" in result:
                raise ValueError(result["error"])
            return {"revision": result["revision"], "result": result["last"]}
        draft_source = None
        if action == "npc_generate":
            from . import npc_projects

            ctx = self.ctx
            if ctx is None:
                raise ValueError("offline")
            draft_source, state = self._read_snapshot(key)
            require(state and state.get("mode") == "open" and not state["ended"])
            self._require_revision(state, revision)
            who = name(data.get("name", ""))
            value = npc_projects.draft(ctx, state, who)
            if self.ctx is not ctx:
                raise ValueError("offline")
            action = "edit"
            data = {"op": "npc_plan", "name": who, "value": value}
        return self._panel_from_snapshot(key, revision, action, data, draft_source)

    def _panel_from_snapshot(self, key, revision, action, data, draft_source):
        with saving(self.db, "gm.panel"):
            source, s = self._read_snapshot(key)
            if draft_source is not None and source != draft_source:
                raise ValueError("stale")
            require(s and s.get("mode") == "open")
            self._require_revision(s, revision)
            if action in self.PARTY:
                return self._party_action(key, s, action, data, source)
            minutes = duration(s, data) if action == "edit" else None
            if minutes is not None:
                require(1 <= minutes <= 10080)
                from .campaigns import advance
                from .table import record

                @record
                def advance_time(self, state):
                    end = Party(state).total() + minutes
                    events = []
                    while Party(state).total() < end:
                        amount = min(end - Party(state).total(), 1440)
                        base = dict(state, turn=state["turn"] - 1)
                        nxt = advance(base, f"wait {amount}m", self.lines)
                        events.append(nxt["last"])
                        nxt["history"] = state["history"]
                        state.clear()
                        state.update(nxt)
                        if state["ended"]:
                            break
                    return {"result": " · ".join(events)}

                reply = json.loads(advance_time(self, key, _expected_world=source))
            else:
                reply = json.loads(self.panel_change(key, action, data, _expected_world=source))
            if "error" in reply:
                raise ValueError(reply["error"])
            return {"revision": reply["revision"], **reply["result"]}
