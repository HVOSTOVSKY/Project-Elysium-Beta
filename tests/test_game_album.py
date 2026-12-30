"""Installed game panels and Imagine, with the final model worker replaced."""

import threading
import time
from contextlib import closing
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import current_scope, reset_role, reset_scope, set_role, set_scope


def client(app):
    return app.registry.plugins["local_web"].instance


def act(web, action, **kw):
    revision = web.game_state("port")["revision"]
    return web.game_act({"action": action, "party": "port", "revision": revision, **kw})


def start(app):
    web = client(app)
    web._gm().gm_create("port", "Port", "Find the key", "Jo")
    return web


def wait_for(web, condition):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        state = web.game_state("port", "Kai")
        if condition(state["album"]):
            return state
        time.sleep(0.05)
    pytest.fail(repr(state["album"]))


def test_album_requires_image_studio(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm")
    with closing(App(cfg)) as app:
        web = start(app)
        assert "album" not in web.game_state("port")
        assert act(web, "keyart")["error"] == "offline"
        assert web.game_state("port")["revision"] == 0


def test_frames_follow_turns_and_undo_without_sharing_scopes(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        assert web.game_state("port")["album"]["mode"] == "Выкл."
        assert act(web, "keyart")["result"] == "В паузе"
        assert web.game_state("port")["revision"] == 0
        act(web, "hero_add", name="Kai")
        assert web.game_state("port")["album"]["queue"] == 3
        assert act(web, "keyart", revision=0)["error"] == "stale"
        assert act(web, "portrait", hero="Missing")["error"] == "invalid"
        token = set_role("guest")
        try:
            assert "album" not in web.game_state("port")
            assert act(web, "keyart_draw")["error"] == "denied"
        finally:
            reset_role(token)
        token = set_scope("another")
        try:
            start(app)
            assert "album" not in web.game_state("port")
        finally:
            reset_scope(token)
    cfg.locale = "en"
    with closing(App(cfg)) as app:
        web = client(app)
        album = web.game_state("port")["album"]
        assert album["queue"] == 3 and album["mode"] == "On break"
        act(web, "turn_undo")
        assert web.game_state("port")["album"]["queue"] == 0


def studio_fixture(app, tmp_path, monkeypatch):
    from plugins.imagegen.registry import Entry

    studio = app.registry.plugins["imagegen"].instance
    model = tmp_path / "fixture.safetensors"
    model.touch()
    entry = Entry(
        path=str(model), name=model.name, title="Test", kind="checkpoints", base="SDXL"
    )
    monkeypatch.setattr(studio.registry, "entries", [entry])
    engine = Mock(models_root=tmp_path)
    engine.check.return_value = True
    monkeypatch.setattr(studio, "_engine", lambda: engine)
    monkeypatch.setattr(studio, "_runtime_problem", lambda: "")
    monkeypatch.setattr(studio, "_models_service", lambda: None)
    monkeypatch.setattr(studio, "_passport", Mock())
    monkeypatch.setattr(studio, "_translate", lambda text: text)
    return studio


def test_batch_retry_portrait_cache_and_restart(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    calls = []
    with closing(App(cfg)) as app:
        web = start(app)
        live_chat = Mock(side_effect=ConnectionError("Live chat is disabled in tests"))
        monkeypatch.setattr(app.llm, "chat", live_chat)
        studio = studio_fixture(app, tmp_path, monkeypatch)
        studio.take_frame({"scope": "default", "prompt": "outside game", "seed": 900})
        sent = Mock(wraps=app.bus.emit)
        monkeypatch.setattr(app.bus, "emit", sent)

        def render(req, engine):
            calls.append((current_scope(), req))
            if len(calls) == 2:
                return {"ok": False, "reason": "busy"}
            out = tmp_path / "imagegen" / "out" / f"shot-{len(calls)}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"image fixture")
            return {"ok": True, "path": str(out)}

        monkeypatch.setattr(studio, "_run_worker", render)
        act(web, "keyart")
        act(web, "hero_add", name="Kai")
        assert not calls
        act(web, "keyart_draw")
        first = wait_for(web, lambda a: len(a["frames"]) == 2)
        assert first["album"]["queue"] == 1 and first["album"]["status"]
        assert "portrait" not in first["hero"]
        act(web, "keyart_draw")
        ready = wait_for(web, lambda a: a["queue"] == 0)
        assert ready["hero"]["portrait"] == "/img/shot-4.png"
        assert web.game_state("port", "Jo")["hero"]["portrait"] == "/img/shot-1.png"
        assert ready["revision"] == 1
        assert len(calls) == 4 and all(scope == "default" for scope, _ in calls)
        assert calls[1][1].seed == calls[3][1].seed
        assert "Kai" in calls[1][1].prompt and "Jo" not in calls[1][1].prompt
        assert calls[2][1].width > calls[2][1].height
        assert calls[2][1].reference.endswith("shot-1.png")
        assert calls[2][1].denoise == 0.68
        assert studio.last_frame("default")["prompt"] == "outside game"
        assert not any(
            c.args and c.args[0] == "media.ready" for c in sent.call_args_list
        )
        act(web, "portrait", hero="Kai")
        final = wait_for(web, lambda a: len(a["frames"]) == 4)
        assert calls[4][1].seed == calls[3][1].seed
        assert calls[4][1].reference.endswith("shot-4.png")
        assert calls[4][1].denoise == 0.40
        assert final["hero"]["portrait"] == "/img/shot-5.png"
        live_chat.assert_not_called()
    with closing(App(cfg)) as app:
        web = client(app)
        assert web.game_state("port", "Kai")["hero"]["portrait"] == "/img/shot-5.png"
        path = tmp_path / "imagegen" / "out" / "shot-5.png"
        path.unlink()
        path.symlink_to(tmp_path / "ely.toml")
        assert web.image_bytes(path.name) is None
        assert web.game_state("port", "Kai")["hero"]["portrait"] == "/img/shot-4.png"
        monkeypatch.setattr(web, "_preview", Mock(side_effect=ImportError("PIL")))
        with pytest.raises(ValueError, match="Pillow"):
            web.telegram_picture({}, {"name": "shot-4.png"})
        app.bus.emit("gm.party.removed", scope="default", key="port")
        assert web.game_state("port")["album"]["frames"] == []


def test_player_turn_interrupts_idle_batch(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    started, finish, cancelled = threading.Event(), threading.Event(), threading.Event()
    with closing(App(cfg)) as app:
        import inspect

        web = start(app)
        album = inspect.getmodule(web._gm().capture_turn)
        studio = studio_fixture(app, tmp_path, monkeypatch)

        def slow_batch(scope, frames, abort, done):
            started.set()
            if finish.wait(5) and abort():
                cancelled.set()

        monkeypatch.setattr(studio, "draw_album", slow_batch)
        monkeypatch.setattr(album, "IDLE_SECONDS", 0.15)
        act(web, "keyart")
        act(web, "hero_add", name="Kai")
        assert started.wait(5)
        monkeypatch.setattr(album, "IDLE_SECONDS", 600)
        act(web, "wait", minutes=5)
        finish.set()
        assert cancelled.wait(5)
        state = web.game_state("port")
        assert state["revision"] == 2
        assert state["album"]["queue"] == 3
        assert not state["album"]["frames"]


def test_owner_in_miniapp_is_scoped_and_admin_rights_are_rechecked(
    tmp_path, monkeypatch
):
    cfg = prepare(tmp_path, monkeypatch, "telegram local_web gm comfyui imagegen")
    cfg.telegram.admin_chats = ["72"]
    with closing(App(cfg)) as app:
        web = start(app)
        owner = {"owner": True, "role": "admin", "user": {"id": 72}}
        visitor = {"owner": False, "role": "admin", "user": {"id": 73}}
        for who in (72, 73):
            token = set_scope(f"telegram:{who}")
            try:
                start(app)
            finally:
                reset_scope(token)
        args = {"party": "port", "revision": 0, "action": "keyart"}
        assert web.telegram_game_action(visitor, args)["error"] == "denied"
        assert "album" not in web.telegram_game(visitor, "port")
        assert web.telegram_game_action(owner, args)["result"] == "В паузе"
        assert web.telegram_game(owner, "port")["album"]["mode"] == "В паузе"
        assert web.game_state("port")["album"]["mode"] == "Выкл."
        app.registry.channels["telegram"].tg.admin_chats.clear()
        assert web.telegram_game_action(owner, args)["error"] == "denied"
        assert "album" not in web.telegram_game(owner, "port")


def test_scene_deduplication_and_outfit_changes():
    from plugins.gm import keyart

    old = {"name": "Jo", "location": "Port", "turn": 1, "hour": 8, "npcs": {}}
    data = {"started": True}
    state = {**old, "location": "Library", "turn": 6}
    keyart.capture(data, old, state)
    assert not data.get("queue")
    keyart.capture(data, state, {**state, "turn": 8})
    assert len(data["queue"]) == 1
    data["drawn"] = data.pop("queue")
    keyart.capture(data, state, {**state, "turn": 17, "enemy": "foe"})
    assert not data.get("queue")
    robe = {**state, "turn": 18, "gear": {"coat": "Red robe"}}
    keyart.capture(data, state, robe)
    blue = {**robe, "turn": 19, "gear": {"coat": "Blue robe"}}
    keyart.capture(data, robe, blue)
    assert len(data["queue"]) == 2
    assert all(
        "Blue robe" in f["prompt"] and "Red robe" not in f["prompt"]
        for f in data["queue"]
    )
    for i in range(9):
        keyart.enqueue(data, {**blue, "location": str(i)})
    assert len(data["queue"]) == 6
    assert data["queue"][0]["place"] == "3"


def test_recovered_achievement_triggers_one_scene(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        act(web, "keyart")
        act(web, "look")
        act(web, "move", place="Pier")
        gm = web._gm()
        assert len(gm._album("port")["queue"]) == 2
        act(web, "history_sync")
        first = gm._album("port")["queue"]
        assert len(first) == 3
        assert first[-1]["place"] == "Pier"
        assert "Первый переход" in first[-1]["prompt"]
        act(web, "history_sync")
        assert gm._album("port")["queue"] == first


def test_render_one_saved_hero_does_not_substitute_pending_chat_image(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        gm = start(app)._gm()
        studio = studio_fixture(app, tmp_path, monkeypatch)
        studio.take_frame({
            "scope": "default", "prompt": "outside game", "seed": 900,
            "negative": "previous negative", "reference": "old-reference.png",
        })
        before = dict(studio.last_frame("default"))
        monkeypatch.setattr(app.llm, "chat", Mock(side_effect=AssertionError("live chat")))
        render = Mock(return_value={"ok": False, "reason": "fixture"})
        monkeypatch.setattr(studio, "_run_worker", render)
        gm.gm_portrait("port", "Jo", render=True, look="Silver gauntlet")
        render.assert_called_once()
        request = render.call_args.args[0]
        assert "Silver gauntlet" in request.prompt and "Jo" in request.prompt
        assert "outside game" not in request.prompt and "previous" not in request.negative
        assert not request.reference
        assert (request.width, request.height) == (832, 1472)
        assert studio.last_frame("default") == before
        assert studio.prepared_prompt("default") == ("outside game", "previous negative")


def test_detailed_body_corrections_are_prioritized_and_reversible():
    from plugins.gm import keyart

    old = {"name": "Jo", "location": "Pier", "turn": 1, "hour": 8, "minute": 17, "npcs": {}}
    old["conditions"] = {f"field {i}": "faded blue " * 20 for i in range(7)}
    changed = {**old, "turn": 2, "conditions": {**old["conditions"], "arm": "brass prosthesis"}}
    data = {"started": True}
    keyart.capture(data, old, changed)
    assert len(data["queue"]) == 2
    for frame in data["queue"]:
        assert "brass prosthesis" in frame["prompt"] and "08:17" in frame["prompt"]
    keyart.capture(data, changed, {**old, "turn": 3})
    assert len(data["queue"]) == 2
    assert all("brass prosthesis" not in f["prompt"] for f in data["queue"])
    assert len(keyart.describe("Jo", changed)) <= 850
    assert keyart.describe("Jo", changed).endswith(("faded", "blue"))


def test_album_remains_recoverable_after_thread_start_failure(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        studio = studio_fixture(app, tmp_path, monkeypatch)
        calls = []

        def render(request, engine):
            calls.append(request)
            path = tmp_path / "imagegen" / "out" / "restored.png"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
            return {"ok": True, "path": str(path)}

        monkeypatch.setattr(studio, "_run_worker", render)
        start_thread = threading.Thread.start

        def start_worker(worker):
            if worker.name == "ely-gm-album":
                raise RuntimeError("no worker")
            return start_thread(worker)

        with monkeypatch.context() as patch:
            patch.setattr(threading.Thread, "start", start_worker)
            act(web, "portrait", hero="Jo")
            panel = web.game_state("port")["album"]
            assert panel["queue"] == 1 and not panel["busy"]
            assert panel["status"] == gm.lines["album"]["failed"]
            assert not calls and gm._album_worker is None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            panel = web.game_state("port")["album"]
            if not panel["queue"]:
                break
            time.sleep(0.025)
        assert not panel["queue"] and len(panel["frames"]) == 1
        assert len(calls) == 1
        assert web.game_state("port")["revision"] == 0


def test_unavailable_studio_capabilities_preserve_independent_actions(tmp_path, monkeypatch):
    import json

    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        studio = app.registry.plugins["imagegen"].instance
        expected = json.loads(gm.gm_portrait("port", "Jo"))
        with monkeypatch.context() as changed:
            changed.setattr(studio, "draw_game_frame", None)
            result = json.loads(gm.gm_portrait("port", "Jo", render=True))
            assert result == {"error": "offline", **expected}
            assert "album" in web.game_state("port")
        with monkeypatch.context() as changed:
            changed.setattr(studio, "draw_album", None)
            assert "album" not in web.game_state("port")
            assert act(web, "portrait", hero="Jo")["error"] == "offline"
            assert not gm._album("port")
            assert json.loads(gm.gm_portrait("port", "Jo")) == expected


def test_replaced_studio_cannot_commit_its_old_frame(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        studio = studio_fixture(app, tmp_path, monkeypatch)
        checks = []

        def replace(scope, frames, cancelled, done):
            output = studio._out() / "retired.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"unused")
            monkeypatch.setattr(studio, "draw_album", None)
            checks.append(cancelled())
            done.append((frames[0], str(output)))

        monkeypatch.setattr(studio, "draw_album", replace)
        monkeypatch.setattr(gm, "_wake_album", lambda: True)
        act(web, "portrait", hero="Jo")
        gm._draw_batch("port")
        assert checks == [True]
        album = gm._album("port")
        assert album["failed"] and not album.get("drawn")
        assert len(album["queue"]) == 1 and "lease" not in album


def test_clean_shutdown_releases_interrupted_album_for_immediate_retry(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    entered = threading.Event()
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        studio = studio_fixture(app, tmp_path, monkeypatch)

        def busy(scope, frames, cancelled, done):
            entered.set()
            gm._album_stop.wait(5)

        monkeypatch.setattr(studio, "draw_album", busy)
        act(web, "portrait", hero="Jo")
        assert entered.wait(5)
        active = gm._album("port")
        assert active["lease"]
        frame_id = active["queue"][0]["id"]
    with closing(App(cfg)) as reopened:
        web = client(reopened)
        gm = web._gm()
        panel = web.game_state("port")["album"]
        assert not panel["busy"] and panel["queue"] == 1
        assert panel["status"] == gm.lines["album"]["failed"]
        studio = studio_fixture(reopened, tmp_path, monkeypatch)
        received = []

        def render(scope, frames, cancelled, done):
            output = studio._out() / "retry.png"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(b"image")
            received.extend(frame["id"] for frame in frames)
            done.append((frames[0], str(output)))

        monkeypatch.setattr(studio, "draw_album", render)
        assert "error" not in act(web, "keyart_draw")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and gm._album("port").get("queue"):
            time.sleep(0.01)
        result = gm._album("port")
        assert received == [frame_id]
        assert not result["queue"] and len(result["drawn"]) == 1
        assert web.game_state("port")["revision"] == 0


def test_shutdown_does_not_unlock_a_newer_workers_claim(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    entered = threading.Event()
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        studio = studio_fixture(app, tmp_path, monkeypatch)

        def busy(scope, frames, cancelled, done):
            entered.set()
            gm._album_stop.wait(5)

        monkeypatch.setattr(studio, "draw_album", busy)
        act(web, "portrait", hero="Jo")
        assert entered.wait(5)
        with gm.db.transaction("test.claim"):
            other = gm._album("port")
            other["lease"] = "another-worker"
            gm._save_album("port", other)
    with closing(App(cfg)) as reopened:
        assert client(reopened)._gm()._album("port") == other


@pytest.mark.parametrize(
    "raw",
    [
        '{"mode":"idle","queue":[',
        '[]',
        '{"mode":"missing"}',
        '{"mode":"idle","queue":[null]}',
        '{"mode":"now","drawn":[{"file":"invalid"}]}',
        '{"mode":"idle","last":"unknown","due":"tomorrow"}',
        b'{"mode":"idle","place":"\xff"}',
        r'{"mode":"idle","place":"\ud800"}',
        '{"mode":"idle","waiting_turn":1}',
        '{"mode":"idle","mode":"off"}',
        '{"mode":"idle","queue":[],"queue":[]}',
        '{"mode":"idle","appearance":NaN}',
        '{"mode":"idle","appearance":1e999}',
    ],
)
def test_unreadable_album_preserves_play_and_original_record(tmp_path, monkeypatch, raw):
    raw = raw.encode("utf-8") if isinstance(raw, str) else raw
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        monkeypatch.setattr(gm, "_wake_album", lambda: True)
        gm.db.execute("INSERT INTO gm_album VALUES(?,?,CAST(? AS TEXT),1)", (current_scope(), "port", raw))
        view = web.game_state("port")
        assert view["album"]["status"] == gm.lines["album"]["unreadable"]
        assert not view["album"]["busy"] and not view["album"]["frames"]
        assert act(web, "portrait", hero="Jo").get("error")
        assert act(web, "keyart").get("error")
        assert "error" not in act(web, "hero_add", name="Kai")
        assert web.game_state("port")["revision"] == 1
        assert "error" not in act(web, "turn_undo")
        gm._draw_batch("port")
        row = gm.db.execute(
            "SELECT CAST(data AS BLOB),due FROM gm_album WHERE scope=? AND campaign=?",
            (current_scope(), "port"),
        ).fetchone()
        assert tuple(row) == (raw, None)
    with closing(App(cfg)) as app:
        web = client(app)
        assert web.game_state("port")["hero"]["name"] == "Jo"
        assert "error" not in act(web, "hero_add", name="Kai")


@pytest.mark.parametrize("raw", [b"{", b'{"mode":"idle","place":"\xff"}', br'{"mode":"idle","place":"\ud800"}'])
def test_bad_album_job_does_not_starve_a_second_party(tmp_path, monkeypatch, raw):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        web = start(app)
        gm = web._gm()
        gm.gm_create("lake", "Lake", "North", "Lin")
        studio = app.registry.plugins["imagegen"].instance
        called = threading.Event()
        seen = []

        def record(scope, frames, cancelled, done):
            seen.extend(frame["who"] for frame in frames)
            called.set()

        monkeypatch.setattr(studio, "draw_album", record)
        gm.db.execute("INSERT INTO gm_album VALUES(?,?,CAST(? AS TEXT),1)", (current_scope(), "port", raw))
        assert "result" in gm.album_action("lake", "portrait", 0, "Lin")
        assert called.wait(5)
        assert seen == ["Lin"]
        assert tuple(gm.db.execute(
            "SELECT CAST(data AS BLOB),due FROM gm_album WHERE scope=? AND campaign=?",
            (current_scope(), "port"),
        ).fetchone()) == (raw, None)


def test_duplicate_frame_ids_cannot_consume_a_different_job(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "local_web gm comfyui imagegen")
    with closing(App(cfg)) as app:
        gm = start(app)._gm()
        monkeypatch.setattr(gm, "_wake_album", lambda: True)
        assert "result" in gm.album_action("port", "portrait", 0, "Jo")
        data = gm._album("port")
        frame = data["queue"][0]
        data["queue"].append({**frame, "who": "", "identity": ["scene", "Port", []]})
        gm._save_album("port", data)
        read = "SELECT data FROM gm_album WHERE scope=? AND campaign=?"
        args = (current_scope(), "port")
        raw = gm.db.execute(read, args).fetchone()[0]
        out = tmp_path / "imagegen" / "out" / "Jo.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"portrait fixture")
        render = Mock(side_effect=lambda scope, jobs, cancel, done: done.append((jobs[0], str(out))))
        monkeypatch.setattr(gm._studio(), "draw_album", render)
        gm._draw_batch("port")
        assert gm.db.execute(read, args).fetchone()[0] == raw
        render.assert_not_called()
