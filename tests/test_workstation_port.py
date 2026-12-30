"""Exercise the installed modules across process, profile and API boundaries."""

import hashlib
import hmac
import json
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing

import pytest

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.llm import LLM
from ely.core.scope import reset_scope, set_scope
from ely.i18n import pack
from ely.install import install
from ely.kernel.config import Config
from ely.workstation import backend
from tools.package_modules import package


def prepare(path, monkeypatch, modules):
    monkeypatch.setenv("ELY_HOME", str(path))
    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    monkeypatch.syspath_prepend(str(path))
    monkeypatch.setattr(LLM, "health", lambda *_: (False, "offline"))
    (path / "ely.toml").write_text(
        'locale="ru"\n[webui]\nenabled=true\n[telegram]\nallowed_chats=["72","73"]\n',
        encoding="utf8",
    )
    for name in modules.split():
        archive = package(name, path)
        install(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), path)
    return Config.load(path / "ely.toml")


def test_custom_party_and_table(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        assert "Космос" in chat.reply(
            "one", "/gm new a | Космос | Найти корабль | Рин | Детектив"
        )
        assert "Океан" in chat.reply("one", "/gm new b | Океан | Клад | Кай | Сказка")
        assert "Космос" not in chat.reply("two", "/gm list")
        assert "Космос" in chat.reply("one", "/gm do a meet Эйва|Забрать карту")
        assert "Забрать карту" in chat.reply("one", "/gm do a talk Эйва")
        assert "Космос" in chat.reply("one", "/gm do a clue Отпечаток|На карте")
        assert "Космос" in chat.reply("one", "/gm do a clue +Отпечаток")
    with closing(App(cfg)) as app:
        token = set_scope("one")
        try:
            gm = app.registry.plugins["gm"].instance
            saved = json.loads(gm.gm_state("a"))
            assert saved["evidence"][0]["статус"] == "подтверждена"
            assert saved["revision"] == 4
            assert json.loads(gm.gm_state("b"))["revision"] == 0
            assert json.loads(gm.gm_act("a", "work", 2))["error"] == "stale"
            app.registry.tools["gm_hero"].fn(campaign="a", player="P2", name="Лин")
            gm.gm_thing("a", "Lens", slot="eye", effects="mind=2", who="Лин")
            gm.gm_item("a", "Lens", "Лин")
            assert json.loads(gm.gm_bonuses("a", "Лин"))["ум"] == 2
            gm.gm_enemy("a", "Guard", 20, 12, "d4")
            gm.gm_combat("a", "Лин, Guard")
            with pytest.raises(ValueError):
                gm.gm_attack("a", "Guard", "Лин")
            gm.gm_attack("a", "Лин", "Guard")
            assert json.loads(gm.gm_sheet("a"))["initiative"][0] == "Guard"
            gm.gm_combat_end("a")
            gm.gm_clock("a", "Alarm", size=4, advance=3)
            gm.gm_place("a", "Космос", ways="Маяк")
            gm.gm_freeplay("a", False)
            state = json.loads(gm.gm_state("a"))
            assert state["map_free"] and not state["freeplay"]
            gm.panel_action("a", state["revision"], "edit", {"op": "map_free", "value": False})
            state = json.loads(gm.gm_state("a"))
            assert state["clocks"]["Alarm"]["progress"] == 3
            assert (
                json.loads(gm.gm_act("a", "travel X", state["revision"]))["error"]
                == "illegal"
            )
            assert (
                json.loads(gm.gm_act("a", "travel Маяк", state["revision"]))["location"]
                == "Маяк"
            )
            assert "Лин" not in gm.gm_sheet("b")
        finally:
            reset_scope(token)


def query(base, path, headers, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        base + path, data=body, headers={"Content-Type": "application/json", **headers}
    )
    with urllib.request.urlopen(req, timeout=12) as response:
        return json.load(response)


def test_local_api_and_profile(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm video design")
    with closing(App(cfg)) as app, backend(app) as env:
        assert env["ELY_LOCALE"] == cfg.locale == "ru"
        with backend(app) as nested:
            assert nested == env
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        with pytest.raises(urllib.error.HTTPError) as err:
            query(base, "/api/plugins", {})
        assert err.value.code == 403
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        assert "status" in query(base, "/api/dashboard/snapshot", headers)
        assert "projects" in query(base, "/api/design", headers)
        assert "error" not in query(base, "/api/video", headers, {"action": "state"})
        data = {"world": "Mars", "hero": "Rin", "story": "Lost rover"}
        key = query(base, "/api/gm/start", headers, data)["party"]
        state = query(base, "/api/game/state?party=" + key, headers)
        assert state["hero"]["name"] == "Rin" and state["scene"] == "Lost rover"
        query(
            base,
            "/api/game/say",
            headers,
            {"party": key, "revision": 0, "text": "work"},
        )
        history = query(base, "/api/game/history?party=" + key, headers)
        assert not history["busy"] and history["messages"][-1]["role"] == "gm"
        assert history["last_id"] == 1
        gm = app.registry.plugins["gm"].instance
        gm.gm_place(key, "Mars", ways="Base")
        gm.gm_npc(key, "Sam", place="Base")
        move = {"party": key, "action": "move", "place": "Base"}
        query(base, "/api/game/act", headers, move)
        state = query(base, "/api/game/state?party=" + key, headers)
        assert state["place"]["name"] == "Base" and state["people"]["npcs"][0]["near"]
        assert state["hero"]["items"]
        gm.gm_damage(key, "Rin", 5)
        query(
            base,
            "/api/game/act",
            headers,
            {"party": key, "action": "use", "item": "bandage"},
        )
        result = query(
            base,
            "/api/game/act",
            headers,
            {"party": key, "action": "sleep", "hours": 8},
        )
        assert (result["hour"], result["minute"]) == (15, 3)
        assert result["hp"] == result["max_hp"]


def auth(uid):
    fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid})}
    secret = hmac.new(b"WebAppData", b"fixture", hashlib.sha256).digest()
    data = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    fields["hash"] = hmac.new(secret, data.encode(), hashlib.sha256).hexdigest()
    return {"X-Telegram-Init-Data": urllib.parse.urlencode(fields)}


