"""Exercise the installed prompt pipeline without loading a diffusion model."""

import json
import re
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.i18n import response_language
from modules.studio.imagegen import glossary, prompting
from modules.studio.imagegen.check import check_prompt
from modules.studio.imagegen.registry import Entry

CAPTIONS = [
    ("ru", "Вывеска «Вокзал»", "Вокзал"),
    ("ja", "看板に「駅前」と書いて", "駅前"),
    ("zh", "路牌上写着“车站”", "车站"),
    ("en", 'A sign that reads "Station"', "Station"),
]


@pytest.fixture
def studio(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "comfyui imagegen")
    cfg.locale = "ja"
    with closing(App(cfg)) as app:
        image = app.registry.plugins["imagegen"].instance
        assert image is not None
        assert Path(sys.modules[type(image).__module__].__file__).is_relative_to(
            tmp_path
        )
        checkpoint = tmp_path / "Postcard.safetensors"
        checkpoint.touch()
        image.registry.entries = [
            Entry(
                str(checkpoint),
                "Postcard",
                "checkpoints",
                title="Postcard",
                base="Krea 2",
                cfg=1,
                model_id=7,
            )
        ]
        yield image, app.registry.plugins["comfyui"].instance, app


@pytest.mark.parametrize("code,request_text,label", CAPTIONS)
def test_lettering_and_caption_instructions(
    code, request_text, label, studio, monkeypatch
):
    image, _, app = studio
    messages = []

    def reply(sent, **kw):
        messages.extend(sent)
        return SimpleNamespace(
            content=json.dumps(
                {
                    "framing": "full_view",
                    "camera": "eye level",
                    "subject": "a {{SIGN}} reading {{TEXT_1}}",
                    "negative": "blur",
                }
            )
        )

    monkeypatch.setattr(app.llm, "chat", reply)
    image.image_prompting(request_text, model="Postcard")
    prompt, negative = image.prepared_prompt()
    assert "signboard" in prompt and "distant wide view" in prompt
    assert prompt.count(f'"{label}"') == 1 and "{{" not in prompt
    assert not negative
    assert len(messages) == 2
    assert not re.search(r"[а-яА-Яぁ-ヿ一-龯]", messages[0]["content"])
    assert label in messages[1]["content"]


@pytest.mark.parametrize(
    "text,label",
    [
        ("看板に「出口」と書く", "出口"),
        ("「星空」と書かれた看板", "星空"),
        ("写有「春天」的海报", "春天"),
        ("写着“书店”的招牌", "书店"),
        ("標識『8K, 大阪』", "8K, 大阪"),
        ("sign saying “London”", "London"),
        ("текст «Москва»", "Москва"),
    ],
)
def test_literal_typography(text, label):
    assert glossary.quoted_text(text) == [label]
    checked = check_prompt("a poster", asked=text)
    assert f'"{label}"' in checked.prompt and not checked.needs_translation


@pytest.mark.parametrize(
    "text", ["「星空」を描いて", "一只猫", "街の風景", "ねこ", "Лиса"]
)
def test_untranslated_description(text):
    assert check_prompt(text).needs_translation


@pytest.mark.parametrize("style", prompting.STYLES)
@pytest.mark.parametrize("base", ["Krea 2", "Anima", "MOSS Image", "SDXL 1.0"])
def test_rules_are_english(style, base):
    assert not re.search("[А-Яа-я]", prompting.rules_for(style, base))


def test_translation_preserves_lettering(studio, monkeypatch):
    image, _, app = studio
    calls = []

    def reply(messages, **kw):
        calls.append(messages)
        return SimpleNamespace(content="a sign reading {{TEXT_1}}")

    monkeypatch.setattr(app.llm, "chat", reply)
    prompt, _, _ = image.vet("海辺の看板「8K, 東京」")
    assert prompt == 'a sign reading "8K, 東京"'
    assert len(calls) == 1 and "English" in calls[0][0]["content"]
    assert "{{TEXT_1}}" in calls[0][1]["content"]
    assert not check_prompt(prompt).needs_translation
    assert image.vet(prompt)[0] == prompt and len(calls) == 1


def test_scope_and_prepared_negative(studio, monkeypatch):
    image, comfy, app = studio
    calls = []

    def reply(messages, **kwargs):
        calls.append(messages)
        return SimpleNamespace(content='{"subject":"a sunset over a city at dusk"}')

    monkeypatch.setattr(app.llm, "chat", reply)
    image.image_prompting("Sunset", "Postcard", negative="haze")
    image.image_prompting("Sunset", "Postcard", negative="fog")
    assert image.prepared_prompt()[1] == "fog"
    count = len(calls)
    image.image_prompting("Sunset", "Postcard", negative="fog")
    assert len(calls) == count
    image.take_frame(
        {"scope": image._scope(), "prompt": "a station", "negative": "traffic"}
    )
    assert image.prepared_prompt() == ("a station", "traffic")
    image.take_frame({"scope": image._scope(), "prompt": "a lake"})
    assert image.prepared_prompt() == ("a lake", "")


