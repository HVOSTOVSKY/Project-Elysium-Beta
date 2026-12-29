"""Research topics and manage a knowledge base."""

from __future__ import annotations

import re
import time

from ely.core.scope import current_scope, current_session
from ely.core.store import is_game_session
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

FRESH_TOPIC = re.compile(
    r"\b(версия|последн\w+|новост|сейчас|20\d\d|релиз|обновлен|цена|курс|"
    r"latest|current|release|news)\b|最新|現在|新闻|ニュース|目前|发布", re.I)

WORLD_QUESTION = re.compile(
    r"\b(кто так(ой|ая|ие)|что так(ое|ой)|чем известн|"
    r"последн\w* верси|свежая верси|сколько стоит|что нового|"
    r"курс\w*\s+(?:\w+\s+){0,2}?(?:доллар|евро|йен|юан|рубл|биткоин|валют|bitcoin|btc))", re.I)

WORLD_HINT = re.compile(
    r"\b(что за\b|вышл[аио]?\b|вышел|релиз|курс\w*\b|цен[аыу]\b|новост|"
    r"что случилось|сегодня|на данный момент|актуальн)", re.I)

DOESNT_KNOW = re.compile(
    r"не знаю|не уверена|не располагаю|не имею (?:сведений|информации|данных)|"
    r"нет (?:актуальн|свеж|достоверн)\w* (?:данн|информац|сведени)|"
    r"(?:на момент|после) (?:моего )?обучени|мои (?:знания|данные) (?:ограничен|заканчива)|"
    r"нет доступа к интернет|не могу (?:проверить|посмотреть) (?:в интернете|актуальн)",
    re.I)

WEB_TOOLS = {"research", "web_search", "web_fetch", "rss_news"}
LINK = re.compile(r"https?://[^\s<>\"')\]]+")
REFERENCE_TASK = re.compile(
    r"\b(?:сдела[йи]|созда[йи]|напиши|разработа[йи]|собери|build|create|write)\b"
    r"[^.\n]{0,100}?\b(?:html|презентац|сайт|лендинг|программ|приложени|"
    r"скрипт|утилит|интерфейс|дизайн|референс|модул|функц|класс|api|страниц|проект)", re.I)
WRITE_TOOLS = frozenset({"write_file", "edit_file", "patch", "create_project",
                         "create_presentation", "design_apply", "design_doc",
                         "selfdev_write", "selfdev_edit"})
NO_RESEARCH = re.compile(
    r"\b(?:без\s+(?:поиска|исследования|интернета|сети)|не\s+(?:ищи|гугли|открывай ссылк\w*)|"
    r"(?:do not|don['’]t|never)\s+(?:browse|search|research|open the link|use (?:the )?(?:internet|web))|"
    r"(?:without|no)\s+(?:(?:web|internet|online)\s+)?(?:search(?:ing)?|browsing|research|internet))\b|"
    r"(?:検索|調査|閲覧|アクセス)しない|ネットを使わず|オフラインで|"
    r"(?:不要|别|无需|不必)(?:上网|联网|搜索|查询|打开链接)|离线回答", re.I
)
EXPLICIT = re.compile(
    r"^\s*(?:(?:please\s+)?(?:research|look up|investigate)\b|"
    r"(?:изучи|исследуй|поищи)\b|请?(?:研究|查找|调查))|調べて|調査して", re.I
)

_SERVICE = re.compile(r"\[[^\]]*\]\n?")

def world_question(text: str) -> bool:
    said = _SERVICE.sub("", str(text or ""))
    return bool(WORLD_QUESTION.search(said) or ("?" in said and WORLD_HINT.search(said)))

def reference_task(text: str) -> bool:
    said = _SERVICE.sub("", str(text or ""))
    if re.search(r"\bпрезентаци[юи]\s+о\s+(?:самой\s+)?себе\b", said, re.I) and not re.search(
            r"\b(?:сравни\w*|источник\w*|поищи|интернет\w*|референс\w*|исследу\w*|актуальн\w*)\b", said, re.I):
        return False
    return bool(REFERENCE_TASK.search(said))

