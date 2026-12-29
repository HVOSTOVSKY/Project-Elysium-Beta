"""Original tabletop calls bound to one explicit campaign and caller."""

import json

from ely.core.scope import current_scope, current_session
from ely.kernel import Risk, tool

from .table import name


class ClassicParty:
    def __init__(self, game, key):
        self._key = name(key, 64)
        if self._key != key:
            raise ValueError("invalid campaign")
        self._scope = current_scope(), current_session()
        self._game = game

    @property
    def _bound(self):
        if (current_scope(), current_session()) != self._scope:
            raise PermissionError("campaign belongs to another session")
        return self._game

    @tool(
        "Resolve an attack in initiative order. Use the attacker's weapon dice.",
        risk=Risk.WRITE,
    )
    def gm_attack(
        self, who: str, target: str, trait: str = "тело", weapon: str = ""
    ) -> str:
        return self._bound.gm_attack(
            self._key, who=who, target=target, trait=trait, weapon=weapon
        )

    @tool("Set the player's stated backstory.", risk=Risk.WRITE)
    def gm_backstory(self, who: str, text: str) -> str:
        return self._bound.gm_backstory(self._key, who=who, text=text)

    @tool(
        "Edit confirmed conditions using parts, e.g. arm:brace or left ankle:sprain. Do not infer injuries or care.",
        risk=Risk.WRITE,
    )
    def gm_body(self, who: str, parts: str) -> str:
        return self._bound.gm_body(self._key, who=who, parts=parts)

    @tool("Read the total stat modifiers of equipped items.")
    def gm_bonuses(self, who: str) -> str:
        return self._bound.gm_bonuses(self._key, who=who)

    @tool("Check a trait with equipment and optional skill modifiers.", risk=Risk.WRITE)
    def gm_check(
        self,
        who: str,
        trait: str,
        dice: str = "d20",
        why: str = "",
        dc: int = 0,
        skill: str = "",
    ) -> str:
        return self._bound.gm_check(
            self._key, who=who, trait=trait, dice=dice, why=why, dc=dc, skill=skill
        )

    @tool(
        "Create or advance a named progress clock for quests and dangers.",
        risk=Risk.WRITE,
    )
    def gm_clock(self, name: str, size: int = 6, advance: int = 0) -> str:
        return self._bound.gm_clock(self._key, name=name, size=size, advance=advance)

    @tool("Begin combat in the supplied comma-separated order.", risk=Risk.WRITE)
    def gm_combat(self, order: str) -> str:
        return self._bound.gm_combat(self._key, order=order)

    @tool("End the current encounter without deleting adversaries.", risk=Risk.WRITE)
    def gm_combat_end(self) -> str:
        return self._bound.gm_combat_end(self._key)

    @tool(
        "Read scene advice for the actual party, current obstacles and unresolved quests."
    )
    def gm_craft(self) -> str:
        return self._bound.gm_craft(self._key)

    @tool(
        "Create a character in the selected party from the player's answers. Reusing a player name renames their hero.",
        risk=Risk.WRITE,
    )
    def gm_create(
        self,
        player: str,
        name: str,
        role: str = "",
        strong: str = "",
        weak: str = "",
        backstory: str = "",
        hp: int = 10,
    ) -> str:
        return self._bound.gm_create(
            self._key,
            player=player,
            name=name,
            role=role,
            strong=strong,
            weak=weak,
            backstory=backstory,
            hp=hp,
        )

    @tool(
        "Damage a combatant or heal a living hero with a negative amount.",
        risk=Risk.WRITE,
    )
    def gm_damage(self, who: str, amount: int) -> str:
        return self._bound.gm_damage(self._key, who=who, amount=amount)

    @tool("Resolve three death saves for a downed hero.", risk=Risk.WRITE)
    def gm_death_save(self, who: str) -> str:
        return self._bound.gm_death_save(self._key, who=who)

    @tool("Read active opponents and health.")
    def gm_enemies(self) -> str:
        return self._bound.gm_enemies(self._key)

    @tool("Remove opponents after an encounter.", risk=Risk.WRITE)
    def gm_enemies_clear(self) -> str:
        return self._bound.gm_enemies_clear(self._key)

    @tool("Create an adversary with defence and damage dice.", risk=Risk.WRITE)
    def gm_enemy(
        self, name: str, hp: int = 6, defence: int = 11, damage: str = "d6"
    ) -> str:
        return self._bound.gm_enemy(
            self._key, name=name, hp=hp, defence=defence, damage=damage
        )

    @tool(
        "Apply a temporary form using parts or clear it with an empty string.",
        risk=Risk.WRITE,
    )
    def gm_form(self, who: str, parts: str) -> str:
        return self._bound.gm_form(self._key, who=who, parts=parts)

    @tool(
        "Choose open-ended play or a story with a stated victory condition. Travel rules stay unchanged.",
        risk=Risk.WRITE,
    )
    def gm_freeplay(self, on: bool = True) -> str:
        return self._bound.gm_freeplay(self._key, on=on)

    @tool(
        "Add a hero for a new player. Reusing a player name renames their existing hero and keeps the sheet.",
        risk=Risk.WRITE,
    )
    def gm_hero(self, player: str, name: str, role: str = "", hp: int = 10) -> str:
        return self._bound.gm_hero(
            self._key, player=player, name=name, role=role, hp=hp
        )

    @tool(
        "Give or equip an item. Use drop_lowest to remove one.",
        risk=Risk.WRITE,
        aliases={"name": "what", "item": "what", "thing": "what"},
        ignore=("kind", "removable", "effects"),
    )
    def gm_item(
        self,
        what: str,
        who: str = "",
        drop_lowest: bool = False,
        slot: str = "",
        about: str = "",
        cursed: bool = False,
    ) -> str:
        return self._bound.gm_item(
            self._key,
            what=what,
            who=who,
            drop_lowest=drop_lowest,
            slot=slot,
            about=about,
            cursed=cursed,
        )

    @tool("Record the visible appearance of a hero.", risk=Risk.WRITE)
    def gm_look(self, who: str, look: str) -> str:
        return self._bound.gm_look(self._key, who=who, look=look)

    @tool(
        "Set party size with solo or group. Set resolution separately with manual or narrated.",
        risk=Risk.WRITE,
    )
    def gm_mode(self, which: str = "") -> str:
        return self._bound.gm_mode(self._key, which=which)

    @tool("Save a world fact or a character note to the chronicle.", risk=Risk.WRITE)
    def gm_note(self, what: str, who: str = "") -> str:
        return self._bound.gm_note(self._key, what=what, who=who)

    @tool(
        "Record an NPC, role, motivation and location. Attitude is a signed change in points (-100 to 100). Append known belongings via card, e.g. inventory: key, map. Use routine such as 'weekdays 9-17 — Studio; Friday 13-14 — Pier' with known places, or auto.",
        risk=Risk.WRITE,
    )
    def gm_npc(
        self,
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
    ) -> str:
        return self._bound.gm_npc(
            self._key,
            name=name,
            who=who,
            place=place,
            faction=faction,
            attitude=attitude,
            notes=notes,
            wants=wants,
            bond=bond,
            routine=routine,
            voice=voice,
            card=card,
            places=places,
        )

    @tool("Read this party's NPCs and their relationships.")
    def gm_npcs(self) -> str:
        return self._bound.gm_npcs(self._key)

    @tool(
        "Show the selected party. Give a title only when starting a new party. Use gm_select for an existing party.",
        risk=Risk.WRITE,
        core=True,
    )
    def gm_party(self, title: str = "", tone: str = "пополам") -> str:
        return self._bound.gm_party(self._key, title=title, tone=tone)

    @tool(
        "Add a location with comma-separated exits and an optional faction.",
        risk=Risk.WRITE,
    )
    def gm_place(
        self,
        name: str,
        about: str = "",
        ways: str = "",
        faction: str = "",
        been: bool = False,
    ) -> str:
        return self._bound.gm_place(
            self._key, name=name, about=about, ways=ways, faction=faction, been=been
        )

    @tool("Read mapped locations, exits and previous visits.")
    def gm_places(self) -> str:
        return self._bound.gm_places(self._key)

    @tool(
        "Describe a hero for a portrait. Set look only if the player requests a change.",
        risk=Risk.WRITE,
    )
    def gm_portrait(self, who: str = "", look: str = "") -> str:
        return self._bound.gm_portrait(self._key, who=who, look=look)

    @tool("Adjust coins, magic pool or standing for a hero.", risk=Risk.WRITE)
    def gm_resources(
        self,
        who: str,
        money: int = 0,
        mana: int = 0,
        mana_max: int = -1,
        fame: int = 0,
        status: str = "",
    ) -> str:
        return self._bound.gm_resources(
            self._key,
            who=who,
            money=money,
            mana=mana,
            mana_max=mana_max,
            fame=fame,
            status=status,
        )

    @tool(
        "Use an owned item or a trained skill of a conscious ally to revive a character.",
        risk=Risk.WRITE,
    )
    def gm_revive(self, who: str, with_what: str, hp: int = 1) -> str:
        return self._bound.gm_revive(self._key, who=who, with_what=with_what, hp=hp)

    @tool(
        "Roll dice with an optional target, e.g. 2d6+1. Log the roll if a party is selected.",
        risk=Risk.WRITE,
    )
    def gm_roll(self, dice: str, who: str = "", why: str = "", dc: int = 0) -> str:
        result = json.loads(self._bound._party_roll(self._key, dice, who, why, dc))
        if "result" in result:
            result = {"revision": result["revision"], **result["result"]}
        return json.dumps(result, ensure_ascii=False)

    @tool("Start a scene with the specified objective.", risk=Risk.WRITE)
    def gm_scene(self, text: str) -> str:
        return self._bound.gm_scene(self._key, text=text)

    @tool(
        "Read the roster, initiative and five character questions. Ask them one at a time, then use gm_create with the player's answers."
    )
    def gm_sheet(self) -> str:
        return self._bound.gm_sheet(self._key)

    @tool("Read one hero's character sheet.")
    def gm_sheet_show(self, who: str = "") -> str:
        return self._bound.gm_sheet_show(self._key, who=who)

    @tool("Register a skill and the trait used to check it.", risk=Risk.WRITE)
    def gm_skill(self, name: str, trait: str, words: str, about: str = "") -> str:
        return self._bound.gm_skill(
            self._key, name=name, trait=trait, words=words, about=about
        )

    @tool(
        "Define or update an item for the whole party. Keep omitted effects. Use mind: to remove a bonus. Set kind to food, consumable, key, document, weapon, tool or clothes. Use hp: 5; mana: 2 for a potion, satiety: 40 for food, or mind=1 for an equipment bonus. Supply who only when giving a copy to a hero.",
        risk=Risk.WRITE,
        aliases={"what": "name", "item": "name"},
    )
    def gm_thing(
        self,
        name: str,
        about: str = "",
        slot: str = "",
        cursed: bool = False,
        removable: bool = True,
        effects: str = "",
        kind: str = "",
        who: str = "",
    ) -> str:
        return self._bound.gm_thing(
            self._key,
            name=name,
            about=about,
            slot=slot,
            cursed=cursed,
            removable=removable,
            effects=effects,
            kind=kind,
            who=who,
        )

    @tool("Show the campaign's item catalogue.")
    def gm_things(self) -> str:
        return self._bound.gm_things(self._key)

    @tool("Set a campaign title without changing its stable key.", risk=Risk.WRITE)
    def gm_title(self, title: str) -> str:
        return self._bound.gm_title(self._key, title=title)

    @tool("Set body, agility, mind and spirit modifiers.", risk=Risk.WRITE)
    def gm_traits(
        self, who: str, body: int = 0, agility: int = 0, mind: int = 0, spirit: int = 0
    ) -> str:
        return self._bound.gm_traits(
            self._key, who=who, body=body, agility=agility, mind=mind, spirit=spirit
        )

    @tool("Advance initiative and skip incapacitated actors.", risk=Risk.WRITE)
    def gm_turn(self) -> str:
        return self._bound.gm_turn(self._key)

    @tool(
        "Use one food, potion, bandage or single-use story item from a character's bag.",
        risk=Risk.WRITE,
    )
    def gm_use(self, who: str, item: str) -> str:
        return self._bound.gm_use(self._key, who=who, item=item)

    @tool(
        "Wear or take off an owned item, updating its equipment bonuses.",
        risk=Risk.WRITE,
    )
    def gm_wear(
        self, who: str, item: str = "", on: bool = True, what: str = "", slot: str = ""
    ) -> str:
        return self._bound.gm_wear(
            self._key, who=who, item=item, on=on, what=what, slot=slot
        )
