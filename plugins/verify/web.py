"""Check HTML and CSS without external dependencies."""
from __future__ import annotations

import re
from collections import Counter

PAIRED = ("script", "style", "html", "head", "body", "main", "header",
          "footer", "section", "nav", "div", "ul", "ol", "table",
          "a", "span", "b", "i", "em", "strong", "u", "small", "mark",
          "h1", "h2", "h3", "h4", "h5", "h6", "pre", "code", "blockquote",
          "figure", "figcaption", "form", "label", "button", "select",
          "textarea", "details", "summary")

INLINE = frozenset(("a", "span", "b", "i", "em", "strong", "u", "small",
                    "mark"))

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr"}

SVG_FAMILY = {"svg", "path", "circle", "rect", "line", "polyline",
              "polygon", "ellipse", "stop", "use", "image", "animate",
              "g", "defs", "mask", "clippath", "lineargradient",
              "radialgradient", "filter", "feturbulence", "fecolormatrix"}

def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)

def _strip_code(text: str) -> str:

    return re.sub(r"(<(script|style)\b[^>]*>).*?(</\2\s*>)",
                  r"\1\3", text, flags=re.S | re.I)

def check_js(text: str) -> list[str]:

    troubles: list[str] = []
    clean = re.sub(r"//.*?$", "", text, flags=re.M)
    clean = re.sub(r"/\*.*?\*/", "", clean, flags=re.S)

    for match in re.finditer(r"function\s+([A-Za-z_$][\w$]*)\s*\(", clean):
        name = match.group(1)
        body = clean[match.end():]
        end = body.find("\nfunction ")
        body = body[:end] if end > 0 else body[:4000]
        if re.search(rf"\b(?:var|let|const)\s+{re.escape(name)}\b", body):
            troubles.append(
                f"внутри функции {name}() объявлена переменная с ТЕМ ЖЕ "
                f"именем. Из-за поднятия объявлений имя внутри функции "
                f"перестаёт означать функцию: рекурсивный вызов или "
                f"requestAnimationFrame({name}) получит значение "
                f"переменной вместо функции.")

    if "localStorage" in clean and not _try_covers(clean, "localStorage"):
        troubles.append(
            "localStorage используется без try/catch. При открытии "
            "файла двойным щелчком (file://) браузер считает каждый "
            "файл отдельным источником и БРОСАЕТ — а вместе с этим "
            "умирает весь остаток сценария.")

    blocks = len(re.findall(r"\(\s*function\s*\(\s*\)\s*\{", clean))
    if blocks >= 3:
        troubles.append(
            f"в одном <script> {blocks} самостоятельных блоков. Падение "
            f"любого убивает все следующие, и снаружи это выглядит как "
            f"несколько независимых поломок. Разнеси по отдельным <script> "
            f"— тогда упадёт только виноватый.")
    return troubles

def _try_covers(text: str, needle: str) -> bool:

    for match in re.finditer(r"\btry\s*\{", text):
        depth = 0
        for pos in range(match.start(), len(text)):
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
                if depth == 0:
                    if needle in text[match.start():pos]:
                        return True
                    break
    return False

def canvas_dpr_mismatch(clean: str) -> list[str]:

    scaled = re.search(
        r"\b([A-Za-z_$][\w$]*)\.(?:width|height)\s*=[^;\n]*"
        r"(?:\bdpr\b|devicePixelRatio)", clean)
    transformed = re.search(r"(setTransform|\.scale)\s*\(\s*[a-z_]*dpr", clean,
                            re.I)
    if not (scaled and transformed):
        return []
    canvas = scaled.group(1)
    if not re.search(rf"=\s*{re.escape(canvas)}\.(?:width|height)\b", clean):
        return []
    return [f"холст масштабирован на dpr, но размер для рисования берётся "
            f"из {canvas}.width — это пиксели УСТРОЙСТВА, а рисование "
            f"идёт в пикселях CSS. Всё уедет вдвое, молча: ни ошибки, ни "
            f"предупреждения не будет. Бери размер из getBoundingClientRect."]

