"""The Slint process exchanges line-delimited JSON over private pipes."""

import json
import subprocess
import sys
from pathlib import Path


def binary(root):
    return (
        Path(root)
        / "bin"
        / ("ely-desktop.exe" if sys.platform == "win32" else "ely-desktop")
    )


def run(conversations):
    with subprocess.Popen(
        [str(binary(conversations.app.cfg.paths.home))],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf8",
    ) as child:
        try:
            print(json.dumps(conversations.ui), file=child.stdin, flush=True)
            for row in child.stdout:
                try:
                    answer = conversations.reply(
                        "default", json.loads(row)["text"], local=True
                    )
                except (RuntimeError, ValueError, OSError):
                    answer = conversations.ui["error"]
                print(json.dumps(answer), file=child.stdin, flush=True)
        finally:
            child.stdin.close()
            if child.poll() is None:
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.terminate()
        return child.wait()
