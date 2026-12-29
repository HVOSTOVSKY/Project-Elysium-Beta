"""Owner-only blind image comparisons from completed sampler runs."""

import json
import re
from hashlib import sha256
from html import escape
from pathlib import Path
from threading import Lock

_lock = Lock()
_CASE = re.compile(r"b[0-9]+-s-?[0-9]+-v[0-9]+")
_VOTES = {"l": "left", "t": "tie", "r": "right"}


def item_tag(item):
    return sha256(item.encode()).hexdigest()[:16]


def _button(label, action):
    return {"text": label, "callback_data": action}


def _runs(menu):
    plugin = menu.plugin("imagegen")
    if not plugin:
        return []
    home = Path(plugin.dir)
    root = home / "ablations"
    if home.is_symlink() or root.is_symlink() or not root.is_dir():
        return []
    found = []
    for folder in root.iterdir():
        if folder.is_symlink() or not folder.is_dir():
            continue
        if any(
            (folder / f).is_symlink()
            for f in (
                "pairs.json",
                "plan.json",
                "votes.json",
                "votes.tmp",
                "results.csv",
            )
        ):
            continue
        pairs = folder / "pairs.json"
        if pairs.is_file():
            found.append(folder)
    return sorted(found, key=lambda p: (p / "pairs.json").stat().st_mtime, reverse=True)


def _load(folder):
    pairs = json.loads((folder / "pairs.json").read_text(encoding="utf8"))
    path = folder / "votes.json"
    votes = json.loads(path.read_text(encoding="utf8")) if path.exists() else {}
    if not isinstance(pairs, list) or not isinstance(votes, dict):
        raise ValueError
    for pair in pairs:
        if (
            not isinstance(pair, dict)
            or not all(_CASE.fullmatch(pair[k]) for k in ("left", "right"))
            or pair["id"] != pair["left"] + "~" + pair["right"]
        ):
            raise ValueError
    return pairs, votes


def _revision(folder, pair):
    files = [folder / (pair[k] + ".png") for k in ("left", "right")]
    if any(path.is_symlink() or not path.is_file() for path in files):
        raise ValueError
    stamps = [path.stat().st_mtime_ns for path in [folder / "pairs.json", *files]]
    return item_tag(str((pair["id"], stamps))), files


def overview(menu, scope):
    if not menu._is_admin(scope):
        raise PermissionError
    t = menu.nav
    lines = [t["blind"], t["blind_help"]]
    rows = []
    for folder in _runs(menu):
        try:
            pairs, votes = _load(folder)
        except (ValueError, OSError, KeyError, TypeError):
            continue
        tag = item_tag(folder.name)
        progress = t["blind_count"].format(
            sum(p["id"] in votes for p in pairs), len(pairs)
        )
        lines.append(f"{escape(folder.name[:42])} · {progress}")
        rows.append(
            [
                _button(folder.name[:42], "act:ab_next:" + tag),
                _button(t["blind_result"], "act:ab_sum:" + tag),
            ]
        )
        if len(rows) == 6:
            break
    if not rows:
        lines.append(t["blind_empty"])
    rows.append([_button(t["draw"], "nav:draw")])
    return "\n".join(lines), rows


def compare(menu, action, value, scope):
    t = menu.nav
    if not menu._is_admin(scope):
        raise PermissionError
    from plugins.imagegen import ablate

    tag, _, detail = value.partition(".")
    folder = next((p for p in _runs(menu) if item_tag(p.name) == tag), None)
    if not folder:
        raise ValueError
    back = [_button(t["blind"], "nav:draw_ablate")]
    summary = [_button(t["blind_result"], "act:ab_sum:" + tag)]
    with _lock:
        pairs, votes = _load(folder)
        if action == "ab_sum":
            lines = [t["blind_wins"]]
            for name, count, share in ablate.tally(folder)[:24]:
                lines.append(f"{share:.0%} · {count} · {escape(str(name)[:60])}")
            if len(lines) == 1:
                lines.append(t["blind_no_votes"])
            return "\n".join(lines), [back]
        pending = [pair for pair in pairs if pair["id"] not in votes]
        if action == "ab_vote":
            stamp, _, pick = detail.partition(".")
            if (
                not pending
                or stamp != _revision(folder, pending[0])[0]
                or pick not in _VOTES
            ):
                raise ValueError
            ablate.vote(folder, pending.pop(0)["id"], _VOTES[pick])
        elif action != "ab_next":
            raise ValueError
    prefix = t["blind_saved"] + " " if action == "ab_vote" else ""
    if not pending:
        return prefix + t["blind_done"], [summary, back]
    stamp, files = _revision(folder, pending[0])
    caption = t["blind_pair"].format(len(pairs) - len(pending) + 1, len(pairs))
    if not menu._is_admin(scope):
        raise PermissionError
    sent = menu.channel.bot.media_group(
        int(scope.partition(":")[2]), files, caption=caption
    )
    if isinstance(sent, list) and len(sent) != 2:
        raise ValueError
    buttons = [
        _button(title, f"act:ab_vote:{tag}.{stamp}.{pick}")
        for title, pick in (("A", "l"), (t["blind_tie"], "t"), ("B", "r"))
    ]
    return prefix + t["blind_question"], [buttons, summary, back]
