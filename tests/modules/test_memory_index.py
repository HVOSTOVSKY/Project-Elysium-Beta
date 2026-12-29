"""Check semantic memory index updates after edits."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace as NS


def check(name: str, ok: bool, detail: str = "") -> None:
    assert ok, f"{name} {detail}"


class Fake:
    """Count texts processed by the test embedder."""
    model = "bge-m3-Q8_0.gguf"

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.last_error = ""

    def embed(self, texts: list[str]) -> list[bytes]:
        from modules.agent.memory.vectors import pack
        self.asked += texts
        return [pack([float(len(t)), 1.0]) for t in texts]


def test_prefix() -> None:
    print("\n── инструкция к запросу")
    from modules.agent.memory.vectors import QUERY_INSTRUCT, query_prefix
    check("Qwen3 — со своей инструкцией", query_prefix("Qwen3-Embedding-0.6B-Q8_0.gguf") == QUERY_INSTRUCT)
    check("bge-m3 — без", query_prefix("bge-m3-Q8_0.gguf") == "")
    from modules.agent.memory.vectors import sense_defaults
    check("сита по модели: у bge-m3 шкала выше", sense_defaults("bge-m3-Q8_0.gguf") == (0.46, 0.12)
          and sense_defaults("Qwen3-Embedding-0.6B-Q8_0.gguf") == (0.33, 0.17))


def test_index() -> None:
    print("\n── указатель")
    from modules.agent.memory.indexing import index, is_stub
    from modules.agent.memory.vectors import VectorIndex
    vec = VectorIndex(sqlite3.connect(":memory:"))
    emb = Fake()
    rows = [("kb", 1, 0, "", "Железо: GPU X, 8 ГБ"), ("fact", 5, 0, "tg:1", "Зовут Ника")]
    index(emb, vec, rows)
    emb.asked.clear()
    index(emb, vec, rows)
    check("посчитанное не пересчитывается", emb.asked == [])
    rows[0] = ("kb", 1, 0, "", "Железо: GPU X, 8 ГБ, 31 ГБ оперативной")
    index(emb, vec, rows)
    check("правка на месте — пересчитана", emb.asked == [rows[0][4]], str(emb.asked))
    emb.model = "другая.gguf"
    emb.asked.clear()
    index(emb, vec, rows)
    check("смена модели — пересчёт всего", len(emb.asked) == 2)

    vec.put([("fact", 9, 0, "tg:1", "забытый факт", b"\0" * 8),
             ("fact", 7, 0, "tg:2", "чужая область", b"\0" * 8)], model=emb.model)
    gone = vec.prune({(r[0], r[1], r[2]) for r in rows}, ["tg:1"])
    left = {(k, r) for k, r in vec.db.execute("SELECT kind, ref FROM vectors")}
    check("сирота в собранной области убрана", gone == 1 and ("fact", 9) not in left, str(left))
    check("несобранную область не трогаем", ("fact", 7) in left)
    check("пустышки узнаются",
          is_stub("Привет!. (модель была недоступна, выжимка не сделана)")
          and is_stub("DDRK (модель). Пока ничего не известно.") and not is_stub("Ника (человек). музыкант"))


def test_collect_skips_stubs() -> None:
    print("\n── сборка без пустышек")
    from modules.agent.memory.indexing import collect
    eps = [{"id": 1, "title": "Привет!", "summary": "(модель была недоступна, выжимка не сделана)"},
           {"id": 2, "title": "Сад", "summary": "Сделали сад воспоминаний"}]
    db = sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE kb_docs(id, title, summary); CREATE TABLE pages(entity, facts, prose);"
                     "CREATE TABLE entities(id, scope);"
                     "INSERT INTO pages VALUES(1, '', 'DDRK (модель). Пока ничего не известно.');"
                     "INSERT INTO pages VALUES(2, '', 'Ника (человек). музыкант');"
                     "INSERT INTO entities VALUES(1, 's'); INSERT INTO entities VALUES(2, 's');")
    store = NS(db=db, facts=lambda scope, limit: [], episodes=lambda scope, limit: eps,
               scenes=lambda scope, limit: [])
    got = {(r[0], r[1]) for r in collect(store, ["s"])}
    check("эпизод-пустышка и пустая карточка не идут в указатель",
          got == {("episode", 2), ("page", 2)}, str(got))
