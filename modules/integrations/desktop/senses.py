"""Read screen, clipboard and system status for desktop interactions."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ely import hardware
from ely.paths import profile_home

Run = Callable[[Sequence[str]], str]
KLIPPER = ["qdbus6", "org.kde.klipper", "/klipper"]

CLIP_MAX = 4000
OCR_MAX = 3500

def _run(args: Sequence[str], timeout: float = 60) -> str:
    done = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout, check=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "").strip()[:200] or f"{args[0]}: код {done.returncode}")
    return done.stdout

def _cpu_busy(sample: float = 0.4) -> float:
    """Measure CPU utilization over a short interval as a percentage."""
    def read() -> tuple[int, int]:
        parts = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        return idle, sum(parts)
    i1, t1 = read()
    time.sleep(sample)
    i2, t2 = read()
    return round(100 * (1 - (i2 - i1) / max(1, t2 - t1)), 1)

@dataclass
class Senses:
    run: Run = _run
    home: Path = field(default_factory=lambda: profile_home())

    def screenshot(self, window: bool = False) -> Path:
        """Capture the full screen or active window to the same file."""
        out = self.home / "desktop" / "screen.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.unlink(missing_ok=True)
        try:
            self.run(["spectacle", "-b", "-n", "-a" if window else "-f", "-o", str(out)])
        except (RuntimeError, OSError, subprocess.SubprocessError):
            self.run(["grim", str(out)])
        if not out.exists() or out.stat().st_size == 0:
            raise RuntimeError("снимок экрана не получился")
        return out

    def _tessdata(self) -> list[str]:
        folder = self.home / "engines" / "tessdata"
        return ["--tessdata-dir", str(folder)] if folder.is_dir() else []

    def ocr(self, image: Path) -> str:
        """Recognize Russian and English screenshot text and remove frame fragments."""
        raw = self.run(["tesseract", str(image), "stdout", *self._tessdata(), "-l", "rus+eng", "--psm", "3"])
        keep = []
        for line in raw.splitlines():
            line = " ".join(line.split())
            if len(re.findall(r"[A-Za-zА-Яа-яЁё]{2,}", line)) >= 1 and len(line) >= 3:
                keep.append(line)
        return "\n".join(keep)[:OCR_MAX]

    def ocr_words(self, image: Path) -> list[dict]:
        """Extract words and positions from Tesseract TSV to locate button labels."""
        raw = self.run(["tesseract", str(image), "stdout", *self._tessdata(), "-l", "rus+eng",
                        "--psm", "11", "-c", "tessedit_create_tsv=1"])
        words: list[dict] = []
        lines = raw.splitlines()
        if not lines:
            return words

        for row in lines[1:]:
            cols = row.split("\t")
            if len(cols) < 12:
                continue
            try:
                level, left, top, width, height, conf = (
                    int(cols[0]), int(cols[6]), int(cols[7]),
                    int(cols[8]), int(cols[9]), float(cols[10]))
            except ValueError:
                continue
            text = (cols[11] or "").strip()
            if level != 5 or not text or conf < 40 or width <= 0 or height <= 0:
                continue
            if not re.search(r"[A-Za-zА-Яа-яЁё0-9]", text):
                continue
            words.append({"text": text, "left": left, "top": top,
                          "width": width, "height": height, "conf": conf,
                          "line": int(cols[4]) if cols[4].isdigit() else 0,
                          "block": int(cols[2]) if cols[2].isdigit() else 0})
        return words

    def locate(self, image: Path, needle: str) -> tuple[int, int] | None:

        want = " ".join((needle or "").casefold().split())
        if not want:
            return None
        words = self.ocr_words(image)
        if not words:
            return None

        if " " not in want:
            best = None
            for w in words:
                got = w["text"].casefold()
                score = (100 if got == want else
                         80 if want in got or got in want else 0)
                if score and (best is None or score > best[0]
                              or (score == best[0] and w["conf"] > best[1]["conf"])):
                    best = (score, w)
            if best:
                w = best[1]
                return w["left"] + w["width"] // 2, w["top"] + w["height"] // 2
            return None

        want_parts = want.split()
        for i, start in enumerate(words):
            chunk = [start]
            text = start["text"].casefold()
            for nxt in words[i + 1:]:
                if nxt["line"] != start["line"] or nxt["block"] != start["block"]:
                    break
                if nxt["left"] < chunk[-1]["left"]:
                    break
                chunk.append(nxt)
                text = " ".join(w["text"].casefold() for w in chunk)
                if len(text) >= len(want) + 8:
                    break
            text = " ".join(w["text"].casefold() for w in chunk)
            if want not in text and text not in want:

                joined = " ".join(w["text"].casefold() for w in chunk)
                pos = 0
                ok = True
                for part in want_parts:
                    at = joined.find(part, pos)
                    if at < 0:
                        ok = False
                        break
                    pos = at + len(part)
                if not ok:
                    continue
            left = min(w["left"] for w in chunk)
            top = min(w["top"] for w in chunk)
            right = max(w["left"] + w["width"] for w in chunk)
            bottom = max(w["top"] + w["height"] for w in chunk)
            return (left + right) // 2, (top + bottom) // 2
        return None

    def clipboard(self) -> str:
        return self.run([*KLIPPER, "org.kde.klipper.klipper.getClipboardContents"]).rstrip("\n")

    def set_clipboard(self, text: str) -> None:
        self.run([*KLIPPER, "org.kde.klipper.klipper.setClipboardContents", text])

    def resource_usage(self) -> dict:
        """Sample hardware counters without gathering process names or mount paths."""
        try:
            cpu = _cpu_busy()
        except (FileNotFoundError, PermissionError) as error:
            try:
                import psutil
            except ImportError:
                raise error from None
            memory = psutil.virtual_memory()
            return {
                "cpu": psutil.cpu_percent(interval=0.4),
                "ram": {
                    "used_gb": round((memory.total - memory.available) / 2**30, 1),
                    "total_gb": round(memory.total / 2**30, 1),
                    "swap_gb": round(psutil.swap_memory().used / 2**30, 1),
                },
            }
        info: dict = {"cpu": cpu}
        mem = {k: int(v.split()[0]) // 1024 for k, v in
               (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines() if ":" in line)
               if k in ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")}
        info["ram"] = {"used_gb": round((mem["MemTotal"] - mem["MemAvailable"]) / 1024, 1),
                       "total_gb": round(mem["MemTotal"] / 1024, 1),
                       "swap_gb": round((mem["SwapTotal"] - mem["SwapFree"]) / 1024, 1)}
        try:
            chips = json.loads(self.run(["sensors", "-j"]))
            temps = [v[k] for chip in chips.values() for name, v in chip.items() if isinstance(v, dict)
                     for k in v if k.endswith("_input") and k.startswith("temp") and "Package" in name]
            info["cpu_temp"] = max(temps) if temps else None
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            info["cpu_temp"] = None
        try:
            rows = hardware.nvidia_rows(
                "temperature.gpu,utilization.gpu,memory.used,memory.total",
                run=None if self.run is _run else lambda *args: self.run(list(args)),
            )
            t, u, used, total = rows[0].split(",")
            pair = hardware.vram_pair(used, total)
            info["gpu"] = {
                "temp": hardware.sensor(t, 150),
                "busy": hardware.sensor(u, 100),
                "vram_gb": round(pair[0] / 1024, 1),
                "vram_total_gb": round(pair[1] / 1024, 1),
            } if pair else None
        except (RuntimeError, OSError, ValueError, IndexError, subprocess.SubprocessError):
            info["gpu"] = None
        return info

    def pc(self) -> dict:
        info = self.resource_usage()
        if not Path("/proc/loadavg").is_file():
            return info
        info["load"] = Path("/proc/loadavg").read_text().split()[:3]
        info["disks"] = {}
        try:
            du = shutil.disk_usage(self.home)
        except OSError:
            du = None
        if du and du.total > 0:
            info["disks"][str(self.home)] = {
                "free_gb": round(du.free / 2 ** 30),
                "used_pct": round(100 * du.used / du.total),
            }
        try:
            top = self.run(["ps", "-eo", "comm,%cpu,rss", "--sort=-%cpu", "--no-headers"]).splitlines()[:3]
            info["top"] = [{"name": p.split()[0], "cpu": float(p.split()[1]), "ram_gb": round(int(p.split()[2]) / 2 ** 20, 1)}
                           for p in top if len(p.split()) >= 3]
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            info["top"] = []
        info["uptime_h"] = round(float(Path("/proc/uptime").read_text().split()[0]) / 3600, 1)
        return info

    def playing(self, player: str | None) -> str:
        """Return artist and title from the active player or an empty string."""
        if not player:
            return ""
        raw = self.run(["qdbus6", player, "/org/mpris/MediaPlayer2",
                        "org.mpris.MediaPlayer2.Player.Metadata"])
        meta = dict(line.split(": ", 1) for line in raw.splitlines() if ": " in line)
        title = meta.get("xesam:title", "").strip()
        artist = meta.get("xesam:artist", "").strip()
        return " — ".join(x for x in (artist, title) if x)

def pc_words(info: dict) -> str:
    """Describe hardware status in one or two sentences."""
    parts = [f"Процессор занят на {info['cpu']:.0f}%"
             + (f", {info['cpu_temp']:.0f}°" if info.get("cpu_temp") else "")]
    ram = info["ram"]
    parts.append(f"память {ram['used_gb']} из {ram['total_gb']} ГБ"
                 + (f", своп {ram['swap_gb']} ГБ" if ram["swap_gb"] >= 0.5 else ""))
    if gpu := info.get("gpu"):
        if gpu.get("temp") is not None:
            parts.append(f"видеокарта {gpu['temp']}°")
        if gpu.get("busy") is not None:
            parts.append(f"нагрузка на GPU {gpu['busy']}%")
        parts.append(f"видеопамять {gpu['vram_gb']} из {gpu['vram_total_gb']} ГБ")
    tight = [f"{m} — свободно {d['free_gb']} ГБ" for m, d in info.get("disks", {}).items() if d["used_pct"] >= 90]
    if tight:
        parts.append("тесно на дисках: " + "; ".join(tight))
    hot = [p for p in info.get("top") or [] if p["cpu"] >= 50]
    if hot:
        parts.append("больше всех ест " + ", ".join(
            f"{p['name']} ({p['cpu'] / 100:.1f} ядра)" if p["cpu"] >= 100 else f"{p['name']} ({p['cpu']:.0f}%)"
            for p in hot[:2]))
    worry = (info.get("cpu_temp") or 0) >= 85 or ((info.get("gpu") or {}).get("temp") or 0) >= 83 \
        or ram["used_gb"] / max(1, ram["total_gb"]) >= .92
    head = "Есть о чём переживать: " if worry else "Всё спокойно. "
    return head + "; ".join(parts) + "."

WAKE = re.compile(r"^\s*(?:эй\s*,?\s*)?элиза\s*[,!:—-]?\s*", re.I)
_PC = re.compile(r"^(?:как\s+(?:там\s+)?(?:мой\s+)?(?:комп(?:ьютер)?|пк|железо|система)(?:\s+(?:себя\s+)?(?:чувствует|поживает|держится))?"
                 r"|(?:статус|состояние)\s+(?:компа|компьютера|пк|системы|железа)"
                 r"|(?:какая\s+)?температура\s+(?:процессора|видеокарты|компа|железа)"
                 r"|не\s+перегрелся\s+(?:ли\s+)?(?:комп|компьютер|пк)?)\s*\??$", re.I)
_PLAYING = re.compile(r"^(?:что\s+(?:(?:сейчас|это)\s+)?(?:играет|за\s+(?:песня|трек|музыка))"
                      r"|какая\s+(?:это\s+)?(?:песня|музыка))\s*\??$", re.I)
_BRIEF = re.compile(r"^(?:(?:дай|сделай|давай|какая)\s+)?(?:доклад|сводк[ау]|отч[её]т|статус)"
                    r"(?:\s+(?:по\s+системе|дня|за\s+день|на\s+сейчас))?$", re.I)
_CLIP = re.compile(r"(?:в\s+)?буфер\w*(?:\s+обмена)?|скопирова\w+|что\s+я\s+скопировал\w*", re.I)

def sense_of(text: str) -> str | None:
    """Classify short local status questions as pc, playing or brief."""
    said = WAKE.sub("", text or "").strip().rstrip(".!")
    if not said or len(said.split()) > 8 or "\n" in said:
        return None
    if _PC.match(said):
        return "pc"
    if _PLAYING.match(said):
        return "playing"
    if _BRIEF.match(said):
        return "brief"
    return None

WEEKDAYS = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
          "сентября", "октября", "ноября", "декабря")

def brief_words(now: float, pc: str, today: str = "", pulse: str = "", model: str = "") -> str:
    """Summarize time, device status, tasks, project and model in one response."""
    t = time.localtime(now)
    lines = [f"Сейчас {time.strftime('%H:%M', t)}, {WEEKDAYS[t.tm_wday]}, {t.tm_mday} {MONTHS[t.tm_mon - 1]}.",
             f"Компьютер: {pc[0].lower() + pc[1:]}" if pc else ""]
    if today:
        lines.append(today)
    if pulse:
        lines.append(f"В проекте ты, похоже, {pulse}.")
    if model:
        lines.append(f"Модель: {model}.")
    return "\n".join(x for x in lines if x)

def mentions_clipboard(text: str) -> bool:
    """Recognize requests to read or translate clipboard contents."""
    said = WAKE.sub("", text or "")
    return len(said) < 400 and bool(_CLIP.search(said))

_CONFIRM = re.compile(
    r"^(?:подтверди|подтвердить|приими|прими|принять|разреши)\s*"
    r"(?:(?:мне\s+)?(?:доступ|подключени\w*|вход|запрос|соединени\w*)"
    r"|rustdesk|рдп|remote)?$",
    re.I)
_CLICK = re.compile(
    r"^(?:нажми(?:\s+на)?|кликни(?:\s+по)?|тыкни(?:\s+в)?)\s+[.«\"']?(.+?)[.»\"']?$",
    re.I)

def touch_of(text: str) -> tuple[str, str] | None:
    """Parse a short confirmation or click request with its target label."""
    said = WAKE.sub("", text or "").strip().rstrip(".!")
    if not said or len(said.split()) > 8 or "\n" in said:
        return None

    if m := _CLICK.match(said):
        target = m.group(1).strip().strip("«»\"'")
        if target and target.casefold() not in ("звук", "музыку", "паузу"):
            return "click", target
    if _CONFIRM.match(said):
        return "confirm", ""
    return None
