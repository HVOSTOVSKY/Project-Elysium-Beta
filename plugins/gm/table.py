"""Persistent tabletop operations on a single explicitly selected campaign."""

import re
from copy import deepcopy
from dataclasses import asdict
from functools import wraps
from inspect import signature
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ely.core.scope import current_scope
from ely.kernel import Risk, tool

from . import (
    attributes,
    bank,
    barter,
    conflicts,
    daily,
    economy,
    effects,
    hero_diary,
    hospital,
    initiative,
    inventory,
    proficiencies,
    progression,
    routines,
    school,
)
from .campaigns import Party, checked, chronicle, public, scene_runtime, text
from .dice import death_save, roll
from .journal import RECENT_TURNS
from .saving import json_write, saving

BACKSTORY_LIMIT = 2000
TRAITS = ("тело", "ловкость", "ум", "дух")
ATTRIBUTES = dict(zip(("body", "agility", "mind", "spirit"), TRAITS, strict=True))


def require(condition):
    if not condition:
        raise ValueError("illegal action")


def name(value, size=80):
    key = public(checked(value, size))
    require(key)
    return key


def effect_key(label):
    aliases = {
        **ATTRIBUTES, "hp": "хп", "mana": "мана", "satiety": "сытость",
        "warmth": "тепло", "нрав": "дух",
    }
    label = label.strip().casefold()
    stat = aliases.get(label, label)
    return stat if stat in TRAITS or stat in {"хп", "мана", "сытость", "тепло"} else None


def parse_effects(raw):
    result = {}
    for part in re.split(r"[;,\n]", raw):
        if not part.strip():
            continue
        match = re.fullmatch(r"\s*([^:=]+?)\s*[:=]\s*([+-]?\d+)?\s*", part)
        require(match)
        stat = effect_key(match[1])
        require(stat and stat not in result)
        value = int(match[2]) if match[2] else None
        if value is not None:
            require(abs(value) <= (5 if stat in TRAITS else 500))
        result[stat] = value
    return result


def set_condition(actor, key, value, *, now=None):
    """A permanent edit supersedes the temporary form for this field only."""
    if now is not None:
        from . import trauma

        if trauma.record(actor, key, value, now):
            return
    actor.get("form_base", {}).pop(key, None)
    body = actor.setdefault("conditions", {})
    if value:
        body[key] = value
    else:
        body.pop(key, None)


def record(fn):
    @wraps(fn)
    @json_write
    def apply(self, campaign, *args, _expected_world=None, **kwargs):
        with saving(self.db, "gm.sheet"):
            source, s = self._read_snapshot(campaign)
            if _expected_world is not None and source != _expected_world:
                return text({"error": "stale"})
            if s is None and source is not None:
                return text({"error": "invalid"})
            if not s or s.get("mode") != "open":
                return text({"error": "missing"})
            if s["ended"] and not (s.get("defeated") and fn.__name__ == "gm_revive"):
                return text({"error": "finished"})
            before = deepcopy(s)
            panel_action = (args[0] if args else kwargs.get("action")) if fn.__name__ == "panel_change" else None
            if panel_action == "theme_offer":
                require(not s.get("pending_scene"))
            preserve_scene = panel_action in ("theme_offer", "history_sync")
            if not preserve_scene:
                s.pop("narration", None)
                s.pop("choices", None)
            s["rolls"] = []
            action = "gm_roll" if fn.__name__ == "_party_roll" else fn.__name__
            revision = s["turn"]
            s.pop("pending_scene", None)
            s["turn"] += 1
            s["ledger"]["ходов"] = s["turn"]
            detail = fn(self, s, *args, **kwargs)
            initiative.sync(s)
            hero_diary.track(s)
            summary = text(detail)
            public(summary)
            if fn.__name__ != "gm_note":
                s["last"] = summary[:600]
            if fn.__name__ == "panel_change" and isinstance(detail.get("result"), str):
                s["last"] = detail["result"]
            s["history"] = [
                *s["history"],
                {
                    "turn": s["turn"],
                    "action": action,
                    "text": s["last"],
                    "hour": s["hour"],
                },
            ][-RECENT_TURNS:]
            if fn.__name__ != "gm_note":
                chronicle.add(Party(s), s["last"], kind=action)
            data = text(s)
            require(len(data) <= 500_000)
            changed = self.db.execute(
                "UPDATE gm_campaign SET revision=?, world=? "
                "WHERE scope=? AND campaign=? AND revision=? AND world=?",
                (s["turn"], data, current_scope(), campaign, revision, source),
            )
            if changed.rowcount != 1:
                return text({"error": "stale"})
            self.remember_turn(campaign, before, s["turn"])
            self.capture_turn(campaign, before, s)
        if fn.__name__ == "gm_note":
            self._party_facts(campaign, s)
        return text({"revision": s["turn"], "result": detail, **initiative.status(s)})

    if "campaign" in fn.__annotations__:
        # The caller supplies a key and receives JSON. Only the handler edits the world.
        inner = signature(fn)
        params = [
            p.replace(annotation=str) if p.name == "campaign" else p
            for p in inner.parameters.values()
        ]
        apply.__signature__ = inner.replace(parameters=params, return_annotation=str)
        apply.__annotations__ = {**fn.__annotations__, "campaign": str, "return": str}
    return apply


