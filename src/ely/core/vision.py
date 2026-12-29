"""Prepare image attachments for model turns from Telegram and the panel."""

from __future__ import annotations

import base64
import re
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

IMAGE_NOTE = ("\n\n[Изображение передано как image_url. "
              "Опирайся только на реально видимые пиксели.\n"
              "Само по себе вложение рисовать не просит.\n"
              "Если просят ИЗМЕНИТЬ НАЗВАННОЕ, а остальное "
              "оставить («убери фон», «сделай куртку красной», "
              "«добавь очки», «убери надпись»), это "
              "imagine(edit=True, prompt=\"указание\"). Только "
              "этот путь понимает, ЧТО менять, и сохраняет "
              "нетронутое в точности. Указание пиши коротким "
              "повелительным предложением по-английски "
              "(«remove the background»), без описания сцены, "
              "без тегов и без негатива. denoise не нужен.\n"
              "Если просят перерисовать ТО ЖЕ ЦЕЛИКОМ в другой "
              "манере («в стиле фэнтези», «состарь», «сделай "
              "акварелью»), это imagine(from_last_image=True, "
              "denoise=…). Так сохраняется тот же кадр. "
              "Описанием словами похожего человека не получить, "
              "выйдет другой.\n"
              "denoise: 0.2-0.35 правит детали, 0.4-0.6 меняет "
              "манеру, сохраняя лицо и позу, 0.7+ оставляет "
              "только компоновку.\n"
              "Если просят ДРУГОЕ в манере этой картинки "
              "(«возьми картинку и нарисуй в подобном стиле "
              "девушку, сидящую на камне», «как здесь, но "
              "другой сюжет»), это "
              "imagine(from_last_image=True, hold=\"style\"). "
              "Того же персонажа, но иначе — hold=\"character\". "
              "Ту же позу и раскладку, другой облик — "
              "hold=\"structure\". Словами манеру и лицо не "
              "передать: выйдет другой человек. denoise при "
              "hold не нужен.\n"
              "Если картинка ни при чём — рисуй с нуля, без "
              "from_last_image, hold и edit.]")


_DRAW_BY_IMAGE = re.compile(
    r"\b(?:объедини|совмести|собери|соедини|склей)\b.{0,65}\b(?:фото|картин|изображ|кадр|коллаж|одн[оу])|"
    r"\b(?:отредактируй|перекрась|отретушируй)\b|"
    r"в\s+(?:этой|такой|подобной|том\s+же)\s+стил|"
    r"стилистик|в\s+манере|по\s+образц|как\s+на\s+(?:этой\s+)?"
    r"(?:картинк|фото|изображен)|"
    r"(?:того|этого|ту|эту|тот|этот)\s+же\s+"
    r"(?:персонаж|геро|человек|девушк|парен|лиц|образ)|"
    r"(?:тот|этот)\s+же\s+персонаж|"
    r"(?:ту|эту)\s+же?\s*поз|"
    r"(?:в|из)\s+(?:этой|той)\s+поз|"
    r"ту\s+же\s+раскладк|ту\s+же\s+композ|"
    r"(?:убери|замени|удали)\s+(?:фон|надпис)|добавь\s+\w+|сделай\s+(?:куртку|платье|"
    r"очки|губы|волосы)|поменяй\s+(?:фон|цвет|одежд)|"
    r"from_last_image|hold\s*=",
    re.I)


_EDIT = re.compile(
    r"\b(?:combine|merge|blend|join|stitch|collage|edit|retouch|recolor)\b.{0,50}\b"
    r"(?:these|photos?|images?|pictures?|shots?)\b|"
    r"\b(?:remove|replace|change) (?:the )?background\b(?!\s+(?:noise|sound|music|audio|hum)\b)|"
    r"(?:写真|画像).{0,32}(?:合成|結合|編集|一枚にして)|背景を(?:消して|変更|削除)|"
    r"(?:图[片像]|照片).{0,20}(?:合并|拼接|合成)|(?:合并|拼接|合成|编辑).{0,12}(?:图片|照片)|"
    r"(?:去掉|移除|替换)(?:这张(?:照片|图片|图像)的?)?背景", re.I)


_NO_EDIT = re.compile(
    r"\b(?:не|не\s+надо|не\s+нужно)\s+(?:замен|рису|нарис|генер|созда|меня|измен|объедин|совмещ|добав|удал|убир|убери|редакт|трог)|"
    r"\b(?:don['’]t|do not|never|no need to)\s+(?:draw|generate|create|merge|combine|edit|remove|replace|change|blend|join|stitch|recolor|retouch)|"
    r"(?:しないで|せずに|描かないで|消さないで|不用|不要|请勿|别(?:画|合并|编辑))", re.I)

