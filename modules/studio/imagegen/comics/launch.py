"""Open the editor using the current workstation profile."""
import os
import sys
from pathlib import Path

PROFILE = Path(__file__).resolve().parents[3]
if __name__ == "__main__":
    if not os.environ.get("ELY_HOME") or Path(os.environ["ELY_HOME"]).resolve() != PROFILE:
        raise SystemExit("Open Imagine Comics from the installed workstation.")
    sys.path[:0] = [str(PROFILE / name) for name in ("lib", "deps", "plugins")]


def main():
    from imagegen.comics.editor import Editor
    from PySide6.QtWidgets import QApplication
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Imagine Comics")
    app.setStyle("Fusion")
    root = PROFILE / "comics"
    win = Editor(root)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
