"""Preview completed recordings for one Telegram chat and migrate a selected track."""

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ely.core.file_lock import acquire

TRACK = re.compile(r"ace[0-9a-f]{20}")


def plain(path):
    if path.is_symlink() or not path.is_file() or path.resolve() != path:
        raise ValueError("Expected a regular file in the selected profile")
    return path


def read(path):
    if plain(path).stat().st_size > 8_000_000:
        raise ValueError("Recording metadata is too large")
    return path.read_bytes()


def convert(raw, track, chat):
    job = json.loads(raw.decode("utf-8"))
    if not (
        isinstance(job, dict)
        and job.get("id") == track
        and job.get("scope") == "tg:" + chat
        and job.get("status") == "complete"
        and job.get("operation") != "upload"
        and job.get("music", True)
        and job.get("stem_status") not in ("queued", "running")
        and job.get("midi_status") not in ("queued", "running")
        and isinstance(job.get("file"), str)
        and Path(job["file"]).name == track + ".flac"
    ):
        raise ValueError("Expected a completed track belonging to this private chat")
    job["scope"] = "telegram:" + chat
    return json.dumps(job, ensure_ascii=False, indent=2, allow_nan=False).encode()


def candidate(path, chat):
    raw = read(path)
    updated = convert(raw, path.stem, chat)
    master = plain(path.with_suffix(".flac"))
    preview = plain(path.with_suffix(".mp3"))
    if Path(json.loads(raw)["file"]) != master:
        raise ValueError("The master must be in this profile at its recorded path")
    if not master.stat().st_size or not 0 < preview.stat().st_size <= 30_000_000:
        raise ValueError("Missing master or unplayable preview")
    return raw, updated


def replace(path, expected, updated):
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            staged = Path(stream.name)
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        if read(path) != expected:
            raise ValueError(
                "Metadata changed. Keep the current file and review the backup"
            )
        staged.replace(path)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def transfer(path, chat, restore):
    backup = path.with_suffix(".before-telegram")
    if restore:
        backup_bytes = read(backup)
        replace(path, convert(backup_bytes, path.stem, chat), backup_bytes)
    else:
        original, updated = candidate(path, chat)
        if backup.exists():
            if read(backup) != original:
                raise ValueError("A different backup already exists")
        else:
            fd = os.open(
                backup,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                0o600,
            )
            with os.fdopen(fd, "wb") as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
        replace(path, original, updated)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--chat-id", required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", metavar="TRACK")
    mode.add_argument("--restore", metavar="TRACK")
    args = parser.parse_args()
    chat = args.chat_id
    if not re.fullmatch("[1-9][0-9]{0,18}", chat):
        parser.error("A positive private Telegram ID is required")
    try:
        root = args.profile.resolve(strict=True)
        folder = root / "music" / "generations"
        if folder.resolve(strict=True) != folder or not folder.is_dir():
            raise ValueError("Expected an unlinked music/generations directory")
        if args.apply is None and args.restore is None:
            for path in sorted(folder.glob("ace*.json")):
                if not TRACK.fullmatch(path.stem):
                    continue
                try:
                    candidate(path, chat)
                except (ValueError, OSError, RecursionError):
                    continue
                print(path.stem)
            return
        track = args.apply if args.apply is not None else args.restore
        if not TRACK.fullmatch(track):
            raise ValueError("Invalid track ID")
        lock = root / "clients.lock"
        if lock.is_symlink() or (lock.exists() and not lock.is_file()):
            raise ValueError("Invalid profile lock")
        with lock.open("a") as stream:
            acquire(stream)
            transfer(folder / (track + ".json"), chat, args.restore is not None)
        print("Restored" if args.restore is not None else "Transferred", track)
    except (ValueError, OSError, RecursionError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
