"""Check Russian tone, corrections and speaker identity."""
from types import SimpleNamespace

import pytest

from ely.app import App
from ely.core.dialogue import prepare_dialogue
from ely.core.llm import Reply
from ely.kernel import Config

NOW = 1798800000.0


def view(question, *history):
    messages = [{"role": "user" if i % 2 == 0 else "assistant", "content": t, "t": NOW - 30 + i}
                for i, t in enumerate(history)]
    agent = SimpleNamespace(session_id="talk", history_id="talk", scope="test", history_scope="test",
                            messages=messages, russian=True, store=None)
    return prepare_dialogue(agent, question, NOW)


def test_role_update_and_tentative_ending_are_not_the_same_commitment():
    note, selection = view("Всё наоборот. Инна рисует, Яков делает звук. А я думал оставить рамку белой.",
                           "Яков рисует, Инна делает звук.", "Тогда Яков у мольберта.")
    assert selection and not selection.sources
    assert "пока" in note.lower() and "решени" in note.lower()


def test_preference_is_not_a_request_for_a_review():
    note, selection = view("Как тебе по звучанию — «Синий лёд» или «Облака»?", "Я сочиняю песню.")
    assert "предпочт" in note.lower() and "коротк" in note.lower()
    assert selection is None
    detailed, _ = view("Как тебе «Лёд» или «Облака»? Сравни подробно по пунктам.", "Я сочиняю песню.")
    assert "предпочт" not in detailed.lower()


def test_person_changes_scene_without_explicitly_dropping_the_topic():
    prior = ("В моём романе за рекой виден костёр.", "Что героиня делает дальше?",
             "В следующей главе она нашла спички.", "Может, разжечь огонь?")
    note, sel = view("Я пока во двор перебрался. У мангала пожар века 🙃", *prior)
    assert sel and not sel.sources and "костёр" not in note
    assert "сейчас" in note.lower()
    assert view("Я пока во двор перебрался. А как продолжить роман?", *prior)[1] is None
    assert view("Перебрался во двор, там и происходит сцена из романа.", *prior)[1] is None
    assert view("А дальше она перебралась во двор.", *prior)[1] is None


def test_namesake_explanation_does_not_add_eliza_to_outing():
    note, sel = view("Это про коллегу, он тёзка. Мы с ним идём в театр.",
                     "Антон в пьесе — дирижёр.", "Он один?", "Антон позвонил.", "Как он?")
    assert sel and "коллег" not in str(sel.sources) and "дирижёр" not in note
    assert "участник" in note.lower()


def test_one_hypothesis_keeps_location_without_taking_over():
    note, sel = view("Слушай, а если на переплёте будет её портрет?",
                     "Вера нашла книгу.", "О какой книге речь?")
    assert sel is None and "детал" in note.lower() and "возможност" in note.lower()
    detail, _ = view("А если на переплёте будет портрет? Придумай три варианта.", "Мы пишем книгу.")
    assert "один отклик" not in detail.lower()


def test_question_whether_something_was_said_is_not_a_request_for_ideas():
    note, sel = view("Я ведь так и не сказал, какой марки был самокат?", "Я видел его вчера.")
    assert sel is None and "упомин" in note.lower() and "вариант" in note.lower()
    assert "упоминал" not in view("Я ещё не сказал, что выбрал. Посоветуй, какой лучше?", "Два.")[0].lower()


def test_withdrawn_proposal_is_not_part_of_recap():
    note, sel = view("Напомни, как мы назвали рассказ и чем я в итоге решил закончить?",
                     "Как тебе «Пепел» или «Искра»?", "Я за первое.", "Всё-таки второе.", "Искра!",
                     "С гитарой я передумал. Пусть прозвучит один удар. Без вокала.", "Записала.")
    assert sel and sel.recap
    assert "гитарой" not in note and "один удар" in note and "Без вокала" in note
    assert "Искра" in note and "второе" in note


def test_ironic_report_is_neither_a_fact_nor_a_new_plan():
    note, sel = view("Друг пишет, что билеты к восьми кончатся. Ну да, встать в пять — мечта 🙃",
                     "Встречаемся утром.", "Что с планами?")
    assert "ирони" in note.lower() and "чуж" in note.lower()
    assert "возможна ирония" not in view("Я мечтал проснуться в пять. Получилось!", "Да.")[0].lower()


