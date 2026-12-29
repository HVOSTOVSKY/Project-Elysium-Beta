"""Profile-local launcher, independent of the source checkout."""

import json
import os
import sys
from pathlib import Path

for stream in (sys.stdin, sys.stdout, sys.stderr):
    if stream is not None and not stream.isatty() and hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

root = Path(__file__).resolve().parent
if (root / "backups/updates/pending").exists():
    raise SystemExit(f'Incomplete update. Run install.py --recover --home "{root}"')
credentials = root / "secrets.json"
if credentials.is_file():
    if credentials.is_symlink():
        raise SystemExit("Invalid credentials file")
    for name, value in json.loads(credentials.read_text(encoding="utf8")).items():
        if name in {"ELY_API_KEY", "ELY_TELEGRAM_TOKEN", "ELY_DISCORD_TOKEN",
                    "ELY_MATRIX_TOKEN", "ELY_CIVITAI_TOKEN"}:
            os.environ.setdefault(name, value)
os.environ["ELY_HOME"] = str(root)
os.environ["PATH"] = str(root / "bin") + os.pathsep + os.environ.get("PATH", "")
sys.path[:0] = [str(root / "lib"), str(root / "deps"), str(root)]
from ely.cli import main

if __name__ == "__main__":
    if sys.argv[1:2] == ["gamesmith"]:
        if not (root / "plugins/gamesmith/cli.py").is_file():
            raise SystemExit("GameSmith module not installed")
        from plugins.gamesmith.cli import main as games
        raise SystemExit(games(sys.argv[2:]))
    raise SystemExit(main(sys.argv[1:] or ["run"]))
