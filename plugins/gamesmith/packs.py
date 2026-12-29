"""Ordered, reversible data packs in an opt-in game-owned Mods/Elysium directory."""

import hashlib
import io
import json
import re
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from zipfile import BadZipFile, ZipFile

LIMIT = 32 * 1024 * 1024
TYPES = {
    ".json",
    ".csv",
    ".txt",
    ".png",
    ".webp",
    ".jpeg",
    ".jpg",
    ".wav",
    ".ogg",
    ".flac",
    ".ttf",
}
RESERVED = re.compile(r"con|prn|aux|nul|com[1-9]|lpt[1-9]", re.I)


def label(raw):
    if (
        not isinstance(raw, str)
        or not raw.strip()
        or not raw.isprintable()
        or len(raw) > 80
    ):
        raise ValueError("Invalid label")
    return raw.strip()


def files(blob):
    try:
        with ZipFile(io.BytesIO(blob)) as archive:
            members = archive.infolist()
            if len(members) > 512 or sum(entry.file_size for entry in members) > LIMIT:
                raise ValueError("Pack exceeds limits")
            result = {}
            seen = set()
            for entry in members:
                if entry.is_dir():
                    continue
                path = entry.filename
                if (
                    stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.flag_bits & 1
                    or Path(path).suffix.lower() not in TYPES
                    or len(path) > 180
                    or path.casefold() in seen
                ):
                    raise ValueError("Invalid asset type or duplicate path")
                for part in path.split("/"):
                    if (
                        not re.fullmatch(r"[\w -][\w .()-]{0,79}", part)
                        or part.strip(" .") != part
                        or RESERVED.fullmatch(part.partition(".")[0])
                    ):
                        raise ValueError("Invalid asset path")
                seen.add(path.casefold())
                result[path] = archive.read(entry)
            if not result:
                raise ValueError("No compatible assets")
            return result
    except (BadZipFile, NotImplementedError, RuntimeError) as exc:
        raise ValueError("Invalid pack") from exc


def read_pack(raw):
    spec = json.loads(raw) if raw.lstrip().startswith("{") else {"path": raw}
    if (
        not isinstance(spec, dict)
        or not isinstance(spec.get("path"), str)
        or spec.get("target")
    ):
        raise ValueError("Select a data pack without a custom destination")
    path = Path(spec["path"])
    if (
        not path.is_absolute()
        or path.is_symlink()
        or not path.is_file()
        or path.suffix.lower() != ".zip"
    ):
        raise ValueError("Select a local ZIP file")
    with path.open("rb") as stream:
        blob = stream.read(LIMIT + 1)
    if len(blob) > LIMIT:
        raise ValueError("Pack exceeds limits")
    assets = files(blob)
    digest = hashlib.sha256(blob).hexdigest()
    plan = {
        "ok": True,
        "kind": "assets",
        "name": label(spec.get("name") or path.stem),
        "count": len(assets),
        "dests": ["Mods/Elysium/" + p for p in assets],
        "path": str(path),
        "sha256": digest,
        "label": "Game assets",
        "target": "",
    }
    return spec, plan, blob


def state(db, key):
    row = db.execute("SELECT setup FROM packs WHERE game=?", (key,)).fetchone()
    return (
        json.loads(row[0])
        if row
        else {"mods": [], "profiles": {}, "active": "", "deployed": {}}
    )


def summary(data):
    mods = data["mods"]
    return {
        "profiles": {"active": data["active"], "list": sorted(data["profiles"])},
        "mods": [
            {
                **m,
                "files": len(m["paths"]),
                "conflicts": sum(
                    bool(set(m["paths"]) & set(other["paths"]))
                    for other in mods
                    if m != other
                ),
            }
            for m in mods
        ],
    }


