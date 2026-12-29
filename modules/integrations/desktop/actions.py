"""Control desktop websites, applications, video, music and volume for Eliza."""

from __future__ import annotations

import configparser
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

SITES = {
    "ютуб": "https://www.youtube.com", "youtube": "https://www.youtube.com",
    "ютьюб": "https://www.youtube.com",
    "гитхаб": "https://github.com", "github": "https://github.com",
    "почту": "https://mail.google.com", "почта": "https://mail.google.com",
    "gmail": "https://mail.google.com", "джимейл": "https://mail.google.com",
    "вк": "https://vk.com", "вконтакте": "https://vk.com",
    "твич": "https://www.twitch.tv", "twitch": "https://www.twitch.tv",
    "кинопоиск": "https://www.kinopoisk.ru", "википедию": "https://ru.wikipedia.org",
    "википедия": "https://ru.wikipedia.org", "переводчик": "https://translate.yandex.ru",
    "карты": "https://yandex.ru/maps", "погоду": "https://yandex.ru/pogoda",
    "погода": "https://yandex.ru/pogoda", "хабр": "https://habr.com",
    "реддит": "https://www.reddit.com", "reddit": "https://www.reddit.com",
    "чатгпт": "https://chatgpt.com", "клод": "https://claude.ai",
    "стим в браузере": "https://store.steampowered.com", "озон": "https://www.ozon.ru",
    "вайлдберриз": "https://www.wildberries.ru", "яндекс": "https://ya.ru",
    "гугл": "https://www.google.com", "google": "https://www.google.com",

}

APPS = {
    "стим": "steam", "steam": "steam", "телегу": "telegram", "телеграм": "telegram",
    "телеграмм": "telegram", "дискорд": "discord", "терминал": "konsole",
    "консоль": "konsole", "браузер": "google-chrome", "хром": "google-chrome",
    "фаерфокс": "firefox", "файрфокс": "firefox", "файлы": "dolphin",
    "проводник": "dolphin", "дельфин": "dolphin", "настройки": "systemsettings",
    "блокнот": "kate", "кейт": "kate", "калькулятор": "kcalc", "обс": "obs",
    "obs": "obs", "спотифай": "spotify", "вскод": "code", "vscode": "code",
    "код": "code", "гимп": "gimp", "блендер": "blender", "криту": "krita",
    "крита": "krita", "диспетчер задач": "plasma-systemmonitor",
    "системный монитор": "plasma-systemmonitor", "скриншот": "spectacle",
}
APP_DIRS = (Path("/usr/share/applications"), Path.home() / ".local/share/applications",
            Path("/var/lib/flatpak/exports/share/applications"),
            Path.home() / ".local/share/flatpak/exports/share/applications")
_DOMAIN = re.compile(r"^(?:https?://)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)(/\S*)?$", re.I)
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0 Safari/537.36")

Run = Callable[[Sequence[str]], str]

def _run(args: Sequence[str]) -> str:
    """Wait for a short command such as qdbus or wpctl and return its output."""
    done = subprocess.run(list(args), capture_output=True, text=True, timeout=6,
                          check=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "").strip()[:200]
                           or f"{args[0]}: код {done.returncode}")
    return done.stdout

def _spawn(args: Sequence[str]) -> str:
    """Launch a browser or application without waiting for it to exit."""
    subprocess.Popen(list(args), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True,
                     env=dict(os.environ))
    return ""

