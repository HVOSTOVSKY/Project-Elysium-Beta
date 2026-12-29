"""Manage named model and LoRA selections shared by the studio and private chat."""
from __future__ import annotations

import copy
import math
import threading

from .registry import MAX_STACK, compatible

KEY = "imagegen_bundles"
MAX_SAVED = 30

class ImageBundles:
    def __init__(self, store, registry) -> None:
        self.store = store
        self.registry = registry
        self._lock = threading.Lock()

    def state(self) -> dict:
        raw = self.store.user_setting("global", KEY, {})
        if not isinstance(raw, dict):
            raw = {}
        return {"active": copy.deepcopy(raw.get("active") if isinstance(raw.get("active"), dict) else {}),
                "active_name": str(raw.get("active_name") or ""),
                "saved": copy.deepcopy(raw.get("saved") if isinstance(raw.get("saved"), list) else [])}

    def active(self) -> dict:
        return self.state()["active"]

    def _selection(self, model: str, loras: list) -> dict:
        model = str(model or "").strip()

        models = self.registry.models()
        chosen = next((e for e in models if e.name == model), None) or next(
            (e for e in models if (e.title or e.name) == model), None)
        if chosen is None:
            raise ValueError(f"модель «{model}» больше не найдена в реестре")
        if not isinstance(loras, list) or len(loras) > MAX_STACK:
            raise ValueError(f"в подборке может быть не больше {MAX_STACK} LoRA и инструментов")
        available = self.registry.loras()
        rows = []
        used: set[str] = set()
        for item in loras:
            if not isinstance(item, dict):
                raise ValueError("LoRA в подборке указана неверно")
            name = str(item.get("name") or "").strip()
            entry = next((e for e in available if e.name == name), None) or next(
                (e for e in available if (e.title or e.name) == name), None)
            if entry is None:
                raise ValueError(f"LoRA «{name}» больше не найдена в реестре")
            if chosen.base and entry.base and compatible(entry.base, chosen.base) in ("нет", "редко"):
                raise ValueError(f"LoRA «{name}» не подходит к базе {chosen.base}")
            key = (entry.sha256 or entry.name).lower()
            if key in used:
                continue
            used.add(key)
            try:
                weight = float(item.get("weight", 1.0 if entry.is_tool() else 0.75))
            except (TypeError, ValueError):
                raise ValueError(f"у LoRA «{name}» неверный вес") from None
            low, high = (-2.0, 2.0) if entry.is_tool() else (0.0, 1.5)
            if not math.isfinite(weight) or not low <= weight <= high:
                raise ValueError(f"вес LoRA «{name}» должен быть от {low:g} до {high:g}")
            rows.append({"name": entry.name, "weight": round(weight, 2)})
        return {"model": chosen.name, "loras": rows}

    def set(self, model: str, loras: list) -> dict:
        selection = self._selection(model, loras)
        with self._lock:
            state = self.state()
            state["active"] = selection
            state["active_name"] = next((b["name"] for b in state["saved"]
                                         if b.get("selection") == selection), "")
            self.store.set_user_setting("global", KEY, state)
            return state

    def save(self, name: str, model: str, loras: list) -> dict:
        name = " ".join(str(name or "").split())[:60]
        if not name:
            raise ValueError("назови подборку")
        selection = self._selection(model, loras)
        with self._lock:
            state = self.state()
            saved = [b for b in state["saved"] if str(b.get("name") or "").casefold() != name.casefold()]
            if len(saved) >= MAX_SAVED:
                raise ValueError(f"помещается не больше {MAX_SAVED} подборок")
            saved.append({"name": name, "selection": selection})
            state.update(active=selection, active_name=name, saved=saved)
            self.store.set_user_setting("global", KEY, state)
            return state

    def activate(self, name: str) -> dict:
        with self._lock:
            state = self.state()
            found = next((b for b in state["saved"] if b.get("name") == name), None)
            if found is None:
                raise ValueError(f"нет подборки «{name}»")
            selection = found.get("selection") or {}

            state["active"] = self._selection(selection.get("model", ""), selection.get("loras", []))
            state["active_name"] = name
            self.store.set_user_setting("global", KEY, state)
            return state
