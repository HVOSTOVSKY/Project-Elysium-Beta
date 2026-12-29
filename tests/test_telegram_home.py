"""Use private Telegram menus in an installed profile with no game module."""

from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.i18n import pack


@pytest.fixture
def mobile(tmp_path, monkeypatch, request):
    cfg = prepare(
        tmp_path,
        monkeypatch,
        "telegram scheduler memory daily briefing" + getattr(request, "param", ""),
    )
    cfg.telegram.admin_chats = ["72"]
    sent, updates = [], []

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": updates}
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("sendMessage"):
            sent.append(data)
            receipt = {"message_id": len(sent), "chat": {"id": int(data["chat_id"])}}
            if "message_thread_id" in data:
                receipt["message_thread_id"] = data["message_thread_id"]
            return {"ok": True, "result": receipt}
        return {"ok": True}

    @contextmanager
    def connect(lang="ru"):
        cfg.locale = lang
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            client = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)

            def buttons():
                return {
                    item["text"]: item["callback_data"]
                    for row in sent[-1]
                    .get("reply_markup", {})
                    .get("inline_keyboard", [])
                    for item in row
                }

            def tap(label="", *, user=72, value=None, reply=None, event=None, thread=None):
                n = event or len(sent) + 1
                msg = {"message_id": n, "chat": {"id": user, "type": "private"}}
                if thread:
                    msg["message_thread_id"] = thread
                actor = {"id": user}
                if label or value:
                    action = value or buttons()[label]
                    packet = {
                        "callback_query": {
                            "id": str(n),
                            "message": msg,
                            "from": actor,
                            "data": action,
                        }
                    }
                else:
                    msg.update({"from": actor, "text": reply or "/menu"})
                    if reply:
                        msg["reply_to_message"] = {
                            "message_id": len(sent),
                            "from": {"is_bot": True},
                        }
                    packet = {"message": msg}
                updates[:] = [dict(packet, update_id=n)]
                client.poll()
                return sent[-1]["text"]

            yield SimpleNamespace(
                tap=tap,
                client=client,
                buttons=buttons,
                app=app,
                sent=sent,
                scheduler=app.registry.services["scheduler"],
                labels=pack(lang),
            )

    return connect


def test_scheduler_from_main_menu_without_gm(mobile):
    with mobile() as p:
        assert "gm" not in p.app.registry.plugins
        s = p.scheduler
        s.schedule_add("Вода", "0 9 * * 1-5", "Проверить воду", chat_id="72")
        p.tap()
        assert "Распорядок" in p.buttons()
        p.tap("Распорядок")
        p.tap("Задачи")
        key = next(key for key in p.buttons() if "Вода" in key)
        assert "Проверить воду" in p.tap(key)
        off = p.buttons()["Приостановить"]
        assert "Проверить воду" not in p.tap(user=73, value=off)
        assert s.tasks["Вода"].enabled
        p.tap(value=off)
        assert not s.tasks["Вода"].enabled
        notify = p.buttons()["Уведомления"]
    with mobile() as p:
        s = p.scheduler
        assert not s.tasks["Вода"].enabled
        p.tap(value=notify)
        assert s.tasks["Вода"].notify == "on_error"
        p.tap("Возобновить")
        assert s.tasks["Вода"].enabled
        p.tap("Удалить")
        assert "Вода" in s.tasks
        confirm = p.buttons()["Подтвердить удаление"]
        s.schedule_remove("Вода")
        s.schedule_add("Вода", "30 11 * * *", "Заменено", chat_id="72")
        p.tap(value=confirm)
        assert s.tasks["Вода"].payload == "Заменено"
        p.tap()
        p.tap("Распорядок")
        p.tap("Задачи")
        p.tap(next(key for key in p.buttons() if "Вода" in key))
        p.tap("Удалить")
        p.tap("Подтвердить удаление")
        assert not s.tasks


