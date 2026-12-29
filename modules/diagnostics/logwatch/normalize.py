"""Group similar log entries under one pattern."""
from __future__ import annotations

import re

RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"https?://\S+"), "<url>"),
    (re.compile(r"(?<![\w/])/[\w./~-]{4,}"), "<путь>"),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?"), "<адрес>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<hex>"),
    (re.compile(r"\b[0-9a-fA-F]{8,}\b"), "<hex>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]?\d{2}:\d{2}(:\d{2})?"), "<время>"),
    (re.compile(r"\b\d+[.,]\d+\b"), "<n>"),
    (re.compile(r"\b\d+\b"), "<n>"),
    (re.compile(r"«[^»]{0,80}»"), "«<имя>»"),
    (re.compile(r"'[^']{0,80}'"), "'<имя>'"),
)

LINE = re.compile(
    r"^\w{3}\s+\d+\s[\d:]+\s+\S+\s+\S+?\[\d+\]:\s*"
    r"(?:(?P<date>\d{2}-\d{2})\s+)?"
    r"(?:(?P<time>[\d:]{8})\s+)?"
    r"(?:(?P<level>DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+)?"
    r"(?:(?P<logger>[\w.]+)\s+)?"
    r"(?P<text>.*)$"
)

LEVELS = ("WARNING", "ERROR", "CRITICAL")

def parse(line: str) -> dict | None:
    """Parse a recognized log line or return None."""
    match = LINE.match(line.rstrip())
    if match is None:
        return None
    text = (match.group("text") or "").strip()
    if not text:
        return None
    return {"level": match.group("level") or "",
            "logger": match.group("logger") or "",
            "text": text}

def template(text: str) -> str:
    """Extract the stable part of a message without variable details."""
    out = str(text or "").strip()
    for pattern, replacement in RULES:
        out = pattern.sub(replacement, out)
    out = re.sub(r"\s+", " ", out).strip()

    return out[:200]
