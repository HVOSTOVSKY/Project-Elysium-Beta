"""Practice skills without sending messages or starting live background services."""

import logging
from types import SimpleNamespace as NS

import pytest

from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from ely.kernel.bus import Event
from modules.agent.daily.plugin import DailyPlugin
from modules.agent.scheduler.plugin import SchedulerPlugin


@pytest.fixture
def ctx(tmp_path):
    paths = NS(home=tmp_path, skills=tmp_path / "skills")
    store = Store(tmp_path / "check.db")
    token = set_scope("telegram:123")
    try:
        yield NS(
            cfg=NS(paths=paths, locale="ru"),
            store=store,
            log=logging.getLogger("practice"),
        )
    finally:
        reset_scope(token)
        store.db.close()


@pytest.fixture
def scheduler(ctx):
    plugin = SchedulerPlugin()
    plugin.setup(ctx)
    yield plugin
    plugin.stop()


def test_repeat_not_swallowed_by_single_reminder(ctx):
    daily = DailyPlugin()
    daily.setup(ctx)
    for text in (
        "напомни каждый день в 9 про кофе",
        "спроси меня по будням в 8, как спалось",
        "напомни по пятницам в 18 о звонке",
        "напомни раз в неделю в 10 сверить план",
    ):
        ev = Event("turn.start", {"scope": "telegram:123", "text": text})
        daily.intercept(ev)
        assert not ev.cancelled
    assert not ctx.store.daily_items("telegram:123")
    assert "schedule_add" in daily.reminder_add("ежедневно в 9", "кофе")
    assert not ctx.store.daily_items("telegram:123")
    for when in ("завтра в 9", "завтра в 18", "завтра в 18"):
        daily.reminder_add(when, "кофе")
    assert len(ctx.store.daily_items("telegram:123")) == 2
    ctx.store.daily_add("telegram:1", "reminder", "чужое", 9999999999)
    plan = daily.reminder_list()
    assert "09:00" in plan and "18:00" in plan and "чужое" not in plan
    assert "18:00" not in daily.reminder_cancel_last() + daily.reminder_list()


@pytest.mark.parametrize(
    "expr",
    [
        "0 25 * * 1-5",
        "0 9 * * нет",
        "*/0 9 * * *",
        "1 2 * * 4-1",
        "0 9 * * 1,",
        "30 9 0 * *",
    ],
)
def test_invalid_schedule_never_saved(scheduler, expr):
    assert "ОШИБКА" in scheduler.schedule_add("bad", expr, "задача")
    assert not scheduler.tasks


def test_schedule_current_chat_and_no_silent_replacement(scheduler):
    scheduler.schedule_add("workday", "0 9 * * 1-5", "личный текст", chat_id="current")
    assert scheduler.tasks["workday"].chat_id == "123"
    assert "ОШИБКА" in scheduler.schedule_add("workday", "0 8 * * *", "другая")
    assert scheduler.tasks["workday"].payload == "личный текст"
    plan = scheduler.schedule_list()
    assert "workday" in plan and "0 9 * * 1-5" in plan and "личный текст" not in plan
    token = set_scope("default")
    try:
        assert "ОШИБКА" in scheduler.schedule_add(
            "local", "0 9 * * *", "текст", chat_id="current"
        )
    finally:
        reset_scope(token)


def test_deferred_ask_is_not_success(scheduler):
    scheduler.app = NS(llm=NS(health=lambda: (False, "off")))
    scheduler.schedule_add("test", "0 10 * * *", "поиск")
    scheduler._run(scheduler.tasks["test"])
    assert "отложено" in scheduler.schedule_list()


def test_single_reminder_with_a_routine_in_its_text(ctx):
    daily = DailyPlugin()
    daily.setup(ctx)
    ev = Event(
        "turn.start",
        {
            "scope": "telegram:123",
            "text": "напомни завтра в 9 купить блокнот на каждый день",
        },
    )
    daily.intercept(ev)
    assert ev.cancelled and "блокнот" in ev.data["reply"]


@pytest.mark.parametrize(
    "message",
    [
        "Можешь расшифровать аудио?",
        "Сделай расшифровку голосового сообщения",
        "Озвучь текст только локально",
        "Озвучь, но не отправляй в чат",
        "Не озвучь это",
        "Можешь перевести аудио в текст?",
    ],
)
def test_audio_input_is_not_a_request_to_send_voice(message):
    from plugins.tts.plugin import asks_voice

    assert not asks_voice(message)


