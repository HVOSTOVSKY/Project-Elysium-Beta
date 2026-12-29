'Elysium'
from __future__ import annotations

import copy
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING

from .autonomy import BODY_TOOLS

if TYPE_CHECKING:
    from .loop import Agent

OPENER = '[Служебно: ты сама решила заговорить первой'
DRAWING = '[Служебно: ты сама решила не писать, а нарисовать картинку'
GAME_OPENER = '[Служебно: хозяин недавно закончил играть.'
DRAWINGS = (DRAWING, "[Служебно: Share a drawing.")
GAME_QUESTIONS = "[Служебно: Answer deferred game questions."
OPENERS = (OPENER, GAME_OPENER, *DRAWINGS, "[Служебно: Start a conversation.",
           "[Служебно: Check in after a game.")
DELIVERED = "Telegram: инициатива уже доставлена"

def delivered(turn: object) -> bool:
    return DELIVERED in getattr(turn, "notes", ())

SOCIAL_TOOLS = BODY_TOOLS | {'recall', 'memory_about', 'list_stickers', 'send_sticker',
                'tell_owner', 'telegram_notify', 'tool_search'}

@contextmanager
def initiative_turn(agent: Agent, text: str) -> Iterator[None]:
    if not text.startswith(OPENERS) and not text.startswith(GAME_QUESTIONS):
        yield
        return
    cfg, allowed = agent.cfg, agent.tool_allowlist
    agent.cfg = copy.copy(cfg)
    agent.cfg.agent = copy.copy(cfg.agent)
    agent.cfg.agent.max_turns = min(3, cfg.agent.max_turns)
    agent.cfg.agent.max_tool_calls = min(6, cfg.agent.max_tool_calls)
    agent.cfg.agent.turn_timeout = min(120., cfg.agent.turn_timeout)
    tools = set() if text.startswith(GAME_QUESTIONS) else set(SOCIAL_TOOLS)
    if text.startswith(DRAWINGS):
        tools.update(("imagine", "image_prompting"))
    agent.tool_allowlist = tools if allowed is None else allowed & tools
    try:
        yield
    finally:
        agent.cfg, agent.tool_allowlist = cfg, allowed
