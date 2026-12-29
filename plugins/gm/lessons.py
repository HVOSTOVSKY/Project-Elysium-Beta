"""Profile-local storytelling techniques learned by the host's companion."""

import re
from urllib.parse import urlsplit

from ely.core.personal import owner_scopes
from ely.core.scope import current_role, current_scope

from .campaigns import checked, public

_CARD = re.compile(
    r"(?:ПРИ[ЕЁ]М|NAME)\s*:\s*([^|]+)\|\s*(?:КОГДА|WHEN)\s*:\s*([^|]+)\|\s*"
    r"(?:КАК|HOW)\s*:\s*([^|]+)(?:\|\s*(?:ОТКУДА|SOURCE)\s*:\s*([^|]+))?",
    re.I,
)
_URL = re.compile(r"""https?://[^\s<>()\[\]"']+""", re.I)
_STOP = {"когда", "сцена", "герой", "персонаж", "игрок", "только", "после", "этого", "который"}


_CJK = re.compile("[ぁ-ヿ㐀-鿿]+")


def _words(value):
    value = value.casefold().replace("ё", "е")
    words = re.findall(r"[^\W\d_]{3,}", _CJK.sub(" ", value))
    return {word[:5] for word in words if word not in _STOP} | {
        term for term in _CJK.findall(value) if len(term) >= 2
    }


def parse(answer):
    if not isinstance(answer, str) or len(answer) > 1200:
        return None
    match = _CARD.fullmatch(answer.strip().strip("«»"))
    if not match:
        return None
    name, when, how, source = [s.strip() for s in match.groups("")]
    try:
        public(checked(name, 80))
        public(checked(when, 160))
        public(checked(how, 400))
        if len(name) < (2 if _CJK.search(name) else 3) or not _words(when) or len(how) < 10:
            return None
        if source:
            url = urlsplit(checked(source, 500))
            if not (_URL.fullmatch(source) and url.hostname and url.username is None):
                return None
    except ValueError:
        return None
    return name, when, how, source


class LessonBook:
    def __init__(self, db, language):
        self.language = language
        self.topics = tuple(language["topics"].items())
        self.db = db
        db.execute("""CREATE TABLE IF NOT EXISTS gm_lessons(
            id INTEGER PRIMARY KEY AUTOINCREMENT, normalized TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL, cues TEXT NOT NULL, technique TEXT NOT NULL,
            source TEXT NOT NULL, topic TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0)""")

    def add(self, answer, topic="", *, evidence=None):
        card = parse(answer)
        if not card:
            return "карточка не распознана"
        name, when, how, source = card
        if evidence is not None:
            if not source or source not in evidence:
                return "источник не подтверждён"
        with self.db.transaction("gm.lesson.add"):
            inserted = self.db.execute(
                "INSERT INTO gm_lessons(normalized,name,cues,technique,source,topic) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(normalized) DO NOTHING",
                (" ".join(name.casefold().split()), name, when, how, source, topic),
            )
            if not inserted.rowcount:
                return f"уже есть: «{name}»"
            self.db.execute(
                "DELETE FROM gm_lessons WHERE id NOT IN "
                "(SELECT id FROM gm_lessons ORDER BY id DESC LIMIT 60)"
            )
        return f"запомнила приём «{name}»"

    def load(self):
        rows = self.db.execute(
            "SELECT id,name,cues,technique,source,topic,used FROM gm_lessons ORDER BY id"
        )
        keys = ("id", "name", "when", "how", "src", "topic", "used")
        return [dict(zip(keys, row, strict=True)) for row in rows]

    def pick(self, scene):
        words = _words(scene)
        candidates = []
        for card in self.load():
            cues = _words(card["when"])
            hits = sum(
                cue in scene if _CJK.fullmatch(cue) else any(w.startswith(cue) for w in words)
                for cue in cues
            )
            if hits and hits >= min(2, len(cues)):
                candidates.append((-hits, card["used"], card["id"], card))
        return [row[-1] for row in sorted(candidates)[:2]]

    def for_scene(self, story, question=""):
        if current_role() != "admin" or current_scope() not in owner_scopes(None):
            return []
        fields = ("world", "location", "tone", "objective", "last", "premise")
        scene = " ".join(str(story.get(k) or "") for k in fields)
        cards = self.pick(f"{question} {scene}")
        if cards:
            story["optional_narrative_style"] = [row["how"] for row in cards]
        return cards

    def used(self, cards):
        if cards:
            with self.db.transaction("gm.lesson.used"):
                for card in cards:
                    self.db.execute("UPDATE gm_lessons SET used=used+1 WHERE id=?", (card["id"],))
