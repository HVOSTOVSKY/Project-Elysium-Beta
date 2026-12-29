"""Verify game questions, retries, profile language and private delivery."""

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from ely.core.heavy import heavy_job
from ely.core.initiative import initiative_turn
from ely.core.llm import LLMError, Reply
from ely.workstation import game_launcher_env
from modules.communications.local_web.overlay_hints import OverlayHints
from modules.communications.local_web.plugin import LocalWebPlugin
from modules.integrations.desktop import gamesmith, hints
from modules.integrations.desktop.plugin import DesktopPlugin

ASK = {"game": "River", "where": "塔", "question": "Find the key?", "level": 2}
LANG = [
    ("en", "English", "Ask Eliza"),
    ("ru", "Russian", "Спросить Элизу"),
    ("ja", "Japanese", "エリザに聞く"),
    ("zh", "Simplified Chinese", "询问伊丽莎"),
]


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    sent = []
    cfg = NS(locale="en", paths=NS(home=tmp_path))
    ctx = NS(cfg=cfg, log=logging.getLogger("test.desktop"))

    def chat(messages, **kwargs):
        assert not kwargs.get("tools")
        sent.append(messages)
        return Reply(content="Under the clock.")

    models = NS(alive=lambda: True)
    registry = NS(services={"models": models}, plugins={})
    app = NS(
        llm=NS(chat=chat, health=lambda: (models.alive(), "ok")), registry=registry
    )
    web = LocalWebPlugin()
    from modules.communications.local_web.feed import Feed

    web.feed = Feed()
    web.ctx = ctx
    web.app = app
    web.role = "admin"
    web.enabled = True
    web.port = 18777
    web.server = True
    web.overlay_hints = OverlayHints(web)
    monkeypatch.setattr(web.overlay_hints, "start", lambda: None)
    registry.plugins["local_web"] = NS(instance=web)
    desk = DesktopPlugin()
    desk.setup(ctx)
    desk.app = app
    monkeypatch.setattr(gamesmith, "public_rows", lambda *a: [{"text": "秘密の場所"}])
    return NS(
        desk=desk,
        web=web,
        overlay=web.overlay_hints,
        home=tmp_path,
        cfg=cfg,
        sent=sent,
        models=models,
        llm=app.llm,
    )


@pytest.mark.parametrize("locale,language,label", LANG)
def test_prompts_and_saved_question(bridge, locale, language, label):
    b = bridge
    b.cfg.locale = locale
    assert not b.overlay.request(ASK)["queued"]
    assert not b.desk.game_hint(ASK)["queued"]
    for system, user in b.sent:
        assert system["role"] == "system" and language in system["content"]
        assert not re.search("[а-яА-Я]", system["content"])
        assert ASK["where"] in user["content"] and "spoiler" in system["content"]
    assert "秘密" not in b.sent[0][1]["content"] and "秘密" in b.sent[1][1]["content"]
    b.models.alive = lambda: False
    for fetch in (b.overlay.request, b.desk.game_hint):
        result = fetch(ASK)
        assert result["queued"]
        assert re.search(
            {"en": "saved", "ru": "вопрос", "zh": "已保存", "ja": "保存"}[locale],
            result["text"],
            re.I,
        )
    grant = b.web.game_environment()
    assert game_launcher_env(b.home, bridge=grant)["GAMESMITH_HINT_LOCALE"] == locale


@pytest.mark.parametrize("source", ["overlay", "desktop"])
def test_no_model_while_game_owns_device(bridge, source):
    b = bridge
    fetch = b.overlay.request if source == "overlay" else b.desk.game_hint
    with heavy_job(b.home, "GameSmith"):
        assert fetch(ASK)["queued"] and not b.sent
        assert fetch(ASK)["queued"]
    assert (
        len(b.overlay.pending() if source == "overlay" else hints.pending(b.home)) == 1
    )
    assert not fetch(ASK)["queued"]
    assert not (b.overlay.pending() if source == "overlay" else hints.pending(b.home))
    assert len(b.sent) == 1


@pytest.mark.parametrize("source", ["overlay", "desktop"])
def test_failed_inference_queues_once(bridge, source):
    b = bridge
    fetch = b.overlay.request if source == "overlay" else b.desk.game_hint

    def fail(*a, **k):
        raise LLMError("unavailable")

    b.llm.chat = fail
    assert fetch(ASK)["queued"]
    b.llm.chat = lambda *a, **k: Reply(content="")
    assert fetch(ASK)["queued"]
    assert (
        len(b.overlay.pending() if source == "overlay" else hints.pending(b.home)) == 1
    )
    b.llm.chat = lambda *a, **k: NS(content="inject", tool_calls=[{}])
    with pytest.raises(ValueError):
        fetch(ASK)


