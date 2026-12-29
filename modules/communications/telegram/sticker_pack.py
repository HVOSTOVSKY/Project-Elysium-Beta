"""Local sticker selection, lookup and per-chat delivery limits."""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile

MIN_GAP_MINUTES = 20
MIN_GAP_TURNS = 4
log = logging.getLogger(__name__)


def _norm(value: str) -> str:
    return re.sub(r"[^\w-]+", " ", str(value).lower().replace("ё", "е")).strip()


def active_name(root: Path) -> str:
    pointer = root / "active"
    try:
        if root.is_symlink() or pointer.is_symlink() or not pointer.is_file():
            return ""
        return pointer.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return ""


@dataclass
class Pack:
    name: str
    rows: list[dict]

    @classmethod
    def active(cls, home) -> Pack | None:
        root = Path(home) / "stickers"
        return cls.load(root, active_name(root))

    @classmethod
    def load(cls, root: Path, name: str) -> Pack | None:
        if (not name or name in {".", ".."} or any(mark in name for mark in "/\\:")
                or not name.isprintable() or name != name.strip() or root.is_symlink()):
            return None
        source = root / name / "pack.json"
        try:
            if source.parent.is_symlink() or source.is_symlink() or not source.is_file():
                return None
            data = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("stickers"), list):
            return None
        rows = [
            r
            for r in data["stickers"]
            if isinstance(r, dict)
            and all(
                isinstance(r.get(k), str)
                and r[k].strip()
                and len(r[k].splitlines()) == 1
                for k in ("file_id", "emotion")
            )
        ]
        return cls(str(data.get("name") or name), rows) if rows else None

    def keys(self) -> list[str]:

        return [r["emotion"] for r in self.rows if not r.get("rare")]

    def describe(self, query: str = "", offset: int = 0) -> str:

        words = set(_norm(query).split())
        rows = [
            r
            for r in self.rows
            if query.strip() == "*"
            or (
                words
                & set(
                    _norm(
                        " ".join(
                            str(r.get(k, ""))
                            for k in ("emotion", "words", "when", "caption")
                        )
                    ).split()
                )
                if words
                else not r.get("rare")
            )
        ]
        if not rows:
            return "Нет подходящего стикера. Ответь словами, не подменяй смысл случайным мемом."
        start = max(0, int(offset))
        if start >= len(rows):
            return f"Набор «{self.name}»: конец списка, совпадений {len(rows)}."
        regular = sum(not r.get("rare") for r in self.rows)
        header = (
            f"Набор «{self.name}»: доступно {len(self.rows)}, обычных {regular}, "
            f"ситуативных {len(self.rows) - regular}. Все подключены.\n"
            f"Показаны {start + 1}–{min(start + 12, len(rows))} из {len(rows)} совпадений. "
            "Ключ → когда уместен:\n"
        )
        text = header + "\n".join(
            f"{r['emotion']} → {r.get('when') or r.get('caption') or r['emotion']}"
            + (" [ситуативный мем]" if r.get("rare") else "")
            for r in rows[start : start + 12]
        )
        if start + 12 < len(rows):
            text += f"\nДальше: list_stickers(query={query!r}, offset={start + 12})."
        if not query.strip():
            text += "\nМемы ищи по ситуации; query='*' показывает весь доступный набор."
        return text

    def pick(self, emotion: str) -> str:

        want = _norm(emotion)
        if not want:
            return ""
        words = set(want.split())
        for row in self.rows:
            if _norm(row["emotion"]) == want:
                return str(row["file_id"])
        if words & {"не", "нет", "no", "not", "without"}:
            return ""
        common = [r for r in self.rows if not r.get("rare")]
        for row in common:
            variants = {_norm(row["emotion"]), *_norm(row.get("words", "")).split()}
            if words & variants:
                return str(row["file_id"])
        for row in common:
            stem = _norm(row["emotion"])[:4]
            if len(stem) == 4 and any(w.startswith(stem) for w in words):
                return str(row["file_id"])
        return ""


