"""Manage context budgets and compression."""

from __future__ import annotations

import logging
import time
from datetime import datetime

from ..i18n import pack, profile_locale
from . import dialogue_summary
from .scope import current_session
from .store import is_game_session
from .temporal import valid_time

log = logging.getLogger('ely.context')

SHRUNK_COST = 20


class ContextManager:
    def __init__(self, llm, cfg):
        self.history = pack(profile_locale(cfg))["history"]
        self.llm = llm
        self.cfg = cfg
        self.threshold = cfg.agent.compact_at
        self.keep_last = cfg.agent.keep_last
        self.keep_first = cfg.agent.keep_first


        self.keep_user_turns = getattr(cfg.agent, "keep_user_turns", 6)
        self.tail_share = getattr(cfg.agent, "tail_share", 0.35)
        self.keep_tool_results = getattr(cfg.agent, "keep_tool_results", 6)

    @property
    def ctx(self) -> int:


        return self.cfg.model.ctx

    def usage(self, messages: list[dict]) -> tuple[int, float]:
        used = self.llm.count_messages(messages)
        return used, used / max(self.ctx, 1)

    def needs_compaction(self, messages: list[dict]) -> bool:
        return self.usage(messages)[1] >= self.threshold

    def _tail_start(self, messages: list[dict]) -> int:

        budget = max(1, int(self.ctx * self.tail_share))
        floor = max(self.keep_first, len(messages) - self.keep_last)
        turns = 0
        tokens = 0
        tools = 0
        collected = 0
        chosen = None
        for index in range(len(messages) - 1, self.keep_first - 1, -1):
            message = messages[index]
            collected += 1                               # noqa: SIM113
            if message.get("role") == "tool":
                tools += 1


                tokens += (self.llm.count(str(message.get("content") or "") or " ")
                           if tools <= self.keep_tool_results else SHRUNK_COST)
            else:
                tokens += self.llm.count(str(message.get("content") or "") or " ")
            if message.get("role") == "user":
                turns += 1


            if (tokens > budget and turns >= self.keep_user_turns
                    and collected >= self.keep_last):
                chosen = index
                break


        if chosen is None:
            chosen = self.keep_first if turns >= self.keep_user_turns else floor
        return min(chosen, floor)

    def _heal_boundary(self, messages: list[dict], start: int) -> int:

        while self.keep_first < start < len(messages) and messages[start].get("role") == "tool":
            start -= 1
        return start

    def _shrink_tool_noise(self, tail: list[dict]) -> tuple[list[dict], int]:

        keep = self.keep_tool_results
        seen = 0
        out: list[dict] = []
        saved = 0
        for message in reversed(tail):
            if message.get("role") != "tool":
                out.append(message)
                continue
            seen += 1
            content = str(message.get("content") or "")
            if seen <= keep or len(content) < 200:
                out.append(message)
                continue
            copy = dict(message)
            name = message.get("name") or "инструмент"
            copy["content"] = f"[результат {name} свёрнут: {len(content)} символов]"
            saved += len(content) - len(copy["content"])
            out.append(copy)
        out.reverse()
        return out, saved

    def compact(self, messages: list[dict]) -> tuple[list[dict], str]:
        """Return a new list on success and the original object when unchanged."""
        if len(messages) <= self.keep_first + self.keep_last + 2:
            return messages, "сжимать нечего"

        start = self._heal_boundary(messages, self._tail_start(messages))
        if start <= self.keep_first:


            tail, saved = self._shrink_tool_noise(messages[self.keep_first:])
            if not saved:
                return messages, "сжимать нечего"
            result = messages[:self.keep_first] + tail
            report = (f"резать нечего, свёрнуто {saved} символов машинного "
                      f"вывода в {len(tail)} сообщениях хвоста")
            log.info("сжатие контекста: %s", report)
            return result, report

        head = messages[:self.keep_first]
        tail = messages[start:]
        middle = messages[self.keep_first:start]
        if not middle:
            return messages, "сжимать нечего"

        tail, saved = self._shrink_tool_noise(tail)
        human = sum(1 for m in tail if m.get("role") == "user")

        def text_of(message: dict) -> str:
            content = message.get("content")
            if isinstance(content, list):
                text = " ".join(
                    str(part.get("text") or "")
                    for part in content if isinstance(part, dict)
                    and part.get("type") == "text")
                images = sum(1 for part in content if isinstance(part, dict)
                             and part.get("type") == "image_url")
                if images:
                    text += f" [изображений: {images}]"
                return text
            return str(content or "")

        instructions = self.history["summarize"]
        dialogue = profile_locale(self.cfg) == "ru" and not is_game_session(current_session())
        if dialogue:
            instructions += (
                " Сохрани нить беседы, о ком и о чём речь, выбор и последние уточнения "
                "собеседника. Отделяй его слова от догадок Элизы и прежней сводки. "
                "Сохрани даты событий. Слова «вчера» и «завтра» привязывай к дате реплики.")
        select = (dialogue and not current_session().startswith(("will-", "cron-", "briefing-"))
                  and dialogue_summary.applicable(middle))
        if select:
            instructions = dialogue_summary.SELECT
        now = time.time()
        lines = []
        for message in middle:
            role = message.get("role")
            content = text_of(message)[:2000]
            if dialogue and role == "user":
                if content.startswith(f"[{self.history['title']}]\n"):
                    role = "summary"
                elif stamp := valid_time(message.get("t"), now):
                    content = f"{datetime.fromtimestamp(stamp):%d.%m.%Y %H:%M} · {content}"
            lines.append(f"[{role}] {content}")
        if select:
            lines = [f"{n}. {line}" for n, line in enumerate(lines, 1)]
        blob = "\n\n".join(lines)
        before = self.llm.count(blob)
        try:
            reply = self.llm.chat(
                [{"role": "system", "content": instructions},
                 {"role": "user", "content": blob}],
                preset="exact", max_tokens=900)
            summary = reply.content.strip()
        except Exception as e:
            log.error("сжатие не удалось: %s", e)
            return messages, "summary unavailable"

        finish = getattr(reply, "finish", "")
        if (not summary or getattr(reply, "tool_calls", None)
                or finish not in ("", None, "stop", "end_turn", "eos", "stop_sequence")):
            return messages, "summary unavailable"

        if select:
            summary = dialogue_summary.excerpts(
                summary, middle, self.history["title"], now, self.llm.count, min(before - 1, 900))
            if not summary:
                return messages, "summary unavailable"
        note = {"role": "user",
                "content": f"[{self.history['title']}]\n{summary}"}
        after = self.llm.count(note["content"])
        result = head + [note] + tail


        report = (f"сжато {before} → {after} токенов ({len(middle)} сообщ.), "
                  f"в хвосте {len(tail)} сообщ. и {human} реплик человека"
                  + (f", свёрнуто {saved} символов машинного вывода"
                     if saved else ""))
        log.info("сжатие контекста: %s", report)
        return result, report
