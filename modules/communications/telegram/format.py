"""Convert Markdown to strict Telegram MarkdownV2."""

from __future__ import annotations

import html
import re

_RESERVED = frozenset(r"_*[]()~`>#+-=|{}.!\\")
_CODE_BLOCK = re.compile(r"```([^\n`]*)\n(.*?)```", re.S)
_TABLE_SEPARATOR = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")

def _escape(text: str) -> str:
    """Escape all reserved MarkdownV2 characters in plain text."""
    return "".join("\\" + char if char in _RESERVED else char for char in text)

def _escape_code(text: str) -> str:
    """Escape backslashes and backticks inside Telegram code spans."""
    return text.replace("\\", "\\\\").replace("`", "\\`")

def _closing(text: str, marker: str, start: int) -> int:
    pos = start
    while True:
        pos = text.find(marker, pos)
        if pos < 0:
            return -1
        slashes = 0
        cursor = pos - 1
        while cursor >= 0 and text[cursor] == "\\":
            slashes += 1
            cursor -= 1
        if slashes % 2 == 0:
            return pos
        pos += len(marker)

def _link_at(text: str, start: int) -> tuple[int, str, str] | None:
    """Parse a link while preserving parentheses in the URL."""
    image = text.startswith("![", start)
    if not text.startswith("[", start + int(image)):
        return None
    label_start = start + 2 if image else start + 1
    label_end = _closing(text, "]", label_start)
    if label_end < 0 or label_end + 1 >= len(text) or text[label_end + 1] != "(":
        return None
    depth = 1
    cursor = label_end + 2
    while cursor < len(text):
        char = text[cursor]
        if char == "\\":
            cursor += 2
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                label = text[label_start:label_end]
                if image:
                    label = "Изображение: " + label
                return cursor + 1, label, text[label_end + 2:cursor]
        cursor += 1
    return None

def _render_inline(text: str) -> str:
    out: list[str] = []
    plain: list[str] = []

    def flush() -> None:
        if plain:
            out.append(_escape("".join(plain)))
            plain.clear()

    cursor = 0
    while cursor < len(text):
        if text[cursor] == "\\" and cursor + 1 < len(text):

            plain.append(text[cursor + 1])
            cursor += 2
            continue

        link = _link_at(text, cursor)
        if link:
            end, label, target = link
            flush()
            safe_target = target.replace("\\", "\\\\").replace(")", "\\)")
            out.append(f"[{_render_inline(label)}]({safe_target})")
            cursor = end
            continue

        if text[cursor] == "`":
            end = _closing(text, "`", cursor + 1)
            if end >= 0:
                flush()
                out.append("`" + _escape_code(text[cursor + 1:end]) + "`")
                cursor = end + 1
                continue

        matched = False
        for source, target in (("**", "*"), ("__", "*"),
                               ("~~", "~"), ("||", "||")):
            if text.startswith(source, cursor):
                end = _closing(text, source, cursor + len(source))
                if end > cursor + len(source):
                    flush()
                    inner = _render_inline(text[cursor + len(source):end])
                    out.append(target + inner + target)
                    cursor = end + len(source)
                    matched = True
                    break
        if matched:
            continue

        char = text[cursor]
        if char in "*_":
            before = text[cursor - 1] if cursor else " "
            after = text[cursor + 1] if cursor + 1 < len(text) else " "

            if not before.isalnum() and not after.isspace():
                end = _closing(text, char, cursor + 1)
                tail = text[end + 1] if 0 <= end + 1 < len(text) else " "
                if end > cursor + 1 and not tail.isalnum():
                    flush()
                    out.append("_" + _render_inline(text[cursor + 1:end]) + "_")
                    cursor = end + 1
                    continue

        plain.append(char)
        cursor += 1

    flush()
    return "".join(out)

_MARKUP_CHARS = re.compile(r"\*\*|~~|\|\||[*_`]")

def _cells(line: str) -> list[str]:
    """Split a table row into cells and remove outer pipe delimiters."""
    chunks = line.split("|")
    if chunks and not chunks[0].strip():
        chunks = chunks[1:]
    if chunks and not chunks[-1].strip():
        chunks = chunks[:-1]
    return [k.strip() for k in chunks]

