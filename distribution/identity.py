"""Install Eliza's editable profile defaults without replacing user files."""

import errno
import os
import shutil
from pathlib import Path

from ely.i18n import LANGUAGES

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "resources/eliza"


def prepare(stage: Path, locale: str) -> None:
    if locale not in LANGUAGES:
        raise ValueError("Unsupported profile language")
    source = ROOT if locale == "en" else ASSETS / locale
    shutil.copyfile(source / "SOUL.md", stage / "SOUL.md")
    (stage / "avatar").mkdir()
    for name in ("LICENSE", "eliza.vrm"):
        shutil.copyfile(ASSETS / "avatar" / name, stage / "avatar" / name)


def fill_missing(home: Path, stage: Path) -> None:
    """Publish only missing defaults from a verified update on the same volume."""

    def add(name: str) -> None:
        try:
            os.link(stage / name, home / name)
        except FileExistsError:
            return
        except OSError as error:
            if error.errno not in (
                errno.EPERM,
                errno.ENOSYS,
                errno.ENOTSUP,
                errno.EXDEV,
            ):
                raise
            try:
                with (
                    (home / name).open("xb") as target,
                    (stage / name).open("rb") as source,
                ):
                    shutil.copyfileobj(source, target)
            except FileExistsError:
                return

    add("SOUL.md")
    folder = home / "avatar"
    if folder.is_symlink() or folder.resolve() != home.resolve() / "avatar":
        return
    if folder.exists() and not folder.is_dir():
        return
    if os.path.lexists(folder / "eliza.vrm"):
        return
    folder.mkdir(exist_ok=True)
    add("avatar/LICENSE")
    add("avatar/eliza.vrm")
