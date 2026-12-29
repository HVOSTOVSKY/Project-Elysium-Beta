"""Define extension contracts."""

from __future__ import annotations

import inspect
import math
import re
import types
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, Union, get_args, get_origin, get_type_hints


class Status(StrEnum):
    LOADED = "loaded"
    FAILED = "failed"
    DISABLED = "disabled"
    BROKEN = "broken"


class Risk(StrEnum):
    SAFE = "safe"
    WRITE = "write"
    DANGER = "danger"


@dataclass
class ToolSpec:
    name: str
    description: str
    params: dict
    fn: Callable
    risk: Risk = Risk.SAFE
    owner: str = ""
    core: bool = False
    side_effects: bool = False

    def function_schema(self) -> dict:


        schema = {k: v for k, v in self.params.items()
                  if not str(k).startswith("x-")}
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": schema}}


def tool(description: str, params: dict | None = None, *,
         risk: Risk = Risk.SAFE, core: bool = False, name: str | None = None,
         side_effects: bool = False, aliases: dict[str, str] | None = None,
         ignore: tuple[str, ...] = ()):

    def deco(fn):
        schema = dict(params or _schema_from_signature(fn))
        if aliases:
            schema["x-aliases"] = dict(aliases)
        if ignore:
            schema["x-ignore"] = list(ignore)
        fn.__ely_tool__ = {
            "name": name or fn.__name__,
            "description": description,
            "params": schema,
            "risk": risk,
            "core": core,
            "side_effects": side_effects,
        }
        return fn
    return deco


def hook(event: str, *, priority: int = 50, blocking: bool = False):
    def deco(fn):
        fn.__ely_hook__ = {"event": event, "priority": priority, "blocking": blocking}
        return fn
    return deco


_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean",
               list: "array", dict: "object"}


def _annotation_schema(annotation: Any) -> dict:
    origin = get_origin(annotation)
    args = get_args(annotation)
    if origin in (Union, types.UnionType):
        nullable = type(None) in args
        choices = [_annotation_schema(a) for a in args if a is not type(None)]
        if len(choices) == 1 and nullable:
            return {**choices[0], "nullable": True}
        return {"anyOf": choices + ([{"type": "null"}] if nullable else [])}
    if origin is list:
        return {"type": "array", "items": _annotation_schema(args[0]) if args else {}}
    if origin is dict:
        value = _annotation_schema(args[1]) if len(args) > 1 else {}
        return {"type": "object", "additionalProperties": value}
    return {"type": _JSON_TYPES.get(annotation, "string")}


def _schema_from_signature(fn: Callable) -> dict:
    sig = inspect.signature(fn)
    try:
        hints = get_type_hints(fn)
    except (NameError, TypeError):
        hints = {}
    props, required = {}, []
    for pname, parameter in sig.parameters.items():
        if pname in ("self", "ctx"):
            continue
        annotation = hints.get(pname, parameter.annotation)
        props[pname] = _annotation_schema(annotation)
        if parameter.default is inspect.Parameter.empty:
            required.append(pname)
        else:
            props[pname]["default"] = parameter.default
    return {"type": "object", "properties": props, "required": required,
            "additionalProperties": False}


_KWARG = re.compile(r'(?<![\w])([A-Za-z_]\w*)\s*[=:]\s*(?:"((?:[^"\\]|\\.)*)"'
                    r"|'((?:[^'\\]|\\.)*)'|(-?\d+(?:\.\d+)?|true|false)"
                    r"(?![\w.]))")


def salvage_args(schema: dict, args: dict) -> dict:

    if not isinstance(args, dict):
        return args
    props = schema.get("properties", {})
    junk = [k for k in args if k not in props and re.search(r'[=("<]', str(k))]
    if not props or not junk:
        return args
    out = {k: v for k, v in args.items() if k not in junk}
    for key in junk:
        for m in _KWARG.finditer(str(key)):
            name = m.group(1)
            if name not in props or name in out:
                continue
            if m.group(4) is not None:
                raw = m.group(4)
                kind = props[name].get("type")
                value: Any = (raw == "true" if raw in ("true", "false") else
                              int(raw) if kind == "integer" and "." not in raw
                              else float(raw) if kind == "number" else raw)
            else:
                text = m.group(2) if m.group(2) is not None else m.group(3)
                value = (text.replace('\\"', '"').replace("\\'", "'")
                         .replace("\\n", "\n"))
            out[name] = value
    return out