@pytest.mark.parametrize("backend", ["TTSPlugin", "Voice"])
def test_local_speech_is_verified_without_sending(tmp_path, monkeypatch, backend):
    import subprocess

    from plugins.tts import plugin
    from plugins.tts.plugin import asks_voice

    assert asks_voice("Расшифруй запись, а затем ответь голосом")
    assert asks_voice("Озвучь этот текст")
    assert asks_voice("Пришли голосовое")
    tts = getattr(plugin, backend)()
    path = tmp_path / "voice.ogg"
    monkeypatch.setattr(tts, "speak_reply", lambda *args, **kwargs: path)
    path.write_bytes(b"not audio")
    assert "не сказала" in tts.say_aloud("тест", send=False)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=400:duration=1",
            "-c:a",
            "libopus",
            str(path),
        ],
        check=True,
    )
    result = tts.say_aloud("тест", send=False)
    assert str(path) in result and "1.0 с" in result and "не отправляла" in result
    assert "не сказала" in tts.say_aloud("тест", send="false")


@pytest.fixture
def skills(ctx):
    from ely.core.scope import reset_session, set_session
    from ely.kernel.turnctx import reset_turn_id, set_turn_id
    from modules.agent.skills.plugin import SkillsPlugin

    events = []
    ctx.bus = NS(emit=lambda event, **kw: events.append((event, kw)))
    plugin = SkillsPlugin()
    plugin.setup(ctx)
    session = set_session("chat")
    turn = set_turn_id("turn1")
    try:
        yield plugin, events
    finally:
        reset_turn_id(turn)
        reset_session(session)


def end_work(plugin, stopped=""):
    turn = NS(tool_calls=3, stopped=stopped)
    plugin.notice_long_work(
        Event(
            "turn.end",
            {
                "scope": "telegram:123",
                "session": "chat",
                "turn": turn,
                "turn_id": "turn1",
            },
        )
    )


def tail(plugin, **kwargs):
    data = {"scope": "telegram:123", "session": "chat", "role": "admin", "tail": []}
    data.update(kwargs)
    plugin.remind_loaded(Event("prompt.build", data))
    return " ".join(data["tail"])


def test_one_scoped_assessment_after_real_load(skills):
    from ely.core.scope import reset_session, set_session
    from ely.kernel.turnctx import reset_turn_id, set_turn_id

    plugin, events = skills
    plugin.skill_feedback("testing", True)
    assert not plugin.feedback()
    plugin.skill_load("testing")
    assert "skill_feedback" in events[-1][1]["names"]
    assert "sandbox_test" in events[-1][1]["names"]
    assert events[-1][1]["session"] == "chat"
    other = set_session("parallel")
    try:
        plugin.skill_feedback("testing", True)
    finally:
        reset_session(other)
    plugin.skill_feedback("testing", "false")
    assert not plugin.feedback()
    plugin.skill_feedback("testing", False, "не хватило примера")
    plugin.skill_load("testing", section="test")
    plugin.skill_feedback("testing", True)
    assert plugin.feedback()["testing"] == {
        "helped": 0,
        "missed": 1,
        "notes": ["− не хватило примера"],
    }
    end_work(plugin)
    assert "skill_feedback" not in tail(plugin)
    new = set_turn_id("turn2")
    try:
        plugin.skill_load("testing")
        plugin.skill_feedback("testing", True)
        assert plugin.feedback()["testing"]["helped"] == 1
    finally:
        reset_turn_id(new)


def test_one_prompt_for_unassessed_work_without_inventing_votes(skills):
    plugin, events = skills
    plugin.skill_load("storytelling")
    assert "skill_feedback" in events[-1][1]["names"]
    assert "skill_feedback" not in tail(plugin)
    end_work(plugin)
    for skip in (
        {"role": "guest"},
        {"warm": True},
        {"session": "other"},
        {"scope": "telegram:12"},
        {"session": "chat-игра-1"},
    ):
        assert "skill_feedback" not in tail(plugin, **skip)
    assert 'skill_feedback("storytelling"' in tail(plugin)
    assert "skill_feedback" not in tail(plugin)
    assert not plugin.feedback()
    stats = plugin.skill_stats()
    assert "без оценки" in stats and "стоит удалить" not in stats


def test_no_reminder_for_stopped_work_or_draft(skills):
    plugin, _ = skills
    plugin.skill_load("testing")
    end_work(plugin, stopped="стоп")
    assert "skill_feedback" not in tail(plugin)
    plugin.skill_load("nightly-tests")
    assert "nightly-tests" not in tail(plugin)


