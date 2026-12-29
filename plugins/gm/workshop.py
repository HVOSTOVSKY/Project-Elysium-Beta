"""Campaign recipes, local ingredient names and atomic changes to a hero's bag."""

import re
from collections import Counter

from . import inventory, proficiencies

KEYWORDS = {"recipe", "рецепт", "配方", "レシピ"}


def _ingredient(part, bag):
    prefix = re.fullmatch(r"(\d+)\s*(?:x|×|шт\.?)\s*(.+)", part, re.I)
    suffix = re.fullmatch(r"(.+?)\s*[x×]\s*(\d+)", part, re.I)
    if prefix:
        return prefix[2].strip(), int(prefix[1])
    if suffix and part not in bag:
        return suffix[1].strip(), int(suffix[2])
    return part, 1


def register(state, arg, goods=None):
    fields = [part.strip() for part in arg.split("|")]
    if len(fields) not in (3, 4):
        raise ValueError("recipe fields")
    result, raw, minutes = fields[:3]
    skill = fields[3] if len(fields) == 4 else ""
    recipes = state.get("recipes", {})
    if (
        not 2 <= len(result) <= 80 or ";" in result or len(skill) > 80
        or result in recipes or len(recipes) >= 80
        or not minutes.isdecimal() or not 1 <= int(minutes) <= 1440
    ):
        raise ValueError("invalid recipe")
    aliases = {v.casefold(): k for k, v in (goods or {}).items()}
    inputs = Counter()
    for part in raw.split(";"):
        item, count = _ingredient(part.strip(), state["bag"])
        if item not in state["bag"] and item not in state.get("things", {}):
            item = aliases.get(item.casefold(), item)
        inputs[item] += count
        if not item or item == result or count < 1 or inputs[item] > inventory.STACK_MAX:
            raise ValueError("invalid ingredient")
    state.setdefault("recipes", {})[result] = {
        "inputs": dict(inputs), "minutes": int(minutes), "skill": skill,
    }
    return result


def _trained(state, skill):
    if not skill:
        return True
    skills = state.get("skills", {})
    canonical, _ = proficiencies.lookup(skills, skill)
    return canonical in skills or proficiencies.level_for(
        skills, state.get("levels", {}), canonical
    ) > 0


def _preview(state, result, recipe):
    if not _trained(state, recipe["skill"]):
        return None, "skill"
    pending = {"bag": state["bag"].copy()}
    for item, count in recipe["inputs"].items():
        if not 0 < count <= pending["bag"].get(item, 0):
            return None, "missing"
        inventory.consume(pending, item, count)
    try:
        inventory.give(state, pending, result)
    except ValueError:
        return None, "full"
    return pending, ""


def make(state, result):
    recipe = state.get("recipes", {}).get(result)
    if not recipe:
        raise ValueError("unknown recipe")
    pending, reason = _preview(state, result, recipe)
    if not pending:
        raise ValueError(reason)
    state.update(pending)
    return result


def card(state, labels):
    if "craft" not in state["actions"]:
        return {}
    t = labels["workshop"]
    goods = labels["goods"]
    rows = []
    for result, recipe in state.get("recipes", {}).items():
        _, reason = _preview(state, result, recipe)
        summary = [
            f"{goods.get(k, k)} {state['bag'].get(k, 0)}/{n}"
            for k, n in recipe["inputs"].items()
        ]
        summary.append(f"{recipe['minutes']} {t['minutes']}")
        if recipe["skill"]:
            summary.append(recipe["skill"])
        if reason:
            summary.append(t[reason])
        rows.append({"name": result, "summary": " · ".join(summary), "ready": not reason})
    return {
        **t, "recipes": rows,
        "materials": [
            {"name": k, "label": goods.get(k, k), "count": n}
            for k, n in state["bag"].items() if n
        ],
    }


def command(state, action, data):
    if action == "workshop_add" and isinstance(data.get("recipe"), str):
        return "recipe " + data["recipe"]
    result = data.get("item")
    if (
        action == "workshop_make" and isinstance(result, str)
        and result in state.get("recipes", {})
    ):
        return "craft " + result
    raise ValueError("unknown workshop action")
