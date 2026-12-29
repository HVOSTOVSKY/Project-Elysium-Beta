"""Link episodes by similarity and proximity in time."""

from __future__ import annotations

from ely.core.morph import STOPWORDS, stems

SPAN_DAYS = 3.0

MIN_SHARED = 2

PER_EPISODE = 4

WINDOW = 120

_GENERIC = frozenset({
    "элиза", "проект", "вопрос", "разговор", "помощь", "спасибо",
    "сделать", "сделали", "работа", "работать", "сегодня",
})

def _topics(episode: dict) -> set[str]:
    """Extract meaningful stems from an episode title and summary."""
    text = f"{episode.get('title') or ''} {episode.get('summary') or ''}"
    return {s for s in stems(text.lower())
            if len(s) >= 4 and s not in STOPWORDS and s not in _GENERIC}

def associate(episodes: list[dict], *, span_days: float = SPAN_DAYS,
              min_shared: int = MIN_SHARED,
              per_episode: int = PER_EPISODE) -> list[dict]:

    rows = [e for e in episodes or []
            if int(e.get("id") or 0) > 0 and float(e.get("created") or 0) > 0]
    if len(rows) < 2:
        return []
    topics = {int(e["id"]): _topics(e) for e in rows}
    pairs: dict[tuple[int, int], dict] = {}
    for i, left in enumerate(rows):
        for right in rows[i + 1:]:
            a, b = sorted((int(left["id"]), int(right["id"])))
            if (a, b) in pairs:
                continue
            shared = topics[a] & topics[b]
            gap = abs(float(left["created"]) - float(right["created"])) / 86400.0
            why, score = "", 0.0
            if len(shared) >= min_shared:
                why, score = "тема", float(len(shared))
            if gap <= span_days:
                near = 2.0 - gap / max(span_days, 0.1)
                if near > score:
                    why, score = "рядом", round(near, 2)
            if why:
                pairs[(a, b)] = {"a": a, "b": b, "why": why, "score": score}

    count: dict[int, int] = {}
    out: list[dict] = []
    for link in sorted(pairs.values(),
                       key=lambda pair: (-pair["score"], pair["a"], pair["b"])):
        if count.get(link["a"], 0) >= per_episode \
                or count.get(link["b"], 0) >= per_episode:
            continue
        count[link["a"]] = count.get(link["a"], 0) + 1
        count[link["b"]] = count.get(link["b"], 0) + 1
        out.append(link)
    return out

def anchor_names(links: list[dict]) -> str:
    """Identify both ends of a link for debugging."""
    return "; ".join(f"{link['a']}—{link['b']}:{link['why']}" for link in links)
