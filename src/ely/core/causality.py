"""Record evidence of cause and effect at the time of the event."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

from .morph import overlap
from .temporal import date_label

log = logging.getLogger(__name__)

CAUSAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS causal_episodes (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL, scope TEXT NOT NULL,
    observation TEXT NOT NULL, hypothesis TEXT NOT NULL,
    action TEXT NOT NULL, outcome TEXT NOT NULL,
    conclusion TEXT NOT NULL, next_action TEXT NOT NULL,
    feeling TEXT NOT NULL DEFAULT '', meaning TEXT NOT NULL DEFAULT '',
    created REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS causal_scope ON causal_episodes(scope, created);
"""


@dataclass(frozen=True)
class CausalEpisode:
    observation: str
    hypothesis: str
    action: str
    outcome: str
    conclusion: str
    next_action: str
    scope: str
    feeling: str = ""
    meaning: str = ""


def episode_from_work(work, turn, session_id: str, scope: str = "",
                      appraisal: dict | None = None) -> CausalEpisode | None:
    if not work.commands and not work.edits and not work.failures:
        return None
    hypothesis = work.current_error or "начальный подход пока не опровергнут"
    outcome = str(getattr(turn, "stopped", "") or work.current_error or work.last_green)
    completion = work.completion()
    repeated = any(record.requires_change for record in work.failures.values())
    next_action = ("Смени стратегию и проверь другую гипотезу" if repeated
                   else work.next_action or completion.reason)
    return CausalEpisode(
        observation=work.goal or session_id,
        hypothesis=hypothesis,
        action=work.commands[-1] if work.commands else ", ".join(work.edits[-3:]),
        outcome=outcome,
        conclusion=completion.reason,
        next_action=next_action,
        scope=scope or ("will" if session_id.startswith("will-") else "default"),
        feeling=str((appraisal or {}).get("emotion") or (appraisal or {}).get("description") or ""),
        meaning=str((appraisal or {}).get("note") or ""),
    )


def add_causal_episode(db, work, turn, scope: str, session_id: str,
                       appraisal: dict | None = None) -> int:
    episode = episode_from_work(work, turn, session_id, scope, appraisal)
    if episode is None:
        return 0
    result = db.execute(
        "INSERT INTO causal_episodes(session_id,scope,observation,hypothesis,action,outcome,"
        "conclusion,next_action,feeling,meaning,created) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (session_id, scope, episode.observation[:1000], episode.hypothesis[:1000],
         episode.action[:1000], episode.outcome[:1000], episode.conclusion[:1000],
         episode.next_action[:1000], episode.feeling[:400], episode.meaning[:600], time.time()))
    db.commit()
    return int(result.lastrowid)


def causal_lines(query: str, db, scope: str, limit: int = 2) -> str:
    rows = db.execute(
        "SELECT observation,hypothesis,action,outcome,conclusion,next_action,feeling,meaning,created "
        "FROM causal_episodes WHERE scope=? ORDER BY id DESC LIMIT 20", (scope,)).fetchall()
    low = (query or "").lower()
    selected = []
    for row in rows:
        combined = " ".join(str(value) for value in row[:6])
        if overlap(query, combined) or ("zram" in low and "resource" in combined):
            selected.append(row)
        if len(selected) >= limit:
            break
    if not selected:
        return ""
    lines = ["Причинные цепочки:"]
    for observation, hypothesis, action, outcome, conclusion, next_action, feeling, meaning, created in selected:
        lines.append(f"- [{date_label(created)}] Наблюдение: {observation}")
        lines.append(f"  Гипотеза: {hypothesis}")
        lines.append(f"  Действие: {action}")
        lines.append(f"  Результат: {outcome}")
        lines.append(f"  Вывод: {conclusion}")
        if feeling:
            lines.append(f"  Чувство: {feeling}")
        if meaning:
            lines.append(f"  Смысл: {meaning}")
        lines.append(f"  Следующий шаг: {next_action}")
    return "\n".join(lines)


def appraisal_for(agent) -> dict:
    entry = agent.registry.plugins.get("affect")
    plug = getattr(entry, "instance", None) if entry else None
    if plug is None or not hasattr(plug, "snapshot"):
        return {}
    try:
        return plug.snapshot(agent.scope)
    except Exception as fault:                       # noqa: BLE001 - Emotional context is optional
        log.info("causal appraisal недоступен: %s", fault)
        return {}
