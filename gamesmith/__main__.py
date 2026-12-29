"""GameSmith standalone desktop and command line."""
import sys
from pathlib import Path

source = Path(__file__).resolve().parents[1] / "src"
if source.is_dir():
    sys.path.insert(0, str(source))

if __name__ == "__main__":
    from gamesmith.cli import main
    raise SystemExit(main(sys.argv[1:]))