@pytest.mark.parametrize("locale", ["ru", "en", "zh", "ja"])
def test_personal_schedule_and_new_task(mobile, locale):
    with mobile(locale) as p:
        nav = p.labels["navigation"]
        p.tap(user=73)
        p.tap(nav["routine"], user=73)
        assert nav["tasks"] not in p.buttons()
        assert nav.get("morning") in p.buttons()
        p.tap(nav["morning"], user=73)
        p.tap(nav["time"], user=73)
        p.tap(user=73, reply="25:30")
        assert not p.app.store.briefing("73")
        p.tap(user=73, reply="06:45")
        assert p.app.store.briefing("73")["deliver_at"] == "06:45"
        assert not p.app.store.briefing("72")
        p.tap()
        p.tap(nav["routine"])
        p.tap(nav["evening"])
        p.tap(nav["time"])
        p.tap(reply="20:55")
        assert p.app.store.user_setting("telegram:72", "evening_time") == "20:55"
        p.tap(nav["routine"])
        p.tap(nav["tasks"])
        p.tap(nav["add"])
        p.tap(nav["weekdays"])
        preview = p.tap(reply="09:15 Water the plants")
        assert "09:15" in preview and not p.scheduler.tasks
        confirm = p.buttons()[nav["save"]]
    with mobile(locale) as p:
        p.tap(value=confirm)
        (task,) = p.scheduler.tasks.values()
        assert (task.kind, task.schedule, task.chat_id) == ("ask", "15 9 * * 1-5", "72")
        assert task.payload == "Water the plants"
        p.tap(value=confirm)
        assert list(p.scheduler.tasks) == [task.id]
        p.tap()
        p.tap(p.labels["ui"]["profile_memory"])
        assert any(value.startswith("mem:") for value in p.buttons().values())


def test_optional_mood_link_is_revocable(tmp_path, monkeypatch):
    from ely.core.personal import owner_scopes

    cfg = prepare(tmp_path, monkeypatch, "telegram affect")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["72", "73"]
    with closing(App(cfg)) as app:
        affect = app.registry.services["affect"]
        scope = "telegram:72"
        assert affect.canonical_scope(scope) == scope
        cfg.telegram.mood_chat = "73"
        assert affect.canonical_scope("telegram:73") == "telegram:73"
        cfg.telegram.mood_chat = "72"
        assert affect.canonical_scope(scope) == "default"
        assert scope not in owner_scopes(app)
        affect.nudge(scope, {"valence": 0.7}, "example")
        assert affect.snapshot("web:local")["valence"] > 0.3
        assert affect.snapshot("telegram:73")["valence"] == 0
        cfg.telegram.allowed_chats = ["73"]
        assert affect.canonical_scope(scope) == scope
        cfg.telegram.allowed_chats = ["72", "73"]
        cfg.telegram.admin_chats.reverse()
        assert affect.canonical_scope(scope) == scope


def test_manifest_services_match_runtime(mobile):
    with mobile() as p:
        reg = p.app.registry
        assert reg.services["telegram"] is reg.channels["telegram"]
        assert callable(reg.services["telegram"].active_sticker_pack)


@pytest.mark.parametrize("mobile", [" skills"], indirect=True)
def test_review_skill_content_before_promotion(mobile):
    with mobile() as p:
        plugin = p.app.registry.plugins["skills"].instance
        labels = p.labels["mini"]
        nav = p.labels["navigation"]
        name = "field-notes"
        plugin.create(name, "Collect notes", "Keep the measurements.", stage="draft")
        p.tap(user=73)
        assert labels["skills"] not in p.buttons()
        p.tap()
        assert labels["skills"] in p.buttons()
        p.tap(labels["skills"])
        detail = p.buttons()[name]
        assert "measurements" not in p.tap(value=detail, user=73)
        assert "measurements" in p.tap(value=detail)
        approve = p.buttons()[nav["approve_draft"]]
        assert name not in approve
        plugin.edit(name, "Changed procedure")
        p.tap(value=approve)
        assert plugin.find(name).stage == "draft"
        p.tap()
        p.tap(labels["skills"])
        assert "Changed procedure" in p.tap(name)
        p.tap(nav["approve_draft"])
        assert plugin.find(name).stage == "tested"
        assert name in plugin.index_block()
        p.tap(value=approve)
        assert plugin.find(name).stage == "tested"
        plugin.create("quick-note", "Draft", "Discard this draft.", stage="draft")
        p.tap()
        p.tap(labels["skills"])
        p.tap("quick-note")
        p.tap(nav["delete"])
        assert plugin.find("quick-note")
        confirm = p.buttons()[nav["remove"]]
        p.tap(value=confirm, user=73)
        assert plugin.find("quick-note")
        p.tap(value=confirm)
        assert not plugin.find("quick-note")
        assert list((plugin.root / ".trash").glob("quick-note-*/SKILL.md"))


