"""Choose a local sticker catalog from the owner's private menu."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from .sticker_pack import Pack, active_name

_PAGE = 8


def catalogs(root):
    if root.is_symlink() or (root / "active").is_symlink():
        return
    try:
        for path in root.iterdir():
            if path.is_symlink() or not path.is_dir():
                continue
            pack = Pack.load(root, path.name)
            if pack:
                yield path.name, pack
    except OSError:
        return


def available(root):
    return next(catalogs(root), None) is not None


def _revision(current, key, pack):
    content = json.dumps([current, key, pack.name, pack.rows], sort_keys=True)
    return sha256(content.encode()).hexdigest()


def _save(root, key):
    pointer = root / "active"
    if root.is_symlink() or pointer.is_symlink():
        raise ValueError("Invalid pack location")
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=root, delete=False
        ) as stream:
            temp = Path(stream.name)
            stream.write(key + "\n")
        temp.replace(pointer)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def sticker_menu(screen, channel, action, key, version, page):
    root = channel._stickers
    try:
        return _select(screen, channel, root, action, key, version, page)
    finally:
        screen.back()


def _select(screen, channel, root, action, key, version, page):
    with channel._sticker_lock:
        packs = dict(sorted(catalogs(root), key=lambda item: item[0].casefold()))
        active = active_name(root)
        if not packs or channel._owner() != screen.user:
            return screen.labels["stale"]
        if action == "choose_pack":
            if key not in packs or version != _revision(active, key, packs[key]):
                return screen.labels["stale"]
            try:
                _save(root, key)
            except (OSError, ValueError):
                return screen.t["pack_error"]
            active = key
    start = min(page, (len(packs) - 1) // _PAGE * _PAGE)
    for name in list(packs)[start : start + _PAGE]:
        label = ("✓ " if name == active else "") + name
        screen.row(
            screen.link(
                "choose_pack", name, _revision(active, name, packs[name]), start, label
            )
        )
    nav = []
    if start:
        nav.append(
            screen.link(
                "sticker_packs", page=start - _PAGE, label=screen.labels["btn_back"]
            )
        )
    if start + _PAGE < len(packs):
        nav.append(
            screen.link(
                "sticker_packs", page=start + _PAGE, label=screen.labels["btn_more"]
            )
        )
    if nav:
        screen.row(*nav)
    return screen.t["pack_prompt"]
