"""Free campaigns use the party chronicle, scene clock and investigation ledger."""

import json
import random
import sqlite3
import time
from copy import deepcopy
from types import SimpleNamespace
from typing import TYPE_CHECKING

from ely.core.refusal import hard_no, minor_sexual
from ely.core.scope import current_scope
from ely.kernel import Risk, tool

from . import (
    alarms,
    appraisals,
    bank,
    barter,
    broadcast,
    calendar_actions,
    career,
    chronicle,
    competition,
    conflicts,
    correspondence,
    daily,
    datebook,
    deadlines,
    display,
    economy,
    effects,
    factions,
    feed,
    handoff,
    harvest,
    hearsay,
    hero_diary,
    hobbies,
    hospital,
    household,
    housing,
    illness,
    initiative,
    investigation,
    kinship,
    knowledge,
    languages,
    law,
    life,
    mailbox,
    market,
    meetings,
    membership,
    neighborhood,
    party_memory,
    pets,
    progression,
    promises,
    publicity,
    quests,
    regional_names,
    rules,
    rumors,
    scene_runtime,
    school,
    school_board,
    seasonal,
    shift_play,
    shop_stock,
    simulation,
    social,
    storyline,
    surnames,
    trauma,
    visits,
    wear,
    weather,
    world_events,
)
from .dice import roll
from .journal import RECENT_TURNS
from .saving import decode_world


class Party(simulation.Simulation):
    def __init__(self, state):
        self.state = state

    def near_npcs(self):
        return [
            SimpleNamespace(name=k)
            for k in self.state["npcs"]
            if scene_runtime.present(self.state, k)
        ]

    def where_seen(self, name, within=180):
        mark = self.state.get("seen", {}).get(name)
        if mark:
            ago = self.total() - mark["at"]
            if 0 <= ago <= within:
                return mark["place"], ago
        return None

    def world(self):
        return self.state["ledger"]

    def set_world(self, value):
        self.state["ledger"] = value

    def time_now(self):
        return self

    @property
    def day(self):
        return self.state["hour"] // 24 + 1

    def total(self):
        return self.state["hour"] * 60 + self.state.get("minute", 0)


def checked(value, limit=500):
    if not isinstance(value, str) or len(value) > limit or not value.isprintable():
        raise ValueError("invalid")
    return value.strip()


def public(value):
    if minor_sexual(value) or hard_no(value):
        raise ValueError("invalid")
    return value


def text(data):
    return json.dumps(data, ensure_ascii=False)


def options(s):
    if s["ended"] or s.get("awaiting_hero") or s.get("dead"):
        return []
    if s["hp"] <= 0:
        return ["death_save"]
    if s.get("initiative"):
        from . import battle

        return battle.options(s)
    if s["custody"]:
        return ["serve", "court"] if daily.enabled(s, "law") and law.available(Party(s)) else ["serve"]
    if s.get("ward"):
        return ["rest", "wait", "look"]
    party = Party(s)
    _, send, recv, _ = mailbox.access(s, party.era())
    return [
        verb
        for verb in (
            *simulation.ACTIONS,
            *(["pet"] if s.get("pet") and pets.at_home(s, s) else []),
            *(["sell"] if appraisals.carried(s) else []),
            *(["handoff"] if handoff.available(s) else []),
            *(["social"] if feed.enabled(party) else []),
            *(["broadcast"] if broadcast.enabled(party) else []),
            *(["crisis"] if world_events.available(party) else []),
            *progression.actions(s),
            *life.ACTIONS,
            "message",
            "reply",
            "shop",
            "purchase",
            "exchange",
            "store",
            "retrieve",
            "jobhunt",
            "schedule",
            "plan",
            *promises.ACTIONS,
            "promise",
            "favor",
            "fulfill",
            "birthday",
            "lesson",
            "drink",
            "wash",
            "encounter",
            "rumor",
            "deny",
            "hush",
            "seed",
            "try",
            "travel",
            "meet",
            "talk",
            "clue",
            "scene",
            "rest",
            "work",
            "quest",
            "faction",
            "conflict",
            "buy",
            "eat",
            "aid",
            "fight",
            "steal",
            "heal",
            "look",
            "wait",
            "finish",
        )
        if barter.allows(s, verb) and daily.allowed(s, verb) and (verb != "jobhunt" or daily.enabled(s, "jobs"))
        and (verb != "promote" or career.ready(s))
        and (verb != "hidehome" or s.get("home"))
        and (verb != "searchhome" or housing.can_search(party, s["name"]))
        and bank.allowed(party, verb)
        and (verb != "court" or law.available(party))
        and not (verb == "message" and send or verb == "reply" and recv)
    ]


