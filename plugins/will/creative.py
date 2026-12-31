"""Track activity costs, lasting interests and verified outcomes."""

from __future__ import annotations

import hashlib
import math
import time
from datetime import datetime

from ely.core.avatar import reaction

DOMAINS = {
    "music": ("пьеса", "compose", "ice", 22),
    "mix": ("сведение", "listen", "gold", 12),
    "art": ("рисунок", "paint", "rose", 18),
    "design": ("макет", "edit", "lilac", 12),
    "video": ("видео", "edit", "ice", 26),
}
IDEAS = {
    "music": "предложи развить музыкальную тему или сделать к ней обложку",
    "mix": "предложи сравнить два варианта звучания",
    "design": "предложи оживить композицию коротким монтажом",
    "art": "предложи собрать из рисунка обложку",
    "video": "предложи разобрать ритм монтажа",
}

def _finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def level(value, default):
    if not _finite(value):
        return default
    return min(100.0, max(0.0, float(value)))

def advance(raw, now):
    raw = raw if isinstance(raw, dict) else {}
    at = raw.get("at", now)
    if not _finite(at) or at < 0 or at > now + 86400:
        at = now
    hours = max(0.0, now - at) / 3600
    interests = raw.get("interests")
    recent = raw.get("recent")
    return {
        "at": max(at, now),
        "energy": min(100.0, level(raw.get("energy"), 75) + hours * 6),
        "hunger": min(100.0, level(raw.get("hunger"), 22) + hours * 4),
        "interests": {
            k: 40 + (level(interests.get(k), 40) - 40) * 0.5 ** (hours / 504)
            for k in DOMAINS
        }
        if isinstance(interests, dict)
        else dict.fromkeys(DOMAINS, 40.0),
        "recent": [
            x
            for x in recent[-40:]
            if isinstance(x, dict)
            and _finite(x.get("at")) and 0 <= x["at"] <= now + 86400
            and isinstance(x.get("domain"), str)
            and x.get("domain") in DOMAINS
            and isinstance(x.get("id"), str)
            and x.get("status") in ("validated", "failed")
            and isinstance(x.get("title"), str)
        ]
        if isinstance(recent, list)
        else [],
    }

def hours_since_attempt(state, domain):
    last = next((x for x in reversed(state["recent"]) if x["domain"] == domain), None)
    if last is None:
        return 48
    hours = (state["at"] - last["at"]) / 3600
    return hours if hours >= (10 if last["status"] == "failed" else 4) else None

def choose(state, available):
    if state["hunger"] < 65 or state["energy"] < 36:
        return None
    scores = {}
    for k in sorted(available):
        if k not in DOMAINS:
            continue
        hours = hours_since_attempt(state, k)
        if hours is None:
            continue
        novelty = min(10, hours / 3)
        scores[k] = state["interests"][k] + novelty - DOMAINS[k][-1] * 0.08
    return max(scores, key=scores.get) if scores else None

def record(state, domain, status, ident, title, now):
    if any(row["id"] == ident for row in state["recent"]):
        return False
    ok = status == "validated"
    interests = state["interests"]
    state["energy"] = max(0, state["energy"] - DOMAINS[domain][-1])
    state["hunger"] = max(0, state["hunger"] - (58 if ok else 15))
    interests[domain] = level(interests[domain] + (11 if ok else -5), 40)
    state["recent"] = (
        state["recent"]
        + [{"id": ident, "domain": domain, "title": title, "status": status, "at": now}]
    )[-40:]
    return True

def cue(will, domain):
    bus = will.ctx.bus
    for layer, name in (
        ("scene", DOMAINS[domain][1]),
        ("gaze", "studio"),
        ("expression", "focus"),
    ):
        bus.emit("avatar.act", by="will", **reaction(layer, name, 12, 0.7))

def picture_stamp(path):

    if not path.is_file():
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        stamp = path.stat().st_mtime_ns
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            image.load()
        return stamp if path.stat().st_mtime_ns == stamp else None
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None

def finish(will, domain, key, title, ok):
    ident = hashlib.sha256(f"{domain}:{key}".encode()).hexdigest()[:24]
    will.ctx.bus.emit(
        "creative.finished",
        hook_timeout=5.0,
        scope="will",
        domain=domain,
        id=ident,
        title=title,
        status="validated" if ok else "failed",
    )