def chained_comparison(clean: str) -> list[str]:

    code = re.sub(r"/\*.*?\*/", " ", clean, flags=re.S)
    code = re.sub(r"(?m)(^|\s)//[^\n]*", " ", code)
    found = re.findall(r"===\s*[\w$.\[\]'\"]+\s*===", code)
    if not found:
        return []
    return [f"сравнение цепочкой: «{found[0].strip()}». JavaScript считает "
            f"слева направо, получает boolean и сравнивает ЕГО со вторым "
            f"значением — выражение всегда ложь. Нужны две проверки через "
            f"&&."]

def check_html(text: str) -> list[str]:
    """Return mechanical markup issues, or an empty list when none are detected."""
    troubles: list[str] = []
    clean = _strip_comments(text)

    tags_only = _strip_code(clean)
    troubles += canvas_dpr_mismatch(clean)
    troubles += chained_comparison(clean)

    styles = " ".join(re.findall(r"<style\b[^>]*>(.*?)</style>", clean,
                                 re.S | re.I))
    if styles:
        troubles += undefined_variables(styles)
        if styles.count("{") != styles.count("}"):
            troubles.append(
                f"в <style> скобки не сходятся: {{ {styles.count('{')} против "
                f"}} {styles.count('}')} — правила ниже обрыва молча не "
                f"применятся.")

    tail = clean.rsplit("</html>", 1)[1].strip() if "</html>" in clean else ""
    if tail:
        troubles.append(
            f"после </html> осталось ещё {len(tail)} знаков: «"
            f"{tail[:60]}…». Документ на этом кончился, и всё лишнее "
            f"браузер разберёт как попало — чаще всего это хвост правки, "
            f"которую не довели.")

    for tag in PAIRED:
        opened = len(re.findall(rf"<{tag}\b", tags_only, re.I))
        closed = len(re.findall(rf"</{tag}\s*>", tags_only, re.I))
        if opened != closed:
            troubles.append(
                f"<{tag}>: открыт {opened} раз, закрыт {closed}. "
                + ("Незакрытый <script> проглатывает остаток страницы — "
                   "браузер покажет пустоту без ошибок в консоли."
                   if tag == "script" else
                   "Строчный тег течёт: всё до конца документа получит "
                   "его стиль или ссылку, и виновника не видно."
                   if tag in INLINE else
                   "Раскладка поедет, и виновника видно не будет."))

    outside_svg = re.sub(r"<svg\b.*?</svg\s*>", "", tags_only,
                         flags=re.S | re.I)
    for match in re.finditer(r"<([a-zA-Z][\w-]*)\b[^>]*/>", outside_svg):
        name = match.group(1).lower()
        if name in VOID or name in SVG_FAMILY:
            continue
        troubles.append(
            f"<{name} … /> самозакрыт, но {name} не пустой тег: браузер "
            f"проигнорирует слеш и будет ждать </{name}> до конца "
            f"документа. Пиши <{name}></{name}>.")

    ids = Counter(re.findall(r'\bid\s*=\s*"([^"]+)"', tags_only, re.I))
    dupes = sorted(name for name, count in ids.items() if count > 1)
    if dupes:
        troubles.append(
            f"id дублируются: {', '.join(dupes[:4])}. querySelector "
            f"вернёт первый из них, и страница будет обновлять не тот "
            f"узел — молча, без единой ошибки в консоли.")

    for match in re.finditer(r"<canvas\b[^>]*>", clean, re.I):
        tag = match.group(0)
        if re.search(r"\bwidth\s*[:=]", tag):
            continue
        names = []
        cls = re.search(r'class="([^"]*)"', tag)
        if cls and cls.group(1).split():
            names.append("." + cls.group(1).split()[0])
        ident = re.search(r'id="([^"]+)"', tag)
        if ident:
            names.append("#" + ident.group(1))
        for selector in names:
            rule = re.search(rf"{re.escape(selector)}\b[^{{}}]*{{([^}}]*)}}",
                             clean)
            if rule and not re.search(r"\bwidth\s*:", rule.group(1)):
                troubles.append(
                    f"<canvas {selector}>: в стиле нет width/height. "
                    f"canvas — ЗАМЕЩАЕМЫЙ элемент с собственным размером "
                    f"300×150; inset:0 и position:fixed его не растягивают. "
                    f"Рисунок соберётся в коробке слева сверху.")
                break

    if re.search(r"""href\s*=\s*(["'])\1""", clean):
        troubles.append('href="" перезагружает страницу на себя — '
                        'для кнопки нужен <button> или href="#".')

    for block in re.findall(r"<script\b[^>]*>(.*?)</script>", clean, re.S):
        troubles += [f"сценарий: {t}" for t in check_js(block)]

    has_motion = re.search(r"@keyframes|transition\s*:|animation\s*:", clean)
    if has_motion and "prefers-reduced-motion" not in clean:
        troubles.append("есть движение, но нет @media "
                        "(prefers-reduced-motion: reduce) — для части людей "
                        "это не украшение, а причина закрыть страницу.")

    variables = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", clean))
    families = set()
    for rule in re.finditer(r"font-family\s*:\s*([^;}]+)", clean, re.I):
        value = rule.group(1).strip()
        var = re.match(r"var\(\s*(--[\w-]+)", value)
        if var:
            value = variables.get(var.group(1), "")
        first = value.split(",")[0].strip().strip("'\"")
        if first and not first.startswith(("var(", "inherit", "system-ui",
                                           "sans-serif", "serif", "monospace",
                                           "ui-")):
            families.add(first)
    if (families and "@font-face" not in clean
            and "<link" not in clean and "@import" not in clean):
        troubles.append(
            f"шрифты объявлены ({', '.join(sorted(families)[:3])}), но не "
            f"подключены ни <link>, ни @font-face, ни @import. Если их нет "
            f"в системе, человек увидит подстановку и решит, что вёрстка "
            f"сломана.")
    return troubles

