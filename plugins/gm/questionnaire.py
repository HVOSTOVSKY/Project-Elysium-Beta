"""A private, revision-bound character interview shared by chat and Telegram."""

import json
import secrets

from ely.core.scope import current_scope

from . import drafts
from .attributes import TRAIT_BY_WORD
from .campaigns import text
from .saving import SaveBusy, saving
from .table import TRAITS, actor_names, name, owned_hero, require


def _value(raw, answers, state, labels):
    step = len(answers)
    value = name(raw, (40, 500, 50, 50, 1200)[step])
    if step == 0:
        taken = [*state["npcs"]]
        if not state.get("awaiting_hero"):
            taken.extend(actor_names(state))
        if value.casefold() in {k.casefold() for k in taken}:
            return None, labels["sheet_taken"]
    if step in {2, 3}:
        value = TRAIT_BY_WORD.get(value.casefold())
        if not value:
            return None, labels["sheet_invalid"]
        if step == 3 and value == answers[2]:
            return None, labels["sheet_different"]
    return value, ""


def _display(answers, labels):
    values = answers.copy()
    for step in range(2, min(4, len(answers))):
        values[step] = labels["sheet_traits"][TRAITS.index(values[step])]
    return values


def _page(key, player, token, answers, labels, menu, title):
    step = len(answers)
    lines = [labels["sheet_title"] + " · " + (title if menu else key)]
    if player:
        lines.append(labels["sheet_player"] + " · " + player)

    def button(verb, value="", caption=""):
        return menu.button(
            "sheet",
            key,
            [verb, token, value],
            caption=caption or labels["sheet_" + verb],
        )

    controls = []
    if step < 5:
        lines.append(f"{step + 1}/5 · " + labels["sheet_questions"][step])
        if step in (2, 3):
            choices = [
                title
                for title, key_name in zip(labels["sheet_traits"], TRAITS, strict=True)
                if step == 2 or key_name != answers[2]
            ]
            if menu:
                for i in range(0, len(choices), 2):
                    menu.row(
                        *(
                            button("answer", title, title)
                            for title in choices[i : i + 2]
                        )
                    )
            else:
                lines.append(" · ".join(choices))
        if not menu or step not in (2, 3):
            if menu:
                menu.reply_prefix = (
                    f"/gm compose sheet:{token}:{key.encode().hex()}"
                    if " " in key or "|" in key
                    else f"/gm answer {key} {token}"
                )
                lines.append(labels["sheet_reply"])
            else:
                lines.append(f"{labels['sheet_answer']} → /gm answer {key} {token} …")
    else:
        lines.extend(
            f"{field} · {value}"
            for field, value in zip(
                labels["sheet_fields"], _display(answers, labels), strict=True
            )
        )
        controls.append("save")
    if answers:
        controls.append("back")
    controls.append("cancel")
    if menu:
        menu.row(*(button(verb) for verb in controls))
    else:
        lines.extend(
            f"{labels['sheet_' + verb]} → /gm {verb} {key} {token}" for verb in controls
        )
    return "\n".join(lines)


