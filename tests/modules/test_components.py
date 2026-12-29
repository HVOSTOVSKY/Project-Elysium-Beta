"""Test data isolation and independent module loading."""

from pathlib import Path
from shutil import copytree
from types import SimpleNamespace

import pytest

from ely.app import App
from ely.core.scope import reset_scope, set_scope
from ely.kernel import Config


@pytest.fixture
def app(tmp_path):
    cfg = Config()
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / 'ely.db'
    cfg.plugins.dirs = [str(tmp_path / 'plugins')]
    for module in (Path(__file__).parents[2] / 'modules').glob('*/*/plugin.toml'):
        copytree(module.parent, tmp_path / 'plugins' / module.parent.name)
    copytree(Path(__file__).parents[2] / "bundled_skills", tmp_path / "plugins/skills/bundled")
    instance = App(cfg)
    token = set_scope('one')
    try:
        yield instance
    finally:
        reset_scope(token)
        instance.close()


def test_trace_boundaries(app):
    trace = app.registry.plugins['trace'].instance
    for scope in ('one', 'two'):
        app.bus.emit('turn.start', session='same', scope=scope, text='input-'+scope)
    app.bus.emit('tool.pre', tool='unattributed')
    app.bus.emit('tool.pre', tool='lookup', scope='one', session='same', args={'key':'hidden-value'})
    for scope in ('one', 'two'):
        app.bus.emit('turn.end', session='same', scope=scope, turn=SimpleNamespace(text='answer-'+scope))
    result = trace.trace_show()
    assert 'answer-one' in result and 'input-two' not in result
    assert 'lookup' in result and 'unattributed' not in result and 'hidden-value' not in result
    assert trace.trace_show(2) == trace.trace_show(999)
    assert '#1 ' in trace.trace_last() and '#2 ' not in trace.trace_last()
    assert app.store.db.execute('SELECT count(*) FROM traces').fetchone()[0] == 2


def candidate(store, scope, ids):
    return store.habits_upsert(scope, 'example', 1, episode_ids=ids, count=4,
        span_days=30, confidence=.9, mean_hour=8, first_seen=1, updated=2)


def test_habits_boundaries(app):
    h = app.registry.services['habits']
    other = candidate(app.store, 'two', [])
    assert h.habit_confirm(other).split("#")[0] == h.habit_confirm(999).split("#")[0]
    assert h.habit_reject(other).split("#")[0] == h.habit_reject(999).split("#")[0]
    assert app.store.habit(other)['status'] == 'candidate'
    app.store.habit_set_status(other, 'confirmed')
    assert h.habit_prepare(other).split("#")[0] == h.habit_prepare(999).split("#")[0]
    private = app.store.add_episode('s', 'hidden-text', 'private', scope='two')
    own = candidate(app.store, 'one', [private])
    h.habit_confirm(own)
    assert app.store.habit(own)['status'] == 'confirmed'
    assert 'hidden-text' not in h.habit_prepare(own)


def test_missing_dependency_does_not_import(app, tmp_path):
    folder = tmp_path / 'plugins' / 'probe'
    folder.mkdir()
    (folder / 'plugin.toml').write_text('name="probe"\nrequires=["absent"]')
    (folder / 'plugin.py').write_text("from pathlib import Path\nPath(__file__).with_suffix('.ran').touch()")
    app.registry.load_all()
    assert not (folder / 'plugin.ran').exists()
    assert 'absent' in app.registry.plugins['probe'].error


@pytest.mark.parametrize('name', ['trace', 'habits', 'tom', 'affect', 'rss', 'traits', 'music', 'design', 'video'])
def test_standalone_archive(name, tmp_path):
    import subprocess
    import sys
    from zipfile import ZipFile

    root = Path(__file__).parents[2]
    subprocess.run([sys.executable, str(root / 'tools/package_modules.py'), name,
                    '--output', str(tmp_path)], check=True)
    with ZipFile(tmp_path / f'{name}.zip') as archive:
        assert all(p.startswith(name + '/') for p in archive.namelist())
        archive.extractall(tmp_path / 'plugins')
    cfg = Config()
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / 'test.db'
    cfg.plugins.dirs = [str(tmp_path / 'plugins')]
    instance = App(cfg)
    try:
        assert list(instance.registry.plugins) == [name]
        assert instance.registry.plugins[name].instance is not None
        assert all(s['function']['name'] for s in instance.registry.schemas())
    finally:
        instance.close()


def test_cycle_and_failed_dependency(app, tmp_path):
    for name, requirement in [('first', 'second'), ('second', 'first'), ('caller', 'broken'), ('broken', '')]:
        path = tmp_path / 'plugins' / name
        path.mkdir()
        deps = [requirement] if requirement else []
        (path / 'plugin.toml').write_text(f'name="{name}"\nrequires={deps!r}')
        (path / 'plugin.py').write_text("raise RuntimeError('imported')")
    app.registry.load_all()
    assert 'imported' in app.registry.plugins['broken'].error
    for name in ('first', 'second', 'caller'):
        assert app.registry.plugins[name].status.value == 'disabled'
        assert 'imported' not in app.registry.plugins[name].error


def test_observations_respect_context():
    from modules.companion.tom import model as tom

    for phrase in ("не получилось", "было не отлично", "моя радость", "я радист"):
        assert "рад" not in tom.observe({}, phrase, now=100), phrase
    assert "рад" in tom.observe({}, "не получилось вчера, но сегодня получилось", now=100)
    assert "рад" in tom.observe({}, "я рада", now=100)
    assert "устал" not in tom.observe({}, "Он сказал «я устал»", now=100)
    assert "устал" in tom.observe({}, "я устала", now=100)