@pytest.mark.parametrize("draft,want", [
    ("Я бы выбрал «В августе».", "Я бы выбрала «В августе»."),
    ("Я решила, что брат пришёл раньше.", "Я решила, что брат пришёл раньше."),
    ("Я бы взял красный, а ты выбрал синий.", "Я бы взяла красный, а ты выбрал синий."),
    ("«Я выбрал» — это его слова.", "«Я выбрал» — это его слова."),
])
def test_voice_matches_next_turn_and_journal(tmp_path, monkeypatch, draft, want):
    cfg = Config(locale="ru")
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "modules" / "communications"
    cfg.plugins.dirs = [str(root)]
    cfg.plugins.disabled = [p.parent.name for p in root.glob("*/plugin.toml") if p.parent.name != "voice"]
    app = App(cfg)
    try:
        agent = app.agent(session_id="test-speaker", scope="test")
        monkeypatch.setattr(app.llm, "count", lambda s: len(str(s)) // 3)
        monkeypatch.setattr(app.llm, "chat", lambda *a, **kw: Reply(content=draft, finish="stop"))
        result = agent.ask("Что думаешь?", preset="chat")
        assert result.text == want
        assert agent.messages[-1]["content"] == want
        assert app.store.db.execute("select content from messages where role='assistant' order by id desc").fetchone()[0] == want
        assert want in agent.journal.path.read_text()
    finally:
        app.close()


@pytest.mark.parametrize("phrase,expected", [
    ("Я проверил конфиг и нашёл ошибку.", "Я проверила конфиг и нашла ошибку."),
    ("Я не смог открыть файл, поэтому пошёл другим путём.", "Я не смогла открыть файл, поэтому пошла другим путём."),
    ("Я рад, что всё получилось.", "Я рада, что всё получилось."),
    ("Я думаю, что он сделал правильно.", "Я думаю, что он сделал правильно."),
    ("Я знал, что он пришёл.", "Я знала, что он пришёл."),
    ("Я решила, что свет упал.", "Я решила, что свет упал."),
    ("Я выбрал, а Илья остался.", "Я выбрала, а Илья остался."),
    ("— Не отпущу. Я и не собирался.", "— Не отпущу. Я и не собирался."),
    ("Он сказал “Я устал”.", "Он сказал “Я устал”."),
    ("Я бы выбрал `я взял`.", "Я бы выбрала `я взял`."),
])
def test_voice_only_edits_the_speakers_clause(phrase, expected):
    from modules.communications.voice.plugin import feminize
    assert feminize(phrase)[0] == expected
    assert feminize(expected) == (expected, 0)


def test_no_continuation_after_new_subject():
    from modules.communications.voice.plugin import feminize
    fixed, count = feminize("Я ответил и он встал и ушёл.")
    assert (fixed, count) == ("Я ответила и он встал и ушёл.", 1)


def test_role_reversal_with_two_commitments_preserves_both():
    from ely.core.dialogue_focus import current_choice
    for text in ("Я выбрал второе, потом передумал. Пусть будет первое.",
                 "Я не передумал. Пусть всё будет как раньше.",
                 "А если я передумал? Пусть решает автор."):
        turn = ("user", text, NOW)
        assert current_choice(turn) == turn


def test_other_person_moving_is_not_a_topic_switch():
    prior = ("В рассказе есть герой.", "Что с ним?")
    assert view("Я сказал ему, что он вышел из леса не туда.", *prior)[1] is None
    assert view("Я вышел во двор и вспомнил о том, что мы обсуждали.", *prior)[1] is None


def test_return_to_a_story_retrieves_the_corrected_roles_not_an_old_guess():
    prior = ("В романе Лена собирает открытки. Юра рисует.", "Она рисует?",
             "Всё наоборот. Юра собирает открытки, Лена рисует.", "Тогда это автопортрет!",
             "Сходил за хлебом.", "Испекли свежий?")
    note, selection = view("А если на открытке будет её подпись?", *prior)
    assert selection and "Лена рисует" in note
    assert "автопортрет" not in note and "хлебом" not in note
    assert "на открытке" in note.lower()
    assert not view("А если на открытке будет подпись? Разбери подробно.", *prior)[1]
    assert not view("А если на витрине будет её подпись?", *prior)[1]


def rewrite(question, draft, answer, calls, selection=None):
    from ely.core.dialogue import checked_recap

    def respond(messages, **kwargs):
        calls.append(messages)
        assert not kwargs["tools"] and kwargs["preset"] == "exact"
        return Reply(content=answer, finish="stop")

    agent = SimpleNamespace(messages=[], llm=SimpleNamespace(chat=respond), _turn_deadline=float("inf"),
                            abort=SimpleNamespace(is_set=lambda: False))
    return checked_recap(agent, question, draft, selection)


def test_tentative_after_correction_is_not_a_decision():
    calls = []
    query = "Всё наоборот. Соня режиссёр, Рома играет. А музыку я думал убрать."
    bad = "Рома играет, Соня режиссёр. Музыку убираем."
    good = "Ага, режиссёр — Соня, а играет Рома."
    assert rewrite(query, bad, good, calls) == good
    assert len(calls) == 1 and "Музыку" not in str(calls) and "музыку" not in str(calls)
    for answer in (good, "Соня режиссёр. Убрать музыку — пока только идея."):
        assert rewrite(query, answer, "нет", []) == answer
    direct = "Всё наоборот. Соня режиссёр. А музыку я думал убрать, но уже решил оставить."
    assert rewrite(direct, "Музыку оставляем.", "нет", []) == "Музыку оставляем."


def test_unasked_lecture_gets_one_short_second_pass_only():
    q = "Как тебе по звучанию «Лес» или «Май»?"
    long = "Я за «Май». " + "Сюжет. " * 46
    short = "Мне ближе «Май». В нём уже тепло."
    calls = []
    assert rewrite(q, long, short, calls) == short
    assert len(calls) == 1 and "Сюжет" not in str(calls)
    assert rewrite(q, short, "нет", []) == short
    assert rewrite(q + " Сравни подробно.", long, short, []) == long
    assert rewrite(q, long, "", []) == long
    assert rewrite(q, long, "Х" * 500, []) == long


def test_ironic_relay_does_not_merge_prior_topics_or_suppress_an_actual_question():
    prior = ("Вчера смотрели комедию.", "И как?")
    text = "Друг пишет, что поезд в шесть. Ну да, вставать затемно — мечта 🙃"
    note, selection = view(text, *prior)
    assert selection and not selection.sources and "ирони" in note.lower()
    assert not view(text + " Помоги выбрать маршрут.", *prior)[1]
    assert not view(text + " Ты что думаешь?", *prior)[1]


@pytest.mark.parametrize("draft,want", [
    ("Я был уверен, что ты прав.", "Я была уверена, что ты прав."),
    ("Я сам выбрал окно.", "Я сама выбрала окно."),
    ("Я был бы рад.", "Я была бы рада."),
    ("Я должен был это заметить.", "Я должна была это заметить."),
    ("Я бы сам уже понял, что он устал.", "Я бы сама уже поняла, что он устал."),
    ("Я ответил, потом пришёл Андрей.", "Я ответила, потом пришёл Андрей."),
    ("Я был дома, и пришёл брат.", "Я была дома, и пришёл брат."),
    ("Я сам не мог это сделать.", "Я сама не могла это сделать."),
])
def test_gender_agreement_in_a_compound_predicate(draft, want):
    from modules.communications.voice.plugin import feminize
    assert feminize(draft)[0] == want
    assert feminize(want) == (want, 0)


def test_engaging_with_choice_does_not_revive_tentative_details():
    prior = ("В пьесе я думал убрать свет.", "Погасим всё.",
             "Как тебе «Август» или «Лето»?", "Вторая точно про темноту.")
    note, sel = view("Всё-таки второе. Красивое слово.", *prior)
    assert sel and "Лето" in note and "свет" not in note and "темноту" not in note
    for line in ("Всё-таки второе. Напиши сценарий.", "Всё-таки второе. Как это связано со светом?"):
        assert not view(line, *prior)[1]
    assert not view("Всё-таки второе.", "Ты меня слышишь?")[1]


def test_short_reply_retry_keeps_participants_and_topic_in_view():
    q = "Коля докупил хлеб. Мы с ним пойдём в парк."
    long = "Вот что стоит сделать дальше. " * 10
    fixed = "Хорошей вам прогулки!"
    assert rewrite(q, long, fixed, []) == long
    message = "Друг пишет, что к пяти билеты закончатся. Ну да, встать в три — мечта 🙃"
    assert rewrite(message, long, "Выспаться было бы куда заманчивее.", []) == "Выспаться было бы куда заманчивее."
    assert rewrite(message + " Предложи варианты.", long, fixed, []) == long


def test_reply_to_a_detail_preserves_its_location():
    q = "А если на открытке будет её подпись?"
    _, selection = view(q, "В романе Лена рисует.", "Пишет стихи?",
                        "Всё наоборот. Лена собирает открытки, Зоя рисует.", "Понятно.")
    response = "Узнать свою подпись на старой открытке — жутковато."
    calls = []
    assert rewrite(q, "Она сама сочинила стихи.", response, calls, selection) == response
    assert len(calls) == 1 and "открытк" in str(calls) and "стихи" not in str(calls)
    assert rewrite(q, response, "лишнее", [], selection) == response


def test_too_long_a_retry_preserves_the_first_complete_sentence_only_for_preferences():
    question = "Как тебе по звучанию «Маяк» или «Луч»?"
    draft = "Что-то совсем о другом. " * 15
    start = "Мне ближе «Маяк», в нём слышно море."
    assert rewrite(question, draft, start + " Ещё кое-что." * 24, []) == start
    assert rewrite(question, draft, "Первое. " * 40, []) == draft


def test_reschedule_keeps_speaker_out_of_someone_elses_plan():
    prev = ("Нам с коллегой на какой день брать билеты?", "В пятницу.")
    transfer = "В четверг, оказывается. В пятницу у него занято."
    note, sel = view(transfer, *prev)
    assert sel and "коллегой" in note and "включай себя" in note.lower()
    assert not view(transfer, "Нам с тобой в какой день встретиться?", "В пятницу.")[1]
    assert not view(transfer + " Подскажи маршрут.", *prev)[1]


def test_short_joke_can_be_rephrased_but_real_request_stays_intact():
    line = "Я вышел во двор. Во дворе у нас опять каток вместо лужи 🙃"
    poor = "Может, а вдруг это сработает? " * 6
    short = "Всё, коньки теперь часть дресс-кода!"
    assert rewrite(line, poor, short, []) == short
    assert rewrite(line + " Помоги с выбором коньков.", poor, short, []) == poor
    assert rewrite(line.replace("🙃", "Как его убрать?"), poor, short, []) == poor


def test_retry_does_not_transfer_elizas_gender_to_the_listener():
    calls = []
    q = "Как тебе по звучанию «Маяк» или «Луч»?"
    rewrite(q, "Начну издалека. " * 18, "Мне ближе «Луч».", calls)
    guide = calls[0][0]["content"]
    assert "о себе" in guide and "собеседник" in guide and "нейтральн" in guide


@pytest.mark.parametrize("query", [
    "А если на открытке будет её подпись?",
    "Поправка. Вика собирает открытки, Олег рисует. Я думал добавить фон.",
])
def test_discussing_a_story_does_not_store_a_fact_or_disable_explicit_memory(tmp_path, monkeypatch, query):
    from pathlib import Path

    from ely.core.llm import ToolCall

    cfg = Config(locale="ru")
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    root = Path(__file__).resolve().parents[1] / "modules" / "agent"
    cfg.plugins.dirs = [str(root)]
    cfg.plugins.disabled = [p.parent.name for p in root.glob("*/plugin.toml") if p.parent.name != "memory"]
    cfg.memory.embed_url = ""
    app = App(cfg)
    try:
        agent = app.agent(session_id="test-discussion", scope="test", role="admin")
        monkeypatch.setattr(app.llm, "count", lambda s: len(str(s)) // 3)
        agent._ensure_system(said="Привет")
        for body in ("В моём романе Вика рисует, Олег собирает открытки.",
                     "Всё наоборот. Вика собирает открытки, Олег рисует."):
            agent._append({"role": "user", "content": body})
            agent._append({"role": "assistant", "content": "Поняла."})
        offered = []

        def response(messages, **kw):
            offered.append({tool["function"]["name"] for tool in (kw.get("tools") or [])})
            if len(offered) == 1 or ("remember" in offered[-1] and not any("remember" in row for row in offered[:-1])):
                return Reply(tool_calls=[ToolCall("t", "remember", {"text": "Для романа рассматривается открытка"})],
                             finish="tool_calls")
            return Reply(content="Подпись на открытке — интересная идея.", finish="stop")

        monkeypatch.setattr(app.llm, "chat", response)
        agent.ask(query, preset="chat")
        assert app.store.db.execute("select count(*) from facts").fetchone()[0] == 0
        assert "remember" not in offered[0] and "recall" in offered[0]
        agent.ask("Запомни, для романа рассматривается открытка. А если на открытке будет её подпись?", preset="chat")
        assert "remember" in offered[-1]
        assert app.store.db.execute("select count(*) from facts").fetchone()[0] == 1
    finally:
        app.close()


def test_acknowledging_is_not_a_character_speech():
    from modules.communications.voice.plugin import feminize
    assert feminize("Понял, теперь ясно.")[0] == "Поняла, теперь ясно."
    assert feminize("— Понял, теперь ясно.")[1] == 0
    assert feminize("Понял он далеко не сразу.")[1] == 0
    assert feminize("«Понял».")[1] == 0


def test_casual_story_opening_is_not_a_request_to_rewrite_the_premise():
    intro = "Придумала пьесу. Автобус больше не ходит. С развязкой, кажется, переборщила."
    assert "завязк" in view(intro, "Хочу рассказать.", "Давай.")[0]
    assert "завязк" not in view(intro + " Предложи три конца.", "Хочу рассказать.", "Давай.")[0]
    note, _ = view("Это задело меня сегодня.", "Вчера всё было хорошо.")
    assert "длительност" in note


def test_hide_unspoken_directives_without_stripping_headings():
    question = "Получилось забавно, да?"
    body = "Звучит смешно!"
    leaked = "Коротко: отреагировать на шутку. Не угадывать.\n\n" + body
    assert rewrite(question, leaked, "нет", []) == body
    for prompt, answer in [
        ("Напиши план.", leaked), (question, "Коротко: сработало.\n\n" + body),
        (question, "Коротко: отреагировать на шутку."),
    ]:
        assert rewrite(prompt, answer, "нет", []) == answer


def test_simple_goodnight_does_not_start_a_new_topic():
    earlier = ("Мы с братом едем на рыбалку.", "Удачи!")
    for line in ("Ладно, я спать. Спасибо за вечер.", "Спокойной ночи!", "Уже выключаю свет. Спасибо, что послушала."):
        note, sel = view(line, *earlier)
        assert sel and not sel.sources and "прощ" in note.lower()
    for line in ("Он сказал «Спокойной ночи».", "Я спать. А когда завтра автобус?",
                 "Спокойной ночи. Напиши мне завтра.", "Выключаю свет, чтобы сменить лампу."):
        assert not view(line, *earlier)[1]


def test_authorship_review_includes_picked_title_when_draft_drops_it():
    q = "А вылет из окна это я решил или ты предложила? Что я успел утвердить?"
    _, sel = view(q, "Как звучит «Сумерки» или «Рассвет»?", "Оба хороши.",
                  "Всё-таки второе.", "Мне оно тоже нравится.", "Пусть он уснёт. Без света.", "Да.")
    assert sel and sel.unknown_author
    calls = []
    draft = "Не знаю, чья идея. Решено, что он уснёт без света."
    good = "Авторство неясно. Утверждены «Рассвет» и сон без света."
    assert rewrite(q, draft, good, calls, sel) == good
    assert "Рассвет" in calls[0][-1]["content"] and "Сумерки" not in calls[0][-1]["content"]
    assert rewrite(q, good, "лишнее", [], sel) == good


def test_removed_details_are_not_reintroduced_by_prompting():
    q = "А если на рисунке будет её подпись?"
    note, sel = view(q, "В моей пьесе Лена рисует, Саша поёт.", "И потом?",
                     "Всё наоборот. Лена поёт, Саша работает над рисунком. А фон я думал убрать.", "Хорошо.")
    assert sel and "Лена поёт" in note and "фон я думал" not in note


def test_change_of_mind_rechecks_only_when_an_abandoned_detail_reappears():
    message = "С дождём я передумала. Пусть будет солнце."
    calls = []
    good = "Солнце, значит!"
    assert rewrite(message, "Хорош день для дождя.", good, calls) == good
    assert "дожд" not in str(calls)
    assert rewrite(message, good, "нет", []) == good
    assert rewrite(message + " Что думаешь?", "Дождь.", "лишнее", []) == "Дождь."


def test_do_not_fill_unknown_authorship_from_a_different_topic():
    note, _ = view("Кто у нас подготовил доклад?", "Вчера видели похожий проект.")
    assert "другой тем" in note


def test_personal_recall_can_be_explicitly_limited_to_the_speakers_words():
    note, _ = view("Я что-нибудь говорил про маму? Только то, что я сам говорил.", "Мама любит пианино.")
    assert "родствен" in note and "истори" in note


def test_unconfirmed_action_on_a_label_does_not_become_a_completed_one():
    q = "Как я решил подписать альбом?"
    note, sel = view(q, "Никаких узоров на бирке, подпишу от руки.", "Ясно.",
                     "Альбом назову «Снег».", "Да.")
    assert sel and sel.exclusion
    wrong = "Ты подписал альбом «Снег» от руки, без узоров."
    right = "«Снег», от руки и без узоров."
    assert rewrite(q, wrong, right, [], sel) == right
    assert rewrite(q, right, "лишнее", [], sel) == right
    assert rewrite(q, wrong, wrong, [], sel) != wrong
    assert not sel.reverses_choice("Ты хотел подписать «Снег» от руки, без узоров.")


def test_choice_of_detail_does_not_establish_a_past_action():
    q = "А если на обложке будет её портрет?"
    note, sel = view(q, "В моём рассказе Лёша рисует обложки, Алёна читает вслух.", "Да.",
                     "Всё наоборот. Алёна рисует обложки, Лёша читает.", "Ясно.")
    assert sel and sel.anchor
    bad = "Портрет на обложке — значит, она сама нарисовала его вчера."
    good = "Портрет на обложке сразу добавит загадочности."
    assert rewrite(q, bad, good, [], sel) == good
    assert rewrite(q, good, "нет", [], sel) == good


@pytest.mark.parametrize("phrase,other", [("её собственная подпись", "моя подпись"),
                                          ("его портрет", "твой портрет"), ("их инициалы", "наши инициалы")])
def test_reaction_preserves_possessor_in_both_directions(phrase, other):
    q = f"А если на открытке будет {phrase}?"
    _, sel = view(q, "В романе Лена рисует.", "Да.",
                  "Всё наоборот. Лена собирает открытки, Зоя рисует.", "Понятно.")
    wrong = f"А на открытке {other} — вот это неожиданность!"
    good = f"На открытке {phrase} — от этого мурашки."
    calls = []
    assert rewrite(q, wrong, good, calls, sel) == good
    assert len(calls) == 1 and "Лена собирает" in str(calls)
    assert rewrite(q, "Что-то знакомое.", wrong, [], sel) != wrong
    assert rewrite(q, wrong, wrong, [], sel) != wrong
    assert rewrite(q, good, wrong, [], sel) == good
    aside = "На открытке её подпись — моя любимая деталь."
    assert rewrite(q, aside, wrong, [], sel) == aside


def test_request_during_a_change_of_subject_keeps_the_requester():
    q = "Сделал паузу, налил воды. Стас ещё рецепт попросил."
    _, sel = view(q, "В романе Стас играет на трубе.", "Да.", "Я готовлю обед.", "Как идёт?")
    assert sel
    wrong = "Ты сам просил рецепт?"
    good = "Стасу тоже захотелось попробовать?"
    assert rewrite(q, wrong, good, [], sel) == good
    assert rewrite(q, wrong, wrong, [], sel) != wrong
    assert rewrite(q, good, "лишнее", [], sel) == good
    assert rewrite(q, wrong, good, []) == wrong
    q = "Я попросил рецепт. Стас обещал прислать."
    _, sel = view(q, "В романе Стас играет на трубе.", "Да.", "Я готовлю обед.", "Как идёт?")
    assert rewrite(q, wrong, good, [], sel) == wrong


def test_role_in_the_first_person_in_the_source_belongs_to_the_user():
    q = "Напомни, кто в итоге режет овощи и что делает Света?"
    _, sel = view(q, "Решили поменяться. Овощи режу я, Света готовит соус.", "Хорошо.")
    assert sel
    good = "Овощи режешь ты. Света готовит соус."
    bad = "Овощи режу я, а Света готовит соус."
    assert rewrite(q, bad, good, [], sel) == good
    assert rewrite(q, bad, bad, [], sel) != bad
    calls = []
    quote = "Ты написал «Овощи режу я», Света готовит соус."
    assert rewrite(q, quote, bad, calls, sel) == quote
    assert rewrite(q, "Я помню. " + good, bad, calls, sel) == "Я помню. " + good
    assert not calls


def test_returning_to_chat_gets_duration_without_guessing_reasons():
    note, _ = view("Давно мы с тобой не общались?", "Привет.", "Добрый вечер.")
    assert "без дат" in note and "упрёк" in note
    assert "без дат" not in view("Когда я тебе писал про экскурсию?", "Да.")[0]


@pytest.mark.parametrize("history,question,wrong,good", [
    (["Решили поменяться. Овощи режу я, Света готовит соус."],
     "Напомни, кто в итоге режет овощи и что делает Света?",
     "Овощи режу я, а Света готовит соус.", "Овощи режешь ты. Света готовит соус."),
    (["В романе Стас играет на трубе.", "Я готовлю обед."],
     "Сделал паузу, налил воды. Стас ещё рецепт попросил.",
     "Ты сам просил рецепт?", "Стасу тоже захотелось попробовать?"),
])
def test_person_check_reaches_journal_through_agent(tmp_path, monkeypatch, history, question, wrong, good):
    cfg = Config(locale="ru")
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    cfg.plugins.dirs = []
    app = App(cfg)
    try:
        agent = app.agent(session_id="test-person", scope="test")
        monkeypatch.setattr(app.llm, "count", lambda s: len(str(s)) // 3)
        agent._ensure_system(said="Привет")
        for text in history:
            agent._append({"role": "user", "content": text}, user_input=text)
            agent._append({"role": "assistant", "content": "Ясно."})
        calls = []

        def answer(messages, **kw):
            calls.append(kw["preset"])
            return Reply(content=good if kw["preset"] == "exact" else wrong, finish="stop")

        monkeypatch.setattr(app.llm, "chat", answer)
        assert agent.ask(question, preset="chat").text == good
        assert calls == ["chat", "exact"]
        assert agent.messages[-1]["content"] == good
        assert good in agent.journal.path.read_text() and wrong not in agent.journal.path.read_text()
        assert agent._source_check is None
    finally:
        app.close()


def test_a_third_person_request_is_not_the_listeners_name():
    q = "Достал вчерашний пирог. Марина тоже рецепт попросила."
    _, sel = view(q, "В моём рассказе Марина пилот.", "Да.", "Я на кухне.", "Ясно.")
    wrong = "Это уже успех, Марина, а с рецептом разберёмся!"
    assert sel and sel.requester == "Марина"
    assert sel.swaps_person(q, "Смешно, Марина, рецепт стоит записать.")
    assert sel.swaps_person(q, "Удивляюсь: Марина, рецепт удался, ты молодец.")
    good = "Марина, кажется, тоже проголодалась."
    assert rewrite(q, good, "", [], sel) == good
    assert rewrite(q, wrong, good, [], sel) == good
    assert rewrite(q, wrong, wrong, [], sel) != wrong
    first = "Какой удачный пирог!"
    assert rewrite(q, first + " " + "Ну и ну! " * 20, wrong, [], sel) != wrong
    quoted = "А потом скажешь «Попробуй, Марина, вкусно»."
    assert rewrite(q, quoted, wrong, [], sel) == quoted


def test_failed_second_pass_does_not_revive_invented_backstory():
    q = "А если на стене будет его собственный портрет?"
    _, sel = view(q, "В рассказе Денис у окна.", "Да.",
                  "Всё наоборот. Денис красит стены, Лена рисует.", "Ясно.")
    assert sel and sel.anchor
    thought = "Вот это неожиданно!"
    draft = thought + " Портрет на стене — значит, он сам рисовал его весь вечер."
    assert rewrite(q, draft, "Он грустный.", [], sel) == thought
    assert rewrite(q, draft, "Портрет на стене — значит, он сам рисовал его.", [], sel) == thought
    good = "Его портрет на стене — вот это жутковато."
    assert rewrite(q, draft, good, [], sel) == good