def view(s, *, selected=False, lines=None):
    from . import timeline, topic
    from .actors import active, select

    storyline.restore(s)
    party = Party(s)
    battle = initiative.status(s)
    if lines and battle["whose_turn"]:
        battle["combat_label"] = lines["battle_turn"].format(
            number=battle["round_no"], actor=battle["whose_turn"]
        )
    else:
        battle["combat_label"] = ""
    player = active(s)
    focused = s
    if not selected and player != s["name"]:
        focused = dict(s, heroes=dict(s["heroes"]))
        select(focused, player)
    if s.get("awaiting_hero"):
        s = dict(s, name="", role="", hero="", last="")
        player = ""
    if "pending_scene" in s:
        s = s.copy()
        pending = s.pop("pending_scene")
        if lines and pending.get("turn") == s["turn"] and not s.get("narration"):
            s["scene_retry"] = lines["scene_retry"]
    if s.get("choices") and not shift_play.can_answer(s, focused["name"]):
        s = s.copy()
        del s["choices"]
    s = dict(hero_diary.project(s, lines, selected=selected))
    s.pop("_family_notes", None)
    if not daily.enabled(s, "reputation"):
        s["ledger"] = {key: value for key, value in s["ledger"].items()
                       if key not in (knowledge.FACTS, knowledge.FRESH, knowledge.TIES, knowledge.NOTIFIED)}
    elif any(field in s["ledger"] for field in (knowledge.TIES, knowledge.NOTIFIED)):
        ledger = s["ledger"].copy()
        for field in (knowledge.TIES, knowledge.NOTIFIED):
            group = ledger.pop(field, {})
            if s["name"] in group:
                ledger[field] = {s["name"]: group[s["name"]]}
        s["ledger"] = ledger
    if selected and lines and not s.get("awaiting_hero"):
        s["surname_card"] = surnames.card(s, s, lines["surname"])
    s.pop("papers", None)
    s.pop("family_name", None)
    hidden = s.pop("_hiding", {})
    s.pop("_searches", None)
    if s.get("home") and daily.enabled(s, "housing"):
        s["hidden_count"] = len(hidden.get(s["name"], ()))
    if "_work_event" in s:
        s = dict(s)
        del s["_work_event"]
    status = simulation.snapshot(party)
    if deadlines.KEY in party.world():
        ledger = dict(s["ledger"])
        if status["deadlines"]:
            ledger[deadlines.KEY] = status["deadlines"]
        else:
            del ledger[deadlines.KEY]
        s = dict(s, ledger=ledger)
    outfit = ""
    if lines:
        outfit = seasonal.explain(s, status, lines["seasonal"])
        status["datebook"] = datebook.project(Party(focused), status["birthdays"], lines)
    if status["knowledge"]:
        people = dict(s["npcs"])
        for who, rows in status["knowledge"].items():
            if who in people:
                facts = [*people[who].get("facts", []), *(row["факт"] for row in rows)]
                people[who] = dict(people[who], facts=list(dict.fromkeys(facts)))
        s = dict(s, npcs=people)
    phone = mailbox.view(s, party.era(), lines)
    actions = [] if s.get("initiative") and focused["name"] != player else options(focused)
    clinic = {}
    if lines and not s.get("awaiting_hero") and not s.get("ended") and (
        s.get("ward") or ("hospital" in actions and hospital.bill_for(party)[0])
    ):
        clinic["clinic_title"] = lines["panel"]["clinic"]
    if not phone["recv_ok"]:
        s = dict(s, inbox=[], outbox={})
    return text(
        {
            **s,
            **(topic.offer(s, lines) if lines else {}),
            "education_alerts": school_board.alerts(Party(focused), lines["education"]) if lines else [],
            "work_alarm": alarms.next_wake(Party(focused), focused),
            "calendar_card": calendar_actions.choices(Party(focused), lines, actions)[0] if lines else None,
            "shift_card": shift_play.choices(Party(focused), lines["finance"], lines=lines)[0]
            if lines and "shift" in actions and focused.get("shift_play") else None,
            "work_alerts": career.alerts(Party(focused), lines["finance"]) if lines else [],
            "phone": phone,
            "story_line": storyline.line(s, lines) if lines else "",
            "simulation": status,
            "membership": membership.card(Party(focused), lines["membership"]) if lines and "faction" in actions else {},
            "handoff": handoff.card(focused, lines["handoff"]) if lines and "handoff" in actions else {},
            "social": feed.card(Party(focused), lines["social"], "social" in actions) if lines else {},
            "broadcast": broadcast.card(Party(focused), lines["broadcast"], "broadcast" in actions) if lines else {},
            "dilemmas": world_events.card(Party(focused), lines["crises"], "crisis" in actions) if lines else {},
            "justice": law.card(Party(focused), lines["justice"]) if lines and daily.enabled(focused, "law") else {},
            **harvest.brief(party, lines["harvest"] if lines else None),
            **neighborhood.brief(party, lines["neighbors"] if lines else None),
            **household.brief(s, lines["household"] if lines else None),
            **kinship.brief(focused, lines["kinship"] if lines else None, selected=selected),
            **hearsay.brief(focused, status, lines["hearsay"] if lines else None),
            "pet_line": pets.describe(focused, lines["companion"]) if lines else "",
            "hobby_line": hobbies.describe(s, focused, lines["panel"]) if lines else "",
            "wear_status": wear.status(s, lines["panel"]["wear"]) + ([outfit] if outfit else []) if lines else [],
            "revision": s["turn"],
            "scene": scene_runtime.data(party),
            "evidence": investigation.items(party),
            "quests": quests.items(party),
            "conflict": conflicts.data(party),
            "groups": factions.items(party),
            "chronicle": chronicle.recent(party, for_player=True),
            "dialogue": [
                s["world"], s["premise"], s["tone"],
                timeline.last_event(s, lines["panel"]["timeline"]) if lines else s["last"],
            ],
            "lore": daily.lore(s),
            **battle,
            "acting_hero": player,
            "actions": actions,
            **clinic,
        }
    )


