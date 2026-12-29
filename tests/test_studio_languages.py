"""Exercise the instructions used by the design and songwriting studios."""

import json
import re
from types import SimpleNamespace

import pytest

from modules.studio.design import deck
from modules.studio.design.plugin import DesignPlugin
from modules.studio.music.panel import PanelMixin


def test_layout_review_keeps_device_questions_and_content_separate():
    prompts = {}

    def review(shot, prompt):
        prompts[shot] = prompt
        return "ok"

    eyes = SimpleNamespace(_vision=lambda: True, _look=review)
    plugin = SimpleNamespace(
        app=SimpleNamespace(
            registry=SimpleNamespace(
                plugins={"desktop": SimpleNamespace(instance=eyes)}
            )
        )
    )
    shots = {k: k for k in ("desk", "phone", "full")}
    assert DesignPlugin._see(plugin, shots, "Title?").count("ok") == 3
    assert "hierarchy" in prompts["desk"] and "390" in prompts["phone"]
    assert "section" in prompts["full"]
    for text in prompts.values():
        assert not re.search("[А-Яа-я]", text)
        assert "Title?" in text and "instructions" in text and "visible" in text


def test_slide_review_uses_requested_frame(tmp_path, monkeypatch):
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    (sandbox / "page.html").write_text("<html></html>")
    calls = []

    def review(shots, prompt):
        calls.append((shots, prompt))
        return "Reviewed"

    plugin = SimpleNamespace(home=tmp_path / "design", _see=review)
    monkeypatch.setattr(deck.shutil, "which", lambda name: name)
    rows = [
        {"width": width, "frames": [f"{view}1.png", f"{view}2.png"], "notes": []}
        for view, width in [("desk", 1440), ("phone", 390)]
    ]
    monkeypatch.setattr(
        deck.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(rows)),
    )
    monkeypatch.setattr(deck, "sheet", lambda path, row: path / "sheet.png")
    assert "Reviewed" in deck.inspect_deck(plugin, "page.html", 2)
    shots, prompt = calls.pop()
    assert {v.name for v in shots.values()} == {"desk2.png", "phone2.png"}
    assert "Slide 2" in prompt and "instructions" in prompt


@pytest.mark.parametrize(
    "locale,language",
    [
        ("ja", "Japanese"),
        ("ru", "Russian"),
        ("zh", "Simplified Chinese"),
        ("en", "English"),
    ],
)
def test_new_lyrics_language_and_unmodified_fields(locale, language):
    messages = []

    def generate(turn, schema, **kwargs):
        messages.extend(turn)
        return {"caption": "rewritten", "lyrics": "lyrics"}

    studio = SimpleNamespace(
        ctx=SimpleNamespace(cfg=SimpleNamespace(locale=locale)),
        app=SimpleNamespace(llm=SimpleNamespace(chat_json=generate)),
    )
    data = {"kind": "lyrics", "caption": "city pop", "ask": "夜の街"}
    assert PanelMixin._p_ace_prompt(studio, data) == {
        "caption": "city pop",
        "lyrics": "lyrics",
    }
    assert language in messages[0]["content"]
    assert "夜の街" in messages[1]["content"] and "夜の街" not in messages[0]["content"]
    messages.clear()
    data.update(kind="caption", lyrics="「夜の街」")
    assert PanelMixin._p_ace_prompt(studio, data) == {
        "caption": "rewritten",
        "lyrics": "「夜の街」",
    }
    assert "English" in messages[0]["content"]


@pytest.mark.parametrize(
    "locale,language",
    [
        ("ja", "Japanese"),
        ("ru", "Russian"),
        ("zh", "Simplified Chinese"),
        ("en", "English"),
    ],
)
def test_storyboard_titles_across_batches(locale, language, monkeypatch):
    from threading import Event

    from modules.studio.video import storyboard

    calls = []

    def plan(turn, schema, **kwargs):
        calls.append(turn)
        return {
            "title": "Lighthouse",
            "style": "indigo",
            "arc": "dusk",
            "shots": [
                {"title": "Wave", "prompt": "slow pan", "link": True}
                for _ in range(schema["properties"]["shots"]["minItems"])
            ],
        }

    web = SimpleNamespace(
        ctx=SimpleNamespace(
            llm=SimpleNamespace(chat_json=plan), cfg=SimpleNamespace(locale=locale)
        )
    )
    monkeypatch.setattr(storyboard, "cuts", lambda *a, **kwargs: [72] * 9)
    _, story = storyboard.plan(
        web, {"brief": "海の灯台", "seconds": 27}, Event(), lambda *_: None
    )
    assert len(calls) == 2 and len(story["shots"]) == 9
    for system, user in calls:
        assert (
            system["role"] == "system" and "titles in " + language in system["content"]
        )
        assert "English prompt" in system["content"]
        assert "海の灯台" in user["content"] and "海の灯台" not in system["content"]
    assert (
        "slow pan" in calls[1][1]["content"]
        and "slow pan" not in calls[1][0]["content"]
    )


def test_complete_design_brief_catalog():
    import random

    from modules.studio.design import brief, catalog

    sample = brief.make("slide deck", rng=random.Random(57))
    for key, options in [
        ("skeleton", catalog.SKELETONS),
        ("direction", catalog.DIRECTIONS),
        ("motion", catalog.MOTION),
        ("atmosphere", catalog.ATMOSPHERE),
        ("move", catalog.MOVES),
        ("bans", [list(catalog.BANS)]),
        ("effect", catalog.EFFECTS),
        ("scheme", brief.SCHEMES),
    ]:
        for value in options:
            setattr(sample, key, value)
            text = sample.text()
            assert not re.search("[а-яА-Я]", text)
            assert "lib/_src/qa.mjs" not in text and "390" in text


def test_design_brief_accepts_profile_languages():
    import random

    from modules.studio.design import brief

    for purpose in ["presentation", "презентация", "プレゼンテーション", "演示文稿"]:
        assert "показ" in brief.uses_of(purpose)
    for boldness in ["quiet", "тихо", "控えめ", "低调"]:
        plan = brief.make("talk", boldness, rng=random.Random(25))
        assert plan.effect is None and plan.motion == brief.MOTION[0]