@dataclass
class Hands:
    run: Run = _run
    spawn: Run = _spawn
    fetch: Callable[[str], str] | None = None

    def open_url(self, url: str) -> str:
        if not re.match(r"^https?://", url):
            raise ValueError("открываю только веб-адреса (http/https)")
        self.spawn(["xdg-open", url])
        return url

    def site(self, name: str) -> str | None:
        low = " ".join(name.lower().split()).strip(" .!?")
        if low in SITES:
            return SITES[low]
        m = _DOMAIN.match(low)
        if m:
            return "https://" + m.group(1) + (m.group(2) or "")
        return None

    def find_app(self, name: str, dirs: Sequence[Path] = APP_DIRS) -> tuple[str, str] | None:

        want = " ".join(name.lower().split()).strip(" .!?")
        want = APPS.get(want, want)
        if not want:
            return None
        best: tuple[int, str, str] | None = None
        for folder in dirs:
            if not folder.is_dir():
                continue
            for path in folder.glob("*.desktop"):
                entry = _desktop_entry(path)
                if not entry or entry.get("nodisplay", "").lower() == "true" \
                        or entry.get("type", "").lower() != "application":
                    continue
                stem = path.stem.lower()
                names = [entry.get("name", ""), entry.get("name[ru]", ""),
                         entry.get("genericname[ru]", ""), entry.get("genericname", "")]
                keys = (entry.get("keywords", "") + ";" + entry.get("keywords[ru]", "")).lower()
                score = (100 if stem == want or stem.endswith("." + want) else
                         90 if any(n.lower() == want for n in names) else
                         70 if want in stem else
                         60 if any(want in n.lower() for n in names if n) else
                         40 if want in keys.split(";") else 0)
                if score and (best is None or score > best[0]):
                    best = (score, path.stem, entry.get("name[ru]") or entry.get("name") or path.stem)
        return (best[1], best[2]) if best else None

    def launch(self, app_id: str) -> str:
        self.spawn(["gtk-launch", app_id])
        return app_id

    def youtube_video(self, query: str) -> tuple[str, str]:
        """Find the first regular video result, excluding ads and Shorts, and return its URL and title."""
        page = (self.fetch or _fetch)("https://www.youtube.com/results?search_query="
                                      + urllib.parse.quote(query))
        m = re.search(r'"videoRenderer":\{"videoId":"([\w-]{11})"(.{0,4000}?)"title":'
                      r'\{"runs":\[\{"text":"((?:[^"\\]|\\.){1,200})"', page, re.S)
        if m:
            try:
                title = json.loads('"' + m.group(3) + '"')
            except ValueError:
                title = m.group(3)
            return f"https://www.youtube.com/watch?v={m.group(1)}", title
        m = re.search(r'"videoId":"([\w-]{11})"', page)
        if m:
            return f"https://www.youtube.com/watch?v={m.group(1)}", ""
        raise LookupError(f"на YouTube ничего не нашлось по «{query}»")

    def youtube_search(self, query: str) -> str:
        return self.open_url("https://www.youtube.com/results?search_query="
                             + urllib.parse.quote(query))

    def players(self) -> list[str]:
        out = self.run(["qdbus6"])
        return [line.strip() for line in out.splitlines()
                if line.strip().startswith("org.mpris.MediaPlayer2.")]

    def _status(self, player: str) -> str:
        try:
            return self.run(["qdbus6", player, "/org/mpris/MediaPlayer2",
                             "org.mpris.MediaPlayer2.Player.PlaybackStatus"]).strip()
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return ""

    def player(self) -> str | None:

        found = self.players()
        if not found:
            return None
        status = {p: self._status(p) for p in found}
        for want in ("Playing", "Paused"):
            hits = [p for p in found if status[p] == want]
            if hits:
                hits.sort(key=lambda p: 0 if re.search(r"chrom|firefox|brave", p) else 1)
                return hits[0]
        return found[0]

    def media(self, verb: str) -> str:
        method = {"пауза": "Pause", "играй": "Play", "переключить": "PlayPause",
                  "следующее": "Next", "предыдущее": "Previous", "стоп": "Stop"}[verb]
        player = self.player()
        if player is None:
            raise LookupError("сейчас ничего не играет")
        self.run(["qdbus6", player, "/org/mpris/MediaPlayer2",
                  f"org.mpris.MediaPlayer2.Player.{method}"])
        return player.removeprefix("org.mpris.MediaPlayer2.").split(".")[0]

    def volume(self) -> int:
        out = self.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        m = re.search(r"([\d.]+)", out)
        return round(float(m.group(1)) * 100) if m else -1

    def set_volume(self, change: str) -> int:
        """Accept relative or absolute volume percentages, mute, unmute and toggle."""
        sink = "@DEFAULT_AUDIO_SINK@"
        if change in ("mute", "unmute", "toggle"):
            self.run(["wpctl", "set-mute", sink, {"mute": "1", "unmute": "0"}.get(change, "toggle")])
            return self.volume()
        m = re.fullmatch(r"([+-]?)(\d{1,3})", change.strip())
        if not m:
            raise ValueError(f"не понимаю громкость «{change}»")
        sign, value = m.group(1), min(100, int(m.group(2)))
        arg = f"{value}%{sign}" if sign else f"{value}%"
        self.run(["wpctl", "set-volume", "-l", "1.0", sink, arg])
        if not sign or sign == "+":
            self.run(["wpctl", "set-mute", sink, "0"])
        return self.volume()

