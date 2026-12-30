"""Only a direct response can automatically retire a lesson used in the chat."""

import pytest

from ely.core.learning import Outcome
from ely.core.store import Store
from ely.kernel import Event
from modules.agent.memory.learning import Learning
from modules.agent.memory.plugin import MemoryPlugin


@pytest.fixture
def applied(tmp_path):
    store = Store(tmp_path / "rules.db")
    try:
        db = Learning(store)
        obs = db.observe(Outcome("seen", "default", "desk", "task", None, "tool", "validated",
                                 [{"ref": "desk:task"}], "List all pages", "", 1))
        key = db.propose("default", "каталог стикеров", "показать все страницы", "", [obs])
        assert db.review(key, "default", accept=True, source="initial")
        plugin = MemoryPlugin.__new__(MemoryPlugin)
        plugin.store, plugin.learning = store, db
        plugin._learning_selected = {("default", "desk"): [key]}
        plugin._learning_turns = {}
        send(plugin, "Покажи каталог стикеров", "apply")
        plugin.learning_used(Event("model.used", {"scope": "default", "session": "desk", "turn_id": "apply"}))
        plugin.learning_end(Event("turn.end", {"scope": "default", "session": "desk", "turn_id": "apply"}))
        assert result(plugin) == "unknown"
        yield plugin, key
    finally:
        store.db.close()


def result(plugin):
    return plugin.learning.db.execute(
        "SELECT result FROM learning_applications WHERE turn_id='apply'").fetchone()[0]


def send(plugin, text, turn="reply", session="desk"):
    plugin.learning_start(Event("turn.start", {"scope": "default", "session": session, "role": "admin",
                                               "turn_id": turn, "text": text}))


@pytest.mark.parametrize("text", [
    "Проверь интернет, нужно подключить студию.",
    "Скажи мне, что нужно для сведения трека.",
    "В прошлом году ты снова пела мне песню.",
    "Ты снова помогла мне с музыкой.",
    "Нет, мне ничего не нужно, спасибо за помощь.",
    "Нет, всё правильно, больше ничего не нужно.",
    "Не думаю, что это неправильно.",
    "Я не говорил, что теперь всё работает.",
    "Он сказал: это неправильно.",
    "Что делать, если это неверно?",
    "Ты снова показала только часть?",
    "Теперь всё работает?",
    "Теперь всё работает не так, как раньше.",
    "Теперь всё работает плохо.",
    "Теперь всё работает, но в другой вкладке сбой.",
    "Если это неверно, объясни почему.",
    "Напиши на баннере “это неправильно” крупно.",
    "Напиши `это неправильно` в комментарии.",
    "«Нет, я просил другую песню», — сказал персонаж.",
    "Сначала я имела в виду только редактор, теперь хочу узнать про всё.",
    "Разве я имела в виду эту песню?",
    "Это неправильно написанное слово в тексте.",
    "Сделай субтитры. Пример: это неправильно.",
])
def test_plain_request_is_not_a_review(applied, text):
    plugin, key = applied
    send(plugin, text)
    assert plugin.learning.get(key)["status"] == "validated"
    assert result(plugin) == "unknown"
    assert not plugin.learning.pending("default")


@pytest.mark.parametrize("text", [
    "Нет, это неправильно, ты опять показываешь только часть набора",
    "Нет, ты снова показала только часть, я просил весь перечень",
    "Ты опять показала не весь каталог.",
    "Нет, я просил открыть новый редактор.",
    "Нет, я не просил удалять файл.",
    "Нет, я просила открыть весь каталог.",
    "Я имела в виду другую дорожку.",
    "Это неверно.",
    "Это неправильно!",
])
def test_clear_owner_correction_still_retires_the_lesson(applied, text):
    plugin, key = applied
    send(plugin, text)
    assert plugin.learning.get(key)["status"] == "retired"
    assert result(plugin) == "failed"
    assert plugin.learning.pending("default")[0]["kind"] == "owner_feedback"


@pytest.mark.parametrize("text", [
    "Теперь всё работает без ошибок.", "Да, получилось!", "Всё как и должно быть.",
    "Спасибо, теперь всё правильно.", "Теперь всё работает! Спасибо.",
])
def test_direct_confirmation_works_including_short_replies(applied, text):
    plugin, key = applied
    send(plugin, text)
    assert result(plugin) == "helped"
    assert plugin.learning.get(key)["status"] == "validated"


def test_automatic_feedback_does_not_rewrite_an_already_rated_turn(applied):
    plugin, key = applied
    send(plugin, "Теперь всё работает, спасибо!", "accepted")
    assert result(plugin) == "helped"
    send(plugin, "Нет, это неправильно, я просил другую обложку", "unrelated")
    assert result(plugin) == "helped"
    assert plugin.learning.get(key)["status"] == "validated"
    assert len(plugin.learning.pending("default")) == 2


def test_different_session_and_replayed_feedback_do_not_retarget(applied):
    plugin, key = applied
    send(plugin, "Нет, это неправильно, я просил другую обложку", "other", "other-chat")
    assert result(plugin) == "unknown"
    send(plugin, "Теперь всё работает, спасибо!", "accepted")
    assert result(plugin) == "helped"
    assert plugin.learning.application(key, "default", "new", session="desk")
    send(plugin, "Теперь всё работает, спасибо!", "accepted")
    assert plugin.learning.db.execute(
        "SELECT result FROM learning_applications WHERE turn_id='new'").fetchone()[0] == "unknown"