class Campaigns:
    if TYPE_CHECKING:
        from ely.core.sqlite_store import SQLiteConnection

        db: SQLiteConnection
        lines: dict

        def selected_campaign(self) -> str: ...
        def _read(self, campaign: str) -> dict | None: ...
        def _read_snapshot(self, campaign: str) -> tuple[str | None, dict | None]: ...
        def _save_new(self, campaign: str, state: dict) -> str: ...
        def gm_state(self, campaign: str) -> str: ...
        def join_sheet(self, campaign, player, hero, role, strong, weak, backstory, hp) -> str: ...

    @tool("List the caller's saved campaigns and current turns.", core=True)
    def gm_list(self) -> str:
        rows = self.db.execute(
            """SELECT campaign, revision, CAST(world AS BLOB),
                      (SELECT ts FROM gm_activity AS a
                       WHERE a.scope=c.scope AND a.campaign=c.campaign
                       ORDER BY a.revision DESC LIMIT 1)
               FROM gm_campaign AS c WHERE scope=? ORDER BY rowid DESC""",
            (current_scope(),),
        ).fetchall()
        result = []
        unavailable = []
        for key, turn, raw, last in rows:
            _, s = decode_world(raw, turn)
            if s is None:
                # Keep the key visible so clients do not discard unsent moves.
                unavailable.append({
                    "key": key, "title": self.lines["unreadable_save"], "hero": "—",
                    "turn": turn, "last": 0, "at_table": False, "unavailable": True,
                    "ended": "", "here": "", "time": "",
                })
                continue
            created = s.get("created_at", 0)
            result.append(
                {
                    "key": key,
                    "title": s.get("title") or s.get("world", key),
                    "hero": "" if s.get("awaiting_hero") else s["name"],
                    "turn": turn,
                    "last": last or (0 if isinstance(created, str) else created),
                    "at_table": s.get("at_table", True) and not s["ended"],
                    "ended": s["ended"],
                    "here": s.get("location", ""),
                    "time": f"{s['hour'] // 24 + 1} · {s['hour'] % 24:02}:{s.get('minute', 0):02}",
                }
            )
        return text({"parties": result + unavailable, "selected": self.selected_campaign()})

    @tool(
        "Create an independent RPG campaign. Supply the player's setting, premise, hero concept and tone. "
        "Invent omitted details in the player's language. For a one-shot set freeplay=false and provide a victory condition in objective.",
        risk=Risk.WRITE,
        core=True,
        name="gm_campaign_create",
    )
    def gm_create(
        self,
        campaign: str,
        world: str = "",
        premise: str = "",
        hero: str = "",
        tone: str = "",
        title: str = "",
        freeplay: bool = True,
        style: str = "",
        era: str = "",
        conduct: str = "",
        player: str = "",
        name: str = "",
        role: str = "",
        strong: str = "",
        weak: str = "",
        backstory: str = "",
        hp: int = 10,
        objective: str = "",
    ) -> str:
        if player or name or strong or weak or role or backstory or hp != 10:
            if (
                not player
                or not name
                or any((world, premise, hero, tone, title, era, style, conduct))
                or objective != ""
                or not freeplay
            ):
                return text({"error": "invalid"})
            return self.join_sheet(
                campaign, player, name, role, strong, weak, backstory, hp
            )
        return self.create_world(
            campaign, world, premise, hero, tone, title, freeplay, style, era, conduct,
            objective=objective,
        )

    def create_world(
        self,
        campaign,
        world="",
        premise="",
        hero="",
        tone="",
        title="",
        freeplay=True,
        style="",
        era="",
        conduct="",
        awaiting_hero=False,
        *,
        setup=None,
        assemble=False,
        idea="",
        objective="",
        map_free=True,
        use_example=True,
    ):
        try:
            key = checked(campaign, 64)
            if not key:
                raise ValueError
            title, era = checked(title, 120), checked(era, 120)
            values = [
                checked(world, 800),
                checked(premise, 1600),
                checked(hero, 400),
                checked(tone, 120),
            ]
            if use_example and not awaiting_hero:
                defaults = self.lines["seeds"].split("|")
                values = [v or default for v, default in zip(values, defaults, strict=True)]
            world, premise, hero, tone = values
            world = world or title or key
            style, conduct = checked(style, 180), checked(conduct, 600)
            if type(map_free) is not bool:
                raise ValueError
            public(" ".join([world, premise, hero, tone, title, style, era, conduct]))
        except (ValueError, TypeError):
            return text({"error": "invalid"})
        actor = hero.split(",")[0].strip() or hero or key
        state = rules.start(actor[:40], "scout")
        for k in ("rescued", "clues", "crisis", "weather", "enemy", "events", "danger"):
            del state[k]
        state.update(
            mode="open",
            awaiting_hero=awaiting_hero,
            created_at=time.time(),
            cast_locale=self.cast_locale,
            seed=key,
            minute=0,
            world=world,
            premise=premise,
            hero=hero,
            tone=tone,
            title=title,
            era=era,
            style=style,
            conduct=conduct,
            map_free=map_free,
            role=hero,
            location=world,
            places=[world],
            npcs={},
            ledger={},
            factions={},
            last=hero,
            bag={"ration": 3, "bandage": 2},
        )
        try:
            storyline.configure(state, freeplay, objective)
        except ValueError:
            return text({"error": "invalid"})
        if setup is not None:
            from . import guidance, story_setup

            try:
                guidance.configure(state, cast=self.casts[self.cast_locale], **setup)
            except ValueError:
                return text({"error": "invalid"})
            count = guidance.PEOPLE[state["population"]][0]
            if setup["model_cast"] and count:
                if self._read(key):
                    return text({"error": "exists"})
                ctx = self.ctx
                people = story_setup.cast(ctx, state, count, guidance.direction(state))
                if self.ctx is not ctx or not people:
                    return text({"error": "cast_unavailable"})
                state["npcs"] = people
        progression.initialize(state, state)
        party = Party(state)
        if setup is not None or assemble or barter.setting(world, premise):
            economy.configure(party, idea)
            if not awaiting_hero:
                economy.fund(state, state)
        if not awaiting_hero and (setup is not None or assemble):
            from . import home_start
            from .wardrobe import stock

            stock(state, state, self.lines)
            home_start.seed(party, state, self.lines, opening=True, idea=idea)
        if premise:
            scene_runtime.record(
                party, "начать|" + tone.replace("|", " ") + "|" + premise.replace("|", " ")
            )
            chronicle.add(party, premise)
        if not freeplay:
            chronicle.add(party, storyline.line(state, self.lines))
        return self._save_new(key, state)

    def _party_facts(self, key, state, *, force=False):
        home = getattr(self.ctx, "home", None)
        notes = [
            n["text"]
            for n in sorted(daily.lore(state), key=lambda x: x["pinned"])
            if n["status"] == "confirmed"
        ]
        recent = list(dict.fromkeys(reversed(notes)))[:12]
        if not home or (not force and not state.get("note_id") and not notes):
            return recent
        identity = party_memory.identity(current_scope(), key)
        try:
            party_memory.sync_notes(home, identity, notes)
            return party_memory.recall(home, identity)
        except (sqlite3.Error, OSError, ValueError):
            return recent

    @tool("Read the recorded facts of this party only.")
    def gm_recall(self, campaign: str) -> str:
        state = self._read(campaign)
        return text(
            {"facts": self._party_facts(campaign, state)}
            if state
            else {"error": "missing"}
        )

    @tool(
        "Continue a campaign as narrator using the actual world, scene, evidence and recent actions. "
        "Narrate only confirmed facts. State the victory condition in a one-shot. Leave a finished story closed."
    )
    def gm_story(self, campaign: str) -> str:
        source, state = self._read_snapshot(campaign)
        if state is None and source is not None:
            return text({"error": "invalid"})
        return self._story_for(campaign, state)

    def _story_for(self, campaign, state, actor=""):
        if not state:
            return text({"error": "missing"})
        if state.get("mode") != "open":
            return self.gm_state(campaign)
        from . import actors, guidance, npc_items

        if actor:
            state = dict(state, heroes=dict(state.get("heroes", {})))
            actors.select(state, actor)
        elif state["history"]:
            actor = state["history"][-1].get("actor")
            if actor in state.get("heroes", {}):
                actors.select(state, actor)
        party = Party(state)
        state = dict(state)
        if state.get("home") and daily.enabled(state, "housing"):
            state["home_plan"] = housing.plan(state["home"], self.lines)
        if mailbox.access(state, party.era())[2]:
            state.pop("inbox", None)
        if not daily.enabled(state, "education"):
            state.pop("education", None)
            state.pop("academy", None)
        if alerts := career.alerts(party, self.lines["finance"]):
            state["work_alerts"] = alerts
        event = state.pop("_work_event", {})
        if event.get("turn") == state["turn"] and career.enabled(state):
            state["work_event"] = event["text"]
        status = simulation.snapshot(party)
        world_events.scene(party, status, self.lines["crises"])
        if posts := feed.scene(party, self.lines["social"]):
            status["social"] = posts
        if channel := broadcast.scene(party, self.lines["broadcast"]):
            status["broadcast"] = channel
        rumors.scene(party, status)
        status.update(household.context(state))
        if notice := surnames.card(state, state, self.lines["surname"])["line"]:
            status["identity_documents"] = notice
            status["surname_choice_by_player_only"] = True
        if state.get("kinship"):
            status["family"] = kinship.context(state)
        status["circles"] = status["circles"][-3:]
        status["witnesses"] = knowledge.witnesses(party, status)
        state["npcs"] = {who: meetings.narrator(npc) for who, npc in state["npcs"].items()}
        seasonal.explain(state, status, self.lines["seasonal"])
        book = datebook.project(party, status["birthdays"], self.lines)
        allowed = options(party.state)
        if "shift" in allowed and (work := shift_play.narration(party, self.lines)):
            state["work_scene"] = work
        card, _ = calendar_actions.choices(party, self.lines, allowed, narrating=True)
        if card:
            state["calendar_actions"] = [row["label"] for row in card["варианты"]]
        status.update(upcoming=book["upcoming"], event_alert=book["alert"])
        if status.get("home"):
            status["home"] = {k: v for k, v in status["home"].items() if k not in {"rooms", "floor"}}
        state["heroes"] = {
            who: {
                k: v for k, v in hero.items()
                if k not in {"inbox", "outbox", "_diary", "_family_notes", "family_name", "papers", "kinship", "relations", "declined_kin", "home", "pet", "education", "academy",
                             "_seen_looks", "features", "look", "cosmetics", "nail_style", "makeup", "marks",
                             "shift_play", "shift_asked", "shift_ends", "crisis_choices", "crises", "crisis_log", "channel"}
            }
            for who, hero in state.get("heroes", {}).items()
        }
        return text(
            {
                k: state[k]
                for k in (
                    "world",
                    "premise",
                    "hero",
                    "tone",
                    "location",
                    "npcs",
                    "factions",
                    "ended",
                    "dead",
                    "hp",
                    "turn",
                    "last",
                    "rolls",
                    "bag",
                    "wounds",
                    "hunger",
                    "heat",
                    "custody",
                    "heroes",
                    "initiative",
                    "enemies",
                    "needs",
                    "inbox",
                    "injuries",
                    "map",
                    "home_plan",
                    "work_event",
                    "hobby",
                    "work_scene",
                    "work_alerts",
                    "calendar_actions",
                    "education",
                    "academy",
                    "diplomas",
                    "qualifications",
                    "economy",
                    "clocks",
                    "gear",
                    "conditions",
                    "look",
                    "form",
                    "freeplay",
                    "objective",
                    "map_free",
                    "title",
                    "style",
                    "era",
                    "conduct",
                )
                if k in state
            }
            | {
                **effects.brief(state), **npc_items.brief(state), **market.brief(party), **pets.brief(state), **harvest.brief(party),
                **neighborhood.brief(party),
                "simulation": status,
                **initiative.status(state),
                "combatants": initiative.upcoming(state),
                "direction": guidance.direction(state),
                "appearance": wear.brief(state),
                "story_line": storyline.line(state, self.lines),
                "achievements": state.get("achievements", []),
                "speech": languages.barrier(party)
                if daily.enabled(state, "languages")
                else "",
                "scene": scene_runtime.data(party),
                "evidence": investigation.items(party),
                "quests": quests.items(party),
                "conflict": conflicts.data(party),
                "memberships": state.get("memberships", {}),
                "groups": factions.items(party),
                "facts": self._party_facts(campaign, state),
                "history": [
                    x for x in state["history"] if x.get("action") != "gm_note"
                ][-12:],
                "canon": chronicle.recent(party, 20, for_player=True),
            }
        )