_GENERATE = re.compile(
    r"\b(?:нарисуй|перерисуй|сгенерируй|создай|изобрази|draw|generate)\b|"
    r"\bсделай\s+.*(?:картин|изображ|мем|фото)|描いて|生成して|画一|生成.{0,6}图", re.I)


def draw_from_image(text: str) -> bool:
    return bool(text and not _NO_EDIT.search(text) and
                (_DRAW_BY_IMAGE.search(text) or _EDIT.search(text)))


def image_requested(text: str) -> bool:
    caption = text.partition("[Изображение")[0]
    return bool(not _NO_EDIT.search(caption) and
                (_GENERATE.search(caption) or draw_from_image(caption)))


def picture_mime(picture):
    if isinstance(picture, bytes):
        if picture.startswith(b"\xff\xd8\xff") and picture.endswith(b"\xff\xd9"):
            return "image/jpeg"
        if picture.startswith(b"\x89PNG\r\n\x1a\n") and picture.endswith(b"IEND\xaeB`\x82"):
            return "image/png"
    return ""


def vision_unavailable(text: str, reason: str) -> str:

    safe_reason = reason.replace("\n", " ")[:160]
    return (text + "\n\n[Изображение получено, но его содержимое недоступно "
            f"для модели ({safe_reason}). Не описывай его и прямо скажи "
            "собеседнику, что ты не видишь картинку.]").strip()


def image_as_sample(text: str) -> str:

    return (text + "\n\n[Изображение сохранено как образец для рисования. "
            "В языковую модель пиксели не переданы — смотреть их не надо.\n"
            "Само по себе вложение рисовать не просит.\n"
            "Если просят ИЗМЕНИТЬ НАЗВАННОЕ, а остальное оставить "
            "(«убери фон», «сделай куртку красной»), это "
            "imagine(edit=True, prompt=\"указание\"). Указание — коротко "
            "и повелительно по-английски.\n"
            "Если просят перерисовать ТО ЖЕ ЦЕЛИКОМ в другой манере "
            "(«в стиле фэнтези», «состарь»), это "
            "imagine(from_last_image=True, denoise=…). "
            "denoise: 0.2-0.35 детали, 0.4-0.6 манера, 0.7+ компоновка.\n"
            "Если просят ДРУГОЕ в манере этой картинки "
            "(«нарисуй в этой стилистике какой-нибудь арт», «как здесь, "
            "но девушка на камне»), это "
            "imagine(from_last_image=True, hold=\"style\"). "
            "Того же персонажа иначе — hold=\"character\". "
            "Ту же позу, другой облик — hold=\"structure\". "
            "denoise при hold не нужен. Словами манеру не передать.]"
            ).strip()


def image_part(path: Path) -> dict:

    real = path.expanduser().resolve(strict=True)
    command = ["magick", str(real), "-auto-orient", "-resize",
               "1024x1024>", "-strip", "-quality", "85", "jpeg:-"]
    try:
        done = subprocess.run(command, capture_output=True,
                              timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"не удалось запустить уменьшение: {error}") from error
    if done.returncode or not done.stdout:
        detail = done.stderr.decode("utf-8", "replace").strip()[:180]
        raise RuntimeError(
            f"не удалось прочитать изображение: {detail or 'пустой JPEG'}")
    if len(done.stdout) > 8_000_000:
        raise ValueError("изображение после уменьшения осталось больше 8 МБ")
    encoded = base64.b64encode(done.stdout).decode("ascii")
    return {"type": "image_url", "image_url": {
        "url": f"data:image/jpeg;base64,{encoded}"}}


def remember_photos(registry, scope, images):

    if registry is not None and scope:
        registry.__dict__.setdefault("_photo_sets", {})[scope] = tuple(map(str, images))


_references = ContextVar("turn_photo_references", default=None)


@contextmanager
def turn_photos(registry, scope, paths):
    token = _references.set((registry, scope, tuple(map(str, paths))))
    try:
        yield
    finally:
        _references.reset(token)


def current_photos(registry, scope):
    current = _references.get()
    if current and current[0] is registry and current[1] == scope:
        return list(current[2])
    return None


def photo_set(registry, scope):
    active = current_photos(registry, scope)
    if active is not None:
        return active
    return list(getattr(registry, "_photo_sets", {}).get(scope, ()))


def photo_note(count):
    return (f"\n[Исходников в наборе: {count}. Если просят объединить или изменить фото, "
            "вызови imagine(edit=True, prompt=…), один раз на весь набор. "
            "Укажи роли по порядку Image 1, Image 2 и далее. Пути не придумывай. "
            "Без просьбы ничего не рисуй.]") if count > 1 else ""