def validate_tool_args(schema: dict, args: dict) -> dict:

    if not isinstance(args, dict):
        raise TypeError("аргументы инструмента должны быть объектом")
    args = dict(args)
    for other, real in (schema.get("x-aliases") or {}).items():
        if other in args:
            value = args.pop(other)
            if real in args and (type(args[real]) is not type(value) or args[real] != value):
                raise TypeError(f"Conflicting arguments for {real}")
            args[real] = value
    for name in schema.get("x-ignore") or ():
        args.pop(name, None)
    props = schema.get("properties", {})
    missing = [name for name in schema.get("required", []) if name not in args]
    if missing:
        raise TypeError("не хватает аргументов: " + ", ".join(missing))
    unknown = set(args) - set(props)
    if unknown and schema.get("additionalProperties") is False:
        raise TypeError("неизвестные аргументы: " + ", ".join(sorted(unknown)))
    extra = schema.get("additionalProperties")
    default = extra if isinstance(extra, dict) else {}
    return {name: _validate_value(name, value, props.get(name, default))
            for name, value in args.items()}


def _validate_value(name: str, value: Any, schema: dict) -> Any:
    if value is None and schema.get("nullable"):
        return None
    expected = schema.get("type")
    if isinstance(value, float) and not math.isfinite(value):
        raise TypeError(f"{name}: требуется конечное число")
    if isinstance(expected, list):
        for kind in expected:
            try:
                return _validate_value(name, value, {**schema, "type": kind})
            except TypeError:
                continue
        raise TypeError(f"{name}: ожидался тип из {expected}")
    if expected == "boolean" and isinstance(value, str):
        low = value.lower()
        if low in {"true", "false"}:
            value = low == "true"
    checks = {
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "array": lambda v: isinstance(v, list),
        "object": lambda v: isinstance(v, dict),
        "null": lambda v: v is None,
    }
    if expected in checks and not checks[expected](value):
        raise TypeError(f"{name}: ожидался тип {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise TypeError(f"{name}: значение вне допустимого списка")
    if expected in ("number", "integer") and (
        ("minimum" in schema and value < schema["minimum"])
        or ("maximum" in schema and value > schema["maximum"])
    ):
        raise TypeError(f"{name}: число вне допустимого диапазона")
    if expected == "array" and isinstance(schema.get("items"), dict):
        return [_validate_value(f"{name}[{i}]", item, schema["items"])
                for i, item in enumerate(value)]
    if expected == "object":
        try:
            return validate_tool_args(schema, value)
        except TypeError as error:
            raise TypeError(f"{name}: {error}") from error
    if "anyOf" in schema:
        for option in schema["anyOf"]:
            try:
                return _validate_value(name, value, option)
            except TypeError:
                pass
        raise TypeError(f"{name}: значение не соответствует ни одному допустимому типу")
    return value


@dataclass
class Manifest:
    name: str
    version: str = "0.0.0"
    description: str = ""
    provides: list[str] = field(default_factory=list)
    requires: list[str] = field(default_factory=list)
    permissions: list[str] = field(default_factory=list)
    enabled: bool = True
    path: Path | None = None


@dataclass
class Context:

    cfg: Any
    bus: Any
    store: Any
    log: Any
    home: Path
    llm: Any = None


class Plugin:

    manifest: Manifest
    ctx: Context | None = None

    def _require_context(self) -> Context:
        """Return the active context for a synchronous plugin operation."""
        ctx = self.ctx
        if ctx is None:
            name = getattr(getattr(self, "manifest", None), "name", type(self).__name__)
            raise RuntimeError(f"{name} context unavailable")
        return ctx

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx

    def teardown(self) -> None:
        self.ctx = None

    def health(self) -> tuple[bool, str]:
        return True, "ok"

    def flag(self, key: str = "enabled", default=None):

        from . import flags as _flags
        name = str(getattr(getattr(self, "manifest", None), "name", "") or "")
        if default is None:
            cfg = getattr(getattr(self, "ctx", None), "cfg", None)
            raw = getattr(cfg, name, None) if name else None
            if isinstance(raw, dict) and key in raw:
                default = raw[key]
            elif hasattr(self, key):


                default = getattr(self, key)
            elif key == "enabled":
                default = True
        return _flags.get(name, key, default)


class Channel(Protocol):

    def start(self) -> None: ...
    def stop(self) -> None: ...


class Service(Protocol):

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def tick(self) -> None: ...
