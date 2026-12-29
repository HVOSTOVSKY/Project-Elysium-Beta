"""Semantic lookup selects tested procedures and excludes drafts."""
import json
from types import SimpleNamespace as NS

from modules.agent.skills.library import Skill
from modules.agent.skills.plugin import SkillsPlugin


def learning(tmp_path):
    from ely.core.store import Store
    from modules.agent.memory.learning import Learning
    return Learning(Store(tmp_path / "ely.db"))


def memory(db):
    from modules.agent.memory.plugin import MemoryPlugin
    p = MemoryPlugin.__new__(MemoryPlugin)
    p.learning, p.store = db, db.store
    p._learning_turns, p._learning_selected = {}, {}
    p._semantic = lambda *args: []
    return p


def skill(tmp_path, stage='tested'):
    p = tmp_path / 'SKILL.md'
    p.write_text(f'---\nname: layered-memory\nstage: {stage}\ndescription: Многоуровневый поиск опыта\n---\nСначала проверь индекс и первичные записи.')
    return Skill('layered-memory', 'Грузи для многоуровневого поиска опыта.', stage, p,
                 body='Сначала проверь индекс и первичные записи.', origin='user')


def plugin(tmp_path):
    p = SkillsPlugin.__new__(SkillsPlugin)
    p.all = lambda: [skill(tmp_path)]
    p.find = lambda name: next((s for s in p.all() if s.name == name), None)
    p.app = None
    p._suggested = {}
    p._loaded_at = {}
    p._at_table = lambda scope: False
    p._scope = lambda: 'default'
    return p


def test_collection_tracks_current_version_and_never_drafts(tmp_path):
    p = plugin(tmp_path)
    rows = p.semantic_rows('default')
    assert rows and rows[0][0] == 'procedure' and rows[0][3] == 'default'
    proof = json.loads(rows[0][4])
    assert proof['name'] == 'layered-memory' and proof['stage'] == 'tested' and proof['version']
    assert p.valid_procedure(rows[0][1], rows[0][4], 'default')
    p.all = lambda: [skill(tmp_path, 'draft')]
    assert not p.semantic_rows('default')
    assert not p.valid_procedure(rows[0][1], rows[0][4], 'default')
    assert not p.valid_procedure(rows[0][1], rows[0][4], 'guest')


def test_primary_version_beats_stale_vector(tmp_path):
    p = plugin(tmp_path)
    current = skill(tmp_path)
    p.all = lambda: [current]
    rows = p.semantic_rows('default')
    current.path.write_text('new version; no stale instructions')
    assert not p.valid_procedure(rows[0][1], rows[0][4], 'default')


def test_semantic_hint_is_only_for_tasks_and_owner(tmp_path):
    p = plugin(tmp_path)
    rows = p.semantic_rows('default')
    calls = []
    def search(query, scope, limit):
        calls.append(query)
        return [(.9, 'procedure', rows[0][1], rows[0][4])]
    mem = NS(_semantic=search)
    p.app = NS(registry=NS(plugins={'memory': NS(instance=mem)}))
    text = 'Помоги вернуть прежний опыт, когда одних совпадений слов недостаточно'
    card, names = p.semantic_hint(text, 'default', set())
    assert names == ['layered-memory'] and 'skill_load' in card
    assert len(card) < 600
    calls.clear()
    for query, scope in [('вчера говорили про память и код', 'default'), (text, 'guest'), ('привет', 'default'), ('как у тебя сегодня с настроением?', 'default')]:
        assert p.semantic_hint(query, scope, set()) == ('', [])
    assert not calls
    assert p.semantic_hint(text, 'default', {'default:layered-memory'}) == ('', [])
    calls.clear()
    mem.procedures_ready = lambda: False
    assert p.semantic_hint(text, 'default', set()) == ('', [])
    assert not calls, 'первый запрос не должен ждать ещё строящийся указатель'


def test_real_index_pipeline_rechecks_procedure_and_scope(tmp_path):
    import struct

    from modules.agent.memory.core import Core
    from modules.agent.memory.pages import Pages
    from modules.agent.memory.plugin import MemoryPlugin
    from modules.agent.memory.vectors import VectorIndex
    skills = plugin(tmp_path)
    current = skill(tmp_path)
    skills.all = lambda: [current]
    db = learning(tmp_path)
    Core(db.db)
    Pages(db.db)
    mem = memory(db)
    registry = NS(plugins={'skills': NS(instance=skills), 'memory': NS(instance=mem)})
    mem.app = skills.app = NS(registry=registry)
    mem.embedder = NS(model='fixture', embed=lambda *a, **k: [struct.pack('ff', 1., 0.)])
    mem.vectors = VectorIndex(db.db)
    mem.recall_timeout, mem.sense_floor, mem.sense_gap = 4., .46, .12
    mem._semantic = MemoryPlugin._semantic.__get__(mem, MemoryPlugin)
    rows = mem.index_rows(['default'])
    procedures = [row for row in rows if row[0] == 'procedure']
    assert procedures
    mem.vectors.put([(*row, struct.pack('ff', 1., 0.)) for row in procedures], model='fixture')
    mem.vectors.put([('fact', i, 0, 'default', 'noise', struct.pack('ff', 0., 1.)) for i in range(10)], model='fixture')
    assert any(kind == 'procedure' for _, kind, _, _ in mem._semantic('перефраз задачи', 'default', 8))
    assert not mem._semantic('перефраз задачи', 'guest', 8)
    current.path.write_text('changed; old vector must not return')
    assert not any(kind == 'procedure' for _, kind, _, _ in mem._semantic('перефраз задачи', 'default', 8))


def test_procedures_prepare_without_wait_or_repeat_embeddings(tmp_path):
    import struct
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from modules.agent.memory.vectors import VectorIndex

    skills = plugin(tmp_path)
    mem = memory(learning(tmp_path))
    mem.app = NS(registry=NS(plugins={'skills': NS(instance=skills)}))
    mem.vectors = VectorIndex(mem.store.db)
    started, finish = threading.Event(), threading.Event()
    calls = []
    def embed(texts):
        calls.append(texts)
        started.set()
        assert finish.wait(3)
        return [struct.pack('ff', 1., 0.) for _ in texts]
    mem.embedder = NS(model='fixture', embed=embed)
    mem._procedure_index_lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=1) as pool:
        mem._recall_pool = pool
        mem.prepare_procedures()
        assert started.wait(2)
        assert not mem.vectors.count(), 'вызов уже вернулся, индекс ещё считается'
        mem.prepare_procedures()
        finish.set()
        mem._procedure_index_future.result(timeout=3)
        assert mem.vectors.count()['procedure'] == 1
        mem.prepare_procedures()
        assert len(calls) == 1, 'один запрос не должен запускать индексацию повторно'