def test_feedback_expires(skills, monkeypatch):
    from modules.agent.skills.plugin import LOADED_TTL

    plugin, _ = skills
    monkeypatch.setattr("modules.agent.skills.plugin.time.time", lambda: 10000)
    plugin.skill_load("testing")
    end_work(plugin)
    monkeypatch.setattr(
        "modules.agent.skills.plugin.time.time", lambda: 10001 + LOADED_TTL
    )
    assert "skill_feedback" not in tail(plugin)
    plugin.skill_feedback("testing", True)
    assert not plugin.feedback()


@pytest.mark.parametrize(
    "name, request_text, tool",
    [
        ("daily-planning", "Напоминай по будням в 9 о чае", "schedule_list"),
        ("daily-planning", "Поставь напоминание на вечер", "reminder_list"),
        ("voice-workflow", "Расшифруй запись встречи", "transcribe_audio"),
        ("voice-workflow", "Озвучь текст локально", "say_aloud"),
        ("skill-assessment", "Оцени пользу навыков", "skill_stats"),
    ],
)
def test_draft_workflows_ready_for_manual_review(skills, name, request_text, tool):
    from modules.agent.skills.suggest import build_hint

    plugin, _ = skills
    draft = plugin.find(name)
    assert draft and draft.stage == "draft" and tool in draft.tools
    assert name not in plugin.index_block()
    assert "ЧЕРНОВИК" in plugin.skill_load(name)
    assert name not in tail(plugin)
    assert (
        name
        not in build_hint(
            [s for s in plugin.all() if s.stage != "draft"], request_text, set()
        )[1]
    )
    assert name in build_hint([draft], request_text, set())[1]


def test_shared_stock_path_uses_writable_profile(ctx, monkeypatch):
    from modules.agent.skills import plugin as skills_module

    stock = ctx.cfg.paths.home / "bundle" / "bundled"
    folder = stock / "testing"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("# Test", encoding="utf-8")
    monkeypatch.setattr(skills_module, "__file__", str(stock.parent / "plugin.py"))
    ctx.cfg.paths.skills = stock
    plugin = skills_module.SkillsPlugin()
    plugin.setup(ctx)
    assert plugin.root == ctx.cfg.paths.home / "skills"
    assert (plugin.root / "core" / "testing" / "SKILL.md").is_file()
    assert not (stock / "core").exists()


def test_semantic_hint_survives_partial_application_setup(skills):
    from types import SimpleNamespace

    plugin, _ = skills
    procedure = next(
        row for row in plugin.semantic_rows("default") if '"testing"' in row[4]
    )
    memory = SimpleNamespace(
        _semantic=lambda *args: [(0.9, "procedure", procedure[1], procedure[4])]
    )
    plugin.app = SimpleNamespace(
        registry=SimpleNamespace(plugins={"memory": SimpleNamespace(instance=memory)})
    )
    question = "Помоги вернуть прежний опыт, когда одних совпадений слов недостаточно"
    card, names = plugin.semantic_hint(question, "default", set())
    assert names == ["testing"] and "skill_load" in card
    for previous in ({"default:testing"}, {"testing"}):
        assert plugin.semantic_hint(question, "default", previous) == ("", [])
    assert plugin.semantic_hint(question, "guest", set()) == ("", [])


@pytest.mark.parametrize("locale,expression,repeat", [
    ("en", "tomorrow at 09:30", "every weekday at 09:30"),
    ("ru", "завтра в 09:30", "по будням в 09:30"),
    ("ja", "明日の09:30", "毎日09:30"),
    ("zh", "明天09:30", "每天09:30"),
])
def test_daily_guide_one_time_examples(ctx, locale, expression, repeat):
    from datetime import datetime, timedelta

    ctx.cfg.locale = locale
    daily = DailyPlugin()
    daily.setup(ctx)
    now = datetime(2028, 2, 28, 11, 47)
    assert daily.parse_time(expression, now) == datetime(2028, 2, 29, 9, 30)
    assert daily.parse_time("2028-02-29 09:30", now) == now.replace(
        day=29, hour=9, minute=30
    )
    assert "schedule_add" in daily.reminder_add(repeat, "Check")
    assert not ctx.store.daily_items("telegram:123")
    assert "09:30" in daily.reminder_add(expression, "Check")
    saved, = ctx.store.daily_items("telegram:123")
    assert datetime.fromtimestamp(saved["due"]).date() == datetime.now().date() + timedelta(days=1)
    assert "Check" in daily.reminder_cancel_last()
    assert not ctx.store.daily_items("telegram:123")


@pytest.mark.parametrize("expression", ["in 20 minutes", "через 20 минут", "20分後", "20分钟后"])
def test_daily_relative_uses_same_delay_across_languages(ctx, expression):
    from datetime import datetime

    daily = DailyPlugin()
    daily.setup(ctx)
    assert daily.parse_time(expression, datetime(2028, 12, 31, 23, 50)) == datetime(2029, 1, 1, 0, 10)