def advance(old, raw, lines, *, hero="", player_text=None):
    from .actors import active, select

    if not isinstance(hero, str):
        raise ValueError("invalid hero")
    player = active(old)
    hero = hero or player
    focused = old.copy()
    focused["heroes"] = dict(old.get("heroes", {}))
    select(focused, hero)
    order = focused.get("initiative", [])
    if order and hero != player:
        raise ValueError("not this character's turn")
    state = _advance(focused, raw, lines, player_text)
    state["history"][-1]["elapsed_minutes"] = Party(state).total() - Party(focused).total()
    if focused["heroes"]:
        state["history"][-1]["actor"] = focused["name"]
        select(state, old["name"])
        if hero and hero != old["name"]:
            from .actors import PERSONAL

            for field, value in old["heroes"][hero].items():
                if field not in PERSONAL:
                    state["heroes"][hero][field] = deepcopy(value)
    else:
        state.pop("heroes", None)
    if hero == old["name"]:
        regional_names.give(Party(state))
    hero_diary.track(state)
    return state


def _advance(old, raw, lines, player_text=None):
    action = public(checked(raw, 600))
    if not action or old["ended"] or old.get("awaiting_hero"):
        raise ValueError
    state = deepcopy(old)
    storyline.restore(state)
    party = Party(state)
    verb, _, arg = action.partition(" ")
    arg = arg.strip()
    allowed = options(state)
    if verb == "consume":
        event = effects.spoken(player_text or "")
        if not event or arg or "habit" not in allowed or state.get("race") == "android":
            raise ValueError
    elif verb == "hurt":
        report = trauma.reported(player_text or "")
        if not report or arg or "injury" not in allowed:
            raise ValueError
    elif verb == "dine":
        if not player_text or arg or "eat" not in allowed:
            raise ValueError
    elif verb == "pet" and verb not in allowed:
        from . import pet_care

        if (
            not player_text or not state.get("pet") or "travel" not in allowed
            or pet_care.match(state, state, player_text.rstrip(".!。！"), direct=True) != arg
        ):
            raise ValueError
    elif verb not in allowed:
        raise ValueError
    if verb == "shift" and arg.startswith("dress "):
        arg = calendar_actions.dress(party, arg, lines, allowed)
    level = feed.tier(state.get("channel", {}))
    show = broadcast.select(party, arg) if verb == "broadcast" else ""
    post = feed.parse(party, arg) if verb == "social" else None
    state.pop("_work_event", None)
    guild = verb == "faction" and arg.startswith("@")
    if guild:
        state["last"] = membership.perform(party, arg, lines["membership"])
    elif verb == "pet":
        state["last"] = pets.care(state, arg, party.total(), lines["companion"])
    elif verb == "sell":
        state["last"] = appraisals.perform(party, arg, lines)
    elif verb == "handoff":
        state["last"] = handoff.perform(state, arg, lines)
    state["turn"] += 1
    state["ledger"]["ходов"] = state["turn"]
    if verb in ("handoff", "sell", "pet") or guild:
        state["rolls"] = []
        return remember_action(state, party, "membership" if guild else verb)
    if post and post[0] == "guest":
        state["last"] = feed.perform(party, post, lines["social"])
        state["rolls"] = []
        return remember_action(state, party, "social guest")
    if show and show not in broadcast.INTERACTIONS:
        result = broadcast.perform(party, show, lines["broadcast"])
        state["last"] = " · ".join([result, *feed.milestone(party, level, lines["social"]), *world_events.crises(party, lines["crises"])])
        state["rolls"] = []
        return remember_action(state, party, "broadcast " + show)
    if verb == "crisis":
        state["last"] = world_events.decide(party, arg, lines["crises"])
        state["rolls"] = []
        return remember_action(state, party, verb)
    if verb == "finish":
        storyline.close(party, arg, lines)
        return remember_action(state, party, action)
    if verb == "death_save":
        from .table import save_fallen

        if arg:
            raise ValueError
        result = save_fallen(state, state["name"], lines)
        state["rolls"] = result["dice"]
        outcome = lines["save_stood" if result["stood"] else "save_died"]
        state["last"] = f"{lines['move_death_save']} · {result['successes']}/3 · {outcome}"
        initiative.sync(state)
        return remember_action(state, party, action)
    start = party.total()
    episode = None
    if verb == "shift" and arg and not arg.isdigit():
        episode = shift_play.prepare(party, arg, lines["finance"])
    minutes = (
        10 if show or post else
        episode[0] if episode else
        life.duration(party, verb, arg)
        if verb in life.ACTIONS
        else progression.duration(verb, arg)
        if verb in {"train", "cast", "learn", "forget"}
        else simulation.elapsed(
            verb, arg, start=start, freeplay=state["freeplay"], player_text=player_text
        )
    )
    journey = None
    if verb == "travel":
        from . import roads

        arg, journey = roads.depart(party, arg, lines)
        if journey:
            minutes = journey["minutes"]
    if old.get("initiative"):
        minutes = 1
    from . import habit_learning, hero_habits

    queue = list(alarms.pending(party)) if minutes else []
    if verb == "rest":
        for delay, hero, _ in queue:
            if hero is state:
                minutes = min(minutes, delay)
                break
    hours = minutes // 60
    state["hour"], state["minute"] = divmod(start + minutes, 60)
    state["rolls"] = []
    outcome = ""
    if (
        verb in {"meet", "travel", "talk", "scene", "clue", "aid", "finish", "try"}
        and not arg
    ):
        raise ValueError
    if state.get("dead") or state["hp"] <= 0:
        raise ValueError
    if old.get("ward") and verb not in ("look", "wait", "rest"):
        raise ValueError
    if state["custody"] and verb not in ("court", "serve"):
        raise ValueError
    hero_habits.expire(state, party.day)
    habits = hero_habits.run(state, "всегда", labels=lines["routines"])
    leaving = verb == "travel" and hero_habits.at_home(old, old["location"])
    arriving = verb == "travel" and hero_habits.at_home(old, arg)
    if verb == "rest":
        habits.extend(hero_habits.run(state, "перед сном", labels=lines["routines"]))
    elif leaving and not arriving:
        habits.extend(hero_habits.run(state, "перед выходом", labels=lines["routines"]))
    departures = visits.expire(party, lines["visits"])
    daily.routines(state, party.total())
    # Money moves at the end of the action. Close elapsed days against the
    # previous balances first, even if settlement produces no news.
    settled = None
    if party.day > start // 1440 + 1 and (
        verb in bank.OPERATIONS or verb in ("borrow", "rent", "leavehome")
    ):
        settled = life.tick(party, start, lines["finance"], lines["education"])
    if post:
        outcome = feed.perform(party, post, lines["social"])
    elif show:
        outcome = broadcast.perform(party, show, lines["broadcast"])
    elif verb in {"train", "cast", "learn", "forget"}:
        outcome = progression.perform(state, verb, arg, lines)
    elif old.get("initiative") or verb == "encounter":
        from . import battle

        outcome = (
            battle.open_encounter(state, arg)
            if verb == "encounter"
            else battle.run(state, verb, arg)
        )
    elif verb in ("message", "reply"):
        outcome = display.message(party, verb, arg, lines)
    elif verb == "exchange":
        outcome = barter.perform(state, arg, lines["panel"]["goods"])
    elif verb in ("shop", "purchase", "jobhunt", "store", "retrieve"):
        outcome = market.perform(party, verb, arg, lines["finance"])
    elif verb in ("rumor", "rumor_local"):
        subject, _, claim = arg.partition("|")
        outcome = rumors.record(party, subject, claim, public=verb == "rumor")
    elif verb in ("deny", "seed", "hush"):
        outcome = hearsay.perform(party, verb, arg)
    elif episode:
        outcome = episode[1]
        if shift_play.playing(party):
            state["_work_event"] = {"turn": state["turn"], "text": outcome}
    elif verb in life.ACTIONS:
        outcome = life.perform(party, verb, arg, lines["panel"]["goods"], lines=lines)
    elif verb == "plan":
        from . import npc_projects

        who, _, raw = arg.partition("|")
        outcome = npc_projects.change(party, who.strip(), raw)
    elif verb == "schedule":
        outcome = daily.schedule(state, arg)
        daily.routines(state, party.total())
    elif verb in ("drink", "wash", "dine"):
        if arg:
            raise ValueError
    elif verb in {"hurt", "consume"}:
        outcome = ""
    elif verb in simulation.ACTIONS:
        outcome = simulation.perform(party, verb, arg, lines)
    elif verb == "serve":
        if not state["custody"]:
            raise ValueError
        state["custody"] = False
        state["heat"] = 0
    elif verb == "travel":
        roads.learn_walk(state, arg, minutes, journey)
        places = state.get("map", {})
        if journey:
            outcome = journey["label"]
            if journey["via"]:
                outcome += " · " + " → ".join([journey["origin"], *journey["via"], arg])
            if journey.get("event"):
                outcome += " · " + journey["event"]
            if journey["mode"] != journey["requested"]:
                outcome = lines["road_fallback"] + " · " + outcome
        if arg in places:
            places[arg]["visited"] = True
        if arg != state["location"]:
            state.pop("company", None)
        state["location"] = arg
        if arg not in state["places"]:
            state["places"].append(arg)
    elif verb == "meet":
        name, _, motive = arg.partition("|")
        if not name.strip() or name.strip() in (
            state["name"],
            *state["npcs"],
            *state.get("heroes", {}),
        ):
            raise ValueError
        state["npcs"][name.strip()] = {
            "motive": motive.strip(),
            "trust": 0,
            "location": state["location"],
        }
        if scene_runtime.company(state) is not None:
            scene_runtime.set_company(state, "add|" + name.strip(), lines["company"])
        scene_runtime.record(party, "участники|" + name.strip())
    elif verb in promises.ACTIONS:
        outcome = promises.perform(party, verb, arg, lines)
    elif verb in {"promise", "favor", "fulfill", "birthday"}:
        outcome = social.perform(party, verb, arg)
    elif verb == "lesson":
        who, _, language = arg.partition("|")
        outcome = languages.practice(party, who, lesson=True, language=language)
    elif verb == "talk":
        npc = state["npcs"].get(arg)
        if not scene_runtime.present(state, arg):
            raise ValueError
        outcome = (
            languages.practice(party, arg) if daily.enabled(state, "languages") else ""
        )
        if outcome:
            verb = "unheard"
        else:
            if player_text:
                meetings.observe(state, player_text, speaker=state["name"])
                quests.assign_spoken(party, arg, player_text)
            npc.pop("introduced", None)
            npc["trust"] = min(10, npc["trust"] + 1)
            outcome = npc["motive"]
    elif verb in {"quest", "faction", "conflict"}:
        handler = {"quest": quests, "faction": factions, "conflict": conflicts}[verb]
        if not handler.record(party, arg):
            raise ValueError
        outcome = arg
    elif verb == "clue":
        if not investigation.record(party, arg):
            raise ValueError
    elif verb == "scene":
        if not scene_runtime.record(party, arg):
            raise ValueError
    elif verb == "wait":
        outcome = ""
    elif verb == "look":
        place = state.get("map", {}).get(state["location"], {})
        near = [n.name for n in party.near_npcs()]
        outcome = " · ".join(
            filter(
                None,
                [state["location"], place.get("about"), *near, *place.get("exits", [])],
            )
        )
    elif verb == "rest":
        if hours:
            state["hp"] = min(state["max_hp"], state["hp"] + max(1, hours // 2))
    elif verb == "work":
        gain = economy.price(state, 3)
        state["coins"] += gain
        bank.entry(party, verb, gain)
    elif verb == "buy":
        gain = -shop_stock.quote(state, economy.price(state, 3))
        market.checkout(party, state, "ration", -gain, reason=verb)
    elif verb == "heal":
        if not state["bag"].get("bandage"):
            raise ValueError
        outcome = trauma.dress(state, party.total(), 8, arg)
        state["bag"]["bandage"] -= 1
    elif verb in {"aid", "eat"}:
        if not state["bag"].get("ration"):
            raise ValueError
        state["bag"]["ration"] -= 1
        if verb == "eat":
            daily.set_need(state, "голод", 0)
        else:
            state["factions"][arg] = state["factions"].get(arg, 0) + 1
            if arg in factions.items(party):
                factions.record(party, f"отношение|{arg}|+1")
    elif verb in ("fight", "try", "steal"):
        dc = 12 if verb in {"steal", "fight"} else 10
        penalty = (
            illness.penalty(
                party, party.actor, "тело" if verb == "fight" else "ловкость"
            )
            if daily.enabled(state, "illness")
            else 0
        )
        penalty += school.penalty(state, state, "тело" if verb == "fight" else "ловкость")
        die = roll(
            "d20",
            dc - penalty,
            die=(lambda low, high: high)
            if state.get("d20")
            else random.SystemRandom().randint,
        )
        if verb in {"fight", "try", "steal"}:
            conflicts.apply_check(
                party, SimpleNamespace(hero=state["name"], trait=verb, outcome=die)
            )
        state["rolls"] = [
            {"total": die.total, "target": die.target, "success": die.success}
        ]
        outcome = (
            f"{die.total}/{die.target} · "
            + lines["passed" if die.success else "failed"]
        )
        scene_runtime.record(party, "напряжение|" + ("-5" if die.success else "+10"))
        if die.success:
            state["xp"] += 1
            if verb == "steal":
                gain = economy.price(state, 5)
                state["coins"] += gain
                bank.entry(party, verb, gain)
        elif verb == "fight":
            state["hp"] -= 4
            state["wounds"].append(state["turn"])
            state["bleed"] = 1
        elif verb == "steal" and daily.enabled(state, "law"):
            state["heat"] += 1
            state["custody"] = state["heat"] >= 2
    else:
        raise ValueError
    if daily.enabled(state, "law") and verb in {"travel", "fight", "steal"}:
        law.witness(
            party, verb, bool(state["rolls"] and not state["rolls"][0]["success"])
        )
    hospital.injury_clock(
        state, old, minutes, verb,
        infection=daily.enabled(state, "needs") and daily.enabled(state, "illness"),
    )
    if daily.enabled(state, "needs"):
        daily.tick_needs(state, start, party.total(), verb)
        if journey and journey["mode"] == "walk" and minutes >= 20:
            needs = state["needs"]
            needs["усталость"] = min(100, needs["усталость"] + minutes // 10)
    if verb == "hurt":
        trauma.apply_report(state, report, party.total())
        outcome = " · ".join(report)
    elif verb == "consume":
        outcome = effects.apply(party, event, lines["effects"])
    world_events.consequences(party, verb, arg, lines["incidents"])
    rumors.tick(party, start, lines["knowledge"])
    progression.tick(state, start, party.total(), verb)
    news = departures + simulation.tick(party, start, lines)
    news.extend(household.reminders(party, start, verb, lines["household"]))
    news.extend(kinship.events(party, lines["kinship"]))
    news.extend(pets.tick(party, start, lines["companion"]))
    if not barter.active(state) and state.get("stores"):
        news.extend(shop_stock.restock(party, start // 1440 + 1, lines["scene_items"]))
    news.extend(seasonal.tick(party, start, lines["seasonal"]))
    rain = verb == "travel" and weather.raining(party)
    news.extend(wear.tick(state, old, start, party.total(), verb, lines["panel"]["wear"], rain))
    news.extend(alarms.ring(queue, minutes, bool(state.get("heroes"))))
    hero_habits.expire(state, party.day)
    if verb == "rest":
        habits.extend(hero_habits.run(state, "после сна", labels=lines["routines"]))
    elif arriving and not leaving:
        habits.extend(hero_habits.run(state, "дома", labels=lines["routines"]))
    elif verb == "meet":
        habits.extend(hero_habits.run(state, "при встрече", labels=lines["routines"], met=arg.partition("|")[0].strip()))
    trigger = ""
    if verb == "rest":
        trigger = "после сна"
    elif arriving and not leaving:
        trigger = "дома"
    elif leaving and not arriving:
        trigger = "перед выходом"
    if not old.get("initiative"):
        news.extend(habit_learning.observe(state, player_text, party.day, lines, trigger))
    if habits:
        news.append("↻ " + ", ".join(habits)[:600])
    news.extend(broadcast.expire(party, start, verb, lines["broadcast"], lines["crises"]))
    if show or minutes and verb not in {"rest", "wait", "hospital", "serve"}:
        news.extend(broadcast.react(party, show, player_text, lines["broadcast"]))
    if feed.enabled(party):
        news.extend(publicity.tick(party, start, lines["social"]))
        news.extend(competition.tick(party, start, lines["social"]))
    news.extend(feed.milestone(party, level, lines["social"]))
    news.extend(world_events.crises(party, lines["crises"]))
    if settled is None:
        settled = life.tick(party, start, lines["finance"], lines["education"])
    news.extend(settled)
    if practice := school.visit(party, verb, lines["education"]):
        news.append(practice)
    career.visit(party, verb, lines["finance"])
    shift_play.visit(party, verb)
    news.extend(housing.events(party, start, lines["residence"]))
    news.extend(social.tick(party, start, lines))
    news.extend(correspondence.tick(party, start, lines))
    from .appearance import tick as appearance_tick

    appearance_tick(state, start)
    initiative.sync(state)
    if state["hp"] <= 0:
        state["hp"] = 0
        if not old.get("initiative") and not any(
            h["hp"] > 0 for h in state.get("heroes", {}).values()
        ):
            state["ended"] = lines["failed"]
    message_key = "move_injury" if verb == "hurt" else "move_" + verb
    message = lines.get(message_key, lines["move_roll"]).format(
        who=arg.partition("|")[0].strip(), arg=arg, hours=hours
    )
    if post:
        message = lines["social"]["title"]
        action = "social " + post[0]
    if show:
        message = lines["broadcast"]["title"]
        action = "broadcast " + show
    if verb in bank.FAMILY:
        message = lines["finance"][verb]
    if verb == "exchange":
        message = lines["panel"]["barter"]
    if verb in {"work", "buy"} and state.get("economy"):
        message = f"{lines['panel'][verb]} · {gain:+d} {state['economy']['unit']}"
    if verb in {"wait", "rest"} and minutes % 60:
        message = lines[f"move_{verb}_minutes"].format(minutes=minutes)
    if verb == "clue":
        outcome = arg
    news.extend(factions.tick(party, start, party.total()))
    state["last"] = " · ".join(x for x in (message, outcome, *news) if x)
    remember_action(state, party, verb if verb == "hidehome" else action)
    if verb == "unheard":
        state["history"][-1]["unheard"] = True
    if journey:
        state["history"][-1]["journey"] = journey
    return state


def remember_action(state, party, action):
    chronicle.add(party, state["last"])
    state["history"] = [
        *state["history"],
        {
            "turn": state["turn"],
            "action": action,
            "text": state["last"],
            "hour": state["hour"],
            "minute": state["minute"],
        },
    ][-RECENT_TURNS:]
    return state
