"""Use the installed profile locale for player-facing journal text."""

import os

from ely.i18n import tr


def journal(key, **values):
    return tr(os.environ.get("GAMESMITH_LOCALE") or "ru", "game_journal." + key, **values)
