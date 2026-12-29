"""Review code in a fresh model context."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from ely.i18n import pack

REVIEWER = pack("ru")["verify"]["reviewer"]
MAX_DIFF = 24_000
MAX_CONTEXT = 8_000


def diff_of(target: Path, repo: Path) -> str:
    """Diff the path against HEAD and include new files in full."""
    rel = target.relative_to(repo) if target != repo else Path()
    try:
        out = subprocess.run(
            ["git", "diff", "HEAD", "--", str(rel)],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as fault:
        return f"(дифф не снялся: {fault})"
    if out.strip():
        return out[:MAX_DIFF]
    if target.is_file() and not _tracked(rel, repo):
        text = target.read_text(encoding="utf-8", errors="replace")
        return f"Новый файл {rel}:\n{text[:MAX_DIFF]}"
    return ""


def _tracked(rel: Path, repo: Path) -> bool:
    try:
        return (
            subprocess.run(
                ["git", "ls-files", "--error-unmatch", str(rel)],
                cwd=repo,
                capture_output=True,
                timeout=30,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def context_of(target: Path) -> str:
    """Include nearby imports and helpers from the start of the changed file."""
    if not target.is_file():
        return ""
    text = target.read_text(encoding="utf-8", errors="replace")
    return text[:MAX_CONTEXT]


def ask(
    llm,
    diff: str,
    context: str,
    focus: str = "",
    *,
    goal: str = "",
    constraints: str = "",
    checks: str = "",
    failures: str = "",
    locale="ru",
) -> str:
    """Request one review with a fresh history on the same model."""
    user = json.dumps(
        {
            "diff": diff,
            "context": context,
            "focus": focus,
            "goal": goal,
            "constraints": constraints,
            "checks": checks,
            "failures": failures,
        },
        ensure_ascii=False,
    )
    reply = llm.chat(
        [
            {"role": "system", "content": REVIEWER if locale == "ru" else pack(locale)["verify"]["reviewer"]},
            {"role": "user", "content": user},
        ],
        preset="code",
        max_tokens=2500,
    )
    return str(getattr(reply, "content", "") or "").strip()


def structured(llm, diff: str, *, locale="ru") -> dict:
    if (
        not callable(getattr(llm, "chat_json", None))
        or not diff.strip()
        or len(diff) > 24000
    ):
        return {
            "complete": False,
            "findings": [],
            "reason": "ревью недоступно или дифф требует разбиения",
        }
    schema: dict = {
        "type": "object",
        "additionalProperties": False,
        "required": ["complete", "findings"],
        "properties": {
            "complete": {"type": "boolean"},
            "findings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["severity", "detail"],
                    "properties": {
                        "severity": {
                            "type": "string",
                            "enum": ["critical", "important", "minor"],
                        },
                        "detail": {"type": "string"},
                    },
                },
            },
        },
    }
    from . import evidence

    deck = diff.startswith("ПРОЕКТ presentation\n")
    if deck:
        finding = schema["properties"]["findings"]["items"]
        finding["required"].extend(["category", "evidence"])
        finding["properties"].update(
            category={"type": "string", "enum": evidence.CATEGORIES},
            evidence={"type": "string"},
        )
    try:
        result = llm.chat_json(
            [
                {
                    "role": "system",
                    "content": pack(locale)["verify"]["deck" if deck else "structured"],
                },
                {"role": "user", "content": evidence.numbered(diff) if deck else diff},
            ],
            schema,
            max_tokens=2500,
            deadline=time.monotonic() + 240,
        )
    except Exception as error:  # noqa: BLE001 - Block completion when review is unavailable
        return {"complete": False, "findings": [], "reason": str(error)}
    invalid = {"complete": False, "findings": [], "reason": "Invalid review response"}
    if (
        not isinstance(result, dict)
        or type(result.get("complete")) is not bool
        or not isinstance(result.get("findings"), list)
    ):
        return invalid
    if deck:
        return evidence.calibrate(result, diff)
    for finding in result["findings"]:
        if (
            not isinstance(finding, dict)
            or finding.get("severity") not in ("critical", "important", "minor")
            or not isinstance(finding.get("detail"), str)
            or not finding["detail"].strip()
        ):
            return invalid
    return result
