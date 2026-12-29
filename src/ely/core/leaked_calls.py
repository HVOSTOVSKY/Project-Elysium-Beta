"""Detect tool calls and simulated conversation turns emitted as plain text."""

from __future__ import annotations

import json
import re

QUOTE = '<|"|>'

TURN = re.compile(r"<\|turn>\s*user\b|<turn\|>")

_OWN_TURN = re.compile(r"<\|turn>(?:\s*model\b)?")


_HEAD = re.compile(r"<\|(?:tool_call>|tool>|(?=call:))\s*(?:\w+:)?\s*"
                   r"([A-Za-z_][\w.-]*)\s*\{")
_CLOSE = re.compile(r"\s*(?:<tool_call\|>|<tool\|>)")

_MARKUP = re.compile(r"<\|[\w\"]{1,24}\|?>|<\w{1,24}\|>")
_BARE = re.compile(r"[^,}\]]*")


def has_markup(text: str) -> bool:
    return "<|" in text or "|>" in text


def cut_turn(text: str) -> str:

    found = TURN.search(text or "")
    return text[:found.start()] if found else text


def _skip(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t\r\n,":
        i += 1
    return i


def _value(s: str, i: int):
    i = _skip(s, i)
    if s.startswith(QUOTE, i):
        end = s.find(QUOTE, i + len(QUOTE))
        if end < 0:
            raise ValueError("строка без конца")
        return s[i + len(QUOTE):end], end + len(QUOTE)
    if i < len(s) and s[i] == '"':
        decoded, end = json.JSONDecoder().raw_decode(s, i)
        return decoded, end
    if i < len(s) and s[i] == "{":
        return _object(s, i)
    if i < len(s) and s[i] == "[":
        out: list = []
        i += 1
        while True:
            i = _skip(s, i)
            if i >= len(s):
                raise ValueError("список без конца")
            if s[i] == "]":
                return out, i + 1
            item, i = _value(s, i)
            out.append(item)
    bare = _BARE.match(s, i)
    token = bare.group(0).strip() if bare else ""
    end = bare.end() if bare else i
    if end == i:
        raise ValueError("ожидалось значение")
    low = token.lower()
    if low in ("true", "false"):
        return low == "true", end
    if low in ("null", "none"):
        return None, end
    try:
        return (float(token) if "." in token else int(token)), end
    except ValueError:
        return token, end


def _object(s: str, i: int) -> tuple[dict, int]:
    out: dict = {}
    i += 1
    while True:
        i = _skip(s, i)
        if i >= len(s):
            raise ValueError("объект без конца")
        if s[i] == "}":
            return out, i + 1
        colon = s.find(":", i)
        if colon < 0:
            raise ValueError("ключ без двоеточия")
        key = s[i:colon].replace(QUOTE, "").strip().strip('"')
        if not key or "}" in key:
            raise ValueError("пустой ключ")
        value, i = _value(s, colon + 1)
        out[key] = value


def salvage(text: str, names: set[str] | None = None) -> tuple[str, list[dict]]:

    calls: list[dict] = []
    pieces: list[str] = []
    pos = 0
    for head in _HEAD.finditer(text or ""):
        if head.start() < pos:
            continue
        name = head.group(1)
        if names is not None and name not in names:
            continue
        try:
            args, end = _object(text, head.end() - 1)
        except (ValueError, RecursionError):
            continue
        close = _CLOSE.match(text, end)
        end = close.end() if close else end
        pieces.append(text[pos:head.start()])
        pos = end
        calls.append({"id": f"leak_{len(calls)}", "type": "function",
                      "function": {"name": name, "arguments":
                                   json.dumps(args, ensure_ascii=False)}})
    pieces.append((text or "")[pos:])
    return "".join(pieces), calls


_JSON_HEAD = re.compile(r'\{\s*"(?:action|tool|tool_name|name|function)"\s*:')
_JSON_NAME = ("action", "tool", "tool_name", "name", "function")
_JSON_ARGS = ("parameters", "arguments", "args", "params", "input")
_EMPTY_FENCE = re.compile(r"```[a-z]*\s*```")


def has_json_call(text: str) -> bool:
    return bool(_JSON_HEAD.search(text or ""))


def _json_call(obj, names: set[str]) -> tuple[str, dict] | None:
    if not isinstance(obj, dict):
        return None
    inner = obj.get("function")
    if isinstance(inner, dict):
        obj = inner
    name = next((obj[k] for k in _JSON_NAME
                 if isinstance(obj.get(k), str)), "")
    if name not in names:
        return None
    args: object = next((obj[k] for k in _JSON_ARGS if k in obj), {})
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return None
    return (name, args) if isinstance(args, dict) else None


def salvage_json(text: str, names: set[str]) -> tuple[str, list[dict]]:

    calls: list[dict] = []
    pieces: list[str] = []
    pos = 0
    decoder = json.JSONDecoder()
    for head in _JSON_HEAD.finditer(text or ""):
        if head.start() < pos:
            continue
        try:
            obj, end = decoder.raw_decode(text, head.start())
        except (ValueError, RecursionError):
            continue
        found = _json_call(obj, names)
        if found is None:
            continue
        pieces.append(text[pos:head.start()])
        pos = end
        calls.append({"id": f"leak_json_{len(calls)}", "type": "function",
                      "function": {"name": found[0], "arguments":
                                   json.dumps(found[1], ensure_ascii=False)}})
    if not calls:
        return text, []
    pieces.append(text[pos:])
    cleaned = _EMPTY_FENCE.sub("", "".join(pieces))
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip(), calls


def strip_markup(text: str) -> str:
    cleaned = _MARKUP.sub("", _OWN_TURN.sub("", text or ""))
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def visible(text: str) -> str:

    from .thought_leak import strip_markers

    text, _ = strip_markers(text, streaming=True, keep_turns=True)
    json_call = _JSON_HEAD.search(text or "")
    if json_call:

        text = re.sub(r"```[a-z]*\s*$", "", text[:json_call.start()]).rstrip()
    if not has_markup(text or "") and not (text or "").endswith("<"):
        return text
    text = cut_turn(text or "")
    text, _calls = salvage(text)
    unfinished = re.search(r"<\|(?:tool_call>|tool>|call:)", text)
    if unfinished:
        text = text[:unfinished.start()]

    text = re.sub(r"<\|?[\w\"]*$", "", text)
    return strip_markup(text)


_PY_CALL = re.compile(r"(?m)^[ \t]*`?([A-Za-z_][\w.]*)\((.*)\)`?[ \t]*$")
_PY_ARG = re.compile(
    r"\s*([^\W\d]\w*)\s*=\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|"
    r"«[^»]*»|[^,]+?)\s*(?:,|$)")


def _py_value(raw: str):
    raw = raw.strip()
    if raw[:1] == '"':
        return json.loads(raw)
    if raw[:1] in ("'", "«"):
        return raw[1:-1]
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("none", "null"):
        return None
    try:
        return float(raw) if "." in raw else int(raw)
    except ValueError:
        return raw


def _py_args(text: str) -> dict | None:

    out: dict = {}
    pos = 0
    text = text.strip()
    while pos < len(text):
        found = _PY_ARG.match(text, pos)
        if not found or found.end() == pos:
            return None
        try:
            out[found.group(1)] = _py_value(found.group(2))
        except ValueError:
            return None
        pos = found.end()
    return out


def has_py_call(text: str) -> bool:
    return "(" in (text or "") and bool(_PY_CALL.search(text or ""))


def salvage_py(text: str, names: set[str]) -> tuple[str, list[dict]]:

    calls: list[dict] = []

    def take(found: re.Match) -> str:
        name = found.group(1)
        args = _py_args(found.group(2)) if name in names else None
        if args is None:
            return found.group(0)
        calls.append({"id": f"leak_py_{len(calls)}", "type": "function",
                      "function": {"name": name, "arguments":
                                   json.dumps(args, ensure_ascii=False)}})
        return ""

    cleaned = _PY_CALL.sub(take, text or "")
    if not calls:
        return text, []
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip(), calls