def variants(question: str, locale: str = "en") -> list[str]:
    """Keep requested dates and avoid adding a stale year or foreign keywords."""
    q = question.strip().rstrip("?？")
    if not q:
        return []
    out = [q]
    if not FRESH_TOPIC.search(q):
        suffix = {"ru": "документация", "ja": "ドキュメント", "zh": "文档"}.get(locale, "documentation")
        out.append(f"{q} {suffix}")
    elif not re.search(r"20[0-9]{2}", q):
        out.append(f"{q} {time.localtime().tm_year}")
    if len(q.split()) > 4 and not re.search(r"20[0-9]{2}", q):
        out.append(" ".join(q.split()[:4]))
    return out


def _conversation(ev) -> tuple[str, str]:
    return str(ev.get("scope") or current_scope()), str(ev.get("session") or "")


class ResearchPlugin(Plugin):
    manifest = Manifest(name="research", version="0.2.0",
                        provides=["tool:research", "tool:kb_add", "tool:kb_search",
                                  "tool:research_blueprint", "hook:turn.start", "hook:tool.pre",
                                  "hook:tool.post", "hook:turn.finishing", "hook:turn.end"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.log = ctx.log
        self.store = ctx.store
        self.app = None

        self._nudged: set[tuple[str, str]] = set()
        self._asked: dict[tuple[str, str], str] = {}
        self._search_count: dict[tuple[str, str], int] = {}
        self._blueprinted: set[tuple[str, str]] = set()

    @hook("turn.start", priority=8)
    def hint_search(self, ev) -> None:

        key = _conversation(ev)
        if not key[1]:
            return
        self.forget_turn(ev)
        text = str(ev.get("text") or "")

        if ev.get("scope") == "will" or (ev.get("role") and not ev.get("work_id") and reference_task(text)):
            return
        self._asked[key] = text
        if is_game_session(key[1]) or NO_RESEARCH.search(text) or not self._web():
            return
        said = _SERVICE.sub("", text)
        if LINK.search(said):
            self._require_context().bus.emit("tools.activate", names=["web_fetch"], session=key[1], scope=key[0])
            instruction = "Use web_fetch to inspect the supplied link before discussing its contents."
        elif reference_task(text):
            self._require_context().bus.emit("tools.activate", names=["research_blueprint", "web_fetch"], session=key[1], scope=key[0])
            instruction = ("Use research or web_search and web_fetch, then record the approach "
                           "with research_blueprint before writing files.")
        elif EXPLICIT.search(said) or world_question(text):
            instruction = "Use research to verify external facts and cite the relevant sources."
        else:
            return
        ev.data["text"] = f"[{instruction}]\n{text}"

    @hook("tool.pre", priority=6)
    def research_gate(self, ev) -> None:
        key = _conversation(ev)
        name = str(ev.get("tool") or "")
        if is_game_session(key[1]) or (name not in WRITE_TOOLS and name != "execute_code"):
            return
        asked = self._asked.get(key, "")
        if not reference_task(asked) or NO_RESEARCH.search(asked) or LINK.search(asked) or not self._web():
            return
        from ely.core.announcements import announcement
        if name == "execute_code" and not announcement((ev.get("args") or {}).get("code")):
            return
        missing = []
        if self._search_count.get(key, 0) < 2:
            missing.append("research (or web_search and web_fetch)")
        if key not in self._blueprinted:
            missing.append("research_blueprint(plan=...) with architecture and steps")
        if missing:
            ev.cancel("[RESEARCH_GATE_BLOCK]: Call " + ", then ".join(missing)
                      + " directly. Printing a tool call does not execute it.")

    @hook("tool.post", priority=40)
    def note_search(self, ev) -> None:
        if not ev.get("ok"):
            return
        name = str(ev.get("tool") or "")
        if name in WEB_TOOLS and ev.get("session"):
            key = _conversation(ev)
            self._search_count[key] = self._search_count.get(key, 0) + (2 if name == "research" else 1)

    @hook("turn.finishing", priority=40)
    def dont_know_without_search(self, ev) -> None:

        key = _conversation(ev)
        if (key in self._search_count or key in self._nudged
                or is_game_session(key[1])):
            return
        asked = self._asked.get(key, "")
        if NO_RESEARCH.search(asked) or LINK.search(asked) or not self._web():
            return
        needs_references = reference_task(asked)
        if not needs_references and not DOESNT_KNOW.search(str(ev.get("text") or "")):
            return
        if not needs_references and not world_question(asked):
            return
        self._nudged.add(key)
        before = str(ev.data.get("demand") or "")
        demand = (
            "Use research, read relevant references with web_fetch and complete the original task."
            if needs_references else
            "Use research to check the question and cite the sources. Report unsuccessful searches honestly."
        )
        ev.data["demand"] = before + ("\n\n" if before else "") + demand
        self.log.info("«не знаю» без поиска — отправила искать")

    @hook("turn.end", priority=90)
    def forget_turn(self, ev) -> None:
        key = _conversation(ev)
        self._nudged.discard(key)
        self._asked.pop(key, None)
        self._search_count.pop(key, None)
        self._blueprinted.discard(key)

    @tool("Record a research plan before collecting material.")
    def research_blueprint(self, plan: str) -> str:
        if len(plan.strip()) < 40:
            raise ValueError("план слишком короткий: укажи архитектуру и конкретные шаги")
        key = (current_scope(), current_session())
        goals = self.app.registry.plugins.get("goals") if self.app else None
        if goals and getattr(goals, "instance", None):
            goals.instance.save_blueprint(plan.strip())
        self._blueprinted.add(key)
        return "План зафиксирован. Теперь можно реализовывать его по шагам."

    def health(self) -> tuple[bool, str]:
        total = len(self.store.kb_list(limit=1000))
        return True, f"в базе знаний {total} записей"

    @tool("Research a question using the requested sources and text budget. Check evidence before "
          "drawing conclusions.",
          core=True)
    def research(self, question: str, sources: int = 5, max_chars: int = 1800) -> str:
        web = self._web()
        if web is None:
            return "ОШИБКА: плагин web не загружен"

        started = time.time()
        fresh = bool(FRESH_TOPIC.search(question))

        hits, seen = [], set()
        for query in variants(question, self._require_context().cfg.locale):
            try:
                for hit in web.search(query, limit=sources + 3):

                    if hit.url not in seen:
                        seen.add(hit.url)
                        hits.append(hit)
            except Exception as e:
                self.log.warning("поиск «%s» не удался: %s", query, e)
        if not hits:
            return ("поиск ничего не дал. " + web.search_diagnostic_summary() +
                    " Либо переформулируй вопрос.")

        pages = web.fetch_many([h.url for h in hits[:sources * 2]], fresh)
        if not pages:
            return (f"нашлось {len(hits)} ссылок, но ни одна не открылась или "
                    f"не отдала текст. Возможно, всё за скриптами — попробуй "
                    f"конкретный источник через web_fetch")

        pages.sort(key=lambda ps: -ps[1].value)
        usable = [(p, s) for p, s in pages if s.usable]
        rejected = [(p, s) for p, s in pages if not s.usable]
        kept_pages = web.deduplicate([p for p, _ in usable])[:sources]
        kept = [(p, s) for p, s in usable if p in kept_pages]

        checks = web.compare_facts([p for p, _ in kept])

        out = [f"# Материал по теме: {question}",
               f"_собрано за {time.time() - started:.1f} с, "
               f"источников использовано {len(kept)} из {len(pages)} загруженных_", ""]

        for i, (page, score) in enumerate(kept, 1):

            text = page.text
            if len(text) > max_chars:

                cut = max(text.rfind(". ", 0, max_chars),
                          text.rfind("\n", 0, max_chars))
                text = (text[:cut + 1] if cut > max_chars // 2
                        else text[:max_chars])
            out += [f"## [{i}] {page.title or page.url}",
                    f"{page.url}",
                    f"надёжность: {score.line()}",
                    f"автор: {page.author or '—'}   дата: {page.published or '—'}",
                    "",
                    text.strip(),
                    ""]

        if agreed := checks["подтверждено_несколькими"]:
            out.append("## Совпадает у нескольких источников")
            for value, domains in list(agreed.items())[:10]:
                out.append(f"- «{value}» — {', '.join(domains)}")
            out.append("")

        if single := checks["встречается_однажды"]:
            out.append("## Встретилось только в одном месте (проверить отдельно)")
            out.append(", ".join(f"«{v}»" for v in single[:10]))
            out.append("")

        if rejected:
            out.append("## Отброшено по качеству")
            for page, score in rejected[:5]:
                out.append(f"- {page.url} — {score.line()}")
            out.append("")

        out += ["---",
                "Дальше: используй материал по делу и вставляй ссылки рядом с "
                "соответствующими утверждениями. Не добавляй отдельные рубрики "
                "«На что опирался» и «Что осталось неясным». Если материал "
                "стоит запомнить — kb_add."]
        return "\n".join(out)

    @tool("Save a knowledge-base entry with a title, grounded summary, sources and tags.",
          risk=Risk.WRITE)
    def kb_add(self, title: str, summary: str, sources: str = "",
               tags: str = "") -> str:
        if len(summary.split()) < 15:
            return ("слишком коротко для базы знаний — либо разверни, "
                    "либо это факт для memory, а не статья")
        existing = self.store.kb_search(title, limit=3)
        near = [d for d in existing if _similar(d["title"], title)]
        if near:
            return (f"похожая запись уже есть: #{near[0]['id']} «{near[0]['title']}». "
                    f"Обнови её через kb_update, а не плоди дубликаты")
        doc_id = self.store.kb_add(title=title.strip(), summary=summary.strip(),
                                   sources=sources.strip(), tags=tags.strip(),
                                   status="approved")
        return f"записано в базу знаний под #{doc_id}"

    @tool("Find relevant knowledge-base entries by topic.")
    def kb_search(self, query: str, limit: int = 5) -> str:
        docs = self.store.kb_search(query, limit=limit)
        if not docs:
            return "в базе знаний ничего похожего нет"
        out = []
        for d in docs:
            out.append(f"#{d['id']} {d['title']}"
                       + (f"  [{d['tags']}]" if d["tags"] else "")
                       + f"\n{d['summary']}"
                       + (f"\nисточники: {d['sources']}" if d["sources"] else ""))
        return "\n\n".join(out)

    @tool("Record a diagnosed incident. Separate symptoms, misleading signs, verified cause, "
          "reproduction steps and earlier warnings.", risk=Risk.WRITE)
    def postmortem(self, symptom: str, looked_like: str, real_cause: str,
                   how_to_check: str, earlier_signal: str = "") -> str:
        if len(real_cause.split()) < 4:
            return "настоящая причина должна быть описана внятно, а не одним словом"
        title = f"Разбор: {symptom.strip()[:80]}"
        summary = (
            f"**Симптом.** {symptom.strip()}\n\n"
            f"**Казалось, что причина в:** {looked_like.strip()}\n\n"
            f"**На самом деле:** {real_cause.strip()}\n\n"
            f"**Как проверить в следующий раз:** {how_to_check.strip()}")
        if earlier_signal.strip():
            summary += f"\n\n**Что можно было заметить раньше:** {earlier_signal.strip()}"
        doc_id = self.store.kb_add(title=title, summary=summary,
                                   tags="разбор, постмортем", status="approved")
        return (f"разбор записан под #{doc_id}. Найдётся через recall, "
                f"когда симптом повторится.")

    @tool("Update an existing knowledge-base entry by ID with new evidence.",
          risk=Risk.WRITE)
    def kb_update(self, doc_id: int, summary: str, sources: str = "") -> str:
        docs = {d["id"]: d for d in self.store.kb_list(limit=1000)}
        if doc_id not in docs:
            return f"нет записи #{doc_id}"
        if hasattr(self.store, "kb_update"):
            if not self.store.kb_update(doc_id, summary.strip(), sources.strip()):
                return f"нет записи #{doc_id}"
            return f"запись #{doc_id} обновлена"

        new_id = self.store.kb_add(title=docs[doc_id]["title"], summary=summary,
                                   sources=sources, tags=docs[doc_id]["tags"],
                                   status="approved")
        self.store.kb_delete(doc_id)
        return f"запись обновлена, теперь #{new_id} (старая удалена)"

    @tool("List recent knowledge-base documents.")
    def kb_list(self, limit: int = 30) -> str:
        docs = self.store.kb_list(limit=limit)
        if not docs:
            return "база знаний пуста"
        return "\n".join(
            f"#{d['id']} {d['title']}"
            + (f"  [{d['tags']}]" if d["tags"] else "")
            + f"  обращений {d['hits']}" for d in docs)

    def _web(self):
        if self.app is None:
            return None
        entry = self.app.registry.plugins.get("web")
        return entry.instance if entry else None

def _similar(a: str, b: str) -> bool:
    wa, wb = set(a.lower().split()), set(b.lower().split())
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) > 0.6
