"""Trace the events behind Eliza's actions."""

from __future__ import annotations

import json
import time

from ely.core.scope import current_scope
from ely.i18n import pack
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    id       INTEGER PRIMARY KEY,
    at       REAL NOT NULL,
    session  TEXT NOT NULL,
    scope    TEXT NOT NULL DEFAULT '',
    payload  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS traces_by_scope ON traces(scope, at DESC, id DESC);
"""


KEEP = 300


FULL_REREAD = 5000


def speed_line(call: dict) -> str:

    pn, pms = call.get("prompt_n"), call.get("prompt_ms")
    gn, gms = call.get("predicted_n"), call.get("predicted_ms")
    if pn is None and gn is None:
        return (f"{call.get('wall')} с (сервер не прислал замеров)")
    parts = []
    if pn is not None and pms:
        cached = call.get("cache_n")
        cache = f" (из кэша {int(cached)})" if cached is not None else ""
        warn = " ⚠ полный разбор" if pn >= FULL_REREAD else ""
        where = call.get("prefix") or {}
        if warn and where and not where.get("first"):
            if where.get("tools_same") is False:
                warn += " — изменился набор инструментов (они в самом верху)"
            elif where.get("same_msgs") == 0:
                warn += " — изменилось указание"
            else:
                warn += (f" — совпало {where.get('same_msgs')} сообщений из "
                         f"{where.get('prev_msgs')}, дальше разошлось")
        parts.append(f"разобрано {int(pn)} ток.{cache} за {pms / 1000:.1f} с"
                     f" — {pn / (pms / 1000):.0f} ток/с{warn}")
    if gn is not None and gms:
        parts.append(f"ответ {int(gn)} ток. за {gms / 1000:.1f} с — "
                     f"{gn / (gms / 1000):.1f} ток/с")
    return "; ".join(parts) or f"{call.get('wall')} с"


def model_seconds(calls: list[dict]) -> tuple[float, float]:

    pp = sum((c.get("prompt_ms") or 0) for c in calls) / 1000
    tg = sum((c.get("predicted_ms") or 0) for c in calls) / 1000
    return pp, tg


class TracePlugin(Plugin):
    manifest = Manifest(
        name="trace", version="0.1.0",
        provides=["tool:trace_show", "tool:trace_last",
                  "hook:turn.start", "hook:turn.end",
                  "hook:tool.pre", "hook:tool.post", "hook:tool.blocked", "hook:prompt.build",
                  "hook:model.reply"])

    def setup(self, ctx: Context) -> None:
        self.ctx, self.log = ctx, ctx.log
        self.store = ctx.store
        self.store.db.executescript(SCHEMA)


        self._open: dict[tuple[str, str], dict] = {}


        self._pending_prompt: dict[tuple[str, str], dict] = {}


    def _current(self, session: tuple[str, str]) -> dict:
        return self._open.setdefault(session, {"steps": []})

    @hook("turn.start", priority=5)
    def on_start(self, ev) -> None:

        session = (str(ev.get("scope") or current_scope()), str(ev.get("session") or ""))
        self._open.pop(session, None)
        tools = [str(t) for t in (ev.get("tools") or [])]
        self._current(session).update({
            "at": time.time(),
            "session": session[1],
            "scope": session[0],
            "turn_id": str(ev.get("turn_id") or ""),
            "input": str(ev.get("text") or "")[:400],
            "input_tokens": ev.get("input_tokens"),
            "model": self._profile(),


            "tools": tools,
        })
        if session in self._pending_prompt:
            self._current(session)["prompt"] = self._pending_prompt.pop(session)

    def _profile(self) -> str:

        cfg = getattr(getattr(self.ctx, "llm", None), "cfg", None)
        return str(getattr(cfg, "name", "") or "?")

    @hook("prompt.build", priority=95)
    def on_prompt(self, ev) -> None:

        chunks = ev.get("chunks") or []
        tail = ev.get("tail") or []
        drop = ev.get("drop") or []


        titles = []
        for chunk in chunks:
            head = str(chunk).strip().splitlines()[0] if str(chunk).strip() \
                else "(пусто)"
            titles.append(head[:60])
        хвост = [str(t).strip().splitlines()[0][:60] for t in tail
                 if str(t).strip()]
        собрано = {"chunks": titles, "tail": хвост,
                   "drop": [str(d) for d in drop]}
        session = (str(ev.get("scope") or current_scope()), str(ev.get("session") or ""))
        if not session[1]:
            return
        if session in self._open:

            self._current(session)["prompt"] = собрано
        else:

            self._pending_prompt[session] = собрано
            if len(self._pending_prompt) > 50:
                self._pending_prompt.pop(next(iter(self._pending_prompt)))

    @hook("tool.pre", priority=1)
    def on_tool_pre(self, ev) -> None:

        step = {
            "tool": str(ev.get("tool") or ""),
            "risk": str(ev.get("risk") or ""),
        }
        for session in self._sessions_of(ev):
            self._current(session)["steps"].append(step)

    def _sessions_of(self, ev) -> list[tuple[str, str]]:

        session = (str(ev.get("scope") or current_scope()), str(ev.get("session") or ""))
        return [session] if session[1] and session in self._open else []

    @hook("tool.blocked", priority=95)
    def on_blocked(self, ev) -> None:
        self.on_tool_post(ev)

    @hook("tool.post", priority=95)
    def on_tool_post(self, ev) -> None:
        name = str(ev.get("tool") or "")
        ok = bool(ev.get("ok"))
        blocked = bool(ev.get("blocked"))
        for session in self._sessions_of(ev):
            steps = self._current(session)["steps"]
            for step in reversed(steps):
                if step.get("tool") == name and "ok" not in step:
                    step["ok"] = ok
                    if blocked:
                        labels = pack(self._require_context().cfg.locale)["trace_gate"]
                        code = str(ev.get("gate") or "plugin")
                        if name.startswith("gm_") and str(ev.get("result") or "").startswith(
                            ("ОТМЕНЕНО: Партия не идёт", "ОТМЕНЕНО: Партия сейчас не идёт")
                        ):
                            code = "no_game"
                        step["gate"] = True
                        step["reason"] = labels.get(code, labels["plugin"])
                    break

    @hook("model.reply", priority=95)
    def on_model(self, ev) -> None:

        session = (str(ev.get("scope") or current_scope()), str(ev.get("session") or ""))
        if session not in self._open:
            return
        t = ev.get("timings") or {}

        def num(key: str) -> float | None:
            value = t.get(key)
            return float(value) if isinstance(value, int | float) else None

        self._current(session).setdefault("model_calls", []).append({
            "prompt_n": num("prompt_n"), "cache_n": num("cache_n"),
            "prompt_ms": num("prompt_ms"),
            "predicted_n": num("predicted_n"),
            "predicted_ms": num("predicted_ms"),
            "wall": ev.get("wall"), "finish": str(ev.get("finish") or ""),
            "reasoning": ev.get("reasoning") or 0,
            "prefix": dict(ev.get("prefix") or {}),
        })

    @hook("turn.end", priority=95)
    def on_end(self, ev) -> None:

        session = (str(ev.get("scope") or current_scope()), str(ev.get("session") or ""))
        trace = self._open.pop(session, None)
        if trace is None:
            return
        turn = ev.get("turn")
        trace["output"] = str(getattr(turn, "text", ""))[:400]
        trace["steps_taken"] = getattr(turn, "steps", 0)
        trace["tool_calls"] = getattr(turn, "tool_calls", 0)
        trace["elapsed"] = round(float(getattr(turn, "elapsed", 0.0)), 1)
        trace["stopped"] = str(getattr(turn, "stopped", ""))
        trace["notes"] = [str(n)[:120] for n in
                          (getattr(turn, "notes", None) or [])][:8]
        try:
            self.store.db.execute(
                "INSERT INTO traces(at,session,scope,payload) "
                "VALUES(?,?,?,?)",
                (trace.get("at") or time.time(), session[1],
                 trace.get("scope", ""),
                 json.dumps(trace, ensure_ascii=False)))
            self.store.db.execute(
                "DELETE FROM traces WHERE scope=? AND id NOT IN "
                "(SELECT id FROM traces WHERE scope=? ORDER BY at DESC, id DESC LIMIT ?)",
                (session[0], session[0], KEEP))
            self.store.db.commit()
        except Exception as error:                       # noqa: BLE001


            self.log.warning("трасса не записалась: %s", error)


    @staticmethod
    def _render(row) -> str:

        data = json.loads(row["payload"])
        when = time.strftime("%d.%m %H:%M:%S", time.localtime(row["at"]))
        out = [f"ХОД #{row['id']}  {when}  {data.get('elapsed', 0)} с",
               "",
               "ВХОД",
               f"  область: {data.get('scope') or '—'}",
               f"  сессия:  {data.get('session') or '—'}",
               f"  turn_id: {data.get('turn_id') or '—'}",
               f"  модель:  {data.get('model') or '?'}",
               f"  токенов на входе: {data.get('input_tokens')}",
               f"  сообщение: {data.get('input', '')[:200]}"]
        prompt = data.get("prompt") or {}
        if prompt:
            out += ["", "УКАЗАНИЕ"]
            for title in prompt.get("chunks", []):
                out.append(f"  + {title}")
            for dropped in prompt.get("drop", []):
                out.append(f"  − убрано: {dropped}")
        tools = data.get("tools") or []
        if tools:
            out += ["", f"ПРЕДЛОЖЕНО ИНСТРУМЕНТОВ: {len(tools)}",
                    "  " + ", ".join(tools)]
        steps = data.get("steps") or []
        if steps:
            out += ["", "РЕШЕНИЯ"]
            for step in steps:
                mark = ("✗ ОТМЕНЕНО" if step.get("gate") else
                        "ok" if step.get("ok") else "провал"
                        if "ok" in step else "…")
                out.append(f"  {step.get('tool')} [{step.get('risk')}] {mark}")
                if step.get("reason"):
                    out.append(f"      причина отказа: {step['reason']}")
                if step.get("result"):
                    out.append(f"      ответ: {step['result']}")
        calls = data.get("model_calls") or []
        if calls:
            out += ["", "МОДЕЛЬ"]
            out += [f"  шаг {i}: {speed_line(c)}"
                    for i, c in enumerate(calls, 1)]
            pp, tg = model_seconds(calls)
            out.append(f"  итого: разбор {pp:.1f} с, генерация {tg:.1f} с")
        out += ["", "ВЫХОД",
                f"  шагов: {data.get('steps_taken')}, "
                f"вызовов: {data.get('tool_calls')}"]
        if data.get("stopped"):
            out.append(f"  остановлено: {data['stopped']}")
        for note in data.get("notes", []):
            out.append(f"  пометка: {note}")
        out.append(f"  ответ: {data.get('output', '')[:200]}")
        return "\n".join(out)

    @tool("Inspect a recorded turn by ID.", risk=Risk.SAFE, core=False)
    def trace_show(self, turn: int = 0) -> str:
        sql = "SELECT id, at, payload FROM traces WHERE scope=?"
        sql += " AND id=?" if turn else " ORDER BY at DESC, id DESC LIMIT 1"
        scope = current_scope()
        row = self.store.db.execute(sql, (scope, turn) if turn else (scope,)).fetchone()
        if row is None:
            return "такого хода нет"
        return self._render(row)

    @tool("List the latest turn traces to locate a failure.",
          risk=Risk.SAFE, core=False)
    def trace_last(self, limit: int = 10) -> str:
        rows = self.store.db.execute(
            "SELECT id, at, payload FROM traces WHERE scope=? ORDER BY at DESC, id DESC LIMIT ?",
            (current_scope(), max(1, min(int(limit), 50)),)).fetchall()
        if not rows:
            return "трасс пока нет"
        out = []
        for row in rows:
            data = json.loads(row["payload"])
            when = time.strftime("%d.%m %H:%M", time.localtime(row["at"]))
            tools = ", ".join(s.get("tool", "") for s in
                              (data.get("steps") or [])[:4]) or "—"
            pp, tg = model_seconds(data.get("model_calls") or [])
            speed = f" разбор:{pp:.0f}с генерация:{tg:.0f}с" if pp or tg else ""
            out.append(f"#{row['id']} {when} [{data.get('model')}] "
                       f"{data.get('elapsed')}с{speed} вызовов:"
                       f"{data.get('tool_calls')} {tools}")
        return "\n".join(out)
