"""Exercise private review through the installed bot, plugin tools and Mini App."""

from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.scope import reset_scope, set_scope

OWN = "telegram:72"
OTHER = "telegram:721"


@pytest.fixture
def profile(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram memory local_web")
    cfg.telegram.allowed_chats = ["72", "721"]
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        sent = []

        def call(method, url, headers, data):
            if url.endswith("/sendRichMessage"):
                raise OSError("HTTP 400")
            sent.append(data)
            return {"ok": True, "result": {"message_id": 1}}

        transport = Transport(chat, "telegram", {"users": [72, 721]}, "fixture", call)
        messages = []

        def show(button=None):
            transport.deliver(len(messages) + 1, "72", "72", "/memory", callback=button)
            messages.append(sent[-1])
            buttons = sent[-1].get("reply_markup", {}).get("inline_keyboard", [])
            lookup = {b["text"]: b["callback_data"] for row in buttons for b in row}
            assert all(len(v.encode()) <= 64 for v in lookup.values())
            return sent[-1]["text"], lookup

        yield app, app.registry.plugins["memory"].instance, show, chat.ui


def pending(mem, scope, value):
    entity = mem.core.entity("человек", "Юна", scope=scope)
    mem.core.offer(entity, "навыки", value, "я " + value + " с 2018 года")
    return entity


def test_claim_page_and_candidate_follow_one_another(profile):
    app, mem, show, ui = profile
    entity = pending(mem, OWN, "пианист")
    app.store.add_candidate("Играю по субботам", scope=OWN, session_id="rehearsal")
    app.store.add_candidate("Чужая запись", scope=OTHER)
    _, keys = show()
    body, keys = show(keys[ui["memory_yes"]])
    assert "пианист" in mem.pages.text(entity)
    assert "Играю по субботам" in body and "rehearsal" in body
    assert "Чужая запись" not in body
    body, _ = show(keys[ui["memory_yes"]])
    assert app.store.facts(scope=OWN)[0].text == "Играю по субботам"
    assert app.store.candidates(scope=OTHER) and not app.store.facts(scope=OTHER)


def test_bulk_rechecks_snapshot_and_does_not_approve_unseen_entries(profile):
    app, mem, show, ui = profile
    for i in range(12):
        app.store.add_candidate("Песня номер " + str(i), scope=OWN)
    app.store.add_candidate("Чужая запись", scope=OTHER)
    app.store.add_candidate("личная заметка", scope=OWN, status="self_note")
    _, keys = show()
    body, confirm = show(keys[ui["memory_group_yes"]])
    assert "Песня номер" in body and "Чужая запись" not in body
    assert len(app.store.candidates(scope=OWN)) == 12
    app.store.add_candidate("Ещё одна запись", scope=OWN, confidence=1.0)
    body, _ = show(confirm[ui["memory_apply"]])
    assert ui["memory_stale"] in body
    assert not app.store.facts(scope=OWN)
    _, keys = show()
    preview, confirm = show(keys[ui["memory_group_no"]])
    count = preview.count("Песня номер") + preview.count("Ещё одна запись")
    assert 1 < count <= 10
    show(confirm[ui["memory_apply"]])
    assert len(app.store.candidates(scope=OWN)) == 13 - count
    assert len(app.store.candidates(scope=OWN, status="self_note")) == 1
    assert len(app.store.candidates(scope=OTHER)) == 1


def test_dispute_selection_and_record_scope(profile):
    app, mem, show, ui = profile
    subject = mem.core.entity("человек", "Юна", scope=OWN)
    for value in ("Киото", "Осака"):
        mem.core._insert(
            subject,
            "город",
            value,
            "message",
            2,
            10,
            0.5,
            "disputed",
            quote="живу в " + value,
        )
    body, keys = show()
    assert "Киото" in body and "Осака" in body
    old = list(keys.values())[0]
    show(list(keys.values())[1])
    assert "Осака" in mem.pages.text(subject)
    assert "Киото" not in mem.pages.text(subject)
    assert ui["memory_stale"] in show(old)[0]
    assert not mem.core.disputes(OWN)


def test_tools_cannot_modify_unrelated_or_resolved_claims(profile):
    app, mem, show, ui = profile
    pending(mem, OTHER, "химик")
    claim = mem.core.waiting(OTHER)[0]["id"]
    token = set_scope(OWN)
    try:
        assert "химик" not in mem.memory_confirm(claim)
        assert "химик" not in mem.memory_resolve(claim, False)
        assert mem.core.waiting(OTHER)[0]["id"] == claim
        pending(mem, OWN, "пианист")
        key = mem.core.waiting(OWN)[0]["id"]
        mem.memory_resolve(key, True)
        assert mem.core.waiting(OWN)[0]["id"] == key
    finally:
        reset_scope(token)


def test_forgetting_needs_second_click_on_unchanged_fact(profile):
    app, mem, show, ui = profile
    key = app.store.remember_fact("Город Киото", scope=OWN)["id"]
    app.store.add_fact("Город Рим", scope=OTHER)
    _, keys = show()
    text, keys = show(keys[ui["memory_facts"]])
    assert "Киото" in text and "Рим" not in text
    _, keys = show(keys[ui["memory_remove"]])
    assert app.store.fact(key)
    app.store.update_fact(key, "Город Нагоя")
    assert ui["memory_stale"] in show(keys[ui["memory_apply"]])[0]
    assert app.store.fact(key).text == "Город Нагоя"
    _, keys = show()
    _, keys = show(keys[ui["memory_facts"]])
    _, keys = show(keys[ui["memory_remove"]])
    show(keys[ui["memory_apply"]])
    assert app.store.fact(key) is None and len(app.store.facts(scope=OTHER)) == 1


def test_mini_journal_uses_scope_not_session_prefix(profile):
    app, mem, show, ui = profile
    web = app.registry.plugins["local_web"].instance
    app.store.open_session("tg-721", "telegram", "Other", OTHER)
    app.store.open_session("fresh-session", "telegram", "Mine", OWN)
    state = web.telegram_state({"user": {"id": 72}, "role": "guest", "owner": False})
    assert [row["title"] for row in state["journal"]] == ["Mine"]


def test_review_navigation_notes_and_batch_atomicity(profile, monkeypatch):
    app, mem, show, ui = profile
    for value in ("Напомнить о книге", "Аранжировка для флейты"):
        app.store.add_candidate(value, scope=OWN, status="self_note")
    _, keys = show()
    a, keys = show(keys[ui["memory_notes"]])
    b, keys = show(keys[ui["memory_next"]])
    assert a != b and "Напомнить о книге" in b
    _, keys = show(keys[ui["memory_close"]])
    assert len(app.store.candidates(scope=OWN, status="self_note")) == 2
    show(keys[ui["memory_apply"]])
    assert len(app.store.candidates(scope=OWN, status="self_note")) == 1
    for value in ("Студия в Осаке", "Рояль в Киото"):
        app.store.add_candidate(value, scope=OWN)
    review = mem.review(OWN)
    batch = review.items("candidates", limit=10)
    resolve = app.store.resolve_candidate

    def fail_second(key, keep):
        if key == batch[1]["id"]:
            raise RuntimeError("disk full")
        return resolve(key, keep)

    monkeypatch.setattr(app.store, "resolve_candidate", fail_second)
    with pytest.raises(RuntimeError, match="disk full"):
        review.decide(
            "candidates",
            batch[0]["id"],
            review.revision("candidates", batch),
            keep=True,
            batch=True,
        )
    assert review.items("candidates", limit=10) == batch
    assert not app.store.facts(scope=OWN)


def test_mini_memory_http_owner_and_guest(tmp_path, monkeypatch):
    import threading
    from urllib.error import HTTPError

    from test_workstation_port import auth, backend, query

    cfg = prepare(tmp_path, monkeypatch, "telegram memory local_web miniapp")
    cfg.telegram.admin_chats = ["72"]
    with (
        closing(App(cfg)) as app,
        backend(app),
        app.registry.services["miniapp"].make(0) as server,
    ):
        mem = app.registry.plugins["memory"].instance
        pending(mem, OWN, "музыкант")
        pending(mem, "общее", "танцор")
        app.store.add_candidate("Гостевое предложение", scope="telegram:73")
        app.store.add_candidate("Моя заметка", scope=OWN, status="self_note")
        app.store.add_fact("Только владельцу", scope=OWN)
        subject = mem.core.entity("человек", "Юна", scope=OWN)
        for name in ("Рим", "Прага"):
            mem.core._insert(subject, "город", name, "message", 2, 10, 0.5, "disputed")
        api = f"http://127.0.0.1:{server.server_port}/telegram/api/"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            guest = query(api, "state", auth(73))["memory"]
            assert "Гостевое" in str(guest) and "actions" not in guest["candidates"][0]
            for word in ("владельцу", "музыкант", "танцор", "заметка", "Прага"):
                assert word not in str(guest)
            owner = query(api, "state", auth(72))["memory"]
            assert "Моя заметка" in str(owner["notes"]) and len(owner["conflicts"]) == 2
            assert "Гостевое" in str(owner["candidates"]) and "музыкант" in str(
                owner["candidates"]
            )

            def payload(row):
                return {
                    "action": row["actions"][0],
                    "id": row["id"],
                    "scope": row["scope"],
                    "revision": row["revision"],
                }

            fact = payload(owner["facts"][0])
            with pytest.raises(HTTPError):
                query(api, "action", auth(73), fact)
            app.store.update_fact(fact["id"], "Другая версия")
            with pytest.raises(HTTPError):
                query(api, "action", auth(72), fact)
            assert app.store.fact(fact["id"]).text == "Другая версия"
            for row in owner["candidates"] + [owner["notes"][0], owner["conflicts"][1]]:
                action = payload(row)
                with pytest.raises(HTTPError):
                    query(api, "action", auth(73), action)
                query(api, "action", auth(72), action)
                with pytest.raises(HTTPError):
                    query(api, "action", auth(72), action)
            assert "Прага" in mem.pages.text(subject) and "музыкант" in mem.pages.text(
                subject
            )
            assert (
                app.store.facts(scope="telegram:73")[0].text == "Гостевое предложение"
            )
        finally:
            server.shutdown()
            thread.join()


def test_web_profile_from_installer(tmp_path, monkeypatch):
    import threading
    from urllib.error import HTTPError

    from test_workstation_port import query

    import install
    from ely.kernel.config import Config
    from ely.web import server

    home = tmp_path / "clean"
    monkeypatch.setenv("ELY_HOME", str(home))
    assert (
        install.main(
            ["--home", str(home), "--locale", "en", "--model", "fixture", "--yes"]
        )
        == 0
    )
    monkeypatch.syspath_prepend(str(home))
    with (
        closing(App(Config.load(home / "ely.toml"))) as app,
        closing(Conversations(app)) as chat,
    ):
        mem = app.registry.plugins["memory"].instance
        pending(mem, OWN, "музыкант")
        app.store.add_candidate("Local proposal", scope="default")
        app.store.add_fact("Private remote fact", scope=OTHER)
        for mini in (False, True):
            with server(chat, 0, mini=mini) as http:
                base, _, token = http.entry.partition("#")
                thread = threading.Thread(target=http.serve_forever, args=(0.01,))
                thread.start()
                try:
                    for route in ["profile", "memory"]:
                        with pytest.raises(HTTPError) as exc:
                            query(base, route, {}, {})
                        assert exc.value.code == (404 if mini else 403)
                    if mini:
                        continue
                    headers = {"X-Session": token}
                    data = query(base, "profile", headers, {})["reply"]
                    assert len(data["modules"]) == 35 and len(data["skills"]) == 43
                    assert {
                        r["name"] for r in data["modules"] if r["status"] != "loaded"
                    } == set(app.cfg.plugins.disabled)
                    assert (
                        data["tools"] == len(app.registry.tools)
                        and "error" not in data["modules"][0]
                    )

                    def review(base=base, headers=headers, **payload):
                        return query(base, "memory", headers, payload)["reply"]

                    current = review()
                    assert current["kind"] == "candidates" and "Local proposal" in str(
                        current
                    )
                    assert "Private remote" not in str(
                        current
                    ) and "музыкант" not in str(current)
                    row = current["rows"][0]
                    decision = {
                        "kind": "candidates",
                        "action": "accept",
                        "id": row["id"],
                        "revision": row["revision"],
                    }
                    assert review(**decision)["counts"]["facts"] == 1
                    with pytest.raises(HTTPError) as exc:
                        review(**decision)
                    assert exc.value.code == 409
                    assert app.store.facts(scope="default")[0].text == "Local proposal"
                    assert (
                        review(kind="facts", scope=OTHER)["rows"][0]["value"]
                        == "Local proposal"
                    )
                    with pytest.raises(HTTPError):
                        review(
                            kind="facts",
                            action="accept",
                            id=row["id"],
                            revision=row["revision"],
                        )
                finally:
                    http.shutdown()
                    thread.join()


def test_legacy_proposal_requires_current_admin_rights(profile):
    app, mem, show, ui = profile
    app.store.add_candidate("Давняя репетиция", scope=OWN)
    _, keys = show()
    confirm = keys[ui["memory_yes"]]
    app.cfg.telegram.admin_chats.clear()
    assert ui["memory_stale"] in show(confirm)[0]
    body, keys = show()
    assert "Давняя репетиция" in body and ui["memory_yes"] not in keys
    assert app.store.candidates(scope=OWN) and not app.store.facts(scope=OWN)


def lesson(memory, scope="default", key="probe"):
    from ely.core.learning import Outcome

    store = memory.learning
    observation = store.observe(
        Outcome(
            key,
            scope,
            "example",
            "a",
            None,
            "tool",
            "observed",
            [{"type": "journal", "ref": "example:a"}],
            "sample",
            "verify",
            100,
        )
    )
    return store.propose(
        scope, "каталог стикеров", "Проверить все страницы", "", [observation]
    )


def test_linked_lessons_require_explicit_current_owner_not_just_admin(profile):
    from ely.core.personal import owner_scopes

    app, memory, _, ui = profile
    settings = app.cfg.telegram
    settings.enabled = True
    settings.admin_chats = ["72", "721"]
    lid = lesson(memory)
    with closing(Conversations(app)) as chat:
        assert chat.reply(OWN, "/lesson") == ui["denied"]
        assert "Проверить все страницы" in chat.reply("default", "/lesson", local=True)
        for value in (True, -72, "072", "721", "72:1", 72.0, ""):
            settings.lesson_chat = value
            assert chat.reply(OWN, "/lesson") == ui["denied"]
            assert chat.reply(OTHER, "/lesson") == ui["denied"]
        settings.lesson_chat = "72"
        assert "Проверить все страницы" in chat.reply(OWN, "/lesson list")
        assert chat.reply(OTHER, f"/lesson accept {lid}") == ui["denied"]
        assert memory.learning.get(lid)["status"] == "candidate"
        assert chat.reply(OWN, f"/lesson accept {lid}") == ui["lesson_saved"]
        assert memory.learning.get(lid)["status"] == "validated"
        assert memory.relevant_lessons("каталог стикеров", OWN)[0]["id"] == lid
        for key in (OTHER, "tg:72", "telegram:72:group", "matrix:72", "telegram:072"):
            assert not memory.relevant_lessons("каталог стикеров", key)
        assert owner_scopes(app) == {"default", "web:local"}
        settings.admin_chats.reverse()
        assert not memory.relevant_lessons("каталог стикеров", OWN)
        assert chat.reply(OWN, f"/lesson reject {lid}") == ui["denied"]
        settings.admin_chats.reverse()
        settings.allowed_chats = ["721"]
        assert chat.reply(OWN, "/lesson") == ui["denied"]
        assert memory.learning.get(lid)["status"] == "validated"
        assert not chat.agents


def test_lesson_chat_transport_and_revoke(tmp_path, monkeypatch):
    from ely.kernel.config import Config

    prepare(tmp_path, monkeypatch, "telegram memory")
    cfg_file = tmp_path / "ely.toml"
    with cfg_file.open("a", encoding="utf8") as f:
        f.write('enabled=true\nadmin_chats=["72","73"]\nlesson_chat="72"\n')
    cfg = Config.load(cfg_file)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        memory = app.registry.plugins["memory"].instance
        lid = lesson(memory)
        sent = []

        def call(method, url, headers, data):
            if url.endswith("/sendRichMessage"):
                raise OSError("HTTP 400")
            sent.append(data["text"])
            return {"ok": True, "result": {"message_id": 1}}

        transport = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        transport.deliver(1, "73", "72", "/lesson")
        assert not sent
        transport.deliver(2, "72", "72", "/lesson")
        assert "Проверить все страницы" in sent[-1]
        transport.deliver(3, "72", "72", f"/lesson accept {lid}")
        assert sent[-1] == chat.ui["lesson_saved"]
        cfg.telegram.lesson_chat = ""
        transport.deliver(4, "72", "72", f"/lesson reject {lid}")
        assert sent[-1] == chat.ui["denied"]
        assert memory.learning.get(lid)["status"] == "validated"
        assert not chat.agents


def test_linked_guest_prompt_applies_lessons_without_admin_or_game_access(profile):
    from ely.kernel import Event

    app, memory, _, _ = profile
    app.cfg.telegram.enabled = True
    app.cfg.telegram.lesson_chat = "72"
    lid = lesson(memory)
    memory.learning.review(lid, "default", accept=True, source="test")

    def prompt(scope, session, turn):
        data = {
            "role": "guest",
            "session": session,
            "turn_id": turn,
            "scope": scope,
            "said": "Проверь каталог стикеров",
            "text": "Проверь каталог стикеров",
        }
        memory.learning_start(Event("turn.start", data))
        event = Event("prompt.build", data)
        memory.learning_prompt(event)
        return event.data

    assert "tail" not in prompt(OTHER, "other", "1")
    assert "tail" not in prompt(OWN, "foo-игра-bay", "blocked")
    linked = prompt(OWN, "one", "2")
    assert "Проверить все страницы" in str(linked["tail"])
    assert linked["role"] == "guest"
    memory.learning_used(Event("model.used", linked))
    stored = memory.learning.db.execute(
        "SELECT lesson_id,scope FROM learning_applications"
    ).fetchall()
    assert [tuple(r) for r in stored] == [(lid, OWN)]
    app.cfg.telegram.lesson_chat = ""
    assert "tail" not in prompt(OWN, "one", "3")


def test_linked_lesson_reaches_the_agent_prompt_only_for_owner(profile, monkeypatch):
    from ely.core.llm import LLM, Reply

    app, memory, _, _ = profile
    app.cfg.telegram.enabled = True
    app.cfg.telegram.lesson_chat = "72"
    lid = lesson(memory)
    memory.learning.review(lid, "default", accept=True, source="local")
    prompts = []

    def answer(self, messages, tools=None, **kwargs):
        prompts.append(str(messages))
        return Reply(content="Список проверен.", finish="stop")

    monkeypatch.setattr(LLM, "count", lambda self, text: len(text) // 3)
    monkeypatch.setattr(LLM, "chat", answer)

    def ask(scope):
        prompts.clear()
        with closing(Conversations(app)) as chat:
            assert chat.reply(scope, "Проверь каталог стикеров") == "Список проверен."
        return any("Проверить все страницы" in p for p in prompts)

    assert not ask(OTHER)
    assert ask(OWN)
    app.cfg.telegram.lesson_chat = ""
    assert not ask(OWN)


def test_lesson_review_rejects_hidden_ids_and_paginates(profile):
    app, memory, _, ui = profile
    app.cfg.telegram.enabled = True
    app.cfg.telegram.lesson_chat = "72"
    private = lesson(memory, OTHER, "outside")
    with closing(Conversations(app)) as chat:
        for action in ("show", "reject", "accept"):
            assert (
                chat.reply(OWN, f"/lesson {action} {private}") == ui["lesson_missing"]
            )
        assert memory.learning.get(private)["status"] == "candidate"
        assert chat.reply(OWN, "/lesson") == ui["lesson_empty"]
        for n in range(7):
            from ely.core.learning import Outcome

            ev = memory.learning.observe(
                Outcome(
                    str(n),
                    "default",
                    "test",
                    "a",
                    None,
                    "tool",
                    "observed",
                    [],
                    f"result {n}",
                    "verify",
                    100,
                )
            )
            memory.learning.propose(
                "default", f"Trigger {n}", f"Rule {n}", "Only offline", [ev]
            )
        first = chat.reply(OWN, "/lesson")
        last = chat.reply(OWN, "/lesson list 2")
        assert first.count("Trigger") == 5 and last.count("Trigger") == 2
        assert "/lesson list 2" in first and "/lesson list 3" not in last
        assert "Only offline" in chat.reply(OWN, f"/lesson show {private + 1}")
        assert chat.reply(OWN, "/lesson show " + "1" * 3000) == ui["lesson_help"]
        assert not chat.agents


def test_private_overview_respects_scope_and_rechecks_data(profile, monkeypatch):
    from types import SimpleNamespace

    app, mem, show, ui = profile
    app.store.add_fact("мой рояль", scope=OWN)
    app.store.add_fact("чужой город", scope=OTHER)
    app.store.add_candidate("ожидает оценки", scope=OWN)
    pending(mem, OWN, "пианист")
    pending(mem, OTHER, "химик")
    _, keys = show()
    assert "Обзор памяти" in keys
    body, keys = show(keys["Обзор памяти"])
    assert "мой рояль" in body and "чужой город" not in body
    assert "ожидает оценки" not in body and "химик" not in body
    assert "Ждут решения · 2" in body and "Смысловой поиск выключен" in body
    assert ui["memory_claims"] in keys and ui["memory_candidates"] in keys
    _, keys = show(keys[ui["memory_claims"]])
    _, keys = show(keys[ui["memory_yes"]])
    from plugins.memory.vectors import VectorIndex

    index = VectorIndex(mem.store.db)
    index.put([("fact", 1, 0, OWN, "one", b"1234"), ("fact", 2, 0, OTHER, "two", b"1234")], "active")
    index.put([("fact", 3, 0, OWN, "old", b"1234")], "other")
    monkeypatch.setattr(mem, "vectors", index)
    monkeypatch.setattr(mem, "embedder", SimpleNamespace(model="active"))
    monkeypatch.setattr(mem, "health", lambda: pytest.fail("global health or live network probe"))
    text, keys = show(keys["Обзор памяти"])
    assert "пианист" in text and "химик" not in text
    assert "Ждут решения · 1" in text and "В смысловом индексе чата · 1" in text
    assert ui["memory_known"] in keys and ui["memory_facts"] in keys
    assert "пианист" in show(keys[ui["memory_known"]])[0]


def test_lesson_scope_follows_the_registered_telegram_channel(profile, monkeypatch):
    app, memory, _, _ = profile
    tg = app.registry.channels["telegram"]
    options = app.cfg.telegram
    options.enabled = True
    options.admin_chats = ["72", "721"]
    monkeypatch.setattr(type(tg), "private_scope_prefix", "tg", raising=False)
    assert memory.learning_scopes("tg:72") == ("tg:72",)
    options.lesson_chat = "72"
    assert "tg:72" in memory.learning_scopes("default")
    assert "default" in memory.learning_scopes("tg:72")
    for other in (OWN, "tg:721", "tg:72#t5", "tg:072"):
        assert memory.learning_scopes(other) == (other,)
    options.allowed_chats = ["721"]
    assert memory.learning_scopes("tg:72") == ("tg:72",)
    options.allowed_chats = ["72", "721"]
    options.admin_chats.reverse()
    assert memory.learning_scopes("tg:72") == ("tg:72",)
    options.admin_chats.reverse()
    options.lesson_chat = ""
    assert memory.learning_scopes("tg:72") == ("tg:72",)
