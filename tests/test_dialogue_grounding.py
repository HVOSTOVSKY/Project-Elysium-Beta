"""Test ordinary chat without relying on a particular model."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from ely.core.context import ContextManager
from ely.core.dialogue import dialogue_note
from ely.core.llm import Reply
from ely.core.temporal import contact_note
from ely.kernel import Config

NOW = datetime(2027, 1, 1, 14, 43).timestamp()


def note(text, *history):
    agent = SimpleNamespace(
        session_id="local", history_id="local", history_scope="default", scope="default",
        russian=True, store=None, messages=[
            {"role": role, "content": value, "t": NOW - 60 * (len(history) - i)}
            for i, (role, value) in enumerate(history)])
    return dialogue_note(agent, text, NOW)


def test_return_does_not_promote_unrelated_last_pair():
    text = note("А если на последнем снимке останется его подпись?",
                ("user", "Подпись на снимке принадлежит Павлу."),
                ("assistant", "Возможно, он фотограф."),
                ("user", "Я съел бутерброд."), ("assistant", "Бери второй!"))
    assert "бутерброд" not in text and "Бери второй" not in text
    assert "Павлу" in text and "фотограф" not in text


def test_preference_question_and_decision():
    text = note("Напомни, что я в итоге решил для развязки?",
                ("user", "А если сделать развязку на корабле?"),
                ("assistant", "Можно добавить в развязку ещё пожар."),
                ("user", "В развязке пусть будет только звонок. Без реплик."),
                ("assistant", "Отлично, и пожар за кадром."),
                ("user", "А я пока пойду погуляю."))
    assert "только звонок" in text and "Без реплик" in text
    assert "пожар" not in text and "на корабле" not in text
    assert "предложен" in text.lower()


def test_speaker_question_preserves_original_proposal():
    text = note("Прыжок с крыши это я решил или ты предложила?",
                ("user", "Мне нужна концовка."),
                ("assistant", "Можно добавить прыжок с крыши."),
                ("user", "Я пока подумаю."), ("assistant", "Да, подумай."))
    assert "Элиза" in text and "прыжок с крыши" in text
    assert "подтвержд" in text.lower()


def test_event_time_is_not_a_new_fact():
    text = note("Он теперь думает, что я на него злюсь. Когда мы договорились?",
                ("user", "С соседом идём в музей в среду."),
                ("user", "Ну да, выйти из дома в шесть утра — мечта 🙃"),
                ("assistant", "Ты вчера лёг поздно."))
    assert "выйти из дома в шесть утра" in text and "лёг" not in text
    assert "действи" in text.lower() and "среду" in text


def test_elapsed_time_keeps_real_weekday_and_interval_separate():
    text = contact_note([NOW - 4 * 86400], NOW, "Как давно меня не было?")
    assert "понедельник" in text.lower() and "4 дня" in text
    assert "длительность" in text.lower()


@pytest.mark.parametrize("words", [
    "Не хочу сейчас разбирать, кто виноват. Просто грустно.",
    "Пожалуйста, без советов, просто выслушай.",
    "Посидим так немного.",
])
def test_listen_does_not_reinforce_previous_diagnosis(words):
    text = note(words, ("user", "Забраковали щит."),
                ("assistant", "Тебе больно потому что он плохой."))
    assert "плохой" not in text and "совет" in text.lower()
    assert "причин" in text.lower()


@pytest.mark.parametrize("words", [
    "Переведи «просто выслушай» на чешский.",
    "Не хочу больше молчать, дай совет.",
    "Просто объясни причины ошибки в отчёте.",
    "Новая тема. Почему часы отстают?",
])
def test_does_not_suppress_real_requests(words):
    assert not note(words, ("user", "Есть идея."), ("assistant", "Расскажи!"))


def test_explicit_request_overrides_previous_silence():
    prior = [("user", "Хочу просто выговориться, без советов."), ("assistant", "Я рядом.")]
    assert "совет" in note("Серьёзно обидно.", *prior).lower()
    assert "совет" not in note("Теперь скажи, как мне лучше поступить?", *prior).lower()


def test_unsupported_premise_and_brevity():
    assert "неизвест" in note("А кто написал партитуру для оперы?").lower()
    assert "одн" in note("Скажи в одной фразе, что выбрали?").lower()


def compact(answer, *, finish="stop", extra=()):
    calls = []

    def chat(messages, **kwargs):
        calls.append(messages)
        return Reply(content=answer, finish=finish)

    ctx = ContextManager(SimpleNamespace(chat=chat, count=len), Config(locale="ru"))
    ctx.keep_last, ctx.keep_user_turns, ctx.keep_first, ctx.tail_share = 2, 1, 1, 0
    source = [
        {"role": "system", "content": "Инструкция"},
        {"role": "user", "content": "Нашёл снимок тёти с дачи. На нём она рисует акварелью.", "t": NOW - 86400},
        {"role": "assistant", "content": "Может, подарим тёте альбом?"},
        {"role": "user", "content": "Нет, я решил подарить набор кистей."},
        *[{"role": "assistant", "content": "С удовольствием продолжу обсуждать эту тему."} for _ in range(10)],
        *extra,
        {"role": "user", "content": "Вернёмся к этому позже."},
        {"role": "assistant", "content": "Хорошо."},
    ]
    result, _ = ctx.compact(source)
    assert result[-2:] == source[-2:]
    return source, result, calls


def test_extracts_only_original_words_and_speaker():
    source, result, calls = compact("[1,2,3]")
    assert result is not source and len(result) < len(source)
    assert "номера" in calls[0][0]["content"]
    summary = result[1]["content"]
    assert "Человек" in summary and "Элиза" in summary
    assert "31.12.2026" in summary and "сама" not in summary
    assert "рисует акварелью" in summary and "набор кистей" in summary
    assert "Может, подарим тёте альбом?" in summary


@pytest.mark.parametrize("bad", ["Тётя переехала в Париж", "[0,999,1]", '["пожар", 2]', "[true]"])
def test_summary_does_not_import_unverified_prose_or_broken_ids(bad):
    source, result, _ = compact(bad)
    assert result is source


def test_cut_off_summary_keeps_original():
    source, result, _ = compact("[1,2]", finish="length")
    assert result is source


def test_preserves_later_correction_even_if_model_omits_it():
    _, result, _ = compact("[1,2]")
    assert "набор кистей" in result[1]["content"]


def test_schedule_question_skips_other_threads():
    prior = [("user", "Я решил озаглавить книгу «Север»."),
             ("user", "Мы с другом пойдём за гитарой в пятницу."),
             ("user", "Сегодня сдал отчёт.")]
    text = note("А за гитарой-то в какой день идти?", *prior)
    assert "пятницу" in text and "отчёт" not in text
    text = note("Он решил, что я огорчён. На какой день мы договорились?", *prior)
    assert "пятницу" in text and "Север" not in text


def test_author_question_quotes_specific_suggestion():
    text = note("А фокус с монетой это я решил или ты предложила?",
                ("assistant", "Хороший ход. " * 22 + "Можно добавить фокус с монетой. " + "Интересно. " * 26),
                ("user", "Даже не знаю."),
                ("assistant", "Ты хочешь фокус с монетой?"))
    assert "Можно добавить фокус с монетой" in text


def test_when_topic_switch_includes_explicit_boundary():
    assert "совет" in note("Сменим тему. Выслушай меня без советов.").lower()


def test_no_previous_listening_request_after_long_pause():
    agent = SimpleNamespace(session_id="local", history_id="local", history_scope="default", scope="default",
                            russian=True, store=None, messages=[
                                {"role": "user", "content": "Посидим молча.", "t": NOW - 86400}])
    assert "просит" not in dialogue_note(agent, "Сегодня я устал.", NOW)


def test_current_request_is_not_inherited_by_arbitrary_question():
    assert "Планы" not in note("Когда ты читаешь, представляешь голоса героев?",
                               ("user", "Книгу в два раза дешевле купил."))


def test_same_name_in_story_and_real_life():
    text = note("Теперь я на работе. Кстати, Никита звонил.",
                ("user", "В моём рассказе Никита — музыкант."),
                ("assistant", "Пусть Никита играет на трубе."))
    assert "имя" in text.lower() and "трубе" not in text


def test_swap_is_a_correction_not_a_suggestion():
    text = note("Стоп, я наоборот сказал. Саша пишет, а Миша читает.",
                ("user", "Саша читает, Миша пишет."))
    assert "поправк" in text.lower() and "Саша читает" not in text


def test_unrelated_old_choice_is_not_evidence():
    text = note("Я решил, какой взять чемодан?", ("user", "Я решил взять кота из приюта."))
    assert "кота" not in text


def test_weekday_in_question_has_calendar_anchor():
    text = note("Мы на какой день договорились?", ("user", "На каток идём в воскресенье."))
    assert "пятница" in text and "суббота" in text and "02.01.2027" in text
    assert "воскресенье" in text and "каток" in text


def test_recap_separates_what_if_from_final_choice_across_topic_switch():
    text = note("Напомни, как мы назвали рассказ и что я в итоге решил?",
                ("user", "А если героиня откроет окно?"),
                ("assistant", "Пусть за окном виднеется мост."),
                ("user", "Вместо длинной речи пусть будет одна строчка и тишина."),
                ("user", "Гулять идём в субботу."))
    assert "откроет окно" in text and "строчка" in text and "мост" not in text
    assert "субботу" not in text and "вопрос" in text.lower()


def test_short_choice_keeps_options_across_long_gap():
    text = note("Как мы в итоге назвали спектакль?",
                ("user", "Что лучше, «Письмо» или «Полёт»?"),
                ("assistant", "Я бы выбрала «Письмо»."),
                ("user", "Всё-таки второе. Оно короче."),
                ("user", "Пойду пока в магазин."))
    assert "«Письмо»" in text and "«Полёт»" in text and "второе" in text
    assert "магазин" not in text and "Я бы" not in text


def test_ask_which_day_does_not_override_newer_reschedule():
    text = note("Когда мне теперь на экзамен?",
                ("user", "Экзамен по физике в среду."),
                ("user", "Перенесли на пятницу, оказывается."))
    assert "пятницу" in text and ("среду" not in text or text.index("среду") < text.index("пятницу"))


def test_newly_declared_hypothesis_not_treated_as_final_decision():
    text = note("Про дождь я только спросил. Что в итоге точно решено?",
                ("user", "А если пойдёт дождь?"), ("user", "Оставляем рассвет."))
    assert "рассвет" in text and "Это обсуждение возможности" not in text


def test_verify_specific_draft_against_user_choices_only():
    from ely.core.dialogue_focus import review_request
    prior = [
        {"role": "user", "content": "Дать название «Север» или «Юг»?"},
        {"role": "assistant", "content": "Лучше «Север», там горы."},
        {"role": "user", "content": "Всё-таки второе."},
        {"role": "user", "content": "А если добавить снегопад?"},
        {"role": "assistant", "content": "Да, будет снегопад и гроза."},
        {"role": "user", "content": "Передумал. Пусть будет одна звезда."},
    ]
    question = "Напомни, как мы назвали пьесу и что я в итоге решил?"
    draft = "«Юг», снегопад и одна звезда."
    result = review_request(question, draft, prior)
    assert result and "снегопад" not in result and "гроза" not in result
    assert "одна звезда" in result and "«Юг»" in result and "второе" in result
    assert not review_request(question, "«Юг» и одна звезда.", prior)
    assert not review_request("А что думаешь?", draft, prior)
    assert not review_request(question, draft, prior + [
        {"role": "user", "content": "Да, снегопад оставляем."}])
    assert not review_request(question, draft, prior + [
        {"role": "user", "content": "Да, так и сделаем."}])


def test_recap_does_not_drop_the_question_about_authorship():
    from ely.core.dialogue_focus import review_request
    assert not review_request("Это я решил или ты предложила?", "Над морем закат.", [
        {"role": "user", "content": "А если в конце закат?"},
        {"role": "user", "content": "Пусть будет силуэт."}])


def test_actual_rewrite_uses_only_choices_and_skips_failure():
    import time
    from threading import Event

    from ely.core.dialogue import checked_recap
    question = "Что я в итоге решил?"
    draft = "Корабль в тумане."
    messages = [{"role": "user", "content": "А если будет туман?"},
                {"role": "user", "content": "Пусть будет один корабль."},
                {"role": "user", "content": question}]
    calls = []
    result = Reply(content="Один корабль.", finish="stop")

    def chat(prompt, **kwargs):
        calls.append((prompt, kwargs))
        return result

    agent = SimpleNamespace(messages=messages, abort=Event(), _turn_deadline=time.monotonic()+30,
                            llm=SimpleNamespace(chat=chat))
    assert checked_recap(agent, question, draft) == result.content
    assert len(calls) == 1 and "туман" not in str(calls) and calls[0][1]["tools"] == []
    assert checked_recap(agent, question, result.content) == result.content and len(calls) == 1
    result.finish = "length"
    assert checked_recap(agent, question, draft) == draft
    agent.abort.set()
    assert checked_recap(agent, question, draft) == draft and len(calls) == 2


def test_named_action_is_not_a_request_for_all_recent_choices():
    text = note("Как я в итоге решил подписать открытку для Лены?",
                ("user", "Поправка про открытку. Назову «Ветер»."),
                ("user", "Пусть в кадре останется актёр."),
                ("user", "А если будет дождь?"))
    assert "Ветер" in text and "актёр" not in text and "дождь" not in text
    unrelated = note("Как я в итоге решил подписать открытку для Лены?",
                     ("user", "Пусть в кадре останется актёр."))
    assert "актёр" not in unrelated


@pytest.mark.parametrize("text,only", [
    ("Я вернулся :) Сколько я тебе не писал?", True),
    ("Давно мы с тобой не общались?", True),
    ("Привет! Сколько времени прошло с последнего сообщения?", True),
    ("Давно мы не общались про ремонт?", False),
    ("Когда я тебе писал про экскурсию?", False),
    ("Я вернулся. Сколько мы не общались? И что там со сценарием?", False),
    ("Сколько времени я не писал музыку?", False),
])
def test_only_standalone_elapsed_request_skips_unrelated_plans(text, only):
    from ely.core.loop import Agent
    head = [{"role": "system", "content": "Правила беседы."},
            {"role": "user", "content": "Завтра еду в горы на пять дней."},
            {"role": "assistant", "content": "Тогда до встречи."}]
    messages = head + [{"role": "user", "content": text}]
    agent = SimpleNamespace(_tail=contact_note([NOW - 3 * 86400], NOW, text), _words_last=True)
    sent = Agent._with_tail(agent, messages)
    assert ("горы" not in str(sent)) == only
    assert sent[0] == head[0] and sent[-1]["content"].endswith(text)
    assert "3 дня" in sent[-1]["content"]
    assert messages[:-1] == head and messages[-1]["content"] == text