def _table_as_text(table: list[str]) -> list[str]:

    rows_of = [[_MARKUP_CHARS.sub("", y) for y in _cells(s)] for s in table]
    if not rows_of:
        return []
    columns = max(len(r) for r in rows_of)
    rows_of = [r + [""] * (columns - len(r)) for r in rows_of]
    widths = [max(len(r[i]) for r in rows_of) for i in range(columns)]
    done = [" │ ".join(y.ljust(w) for y, w in zip(r, widths, strict=True))
              .rstrip() for r in rows_of]

    done.insert(1, "─┼─".join("─" * w for w in widths))
    return done

NARROW_TABLE = 42

def _table_as_cards(table: list[str]) -> list[str]:

    rows_of = [_cells(s) for s in table]
    head, body = rows_of[0], rows_of[1:]
    out: list[str] = []
    for row in body:
        if not any(c.strip() for c in row):
            continue
        first = _MARKUP_CHARS.sub("", row[0]).strip() if row else ""
        out.append(f"**{first}**" if first else "**—**")
        for name, value in zip(head[1:], row[1:], strict=False):
            name = _MARKUP_CHARS.sub("", name).strip()
            if value.strip():
                out.append(f"▫️ {name + ': ' if name else ''}{value.strip()}")
        out.append("")
    if out and not out[-1]:
        out.pop()
    return out

def _tables_to_code(text: str) -> str:

    lines = text.splitlines()
    out: list[str] = []
    cursor = 0
    while cursor < len(lines):
        if (cursor + 1 < len(lines) and "|" in lines[cursor]
                and _TABLE_SEPARATOR.match(lines[cursor + 1])):
            table = [lines[cursor]]
            cursor += 2
            while cursor < len(lines) and "|" in lines[cursor] and lines[cursor].strip():
                table.append(lines[cursor])
                cursor += 1
            aligned = _table_as_text(table)
            if max((len(x) for x in aligned), default=0) <= NARROW_TABLE:
                out.extend(["```text", *aligned, "```"])
            else:
                out.extend(_table_as_cards(table))
            continue
        out.append(lines[cursor])
        cursor += 1
    return "\n".join(out)

def _legacy_html(text: str, *, keep_details: bool = False) -> str:

    replacements = ((r"<b>(.*?)</b>", r"**\1**"),
                    (r"<strong>(.*?)</strong>", r"**\1**"),
                    (r"<i>(.*?)</i>", r"*\1*"),
                    (r"<em>(.*?)</em>", r"*\1*"),
                    (r"<s>(.*?)</s>", r"~~\1~~"),
                    (r"<tg-spoiler>(.*?)</tg-spoiler>", r"||\1||"),
                    (r"<code>(.*?)</code>", r"`\1`"))
    for pattern, replacement in replacements:
        text = re.sub(pattern, replacement, text, flags=re.S | re.I)
    text = re.sub(r"<pre>(.*?)</pre>",
                  lambda match: "```text\n" + match.group(1) + "\n```",
                  text, flags=re.S | re.I)
    text = re.sub(r'<a\s+href=["\'](.*?)["\']>(.*?)</a>',
                  lambda match: f"[{match.group(2)}]({match.group(1)})",
                  text, flags=re.S | re.I)

    if not keep_details:
        text = re.sub(r"<details[^>]*>\s*<summary>(.*?)</summary>(.*?)</details>",
                      lambda match: f"**{match.group(1).strip()}**\n" + "\n".join(
                          "> " + line for line in match.group(2).strip().splitlines()
                          if line.strip()),
                      text, flags=re.S | re.I)
    text = re.sub(r"<blockquote>(.*?)</blockquote>",
                  lambda match: "\n".join("> " + line for line in
                                            match.group(1).splitlines()),
                  text, flags=re.S | re.I)
    return html.unescape(text)

def to_markdown_v2(text: str) -> str:
    """Translate model Markdown to valid Telegram MarkdownV2."""
    text = _tables_to_code(_legacy_html(str(text or "")))
    out: list[str] = []
    cursor = 0
    for match in _CODE_BLOCK.finditer(text):
        out.append(_render_block_text(text[cursor:match.start()]))
        language = re.sub(r"[^A-Za-z0-9_+.-]", "", match.group(1).strip())
        body = match.group(2).rstrip("\n")
        out.append(f"```{language}\n{_escape_code(body)}\n```")
        cursor = match.end()
    out.append(_render_block_text(text[cursor:]))
    return re.sub(r"\n{3,}", "\n\n", "".join(out)).strip()

_SPOILER_SPAN = re.compile(r"\|\|(.+?)\|\|", re.S)