@pytest.mark.parametrize("locale", ["ru", "en", "zh", "ja"])
def test_model_switches_are_personal_to_primary_admin(mobile, locale):
    with mobile(locale) as p:
        channel = p.app.registry.channels["telegram"]
        channel.tg.admin_chats = ["72", "73"]
        labels = p.labels["mini"]
        p.tap(user=73)
        assert labels["settings"] not in p.buttons()
        p.tap()
        assert labels["settings"] in p.buttons()
        p.tap(labels["settings"])

        def switch(label):
            return next(
                value for key, value in p.buttons().items() if labels[label] in key
            )

        start = switch("brief_start")
        p.tap(value=start, user=73)
        assert channel.menu.setting("morning_raise_model", True)
        p.tap(value=start)
        assert channel.menu.setting("morning_raise_model") is False
        p.tap(value=start)
        assert channel.menu.setting("morning_raise_model") is False
        p.tap(value=switch("memory_swap"))
        assert channel.menu.setting("digest_swap_model") is True
        channel.tg.admin_chats.reverse()
        p.tap(value=start)
        assert not channel.menu.setting("morning_raise_model")


@pytest.mark.parametrize("mobile", [" comfyui"], indirect=True)
@pytest.mark.parametrize(
    "locale,title,format_label",
    [
        ("ru", "Рисование", "Формат"),
        ("en", "Drawing", "Aspect ratio"),
        ("zh", "绘图", "画面比例"),
        ("ja", "画像生成", "縦横比"),
    ],
)
def test_drawing_format_reaches_engine(mobile, locale, title, format_label):
    from ely.core.scope import reset_scope, set_scope

    with mobile(locale) as p:
        p.tap()
        assert title in p.buttons()
        p.tap(title)
        assert format_label in p.buttons() and "Imagine" not in p.buttons()
        p.tap(format_label)
        assert len(p.buttons()) >= 8
        sizes = {
            "16:9": (1344, 768),
            "9:16": (768, 1344),
            "1:1": (1024, 1024),
            "2:1": (1408, 704),
            "3:2": (1216, 832),
            "2:3": (832, 1216),
            "4:5": (896, 1152),
        }
        assert sizes.keys() <= p.buttons().keys()
        choice = p.buttons()["16:9"]
        assert "16:9" in p.tap(value=choice)
        p.tap(value=choice, user=73)
        assert p.app.store.user_setting("telegram:73", "draw_aspect") is None
        comfy = p.app.registry.plugins["comfyui"].instance
        token = set_scope("telegram:72")
        try:
            for label, size in sizes.items():
                p.tap()
                p.tap(title)
                p.tap(format_label)
                p.tap(label)
                assert comfy._aspect_size("") == size
        finally:
            reset_scope(token)
        with pytest.raises(ValueError):
            p.app.registry.channels["telegram"].menu.apply_setting(
                "draw_aspect", "999x777", "telegram:72"
            )