def test_reply_negation():
    from modules.companion.affect import model as affect

    for text in ("Не получилось", "не   рада", "структура", "отличного", "не здорово"):
        assert not affect.from_reply_text(text)[0].get("valence"), text
    assert affect.from_reply_text("Не получилось вчера, но сегодня получилось")[0]["valence"] > 0


def test_companion_scope_and_replayed_turn(app):
    tom = app.registry.plugins['tom'].instance
    affect = app.registry.plugins['affect'].instance
    event = {'scope': 'one', 'session': 'same', 'turn_id': '42', 'text': 'я устала'}
    app.bus.emit('turn.start', **event)
    assert tom.snapshot('one')
    assert not tom.snapshot('two')
    mood = app.store.mood('one')
    assert mood['note']
    assert not app.store.mood('two')['note']
    app.bus.emit('turn.start', **event)
    assert tom.snapshot('one')[0]['hits'] == 1
    assert app.store.mood('one') == mood
    assert affect.snapshot('one')['note'] == mood['note']


def test_feed_deduplicates_before_limit(app, monkeypatch):
    import io
    import urllib.request

    body = b'<rss><channel><item><title>A</title><link>a</link></item><item><title>B</title><link>b</link></item></channel></rss>'
    monkeypatch.setattr(urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(body))
    rss = app.registry.plugins['rss'].instance
    rss.feeds = ['https://feed.invalid/a', 'https://feed.invalid/b']
    assert [row['link'] for row in rss.fetch(4)] == ['a', 'b']
    assert not rss.fetch(4)


def test_atom_article_link():
    from modules.integrations.rss.plugin import RSSPlugin

    body = b'<feed><entry><title>A</title><link href="article"/><link rel="enclosure" href="media"/></entry></feed>'
    assert RSSPlugin._parse(body)[0]['link'] == 'article'


@pytest.mark.parametrize("scope", ["default", "one"])
def test_prompt_keeps_latest_traits(app, scope):
    for index in range(14):
        app.store.trait_add(scope, "decision", f"choice-{index:02d}", created=index + 1)
    app.store.trait_add("two", "decision", "unrelated", created=25)
    event = app.bus.emit("prompt.build", scope=scope)
    text = "\n".join(event.data["chunks"])
    assert "choice-13" in text and "choice-00" not in text
    assert text.count("choice-") == 12 and "unrelated" not in text


def test_trait_instruction_is_not_part_of_word():
    from modules.companion.traits.plugin import problem

    assert not problem("Уточнять, прежде чем что-нибудь обещать", "decision", "опыт")
    assert problem("Будь всегда весёлой", "decision", "опыт")


@pytest.mark.parametrize("locale,phrase,negative", [
    ("en","I'm tired today","I'm not tired today"),
    ("ru","Я устал","Я не устал"),
    ("ja","今日は疲れた","疲れていない"),
    ("zh","我很累","我不累"),
])
def test_localized_observation_without_copying_text(app,locale,phrase,negative):
    from ely.i18n import pack
    tom = app.registry.plugins["tom"].instance
    app.cfg.locale = locale
    tom.on_turn_start({"scope": "sample","text":negative})
    assert not tom.snapshot("sample")
    tom.on_turn_start({"scope": "sample","text":phrase+" MARKER"})
    event=app.bus.emit("prompt.build",scope="sample")
    text="\n".join(event.data["tail"])
    assert pack(locale)["signals"]["tired"] in text and "MARKER" not in text


def test_research_instructions_follow_actual_tools(app, monkeypatch):
    from ely.i18n import pack

    tools = app.registry.tools
    for locale in ("ru", "ja", "zh", "en"):
        app.cfg.locale = locale
        cue = pack(locale)["prompt"]["research"]
        assert cue in app.prompt.build("one")
        with monkeypatch.context() as patch:
            patch.delitem(tools, "web_search")
            assert cue not in app.prompt.build("one")
        with monkeypatch.context() as patch:
            patch.delitem(tools, "research")
            assert cue not in app.prompt.build("one")


@pytest.mark.parametrize("refusal", ["Партия не идёт", "Партия сейчас не идёт"])
def test_trace_distinguishes_refusals_without_recording_private_arguments(app, monkeypatch, refusal):
    from ely.core.safety import Level, Verdict
    from ely.i18n import pack

    app.cfg.locale = "ru"
    trace = app.registry.plugins["trace"].instance
    agent = app.agent(session_id="check", scope="one", approve=lambda *_: False)
    args = {"query": "hidden-query"}
    app.bus.emit("turn.start", session="check", scope="one", text="check")
    for level in (Level.DENY, Level.CONFIRM):
        monkeypatch.setattr(agent, "_judge", lambda *_, level=level: Verdict(level, "hidden-policy"))
        agent._run_tool("recall", args)
    monkeypatch.setattr(agent, "_judge", lambda *_: Verdict(Level.ALLOW))
    for stage in ("tool.executing", "tool.pre"):
        app.bus.on(stage, lambda ev: ev.cancel("hidden-reason"), owner="test", priority=8)
        assert "ОТМЕНЕНО" in agent._run_tool("recall", args)
    app.bus.emit("tool.pre", tool="gm_traits", session="check", scope="one")
    app.bus.emit(
        "tool.post", tool="gm_traits", session="check", scope="one",
        blocked=True, ok=False, result=f"ОТМЕНЕНО: {refusal} — hidden-identity",
    )
    app.bus.emit("turn.end", session="check", scope="one", turn=SimpleNamespace(text="done"))
    report = trace.trace_show()
    assert report.count("ОТМЕНЕНО") == 5, report
    payload = app.store.db.execute("SELECT payload FROM traces WHERE session='check'").fetchone()[0]
    assert "hidden-" not in report + payload
    for code in ("policy", "declined", "execution", "plugin", "no_game"):
        assert pack("ru")["trace_gate"][code] in report