def _edit(game, key, state, verb, token, value, labels, menu):
    db = game.db
    title = state["title"] or state["world"]
    owner = drafts.address(menu), key
    row = db.execute(
        "SELECT revision,token,player,answers FROM gm_sheet_drafts WHERE scope=? AND campaign=?",
        owner,
    ).fetchone()
    current = row and row[0] == state["turn"]
    if verb == "sheet":
        requested = (value or "").strip()
        if current:
            _, token, player, data = row
            if requested and player != requested and not menu:
                return labels["sheet_resume"] + f" → /gm sheet {key}"
            return _page(key, player, token, json.loads(data), labels, menu, title)
        player = name(requested, 60) if requested else ""
        if player and owned_hero(state, player):
            return labels["sheet_owned"]
        answers = []
    else:
        if not current or token != row[1]:
            return labels["stale"]
        require(bool(value) == (verb == "answer"))
        _, token, player, data = row
        answers = json.loads(data)
        if verb == "answer":
            require(len(answers) < 5)
            try:
                value, error = _value(value, answers, state, labels)
            except ValueError:
                value, error = None, labels["sheet_invalid"]
            if error:
                return error + "\n" + _page(key, player, token, answers, labels, menu, title)
            answers.append(value)
        elif verb == "back":
            require(answers)
            answers.pop()
        elif verb in {"cancel", "save"}:
            if verb == "save":
                require(len(answers) == 5)
                player = player or answers[0]
                if owned_hero(state, player):
                    if menu:
                        return labels["sheet_owned"] + "\n" + _page(
                            key, player, token, answers, labels, menu, title
                        )
                    return labels["sheet_owned"] + f"\n/gm cancel {key} {token}"
                result = json.loads(
                    game._join(
                        key, player, *answers, 10, group=not state.get("awaiting_hero")
                    )
                )
                if "error" in result:
                    return labels[result["error"]]
            db.execute(
                "DELETE FROM gm_sheet_drafts WHERE scope=? AND campaign=?", owner
            )
            if verb == "save" and owner[0] != current_scope():
                # Only another questionnaire save can advance a parallel interview.
                db.execute(
                    "UPDATE gm_sheet_drafts SET revision=? WHERE campaign=? "
                    "AND revision=? AND instr(scope,?)=1",
                    (result["revision"], key, state["turn"], drafts.prefix(current_scope())),
                )
            if verb == "cancel":
                if menu:
                    menu.row(menu.button("parties"))
                return labels["sheet_removed"]
            if menu:
                menu.scene(key, json.loads(game.gm_state(key)))
                return f"{labels['sheet_added']} · {answers[0]}"
            return f"{labels['sheet_added']} · {answers[0]}\n/gm party {key}"
        else:
            raise ValueError("invalid sheet command")
    token = secrets.token_hex(4)
    db.execute(
        "INSERT OR REPLACE INTO gm_sheet_drafts(scope,campaign,revision,token,player,answers) "
        "VALUES(?,?,?,?,?,?)",
        (*owner, state["turn"], token, player, text(answers)),
    )
    return _page(key, player, token, answers, labels, menu, title)


def run(game, command, labels, menu, *, revision=None):
    try:
        if command.split(maxsplit=1)[0] in {"party", "sheet"}:
            front, sep, fields = command.partition("|")
            verb, key = front.split()
            token, value = "", fields if sep else None
        else:
            verb, key, *args = command.split(maxsplit=3)
            token = args[0] if args else ""
            value = args[1] if len(args) > 1 else None
    except (IndexError, ValueError):
        return labels["invalid"]
    return perform(game, key, verb, labels, menu, token=token, value=value, revision=revision)


def perform(game, key, verb, labels, menu, *, token="", value=None, revision=None, adding=False):
    try:
        require(name(key, 64) == key)
        with saving(game.db, "gm.questionnaire"):
            # Reserve the draft before reading its token so two clients cannot both advance it.
            if (verb != "party" or value is not None) and not game.db.in_transaction:
                game.db.execute("BEGIN IMMEDIATE")
            if verb == "party" and value is not None:
                values = [v.strip() for v in value.split("|")]
                require(len(values) in (1, 2) and values[0])
                result = json.loads(
                    game.gm_party(
                        key, title=values[0], tone=values[1] if len(values) == 2 else ""
                    )
                )
                if "error" in result:
                    return labels[result["error"]]
                verb, value = "sheet", None
            state = game._read(key)
            if not state:
                return labels["missing"]
            if revision is not None and (
                revision != state["turn"] or (not adding and not state.get("awaiting_hero"))
            ):
                return labels["stale"]
            if state.get("mode") != "open":
                return labels["illegal"]
            if verb == "party":
                sheet = json.loads(game.gm_sheet(key))
                lines = [state["title"] or state["world"], state["tone"]]
                lines.extend(
                    f"{hero['name']} · {hero['hp']}/{hero['max_hp']}"
                    for hero in sheet["heroes"]
                )
                if menu and not state.get("awaiting_hero"):
                    menu.scene(key, json.loads(game.gm_state(key)))
                if state.get("awaiting_hero"):
                    if menu:
                        menu.row(menu.button("resume_sheet", key, revision=state["turn"],
                                             caption=labels["sheet_resume"]))
                    else:
                        lines.append(f"/gm sheet {key}")
                return "\n".join(lines)
            if state.get("ended") or state.get("initiative"):
                return labels["illegal"]
            return _edit(game, key, state, verb, token, value, labels, menu)
    except SaveBusy:
        return labels["save_busy"]
    except (TypeError, ValueError):
        return labels["invalid"]