@pytest.mark.parametrize("mobile", [" comfyui imagegen"], indirect=True)
def test_drawing_owner_models_and_engine(mobile, monkeypatch, tmp_path):
    from ely.core.scope import reset_scope, set_scope

    with mobile() as p:
        image = p.app.registry.plugins["imagegen"].instance
        comfy = p.app.registry.plugins["comfyui"].instance
        from plugins.imagegen.registry import Entry

        models = []
        for i in range(12):
            path = tmp_path / f"model{i:02}.safetensors"
            path.touch()
            models.append(
                Entry(
                    path=str(path),
                    name=path.name,
                    title=f"Model {i}",
                    kind="checkpoints",
                )
            )
        monkeypatch.setattr(image.registry, "entries", models)
        p.tap()
        assert "Рисование" in p.buttons()
        p.tap("Рисование")
        p.tap("Imagine")
        p.tap("Модели")
        assert "Model 0" in p.buttons() and "Model 11" not in p.buttons()
        p.tap("→")
        stale = p.buttons()["Model 11"]
        models.pop()
        p.tap(value=stale)
        assert not p.app.store.user_setting("telegram:72", "draw_model")
        p.tap()
        p.tap("Рисование")
        p.tap("Модели")
        frame = {
            "seed": 731,
            "mask": "mask",
            "reference": "ref",
            "denoise": 0.9,
            "prompt": "lake",
        }
        image._frames.update({"telegram:72": frame.copy(), "telegram:73": frame.copy()})
        p.tap("Model 2")
        assert image._frames["telegram:72"] == {
            "seed": 0,
            "mask": "",
            "reference": "",
            "denoise": 0.0,
            "prompt": "lake",
        }
        assert image._frames["telegram:73"] == frame
        p.tap("Сэмплер")
        p.tap("Резче")
        assert p.app.store.user_setting("telegram:72", "draw_character") == "sharp"
        requests = []
        monkeypatch.setattr(
            image, "imagine_draw", lambda **kw: requests.append(kw) or "ok"
        )
        token = set_scope("telegram:72")
        try:
            assert comfy._chosen_model("") in ("Model 2", "model02.safetensors")
            assert comfy._maybe_imagine("lake", "", 1, "4:5") == "ok"
            assert (requests[0]["width"], requests[0]["height"]) == (896, 1152)
        finally:
            reset_scope(token)
        p.app.store.set_user_setting("global", "draw_model", "fallback.safetensors")
        p.tap()
        p.tap("Рисование")
        p.tap("Модели")
        p.tap("Авто")
        assert p.app.store.user_setting("telegram:72", "draw_model") in {"auto", "авто"}
        token = set_scope("telegram:72")
        try:
            assert comfy._chosen_model("specific") == "specific"
        finally:
            reset_scope(token)
        p.tap(user=73)
        p.tap("Рисование", user=73)
        assert not {"Модели", "Imagine", "Сэмплер"} & p.buttons().keys()


@pytest.mark.parametrize("mobile", [" comfyui imagegen"], indirect=True)
def test_blind_vote_is_private_and_bound_to_pair(mobile, monkeypatch, tmp_path):
    import json

    with mobile() as p:
        tg = p.app.registry.channels["telegram"]
        image = p.app.registry.plugins["imagegen"].instance
        run = image.dir / "ablations" / "Пример"
        run.mkdir(parents=True)
        ids = [f"b0-s1-v{i}" for i in range(3)]
        plan = [{"case": name, "variant": f"sampler{i}"} for i, name in enumerate(ids)]
        pairs = [
            {"left": a, "right": b, "id": f"{a}~{b}"}
            for a, b in zip(ids[:-1], ids[1:], strict=True)
        ]
        (run / "pairs.json").write_text(json.dumps(pairs))
        (run / "plan.json").write_text(json.dumps({"cases": plan}))
        for name in ids:
            (run / (name + ".png")).write_bytes(b"png")
        sent = []

        def album(room, paths, caption):
            assert int(room) == 72 and len(paths) == 2 and "sampler" not in caption
            sent.append([p.name for p in paths])
            return [{"message_id": 71}, {"message_id": 72}]

        monkeypatch.setattr(tg.bot, "media_group", album)
        p.tap()
        p.tap("Рисование")
        assert "Слепое сравнение" in p.buttons()
        p.tap("Слепое сравнение")
        pair = p.buttons()["Пример"]
        p.tap(value=pair, user=73)
        assert not sent
        p.tap(value=pair)
        assert sent == [[ids[0] + ".png", ids[1] + ".png"]]
        old = p.buttons()["A"]
        p.tap(value=old, user=73)
        assert not (run / "votes.json").exists()
        p.tap(value=old)
        assert json.loads((run / "votes.json").read_text()) == {pairs[0]["id"]: "left"}
        assert sent[-1] == [ids[1] + ".png", ids[2] + ".png"]
        draw = p.buttons()["Равно"]
        p.tap(value=old)
        assert len(sent) == 2
        p.tap(value=draw)
        summary = p.tap("Итоги")
        assert "sampler0" in summary and "100%" in summary
        (run / "votes.json").unlink()
        file = run / (ids[0] + ".png")
        file.unlink()
        file.symlink_to(tmp_path / "ely.toml")
        p.tap(value=pair)
        assert len(sent) == 2