def test_miniapp_isolation(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm telegram local_web miniapp")
    with closing(App(cfg)) as app, backend(app):
        with app.registry.services["miniapp"].make(0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                api = base + "/telegram/api/"
                with pytest.raises(urllib.error.HTTPError):
                    query(api, "home", {})
                with pytest.raises(urllib.error.HTTPError):
                    query(base, "/api/plugins", auth(72))
                home = query(api, "home", auth(72))
                assert home["features"] == ["game"] and "eliza" in home
                with urllib.request.urlopen(
                    base + "/telegram/locales.js", timeout=3
                ) as response:
                    assert response.headers.get_content_type() == "text/javascript"
                    assert b"miniGame" in response.read()
                assert "system" in query(api, "state", auth(72))
                query(
                    api, "setting", auth(72), {"key": "morning_time", "value": "06:40"}
                )
                assert (
                    query(api, "settings", auth(72))["personal"]["morning_time"]
                    == "06:40"
                )
                assert (
                    query(api, "settings", auth(73))["personal"]["morning_time"]
                    != "06:40"
                )
                game = query(api, "g_start", auth(72), {"world": "Ocean"})
                assert "Ocean" in str(query(api, "game", auth(72)))
                assert "Ocean" not in str(query(api, "game", auth(73)))
                assert game["party"] in str(query(api, "game", auth(72)))
                move = {"party": game["party"], "revision": 0, "action": "work"}
                for uid, data in [
                    (73, move),
                    (72, {**move, "action": "mirror", "on": True}),
                ]:
                    with pytest.raises(urllib.error.HTTPError) as error:
                        query(api, "game_action", auth(uid), data)
                    assert error.value.code == 400
                outcome = query(api, "game_action", auth(72), move)
                assert outcome["revision"] == 1
                with pytest.raises(urllib.error.HTTPError) as stale:
                    query(api, "game_action", auth(72), move)
                assert stale.value.code == 400
                assert (
                    query(api, "game?party=" + game["party"], auth(72))["revision"] == 1
                )
            finally:
                server.shutdown()
                thread.join(5)


def test_rich_delivery_receipts(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        monkeypatch.setattr(chat, "reply", lambda *_: "**Saved**\n\n" + "abc " * 1500)
        sent = []

        def call(method, url, headers, data):
            sent.append((url.split("/")[-1], data))
            return {"ok": True, "result": {"message_id": 1}}

        channel = Transport(chat, "telegram", {"users": ["72"]}, "fixture", call)
        channel.deliver("e1", "72", "72", "go")
        count = len(sent)
        assert count >= 2 and all(op == "sendRichMessage" for op, _ in sent)
        channel.deliver("e1", "72", "72", "go")
        assert len(sent) == count


def test_agent_in_clean_profile(tmp_path, monkeypatch):
    cfg = prepare(
        tmp_path, monkeypatch, "memory goals verify will models router toolbox affect"
    )
    with closing(App(cfg)) as app:
        tools = app.registry.tools
        assert "goal_start" in tools and "delegate_to_coder" in tools
        assert tools["remember"].owner == "memory"
        assert "Project" in tools["goal_start"].fn(title="Project", steps="Draft;Check")
        tools["remember"].fn(text="Rehearsal on Saturday")
        assert "Saturday" in tools["recall"].fn(query="Rehearsal", how="text")
    with closing(App(cfg)) as app:
        assert "Project" in app.registry.tools["goal_status"].fn()


def test_director_is_scoped_and_cannot_overwrite_rolls(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        gm = app.registry.plugins["gm"].instance
        calls = []

        def model(messages, schema, **options):
            calls.append(messages[1]["content"])
            if "world" in schema["properties"]:
                return {
                    "world": "Aster",
                    "hero": "Iris",
                    "tone": "Mystery",
                    "premise": "Find a key",
                }
            if len(calls) == 2:
                return {"narration": "Fog rolls in.", "hp": 0}
            return {"narration": "Fog rolls in."}

        monkeypatch.setattr(app.llm, "chat_json", model)
        assert "Aster" in chat.reply("one", "/gm generate fog Island")
        assert "Aster" not in chat.reply("two", "/gm narrate fog")
        assert len(calls) == 1
        assert chat.reply("one", "/gm mode fog narrated") == "narrated"
        assert "Fog rolls" not in chat.reply("one", "/gm do fog work")
        assert "Fog rolls" in chat.reply("one", "/gm do fog wait")
        token = set_scope("one")
        try:
            state = json.loads(gm.gm_state("fog"))
            assert state["revision"] == 3 and state["hp"] == state["max_hp"]
            assert (
                state["coins"] == 15 and state["history"][-1]["text"] == "Fog rolls in."
            )
            gm.gm_look("fog", "Iris", "Green eyes")
            gm.gm_body("fog", "Iris", "arm", "prosthesis")
            gm.gm_form("fog", "Iris", "masked")
            gm.gm_thing("fog", "Cape", slot="back", effects="mind=1", who="Iris")
            gm.gm_wear("fog", "Iris", "Cape")
            prompt = json.loads(gm.gm_portrait("fog"))["prompt"]
            assert all(
                word in prompt
                for word in ("Cape", "Green eyes", "prosthesis", "masked")
            )
            gm.gm_damage("fog", "Iris", 3)
            assert '"used"' in gm.gm_use("fog", "Iris", "bandage")
            assert "advice" in json.loads(gm.gm_craft("fog"))
        finally:
            reset_scope(token)
        for fn in (
            gm.gm_sheet_show,
            gm.gm_places,
            gm.gm_npcs,
            gm.gm_things,
            gm.gm_enemies,
        ):
            assert json.loads(fn("fog")) == {"error": "missing"}


def test_telegram_opt_in_delivery(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ely.core.initiative import OPENER, delivered

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    path = tmp_path / "ely.toml"
    with path.open("a", encoding="utf8") as stream:
        stream.write('admin_chats=["72"]\nnotifications=true\nattachments=true\n')
    cfg = Config.load(path)
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        log = []
        def confirm(chat, text, *, prose):
            assert prose and chat == 72
            log.append((chat, text))
            return {"message_id": len(log), "chat": {"id": chat}}

        monkeypatch.setattr(tg.bot, "send", confirm)
        monkeypatch.setattr(tg.bot, "send_file", lambda *args: log.append(args))
        emit = app.bus.emit
        assert not tg.tg.enabled
        emit("model.down")
        emit("model.up")
        assert not log
        tg.tg.enabled = True
        emit("model.up")
        emit("model.down", planned=True)
        emit("model.up")
        assert not log
        emit("model.down")
        emit("model.up")
        emit("model.up")
        assert log == [(72, tg.notices["model_down"]), (72, tg.notices["model_up"])]
        out = tmp_path / "exports"
        out.mkdir(exist_ok=True)
        p = out / "render.wav"
        p.write_bytes(b"sample")
        for user in ["73", "72", "72"]:
            emit(
                "media.ready",
                scope="telegram:" + user,
                paths=[str(p), str(tmp_path / "ely.toml")],
            )
        assert log[2:] == [(72, p)]
        emit("turn.start", text=OPENER, turn_id="1")
        emit(
            "tool.post",
            turn_id="1",
            tool="tell_owner",
            result="OK",
            ok=True,
            args={"text": "News"},
        )
        assert emit("turn.finishing", turn_id="1", text="Summary").get("text") == "News"
        turn = SimpleNamespace(notes=[])
        emit("turn.end", turn_id="1", turn=turn)
        assert delivered(turn)
        emit("turn.closed", turn_id="1")
        assert not tg._receipts


def test_all_module_archives_load_with_external_probes_stubbed(tmp_path, monkeypatch):
    import socket
    from pathlib import Path

    from ely import dependencies

    root = Path(__file__).resolve().parents[1]
    manifests = [
        *root.glob("modules/*/*/plugin.toml"),
        *root.glob("plugins/*/plugin.toml"),
    ]
    assert len(manifests) >= 50
    monkeypatch.setattr(dependencies, "executable", lambda name: "fixture")
    monkeypatch.setattr(dependencies, "steam", lambda root: tmp_path)
    monkeypatch.setattr(dependencies, "compatibility", lambda root: True)
    monkeypatch.setattr(dependencies, "comfy", lambda url: url)
    monkeypatch.setattr(
        socket.socket, "connect", lambda *_: pytest.fail("network during registration")
    )
    cfg = prepare(
        tmp_path, monkeypatch, " ".join(sorted(m.parent.name for m in manifests))
    )
    with closing(App(cfg)) as app:
        r = app.registry
        assert len(r.plugins) == len(manifests)
        assert not {k: e.error for k, e in r.plugins.items() if not e.instance}
        assert {
            "gm_party",
            "gm_act",
            "music_new",
            "goal_start",
            "delegate_to_coder",
            "steam_games",
            "avatar_preview",
            "imagine",
            "video_edit",
        } <= set(r.tools)
        assert len(r.tools) >= 250
        assert len(r.schemas(sorted(r.tools))) == len(r.tools)


def test_scene_chat_through_agent(tmp_path, monkeypatch):
    from ely.core.llm import Reply

    cfg = prepare(tmp_path, monkeypatch, "gm")
    monkeypatch.setattr(LLM, "count", lambda self, text: len(text) // 3)
    sent = []

    def answer(self, messages, tools=None, **kwargs):
        assert not tools
        sent.append(json.dumps(messages, ensure_ascii=False))
        return Reply(content="На мостике лежит карта.", finish="stop")

    monkeypatch.setattr(LLM, "chat", answer)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        chat.reply("one", "/gm new fog | Вега | Вернуть парус | Ника | Детектив")
        chat.reply("two", "/gm new fog | Море | Вернуть компас | Дин | Детектив")
        assert "карта" in chat.reply("one", "/gm ask fog Что видно?")
        assert "Вега" in sent[-1] and "компас" not in sent[-1]
        assert "quiet turn" in sent[-1]
        chat.reply("two", "/gm story fog goal Вернуть компас на мостик")
        assert "карта" in chat.reply("one", "/gm ask fog А ещё?")
        assert "Что видно?" in sent[-1]
        assert "карта" in chat.reply("two", "/gm ask fog Где я?")
        assert "victory condition" in sent[-1] and "Вернуть компас на мостик" in sent[-1]
        assert (
            "компас" in sent[-1]
            and "Вега" not in sent[-1]
            and "Что видно?" not in sent[-1]
        )
        gm = app.registry.plugins["gm"].instance
        assert not gm._tables
        assert "Ход 0" in chat.reply("one", "/gm fog")
        app.bus.emit("gm.party.removed", key="fog", scope="one")
        rows = gm.db.execute("SELECT scope FROM gm_dialogue").fetchall()
        assert [row[0] for row in rows] == ["two"]


def test_separate_game_memories_survive_restart(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        for context, key, note in (
            ("chat", "realm", "A brass key opens the vault"),
            ("chat", "realm2", "Bells ring at midnight"),
            ("chat2", "realm", "Keep the map dry"),
        ):
            token = set_scope(context)
            try:
                gm.gm_create(key, world="Island")
                gm.gm_note(key, note)
                gm.gm_note(key, note)
                assert json.loads(gm.gm_recall(key))["facts"] == [note]
            finally:
                reset_scope(token)
    assert len(list((tmp_path / "gm_memory").glob("*.sqlite"))) == 3
    with closing(App(cfg)) as app:
        token = set_scope("chat")
        try:
            gm = app.registry.plugins["gm"].instance
            facts = json.loads(gm.gm_story("realm"))["facts"]
            assert facts == ["A brass key opens the vault"]
            assert not app.store.facts(scope="chat", include_global=False)
        finally:
            reset_scope(token)


def test_bundled_skills_preserve_local_edits(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "skills")
    with closing(App(cfg)) as app:
        skills = app.registry.plugins["skills"].instance
        assert len(skills.all()) == 48
        assert "initiative.sync" in skills.skill_load("gm-system-dev")
        assert "project-workflow" in skills.skill_load("presentation-design")
        path = skills.find("presentation-design").path
        assert (path.parent / "lib/compositions.html").is_file()
        path.write_text(
            path.read_text(encoding="utf8") + "\nLocal note", encoding="utf8"
        )
    with closing(App(cfg)) as app:
        assert (
            "Local note"
            in app.registry.plugins["skills"].instance.find("presentation-design").body
        )


def test_design_has_private_copy_of_assets_without_skills(tmp_path, monkeypatch):
    import importlib

    cfg = prepare(tmp_path, monkeypatch, "design")
    with closing(App(cfg)) as app:
        plugin = app.registry.plugins["design"].instance
        studio = importlib.import_module(
            ".studio", plugin.__class__.__module__.rsplit(".", 1)[0]
        )
        project = studio.create(tmp_path / "projects", "Deck")
        page = project / "lib/compositions.html"
        assert page.is_file() and not page.parent.is_symlink()
        assert (
            page.read_bytes()
            == (
                tmp_path / "plugins/design/presentation/lib/compositions.html"
            ).read_bytes()
        )


def test_steam_library_panel_without_extra_cli(tmp_path, monkeypatch):
    from ely import dependencies

    folder = tmp_path / "steamapps"
    secondary = tmp_path / "extra"
    folder.mkdir()
    (folder / "libraryfolders.vdf").write_text(f'"path" "{secondary}"', encoding="utf8")
    library = secondary / "steamapps"
    game = library / "common" / "Demo"
    game.mkdir(parents=True)
    (game / "UnityPlayer.dll").touch()
    (library / "appmanifest_17.acf").write_text(
        '"appid" "17"\n"name" "Demo"\n"installdir" "Demo"\n"LastPlayed" "90"',
        encoding="utf8",
    )
    monkeypatch.delenv("ELY_GAMESMITH_ROOT", raising=False)
    monkeypatch.setattr(dependencies, "steam", lambda root: tmp_path)
    monkeypatch.setattr(dependencies, "compatibility", lambda root: True)
    cfg = prepare(tmp_path, monkeypatch, "gamesmith local_web")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        web.app = app
        web.role = "admin"
        (card,) = web.gamesmith_panel("cards", "demo")["cards"]
        assert card["engine"] == "Unity" and card["last_played"] == 90
        assert web.gamesmith_panel("detail", card["key"])["locked"]
        with pytest.raises(ValueError):
            web.gamesmith_panel("detail", "../Demo")
        web.role = "guest"
        with pytest.raises(ValueError):
            web.gamesmith_panel("cards", "")


def test_world_events_persist_once_and_follow_game_clock(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("a")
        gm.gm_create("b")
        for i, action in enumerate(
            (
                "quest Найти пилота|Порт|Купить карту;Найти маяк",
                "quest шаг Найти пилота",
                "faction Порт|Докеры|Открыть шлюз",
                "faction Гильдия|Лоцманы|Собрать пошлину",
                "faction союз|Порт|Гильдия",
                "conflict начать|Спор|Открыть шлюз",
                "try привести свидетеля",
                "faction событие|Порт|120|Забастовка|влияние:-7",
            )
        ):
            state = json.loads(gm.gm_act("a", action, i))
            assert state.get("revision") == i + 1, state.get("error")
        assert state["quests"][0]["этапы"][1]["статус"] == "текущий"
        assert state["conflict"]["раунды"] == 1
        assert state["groups"]["Гильдия"]["союзы"] == ["Порт"]
        assert state["groups"]["Порт"]["влияние"] == 50
        assert json.loads(gm.gm_act("a", "wait 3", 4))["error"] == "stale"
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        assert "Забастовка" in json.loads(gm.gm_act("a", "wait 3", 8))["last"]
        after = json.loads(gm.gm_act("a", "look", 9))
        assert after["groups"]["Порт"]["влияние"] == 43
        assert "Забастовка" not in after["last"]
        assert not json.loads(gm.gm_state("b"))["groups"]
        assert json.loads(gm.gm_story("a"))["quests"] == after["quests"]


def test_concurrent_profile_modules_are_independent(tmp_path, monkeypatch):
    import importlib
    import sys

    def library(app):
        package_name = app.registry.plugins["design"].instance.__class__.__module__
        return importlib.import_module(".studio", package_name)

    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    with closing(App(prepare(first, monkeypatch, "design"))) as a:
        original = library(a)
        with closing(App(prepare(second, monkeypatch, "design"))) as b:
            other = library(b)
            assert other is not original
            assert original.LIB.is_relative_to(first)
            assert other.LIB.is_relative_to(second)
        assert other.__name__ not in sys.modules
        assert library(a) is original
    assert original.__name__ not in sys.modules


def test_spoken_turn_is_scoped_and_resolved_before_narration(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        web.app = app
        gm.gm_create("boat", world="Quay", hero="Iris")
        gm.gm_act("boat", "meet Kai|Find the key", 0)
        gm.gm_mode("boat", "narrated")
        plans = iter(
            [
                {"verb": "finish", "argument": "end"},
                {"verb": "talk", "argument": "Kai"},
                {"verb": "travel", "argument": "Moon"},
                {"verb": "work", "argument": "-"},
            ]
        )

        def model(messages, schema, **options):
            if "verb" in schema["properties"]:
                return next(plans)
            assert "resolved" in messages[1]["content"]
            return {"narration": "A key glints on the quay."}

        monkeypatch.setattr(app.llm, "chat_json", model)
        assert "key glints" not in chat.reply("second", "/gm play boat Look")
        assert json.loads(gm.play("boat", "Look", 0))["error"] == "stale"
        assert json.loads(gm.play("boat", "Look", 2))["error"] == "illegal"
        got = web.game_say({"party": "boat", "revision": 2, "text": "I speak with Kai"})
        assert got["npcs"]["Kai"]["trust"] == 1
        assert got["history"][-1]["action"] == "I speak with Kai"
        assert got["rolls"] == [] and got["revision"] == 3
        assert got["narration"] == "A key glints on the quay."
        assert json.loads(gm.play("boat", "Look", 3))["error"] == "illegal"
        assert "key glints" in chat.reply("default", "/gm play boat I work", local=True)
        assert json.loads(gm.gm_state("boat"))["coins"] == 15


def test_campaign_equipment_and_character_details(tmp_path, monkeypatch):
    import importlib

    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("a", hero="Iris")
        gm.gm_resources("a", "Iris", status="Scout")
        gm.gm_npc(
            "a",
            "Kai",
            notes="Port",
            wants="Travel",
            voice="Quiet",
            routine="Sails at dawn",
            places="Port,Inn",
            bond="Friend",
        )
        gm.gm_thing("a", "Seal", slot="hand", who="Iris", cursed=True, kind="Relic")
        gm.gm_thing("a", "Ring", slot="hand", who="Iris")
        gm.gm_wear("a", "Iris", what="Seal", slot="hand")
        before = gm.gm_state("a")
        with pytest.raises(ValueError):
            gm.gm_wear("a", "Iris", "Seal", False)
        with pytest.raises(ValueError):
            gm.gm_wear("a", "Iris", "Ring")
        assert gm.gm_state("a") == before
        assert "Cloak" in gm.gm_portrait("a", "Iris", look="Cloak")
        with pytest.raises(ValueError):
            gm.gm_portrait("a", "Iris", "not a render flag")
        gm.gm_enemy("a", "Guard", 50)
        gm.gm_combat("a", "Iris,Guard")
        table = importlib.import_module(".table", type(gm).__module__)
        real = table.roll
        monkeypatch.setattr(
            table, "roll", lambda spec, dc=0: real(spec, dc, die=lambda a, b: b)
        )
        hit = json.loads(gm.gm_attack("a", "Iris", "Guard", weapon="d8"))["result"]
        assert hit["damage"] == 16 and hit["hp"] == 34
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        state = json.loads(gm.gm_state("a"))
        assert state["npcs"]["Kai"]["places"] == ["Port", "Inn"]
        assert state["npcs"]["Kai"]["motive"] == "Travel"
        assert state["status"] == "Scout" and state["gear"]["hand"] == "Seal"


def test_gm_panel_controls_and_clock(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app, backend(app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}

        def act(action, **params):
            return query(
                base,
                "/api/game/act",
                headers,
                dict(party="bay", action=action, **params),
            )

        def read():
            return query(base, "/api/game/state?party=bay", headers)

        gm = app.registry.plugins["gm"].instance
        gm.gm_create("bay", "Port", "Get the map", "Sky")
        gm.gm_note("bay", "A map is hidden under the pier")
        fact = read()["lore"][0]["id"]
        act("canon_dispute", id=fact)
        assert not json.loads(gm.gm_story("bay"))["facts"]
        act("canon_reopen", id=fact)
        act("canon_confirm", id=fact)
        act("canon_pin", id=fact)
        assert read()["lore"][0]["pinned"]
        act("edit", op="money", delta=1000)
        assert read()["hero"]["money"] == "1012"
        act("edit", op="skill", name="Music", value=38.0)
        assert read()["hero"]["skills"]["Music"] == 38
        act("edit", op="need", name="жажда", value=75)
        act("stand")
        assert not read()["at_table"]
        act("seat")
        assert read()["at_table"]
        act("system_toggle", name="bank")
        before = read()
        for invalid in (
            {"action": "deposit 500"},
            {"action": "edit", "op": "money", "delta": -10000},
            {"action": "edit", "op": "money", "delta": 2, "revision": 0},
            {"action": "system_toggle", "name": "no_such_system"},
            {"action": "wait", "minutes": 1.5},
            {"action": "nonsense"},
        ):
            with pytest.raises(urllib.error.HTTPError):
                act(**invalid)
            assert read() == before
        act("system_toggle", name="bank")
        act("deposit 500")
        assert read()["simulation"]["account"] == 500
        act("wait", minutes=19)
        assert read()["time"].endswith("06:34")
        act("edit", op="time", value="+30 мин")
        assert read()["time"].endswith("07:04")
        act("edit", op="time", value="завтра 08:00")
        assert read()["time"] == "2 · 08:00"
        assert (
            next(n["value"] for n in read()["hero"]["needs"] if n["name"] == "жажда")
            > 75
        )
        assert not read().get("mirror_tg")
        with pytest.raises(urllib.error.HTTPError):
            act("mirror", on=True)
        act("canon_remove", id=fact)
        assert not json.loads(gm.gm_recall("bay"))["facts"]
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        assert not json.loads(gm.gm_story("bay"))["facts"]
        assert json.loads(gm.gm_state("bay"))["coins"] == 512


def test_chat_gm_timers_and_accounts(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        chat.reply("visitor", "/gm new clock | Hotel | Catch ferry | Lin")
        line = chat.reply("visitor", "/gm do clock deposit 10")
        assert "10" in line and "06:15" in line
        chat.reply("visitor", "/gm do clock deadline 30|Ferry")
        assert "Ferry" in chat.reply("visitor", "/gm do clock wait 30m")
        assert "Ferry" not in chat.reply("visitor", "/gm do clock wait 1m")


def test_desktop_gm_panels_and_rewind(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("hall", "Inn", "Heist", "Jo")
        gm.gm_clock("hall", "Storm", 6, 3)
        gm.gm_npc("hall", "Kai", who="Pilot", wants="Map")
        for key in ("clue Compass|Navy", "faction Pilots|Rin|Rescue"):
            web.game_say({"party": "hall", "text": key})
        st = web.game_state("hall")
        assert st["clocks"][0]["filled"] == 3
        assert st["clues"][0]["название"] == "Compass"
        assert st["factions"]["Pilots"]["цель"] == "Rescue"
        assert st["people"]["npcs"][0]["who"] == "Pilot"
        assert st["weather"] and st["hero"]["needs"][0]["name"]
        assert "Kai" in st["phone"]["contacts"]
        web.game_act({"party": "hall", "action": "clue_confirm", "name": "Compass"})
        web.game_act(
            {
                "party": "hall",
                "action": "phone_send",
                "name": "Kai",
                "text": "Where are you?",
            }
        )
        st = web.game_state("hall")
        assert st["phone"]["inbox"][-1]["кому"] == "Kai"
        assert st["clues"][0]["статус"] == "подтверждена"
        rev = st["revision"]
        web.game_act({"party": "hall", "action": "buy", "revision": rev})
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        assert web.game_state("hall")["coins"] == 9
        undo = {"party": "hall", "action": "turn_undo", "revision": rev + 1}
        web.game_act(undo)
        restored = web.game_state("hall")
        assert restored["coins"] == 12 and restored["bag"]["ration"] == 3
        assert restored["revision"] == rev + 2 and restored["time"] == st["time"]
        with pytest.raises(ValueError):
            web.game_act(undo)
        web.game_act({"party": "hall", "action": "buy"})
        web.game_act({"party": "hall", "action": "turn_rewrite", "text": "work"})
        assert web.game_state("hall")["coins"] == 15
        assert web.game_state("hall")["bag"]["ration"] == 3
        with pytest.raises(ValueError):
            web.game_act(
                {"party": "hall", "action": "turn_rewrite", "text": "withdraw 10"}
            )
        assert web.game_state("hall")["coins"] == 15


def test_master_controls_trading_and_alarm(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("test", world="Station", hero="Kit")

        def act(action, **kwargs):
            return web.game_act({"party": "test", "action": action, **kwargs})

        def view():
            return web.game_state("test")

        def edit(op, **kwargs):
            act("edit", op=op, **kwargs)

        edit("trait", name="ум", value=3)
        edit("story", kind="задание", value="Signal|Tower|Visit;Reply")
        edit("story", kind="задание", value="шаг Signal")
        edit("npc", name="Kim", add=1, who="Friend")
        edit("npc", name="Kim", value=7)
        edit("npcwants", name="Kim", value="Tea")
        edit("birthday", name="Kim", value="29.02")
        edit("item", name="Map")
        edit("lang", value="+ French")
        edit("langlvl", name="English", value=34)
        assert view()["hero"]["traits"]["ум"] == 3
        assert view()["people"]["npcs"][0]["attitude"] == 7
        assert view()["quests"][0]["этапы"][1]["статус"] == "текущий"
        assert "French" in view()["edit"]["langs"]["known"]
        assert "Map" in view()["edit"]["items"]
        act("alarm", value="07:15")
        assert "07:15" in act("sleep", hours=8)["last"]
        assert view()["time"] == "1 · 07:15"
        assert "07:15" not in act("wait", minutes=60)["last"]
        act("shop")
        option = web.game_history("test")["shop_card"]
        assert option["open"]
        before = view()
        with pytest.raises(ValueError):
            act("shop_buy", shop=option["shop"], item="Unique")
        assert view() == before
        act("shop_buy", shop=option["shop"], item="bandage", price=0)
        assert view()["hero"]["money"] != "12" and view()["bag"]["bandage"] == 3
        act("borrow 100|Bank")
        act("pay_debt")
        assert not view()["simulation"]["debt"]
        act("jobhunt")
        assert web.game_history("test")["choice_card"]


def test_telegram_game_buttons(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    sent, updates = [], []
    fail = False

    def call(method, url, headers, data):
        op = url.split("/")[-1]
        if op == "getUpdates":
            assert "callback_query" in data["allowed_updates"]
            return {"ok": True, "result": updates}
        if op == "sendRichMessage":
            raise OSError("HTTP 400")
        if op == "sendMessage" and fail:
            raise ConnectionRefusedError("offline")
        sent.append((op, data))
        return {"ok": True, "result": {"message_id": 1}}

    def click(number, token, user=72):
        updates[:] = [
            {
                "update_id": number,
                "callback_query": {
                    "id": str(number),
                    "data": token,
                    "from": {"id": user},
                    "message": {
                        "chat": {"id": user, "type": "private"},
                        "message_id": 11,
                        "from": {"is_bot": True},
                    },
                },
            }
        ]
        channel.poll()

    def buttons():
        return {
            button["text"]: button["callback_data"]
            for row in sent[-1][1]["reply_markup"]["inline_keyboard"]
            for button in row
        }

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        channel.deliver(1, "72", "72", "/gm new ship | Лодка | Найти берег | Яна")
        original = buttons()["Работать"]
        assert len(original.encode()) <= 64
        channel.deliver(2, "73", "73", "/gm new ship | Мост | Войти | Сэм")
        click(3, original, 73)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        assert "Сэм (0)" in chat.reply("telegram:73", "/gm list")
        click(4, "gm:invalid:0:0")
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        fail = True
        with pytest.raises(OSError):
            click(5, original)
        assert "Яна (1)" in chat.reply("telegram:72", "/gm list")
    fail = False
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        click(5, original)
        assert "Ход 1" in sent[-1][1]["text"]
        journal = buttons()["Журнал"]
        count = len(sent)
        click(5, original)
        assert len(sent) == count + 1 and sent[-1][0] == "answerCallbackQuery"
        click(6, original)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        click(7, journal)
        assert "Журнал" in sent[-1][1]["text"]
        click(8, buttons()["Партии"])
        click(9, next(iter(buttons().values())))
        work = buttons()["Работать"]
        click(10, buttons()["Рюкзак"])
        assert "Сцена" in buttons() and "Работать" not in buttons()
        assert "Рюкзак" in sent[-1][1]["text"]
        assert "Яна (1)" in chat.reply("telegram:72", "/gm list")
        with channel.db.transaction():
            channel.db.execute("UPDATE telegram_game_menu SET expires=0")
        click(11, work)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        assert "Яна (1)" in chat.reply("telegram:72", "/gm list")
        channel.deliver(12, "72", "72", "/gm new tower | Магическая башня | Исследовать | Ника")
        channel.deliver(13, "72", "72", "/gm do tower learn Искра|2|Огонь")
        token = buttons()["Чары · искра"]
        click(14, token)
        assert "MP 8/10" in sent[-1][1]["text"]
        click(15, buttons()["Тренировка, мин · 60"])
        assert "Форма 5/100" in sent[-1][1]["text"]
        click(16, token)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        scope = set_scope("telegram:72")
        try:
            gm = app.registry.plugins["gm"].instance
            gm.gm_damage("tower", "Ника", 100)
        finally:
            reset_scope(scope)
        channel.deliver(17, "72", "72", "/gm tower")
        save = buttons()["Спасбросок"]
        click(18, save)
        assert "Спасбросок" in sent[-1][1]["text"] and "/3" in sent[-1][1]["text"]
        click(19, save)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]

        channel.deliver(20, "72", "72", "/gm new atlas | Порт | Маяк | Лара")
        channel.deliver(21, "72", "72", "/gm do atlas meet Рэй|Моряк")
        channel.deliver(22, "72", "72", "/gm map atlas | Порт | Маяк | Пристань")
        channel.deliver(23, "72", "72", "/gm atlas")
        click(24, buttons()["Знакомые"])
        person = buttons()["● Рэй"]
        channel.deliver(25, "72", "72", "/gm person atlas Рэй | профессия | Капитан")
        click(26, person)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]
        channel.deliver(27, "72", "72", "/gm atlas")
        click(28, buttons()["Знакомые"])
        click(29, buttons()["● Рэй"])
        assert "Капитан" in sent[-1][1]["text"]
        channel.deliver(30, "72", "72", "/gm atlas")
        click(31, buttons()["Карта"])
        move = buttons()["→ Пристань"]
        click(32, move)
        assert "Пристань" in sent[-1][1]["text"]
        click(33, move)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]

        channel.deliver(34, "72", "72", "/gm map atlas | Пристань | Канал | Рынок @ 30m")
        channel.deliver(35, "72", "72", "/gm atlas")
        click(36, buttons()["Карта"])
        ticket = next(token for label, token in buttons().items() if "Пешком" in label and "Рынок" in label)
        click(37, ticket)
        assert "Пешком" in sent[-1][1]["text"] and "Рынок" in sent[-1][1]["text"]
        click(38, ticket)
        assert chat.labels["game"]["stale"] in sent[-1][1]["text"]


@pytest.fixture
def role_servers():
    from contextlib import ExitStack
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    sent = []
    with ExitStack() as stack:

        def serve(role, answer):
            class Endpoint(BaseHTTPRequestHandler):
                def do_POST(self):
                    request = json.loads(
                        self.rfile.read(int(self.headers["Content-Length"]))
                    )
                    sent.append((role, self.path, request))
                    try:
                        schema = request["response_format"]["json_schema"]["schema"]
                        content = answer(request["messages"], schema)
                    except Exception as exc:
                        self.send_error(400, type(exc).__name__)
                        return
                    reply = {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(content),
                        },
                        "finish_reason": "stop",
                    }
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(json.dumps({"choices": [reply]}).encode())

            server = stack.enter_context(
                ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
            )
            worker = threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
            )
            worker.start()
            stack.callback(worker.join)
            stack.callback(server.shutdown)
            return f'''
[roles.{role}]
provider="lmstudio"
model="{role}-local"
url="http://127.0.0.1:{server.server_port}/v1"
'''

        yield serve, sent


@pytest.mark.skipif(
    not shutil.which("bwrap"), reason="Linux sandbox requires bubblewrap"
)
@pytest.mark.parametrize("wire", [False, True])
def test_installed_coder_review_and_resume(tmp_path, monkeypatch, role_servers, wire):
    from types import SimpleNamespace

    from ely.core.scope import reset_session, set_session
    from ely.kernel.turnctx import reset_turn_id, set_turn_id

    cfg = prepare(tmp_path, monkeypatch, "goals router sandbox models verify")
    root = tmp_path / "sandbox" / "lab"
    root.mkdir(parents=True, exist_ok=True)
    (root / "brief.md").write_text("Add two integers.")
    (root / "architecture.md").write_text("Implement add(a,b) in addition.py.")
    (root / "test_add.py").write_text(
        "from addition import add\nassert add(4, 6) == 10\n"
    )
    calls = []

    def coder(messages, schema, **kw):
        body = json.loads(messages[1]["content"])
        assert set(body) == {"assignment", "targets", "files"}
        assert set(body["files"]) == {"addition.py", "test_add.py", "architecture.md"}
        calls.append("code")
        return {
            "edits": [
                {
                    "path": "addition.py",
                    "old": "",
                    "new": "def add(a, b):\n    return a + b\n",
                }
            ],
            "summary": "Addition",
        }

    def review(messages, schema, **kw):
        assert "return a + b" in messages[1]["content"]
        calls.append("review")
        return {"complete": True, "findings": []}

    serve, sent = role_servers
    if wire:
        path = tmp_path / "ely.toml"
        path.write_text(path.read_text() + serve("code", coder) + serve("chat", review))
        cfg = Config.load(path)
    session = set_session("project-1")
    turn = set_turn_id("example")
    try:
        with closing(App(cfg)) as app:
            if not wire:
                app.clients["code"] = SimpleNamespace(chat_json=coder)
                monkeypatch.setattr(app.llm, "chat_json", review)
            goals = app.registry.plugins["goals"].instance
            plan = {
                "kind": "work",
                "steps": ["Implement", "Review"],
                "requirements": ["Add two numbers"],
                "title": "Addition",
                "done_when": "Tests pass",
                "workflow": "engineering",
                "code_route": "explicit",
            }
            job = goals.work.create("project-1", "default", "Implement addition", plan)
            key = job["id"]
            token = goals.work.claim(key, "project-1", "default")
            goals._work_turns["example"] = {
                "id": key,
                "scope": "default",
                "session": "project-1",
                "token": token,
            }

            class Event:
                name = "turn.start"
                data = {"session": "project-1", "text": "Используй кодера"}
                get = data.get

            routed = goals._route_project(Event(), key)
            assert routed["code_route"] == "explicit"
            run = app.registry.tools["delegate_to_coder"].fn
            args = (
                "Implement addition",
                ["addition.py"],
                ["test_add.py", "architecture.md"],
            )
            with pytest.raises(ValueError):
                run(*args)
            for stage in ("brief", "architecture"):
                assert stage in goals.goal_project_stage(
                    str(root), stage, stage + ".md", stage
                )
            result = run(*args)
            assert result["changed"] == ["addition.py"]
            assert "implementation" in goals.goal_project_stage(
                str(root), "implementation", "addition.py", "Implemented"
            )
            checks = goals.goal_project_check(
                json.dumps(
                    [
                        {
                            "kind": "lint",
                            "argv": ["python", "-m", "py_compile", "addition.py"],
                        },
                        {"kind": "test", "argv": ["python", "test_add.py"]},
                    ]
                )
            )
            assert checks["ok"], checks
            report = goals.goal_project_review()
            assert report["ok"], report
            assert calls == ["code", "review"]
            if wire:
                assert [(role, path, body["model"]) for role, path, body in sent] == [
                    ("code", "/v1/chat/completions", "code-local"),
                    ("chat", "/v1/chat/completions", "chat-local"),
                ]
                assert all(len(body["messages"]) == 2 for _, _, body in sent)
                assert str(tmp_path) not in json.dumps(sent[0])
            assert not goals._quality().missing()
        with closing(App(cfg)) as app:
            goals = app.registry.plugins["goals"].instance
            assert not goals._quality().missing()
            (root / "addition.py").write_text("def add(a,b): return a-b\n")
            assert goals._quality().missing()
    finally:
        reset_turn_id(turn)
        reset_session(session)


def test_party_controller_switch_and_rewrite(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("crew", world="Station", hero="Kit")
        gm.gm_hero("crew", "P2", "Jo", "pilot", 13)
        second = {"party": "crew", "hero": "Jo"}
        web.game_act({**second, "action": "work", "revision": 1})
        assert web.game_state("crew")["coins"] == 12
        assert web.game_state("crew", "Jo")["hero"]["money"] == "3"
        web.game_act({**second, "action": "deposit 2", "revision": 2})
        assert web.game_state("crew", "Jo")["simulation"]["account"] == 2
        assert web.game_state("crew")["simulation"]["account"] == 0
        web.game_act(
            {"party": "crew", "action": "turn_rewrite", "revision": 3, "text": "buy"}
        )
        assert web.game_state("crew", "Jo")["hero"]["money"] == "0"
        assert web.game_state("crew", "Jo")["bag"]["ration"] == 1
        assert web.game_state("crew")["bag"]["ration"] == 3
        with pytest.raises(ValueError):
            web.game_say({**second, "hero": "Unknown", "text": "work", "revision": 4})
        assert web.game_state("crew")["revision"] == 4
        web.game_say({**second, "text": "eat", "revision": 4})
        assert json.loads(gm.gm_story("crew"))["hero"] == "Jo"
        assert web.game_state("crew", "Jo")["bag"]["ration"] == 0
        assert web.game_state("crew")["history"][-1]["actor"] == "Jo"
        assert web.game_state("crew")["name"] == "Kit"
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        assert web.game_state("crew", "Jo")["hp"] == 13
        assert web.game_state("crew")["hp"] == 26
        web.game_act({**second, "action": "turn_undo", "revision": 5})
        assert web.game_state("crew", "Jo")["bag"]["ration"] == 1
        assert web.game_state("crew")["bag"]["ration"] == 3


def test_telegram_incoming_voice_and_photo(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ely.core.scope import current_role, current_scope

    cfg=prepare(tmp_path,monkeypatch,"telegram gm stt")
    with closing(App(cfg)) as app,closing(Conversations(app)) as chat:
        updates,sent,downloads,heard,asked,images=[],[],[],[],[],[]
        def push(idx,who=72,**msg):
            updates.append({"update_id":idx,"message":{"message_id":idx,"from":{"id":who},"chat":{"id":who,"type":"private"},**msg}})
        def call(method,url,headers,data):
            if url.endswith("/getUpdates"):
                return {"ok":True,"result":list(updates)}
            sent.append(data)
            return {"ok": True, "result": {"message_id": 1}}
        channel=Transport(chat,"telegram",{"users":[72]},"fixture",call)
        def download(file_id,dest):
            path=dest/file_id
            downloads.append(path)
            path.write_bytes(b"\xff\xd8\xfftest\xff\xd9" if file_id=="picture" else b"fixture")
            return path
        def transcribe(file):
            heard.append(file.name)
            assert file.exists()
            return "/gm new Surprise" if file.name!="quiet" else ""
        def ask(text):
            asked.append((current_role(),current_scope(),text))
            return SimpleNamespace(text="reply")
        def vision(messages,**kw):
            images.append((current_role(),current_scope(),messages[-1]["content"]))
            return SimpleNamespace(content="picture")
        monkeypatch.setattr(channel.rich.bot,"download",download)
        monkeypatch.setattr(app.registry.services["stt"],"transcribe",transcribe)
        monkeypatch.setattr(app,"agent",lambda **kw:SimpleNamespace(ask=ask,close=lambda:None))
        monkeypatch.setattr(app,"model_for",lambda name:SimpleNamespace(chat=vision))
        push(1,73,voice={"file_id":"foreign"})
        push(2,voice={"file_id":"memo"})
        push(3,video_note={"file_id":"quiet"})
        push(4,audio={"file_id":"huge","file_size":30*1024*1024})
        push(5,photo=[{"file_id":"picture"},{"file_id":"large","file_size":9000000}],caption="/gm list")
        push(6,photo=[{"file_id":"bad"}])
        channel.poll()
        channel.poll()
        assert [x.name for x in downloads]==["memo","quiet","picture","bad"]
        assert heard==["memo","quiet"] and len(sent)==5
        assert all(not x.parent.exists() for x in downloads)
        assert asked==[("guest","telegram:72","/gm new Surprise")]
        assert len(images)==1 and images[0][:2]==("guest","telegram:72")
        assert images[0][2][0]["text"]=="/gm list"
        assert images[0][2][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        monkeypatch.delitem(app.registry.services,"stt")
        updates.clear()
        push(7,voice={"file_id":"skip"})
        channel.poll()
        assert len(downloads)==4 and len(sent)==6 and chat.ui["need_stt"] in str(sent[-1])


def test_installed_round_label_distinguishes_opponent_from_player(
    tmp_path, monkeypatch
):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("hall", "Inn", "Heist", "Jo")
        gm.gm_enemy("hall", "Guard", 20)
        gm.gm_combat("hall", "Guard,Jo")
        st = web.game_state("hall")
        assert st["acting_hero"] == "Jo"
        assert st["combat_label"] == "Раунд 1 · Guard"
        gm.gm_turn("hall")
        assert web.game_state("hall")["combat_label"] == "Раунд 1 · Jo"
        gm.gm_combat_end("hall")
        assert not web.game_state("hall")["combat_label"]
        gm.gm_damage("hall", "Jo", 100)
        fallen = web.game_state("hall")
        assert {"label": "Спасбросок", "text": "death_save"} in fallen["quick_moves"]
        web.game_say(
            {"party": "hall", "text": "death_save", "revision": fallen["revision"]}
        )
        assert len(web.game_state("hall")["rolls"]) == 3
        chat.reply("guest", "/gm new port | Bay | Sail | Ana")
        assert "Раунд 1 · Ana" in chat.reply(
            "guest", "/gm do port encounter Guard|18|10|d4"
        )


def wait_for_web_reply(web, key):
    end = time.monotonic() + 12
    while time.monotonic() < end:
        job = web.chat_job(key)
        if job["state"] != "running":
            assert job["state"] == "done", job.get("error")
            return job
        time.sleep(0.02)
    pytest.fail("Web reply did not finish")


def test_installed_web_chat_keeps_job_private_and_delivers_once(tmp_path, monkeypatch):
    from ely.core import work
    from ely.core.llm import Reply

    cfg = prepare(tmp_path, monkeypatch, "local_web")
    captured = []
    monkeypatch.setattr(LLM, "count", lambda self, text: len(text) // 3)

    def answer(self, messages, tools=None, **kwargs):
        captured.append(
            (work.input_destination(), work.input_metadata(), str(messages))
        )
        return Reply(content="Ready for rehearsal.", finish="stop")

    monkeypatch.setattr(LLM, "chat", answer)
    with closing(App(cfg)) as app:
        web = app.registry.plugins["local_web"].instance
        key = web.chat_send("Check the rehearsal")["job"]
        job = wait_for_web_reply(web, key)
        assert job["text"] == "Ready for rehearsal."
        assert web.chat_job(key)["text"] == job["text"]
        assert len(captured) == 1
        destination, metadata, messages = captured[0]
        assert destination == ("web", key)
        assert metadata == {"work_origin": "web", "recover_work_id": 0}
        assert key not in messages
        assert work.input_destination() == ("", "")
        rows = app.store.db.execute(
            "SELECT content FROM messages WHERE session_id='web-local' AND role='assistant'"
        ).fetchall()
        assert [row[0] for row in rows] == [job["text"]]


def test_recovery_waits_for_the_same_owner_panel_and_blocks_unknown_actions(
    tmp_path, monkeypatch
):
    from modules.agent.goals.recovery import Recovery

    cfg = prepare(tmp_path, monkeypatch, "goals verify local_web telegram")
    plan = {
        "kind": "work",
        "title": "Draft",
        "done_when": "Read",
        "steps": ["Read"],
        "requirements": ["Doc"],
    }
    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        web = app.registry.plugins["local_web"].instance
        origin = web.owner_scope()
        assert origin == "web:local"
        key = goals.work.create("web-local", origin, "Draft", plan, origin="web")["id"]
        token = goals.work.claim(key, "web-local", origin)
        assert token

    with closing(App(cfg)) as app:
        goals = app.registry.plugins["goals"].instance
        web = app.registry.plugins["local_web"].instance
        calls = []

        def queue(text, recover_work_id):
            calls.append(recover_work_id)
            return {"job": "queued", "note": False}

        monkeypatch.setattr(web, "chat_send", queue)
        recovery = Recovery(goals)
        monkeypatch.setattr(web, "role", "guest")
        recovery.tick()
        assert not calls and goals.work.get(key)["work_token"] == token
        monkeypatch.setattr(web, "role", "admin")
        monkeypatch.setattr(web, "_owner_chat", lambda: (None, 72))
        recovery.tick()
        assert not calls and goals.work.get(key)["work_token"] == token
        event = {
            "session": "web-local",
            "scope": "tg:72",
            "role": "admin",
            "work_origin": "web",
        }
        assert goals._work_eligible(event)
        assert not goals._work_eligible(dict(event, scope="tg:73"))
        assert not goals._work_eligible(dict(event, role="guest"))
        assert not goals._work_eligible(dict(event, work_origin="telegram"))
        monkeypatch.setattr(web, "_owner_chat", lambda: (None, None))
        recovery.tick()
        recovery.tick()
        assert calls == [key]
        lease = goals.work.claim(key, "web-local", origin)
        assert lease and lease != token
        goals.work.pending(key, lease, "write_file")
        recovery = Recovery(goals)
        recovery.tick()
        recovery.tick()
        assert calls == [key] and goals.work.get(key)["status"] == "blocked"
        assert (
            len(
                [
                    r
                    for r in app.store.transcript("web-local")
                    if "write_file" in r["content"]
                ]
            )
            == 1
        )


def test_scheduled_messages_stay_in_their_chat(tmp_path, monkeypatch):
    from datetime import datetime

    cfg = prepare(tmp_path, monkeypatch, "daily briefing telegram")
    cfg.telegram.enabled = True
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        daily = app.registry.services["daily"]
        briefing = app.registry.services["briefing"]
        calls = []
        now = datetime.now().replace(hour=12, minute=0)
        for scope in ("telegram:72", "telegram:777", "telegram:73:room", "default"):
            app.store.daily_add(scope, "reminder", scope, now.timestamp())
        monkeypatch.setattr(tg.bot, "send", lambda *a, **kw: None)
        daily.tick(now)
        assert len(app.store.daily_due(now.timestamp())) == 4

        def send(chat_id, text, **options):
            calls.append((chat_id, text))
            return {"message_id": 100}

        monkeypatch.setattr(tg.bot, "send", send)
        daily.tick(now)
        daily.tick(now)
        assert calls == [(72, "Напоминание: telegram:72")]
        assert len(app.store.daily_due(now.timestamp())) == 3
        app.store.briefing_set("73", enabled=1)
        app.store.briefing_set("72", enabled=0)
        for key in ("72", "73", "777"):
            app.store.briefing_enqueue(key, "Morning " + key, now.timestamp())
        briefing._deliver(now)
        briefing._deliver(now)
        assert calls[1:] == [(73, "Morning 73")]
        assert not app.store.briefing_pending("73")
        assert not app.store.briefing_pending("72")


def test_local_reminder_waits_for_display(tmp_path, monkeypatch):
    from ely import web

    cfg = prepare(tmp_path, monkeypatch, "daily")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        daily = app.registry.services["daily"]
        local = app.store.daily_add("default", "question", "Check the mix?", 1)
        other = app.store.daily_add("telegram:72", "question", "Remote?", 1)
        daily.tick()
        assert len(app.store.daily_due(time.time())) == 2
        with web.server(chat, 0) as server:
            worker = threading.Thread(target=server.serve_forever)
            worker.start()
            base, token = server.entry.split("#")

            def poll(ids, secret=token):
                request = urllib.request.Request(
                    base + "reminders",
                    data=json.dumps({"ack": ids}).encode(),
                    headers={"X-Session": secret, "Content-Type": "application/json"},
                )
                with urllib.request.urlopen(request, timeout=4) as res:
                    return json.load(res)["reply"]

            try:
                with pytest.raises(urllib.error.HTTPError) as err:
                    poll([local], "invalid")
                assert err.value.code == 403
                expected = [{"id": local, "text": "Check the mix?"}]
                assert poll([]) == poll([other]) == expected
                assert poll([local]) == []
                assert [i["id"] for i in app.store.daily_due(time.time())] == [other]
            finally:
                server.shutdown()
                worker.join(4)


def test_spoken_combat_uses_only_current_targets(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        gm.gm_create("arena", "Inn", "Heist", "Jo")
        gm.gm_enemy("arena", "Страж", 50, damage="d2")
        gm.gm_enemy("arena", "Стражник", 50, damage="d2")
        gm.gm_combat("arena", "Jo,Страж,Стражник")
        before = web.game_state("arena")
        rev = before["revision"]
        monkeypatch.setattr(app.llm, "chat_json", lambda *a, **kw: pytest.fail("manual mode"))
        for text in ("Атакую", "Не атакую стража", "Атакую Jo", "Отступаю и атакую"):
            with pytest.raises(ValueError, match="illegal"):
                web.game_say({"party": "arena", "revision": rev, "text": text})
        result = web.game_say({"party": "arena", "revision": rev, "text": "Атакую стража!"})
        last = result["history"][-1]
        assert last["action"] == "Атакую стража!" and last["resolved"] == "attack Страж"
        assert result["whose_turn"] == "Страж" and result["revision"] == rev + 1
        assert result["enemies"]["Стражник"]["hp"] == 50
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        web = app.registry.plugins["local_web"].instance
        monkeypatch.setattr(app.llm, "chat_json", lambda *a, **kw: pytest.fail("manual mode"))
        assert web.game_state("arena")["whose_turn"] == "Страж"
        for text, who in [("Ход противника", "Стражник"), ("Enemy turn", "Jo"), ("撤退する", "")]:
            rev += 1
            result = web.game_say({"party": "arena", "revision": rev, "text": text})
            assert result["whose_turn"] == who


def test_narrated_encounter_checks_spells_and_revision(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        gm.gm_create("hall", "Magic", "Heist", "Iris")
        gm.gm_act("hall", "learn Spark|2|Fire", 0)
        gm.gm_enemy("hall", "Guard", 50)
        gm.gm_enemy("hall", "Guardian", 50)
        gm.gm_combat("hall", "Iris,Guard,Guardian")
        gm.gm_mode("hall", "narrated")
        state = json.loads(gm.gm_state("hall"))
        rev = state["revision"]
        plans = iter(["other|Guard", "spark|Guardian", "spark|Iris", "spark|Guard"])

        def model(messages, schema, **opts):
            data = json.loads(messages[1]["content"])
            if "verb" in schema["properties"]:
                assert data["actor"] == "Iris" and data["targets"] == ["Guard", "Guardian"]
                assert data["spells"] == ["spark"]
                return {"verb": "cast", "argument": next(plans)}
            assert "cast spark|Guard" in str(data)
            return {"narration": "A spark crosses the hall."}

        monkeypatch.setattr(app.llm, "chat_json", model)
        for _ in range(3):
            result = json.loads(gm.play("hall", "I aim Spark at Guard", rev))
            assert result["error"] == "illegal"
            assert json.loads(gm.gm_state("hall"))["revision"] == rev
        got = json.loads(gm.play("hall", "I aim Spark at Guard", rev))
        assert got["last_cast"]["paid"] == 2 and got["last_cast"]["known"]
        assert got["narration"] == "A spark crosses the hall."
        assert json.loads(gm.play("hall", "I aim Spark at Guard", rev))["error"] == "stale"


def test_system_notices_require_an_opted_in_owner(tmp_path, monkeypatch):
    from ely.kernel.notify import deliver

    cfg = prepare(tmp_path, monkeypatch, "watchdog scheduler telegram")
    cfg.telegram.enabled = True
    cfg.telegram.admin_chats = ["73"]
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        watch = app.registry.services["watchdog"]
        calls = []

        def send(chat, text, **options):
            calls.append((chat, text))
            return {"message_id": 1}

        monkeypatch.setattr(tg.bot, "send", send)
        watch._notify("first")
        assert not calls
        tg.notifications = True
        watch._notify("second")
        assert calls == [(73, "second")]
        assert deliver(app, "private", chat_id=72) == []
        assert deliver(app, "scheduled", chat_id=73) == ["telegram"]
        assert calls == [(73, "second"), (73, "scheduled")]


def test_mini_group_setup_and_order(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram miniapp")
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        auth = {"user": {"id": 72}}
        panel.telegram_g_start(auth, {"party": "bay", "world": "Magic", "hero": "Iris"})

        def scene(who=""):
            return panel.telegram_game(auth, "bay", who)

        def apply(action, **args):
            return panel.telegram_game_action(
                auth,
                {"party": "bay", "action": action, "revision": scene()["revision"]}
                | args,
            )

        apply("wait", minutes=360)
        apply("hero_add", name="Kai", player="B", role="Scout", hp=13, strong="ум")
        assert scene("Kai")["hero"]["hp_max"] == 13
        assert scene()["party_mode"] == "компания"
        assert "error" in panel.telegram_game({"user": {"id": 73}}, "bay")
        before = scene()["revision"]
        for bad in (
            {"name": "Kai"},
            {"name": "Jo", "hp": True},
            {"name": "Jo", "revision": 0},
        ):
            with pytest.raises(ValueError):
                apply("hero_add", **bad)
        assert scene()["revision"] == before
        apply("enemy_add", name="Guard", hp=40, defence=10, damage="d2")
        apply("enemy_add", name="Lookout", hp=18)
        with pytest.raises(ValueError):
            apply("combat_start", order=["Kai", "Kai", "Guard"])
        apply("combat_start", order=["Kai", "Guard", "Iris"])
        assert scene()["whose_turn"] == "Kai"
        assert scene("Iris")["actions"] == []
        with pytest.raises(ValueError, match="turn"):
            apply("use", hero="Iris", item="ration")
        with pytest.raises(ValueError):
            apply("turn_pass", hero="Iris")
        with pytest.raises(ValueError):
            apply("hero_add", name="Late")
        apply("say", hero="Kai", text="I attack Guard")
        assert scene()["whose_turn"] == "Guard"
        assert scene()["history"][-1]["actor"] == "Kai"
        apply("counter")
        assert scene()["whose_turn"] == "Iris"
        apply("use", hero="Iris", item="ration")
        assert scene()["whose_turn"] == "Iris"
        apply("turn_pass")
        assert scene()["whose_turn"] == "Kai" and scene()["round_no"] == 2
        apply("turn_undo")
        assert scene()["whose_turn"] == "Iris" and scene()["round_no"] == 1
        apply("combat_stop")
        assert not scene()["combat"]
        apply("encounter Rover|50|10|d2", hero="Kai")
        assert scene()["turn_order"] == ["Kai", "Iris", "Rover"]
        assert scene()["enemies"]["Lookout"]["hp"] == 18


def test_chat_directs_named_party_members(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:

        def say(text):
            return chat.reply("default", "/gm " + text, local=True)

        say("new bay | Magic | Find the gate | Iris")
        assert "Kai Sun" in say("hero bay Kai Sun | Scout | 12 | B")
        assert "Kai Sun" in say("as bay Kai Sun | learn Moon|3")
        assert "MP 7/10" in say("as bay Kai Sun | cast moon")
        assert "MP 10/10" in say("bay")
        say("foe bay Guard | 50 | 11 | d2")
        assert "Раунд 1 · Kai Sun" in say("order bay Kai Sun,Guard,Iris")
        assert say("as bay Iris | attack Guard") == chat.labels["game"]["illegal"]
        assert "Раунд 1 · Guard" in say("play bay I attack Guard")
        assert "Раунд 1 · Iris" in say("next bay")
        assert "Раунд" not in say("endfight bay")
        assert say("as bay Nobody | work") == chat.labels["game"]["invalid"]


def test_telegram_roster_survives_restart_and_binds_moves(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm telegram")
    sent = []

    def call(method, url, headers, data):
        sent.append(data)
        return {"ok": True, "result": {"message_id": 1}}

    def buttons():
        return {
            b["text"]: b["callback_data"]
            for row in sent[-1]["reply_markup"]["inline_keyboard"]
            for b in row
        }

    def click(event, code, user="72"):
        channel.deliver(event, user, user, "/gm", callback=code)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        channel.deliver(1, "72", "72", "/gm new bay | Magic | Escape | Iris")
        channel.deliver(2, "72", "72", "/gm hero bay Kai Sun | Scout | 12")
        channel.deliver(3, "72", "72", "/gm bay")
        roster = buttons()["Герои"]
        click(4, roster)
        select = buttons()["Kai Sun · 12 HP"]
        click(5, select, "73")
        assert chat.labels["game"]["stale"] in str(sent[-1])
        click(6, select)
        assert "Kai Sun" in str(sent[-1])
        work = buttons()["Работать"]
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        click(7, work)
        assert "Kai Sun" in str(sent[-1])
        inventory = buttons()["Рюкзак"]
        click(8, inventory)
        assert "Kai Sun" in str(sent[-1])
        click(9, work)
        assert chat.labels["game"]["stale"] in str(sent[-1])
        key = set_scope("telegram:72")
        try:
            state = json.loads(app.registry.plugins["gm"].instance.gm_state("bay"))
            assert state["history"][-1]["actor"] == "Kai Sun"
            assert state["revision"] == 2 and state["heroes"]["Kai Sun"]["coins"] > 0
        finally:
            reset_scope(key)
        click(10, select)
        assert chat.labels["game"]["stale"] in str(sent[-1])
        channel.deliver(11, "72", "72", "/gm order bay Kai Sun,Iris")
        turn = buttons()["Передать ход"]
        click(12, buttons()["Герои"])
        click(13, buttons()["Iris · 26 HP"])
        assert "Передать ход" not in buttons()
        click(14, turn)
        assert "Раунд 1 · Iris" in str(sent[-1])
        click(15, turn)
        assert chat.labels["game"]["stale"] in str(sent[-1])
        for i in range(7):
            channel.deliver(
                16 + i,
                "73",
                "73",
                "/gm"
                + (" new port | Sky | Run | Dee" if not i else f" hero port Jay{i}"),
            )
        channel.deliver(23, "73", "73", "/gm hero port Jen")
        channel.deliver(24, "73", "73", "/gm hero port Cam")
        click(25, buttons()["Герои"], "73")
        click(26, buttons()["Далее"], "73")
        assert "Cam · 10 HP" in buttons()
        click(27, buttons()["Назад"], "73")
        assert "Jay1 · 10 HP" in buttons()


def test_owner_resumes_telegram_game_on_desktop(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm telegram local_web miniapp")
    cfg.telegram.admin_chats = ["72", "73"]
    owner, other = ({"user": {"id": n}} for n in (72, 73))
    sent = []
    with (
        closing(App(cfg)) as app,
        backend(app) as env,
        closing(Conversations(app)) as chat,
    ):
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}

        def panel(path, body=None):
            return query(base, "/api/game/" + path, headers, body)

        web = app.registry.plugins["local_web"].instance
        tg = app.registry.plugins["telegram"].instance
        monkeypatch.setattr(tg.bot, "send", lambda *args: sent.append(args))
        for scope, world in [
            ("telegram:72", "Pier"),
            ("telegram:73", "Private"),
            ("default", "Home"),
        ]:
            assert world in chat.reply(
                scope,
                f"/gm new bay | {world} | Patrol | Rin | Noir",
                local=scope == "default",
            )
        directory = panel("parties")
        assert len(directory["parties"]) == 2 and "Private" not in str(directory)
        assert directory["chats"] == ["Local", "Telegram"]
        linked = next(row for row in directory["parties"] if row["key"] != "bay")
        key = linked["key"]
        assert "Telegram" in linked["title"] and "Pier" in linked["title"]
        assert panel("state?party=" + key)["party"] == key
        move = {"party": key, "revision": 0, "text": "work"}
        assert panel("say", move)["revision"] == 1
        assert "work" in str(panel("history?party=" + key)["messages"])
        assert web.telegram_g_state(owner, {"party": "bay"})["revision"] == 1
        assert web.telegram_g_state(other, {"party": "bay"})["revision"] == 0
        assert panel("state?party=bay")["revision"] == 0
        assert sent == []
        with pytest.raises(urllib.error.HTTPError):
            panel("say", move)
        with pytest.raises(urllib.error.HTTPError):
            panel("act", {"party": key, "action": "work"})
        assert web.telegram_g_state(other, {"party": key}).get("error")
        assert len(web.telegram_g_parties(owner, {})["parties"]) == 1
        db = web._gm().db
        where = "WHERE scope='telegram:72' AND campaign='bay'"
        saved = db.execute("SELECT world FROM gm_campaign " + where).fetchone()[0]
        with db.transaction():
            db.execute("UPDATE gm_campaign SET world='{' " + where)
        denied = {p["key"]: p for p in panel("parties")["parties"]}
        assert set(denied) == {key, "bay"}
        assert denied[key]["unavailable"] is True and "unavailable" not in denied["bay"]
        assert denied[key]["title"] == "Telegram · bay"
        assert web.telegram_g_parties(owner, {})["parties"][0]["unavailable"] is True
        assert "unavailable" not in web.telegram_g_parties(other, {})["parties"][0]
        with db.transaction():
            db.execute("UPDATE gm_campaign SET world=? " + where, (saved,))
        restored = {p["key"]: p for p in panel("parties")["parties"]}
        assert "unavailable" not in restored[key]

        panel("act", {"party": key, "revision": 1, "action": "mirror", "on": True})
        panel("say", dict(move, revision=2))
        assert len(sent) == 1 and sent[0][0] == 72
        web.telegram_g_say(owner, dict(move, party="bay", revision=3))
        assert len(sent) == 1
        with pytest.raises(urllib.error.HTTPError):
            query(
                base,
                "/api/gm/start",
                headers,
                {"scope": "telegram:73", "world": "Oops"},
            )
        created = query(
            base,
            "/api/gm/start",
            headers,
            {"scope": "Telegram", "campaign": "night", "world": "Stars", "hero": "Lin"},
        )
        assert panel("state?party=" + created["party"])["world"] == "Stars"
        assert "Stars" in chat.reply("telegram:72", "/gm list")
        assert "Stars" not in chat.reply("telegram:73", "/gm list")
        cfg.telegram.allowed_chats = ["73"]
        assert [row["key"] for row in panel("parties")["parties"]] == ["bay"]
        with pytest.raises(urllib.error.HTTPError):
            panel("state?party=" + key)
        cfg.telegram.allowed_chats = ["72", "73"]
        cfg.telegram.admin_chats.reverse()
        with pytest.raises(urllib.error.HTTPError):
            panel("act", {"party": key, "action": "work", "revision": 0})
        assert web.telegram_g_state(other, {"party": "bay"})["revision"] == 0
        cfg.telegram.admin_chats.reverse()
    with closing(App(cfg)) as app, backend(app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        assert panel("state?party=" + key)["revision"] == 4
        panel("act", {"party": key, "revision": 4, "action": "turn_undo"})
        assert panel("state?party=" + key)["revision"] == 5
        assert panel("state?party=bay")["revision"] == 0


def test_desktop_campaign_form_drives_the_first_scene(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web")
    with closing(App(cfg)) as app, backend(app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        gm = app.registry.plugins["gm"].instance

        def start(key, **options):
            data = {
                "campaign": key,
                "world": "Port",
                "hero": "Рэй",
                "story": "Find a ship",
                "people": "town",
                "themes": ["mystery", "trade", "trade"],
                "style": "novel",
                "conduct": ["short_reply", "fast_cut", "dialogue_heavy"],
                "facts": ["The ferry left", "The ferry left"],
                **options,
            }
            return query(base, "/api/gm/start", headers, data)

        assert start("bay")["revision"] == 0
        start("signal", freeplay=False, objective="Light the lamp")
        sight = query(base, "/api/game/state?party=signal", headers)
        assert "Light the lamp" in sight["story_line"]
        assert sight["map_free"] and not sight["freeplay"]
        assert sight["edit"]["story_labels"]["finish"]
        assert start("closed", map_free=False)["freeplay"]
        first = json.loads(gm.gm_story("bay"))
        assert len(first["npcs"]) == 6 and "Рэй" not in first["npcs"]
        assert first["facts"] == ["The ferry left"]
        assert first["direction"]["themes"] == ["Детектив", "Торговля"]
        directory = query(base, "/api/game/parties", headers)
        themes = [
            item["key"] for group in directory["themes"] for item in group["items"]
        ]
        assert len(set(themes)) == len(themes) and {"trade", "mystery"} <= set(themes)
        state = query(base, "/api/game/state?party=bay", headers)
        active = set(state["directions"])
        assert {"short_reply", "fast_cut", "dialogue_heavy", "five_senses"} <= active
        assert not {"long_reply", "slow_scene"} & active
        assert len(first["direction"]["style"]) == len(active)
        assert len(start("few", people="few")["npcs"]) == 3
        assert not start("none", people="none")["npcs"]
        for n, text in enumerate(
            (
                "Пустой корабль, я одна на борту",
                "Только три человека",
                "Last survivor on an empty station",
                "唯一的幸存者",
                "最後の生存者",
            )
        ):
            assert not start(f"alone{n}", story=text)["npcs"]
        for invalid in (
            {"freeplay": 0},
            {"map_free": "yes"},
            {"objective": "Incompatible with free play"},
            {"freeplay": False, "objective": 17},
            {"themes": ["missing"]},
            {"people": "unknown"},
            {"themes": "trade"},
            {"conduct": ["unknown"]},
            {"facts": [""]},
            {"facts": ["x" * 241]},
            {"facts": [{}]},
        ):
            with pytest.raises(urllib.error.HTTPError) as err:
                start("bad", **invalid)
            assert err.value.code == 400
            assert json.loads(gm.gm_state("bad")).get("error")
        query(
            base,
            "/api/game/act",
            headers,
            {"party": "bay", "action": "conduct_reset", "revision": 0},
        )
    with closing(App(cfg)) as app:
        gm = app.registry.plugins["gm"].instance
        scene = json.loads(gm.gm_story("bay"))
        assert (
            not scene["direction"]["style"]
            and not scene.get("style")
            and not scene.get("conduct")
        )
        assert scene["npcs"] == first["npcs"] and scene["facts"] == first["facts"]


def test_cast_generation_is_explicit_scoped_and_atomic(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm local_web telegram")
    with closing(App(cfg)) as app, backend(app):
        web = app.registry.channels["local_web"]
        gm = app.registry.plugins["gm"].instance
        auth = {"user": {"id": 72}}
        requests = []
        people = ["Aki", "Nora", "Sam"]

        def propose(messages, schema, **opts):
            requests.append(json.loads(messages[-1]["content"]))
            assert opts["preset"] == "game"
            return {
                f"{field}_{i}": value
                for i, who in enumerate(people, 1)
                for field, value in {
                    "name": who,
                    "role": "Pilot",
                    "motive": "Get home",
                    "bond": "Friend",
                    "voice": "Formal",
                }.items()
            }

        monkeypatch.setattr(gm.ctx.llm, "chat_json", propose)
        data = {
            "hero": "June",
            "world": "Ship",
            "people": "few",
            "themes": ["trade"],
            "facts": ["The ferry is late"],
            "story": "Get to the harbour",
        }
        web.gm_start({"world": "Other world", "facts": ["Private"]})
        assert len(web.telegram_g_start(auth, data)["npcs"]) == 3
        generated = dict(data, model_cast=True, campaign="fleet")
        assert not web.telegram_g_start(
            auth, dict(generated, campaign="silent", people="none")
        )["npcs"]
        assert not requests
        cast = web.telegram_g_start(auth, generated)["npcs"]
        assert list(cast) == people and all(
            v["location"] == "Ship" for v in cast.values()
        )
        assert cast["Aki"]["bond"] == "Friend" and cast["Nora"]["voice"] == "Formal"
        assert "Private" not in str(requests) and "The ferry is late" in str(requests)
        with pytest.raises(ValueError):
            web.telegram_g_start(auth, generated)
        assert len(requests) == 1
        assert "fleet" not in str(web.game_parties())
        for bad in ("June", "Nora", "A|B"):
            people[0] = bad
            with pytest.raises(ValueError):
                web.telegram_g_start(auth, dict(generated, campaign="bad"))
            assert "error" in web.telegram_g_state(auth, {"party": "bad"})
        monkeypatch.setattr(gm.ctx.llm, "chat_json", lambda *a, **kw: None)
        with pytest.raises(ValueError):
            web.telegram_g_start(auth, dict(generated, campaign="bad"))
        assert "error" in web.telegram_g_state(auth, {"party": "bad"})
        assert web.telegram_g_state(auth, {"party": "fleet"})["revision"] == 0


@pytest.mark.parametrize("lang,rich", [("ru", False), ("ru", True), ("en", True), ("ja", True), ("zh", True)])
def test_telegram_sheet_replies_and_buttons_survive_restart(tmp_path, monkeypatch, lang, rich):
    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    cfg.locale = lang
    sent, updates, menus = [], [], []
    monkeypatch.setattr(LLM, "chat", lambda *a, **k: pytest.fail("unexpected LLM request"))
    labels = pack(lang)["game"]

    def call(method, url, headers, data):
        op = url.split("/")[-1]
        if op == "setMyCommands":
            menus.append(data)
            return {"ok": True}
        if op == "getUpdates":
            return {"ok": True, "result": updates}
        if op == "sendRichMessage" and rich:
            sent.append({**data, "text": data["rich_message"]["markdown"]})
            return {"ok": True, "result": {"message_id": len(sent)}}
        if op == "sendRichMessage":
            raise OSError("HTTP 400")
        if op == "sendMessage":
            sent.append(data)
            return {"ok": True, "result": {"message_id": len(sent)}}
        return {"ok": True}

    def update(event, *, text="", reply_to=0, button="", user=72):
        msg = {"chat": {"id": user, "type": "private"}, "message_id": 200 + event}
        if button:
            data = {"callback_query": {"id": str(event), "data": button,
                                       "from": {"id": user}, "message": msg}}
        else:
            data = {"message": {**msg, "from": {"id": user}, "text": text,
                                "reply_to_message": {"message_id": reply_to, "from": {"is_bot": True}}}}
        updates[:] = [{"update_id": event, **data}]
        channel.poll()
        return sent[-1]["text"]

    def buttons():
        return {button["text"]: button["callback_data"]
                for row in sent[-1]["reply_markup"]["inline_keyboard"] for button in row}

    def transport(chat):
        return Transport(chat, "telegram", {"users": [72,73]}, "fixture", call)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = transport(chat)
        channel._register_shortcuts()
        assert menus[0]["scope"] == {"type": "all_private_chats"}
        assert [c["command"] for c in menus[0]["commands"]] == ["menu", "game"]
        update(1, text="/start")
        update(2, button=buttons()[labels["btn_game"]])
        create = buttons()[labels["btn_new_party"]]
        assert labels["sheet_reply"] in update(3, button=create)
        assert "1/5" in update(4, text="Паром", reply_to=len(sent))
        assert "Паром" in sent[-1]["text"]
        first = len(sent)
        update(5, text="/menu")
        update(6, button=buttons()[labels["btn_game"]])
        resume = next(b for t, b in buttons().items() if "Паром" in t)
        assert "1/5" in update(7, button=resume)
        assert "2/5" in update(8, text="Мира", reply_to=len(sent))
        role_prompt = len(sent)
        assert labels["stale"] in update(9, text="Повтор", reply_to=first)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = transport(chat)
        assert "3/5" in update(10, text="Пилот", reply_to=role_prompt)
        trait = buttons()[labels["sheet_traits"][0]]
        assert labels["stale"] in update(11, button=trait, user=73)
        assert "4/5" in update(12, button=trait)
        assert labels["sheet_traits"][0] not in buttons()
        weak = buttons()[labels["sheet_traits"][1]]
        assert labels["stale"] in update(13, button=trait)
        assert "5/5" in update(14, button=weak)
        assert "Мира" in update(15, text="Ищет пропавший маяк", reply_to=len(sent))
        save = buttons()[labels["sheet_save"]]
        assert labels["sheet_added"] in update(16, button=save)
        assert labels["stale"] in update(17, button=save)
        assert labels["stale"] in update(18, button=resume)
        update(19, text="/menu")
        update(20, button=buttons()[labels["btn_game"]])
        update(21, button=next(b for t, b in buttons().items() if "Мира (1)" in t))
        update(22, button=buttons()[labels["btn_ask"]])
        from ely.core.llm import Reply

        monkeypatch.setattr(LLM, "chat", lambda *a, **k: Reply(content="В гавани спокойно." if lang == "ru" else "The harbour is quiet.", finish="stop"))
        assert ("В гавани спокойно" if lang == "ru" else "The harbour is quiet") in update(23, text="Что за окном?", reply_to=len(sent))
        assert labels["btn_refresh"] in buttons()
        update(24, text="/menu", user=73)
        update(25, button=buttons()[labels["btn_game"]], user=73)
        assert "Мира" not in sent[-1]["text"]
        update(26, text="/game")
        update(27, button=buttons()[labels["btn_salt"]])
        update(28, button=buttons()[labels["role_scout"]])
        assert "Iris" in update(29, text="Iris", reply_to=len(sent))
        update(30, button=buttons()[labels["btn_talk"]])
        assert labels["btn_parties"] in buttons()
        update(31, text="/game")
        update(32, button=next(b for t, b in buttons().items() if "Мира (1)" in t))
        update(33, button=buttons()[labels["btn_roster"]])
        add_hero = buttons()[labels["btn_add_hero"]]
        assert "Паром" in update(34, button=add_hero)
        update(35, button=buttons()[labels["sheet_cancel"]])
        update(36, button=buttons()[labels["btn_parties"]])
        update(37, button=next(b for t, b in buttons().items() if "Мира (1)" in t))
        update(38, button=buttons()[labels["btn_look"]])
        assert labels["stale"] in update(39, button=add_hero)
        assert all("/gm" not in msg["text"] for msg in sent)


def test_telegram_table_confirm_after_restart(tmp_path, monkeypatch):
    from ely.core.llm import Reply, ToolCall

    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    sent, requests = [], []
    labels = pack("ru")["game"]

    def model(self, frames, tools=None, **kwargs):
        requests.append(tools)
        return Reply(tool_calls=[ToolCall("test", "gm_item", {"what": "Компас", "who": "Яна"})])

    def api(method, url, headers, data):
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("sendMessage"):
            sent.append(data)
            return {"ok": True, "result": {"message_id": len(sent)}}
        return {"ok": True}

    monkeypatch.setattr(LLM, "chat", model)
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        channel.deliver(1, "72", "72", "/gm new ship | Лодка | Найти берег | Яна")
        channel.deliver(2, "72", "72", "/gm table ship Выдай Яне компас")
        assert "Компас" in sent[-1]["text"]
        buttons = {button["text"]: button["callback_data"]
                   for row in sent[-1]["reply_markup"]["inline_keyboard"] for button in row}
        assert set(buttons) == {labels["table_apply"], labels["table_discard"]}
        apply = buttons[labels["table_apply"]]
        assert len(apply.encode()) <= 64
        assert "Яна (0)" in chat.reply("telegram:72", "/gm list")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        channel.deliver(3, "73", "73", "/gm", callback=apply)
        assert labels["stale"] in sent[-1]["text"]
        channel.deliver(4, "72", "72", "/gm", callback=apply)
        assert "Компас" in sent[-1]["text"]
        channel.deliver(5, "72", "72", "/gm", callback=apply)
        assert labels["stale"] in sent[-1]["text"]
        assert "Яна (1)" in chat.reply("telegram:72", "/gm list")
    assert len(requests) == 1 and len(requests[0]) == 42


def test_telegram_mail_first_contact_and_bound_reply(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    sent, updates = [], []
    monkeypatch.setattr(LLM, "chat", lambda *a, **kw: pytest.fail("unexpected model call"))
    labels = pack("ru")["game"]

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": updates}
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("sendMessage"):
            sent.append(data)
            return {"ok": True, "result": {"message_id": len(sent)}}
        return {"ok": True}

    def buttons():
        return {button["text"]: button["callback_data"]
                for row in sent[-1]["reply_markup"]["inline_keyboard"] for button in row}

    def reply(event, text):
        updates[:] = [{"update_id": event, "message": {
            "chat": {"id": 72, "type": "private"}, "from": {"id": 72},
            "message_id": event + 100, "text": text,
            "reply_to_message": {"message_id": parent, "from": {"is_bot": True}},
        }}]
        channel.poll()
        return sent[-1]["text"]

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        for event, cmd in enumerate(["new bay | Порт | Маяк | Яна", "do bay meet Кай|Маяк",
                                     "hero bay Мира | Пилот", "as bay Мира"], 1):
            channel.deliver(event, "72", "72", "/gm " + cmd)
        channel.deliver(5, "72", "72", "/gm", callback=buttons()[labels["btn_mail"]])
        contact = next(token for title, token in buttons().items() if "Кай" in title)
        channel.deliver(6, "73", "73", "/gm", callback=contact)
        assert labels["stale"] in sent[-1]["text"]
        channel.deliver(7, "72", "72", "/gm", callback=contact)
        assert labels["sheet_reply"] in sent[-1]["text"] and "Кай" in sent[-1]["text"]
        parent = len(sent)

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
        assert "Где ты?" in reply(8, "Где ты?")
        assert labels["stale"] in reply(9, "Второе сообщение")
        assert "Где ты?" not in chat.reply("telegram:72", "/gm mail bay Яна")
        assert "Где ты?" in chat.reply("telegram:72", "/gm mail bay Мира")
        assert "Второе сообщение" not in chat.reply("telegram:72", "/gm mail bay Мира")
        channel.deliver(10, "72", "72", "/gm", callback=contact)
        assert labels["stale"] in sent[-1]["text"]


@pytest.mark.parametrize("lang", ["ru", "en", "ja", "zh"])
def test_play_at_table_until_exit(tmp_path, monkeypatch, lang):
    from ely.core.llm import Reply

    cfg = prepare(tmp_path, monkeypatch, "telegram gm")
    cfg.locale = lang
    labels = pack(lang)["game"]
    sent = []

    def api(method, url, headers, data):
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("sendMessage"):
            sent.append(data)
            return {"ok": True, "result": {"message_id": len(sent)}}
        return {"ok": True}

    def deliver(event, body="/game", click=None, user="72"):
        channel.deliver(event, user, user, body, callback=click)
        return sent[-1]["text"]

    def button(label):
        return next(
            b["callback_data"]
            for row in sent[-1]["reply_markup"]["inline_keyboard"]
            for b in row if b["text"] == label
        )

    monkeypatch.setattr(LLM, "chat", lambda *a, **k: Reply(content="Это чат." if lang == "ru" else "Regular chat.", finish="stop"))
    monkeypatch.setattr(LLM, "count", lambda self, text: len(text) // 3)
    settings = {"users": [72, 73]}
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", settings, "fixture", api)
        deliver(1, "/gm new bay | Port | Find a key | Iris")
        sit = button(labels["btn_sit"])
        assert labels["stale"] in deliver(2, click=sit, user="73")
        assert labels["seated"] in deliver(3, click=sit)
        assert button(labels["btn_leave"])
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        channel = Transport(chat, "telegram", settings, "fixture", api)
        gm = app.registry.plugins["gm"].instance
        monkeypatch.setattr(gm.ctx.llm, "chat_json", lambda *a, **kw: {"verb": "look", "argument": "-"})
        assert "Iris" in deliver(4, "Посмотрю на пристань")
        assert "telegram:72" not in chat.agents
        count = len(sent)
        deliver(4, "Посмотрю на пристань")
        assert count == len(sent)
        assert "Iris" in deliver(5, "wait 15 min")
        deliver(6, "/menu")
        leave = button(labels["btn_leave"])
        assert labels["stale"] in deliver(7, click=leave, user="73")
        assert labels["left_table"] in deliver(8, click=leave)
        assert labels["stale"] in deliver(9, click=sit)
        assert ("Это чат." if lang == "ru" else "Regular chat.") in deliver(10, "What now?")
        assert "telegram:72" in chat.agents
        assert gm.db.execute("SELECT revision FROM gm_campaign").fetchone()[0] == 2


@pytest.mark.skipif(
    not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="FFmpeg"
)
def test_video_shared_timeline(tmp_path, monkeypatch):
    import subprocess
    from pathlib import Path

    cfg = prepare(tmp_path, monkeypatch, "local_web video")
    with closing(App(cfg)) as app, backend(app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        video = app.registry.plugins["video"].instance
        web = app.registry.plugins["local_web"].instance

        def panel(action, **kwargs):
            return query(base, "/api/video", headers, {"action": action, **kwargs})

        def media(spec, name):
            path = video.inbox / name
            subprocess.run(
                ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", spec, str(path)],
                check=True,
            )
            return path

        movie = media("color=c=blue:s=160x120:d=2", "bridge.mp4")
        voice = media("sine=f=630:d=0.5", "line.wav")
        first = panel("state")["id"]
        assert web._video_studio is video.studio
        video.video_edit("import", movie.name)
        after = panel("state")
        assert len(after["clips"]) == 1 and after["id"] == first
        panel("split", index=0, at=1)
        assert len(json.loads(video.video_edit("state"))["clips"]) == 2
        attached = video.import_asset(web, lambda: voice)
        assert attached == {"project": first, "clips": 3}
        panel("move", index=2, time=0.25)
        assert video.studio.p["clips"][2]["offset"] == 0.25
        assert json.loads(video.video_edit("state"))["clips"][2]["kind"] == "audio"
        preview = Path(video.video_edit("preview"))
        streams = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(preview)]
            )
        )["streams"]
        assert {s["codec_type"] for s in streams} == {"video", "audio"}
        assert abs(float(streams[0]["duration"]) - 2) < 0.05
        video.video_edit("duplicate", index=0)
        assert len(panel("state")["clips"]) == 4
        assert len(panel("undo")["clips"]) == 3
        assert len(json.loads(video.video_edit("state"))["clips"]) == 3
        assert len(type(video.studio)(tmp_path).p["clips"]) == 3


def test_owner_combat_handoff_with_stale_sheet_and_namesakes(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "gm telegram local_web miniapp")
    cfg.telegram.admin_chats = ["72", "73"]
    owner, other = ({"user": {"id": n}} for n in (72, 73))

    def session(restart):
        with closing(App(cfg)) as app, backend(app) as env:
            base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
            headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
            web = app.registry.plugins["local_web"].instance

            def panel(path, body=None):
                return query(base, "/api/game/" + path, headers, body)

            def mobile():
                return web.telegram_game(owner, "bay")

            def play(action, **args):
                return web.telegram_game_action(
                    owner,
                    {"action": action, "revision": mobile()["revision"], "party": "bay", **args},
                )

            if not restart:
                gm = app.registry.plugins["gm"].instance
                for scope in ("default", "telegram:72", "telegram:73"):
                    token = set_scope(scope)
                    try:
                        gm.gm_create("bay", "Harbour", "Find the ferry", "Jo")
                    finally:
                        reset_scope(token)
                play("hero_add", name="Mira", hp=18)

            choices = panel("parties")["parties"]
            assert len(choices) == 2
            key = next(row["key"] for row in choices if row["key"] != "bay")

            def desktop(hero=""):
                return panel(f"state?party={key}&hero={hero}")

            def act(action, **args):
                body = {"party": key, "action": action, "revision": desktop()["revision"]}
                return panel("act", body | args)

            if not restart:
                act("enemy_add", name="Guard", hp="30", damage="d2")
                act("combat_start", order=["Mira", "Guard", "Jo"])
                assert mobile()["whose_turn"] == "Mira"
                old = desktop()["revision"]
                play("turn_pass", hero="Mira")
                with pytest.raises(urllib.error.HTTPError) as stale:
                    act("turn_pass", revision=old, hero="Mira")
                assert 400 <= stale.value.code < 500
                assert desktop()["whose_turn"] == "Guard"
            else:
                assert desktop()["whose_turn"] == "Guard"
                assert desktop()["hero"]["name"] == "Jo"
                assert desktop("Mira")["fight"] == []
                act("counter", hero="Jo")
                assert mobile()["whose_turn"] == "Jo"
                play("turn_pass", hero="Jo")
                assert desktop()["round_no"] == 2
                assert desktop()["whose_turn"] == "Mira"
                act("combat_stop", hero="Mira")
                assert not mobile()["combat"]
            assert panel("state?party=bay")["revision"] == 0
            assert web.telegram_game(other, "bay")["revision"] == 0

    session(restart=False)
    session(restart=True)
