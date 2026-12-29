"""Legacy local profiles must resolve consistently before and after a studio job."""

import logging
from types import SimpleNamespace

import pytest

from plugins.models.plugin import ModelsPlugin
from plugins.router.plugin import RouterPlugin


@pytest.mark.parametrize(
    ("requested", "available", "expected", "warn"),
    [
        ("gemma4", ["first", "gemma4gm", "last"], "gemma4gm", False),
        ("dense38", ["first", "inkling2", "last"], "inkling2", False),
        ("gemma4", ["first", "gemma4gm", "gemma4"], "gemma4", False),
        ("gemma4", ["first"], "first", True),
        ("other", ["first"], "first", True),
    ],
)
def test_profile_selection_and_recovery(
    requested, available, expected, warn, tmp_path, caplog
):
    cfg = SimpleNamespace(
        profiles={name: SimpleNamespace(ctx=8192) for name in available},
        router=dict.fromkeys(
            (
                "chat_profile",
                "long_chat_profile",
                "precise_profile",
                "long_precise_profile",
            ),
            requested,
        ),
    )
    router = RouterPlugin()
    with caplog.at_level(logging.WARNING):
        router.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("test.profiles")))
    assert {getattr(router, key) for key in cfg.router} == {expected}
    assert bool(caplog.records) == warn
    models = ModelsPlugin()
    models.current = ""
    models.statefile = tmp_path / "current-model"
    models.profiles = cfg.profiles
    models.cfg = cfg
    assert models.default_profile() == expected
    models.statefile.write_text("first", encoding="utf-8")
    assert models.default_profile() == "first"
    models.current = available[-1]
    assert models.default_profile() == available[-1]
