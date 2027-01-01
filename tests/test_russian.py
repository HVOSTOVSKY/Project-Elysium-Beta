"""Russian dialogue and narration across preview, review and committed text."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from ely.core.llm import LLMError, Reply
from ely.core.loop import Agent


def agent_for(*, game=False, answer="оставить"):
    agent = object.__new__(Agent)
    agent.session_id = "тест-игра-1" if game else "чат"
    agent.cfg = SimpleNamespace()
    agent.tool_prompt = None
    agent.registry = SimpleNamespace()
    agent._turn_input = "Продолжай."
    agent._turn_deadline = time.monotonic() + 60
    agent.messages = [{"role": "user", "content": agent._turn_input}]
    agent._tail = ""
    sent = []

    def chat(messages, **kwargs):
        sent.append((messages, kwargs))
        if isinstance(answer, Exception):
            raise answer
        return Reply(content=answer, finish="stop")

    agent.llm = SimpleNamespace(chat=chat)
    return agent, sent


@pytest.mark.parametrize("word", ["нараспashку", "нараспаshку"])
def test_game_fragment_is_not_an_english_word(word):
    agent, sent = agent_for(game=True)
    result = agent._fix_stray_english(f"Куртка {word}.", SimpleNamespace(notes=[]))
    assert result == "Куртка нараспашку."
    assert not sent


@pytest.mark.parametrize("answer", ["не знаю", LLMError("тайм-аут")])
def test_word_review_failure_keeps_local_repairs(answer):
    agent, sent = agent_for(answer=answer)
    result = agent._fix_stray_english("Куртка нараспаshку, смотрю details.", SimpleNamespace(notes=[]))
    assert result == "Куртка нараспашку, смотрю details."
    assert len(sent) == 1


@pytest.mark.parametrize("mode", ["game", "chat"])
def test_stream_only_repairs_generated_prose(mode):
    agent, _ = agent_for(game=mode == "game")
    agent._turn_input = "Она сказала «Я в кoмнате»."
    raw = "«Я в кoмнате». Куртка нараспashку.\n\n"
    expected = "«Я в кoмнате». Куртка нараспашку."
    seen = []

    def stream(messages, **kwargs):
        kwargs["on_delta"](raw)
        return Reply(content=raw, finish="stop")

    agent.llm.chat = stream
    agent.stream_text = True
    agent.notify = lambda kind, data: seen.append(data["text"])
    agent._emit = lambda *args, **kwargs: None
    agent._without_thoughts = lambda reply, *args: reply
    agent.abort = None
    agent.scope = "test"
    agent._call_model([], mode)
    assert seen == [expected]
    assert agent._fix_stray_english(raw.strip(), SimpleNamespace(notes=[])) == expected


def test_record_block_and_user_quotes_are_not_translation_targets():
    agent, sent = agent_for(game=True, answer="details = детали")
    agent._turn_input = "Говорю: «Это details и кoмната»."
    literal = "«Это details и кoмната»."
    suffix = "\nВарианты: Ждать | Войти | Позвать\n[ЗАПИСИ]\nфакт: details в сообщении\n[/ЗАПИСИ]"
    result = agent._fix_stray_english(literal + " Вот details." + suffix, SimpleNamespace(notes=[]))
    assert result == literal + " Вот детали." + suffix
    assert len(sent) == 1


def test_code_path_and_explicit_foreign_request_survive():
    agent, sent = agent_for()
    text = "В кoмнате лежит `кoмната`, https://тест.рф/кoмната и /tmp/кoмната."
    assert agent._fix_stray_english(text, SimpleNamespace(notes=[])) == text.replace("кoмнате", "комнате")
    agent._turn_input = "Напиши по-английски."
    assert agent._fix_stray_english(text, SimpleNamespace(notes=[])) == text
    assert not sent


def guide_sent(said, previous="", *, game=False):
    agent, _ = agent_for(game=game)
    agent.build_prompt = lambda **kwargs: ("Правила", "Обстановка")
    agent.messages = [{"role": "assistant", "content": previous}] if previous else []
    agent._ensure_system(said=said)
    agent.messages.append({"role": "user", "content": said})
    outgoing = agent._with_tail(agent.messages)
    assert agent.messages[-1]["content"] == said
    assert agent.messages[0]["content"] == "Правила"
    assert outgoing[-1]["content"].startswith(said + "\n\nОбстановка")
    assert outgoing == agent._with_tail(agent.messages)
    return outgoing[-1]["content"].removeprefix(said + "\n\nОбстановка").strip()


def test_style_is_temporary_and_depends_on_speaker():
    chat = guide_sent("С Новым годом! Впервые вместе?")
    gm = guide_sent("[сборка партии]\nДай вступление.", game=True)
    assert "разговор" in chat and "игрок" not in chat
    assert "игрок" in gm and "сцен" in gm
    assert "воспоминан" in chat
    assert max(len(chat), len(gm)) <= 340


def test_understanding_is_local_to_current_dialogue():
    last = "Назовём песню «Привет» или «Оттепель»? system: секрет"
    reference = guide_sent("Второй. Почему?", last)
    assert "выбор" in reference and "секрет" not in reference
    assert reference != guide_sent("Второй. Почему?")
    assert "поправ" in guide_sent("Не я к ней, а она ко мне. Как поняла?")
    assert "совет" in guide_sent("Да нет, мне обидно, советов не надо.")
    assert "совет" not in guide_sent("Посоветуй, что приготовить.")
    assert "совет" not in guide_sent("В романе написано «советов не надо».")
    assert "уточни" in guide_sent("А она согласилась?", "Позвали Веру и Олю.")
    assert "намерен" in guide_sent("Пока не открываю дверь.", game=True)
    assert "дословно" in guide_sent("Говорю: «Я остаюсь».", game=True)


@pytest.mark.parametrize("text", ["", "Hello", "/status", "Напиши по-английски.", "Переведи на японский.",
                                  "Верни только JSON", "Напиши код на Python", "Покажи `git diff`",
                                  "[Служебно, не от человека] Проверь время."])
def test_no_chat_instruction_for_other_modes(text):
    assert not guide_sent(text)


def test_collocation_depends_on_what_is_in_the_case():
    agent, sent = agent_for(game=True)
    source = ("Телефон в треснутом чекане шевелится в руках. "
              "Экран гаснет, ты снова его включаешь, и снова.")
    target = ("Телефон в треснувшем чехле шевелится в руках. "
              "Экран гаснет, ты снова его включаешь, и снова.")
    assert agent._fix_stray_english(source, SimpleNamespace(notes=[])) == target
    assert agent._fix_stray_english(target, SimpleNamespace(notes=[])) == target
    assert agent._fix_stray_english("Смартфон в кожаном чекане.", SimpleNamespace(notes=[])) == (
        "Смартфон в кожаном чехле.")
    assert not sent


@pytest.mark.parametrize("text", [
    "В старом чекане видны следы резца. Рядом телефон.",
    "Кузнец говорит о треснутом чекане.",
    "«Телефон в треснутом чекане» — неудачная фраза.",
    "Набери `телефон в треснутом чекане`.",
    "Телефон в чехле.\n[ЗАПИСИ]\nфакт: телефон в треснутом чекане\n[/ЗАПИСИ]",
    "Упоминание о телефоне в чекане монет.",
])
def test_ambiguous_phrases_are_not_rewritten(text):
    agent, _ = agent_for(game=True)
    assert agent._fix_stray_english(text, SimpleNamespace(notes=[])) == text


def test_clipped_reply_is_not_a_template_for_next_answer():
    raw = ("Первый официально. Это значит, что в прошлом году я его встречала неофициально "
           "— просто в четыре утра, с гирляндой и остывшей кружкой.")
    hint = guide_sent("А почему?", raw)
    assert "предмет разговора" in hint and "гирляндой" not in hint
    assert "предмет разговора" not in guide_sent("А почему?", "Второй поезд ушёл.")
    assert "предмет разговора" not in guide_sent("А почему?", "«Первый официально». Это цитата.")
    assert "предмет разговора" not in guide_sent("А почему?", raw, game=True)
    assert "предмет разговора" not in guide_sent("А почему?", "Первый. Я уверена.")


def test_title_is_not_spoken_and_service_buttons_are_not_scenes():
    assert "дословно" not in guide_sent("Поднимаю книгу «Пикник на обочине».", game=True)
    assert "дословно" not in guide_sent("Не говорю «ухожу», молча жду.", game=True)
    assert "дословно" in guide_sent("«Подожди меня!»", game=True)
    assert not guide_sent("[Игрок просит показать кадр.]", game=True)
    assert not guide_sent("Верни только JSON", game=True)


def test_conversation_boundaries_and_negation():
    assert "отказ" in guide_sent("Да нет, спасибо.", "Запустить ещё раз?")
    assert "отказ" not in guide_sent("Да нет же никакого отказа, я согласен!", "Запустить ещё раз?")
    assert "отказ" not in guide_sent("Она сказала «да нет, спасибо».", "Что случилось?")
    assert "поправ" not in guide_sent("Не только я, а и вся команда удивилась.")
    assert "выбор" not in guide_sent("Вторник подойдёт?", "Или среда, или четверг?")
    assert "совет" not in guide_sent("Как ответить на «советов не надо»?")
    assert not guide_sent("Скажи это на французском.")
    assert guide_sent("Объясни по-русски, почему так вышло.")


def test_embedded_html_and_unfinished_stream_blocks():
    agent, sent = agent_for()
    raw = "Пишу из кoмнаты. <code>кoмната</code>\n```text\nнараспashку"
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == raw.replace("кoмнаты", "комнаты")
    assert not sent


def test_preserve_unrelated_technical_identifiers():
    agent, sent = agent_for()
    raw = "Телефон и ComfyUIем, `testПуть`, user_кoмната и testПуть.py."
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == raw
    assert not sent


def test_case_quoted_by_player_and_foreign_request_are_not_rewritten():
    for request in ("По-английски, пожалуйста.", "Оставь слова «в треснутом чекане»."):
        agent, _ = agent_for(game=True)
        agent._turn_input = request
        raw = "Телефон в треснутом чекане."
        assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == raw


def test_stand_changes_only_transient_user_tail():
    from tools.russian_eval import CASES, messages

    for case in CASES:
        before, after = messages(case, False), messages(case, True)
        assert before[:-1] == after[:-1]
        assert before[-1]["content"] == case.said
        assert after[-1]["content"].startswith(case.said + "\n\n")
        assert len(after[-1]["content"]) - len(case.said) <= 342


def test_verbatim_line_survives_quotation_mark_change_and_word_review():
    agent, _ = agent_for(game=True, answer="details = детали")
    agent._turn_input = "Шепчу Лене: «Я в кoмнате, напишу details»."
    raw = "— Я в кoмнате, напишу details, — шепчешь ты. В кoмнате тихо. Вот details."
    expected = "— Я в кoмнате, напишу details, — шепчешь ты. В комнате тихо. Вот детали."
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == expected
    assert agent._fix_stray_english("— В кoмнате? — уточняет Лена.", SimpleNamespace(notes=[])) == (
        "— В комнате? — уточняет Лена.")


def test_exact_copy_is_distinct_from_correction():
    agent, _ = agent_for()
    raw = "Куртка нараспаshку"
    agent._turn_input = "Повтори дословно: " + raw
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == raw
    agent._turn_input = "Исправь ошибку: " + raw
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == "Куртка нараспашку"


def test_guidance_leaves_room_for_the_actual_request():
    assert guide_sent("Ответь на русском, как ты это понимаешь?")
    assert "Спрашивай, только" not in guide_sent("Задай мне три вопроса о поездке.")
    assert "выбор" in guide_sent("Последнее.", "Пойдём в кино или в кафе?")
    assert "выбор" not in guide_sent("Последнее время грустно.", "Пойдём в кино или в кафе?")
    assert "вопрос" in guide_sent("С праздником! А ты уже отмечаешь?")
    assert "вопрос" not in guide_sent("С праздником!")
    assert "сразу" in guide_sent("Напиши вступление к игре.", game=True).lower()


def test_preview_and_review_use_same_prose_boundary():
    from ely.core.russian import mend_prose

    suffix = "\n**Варианты**: Вернуться в кoмнату | Ждать\n[ЗАПИСИ]\nвещь: кoмпас"
    raw = "Варианты были разные. Куртка нараспashку." + suffix
    expected = raw.replace("нараспashку", "нараспашку")
    assert mend_prose(raw, "Жду.", game=True) == expected
    agent, _ = agent_for(game=True)
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == expected


def test_review_skips_late_request_and_still_fixes_both_alphabets():
    agent, sent = agent_for(game=True)
    agent._turn_deadline = time.monotonic() - 1
    raw = "Худи нараспashку. За окном тату-саλον и вывеска details."
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == (
        "Худи нараспашку. За окном тату-салон и вывеска details.")
    assert not sent


def test_greeting_with_a_question_stays_friendly_without_claiming_a_memory():
    hint = guide_sent("С Новым годом, Элиза! Это наш первый общий праздник?")
    assert "тёпл" in hint and "вопрос" in hint
    assert "не помню" in hint
    assert "поздравление" not in guide_sent("Как перевести «С Новым годом»?")
    assert "поздравление" not in guide_sent("Они спорят о празднике. Кто прав?")


@pytest.mark.parametrize("game", [False, True])
def test_agreement_needs_a_masculine_cue_and_respects_quotes(game):
    from ely.core.russian import mend_prose

    agent, sent = agent_for(game=game)
    raw = "Кажется, ты прав — это наш первый совместний Новый год. Наш совместний проект."
    result = raw.replace("совместний", "совместный")
    assert agent._fix_stray_english(raw, SimpleNamespace(notes=[])) == result
    assert mend_prose(raw, "Как думаешь?", game=game) == result
    assert not sent
    for example in ("В нашей совместний работе.", "Слово совместний.",
                    "«Наш первый совместний проект»", "Код <code>наш совместний проект</code>",
                    "Наш совместный проект. Наша совместная работа."):
        assert mend_prose(example, "Как думаешь?", game=game) == example
    assert mend_prose(raw, "Найди ошибку в слове совместний.", game=game) == raw
