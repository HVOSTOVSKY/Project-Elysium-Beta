"""Verify role and speaker boundaries on each model turn."""

import json
from contextlib import closing
from pathlib import Path

import pytest

from ely.app import App
from ely.i18n import LANGUAGES, pack
from ely.kernel import Config


@pytest.fixture
def profile(tmp_path):
    cfg = Config.load(tmp_path / "ely.toml")
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.identity = {"address": "DeskOwner", "personality": "PrivateStyle"}
    cfg.paths.soul.write_text("PrivateNote", encoding="utf-8")
    with closing(App(cfg)) as app:
        app.store.set_user_setting("telegram:72", "display", "@Primary")
        app.store.set_user_setting("telegram:73", "display", "@Second")
        app.store.set_user_setting("telegram:73#t5", "display", "@Topic")
        yield app


@pytest.mark.parametrize("lang", LANGUAGES)
def test_moderator_context(profile, lang, monkeypatch):
    profile.cfg.locale = lang
    labels = pack(lang)["prompt"]
    offered = {}

    def collect(scope, role, session, warm, said, names, game):
        offered[role] = names
        return [], set(), []

    monkeypatch.setattr(profile.prompt, "_extras", collect)
    tools = {"now", "model_start", "read_file", "execute_code"}
    for role in ("moderator", "guest", "other"):
        text, tail = profile.prompt.build_parts(
            "telegram:73", role, runtime_tools=tools
        )
        if role == "moderator":
            assert labels["guest"] not in text
            assert labels["moderator"] in text
            assert offered[role] == {"now", "model_start"}
        else:
            assert labels["guest"] in text and labels["moderator"] not in text
            assert offered[role] == {"now"}
        assert "@Second" in text
        for private in ("PrivateStyle", "PrivateNote", "DeskOwner", "MiB"):
            assert private not in text + tail


def test_single_speaker(profile):
    label = pack(profile.cfg.locale)["prompt"]["speaker"]
    for scope, role, expected in (
        ("default", "admin", "DeskOwner"),
        ("web:local", "admin", "DeskOwner"),
        ("desktop:local", "admin", "DeskOwner"),
        ("telegram:72", "admin", "DeskOwner"),
        ("telegram:72", "guest", "@Primary"),
        ("telegram:73", "admin", "@Second"),
        ("telegram:73#t5", "moderator", "@Topic"),
    ):
        profile.store.update_interlocutor(
            scope, name="River", address="Old", gender="female"
        )
        text = profile.prompt.build(scope, role)
        assert text.count(label) == 1
        row = next(line for line in text.splitlines() if "River" in line)
        assert json.loads(row) == {
            "name": "River",
            "address": expected,
            "gender": "female",
        }
        assert "Old" not in text
        assert ("DeskOwner" in text) == (expected == "DeskOwner")


@pytest.mark.parametrize("drop", ["persona", "персона"])
def test_hidden_card(profile, monkeypatch, drop):
    monkeypatch.setattr(profile.prompt, "_extras", lambda *args: ([], {drop}, []))
    for enabled in (True, False):
        profile.cfg.memory.enabled = enabled
        for scope, role in (("default", "admin"), ("telegram:73", "guest")):
            text = profile.prompt.build(scope, role)
            assert "DeskOwner" not in text and "@Second" not in text
            assert pack(profile.cfg.locale)["prompt"]["speaker"] not in text


def test_soul_file_failure(profile, monkeypatch):
    path = profile.cfg.paths.soul
    original = Path.open

    def blocked(self, *args, **kwargs):
        if self == path:
            raise PermissionError("PrivateFolder")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", blocked)
    text = profile.prompt.build()
    assert pack(profile.cfg.locale)["prompt"]["soul"] in text
    assert "PrivateStyle" in text and "PrivateFolder" not in text


def test_soul_changes_during_session(profile):
    path = profile.cfg.paths.soul
    with closing(profile.agent()) as agent:
        agent._ensure_system()
        assert "PrivateNote" in agent.messages[0]["content"]
        path.write_bytes(b"\xef\xbb\xbfRevised\xff" + b"A" * 21000 + b"OverBudget")
        agent._ensure_system()
        text = agent.messages[0]["content"]
        assert "Revised" in text and "\ufeff" not in text
        assert "OverBudget" not in text and "PrivateNote" not in text
        assert text.count("A") < 20100
        path.unlink()
        agent._ensure_system()
        assert "Revised" not in agent.messages[0]["content"]


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("session", ["gm-игра-123", "tg-72-игра-abc"])
def test_game_uses_only_game_context(profile, lang, session):
    profile.cfg.locale = lang
    profile.store.add_fact("PrivateFact", scope="telegram:72")

    def calendar(event):
        event.data["chunks"].append("PersonalCalendar")
        event.data["tail"].append("PersonalReminder")

    def scene(event):
        event.data["chunks"].append("Lighthouse")
        event.data["tail"].append("Riverbank")

    profile.bus.on("prompt.build", calendar, owner="calendar")
    profile.bus.on("prompt.build", scene, owner="gm")
    prompt = " ".join(profile.prompt.build_parts("telegram:72", "admin", session))
    assert "Riverbank" in prompt and "Lighthouse" in prompt
    for marker in ("DeskOwner", "@Primary", "PrivateFact", "PrivateStyle", "PrivateNote",
                   "PersonalCalendar", "PersonalReminder", "MiB"):
        assert marker not in prompt
    assert "## " + pack(lang)["game"]["sheet_player"] in prompt
    ordinary = " ".join(profile.prompt.build_parts("telegram:72", "admin", "ordinary"))
    for marker in ("DeskOwner", "PrivateFact", "PrivateStyle", "PrivateNote",
                   "PersonalCalendar", "PersonalReminder"):
        assert marker in ordinary


def test_game_scope_without_session_never_falls_back_to_personal_notes(profile):
    game = "gm-игра-42"
    profile.store.add_fact("ProfileFact", scope=game)
    parts = " ".join(profile.prompt.build_parts(scope=game))
    for marker in ("PrivateStyle", "PrivateNote", "ProfileFact"):
        assert marker not in parts


def test_implicit_game_context_and_explicit_return_to_chat(profile):
    from ely.core.scope import reset_session, set_session

    token = set_session("tg-72-игра-abc")
    try:
        assert "PrivateNote" not in profile.prompt.build()
        assert "DeskOwner" not in profile.prompt._interlocutor("default")
        assert "PrivateNote" in profile.prompt.build(session="ordinary")
    finally:
        reset_session(token)


def test_legacy_player_card_without_profile():
    from ely.core.prompt import PromptBuilder

    builder = PromptBuilder.__new__(PromptBuilder)
    assert "## Игрок" in builder._interlocutor("tg:72", bare=True)


def test_active_legacy_table_without_session_excludes_personal_notes(profile, monkeypatch):
    from types import SimpleNamespace

    gm = SimpleNamespace(_at_table=lambda scope: scope == "tg:72")
    monkeypatch.setitem(profile.registry.plugins, "gm", SimpleNamespace(instance=gm))
    profile.bus.on("prompt.build", lambda e: e.data["tail"].append("PersonalAgenda"), owner="calendar")
    game = " ".join(profile.prompt.build_parts("tg:72"))
    assert "PrivateNote" not in game and "PersonalAgenda" not in game
    chat = " ".join(profile.prompt.build_parts("tg:72", session="tg-72"))
    assert "PrivateNote" in chat and "PersonalAgenda" in chat
