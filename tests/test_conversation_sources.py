"""Check the provenance of facts recalled in chat."""
import pytest

from ely.app import App
from ely.core.llm import Reply
from ely.kernel import Config


@pytest.fixture
def chat(tmp_path, monkeypatch):
    cfg = Config(locale="ru")
    cfg.plugins.dirs = [str(tmp_path / "empty")]
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    app = App(cfg)
    agent = app.agent(session_id="test-voice", scope="test")
    calls = []
    monkeypatch.setattr(app.llm, "count", lambda s: len(str(s)) // 3)

    def respond(messages, **kwargs):
        calls.append(messages)
        return Reply(content="Поняла.", finish="stop")

    monkeypatch.setattr(app.llm, "chat", respond)

    def send(question, *pairs):
        agent._ensure_system(said="Привет")
        for item in pairs:
            for role, text in zip(("user", "assistant"), item, strict=True):
                agent._append({"role": role, "content": text})
        before = list(agent.messages)
        agent.ask(question, preset="chat")
        assert agent.messages[1:len(before)] == before[1:]
        assert agent.messages[-2]["content"] == question
        assert calls[-1][-1]["content"].endswith(question)
        return "\n".join(m["content"] for m in calls[-1] if m["role"] in ("user", "assistant"))

    try:
        yield send
    finally:
        app.close()


def test_name_after_change_of_scene_does_not_resurrect_fiction(chat):
    prior = [("В моём рассказе Тимур служит на дирижабле.", "Может, он изобретатель?"),
             ("Я пока на улице, пёс в луже искупался.", "Отмывать будешь?")]
    view = chat("Сушу его. Тимур ещё видео попросил.", *prior)
    assert "пёс" in view and "дирижабле" not in view and "изобретатель" not in view
    assert "уточни" in view
    assert "дирижабле" in chat("Вернёмся к рассказу, какие повороты сюжета предложишь?")


def test_name_inside_same_scene_and_new_creative_requests_keep_context(chat):
    prior = [("В моём романе Тимур выходит из пещеры.", "И замечает надпись."),
             ("Тимур в этот момент один.", "Предлагаю добавить ворона.")]
    assert "ворона" in chat("Как Тимур поговорит с ним? Предложи диалог.", *prior)


def test_check_roles_excludes_model_inventions(chat):
    view = chat("Кто сейчас за рулём и что делает её напарник? Не хочу перепутать.",
                ("Лика рулит, Стас рядом.", "Пусть он чинит рацию."),
                ("Я наоборот сказал. За рулём Стас, Лика держит карту.", "А Стас в шлеме."))
    assert "За рулём Стас" in view and "держит карту" in view
    assert "рацию" not in view and "шлеме" not in view


def test_recap_retains_chosen_option_but_not_model_scene(chat):
    view = chat("Напомни, как мы это назвали и чем я в итоге решил закончить?",
                ("Как лучше — «Море» или «Песок»?", "Я за первый."),
                ("Всё-таки второе.", "Тогда пусть в финале исчезнут следы."),
                ("А если в конце гроза?", "И можно добавить колокол."),
                ("Передумал. Пусть останется только шум ветра.", "Колокол оставим за кадром."))
    assert "Песок" in view and "второе" in view and "только шум ветра" in view
    assert "следы" not in view and "колокол" not in view.lower() and "гроза" not in view


def test_change_of_mind_does_not_turn_an_idea_into_a_joint_choice(chat):
    view = chat("Я передумал. Пусть будет одна деталь, красный шарф.",
                ("А если она в берете?", "Пусть ещё несёт скрипку."))
    assert "скрипку" not in view and "поправк" in view.lower()


def test_date_request_does_not_explain_the_person(chat):
    view = chat("А мы за книгой в какой день? Я запутался.",
                ("За книгой в среду.", "Отлично."),
                ("На работе аврал.", "Тебе сейчас нелегко."))
    assert "среду" in view and "аврал" not in view and "нелегко" not in view


def test_missing_negative_suggestion_is_not_its_opposite(chat):
    view = chat("Она не поднимет флаг — это я решил или ты предложила?",
                ("Флаг будет на мачте.", "Можно сделать так, что она поднимает флаг."),
                ("Решил оставить чаек.", "Тогда ещё туман."))
    assert "поднимает флаг" not in view and "туман" not in view
    assert "подтверждения нет" in view.lower()


def test_attribution_retains_actual_proposal(chat):
    view = chat("Она не поднимет флаг — это я решил или ты предложила?",
                ("Флаг будет на мачте.", "Пусть она так и не поднимает флаг."),
                ("Я пока подумаю.", "И ещё туман."))
    assert "не поднимает флаг" in view and "Элиза" in view and "туман" not in view


def test_title_question_respects_the_scope_of_a_negative(chat):
    view = chat("У меня уже есть бирка. Как я в итоге решил подписать альбом?",
                ("Никаких узоров на обложке, только от руки.", "И без ленточек."),
                ("Альбом назову «Осень».", "Тогда бирку не надо."))
    assert "Осень" in view and "от руки" in view
    assert "ленточек" not in view and "бирку не надо" not in view


def test_multiple_active_roles_keep_later_revisions(chat):
    view = chat("Обратно в столовую. Что у нас там ищут, кто играет и что в итоге досталось Марине?",
                ("В столовой Ася ищет монетку.", "Марина может заниматься костюмами."),
                ("Нет, пусть она ищет ключ.", "Марина наверняка будет смеяться."),
                ("Марина в итоге отвечает за звук, играю я.", "Тогда ещё понадобится гримёр."))
    assert "ищет ключ" in view and "отвечает за звук" in view
    assert all(s not in view for s in ("костюмами", "смеяться", "гримёр"))


def test_two_part_authorship_retrieves_older_confirmed_choices(chat):
    view = chat("А запуск ракеты это я решил или ты предложила? Что я вообще успел утвердить?",
                ("Выбрать «Туман» или «Лес»?", "Мне нравится «Туман»."),
                ("Беру второе.", "И поставим на опушке башню."),
                ("Пусть всё закончится звоном будильника.", "Бросим ещё кубик."),
                *[("Мы ещё болтаем.", "Да.") for _ in range(10)])
    assert "подтверждения нет" in view.lower() and "будильника" in view
    assert "Лес" in view and "второе" in view and "башню" not in view


def test_follow_up_does_not_replace_choice_with_unrelated_option(chat):
    prior = [("Какой плакат выберем, синие линии или оранжевый круг?", "Круг!"),
             ("Всё-таки второе.", "Берём круг."),
             ("Вернёмся к книге. Последняя страница пусть будет белой.", "Добавим портрет?")]
    view = chat("Что тогда с последней страницей точно решено?", *prior)
    assert "белой" in view and "портрет" not in view and "круг" not in view


def test_multiple_meanings_or_action_requests_keep_the_context(chat):
    view = chat("Напомни, на какой день мы договорились, и объясни, как доехать?",
                ("Мы едем на рынок в субботу.", "На автобусе от сквера."))
    assert "сквера" in view


def test_proposal_can_be_explicitly_accepted(chat):
    view = chat("Прогулку по мосту это я решил или ты предложила?",
                ("Куда дальше?", "Можно добавить прогулку по мосту."),
                ("Да, так и сделаем.", "И нарисуем горы."))
    assert "Да, так и сделаем" in view and "прогулку по мосту" in view
    assert "нарисуем" not in view


def test_recall_result_keeps_the_same_fact_check_without_unrelated_transcript():
    from types import SimpleNamespace

    from ely.core.loop import Agent

    question = "Это я решил или ты предложила?"
    agent = SimpleNamespace(_words_last=True, _focused_input=question, _tail="Сведения")
    history = [{"role": "system", "content": "Инструкции"},
               {"role": "user", "content": "Другая тема"},
               {"role": "assistant", "content": "Постороннее предположение"},
               {"role": "user", "content": question}]
    for tool in ("recall", "open_file"):
        lookup = [{"role": "assistant", "tool_calls": [{"function": {"name": tool}}]},
                  {"role": "tool", "name": tool, "content": "Результат"}]
        sent = Agent._with_tail(agent, history + lookup)
        assert sent[0] == history[0] and sent[-2:] == lookup
        assert sent[-3]["content"].endswith(question)
        assert (history[2] in sent) == (tool != "recall")


def test_applies_negative_only_to_explicit_object(chat):
    view = chat("У меня есть заготовка. Как я в итоге решил подписать книгу?",
                ("Никаких узоров на обложке. Только текст от руки.", "И никаких заготовок."),
                ("Книгу назову «Лифт».", "Здорово."))
    assert "никаких заготовок" not in view and "«никаких узоров»" in view.lower()


def test_source_check_after_search_discards_claim_if_retry_is_also_wrong():
    import time
    from threading import Event
    from types import SimpleNamespace

    from ely.core.dialogue import checked_recap
    from ely.core.dialogue_sources import select

    question = "Он не сядет в вагон — это я решил или ты предложила? Что я успел утвердить?"
    turns = [("user", "Пусть он уедет на поезде.", 1.0)]
    context = select(question, turns, [])
    calls = []
    wrong = "Это моя идея, я предложила отменить отъезд."
    valid = "Я не нашла такого предложения. Ты выбрал поезд."

    def answer(messages, **kwargs):
        calls.append(messages)
        assert not kwargs["tools"] and wrong not in str(messages)
        return Reply(content=wrong if len(calls) == 1 else valid, finish="stop")

    agent = SimpleNamespace(messages=[], llm=SimpleNamespace(chat=answer),
                            abort=Event(), _turn_deadline=time.monotonic()+30)
    assert "моя идея" not in checked_recap(agent, question, wrong, context)
    assert len(calls) == 1 and "на поезде" in str(calls)
    assert checked_recap(agent, question, wrong, context) == valid
    assert checked_recap(agent, question, valid, context) == valid
    present = select(question, [("assistant", "Пусть он не сядет в вагон.", 2.0), *turns], [])
    assert checked_recap(agent, question, wrong, present) == wrong
    assert len(calls) == 2


def test_source_check_does_not_invert_a_denial():
    from ely.core.dialogue_sources import claims_author

    assert not claims_author("Не моя идея. Кто её предложил, не знаю.")
    assert claims_author("Ты сам предложил это вчера.")


def test_explicit_role_reversal_hides_superseded_assignment(chat):
    view = chat("Я наоборот сказал. Запись ведёт Полина. Игорь только проверяет звук.",
                ("У меня в фильме Игорь ведёт запись, Полина слушает.", "Пусть Игорь запишет объявления."))
    assert "Запись ведёт Полина" in view and "только проверяет звук" in view
    assert "Игорь ведёт" not in view and "объявления" not in view
    assert "объявления" in chat("Вернёмся к твоей идее. Какие варианты ещё предложишь?")


def test_vague_reversal_keeps_referents(chat):
    view = chat("Я всё перепутал, всё наоборот.",
                ("Режиссёр — Дина, за камерой Фёдор.", "Она возьмёт помощника?"))
    assert "Дина" in view and "Фёдор" in view


def test_homonym_request_does_not_swap_speaker_with_recipient(chat):
    view = chat("Закончил ужин, Игорь ещё ролик попросил.",
                ("В моём фильме Игорь живёт на острове.", "Может, добавим птиц?"),
                ("Возвращаюсь к плите.", "Что готовишь?"))
    assert "кто попросил" in view and "острове" not in view


def test_recap_does_not_turn_a_confirmed_action_into_a_prohibition():
    import time
    from threading import Event
    from types import SimpleNamespace

    from ely.core.dialogue import checked_recap
    from ely.core.dialogue_sources import select

    text = "Пусть будет соло. Сразу пауза. Без аплодисментов."
    question = "Свет под вопросом. А что в итоге точно решено?"
    chosen = select(question, [("user", text, 1.0)], [])
    calls = []
    correct = "Соло, затем пауза без аплодисментов."
    wrong = "В конце соло без аплодисментов и без паузы."

    def answer(messages, **kwargs):
        calls.append(messages)
        assert text in str(messages) and wrong not in str(messages)
        return Reply(content=correct, finish="stop")

    agent = SimpleNamespace(messages=[], llm=SimpleNamespace(chat=answer),
                            abort=Event(), _turn_deadline=time.monotonic()+30)
    assert checked_recap(agent, question, wrong, chosen) == correct
    assert checked_recap(agent, question, correct, chosen) == correct
    assert len(calls) == 1


def test_source_check_catches_indirect_claims_and_respects_uncertainty():
    from ely.core.dialogue_sources import claims_author

    assert claims_author("Не нахожу исходной реплики. Похоже, это была моя трактовка.")
    assert claims_author("Такое сравнение было моим.")
    assert not claims_author("Не знаю, чья это мысль. Твой выбор мне ясен.")
    assert not claims_author("Не вижу, что это моё или твоё.")
    assert not claims_author("Не могу подтвердить, что я предложила именно такой вариант.")


def test_changed_weekday_is_not_the_blocked_day_or_an_early_wakeup(chat):
    view = chat("Мы на какой день в итоге договорились?",
                ("В пятницу встречаемся с друзьями.", "Ясно."),
                ("Перенесли на четверг. В пятницу у них всё занято.", "Значит, пятница."),
                ("Они ещё хотят встать в шесть утра.", "Не рано?"))
    assert "Перенесли на четверг" in view
    assert "в шесть утра" not in view and "пятниц" not in view.split("[Выдержки из прошлой переписки]")[-1].lower()
    assert "пятницу" in chat("А почему поменяли?")


def test_does_not_infer_a_new_appointment_from_days_off(chat):
    view = chat("Мы на какой день договорились?",
                ("Она свободна в среду. В четверг у неё всё занято.", "Она пока не ответила."))
    assert "занято" in view and "свободна" in view


def test_remembered_inscription_is_not_a_report_that_it_was_written(chat):
    view = chat("Как я в итоге решил подписать альбом?",
                ("Напишу сам от руки. Никаких рисунков на обложке.", "Согласна."),
                ("Альбом назову «Дюны».", "Пусть уже готовый лежит в шкафу."))
    assert "Дюны" in view and "от руки" in view and "готовый лежит" not in view
    assert "ещё не" in view and "план" in view.lower()


def test_quoted_plan_with_another_person_preserves_participants(chat):
    view = chat("«Звезду» брать с собой? Как мы с ним собирались это смотреть?",
                ("Друг посоветовал фильм «Звезда».", "Может, устроить общий просмотр?"),
                ("Решил, что «Звезду» мы с братом посмотрим вдвоём. В поезд её не беру.", "Ладно."),
                ("Сосед взял мою камеру.", "Он будет снимать праздник."))
    assert "с братом" in view and "не беру" in view
    assert "снимать праздник" not in view and "общий просмотр" not in view


def test_unmatched_or_ambiguous_plans_keep_the_conversation(chat):
    view = chat("«Луну» взять? Как мы собирались её показывать?",
                ("Я решил, что Луну мы увидим с холма.", "Захватим бинокль."),
                ("Потом вернёмся домой.", "Заказала такси."))
    assert "бинокль" in view and "такси" in view


def test_explicitly_named_plan_survives_eighty_intervening_messages(chat):
    view = chat("«Звезду» берём? Как мы собирались это смотреть?",
                ("Решил, что «Звезду» мы с братом посмотрим вдвоём. В поезд её не беру.", "Ладно."),
                *((f"В пути станция номер {i}.", "Проверим билет.") for i in range(44)))
    assert "с братом" in view and "Проверим билет" not in view


def test_extra_prohibition_gets_checked_even_when_it_uses_the_right_title():
    from ely.core.dialogue_sources import select

    plan = select("Как я в итоге решил подписать альбом?",
                  [("user", "Альбом назову «Снег».", 1.0),
                   ("user", "Никаких узоров на бирке, подпишу от руки.", 1.0)], [])
    assert plan is not None
    assert plan.reverses_choice("«Снег», без узоров и бирок.")
    assert plan.reverses_choice("Никаких узоров и бирок не будет.")
    assert not plan.reverses_choice("«Снег», от руки и без узоров на бирке.")
