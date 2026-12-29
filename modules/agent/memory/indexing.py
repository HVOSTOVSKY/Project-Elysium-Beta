"""Build the vector index from existing memory entries."""
from __future__ import annotations

import re

BATCH = 32

STUBS = ("(модель была недоступна", "Пока ничего не известно.")

def is_stub(text: str) -> bool:
    return any(mark in text for mark in STUBS)

def collect(store, scopes: list[str]) -> list[tuple[str, int, int, str, str]]:

    out: list[tuple[str, int, int, str, str]] = []

    for row in store.db.execute("SELECT id, title, summary FROM kb_docs"):
        doc_id, title, body = int(row[0]), row[1] or "", row[2] or ""

        out.append(("kb", doc_id, 0, "", f"{title}. {body[:300]}"))
        for number, piece in enumerate(split(body, title), start=1):
            out.append(("kb", doc_id, number, "", piece))

    for scope in scopes:
        for fact in store.facts(scope=scope, limit=2000):

            pieces = split(fact.text) or [fact.text]
            for number, piece in enumerate(pieces):
                out.append(("fact", int(fact.id), number, scope, piece))
        for episode in store.episodes(scope=scope, limit=2000):

            if is_stub(str(episode["summary"] or "")):
                continue
            out.append(("episode", int(episode["id"]), 0, scope,
                        f"{episode['title']}. {episode['summary']}"))
        for scene in store.scenes(scope, limit=2000):
            out.append(("scene", int(scene["id"]), 0, scope,
                        f"{scene['topic']}. {scene['summary']}"))

        for row in store.db.execute(
                "SELECT p.entity, p.facts, p.prose FROM pages p "
                "JOIN entities e ON e.id=p.entity WHERE e.scope=?", (scope,)):
            text = (row[2] or row[1] or "").strip()
            if text and not is_stub(text):
                out.append(("page", int(row[0]), 0, scope, text))
    from .learning_rag import collect_learning
    out.extend(collect_learning(store, scopes))
    return out

def index(embedder, vectors, rows, only_new: bool = True, log=None) -> dict:

    model = getattr(embedder, "model", "") or ""
    done: dict[str, int] = {}
    todo = list(rows)
    if only_new:

        seen = vectors.known_texts(model)
        todo = [r for r in rows if seen.get((r[0], r[1], r[2])) != r[4]]
    for start in range(0, len(todo), BATCH):
        chunk = todo[start:start + BATCH]
        packed = embedder.embed([r[4] for r in chunk])
        if not packed:

            if log is not None:
                log.warning("индексация прервана на %d из %d: %s",
                            start, len(todo), embedder.last_error)
            break
        vectors.put([(kind, ref, part, scope, text, vec)
                     for (kind, ref, part, scope, text), vec
                     in zip(chunk, packed, strict=True)], model=model)
        for kind, _ref, _part, _scope, _text in chunk:
            done[kind] = done.get(kind, 0) + 1
    return done

CHUNK = 700

CHUNK_MIN = 120

def split(text: str, title: str = "") -> list[str]:

    body = str(text or "").strip()
    if not body:
        return []
    head = f"{title}. " if title else ""
    if len(body) <= CHUNK:
        return [head + body]

    out: list[str] = []
    current = ""
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if not para:
            continue
        if len(current) + len(para) + 1 <= CHUNK:
            current = f"{current}\n{para}" if current else para
            continue
        if current:
            out.append(head + current)

        while len(para) > CHUNK:
            cut = max(para.rfind(". ", 0, CHUNK), para.rfind("; ", 0, CHUNK))
            cut = cut + 1 if cut > CHUNK_MIN else CHUNK
            out.append(head + para[:cut].strip())
            para = para[cut:].strip()
        current = para
    if current:
        if len(current) < CHUNK_MIN and out:
            out[-1] += "\n" + current
        else:
            out.append(head + current)
    return out