def receive(will, ev):
    domain, status, key = ev.get("domain"), ev.get("status"), ev.get("id")
    if (
        not will.enabled
        or ev.get("scope") != "will"
        or not isinstance(domain, str)
        or domain not in DOMAINS
    ):
        return
    if (
        status not in ("validated", "failed")
        or not isinstance(key, str)
        or not key.strip()
        or len(key) > 96
    ):
        return
    title = " ".join(str(ev.get("title") or "").split())[:80]
    ident = f"creative:{domain}:{key}"
    now = will.clock()
    with will._state_lock:
        state = advance(will.mood.get("creative"), now)
        if not record(state, domain, status, ident, title, now):
            return
        will.mood["creative"] = state
        will._save()
    label, _, color, _ = DOMAINS[domain]
    ok = status == "validated"
    cause = (
        f"Моя работа · {label} «{title}»"
        if ok
        else f"Нужно вернуться к работе · {label}"
    )
    bus = will.ctx.bus
    bus.emit(
        "creative.appraised",
        hook_timeout=2.0,
        scope="will",
        id=ident,
        status=status,
        summary=cause,
    )
    for layer, name in (
        ("expression", "inspired" if ok else "thoughtful"),
        ("aura", color if ok else "lilac"),
        ("scene", "idea" if ok else "reflect"),
        ("gaze", "user" if ok else "studio"),
    ):
        bus.emit("avatar.act", by="will", **reaction(layer, name, 4, 0.75))
    if ok and will.app is not None:
        will.app.store.remember_fact(
            f"{datetime.fromtimestamp(now):%Y-%m-%d} · {cause}",
            scope="will",
            tags=f"creative,{domain}",
        )

def agenda(will, kind):
    if kind not in ("music", "design", "art"):
        return kind
    state = advance(will.mood.get("creative"), will.clock())
    if state["energy"] < 30:
        return "read"
    if not state["recent"] or state["hunger"] < 65:

        return "read" if hours_since_attempt(state, kind) is None else kind
    available = {k for k in ("music", "design", "art") if getattr(will, k + "_ready")()}
    selection = choose(state, available)
    if selection is None:
        return "read"

    if (
        (will.mood["study_turn"] // 12) % 2
        and kind in available
        and choose(state, {kind})
    ):
        return kind
    return selection

def suggestion(will):
    if not will.mood.get("creative"):
        return ""
    state = advance(will.mood.get("creative"), will.clock())
    if not state["recent"] or state["energy"] < 35:
        return ""
    row = state["recent"][-1]
    if (
        row["status"] != "validated"
        or row["at"] <= will.mood["opener_at"]
        or state["at"] - row["at"] > 86400
    ):
        return ""
    return (
        "; если уместно, "
        + IDEAS[row["domain"]]
        + " к недавней работе. Ничего не отправляй"
    )

def may_share(will):
    now = time.time()
    if not will.initiative or not will.telegram or now <= will.mood["hush_until"]:
        return False
    if (
        1 <= datetime.fromtimestamp(now).hour < 10
        or now - will.mood["opener_at"] < 9000
    ):
        return False
    see = will.look(now)
    return not (
        see.get("playing")
        or see.get("busy_ears")
        or will._at_table()
        or now - see["game"] < 5400
        or now - see["owner"] < 1200
    )

def private_sketch(will):
    """Limit this action to private music practice without publishing."""
    import json

    from .diary import log_decision

    now = will.clock()
    state = advance(will.mood.get("creative"), now)
    if (
        not will.enabled
        or not will.study
        or now < will.mood["hush_until"]
        or now - will.mood["sketch_at"] < 7 * 86400
        or state["energy"] < 75
        or state["hunger"] < 85
        or not all(will._plug(name) for name in ("studios", "design", "music"))
    ):
        return False
    mood = will._affect_snapshot() or {}
    if float(mood.get("energy") or 0) < 0:
        return False
    active = float(mood.get("arousal") or 0) > 0.3
    style = (
        "dusk"
        if not active
        else "pulse"
        if float(mood.get("valence") or 0) >= 0
        else "fracture"
    )
    title = {"dusk": "Сумерки", "pulse": "Прилив", "fracture": "Разлом"}[style]
    day = datetime.fromtimestamp(now)
    response = will._plug("studios").studio_sketch(
        f"{title} · {day:%d.%m}",
        style=style,
        seed=day.toordinal(),
        video=bool(will._plug("video")) and state["energy"] >= 90,
    )
    if not response.startswith("{") or json.loads(response).get("status") != "queued":
        return False
    will.mood["sketch_at"] = now
    log_decision(
        will.mood, "начала эскиз", f"{title} · тяга творить {state['hunger']:.0f}", now
    )
    will._save()
    return True