@pytest.mark.parametrize("when", [
    "today at 10:00", "сегодня в 10:00", "今天10:00", "今日の10:00",
    "2028-02-29 11:00", "2028-02-30 11:00", "tomorrow at 09:00 pm", "明天25:01",
    "in 0 minutes", "через 0 минут", "1000000000000時間後",
])
def test_daily_never_moves_an_explicit_past_or_invalid_time(ctx, when):
    from datetime import datetime

    daily = DailyPlugin()
    daily.setup(ctx)
    with pytest.raises(ValueError):
        daily.parse_time(when, datetime(2028, 2, 29, 11, 1))


def test_daily_wall_clock_follows_the_scheduled_date(ctx, monkeypatch):
    import time
    from datetime import datetime

    if not hasattr(time, "tzset"):
        pytest.skip("local timezone switching unavailable")
    daily = DailyPlugin()
    daily.setup(ctx)
    try:
        with monkeypatch.context() as patch:
            patch.setenv("TZ", "EST5EDT,M3.2.0/2,M11.1.0/2")
            time.tzset()
            year = datetime.now().year + 1
            for month in (1, 7):
                target = datetime(year, month, 10, 9, 30)
                parsed = daily.parse_time(target.strftime("%Y-%m-%d %H:%M"))
                assert datetime.fromtimestamp(parsed.timestamp()) == target
    finally:
        time.tzset()


def test_draft_stopped_work_and_edited_guide_cannot_collect_a_vote(skills):
    plugin, _ = skills
    assert "skill_feedback" not in plugin.skill_load("nightly-tests")
    plugin.skill_load("testing")
    plugin.skill_load("storytelling")
    end_work(plugin, stopped="cancelled")
    plugin.skill_feedback("testing", True)
    assert not plugin.feedback()


def test_feedback_does_not_cross_guide_versions(skills):
    plugin, _ = skills
    plugin.skill_load("testing")
    end_work(plugin)
    skill = plugin.find("testing")
    plugin.library.write(skill, body=skill.body + "\nUse the new runner.\n")
    assert "skill_feedback" not in tail(plugin)
    plugin.skill_feedback("testing", True)
    assert not plugin.feedback()
    plugin.skill_load("testing")
    plugin.skill_feedback("testing", True)
    assert plugin.feedback()["testing"]["helped"] == 1


def test_reopening_a_section_after_voting_does_not_request_another_vote(skills):
    plugin, events = skills
    plugin.skill_load("testing")
    plugin.skill_feedback("testing", True)
    assert "skill_feedback" not in plugin.skill_load("testing", "Procedure")
    assert "skill_feedback" not in events[-1][1]["names"]


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_prompt_keeps_each_unrated_skill_until_feedback_is_available(skills, locale):
    plugin, _ = skills
    plugin.ctx.cfg.locale = locale
    for name in ("testing", "storytelling"):
        plugin.skill_load(name)
    end_work(plugin)
    assert "skill_feedback" not in tail(plugin, tools=["skill_load"])
    message = tail(plugin, tools=["skill_load", "skill_feedback"])
    for name in ("testing", "storytelling"):
        assert message.count(f'skill_feedback("{name}"') == 1
    assert "skill_feedback" not in tail(plugin)


def test_active_contract_and_repeat_suppression_are_session_local(skills):
    plugin, _ = skills
    plugin.skill_load("testing")
    assert "testing" in tail(plugin)
    assert "testing" not in tail(plugin, session="second")

    def post(session):
        event = Event(
            "tool.post",
            {
                "tool": "write_file",
                "args": {"path": "test_case.py"},
                "ok": True,
                "result": "saved",
                "scope": "telegram:123",
                "session": session,
            },
        )
        plugin.suggest_by_tool(event)
        return event.data["result"]

    assert post("chat") == "saved"
    assert "testing" in post("second")
    assert post("second") == "saved"


@pytest.mark.parametrize("check_prompt", [False, True])
def test_external_edit_is_visible_on_next_load(skills, tmp_path, check_prompt):
    plugin, _ = skills
    plugin.skill_load("testing")
    path = plugin.find("testing").path
    end_work(plugin)
    assert path.resolve().is_relative_to(tmp_path)
    path.write_bytes(path.read_bytes() + b"\n## External\nUse the new test runner.\n")
    if check_prompt:
        assert "skill_feedback" not in tail(plugin)
    assert "Use the new test runner." in plugin.skill_load("testing", "External")
