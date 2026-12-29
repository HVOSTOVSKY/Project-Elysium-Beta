"""Prepare one morning health summary."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from ely.core.studio_store import atomic_write

TESTS_TIMEOUT = 3600
_STAMP = re.compile(r"^(\d\d)-(\d\d) (\d\d):(\d\d):(\d\d) ")
_HOOK = re.compile(r"хук (\S+) упал на событии (\S+)")
_REVIVED = re.compile(r"сторож поднял модель|llama-server упал")

def _stamp(line: str, now: time.struct_time) -> float | None:

    m = _STAMP.match(line)
    if not m:
        return None
    month, day, hh, mm, ss = (int(x) for x in m.groups())
    year = now.tm_year
    stamp = time.mktime((year, month, day, hh, mm, ss, 0, 0, -1))
    if stamp > time.mktime(now) + 86400:
        stamp = time.mktime((year - 1, month, day, hh, mm, ss, 0, 0, -1))
    return stamp

def recent_lines(path: Path, since: float, tail: int = 64 * 1024 * 1024) -> list[str]:
    """Read recent log entries from the tail of Eliza's log."""
    if not path.exists():
        return []
    with path.open("rb") as handle:
        handle.seek(max(0, path.stat().st_size - tail))
        text = handle.read().decode("utf-8", "replace")
    now = time.localtime()
    out = []
    for line in text.splitlines():
        stamp = _stamp(line, now)
        if stamp is not None and stamp >= since:
            out.append(line)
    return out

def hook_failures(lines: list[str]) -> Counter:
    """Extract plugin and event identifiers from hook failures."""
    out: Counter = Counter()
    for line in lines:
        m = _HOOK.search(line)
        if m:
            out[f"{m.group(1)} на {m.group(2)}"] += 1
    return out

def model_troubles(lines: list[str]) -> int:
    return sum(1 for line in lines if _REVIVED.search(line))

def run_tests(code: Path, timeout: float = TESTS_TIMEOUT) -> dict:
    """Check the actual installed tree and run core smoke tests in a fresh home."""
    import ely

    began = time.time()
    script = Path(__file__).with_name("installed.py")
    lib = Path(ely.__file__).resolve().parents[1]
    try:
        with TemporaryDirectory() as temp:
            done = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(script), str(lib),
                 str(code.resolve() / "plugins")],
                cwd=temp, capture_output=True, encoding="utf8", timeout=timeout, check=True,
            )
            report = json.loads(done.stdout)
        line = (f"Установка · модулей {report['modules']}, скриптов {report['scripts']}, "
                f"навыков {report['skills']}")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        line = f"Проверка установки · {type(error).__name__}"
        report = {"failed": [line]}
    report.update(at=round(began), ok=not report["failed"], line=line,
                  minutes=round((time.time()-began)/60, 1), suite="installed")
    save(code / "health/nightly.json", report)
    return dict(report, failed=report["failed"][:8])


def changes(repo: Path, hours: int = 24) -> list[str]:
    """Collect commit subjects from the past day."""
    if not (repo / ".git").exists():
        return []
    try:
        done = subprocess.run(["git", "-C", str(repo), "log",
                               f"--since={hours} hours ago", "--format=%s"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return []
    return [ln.strip() for ln in done.stdout.splitlines() if ln.strip()]

def build(tests: dict | None, review: str, hooks: Counter, revived: int,
          resources: dict, commits: list[str], day: str) -> str:
    """Keep quiet days brief and expand the summary when problems arise."""
    lines = [f"🩺 Утро системы, {day}"]
    if tests is None:
        lines.append("🧪 Тесты ночью не гонялись (модель была занята).")
    elif tests.get("suite") == "installed" and tests.get("ok"):
        lines.append("🧪 " + tests["line"] + " · проверено")
    elif tests.get("ok"):
        lines.append(f"🧪 Тесты зелёные — {tests.get('line', '')}"
                     f" ({tests.get('minutes', '?')} мин)")
    else:
        failures = tests.get("failed") or [tests.get("line", "?")]
        if len(failures) > 3 or sum(map(len, failures)) > 160:
            lines.append(f"🧪 Не прошли проверку · {len(failures)}")
            lines.extend("  • " + failure for failure in failures)
        else:
            lines.append("🧪 Тесты упали: " + "; ".join(failures))
    if hooks:
        lines.append("⚠️ Падали хуки: " + ", ".join(
            f"{k} ×{n}" for k, n in hooks.most_common(4)))
    if revived:
        lines.append(f"🔁 Модель падала или поднималась сторожем: {revived}×")
    if review.strip():
        journal = review.strip()
        if len(journal) > 6500:
            journal = journal[:6500].rpartition("\n")[0] + "\n… Полный список в журнале."
        lines.append("📜 " + journal)
    else:
        lines.append("📜 В журнале нового нет.")
    res = []
    if resources.get("ram_free") is not None:
        res.append(f"память свободна {resources['ram_free'] / 1024:.1f} ГБ")
    for key, title in (("disk_home", "диск /home"), ("disk_root", "диск /")):
        if resources.get(key) is not None:
            res.append(f"{title} занят на {resources[key]:.0f}%")
    if res:
        lines.append("💾 " + ", ".join(res))
    if commits:
        lines.append(f"🛠 За сутки правок: {len(commits)}. Последние:")
        lines += [f"  • {c[:110]}" for c in commits[:5]]
    return "\n".join(lines)

def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}

def save(path: Path, data: dict) -> None:
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=1))