@dataclass
class Gap:
    minutes: float = MIN_GAP_MINUTES
    last: dict = field(default_factory=dict)
    min_turns: int = 0
    path: Path | None = None
    turns: dict = field(default_factory=dict)
    messages: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.path is None:
            return
        if self.path.parent.is_symlink() or self.path.is_symlink():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for name in ("last", "turns", "messages", "files"):
                value = data.get(name, {})
                if isinstance(value, dict) and all(
                    type(item)
                    in (
                        (float, int)
                        if name == "last"
                        else (int,)
                        if name == "turns"
                        else (str, int)
                    )
                    for item in value.values()
                ):
                    setattr(self, name, value)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as error:
            log.warning("не прочитана пауза стикеров: %s", error)

    def _save(self) -> None:
        if self.path is None:
            return
        if self.path.parent.is_symlink():
            return
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            ) as tmp:
                temporary = Path(tmp.name)
                json.dump(
                    {
                        name: getattr(self, name)
                        for name in ("last", "turns", "messages", "files")
                    },
                    tmp,
                )
            temporary.replace(self.path)
        except OSError as error:
            log.warning("не сохранена пауза стикеров: %s", error)
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def turn(self, chat, message) -> None:
        key = str(chat)
        if type(message) is not int or message <= 0:
            return
        previous = str(self.messages.get(key, ""))
        if previous.isdecimal() and len(previous) <= 20 and message <= int(previous):
            return
        self.messages[key] = message
        if key not in self.last:
            return
        self.turns[key] = min(self.min_turns, self.turns.get(key, 0) + 1)
        self._save()

    def allow(self, chat, now: float | None = None, file_id: str = "") -> str:

        now = time.time() if now is None else now
        key = str(chat)
        was = self.last.get(key)
        if was is not None and (
            now - was < self.minutes * 60 or self.turns.get(key, 0) < self.min_turns
        ):
            return "стикер не отправлен. Недавно уже был стикер. Ответь словами."
        if file_id and self.files.get(key) == file_id:
            return "стикер не отправлен: повтор того же стикера подряд. Ответь словами."
        return ""

    def sent(self, chat, now: float | None = None, file_id: str = "") -> None:
        key = str(chat)
        self.last[key] = time.time() if now is None else now
        self.turns[key] = 0
        self.files[key] = file_id
        self._save()


_STICKER_WORDS = {
    "радость": "joy happy smile happiness glad радостно рада улыбка счастье 嬉しい 笑顔 高兴 快乐 开心",
    "смех": "laugh lol haha funny смешно ржу хаха 笑う 爆笑 大笑 哈哈",
    "смущение": "shy blush embarrassed смущена стесняюсь 照れる 害羞",
    "хитрость": "sly smirk wink хитро подмигиваю",
    "грусть": "sad sadness cry грустно печаль плачу 悲しい 悲伤 难过",
    "усталость": "tired sleepy устала сонная 疲れた 累了",
    "злость": "angry anger mad злюсь сердита 怒り 生气",
    "удивление": "surprise surprised wow shock удивлена ого шок びっくり 惊讶",
    "скепсис": "skeptic doubt hmm сомнение",
    "мысль": "think thinking thought думаю размышляю 考え中 思考",
    "одобрение": "ok approve yes thumbsup like одобряю да 賛成 同意",
    "несогласие": "no disagree nope нет",
    "привет": "hi hello hey wave здравствуй приветствие こんにちは やあ 你好",
    "сила": "strong strength power мощь",
    "любовь": "love heart люблю сердечко 大好き 爱心",
    "огонь": "fire hot lit жара",
    "внимание": "attention look alert смотри",
    "фейспалм": "facepalm",
    "обнимаю": "hug hugs обнимашки объятия ハグ 拥抱",
    "круто": "cool awesome great класс",
    "выпить": "drink cheers выпьем",
    "ну-да": "ну да sure yes right конечно ага ну-да",
    "что": "what huh excuse me что чего ась",
    "паника": "panic panicking help ужас паника ааа",
    "клоун": "clown circus клоун клоунада",
    "кринж": "cringe awkward кринж неловко испанский стыд",
    "понятно": "understand got it понятно ясно приняла",
    "невероятно": "unbelievable impossible невероятно да ладно",
    "мяу": "meow nya мяу ня мя",
    "гремлин": "gremlin chaos goblin гремлин хаос",
    "взрыв": "explosion boom взрыв бум",
    "загрузка": "loading buffering загрузка подожди грузится",
    "дедлайн": "deadline hurry срочно дедлайн горит",
    "победа": "victory win победа победили мы смогли",
    "провал": "fail failure oops провал облом сломалось",
    "злодейка": "evil villain злодейка коварно муахаха",
    "суд": "judgement judge guilty виновен суд приговор",
    "чай": "tea coffee break чай кофе перерыв",
    "спасибо-босс": "thank you boss спасибо босс господин",
    "обновление": "update patch обновление патч новая версия",
    "это-база": "based true facts база жизненно",
    "dev-hello": "привет hello я тут",
    "dev-think": "мысль think сейчас подумаю",
    "dev-success": "код работает success tests passed",
    "dev-error": "ошибка bug error упс нашла ошибку",
    "dev-debug": "логи logs debug отладка",
}


def _sticker_key(emotion: str, keys: list[str]) -> str:
    """Resolve only configured reactions, keeping explicit keys first."""
    want = _norm(emotion)
    canonical = {_norm(k): k for k in keys if _norm(k)}
    if want in canonical:
        return canonical[want]
    words = set(want.split())
    if not want or words & {"не", "нет", "not", "no", "without"}:
        return ""
    for key, actual in canonical.items():
        aliases = _STICKER_WORDS.get(key, "").split()
        if key in words or any(a in words and len(a) > 1 for a in aliases):
            return actual
    if re.fullmatch("[а-я]{5,}", want):
        matches = [v for k, v in canonical.items() if len(k) >= 5 and k[:4] == want[:4]]
        if len(matches) == 1:
            return matches[0]
    return ""
