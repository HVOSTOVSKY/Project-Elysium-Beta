"""Record the journal of agent turns."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from ely.core import quiet

_log = logging.getLogger("ely.journal")


class Journal:
    def __init__(self, root: Path, session_id: str):
        self.dir = root / "journal"
        self.dir.mkdir(parents=True, exist_ok=True)


        safe = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(session_id))[:120] or "session"
        if safe in (".", ".."):
            safe = "session"
        self.path = self.dir / f"{safe}.jsonl"
        self.session_id = session_id


        self._lock = threading.Lock()

    def write(self, kind: str, **data) -> None:


        try:
            from .turnctx import get_turn_id
            tid = get_turn_id()
            if tid and "turn_id" not in data:
                data = {**data, "turn_id": tid}
        except Exception as fault:  # noqa: BLE001, S110 - Always write the journal entry even when the turn marker is unavailable
            quiet.warn(_log, "journal.write: %s", fault)
        rec = {"t": round(time.time(), 3), "kind": kind, **data}
        line = json.dumps(rec, ensure_ascii=False) + "\n"
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line)


            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError as error:
                _log.debug("fsync журнала не прошёл: %s", error)

    def messages(self) -> list[dict]:

        raw = [dict(rec["message"], t=rec.get("t", rec["message"].get("t")))
               for rec in self.read() if rec.get("kind") == "message" and isinstance(rec.get("message"), dict)]
        out: list[dict] = []
        dropped = 0
        index = 0
        total = len(raw)
        while index < total:
            message = raw[index]
            role = message.get("role")
            if role == "tool":

                dropped += 1
                index += 1
                continue
            if role != "assistant" or not message.get("tool_calls"):
                out.append(message)
                index += 1
                continue
            expected = {str(call.get("id")) for call in message["tool_calls"]
                        if call.get("id") is not None}
            cursor = index + 1
            answers: dict[str, dict] = {}
            while cursor < total and raw[cursor].get("role") == "tool":
                call_id = str(raw[cursor].get("tool_call_id"))
                if call_id in expected and call_id not in answers:
                    answers[call_id] = raw[cursor]
                cursor += 1
            if expected and set(answers) == expected:
                out.append(message)

                out.extend(raw[position] for position in range(index + 1, cursor)
                           if str(raw[position].get("tool_call_id")) in expected)
            else:
                dropped += 1 + (cursor - index - 1)
            index = cursor
        if dropped:


            seen_file = self.path.with_suffix(".dropped")
            try:
                told = int(seen_file.read_text(encoding="utf-8").strip() or 0)
            except (OSError, ValueError):
                told = 0
            level = logging.WARNING if dropped > told else logging.DEBUG
            _log.log(level, "в журнале %s выброшено %d сообщений из оборванных "
                     "ходов, сохранено %d", self.session_id, dropped, len(out))
            if dropped != told:
                try:
                    seen_file.write_text(str(dropped), encoding="utf-8")
                except OSError as error:
                    _log.debug("отметка об обрывах не записалась: %s", error)
        return self._close_dangling(self._drop_extra_marks(out))


    _MARK = re.compile(r"^\[[^\]]*ответа не было\]$")

    def _drop_extra_marks(self, messages: list[dict]) -> list[dict]:

        out: list[dict] = []
        for n, message in enumerate(messages):
            mark = (message.get("role") == "assistant" and not message.get("tool_calls")
                    and isinstance(message.get("content"), str)
                    and bool(self._MARK.match(message["content"].strip())))
            if mark:
                before = out[-1] if out else None
                after = messages[n + 1] if n + 1 < len(messages) else None
                if (before and before.get("role") == "assistant" and not before.get("tool_calls")) \
                        or (after and after.get("role") == "assistant"):
                    continue
            out.append(message)
        return out

    def _close_dangling(self, messages: list[dict]) -> list[dict]:

        if not messages or messages[-1].get("role") != "user":
            return messages
        _log.warning("в журнале %s последняя просьба осталась без ответа — "
                     "помечаю ход прерванным", self.session_id)
        return [*messages, {"role": "assistant",
                            "content": "[ход прерван, ответа не было]"}]

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        out = []
        with self.path.open("rb") as stream:
            for line in stream:
                try:
                    item = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if isinstance(item, dict):
                    out.append(item)
        return out

    def complete(self) -> None:
        self.write("session.end", ok=True)

    def is_complete(self) -> bool:

        try:
            size = self.path.stat().st_size
        except OSError:
            return False
        if not size:
            return False
        try:
            with self.path.open("rb") as f:
                f.seek(max(0, size - 8192))
                tail = f.read().decode("utf-8", "replace")
        except OSError:
            return False
        for line in reversed(tail.splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    return item.get("kind") == "session.end"
            except (ValueError, RecursionError):


                continue
        return False

    @classmethod
    def unfinished(cls, root: Path) -> list[Path]:

        d = root / "journal"
        if not d.exists():
            return []
        out = []
        for p in sorted(d.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True):
            j = cls.__new__(cls)
            j.path, j.dir, j.session_id = p, d, p.stem
            if not j.is_complete():
                out.append(p)
        return out
