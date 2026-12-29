"""Model discovery, private credentials and optional preparation for a new profile."""

import getpass
import os
import re
import shutil
from http.client import HTTPException
from pathlib import Path

from ely.connect import models
from ely.providers import ENGINES


def discover():
    from concurrent.futures import ThreadPoolExecutor

    def scan(item):
        name, url = item
        try:
            return [(name, model) for model in models(url, "")][:30]
        except (HTTPException, OSError, ValueError, RuntimeError):
            return []

    local = [
        item for item in ENGINES.items() if item[1].startswith("http://127.0.0.1:")
    ]
    with ThreadPoolExecutor(len(local)) as pool:
        return [row for found in pool.map(scan, local) for row in found]


def identity(a, t, ask, yes):
    a.address = ask(t["address"], a.address)
    a.personality = ask(t["personality"], a.personality)
    if yes(t["models_local"]):
        choices = discover()
        for i, (name, model) in enumerate(choices, 1):
            print(i, name, "·", model)
        if choices:
            value = ask(t["model"] + " #", "")
            if value:
                if not value.isdecimal() or not 1 <= int(value) <= len(choices):
                    raise ValueError("Model number")
                a.inference, a.model = choices[int(value) - 1]
                a.url = ENGINES[a.inference]


def forum_groups(a):
    groups = {}
    for spec in a.telegram_game_group:
        room, _, raw = spec.partition(":")
        players = [value.strip() for value in raw.split(",")]
        if (
            "gm" not in a.modules
            or "telegram_tools" not in a.modules
            or not {"telegram", "miniapp"}.intersection(a.channels)
            or not re.fullmatch(r"-[1-9][0-9]{0,18}", room)
            or room in groups
            or not all(
                re.fullmatch(r"[1-9][0-9]{0,18}", player)
                and player in a.telegram_users for player in players
            )
        ):
            raise ValueError("Telegram forum requires GM, a unique negative group ID and previously allowed players")
        groups[room] = list(dict.fromkeys(players))
    return groups


def finish(a, t, names, ask, csv):
    print(t["extras"])
    a.features = csv(ask(t["features"], ",".join(a.features)))
    if a.features or set(names) & {
        "tts",
        "imagegen",
        "comfyui",
        "imagine",
        "gamesmith",
        "mesh3d",
    }:
        if directory := ask(t["folder"], ""):
            a.search_root.append(Path(directory))
    if "telegram" in names:
        a.telegram_owner = ask(t["owner"], a.telegram_owner)
        if "gm" in names:
            value = ask(t["forum_groups"], " ".join(a.telegram_game_group))
            a.telegram_game_group = value.split()
    needed = [
        "ELY_" + name.upper() + "_TOKEN"
        for name in ("matrix", "telegram", "discord")
        if name in names
    ]
    if a.inference in {"cloud", "hybrid"}:
        needed.append("ELY_API_KEY")
    if "imagegen" in names or "imagine" in names or "qwen" in a.features:
        needed.append("ELY_CIVITAI_TOKEN")
    for key in needed:
        if not os.getenv(key):
            print(t["secrets"])
            value = getpass.getpass(key + " › ").strip()
            if value:
                a.secrets[key] = value

def miniapp(args, labels, ask, yes):
    """Expose the dedicated listener only with explicit consent."""
    if args.quick_tunnel or args.origin:
        return
    if shutil.which("cloudflared") and yes(labels["miniapp_tunnel"]):
        args.quick_tunnel = True
    else:
        args.origin = ask("Mini App · HTTPS", "")
