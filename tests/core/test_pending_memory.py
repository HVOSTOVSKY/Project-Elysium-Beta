"""Only advertise candidate memory when the current speaker can submit it."""

from contextlib import closing

import pytest

from ely.app import App
from ely.kernel import Config


@pytest.mark.parametrize(("lang", "pending"), [
    ("ru", "ждёт подтверждения"),
    ("en", "pending the owner"),
    ("ja", "所有者の承認待ち"),
    ("zh", "等待所有者确认"),
])
def test_pending_memory_guidance(tmp_path, lang, pending):
    cfg = Config.load(tmp_path / "ely.toml")
    cfg.plugins.dirs = []
    cfg.locale = lang
    with closing(App(cfg)) as app:
        for role in ("admin", "moderator", "guest"):
            for tools in ({"remember"}, {"recall"}):
                prompt, _ = app.prompt.build_parts(
                    "tg:23", role, "guest-chat", runtime_tools=tools,
                )
                eligible = role != "admin" and "remember" in tools
                assert (pending in prompt) == eligible