def test_shutdown_during_hint_formatting_preserves_pending_question(bridge, monkeypatch):
    hints.queue(bridge.home, ASK)
    original = hints.service_text

    def shutdown(*args):
        bridge.desk.teardown()
        return original(*args)

    monkeypatch.setattr(hints, "service_text", shutdown)
    monkeypatch.setattr(bridge.web, "initiate_tracked", lambda *_: pytest.fail("Late delivery"))
    bridge.desk._deliver_hints(bridge.home)
    assert bridge.desk.ctx is None
    assert [row["question"] for row in hints.pending(bridge.home)] == [ASK["question"]]


def test_busy_chat_and_new_question_during_delivery(bridge):
    b = bridge
    b.models.alive = lambda: False
    b.desk.game_hint(ASK)
    b.models.alive = lambda: True
    b.desk.app.registry.plugins["local_web"].instance = NS(initiate=lambda _: "")
    b.desk._deliver_hints(b.home)
    assert len(hints.pending(b.home)) == 1
    calls = []

    def initiate(text):
        calls.append(text)
        hints.queue(b.home, dict(ASK, question="Next?"))
        return "1"

    b.desk.app.registry.plugins["local_web"].instance.initiate = initiate
    b.cfg.locale = "zh"
    b.desk._deliver_hints(b.home)
    assert [r["question"] for r in hints.pending(b.home)] == ["Next?"]
    assert "Simplified Chinese" in calls[0] and "Find the key?" in calls[0]
    agent = NS(
        cfg=NS(agent=NS(max_turns=40, max_tool_calls=30, turn_timeout=300)),
        tool_allowlist=None,
    )
    with initiative_turn(agent, calls[0]):
        assert agent.tool_allowlist == set()
    assert agent.tool_allowlist is None


def test_corrupt_queue_is_preserved_and_does_not_run(bridge):
    b = bridge
    for path, load in [
        (b.overlay.path, b.overlay.pending),
        (b.home / "games/hints.json", lambda: hints.pending(b.home)),
    ]:
        path.parent.mkdir(exist_ok=True)
        for content in ("not-json", "[{}]", json.dumps([dict(ASK, level=True)])):
            path.write_text(content)
            with pytest.raises(ValueError):
                load()
            assert path.read_text() == content
    assert b.sent == []


def test_full_queue_preserves_earliest_question(bridge):
    b = bridge
    b.models.alive = lambda: False
    for i in range(10):
        b.desk.game_hint(dict(ASK, question=str(i)))
    with pytest.raises(ValueError):
        b.desk.game_hint(ASK)
    assert [v["question"] for v in hints.pending(b.home)] == list(map(str, range(10)))


def test_overlay_delivers_long_deferred_answer(bridge):
    b = bridge
    b.models.alive = lambda: False
    b.overlay.request(ASK)
    b.models.alive = lambda: True
    b.llm.chat = lambda *a, **kw: Reply(content="x" * 800 + " finish")
    b.overlay.flush()
    assert b.web.feed.since(0)[0][0]["text"].endswith(" finish")


