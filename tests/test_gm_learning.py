"""Check the installed GM's learned narration techniques and owner isolation."""

import json
from contextlib import closing
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.conversation import Conversations
from ely.core.llm import Reply
from ely.kernel.config import Config

SOURCE = "https://example.org/narration"
CARD = (
    "ПРИЁМ: Смена плана | КОГДА: маяк | КАК: Покажи отражение фонаря на воде."
    " | ОТКУДА: " + SOURCE
)


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    prepare(tmp_path, monkeypatch, "gm will")
    path = tmp_path / "ely.toml"
    with path.open("a", encoding="utf8") as stream:
        stream.write("\n[will]\nenabled=true\nstudy=true\n")
    return Config.load(path)


def teach(will, card=CARD, result=SOURCE):
    def answer(session, prompt, tools):
        assert "web_search" in tools
        assert session.startswith("will-study-")
        assert "ПРИЁМ" in prompt
        messages = [{"role": "tool", "name": "web_search", "content": result}]
        return SimpleNamespace(text=card), SimpleNamespace(messages=messages)

    will._ask = answer
    will._gm_study()


def test_lesson_survives_restart_and_reaches_only_owner_scene(profile, monkeypatch):
    with closing(App(profile)) as app:
        will = app.registry.services["will"]
        teach(will)
        teach(will)
        assert will.mood["gm_topic"] == 2
    with closing(App(profile)) as app, closing(Conversations(app)) as chat:
        gm = app.registry.plugins["gm"].instance
        assert app.registry.services["will"].mood["gm_topic"] == 2
        assert len(gm.lessons.load()) == 1
        sent = []

        def narrate(messages, schema, **options):
            data = json.loads(messages[-1]["content"])
            sent.append(data)
            return {"narration": "С моря доносится плеск."}

        def answer(messages, tools=None, **options):
            assert not tools
            sent.append(json.dumps(messages, ensure_ascii=False))
            return Reply(content="Лодка возвращается.", finish="stop")

        monkeypatch.setattr(app.llm, "chat_json", narrate)
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        monkeypatch.setattr(app.llm, "chat", answer)
        for scope in ("default", "visitor"):
            own = scope == "default"

            def say(text, scope=scope, own=own):
                return chat.reply(scope, text, local=own)

            assert "Маяк" in say("/gm new sea | Маяк | Найти лодку | Вера | Детектив")
            assert "плеск" in say("/gm narrate sea")
            assert ("отражение фонаря" in str(sent[-1])) is own
            assert SOURCE not in str(sent[-1])
            assert "Лодка" in say("/gm ask sea Что видно?")
            assert ("отражение фонаря" in sent[-1]) is own
            assert SOURCE not in sent[-1]
        assert gm.lessons.load()[0]["used"] == 2
        assert "Лес" in say_local(chat, "/gm new path | Лес | Найти сову | Мила | Поход")
        assert "плеск" in say_local(chat, "/gm narrate path")
        assert "отражение фонаря" not in str(sent[-1])


def say_local(chat, text):
    return chat.reply("default", text, local=True)


def test_reject_unverified_lessons_and_do_not_count_failed_narration(profile, monkeypatch):
    with closing(App(profile)) as app, closing(Conversations(app)) as chat:
        will = app.registry.services["will"]
        gm = app.registry.plugins["gm"].instance
        teach(will, result="поиск ничего не дал")
        teach(will, result=SOURCE + "-other")
        teach(will, card="ПРИЁМ: Пустой")
        assert gm.lessons.load() == []
        teach(will)
        assert len(gm.lessons.load()) == 1
        say_local(chat, "/gm new sea | Маяк | Найти лодку | Вера | Детектив")
        monkeypatch.setattr(app.llm, "chat_json", lambda *a, **kw: {})
        say_local(chat, "/gm narrate sea")
        assert gm.lessons.load()[0]["used"] == 0