def attach_computer(p, monkeypatch):
    from unittest.mock import Mock

    from ely.kernel.registry import Loaded, Manifest

    device = Mock()
    device.enabled = True
    device.senses.resource_usage.return_value = {
        "cpu": 37.5,
        "cpu_temp": 55,
        "ram": {"used_gb": 3, "total_gb": 16},
        "gpu": {"busy": 40, "vram_gb": 2, "vram_total_gb": 8},
        "top": [{"name": "private process"}],
        "disks": {"/private-volume": {"free_gb": 456}},
    }
    monkeypatch.setitem(
        p.app.registry.plugins, "desktop", Loaded(Manifest("desktop"), instance=device)
    )
    cfg = p.app.registry.channels["telegram"].tg
    cfg.enabled = True
    cfg.admin_chats = ["72", "73"]
    return cfg, device.senses.resource_usage


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_computer_status_requires_its_own_link(mobile, monkeypatch, lang):
    with mobile(lang) as p:
        cfg, read = attach_computer(p, monkeypatch)
        nav = p.labels["navigation"]
        title = nav["computer"]
        cfg.owner_work_chat = "72"
        p.tap()
        assert title not in p.buttons()
        cfg.computer_chat = "72"
        p.tap(user=73)
        assert title not in p.buttons()
        p.tap()
        key = p.buttons()[title]
        assert "37.5" not in p.tap(user=73, value=key)
        read.assert_not_called()
        report = p.tap(value=key)
        assert "37.5%" in report and "55 °C" in report and "40%" in report
        assert "3 / 16" in report and "2 / 8" in report
        assert "private" not in report and "456" not in report
        refresh = p.buttons()[p.labels["game"]["btn_refresh"]]
        cfg.computer_chat = ""
        assert "37.5" not in p.tap(value=refresh)
        read.assert_called_once_with()


def test_computer_revocation_during_read_and_unavailable_sensors(mobile, monkeypatch):
    with mobile() as p:
        cfg, read = attach_computer(p, monkeypatch)
        cfg.computer_chat = "72"
        p.tap()
        read.side_effect = OSError("private path")
        text = p.tap("Компьютер")
        assert "private" not in text and p.labels["navigation"]["no_metrics"] in text

        def revoked():
            cfg.computer_chat = ""
            return {"cpu": 37.5}

        read.side_effect = revoked
        assert "37.5" not in p.tap(p.labels["game"]["btn_refresh"])
        assert read.call_count == 2


def test_computer_does_not_replay_old_readings_or_allow_topics(mobile, monkeypatch):
    with mobile() as p:
        cfg, read = attach_computer(p, monkeypatch)
        cfg.computer_chat = "72"
        p.tap(thread=19)
        assert "Компьютер" not in p.buttons()
        p.tap()

        def interrupt(*args):
            raise OSError("before delivery")

        with monkeypatch.context() as m:
            m.setattr(p.client, "_send_parts", interrupt)
            with pytest.raises(OSError, match="before delivery"):
                p.tap("Компьютер")
        read.assert_called_once_with()
        fallback = p.labels["navigation"]["no_metrics"]
        assert p.client.db.execute(
            "SELECT body FROM channel_delivery WHERE body IS NOT NULL"
        ).fetchone()[0] == fallback
        cfg.computer_chat = ""
        p.client.inbox.drain()
        assert p.sent[-1]["text"] == fallback
        read.assert_called_once_with()


