"""Transactional campaign tools. Each caller sees only their own world."""

import json
import random
import threading
import tomllib
from pathlib import Path

from ely.core.scope import current_scope
from ely.i18n import pack
from ely.kernel import Manifest, Plugin, Risk, tool

from . import (
    campaigns,
    career,
    currency,
    journal,
    meals,
    promises,
    quests,
    recap,
    routines,
    rules,
    scene_reports,
    school,
    shift_play,
)
from .album import Album
from .director import Director
from .lessons import LessonBook
from .panel import Panel
from .rewind import Rewind
from .saving import SaveBusy, decode_world, json_write, saving
from .selection import Selection
from .session import GameSession


def encode(**data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def card(state, lines):
    if state.get("mode") == "open":
        return campaigns.view(state, lines=lines)
    scene = [lines[key] for key in [*state["events"], state["ended"]] if key in lines]
    return encode(
        **state,
        dialogue=scene,
        revision=state["turn"],
        actions=rules.actions(state),
        market_price=rules.price(state),
    )


class GameMaster(Selection, Album, Rewind, Panel, GameSession, Director, Plugin):
    manifest = Manifest(
        name="gm",
        version="1.0.0",
        provides=[
            "tool:gm_act",
            "tool:gm_attack",
            "tool:gm_backstory",
            "tool:gm_body",
            "tool:gm_bonuses",
            "tool:gm_campaign_attack",
            "tool:gm_campaign_backstory",
            "tool:gm_campaign_body",
            "tool:gm_campaign_bonuses",
            "tool:gm_campaign_check",
            "tool:gm_campaign_clock",
            "tool:gm_campaign_combat",
            "tool:gm_campaign_combat_end",
            "tool:gm_campaign_craft",
            "tool:gm_campaign_create",
            "tool:gm_campaign_damage",
            "tool:gm_campaign_death_save",
            "tool:gm_campaign_enemies",
            "tool:gm_campaign_enemies_clear",
            "tool:gm_campaign_enemy",
            "tool:gm_campaign_form",
            "tool:gm_campaign_freeplay",
            "tool:gm_campaign_hero",
            "tool:gm_campaign_item",
            "tool:gm_campaign_look",
            "tool:gm_campaign_mode",
            "tool:gm_campaign_note",
            "tool:gm_campaign_npc",
            "tool:gm_campaign_npcs",
            "tool:gm_campaign_party",
            "tool:gm_campaign_place",
            "tool:gm_campaign_places",
            "tool:gm_campaign_portrait",
            "tool:gm_campaign_resources",
            "tool:gm_campaign_revive",
            "tool:gm_campaign_scene",
            "tool:gm_campaign_sheet",
            "tool:gm_campaign_sheet_show",
            "tool:gm_campaign_skill",
            "tool:gm_campaign_thing",
            "tool:gm_campaign_things",
            "tool:gm_campaign_title",
            "tool:gm_campaign_traits",
            "tool:gm_campaign_turn",
            "tool:gm_campaign_use",
            "tool:gm_campaign_wear",
            "tool:gm_check",
            "tool:gm_clock",
            "tool:gm_combat",
            "tool:gm_combat_end",
            "tool:gm_craft",
            "tool:gm_create",
            "tool:gm_damage",
            "tool:gm_death_save",
            "tool:gm_enemies",
            "tool:gm_enemies_clear",
            "tool:gm_enemy",
            "tool:gm_form",
            "tool:gm_freeplay",
            "tool:gm_hero",
            "tool:gm_item",
            "tool:gm_list",
            "tool:gm_look",
            "tool:gm_mode",
            "tool:gm_narrate",
            "tool:gm_note",
            "tool:gm_npc",
            "tool:gm_npcs",
            "tool:gm_party",
            "tool:gm_place",
            "tool:gm_places",
            "tool:gm_portrait",
            "tool:gm_recall",
            "tool:gm_resources",
            "tool:gm_revive",
            "tool:gm_roll",
            "tool:gm_scene",
            "tool:gm_select",
            "tool:gm_sheet",
            "tool:gm_sheet_show",
            "tool:gm_skill",
            "tool:gm_start",
            "tool:gm_state",
            "tool:gm_story",
            "tool:gm_thing",
            "tool:gm_things",
            "tool:gm_title",
            "tool:gm_traits",
            "tool:gm_turn",
            "tool:gm_use",
            "tool:gm_wear",
        ],
    )

    def for_campaign(self, key):
        from .classic import ClassicParty

        return ClassicParty(self, key)

    def setup(self, ctx):
        self._scene_lock = threading.Lock()
        self._scenes_running: set[tuple[str, str, int]] = set()
        with Path(__file__).with_name("voices.toml").open("rb") as stream:
            voices = tomllib.load(stream)
        locale = getattr(getattr(ctx, "cfg", None), "locale", None)
        language = locale if locale in voices else "en"
        self.lines = voices[language]
        self.condition_prefixes = tuple(v["move_consume"] + " · " for v in voices.values())
        self.bag_types = pack(language)["game"]["bag_types"]
        from .housing import ROOMS

        self.lines["_work_outfits"] = tuple(v["wardrobe"]["work"].casefold() for v in voices.values())
        self.lines["_room_aliases"] = {
            title.casefold(): key
            for voice in voices.values()
            for key, title in zip(ROOMS, voice["residence"]["rooms"], strict=True)
        }
        self.lines["wardrobe"]["condition"] = self.lines["panel"]["wear"]
        labels = pack(language)
        self.game_labels = labels["game"]
        self.lines["save_errors"] = {
            key: labels["game"][key] for key in ("save_busy", "scene_busy")
        }
        self.lines["sheet_mismatch"] = labels["workstation"]["gm_sheet_mismatch"]
        self.lines["panel"]["weather"] = labels["mini"]["gm_weather"]
        self.lines["recovery"].update(
            times=labels["game"]["habit_times"],
            enable=labels["game"]["habit_enable"],
            disable=labels["game"]["habit_disable"],
            templates=labels["game"]["habit_templates"],
            all=labels["game"]["habit_all"],
            add=labels["game"]["habit_add"],
            remove=labels["game"]["habit_delete"],
            when=labels["game"]["habit_when"],
            what=labels["game"]["habit_what"],
        )
        self.lines["topics"] = labels["mini"]["gm_themes"]
        ui = labels["workstation"]
        self.lines["setup"] = {
            "routes": ui["gm_new_routes"],
            "consent": ui["gm_new_consent"],
            "auto": ui["gm_new_auto"],
            "narration": ui["gm_master_storytelling"],
            "tones": {
                "пополам": ui["gm_new_balanced"],
                "всерьёз": ui["gm_new_serious"],
                "комедия": ui["gm_new_comic"],
            },
        }
        self.lines["topic_groups"] = {
            "Жанр": labels["workstation"]["gm_new_genre"],
            "Мир": labels["workstation"]["gm_sheet_world"],
            "Сюжет": labels["workstation"]["gm_new_plot"],
        }
        self.lines["master_labels"] = {
            key: labels["workstation"]["gm_master_" + key]
            for key in (
                "race", "ancestry_fields", "ancestry_clear", "ancestry_signs",
                "advance", "resume", "pause", "back_stage", "revert", "previous",
                "transform", "one_day", "three_days", "instant_change", "era", "currency",
                "party", "mode", "cast", "style", "default_style", "topics", "pace",
            )
        }
        self.lines["master"].update(
            presets=labels["game"]["builder"]["styles"],
            people=labels["mini"]["gm_people"],
        )
        from .habit_learning import ACTIONS

        practice = self.lines["practice"]
        self.lines["routines"].update({k: practice[k] for k in ACTIONS if k in practice})
        self.lines["panel"]["timeline"]["habit"] = self.lines["changes"]["habit"]
        self.lines["changes"].update(
            hp=labels["workstation"]["gm_hero_health"],
            mana=labels["game"]["table_fields"]["mana"],
            money=labels["game"]["table_fields"]["money"],
        )
        self.casts = {lang: lines["cast"] for lang, lines in voices.items()}
        self.cast_locale = locale if locale in self.casts else "ru"
        self.ctx = ctx
        self.app = None
        self.install_session_calls()
        self.db = ctx.store.db
        with self.db.transaction("gm.setup"):
            self.lessons = LessonBook(self.db, self.lines["study"])
            self.setup_sessions()
            self.setup_rewind()
            self.setup_album()
            self.db.execute("""CREATE TABLE IF NOT EXISTS gm_campaign(
              scope TEXT, campaign TEXT, revision INTEGER NOT NULL, world TEXT NOT NULL,
              PRIMARY KEY(scope,campaign))""")
            self.setup_session_cleanup()
            self.setup_receipts()
            self.setup_selection()
            journal.setup(self.db)
            from .canon_review import Reviews

            self.reviews = Reviews(self)

    def teardown(self):
        super().teardown()
        try:
            if hasattr(self, "reviews"):
                self.reviews.close()
        finally:
            if hasattr(self, "_album_lock"):
                self._stop_album()

    @tool(
        "Start The Salt Ward under siege. Choose guard, medic or scout. Use the player's chosen name.",
        risk=Risk.WRITE,
        core=True,
    )
    def gm_start(self, campaign: str, name: str, role: str) -> str:
        if (
            not isinstance(campaign, str)
            or not campaign.strip()
            or len(campaign) > 64
            or not campaign.isprintable()
        ):
            return encode(error="invalid")
        try:
            state = rules.start(name, role)
        except (TypeError, AttributeError, ValueError):
            return encode(error="invalid")
        return self._save_new(campaign, state)

    @json_write
    def _save_new(self, campaign, state):
        if self.ctx is None:
            return encode(error="offline")
        with saving(self.db, "gm.create"):
            saved = self.db.execute(
                "INSERT OR IGNORE INTO gm_campaign VALUES(?,?,0,?)",
                (current_scope(), campaign, encode(**state)),
            )
            if not saved.rowcount:
                return encode(error="exists")
            return card(state, self.lines)

    def _read(self, campaign):
        return self._read_snapshot(campaign)[1]

    def _read_snapshot(self, campaign):
        """Keep the stored text for conditional writes, including narration within a turn."""
        if not isinstance(campaign, str):
            return None, None
        row = self.db.execute(
            "SELECT CAST(world AS BLOB), revision FROM gm_campaign WHERE scope=? AND campaign=?",
            (current_scope(), campaign),
        ).fetchone()
        if not row:
            return None, None
        source, state = decode_world(*row)
        if state is not None and state.get("mode") == "open":
            from . import appearance, kinship, npc_cards

            campaigns.storyline.restore(state)
            appearance.restore(state)
            npc_cards.restore(state)
            kinship.restore(state)
            routines.restore(campaigns.Party(state))
        return source, state

    @tool(
        "Read the campaign and legal actions. Narrate only recorded outcomes, including injuries and consequences.",
        risk=Risk.SAFE,
        core=True,
    )
    def gm_state(self, campaign: str) -> str:
        source, state = self._read_snapshot(campaign)
        if state is None:
            return encode(error="missing" if source is None else "invalid")
        state.update(self.reviews.view(campaign, state))
        return card({**state, **recap.visible(self, campaign, state)}, self.lines)

    def item_info(self, state, item):
        from . import appraisals
        from .inventory import describe

        details = describe(state, item, self.bag_types)
        if "sell" in state.get("actions", ()) and (price := appraisals.carried(state).get(item)):
            unit = state.get("economy", {}).get("unit", "")
            details["sell_label"] = f"{self.lines['scene_items']['sell']} · {price} {unit}".strip()
        return details

    def actor_state(self, campaign, hero):
        from .actors import active, select

        source, state = self._read_snapshot(campaign)
        if state is None:
            return encode(error="missing" if source is None else "invalid")
        if state.get("mode") == "open":
            select(state, active(state) if hero == "" else hero)
            state.update(self.reviews.view(campaign, state))
            state.update(recap.visible(self, campaign, state, state["name"]))
            return campaigns.view(state, selected=True, lines=self.lines)
        select(state, hero)
        return card(state, self.lines)

    @tool(
        "Resolve one action chosen by the player using the current revision. Only use finish when the player explicitly requests an ending. Never retry a stale action or invent dice results.",
        risk=Risk.WRITE,
        core=True,
    )
    def gm_act(self, campaign: str, action: str, revision: int) -> str:
        return self._resolve_turn(campaign, action, revision)

    @json_write
    def _resolve_turn(self, campaign, action, revision, *, player_text=None, hero="", narrate=True,
                      preview=None, clinic_quote=None, _expected_world=None):
        if self.ctx is None:
            return encode(error="offline")
        with saving(self.db, "gm.turn"):
            source, old = self._read_snapshot(campaign)
            if _expected_world is not None and source != _expected_world:
                return encode(error="stale")
            if old is None:
                return encode(error="missing" if source is None else "invalid")
            if type(revision) is not int or old["turn"] != revision:
                return encode(error="stale")
            try:
                if clinic_quote is not None:
                    from .display import confirmed_treatment

                    if old.get("mode") != "open":
                        return encode(error="stale")
                    action = confirmed_treatment(old, hero, action, clinic_quote, self.lines)
                    if not action:
                        return encode(error="stale")
                if old.get("mode") == "open":
                    if isinstance(action, str) and action.strip().partition(" ")[0] == "hidehome":
                        player_text = None
                        narrate = False
                        action = action.strip()
                    state = campaigns.advance(
                        old, action, self.lines, hero=hero, player_text=player_text
                    )
                    state.pop("narration", None)
                    state.pop("choices", None)
                    if player_text:
                        state["history"][-1].update(action=player_text, resolved=action)
                else:
                    if hero and hero != old["name"]:
                        raise ValueError("unknown hero")
                    state = rules.resolve(old, action, random.SystemRandom())
            except ValueError:
                return encode(
                    error="illegal",
                    actions=json.loads(card(old, self.lines))["actions"],
                )
            requested = (player_text and narrate) or state.get("play_mode") == "narrated"
            if state.get("mode") == "open" and (
                action.startswith(("visit ", "court ", "hidehome ", "crisis ", "broadcast ", "social ", "faction @", "handoff ", "sell ",
                                   "shop ", "purchase ", "pet ")) or action in {"searchhome", "shop"}
                or shift_play.menu_action(action)
                or (not narrate and not player_text and action.partition(" ")[0] in promises.ACTIONS)
            ):
                requested = False
            state.pop("pending_scene", None)
            if requested and state.get("mode") == "open":
                observed = (
                    not old.get("initiative")
                    and action.partition(" ")[0] in {"talk", "look", "try", "work", "travel", "dine"}
                    and not state["history"][-1].get("unheard")
                    and all(roll.get("success") for roll in state.get("rolls", []))
                )
                state["pending_scene"] = {
                    "turn": state["turn"],
                    "progress": bool(player_text and observed),
                    "observe": observed,
                }
            saved_turn = encode(**state)
            if len(saved_turn) > 500_000:
                return encode(error="invalid")
            updated = self.db.execute(
                "UPDATE gm_campaign SET world=?, revision=revision+1 "
                "WHERE scope=? AND campaign=? AND revision=? AND world=?",
                (saved_turn, current_scope(), campaign, revision, source),
            )
            if not updated.rowcount:
                return encode(error="stale")
            self.track_turn(campaign, revision + 1)
            if old.get("mode") == "open":
                self.remember_turn(campaign, old, state)
                self.capture_turn(campaign, old, state)
            # A local projection failure must roll back the move and its receipt.
            if not requested:
                return card(state, self.lines)
        return self._complete_scene(campaign, state, saved_turn, preview)

    def retry_narration(self, campaign, revision, *, preview=None):
        if not isinstance(campaign, str) or type(revision) is not int:
            return encode(error="invalid")
        row = self.db.execute(
            "SELECT CAST(world AS BLOB) FROM gm_campaign WHERE scope=? AND campaign=? AND revision=?",
            (current_scope(), campaign, revision),
        ).fetchone()
        if not row:
            return encode(error="stale")
        source, state = decode_world(row[0], revision)
        if state is None:
            return encode(error="invalid")
        if (state.get("pending_scene", {}).get("turn") != revision
                or state.get("turn") != revision or state.get("narration")):
            return encode(error="stale")
        return self._complete_scene(campaign, state, source, preview, retry=True)

    def _complete_scene(self, campaign, state, saved_turn, preview, *, retry=False):
        token = (current_scope(), campaign, state["turn"])
        ctx = self.ctx

        def interrupted():
            # The move was committed before inference. Only its prose needs a retry.
            saved = json.loads(saved_turn)
            saved["narration_error"] = "offline"
            return card(saved, self.lines)

        def unsaved(reason):
            source, current = self._read_snapshot(campaign)
            if current is None:
                return encode(error="missing")
            if any(current.get(k) != state.get(k) for k in ("seed", "created_at")):
                return encode(error="stale")
            current["narration_error"] = reason if source == saved_turn else "stale"
            return card(current, self.lines)

        with self._scene_lock:
            if ctx is None:
                return interrupted()
            if token in self._scenes_running:
                return encode(error="stale")
            self._scenes_running.add(token)
        try:
            if retry:
                current = self.db.execute(
                    "SELECT 1 FROM gm_campaign WHERE scope=? AND campaign=? AND revision=? AND world=?",
                    (*token, saved_turn),
                ).fetchone()
                if not current:
                    return encode(error="stale")
            raw = self._narrate(campaign, preview, expected=state["turn"], expected_world=saved_turn)
            if self.ctx is not ctx:
                return interrupted()
            result = json.loads(raw)
            if result.get("revision") != state["turn"]:
                return unsaved(result.get("error", "stale"))
            pending = state.pop("pending_scene", {})
            state["narrations"] = state.get("narrations", 0) + 1
            state["narration"] = result["narration"]
            if result.get("choices") and not state.get("ended"):
                state["choices"] = result["choices"]
            last = state["history"][-1]
            last["text"] = result["narration"]
            if pending.get("progress"):
                party = campaigns.Party(state)
                quests.progress(party, result["narration"], last["action"])
                meals.apply(party, last, self.lines)
            currency.settle(state, result["narration"])
            if pending.get("observe", pending.get("progress")):
                from . import (
                    attitudes,
                    contact_identity,
                    contact_looks,
                    family_scene,
                    gathering,
                    household,
                    meetings,
                    npc_dialogue,
                    npc_items,
                    npc_mood,
                    pet_care,
                )

                receipts = npc_items.observe(
                    state, last, self.lines["panel"]["goods"], inventory_labels={**self.lines["scene_items"], "family": self.lines["finance"]["family_cash"]}
                )
                receipts.extend(gathering.observe(
                    campaigns.Party(state), last["text"], self.lines["harvest"]
                ))
                receipts.extend(pet_care.observe(
                    campaigns.Party(state), last, self.lines["companion"]
                ))
                receipts.extend(family_scene.observe(campaigns.Party(state), last, self.lines["kinship"]))
                receipts.extend(household.observe(campaigns.Party(state), last["text"], self.lines["household"]))
                renamed = contact_identity.reveal(
                    state, scene_reports._OPTIONS.split(result["narration"], 1)[0],
                    said=last["action"] if pending.get("progress") else "",
                )
                meetings.observe(state, result["narration"])
                npc_dialogue.observe(state, result["narration"])
                receipts.extend(npc_mood.observe(
                    campaigns.Party(state), result["narration"], self.lines["knowledge"]
                ))
                receipts.extend(scene_reports.notice(
                    campaigns.Party(state), last, self.lines["incidents"], self.lines["visits"],
                    self.lines["residence"], self.lines["neighbors"]
                ))
                receipts.extend(contact_looks.observe(state, last, self.lines["meetings"]))
                receipts.extend(attitudes.observe(state, result.get("attitudes", []), self.lines["meetings"], renamed=renamed))
                for event in receipts:
                    last["text"] += "\n" + event
                    state["narration"] = last["text"]
                    campaigns.chronicle.add(campaigns.Party(state), event)
            school.feedback(state, last.get("actor", state["name"]), result["narration"], labels=self.lines["education"])
            career.feedback(state, last.get("actor", state["name"]), result["narration"])
            payload = encode(**state)
            if self.ctx is not ctx:
                return interrupted()
            with saving(self.db, "gm.narration"):
                if self.ctx is not ctx:
                    return interrupted()
                too_large = len(payload) > 500_000
                if too_large or not self.db.execute(
                    "UPDATE gm_campaign SET world=? WHERE scope=? AND campaign=? AND revision=? AND world=?",
                    (payload, *token, saved_turn),
                ).rowcount:
                    return unsaved("invalid" if too_large else "stale")
                self._clear_scene_proposals(campaign)
                self.reviews.clear(campaign)
                self.finish_capture(campaign, state)
            self.reviews.schedule(campaign, state, payload, result["narration"])
            state.update(self.reviews.view(campaign, state))
            return card(state, self.lines)
        except SaveBusy:
            current = json.loads(saved_turn)
            current["narration_error"] = "scene_busy"
            return card(current, self.lines)
        finally:
            with self._scene_lock:
                self._scenes_running.discard(token)
