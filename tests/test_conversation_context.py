"""Verify conversational context across journal and database boundaries."""
from __future__ import annotations

import time
from datetime import datetime

import pytest

from ely.core.panel_session import journal_name, restore_panel, start_key
from ely.core.store import Store
from ely.kernel.journal import Journal

NOW = datetime(2027, 1, 1, 0, 30).timestamp()
DAY = 86400
SCOPE = "tg:107"
PANEL = "web-local"


@pytest.fixture
def store(tmp_path):
    value = Store(tmp_path / "state.db")
    try:
        yield value
    finally:
        value.db.close()


def log(store, text, stamp, *, role="user", session=PANEL, scope=SCOPE, **payload):
    store.open_session(session, scope=scope)
    if session == PANEL:
        payload["history_scope"] = scope
    store.log(session, role, text, payload=payload)
    store.db.execute("UPDATE messages SET ts=? WHERE id=(SELECT MAX(id) FROM messages)", (stamp,))
    store.db.commit()


def test_seed_preserves_actual_times_and_reset(tmp_path):
    store = Store(tmp_path / "talk.db")
    try:
        log(store, "до сброса", NOW - 10 * DAY)
        store.set_user_setting("web:local", start_key(PANEL, SCOPE), 1)
        log(store, "оставим три главы", NOW - 4 * DAY, scope="telegram:107")
        log(store, "хорошо", NOW - 4 * DAY + 60, role="assistant")
        log(store, "чужая реплика", NOW - DAY, scope="tg:108")
        journal = Journal(tmp_path, journal_name(PANEL, SCOPE))
        restore_panel(store, journal, SCOPE)
        restore_panel(store, journal, SCOPE)
        assert [(m["content"], m["t"]) for m in journal.messages()] == [
            ("оставим три главы", NOW - 4 * DAY), ("хорошо", NOW - 4 * DAY + 60)]
    finally:
        store.db.close()


