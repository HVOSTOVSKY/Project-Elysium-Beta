import pytest

from ely.app import App
from ely.core.llm import Reply
from ely.i18n import LANGUAGES, pack
from ely.kernel import Config


def test_keys():
    en = pack()
    for locale in LANGUAGES:
        other = pack(locale)
        assert set(other) == set(en)
        for section in en:
            assert set(other[section]) == set(en[section])
            assert all(other[section].values())


@pytest.mark.parametrize(
    "lang,reply",
    [
        ("en", "I can make a new recording and edit it in the morning."),
        ("zh", "明天早上可以一起录音。"),
        ("ja", "明日の朝に録音してみましょう。"),
        ("ru", "Можно сделать запись утром."),
    ],
)
def test_real_turn(tmp_path, lang, reply, monkeypatch):
    path = tmp_path / "ely.toml"
    path.write_text(f'locale="{lang}"\n')
    app = App(Config.load(path))
    agent = app.agent()
    seen = []

    def answer(messages, **kwargs):
        seen.append(messages[0]["content"])
        return Reply(content=reply, finish="stop")

    monkeypatch.setattr(app.llm, "chat", answer)
    monkeypatch.setattr(app.llm, "count", lambda t: len(t) // 2)
    if lang != "ru":
        monkeypatch.setattr(
            "ely.core.language.number_agreement_errors",
            lambda *_: pytest.fail("Russian grammar was invoked"),
        )
        for key in (
            "_regenerate_russian",
            "_mixed_cjk",
            "_english_answer",
            "_fix_stray_english",
        ):
            monkeypatch.setattr(
                agent, key, lambda *_: pytest.fail("Russian lint called")
            )
    try:
        turn = agent.ask("Test")
        assert turn.text == reply
        assert len(seen) == 1 and pack(lang)["prompt"]["soul"] in seen[0]
    finally:
        agent.close()
        app.close()


@pytest.mark.parametrize("lang", LANGUAGES)
def test_summary(tmp_path, lang, monkeypatch):
    from types import SimpleNamespace

    from ely.core.context import ContextManager

    seen = []

    def summarize(messages, **kwargs):
        seen.append(messages)
        return Reply(content="result")

    cfg = Config(locale=lang)
    manager = ContextManager(SimpleNamespace(count=len, chat=summarize), cfg)
    monkeypatch.setattr(manager, "_tail_start", lambda m: 16)
    result, _ = manager.compact(
        [{"role": "user", "content": str(i)} for i in range(30)]
    )
    assert seen[0][0]["content"] == pack(lang)["history"]["summarize"]
    assert result[2]["content"].endswith("result")


def test_non_russian_tool_turn(tmp_path, monkeypatch):
    from shutil import copytree

    from ely.core.llm import ToolCall

    cfg = Config.load(tmp_path / "ely.toml")
    copytree("plugins/will", tmp_path / "plugins/will")
    app = App(cfg)
    agent = app.agent()
    answers = iter(
        [
            Reply(
                content="I will check the stored information.",
                tool_calls=[ToolCall("f", "recall", {"query": "a"})],
            ),
            Reply(content="No entries were found."),
        ]
    )
    monkeypatch.setattr(app.llm, "chat", lambda *a, **kw: next(answers))
    monkeypatch.setattr(app.llm, "count", lambda t: len(t) // 2)
    monkeypatch.setattr(
        agent, "_english_answer", lambda *_: pytest.fail("Russian nudge")
    )
    try:
        answer = agent.ask("Find a")
        assert "No entries" in answer.text
        assert any(
            m.get("role") == "tool" and m.get("content") == "[]" for m in agent.messages
        )
    finally:
        agent.close()
        app.close()


def test_miniapp_labels_are_complete_and_public_only():
    import json
    import re
    from pathlib import Path

    from modules.communications.miniapp.server import translations

    script = translations().decode()
    public, _ = json.JSONDecoder().raw_decode(script.split("const labels=", 1)[1])
    root = Path(__file__).parents[2] / "modules/communications/miniapp/static"
    app = "\n".join(
        (root / f"{name}.js").read_text(encoding="utf-8")
        for name in ("game", "creative", "app")
    )
    refs = set(re.findall(r"\bmini\.([A-Za-z_]+)", app))
    assert set(public) == set(LANGUAGES)
    for lang in LANGUAGES:
        labels, game = public[lang]
        assert labels == pack(lang)["mini"]
        assert game == pack(lang)["mini_game"]["labels"]
        assert refs <= labels.keys()
        assert len(game) == 89 and all(isinstance(x, str) and x.strip() for x in game)
        assert all(not ({"<", ">"} & set(x)) for x in labels.values())
        assert pack(lang)["prompt"]["soul"] not in script


def test_workstation_labels():
    import re
    from pathlib import Path

    app = Path(__file__).resolve().parents[2] / "desktop/app"
    keys = set()
    for path in (app / "ui").glob("*.slint"):
        keys.update(re.findall(r'UiLang\.t\("([^"]+)"\)', path.read_text(encoding="utf-8")))
    for source in ("home", "main", "master", "master_view", "master_forms", "game_sheet", "game_extra"):
        path = app / "src" / (source + ".rs")
        code = path.read_text(encoding="utf-8")
        # A local t(field) reads user input when the translation helper is aliased.
        helper = "tr" if "use crate::labels::t as tr;" in code else "t|tr"
        keys.update(re.findall(rf'\b(?:{helper}|labels::t|fill)\("([a-z_]+)"', code))
    master = (app / "src/master.rs").read_text(encoding="utf-8")
    sections = re.findall(r'\("[a-z_]+", "(gm_[a-z_]+)"\)', master)
    assert len(sections) == len(set(sections)) == 24
    assert "gm_crew_title" in sections
    for name in ("game_extra", "sections", "game_sheet"):
        text = (app / "src" / (name + ".rs")).read_text(encoding="utf-8")
        keys.update(re.findall(r'"(gm_(?:new|notice)_[a-z_]+)"', text))
    for source in (app / "src/master_forms").rglob("*.rs"):
        keys.update(re.findall(r'"(gm_[a-z_]+)"', source.read_text(encoding="utf-8")))
    keys.update(sections)
    assert {"busy", "connecting", "heavy", "frames", "gm_master_query", "gm_master_open"} <= keys
    english = pack("en")["workstation"]
    for lang in LANGUAGES:
        labels = pack(lang)["workstation"]
        assert keys <= labels.keys()
        for key, value in labels.items():
            assert value.strip()
            assert value.count("{}") == english[key].count("{}")


def test_mini_weather_matches_simulation():
    from plugins.gm.weather import WEATHER

    expected = {name for options in WEATHER.values() for name, _ in options}
    for lang in LANGUAGES:
        labels = pack(lang)["mini"]["gm_weather"]
        assert set(labels) == expected | {"storm", "rain", "clear"}
        assert all(value.strip() for value in labels.values())
        if lang != "ru":
            assert expected.isdisjoint(labels.values())


def test_game_wizard_offers_localized_story_options():
    from plugins.gm.guidance import PEOPLE, THEMES
    from plugins.gm.story_setup import GROUPS, PROFILES

    groups = [key for keys in GROUPS.values() for key in keys.split()]
    assert len(groups) == len(set(groups)) and set(groups) == set(THEMES)
    for lang in LANGUAGES:
        labels = pack(lang)["mini"]
        assert labels["gm_cast_model"] and labels["gm_cast_error"]
        for group, keys in (
            ("gm_themes", THEMES),
            ("gm_profiles", PROFILES),
            ("gm_people", PEOPLE),
        ):
            assert set(labels[group]) == set(keys)
            assert all(label.strip() for label in labels[group].values())


def test_desktop_owner_work_navigation():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "desktop/app"
    home = (root / "ui/home.slint").read_text(encoding="utf-8")
    assert 'root.go("work")' in home
    assert 'UiLang.t("work_tab")' in home
    assert 'UiLang.t("work_tab")' in (root / "ui/app.slint").read_text(encoding="utf-8")
    main = (root / "src/main.rs").read_text(encoding="utf-8")
    assert '("work_title", "work_hint", 5, 8)' in main
    assert '["today"]["address"]' in (root / "src/home.rs").read_text(encoding="utf-8")
    assert '"/api/work"' in (root / "src/panels.rs").read_text(encoding="utf-8")
    for lang in LANGUAGES:
        labels = pack(lang)["workstation"]
        assert labels["work_tab"] not in {labels["tasks"], labels["goals"]}
        assert labels["work_title"] and labels["work_hint"]
        assert labels["work_steps"].count("{}") == 2