def contents(db, data):
    selected = {}
    total = 0
    for mod in data["mods"]:
        if not mod["enabled"]:
            continue
        blob = db.execute(
            "SELECT body FROM assets WHERE digest=?", (mod["id"],)
        ).fetchone()[0]
        if hashlib.sha256(blob).hexdigest() != mod["id"]:
            raise ValueError("Pack changed")
        for path, body in files(blob).items():
            total += len(body)
            if total > LIMIT * 4:
                raise ValueError("Combined packs exceed limit")
            selected[path.casefold()] = (path, body)
    return dict(selected.values())


def verify(dest, previous):
    if dest.is_symlink() or (dest.exists() and not dest.is_dir()):
        raise ValueError("Invalid pack directory")
    if not previous:
        if dest.exists():
            raise ValueError("Unmanaged directory")
        return
    expected = {str(parent) for item in previous for parent in Path(item).parents}
    found = {}
    for path in dest.rglob("*"):
        name = str(path.relative_to(dest))
        if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            raise ValueError("Redirected pack path")
        if path.is_dir() and name in expected:
            continue
        if not path.is_file() or path.stat().st_size > LIMIT:
            raise ValueError("Unmanaged files")
        found[path.relative_to(dest).as_posix()] = hashlib.sha256(
            path.read_bytes()
        ).hexdigest()
    if previous != found:
        raise ValueError("Game assets were edited outside GameSmith")


@contextmanager
def activate(folder, previous, desired):
    mods = folder / "Mods"
    dest = mods / "Elysium"
    if (
        mods.resolve() != folder.resolve() / "Mods"
        or dest.resolve() != folder.resolve() / "Mods" / "Elysium"
    ):
        raise ValueError("Redirected game directory")
    mods.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=mods) as tmp:
        stage = Path(tmp) / "new"
        old = Path(tmp) / "previous"
        stage.mkdir()
        for path, body in desired.items():
            output = stage / path
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as stream:
                stream.write(body)
        verify(dest, previous)
        if previous:
            dest.rename(old)
        installed = False
        try:
            if desired:
                stage.rename(dest)
                installed = True
            yield
        except BaseException:
            if installed:
                dest.rename(stage)
            if previous:
                old.rename(dest)
            raise


def update(db, key, folder, op, arg):
    data = state(db, key)
    mods = data["mods"]
    data["active"] = ""
    if op == "mod_install":
        spec, plan, blob = read_pack(arg)
        uid = plan["sha256"]
        if len(mods) >= 64 or any(m["id"] == uid for m in mods):
            raise ValueError("Duplicate or excessive pack")
        db.execute("INSERT OR IGNORE INTO assets VALUES(?,?)", (uid, blob))
        mods.append(
            {
                "id": uid,
                "name": plan["name"],
                "enabled": spec.get("enable") is True,
                "paths": [p.casefold() for p in plan["dests"]],
            }
        )
    elif op in ("profile_save", "profile_apply"):
        arg = label(arg)
        data["active"] = arg
        profiles = data["profiles"]
        if op == "profile_save":
            profiles[arg] = [[m["id"], m["enabled"]] for m in mods]
        else:
            if arg not in profiles:
                raise ValueError("Unknown profile")
            remaining = {m["id"]: m for m in mods}
            data["mods"] = [
                {**remaining.pop(i), "enabled": on} for i, on in profiles[arg]
            ]
            data["mods"].extend({**m, "enabled": False} for m in remaining.values())
    elif op in ("mod_on", "mod_off", "mod_up", "mod_down"):
        i = next((i for i, m in enumerate(mods) if m["id"] == arg), None)
        if i is None:
            raise ValueError("Unknown pack")
        if op in ("mod_on", "mod_off"):
            mods[i]["enabled"] = op == "mod_on"
        else:
            j = i + (1 if op == "mod_down" else -1)
            if 0 <= j < len(mods):
                mods[i], mods[j] = mods[j], mods[i]
    else:
        raise ValueError("Unsupported operation")
    desired = contents(db, data)
    previous = data["deployed"]
    data["deployed"] = {p: hashlib.sha256(b).hexdigest() for p, b in desired.items()}
    with activate(folder, previous, desired):
        db.execute("INSERT OR REPLACE INTO packs VALUES(?,?)", (key, json.dumps(data)))
        db.commit()
