import json
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from ely.app import App
from ely.core.scope import reset_scope, reset_session, set_scope, set_session
from ely.kernel import Config
from plugins.stt.plugin import Speech
from plugins.tts.plugin import Voice


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_speech(tmp_path, monkeypatch, lang):
    ctx = SimpleNamespace(
        home=tmp_path, cfg=SimpleNamespace(locale=lang, raw_sections={})
    )

    def process(command, **kwargs):
        assert kwargs["input"] == "π".encode()
        with wave.open(command[command.index("-w") + 1], "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", "test"))
            out.writeframes(b"\x00\x00" * 320)

    monkeypatch.setattr("subprocess.run", process)
    tts = Voice()
    tts.setup(ctx)
    audio = tts.synthesize("π")

    def recognize(path, language, vad_filter):
        assert language == lang and vad_filter and Path(path) == audio
        return [SimpleNamespace(text="π")], None

    model = SimpleNamespace(transcribe=recognize)
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        SimpleNamespace(WhisperModel=lambda *a, **kw: model),
    )
    stt = Speech()
    stt.setup(ctx)
    assert stt.transcribe(audio) == "π"
    if lang != "ru":
        ctx.cfg.raw_sections["stt"] = {"engine": "gigaam"}
        with pytest.raises(ValueError):
            stt.setup(ctx)


def test_companion_tools(tmp_path):
    cfg = Config.load(tmp_path / "ely.toml")
    from shutil import copytree

    for name in ["will", "models", "router", "verify"]:
        copytree(Path("plugins") / name, tmp_path / "plugins" / name)
    app = App(cfg)
    agent = app.agent()
    session = set_session(agent.session_id)
    try:
        assert {"tool_search", "journal", "recall"} <= agent.active
        router = app.registry.plugins["router"].instance
        assert "model_roles" in router.tool_search("models")
        assert "model_roles" in agent.active
        will = app.registry.plugins["will"].instance
        assert json.loads(will.remember("record a demo"))["id"]
        assert "demo" in will.recall("record")
        key = int(will.intention("session", 1))
        assert "session" in will.journal()
        other = set_scope("guest")
        try:
            assert will.recall("record") == "[]" and will.journal() == "[]"
            assert will.intention(complete=key) == "missing"
        finally:
            reset_scope(other)
        assert will.intention(complete=key) == "closed"
    finally:
        reset_session(session)
        agent.close()
        app.close()


def test_guest_prompt_contains_only_the_callers_memories(tmp_path):
    from shutil import copytree

    cfg = Config.load(tmp_path / "ely.toml")
    copytree(Path("modules/companion/traits"), tmp_path / "plugins/traits")
    app = App(cfg)
    try:
        for scope, label in (
            ("default", "owner"),
            ("telegram:42", "guest"),
            ("discord:42:10", "other"),
        ):
            app.store.add_fact(label + "-note", scope=scope)
            app.store.trait_add(scope, "habit", label + "-trait")
        prompt = app.prompt.build("telegram:42", "guest")
        assert "guest-note" in prompt and "guest-trait" in prompt
        for fragment in ("owner-note", "owner-trait", "other-note", "other-trait"):
            assert fragment not in prompt
        local = app.prompt.build()
        assert (
            "owner-note" in local
            and "owner-trait" in local
            and "guest-note" not in local
        )
    finally:
        app.close()


@pytest.mark.parametrize("lang", ["ru", "en", "zh", "ja"])
def test_language_boundaries_in_live_verify(tmp_path, monkeypatch, lang):
    from contextlib import closing
    from shutil import copytree

    from ely.i18n import pack

    path = tmp_path / "ely.toml"
    path.write_text(f'locale="{lang}"\n', encoding="utf8")
    copytree(Path("plugins/verify"), tmp_path / "plugins/verify")
    with closing(App(Config.load(path))) as app:
        v = app.registry.plugins["verify"].instance
        assert v.polish_reply == (lang == "ru")
        if lang != "ru":
            assert v._polish_text('Mixed "Заметки" -- 4 files.', "reply") == (
                'Mixed "Заметки" -- 4 files.',
                [],
            )
            file = tmp_path / "text.md"
            file.write_text('Это 31 книга -- "тест".', encoding="utf8")
            monkeypatch.setattr(
                v, "_spelling_notes", lambda text: pytest.fail("unexpected dictionary")
            )
            assert v._web_troubles(file) == []
            html = tmp_path / "view.html"
            html.write_text("<p>Test</p>", encoding="utf8")
            monkeypatch.setattr(v, "_script_troubles", lambda text: ["checked"])
            assert "checked" in v._web_troubles(html)
        seen = []

        def review(messages, schema, **options):
            seen.append(messages[0]["content"])
            return {"complete": True, "findings": []}

        monkeypatch.setattr(app.llm, "chat_json", review)
        assert v.review_changes("def demo(): return 1")["complete"]
        assert v.review_changes("ПРОЕКТ presentation\nindex.html")["complete"]
        prompts = pack(lang)["verify"]
        assert prompts["structured"] in seen[0]
        assert prompts["deck"] in seen[1]
        monkeypatch.setattr(app.llm, "health", lambda: (True, "online"))

        def proof(messages, **opts):
            assert prompts["proofread"] in messages[0]["content"]
            return SimpleNamespace(content="Part 18")

        monkeypatch.setattr(app.llm, "chat", proof)
        assert v.proofread("Part 17") == "Part 17"


def test_proofread_keeps_code_and_review_rejects_incomplete_records():
    from plugins.verify.proofread import accept
    from plugins.verify.review import structured

    for snippet in (
        "<pre>open()</pre>",
        "<code>open()</code>",
        "`open()`",
        "```py\nopen()\n```",
    ):
        assert not accept(snippet, snippet.replace("open", "shut"))[0]
    for value in (
        {"complete": "yes", "findings": []},
        {"complete": True},
        {"complete": True, "findings": [{"severity": "important", "detail": ""}]},
        {"complete": True, "findings": [{"severity": "none", "detail": "x"}]},
    ):
        for diff in ("def run(): pass", "ПРОЕКТ presentation\nindex.html"):
            result = structured(SimpleNamespace(chat_json=lambda *a, value=value, **kw: value), diff)
            assert result["complete"] is False
