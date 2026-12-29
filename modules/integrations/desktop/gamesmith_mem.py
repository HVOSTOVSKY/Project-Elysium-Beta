'Elysium'
from __future__ import annotations

import json

OPS = ("state", "find", "new", "compare", "write", "write_all", "freeze", "unfreeze",
       "reset", "remember", "shortcut", "pick", "cancel")
KEYS = ("value", "type", "mode", "addr", "label", "id", "pid")

def _num(v: object) -> float | int | None:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

def mem_act(op: str, root: str, arg: str) -> dict:
    from .gamesmith import _cli_json

    if op not in OPS:
        raise ValueError("Неизвестное действие сканера")
    try:
        want = json.loads(arg or "{}")
    except ValueError as fault:
        raise ValueError("Параметры сканера не разобраны") from fault
    if not isinstance(want, dict):
        raise ValueError("Параметры сканера — объект")
    extra = {k: (str(v)[:80] if isinstance(v, str) else v) for k, v in want.items() if k in KEYS}
    raw = _cli_json("mem", op, f"--query={root[:600]}", f"--arg={json.dumps(extra, ensure_ascii=False)}",
                    timeout=15)
    if not isinstance(raw, dict):
        raise ValueError("Сканер ответил непонятно")
    job = raw.get("job") if isinstance(raw.get("job"), dict) else None
    return {
        "offline": bool(raw.get("offline")), "status": str(raw.get("status") or "")[:600],
        "locked": bool(raw.get("locked")), "count": int(raw.get("count") or 0),
        "type": str(raw.get("type") or "")[:8], "type_label": str(raw.get("type_label") or "")[:40],
        "pid": int(raw.get("pid") or 0),
        "job": {"title": str(job.get("title") or "")[:60], "done": int(job.get("done") or 0),
                "total": int(job.get("total") or 0)} if job else None,
        "procs": [{"pid": int(p.get("pid") or 0), "name": str(p.get("name") or "")[:60], "mb": int(p.get("mb") or 0)}
                  for p in (raw.get("procs") or [])[:8] if isinstance(p, dict)],
        "results": [{"addr": str(r.get("addr") or "")[:20], "value": _num(r.get("value")),
                     "frozen": bool(r.get("frozen"))}
                    for r in (raw.get("results") or [])[:50] if isinstance(r, dict)],
        "shortcuts": [{"id": str(s.get("id") or "")[:16], "label": str(s.get("label") or "")[:60],
                       "value": _num(s.get("value"))}
                      for s in (raw.get("shortcuts") or [])[:12] if isinstance(s, dict)],
    }
