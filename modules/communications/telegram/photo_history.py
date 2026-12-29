"""Short-lived Telegram file handles for an explicit follow-up edit."""

import re
from collections import deque
from dataclasses import dataclass
from time import monotonic

from ely.core.vision import draw_from_image


@dataclass
class Source:
    room: str
    thread: int | None
    expires: float
    files: dict[int, str]
    latest: bool = True


_REQUEST = re.compile(
    r"^(?:please[, ]+|(?:could|can|would) you (?:please )?)?"
    r"(?:remove|replace|change|merge|combine|join|retouch|edit|recolor|blend|stitch|draw|redraw)\b"
    r"|^(?:пожалуйста[, ]+|(?:можешь|давай) )?(?:убери|удали|поменяй|замени|склей|"
    r"перекрась|объедини|совмести|соедини|отретушируй|отредактируй|нарисуй|перерисуй|"
    r"добавь (?:очки|надпись|тени|фон)|сделай (?:волосы|куртку|платье|губы))\b"
    r"|(?:消して|合成して|結合して|編集して|削除して|変更して|描いて|一枚にして)(?:ください)?(?=[。、！？!\s]|$)"
    r"|^(?:请|帮我|请帮我)?(?:去掉|移除|替换|编辑|合并|拼接|合成|把这些图|把这些照片|把这张)",
    re.I,
)


_UNRELATED = re.compile(
    r"\b(?:tables?|spreadsheets?|documents?|recordings?|audio|music|noise|paragraphs?|text|code)\b"
    r"|\b(?:звук|музык|шум|запис|аудио|таблиц|текст|документ|код)\w*"
    r"|背景(?:音乐|音樂|音声|音楽|噪音)|表格|音频|代码|文章|録音|音声|コード",
    re.I,
)


class PhotoHistory:
    def __init__(self):
        self.sources = deque(maxlen=64)

    def forget(self, room, thread):
        self.sources = deque(
            (s for s in self.sources if (s.room, s.thread) != (room, thread)),
            maxlen=self.sources.maxlen,
        )

    def remember(self, room, job):
        if job.reference_ids and not job.stop.is_set() and job.authorized():
            self.sources.append(Source(room, job.thread, monotonic() + 600, job.reference_ids))

    def expire(self):
        now = monotonic()
        while self.sources and self.sources[0].expires <= now:
            self.sources.popleft()

    def followup(self, room, request):
        self.expire()
        if not request.message or request.player:
            return None
        text = (request.text or "").strip()
        if text in ("/stop", "/forcestop", "/clear", "/reset"):
            self.forget(room, request.thread)
            return None
        chosen = None
        for source in reversed(self.sources):
            if (source.room, source.thread) != (room, request.thread):
                continue
            if request.photo_reply in source.files or (request.photo_reply == 0 and source.latest):
                chosen = source
            source.latest = False
        if (request.photo_reply is None or not _REQUEST.search(text)
                or _UNRELATED.search(text) or not draw_from_image(text)):
            return None
        if not chosen:
            return {"expired_reference": True} if request.photo_reply else None
        album = {
            str(mid): {"photo": [{"file_id": file_id}]}
            for mid, file_id in chosen.files.items()
        }
        album[str(min(chosen.files))]["caption"] = text
        return {"album": album}
