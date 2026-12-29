"""Evaluate source quality."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

PRIMARY = re.compile(
    r"(^|\.)(docs?|developer|api|spec|man)\.|"
    r"(readthedocs\.io|github\.com|gitlab\.com|arxiv\.org|acm\.org|ieee\.org|"
    r"nature\.com|science\.org|pubmed\.ncbi\.nlm\.nih\.gov|rfc-editor\.org|"
    r"w3\.org|python\.org|mozilla\.org|kernel\.org|postgresql\.org|"
    r"sqlite\.org|llvm\.org|iso\.org)$|"
    r"\.(gov|gov\.\w+|edu|mil)$", re.I)

SOLID = re.compile(
    r"(stackoverflow\.com|serverfault\.com|superuser\.com|wikipedia\.org|"
    r"habr\.com|lwn\.net|phoronix\.com|reuters\.com|apnews\.com|bbc\.co\.uk|"
    r"nixos\.org|archlinux\.org|debian\.org|redhat\.com|huggingface\.co)$", re.I)

AGGREGATOR = re.compile(
    r"(medium\.com|dev\.to|hashnode|substack\.com|quora\.com|reddit\.com|"
    r"pinterest\.|answers\.|blogspot\.|wordpress\.com)", re.I)

FARM_TITLE = re.compile(
    r"^\s*(топ[- ]?\d+|\d+\s+(лучших|способов|причин|советов|вещей)|"
    r"top\s+\d+|\d+\s+(best|ways|reasons|tips)|"
    r"всё,? что нужно знать|complete guide to)", re.I)

FARM_BODY = re.compile(
    r"(подпишитесь на наш|партнёрск\w+ ссылк|реклам\w+ материал|"
    r"affiliate link|sponsored content|читайте также:.*читайте также:)", re.I)

@dataclass
class Score:
    value: int = 50
    tier: str = "unknown"
    reasons: list[str] = field(default_factory=list)
    penalties: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.value >= 35

    def line(self) -> str:
        good = ", ".join(self.reasons[:3])
        bad = ", ".join(self.penalties[:3])
        parts = [f"{self.value}/100", self.tier]
        if good:
            parts.append(f"+ {good}")
        if bad:
            parts.append(f"− {bad}")
        return "  ".join(parts)

def looks_like_index(url: str) -> bool:

    from urllib.parse import urlparse

    path = urlparse(url).path.strip("/")
    if not path:
        return True
    parts = [p for p in path.split("/") if p]

    if any(part.lower() in LISTING_WORDS for part in parts[:-1]):
        return True
    tail = parts[-1].lower()

    if any(sign.isdigit() for sign in tail) and len(tail) > 3:
        return False
    if len(tail) > 24 or tail.count("-") >= 3:
        return False
    return tail in INDEX_WORDS or len(parts) <= 2 and tail in INDEX_WORDS

INDEX_WORDS = {
    "news", "novosti", "новости", "articles", "article", "blog", "posts",
    "feed", "tag", "tags", "topic", "topics", "category", "categories",
    "hubs", "all", "latest", "index", "main",
}

LISTING_WORDS = {"tag", "tags", "topic", "topics", "theme", "hubs",
                 "label", "metka", "метка"}

class Blacklist:
    """Track domains rejected by users through explicit feedback."""

    def __init__(self, path: Path):
        self.path = path
        self.domains: set[str] = set()
        if path.exists():
            self.domains = {
                line.strip().lower()
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#")}

    def add(self, domain: str) -> None:
        self.domains.add(domain.lower().lstrip("."))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            "# домены, которые пользователь пометил как мусор\n" +
            "\n".join(sorted(self.domains)) + "\n", encoding="utf-8")

    def blocks(self, domain: str) -> bool:
        host = domain.lower().split(":")[0]
        return any(host == d.split(":")[0] or host.endswith("." + d.split(":")[0])
                   for d in self.domains)

def domain_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host

def score_source(page, blacklist: Blacklist | None = None,
                 topic_needs_fresh: bool = False) -> Score:
    """Accept an extracted page or an object with title, text and author fields."""
    host = domain_of(page.url)
    s = Score()

    if blacklist and blacklist.blocks(host):
        return Score(0, "чёрный список", penalties=["домен в чёрном списке"])

    if PRIMARY.search(host):
        s.value, s.tier = 85, "первоисточник"
        s.reasons.append("официальная документация или научный источник")
    elif SOLID.search(host):
        s.value, s.tier = 70, "надёжный"
        s.reasons.append("проверенная площадка")
    elif AGGREGATOR.search(host):
        s.value, s.tier = 45, "агрегатор"
        s.penalties.append("площадка без редактуры")
    else:
        s.value, s.tier = 50, "обычный"

    if page.author:
        s.value += 8
        s.reasons.append("есть автор")
    else:
        s.value -= 6
        s.penalties.append("нет автора")

    if page.published:
        s.value += 6
        s.reasons.append(f"дата {page.published}")
        if age := _age_days(page.published):
            if topic_needs_fresh and age > 730:
                s.value -= 15
                s.penalties.append(f"устарел на {age // 365} г.")
            elif age < 400:
                s.value += 4
    else:
        s.value -= 10 if topic_needs_fresh else 5
        s.penalties.append("нет даты публикации")

    if page.words < 150:
        s.value -= 12
        s.penalties.append(f"мало текста ({page.words} слов)")
    elif page.words > 600:
        s.value += 5
        s.reasons.append("развёрнутый материал")

    density = page.links / max(page.words, 1)
    if density > 0.08:
        s.value -= 12
        s.penalties.append("ссылок больше, чем текста")

    if FARM_TITLE.search(page.title or ""):
        s.value -= 15
        s.penalties.append("заголовок-приманка")
    if FARM_BODY.search(page.text[:4000]):
        s.value -= 12
        s.penalties.append("признаки контент-фермы")

    if not page.author and not page.published and page.words < 400:
        s.value -= 10
        s.penalties.append("ни автора, ни даты, ни объёма")

    s.value = max(0, min(100, s.value))
    return s

def _age_days(published: str) -> int:
    try:
        d = datetime.strptime(published[:10], "%Y-%m-%d").date()
    except ValueError:
        return 0
    return (date.today() - d).days

NUMBER_RX = re.compile(r"\b\d[\d\s.,]*(?:%|процент\w*|млн|млрд|тыс|ГБ|МБ|мс|с|км|кг)?\b")

def cross_check(pages: list) -> dict:

    seen: dict[str, set[str]] = {}
    for page in pages:
        host = domain_of(page.url)
        for match in NUMBER_RX.findall(page.text[:6000]):
            token = " ".join(match.split())
            if len(token) < 2 or token.isspace():
                continue
            seen.setdefault(token, set()).add(host)

    agreed = {k: sorted(v) for k, v in seen.items() if len(v) > 1}
    single = [k for k, v in seen.items() if len(v) == 1]
    return {
        "подтверждено_несколькими": dict(sorted(
            agreed.items(), key=lambda kv: -len(kv[1]))[:15]),
        "встречается_однажды": single[:15],
    }

def dedup(pages: list, threshold: float = 0.75) -> list:
    """Identify syndicated copies by comparing sets of word trigrams."""
    kept: list = []
    fingerprints: list[set[str]] = []
    for page in pages:
        words = page.text.lower().split()[:800]
        shingles = {" ".join(words[i:i + 3]) for i in range(len(words) - 2)}
        if not shingles:
            continue
        duplicate = False
        for existing in fingerprints:
            overlap = len(shingles & existing) / max(1, min(len(shingles), len(existing)))
            if overlap > threshold:
                duplicate = True
                break
        if not duplicate:
            kept.append(page)
            fingerprints.append(shingles)
    return kept