def person(s, who):
    if who == s["name"] or not who:
        return s
    hero = s.get("heroes", {}).get(who)
    require(hero is not None)
    return hero


def fighter(s, who):
    return s.get("enemies", {}).get(who) or person(s, who)


def sheet(hero):
    return {
        k: hero[k]
        for k in (
            "name",
            "role",
            "hp",
            "max_hp",
            "coins",
            "bag",
            "gear",
            "mana",
            "mana_max",
            "fitness",
            "spells",
            "last_cast",
            "status",
            "traits",
            "player",
            "backstory",
            "hobby",
            "dead",
            "death_saves",
            "revived_by",
            "fame",
            "look",
            "form",
            "conditions",
            "hunger",
            "bleed",
        )
        if k in hero
    }


def actor_names(s):
    return [s["name"], *s.get("heroes", {}), *s.get("enemies", {})]


def bonuses(s, actor):
    values = dict.fromkeys(TRAITS, 0)
    for item in actor.get("gear", {}).values():
        for stat, value in s["things"][item]["effects"].items():
            values[stat] = values.get(stat, 0) + value
    for stat in TRAITS:
        values[stat] += progression.bonus(s, actor, stat)
    return values


def test_roll(s, actor, trait, dice, dc, skill=""):
    trait = ATTRIBUTES.get(trait, "дух" if trait in ("нрав", "воля", "will") else trait)
    level = 0
    if skill:
        skills, levels = s.get("skills", {}), actor.get("levels", {})
        skill, bound = proficiencies.lookup(skills, name(skill))
        require(bound or skill in levels)
        trait = bound or trait
        level = proficiencies.level_for(skills, levels, skill)
    require(trait in TRAITS and actor["hp"] > 0)
    bonus = (
        actor.get("traits", {}).get(trait, 0)
        + bonuses(s, actor)[trait]
        + min(5, max(0, level // 20))
    )
    if s.get("mode") == "open" and daily.enabled(s, "illness"):
        from . import illness

        bonus += illness.penalty(
            Party(s), SimpleNamespace(name=actor.get("name", "")), trait
        )
    bonus += effects.penalty(actor, trait)
    bonus += hospital.injury_penalty(actor, trait)
    bonus += hospital.bed_penalty(actor, trait)
    bonus += school.penalty(s, actor, trait)
    if level >= 100:
        result = SimpleNamespace(
            success=True,
            critical=False,
            is_fail=False,
            dice=[],
            total=None,
            target=dc,
            modifier=bonus,
            record="",
        )
        details = vars(result)
    else:
        if s.get("d20") and actor.get("name") not in s.get("enemies", {}):
            import random

            result = roll(
                dice,
                dc,
                die=lambda low, high: 20 if high == 20 else random.randint(low, high),
            )
        else:
            result = roll(dice, dc)
        result.modifier += bonus
        result.total += bonus
        result.success = (
            result.total >= result.target or result.critical
        ) and not result.is_fail
        details = asdict(result)
    conflicts.apply_check(
        Party(s),
        SimpleNamespace(
            hero=actor.get("name", ""),
            trait=trait,
            outcome=result,
            skill=skill,
            risky=dc > 0,
        ),
    )
    if skill:
        details.update(skill=skill, level=level, trait=trait, automatic=level >= 100)
    return details


def save_fallen(campaign, who, lines):
    hero = person(campaign, who)
    require(hero["hp"] == 0 and not hero.get("dead"))
    result = asdict(death_save())
    hero.update(hp=int(result["stood"]), dead=result["died"], death_saves=result)
    if all(h.get("dead") for h in (campaign, *campaign.get("heroes", {}).values())):
        campaign.update(ended=lines["failed"], defeated=True)
    return result


def owned_hero(s, player):
    if s.get("awaiting_hero"):
        return None
    target = name(player, 60).casefold()
    actors = (s, *s.get("heroes", {}).values())
    matches = [h for h in actors if (h.get("player") or "").strip().casefold() == target]
    require(len(matches) <= 1)
    return matches[0] if matches else None


def check_new_name(s, key):
    require(key.casefold() not in {n.casefold() for n in s["npcs"]})
    if not s.get("awaiting_hero"):
        require(key.casefold() not in {n.casefold() for n in actor_names(s)})


def hero_name(raw):
    key = name(raw, 40)
    require(not re.search(
        r"[()\[\]（）【】]|новый герой|героиня игрока|герой игрока|\bnew hero\b|"
        r"\bplayer['’]s hero\b|新しい主人公|新しいキャラクター|新角色|新英雄", key, re.I
    ))
    return key


def returning_hero(s, actor, new):
    from .appearance import rename_to

    if actor["name"].casefold() != new.casefold():
        rename_to(s, actor, new)
    return sheet(actor)


class Table:
    if TYPE_CHECKING:
        from ely.kernel import Context

        ctx: Context | None
        lines: dict

        def _read(self, campaign: str) -> dict | None: ...

    def sheet_action(self, key, verb, labels, menu, *, token="", value=None, revision=None, adding=False):
        from .questionnaire import perform

        return perform(self, key, verb, labels, menu, token=token, value=value, revision=revision, adding=adding)

    def sheet_command(self, command, labels, menu=None, *, revision=None):
        from .questionnaire import run

        return run(self, command, labels, menu, revision=revision)

    @tool("Read the roster, initiative and five character questions. Ask them one at a time, then use gm_create with the player's answers.", name="gm_campaign_sheet")
    def gm_sheet(self, campaign: str) -> str:
        s = self._read(campaign)
        if not s:
            return text({"error": "missing"})
        from ely.i18n import pack

        labels = pack(getattr(getattr(self.ctx, "cfg", None), "locale", "en"))["game"]
        return text(
            {
                "questions": labels["sheet_questions"],
                "heroes": [] if s.get("awaiting_hero") else [sheet(s), *map(sheet, s.get("heroes", {}).values())],
                **initiative.status(s),
                "turn": s["turn"],
            }
        )

    @tool("Read one hero's character sheet.", name="gm_campaign_sheet_show")
    def gm_sheet_show(self, campaign: str, who: str = "") -> str:
        s = self._read(campaign)
        if not s or s.get("awaiting_hero"):
            return text({"error": "missing"})
        return text(sheet(person(s, who)))

    def join_sheet(self, campaign, player, hero, role, strong, weak, backstory, hp):
        try:
            with saving(self.db, "gm.join"):
                state = self._read(campaign)
                if not state:
                    return text({"error": "missing"})
                key = hero_name(hero)
                if not state.get("awaiting_hero") and key.casefold() in {n.casefold() for n in actor_names(state)}:
                    previous = owned_hero(state, player)
                    if previous and previous["name"].casefold() == key.casefold() and not state.get("ended"):
                        return text({"revision": state["turn"], "result": sheet(previous), **initiative.status(state)})
                    return text({"error": "exists"})
                return self._join(
                    campaign, player, hero, role, strong, weak, backstory, hp
                )
        except (ValueError, TypeError):
            return text({"error": "invalid"})

    @record
    def _join(self, s, player, hero, role, strong, weak, backstory, hp, *, group=False):
        require(type(hp) is int)
        key = hero_name(hero)
        previous = owned_hero(s, player)
        if previous:
            require(not group)
            return returning_hero(s, previous, key)
        if group:
            s["party_mode"] = "компания"
        hp = min(30, max(4, hp))
        check_new_name(s, key)
        actor = {
            "name": key,
            "role": public(checked(role)),
            "player": name(player, 60),
            "hp": hp,
            "max_hp": hp,
            "traits": attributes.traits_from_sheet(checked(strong), checked(weak)),
            "backstory": public(checked(backstory, BACKSTORY_LIMIT)),
        }
        from .wardrobe import stock

        progression.initialize(s, actor)
        stock(s, actor, self.lines)
        from . import home_start
        from .campaigns import Party

        economy.fund(s, actor)
        home_start.seed(Party(s), actor, self.lines, opening=bool(s.get("awaiting_hero")))
        if s.get("awaiting_hero"):
            s.update(actor, hero=key, awaiting_hero=False)
            return sheet(s)
        actor.update(bag={}, coins=actor.get("coins", 0))
        s.setdefault("heroes", {})[key] = actor
        return sheet(actor)

    @tool(
        "Add a hero for a new player. Reusing a player name renames their existing hero and keeps the sheet.", risk=Risk.WRITE,
        name="gm_campaign_hero",
    )
    @record
    def gm_hero(
        self, campaign: dict, player: str, name: str, role: str = "", hp: int = 10
    ) -> dict:
        s = campaign
        key = hero_name(name)
        player = public(checked(player, 60))
        require(key and player and type(hp) is int and 1 <= hp <= 500)
        previous = owned_hero(s, player)
        if previous:
            return returning_hero(s, previous, key)
        check_new_name(s, key)
        if s.get("awaiting_hero"):
            s.update(
                name=key,
                hero=key,
                role=public(checked(role)),
                player=player,
                hp=hp,
                max_hp=hp,
                awaiting_hero=False,
            )
            economy.fund(s, s)
            return sheet(s)
        hero = {
            "player": player,
            "name": key,
            "role": public(checked(role)),
            "hp": hp,
            "max_hp": hp,
            "bag": {},
            "coins": 0,
        }
        progression.initialize(s, hero)
        economy.fund(s, hero)
        s.setdefault("heroes", {})[key] = hero
        return hero

    @tool("Set body, agility, mind and spirit modifiers.", risk=Risk.WRITE, name="gm_campaign_traits")
    @record
    def gm_traits(
        self,
        campaign: dict,
        who: str,
        body: int = 0,
        agility: int = 0,
        mind: int = 0,
        spirit: int = 0,
    ) -> dict:
        stats = dict(zip(TRAITS, (body, agility, mind, spirit), strict=True))
        require(all(type(v) is int and -10 <= v <= 10 for v in stats.values()))
        while sum(max(v, 0) for v in stats.values()) > 4:
            highest = max(stats, key=stats.__getitem__)
            stats[highest] -= 1
        person(campaign, who)["traits"] = stats
        return stats

    @tool("Set the player's stated backstory.", risk=Risk.WRITE, name="gm_campaign_backstory")
    @record
    def gm_backstory(self, campaign: dict, who: str, text: str) -> dict:
        person(campaign, who)["backstory"] = name(text, BACKSTORY_LIMIT)
        return {"hero": who, "backstory": text}

    def gm_roll(self, dice: str, who: str = "", why: str = "", dc: int = 0) -> str:
        return text({"who": who, "why": why, **asdict(roll(dice, dc))})

    @record
    def _party_roll(self, campaign, dice, who, why, dc):
        require(type(dc) is int)
        detail = {"who": checked(who, 80), "why": checked(why, 300),
                  **asdict(roll(name(dice, 48), dc))}
        campaign["rolls"] = [detail]
        return detail

    @tool("Check a trait with equipment and optional skill modifiers.", risk=Risk.WRITE, name="gm_campaign_check")
    @record
    def gm_check(
        self,
        campaign: dict,
        who: str,
        trait: str,
        dice: str = "d20",
        why: str = "",
        dc: int = 0,
        skill: str = "",
    ) -> dict:
        detail = {
            "who": who,
            "why": checked(why),
            **test_roll(campaign, person(campaign, who), trait, dice, dc, skill),
        }
        campaign["rolls"] = [detail]
        return detail

    @tool("Register a skill and the trait used to check it.", risk=Risk.WRITE, name="gm_campaign_skill")
    @record
    def gm_skill(
        self, campaign: dict, name: str, trait: str, words: str, about: str = ""
    ) -> dict:
        trait = ATTRIBUTES.get(trait, "дух" if trait in ("нрав", "воля", "will") else trait)
        require(trait in TRAITS and checked(name, 80))
        skill = {"trait": trait, "words": checked(words), "about": checked(about)}
        campaign.setdefault("skills", {})[name] = skill
        return {name: skill}

    @tool("Adjust coins, magic pool or standing for a hero.", risk=Risk.WRITE, name="gm_campaign_resources")
    @record
    def gm_resources(
        self,
        campaign: dict,
        who: str,
        money: int = 0,
        mana: int = 0,
        mana_max: int = -1,
        fame: int = 0,
        status: str = "",
    ) -> dict:
        hero = person(campaign, who)
        if mana_max >= 0:
            hero["mana_max"] = mana_max
        if status:
            hero["status"] = checked(status, 160)
        require(not money or not barter.active(campaign))
        if money < 0:
            party = Party(campaign)
            amount = min(-money, bank.spendable(party, hero))
            if amount:
                bank.spend(party, amount, "gm_resources", sheet=hero)
        elif money:
            hero["coins"] += money
            bank.entry(Party(campaign), "gm_resources", money, sheet=hero)
        top = hero.get("mana_max", 0)
        current = max(0, hero.get("mana", 0) + mana)
        hero["mana"] = min(top, current) if top else current
        hero["fame"] = max(0, hero.get("fame", 0) + fame)
        return sheet(hero)

    @tool(
        "Define or update an item for the whole party. Keep omitted effects. "
        "Use mind: to remove a bonus. Set kind to food, consumable, key, document, weapon, tool or clothes. "
        "Use hp: 5; mana: 2 for a potion, satiety: 40 for food, or mind=1 for an equipment bonus. "
        "Supply who only when giving a copy to a hero.",
        risk=Risk.WRITE,
        aliases={"what": "name", "item": "name"},
        name="gm_campaign_thing",
    )
    @record
    def gm_thing(
        self,
        campaign: dict,
        name: str,
        about: str = "",
        slot: str = "",
        effects: str = "",
        who: str = "",
        cursed: bool = False,
        removable: bool = True,
        kind: str = "",
    ) -> dict:
        name = inventory.resolve(campaign, public(checked(name, 80)))
        require(name and type(cursed) is bool and type(removable) is bool)
        previous = campaign.get("things", {}).get(name)
        row = inventory.define(
            campaign, name, about=checked(about), slot=checked(slot, 40),
            effects=parse_effects(effects), kind=checked(kind, 60),
            cursed=cursed, removable=removable,
        )
        require(who or row != previous)
        if who:
            inventory.give(campaign, person(campaign, who), name)
        return {name: row}

    @tool("Show the campaign's item catalogue.", name="gm_campaign_things")
    def gm_things(self, campaign: str) -> str:
        s = self._read(campaign)
        return text(s.get("things", {})) if s else text({"error": "missing"})

    @tool(
        "Give an item, equip owned gear or remove one matching item with drop_lowest.",
        risk=Risk.WRITE,
        aliases={"name": "what", "item": "what", "thing": "what"},
        ignore=("kind", "removable", "effects"),
        name="gm_campaign_item",
    )
    @record
    def gm_item(
        self,
        campaign: dict,
        what: str,
        who: str = "",
        unequip: bool = False,
        drop_lowest: bool = False,
        slot: str = "",
        about: str = "",
        cursed: bool = False,
        equip: bool = False,
    ) -> dict:
        require(all(type(x) is bool for x in (unequip, drop_lowest, cursed, equip)))
        require(who or not campaign.get("heroes"))
        actor = person(campaign, who)
        key = inventory.resolve(campaign, name(what))
        things = campaign.setdefault("things", {})
        row = things.get(key)
        if drop_lowest:
            require(not (slot or about or cursed or unequip or equip))
            inventory.drop(actor, key)
        elif (
            equip
            or unequip
            or (row and row["slot"] and not slot and not about and not cursed
                and (actor["bag"].get(key) or key in actor.get("stash", ())
                     or key in actor.get("gear", {}).values()))
        ):
            inventory.equip(campaign, actor, key, unequip)
        else:
            if slot or about or cursed:
                inventory.define(
                    campaign, key, about=checked(about), slot=checked(slot, 40),
                    effects={}, kind="", cursed=cursed, removable=not cursed,
                )
            elif not row:
                inventory.register_garment(campaign, key)
            inventory.give(campaign, actor, key)
            if slot:
                inventory.equip(campaign, actor, key)
        return sheet(actor)

    @tool("Read the total stat modifiers of equipped items.", name="gm_campaign_bonuses")
    def gm_bonuses(self, campaign: str, who: str) -> str:
        s = self._read(campaign)
        if not s:
            return text({"error": "missing"})
        return text(bonuses(s, person(s, who)))

    @tool("Create an adversary with defence and damage dice.", risk=Risk.WRITE, name="gm_campaign_enemy")
    @record
    def gm_enemy(
        self,
        campaign: dict,
        name: str,
        hp: int = 6,
        defence: int = 11,
        damage: str = "d6",
    ) -> dict:
        return register_enemy(campaign, name, hp, defence, damage)

    @tool("Read active opponents and health.", name="gm_campaign_enemies")
    def gm_enemies(self, campaign: str) -> str:
        s = self._read(campaign)
        if not s:
            return text({"error": "missing"})
        return text(
            {k: foe for k, foe in s.get("enemies", {}).items() if foe["hp"] > 0}
        )

    @tool("Begin combat in the supplied comma-separated order.", risk=Risk.WRITE, name="gm_campaign_combat")
    @record
    def gm_combat(self, campaign: dict, order: str) -> list[str]:
        names = [name(x) for x in order.split(",")]
        initiative.start(campaign, names, include_foes=True)
        return campaign["initiative"]

    @tool("Advance initiative and skip incapacitated actors.", risk=Risk.WRITE, name="gm_campaign_turn")
    @record
    def gm_turn(self, campaign: dict) -> list[str]:
        require(campaign.get("initiative"))
        initiative.sync(campaign, advance=True)
        return campaign["initiative"]

    @tool("End the current encounter without deleting adversaries.", risk=Risk.WRITE, name="gm_campaign_combat_end")
    @record
    def gm_combat_end(self, campaign: dict) -> dict:
        initiative.finish(campaign)
        return {"combat": False}

    @tool("Remove opponents after an encounter.", risk=Risk.WRITE, name="gm_campaign_enemies_clear")
    @record
    def gm_enemies_clear(self, campaign: dict) -> dict:
        require(not campaign.get("initiative"))
        campaign["enemies"] = {}
        return {"enemies": []}

    @tool(
        "Resolve an attack in initiative order. Use the attacker's weapon dice.",
        risk=Risk.WRITE,
        name="gm_campaign_attack",
    )
    @record
    def gm_attack(
        self,
        campaign: dict,
        who: str,
        target: str,
        trait: str = "body",
        weapon: str = "",
    ) -> dict:
        return resolve_attack(campaign, who, target, trait, weapon)

    @tool(
        "Damage a combatant or heal a living hero with a negative amount.",
        risk=Risk.WRITE,
        name="gm_campaign_damage",
    )
    @record
    def gm_damage(self, campaign: dict, who: str, amount: int) -> dict:
        actor = fighter(campaign, who)
        require(type(amount) is int and amount != 0 and not actor.get("dead"))
        require(amount > 0 or who not in campaign.get("enemies", {}))
        actor["hp"] = max(0, min(actor["max_hp"], actor["hp"] - amount))
        return {"who": who, "hp": actor["hp"]}

    @tool("Resolve three death saves for a downed hero.", risk=Risk.WRITE, name="gm_campaign_death_save")
    @record
    def gm_death_save(self, campaign: dict, who: str) -> dict:
        return save_fallen(campaign, who, self.lines)

    @tool(
        "Use an owned item or a trained skill of a conscious ally to revive a character.",
        risk=Risk.WRITE,
        name="gm_campaign_revive",
    )
    @record
    def gm_revive(self, campaign: dict, who: str, with_what: str, hp: int = 1) -> dict:
        hero = person(campaign, who)
        source = name(with_what, 120)
        require(hero["hp"] == 0 and type(hp) is int)
        party = (campaign, *campaign.get("heroes", {}).values())
        holder = next((h for h in party if h["bag"].get(source, 0) > 0), None)
        if holder is not None:
            inventory.consume(holder, source)
        else:
            skills = campaign.get("skills", {})
            canonical, _ = proficiencies.lookup(skills, source)
            require(
                any(
                    h["hp"] > 0
                    and not h.get("dead")
                    and proficiencies.level_for(skills, h.get("levels", {}), canonical)
                    > 0
                    for h in party
                )
            )
        if campaign.pop("defeated", False):
            campaign["ended"] = ""
        hero.update(hp=max(1, min(hp, hero["max_hp"])), dead=False, revived_by=source)
        return sheet(hero)

    @tool(
        "Record an NPC, role, motivation and location. Attitude is a signed change in points (-100 to 100). Append known belongings via card, e.g. inventory: key, map. Use routine such as "
        "'weekdays 9-17 — Studio; Friday 13-14 — Pier' with known places, or auto.",
        risk=Risk.WRITE,
        name="gm_campaign_npc",
    )
    @record
    def gm_npc(
        self,
        campaign: dict,
        name: str,
        who: str = "",
        place: str = "",
        faction: str = "",
        attitude: int = 0,
        notes: str = "",
        wants: str = "",
        bond: str = "",
        routine: str = "",
        voice: str = "",
        card: str = "",
        places: str = "",
    ) -> dict:
        from . import attitudes, knowledge, npc_cards

        name = checked(name, 80)
        require(name and type(attitude) is int and -100 <= attitude <= 100)
        heroes = {knowledge.roster_key(n) for n in (campaign["name"], *campaign.get("heroes", {}))}
        require(knowledge.roster_key(name) not in heroes)
        name = knowledge.contact_name(campaign["npcs"], name)
        require(knowledge.roster_key(name) not in heroes)
        row = dict(campaign["npcs"].get(name, {}))
        attitudes.set_points(row, attitudes.points(row) + attitude)
        if checked(who) in (campaign["name"], *campaign.get("heroes", {})):
            who = ""
        if place and "base" in row:
            row["base"] = checked(place)
        row.update(
            motive=checked(wants or notes) or row.get("motive", ""),
            role=checked(who) or row.get("role", ""),
            location=checked(place) or row.get("location") or campaign["location"],
            faction=checked(faction) or row.get("faction", ""),
        )
        for key, value in (
            ("wants", wants),
            ("notes", notes),
            ("bond", bond),
            ("voice", voice),

        ):
            if value:
                row[key] = checked(value, 500)
        if card:
            campaign["npcs"][name] = row
            npc_cards.parse(campaign, name, card)
            require(not barter.active(campaign) or "wallet" not in row)
        if places:
            row["places"] = [
                checked(v, 100) for v in checked(places, 600).split(",") if v.strip()
            ]
        if routine:
            routines.assign(campaign, name, row, checked(routine, 500), merge=True)
        elif places and row.get("places") and not row.get("routine") and not row.get("schedule"):
            if any(v != row["location"] for v in row["places"]):
                routines.assign(campaign, name, row, "auto")
        campaign["npcs"][name] = row
        daily.routines(campaign, Party(campaign).total())
        scene_runtime.record(Party(campaign), "участники|" + name)
        return {name: row}

    @tool("Read this party's NPCs and their relationships.", name="gm_campaign_npcs")
    def gm_npcs(self, campaign: str) -> str:
        s = self._read(campaign)
        if not s:
            return text({"error": "missing"})
        from . import knowledge

        people = s.get("npcs", {})
        for field, rows in knowledge.snapshot(s).items():
            for who, items in rows.items():
                if who in people:
                    people[who][field] = items
        from .attitudes import points

        return text({who: dict(npc, attitude_points=points(npc)) for who, npc in people.items()})

    @tool(
        "Add a location with comma-separated exits and an optional faction.",
        risk=Risk.WRITE,
        name="gm_campaign_place",
    )
    @record
    def gm_place(
        self,
        campaign: dict,
        name: str,
        about: str = "",
        ways: str = "",
        faction: str = "",
        been: bool = False,
    ) -> dict:
        from . import atlas

        name, row = atlas.put(campaign, name, about, ways, faction, been)
        return {name: row}

    @tool("Read mapped locations, exits and previous visits.", name="gm_campaign_places")
    def gm_places(self, campaign: str) -> str:
        from . import atlas

        s = self._read(campaign)
        if not s:
            return text({"error": "missing"})
        return text(
            {
                "map": s.get("map", {}),
                "visited": atlas.visited(s),
                "known": atlas.known(s),
                **atlas.roads.plan(s, atlas.known(s), self.lines),
                "here": s.get("location"),
            }
        )

    @tool(
        "Create or advance a named progress clock for quests and dangers.",
        risk=Risk.WRITE,
        name="gm_campaign_clock",
    )
    @record
    def gm_clock(
        self, campaign: dict, name: str, size: int = 6, advance: int = 0
    ) -> dict:
        require(checked(name, 120) and 1 <= size <= 100)
        clock = campaign.setdefault("clocks", {}).setdefault(
            name, {"size": size, "progress": 0}
        )
        clock["progress"] = min(clock["size"], max(0, clock["progress"] + advance))
        clock["complete"] = clock["progress"] == clock["size"]
        return {name: clock}

    @tool("Save a world fact or a character note to the chronicle.", risk=Risk.WRITE, name="gm_campaign_note")
    @record
    def gm_note(self, campaign: dict, what: str, who: str = "") -> dict:
        if who:
            require(who in actor_names(campaign) or who in campaign["npcs"])
        notes = daily.migrate_notes(campaign)
        for existing in notes:
            if existing["subject"] == who and existing["note"] == name(what):
                return existing
        if len(notes) >= 60:
            discard = next((n for n in notes if not n.get("pinned")), None)
            require(discard is not None)
            notes.remove(discard)
        campaign["note_id"] += 1
        note = {"subject": who, "note": name(what), "id": campaign["note_id"], "turn": campaign["turn"]}
        notes.append(note)
        return note

    @tool("Start a scene with the specified objective.", risk=Risk.WRITE, name="gm_campaign_scene")
    @record
    def gm_scene(self, campaign: dict, text: str) -> dict:
        party = Party(campaign)
        require(
            scene_runtime.record(party, "начать|scene|" + name(text).replace("|", " "))
        )
        return scene_runtime.data(party)

    @tool("Set a campaign title without changing its stable key.", risk=Risk.WRITE, name="gm_campaign_title")
    @record
    def gm_title(self, campaign: dict, title: str) -> dict:
        campaign["title"] = name(title, 120)
        return {"title": title}

    @tool(
        "Choose open-ended play or a story with a stated victory condition. Travel rules stay unchanged.",
        risk=Risk.WRITE,
        name="gm_campaign_freeplay",
    )
    @record
    def gm_freeplay(self, campaign: dict, on: bool = True) -> dict:
        from . import storyline

        storyline.configure(campaign, on)
        return {"freeplay": on, "objective": campaign["objective"]}


def register_enemy(campaign, name, hp, defence, damage, *, resume=False):
    require(
        checked(name, 80) == name
        and name
        and type(hp) is int
        and 1 <= hp <= 500
        and type(defence) is int
        and 1 <= defence <= 50
    )
    roll(damage)
    previous = campaign.get("enemies", {}).get(name)
    if previous:
        require(not campaign.get("initiative"))
        if previous["hp"] > 0:
            require(
                resume
                and previous["max_hp"] == hp
                and previous["defence"] == defence
                and previous["damage"] == damage
            )
            return {name: previous}
    else:
        require(name not in actor_names(campaign))
    enemy = {"name": name, "hp": hp, "max_hp": hp, "damage": damage, "defence": defence}
    campaign.setdefault("enemies", {})[name] = enemy
    return {name: enemy}


def resolve_attack(campaign, who, target, trait="body", weapon=""):
    order = campaign.get("initiative", [])
    require(order and who == order[0] and target in order and who != target)
    attacker, defender = fighter(campaign, who), fighter(campaign, target)
    require(defender["hp"] > 0)
    hit = test_roll(campaign, attacker, trait, "d20", defender.get("defence", 11))
    campaign["rolls"] = [dict(hit, who=who)]
    dice = checked(weapon, 24) or attacker.get("damage", "d6")
    if hit["critical"] and dice[0].lower() in {"d", "д", "к"}:
        dice = "2" + dice
    damage = max(1, roll(dice).total) if hit["success"] else 0
    defender["hp"] = max(0, defender["hp"] - damage)
    if damage >= 4 and target not in campaign.get("enemies", {}):
        defender.setdefault("wounds", []).append(campaign["turn"])
        if damage >= 8:
            defender["bleed"] = max(1, defender.get("bleed", 0))
    initiative.sync(campaign, advance=True)
    return {
        "who": who,
        "target": target,
        "hit": hit,
        "damage": damage,
        "hp": defender["hp"],
        "weapon": dice,
    }
