"""Check the public GM from an isolated installation and restart between commands."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def verify(work):
    profile = work / "RPG 日本語"
    env = dict(os.environ, ELY_HOME=str(profile), PYTHONUTF8="1")
    env.pop("PYTHONPATH", None)

    def run(*args):
        return subprocess.check_output(
            [sys.executable, *args],
            cwd=work,
            env=env,
            timeout=90,
            text=True,
            encoding="utf8",
        )

    run(
        ROOT / "install.py",
        "--home",
        profile,
        "--modules",
        "gm",
        "--inference",
        "ollama",
        "--model",
        "local",
        "--locale",
        "ru",
        "--yes",
    )

    def play(command):
        return run("-I", profile / "run.py", "ask", "/gm " + command)

    def read():
        with closing(sqlite3.connect(profile / "ely.db")) as db:
            row = db.execute(
                "SELECT revision,world FROM gm_campaign WHERE campaign='pier'"
            ).fetchone()
        if not row:
            raise ValueError("Missing campaign")
        return row[0], json.loads(row[1])

    play("new pier | Порт | Поиск лоцмана | Юна | Детектив")
    actions = [
        "date 2024-02-28",
        "deposit 10",
        "meet Мира|Найти ключ",
        "recipe Маяк|ration;bandage|45",
        "deadline 45|Прилив",
        "craft Маяк",
        "wait 00:00",
        "injury arm|2",
        "hospital",
        "encounter Guard|10|11|d4",
        "retreat",
    ]
    for i, cmd in enumerate(actions, 1):
        answer = play("do pier " + cmd)
        revision, s = read()
        if revision != i or s["turn"] != i or s["history"][-1]["action"] != cmd:
            raise ValueError(f"Lost or duplicated turn {i}")
        if cmd == "craft Маяк" and (
            "Прилив" not in answer or s["bag"].get("Маяк") != 1
        ):
            raise ValueError("Timer or recipe failed")
        if cmd == "wait 00:00" and (
            "Прилив" in answer
            or "29.02.2024" not in answer
            or (s["hour"], s["minute"]) != (24, 0)
        ):
            raise ValueError("Calendar or repeated timer")
    if s.get("initiative") or s["bleed"] or not s["debt"] or s["hp"] != s["max_hp"]:
        raise ValueError("Combat, medical or payment state did not persist")
    play("do pier withdraw 1000")
    if read() != (revision, s):
        raise ValueError("Rejected withdrawal modified campaign")
    play("undo pier 7")
    if read() != (revision, s):
        raise ValueError("Invalid restore changed campaign")
    play("undo pier 2")
    turn, checkpoint = read()
    if (
        turn != revision + 1
        or checkpoint.get("enemies")
        or checkpoint["history"][-1]["action"] != "hospital"
    ):
        raise ValueError("Multi-turn restore lost the wrong branch")
    play("do pier store Маяк")
    play("do pier retrieve Маяк")
    final, branch = read()
    if final != turn + 2 or branch["bag"].get("Маяк") != 1 or branch.get("initiative"):
        raise ValueError("Location storage or new branch failed")
    play("do pier message Мира|Где ты?")
    play("do pier wait 14m")
    before, queued = read()
    if before != final + 2 or len(queued.get("inbox", [])) != 1:
        raise ValueError("Reply arrived early or outgoing message lost")
    play("do pier wait 1m")
    final, delivered = read()
    transcript = play("mail pier")
    if (
        len(delivered["inbox"]) != 2
        or "← Мира" not in transcript
        or "→ Мира" not in transcript
        or read() != (final, delivered)
    ):
        raise ValueError("Lost, duplicated or mutated correspondence")
    encounter = "encounter Watch|100|10|d2"
    if "Раунд 1 · Юна" not in play("do pier " + encounter):
        raise ValueError("Missing first turn")
    if "Раунд 1 · Watch" not in play("do pier attack Watch"):
        raise ValueError("Opponent was not given a turn")
    _, after_attack = read()
    if "Раунд 2 · Юна" not in play("do pier counter"):
        raise ValueError("Combat did not return to the first seat")
    if "Раунд 1 · Watch" not in play("undo pier"):
        raise ValueError("Rewind lost round or current combatant")
    _, restored = read()
    if (
        restored["hp"] != after_attack["hp"]
        or restored["enemies"] != after_attack["enemies"]
    ):
        raise ValueError("Rewind did not restore both sides")
    play("do pier counter")
    play("do pier retreat")
    _, stopped = read()
    if stopped["initiative"] or stopped["turn_order"] or stopped["round_no"]:
        raise ValueError("Retreat kept combat state")
    play("do pier " + encounter)
    final, resumed = read()
    if resumed["round_no"] != 1 or resumed["enemies"] != after_attack["enemies"]:
        raise ValueError("Encounter did not preserve opponent health")
    print(
        "Campaign OK",
        final,
        "revisions, restarts, rejected withdrawal, rewind, branch, NPC mail and resumed combat",
    )


if __name__ == "__main__":
    with TemporaryDirectory() as work:
        verify(Path(work))
