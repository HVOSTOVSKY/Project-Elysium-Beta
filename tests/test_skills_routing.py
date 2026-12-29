"""Test packaged skills and retries across channels."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.agent.skills.library import TOKENS_ADVICE, Library
from modules.agent.skills.plugin import LOADED_TTL, SkillsPlugin
from modules.agent.skills.suggest import build_hint


@pytest.fixture(scope="module")
def catalog():
    return Library(Path(__file__).resolve().parents[1] / "bundled_skills").all()


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Сочини музыку для заставки", "music-composer"),
        ("Сделай музыку для ролика", "music-composer"),
        ("Сгенерируй песню с вокалом", "music-composer"),
        ("Сгенерируй кота в пальто", "image-prompting"),
        ("Помоги написать историю про космос", "storytelling"),
        ("Напиши тесты для парсера", "testing"),
        ("Проверь скиллы Элизиума", "skill-authoring"),
        ("Проверь ночной прогон", "testing"),
        ("Посмотри, почему упали ночные тесты", "testing"),
        ("Проверь модель llama.cpp", "llama-tuning"),
        ("Нарисуй закат над морем", "image-prompting"),
        ("Убери фон у этой картинки", "image-prompting"),
        ("Сделай презентацию про зиму", "presentation-design"),
    ],
)
def test_request_with_real_catalog(catalog, question, expected):
    ready = [s for s in catalog if s.stage != "draft"]
    _, names = build_hint(ready, question, set())
    assert names and names[0] == expected
    if expected == "music-composer":
        assert "image-prompting" not in names


@pytest.mark.parametrize(
    "message",
    [
        "Прошлой ночью тесты прошли",
        "Эта музыка мне нравится",
        "Я просто люблю читать код",
        "Мне нравится твоя память",
        "У меня есть секретарь",
        "Я вчера работал в Steam",
        "Подскажи, как приготовить тесто",
        "Расскажи почему так вышло",
    ],
)
def test_nouns_are_not_requests(catalog, message):
    assert build_hint(catalog, message, set()) == ("", [])


def test_generation_after_music_hint_stays_on_topic(catalog):
    assert not build_hint(catalog, "Сгенерируй ещё одну песню", {"music-composer"})[1]
    assert (
        "image-prompting" in build_hint(catalog, "Сгенерируй арт для песни", set())[1]
    )


def test_repeated_hint_by_text_and_tool_in_telegram(catalog, monkeypatch):
    plugin = SkillsPlugin.__new__(SkillsPlugin)
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale="ru"))
    plugin._suggested = {}
    plugin._loaded_at = {}
    plugin._at_table = lambda scope: False
    plugin.all = lambda: [s for s in catalog if s.name == "python-craft"]
    now = 50000
    monkeypatch.setattr("modules.agent.skills.plugin.time.time", lambda: now)

    def suggest(scope, tool=False):
        data = {
            "scope": scope,
            "warm": True,
            "text": "Напиши скрипт на Python",
            "ok": True,
            "result": "ok",
            "tool": "write_file",
            "args": {"path": "demo.py"},
        }
        event = SimpleNamespace(data=data, get=data.get)
        (plugin.suggest_by_tool if tool else plugin.suggest_skill)(event)
        return "python-craft" in data["result" if tool else "text"]

    assert suggest("telegram:12")
    assert not suggest("telegram:12")
    assert not suggest("telegram:12", tool=True)
    assert suggest("telegram:123", tool=True)
    assert not suggest("telegram:123", tool=True)
    assert not suggest("telegram:123")
    now += LOADED_TTL + 1
    assert suggest("telegram:12")


def test_bundled_workflows_fit_first_load(catalog):
    assert not {s.name: s.tokens for s in catalog if s.tokens > TOKENS_ADVICE}


def test_draft_not_suggested_or_indexed(catalog):
    from dataclasses import replace

    plugin = SkillsPlugin.__new__(SkillsPlugin)
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale="ru"))
    draft = replace(
        catalog[0], name="example-draft", stage="draft", tags=["эксперимент"]
    )
    plugin.all = lambda: [draft]
    plugin._suggested = {}
    plugin._at_table = lambda scope: False
    text = "Сделай эксперимент"
    data = {"scope": "default", "text": text, "warm": True}
    plugin.suggest_skill(SimpleNamespace(data=data, get=data.get))
    assert data["text"] == text
    assert not plugin.index_block()
    assert draft.name not in plugin.skill_search("эксперимент")


@pytest.mark.parametrize(
    "locale,query,expected",
    [
        ("en", "Please prepare a slide deck on clocks", "presentation-design"),
        ("zh", "请制作有关钟表的幻灯片", "presentation-design"),
        ("ja", "時計についてスライドを作って", "presentation-design"),
        ("ja", "音声を文字起こししてください", "voice-workflow"),
        ("zh", "请帮我调试这个程序", "debugging"),
        ("en", "Please compose a song about a bird", "music-composer"),
    ],
)
def test_localized_skill_request(catalog, locale, query, expected):
    from modules.agent.skills.suggest import format_tool_hint

    card, names = build_hint(catalog, query, set(), locale)
    assert expected in names and expected in card
    assert f'skill_load("{expected}")' in format_tool_hint([(expected, query)], locale)
    assert expected not in build_hint(catalog, query, set(names), locale)[1]


def test_catalog_instructions_only_when_skill_is_available(catalog):
    from ely.core.prompt import PromptBuilder

    for locale in ("en", "ja", "zh", "ru"):
        plugin = SkillsPlugin.__new__(SkillsPlugin)
        plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale))
        plugin.all = lambda: [s for s in catalog if s.name == "presentation-design"]
        prompt = PromptBuilder(plugin.ctx.cfg, None, None, plugin)
        block = prompt._skills()
        assert "skill_load" in block and "presentation-design" in block
        plugin.all = lambda: []
        assert not prompt._skills()


@pytest.mark.parametrize(("locale", "term", "guide"), [
    ("ja", "スライドを作って", "presentation-design"),
    ("zh", "帮我做幻灯片", "presentation-design"),
    ("ru", "меню мастера", "gm-system-dev"),
    ("ru", "библиотека навыков", "skill-authoring"),
    ("en", "slide deck", "presentation-design"),
])
def test_skill_search_uses_profile_terms(catalog, locale, term, guide):
    plugin = SkillsPlugin.__new__(SkillsPlugin)
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale))
    plugin.all = lambda: catalog
    assert plugin.skill_search(term, limit=1).startswith(guide + " [")
    assert "skill-assessment [" not in plugin.skill_search("skill assessment")


def test_gm_rules_do_not_match_operating_system(catalog):
    _, hints = build_hint(catalog, "Проверь, какая система установлена", set(), "ru")
    assert "gm-system-dev" not in hints


@pytest.mark.parametrize(
    "locale,query,keyword,guide",
    [
        ("en", "Draw a two-page comic", "comic", "image-prompting"),
        ("en", "Plan a manga storyboard", "manga", "image-prompting"),
        ("ru", "Составь раскадровку комикса", "комикс", "image-prompting"),
        ("ru", "Помоги с мангой", "манга", "image-prompting"),
        ("zh", "画一个漫画分镜", "漫画", "image-prompting"),
        ("ja", "短い漫画を描いて", "漫画", "image-prompting"),
        ("ja", "マンガの構成を考えてください", "マンガ", "image-prompting"),
        ("en", "Please tune DDRK", "ddrk", "draw-settings"),
        ("ru", "Помоги настроить DDRK", "ddrk", "draw-settings"),
        ("ja", "DDRKを調整してください", "ddrk", "draw-settings"),
        ("zh", "请帮我调整 DDRK", "ddrk", "draw-settings"),
    ],
)
def test_imagine_requests_use_the_same_guide_as_search(
    catalog, locale, query, keyword, guide
):
    plugin = SkillsPlugin.__new__(SkillsPlugin)
    plugin.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale))
    plugin.all = lambda: catalog
    assert plugin.skill_search(keyword, limit=1).startswith(guide + " [")
    ready = [s for s in catalog if s.stage != "draft"]
    assert build_hint(ready, query, set(), locale)[1][:1] == [guide]


@pytest.mark.parametrize(
    "locale,statement",
    [
        ("en", "I draw a comic every week."),
        ("en", "The plan for this comic is ready."),
        ("ru", "Прочитал комикс по дороге домой."),
        ("ja", "その漫画を描いていた。"),
        ("zh", "我昨天画了一幅漫画。"),
    ],
)
def test_mention_of_a_comic_is_not_a_request(catalog, locale, statement):
    assert not build_hint(catalog, statement, set(), locale)[1]


def test_documented_ddrk_comparisons_follow_the_sampler(catalog):
    from modules.studio.imagegen import ddrk

    guide = next(s for s in catalog if s.name == "draw-settings")
    for base in (*ddrk.REFINE_BASES, "Qwen", "Flux"):
        params = ddrk.refine("best", 20, False, base)
        assert f"| {base} | {params['refine_scale']} |" in guide.body
    for steps in (6, 10, 12):
        integrator = ddrk.settings("best", "neutral", steps, True)["integrator"]
        actual = ddrk.effective_integrator(integrator, steps, True)
        assert f"| {steps} | {actual} |" in guide.body


@pytest.mark.parametrize(
    "text,expected",
    [
        ("DDRKを使う", True),
        ("请用DDRK生成", True),
        ("DDRK2", False),
        ("notddrk", False),
        ("新DDRK_extra", False),
        ("abcддрк", False),
    ],
)
def test_ascii_names_next_to_cjk_keep_word_boundaries(text, expected):
    from modules.agent.skills.suggest import matches

    assert bool(matches(text, ["ddrk"])) == expected


def test_normalize_once_for_whole_catalog(catalog, monkeypatch):
    from modules.agent.skills import suggest

    request = "请帮我检查 Pythonファイル " + " example" * 100
    original = suggest._normalize
    visits = 0

    def count(text):
        nonlocal visits
        if text == request:
            visits += 1
        return original(text)

    monkeypatch.setattr(suggest, "_normalize", count)
    assert "python-craft" in build_hint(catalog, request, set(), "zh")[1]
    assert visits == 1


@pytest.mark.parametrize(
    "locale, request_text",
    [
        ("en", "Remove the background from this photo and keep the glasses"),
        ("ru", "Убери фон на фотографии, сохрани очки"),
        ("ja", "この写真の背景を消して、眼鏡は残して"),
        ("zh", "请去掉这张照片的背景，保留眼镜"),
    ],
)
def test_photo_correction_opens_image_guide(catalog, locale, request_text):
    ready = [s for s in catalog if s.stage != "draft"]
    _, names = build_hint(ready, request_text, set(), locale)
    assert names and names[0] == "image-prompting"


@pytest.mark.parametrize(
    "locale, statement",
    [
        ("en", "Please don't remove the background from the photo"),
        ("ru", "Не убирай фон на фотографии"),
        ("ja", "この写真の背景を消さないでください"),
        ("zh", "请不要去掉这张照片的背景"),
        ("en", "The photo editor can remove the background"),
        ("ja", "この写真の背景を消してみました"),
        ("zh", "我去掉了照片的背景"),
    ],
)
def test_no_photo_hint_for_prohibition_or_report(catalog, locale, statement):
    assert build_hint(catalog, statement, set(), locale) == ("", [])


@pytest.mark.parametrize("origin", ["scope", "session", "implicit", "legacy"])
def test_game_events_do_not_offer_skills_or_capture_work(origin, monkeypatch):
    game = "tg-72-игра-abc"
    plugin = SkillsPlugin.__new__(SkillsPlugin)
    gm = SimpleNamespace(_at_table=lambda scope: scope == "tg:72")
    registry = SimpleNamespace(plugins={"gm": SimpleNamespace(instance=gm)})
    plugin.app = SimpleNamespace(registry=registry)
    data = {
        "scope": "tg:72", "text": "Напиши скрипт на Python", "ok": True,
        "tool": "write_file", "args": {"path": "demo.py"}, "result": "ok",
        "turn": SimpleNamespace(tool_calls=10),
    }
    if origin in ("scope", "session"):
        data[origin] = game
    if origin == "implicit":
        monkeypatch.setattr("modules.agent.skills.plugin.current_session", lambda: game)
    event = SimpleNamespace(data=data, get=data.get)
    plugin.all = lambda: pytest.fail("game consulted private skills")
    for callback in (plugin.suggest_skill, plugin.suggest_by_tool, plugin.remind_loaded,
                     plugin.notice_long_work, plugin.offer_skill):
        callback(event)
    assert data["result"] == "ok" and "tail" not in data
    if origin == "legacy":
        data["session"] = "opaque-identifier"
        plugin.suggest_skill(event)
        plugin.suggest_by_tool(event)
        data["scope"] = "tg:73"
        with pytest.raises(pytest.fail.Exception, match="consulted"):
            plugin.suggest_skill(event)