@pytest.mark.parametrize("locale,language,label", LANG)
def test_game_menu_on_node(locale, language, label):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for overlay execution")
    menu = (
        Path(__file__).resolve().parents[1] / "gamesmith/overlay/menu.js"
    ).read_text()
    before = menu.index("  if (document.readyState")
    script = (
        menu[:before]
        + "console.log(JSON.stringify([secEliza(),SECTIONS[1][1],elizaWhere()]));})();"
    )
    setup = "const window={};const $gameMap=window.$gameMap={mapId:()=>1};const $dataMapInfos=window.$dataMapInfos={1:{name:'Lighthouse'}};"
    output = subprocess.run(
        [node],
        input=setup + script,
        env={"GAMESMITH_HINT_LOCALE": locale},
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    html, nav, location = json.loads(output.stdout)
    assert label in html and nav == label and "Lighthouse" in location
    if locale != "ru":
        assert not re.search("[А-Яа-я]", html + location)


@pytest.mark.parametrize("outcome", ["success", "error", "stopped", "empty"])
def test_only_acknowledge_visible_finished_chat(bridge, monkeypatch, outcome):
    import threading
    import time

    b = bridge
    web = b.web
    web.log = logging.getLogger("panel")
    web._jobs_lock = threading.Lock()
    web._jobs = {}
    web.owner_scope = lambda: "local"
    web.save_attachments = lambda _: []
    began = threading.Event()
    finish = threading.Event()
    flags = []

    def chat(text, job, files):
        flags.append(job.get("initiative"))
        began.set()
        assert finish.wait(4)
        if outcome == "error":
            raise RuntimeError("model unavailable")
        return {
            "text": "" if outcome == "empty" else "Look up.",
            "stopped": "timed out" if outcome == "stopped" else "",
        }

    monkeypatch.setattr(web, "chat", chat)
    hints.queue(b.home, ASK)
    try:
        b.desk._deliver_hints(b.home)
        assert began.wait(3)
        assert len(hints.pending(b.home)) == 1
        hints.queue(b.home, dict(ASK, question="Second"))
        b.desk._deliver_hints(b.home)
    finally:
        finish.set()
    job = next(iter(web._jobs.values()))
    deadline = time.monotonic() + 4
    while not job.get("finished") and time.monotonic() < deadline:
        time.sleep(0.02)
    assert job.get("finished") and flags == [True]
    expected = ["Second"] if outcome == "success" else [ASK["question"], "Second"]
    assert [r["question"] for r in hints.pending(b.home)] == expected


def test_deferred_question_is_not_an_autonomous_telegram_opener():
    from ely.core.initiative import OPENERS

    assert not hints.service_text([ASK]).startswith(OPENERS)


def test_busy_interleaving_never_steers_the_foreground_chat(bridge):
    import threading

    web = bridge.web
    web._jobs_lock = threading.Lock()
    web._jobs = {}

    def interleave(_):
        web._jobs["other"] = {"id": "other", "state": "running"}
        return []

    web.save_attachments = interleave
    web.owner_scope = lambda: "local"
    web._agent = NS(add_note=lambda _: pytest.fail("A hint changed the active task"))
    assert not web.initiate("pending question")


@pytest.mark.parametrize(
    "locale,unit",
    [("en", "1.5 h"), ("ru", "1,5 ч"), ("ja", "1.5 時間"), ("zh", "1.5 小时")],
)
def test_recent_game_context_and_digest(bridge, locale, unit):
    import time

    from modules.integrations.desktop import gameguard

    b = bridge
    b.cfg.locale = locale
    b.desk.enabled = True
    now = time.time()
    row = {
        "name": "River",
        "via": "steam",
        "started": now - 5600,
        "ended": now - 200,
        "notes": ["Bell"],
    }
    gameguard.save_session(b.home, row)
    digest = b.desk.games_digest()
    assert "Bell" in digest and unit in digest
    line = b.desk.game_line(row)
    assert "Steam" in line and "Bell" in line and not re.search("[а-яА-Я]", line)


@pytest.mark.parametrize("source", ["overlay", "desktop"])
def test_health_timeout_keeps_question(bridge, source):
    def offline():
        raise TimeoutError("timeout")

    bridge.models.alive = offline
    fetch = bridge.overlay.request if source == "overlay" else bridge.desk.game_hint
    assert fetch(ASK)["queued"]
    bridge.overlay.flush()
    bridge.desk._deliver_hints(bridge.home)
    assert not bridge.sent
    bridge.models.alive = lambda: True
    assert not fetch(ASK)["queued"]


def test_deferred_desktop_does_not_probe_model_during_game(bridge):
    hints.queue(bridge.home, ASK)
    bridge.models.alive = lambda: pytest.fail("Unexpected model probe")
    with heavy_job(bridge.home, "GameSmith"):
        bridge.desk._deliver_hints(bridge.home)
    assert len(hints.pending(bridge.home)) == 1


@pytest.mark.parametrize(
    "level,expected",
    [(1, "without the answer"), (2, "where to look"), (3, "exact solution")],
)
def test_requested_level_is_preserved(bridge, level, expected):
    row = dict(ASK, level=level)
    bridge.overlay.request(row)
    system, user = bridge.sent[0]
    assert expected in system["content"] and "only the supplied" in system["content"]
    assert json.loads(user["content"]) == row
    assert expected in hints.service_text([row], bridge.cfg)
