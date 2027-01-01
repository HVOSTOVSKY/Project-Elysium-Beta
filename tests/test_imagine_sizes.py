from types import SimpleNamespace

import pytest

from modules.studio.imagegen.choose import plan
from modules.studio.imagegen.plugin import ImagegenPlugin
from modules.studio.imagegen.registry import Entry


@pytest.mark.parametrize("sizes,auto,example", [
    ([[1408, 2496], [1080, 1920]], [768, 1344], [1408, 2496]),
    ([[1080, 1920], [1024, 1024]], [1024, 1024], [1080, 1920]),
    ([[1024, 1024]], [1024, 1024], None),
    ([[1409, 2496]], [768, 1344], None),
    ([], [1024, 1024], None),
])
def test_catalog_matches_draw_plan(sizes, auto, example, monkeypatch):
    e = Entry("/red", "red", "diffusion_models", base="MOSS", sizes=sizes)
    reg = SimpleNamespace(models=lambda: [e], loras=lambda **kw: [], present=lambda: [e], entries=[e])
    p = ImagegenPlugin.__new__(ImagegenPlugin)
    p.registry = reg
    monkeypatch.setattr(p, "_setting", lambda *args: "")
    monkeypatch.setattr(p, "_comfy", lambda: None)
    monkeypatch.setattr(p, "_bundle_store", lambda: None)
    monkeypatch.setattr(p, "_allow_in", lambda scope: True)
    for scope in ("", "guest"):
        monkeypatch.setattr(p, "_guest_scope", lambda data, scope=scope: scope)
        row = p._api_catalog({})["models"][0]
        assert row["auto_size"] == auto == list(plan(reg, "red").size)
        assert row["example_size"] == example
        assert row["sizes"] == sizes
        for manual in (example, [832, 1216]):
            if manual:
                assert list(plan(reg, "red", size=tuple(manual)).size) == manual
