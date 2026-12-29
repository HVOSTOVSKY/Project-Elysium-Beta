"""Enable Russian proofreading exclusively for Russian conversations."""

from pathlib import Path

from ely.i18n import RUSSIAN_CHECKS
from ely.kernel import Plugin, hook


class Verify(Plugin):
    def setup(self, ctx):
        self.ru = ctx.cfg.locale == "ru" and all(
            Path(__file__).with_name(name).is_file() for name in RUSSIAN_CHECKS
        )

    @hook("turn.finishing", priority=30)
    def check_locale(self, event):
        if not self.ru:
            return
        from .rus_lint import lint, repair

        text = event.get("text", "")
        event.data["text"] = repair(text)
        event.data["language_issues"] = lint(text)