@pytest.mark.parametrize("mobile", [" research web"], indirect=True)
@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_research_in_private_owner_menu(mobile, lang, monkeypatch):
    from unittest.mock import Mock

    with mobile(lang) as p:
        store = p.app.store
        web = p.app.registry.plugins["web"].instance
        search = Mock(return_value=[object(), object()])
        monkeypatch.setattr(web, "search", search)
        nav = p.labels["navigation"]
        for i in range(7):
            store.kb_add(f"Harbour {i}", "private-body")
        p.tap(user=73)
        title = nav["research"]
        assert title not in p.buttons()
        p.tap(thread=10)
        assert title not in p.buttons()
        p.tap()
        key = p.buttons()[title]
        assert "Harbour" not in p.tap(user=73, value=key)
        text = p.tap(value=key)
        assert "Harbour 0" not in text and "private-body" not in text
        assert text.index("Harbour 6") < text.index("Harbour 2")
        assert "7" in text and not any(row["hits"] for row in store.kb_list())
        search.assert_not_called()
        check = p.buttons()[nav["check_search"]]
        p.tap(value=check, user=73)
        search.assert_not_called()
        assert nav["search_hits"].format(2) in p.tap(value=check)
        search.assert_called_once_with(nav["probe_query"], limit=3)
        search.return_value = []
        assert nav["search_empty"] in p.tap(nav["check_search"])
        search.side_effect = OSError("secret-token")
        failed = p.tap(nav["check_search"])
        assert nav["search_failed"] in failed and "secret-token" not in failed
        monkeypatch.setattr(store, "kb_list", Mock(side_effect=OSError("private")))
        text = p.tap(p.labels["game"]["btn_refresh"])
        assert nav["library_failed"] in text and "private" not in text


@pytest.mark.parametrize("mobile", [" research"], indirect=True)
def test_research_without_search_and_after_owner_change(mobile):
    with mobile("en") as p:
        nav = p.labels["navigation"]
        p.tap()
        text = p.tap(nav["research"])
        assert nav["search_disabled"] in text and nav["check_search"] not in p.buttons()
        refresh = p.buttons()[p.labels["game"]["btn_refresh"]]
        p.app.store.kb_add("Private document", "Draft")
        p.app.registry.channels["telegram"].tg.admin_chats = ["73", "72"]
        assert "Private document" not in p.tap(value=refresh)


def test_approved_only_search_does_not_expose_drafts_on_fts_failure(mobile):
    with mobile("en") as p:
        store = p.app.store
        store.kb_add("Project Alpha", "Pending notes")
        store.kb_add("Public", "Project Alpha", status="approved")
        store.db.execute("DROP TABLE kb_fts")
        assert [r["title"] for r in store.kb_search("Alpha", approved_only=True)] == [
            "Public"
        ]
        assert len(store.kb_search("Alpha")) == 2


@pytest.mark.parametrize("mobile", [" research web"], indirect=True)
@pytest.mark.parametrize(
    "lang,query,docword,offline",
    [
        ("en", "Research Btrfs and ZFS", "documentation", "Do not browse"),
        ("ru", "Изучи Btrfs и ZFS", "документация", "Не ищи в интернете"),
        ("ja", "Btrfs と ZFS を調べて", "ドキュメント", "検索しないで"),
        ("zh", "请研究 Btrfs 和 ZFS", "文档", "不要联网"),
    ],
)
def test_research_prompt_and_language(
    mobile, lang, query, docword, offline, monkeypatch
):
    from unittest.mock import Mock

    from ely.kernel.bus import Event

    with mobile(lang) as p:
        engine = p.app.registry.plugins["research"].instance
        web = p.app.registry.plugins["web"].instance
        search = Mock(return_value=[])
        monkeypatch.setattr(web, "search", search)

        def hint(text):
            ev = Event(
                "turn.start", {"text": text, "session": "test", "scope": "telegram:72"}
            )
            engine.hint_search(ev)
            return ev.data["text"]

        assert "research" in hint(query) and query in hint(query)
        message = offline + " https://example.invalid/ " + query
        assert hint(message) == message
        search.assert_not_called()
        engine.research("Btrfs")
        assert [call.args[0] for call in search.call_args_list] == [
            "Btrfs",
            "Btrfs " + docword,
        ]
        search.reset_mock()
        engine.research("latest release 2024")
        assert [c.args[0] for c in search.call_args_list] == ["latest release 2024"]


