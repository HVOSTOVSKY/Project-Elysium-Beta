"""Control pointer and keyboard input through ydotool on Wayland."""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

Run = Callable[[Sequence[str]], str]

SOCKET = Path(f"/run/user/{os.getuid()}/.ydotool_socket") if hasattr(os, "getuid") else None

LEFT_CLICK = "0xC0"
RIGHT_CLICK = "0xC1"

KEYS = {
    "return": "28:1 28:0", "enter": "28:1 28:0",
    "tab": "15:1 15:0", "esc": "1:1 1:0", "escape": "1:1 1:0",
    "space": "57:1 57:0", "backspace": "14:1 14:0",
    "left": "105:1 105:0", "right": "106:1 106:0",
    "up": "103:1 103:0", "down": "108:1 108:0",

    "a": "30:1 30:0", "s": "31:1 31:0", "c": "46:1 46:0",
    "v": "47:1 47:0", "x": "45:1 45:0", "z": "44:1 44:0",
    "w": "17:1 17:0", "q": "16:1 16:0", "f": "33:1 33:0",
    "y": "21:1 21:0", "n": "49:1 49:0",
}

def _run(args: Sequence[str], timeout: float = 8) -> str:
    env = dict(os.environ)
    env["YDOTOOL_SOCKET"] = str(SOCKET)
    done = subprocess.run(list(args), capture_output=True, text=True,
                          timeout=timeout, check=False, env=env)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "").strip()[:240]
                           or f"{args[0]}: код {done.returncode}")
    return done.stdout

@dataclass
class Touch:

    run: Run = field(default=_run)
    spawn: Callable[[Sequence[str]], None] | None = None

    def ensure(self) -> None:

        if SOCKET is None:
            raise RuntimeError("Для ввода через ydotool требуется Linux")
        if SOCKET.exists():
            return
        try:

            subprocess.run(
                ["systemctl", "--user", "start", "ydotool"],
                capture_output=True, timeout=12, check=False)
        except (OSError, subprocess.SubprocessError):
            pass
        for _ in range(25):
            if SOCKET.exists():
                return
            time.sleep(0.08)
        if SOCKET.exists():
            return
        spawner = self.spawn or _spawn
        spawner(["ydotoold"])
        for _ in range(40):
            if SOCKET.exists():
                return
            time.sleep(0.08)
        raise RuntimeError(
            "ydotoold не поднялся: нет сокета "
            f"{SOCKET}. Запусти systemctl --user start ydotool")

    def cursor(self) -> tuple[int, int]:
        """Read the current cursor position in screen pixels."""
        out = self.run(["xdotool", "getmouselocation", "--shell"])
        x = y = 0
        for line in out.splitlines():
            if line.startswith("X="):
                x = int(line[2:])
            elif line.startswith("Y="):
                y = int(line[2:])
        return x, y

    def move_to(self, x: int, y: int) -> None:
        """Move to the target coordinates relative to the current position."""
        self.ensure()
        cur_x, cur_y = self.cursor()
        dx, dy = int(x) - cur_x, int(y) - cur_y
        if dx or dy:
            self.run(["ydotool", "mousemove", "--", str(dx), str(dy)])

    def click(self, x: int | None = None, y: int | None = None,
              button: str = "left") -> str:
        """Click at screenshot or screen coordinates, defaulting to the cursor."""
        self.ensure()
        if x is not None and y is not None:
            self.move_to(int(x), int(y))
            time.sleep(0.05)
        code = RIGHT_CLICK if button == "right" else LEFT_CLICK
        self.run(["ydotool", "click", code])
        where = f" ({x},{y})" if x is not None and y is not None else ""
        return f"клик{where}"

    def type_text(self, text: str) -> str:
        """Type text using the current keyboard layout."""
        self.ensure()
        if not text:
            return "нечего набирать"

        env = dict(os.environ)
        env["YDOTOOL_SOCKET"] = str(SOCKET)
        done = subprocess.run(
            ["ydotool", "type", "--file", "-"],
            input=text, capture_output=True, text=True,
            timeout=max(8, len(text) // 20 + 5), check=False, env=env)
        if done.returncode != 0:
            raise RuntimeError((done.stderr or done.stdout or "").strip()[:240]
                               or "ydotool type")
        return f"набрала {len(text)} знаков"

    def key(self, chord: str) -> str:
        """Press a key or chord such as Return, Tab, Ctrl+S or Alt+A."""
        self.ensure()
        parts = [p for p in re.split(r"[\s+]+", (chord or "").strip().lower())
                 if p]
        if not parts:
            raise ValueError("пустая клавиша")

        mods = {"ctrl": "29", "control": "29", "alt": "56",
                "shift": "42", "super": "125", "meta": "125", "win": "125"}
        held: list[str] = []
        seq: list[str] = []
        for part in parts:
            if part in mods:
                code = mods[part]
                seq.append(f"{code}:1")
                held.append(code)
                continue
            if part in KEYS:
                seq.extend(KEYS[part].split())
            elif re.fullmatch(r"\d+:[01]", part):
                seq.append(part)
            else:
                raise ValueError(f"не знаю клавишу «{part}»")
        for code in reversed(held):
            seq.append(f"{code}:0")
        self.run(["ydotool", "key", *seq])
        return f"клавиша {chord}"

def _spawn(args: Sequence[str]) -> None:
    subprocess.Popen(list(args), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, env=dict(os.environ))

ACCEPT_LABELS = (
    "подтвердить", "подтверждаю", "принять", "применить", "разрешить",
    "да", "ок", "ok", "yes", "accept", "allow", "connect", "подключить",
    "разрешить доступ", "accept and allow",
)
