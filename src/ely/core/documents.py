"""Read common office documents with minimal dependencies."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .attachment_reader import DOCUMENT_SUFFIXES as DOCUMENT_SUFFIXES
from .attachment_reader import TEXT_SUFFIXES as TEXT_SUFFIXES
from .attachment_reader import _ooxml
from .attachment_reader import read_attachment as read_attachment

_log = logging.getLogger("ely.documents")


def read_document(path: str | Path, *, limit: int = 12000) -> str:
    p = Path(path).expanduser().resolve()
    suffix = p.suffix.lower()
    if suffix == ".pdf":
        text = _pdf(p)
    elif suffix in {".docx", ".pptx", ".xlsx"}:
        text = _ooxml(p)
    else:
        text = ""
    if not text and shutil.which("libreoffice"):
        text = _libreoffice(p)
    if not text:
        return f"Не удалось извлечь текст из {p.name}; путь к файлу: {p}"
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > limit:
        lines = text.splitlines()
        headings = [
            line
            for line in lines
            if re.match(r"^\s*(?:#{1,6}|\d+(?:\.\d+)*[.)])\s+", line)
        ]
        outline = "\n".join(headings[:80])
        text = (
            f"Документ большой ({len(text)} символов). Сначала структура:\n"
            f"{outline}\n\nНачало:\n{text[:limit]}"
        )
    return f"Документ: {p.name}\nПуть: {p}\n\n{text}"


def _pdf(path: Path) -> str:
    if not shutil.which("pdftotext"):
        return ""
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True,
            text=True,
            timeout=60,
            errors="replace",
        )
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _libreoffice(path: Path) -> str:

    try:
        with tempfile.TemporaryDirectory(prefix="ely-doc-") as tmp:
            result = subprocess.run(
                [
                    "libreoffice",
                    "--headless",
                    "--convert-to",
                    "txt:Text",
                    "--outdir",
                    tmp,
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=90,
            )
            if result.returncode != 0:
                _log.warning(
                    "libreoffice не справился с %s: %s",
                    path.name,
                    (result.stderr or "").strip()[:200],
                )
                return ""
            target = Path(tmp) / f"{path.stem}.txt"
            if not target.exists():
                produced = sorted(Path(tmp).glob("*.txt"))
                if not produced:
                    return ""
                target = produced[0]
            return target.read_text(encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired) as error:
        _log.warning("конвертация %s не удалась: %s", path.name, error)
        return ""
