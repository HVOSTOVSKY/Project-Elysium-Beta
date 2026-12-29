"""Convert model Markdown for Telegram sendRichMessage on Bot API 10.1 and later."""

from __future__ import annotations

import re
from collections.abc import Iterator

from .cards import present
from .format import _legacy_html

LIMIT = 32000
FOLD_CODE_LINES = 15
FOLD_QUOTE_LINES = 6

_FENCE = re.compile(r"^\s*```")
_BLOCK_START = re.compile(
    r"^\s*(?:#{1,6}\s|>|[-*+]\s|\d+[.)]\s|\||```|<details|</details|<summary|"
    r"(?:-{3,}|\*{3,}|_{3,})\s*$)")
_SPEECH = re.compile(r"^\s*(?:[—–]\s|«)")
_INLINE_CODE = re.compile(r"(`[^`\n]+`)")
_DETAILS = re.compile(r"^\s*</?(?:details|summary)\b", re.I)

def _escape_angles(line: str) -> str:
    """Escape literal less-than signs outside code and generate collapsible sections locally."""
    if _DETAILS.match(line):
        return line
    parts = _INLINE_CODE.split(line)
    return "".join(p if p.startswith("`") and p.endswith("`") and len(p) > 1
                   else p.replace("<", "&lt;") for p in parts)

def _indent(line: str) -> str:

    body = line.lstrip(" \t")
    lead = len(line) - len(body)
    return (" " * min(lead, 8) + body) if lead >= 2 and body else line

def _summary(text: str, limit: int = 60) -> str:
    plain = re.sub(r"[*_`|>#]+", "", text).strip()
    return (plain[:limit].rsplit(" ", 1)[0] + "…") if len(plain) > limit else plain

def _fold_code(lines: list[str]) -> list[str]:
    """Wrap long code blocks in details elements with language and line count."""
    out: list[str] = []
    i = 0
    while i < len(lines):
        if not _FENCE.match(lines[i]):
            out.append(lines[i])
            i += 1
            continue
        j = i + 1
        while j < len(lines) and not _FENCE.match(lines[j]):
            j += 1
        block = lines[i:j + 1]
        size = max(0, len(block) - 2)
        if size > FOLD_CODE_LINES:
            lang = lines[i].strip().strip("`").strip() or "код"
            out += [f"<details><summary>💻 {lang} · {size} строк</summary>", ""]
            out += block + ["", "</details>"]
        else:
            out += block
        i = j + 1
    return out

def _speech(lines: list[str]) -> list[str]:
    """Quote direct speech in paragraphs separated by blank lines."""
    out: list[str] = []
    para: list[str] = []

    def flush() -> None:
        if para and _SPEECH.match(para[0]) \
                and not any(_BLOCK_START.match(x) for x in para):
            out.extend("> " + x for x in para)
        else:
            out.extend(para)
        para.clear()

    fence = False
    for line in lines:
        if _FENCE.match(line):
            flush()
            fence = not fence
            out.append(line)
            continue
        if fence:
            out.append(line)
        elif line.strip():
            para.append(line)
        else:
            flush()
            out.append(line)
    flush()
    return out

def _fold_quotes(lines: list[str]) -> list[str]:

    out: list[str] = []
    run: list[str] = []

    def close() -> None:
        texts = [r for r in run if r.lstrip(">").strip()]
        if len(texts) > FOLD_QUOTE_LINES:
            head = _summary(texts[0].lstrip("> "))
            out.extend([f"<details><summary>{head}</summary>", ""] + run
                       + ["", "</details>"])
        else:
            out.extend(run)
        run.clear()

    fence = False
    for line in lines:
        if _FENCE.match(line):
            fence = not fence
        if not fence and line.lstrip().startswith(">"):
            run.append(line)
        else:
            close()
            out.append(line)
    close()
    return out

