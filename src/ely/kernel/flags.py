"""Apply live settings switches over ely.toml."""

from __future__ import annotations

import json
import logging
import threading

log = logging.getLogger("ely.flags")

_SCOPE, _KEY = "global", "flags"
_LOCK = threading.Lock()
_OVR: dict[str, dict[str, object]] = {}
_store = None


SYSTEMS: tuple[tuple[str, str, str], ...] = (
    ("tom", "Теория разума", "догадки о собеседнике в разговоре"),
    ("will", "Воля", "сама заговаривает и учится в простое"),
    ("affect", "Аффект", "настроение: валентность, тонус, энергия"),
    ("habits", "Привычки", "гипотезы, подтверждение, предвосхищение"),
    ("traits", "Характер", "черты с происхождением и историей"),
    ("briefing", "Утренняя сводка", "что она знает к утру"),
    ("voice", "Род речи", "феминизация рода в ответах"),
    ("sims", "Симуляции", "проверка гипотез в песочнице"),
    ("daily", "Вечерний итог", "напоминания и итоги дня"),
    ("verify", "Проверка прозы", "опечатки и правки своих ответов"),
    ("engine", "Движок", "спекулятивный декодинг, RAM-кэш"),
)


def load(store) -> None:

    global _store
    with _LOCK:
        _store = store
        _OVR.clear()
        try:
            raw = store.user_setting(_SCOPE, _KEY, None)
        except Exception:                        # noqa: BLE001
            log.exception("флаги не прочитались из базы — работаю по ely.toml")
            return
        if isinstance(raw, dict):
            _OVR.update({
                str(sec): {str(k): v for k, v in (kv or {}).items()}
                for sec, kv in raw.items() if isinstance(kv, dict)})


def _persist(store, values: dict[str, dict[str, object]]) -> None:
    global _store
    target = store if store is not None else _store
    if target is not None:
        target.set_user_setting(_SCOPE, _KEY, json.loads(json.dumps(values)))
        _store = target
    _OVR.clear()
    _OVR.update(values)


def get(section: str, key: str, default):

    with _LOCK:
        val = _OVR.get(section, {}).get(key)
    return default if val is None else val


def overridden(section: str, key: str = "enabled") -> bool:

    with _LOCK:
        return key in _OVR.get(section, {})


def set_value(store, section: str, key: str, value) -> None:
    with _LOCK:
        values = {**_OVR, section: {**_OVR.get(section, {}), key: value}}
        _persist(store, values)
    log.info("флаг %s.%s = %s (настройки)", section, key, value)


def clear(section: str, key: str = "enabled") -> bool:
    with _LOCK:
        kv = _OVR.get(section)
        if not kv or key not in kv:
            return False
        values = dict(_OVR)
        values[section] = {k: v for k, v in kv.items() if k != key}
        if not values[section]:
            del values[section]
        _persist(None, values)
    return True


def dump() -> dict[str, dict[str, object]]:

    with _LOCK:
        return json.loads(json.dumps(_OVR))