def _desktop_entry(path: Path) -> dict[str, str]:
    parser = configparser.RawConfigParser(strict=False, interpolation=None)
    parser.optionxform = str.lower           # type: ignore[assignment,method-assign]
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, UnicodeDecodeError, OSError):
        return {}
    if not parser.has_section("Desktop Entry"):
        return {}
    return dict(parser.items("Desktop Entry"))

def _fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA,
                                                   "Accept-Language": "ru,en;q=0.8"})
    with urllib.request.urlopen(request, timeout=8) as answer:
        return answer.read(3_000_000).decode("utf-8", "replace")

WAKE = re.compile(r"^\s*(?:эй\s*,?\s*)?элиза\s*[,!:—-]?\s*", re.I)
_OPEN = re.compile(r"^(?:открой|запусти|открыть|запустить|включи|вруби)\s+(.+)$", re.I)
_YT_PLAY = re.compile(
    r"^(?:включи|поставь|запусти|найди\s+и\s+включи|вруби)\s+(?:на\s+(?:ютубе|youtube)\s+(.+)|(.+?)\s+на\s+(?:ютубе|youtube))$",
    re.I)
_YT_FIND = re.compile(r"^(?:найди|поищи)\s+(?:на\s+(?:ютубе|youtube)\s+(.+)|(.+?)\s+на\s+(?:ютубе|youtube))$", re.I)

_MEDIA = (
    (re.compile(r"^(?:пауза|поставь\s+на\s+паузу|на\s+паузу|останови\s+(?:видео|музыку|ролик))$", re.I), "пауза"),
    (re.compile(r"^(?:играй|плей|сними\s+с\s+паузы|включи\s+обратно|продолжи\s+(?:видео|музыку|ролик))$", re.I), "играй"),
    (re.compile(r"^(?:следующ(?:ее|ий|ую)(?:\s+(?:видео|трек|песню|ролик))?|переключи\s+(?:трек|песню|видео))$", re.I), "следующее"),
    (re.compile(r"^(?:предыдущ(?:ее|ий|ую)(?:\s+(?:видео|трек|песню|ролик))?|верни\s+прошл\w+\s+(?:трек|песню|видео))$", re.I), "предыдущее"),
)
_VOL_UP = re.compile(r"^(?:сделай\s+)?(?:по)?громче(?:\s+на\s+(\d{1,3}))?$", re.I)
_VOL_DOWN = re.compile(r"^(?:сделай\s+)?(?:по)?тише(?:\s+на\s+(\d{1,3}))?$", re.I)
_VOL_SET = re.compile(r"^(?:громкость|звук)\s+(?:на\s+)?(\d{1,3})\s*%?$", re.I)
_MUTE = re.compile(r"^(?:выключи|убери|отключи)\s+звук$", re.I)
_UNMUTE = re.compile(r"^(?:включи|верни)\s+звук$", re.I)

@dataclass
class Intent:
    kind: str
    arg: str = ""

def parse(text: str) -> Intent | None:
    """Handle short unambiguous commands locally and defer others to the model."""
    said = WAKE.sub("", text or "").strip().rstrip(".!")
    if not said or len(said.split()) > 9 or "\n" in said:
        return None
    for rx, verb in _MEDIA:
        if rx.match(said):
            return Intent("media", verb)
    if m := _VOL_UP.match(said):
        return Intent("volume", "+" + (m.group(1) or "10"))
    if m := _VOL_DOWN.match(said):
        return Intent("volume", "-" + (m.group(1) or "10"))
    if m := _VOL_SET.match(said):
        return Intent("volume", m.group(1))
    if _MUTE.match(said):
        return Intent("volume", "mute")
    if _UNMUTE.match(said):
        return Intent("volume", "unmute")
    if m := _YT_PLAY.match(said):
        return Intent("youtube", (m.group(1) or m.group(2)).strip())
    if m := _YT_FIND.match(said):
        return Intent("youtube_search", (m.group(1) or m.group(2)).strip())
    if m := _OPEN.match(said):
        what = m.group(1).strip()
        if what.lower() in ("звук", "музыку"):
            return None
        return Intent("open", what)
    return None
