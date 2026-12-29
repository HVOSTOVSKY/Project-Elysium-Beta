"""Read bounded document previews without launching an office suite."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_log = logging.getLogger("ely.documents")


def _office_part(name: str, suffix: str) -> tuple[int, int] | None:
    if suffix == ".docx" and name == "word/document.xml":
        return (0, 0)
    if suffix == ".xlsx":
        if name == "xl/sharedStrings.xml":
            return (0, 0)
        if match := re.fullmatch(r"xl/worksheets/sheet([0-9]{1,8})\.xml", name):
            return (int(match[1]), 1)
    if suffix == ".pptx":
        match = re.fullmatch(
            r"ppt/(slides/slide|notesSlides/notesSlide)([0-9]{1,8})\.xml", name
        )
        if match:
            return (int(match[2]), int(name.startswith("ppt/notesSlides/")))
    return None


def _sheet_text(root: ET.Element, strings: list[str], limit: int) -> str:
    rows = []
    size = 0
    for row in root.iterfind(".//{*}row"):
        cells = []
        for cell in row.iterfind("{*}c"):
            value = cell.findtext("{*}v") or ""
            if cell.get("t") == "s":
                if (
                    not value.isdecimal()
                    or len(value) > 8
                    or int(value) >= len(strings)
                ):
                    raise ValueError("Invalid shared string index")
                value = strings[int(value)]
            elif cell.get("t") == "inlineStr":
                value = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
            cells.append(value)
            size += len(value) + 1
            if size > limit:
                break
        rows.append("\t".join(cells))
        if size > limit:
            break
    return "\n".join(rows)


def _ooxml(path: Path, *, limit: int | None = None, suffix: str = "") -> str:
    max_entry = (8 if limit else 64) * 1024 * 1024
    max_total = (24 if limit else 256) * 1024 * 1024
    suffix = suffix or path.suffix.lower()
    try:
        with zipfile.ZipFile(path) as archive:
            if len(archive.infolist()) > 5000:
                return ""
            parts = [
                (key, entry)
                for entry in archive.infolist()
                if (key := _office_part(entry.filename, suffix)) is not None
            ]
            if any(entry.file_size > max_entry for _, entry in parts):
                return ""
            if sum(entry.file_size for _, entry in parts) > max_total:
                return ""
            chunks: list[str] = []
            strings: list[str] = []
            length = 0
            for _, entry in sorted(parts, key=lambda pair: pair[0]):
                data = archive.read(entry)
                if b"<!DOCTYPE" in data or b"\x00" in data:
                    return ""
                root = ET.fromstring(data)
                if entry.filename == "xl/sharedStrings.xml":
                    strings = [
                        "".join(t.text or "" for t in item.iterfind(".//{*}t"))
                        for item in root.iterfind("{*}si")
                    ]
                    if len(parts) > 1:
                        continue
                if entry.filename.startswith("xl/worksheets/"):
                    text = _sheet_text(root, strings, limit or max_total)
                else:
                    text = " ".join(t.text for t in root.iterfind(".//{*}t") if t.text)
                if text:
                    chunks.append(text)
                    length += len(text) + 2
                    if limit and length > limit + 2:
                        break
            return "\n\n".join(chunks)
    except (
        OSError,
        zipfile.BadZipFile,
        ET.ParseError,
        ValueError,
        LookupError,
        RuntimeError,
        MemoryError,
    ) as error:
        _log.warning("%s не разобран как OOXML: %s", path.name, error)
        return ""


TEXT_SUFFIXES = {".txt", ".md", ".csv", ".tsv"}
DOCUMENT_SUFFIXES = TEXT_SUFFIXES | {".pdf", ".pptx", ".xlsx", ".docx"}


def read_attachment(path: Path, suffix: str, *, limit: int) -> str:
    """Extract plain text without file paths or a desktop office process."""
    if suffix in TEXT_SUFFIXES:
        with path.open(encoding="utf-8-sig") as stream:
            text = stream.read(limit + 1)
    elif suffix == ".pdf":
        text = _pdf_preview(path, limit)
    elif suffix in DOCUMENT_SUFFIXES:
        text = _ooxml(path, limit=limit, suffix=suffix)
    else:
        return ""
    return "" if "\x00" in text else text[: limit + 1]


def _pdf_preview(path: Path, limit: int) -> str:
    from threading import Timer

    program = shutil.which("pdftotext")
    if not program:
        return ""
    with subprocess.Popen(
        [program, "-enc", "UTF-8", "-layout", str(path), "-"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as process:
        timer = Timer(30, process.kill)
        timer.start()
        try:
            assert process.stdout is not None
            data = process.stdout.read(4 * (limit + 1))
            if len(data) == 4 * (limit + 1):
                process.kill()
            elif process.wait():
                return ""
            return data.decode("utf-8", errors="replace")
        finally:
            timer.cancel()
