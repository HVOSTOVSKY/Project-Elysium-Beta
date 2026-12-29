"""Check skill privacy and turn hints through installed plugins and the real bus."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_role, set_role

KEY = "private-orbit"
REQUEST = "Составь звёздный каталог по методу Северная орбита"
SCOPE = "telegram:72"


@pytest.fixture
def assistant(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "skills telegram memory local_web")
    with closing(App(cfg)) as app:
        skills = app.registry.plugins["skills"].instance
        skills.create(KEY, "Local notes only", "Project notes", tags="Северная орбита")
        assert skills.find(KEY)
        yield app, skills


def hint(app, scope=SCOPE, role="admin"):
    event = app.bus.emit_sync("turn.start", text=REQUEST, scope=scope, role=role)
    return event.data["text"]


@pytest.mark.parametrize("role", ["guest", "moderator"])
def test_catalog_is_only_in_owner_prompt(assistant, role):
    app, skills = assistant
    skills.mark_loaded(KEY, SCOPE)
    system, tail = app.prompt.build_parts(SCOPE, role)
    assert KEY not in system and KEY not in tail
    assert KEY not in hint(app, role=role)
    owner, reminder = app.prompt.build_parts(SCOPE, "admin")
    assert KEY in owner and KEY in reminder


def test_suggestions_are_once_per_scope(assistant):
    app, skills = assistant
    assert KEY in hint(app)
    assert KEY not in hint(app)
    assert KEY in hint(app, "telegram:720")
    skills.mark_loaded(KEY, SCOPE)
    assert skills.loaded_recently(KEY, SCOPE)
    assert not skills.loaded_recently(KEY, "default")
    assert not skills.loaded_recently(KEY, "telegram:720")


def test_action_suggestions_and_role_changes(assistant):
    app, skills = assistant

    def after_edit():
        event = app.bus.emit_sync(
            "tool.post", scope=SCOPE, tool="git_diff", args={}, result="diff", ok=True
        )
        return event.data["result"]

    assert skills.find("code-review")
    token = set_role("guest")
    try:
        assert after_edit() == "diff"
    finally:
        reset_role(token)
    assert "code-review" in after_edit()
    assert after_edit() == "diff"


def test_miniapp_catalog_keeps_local_descriptions_private(assistant):
    app, skills = assistant
    web = app.registry.plugins["local_web"].instance
    old = skills.find("gm-campaign")
    original = old.description
    skills.edit(old.name, old.body, description="Studio project private notes")
    assert skills.find(old.name).description != original

    def catalog(owner):
        auth = {
            "user": {"id": 72},
            "role": "admin" if owner else "guest",
            "owner": owner,
        }
        return {s["name"]: s["detail"] for s in web.telegram_state(auth)["skills"]}

    assert KEY in catalog(True)
    assert "private notes" in catalog(True)[old.name]
    guest = catalog(False)
    assert KEY not in guest and guest[old.name] == original


def test_recommendations_match_language_and_short_requests(assistant):
    app, skills = assistant
    for locale, request, label in (
        ("ru", "Помоги создать партию", "Навык"),
        ("en", "Please start a new campaign", "Skill"),
        ("zh", "请帮我创建战役", "技能"),
        ("ja", "新規キャンペーンを作って", "スキル"),
    ):
        app.cfg.locale = locale
        scope = "telegram:" + locale
        text = app.bus.emit_sync(
            "turn.start", text=request, scope=scope, role="admin"
        ).data["text"]
        assert "gm-campaign" in text and "skill_load" in text and label in text
        result = app.bus.emit_sync(
            "tool.post",
            scope=scope,
            tool="git_diff",
            args={},
            result="changes",
            ok=True,
        ).data["result"]
        assert "code-review" in result and label in result


def test_hints_ignore_embedded_prompts_and_unrelated_words(assistant):
    app, _ = assistant
    for msg in (
        "Составь текст. Prompt: Северная орбита",
        "Please discuss this new campaigning idea",
    ):
        text = app.bus.emit_sync(
            "turn.start", scope=SCOPE, role="admin", text=msg
        ).data["text"]
        assert KEY not in text and "gm-campaign" not in text


def test_game_guidance_describes_player_controls(assistant):
    from ely.i18n import pack

    _, skills = assistant
    guide = skills.skill_load("gm-campaign")
    assert "/gm" not in guide
    t = pack("ru")["game"]
    for action in (
        "btn_new_party",
        "btn_sit",
        "btn_leave",
        "btn_table",
        "btn_ask",
        "btn_add_hero",
        "btn_clock",
        "btn_wardrobe",
        "table_apply",
    ):
        assert t[action] in guide
    assert "Mini App" in guide and "Telegram" in guide


def test_stock_guide_migration_keeps_local_edits(assistant, monkeypatch):
    import hashlib
    import sys

    _, skills = assistant
    guide = skills.find("gm-campaign")
    plugin = sys.modules[type(skills).__module__]
    original = guide.path.read_bytes()
    old = original + b"\nold stock guide"
    guide.path.write_bytes(old)
    monkeypatch.setattr(
        plugin, "PREVIOUS_GUIDES", {"gm-campaign": {hashlib.sha256(old).hexdigest()}}
    )
    skills.setup(skills.ctx)
    assert guide.path.read_bytes() == original
    assert skills.library.history("gm-campaign")[0].read_bytes() == old
    custom = old + b"\nuser edit"
    guide.path.write_bytes(custom)
    skills.setup(skills.ctx)
    assert guide.path.read_bytes() == custom
    guide.path.write_bytes(old)
    local = guide.path.with_name("notes.md")
    local.write_text("notes")
    skills.setup(skills.ctx)
    assert guide.path.read_bytes() == old and local.read_text() == "notes"


def test_activation_cannot_add_uninstalled_or_privileged_tools(assistant):
    app, _ = assistant
    assert "sandbox_test" not in app.registry.tools
    assert "skill_feedback" in app.registry.tools
    with closing(app.agent(session_id="reader", scope=SCOPE, role="guest")) as guest:
        app.bus.emit_sync(
            "tools.activate",
            session="reader",
            scope=SCOPE,
            names=["skill_feedback", "sandbox_test"],
        )
        assert not {"skill_feedback", "sandbox_test"} & guest.active


@pytest.mark.parametrize(
    "locale,request_text",
    [
        ("ru", "Помоги создать партию"),
        ("en", "Please start a new campaign"),
        ("zh", "请帮我创建战役"),
        ("ja", "新規キャンペーンを作って"),
    ],
)
def test_feed_keeps_request_when_live_skills_add_localized_prefix(
    assistant, locale, request_text
):
    app, _ = assistant
    app.cfg.locale = locale
    feed = app.registry.plugins["local_web"].instance.feed
    ev = app.bus.emit_sync(
        "turn.start", session="panel", scope=SCOPE, text=request_text, role="admin"
    )
    assert "gm-campaign" in ev.data["text"]
    entries, _ = feed.since()
    assert [entry["about"] for entry in entries if entry["kind"] == "turn.start"] == [
        request_text
    ]


@pytest.mark.parametrize("event_name", ["turn.start", "tool.post"])
@pytest.mark.parametrize("outcome", ["late", "failed"])
def test_late_hint_can_be_retried_once(assistant, event_name, outcome):
    from threading import Event

    from ely.kernel.bus import Bus

    app, skills = assistant
    if event_name == "turn.start":
        handler, field, key = skills.suggest_skill, "text", KEY
        data = {"text": REQUEST}
    else:
        handler, field, key = skills.suggest_by_tool, "result", "code-review"
        data = {"tool": "git_diff", "args": {}, "ok": True, "result": "diff"}
    release, prepared = Event(), Event()

    def interrupted(ev):
        handler(ev)
        if key in ev.data[field]:
            prepared.set()
        if outcome == "failed":
            raise RuntimeError("simulate a discarded hook result")
        release.wait(5)

    with closing(Bus()) as bus:
        bus.on(event_name, interrupted, owner="skills")
        try:
            first = bus.emit_sync(event_name, scope=SCOPE, **data,
                                  hook_timeout=0.05 if outcome == "late" else 3)
            assert first.outcomes[0].state == outcome
            assert prepared.wait(3)
            assert first.data[field] == data[field]
            retry = app.bus.emit_sync(event_name, scope=SCOPE, **data, hook_timeout=3)
            assert key in retry.data[field]
        finally:
            release.set()
    third = app.bus.emit_sync(event_name, scope=SCOPE, **data, hook_timeout=3)
    assert key not in third.data[field]