def test_rotation_retention_and_parallel_profiles(profile, tmp_path, monkeypatch):
    with closing(App(profile)) as app:
        book = app.registry.plugins["gm"].instance.lessons
        for i in range(64):
            book.add(CARD.replace("Смена плана", f"План {i}"))
        rows = book.load()
        assert len(rows) == 60 and rows[0]["name"] == "План 4"
        assert not book.pick("В саду пахнет сиренью")
        pair = book.pick("Она подошла к маяку")
        assert len(pair) == 2
        book.used(pair)
        assert not {x["name"] for x in pair} & {x["name"] for x in book.pick("маяк")}
        other = tmp_path / "other"
        other.mkdir()
        with closing(App(prepare(other, monkeypatch, "gm"))) as second:
            assert second.registry.plugins["gm"].instance.lessons.load() == []


def test_learning_uses_current_search_only(tmp_path, monkeypatch):
    from ely.core.llm import ToolCall

    cfg = prepare(tmp_path, monkeypatch, "gm will web")
    with closing(App(cfg)) as app:
        will = app.registry.services["will"]
        book = app.registry.plugins["gm"].instance.lessons
        web = app.registry.plugins["web"].instance
        requests = []

        def search(query, limit):
            requests.append(query)
            return [SimpleNamespace(title="Light", domain="example.org", url=SOURCE, snippet="Water")]

        def respond(messages, tools=None, **options):
            if not requests:
                assert any(t["function"]["name"] == "web_search" for t in tools)
                search_call = ToolCall(id="one", name="web_search", args={"query": "light"})
                return Reply(tool_calls=[search_call], finish="tool_calls")
            if len(book.load()) == 0:
                assert any(m["role"] == "tool" and SOURCE in m["content"] for m in messages)
                return Reply(content=CARD, finish="stop")
            return Reply(content=CARD.replace("Смена плана", "Другой приём"), finish="stop")

        monkeypatch.setattr(web, "search", search)
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        monkeypatch.setattr(app.llm, "chat", respond)
        will._gm_study()
        assert requests == ["light"]
        assert [row["name"] for row in book.load()] == ["Смена плана"]
        will._gm_study()
        assert [row["name"] for row in book.load()] == ["Смена плана"]


@pytest.mark.parametrize(("locale", "cue", "scene", "technique", "keyword"), [
    ("en", "lighthouse", "Below the lighthouse", "Let a beam reveal the shore.", "sound"),
    ("ja", "灯台", "古い灯台へ向かう", "海面を照らす光で岸の形を描く。", "音"),
    ("zh", "灯塔", "他们走向古老的灯塔", "用海面上掠过的光线勾勒海岸。", "声音"),
])
def test_localized_lesson(tmp_path, monkeypatch, locale, cue, scene, technique, keyword):
    prepare(tmp_path, monkeypatch, "gm will")
    path = tmp_path / "ely.toml"
    path.write_text(path.read_text(encoding="utf8").replace('"ru"', f'"{locale}"'), encoding="utf8")
    with closing(App(Config.load(path))) as app:
        will = app.registry.services["will"]
        book = app.registry.plugins["gm"].instance.lessons
        prompts = []

        def reply(session, prompt, tools):
            prompts.append(prompt)
            card = f"NAME: {cue} | WHEN: {cue} | HOW: {technique} | SOURCE: {SOURCE}"
            message = {"role": "tool", "name": "web_search", "content": SOURCE}
            return SimpleNamespace(text=card), SimpleNamespace(messages=[message])

        monkeypatch.setattr(will, "_ask", reply)
        will._gm_study()
        assert keyword in prompts[0]
        assert [card["how"] for card in book.pick(scene)] == [technique]
        assert not book.pick("Desert 砂漠 沙漠")


@pytest.mark.parametrize("result", ["ОШИБКА поиска: ", "Ошибка сети: ", "1. Пример\n   "])
def test_error_or_blocked_url_cannot_be_evidence(profile, result):
    with closing(App(profile)) as app:
        suffix = " [в чёрном списке]" if result.startswith("1.") else ""
        teach(app.registry.services["will"], result=result + SOURCE + suffix)
        assert not app.registry.plugins["gm"].instance.lessons.load()
