"""Record the origin and installation time of a staged application."""

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


def git(source, *args):
    if not (source / ".git").exists():
        return ""
    try:
        return subprocess.check_output(
            ["git", "-C", str(source), *args],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def stamp(source: Path, target: Path, commit="", ref=""):
    revision = os.environ.get("ELY_SOURCE_REVISION", "")
    if (
        not commit
        and not (source / ".git").exists()
        and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision)
    ):
        commit = revision
    receipt = {
        "commit": commit[:12] or git(source, "rev-parse", "--short=12", "HEAD"),
        "branch": ref or git(source, "branch", "--show-current"),
        "dirty": not commit
        and bool(git(source, "status", "--porcelain", "--untracked-files=no")),
        "installed": time.strftime("%d.%m.%Y %H:%M:%S"),
    }
    with (target / "BUILD.json").open("x", encoding="utf-8") as output:
        json.dump(receipt, output, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    stamp(Path(sys.argv[1]), Path(sys.argv[2]))
