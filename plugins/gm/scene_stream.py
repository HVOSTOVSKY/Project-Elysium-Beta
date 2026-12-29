"""Expose only finished prose from a single, still-current game scene."""

import json
import re
from time import monotonic

from ely.core.loop import STREAM_EVERY
from ely.core.scope import current_scope

from .campaigns import public
from .scene_options import prose

_START = re.compile(r'^\s*\{\s*"(narration|choices)"\s*:\s*')
_AFTER_CHOICES = re.compile(r'\s*,\s*"narration"\s*:\s*')
_JSON = json.JSONDecoder()
_SENTENCE = re.compile(r'[.!?。！？…][”»」’"]?(?=\s|$|[一-龥ぁ-ヿ])')
_INTERNAL = re.compile(
    r"<[|/a-z]|(?:^|\n)\s*[*_>🎲\s]*"
    r"(?:варианты(?: действий)?|choices|options|選択肢|选项|選項)[*_ \t]*[:：]"
    r"|!\[|(?:^|\s)(?:[A-Za-z]:[\\/]|~/|/(?:home|tmp|mnt|Users)/)",
    re.I,
)


def passage(raw):
    if not isinstance(raw, str) or len(raw) > 16000:
        return ""
    start = _START.match(raw)
    if not start:
        return ""
    if start[1] == "choices":
        try:
            choices, pos = _JSON.raw_decode(raw, start.end())
        except (json.JSONDecodeError, RecursionError):
            return ""
        if not isinstance(choices, list) or len(choices) > 4:
            return ""
        start = _AFTER_CHOICES.match(raw, pos)
        if not start:
            return ""
    field = raw[start.end() :]
    if not field.startswith('"'):
        return ""
    try:
        value, _ = _JSON.raw_decode(field)
    except json.JSONDecodeError:
        try:
            value = json.loads(field + '"')
        except json.JSONDecodeError:
            return ""
    if len(value) > 1800:
        return ""
    end = 0
    for match in _SENTENCE.finditer(value):
        end = match.end()
    return value[:end]


class SceneStream:
    def __init__(self, db, campaign, revision, preview, *, valid=None, world=None):
        self.valid = valid
        self.db = db
        self.key = current_scope(), campaign, revision
        self.world = world
        self.preview = preview
        self.last = ""
        self.next_at = 0.0

    def current(self):
        if self.valid and not self.valid():
            return False
        sql = "SELECT 1 FROM gm_campaign WHERE scope=? AND campaign=? AND revision=?"
        params = self.key
        if self.world is not None:
            sql += " AND world=?"
            params = (*params, self.world)
        return self.db.execute(sql, params).fetchone() is not None

    def event(self, kind, data):
        if kind == "text_delta":
            self.show(data.get("text") or "")

    def narrate(self, raw):
        if monotonic() >= self.next_at:
            self.show(passage(raw))

    def show(self, value):
        value = _INTERNAL.split(prose(value), maxsplit=1)[0].strip()
        if (
            len(value) < 40
            or len(value) > 3000
            or value == self.last
            or not value.startswith(self.last)
            or monotonic() < self.next_at
        ):
            return
        if not all(line.isprintable() for line in value.split("\n")):
            return
        try:
            public(value)
        except ValueError:
            return
        if not self.current():
            return
        self.last = value
        self.next_at = monotonic() + STREAM_EVERY
        self.preview.update(value)