@pytest.mark.parametrize("mobile", [" research"], indirect=True)
def test_offline_research_does_not_gate_work_or_suggest_missing_web(mobile):
    from ely.kernel.bus import Event

    with mobile("en") as p:
        engine = p.app.registry.plugins["research"].instance
        msg = "Create an HTML page"
        turn = Event("turn.start", {"text": msg, "session": "offline"})
        engine.hint_search(turn)
        assert turn.data["text"] == msg
        before = Event("tool.pre", {"tool": "write_file", "session": "offline"})
        engine.research_gate(before)
        assert not before.cancelled
        finish = Event("turn.finishing", {"session": "offline"})
        engine.dont_know_without_search(finish)
        assert not finish.get("demand")


@pytest.mark.parametrize("mobile", [" research web"], indirect=True)
@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_both_search_routes_send_the_query_language(mobile, lang, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    with mobile(lang) as p:
        web = p.app.registry.plugins["web"].instance
        query = p.labels["navigation"]["probe_query"]
        calls = []

        def request(url, **kwargs):
            calls.append(parse_qs(urlsplit(url).query))
            return (
                '{"results":[{"url":"https://example.invalid/one","title":"Result"}]}'
            )

        monkeypatch.setattr(web, "_get", request)
        web.searxng = "http://127.0.0.1:8811"
        for backend in ["auto", "searxng"]:
            web.backend = backend
            assert len(web.search(query)) == 1
            assert calls[-1]["language"] == [lang]
            assert calls[-1]["q"] == [query]
        web._search_searxng(query, narrow=False)
        assert "language" not in calls[-1]
        for q, expected in [
            ("今日の天気", "ja"),
            ("天气怎么样", "zh"),
            ("Прогноз", "ru"),
            ("weather", "en"),
        ]:
            web._search_searx(q)
            assert calls[-1]["language"] == [expected]
        calls.clear()

        def ddg(url, data):
            calls.append(parse_qs(data.decode()))
            return "<html>No results</html>"

        monkeypatch.setattr(web, "_get", ddg)
        web._search_ddg(query)
        assert calls[0]["kl"] == [
            {"ja": "jp-jp", "zh": "cn-zh", "ru": "ru-ru", "en": "us-en"}[lang]
        ]


@pytest.mark.parametrize("mobile", [" research web"], indirect=True)
def test_auto_search_uses_private_local_searx_endpoint_only_for_search(
    mobile, monkeypatch
):
    import json
    import sys
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from urllib.parse import parse_qs, urlsplit

    requests = []

    class LocalSearch(BaseHTTPRequestHandler):
        def do_GET(self):
            u = urlsplit(self.path)
            requests.append(
                (u.path, parse_qs(u.query), self.headers["Accept-Language"])
            )
            payload = {
                "results": [
                    {"title": "Found", "url": "https://example.invalid/example"}
                ]
            }
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    with (
        mobile("ja") as p,
        ThreadingHTTPServer(("127.0.0.1", 0), LocalSearch) as server,
    ):
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            web = p.app.registry.plugins["web"].instance
            endpoint = f"http://127.0.0.1:{server.server_port}/search"
            monkeypatch.setattr(
                sys.modules[web.__class__.__module__], "SEARX", endpoint
            )
            monkeypatch.setattr(
                web, "_search_ddg", lambda _: pytest.fail("unexpected fallback")
            )
            assert web.search("天気予報")[0].title == "Found"
            assert requests == [
                (
                    "/search",
                    {"q": ["天気予報"], "language": ["ja"], "format": ["json"]},
                    "ja,en;q=0.8",
                )
            ]
            with pytest.raises(ValueError):
                web._get(endpoint)
            assert len(requests) == 1
        finally:
            server.shutdown()
            worker.join()