def _hard_breaks(lines: list[str]) -> list[str]:
    """Turn a single newline within a paragraph into a hard line break."""
    out: list[str] = []
    fence = False
    for n, line in enumerate(lines):
        if _FENCE.match(line):
            fence = not fence
            out.append(line)
            continue
        nxt = lines[n + 1] if n + 1 < len(lines) else ""
        joinable = (not fence and line.strip() and nxt.strip()
                    and not _FENCE.match(nxt)
                    and not re.match(r"^\s*(?:#{1,6}\s|\|)", line)
                    and not _DETAILS.match(line)
                    and not re.match(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$", line))
        if joinable:
            quote_now = line.lstrip().startswith(">")
            quote_next = nxt.lstrip().startswith(">")

            if (quote_now != quote_next
                    or (not quote_next and _BLOCK_START.match(nxt))
                    or (quote_next and not nxt.lstrip(">").strip())):
                joinable = False
        out.append(line + "\\" if joinable and not line.endswith("\\") else line)
    return out

def to_rich(text: str, *, prose: bool = False) -> str:

    text = _legacy_html(str(text or ""), keep_details=True).replace("\r\n", "\n")
    if prose:
        text = present(text)
    lines = text.split("\n")
    fence = False
    clean: list[str] = []
    for line in lines:
        if _FENCE.match(line):
            fence = not fence
            clean.append(line)
        else:
            if fence or line or not clean or clean[-1]:
                clean.append(line if fence else _indent(_escape_angles(line)))
    if prose:
        clean = _speech(clean)
    clean = _fold_code(_fold_quotes(clean))
    body = "\n".join(_hard_breaks(clean))
    return body.strip()

def _blocks(text: str) -> Iterator[str]:
    """Keep blank lines inside code and expandable sections in the same block."""
    lines: list[str] = []
    code = False
    folded = False
    for line in text.split("\n"):
        boundary = not code and not folded
        fence = bool(_FENCE.match(line))
        opening = line.startswith("<details>")
        if boundary and (fence or opening or not line) and lines:
            yield "\n".join(lines)
            lines.clear()
        if boundary and not line:
            continue
        lines.append(line)
        if fence:
            code = not code
        elif not code and opening:
            folded = True
        elif not code and line == "</details>":
            folded = False
        if not code and not folded and (fence or line == "</details>"):
            yield "\n".join(lines)
            lines.clear()
    if lines:
        yield "\n".join(lines)

def _segments(block: str, limit: int) -> Iterator[str]:
    """Repeat the frame around long cards while preserving the content lines."""
    if len(block) <= limit:
        yield block
        return
    prefix = suffix = ""
    body = block
    if body.startswith("<details>") and body.endswith("\n\n</details>"):
        title, sep, content = body.partition("\n\n")
        if sep and title.endswith("</summary>"):
            prefix, suffix = title + sep, "\n\n</details>"
            body = content.removesuffix(suffix)
    if _FENCE.match(body) and body.endswith("\n```"):
        first, _, content = body.partition("\n")
        prefix += first + "\n"
        suffix = "\n```" + suffix
        body = content.removesuffix("\n```")
    room = limit - len(prefix) - len(suffix)
    if room <= 0 or not body:
        for pos in range(0, len(block), limit):
            yield block[pos:pos + limit]
        return
    start = 0
    while len(body) - start > room:
        at = body.rfind("\n", start + 1, start + room + 1)
        stop = at if at >= 0 else start + room
        yield prefix + body[start:stop] + suffix
        start = stop + int(at >= 0)
    if start < len(body):
        yield prefix + body[start:] + suffix

def split_rich(text: str, limit: int = LIMIT) -> list[str]:
    """Build messages from self-contained blocks, including collapsible code."""
    if limit < 1:
        raise ValueError("Размер сообщения должен быть положительным")
    if len(text) <= limit:
        return [text]
    out: list[str] = []
    buf = ""
    for block in _blocks(text):
        for part in _segments(block, limit):
            if buf and len(buf) + len(part) + 2 > limit:
                out.append(buf)
                buf = ""
            buf = f"{buf}\n\n{part}" if buf else part
    if buf:
        out.append(buf)
    return out


def plain_folds(text: str) -> str:
    """Keep card titles and contents readable when rich messages are unavailable."""
    if "<details><summary>" not in text:
        return text
    lines = []
    code = False
    for line in text.split("\n"):
        if _FENCE.match(line):
            code = not code
        if not code:
            if line == "</details>":
                continue
            if line.startswith("<details><summary>") and line.endswith("</summary>"):
                line = line.removeprefix("<details><summary>").removesuffix("</summary>")
            line = re.sub(r"\*\*([^*]+)\*\*", r"\1", line.removesuffix("\\"))
        lines.append(line)
    return "\n".join(lines).strip()
