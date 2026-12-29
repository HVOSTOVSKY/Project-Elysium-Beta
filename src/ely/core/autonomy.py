"""Determine which tools are available for each kind of autonomous session."""
from __future__ import annotations

from collections.abc import Iterable

BODY_TOOLS = frozenset({"avatar_pose", "avatar_expression", "avatar_gesture", "avatar_gaze",
                        "avatar_mood_aura", "avatar_scene_action"})
COMPOSE_TOOLS = ("music_pieces", "music_new", "music_show", "music_write", "music_change",
                 "music_analyze", "music_chord", "music_listen", "music_history")
MIX_TOOLS = ("music_show", "music_instrument", "music_change", "music_listen", "music_analyze")
LAB_TOOLS = frozenset({
    "goal_finish", "tool_search", "skill_load", "recall", "sandbox_run",
})
LEARNING_TOOLS = frozenset({
    "web_search", "web_fetch", "recall", "learning_status", "skill_load",
    "list_stickers", "sandbox_probe", "coding_practice",
})
DIARY_TOOLS: frozenset[str] = frozenset()
STUDY_TOOLS = frozenset({
    "goal_finish", "tool_search", "skill_load", "recall", "remember",
    "research", "web_search", "web_fetch", "coding_practice",
})

def _policy(session_id: str) -> frozenset[str] | None:
    if session_id.startswith("will-music-"):
        return BODY_TOOLS.union(COMPOSE_TOOLS)
    if session_id.startswith("will-produce-"):
        return BODY_TOOLS.union(MIX_TOOLS)
    if session_id.startswith("will-lab-"):
        return LAB_TOOLS
    if session_id.startswith("will-learning-"):
        return LEARNING_TOOLS
    if session_id.startswith("will-study-"):
        return STUDY_TOOLS
    if session_id.startswith("will-diary-"):
        return DIARY_TOOLS
    return None

def will_tool_allowed(session_id: str, name: str) -> bool:
    allowed = _policy(session_id)
    return allowed is None or name in allowed

def filter_session_tools(session_id: str, names: Iterable[str]) -> set[str]:
    allowed = _policy(session_id)
    result = set(names)
    return result if allowed is None else result & allowed