def test_preparation_is_private(studio):
    image, comfy, _ = studio
    image.take_frame({"scope": "telegram:2", "prompt": "a private scene"})
    assert image.prompting_tried("telegram:2") and image.prompting_done("telegram:2")
    assert not image.prompting_tried("default")
    assert not image.prompting_done("default")
    assert image.prepared_prompt("default") == ("", "")
    assert "image_prompting" in comfy._require_prompting()


def test_study_targets_profile(studio, monkeypatch):
    image, _, app = studio
    from importlib import import_module

    art = import_module(".art", type(image).__module__.rsplit(".", 1)[0])
    item = {"id": 55, "meta": {"prompt": "a lake at sunset"}}

    def feed(path, params, *, profile):
        assert profile is image
        return {"items": [item]}

    monkeypatch.setattr(art.api, "get", feed)
    sent = []

    def describe(messages, *args, **kw):
        sent.append(messages)
        return {
            "technique": "夕日",
            "how": "斜光",
            "example": "sunset",
            "when": "夕方",
            "adapt": "a bay",
        }

    monkeypatch.setattr(app.llm, "chat_json", describe)
    result = art.study(image, draw=False, vision=False, deadline=time.monotonic() + 10)
    assert result["ok"] and not result["saw"]
    assert response_language(app.cfg) in sent[0][0]["content"]
    assert "a lake at sunset" in sent[0][-1]["content"]
    assert "a lake at sunset" not in sent[0][0]["content"]


@pytest.mark.parametrize(
    "text",
    [
        "駅前を描いてください",
        "海辺の風景を描け",
        "请画一张海报",
        "帮我生成一幅插画",
        "Create a logo",
    ],
)
def test_request_in_chat(text):
    from modules.studio.imagegen.intent import asks_to_draw

    assert asks_to_draw(text)


@pytest.mark.parametrize(
    "text",
    [
        "不要画图，只需要解释",
        "画像を生成しないで",
        "Do not generate an image",
        "Не рисуй картинку",
        "show me a drawing tutorial",
    ],
)
def test_explicit_decline(text):
    from modules.studio.imagegen.intent import asks_to_draw

    assert not asks_to_draw(text, drew_recently=True)


@pytest.mark.parametrize(
    "text",
    ["2枚の画像を描いて", "画三张图", "Generate two images", "Нарисуй пару картинок"],
)
def test_multiple_images(text):
    from modules.studio.imagegen.intent import asks_several

    assert asks_several(text)


@pytest.mark.parametrize(
    "offer,agree",
    [
        ("イラストを描きましょうか？", "はい、お願いします"),
        ("需要我画一幅图吗？", "好的"),
        ("Shall I draw it?", "Yes please"),
        ("Нарисовать?", "Давай"),
    ],
)
def test_after_offer(offer, agree):
    from modules.studio.imagegen.intent import asks_to_draw

    assert asks_to_draw(agree, last_reply=offer)
    assert not asks_to_draw(agree, last_reply="Is it raining?")


def test_studio_failed_request_does_not_reuse_prompt(studio, monkeypatch):
    image, _, app = studio

    def reply(*args, **kwargs):
        return SimpleNamespace(content='{"subject":"seaside station"}')

    monkeypatch.setattr(app.llm, "chat", reply)
    item = {"action": "assist", "ask": "a station", "model": "Postcard"}
    assert "station" in image.imagine_api(item)["prompt"]
    assert "error" in image.imagine_api({**item, "ask": "a lake", "model": "Absent"})
    assert "error" in image.imagine_api(
        {**item, "ask": "a boat", "model": "Absent", "_scope": "telegram:1"}
    )


def test_series_prepares_each_frame(studio, monkeypatch):
    image, _, _ = studio
    seen = []
    frames = [
        {"prompt": "a lake", "negative": "fog"},
        {"prompt": "a beach", "negative": "rain"},
    ]
    monkeypatch.setattr(
        type(image),
        "draw_on_button",
        lambda request, scope: (
            seen.append(request.prepared_prompt(scope)) or "файл: rendered.png"
        ),
    )
    image.take_frame({"scope": "play", "prompt": "previous", "negative": "snow"})
    monkeypatch.setattr(image, "_runtime_problem", lambda: "")
    image.draw_frames("play", frames)
    assert seen == [("a lake", "fog"), ("a beach", "rain")]
    assert image.prepared_prompt("play") == ("previous", "snow")