def _render_lines(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines(keepends=True):
        ending = "\n" if line.endswith("\n") else ""
        body = line[:-1] if ending else line
        header = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", body)
        quote = re.match(r"^\s*>\s?(.*)$", body)
        if header:
            rendered = "*" + _render_inline(header.group(1).strip()) + "*"
        elif quote:
            rendered = ">" + _render_inline(quote.group(1))
        elif re.match(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", body):
            rendered = "──────────"
        else:
            rendered = _render_inline(body)
        lines.append(rendered + ending)
    return "".join(lines)

def _render_block_text(text: str) -> str:
    out: list[str] = []
    pos = 0
    for match in _SPOILER_SPAN.finditer(text):
        out.append(_render_lines(text[pos:match.start()]))
        out.append("||" + _render_lines(match.group(1)) + "||")
        pos = match.end()
    out.append(_render_lines(text[pos:]))
    return _fold_long_quotes("".join(out))

QUOTE_FOLD_FROM = 5
QUOTE_FOLD_CHARS = 320

def _fold_long_quotes(text: str) -> str:

    lines = text.split("\n")
    done: list[str] = []
    run_of: list[int] = []

    def close_run() -> None:

        chars = sum(len(done[i]) for i in run_of)
        if run_of and (len(run_of) >= QUOTE_FOLD_FROM or chars >= QUOTE_FOLD_CHARS):

            done[run_of[0]] = "**" + done[run_of[0]]
            done[run_of[-1]] = done[run_of[-1]] + "||"
        run_of.clear()

    for line in lines:
        done.append(line)
        if line.startswith(">"):
            run_of.append(len(done) - 1)
        else:
            close_run()
    close_run()
    return "\n".join(done)

def validate_markdown_v2(text: str) -> list[str]:

    errors: list[str] = []
    stack: list[str] = []
    cursor = 0
    line_start = True
    in_quote = False
    while cursor < len(text):
        if text.startswith("```", cursor):
            end = text.find("\n```", cursor + 3)
            if end < 0:
                errors.append(f"незакрытый блок кода на {cursor}")
                break
            body_start = text.find("\n", cursor + 3)
            if body_start < 0 or body_start > end:
                errors.append(f"у блока кода нет перевода строки на {cursor}")
                break
            code = text[body_start + 1:end]
            if re.search(r"(?<!\\)`|(?<!\\)\\(?![\\`])", code):
                errors.append(f"неэкранированный знак в коде на {cursor}")
            cursor = end + 4
            line_start = cursor == 0 or text[cursor - 1:cursor] == "\n"
            continue
        char = text[cursor]
        if char == "\\":
            if cursor + 1 >= len(text) or ord(text[cursor + 1]) > 126:
                errors.append(f"неверное экранирование на {cursor}")
            cursor += 2
            line_start = False
            continue
        if char == "`":
            end = cursor + 1
            while True:
                end = text.find("`", end)
                if end < 0:
                    errors.append(f"незакрытый код на {cursor}")
                    return errors
                if text[end - 1] != "\\":
                    break
                end += 1
            cursor = end + 1
            line_start = False
            continue
        if char == "[":
            close = text.find("](", cursor + 1)
            if close < 0:
                errors.append(f"неверная ссылка на {cursor}")
                cursor += 1
                continue
            nested = validate_markdown_v2(text[cursor + 1:close])
            errors.extend(f"ссылка {cursor}: {error}" for error in nested)
            end = close + 2
            while end < len(text):
                if text[end] == "\\":
                    end += 2
                elif text[end] == ")":
                    break
                else:
                    end += 1
            if end >= len(text):
                errors.append(f"незакрытая ссылка на {cursor}")
                return errors
            cursor = end + 1
            line_start = False
            continue

        if line_start and text.startswith("**>", cursor):
            cursor += 3
            line_start = False
            in_quote = True
            continue
        if (in_quote and text.startswith("||", cursor)
                and (cursor + 2 >= len(text) or text[cursor + 2] == "\n")):
            cursor += 2
            in_quote = False
            continue
        marker = "||" if text.startswith("||", cursor) else char
        if marker in ("*", "_", "~", "||"):
            if stack and stack[-1] == marker:
                stack.pop()
            else:
                stack.append(marker)
            cursor += len(marker)
            line_start = False
            continue
        if char == ">" and line_start:
            cursor += 1
            line_start = False
            in_quote = True
            continue
        if char in _RESERVED:
            errors.append(f"неэкранированный {char!r} на {cursor}")
        line_start = char == "\n"
        cursor += 1
    if stack:
        errors.append("незакрытая разметка: " + ", ".join(stack))
    return errors

def _split_plain_source(source: str, limit: int) -> list[str]:
    """Split an oversized paragraph while preserving word boundaries where possible."""
    pieces: list[str] = []
    rest = source
    while rest:
        low, high, best = 1, len(rest), 0
        while low <= high:
            middle = (low + high) // 2
            if len(to_markdown_v2(rest[:middle])) <= limit:
                best = middle
                low = middle + 1
            else:
                high = middle - 1
        if not best:
            best = 1
        cut = best
        if best < len(rest):
            candidates = [rest.rfind("\n", 0, best), rest.rfind(" ", 0, best)]
            natural = max(candidates)
            if natural > best // 2:
                cut = natural + (rest[natural] == " ")
        piece, rest = rest[:cut].strip(), rest[cut:].lstrip()
        if piece:
            pieces.append(to_markdown_v2(piece))
    return pieces

def _split_code_source(source: str, limit: int) -> list[str]:
    match = _CODE_BLOCK.fullmatch(source.strip())
    if not match:
        return _split_plain_source(source, limit)
    language = re.sub(r"[^A-Za-z0-9_+.-]", "", match.group(1).strip())
    body = match.group(2).rstrip("\n")
    overhead = len(f"```{language}\n\n```")
    available = max(1, limit - overhead)
    parts: list[str] = []
    buffer = ""
    for line in body.splitlines(keepends=True) or [""]:
        escaped = _escape_code(line)
        if buffer and len(buffer) + len(escaped) > available:
            parts.append(buffer.rstrip("\n"))
            buffer = ""
        while len(escaped) > available:
            room = available - len(buffer)
            buffer += escaped[:room]
            parts.append(buffer.rstrip("\n"))
            buffer, escaped = "", escaped[room:]
        buffer += escaped
    if buffer or not parts:
        parts.append(buffer.rstrip("\n"))
    return [f"```{language}\n{part}\n```" for part in parts]

def render_chunks(text: str, limit: int = 4096) -> list[str]:
    """Fit messages within the limit and close code fences at chunk boundaries."""
    source = _legacy_html(str(text or "")).strip() or "(пусто)"
    tokens: list[str] = []
    cursor = 0
    for match in _CODE_BLOCK.finditer(source):
        before = source[cursor:match.start()]
        tokens.extend(part for part in re.split(r"\n{2,}", before) if part.strip())
        tokens.append(match.group(0))
        cursor = match.end()
    tokens.extend(part for part in re.split(r"\n{2,}", source[cursor:]) if part.strip())

    rendered: list[str] = []
    for token in tokens or [source]:
        value = to_markdown_v2(token.strip())
        if len(value) <= limit:
            rendered.append(value)
        elif _CODE_BLOCK.fullmatch(token.strip()):
            rendered.extend(_split_code_source(token, limit))
        else:
            rendered.extend(_split_plain_source(token, limit))

    out: list[str] = []
    buffer = ""
    for piece in rendered:
        candidate = f"{buffer}\n\n{piece}" if buffer else piece
        if buffer and len(candidate) > limit:
            out.append(buffer)
            buffer = piece
        else:
            buffer = candidate
    if buffer:
        out.append(buffer)
    return out

def markdown_v2_plain(text: str) -> str:
    """Remove MarkdownV2 markup for the plain-text fallback."""
    text = re.sub(r"```[^\n]*\n(.*?)\n```", lambda match: match.group(1),
                  text, flags=re.S)
    text = re.sub(r"`((?:\\.|[^`])*)`", lambda match: match.group(1), text)
    text = re.sub(r"\[((?:\\.|[^]])*)\]\((?:\\.|[^)])*\)",
                  lambda match: match.group(1), text)
    text = text.replace("||", "")
    text = re.sub(r"(?<!\\)[*_~]", "", text)
    text = re.sub(r"(?m)^>", "", text)
    return re.sub(r"\\([_\*\[\]()~`>#+\-=|{}.!\\])", r"\1", text)



_LOCAL_IMAGE = re.compile(r"!\[[^\]\n]*\]\(((?:/|~/|[A-Za-z]:[\\/])[^)\n]+)\)")


def extract_media(text: str) -> tuple[str, list[str]]:
    """Separate local attachment markup without granting access to files."""
    kept, paths = [], []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith("MEDIA:"):
            if path := stripped[6:].strip():
                paths.append(path)
            continue
        if found := _LOCAL_IMAGE.findall(line):
            paths.extend(found)
            line = _LOCAL_IMAGE.sub("", line)
            if not line.strip():
                continue
        kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip(), paths