def test_ordinary_task_can_still_receive_its_reviewed_lesson(applied):
    plugin, key = applied
    text = "Проверь интернет, нужно показать каталог стикеров."
    ev = Event("prompt.build", {"scope": "default", "session": "desk", "role": "admin", "said": text})
    plugin.learning_prompt(ev)
    assert plugin._learning_selected.get(("default", "desk")) == [key]
    assert "показать все страницы" in ev.data["tail"][0]


@pytest.mark.parametrize("text", [
    "Ты снова помогла мне не забыть музыку.",
    "Ты снова не только помогла, но и всё объяснила.",
    "Ты снова показала небо вместо звёзд?",
    "Нет, я хотел бы узнать подробнее о треке.",
    "Да, получилось, но через секунду всё пропало.",
    "Всё как и должно быть на примере, но не у меня.",
])
def test_ambiguous_reply_does_not_change_lessons(applied, text):
    plugin, key = applied
    send(plugin, text)
    assert plugin.learning.get(key)["status"] == "validated"
    assert result(plugin) == "unknown"
    assert not plugin.learning.pending("default")


@pytest.mark.parametrize("history,role,author,expected", [
    ("desk", "user", "default", "unknown"),
    ("desk", "assistant", "default", "failed"),
    ("web-local", "user", "web:local", "unknown"),
    ("web-local", "user", "tg:99", "failed"),
])
def test_new_subject_breaks_the_automatic_review_chain(applied, history, role, author, expected):
    plugin, key = applied
    scope = "default" if history == "desk" else "web:local"
    plugin.store.open_session(history, scope=scope)
    plugin.store.log(history, role, "Покажи обложку альбома.", payload={"history_scope": author})
    plugin.learning_start(Event("turn.start", {
        "scope": "default", "session": "desk", "role": "admin", "turn_id": "other",
        "text": "Нет, я просил другую обложку.", "history_id": history, "history_scope": scope,
    }))
    assert result(plugin) == expected
    assert plugin.learning.get(key)["status"] == ("retired" if expected == "failed" else "validated")


def test_explicit_failure_still_overrides_an_inferred_confirmation(applied):
    plugin, key = applied
    send(plugin, "Да, получилось!", "accepted")
    assert result(plugin) == "helped"
    send(plugin, "/lesson feedback apply failed", "explicit")
    assert result(plugin) == "failed"
    assert plugin.learning.get(key)["status"] == "retired"


@pytest.mark.parametrize("trigger,other,related", [
    ("Проверь каталог стикеров", "Проверь погоду в Омске", "Покажи все стикеры"),
    ("Найди треки Эвтерпы", "Найди магазины на карте", "Покажи трек"),
    ("Сделай чистый рендер WAV", "Сделай таблицу расходов", "Проверь WAV"),
    ("Покажи мои проекты", "Покажи мои фотографии", "Найди проект"),
    ("Check the sticker catalog", "Check the weather in Lisbon", "Show my sticker catalog"),
    ("Make a song", "Make a video", "Review my song"),
    ("Review my playlist", "Show my calendar", "List every playlist"),
    ("查看 贴纸目录", "查看 明天的天气", "请查看贴纸目录"),
    ("ステッカー一覧 確認", "天気予報 確認", "ステッカー一覧を確認してください"),
])
def test_shared_request_words_do_not_apply_or_retire_an_unrelated_lesson(
    tmp_path, trigger, other, related,
):
    store = Store(tmp_path / "review.db")
    try:
        store.open_session("desk", scope="default")
        db = Learning(store)
        obs = db.observe(Outcome("seen", "default", "desk", "base", None, "tool", "validated",
                                 [{"ref": "desk:base"}], "Observed", "", 1))
        lid = db.propose("default", trigger, "ONLY-FOR-THIS-TASK", "", [obs])
        assert db.review(lid, "default", accept=True, source="owner")
        plugin = MemoryPlugin.__new__(MemoryPlugin)
        plugin.store, plugin.learning = store, db
        plugin._learning_turns = {}
        plugin._semantic = lambda *args: []

        def ask(turn, text):
            send(plugin, text, turn)
            store.log("desk", "user", text)
            ctx = {"scope": "default", "session": "desk", "role": "admin", "turn_id": turn}
            event = Event("prompt.build", {**ctx, "said": text, "tail": []})
            plugin.learning_prompt(event)
            plugin.learning_used(Event("model.used", ctx))
            store.log("desk", "assistant", "Ответ.")
            plugin.learning_end(Event("turn.end", ctx))
            return "ONLY-FOR-THIS-TASK" in str(event.data["tail"])

        assert not ask("other", other)
        assert not db.db.execute("SELECT 1 FROM learning_applications").fetchone()
        ask("other-reply", "Это неверно.")
        assert db.get(lid)["status"] == "validated"
        assert ask("relevant", related)
        ask("correction", "Это неверно.")
        assert db.get(lid)["status"] == "retired"
        assert not ask("again", related)
        assert [tuple(r) for r in db.db.execute(
            "SELECT turn_id,result FROM learning_applications")] == [("relevant", "failed")]
    finally:
        store.db.close()


def test_command_overlap_does_not_hide_a_semantic_match(applied):
    plugin, original = applied
    db = plugin.learning
    obs = db.observe(Outcome("second", "default", "desk", "second", None, "tool", "validated",
                             [{"ref": "desk:second"}], "Another task", "", 2))
    other = db.propose("default", "Найди погоду", "Сверить прогноз", "", [obs])
    assert db.review(other, "default", accept=True, source="owner")
    plugin._semantic = lambda *args: [(0.95, "lesson", original, "")]
    results = plugin.relevant_lessons("Найди наклейки", "default")
    assert [r["id"] for r in results] == [original]
