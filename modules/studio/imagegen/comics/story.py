"""Plan chapters and review individual panels using the Imagine assistant."""
import re
import time
from copy import deepcopy

from ely.core.scope import current_role
from ely.i18n import response_language

from .planning import STORY_GUIDE, refine, validate


def fields(names):
    return {"type": "object", "properties": {k: {"type": "string"} for k in names},
            "required": list(names)}


PLAN = fields(["title", "place", "cast"])
PLAN["properties"]["panels"] = {"type": "array", "items": fields(["shot", "line", "change", "actors"])}
PLAN["required"].append("panels")
PLAN["properties"]["panels"]["items"]["properties"]["shot"].update(
    description="Full English scene: framing, visible action and pose, surroundings, lighting.",
    minLength=40, maxLength=4000,
)
REVIEW = fields(["note", "fix"])
REVIEW["properties"]["score"] = {"type": "integer"}
REVIEW["required"].append("score")


def handle(studio, data):
    if current_role() != "admin" or data.get("_scope"):
        raise ValueError("Комиксы доступны в личной студии")
    idea = str(data.get("idea") or "").strip()
    validate(idea)
    language = response_language(getattr(studio.ctx, "cfg", None))
    review = data["action"] == "comic_review"
    count = int(data.get("count", 6))
    if not 1 <= count <= 24:
        raise ValueError("За один проход можно написать от 1 до 24 кадров")
    schema = REVIEW if review else PLAN
    if review:
        images = data.get("images")
        if not isinstance(images, list) or not 1 <= len(images) <= 4:
            raise ValueError("Нужны панель и до трёх образцов")
        content = [{"type": "text", "text": "The last image is the panel. The others are references. "
                    "Check likeness, hands, wardrobe and consistency with the scene. Score from 1 to 5. "
                    f"Write note in {language}. Give a concise repair instruction in English in fix, "
                    "or leave fix empty when no repair is needed. Scene brief: " + idea}]
        for url in images:
            if not isinstance(url, str) or len(url) > 750000 or not re.fullmatch(
                    r"data:image/jpeg;base64,[A-Za-z0-9+/]+=*", url):
                raise ValueError("Нужен уменьшенный JPEG")
            content.append({"type": "image_url", "image_url": {"url": url}})
        messages = [{"role": "user", "content": content}]
    else:
        mode = "Keep the script order and dialogue." if data.get("script") else "Develop the idea into a story."
        messages = [{"role": "system", "content": f"""Plan a comic. {mode} Return exactly {count} panels.
Choose a visual motif, a setup, a turn and an ending. Alternate wide shots, medium shots and close-ups.
Write title and dialogue in {language}. In cast put each adult on one line as name | lasting appearance in English.
Describe place and lighting in English. Order panels by reading sequence. Each shot must stand alone in English,
including camera, action and background, with no lettering. Use cast names separated by commas in actors,
or an empty string for scenery. Use at most 70 characters in line without quotes, or leave it empty.
In change list only visible changes, one English key=value per line. Keep costumes and props consistent.""" + STORY_GUIDE},
                    {"role": "user", "content": idea}]
        if data.get("direct"):
            from .director import GUIDE, schema_for
            schema = schema_for(PLAN)
            messages[0]["content"] += GUIDE.format(per=int(data.get("per", 3)))
            card = str(data.get("cast") or "")[:2400]
            messages[1]["content"] += f"\nFormat: {data.get('style', '')}\nCharacter card: {card}"
        schema = deepcopy(schema)
        schema["properties"]["panels"].update(minItems=count, maxItems=count)
        start = int(data.get("offset", 0))
        total = int(data.get("total", count))
        if not 0 <= start < start + count <= total <= 24:
            raise ValueError("Неверная граница раскадровки")
        if data.get("chapter_context"):
            messages[0]["content"] += (
                "\nThis is the next chapter of the same comic. Continue from the last scene. "
                "Respect the new brief, keep names and designs consistent and avoid recapping earlier panels.")
            messages[1]["content"] += "\nEarlier chapter data: " + data["chapter_context"][:6400]
        if total > count:
            messages[0]["content"] += (
                f"\nThis is a sequence of {total} panels. Return only panels {start+1} through "
                f"{start+count}. Maintain continuity and never repeat previous shots. "
                "Resolve the story only in the final panel of the entire sequence.")
            if start:
                messages[1]["content"] += "\nPrevious context: " + str(data.get("previous", ""))[:4000]
    deadline = time.monotonic() + 300
    try:
        result = studio.ctx.llm.chat_json(messages, schema,
                                          preset="exact" if review else "craft",
                                          max_tokens=420 if review else 480 + count * (260 if data.get("direct") else 200),
                                          deadline=deadline)
    except (RuntimeError, TimeoutError) as exc:
        if isinstance(exc, TimeoutError) or any(x in str(exc).lower() for x in ("deadline", "timed out", "timeout")):
            raise ValueError("Модели не хватило времени на ответ. Повторите попытку.") from exc
        raise ValueError(f"Модель Элизы недоступна: {exc}") from exc
    if review:
        score = result.get("score") if isinstance(result, dict) else None
        if type(score) is not int or not 1 <= score <= 5:
            raise ValueError("Проверка не вернула оценку")
    else:
        panels = result.get("panels") if isinstance(result, dict) else None
        if (not isinstance(panels, list) or len(panels) != count
                or any(not isinstance(result.get(k, ""), str) for k in ("title", "place", "cast"))
                or any(not isinstance(p, dict) or not isinstance(p.get("shot"), str)
                       or not p["shot"].strip() or any(not isinstance(p.get(k, ""), str)
                                                     for k in ("line", "actors", "change")) for p in panels)):
            raise ValueError("Раскадровка неполная. Попробуй меньше кадров")
        if data.get("direct"):
            from .director import pin_cast
            pin_cast(result, card)
        refine(studio.ctx.llm, result, messages, language, idea, data.get("script"), deadline)
    return result


def board(plan, style="Манга", per_page=3, *, direct=None, floating=False):
    from .book import item, layout

    if not 1 <= per_page <= 8 or not plan.get("panels"):
        raise ValueError("Нужны кадры и от 1 до 8 панелей на страницу")
    cards = {}
    for row in plan.get("cast", "").splitlines():
        name, _, desc = row.partition("|")
        if name.strip():
            cards[name.strip()] = {"desc": desc.strip(), "refs": [], "lora": ""}
    book = {"version": 1, "rev": 0, "show_title": False, "show_numbers": False,
                "title": plan.get("title") or "Без названия", "cast": cards,
                "place": plan.get("place", ""), "pages": [], "style": style, "model": "", "loras": "", "look": "",
                "style_ref": "", "location_ref": "", "idea": "", "direction": "rtl" if style == "Манга" else "ltr"}
    for start in range(0, len(plan["panels"]), per_page):
        rows = plan["panels"][start:start + per_page]
        page, texts = [], []
        for rect, row in zip(layout(book, len(rows)), rows, strict=False):
            p = item("panel", *rect, shot=row["shot"], actors=row.get("actors", ""),
                     change=row.get("change", ""))
            page.append(p)
            if line := row.get("line", "").strip():
                x, y, w, h = rect
                texts.append(item("bubble", x + 25, y + 24, min(432, w - 44), min(164, h - 40),
                                  text=line, owner=p["id"]))
        book["pages"].append(page + texts)
    from .director import MODERN
    from .director import direct as stage
    if direct or (direct is None and style in MODERN):
        return stage(book, plan, plan["panels"], floating)
    return book
