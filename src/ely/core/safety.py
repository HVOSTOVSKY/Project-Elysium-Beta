"""Classify actions as allowed, subject to confirmation or denied."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class Level(StrEnum):
    ALLOW = "allow"
    CONFIRM = "confirm"
    DENY = "deny"


class Role(StrEnum):

    ADMIN = "admin"
    MODERATOR = "moderator"
    GUEST = "guest"


GUEST_TOOLS = {
    "recall", "remember", "now", "resources",
    "research", "kb_search", "kb_list", "web_search", "web_fetch",
    "web_diagnose",


    "imagine", "image_prompting", "comfy_status", "send_file",
    "reminder_add", "daily_list", "reminder_cancel_last", "evening_setup",
    "tool_search",
}


MODERATOR_TOOLS = GUEST_TOOLS | {
    "model_status", "model_start", "model_stop", "model_route",
    "route_explain", "comfy_control", "comfy_restart", "health_report",
}
MODERATOR_OPERATIONS = {
    "model_start", "model_stop", "model_route", "comfy_control", "comfy_restart",
}


GUEST_READABLE = ()


@dataclass
class Verdict:
    level: Level
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.level is Level.ALLOW


class Safety:
    def __init__(self, cfg):
        self.mode = cfg.approvals
        self.forbidden = [re.compile(p, re.I) for p in cfg.forbidden]
        self.dangerous = [re.compile(p, re.I) for p in cfg.dangerous]
        self.protected = [Path(p) for p in cfg.protected]

    def command(self, cmd: str) -> Verdict:
        for rx in self.forbidden:
            if rx.search(cmd):
                return Verdict(Level.DENY, f"запрещено правилом: {rx.pattern}")
        if self.mode == "off":
            return Verdict(Level.ALLOW)
        for rx in self.dangerous:
            if rx.search(cmd):
                return Verdict(Level.CONFIRM, f"опасная команда: {rx.pattern}")
        return Verdict(Level.ALLOW)

    def danger(self, cmd: str) -> Verdict:

        for rx in self.forbidden:
            if rx.search(cmd):
                return Verdict(Level.DENY, f"запрещено правилом: {rx.pattern}")
        if self.mode == "off":
            return Verdict(Level.ALLOW)
        return Verdict(Level.CONFIRM, "опасное действие требует подтверждения")

    def write(self, path: str | Path) -> Verdict:
        p = Path(path).expanduser().resolve()
        for prot in self.protected:
            prot = prot.expanduser()
            try:
                if p == prot or prot in p.parents:
                    return Verdict(Level.CONFIRM, f"защищённый путь: {prot}")
            except OSError:
                continue
        if self.mode == "off":
            return Verdict(Level.ALLOW)
        return Verdict(Level.ALLOW)

    @staticmethod
    def redact(text: str) -> str:

        patterns = [
            (r"(sk-[A-Za-z0-9]{16,})", "sk-***"),
            (r"(ghp_[A-Za-z0-9]{16,})", "ghp_***"),
            (r"(hf_[A-Za-z0-9]{16,})", "hf_***"),
            (r"(\d{9,10}:[A-Za-z0-9_-]{35})", "***:telegram-token"),
            (r"((?i:password|passwd|secret|api[_-]?key)\s*[:=]\s*)\S+", r"\1***"),
            (r"(-----BEGIN [A-Z ]*PRIVATE KEY-----)[\s\S]+?(-----END)", r"\1***\2"),
        ]
        for rx, repl in patterns:
            text = re.sub(rx, repl, text)
        return text