def check_css(text: str) -> list[str]:
    """Check a standalone stylesheet for mechanical issues."""
    troubles: list[str] = []
    clean = _strip_comments(text)
    if clean.count("{") != clean.count("}"):
        troubles.append(f"скобки не сходятся: {{ {clean.count('{')} против "
                        f"}} {clean.count('}')} — правила ниже места обрыва "
                        f"молча не применятся.")
    troubles += undefined_variables(clean)
    return troubles

def undefined_variables(clean: str) -> list[str]:

    declared = set(re.findall(r"(--[\w-]+)\s*:", clean))
    if not declared:
        return []
    plain = set(re.findall(r"var\(\s*(--[\w-]+)\s*\)", clean))
    as_fallback = set(re.findall(r",\s*var\(\s*(--[\w-]+)", clean))
    missing = sorted(plain - as_fallback - declared)
    if not missing:
        return []
    return [f"переменные не объявлены: {', '.join(missing[:6])} — свойство "
            f"молча не применится, и это не видно ни в журнале, ни на глаз."]

BLOCK_TAGS = re.compile(
    r"</?(?:p|div|section|article|header|footer|main|nav|aside|h[1-6]|li|ul|"
    r"ol|dt|dd|tr|td|th|table|br|hr|button|label|figcaption|blockquote|pre|"
    r"title|option|summary|details)\b[^>]*>", re.I)

def visible_text(html: str) -> str:

    text = re.sub(r"<(script|style|template)\b.*?</\1>", " ", html,
                  flags=re.S | re.I)
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = BLOCK_TAGS.sub("\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"&[a-z]+;|&#\d+;", " ", text)
    lines = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue

        if line[-1] not in ".!?…:;":
            line += "."
        lines.append(line)
    return "\n".join(lines)
