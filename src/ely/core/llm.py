"""Language model client supporting streaming and tool calls."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from ely.core import quiet

from . import anthropic
from .http import HTTPError, get_json, post_json, post_stream, stream_lines

log = logging.getLogger("ely.llm")


class LLMError(RuntimeError):
    pass


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict
    parse_error: bool = False
    raw_arguments: str = ""

    @classmethod
    def parse(cls, raw: dict) -> ToolCall:
        fn = raw.get("function") or {}
        args = fn.get("arguments") or "{}"
        raw_args = args if isinstance(args, str) else ""
        parse_error = False
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except json.JSONDecodeError:
                salvaged = _salvage(args)
                if salvaged is None:
                    args = {}
                    parse_error = True
                else:
                    args = salvaged
        if not isinstance(args, dict):
            args = {}
            parse_error = True
        return cls(id=raw.get("id") or f"call_{int(time.time() * 1000)}",
                   name=fn.get("name", ""), args=args,
                   parse_error=parse_error, raw_arguments=raw_args)


ANSWER_CEILING = 8000


@dataclass
class Reply:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


    reasoning: str = ""
    finish: str = ""


    timings: dict = field(default_factory=dict)

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)

    @property
    def truncated_thinking(self) -> bool:
        return not (self.content or "").strip() and not self.tool_calls and bool(self.reasoning)


def _salvage(s: str) -> dict | None:
    s = s.strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[-1].rsplit("```", 1)[0]
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(s[start:end + 1])
        except json.JSONDecodeError:
            pass
    return None


class LLM:
    _stream_tools: bool | None = None
    _profile = None


    _shapers: list[tuple[str, Callable[[dict, Any], dict | None]]] = []
    _observers: list[tuple[str, Callable[[dict, Reply, float, str], None]]] = []


    _think_prefix: dict[str, bool] = {}

    @classmethod
    def isolated(cls, cfg):
        """Scope the class-level plugin API to one application role."""
        class Client(cls):
            _profile = None
            _shapers = []
            _observers = []
            _think_prefix = {}
            _stream_tools = None

        return Client(cfg)

    @classmethod
    def use_profile(cls, profile) -> None:

        cls._profile = profile

    def _prefix_moves(self, profile) -> bool:


        name = str(getattr(profile, "gguf", "") or id(profile))
        if name in type(self)._think_prefix:
            return type(self)._think_prefix[name]
        moves = False
        kinds = getattr(profile, "thinking", None) or {}
        on, off = kinds.get("on"), kinds.get("off")
        if on and off and on != off:
            root = self.base[:-3] if self.base.endswith("/v1") else self.base
            probe = [{"role": "system", "content": "S"}, {"role": "user", "content": "U"}]
            try:
                rendered = [str(post_json(f"{root}/apply-template",
                                          {"messages": probe, "chat_template_kwargs": kw},
                                          timeout=10.0).get("prompt") or "")
                            for kw in (on, off)]
                heads = [r.split("U", 1)[0] for r in rendered]
                moves = all(rendered) and heads[0] != heads[1]
            except (HTTPError, OSError, ValueError, AttributeError) as error:
                quiet.warn(log, "шаблон размышлений не проверен: %s", error)
                return False
        type(self)._think_prefix[name] = moves
        if moves:
            log.info("профиль %s: размышления меняют начало запроса — "
                     "«выключено» пойдёт как «включено с бюджетом 0»", name)
        return moves

    @classmethod
    def add_shaper(cls, shaper: Callable[[dict, Any], dict | None],
                   *, owner: str = "") -> None:

        entry = (owner or "", shaper)
        if entry not in cls._shapers:
            cls._shapers.append(entry)

    @classmethod
    def add_observer(cls, observer: Callable[[dict, Reply, float, str], None],
                     *, owner: str = "") -> None:

        entry = (owner or "", observer)
        if entry not in cls._observers:
            cls._observers.append(entry)

    @classmethod
    def remove_extension(cls, fn) -> None:
        for bucket in (cls._shapers, cls._observers):
            cls._remove(bucket, lambda owner: False, fn)

    @classmethod
    def remove_extensions_of(cls, owner: str) -> None:

        for bucket in (cls._shapers, cls._observers):
            cls._remove(bucket, lambda who: who == owner, None)

    @staticmethod
    def _remove(bucket: list, match_owner, fn) -> None:
        kept = []
        for owner, registered in bucket:
            gone = (fn is not None and registered is fn) or \
                (fn is None and match_owner(owner))
            if not gone:
                kept.append((owner, registered))
        bucket[:] = kept

    def _shaped(self, body: dict, profile) -> dict:

        for _owner, shaper in list(type(self)._shapers):
            try:
                changed = shaper(body, profile)
            except Exception:
                log.exception("досказчик запроса %r упал — пропускаю",
                              getattr(shaper, "__qualname__", shaper))
                continue
            if isinstance(changed, dict):
                body = changed
        if "max_tokens" in body:
            limit = int(self.cfg.max_tokens)
            ctx = getattr(self.cfg, "ctx", None)
            if ctx and limit >= ctx:
                limit = max(1, ctx // 2)
            requested = int(body["max_tokens"])
            body["max_tokens"] = min(requested, limit) if requested > 0 else limit
        return body

    def _observe(self, body: dict, reply: Reply, seconds: float,
                 preset: str) -> None:
        for _owner, observer in list(type(self)._observers):
            try:
                observer(body, reply, seconds, preset)
            except Exception:
                log.exception("наблюдатель ответа %r упал",
                              getattr(observer, "__qualname__", observer))

    def __init__(self, cfg, preset: str | None = None):
        self.cfg = cfg
        self.preset = preset or cfg.default_preset
        self.base = cfg.base_url.rstrip("/")
        self.root = self.base.rsplit("/v1", 1)[0]
        self.headers = {"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key not in ("", "none") else {}
        self.messages_api = getattr(cfg, "protocol", "native") == "anthropic"
        self.compatible = self.messages_api or getattr(cfg, "protocol", "native") == "compatible"
        if self.messages_api:
            self.headers = {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"}


        self._tokenize_retry_at = 0.0
        self._ready_waiter: Callable[[float], bool] | None = None

    def set_ready_waiter(self, waiter: Callable[[float], bool]) -> None:

        self._ready_waiter = waiter

    def _wait_for_ready(self, deadline: float) -> bool:
        if self._ready_waiter is None or time.monotonic() >= deadline:
            return False
        try:
            return bool(self._ready_waiter(deadline))
        except Exception as fault:
            quiet.warn(log, "llm._wait_for_ready: %s", fault)
            return False


    TOKENIZE_COOLDOWN = 60.0

    @property
    def _tokenize_ok(self) -> bool:
        return time.monotonic() >= self._tokenize_retry_at

    def count(self, text: str) -> int:
        if not self.compatible and self._tokenize_ok:
            try:
                data = post_json(f"{self.root}/tokenize", {"content": text},
                                 headers=self.headers, timeout=20.0)
                return len(data.get("tokens", []))
            except Exception as fault:
                quiet.warn(log, "llm.count: %s", fault)
                self._tokenize_retry_at = (time.monotonic()
                                           + self.TOKENIZE_COOLDOWN)

        if self.compatible:
            return 1 + sum(1 if c.isascii() else 3 for c in text) // 3
        cyr = sum(1 for c in text if "\u0400" <= c <= "\u04FF")
        return int((len(text) - cyr) / 3.6 + cyr / 1.9) + 1

    def count_messages(self, messages: list[dict]) -> int:

        chunks: list[str] = []
        images = 0
        for message in messages:
            content = message.get("content")
            if isinstance(content, list):
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "text":
                        chunks.append(str(part.get("text") or ""))
                    elif part.get("type") == "image_url":
                        images += 1
            else:
                chunks.append(str(content or ""))
            chunks.append(json.dumps(message.get("tool_calls", ""),
                                      ensure_ascii=False))
        return self.count("\n".join(chunks)) + 4 * len(messages) + images * 1200


    @staticmethod
    def _canonical(messages: list[dict]) -> list[dict]:

        head: list[dict] = []
        rest: list[dict] = []
        for message in messages:
            if message.get("role") == "system" and not head:
                head.append(message)
            elif message.get("role") == "system":


                rest.append({**message, "role": "user"})
            else:
                rest.append(message)
        return head + rest

    def _for_profile(self, body: dict, overrides: dict | None = None) -> dict:

        overrides = dict(overrides or {})
        if self.compatible:
            allowed = {"model", "messages", "max_tokens", "stream", "temperature", "top_p",
                       "frequency_penalty", "presence_penalty", "stop", "seed", "response_format",
                       "tool_choice", "tools", "parallel_tool_calls"}
            body.update(overrides)
            body = {k: v for k, v in body.items() if k in allowed}
            body["max_tokens"] = min(int(body["max_tokens"]), self.cfg.max_tokens)
            return self._shaped(body, None)
        profile = type(self)._profile


        preset_want = body.pop("thinking", None)
        want = overrides.pop("thinking") if "thinking" in overrides else preset_want

        if profile is None:


            if want is not None:
                body["chat_template_kwargs"] = {
                    "enable_thinking": bool(want),
                    **(body.get("chat_template_kwargs") or {})}
            body.update(overrides)
            return self._shaped(body, None)

        if want is False:
            body.pop("thinking_budget_tokens", None)


            body.setdefault("thinking_budget_tokens", 0)
        if want is not None:
            mode = "on" if want else "off"
            if want is False and self._prefix_moves(profile):


                mode = "on"
            kwargs = (getattr(profile, "thinking", None) or {}).get(mode)
            if kwargs:


                body["chat_template_kwargs"] = {
                    **kwargs, **(body.get("chat_template_kwargs") or {})}

        body.update(getattr(profile, "sampling", None) or {})
        body.update(overrides)

        floor = int(getattr(profile, "min_answer_tokens", 0) or 0)
        if floor and int(body.get("max_tokens") or 0) < floor:
            body["max_tokens"] = floor


        if "max_tokens" not in overrides:
            body["max_tokens"] = min(int(body.get("max_tokens") or 0)
                                     or ANSWER_CEILING, ANSWER_CEILING)
        return self._shaped(body, profile)

    def preset_body(self, name: str) -> dict:

        from ely.kernel.config import DEFAULT_PRESETS


        body = dict(DEFAULT_PRESETS.get(name, {}))
        body.update(self.cfg.presets.get(name) or {})


        profile = type(self)._profile
        body.update((getattr(profile, "presets", None) or {}).get(name) or {})
        return body

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             preset: str | None = None, retries: int = 3,
             deadline: float | None = None, abort=None,
             on_delta: Callable[[str], None] | None = None,
             **overrides) -> Reply:
        messages = self._canonical(messages)
        body: dict[str, Any] = {
            "model": self.cfg.name,
            "messages": messages,
            "max_tokens": self.cfg.max_tokens,
            **self.preset_body(preset or self.preset),
        }


        choice = overrides.pop("tool_choice", None)
        body = self._for_profile(body, overrides)
        if tools:
            body["tools"] = tools
            body["tool_choice"] = choice or "auto"

        last: Exception | None = None
        started = time.monotonic()
        budget_end = started + self.cfg.timeout
        if deadline is not None:
            budget_end = min(deadline, budget_end)
        if abort is not None and abort.is_set():
            raise LLMError("прервано по команде")
        if started >= budget_end:
            raise LLMError("Model request deadline exceeded")

        def finish(reply: Reply) -> Reply:
            # Providers may ignore tool_choice, including when a call is
            # reconstructed from ordinary text instead of a structured field.
            if choice == "none" and reply.tool_calls:
                log.warning("Ignored tool calls in a text-only response")
                reply = Reply(finish="error", usage=reply.usage, timings=reply.timings)
            self._observe(body, reply, time.monotonic() - started, preset or self.preset)
            return reply

        if self.messages_api and on_delta is not None:
            try:
                remaining = budget_end - time.monotonic()
                if remaining <= 0:
                    raise LLMError("Model request deadline exceeded")
                lines = post_stream(f"{self.base}/messages", {**anthropic.request(body), "stream": True},
                                    headers=self.headers, timeout=remaining, total_timeout=remaining,
                                    connect_timeout=min(self.cfg.connect_timeout, remaining),
                                    read_timeout=min(self.cfg.read_timeout, remaining), abort=abort)
                reply = self._reply_from(anthropic.events(lines, on_delta))
                return finish(reply)
            except (ConnectionError, HTTPError, ValueError, KeyError) as error:
                raise LLMError("Messages stream failed") from error
        if on_delta is not None and tools and self._stream_tools is False:
            on_delta = None
        if on_delta is not None:


            try:
                streamed = self._chat_streamed(body, on_delta, abort, budget_end)
            except LLMError:
                raise
            except Exception as error:                   # noqa: BLE001
                if abort is not None and abort.is_set():
                    raise LLMError("прервано по команде") from error
                log.warning("поток ответа не удался, повторяю обычным "
                            "запросом: %s", error)
                streamed = None
            if streamed is not None:
                return finish(streamed)
        failures = 0


        retries = max(retries, int(os.environ.get("ELY_LLM_RETRIES") or 0))
        pause_base = float(os.environ.get("ELY_LLM_RETRY_PAUSE") or 0.75)
        while failures < retries:


            if abort is not None and abort.is_set():
                raise LLMError("прервано по команде")
            remaining = budget_end - time.monotonic()
            if remaining <= 0:
                raise LLMError("Model request deadline exceeded") from last
            try:
                data = post_json(
                    self.base + ("/messages" if self.messages_api else "/chat/completions"),
                    anthropic.request(body) if self.messages_api else body, headers=self.headers,
                    timeout=remaining,
                    connect_timeout=min(self.cfg.connect_timeout, remaining),
                    read_timeout=min(self.cfg.read_timeout, remaining),
                    total_timeout=remaining, abort=abort)
                if self.messages_api:
                    data = anthropic.completion(data)
                reply = self._mend(self._reply_from(data), body)
                return finish(reply)
            except HTTPError as e:
                if e.status < 500:
                    raise LLMError(str(e)) from e
                last = e
            except ConnectionError as e:


                if abort is not None and abort.is_set():
                    raise LLMError("прервано по команде") from e
                last = e


            if self._wait_for_ready(budget_end):
                continue

            failures += 1
            if failures < retries:
                pause = min(pause_base * (2 ** (failures - 1)) +
                            random.uniform(0.0, 0.35),
                            max(0.0, budget_end - time.monotonic()))
                if pause:
                    time.sleep(pause)
        if time.monotonic() >= budget_end:
            raise LLMError("Model request deadline exceeded") from last
        raise LLMError(f"модель недоступна после {failures} попыток: {last}") from last

    def chat_json(self, messages: list[dict], schema: dict,
                  max_tokens: int = 600, deadline: float | None = None,
                  preset: str = "exact", *, on_delta: Callable[[str], None] | None = None,
                  abort=None) -> dict | None:

        stream = {"on_delta": on_delta, "abort": abort} if on_delta else {}
        try:
            reply = self.chat(messages, preset=preset, max_tokens=max_tokens,
                              deadline=deadline, **stream, **json_format(schema))
        except LLMError as error:
            if "response_format" not in str(error) and "schema" not in str(error):
                raise
            log.info("сервер не принял схему ответа — спрашиваю обычно: %s",
                     error)
            reply = self.chat(messages, preset=preset, max_tokens=max_tokens,
                              deadline=deadline, **stream)
        if reply.finish in {"length", "content_filter", "error"}:
            return None
        return parse_json_answer(reply.content)

    @staticmethod
    def _reply_from(data: dict) -> Reply:

        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        return Reply(
            content=msg.get("content") or "",
            tool_calls=[ToolCall.parse(t) for t in (msg.get("tool_calls") or [])],
            usage=data.get("usage") or {},
            reasoning=msg.get("reasoning_content") or "",
            finish=choice.get("finish_reason") or "",
            timings=data.get("timings") or {})


    _RAW_CALL = re.compile(r"<\|tool_call>|<\|tool>\w+:|<\|call:")


    PY_CALL_TEXT = 300

    @staticmethod
    def _mend(reply: Reply, body: dict) -> Reply:

        from .leaked_calls import (
            cut_turn,
            has_json_call,
            has_markup,
            has_py_call,
            salvage,
            salvage_json,
            salvage_py,
            strip_markup,
        )
        from .thought_leak import strip_markers

        reply.content, removed = strip_markers(reply.content, keep_turns=True)
        if removed:
            reply.content = reply.content.strip()
            if not reply.reasoning:
                reply.reasoning = removed
        if not reply.tool_calls and body.get("tools") \
                and has_json_call(reply.content):
            names = {str((t.get("function") or {}).get("name") or "")
                     for t in body["tools"]}
            text, raw = salvage_json(reply.content, names)
            if raw:
                log.warning("модель написала %d вызов(ов) JSON-текстом — "
                            "разобраны кодом", len(raw))
                reply.tool_calls = [ToolCall.parse(r) for r in raw]
                reply.content = text
        if not reply.tool_calls and body.get("tools") \
                and has_py_call(reply.content):
            names = {str((t.get("function") or {}).get("name") or "")
                     for t in body["tools"]}
            text, raw = salvage_py(reply.content, names)


            if raw and len(text) <= LLM.PY_CALL_TEXT:
                log.warning("модель написала %d вызов(ов) питоном-текстом — "
                            "разобраны кодом", len(raw))
                reply.tool_calls = [ToolCall.parse(r) for r in raw]
                reply.content = text
        if not has_markup(reply.content):
            return reply
        text = cut_turn(reply.content)
        if text != reply.content:
            log.warning("модель начала текстом чужой ход («<|turn>») — "
                        "ответ обрезан на нём")
        if not reply.tool_calls and body.get("tools"):
            names = {str((t.get("function") or {}).get("name") or "")
                     for t in body["tools"]}
            text, raw = salvage(text, names)
            if raw:
                log.warning("модель написала %d вызов(ов) текстом — разобраны "
                            "кодом", len(raw))
                reply.tool_calls = [ToolCall.parse(r) for r in raw]
        if not LLM._RAW_CALL.search(text):
            text = strip_markup(text)
        reply.content = text
        return reply



    def _chat_streamed(self, body: dict, on_delta: Callable[[str], None],
                       abort, budget_end: float) -> Reply | None:

        sent = {**body, "stream": True}
        if not self.compatible:
            sent["stream_options"] = {"include_usage": True}
        content: list[str] = []
        reasoning: list[str] = []
        calls: dict[int, dict] = {}
        usage: dict = {}
        timings: dict = {}
        finish = ""
        streamed = False
        done = False
        plain: list[str] = []
        from .leaked_calls import TURN, visible
        remaining = budget_end - time.monotonic()
        if remaining <= 0:
            raise LLMError("Model request deadline exceeded")
        lines = post_stream(
            f"{self.base}/chat/completions", sent, headers=self.headers,
            timeout=remaining,
            connect_timeout=min(self.cfg.connect_timeout, remaining),
            read_timeout=min(self.cfg.read_timeout, remaining),
            total_timeout=remaining, abort=abort)
        try:
            for line in lines:
                if not line.startswith("data:"):
                    if not streamed and len(plain) < 10000:
                        plain.append(line)
                    continue
                streamed = True
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    done = True
                    break
                if not chunk:
                    continue
                data = json.loads(chunk)
                if not isinstance(data, dict) or data.get("error") is not None:
                    raise LLMError("Ошибка в потоке ответа модели")
                usage = data.get("usage") or usage
                timings = data.get("timings") or timings
                for choice in data.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if delta.get("content"):
                        content.append(delta["content"])
                        try:
                            on_delta(visible("".join(content)))
                        except Exception as error:           # noqa: BLE001
                            log.warning("показ потока упал: %s", error)
                    if delta.get("reasoning_content"):
                        reasoning.append(delta["reasoning_content"])
                    for position, piece in enumerate(delta.get("tool_calls") or []):
                        index = int(piece["index"]) if piece.get("index") is not None else position
                        slot = calls.setdefault(index, {
                            "id": "", "type": "function",
                            "function": {"name": "", "arguments": ""}})
                        if piece.get("id"):
                            slot["id"] = piece["id"]
                        fn = piece.get("function") or {}
                        slot["function"]["name"] += fn.get("name") or ""
                        slot["function"]["arguments"] += fn.get("arguments") or ""
                    if choice.get("finish_reason"):
                        finish = choice["finish_reason"]


                if content and TURN.search("".join(content[-12:])):
                    finish = finish or "stop"
                    break
        except LLMError:
            raise
        except Exception as error:  # noqa: BLE001
            if not streamed:
                raise
            raise LLMError("Поток ответа модели прерван") from error
        finally:
            lines.close()
        if streamed and not (done or finish):
            raise LLMError("Поток ответа модели не завершён")
        if not streamed:


            try:
                reply = self._reply_from(json.loads("\n".join(plain) or "{}"))
                return self._mend(reply, body)
            except (json.JSONDecodeError, AttributeError) as error:
                log.warning("сервер ответил не потоком и не JSON: %s", error)
                return None
        if calls:
            self._stream_tools = True
        reply = self._mend(Reply(
            content="".join(content),
            tool_calls=[ToolCall.parse(c) for _i, c in sorted(calls.items())],
            usage=usage, reasoning="".join(reasoning), finish=finish,
            timings=timings), body)
        if not reply.tool_calls and self._RAW_CALL.search(reply.content):
            log.warning("в потоке остался неразобранный вызов инструмента — "
                        "переспрашиваю обычным запросом; дальше запросы с "
                        "инструментами — без потока")
            self._stream_tools = False
            return None
        return reply

    def stream(self, messages: list[dict], preset: str | None = None,
               **overrides) -> Iterator[str]:

        if self.messages_api:
            body = self._for_profile({"model": self.cfg.name, "messages": self._canonical(messages),
                                      "max_tokens": self.cfg.max_tokens}, overrides)
            for line in stream_lines(f"{self.base}/messages", {**anthropic.request(body), "stream": True},
                                     headers=self.headers, timeout=self.cfg.timeout):
                if line.startswith("data:"):
                    event = json.loads(line[5:])
                    if event["type"] == "error":
                        raise LLMError("Messages stream failed")
                    if piece := event.get("delta", {}).get("text"):
                        yield piece
                    if event["type"] == "message_stop":
                        return
            raise LLMError("Incomplete Messages stream")
        body = {"model": self.cfg.name, "messages": messages, "stream": True,
                "max_tokens": self.cfg.max_tokens,
                **self.preset_body(preset or self.preset)}


        body = self._for_profile(body, overrides)
        for line in stream_lines(f"{self.base}/chat/completions", body,
                                 headers=self.headers, timeout=self.cfg.timeout):
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if chunk == "[DONE]":
                return
            try:
                delta = json.loads(chunk)["choices"][0].get("delta", {})
            except (json.JSONDecodeError, KeyError, IndexError):
                continue
            if piece := delta.get("content"):
                yield piece

    def health(self) -> tuple[bool, str]:
        try:
            names = [m.get("id") for m in get_json(
                f"{self.base}/models", headers=self.headers, timeout=8.0).get("data", [])]
        except Exception as e:
            quiet.warn(log, "llm.health: %s", e)
            return False, f"нет связи с {self.base}: {e}"
        if not names:
            return False, "сервер доступен, но не сообщил ни одной модели"
        if self.cfg.name not in names:
            return False, f"модель «{self.cfg.name}» не найдена, сервер отдаёт {names}"
        return True, f"на связи, модели: {names}"


def json_format(schema: dict) -> dict:

    return {"response_format": {"type": "json_schema", "json_schema": {
        "name": "answer", "schema": schema}}}


def parse_json_answer(text: str) -> dict | None:

    text = (text or "").strip()
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(text[start:end + 1])
        except ValueError:
            return None
    return data if isinstance(data, dict) else None