def test_keep_quoted_tags_at_limit():
    label = "8K, 東京"
    prompt = ", ".join([f"tag{x}" for x in range(80)])
    result = check_prompt(prompt, style="danbooru", asked=f"看板「{label}」")
    assert result.prompt.count(f'"{label}"') == 1


def test_direct_translation_failure_does_not_corrupt_text(studio, monkeypatch):
    image, _, app = studio
    monkeypatch.setattr(
        app.llm, "chat", lambda *a, **kw: SimpleNamespace(content="blank sign")
    )
    assert "大阪" in image.vet("駅前の看板「大阪」")[0]


@pytest.mark.parametrize(
    "code,heading,ready,warning",
    [
        ("en", "PROMPT", "ready", "Cyrillic"),
        ("ja", "プロンプト", "準備済み", "キリル文字"),
        ("zh", "提示词", "已准备好", "西里尔字母"),
        ("ru", "ПРОМПТ", "уже готов", "кириллиц"),
    ],
)
def test_profile_report_and_cached_scene(
    code, heading, ready, warning, studio, monkeypatch
):
    image, _, app = studio
    image.ctx.cfg.locale = code
    monkeypatch.setattr(
        app.llm,
        "chat",
        lambda *a, **k: SimpleNamespace(
            content='{"subject":"a sunset over a city at dusk","negative":"fog"}'
        ),
    )
    first = image.image_prompting("Sunset", "Postcard")
    assert heading in first and "CFG 1" in first
    assert ready in image.image_prompting("Sunset", "Postcard")
    notices = check_prompt(
        "a sign", asked="Вывеска «Вокзал»", base="SDXL", locale=code
    ).notes
    assert any(warning in line for line in notices)
    other = check_prompt(
        "a sign", asked="看板に「駅前」と書いて", base="SDXL", locale=code
    ).notes
    assert not any(warning in line for line in other)


@pytest.mark.parametrize(
    "asked,full,clothes,unrelated",
    [
        ("Draw yourself", "full body", "wearing a sweater", "Draw a cat, not yourself"),
        ("Нарисуй себя", "в полный рост", "в свитере", "Нарисуй кота, а не себя"),
        ("自分の姿を描いて", "全身", "白いセーター", "自分ではなく猫を描いて"),
        ("画一张你的自画像", "全身", "穿白色毛衣", "画猫，不要画你自己"),
    ],
)
def test_portrait_identity_and_outfit(asked, full, clothes, unrelated):
    from ely.core.portrait import FACE, SKIRT, SUIT, details

    assert details("at dusk", asked) == FACE + SUIT
    assert details(full, asked) == FACE + SUIT + SKIRT
    assert details(clothes, asked) == FACE
    assert not details("Eliza's self-portrait", unrelated)


@pytest.mark.parametrize(
    "ask,lighting",
    [
        ("Draw yourself at a piano", "music"),
        ("Нарисуй себя в мастерской", "workshop"),
        ("自分の姿を描いて、マイクを持って", "cinema"),
        ("画一张你的自画像，夜晚", "night"),
    ],
)
def test_installed_portrait_samples(studio, monkeypatch, ask, lighting):
    image, _, app = studio
    image.registry.entries[0].base = "MOSS Image"
    samples = image.dir / "eliza"
    samples.mkdir(parents=True, exist_ok=True)
    for name in ("design", lighting):
        (samples / f"{name}.png").touch()
    monkeypatch.setattr(image, "asked_text", lambda scope: ask)
    monkeypatch.setattr(
        app.llm, "chat", lambda *a, **kw: SimpleNamespace(content='{"subject":"A woman at dusk"}')
    )
    received = []

    class StopBeforeRendering(Exception):
        pass

    def preflight(request, **kw):
        received.append(request)
        raise StopBeforeRendering

    monkeypatch.setattr(image, "_engine", lambda: SimpleNamespace(check=preflight, models_root=""))
    image.image_prompting("A woman at dusk", model="Postcard")
    with pytest.raises(StopBeforeRendering):
        image.imagine_draw(model="Postcard")
    assert "asphodel" in received[0].prompt
    assert received[0].style_refs == [str(samples / f"{name}.png") for name in ("design", lighting)]
    image.take_frame({"scope": image._scope(), "prompt": "Draw yourself", "source": "gm"})
    with pytest.raises(StopBeforeRendering):
        image.imagine_draw(model="Postcard")
    assert received[1].style_refs == []
