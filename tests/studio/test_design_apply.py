"""Verify Irida layout edits in the daemon."""
from __future__ import annotations

import re
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def frame_doc() -> dict:
    t = {"id": "n1", "kind": "text", "name": "Заголовок", "text": "Старый", "x": 10, "y": 10, "w": 300, "h": 60,
         "fills": [{"kind": "solid", "color": "#000000"}]}
    r = {"id": "n2", "kind": "rect", "name": "Плашка", "x": 0, "y": 500, "w": 800, "h": 100,
         "fills": [{"kind": "solid", "color": "accent"}]}
    f = {"id": "f", "kind": "frame", "name": "Слайд", "x": 0, "y": 0, "w": 800, "h": 600,
         "fills": [{"kind": "solid", "color": "#ffffff"}], "children": [t, r]}
    return {"id": "d", "title": "Т", "pages": [{"name": "1", "frames": [f]}], "colors": [["accent", "#7c5cff"]]}


def test_shapes_match_the_desktop_library() -> None:
    from modules.studio.design.apply import SHAPES
    rs = (ROOT / "native/studio/src/design/shapes.rs").read_text(encoding="utf-8")
    rows = {k: (name, d, eo == "true") for k, name, d, eo in
            re.findall(r'\(\s*"(\w+)",\s*"([^"]+)",\s*"([^"]+)",\s*(true|false),?\s*\)', rs)}
    assert rows == SHAPES


def test_ops_change_the_frame_like_the_window() -> None:
    from modules.studio.design.apply import apply, context
    doc = frame_doc()
    ctx = context(doc, doc["pages"][0]["frames"][0], ["Onest"])
    assert ctx["layers"][1][7] == "#7c5cff", "токен раскрыт"
    ops = [{"do": "set", "id": "n1", "text": "Элизиум", "size": 96, "fill": "#7c5cff", "fill2": "#ff7a59"},
           {"do": "add", "id": "new1", "kind": "ellipse", "x": 600, "y": 50, "w": 150, "h": 150, "fill": "#ffd27a",
            "shadow": True},
           {"do": "align", "ids": ["new1"], "how": "middle"},
           {"do": "back", "id": "new1"},
           {"do": "delete", "id": "n2"},
           {"do": "set", "id": "nope", "fill": "#000000"},
           {"do": "bg", "fill": "#101010"},
           {"do": "add", "id": "new2", "kind": "heart", "x": 0, "y": 0, "w": 50, "h": 50}]
    got = apply(doc, ops)
    kids = doc["pages"][0]["frames"][0]["children"]
    assert got["done"] == 7, got
    assert kids[0]["kind"] == "ellipse" and kids[0]["y"] == 225 and kids[0]["effects"]
    title = next(n for n in kids if n["id"] == "n1")
    assert title["text"] == "Элизиум" and title["size"] == 96 and title["fills"][0]["kind"] == "linear"
    assert all(n["id"] != "n2" for n in kids)
    assert doc["pages"][0]["frames"][0]["fills"][0]["color"] == "#101010"
    heart = kids[-1]
    assert heart["kind"] == "path" and heart["vw"] == 100 and heart["path"].startswith("M50 92")


def test_will_design_makes_a_document_and_a_picture() -> None:
    from modules.studio.design.docs import Docs
    from modules.studio.design.plugin import DesignPlugin

    class LLM:
        def chat_json(self, messages, schema, **kw):
            assert "обложк" in messages[1]["content"]
            return {"summary": "Сделала обложку", "ops": [
                {"do": "bg", "fill": "#16121f"},
                {"do": "add", "id": "new1", "kind": "text", "x": 80, "y": 400, "w": 900, "h": 120,
                 "text": "Сумерки над рекой", "size": 96, "fill": "#ffffff"}]}

    with TemporaryDirectory() as raw:
        plug = DesignPlugin.__new__(DesignPlugin)
        plug.home = Path(raw) / "design"
        plug.docs = Docs(plug.home)
        plug.log = SimpleNamespace(info=lambda *a: None, warning=lambda *a: None)
        rendered = []
        with patch("modules.studio.design.plugin.render_png", side_effect=lambda src, out, *, home: rendered.append(out) or True):
            got = plug.compose(LLM(), "Обложка: Сумерки над рекой", "post",
                               "Сделай обложку для моей пьесы «Сумерки над рекой»: тихо, вечер, вода.")
        doc = plug.docs.get(got["id"])
        texts = [n.get("text") for n in doc["pages"][0]["frames"][0]["children"]]
        assert "Сумерки над рекой" in texts and got["summary"] == "Сделала обложку"
        assert got["png"] and rendered and rendered[0].endswith("preview.png")
        assert doc["title"] == "Обложка: Сумерки над рекой"