@pytest.fixture
def conversation(tmp_path, monkeypatch):
    from ely.app import App
    from ely.core.llm import Reply
    from ely.kernel import Config

    cfg = Config()
    cfg.locale = "ru"
    cfg.plugins.dirs = [str(tmp_path / "empty")]
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    app = App(cfg)
    sent = []
    monkeypatch.setattr(app.llm, "count", lambda text: len(str(text)) // 3)

    def respond(messages, **kwargs):
        sent.append(messages)
        return Reply(content="Хорошо.", finish="stop")

    monkeypatch.setattr(app.llm, "chat", respond)
    agent = app.agent(session_id="tg-107", scope=SCOPE, shared_history=(PANEL, SCOPE))
    try:
        yield agent, sent
    finally:
        app.close()


def ask(agent, sent, text):
    agent.ask(text)
    return next(m["content"] for m in reversed(sent[-1]) if m["role"] == "user")


def test_gap_uses_person_even_if_journal_stale(conversation):
    agent, sent = conversation
    now = time.time()
    log(agent.store, "Четыре главы готовы", now - 4 * DAY - 2)
    log(agent.store, "Доброе утро!", now - 3600, role="assistant")
    log(agent.store, "[Служебно: ты сама решила заговорить первой]", now - 300)
    log(agent.store, "Другой человек", now - 30, scope="tg:108")
    log(agent.store, "Партия", now - 5, session="tg-107-игра-1")
    agent.messages = [{"role": "user", "content": "прошлая неделя", "t": now - 8 * DAY}]
    text = ask(agent, sent, "Сколько я тебе не писал?")
    assert "4 дня" in text and "8 дней" not in text
    assert "Другой человек" not in text and "Партия" not in text
    assert "Служебно:" not in text


def test_midnight_is_not_an_extra_day():
    from ely.core.temporal import gap_note

    gap = gap_note(NOW - (2 * DAY + 7 * 3600 + 45 * 60), NOW)
    assert "29.12.2026" in gap and "16:45" in gap
    assert "2 дня 7 часов 45 минут" in gap and "3 дня" not in gap
    assert "4 дня 23 часа" in gap_note(NOW - 5 * DAY + 3600, NOW)
    assert gap_note(NOW + 3600, NOW) == ""
    assert "45 минут" in gap_note(NOW - 45 * 60, NOW)


def test_question_after_greeting_retains_pause(conversation):
    agent, sent = conversation
    log(agent.store, "Буду занят", time.time() - 4 * DAY - 10)
    log(agent.store, "Привет снова!", time.time() - 5)
    text = ask(agent, sent, "И как давно мы не общались?")
    assert "4 дня" in text and "до возвращения" in text.lower()
    assert "4 дня" not in ask(agent, sent, "Какая музыка тебе нравится?")


def test_recent_lines_exclude_games_and_service_messages(store):
    from modules.agent.memory.retrieve import recent_lines

    log(store, "Бумажный маяк", NOW - DAY)
    log(store, "Свет в окне", NOW - DAY + 10, role="assistant")
    log(store, "Выдуманный герой", NOW - 5, session="tg-107-игра-1")
    log(store, "Увидеть вызов", NOW - 4, role="assistant", tool_calls=[{"id": "1"}])
    log(store, "[Служебно: проверка]", NOW - 3)
    log(store, "[Продолжение разговора. Что-то]", NOW - 2)
    log(store, "Секрет соседнего чата", NOW - 1, scope="tg:108")
    result = recent_lines("Когда мы последний раз говорили?", store.db, SCOPE, limit=2)
    assert "Бумажный маяк" in result and "Свет в окне" in result
    assert result.index("маяк") < result.index("Свет")
    assert all(noise not in result for noise in ("герой", "вызов", "Служебно", "Продолжение", "Секрет"))
    assert "маяк" in recent_lines("Сколько мы не общались?", store.db, SCOPE)
    assert not recent_lines("Сколько времени я писал музыку?", store.db, SCOPE)


def test_milestone_uses_direct_source_across_tool_noise(conversation):
    agent, sent = conversation
    then = time.time() - 2 * DAY
    log(agent.store, "Проекту Элизиум пол-года, мы ещё многое меняем.", then - DAY)
    log(agent.store, "Мне год, я праздновала в четыре утра.", then, role="assistant")
    log(agent.store, "Коту полгода, он освоился", then + 30)
    log(agent.store, "Задача другая", then + 40)
    log(agent.store, "Мы год вместе", then + 50, scope="tg:108")
    log(agent.store, "скрытая подсказка", then + 60, role="assistant", tool_calls=[{"id": "1"}])
    agent.messages = [{"role": "tool", "content": "праздничные стикеры " * 100}]
    message = "Элиза, с Новым годом! Это первый официально тобой встреченный новый год :)"
    request = ask(agent, sent, message)
    assert "Проекту Элизиум пол-года" in request
    assert all(s not in request for s in ("четыре утра", "год вместе", "Коту", "скрытая", "Задача другая"))
    assert "возраст" in sent[0][0]["content"] and "память" in sent[0][0]["content"]
    assert len(request) - len(message) < 1200
    assert not any("Проекту Элизиум" in str(m) for m in agent.journal.messages())
    assert not any("Проекту Элизиум" in str(m) for m in agent.messages)
    assert agent.store.db.execute("SELECT content FROM messages WHERE role='user' ORDER BY id DESC").fetchone()[0] == message


def test_follow_up_after_compaction_links_correction_and_reply(conversation):
    agent, sent = conversation
    stamp = time.time() - 180
    log(agent.store, "Пусть действие происходит на маяке", stamp)
    log(agent.store, "Маяк у моря.", stamp + 1, role="assistant")
    log(agent.store, "Нет, действие в обсерватории, маяк убираем.", stamp + 10)
    log(agent.store, "Варианты названия — «Орбита» и «Зенит».", stamp + 12, role="assistant")
    log(agent.store, "Вызов", stamp + 20, role="assistant", tool_calls=[{"id": "2"}])
    request = ask(agent, sent, "А второй? Давай его.")
    assert "в обсерватории" in request and "Зенит" in request
    assert request.index("в обсерватории") < request.index("Зенит")
    assert "Маяк у моря" not in request and "Вызов" not in request
    assert "человек" in request.lower() and "Элиза" in request
    switched = ask(agent, sent, "Другая тема. Посоветуй суп на ужин.")
    assert "обсерватории" not in switched and "Зенит" not in switched


def test_find_user_detail_beyond_visible_history(conversation):
    agent, sent = conversation
    stamp = time.time() - 3600
    log(agent.store, "Название корабля «Северный ветер», капитан Лев.", stamp)
    log(agent.store, "Я перепутала, капитан Лиза.", stamp + 10, role="assistant")
    log(agent.store, "Уточню, капитан корабля «Северный ветер» — Мира.", stamp + 60)
    log(agent.store, "Сегодня был дождь", stamp + 90)
    text = ask(agent, sent, "Помнишь, кто капитан «Северного ветра»?")
    assert "Мира" in text and "Лиза" not in text and "Лев" not in text
    assert "дождь" not in text


def test_unrelated_age_and_first_do_not_start_new_topic(conversation):
    agent, sent = conversation
    log(agent.store, "Элизиуму полгода.", time.time() - DAY)
    for question in ("Первый поезд в новом году уже ушёл?", "Какой возраст у кота?",
                     "Сколько лет этому дому?", "Переведи фразу «С Новым годом»"):
        assert "полгода" not in ask(agent, sent, question)


def test_recollection_needs_evidence_before_it_becomes_a_fact(store):
    from ely.core.scope import reset_scope, reset_session, set_scope, set_session
    from modules.agent.memory.plugin import MemoryPlugin

    plugin = object.__new__(MemoryPlugin)
    plugin.store = store
    plugin._maybe_persona = lambda scope: None
    scope, session = set_scope(SCOPE), set_session(PANEL)
    try:
        log(store, "С Новым годом! Встречаешь его впервые.", NOW)
        fake = "Мы говорили об этом в 23:xx 31.12"
        invented = "В прошлом году мы с тобой встречали Новый год в четыре утра."
        log(store, invented, NOW, role="assistant")
        log(store, invented, NOW, scope="tg:108")
        for guess in (fake, invented, "Вчера мы обсуждали переезд в 18:40."):
            assert "ОТМЕНЕНО" in plugin.remember(guess)
        assert not store.facts(scope=SCOPE)
        valid = "Человек поздравил меня с первым официальным Новым годом."
        plugin.remember(valid)
        fact, = store.facts(scope=SCOPE)
        assert fact.text == valid
        assert "ОТМЕНЕНО" in plugin.memory_update(fact.id, fake)
        assert "ОТМЕНЕНО" in plugin.remember(fake, replace=fact.id)
        assert store.fact(fact.id).text == valid
        explicit = "Вчера мы обсуждали переезд в 18:40."
        log(store, "Запомни, " + explicit, NOW + 30)
        plugin.remember(explicit)
        plugin.remember("Встреча команды назначена в 18:40.")
        assert len(store.facts(scope=SCOPE)) == 3
    finally:
        reset_session(session)
        reset_scope(scope)


def test_real_words_finish_request_and_notes_do_not_persist(conversation):
    agent, sent = conversation
    text = "Поздравляю тебя, это наш первый праздник!"
    request = ask(agent, sent, text)
    assert request.endswith(text) and request.count(text) == 1
    assert request.index("[Служебная") < request.index("[Слова человека]") < request.index(text)
    assert "возраст" in sent[0][0]["content"]
    assert "возраст" not in request
    assert agent.journal.messages()[0]["content"] == text
    assert agent.messages[-2]["content"] == text


def test_no_personal_context_in_game_or_initiative(conversation):
    from ely.core.dialogue import dialogue_note

    agent, _ = conversation
    log(agent.store, "Элизиуму полгода", NOW - 4 * DAY)
    assert not dialogue_note(agent, "[Служебно: ты сама решила заговорить первой]", NOW)
    agent.session_id = "tg-107-игра-1"
    assert not dialogue_note(agent, "С Новым годом тебя!", NOW)


def test_smile_is_not_an_unfinished_preposition(conversation):
    agent, sent = conversation
    message = "Элиза, поздравляю тебя! Наш первый Новый год с:"
    request = ask(agent, sent, message)
    assert request.endswith("год 🙂")
    assert agent.journal.messages()[0]["content"] == message
    for other in ("Посмотри диск C:", "Напиши: «привет с:»", "Начни с:", "Привет, выведи дословно с:"):
        assert ask(agent, sent, other).endswith(other)


def test_other_peoples_age_is_not_ours(conversation):
    agent, sent = conversation
    log(agent.store, "Мы полгода работаем над проектом.", time.time() - 3800)
    log(agent.store, "Мы купили кота полгода назад.", time.time() - 3700)
    assert "купили" not in ask(agent, sent, "Элиза, поздравляю тебя с Новым годом!")
    assert "полгода" not in ask(agent, sent, "Ты помнишь, сколько лет нашему коту?")


def test_compaction_keeps_dates_sources_and_amendments(conversation, monkeypatch):
    from ely.core import context

    monkeypatch.setattr(context, "time", type("Clock", (), {"time": staticmethod(lambda: NOW + DAY)}))
    agent, sent = conversation
    ctx = agent.ctxman
    ctx.keep_first = 1
    ctx.keep_last = 2
    ctx.keep_user_turns = 1
    ctx.tail_share = 0.0
    history = [
        {"role": "system", "content": "Привет"},
        {"role": "user", "content": "Завтра обсудим вторую часть", "t": NOW - DAY},
        {"role": "assistant", "content": "Наверное, это рассказ."},
        {"role": "user", "content": "Уточню, это сценарий.", "t": NOW},
        {"role": "assistant", "content": "Поняла"},
        {"role": "user", "content": "Давай продолжим", "t": NOW + 60},
        {"role": "assistant", "content": "Да"},
    ]
    result, _ = ctx.compact(history)
    assert result[-2:] == history[-2:]
    instructions, transcript = sent[-1]
    assert "уточнен" in instructions["content"].lower()
    assert "собеседник" in instructions["content"].lower()
    assert "[user] 31.12.2026 00:30" in transcript["content"]
    assert "[user] 01.01.2027 00:30" in transcript["content"]
    assert "[assistant] Наверное" in transcript["content"]


@pytest.mark.parametrize("source", [
    "Вчера мы обсуждали переезд в 18:40?",
    "Представь, что вчера мы обсуждали переезд в 18:40.",
    "Нет, вчера мы обсуждали переезд в 18:40 — это выдумка.",
])
def test_question_or_imagined_event_is_not_proof(store, source):
    from ely.core.scope import reset_session, set_session
    from modules.agent.memory.evidence import recollection_error

    token = set_session(PANEL)
    try:
        log(store, source, NOW)
        assert recollection_error(store, SCOPE, "Вчера мы обсуждали переезд в 18:40.")
    finally:
        reset_session(token)


def test_recent_recall_does_not_count_the_question_itself(store, monkeypatch):
    from modules.agent.memory import retrieve
    from modules.agent.memory.retrieve import recent_lines

    monkeypatch.setattr(retrieve, "time", type("Clock", (), {"time": staticmethod(lambda: NOW + 5)}))
    log(store, "Жду в субботу", NOW - 4 * DAY)
    log(store, "Хорошо", NOW - 4 * DAY + 60, role="assistant")
    log(store, "Сколько я тебе не писал?", NOW)
    lines = recent_lines("когда мы общались?", store.db, SCOPE, limit=2)
    assert "Жду в субботу" in lines and "не писал" not in lines
