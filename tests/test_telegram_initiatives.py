"""Exercise autonomous messages through the installed plugins and the Telegram outbox."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.initiative import OPENER
from ely.core.llm import Reply
from ely.kernel.config import Config


@pytest.fixture()
def owner(tmp_path, monkeypatch, request):
    prepare(tmp_path, monkeypatch, getattr(request, "param", "telegram will"))
    path = tmp_path / "ely.toml"
    with path.open("a", encoding="utf8") as stream:
        stream.write(
            'enabled=true\nadmin_chats=["72","73"]\nowner_work_chat="72"\n'
            'notifications=true\n[services]\nenabled=["will"]\n'
            "[will]\nenabled=true\ninitiative=true\ntelegram=true\ndraw=false\n"
        )
    cfg = Config.load(path)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        send = Mock(
            return_value={"ok": True, "result": {"message_id": 13, "chat": {"id": 72}}}
        )
        t = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", send)
        will = app.registry.services["will"]
        assert app.start_background(only={"will"}) == ["will"]
        monkeypatch.setattr(app.llm, "count", lambda text: len(text) // 3)
        monkeypatch.setattr(
            app.llm,
            "chat",
            Mock(return_value=Reply(content="Как звучит микс?", finish="stop")),
        )
        monkeypatch.setattr(app.llm, "chat_json", lambda *a, **k: {"kind": "chat"})
        monkeypatch.setattr(
            t.rich.bot, "send", Mock(return_value={"message_id": 5, "chat": {"id": 72}})
        )
        t.inbox.background = True
        t.rich.work_queue = t.inbox
        yield t, will


def test_will_initiates_one_owner_reply_in_a_closed_panel(owner):
    t, will = owner
    will.open_up(70, {"panel": False})
    t.inbox.drain()
    t.inbox.drain()
    assert t.call.call_count == 1
    sent = t.call.call_args.args[-1]
    assert sent["chat_id"] == "72"
    assert "Как звучит микс?" in str(sent) and OPENER not in str(sent)
    assert t.chat.app.llm.chat.call_count == 1
    assert will.mood["openers"] == 1


def test_initiative_delivery_only_retries_pending_text(owner):
    t, will = owner
    t.call.side_effect = [ConnectionRefusedError("offline"), t.call.return_value]
    will.open_up(80, {"panel": False})
    with pytest.raises(OSError):
        t.inbox.drain()
    t.inbox.drain()
    t.inbox.drain()
    assert t.call.call_count == 2
    assert t.call.call_args_list[0] == t.call.call_args_list[1]
    assert t.chat.app.llm.chat.call_count == 1


@pytest.mark.parametrize(
    "change", ["pin", "disabled", "notifications", "hush", "game", "expired", "service"]
)
def test_pending_initiative_rechecks_permissions(owner, change, monkeypatch):
    t, will = owner
    assert t.rich.initiate(OPENER + "]")
    if change == "pin":
        t.rich.tg.owner_work_chat = "73"
    elif change == "disabled":
        will.telegram = False
    elif change == "notifications":
        t.rich.tg.notifications = False
    elif change == "hush":
        will.mood["hush_until"] = will.clock() + 3600
    elif change == "expired":
        now = will.clock()
        monkeypatch.setattr(will, "clock", lambda: now + 3600)
    elif change == "service":
        will.stop()
    else:
        t.db.execute("INSERT INTO telegram_tables VALUES(?,?,?)", (t.key, "72", "test"))
    t.inbox.drain()
    assert not t.db.execute("SELECT 1 FROM telegram_inbox").fetchone()
    t.call.assert_not_called()
    t.chat.app.llm.chat.assert_not_called()


def test_owner_only_and_no_duplicate_pending_intents(owner):
    t, will = owner
    assert not t.rich.initiate(OPENER, chat_id=73)
    assert not t.rich.initiate("ordinary instruction")
    assert t.rich.initiate(OPENER)
    will.open_up(60, {"panel": False})
    assert will.mood["openers"] == 0
    t.inbox.drain()
    t.call.assert_called_once()


@pytest.mark.parametrize(
    "prefix", [OPENER, "[Служебно: хозяин недавно закончил играть."]
)
def test_explicit_delivery_suppresses_second_answer(owner, monkeypatch, prefix):
    from ely.core.llm import ToolCall

    t, will = owner
    app = t.chat.app
    agent = app.agent
    monkeypatch.setattr(app, "agent", lambda **kw: agent(approve=lambda *a: True, **kw))
    app.llm.chat.side_effect = [
        Reply(
            tool_calls=[ToolCall("1", "tell_owner", {"text": "Ваш микс готов."})],
            finish="tool_calls",
        ),
        Reply(content="Отправила сообщение.", finish="stop"),
    ]
    assert t.rich.initiate(prefix + "]")
    t.inbox.drain()
    t.rich.bot.send.assert_called_once_with(72, "Ваш микс готов.")
    t.call.assert_not_called()
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    history = t.db.execute(
        "SELECT content FROM messages WHERE session_id=? AND role='assistant'",
        (t.inbox.work_session("72"),),
    ).fetchall()
    assert "Ваш микс готов." in [r[0] for r in history]
    assert "Отправила сообщение." not in [r[0] for r in history]


def test_headless_telegram_can_decide_to_speak(owner, monkeypatch):
    from datetime import datetime

    t, will = owner
    now = datetime.now().replace(hour=14).timestamp()
    monkeypatch.setattr(t.chat.app.llm, "health", lambda: (True, "ready"))
    will.mood.update(social=90.0, opener_at=0, openers=0, hush_until=0)
    see = will.look(now)
    assert not see["panel"]
    assert will.may_open(now, see, 40, False)
    monkeypatch.setattr(t.chat.app.llm, "health", lambda: (False, "offline"))
    assert not will.may_open(now, will.look(now), 40, False)


def test_initiative_cannot_redirect_to_second_admin(owner, monkeypatch):
    t, will = owner

    def generate(*a, **kw):
        with pytest.raises(PermissionError):
            t.rich.telegram_notify("A private message", "73")
        return Reply(content="Private answer", finish="stop")

    t.chat.app.llm.chat.side_effect = generate
    assert t.rich.initiate(OPENER)
    t.inbox.drain()
    t.rich.bot.send.assert_not_called()
    assert t.call.call_args.args[-1]["chat_id"] == "72"


def test_wrong_recipient_terminates_outbox_before_revocation(owner):
    t, will = owner
    t.call.return_value = {"ok": True, "result": {"chat": {"id": 73}, "message_id": 91}}
    will.open_up(40, {"panel": False})
    with pytest.raises(OSError):
        t.inbox.drain()
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    assert t.db.execute("SELECT part FROM channel_delivery").fetchone()[0] == -4
    will.telegram = False
    t.inbox.drain()
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    t.call.assert_called_once()
    t.chat.app.llm.chat.assert_called_once()


def test_service_restart_does_not_report_an_interrupted_opener(owner):
    t, will = owner
    assert t.rich.initiate(OPENER)
    event = t.db.execute("SELECT event FROM telegram_inbox").fetchone()[0]
    t.db.execute("INSERT INTO channel_delivery VALUES(?,?,NULL,-2)", (t.key, event))
    t.db.execute(
        "INSERT INTO channel_pending VALUES(?,?,?,?,0)", (t.key, event, "72", "72")
    )
    other = Transport(t.chat, "telegram", {"users": [72, 73]}, "fixture", t.call)
    t.rich.work_queue = other.inbox
    other.inbox.background = True
    other.inbox.drain()
    t.call.assert_not_called()
    t.chat.app.llm.chat.assert_not_called()
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()


def test_active_consumer_picks_up_opener_without_polling(owner):
    from threading import Event

    t, will = owner
    t.rich.work_queue = None
    t.inbox.background = False
    assert not t.rich.initiative_available()
    sent = Event()

    def deliver(*args):
        sent.set()
        return {"ok": True, "result": {"message_id": 1, "chat": {"id": 72}}}

    t.call.side_effect = deliver
    with t.inbox.worker():
        will.open_up(60, {"panel": False})
        assert sent.wait(10)
    assert t.call.call_count == 1
    assert "Как звучит микс?" in str(t.call.call_args)
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    assert not t.db.execute("SELECT 1 FROM telegram_inbox").fetchone()
    assert not t.rich.initiative_available()


@pytest.mark.parametrize("revoke", [False, True])
def test_explicit_limit_preserves_initiative_until_next_check(owner, revoke):
    t, will = owner
    t.call.side_effect = [
        {"ok": False, "error_code": 429},
        {"ok": True, "result": {"chat": {"id": 72}, "message_id": 51}},
    ]
    will.open_up(40, {"panel": False})
    with pytest.raises(OSError):
        t.inbox.drain()
    assert t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    if revoke:
        will.telegram = False
    t.inbox.drain()
    assert not t.db.execute("SELECT 1 FROM channel_pending").fetchone()
    assert t.call.call_count == (1 if revoke else 2)
    t.chat.app.llm.chat.assert_called_once()


def test_personal_quiet_mode_is_controlled_only_by_owner(owner):
    t, will = owner
    will.mood.update(social=90, boredom=10)

    def write(number, room, text):
        t.call.return_value["result"]["chat"]["id"] = int(room)
        t.inbox.accept(number, room, room, text, number, direct=True)
        t.inbox.drain()

    write(1, "73", "Элиза, тихо")
    assert will.mood["hush_until"] == 0
    assert will.mood["social"] == 90 and will.mood["boredom"] == 10
    write(2, "72", "Элиза, тихо")
    until = will.mood["hush_until"]
    assert until > will.clock()
    write(3, "73", "можешь говорить")
    assert will.mood["hush_until"] == until
    write(4, "72", "можешь говорить")
    assert will.mood["hush_until"] == 0


def test_no_guest_or_internal_material_in_owner_topics(owner):
    t, will = owner
    store = t.chat.app.store
    for name, scope in (
        ("desktop", "default"),
        ("web-local", "web:local"),
        ("other", "telegram:73"),
        ("web-guest", "web:guest"),
        ("bot", "will"),
        ("game-игра-123", "default"),
        ("will-study-spoof", "matrix:other"),
    ):
        store.open_session(name, scope=scope)
        store.log(name, "user", name + "-subject")
        store.log(name, "assistant", name + "-response")
    topics = will.topics()
    assert "desktop-subject" in topics and "web-local-subject" in topics
    for foreign in ("other", "web-guest", "bot", "game-игра-123", "will-study-spoof"):
        assert foreign + "-subject" not in topics
    assert "spoof-response" not in will.recent_studies()


def test_owner_garden_ignores_foreign_and_game_episodes(owner):
    t, will = owner
    store = t.chat.app.store
    for name, scope in (("other", "telegram:73"), ("play-игра-1", "default")):
        store.open_session(name, scope=scope)
        store.add_episode(name, "secret-title", "summary", scope=scope, sentiment="positive")
    store.db.execute("UPDATE episodes SET created = 1000")
    assert not will.garden_memory()
    store.open_session("desk", scope="default")
    store.add_episode("desk", "own-title", "summary", sentiment="positive")
    store.db.execute("UPDATE episodes SET created = 1000")
    assert "own-title" in will.garden_memory()


def test_guest_activity_cannot_reset_the_owner_idle_timer(owner, monkeypatch):
    t, will = owner
    store = t.chat.app.store
    monkeypatch.setattr(t.chat.app.llm, "health", lambda: (True, "ready"))
    for name, scope, at in (
        ("local", "web:local", 100),
        ("owner-игра-1", "default", 200),
        ("remote", "telegram:73", 300),
        ("guest-игра-1", "web:guest", 400),
        ("job", "will", 500),
    ):
        store.open_session(name, scope=scope)
        store.log(name, "user", "hello")
        store.db.execute("UPDATE messages SET ts=? WHERE session_id=?", (at, name))
    see = will.look(will.clock())
    assert (see["owner"], see["game"]) == (200, 200)
    owner_session = t.inbox.work_session("72")
    store.open_session(owner_session, scope="telegram:72")
    store.log(owner_session, "user", "private work")
    assert will.look(will.clock())["owner"] > 500
    assert "private work" not in will.topics()
    t.rich.tg.owner_work_chat = ""
    assert will.look(will.clock())["owner"] == 200


@pytest.mark.parametrize("owner", ["telegram will gm"], indirect=True)
def test_owner_campaign_activity_follows_private_chat_binding(owner):
    from datetime import datetime

    from plugins.will.diary import material

    t, will = owner
    store = t.chat.app.store
    now = will.clock()
    for room, elapsed in (("72", 60), ("73", 10)):
        scope = f"telegram:{room}"
        title = f"Секретная бухта {room}"
        assert title in t.chat.reply(
            scope, f"/gm new bay | {title} | Найти лодку | Ира | Детектив"
        )
        t.chat.reply(scope, "/gm do bay work")
        store.db.execute("UPDATE gm_activity SET ts=? WHERE scope=?", (now - elapsed, scope))
    assert not t.inbox.seated("72")
    assert will.look(now)["game"] == now - 60
    today = datetime.fromtimestamp(now - 60).strftime("%Y-%m-%d")
    assert "Секретная бухта" not in material(store, will.mood, today, will.owner_scopes())
    token = t.rich.tg.token
    t.rich.tg.token = "changed"
    assert will.look(now)["game"] == 0
    t.rich.tg.token = token
    t.rich.tg.owner_work_chat = ""
    assert will.look(now)["game"] == 0


@pytest.mark.parametrize("owner", ["telegram will local_web"], indirect=True)
def test_shared_history_counts_for_presence_and_diary_only_while_linked(owner):
    from datetime import datetime

    from plugins.will import activity
    from plugins.will.diary import material

    t, will = owner
    store = t.chat.app.store
    panel = will._web()
    assert panel.set_unified(True)["unified"]
    assert t.inbox.panel_link("72")
    t.inbox.accept(1, "72", "72", "paper cranes", 1, direct=True)
    t.inbox.drain()
    assert "paper cranes" in str(panel.chat_history())
    panel.chat("bridge lights")
    for sid, area in (
        ("other", "tg:72"),
        ("unlinked-owner", "telegram:72"),
        ("tg-72", "tg:72"),
        ("topic", "telegram:72#t7"),
        ("visitor", "tg:73"),
        ("web-guest", "web:guest"),
    ):
        store.open_session(sid, scope=area)
        store.log(sid, "user", "excluded-" + sid)
    store.db.execute("UPDATE messages SET ts=1000 WHERE session_id='web-local'")
    store.db.execute("UPDATE messages SET ts=2000 WHERE session_id!='web-local'")
    day = datetime.fromtimestamp(1000).strftime("%Y-%m-%d")

    def summary():
        return material(
            store,
            will.mood,
            day,
            will.owner_scopes(),
            shared_panel=activity.shared_panel(will),
        )

    assert activity.presence(will) == (1000, 0)
    assert "paper cranes" in will.topics() and "bridge lights" in will.topics()
    assert "excluded-" not in will.topics()
    assert "Хозяин писал тебе 2 раз" in summary()
    t.rich.tg.owner_work_chat = ""
    assert activity.presence(will) == (0, 0)
    assert "paper cranes" not in will.topics()
    assert "Хозяин писал тебе 0 раз" in summary()
    t.rich.tg.owner_work_chat = "72"
    assert "paper cranes" in will.topics()
    panel.set_unified(False)
    assert activity.presence(will) == (0, 0)
    assert "bridge lights" not in will.topics()
    assert "Хозяин писал тебе 0 раз" in summary()


@pytest.mark.parametrize("owner", ["telegram will local_web"], indirect=True)
@pytest.mark.parametrize("linked_first", [False, True])
def test_fresh_conversation_excludes_old_prompts_from_follow_up_topics(
    owner, linked_first
):
    t, will = owner
    panel = will._web()
    panel.set_unified(linked_first)
    panel.chat("topic from before reset")
    assert "topic from before reset" in will.topics()
    panel.chat_reset()
    panel.chat("topic after reset")
    assert "topic from before reset" not in will.topics()
    assert "topic after reset" in will.topics()


@pytest.mark.parametrize("owner", ["telegram will local_web"], indirect=True)
@pytest.mark.parametrize("first_shared", [False, True])
def test_link_changes_preserve_local_turns_and_respect_consent(owner, first_shared):
    t, will = owner
    panel = will._web()
    panel.set_unified(first_shared)
    if not first_shared:
        panel.chat("local opening")
        panel.set_unified(True)
    panel.chat("shared in panel")
    t.inbox.accept(1, "72", "72", "shared by bot", 1, direct=True)
    t.inbox.drain()
    assert "shared by bot" in will.topics()
    panel.set_unified(False)
    panel.chat("local closing")
    topics = will.topics()
    assert "local closing" in topics
    assert "shared by bot" not in topics and "shared in panel" not in topics
    if not first_shared:
        assert "local opening" in topics
    assert "shared by bot" not in str(panel.chat_history())
    panel.set_unified(True)
    assert "shared by bot" in str(panel.chat_history())
    assert "local closing" not in str(panel.chat_history())
    assert "local closing" not in will.topics()
    panel.set_unified(False)
    assert (
        "telegram:72" not in will.owner_scopes() and "tg:72" not in will.owner_scopes()
    )


@pytest.mark.parametrize("owner", ["telegram will local_web"], indirect=True)
@pytest.mark.parametrize("scope", ["tg:72", "telegram:72"])
def test_legacy_panel_history_uses_only_the_matching_session_and_owner(owner, scope):
    t, will = owner
    panel = will._web()
    store = t.chat.app.store
    store.open_session("web-local", scope=scope)
    store.log("web-local", "user", "old panel topic")
    store.open_session("tg-72", scope=scope)
    store.log("tg-72", "user", "standalone chat")
    store.open_session("web-guest", scope="web:guest")
    store.log(
        "web-guest", "user", "not the owner", payload={"history_scope": "web:local"}
    )
    assert "old panel topic" not in will.topics()
    panel.set_unified(True)
    topics = will.topics()
    assert "old panel topic" in topics
    assert "standalone chat" not in topics and "not the owner" not in topics
    t.rich.tg.admin_chats = ["73", "72"]
    assert "old panel topic" not in will.topics()


@pytest.mark.parametrize("job", ["", "accepted"])
def test_panel_only_accounts_for_an_accepted_drawing(owner, monkeypatch, job):
    import random

    _, will = owner
    web = Mock()
    web.initiate.return_value = job
    monkeypatch.setattr(will, "_web", lambda: web)
    monkeypatch.setattr(will, "_can_draw", lambda: True)
    monkeypatch.setattr(will, "_pulse_risk", lambda: "")
    monkeypatch.setattr(random, "random", lambda: 0.0)
    before = dict(will.mood)
    will.open_up(40, {"panel": True})
    web.initiate.assert_called_once()
    assert "image_prompting" in web.initiate.call_args.args[0]
    for field in ("openers", "draws"):
        assert will.mood[field] == before.get(field, 0) + bool(job)
    if not job:
        assert will.mood["social"] == before["social"]
        assert will.mood["opener_at"] == before["opener_at"]


@pytest.mark.parametrize("owner", ["telegram will local_web"], indirect=True)
def test_will_remembers_only_linked_panel_episodes_and_respects_mood_pin(owner):
    from plugins.will import activity

    t, will = owner
    panel = will._web()
    assert panel.set_unified(True)["unified"]
    store = t.chat.app.store
    for session, scope in (("web-local", "tg:72"), ("web-local", "tg:73"), ("other", "tg:72")):
        store.open_session(session, scope=scope)
        store.add_episode(session, "cranes", "paper", scope=scope, sentiment="positive")
    store.db.execute("UPDATE episodes SET created=CASE WHEN scope='tg:72' AND session_id='web-local' THEN 2000 ELSE 1000 END")
    assert not activity.memory(will, 1500)
    assert activity.memory(will, 2500)[0] == "cranes"
    affect = Mock(enabled=True)
    will._affect = lambda: affect
    will._affect_snapshot()
    affect.snapshot.assert_called_with("default")
    t.rich.tg.mood_chat = "72"
    will._affect_snapshot()
    affect.snapshot.assert_called_with("telegram:72")
    t.rich.tg.owner_work_chat = ""
    assert not activity.memory(will, 2500)
    will._affect_snapshot()
    affect.snapshot.assert_called_with("default")
    t.rich.tg.owner_work_chat = "72"
    panel.set_unified(False)
    assert not activity.memory(will, 2500)


@pytest.mark.parametrize("owner", ["telegram will local_web traits"], indirect=True)
def test_diary_traits_follow_only_the_explicit_owner_link(owner):
    t, will = owner
    app = t.chat.app
    panel = will._web()
    plug = app.registry.plugins["traits"].instance
    room = "tg:72"
    thought = "Сначала слушаю оба варианта мелодии"
    trait = plug.keep(thought, "дневник 2026-12-30")
    assert trait
    app.store.trait_add(room, "preference", "Только для этой комнаты")
    app.store.trait_add("telegram:73", "decision", "Не для общего разговора")

    def prompt(scope, session="web-local", role="admin"):
        chunks, _, tail = app.prompt._extras(scope, role, session=session)
        return "\n".join(chunks + tail)

    panel.set_unified(False)
    assert thought in prompt("web:local")
    assert thought not in prompt(room)
    panel.set_unified(True)
    assert t.inbox.panel_link("72")
    text = prompt(room)
    assert thought in text and "Только для этой комнаты" in text
    assert "Не для общего разговора" not in text and "дневник 2026-12-30" not in text
    assert thought not in prompt("tg:73")
    assert thought not in prompt(room, role="guest")
    assert thought not in prompt(room, session="other")
    assert thought not in prompt(room, session="test-игра-1")
    assert thought not in prompt("web:guest")
    assert thought not in prompt("telegram:72", session="other")
    assert thought in prompt("telegram:72", session=t.inbox.work_session("72"))
    panel.set_unified(False)
    assert thought not in prompt(room)
    assert thought not in prompt("telegram:72", session=t.inbox.work_session("72"))
    panel.set_unified(True)
    t.rich.tg.admin_chats = ["73", "72"]
    assert thought not in prompt(room)
    assert thought not in prompt("tg:73")
    t.rich.tg.admin_chats = ["72", "73"]
    assert thought in prompt(room)
    app.store.trait_set_status(trait, "retired")
    assert thought not in prompt(room)


@pytest.mark.parametrize("owner", ["telegram will local_web verify goals memory"], indirect=True)
@pytest.mark.parametrize("change", ["none", "unlink", "relink", "switch", "tamper", "before", "supersede", "other-rule", "failure"])
def test_study_link(owner, change):
    from ely.core.learning import Outcome
    from ely.kernel import Event

    t, will = owner
    panel = will._web()
    plugin = t.chat.app.registry.plugins["memory"].instance
    memory = plugin.learning
    room = "tg:72"

    def switch():
        t.rich.tg.owner_work_chat = "73"

    will.intentions = lambda: []

    def add(key, area, session, text="UNRELATED", *, status="failed", evidence=True):
        return memory.observe(Outcome(key, area, session, "turn", None, "tool", status,
                                      [{"type": "journal", "ref": "private-id"}] if evidence else [],
                                      text, "next", 1 if text == "UNRELATED" else 2))

    for i in range(14):
        add(str(i), room, f"party-{i}")
        add("no-proof" + str(i), room, "web-local", evidence=False)
    add("other", "tg:99", "web-local")
    add("chat", room.replace("tg:", "telegram:"), "web-local")
    add("neutral", room, "web-local", status="observed")
    previous = None
    if change == "other-rule":
        old = add("old", room, "another-session")
        previous = memory.propose(room, "missing WAV", "verify source", "local", [old])
    src = add("item", room, "web-local", "MISSING WAV", status="validated")
    panel.set_unified(False)
    assert not will.learning_choice(99)
    assert panel.set_unified(True)["unified"]
    goal = will.learning_choice(100)
    assert goal and "MISSING WAV" not in goal["title"]
    assert room not in will.owner_scopes()
    assert [r[0] for r in memory.db.execute(
        "SELECT id FROM learning_observations WHERE processed=1 AND session='web-local'")] == [src]
    assert all(r["session"] == "web-local" for r in memory.pending(room, session="web-local"))
    assert not any(r["id"] == src for r in memory.pending(room, 50, session="web-local"))
    calls = []

    def ask(session, prompt, *, lesson):
        assert lesson and "MISSING WAV" in prompt and "UNRELATED" not in prompt
        assert "private-id" not in prompt
        calls.append(session)
        if change in ("unlink", "relink"):
            panel.set_unified(False)
            if change == "relink":
                panel.set_unified(True)
        elif change == "switch":
            switch()
        elif change == "failure":
            raise ValueError("MISSING WAV: private model exception")
        elif change == "supersede":
            memory.db.execute("UPDATE learning_observations SET status='superseded' WHERE id=?", (src,))
            memory.db.commit()
        elif change == "tamper":
            memory.db.execute("UPDATE learning_observations SET session='party' WHERE id=?", (src,))
            memory.db.commit()
        return {"trigger": "missing WAV", "rule": "verify source", "limits": "local"}, None

    will._ask = ask
    key = goal["id"]
    assert will.run_learning_step(key, now=101)["failures"] == 0
    if change == "before":
        panel.set_unified(False)
    will.run_learning_step(key, now=102)
    assert len(calls) == (0 if change == "before" else 1)
    rows = memory.db.execute("SELECT scope,source_session,status FROM learning_lessons WHERE id>?", (previous or 0,))
    success = change in ("none", "other-rule")
    assert [tuple(r) for r in rows] == ([(room, "web-local", "candidate")] if success else [])
    assert "MISSING WAV" not in str(will.learning_panel())
    if success:
        assert will.run_learning_step(key, now=103)["status"] == "blocked"
        assert not will.learning_choice(104)
        lesson = memory.db.execute("SELECT max(id) FROM learning_lessons").fetchone()[0]
        assert not plugin.relevant_lessons("missing WAV", room)

        def accept(area, role="admin"):
            plugin.learning_start(Event("turn.start", dict(role=role, session="web-local", scope=area,
                                                           text=f"/lesson accept {lesson}", turn_id="review")))

        accept("tg:99")
        accept("default")
        accept(room, role="guest")
        assert memory.get(lesson)["status"] == "candidate"
        accept(room)
        assert memory.get(lesson)["status"] == "validated"
        assert not will.learning_choice(105)
        assert will.learning_panel()[0]["status"] == "done"
        assert not plugin.relevant_lessons("missing WAV", "tg:99")
        assert not plugin.relevant_lessons("missing WAV", "default")
        event = Event("prompt.build", dict(scope=room, session="web-local", role="admin",
                                           said="Проверь missing WAV", tail=[]))
        plugin.learning_prompt(event)
        assert "verify source" in str(event.data["tail"])
        plugin.learning_used(Event("model.used", dict(scope=room, session="web-local", turn_id="apply")))
        assert memory.db.execute("SELECT count(*) FROM learning_applications").fetchone()[0] == 0
        plugin.learning_start(Event("turn.start", dict(scope=room, session="web-local", role="admin",
                                                       text="Проверь missing WAV", turn_id="apply")))
        plugin.learning_prompt(event)
        plugin.learning_used(Event("model.used", dict(scope=room, session="web-local", turn_id="apply")))
        assert memory.db.execute("SELECT lesson_id FROM learning_applications").fetchone()[0] == lesson
    elif change in ("before", "unlink", "switch", "relink"):
        assert [r["id"] for r in memory.pending(room, 50, session="web-local")].count(src) == 1
        if change != "relink":
            assert not will.learning_choice(10000)
        if change == "switch":
            return
        panel.set_unified(True)
        retry = will.learning_choice(10001)
        assert retry["id"] != key
        change = "none"
        for now in (10002, 10003, 10004):
            will.run_learning_step(retry["id"], now=now)
        assert not will.learning_choice(10005)
        assert memory.db.execute("SELECT count(*) FROM learning_lessons").fetchone()[0] == 1
