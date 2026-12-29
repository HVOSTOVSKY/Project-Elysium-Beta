"""Share progress events across the CLI, Telegram and the panel."""

from __future__ import annotations

from collections.abc import Callable

KINDS = frozenset({
    "tool_start", "tool_done", "tool_blocked",
    "text_delta", "compacted", "work_progress",
    "model_retry", "model_timeout", "model_down",
})

Handler = Callable[[dict], None]


def make_reporter(
    handlers: dict[str, Handler] | None = None,
    *,
    on_unknown: Handler | None = None,
) -> Callable[[str, dict], None]:

    table = {k: v for k, v in (handlers or {}).items() if callable(v)}

    def report(kind: str, data: dict) -> None:
        fn = table.get(kind)
        if fn is not None:
            fn(data or {})
            return
        if on_unknown is not None:
            on_unknown({**(data or {}), "kind": kind})

    return report


def cli_handlers(*, paint) -> dict[str, Handler]:

    import json

    def tool_start(data: dict) -> None:
        args = json.dumps(data.get("args") or {}, ensure_ascii=False)[:90]
        print(paint(f"  → {data.get('tool')} {args}", "dim"))

    def tool_done(data: dict) -> None:
        if not data.get("ok"):
            print(paint(f"  ✗ {data.get('tool')} не отработал", "r"))

    def tool_blocked(data: dict) -> None:
        print(paint(f"  ⛔ {data.get('reason')}", "y"))

    def compacted(data: dict) -> None:
        print(paint(f"  ⟲ {data.get('note')}", "dim"))

    def model_retry(data: dict) -> None:
        print(paint(f"  … модель не отвечает, попытка {data.get('attempt')}",
                    "y"))

    def model_down(data: dict) -> None:
        print(paint(f"  ✗ модель недоступна: {data.get('error')}", "r"))

    return {
        "tool_start": tool_start,
        "tool_done": tool_done,
        "tool_blocked": tool_blocked,
        "compacted": compacted,
        "model_retry": model_retry,
        "model_down": model_down,
    }
